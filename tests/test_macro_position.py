"""Macro position map: point-in-time reading, ranking rules, pillar labels, report output."""

from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from finqc.features import macro_position as mp
from finqc.features import macro_position_us as us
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


def test_vintages_and_publication_follow_the_shanghai_day(tmp_path: Path) -> None:
    _write_vintage(tmp_path, "20261224T120000Z", {"2026-12-22": 1.0})
    _write_vintage(tmp_path, "20261224T162000Z", {"2026-12-22": 9.0, "2026-12-24": 2.0})  # 00:20 on the 25th
    daily = pit.Release("D", 1)
    replay = pit.macro_known("fred", "TEST", release=daily, asof="2026-12-24", root=tmp_path)
    assert replay.to_list() == [1.0]
    night = datetime(2026, 12, 25, 0, 22, tzinfo=pit.SHANGHAI)
    assert pit.released("fred", "TEST", daily, night, root=tmp_path).to_list() == [9.0, 2.0]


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
    assert monthly.values.index[-1] == pd.Timestamp("2026-11-01")  # data stop on 12-03
    closed = s[:"2026-11-27"]  # a holiday and a weekend before the month end still make a full month
    assert mp.Obs(closed, pd.Series(closed.index, index=closed.index), "D").monthly().values.index[-1] == (
        pd.Timestamp("2026-11-01"))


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
    rule = mp.AlertRule("a", "a", "f", (">=", 1.0), (">=", 0.0))
    days = pd.Series(-1.0, index=pd.date_range("2020-01-31", "2020-07-10"))
    days["2020-03-03":"2020-03-05"] = 1.2  # a run no month end ever saw
    days["2020-06-18":] = [1.1] + [0.2] * 22
    blank = pd.Series(np.nan, index=pd.date_range("2019-01-01", "2020-01-30"))  # before the data start
    on, run, share, count = mp.alert_state(pd.concat([blank, days]), rule)
    assert on and run == ("2020-06-18", "2020-07-10")  # still above the stay level
    assert count == 2 and share == pytest.approx((3 + 23) / len(days))
    later = mp.alert_state(pd.concat([days, pd.Series([0.3], [pd.Timestamp("2020-07-11")])]), rule)
    assert later[1] == ("2020-06-18", "2020-07-11")  # the first day does not move with the run date
    days["2020-06-25":] = -0.1
    off = mp.alert_state(days, rule)
    assert not off[0] and off[1] == ("2020-06-18", "2020-06-24")


def test_relative_change_is_sized_in_logs() -> None:
    idx = pd.date_range("1990-01-31", "2020-12-31", freq="ME")
    rng = np.random.default_rng(3)
    price = pd.Series(np.exp(np.cumsum(rng.normal(0.01, 0.03, len(idx)))), index=idx)
    price.iloc[-1] = price.iloc[-2] * 0.94  # two standard deviations of a monthly return
    ctx = mp.Context((), idx[-1], loaders={"x": _loader(price)})
    z = [mp.read_factor(mp.Factor("t", "1", "p", "t", "", ("x",), lambda c: c.known("x"),
                                  relative=relative), ctx).change_z for relative in (False, True)]
    assert z[1] == pytest.approx(-2.0, abs=0.35)
    assert z[0] < -4  # against changes from when the level was a tenth of today's


def test_change_over_a_gap_names_its_months(tmp_path: Path) -> None:
    cpi = {f"2025-{m:02d}-01": 300.0 + m for m in range(1, 13) if m != 10}
    _write_vintage(tmp_path, "20251226T000000Z", cpi)
    known = mp.Input("m", "fred", "TEST", pit.Release("M", 15), "B")
    ctx = mp.Context((known,), "2025-12-26", root=tmp_path)
    r = mp.read_factor(mp.Factor("t", "1", "p", "t", "", ("m",), lambda c: c.known("m")), ctx)
    assert r.data_date == "2025-11-01" and r.notes == ["“1 个月变化”实为 2025-09 到 2025-11"]


