"""Public point-in-time panel, revisions, independent evidence and review routing."""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock

import pandas as pd
import pytest

from finqc.ai.briefs import long_term
from finqc.features import instruments, monitor, pit, subjects
from finqc.features import market_flows as flows
from finqc.ingest import cn_etf, etf, macro
from finqc.research import macro_position, reviews
from finqc.research import market_flows as report

NOW = datetime(2026, 12, 24, 6, tzinfo=UTC)
DAYS = pd.bdate_range(end="2026-12-23", periods=25)
FETCHED = NOW - timedelta(hours=1)


def history() -> pd.DataFrame:
    return pd.DataFrame(
        {"shares": range(100, 125), "nav": 2.0, "aum": float("nan"), "split": 1.0},
        index=DAYS,
    ).rename_axis("date")


def store(root, source, symbol, values):
    frame = values.reset_index()
    frame["date"] = frame.date.dt.date
    return macro.store(
        root / "macro",
        source,
        symbol,
        "test",
        frame,
        FETCHED,
        columns=tuple(values.columns),
    )


@pytest.fixture
def calendar(monkeypatch):
    monkeypatch.setattr(pit, "sessions", lambda market, *, root: DAYS)


def test_group_aligns_denominator_and_removes_one_combined_day():
    dates = DAYS[:3]
    a = history().iloc[:3].copy()
    a["shares"] = [100, 216, 210]
    a["nav"] = [2, 1, 1]
    a["split"] = [float("nan"), 2, 1]
    b = history().iloc[:3].copy()
    b["shares"] = [100, 98, 99]
    group = flows.group_window({"a": a, "b": b, "gap": a.drop(dates[1])}, dates)
    assert group["members"] == ["a", "b"]
    assert group["products"]["gap"]["status"] == "gap"
    assert group["products"]["a"]["share_change"] == pytest.approx(0.05)
    assert group["net"] == 8 and group["intensity"] == 8 / 400
    assert group["flips"] and group["excluding_largest"] == -4
    assert group["positive"] == group["negative"] == 1


@pytest.mark.parametrize(
    ("field", "bad", "reason"),
    [
        ("split", float("nan"), "event"),
        ("nav", float("nan"), "shares"),
        ("aum", 2000, "mismatch"),
        ("shares", float("nan"), "gap"),
    ],
)
def test_no_cash_from_incomplete_or_inconsistent_rows(field, bad, reason):
    raw = history()
    raw.loc[DAYS[10], field] = bad
    group = flows.group_window({"fund": raw}, DAYS)
    assert group["products"]["fund"]["status"] == reason
    assert "net" not in group and "intensity" not in group


def test_nav_lag_failure_and_mixed_coverage_preserve_the_visible_sample(
    tmp_path, calendar
):
    frame = history()
    frame.loc[DAYS[-1], "nav"] = float("nan")
    store(tmp_path, "etf", "SPY.US", frame)
    frame.loc[DAYS[10], "nav"] = float("nan")
    store(tmp_path, "etf", "SPYM.US", frame)
    early = report.build(FETCHED - timedelta(seconds=1), tmp_path, prices={})
    assert "5" not in early["groups"]["sp500"]
    packet = report.build(NOW, tmp_path, prices={}, failed=("etf/SPY.US",))
    group = packet["groups"]["sp500"]
    assert group["sources"]["SPY.US"]["refresh_failed"]
    assert group["sources"]["SPY.US"]["day"] == "2026-12-23"
    assert group["20"]["end"] == "2026-12-22"
    assert group["20"]["members"] == ["SPY.US"] and group["20"]["net"] == 40
    assert group["5"]["members"] == ["SPY.US", "SPYM.US"]
    assert group["sources"]["VOO.US"]["status"] == "quote_only"
    text = report.render(packet)
    assert "2/4 · 1/4" in text and "SPYM 仅份额" in text
    assert "未更新：SPY.US 份额。" in text
    assert not packet["changes"]


