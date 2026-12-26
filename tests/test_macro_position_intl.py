"""Euro area / Japan / UK part of the macro position map: parsers (no network) and point-in-time
behaviour of factors on synthetic stored series."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from finqc.features import macro_position_intl as intl
from finqc.features.macro_position import (
    Context,
    Factor,
    Known,
    MissingInput,
    read_factor,
)
from finqc.ingest import macro, macro_intl
from finqc.research import macro_position as report

# ---------------------------------------------------------------------------------------------
# Parsers


def test_sources_and_fred_series_are_registered_with_macro() -> None:
    for name, source in macro_intl.SOURCES.items():
        assert macro.SOURCES[name] == source
    assert set(macro_intl.FRED_SERIES) <= set(macro.SOURCES["fred"].series)
    assert len(set(macro.SOURCES["fred"].series)) == len(macro.SOURCES["fred"].series)


def test_parse_eurostat_csv() -> None:
    text = (
        "DATAFLOW,LAST UPDATE,freq,unit,coicop18,geo,TIME_PERIOD,OBS_VALUE,OBS_FLAG,CONF_STATUS\n"
        "ESTAT:PRC_HICP_MINR(1.0),01/12/26 11:00:00,M,RCH_A,TOTAL,EA,2026-09,3.8,,\n"
        "ESTAT:PRC_HICP_MINR(1.0),02/12/26 11:00:00,M,RCH_A,TOTAL,EA,2026-10,,,\n"
        "ESTAT:PRC_HICP_MINR(1.0),01/12/26 11:00:00,M,RCH_A,TOTAL,EA,2026-11,3.7,p,\n"
    )
    frame = macro_intl.parse_eurostat_csv(text)
    assert list(frame["date"]) == [date(2026, 9, 1), date(2026, 11, 1)]
    assert list(frame["value"]) == [3.8, 3.7]
    macro.validate(frame, ("value",))
    two = text + "ESTAT:PRC_HICP_MINR(1.0),01/12/26 11:00:00,M,RCH_A,TOTAL,EU,2026-11,3.9,,\n"
    with pytest.raises(macro.MacroError, match="2 series"):
        macro_intl.parse_eurostat_csv(two)
    with pytest.raises(macro.MacroError):
        macro_intl.parse_eurostat_csv("<S:Fault>INVALID_QUERY</S:Fault>")


def test_parse_bundesbank_csv_skips_metadata_and_dots() -> None:
    text = (
        '﻿"",BBSIS.D.I.ZST...R10XX,BBSIS.D.I.ZST...R10XX_FLAGS\n'
        '"",Term structure of interest rates / 10.0 years / daily data,\n'
        "Decimals,2,\n"
        "last update,2026-12-09 12:37:01,\n"
        "2026-12-04,3.31,\n"
        "2026-12-05,.,No value available\n"
        "2026-12-07,3.29,\n"
    )
    values = macro_intl.parse_bundesbank_csv(text)
    assert list(values.index) == [pd.Timestamp("2026-12-04"), pd.Timestamp("2026-12-07")]
    assert list(values.astype(float)) == [3.31, 3.29]


def test_parse_mof_csv_reads_dated_rows_only() -> None:
    text = (
        "Interest Rate,,,,,,,,,,,,,,,(Unit : %)\n"
        "Date,1Y,2Y,3Y,4Y,5Y,6Y,7Y,8Y,9Y,10Y,15Y,20Y,25Y,30Y,40Y\n"
        "1974/9/24,10.327,9.362,8.83,8.515,8.348,8.29,8.24,8.121,8.127,-,-,-,-,-,-\n"
        "2026/12/9,1.678,1.822,1.871,2.012,2.117,2.2,2.311,2.446,2.581,2.694,3.3,3.6,3.9,3.9,4.0\n"
        "\n"
        "*Notes: yields are computed by ...,,,\n"
    )
    frame = macro_intl.parse_mof_csv(text)
    assert list(frame["date"]) == [date(1974, 9, 24), date(2026, 12, 9)]
    assert frame["y2"].tolist() == [9.362, 1.822]
    assert np.isnan(frame["y10"].iloc[0]) and frame["y10"].iloc[1] == 2.694
    macro.validate(frame, ("y2", "y10"))


def test_parse_boj_json_drops_holidays_and_raises_on_errors() -> None:
    payload = {
        "STATUS": 200,
        "MESSAGE": "Successfully completed",
        "NEXTPOSITION": None,
        "RESULTSET": [{"VALUES": {"SURVEY_DATES": [20261205, 20261206, 20261208],
                                  "VALUES": [1.229, None, 1.231]}}],
    }
    values = macro_intl.parse_boj_json(payload)
    assert list(values.index) == [pd.Timestamp("2026-12-05"), pd.Timestamp("2026-12-08")]
    assert list(values) == [1.229, 1.231]
    with pytest.raises(macro.MacroError, match="BoJ API"):
        macro_intl.parse_boj_json({"STATUS": 400, "MESSAGE": "Invalid code"})


def _statjp_file(months: pd.DatetimeIndex, all_items: list[float], core: list[float]) -> bytes:
    """A national CPI file in the Statistics Bureau's layout (Shift-JIS, header block, then one
    row per month); the core item sits far to the right, as in the real file."""
    filler = ["9.9"] * 3
    rows = [
        ["類・品目", "総合", "食料", "穀類", "x", "生鮮食品及びエネルギーを除く総合"],
        ["Group/Item", "All items", "Food", "Cereals", "x", "All items, less food and energy"],
        ["類・品目符号(Group/Item code)", "0001", "0002", "0003", "0004", "0168"],
        ["ウエイト(Weight)", "10000", "2626", "214", "62", "6000"],
    ]
    rows += [[m.strftime("%Y%m"), str(a), *filler, str(c)] for m, a, c in zip(months, all_items, core,
                                                                              strict=True)]
    return "\n".join(",".join(r) for r in rows).encode("shift_jis")


def test_statjp_yoy_within_each_base_and_the_later_base_wins() -> None:
    old_months = pd.date_range("2020-01-01", "2026-10-01", freq="MS")
    old = macro_intl.parse_statjp_csv(_statjp_file(
        old_months, [100.0 + i for i in range(len(old_months))],
        [100.0 + 0.5 * i for i in range(len(old_months))]))
    new_months = pd.date_range("2025-01-01", "2026-10-01", freq="MS")
    new = macro_intl.parse_statjp_csv(_statjp_file(
        new_months, [200.0] * 12 + [210.0] * 10, [50.0] * 12 + [51.0] * 10))
    assert list(old.columns) == ["all", "core"] and old.index[0] == pd.Timestamp("2020-01-01")
    frame = macro_intl.statjp_yoy({"2020": old, "2025": new}).set_index("date")
    assert frame.index[0] == date(2021, 1, 1)
    assert frame.loc[date(2021, 1, 1), "all"] == pytest.approx(12 / 100 * 100)  # 2020 base
    assert frame.loc[date(2025, 12, 1), "all"] == pytest.approx((171 / 159 - 1) * 100, abs=1e-3)
    assert frame.loc[date(2026, 1, 1), "all"] == pytest.approx(5.0)  # 2025 base takes over
    assert frame.loc[date(2026, 10, 1), "core"] == pytest.approx(2.0)


def test_parse_boe_csv() -> None:
    text = (
        "DATE,IUDBEDR,IUDSNZC,IUDMNZC,IUDMRZC\n"
        "02 Jan 1975,11.5,,,\n"
        "04 Jan 1982,14.375,14.1,13.9,\n"
        "07 Dec 2026,4,4.8038,5.1329,2.038\n"
    )
    frame = macro_intl.parse_boe_csv(text)
    assert list(frame["date"]) == [date(1975, 1, 2), date(1982, 1, 4), date(2026, 12, 7)]
    assert frame["bank_rate"].tolist() == [11.5, 14.375, 4.0]
    assert np.isnan(frame["y10"].iloc[0]) and frame["real10"].iloc[-1] == 2.038
    with pytest.raises(macro.MacroError, match="lacks"):
        macro_intl.parse_boe_csv("DATE,IUDBEDR\n02 Jan 1975,11.5\n")


def test_parse_ons_csv_keeps_monthly_rows() -> None:
    text = (
        '"Title","CPI ANNUAL RATE 00: ALL ITEMS 2015=100"\n'
        '"CDID","D7G7"\n'
        '"Release date","18-11-2026"\n'
        '"1989","5.2"\n'
        '"2026 Q3","3.1"\n'
        '"2026 SEP","3.5"\n'
        '"2026 OCT","3.6"\n'
    )
    frame = macro_intl.parse_ons_csv(text)
    assert list(frame["date"]) == [date(2026, 9, 1), date(2026, 10, 1)]
    assert list(frame["value"]) == [3.5, 3.6]


# ---------------------------------------------------------------------------------------------
# Point in time on synthetic stored series


def _store(root: Path, source: str, series: str, columns: dict[str, pd.Series]) -> None:
    folder = root / "macro" / source / series
    folder.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(columns).sort_index()
    frame.insert(0, "date", [d.date() for d in frame.index])
    macro.write_vintage(folder / "20000101T000000Z.parquet", frame.reset_index(drop=True))


def _steps(index: pd.DatetimeIndex, start: float, moves: dict[str, float]) -> pd.Series:
    """A policy rate that moves by the given amounts on the given days."""
    s = pd.Series(start, index=index)
    for day, move in moves.items():
        s[s.index >= day] += move
    return s


def _synthetic(root: Path, cut: pd.Timestamp | None = None) -> None:
    """Stored series for the euro area, Japan, UK and cross-country factors (`cut`: drop later
    observation dates)."""
    rng = np.random.default_rng(11)

    def keep(s: pd.Series) -> pd.Series:
        return s if cut is None else s[s.index <= cut]

    def walk(index: pd.DatetimeIndex, start: float, scale: float) -> pd.Series:
        return pd.Series(start + rng.normal(0, scale, len(index)).cumsum(), index=index)

    days = pd.bdate_range("1995-01-02", "2020-12-31")
    months = pd.date_range("1985-01-01", "2020-12-01", freq="MS")
    moves = {"2005-12-06": 0.25, "2006-03-08": 0.25, "2006-06-15": 0.25, "2008-10-08": -0.5,
             "2008-12-10": -0.75, "2011-04-13": 0.25}
    v = lambda s: {"value": keep(s)}

    _store(root, "fred", "ECBDFR", v(_steps(days[days >= "1999-01-04"], 2.0, moves)))
    bund = {"y2": walk(days[days >= "1997-08-07"], 3.0, 0.02),
            "y10": walk(days[days >= "1997-08-07"], 4.5, 0.02)}
    _store(root, "bundesbank", "bund", {k: keep(s) for k, s in bund.items()})
    _store(root, "fred", "IRLTLT01DEM156N", v(walk(months, 6.0, 0.1)))
    _store(root, "fred", "IRLTLT01FRM156N", v(walk(months, 8.0, 0.1)))
    _store(root, "fred", "IRLTLT01ITM156N", v(walk(months[months >= "1991-03-01"], 9.0, 0.1)))
    _store(root, "eurostat", "hicp_core_ea", v(walk(months[months >= "2000-12-01"], 1.5, 0.1)))

    jp_days = days[days >= "1998-01-05"]
    _store(root, "boj", "call_rate", v(_steps(jp_days, 0.4, {"2006-07-14": 0.25,
                                                             "2007-02-21": 0.25})))
    _store(root, "fred", "IRSTCI01JPM156N", v(walk(months[months >= "1985-07-01"], 6.0, 0.05)))
    _store(root, "mof", "jgb", {"y2": keep(walk(days, 0.5, 0.01)),
                                "y10": keep(walk(days, 1.5, 0.01))})

    uk_days = pd.bdate_range("1985-01-02", "2020-12-31")
    _store(root, "boe", "rates", {"bank_rate": keep(_steps(uk_days, 6.0, moves)),
                                  "y5": keep(walk(uk_days, 7.0, 0.02)),
                                  "y10": keep(walk(uk_days, 7.5, 0.02)),
                                  "real10": keep(walk(uk_days, 3.0, 0.02))})

    _store(root, "fred", "DFEDTAR", v(_steps(days[days < "2008-12-16"], 5.0, moves)))
    _store(root, "fred", "DFEDTARU", v(pd.Series(0.25, index=days[days >= "2008-12-16"])))
    _store(root, "fred", "DFEDTARL", v(pd.Series(0.0, index=days[days >= "2008-12-16"])))
    _store(root, "fred", "FEDFUNDS", v(walk(months, 8.0, 0.1)))
    _store(root, "fred", "DGS10", v(walk(days, 6.0, 0.03)))


FACTORS = {f.id: f for f in intl.FACTOR_SET.factors}
PIT_FACTORS = (
    "mp_ea_pol_real",
    "mp_ea_pol_bund10",
    "mp_ea_mkt_btp_bund",
    "mp_ea_mkt_oat_bund",
    "mp_jp_pol_chg6m",
    "mp_jp_pol_curve",
    "mp_uk_pol_chg6m",
    "mp_xc_us_jp10",
    "mp_xc_policy_breadth",
)


def _known(factor: Factor, root: Path, asof: str) -> Known:
    ctx = Context(intl.FACTOR_SET.inputs, asof, root=root, loaders={})
    return factor.compute(ctx)


@pytest.mark.parametrize("factor_id", PIT_FACTORS)
def test_factor_history_does_not_change_when_later_data_arrives(
    tmp_path: Path, factor_id: str
) -> None:
    factor = FACTORS[factor_id]
    early, late = "2012-06-14", "2020-12-31"
    full, cut = tmp_path / "full", tmp_path / "cut"
    _synthetic(full)
    _synthetic(cut, pd.Timestamp(early))

    on_full = _known(factor, full, early)
    on_cut = _known(factor, cut, early)
    pd.testing.assert_series_equal(on_full.v, on_cut.v)
    assert on_full.v.notna().sum() > 24
    assert not np.isnan(on_full.v.iloc[-1])

    later = _known(factor, full, late)
    ends = on_full.v.index[on_full.v.index.is_month_end]
    pd.testing.assert_series_equal(later.v.reindex(ends), on_full.v.reindex(ends))

    for asof in ("2003-06-30", "2006-09-30", "2009-01-31", "2011-05-31"):
        then = _known(factor, full, asof).v.iloc[-1]
        assert later.v[pd.Timestamp(asof)] == pytest.approx(then, nan_ok=True), asof


def test_monthly_call_rate_stands_in_before_the_daily_one(tmp_path: Path) -> None:
    _synthetic(tmp_path)
    ctx = Context(intl.FACTOR_SET.inputs, "2020-12-31", root=tmp_path, loaders={})
    rate = intl.jp_policy(ctx).v
    # The history keeps the OECD months before 1998 (not blanked by the daily series' cap).
    assert rate.first_valid_index() == pd.Timestamp("1985-09-30")
    assert rate["1990-01-31":"1997-12-31"].notna().all()
    assert rate.iloc[-1] == pytest.approx(ctx.obs("jp_call").values.iloc[-1])
    assert not read_factor(FACTORS["mp_jp_pol_chg6m"], ctx).stale


def test_policy_breadth_counts_hikers_minus_cutters(tmp_path: Path) -> None:
    _synthetic(tmp_path)
    known = _known(FACTORS["mp_xc_policy_breadth"], tmp_path, "2020-12-31").v
    # 2006-06: Fed, ECB and BoE +0.5 over six months; the BoJ hikes on 2006-07-14.
    assert known["2006-06-30"] == 3.0
    assert known["2006-07-31"] == 4.0
    # 2009-01: three cut by 1.25, the BoJ's call rate unchanged since 2007.
    assert known["2009-01-31"] == -3.0
    assert known["2015-06-30"] == 0.0
    assert np.isnan(known["1998-12-31"])  # before the ECB


def _trade_table(root: Path, trade: pd.Series, asof: str = "2026-12-24"):
    flat = pd.Series(100.0, index=pd.date_range("2022-01-01", "2026-10-01", freq="MS"))
    flat["2026-10-01"] = 99.99
    folder = root / "macro" / "cpb" / "wtm"
    folder.mkdir(parents=True)
    pd.DataFrame({"trade": trade, "production": flat, "price": flat}).rename_axis("date").reset_index(
        ).to_parquet(folder / "20261224T120000Z.parquet", index=False)
    return intl.world_trade(Context(intl.INPUTS, asof, root=root))


def _trade() -> pd.Series:
    trade = pd.Series(100.0, index=pd.date_range("2022-01-01", "2026-10-01", freq="MS"))
    trade["2026-08-01":] = [101.0, 102.0, 106.0]
    return trade


def test_world_trade_table(tmp_path: Path) -> None:
    table = _trade_table(tmp_path, _trade())
    assert "2026-10" in table.title and "2026-10 的数" in table.note
    assert table.rows[0] == ["世界商品贸易量", 106.0, 3.9, 3.0, 6.0, "6.0（2026-10）", "0.0（2026-07）"]
    assert str(table.rows[1][2]) == "0.0"  # not "-0.0"
    assert "最早在 2026-12-24，本地版本取得于 2026-12-24" in table.note and "“—”" not in table.note
    with pytest.raises(MissingInput, match="还没有取得过这个来源"):  # no version of that day
        intl.world_trade(Context(intl.INPUTS, "2026-12-23", root=tmp_path))


@pytest.mark.parametrize(("month", "cells"), [
    ("2026-10-01", [None, None, None, None]),  # not September's figures under October's name
    ("2025-10-01", [106.0, 3.9, 3.0, None]),  # no base: not September's change
    ("2026-09-01", [106.0, None, None, 6.0]),  # neither the month nor the average reaches past it
    ("2026-05-01", [106.0, 3.9, None, 6.0]),
])
def test_world_trade_leaves_a_missing_month_empty(tmp_path: Path, month: str, cells: list[object]) -> None:
    trade = _trade()
    trade[month] = np.nan
    table = _trade_table(tmp_path, trade)
    assert "2026-10" in table.title and table.rows[0][1:5] == cells
    assert table.rows[1][1:5] == [100.0, 0.0, 0.0, 0.0] and "“—”" in table.note
    assert "；缺 " in str(table.rows[0][5])


def test_factor_set_is_consistent() -> None:
    fs = intl.FACTOR_SET
    ids = [f.id for f in fs.factors]
    assert len(ids) == len(set(ids))
    keys = {i.key for i in fs.inputs} | set(fs.loaders)
    for f in fs.factors:
        assert f.pillar in fs.pillars
        assert set(f.inputs) <= keys, f.id
        assert f.id.startswith(f"mp_{f.pillar}_")
    for item in (*fs.checks, *fs.alerts):
        assert item.factor in ids
    for code in ("ea", "jp", "uk"):
        assert fs.pillars[f"{code}_pol"].kind == "checklist"  # members do not move together
        assert fs.pillars[f"{code}_inf"].kind == "checklist"  # one scored member is no vote
    assert {i.key[:3] for i in fs.inputs} <= {"ea_", "jp_", "uk_", "xc_"}


def test_all_regions_merge_without_collisions() -> None:
    merged = report.merge([report.region(r) for r in report.DEFAULT_REGIONS])
    assert "intl" in report.DEFAULT_REGIONS
    assert {p.region for p in merged.pillars.values()} >= {"us", "cn", "hk", "ea", "jp", "uk", "xc"}
    for region in ("ea", "jp", "uk", "xc"):
        assert region in report.REGION_NAMES