def test_an_earlier_day_reads_the_same_inputs() -> None:
    series = _walk(3000)
    fs = _toy_set(series)
    ctx = mp.Context((), series.index[-1], loaders=fs.loaders)
    day = series.index[-40]
    then = mp.read_factor(fs.factors[1], ctx.at(day))  # first use of the input is from the past
    alone = mp.read_factor(fs.factors[1], mp.Context((), day, loaders=fs.loaders))
    assert then.value == alone.value and then.signed == pytest.approx(alone.signed)
    assert mp.read_factor(fs.factors[0], ctx).value == series.iloc[-1]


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
             windows: list[mp.WindowReading] | None = None, fid: str = "f", unit: str = "") -> mp.Reading:
    factor = mp.Factor(fid, "1", "p", fid, unit, (), lambda c: None, direction=direction)  # type: ignore[arg-type,return-value]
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
    assert state.label == "中性" and state.note == "1990 起偏紧、近 10 年偏紧"


def test_pillar_divergence_overrides_direction() -> None:
    members = [
        _reading(signed=[45, 45, 45], side=1, extremity=45, fid="hot"),
        _reading(signed=[30, 30, 30], fid="warm"),
        _reading(signed=[-42, -42, -42], side=1, extremity=42, direction=-1, fid="cold"),
    ]
    state = report.pillar_state(PILLAR, members)
    assert state.label == "分歧"
    assert state.extreme_high == ["hot"] and state.extreme_low == ["cold"]


def test_weak_pillar_lists_its_members_by_side() -> None:
    def member(fid: str, pcts: list[float], direction: int = 1, **kw) -> mp.Reading:
        windows = [mp.WindowReading(n, None, 200, p) for n, p in zip("abc", pcts)]
        return _reading(signed=[(p - 50) * direction for p in pcts], windows=windows,
                        direction=direction, fid=fid, **kw)

    readings = [member("hot", [75, 85, 90], unit="千人"), member("inverse", [20, 25, 30], direction=-1, unit="%"),
                member("cool", [40, 45, 20], unit="σ"), member("split", [30, 60, 55]),
                member("old", [90, 90, 90], stale=True), member("display", [50, 50, 50], direction=0)]
    weak = mp.Pillar("p", "toy", "pillar", "偏热", "偏冷", weak=True, beside=lambda c: "a line")
    state = report.pillar_state(weak, readings)
    fs = mp.FactorSet((), (), pillars={"p": weak})
    table = report.member_sides(fs, [state], {r.factor.id: r for r in readings}, None)  # type: ignore[arg-type]
    rows = {side: text for _, side, text in table.rows}
    assert {name for name, *_ in table.rows} == {"美国toy 中性（缺 1 票）"}
    assert list(rows) == ["偏热", "偏冷", "各窗口不一", "没有投票", "只列读数"]
    assert "hot 1.00 千人（" in rows["偏热"] and "cool 1.00σ（" in rows["偏冷"]
    assert "inverse 1.00%（" in rows["偏热"]  # low is hot for an inverse member; no second unit
    assert rows["偏热"].count("过线") == 2 and "过线" not in rows["偏冷"]
    assert "split" in rows["各窗口不一"] and "已过期" in rows["没有投票"]
    assert "display" not in str(table.rows) and rows["只列读数"] == "a line"
    assert report.member_sides(mp.FactorSet((), (), pillars={"p": PILLAR}), [state], {}, None).rows == []  # type: ignore[arg-type]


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
    assert state.note == "缺 1 票"  # the stale one; a grade-C reading never had a vote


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


def test_first_screen_lists_what_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    idx = pd.bdate_range("2000-01-03", "2015-06-17")
    level = pd.Series(np.sin(np.arange(len(idx)) / 9.0), index=idx)
    level["2015-05-01":"2015-06-05"] = 5.0  # a record high, and the alert, until 06-05
    level["2015-06-08":] = 0.0
    fs = _toy_set(level - 0.5)
    trend = mp.Factor("t_ev", "1", "e", "trend", "", ("x",), lambda c: c.known("x"), direction=0,
                      anchor=mp.Anchor(0.0, "zero"))
    rule = mp.AlertRule("t_beside", "beside", "t_level", ("<=", -0.4), ("<=", 0.0), note="a note",
                        beside=lambda c: f"as of {c.asof.date()}")
    monkeypatch.setitem(report.REGIONS, "toy", mp.FactorSet(
        (), (fs.factors[0], trend), alerts=(*fs.alerts, rule), loaders=fs.loaders,
        pillars=dict(fs.pillars) | {"e": mp.Pillar("e", "ev", "evidence", "", "")}))
    rep = report.build("2015-06-17", ["toy"], root=tmp_path)
    assert rep.recent == [
        "toy high → 中性（06-08 起）", "trend 4.50 → -0.50（zero）",
        "新开的警报：beside（06-08）", "已关闭的警报：alert（开到 06-07）",
    ]
    assert "开启的警报：beside（as of 2015-06-17）。" in rep.sentence
    assert "。as of 2015-06-17。a note" in report.to_markdown(rep)