def test_mainland_bonds_and_gold_have_separate_flows_and_tip_is_quote_only(
    tmp_path, calendar
):
    gold = ["518880.SH", "518800.SH", "159934.SZ", "159937.SZ"]
    for symbol in [*gold, "511260.SH", "GLD.US"]:
        store(tmp_path, "etf", symbol, history())
    rows = report.build(NOW, tmp_path, prices={})["groups"]
    assert rows["cn_gold"]["20"]["members"] == gold
    assert rows["cn_gold"]["currency"] == "CNY"
    assert rows["bullion"]["20"]["members"] == ["GLD.US"]
    assert rows["bullion"]["currency"] == "USD"
    assert rows["cgb10"]["20"]["members"] == ["511260.SH"]
    assert rows["cgb10"]["quote"] == {"source": "511260.SH", "status": "missing"}
    assert rows["tips"]["sources"]["TIP.US"]["status"] == "quote_only"
    assert ("etf", "TIP.US") not in report.inputs("us")


def test_failures_say_where_nav_stopped_and_why(tmp_path, calendar):
    frame = history()
    frame.loc[DAYS[-1], "nav"] = float("nan")
    for symbol in ("510300.SH", "510310.SH"):
        store(tmp_path, "etf", symbol, frame)
    token = "TUSHARE_TOKEN is not set"
    failed = {
        "nav/510300.SH": token,
        "nav/510310.SH": token,
        "etf/159919.SZ": "SZSE 159919: rows for another fund or day",
        "tushare/cpi_yoy": token,  # not an input of this panel
    }
    packet = report.build(NOW, tmp_path, prices={}, failed=failed)
    assert packet["failed"] == list(failed) and packet["failed_reasons"] == failed
    assert (
        "未更新：2 只 ETF 净值停在 2026-12-22，之后的份额变化未计入（TUSHARE_TOKEN is not set）；"
        "159919.SZ 份额（SZSE 159919: rows for another fund or day）。"
    ) in report.render(packet)


def test_star_marks_an_amount_that_rests_on_one_day(tmp_path, calendar):
    steady, jump = history(), history()
    jump["shares"] = [*range(100, 124), 223]  # the last day brings 100 of 119 units
    steady["nav"] = jump["nav"] = 2e8
    store(tmp_path, "etf", "XLK.US", steady)
    store(tmp_path, "etf", "XLF.US", jump)
    packet = report.build(NOW, tmp_path, prices={})
    assert not packet["groups"]["financials"]["20"]["flips"]
    text = report.render(packet, compact=True)
    assert "|科技|—|缺数据|—|+10.0|+40.0|+19.2%|" in text
    assert "|金融|—|缺数据|—|+208.0|+238.0＊|+114.4%|12-23 +200.0|1/1|" in text


def test_exchange_refresh_without_client_keeps_only_identical_disclosures(
    tmp_path, monkeypatch
):
    class FixedTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)

    monkeypatch.setattr(etf, "datetime", FixedTime)
    raw = history()
    raw["split"] = cn_etf.split_flags(raw)
    store(tmp_path, "etf", "510300.SH", raw)
    incoming = raw.reset_index()
    incoming["nav"] = float("nan")
    incoming.loc[10, "shares"] += 1
    incoming.attrs["source"] = "exchange"
    monkeypatch.setattr(cn_etf, "nav_client", lambda: None)
    monkeypatch.setattr(cn_etf, "fetch_cn", lambda *a, **kw: {"510300.SH": incoming})
    assert etf.update_cn(tmp_path / "macro", {"510300.SH"}) == {
        "nav/510300.SH": "TUSHARE_TOKEN is not set"
    }
    versions = macro.vintages(tmp_path / "macro/etf/510300.SH")
    assert len(versions) == 2
    assert macro.read_vintage(versions[0]).nav.notna().all()
    new = macro.read_vintage(versions[1])
    assert new.nav.isna().sum() == 1 and pd.isna(new.nav.iloc[10])


