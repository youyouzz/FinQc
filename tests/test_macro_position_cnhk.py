"""China / Hong Kong part of the macro position map: parsers (no network) and point-in-time
behaviour of factors on synthetic stored series."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest

from finqc.features import macro_position_cnhk as cnhk
from finqc.features.macro_position import Context, Factor, Known, Obs, read_factor
from finqc.ingest import macro, macro_cnhk, macro_common

# ---------------------------------------------------------------------------------------------
# Parsers


def test_sources_are_registered_with_macro() -> None:
    for name in ("tushare", "hkma", "safe", "eastmoney_hsgt"):
        assert macro.SOURCES[name].columns == ("value",)
    assert "margin_rzye" in macro.SOURCES["tushare"].series


def test_tushare_monthly_and_quarterly_dates_are_period_starts() -> None:
    monthly = pd.DataFrame({"month": ["202610", "202609", "202609"], "nt_yoy": [0.7, 0.2, 0.3]})
    frame = macro_cnhk.parse_tushare_monthly(monthly, "nt_yoy")
    assert list(frame["date"]) == [date(2026, 9, 1), date(2026, 10, 1)]
    assert list(frame["value"]) == [0.3, 0.7]  # the later duplicate row wins
    quarterly = pd.DataFrame({"quarter": ["2026Q3", "2026Q1"], "gdp": [1071071.0, None]})
    frame = macro_cnhk.parse_tushare_quarterly(quarterly, "gdp")
    assert list(frame["date"]) == [date(2026, 7, 1)]
    macro.validate(frame, ("value",))


def test_margin_needs_both_exchanges() -> None:
    rows = pd.DataFrame(
        {
            "trade_date": ["20240102", "20240102", "20240102", "20240103"],
            "exchange_id": ["SSE", "SZSE", "BSE", "SSE"],
            "rzye": [100.0, 50.0, 7.0, 101.0],
        }
    )
    frame = macro_cnhk.parse_margin(rows)
    assert list(frame["date"]) == [date(2024, 1, 2)]
    assert list(frame["value"]) == [150.0]


class FakeTushare:
    def __init__(self, rows: pd.DataFrame) -> None:
        self.rows = rows
        self.calls: list[int] = []

    def query(self, api_name: str, *, fields: str, limit: int, offset: int, **params: object) -> Any:
        self.calls.append(offset)
        return self.rows.iloc[offset : offset + limit][fields.split(",")]


def test_tushare_rows_pages_by_offset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(macro_cnhk, "TUSHARE_PAGE", 2)
    rows = pd.DataFrame({"trade_date": ["20240102", "20240103", "20240104"], "pe_ttm": [1.0, 2, 3]})
    client = FakeTushare(rows)
    out = macro_cnhk.tushare_rows(client, "index_dailybasic", "trade_date,pe_ttm", ts_code="x")
    assert client.calls == [0, 2]
    assert list(macro_cnhk.parse_tushare_daily(out, "pe_ttm")["value"]) == [1.0, 2.0, 3.0]


def test_hkma_records_drop_missing_values() -> None:
    records = [
        {"end_of_date": "2026-12-04", "hibor_fixing_1m": 3.53, "closing_balance": 54036},
        {"end_of_date": "2026-12-03", "hibor_fixing_1m": None, "closing_balance": 54036},
        {"end_of_date": "2026-12-02", "hibor_fixing_1m": "3.4", "closing_balance": 54000},
    ]
    frame = macro_cnhk.parse_hkma_records(records, "end_of_date", "hibor_fixing_1m")
    assert list(frame["date"]) == [date(2026, 12, 2), date(2026, 12, 4)]
    assert list(frame["value"]) == [3.4, 3.53]


SAFE_HTML = """<html><body>
<table><tr><td>查询条件</td></tr></table>
<table>
  <tr><th>日期</th><th>美元</th><th>欧元</th></tr>
  <tr><td> 2026-12-04 </td><td> 670.5 </td><td>722.55</td></tr>
  <tr><td>2026-12-03</td><td>-</td><td>724.47</td></tr>
  <tr><td>2026-12-02</td><td>670.79</td><td>726.31</td></tr>