def test_dollar_alert_shows_the_yuan_over_the_same_months() -> None:
    days = pd.bdate_range("2026-01-01", "2026-12-24")
    usd = pd.Series(100.0, index=days[days <= "2026-12-18"])
    cny = pd.Series(7.0, index=days)
    cny["2026-12-18"], cny["2026-12-24"] = 6.93, 9.9  # after the dollar's last day: not used
    ctx = mp.Context((), "2026-12-24", loaders={"usd": _loader(usd), "usdcny": _loader(cny)})
    assert us.dollar_in_yuan(ctx) == "同期美元对人民币中间价 -1.0%"
    assert us.dollar_in_yuan(mp.Context((), "2026-12-24", loaders={"usd": _loader(usd)})) == ""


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


NETLIQ = next(f for f in us.FACTORS if f.id == "mp_liq_netliq_yoy")
#: H.4.1 releases that did not come on the Thursday after their Wednesday (the Board's calendar).
LATE_H41 = {"2025-11-26": "2025-11-28", "2025-12-24": "2025-12-29", "2025-12-31": "2026-01-02",
            "2026-11-25": "2026-11-27", "2026-12-23": "2026-12-28"}


def _store_columns(
    root: Path, source: str, series: str, columns: dict[str, pd.Series], stamp: str = "20261226T000000Z"
) -> None:
    folder = root / "macro" / source / series
    folder.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(columns).rename_axis("date").reset_index()
    frame.to_parquet(folder / f"{stamp}.parquet", index=False)


def _in_shanghai(day: object, clock: str) -> pd.Timestamp:
    """The Shanghai day of a New York time."""
    local = pd.Timestamp(f"{pd.Timestamp(day).date()} {clock}", tz="America/New_York")  # type: ignore[arg-type]
    return local.tz_convert("Asia/Shanghai").tz_localize(None).normalize()


def _fed() -> dict[str, pd.Series]:
    """Stored balance sheet, Treasury account and reverse repos: every week and day differs."""
    weeks = pd.date_range("2014-01-01", "2026-12-30", freq="W-WED")
    days = pd.bdate_range("2014-01-01", "2026-12-30").difference(us.FEDERAL_HOLIDAYS)
    noise = np.random.default_rng(7)
    return {"WALCL": pd.Series(6e6 + noise.normal(0, 2e5, len(weeks)), index=weeks),
            "WDTGAL": pd.Series(8e5 + noise.normal(0, 5e4, len(weeks)), index=weeks),
            "RRPONTSYD": pd.Series(noise.uniform(1, 400, len(days)), index=days)}


def _netliq(root: Path, fed: dict[str, pd.Series], asof: object) -> mp.Context:
    for name, series in fed.items():
        _store_columns(root, "fred", name, {"value": series})
    return mp.Context(us.INPUTS, asof, root=root)


def _expected(fed: dict[str, pd.Series], week: str) -> float:
    def net(day: pd.Timestamp) -> float:
        return (fed["WALCL"][day] - fed["WDTGAL"][day]) / 1000 - fed["RRPONTSYD"][day]
    return (net(pd.Timestamp(week)) / net(pd.Timestamp(week) - pd.Timedelta(weeks=52)) - 1) * 100