def test_exchange_refresh_reports_why_a_fund_or_the_batch_failed(tmp_path, monkeypatch):
    frame = history().reset_index().assign(shares=-1.0)
    frame.attrs["source"] = "exchange"

    def fetch(codes, end, *, client, errors):
        errors["159919.SZ"] = "SZSE 159919: rows for another fund or day"
        return {"510300.SH": frame}

    codes = {"510300.SH", "159919.SZ"}
    monkeypatch.setattr(cn_etf, "nav_client", lambda: None)
    monkeypatch.setattr(cn_etf, "fetch_cn", fetch)
    assert etf.update_cn(tmp_path, codes) == {
        "etf/510300.SH": "no valid ETF shares",
        "etf/159919.SZ": "SZSE 159919: rows for another fund or day",
    }
    monkeypatch.setattr(
        cn_etf, "nav_client", Mock(side_effect=RuntimeError("no calendar"))
    )
    assert etf.update_cn(tmp_path, codes) == dict.fromkeys(
        ("etf/159919.SZ", "etf/510300.SH"), "no calendar"
    )


def test_exchange_refresh_names_weaker_columns_beside_a_failed_nav(tmp_path, monkeypatch):
    raw = history().assign(aum=lambda f: f.shares * f.nav)
    raw["split"] = cn_etf.split_flags(raw)
    store(tmp_path, "etf", "510300.SH", raw)
    # Revised net asset values, so the stored fund sizes do not fit them any more.
    incoming = raw.reset_index().assign(aum=float("nan"))
    incoming["nav"] = incoming["nav"] * 1.01
    incoming.attrs.update(source="exchange", nav_error="tushare: HTTP 503")
    monkeypatch.setattr(cn_etf, "nav_client", lambda: None)
    monkeypatch.setattr(cn_etf, "fetch_cn", lambda *a, **kw: {"510300.SH": incoming})
    lost = []
    failed = etf.update_cn(tmp_path / "macro", {"510300.SH"}, lost)
    assert failed == {"nav/510300.SH": "tushare: HTTP 503"} and lost == ["etf/510300.SH"]
    # The same table again is no worse than the last one.
    lost.clear()
    etf.update_cn(tmp_path / "macro", {"510300.SH"}, lost)
    assert not lost


def test_quote_and_tic_survive_failed_fetch_without_leaking_local_labels(
    tmp_path, calendar
):
    store(
        tmp_path,
        "csindex",
        "H20269",
        history()[["nav"]].rename(columns={"nav": "close"}),
    )
    store(
        tmp_path,
        "tic_inflow",
        "us_securities",
        pd.DataFrame(
            {"total_net": [1.0]}, index=pd.DatetimeIndex(["2026-09-01"], name="date")
        ),
    )
    packet = report.build(
        NOW,
        tmp_path,
        prices={"SAMPLE.US": {"name": "hidden-local-label"}},
        failed=("csindex/H20269", "tic_inflow/us_securities"),
    )
    group = packet["groups"]["cn_div_low"]
    assert group["quote"]["refresh_failed"] and group["quote"]["twenty"] == 0
    assert group["method_change"] == "2026-12-14"
    assert "编制调整日" in report.render(packet)
    assert "hidden-local-label" not in json.dumps(packet)
    tic = packet["channels"]["外资净买美国长期证券"]
    assert tic["value"] == 1 and tic["refresh_failed"] and tic["status"] == "ok"