</table></body></html>"""


def test_safe_page_gives_cny_per_usd() -> None:
    frame = macro_cnhk.parse_safe_html(SAFE_HTML)
    assert list(frame["date"]) == [date(2026, 12, 2), date(2026, 12, 4)]
    assert frame["value"].tolist() == pytest.approx([6.7079, 6.705])
    with pytest.raises(macro.MacroError):
        macro_cnhk.parse_safe_html("<html><table><tr><td>x</td></tr></table></html>")


def test_southbound_page() -> None:
    payload = {
        "result": {
            "pages": 1,
            "data": [
                {"TRADE_DATE": "2026-12-03 00:00:00", "NET_DEAL_AMT": 1211.99},
                {"TRADE_DATE": "2026-12-04 00:00:00", "NET_DEAL_AMT": 3780.97},
                {"TRADE_DATE": "2026-12-05 00:00:00", "NET_DEAL_AMT": None},
            ],
        }
    }
    frame = macro_cnhk.southbound_frame(payload["result"]["data"])
    assert list(frame["date"]) == [date(2026, 12, 3), date(2026, 12, 4)]
    busy = SimpleNamespace(json=lambda: {"result": None, "message": "busy"})
    with pytest.raises(macro.MacroError, match="busy"):
        macro_common.eastmoney_rows(lambda params: busy, {})


# ---------------------------------------------------------------------------------------------
# Point in time on synthetic stored series


def _store(root: Path, source: str, series: str, values: pd.Series) -> None:
    folder = root / "macro" / source / series
    folder.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame({"date": [d.date() for d in values.index], "value": values.to_numpy()})
    macro.write_vintage(folder / "20000101T000000Z.parquet", frame)


def _synthetic(root: Path, cut: pd.Timestamp | None = None) -> None:
    """Stored series for the TSF, HIBOR-USD and CNY-dollar factors (`cut`: drop later dates)."""
    rng = np.random.default_rng(7)

    def keep(s: pd.Series) -> pd.Series:
        return s if cut is None else s[s.index <= cut]

    months = pd.date_range("2002-01-01", "2020-12-01", freq="MS")
    flow = pd.Series(1000.0 + rng.normal(0, 50, len(months)).cumsum() * 0.1, index=months)
    stock = (flow.cumsum() + 20000.0) / 1e4  # CNY trn
    stock[months >= "2017-01-01"] += 2.8  # definition jump
    december_only = (months.month == 12) | (months >= "2015-01-01")
    _store(root, "tushare", "tsf_stock", keep(stock[december_only]))
    _store(root, "tushare", "tsf_flow", keep(flow))

    days = pd.bdate_range("2012-01-02", "2020-12-31")
    hibor = pd.Series(1.0 + rng.normal(0, 0.05, len(days)).cumsum() * 0.1, index=days)
    sofr = pd.Series(1.5 + rng.normal(0, 0.03, len(days)).cumsum() * 0.1, index=days)
    bill = sofr - 0.1
    _store(root, "hkma", "hibor_1m", keep(hibor))
    _store(root, "fred", "SOFR", keep(sofr[sofr.index >= cnhk.SOFR_START]))
    _store(root, "fred", "DGS1MO", keep(bill))

    fixing = pd.Series(np.exp(rng.normal(0, 0.002, len(days)).cumsum()) * 6.5, index=days)
    dollar = pd.Series(np.exp(rng.normal(0, 0.003, len(days)).cumsum()) * 100, index=days)
    _store(root, "safe", "cny_fixing", keep(fixing))
    _store(root, "fred", "DTWEXBGS", keep(dollar[days.day_of_week != 2]))  # some missing days


FACTORS = {f.id: f for f in cnhk.FACTOR_SET.factors}
PIT_FACTORS = (
    "mp_cn_macro_tsf",
    "mp_hk_fund_hibor_usd",
    "mp_hk_fund_hibor_3m",
    "mp_cn_macro_cny_6m",
    "mp_cn_macro_cny_usd_corr",
)


def _known(factor: Factor, root: Path, asof: str) -> Known:
    ctx = Context(cnhk.FACTOR_SET.inputs, asof, root=root, loaders={})
    return factor.compute(ctx)


@pytest.mark.parametrize("factor_id", PIT_FACTORS)
def test_factor_history_does_not_change_when_later_data_arrives(
    tmp_path: Path, factor_id: str
) -> None:
    factor = FACTORS[factor_id]
    early, late = "2019-06-14", "2020-12-31"
    full, cut = tmp_path / "full", tmp_path / "cut"
    _synthetic(full)
    _synthetic(cut, pd.Timestamp(early))

    # As of the early day, data dated later (already in the store) changes nothing.
    on_full = _known(factor, full, early)
    on_cut = _known(factor, cut, early)
    pd.testing.assert_series_equal(on_full.v, on_cut.v)
    assert on_full.v.notna().sum() > 24
    assert not np.isnan(on_full.v.iloc[-1])

    # Month ends up to the early day read the same from a later run.
    later = _known(factor, full, late)
    ends = on_full.v.index[on_full.v.index.is_month_end]
    pd.testing.assert_series_equal(later.v.reindex(ends), on_full.v.reindex(ends))

    # The value a run as of each month end reports is the value a later run shows for it.
    for asof in ("2014-06-30", "2016-03-31", "2018-05-31", "2019-05-31"):
        then = _known(factor, full, asof).v.iloc[-1]
        assert later.v[pd.Timestamp(asof)] == pytest.approx(then, nan_ok=True), asof


def test_tsf_growth_skips_the_definition_jump_and_does_not_carry_it(tmp_path: Path) -> None:
    _synthetic(tmp_path)
    ctx = Context(cnhk.FACTOR_SET.inputs, "2020-12-31", root=tmp_path, loaders={})
    v = read_factor(FACTORS["mp_cn_macro_tsf"], ctx).history  # Month ends with a fresh value.
    assert v["2017-04-30":"2017-12-31"].empty  # empty year, old value not carried
    assert pd.Timestamp("2016-12-31") in v.index  # flow-based approximation before the jump
    assert len(v["2018-03-31":"2020-11-30"]) == 33
    assert v["2018-03-31":].abs().max() < 30  # no 2017-01 jump in the growth rate


def test_hibor_usd_uses_the_bill_before_sofr(tmp_path: Path) -> None:
    _synthetic(tmp_path)
    ctx = Context(cnhk.FACTOR_SET.inputs, "2020-12-31", root=tmp_path, loaders={})
    usd = cnhk.usd_short_rate(ctx)
    assert usd.values.index.min() < pd.Timestamp(cnhk.SOFR_START)
    sofr = ctx.obs("hk_sofr").values
    assert usd.values["2019-01-02"] == pytest.approx(sofr["2019-01-02"])


def test_margin_ratio_with_a_local_loader(tmp_path: Path) -> None:
    days = pd.bdate_range("2015-01-01", "2020-12-31")
    margin = pd.Series(np.linspace(1e12, 2e12, len(days)), index=days)
    _store(tmp_path, "tushare", "margin_rzye", margin)
    circ = pd.Series(5e13, index=days[days <= "2020-12-24"])

    def loader(asof: pd.Timestamp) -> Obs:
        values = circ[circ.index <= asof]
        return Obs(values, pd.Series(values.index, index=values.index), "D")

    ctx = Context(cnhk.FACTOR_SET.inputs, "2020-12-31", root=tmp_path, loaders={"cn_circ_mv": loader})
    reading = read_factor(FACTORS["mp_cn_mkt_margin"], ctx)
    assert reading.data_date == "2020-12-24"  # same-day pairs only
    assert reading.value == pytest.approx(margin["2020-12-24"] / 5e13 * 100)
    assert not reading.stale


def test_southbound_roll_names_the_day_that_left_the_window(tmp_path: Path) -> None:
    days = pd.bdate_range("2026-11-02", "2026-12-04")
    flow = pd.Series(1000.0, index=days)  # HKD million
    flow.iloc[-21], flow.iloc[-1] = -21350.0, 660.0

    def loader(asof: pd.Timestamp) -> Obs:
        return Obs(pd.Series(1e13, index=days), pd.Series(days, index=days), "D")

    def roll(values: pd.Series, name: str) -> str:
        _store(tmp_path / name, "eastmoney_hsgt", "southbound_net", values)
        loaders = {"hk_mcap": loader, "cn_circ_mv": loader}
        return cnhk.southbound_roll(
            Context(cnhk.FACTOR_SET.inputs, "2026-12-04", root=tmp_path / name, loaders=loaders))

    assert roll(flow, "full") == "南向 20 日合计 +196.6 亿港元：12-04 移入 +6.6，11-06 移出 -213.5"
    assert roll(flow.drop(days[-5]), "gap") == ""  # a missing day: the window is not complete
    assert roll(flow.iloc[-20:], "short") == ""


def test_weekly_waits_for_the_complete_week() -> None:
    idx = pd.bdate_range("2024-01-01", "2024-01-10")  # Mon 1st .. Wed 10th
    obs = Obs(pd.Series(range(len(idx)), index=idx, dtype=float),
              pd.Series(idx + pd.Timedelta(days=7), index=idx), "D")
    out = cnhk.weekly(obs)
    assert list(out.values.index) == [pd.Timestamp("2024-01-05"), pd.Timestamp("2024-01-12")]
    assert out.values.tolist() == [4.0, 7.0]
    # The partial second week is published only when its Friday would be.
    assert list(out.pub) == [pd.Timestamp("2024-01-12"), pd.Timestamp("2024-01-19")]


def test_factor_set_is_consistent() -> None:
    fs = cnhk.FACTOR_SET
    ids = [f.id for f in fs.factors]
    assert len(ids) == len(set(ids))
    keys = {i.key for i in fs.inputs} | set(fs.loaders)
    for f in fs.factors:
        assert f.pillar in fs.pillars
        assert set(f.inputs) <= keys, f.id
        assert f.id.startswith(f"mp_{f.pillar}_")
    for item in (*fs.checks, *fs.alerts):
        assert item.factor in ids
    assert fs.pillars["cn_macro"].kind == "checklist"