def test_net_liquidity_history_is_what_the_releases_allowed(tmp_path: Path) -> None:
    """Data cut to what was out on a day give the reading that later history shows for that day."""
    fed = _fed()
    out = {day: _in_shanghai(LATE_H41.get(f"{day.date()}", day + pd.Timedelta(days=1)), "16:30")
           for day in fed["WALCL"].index}
    repos = {day: _in_shanghai(day, "13:15") for day in fed["RRPONTSYD"].index}
    full = _netliq(tmp_path / "full", fed, "2026-12-31")
    later = mp.daily_path(NETLIQ, full)
    days = [*pd.date_range("2025-11-24", "2026-01-05"), *pd.date_range("2026-11-24", "2026-11-29"),
            *pd.date_range("2026-12-23", "2026-12-31"), pd.Timestamp("2016-03-31"), pd.Timestamp("2019-08-31")]
    for day in days:
        cut = {name: series[[(repos if name == "RRPONTSYD" else out)[d] <= day for d in series.index]]
               for name, series in fed.items()}
        then = mp.read_factor(NETLIQ, _netliq(tmp_path / "cut", cut, day))
        assert then.value == pytest.approx(later[day]), day
    # Thanksgiving: out on Friday in Washington, Saturday in Shanghai. Christmas: on the Monday.
    seen = NETLIQ.compute(full.at(pd.Timestamp("2026-12-29"))).d
    assert seen.iloc[-1] == pd.Timestamp("2026-12-23")
    for day, week in (("2026-11-27", "2026-11-18"), ("2026-11-28", "2026-11-25"), ("2026-12-28", "2026-12-16"),
                      ("2026-12-10", "2026-12-02"), ("2026-12-11", "2026-12-09")):
        reading = mp.read_factor(NETLIQ, full.at(pd.Timestamp(day)))
        assert (reading.data_date, reading.value) == (week, pytest.approx(_expected(fed, week)))
    assert NETLIQ.key == "mp_liq_netliq_yoy@5"


def test_net_liquidity_rule_is_never_ahead_of_an_unlisted_week() -> None:
    week = pd.DatetimeIndex(["2025-01-08", "2019-12-25", "2020-12-23"])
    ctx = mp.Context((), "2026-12-31", loaders={"walcl": _loader(pd.Series(1.0, index=week))})
    assert [f"{day.date()}" for day in us._h41(ctx, "walcl").pub] == ["2025-01-17", "2019-12-28", "2020-12-29"]


def test_reverse_repos_only_carry_over_a_federal_holiday(tmp_path: Path) -> None:
    fed = _fed()
    holiday, gap = pd.Timestamp("2024-12-25"), pd.Timestamp("2026-12-16")
    fed["RRPONTSYD"] = fed["RRPONTSYD"].drop(gap)
    ctx = _netliq(tmp_path, fed, "2026-12-21")
    net = us.net_liquidity(ctx)
    before = fed["RRPONTSYD"][pd.Timestamp("2024-12-24")]
    assert net.values[holiday] == pytest.approx((fed["WALCL"][holiday] - fed["WDTGAL"][holiday]) / 1000 - before)
    # An ordinary Wednesday without a figure is a gap: not filled, although later days are there.
    assert gap not in net.values.index and fed["RRPONTSYD"].index[-1] > gap
    reading = mp.read_factor(NETLIQ, ctx)
    assert (reading.data_date, reading.value) == ("2026-12-09", pytest.approx(_expected(fed, "2026-12-09")))
    assert "2026-12-16 的资产负债表已公布" in reading.notes[0] and "沿用 2026-12-09" in reading.notes[0]
    assert mp.read_factor(NETLIQ, ctx.at(pd.Timestamp("2026-12-12"))).notes == []
    # A holiday behind a missing day is not known either; before the daily facility a gap is zero.
    early = pd.Series([1.0, 2.0], index=pd.DatetimeIndex(["2013-09-17", "2024-12-23"]))
    weeks = pd.DatetimeIndex(["2013-09-18", "2024-12-25"])
    assert us._repos_on(mp.Context((), "2026-12-31", loaders={"rrp": _loader(early)}), weeks).values.to_dict() == {
        weeks[0]: 0.0}


def test_net_liquidity_waits_for_the_last_leg_and_its_base() -> None:
    fed = _fed()
    late = {pd.Timestamp("2026-12-16"): pd.Timestamp("2026-12-21"),  # this week's repos
            pd.Timestamp("2025-12-10"): pd.Timestamp("2026-12-14")}  # and the base of the week before

    def loader(series: pd.Series, delayed: bool = False):
        pub = pd.Series([late.get(d, d + pd.Timedelta(days=1)) if delayed else d + pd.Timedelta(days=2)
                         for d in series.index], index=series.index)
        return lambda asof: mp.Obs(series[pub <= asof], pub[pub <= asof], "D")

    loaders = {"walcl": loader(fed["WALCL"]), "tga": loader(fed["WDTGAL"]), "rrp": loader(fed["RRPONTSYD"], True)}
    later = mp.daily_path(NETLIQ, mp.Context((), "2026-12-26", loaders=loaders))
    for day in pd.date_range("2026-12-08", "2026-12-26"):
        then = mp.read_factor(NETLIQ, mp.Context((), day, loaders=loaders))
        assert then.value == pytest.approx(later[day]), day
    assert later[pd.Timestamp("2026-12-13")] == pytest.approx(_expected(fed, "2026-12-02"))
    assert later[pd.Timestamp("2026-12-20")] == pytest.approx(_expected(fed, "2026-12-09"))
    assert later[pd.Timestamp("2026-12-21")] == pytest.approx(_expected(fed, "2026-12-16"))