def test_comparisons_require_same_dates_and_company_has_no_issuance(tmp_path, calendar):
    q = {"day": "2026-12-23", "twenty": 0.1, "twenty_start": str(DAYS[-21].date())}
    prices = {
        "SPY.US": q,
        "VOO.US": dict(q, twenty=0.098),
        "QQQ.US": dict(q, twenty_start="2026-11-01"),
        flows.BRK: dict(q, twenty=0.15),
    }
    packet = report.build(NOW, tmp_path, prices=prices)
    text = report.render(packet, compact=True)
    assert "回报差（百分点）：伯克希尔 B 相对 标普500 +5.00。" in text
    assert "VOO.US" in report.render(packet) and "VOO.US" not in text
    for rendered in (text, report.render(packet)):
        missing = next(line for line in rendered.splitlines() if "尚未取得行情" in line)
        for key in ("hsi", "hstech", "hk_div"):
            group = packet["groups"][key]
            assert f"{group['name']}（{group['expected'][0]}）" in missing
            assert group["quote"]["status"] == "missing"
    assert "20" not in packet["groups"]["berkshire"]
    assert packet["groups"]["sp500"]["other_quotes"]["VOO.US"]["twenty"] == 0.098
    assert report.covered_benchmarks(packet) == ["benchmark:sp500"]
    assert "ndx/sp500" not in packet["comparisons"]
    assert packet["comparisons"]["berkshire/sp500"]["twenty"] == pytest.approx(5)
    prices[flows.BRK] = dict(q, day="2026-12-24")
    assert (
        "berkshire/sp500"
        not in report.build(NOW, tmp_path, prices=prices)["comparisons"]
    )


def test_distance_from_the_252_day_high(tmp_path, monkeypatch):
    days = pd.bdate_range(end="2026-12-23", periods=300)
    monkeypatch.setattr(pit, "sessions", lambda market, *, root: days)
    closes = pd.Series(100.0, index=days.rename("date"))
    closes.iloc[10], closes.iloc[100] = 400, 200  # the first is older than 252 sessions
    store(tmp_path, "csindex", "H00300", closes.to_frame("close"))
    store(tmp_path, "csindex", "H00905", closes.iloc[-251:].to_frame("close"))
    quotes = pd.DataFrame({"symbol": "XLK.US", "adjusted": closes.to_numpy()})
    monkeypatch.setattr(pit, "watch_prices", lambda *args, **kwargs: quotes)
    q = {"day": "2026-12-23", "twenty": 0.1, "twenty_start": str(days[-21].date())}
    packet = report.build(NOW, tmp_path, prices={"XLK.US": q})
    groups = packet["groups"]
    assert groups["csi300"]["quote"]["from_high"] == -0.5
    assert groups["csi500"]["quote"]["from_high"] is None
    assert groups["technology"]["quote"]["from_high"] == -0.5
    assert "|科技|—|+10.0%|-50.0%|" in report.render(packet)


def test_channels_sum_flows_and_scale_positions_by_open_interest(tmp_path):
    daily = pd.DataFrame({"value": range(1, 26)}, index=DAYS.rename("date"))
    store(tmp_path, "eastmoney_hsgt", "southbound_net", daily * 100.0)
    store(tmp_path, "tushare", "margin_rzye", daily * 1e8)
    weeks = pd.DatetimeIndex(["2026-12-16", "2026-12-21"], name="date")
    contracts = {"mm_long": [30.0, 10.0], "mm_short": [10.0, 30.0], "oi": [100.0, 50.0]}
    store(tmp_path, "cftc_disagg", "gold", pd.DataFrame(contracts, index=weeks))
    months = pd.DatetimeIndex(["2026-09-01", "2026-10-01"], name="date")
    flow = pd.DataFrame({"total_net": [100.0, -200.0]}, index=months)
    store(tmp_path, "tic_bills", "us_bills", flow)
    packet = report.build(NOW, tmp_path, prices={})
    south = packet["channels"]["南向当日净买入"]
    assert south["windows"]["5"] == {"start": "2026-12-17", "sum": 11500}
    margin = packet["channels"]["沪深融资余额"]
    assert margin["windows"]["20"] == {"start": "2026-11-25", "change": 4}
    gold = packet["channels"]["黄金 管理基金净多仓"]
    assert (gold["value"], gold["oi_share"], gold["prior_oi_share"]) == (-20, -0.4, 0.2)
    text = report.render(packet, compact=True)
    assert "（亿港元）|2026-12-23|+25.0（5 日合计 +115.0，20 日合计 +310.0）|" in text
    assert "（亿元）|2026-12-23|25（5 日 +25.0%，20 日 +400.0%）|" in text
    assert "（占持仓量）|2026-12-21|黄金 -40.0%（前期 +20.0%）；白银 缺数据；" in text
    assert "（亿美元）|2026-10|-2.0（前期 +1.0）|" in text
    # An older snapshot still renders, in contracts.
    for row in packet["channels"].values():
        row.pop("oi_share", None)
        row.pop("windows", None)
    text = report.render(packet, compact=True)
    assert "（手）|2026-12-21|黄金 -20；" in text and "+25.0（前期 +24.0）" in text


