"""Macro position map: point-in-time reading, ranking rules, pillar labels, report output."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from finqc.features import macro_position as mp
from finqc.features import pit
from finqc.ingest import macro as ingest_macro
from finqc.research import macro_position as report

# ---------------------------------------------------------------------------------------------
# ranking primitives


def test_midrank_percentile_counts_ties_half() -> None:
    hist = np.array([1.0, 2.0, 2.0, 3.0])
    assert mp.midrank_percentile(hist, 2.0) == pytest.approx(50.0)
    assert mp.midrank_percentile(hist, 0.0) == 0.0
    assert mp.midrank_percentile(hist, 9.0) == 100.0
    assert math.isnan(mp.midrank_percentile(np.array([]), 1.0))


def test_episodes_merge_runs_closer_than_gap() -> None:
    idx = pd.date_range("2000-01-31", periods=48, freq="ME")
    values = np.zeros(48)
    values[[2, 3, 10, 30]] = 5.0  # months 2-3 and 10 are 7 months apart: one episode; 30 another
    hist = pd.Series(values, index=idx)
    assert len(mp.prior_runs(hist, 5.0, high=True)) == 2
    assert len(mp.prior_runs(hist, 5.0, high=True, gap=6)) == 3
    assert len(mp.prior_runs(hist, -1.0, high=False)) == 0


def test_window_sensitive_needs_opposite_sides() -> None:
    def reading(pcts: list[float]) -> mp.Reading:
        windows = [mp.WindowReading(str(i), None, 100, p) for i, p in enumerate(pcts)]
        return _reading(windows=windows)

    assert reading([35, 50, 70]).window_sensitive
    assert not reading([55, 65, 90]).window_sensitive
    assert not reading([45, 50, 58]).window_sensitive


# ---------------------------------------------------------------------------------------------
# publication rules and vintages


def test_release_publication_days() -> None:
    idx = pd.DatetimeIndex(["2026-09-01", "2026-12-03"])
    monthly = pit.published(idx[:1], pit.Release("M", 15))
    assert monthly[0] == pd.Timestamp("2026-10-15")
    daily = pit.published(idx[1:], pit.Release("D", 1))
    assert daily[0] == pd.Timestamp("2026-12-04")
    quarterly = pit.published(pd.DatetimeIndex(["2026-04-01"]), pit.Release("Q", 90))
    assert quarterly[0] == pd.Timestamp("2026-06-30") + pd.Timedelta(days=90)
    with pytest.raises(ValueError):
        pit.Release("D", -1)


def _write_vintage(root: Path, stamp: str, values: dict[str, float]) -> None:
    folder = root / "macro" / "fred" / "TEST"
    folder.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame({"date": pd.to_datetime(list(values)), "value": list(values.values())})
    frame.to_parquet(folder / f"{stamp}.parquet", index=False)


def test_macro_known_picks_vintage_by_fetch_time(tmp_path: Path) -> None:
    _write_vintage(tmp_path, "20261110T120000Z", {"2026-09-01": 1.0})
    _write_vintage(tmp_path, "20261210T120000Z", {"2026-09-01": 1.5, "2026-10-01": 2.0})
    rel = pit.Release("M", 15)

    known = pit.macro_known("fred", "TEST", release=rel, asof="2026-11-30", root=tmp_path)
    assert known.to_dict() == {pd.Timestamp("2026-09-01"): 1.0}  # first print, not the revision
    assert not known.attrs["hindsight"]

    early = pit.macro_known("fred", "TEST", release=rel, asof="2026-10-20", root=tmp_path)
    assert early.attrs["hindsight"]  # no vintage that old: flagged

    # An unrevised series may read the newest file, still cut by publication day.
    market = pit.macro_known(
        "fred", "TEST", release=rel, asof="2026-11-30", root=tmp_path, revised=False
    )
    assert market.to_dict() == {pd.Timestamp("2026-09-01"): 1.5, pd.Timestamp("2026-10-01"): 2.0}
    cut = pit.macro_known(
        "fred", "TEST", release=rel, asof="2026-11-10", root=tmp_path, revised=False
    )
    assert list(cut.index) == [pd.Timestamp("2026-09-01")]  # October published 11-15


def test_known_at_never_looks_ahead() -> None:
    values = pd.Series([1.0, 2.0, 3.0], index=pd.DatetimeIndex(["2026-01-01", "2026-02-01", "2026-03-01"]))
    pub = pd.DatetimeIndex(["2026-02-15", "2026-03-15", "2026-04-15"])
    times = pd.DatetimeIndex(["2026-02-10", "2026-02-28", "2026-03-31", "2026-05-01"])
    out = pit.known_at(values, pub, times)
    assert math.isnan(out.iloc[0])
    assert out.iloc[1:].tolist() == [1.0, 2.0, 3.0]


# ---------------------------------------------------------------------------------------------
# context, factors and truncation invariance


def _loader(series: pd.Series):
    def load(asof: pd.Timestamp) -> mp.Obs:
        part = series[series.index <= asof]
        return mp.Obs(part, pd.Series(part.index, index=part.index), "D")

    return load


def _toy_set(series: pd.Series) -> mp.FactorSet:
    lvl = mp.Factor("t_level", "1", "p", "level", "", ("x",), lambda c: c.known("x"))
    chg = mp.Factor(
        "t_chg", "1", "p", "6m change", "pp", ("x",),
        lambda c: mp.kchange(c.known("x"), c.known("x", 6)),
    )
    return mp.FactorSet(
        inputs=(), factors=(lvl, chg),
        checks=(mp.Check("t_hi", "high", "t_level", ">=", 0.0),),
        alerts=(mp.AlertRule("t_alert", "alert", "t_level", (">=", 1.0), (">=", 0.0)),),
        pillars={"p": mp.Pillar("p", "toy", "pillar", "high", "low", region="toy")},
        loaders={"x": _loader(series)},
    )


def _walk(n_days: int = 6000, seed: int = 7) -> pd.Series:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2000-01-03", periods=n_days)
    return pd.Series(np.cumsum(rng.normal(0, 0.05, n_days)), index=idx)


def test_readings_do_not_change_when_future_data_is_added() -> None:
    full = _walk()
    asof = pd.Timestamp("2015-06-17")
    fs = _toy_set(full)
    a = {f.id: mp.read_factor(f, mp.Context((), asof, loaders=fs.loaders)) for f in fs.factors}
    truncated = _toy_set(full[full.index <= asof])
    b = {f.id: mp.read_factor(f, mp.Context((), asof, loaders=truncated.loaders))
         for f in truncated.factors}
    for k, ra in a.items():
        assert ra.value == b[k].value
        assert [w.pct for w in ra.windows] == [w.pct for w in b[k].windows]
    assert a["t_level"].value == full[full.index <= asof].iloc[-1]


def test_stale_when_any_input_stopped(tmp_path: Path) -> None:
    for series, values in (("DAILY", {"2026-09-18": 1.0, "2026-09-21": 1.1}),
                           ("MONTHLY", {"2026-10-01": 2.0, "2026-11-01": 2.1})):
        folder = tmp_path / "macro" / "fred" / series
        folder.mkdir(parents=True)
        pd.DataFrame({"date": pd.to_datetime(list(values)), "value": list(values.values())}
                     ).to_parquet(folder / "20261205T000000Z.parquet", index=False)
    inputs = (mp.Input("d", "fred", "DAILY", pit.Release("D", 1), "A"),
              mp.Input("m", "fred", "MONTHLY", pit.Release("M", 1), "A"))
    f = mp.Factor("f", "1", "p", "f", "", ("d", "m"),
                  lambda c: mp.kcoalesce(c.known("d"), c.known("m")))
    r = mp.read_factor(f, mp.Context(inputs, "2026-12-05", root=tmp_path))
    assert r.value == 1.1 and r.stale  # the daily input stopped in September


def test_one_month_change_spans_one_month() -> None:
    full = _walk()
    fs = _toy_set(full)
    r = mp.read_factor(fs.factors[0], mp.Context((), "2015-06-29", loaders=fs.loaders))
    base = full[full.index <= "2015-05-29"].iloc[-1]
    assert r.change_1m == pytest.approx(r.value - base)


def test_kchange_keeps_current_observation_date() -> None:
    full = _walk()
    fs = _toy_set(full)
    ctx = mp.Context((), "2015-06-17", loaders=fs.loaders)
    r = mp.read_factor(fs.factors[1], ctx)
    assert r.data_date == full[full.index <= "2015-06-17"].index[-1].date().isoformat()
    assert not r.stale


def test_monthly_waits_for_the_month_to_end() -> None:
    s = pd.Series(1.0, index=pd.bdate_range("2026-10-01", "2026-12-03"))
    monthly = mp.Obs(s, pd.Series(s.index, index=s.index), "D").monthly("mean")
    assert monthly.pub[pd.Timestamp("2026-11-01")] == pd.Timestamp("2026-11-30")
    assert monthly.pub[pd.Timestamp("2026-12-01")] == pd.Timestamp("2026-12-31")  # partial month


def test_monthly_history_matches_a_run_on_that_day() -> None:
    full = _walk()
    fs = _toy_set(full)
    avg = mp.Factor("t_avg", "1", "p", "monthly mean", "", ("x",),
                    lambda c: c.known(c.obs("x").monthly("mean")), period="M")
    later = mp.read_factor(avg, mp.Context((), "2015-06-17", loaders=fs.loaders))
    for day in ("2014-03-31", "2015-01-31"):
        on_day = mp.read_factor(avg, mp.Context((), day, loaders=fs.loaders))
        assert later.history[pd.Timestamp(day)] == pytest.approx(on_day.value)


def test_yoy_by_observation_date_leaves_gaps() -> None:
    idx = pd.date_range("2024-01-01", "2025-12-01", freq="MS").delete(21)  # 2025-10 missing
    s = pd.Series(np.arange(len(idx), dtype=float) + 100, index=idx)
    obs = mp.Obs(s, pd.Series(idx, index=idx), "M")
    yoy = obs.pct(12).values
    assert pd.Timestamp("2025-10-01") not in yoy.index  # no interpolated base
    assert pd.Timestamp("2025-11-01") in yoy.index


# ---------------------------------------------------------------------------------------------
# alerts and checklist


def test_alert_hysteresis_enters_and_stays() -> None:
    idx = pd.date_range("2020-01-31", periods=6, freq="ME")
    hist = pd.Series([0.0, 1.2, 0.5, -0.5, 0.5, 1.5], index=idx)
    rule = mp.AlertRule("a", "a", "f", (">=", 1.0), (">=", 0.0))
    on, since, share, count = mp.alert_state(hist, 0.2, rule, "2020-07-10")
    assert on and since == "2020-06-30"  # turned on in June, still above the stay level
    assert count == 2  # Feb–Mar, then June
    assert share == pytest.approx(3 / 6)
    off = mp.alert_state(hist, -0.1, rule)
    assert not off[0] and off[1] is None
    quiet = pd.Series([0.0, 0.0], index=idx[:2])
    assert mp.alert_state(quiet, 5.0, rule, "2020-03-12")[:2] == (True, "2020-03-12")  # today
    empty = mp.alert_state(pd.Series(dtype=float), 5.0, rule, "2020-03-12")
    assert empty[1] == "2020-03-12" and math.isnan(empty[2])


def test_episodes_leave_out_the_current_run() -> None:
    idx = pd.date_range("2000-01-31", periods=60, freq="ME")
    values = np.zeros(60)
    values[[5, 6]] = 9.0  # an earlier episode
    values[55:] = 9.0  # the run still going on
    hist = pd.Series(values, index=idx)
    asof = pd.Timestamp("2005-01-15")
    assert len(mp.prior_runs(hist, 9.0, high=True)) == 2
    assert len(mp.prior_runs(hist, 9.0, high=True, asof=asof)) == 1
    assert mp.prior_runs(hist, 9.0, high=True, asof=asof)[0][0] == pd.Timestamp("2000-06-30")


def test_check_state_reports_since() -> None:
    idx = pd.date_range("2020-01-31", periods=5, freq="ME")
    hist = pd.Series([1.0, -1.0, 1.0, 2.0, 3.0], index=idx)
    check = mp.Check("c", "c", "f", ">=", 0.5)
    assert mp.check_state(hist, 1.0, check) == (True, "2020-03-31")
    assert mp.check_state(hist, 0.0, check) == (False, None)


# ---------------------------------------------------------------------------------------------
# pillar labels


def _reading(*, signed: list[float] | None = None, side: int = 0, extremity: float = 0.0,
             direction: int = 1, grade: str = "A", stale: bool = False,
             windows: list[mp.WindowReading] | None = None, fid: str = "f") -> mp.Reading:
    factor = mp.Factor(fid, "1", "p", fid, "", (), lambda c: None, direction=direction)  # type: ignore[arg-type,return-value]
    windows = windows or [mp.WindowReading(n, None, 200, 50.0) for n in ("a", "b", "c")]
    nan = float("nan")
    return mp.Reading(factor, 1.0, None, grade, windows, None, extremity, side,  # type: ignore[arg-type]
                      signed or [0.0, 0.0, 0.0], nan, nan, nan, stale, history=pd.Series(dtype=float))


PILLAR = mp.Pillar("p", "toy", "pillar", "偏紧", "偏松")


def test_pillar_label_needs_all_windows() -> None:
    tight = [_reading(signed=[25, 30, 22], fid="a"), _reading(signed=[21, 40, 35], fid="b")]
    assert report.pillar_state(PILLAR, tight).label == "偏紧"
    mixed = [_reading(signed=[10, 30, 22], fid="a"), _reading(signed=[15, 40, 35], fid="b")]
    state = report.pillar_state(PILLAR, mixed)
    assert state.label == "中性" and state.note == "窗口敏感"


def test_pillar_divergence_overrides_direction() -> None:
    members = [
        _reading(signed=[45, 45, 45], side=1, extremity=45, fid="hot"),
        _reading(signed=[30, 30, 30], fid="warm"),
        _reading(signed=[-42, -42, -42], side=1, extremity=42, direction=-1, fid="cold"),
    ]
    state = report.pillar_state(PILLAR, members)
    assert state.label == "分歧"
    assert state.extreme_high == ["hot"] and state.extreme_low == ["cold"]


def test_short_history_does_not_vote_or_rank() -> None:
    short = [mp.WindowReading(n, None, 65, 95.0) for n in ("a", "b", "c")]
    r = _reading(signed=[45, 45, 45], side=1, extremity=45, windows=short, fid="new")
    assert r.short and report.tier(r) == ""
    assert report.pillar_state(PILLAR, [r]).label == "无数据"


def test_grade_c_and_stale_members_do_not_vote() -> None:
    members = [
        _reading(signed=[45, 45, 45], grade="C", fid="model"),
        _reading(signed=[45, 45, 45], stale=True, fid="old"),
        _reading(signed=[-30, -30, -30], fid="live"),
    ]
    state = report.pillar_state(PILLAR, members)
    assert state.members == ["live"] and state.label == "偏松"


# ---------------------------------------------------------------------------------------------
# report end to end on a toy region


def test_report_builds_and_serialises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(report.REGIONS, "toy", _toy_set(_walk()))
    rep = report.build("2015-06-17", ["toy"], root=tmp_path)
    md = report.to_markdown(rep)
    assert "宏观位置 as-of 2015-06-17" in md and "不是预测" in md
    data = report.to_dict(rep)
    json.dumps(data, ensure_ascii=False)  # no NaN or numpy scalars left
    assert set(data["readings"]) == {"t_level@1", "t_chg@1"}
    assert data["pillars"][0]["label"] in {"high", "low", "中性", "分歧"}
    assert rep.sentence[-1].endswith("。")


def test_panels_leave_out_non_headline_factors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    idx = pd.bdate_range("2000-01-03", "2015-06-17")
    rising = pd.Series(np.linspace(0.0, 10.0, len(idx)), index=idx)  # ends at its record high
    shown = mp.Factor("t_shown", "1", "c", "shown", "", ("x",), lambda c: c.known("x"))
    hidden = mp.Factor("t_hidden", "1", "c", "hidden", "", ("x",), lambda c: c.known("x"),
                       headline=False)
    fs = mp.FactorSet(
        inputs=(), factors=(shown, hidden),
        pillars={"c": mp.Pillar("c", "toy panel", "checklist", "high", "low", region="toy")},
        loaders={"x": _loader(rising)},
    )
    monkeypatch.setitem(report.REGIONS, "toy_panel", fs)
    rep = report.build("2015-06-17", ["toy_panel"], root=tmp_path)
    (panel,) = rep.panels
    assert panel.total == 2
    assert len(panel.extreme) == 1 and panel.extreme[0].startswith("shown")
    assert rep.extreme_ids == ["t_shown"]


def test_merge_rejects_colliding_keys() -> None:
    fs = _toy_set(_walk(100))
    with pytest.raises(ValueError, match="duplicate factor"):
        report.merge([fs, fs])


def test_stale_reading_gives_no_verdict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    series = _walk(3000)
    monkeypatch.setitem(report.REGIONS, "toy", _toy_set(series + 100.0))  # above every threshold
    last = series.index[-1]
    fresh = report.build(last, ["toy"], tmp_path)
    assert fresh.checks[0]["holds"] and fresh.alerts[0]["on"]
    late = report.build(last + pd.Timedelta(days=60), ["toy"], tmp_path)
    assert late.checks[0]["holds"] is None and late.alerts[0]["on"] is None
    assert last.date().isoformat() in late.alerts[0]["why"]
    text = report.to_markdown(late)
    assert "无法判断 alert" in text and "无法判断的警报：alert" in text


def test_credit_spread_is_monthly_until_the_daily_series_starts() -> None:
    days = pd.bdate_range("1984-01-02", "1987-06-30")
    months = pd.date_range("1984-01-01", "1987-05-01", freq="MS")

    def monthly(asof: pd.Timestamp) -> mp.Obs:
        out = pd.Series(12.0, index=months)
        pub = pd.Series(months + pd.offsets.MonthEnd(1), index=months)
        return mp.Obs(out[pub <= asof], pub[pub <= asof], "M")

    loaders = {"dgs30": _loader(pd.Series(10.0, index=days)), "baa": monthly,
               "dbaa": _loader(pd.Series(11.5, index=days[days >= "1986-01-02"]))}
    f = next(f for f in report.region("us").factors if f.id == "mp_cred_baa30y")
    full = f.compute(mp.Context((), "1987-06-30", loaders=loaders)).v
    assert full.iloc[-1] == pytest.approx(1.5)
    assert full[pd.Timestamp("1985-12-31")] == pytest.approx(2.0)
    then = f.compute(mp.Context((), "1985-12-31", loaders=loaders)).v
    assert then.iloc[-1] == pytest.approx(2.0)  # same answer before the daily series existed


def test_us_factor_set_is_consistent() -> None:
    fs = report.region("us")
    ids = [f.id for f in fs.factors]
    assert len(ids) == len(set(ids))
    keys = {i.key for i in fs.inputs} | set(fs.loaders)
    for f in fs.factors:
        assert f.pillar in fs.pillars, f.id
        assert set(f.inputs) <= keys, f.id
    for item in (*fs.checks, *fs.alerts):
        assert item.factor in ids
    # Policy and real rates: members move against each other, so a panel, not a pillar
    # (since macro_position_report@2; notebooks/macro_position_coherence.py).
    assert fs.pillars["pol"].kind == "checklist"
    assert [c for c, p in fs.pillars.items() if p.kind == "pillar"] == ["inf", "gro", "cred", "val"]
    assert report.VERSION == "macro_position_report@4"


# ---------------------------------------------------------------------------------------------
# ingest parsers


def test_parse_fedboard_csv_skips_preamble() -> None:
    text = 'Some title\nNote line\n"Date","TIPSPY10","BKEVENPY10"\n2026-12-01,2.90,2.10\n2026-12-02,NA,2.11\n'
    frame = ingest_macro.parse_fedboard_csv(text, {"TIPSPY10": "tips10", "BKEVENPY10": "bkeven10"})
    assert list(frame.columns)[:1] == ["date"]
    assert frame["tips10"].iloc[0] == pytest.approx(2.90)
    assert math.isnan(frame["tips10"].iloc[1])


def test_parse_shiller_rows_reads_fractional_dates() -> None:
    row = [2026.1, 6000.0, 70.0, 200.0, 320.0, 2026.8, 4.1, 0, 0, 0, 0, 0, 38.4]
    bad = ["Date", "P"]
    frame = ingest_macro.parse_shiller_rows([bad, row, [2026.11, *row[1:]]])
    assert pd.to_datetime(frame["date"]).tolist() == [pd.Timestamp("2026-10-01"), pd.Timestamp("2026-11-01")]
    assert frame["cape"].iloc[0] == pytest.approx(38.4)


def test_daily_ingest_fetches_only_the_daily_set(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[tuple[tuple[str, ...], object]] = []
    monkeypatch.setattr(ingest_macro, "run", lambda root, sources, series=None: calls.append(
        (tuple(sources), series)) or [])
    assert ingest_macro.main(["--root", str(tmp_path)]) == 0
    assert [c[0][0] for c in calls] == list(ingest_macro.DAILY)
    assert calls[0][1] == ("VIXCLS", "BAMLH0A0HYM2", "T10Y3M")