def test_three_year_range_names_what_is_missing() -> None:
    def obs(first: str, last: str, freq: str, period: str, drop: tuple[str, ...] = ()) -> mp.Obs:
        days = pd.date_range(first, last, freq=freq).difference(pd.DatetimeIndex(drop))
        return mp.Obs(pd.Series(np.arange(len(days), dtype=float), index=days), pd.Series(days, index=days), period)

    assert mp.three_year_range(obs("2020-01-01", "2026-11-01", "MS", "M")) == ["82.0（2026-11）", "47.0（2023-12）"]
    # A gap is named and the window does not reach back to 36 observations.
    holes = obs("2020-01-01", "2026-11-01", "MS", "M", ("2025-10-01", "2026-10-01"))
    assert mp.three_year_range(holes) == [
        "80.0（2026-11；缺 2025-10、2026-10）", "47.0（2023-12；缺 2025-10、2026-10）"]
    assert mp.three_year_range(obs("2024-01-01", "2026-07-01", "QS", "Q"))[1] == "0.0（2024Q1；缺 2023Q4）"
    survey = obs("1991-10-01", "1991-10-01", "QS", "M")
    assert mp.three_year_range(survey, step=3) == ["0.0（1991-10；只有 1/12 期）"] * 2
    assert mp.three_year_range(survey, pd.Timestamp("1999-10-01"), step=3) == ["—", "—"]
    # The window ends at the period asked for, also when this series lacks it.
    assert mp.three_year_range(holes, pd.Timestamp("2026-12-01"))[0].endswith("缺 2025-10、2026-10、2026-12）")


SLOOS = ("tighter_large", "tighter_small", "demand_large", "demand_small")


def test_bank_credit_table_pairs_standards_with_demand(tmp_path: Path) -> None:
    surveys = pd.date_range("2022-01-01", "2026-10-01", freq="QS")
    ramp = pd.Series(np.arange(len(surveys), dtype=float), index=surveys)
    columns = dict(zip(SLOOS, (ramp, ramp * 0.0, -ramp, ramp)))
    _store_columns(tmp_path, "sloos", "ci_loans", {k: v[:-1] for k, v in columns.items()}, "20260810T000000Z")
    _store_columns(tmp_path, "sloos", "ci_loans", columns, "20261103T010000Z")
    table = us.bank_credit(mp.Context(us.INPUTS, "2026-11-03", root=tmp_path))
    assert table.columns[1] == "2026-10 调查"
    assert table.rows[0] == ["标准净收紧：大中型企业", 19.0, 18.0, 15.0, "19.0（2026-10）", "8.0（2024-01）"]
    assert table.rows[1][4:] == ["0.0（2026-10）", "0.0（2026-10）"]  # a tie names the latest survey
    assert table.rows[2][1] == -19.0 and "不等于银行放贷宽松" in table.note
    assert "问的是此前三个月（2026-07 至 2026-09）" in table.note
    assert "最早在 2026-11-03，本地版本取得于 2026-11-03" in table.note and "“—”" not in table.note
    # Two in the afternoon of 11-02 in Washington is 11-03 in Shanghai.
    assert _in_shanghai("2026-11-02", "14:00") == pd.Timestamp("2026-11-03")
    before = us.bank_credit(mp.Context(us.INPUTS, "2026-11-02", root=tmp_path))
    assert before.columns[1] == "2026-07 调查"