def test_a_calendar_that_ran_out_is_named(tmp_path, monkeypatch):
    days = pd.bdate_range(end="2026-12-23", periods=25)
    ends = {"cn": "2026-12-22", "us": "2026-12-23"}
    monkeypatch.setattr(
        pit,
        "sessions",
        lambda market, *, root: days[days <= ends.get(market, "2026-12-23")],
    )
    closes = pd.Series(100.0, index=days.rename("date"))
    store(tmp_path, "csindex", "H00300", closes.to_frame("close"))
    store(tmp_path, "etf", "510300.SH", history())
    store(tmp_path, "etf", "SPY.US", history())
    packet = report.build(NOW, tmp_path, prices={})
    json.dumps(packet, allow_nan=False)
    assert packet["calendars"].items() >= ends.items()
    row = packet["groups"]["csi300"]
    # The index did close that day. Only the local calendar cannot place it.
    assert row["quote"]["status"] == "calendar" and "week" not in row["quote"]
    assert row["sources"]["510300.SH"]["status"] == "calendar"
    text = report.render(packet, compact=True)
    note = "A 股交易日历只到 2026-12-22，此后的报价和份额无法核对窗口，需更新日历。"
    assert note in text and "缺交易日历" in text
    assert report.calendar_notes(packet) == {"cn": note}  # the US one covers its last session
    # The US calendar ending before a holiday matters only once a product waits for it.
    ends["us"] = "2026-12-22"
    us = report.calendar_notes(report.build(NOW, tmp_path, prices={}))["us"]
    assert us.startswith("美股交易日历只到 2026-12-22") and "随美股行情一起更新" in us
    monkeypatch.setattr(pit, "sessions", Mock(side_effect=FileNotFoundError))
    missing = report.calendar_notes(report.build(NOW, tmp_path, prices={}))
    assert missing["cn"].startswith("A 股交易日历缺失")
    assert not report.calendar_notes({"as_of": NOW.isoformat(), "groups": {}})  # older


def test_a_missing_calendar_vouches_for_no_window(tmp_path, monkeypatch):
    days = pd.bdate_range(end="2026-12-23", periods=25)
    monkeypatch.setattr(pit, "sessions", Mock(side_effect=FileNotFoundError))
    closes = pd.Series(range(100, 125), index=days.rename("date"), dtype=float)
    store(tmp_path, "csindex", "H00300", closes.to_frame("close"))
    row = {"day": "2026-12-23", "clean": "2026-12-24T00:00:00+00:00", "week": 0.2, "twenty": 0.3}
    row |= {"week_start": "2026-12-16", "twenty_start": "2026-11-25"}
    packet = report.build(NOW, tmp_path, prices={"SPY.US": row})
    for key in ("csi300", "sp500"):
        quote = packet["groups"][key]["quote"]
        # The last close stands. How many sessions a return spans cannot be told.
        assert (quote["status"], quote["day"]) == ("calendar", "2026-12-23")
        assert not {"week", "week_start", "twenty", "twenty_start"} & set(quote)
        assert f"benchmark:{key}" not in report.covered_benchmarks(packet)
    s = {"instruments": {}, "prices": {}, "monthly": False, "quarterly": False}
    agenda = reviews.agenda(s | {"market_flows": packet}, {}, [], NOW)
    assert not agenda["alerts"]
    assert set(report.calendar_notes(packet)) == {"cn", "us"}