def test_bank_credit_leaves_a_missing_answer_empty(tmp_path: Path) -> None:
    surveys = pd.date_range("2022-01-01", "2026-10-01", freq="QS")
    ramp = pd.Series(np.arange(len(surveys), dtype=float), index=surveys)
    holed = ramp.copy()
    holed["2026-10-01"] = np.nan
    _store_columns(tmp_path, "sloos", "ci_loans", dict(zip(SLOOS, (holed, ramp, ramp, ramp))))
    table = us.bank_credit(mp.Context(us.INPUTS, "2026-12-26", root=tmp_path))
    assert table.columns[1] == "2026-10 调查"
    assert table.rows[0][1:5] == [None, 18.0, 15.0, "18.0（2026-07；缺 2026-10）"]
    assert table.rows[1][1:3] == [19.0, 18.0] and "“—”是当期或对比期缺数" in table.note


def _investment(root: Path, asof: str = "2026-12-26", **changed: pd.Series) -> mp.Decomposition:
    quarters = pd.date_range("2022-01-01", "2026-07-01", freq="QS")
    flat = pd.Series(1.0, index=quarters)
    equipment = flat * 100.0
    equipment["2026-07-01"] = 150.0
    columns = {"nonres": flat * 900.0 + equipment, "info_equip": equipment, "software": flat * 200.0,
               "info": equipment + 200.0, "gdp": flat * 10_000.0} | changed
    _store_columns(root, "bea", "fixed_investment", columns)
    return us.investment_split(mp.Context(us.INPUTS, asof, root=root))


def test_investment_split_takes_software_out_once(tmp_path: Path) -> None:
    table = _investment(tmp_path)
    assert "2026 年三季度" in table.title
    rest = table.rows[3]
    assert rest[:6] == ["其余", 7.0, 7.0, 0.0, 0.0, 0.0]  # 1,050 − 350, not another 200 less
    assert table.rows[1] == ["信息处理设备", 1.5, 1.0, 50.0, 0.0, 100.0,
                             "50.0（2026Q3）", "0.0（2026Q2）"]
    assert "最早在 2026-10-28，本地版本取得于 2026-12-26" in table.note


def test_investment_split_without_growth_or_with_a_fall(tmp_path: Path) -> None:
    quarters = pd.date_range("2022-01-01", "2026-07-01", freq="QS")
    flat = pd.Series(1000.0, index=quarters)
    table = _investment(tmp_path / "flat", nonres=flat)  # equipment up 50, the rest down 50
    assert [row[5] for row in table.rows] == [None] * 4
    assert table.rows[1][:5] == ["信息处理设备", 1.5, 1.0, 50.0, 0.0]  # the other columns stay
    json.dumps(report._clean(table.rows), allow_nan=False)
    fall = flat.copy()
    fall["2026-07-01"] = 900.0
    table = _investment(tmp_path / "fall", nonres=fall)
    assert [row[5] for row in table.rows] == [100.0, -50.0, -0.0, 150.0]
    assert "合计比一年前减少" in table.note


def test_investment_split_keeps_one_quarter_for_all_rows(tmp_path: Path) -> None:
    info = pd.Series(300.0, index=pd.date_range("2022-01-01", "2026-07-01", freq="QS"))
    info["2026-07-01"] = np.nan
    table = _investment(tmp_path, info=info)
    assert "2026 年三季度" in table.title and table.rows[1][1] == 1.5
    assert table.rows[3][1:6] == [None, 7.0, None, 0.0, None]


def test_new_tables_do_not_replay_a_later_version(tmp_path: Path) -> None:
    """Before the first fetch the only version holds figures, and revisions, from later on."""
    _investment(tmp_path)
    ctx = mp.Context(us.INPUTS, "2026-10-28", root=tmp_path)  # a day before 2026Q3 came out
    with pytest.raises(mp.MissingInput, match="还没有取得过这个来源"):
        us.investment_split(ctx)
    ramp = pd.Series(1.0, index=pd.date_range("2022-01-01", "2026-10-01", freq="QS"))
    _store_columns(tmp_path, "sloos", "ci_loans", dict.fromkeys(SLOOS, ramp))
    with pytest.raises(mp.MissingInput, match="还没有取得过这个来源"):
        us.bank_credit(mp.Context(us.INPUTS, "2026-11-02", root=tmp_path))


def test_new_tables_feed_no_factor() -> None:
    for name, sources in (("us", {"sloos", "bea"}), ("intl", {"cpb"})):
        fs = report.region(name)
        keys = {i.key for i in fs.inputs if i.source in sources}
        assert keys and not any(keys & set(f.inputs) for f in fs.factors)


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
    assert report.VERSION == "macro_position_report@8"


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