def test_shanghai_holiday_counts_closed_sessions():
    sessions = pd.DatetimeIndex(["2025-09-30", "2025-10-09"])
    assert not flows._stale(date(2025, 9, 30), date(2025, 10, 8), sessions)
    assert flows._stale(date(2025, 9, 30), date(2025, 10, 29), sessions)


def test_change_distinguishes_revision_sample_turn_and_unstable_direction():
    old = {
        "net": 1,
        "intensity": 0.01,
        "end": "2026-12-20",
        "members": ["a"],
        "flips": False,
        "excluding_largest": 0.5,
    }
    new = dict(old, net=-2, intensity=-0.02, end="2026-12-21", excluding_largest=-1)
    assert not report._change(old, old)
    assert "转负" in report._change(old, new)
    assert not report._change(old, dict(new, flips=True))
    assert "修订" in report._change(old, dict(new, end=old["end"]))
    assert "暂停" in report._change(old, {})
    assert "强度" in report._change(old, dict(new, net=4, intensity=0.04))


def test_change_repeats_the_one_day_warning_of_the_table():
    old = {
        "net": 10.0,
        "intensity": 0.01,
        "end": "2026-12-20",
        "members": ["a"],
        "flips": False,
        "excluding_largest": 5.0,
    }
    # One day supplied 80% of the net amount, exactly where the table puts its star.
    single = dict(
        old, net=-10.0, intensity=-0.03, end="2026-12-21", excluding_largest=-2.0
    )
    warning = "，但集中于一日，不作方向判断"
    assert report._change(old, single) == "20 日净额转负" + warning
    spread = dict(single, excluding_largest=-2.1)
    assert report._change(old, spread) == "20 日净额转负"
    # The earlier window counts as well: its direction is what the turn is measured from.
    assert report._change(dict(single, end="2026-12-19"), old).endswith(warning)
    stronger = dict(single, net=10.0, intensity=0.04, excluding_largest=1.0)
    assert (
        report._change(old, stronger)
        == "20 日净创设强度变化 +3.00 个百分点" + warning
    )
    # Neither a revision nor a different sample claims a direction.
    assert warning not in report._change(old, dict(single, end=old["end"]))
    assert warning not in report._change(old, dict(single, members=["b"]))


def test_ici_is_not_available_before_its_vintage_or_publication(tmp_path):
    rows = pd.DataFrame(
        {
            "mutual": [-4.0],
            "issuance": [3.0],
            "published": [date(2026, 12, 25).toordinal()],
        },
        index=pd.DatetimeIndex(["2026-12-16"], name="date"),
    )
    store(tmp_path, "ici", "combined", rows)
    assert flows._ici(NOW, tmp_path)["status"] == "missing"
    assert flows._ici(NOW + timedelta(days=1), tmp_path)["combined"] == -1
    assert flows._ici(NOW + timedelta(days=15), tmp_path)["status"] == "stale"
    with pytest.raises(ValueError):
        etf.record_ici(tmp_path, "2020-01-01", "2019-01-01", 1.0, 1.0)


def test_public_preview_empty_root_does_not_write_or_fetch(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path / "missing"
    monkeypatch.setattr(sys, "argv", ["preview", "--root", str(root), "--json"])
    assert report.main() == 0
    packet = json.loads(capsys.readouterr().out)
    assert not root.exists() and not packet["changes"]
    assert "缺数据" in report.render(packet)
    assert not macro.plan(report.inputs())[1]


def test_weekly_appendices_share_cutoff_and_do_not_change_votes(tmp_path):
    out = tmp_path / "public"
    args = [
        "--asof",
        "2025-01-01",
        "--root",
        str(tmp_path),
        "--out",
        str(out),
        "--regions",
        "us",
    ]
    assert macro_position.main(args) == 0
    original = json.loads(macro_position.latest(out).json.read_text())
    assert macro_position.main([*args, "--flows"]) == 0
    data = json.loads(macro_position.latest(out).json.read_text())
    assert "market_flows" not in original and "macro_watch" not in original
    assert data["pillars"] == original["pillars"]
    assert (
        data["market_flows"]["as_of"][:10]
        == data["macro_watch"]["as_of"]
        == "2025-01-01"
    )


def test_benchmark_review_replaces_duplicate_product_alerts_and_generic_brk_dcf(
    tmp_path,
):
    reg = instruments.resolve({})
    packet = report.build(NOW, tmp_path, prices={})
    packet["groups"]["sp500"]["quote"] = {"day": "2026-12-23", "week": -0.08}
    s = {
        "market_flows": packet,
        "instruments": reg,
        "monthly": False,
        "quarterly": False,
        "macro": {monitor.BILL.key: {"value": 4.0, "stale": False}},
        "prices": {
            symbol: {"day": "2026-12-23", "week": -0.08, "drawdown": -0.40}
            for symbol in ["SPY.US", "VOO.US"]
        },
        "commodities": {"report": {}, "stocks": {}},
    }
    agenda = reviews.agenda(s, {}, [], NOW, catalog=subjects.catalog(reg))
    assert list(agenda["alerts"]) == ["benchmark:sp500"]
    assert agenda["routine"]["基金基准"].count("benchmark:sp500") == 1
    s["prices"][flows.BRK] = {
        "statement": {
            "period": "2026-09",
            "available": "2026-11",
            "currency": "USD",
            "vintage": "test",
            "fcf_yield": 0.03,
        },
        "currency": "USD",
        "stale": False,
        "price": 100,
    }
    text = "\n".join(long_term.companies(s))
    assert "分部" in text and "|BRK-B.US|5|" not in text
    assert "不适用" in text and "3.00%" not in text
    s["prices"]["BANK.US"] = dict(s["prices"][flows.BRK])
    assert "|BANK.US|5|" in "\n".join(long_term.companies(s))
    s["instruments"]["sec:BANK.US"] = {"industry": "银行"}
    assert "|BANK.US|5|" not in "\n".join(long_term.companies(s))


def test_weekly_fetch_shares_one_plan_and_checks_official_once(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(macro, "run_plan", lambda root, plan: calls.append(plan) or [])
    monkeypatch.setattr(
        etf, "update_cn", lambda root, symbols, lost=None: calls.append(symbols) or []
    )
    monkeypatch.setattr(
        macro_position.china_macro,
        "refresh_due",
        lambda root: calls.append(root) or ["cn_official"],
    )
    result = macro_position.fetch(["us"], tmp_path, flows=True)
    plan, symbols, root = calls
    assert root == tmp_path and symbols == instruments.fund_symbols()
    assert plan["etf"].count("SPY.US") == 1
    assert frozenset(plan["etf"]) == report.ISSUER_FUNDS
    assert plan["fred"].count("DGS10") == 1
    # The vendor copies the bulletins are checked against have no other download.
    assert all(r.series in plan[r.source] for _, _, r, _ in macro_position.china_macro.official.PAIRS)
    assert [r["source"] for r in result if not r["ok"]] == ["cn_official"]


def test_ici_revision_preserves_original_and_publication_order(tmp_path):
    folder = tmp_path / "macro"
    week = "2020-05-13"
    published = "2020-05-20"
    etf.record_ici(folder, week, published, -2, 3)
    assert not etf.record_ici(folder, week, published, -2, 3)["written"]
    with pytest.raises(ValueError, match="older"):
        etf.record_ici(folder, week, "2020-05-19", 1, 2)
    assert len(macro.vintages(folder / "ici" / "combined")) == 1
