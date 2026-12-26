"""What the head of the weekly brief says about this run. Synthetic data, fake downloads."""

from __future__ import annotations

import json
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from finqc.ai.briefs import long_term, updates
from finqc.features import instruments, monitor, pit
from finqc.ingest import etf, macro
from finqc.ingest.china import storage
from finqc.research import archive
from finqc.research.archive import LOCAL

SATURDAY = datetime(2026, 12, 26, 10, tzinfo=LOCAL)
DONE = "ran;us update=ok;us quality=ok;us clean=ok;hk update=failed;cn update=ok;cn quality=ok"


@pytest.fixture
def calendars(monkeypatch):
    """Mainland sessions run through the year, the US ones only as far as the last update."""
    ends = {"cn": "2026-12-31", "us": "2026-12-23"}

    def sessions(market, *, root):
        if market not in ends:
            raise ValueError(f"unknown market: {market}")
        return pd.bdate_range("2026-01-05", ends[market])

    monkeypatch.setattr(pit, "sessions", sessions)
    return ends


def quotes(**days: str | None) -> dict:
    return {
        s.replace("_", "."): {"name": s} | ({"day": day} if day else {})
        for s, day in days.items()
    }


@pytest.mark.parametrize(
    ("detail", "kind"),
    [
        ("api.example.org: HTTP 503 from api.example.org", "retry"),
        ("HTTPError HTTP Error 502: Bad Gateway", "retry"),
        ("x: HTTP 429 after 3 attempts", "retry"),
        ("x: HTTPSConnectionPool(host='x'): Read timed out.", "retry"),
        ("x failed earlier in this run; skipped", "retry"),
        ("403 Client Error: Forbidden for url: https://x/connection", "refused"),
        ("HTTPError HTTP Error 404: Not Found", "refused"),
        ("ends 2026-11-26 where the last vintage ends 2026-11-27", "rejected"),
        ("no values in cn2y", "rejected"),
        ("ValueError mof_debt 2026-11 返回旧稿或字段缺失，保留原版本", "rejected"),
        ("no registered source", "source"),
        ("unexpected FRED columns: ['a']", "other"),
        ("KeyError 'data'", "other"),
        ("", "other"),
    ],
)
def test_errors_sort_into_retry_and_repair(detail, kind):
    assert updates.fault(detail) == kind


def test_a_missing_credential_is_claimed_only_when_it_is_missing(monkeypatch):
    texts = (
        "TUSHARE_TOKEN is not set",
        "required Tushare credential is absent: TUSHARE_TOKEN",
    )
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    assert {updates.fault(t) for t in texts} == {"credential"}
    monkeypatch.setenv("TUSHARE_TOKEN", "demo")
    assert "credential" not in {updates.fault(t) for t in texts}
    # A refusal by the vendor is not a missing variable either.
    monkeypatch.delenv("TUSHARE_TOKEN")
    assert updates.fault("tushare cn_cpi: permission denied") == "other"


def test_market_lines_say_what_ran_and_how_far_quotes_reach(tmp_path, calendars):
    funds = instruments.fund_symbols()
    assert "510300.SH" in funds
    prices = quotes(
        A_SH="2026-12-23", B_SZ="2026-12-21", C_SZ=None, X_US="2026-12-23"
    )
    prices |= quotes(D_HK="2026-12-24") | {"510300.SH": {"name": "没有行情库报价"}}
    states = updates.markets(prices, SATURDAY, tmp_path, DONE)
    cn, hk, us = updates.market_lines(states)
    # The step after the last logged one never came.
    assert cn == (
        "- A 股更新没有走完，沿用上次清洗后的数据。报价截至 2026-12-23，"
        "其后缺 2 个已收盘的交易日。共 3 只标的，其中 1 只没有报价，1 只停在更早日期。"
    )
    assert hk == (
        "- 港股更新中断在下载，沿用上次清洗后的数据。报价截至 2026-12-24，"
        "其后最多缺 1 个交易日（没有本地交易日历，按工作日估计）。"
    )
    # Christmas is still inside the estimate, hence "at most".
    assert us == (
        "- 美股已更新。报价截至 2026-12-23，"
        "其后最多缺 2 个交易日（本地交易日历只到 2026-12-23，按工作日估计）。"
    )
    assert updates.unfinished(states) == ["market/cn", "market/hk"]
    assert states["hk"]["calendar_end"] is None
    json.dumps(states, allow_nan=False)

    report = "skipped INDEXONE_API_KEY"
    states = updates.markets(quotes(A_SH="2026-12-25"), SATURDAY, tmp_path, report)
    cn, hk, us = updates.market_lines(states)
    assert cn == (
        "- A 股没有更新，环境变量 INDEXONE_API_KEY 不存在或为空。"
        "报价截至 2026-12-25，已含最近的收盘日。"
    )
    assert "本期没有需要报价的标的" in hk and "TUSHARE_TOKEN" not in hk + us
    assert len(updates.unfinished(states)) == 3
    # Run by hand, the markets were never asked for: a fact, not a failure.
    for nothing in ("", "none"):
        states = updates.markets(quotes(A_SH=None), SATURDAY, tmp_path, nothing)
        assert not updates.unfinished(states)
        line = updates.market_lines(states)[0]
        assert line == "- A 股本次未安排更新。没有可用报价。"


def test_missed_sessions_stop_being_exact_where_the_calendar_ends(tmp_path, calendars):
    when = datetime(2027, 1, 9, 10, tzinfo=LOCAL)
    state = updates.markets(quotes(A_SH="2026-12-25"), when, tmp_path, "none")["cn"]
    # Four sessions to 12-31, then six weekdays to 01-08 that may include a holiday.
    assert state["missed"] == 4 + 6 and state["estimated"]
    assert state["calendar_end"] == "2026-12-31"
    calendars["cn"] = "2027-12-31"
    state = updates.markets(quotes(A_SH="2026-12-25"), when, tmp_path, "none")["cn"]
    assert state["missed"] == 10 and not state["estimated"]
    # Hong Kong counts the same way wherever a calendar is available.
    calendars["hk"] = "2027-12-31"
    state = updates.markets(quotes(A_HK="2027-01-07"), when, tmp_path, "none")["hk"]
    assert state["missed"] == 1 and not state["estimated"]


@pytest.mark.parametrize(
    ("before", "after", "weeks"),
    [
        ("2026-12-20", "2026-12-26", 0),  # Sunday, then the Saturday after
        ("2026-12-19", "2026-12-26", 0),
        ("2026-12-12", "2026-12-26", 1),
        ("2026-12-26", "2027-01-09", 1),
        ("2026-12-26", "2026-12-26", 0),
    ],
)
def test_whole_weeks_without_a_packet(before, after, weeks):
    day = date.fromisoformat(after)
    assert updates.skipped_weeks({"as_of": before}, day) == weeks
    assert not updates.skipped_weeks({}, day)


def test_fault_lines_group_by_remedy_and_name_repeats():
    faults = {"fred/A": "retry", "fred/B": "retry", "shfe/weekly": "other"}
    old = {"fetch_failed": ["fred/B", "shfe/weekly", "market/us"]}
    assert updates.fault_lines(faults, ["csindex/000300"], old) == [
        "- 刷新失败 3 项，保留旧版本或空值。",
        "  - 网络或服务器故障，可以重试：fred/A、fred/B。上期 fred/B 也没有更新。",
        "  - 解析失败或其他错误，核对来源格式和抓取程序：shfe/weekly。上期都没有更新。",
        "- 已更新，但有列比上一版少：csindex/000300。",
    ]
    assert updates.fault_lines({}, [], old) == []


def test_refresh_keeps_the_kind_and_drops_the_text(monkeypatch):
    results = [
        {"ok": True, "source": "fred", "series": "A"},
        {"ok": True, "source": "csindex", "series": "000300", "lost": ["pe"]},
        {"ok": False, "source": "fred", "series": "B", "error": "x: HTTP 503 SECRET"},
    ]
    monkeypatch.setattr(macro, "run_plan", lambda root, planned: results)
    monkeypatch.setattr(etf, "update_cn", lambda *_: {"etf/1.SZ": "HTTP 404 SECRET"})
    monkeypatch.setattr(macro, "plan", lambda requests: ({}, ["none/such"]))
    assert long_term.refresh(monitor.WEEKLY) == {
        "none/such": "source",
        "etf/1.SZ": "refused",
        "csindex/000300": "lost",
        "fred/B": "retry",
    }


def test_bulletin_reasons_come_from_the_check_record(tmp_path):
    detail = {"mof_debt": "HTTPError HTTP Error 503: x", "safe_fx": "KeyError 'x'"}
    record = {"failures": {k: {"checked": "", "detail": v} for k, v in detail.items()}}
    path = storage.folder(tmp_path) / "checks.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(record))
    keys = ["cn_official/mof_debt", "cn_official/safe_fx"]
    assert list(updates.bulletin_faults(keys, tmp_path).values()) == ["retry", "other"]
    assert updates.bulletin_faults(["cn_official"], tmp_path) == {"cn_official": "other"}


def test_brief_opens_with_the_state_of_the_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    Path(".gitignore").write_text("/data/\n")
    Path("data").mkdir()
    folder = archive.private_dir("research")
    (folder / "universe.private.json").write_text('{"as_of": "2020-01-01"}')
    stamp = datetime.now(LOCAL) + timedelta(seconds=5)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return stamp.astimezone(tz)

    monkeypatch.setattr(long_term, "datetime", Clock)
    monkeypatch.setattr(long_term.credit, "archive", lambda *_: {})
    faults = {"csindex/H00300": "retry", "csindex/000300": "lost"}
    monkeypatch.setattr(long_term, "refresh", lambda specs: faults)
    monkeypatch.setattr(long_term.china_macro, "refresh_due", lambda root: [])
    monkeypatch.setenv(updates.ENV, "skipped TUSHARE_TOKEN")

    def packet(fetch: bool) -> tuple[dict, str]:
        path = long_term.run(fetch, None)
        snapshot = pit.local_record(path.with_name("snapshot.private.json"), stamp)
        return snapshot, path.read_text()

    first, text = packet(True)
    head = text.partition("## 变化与复核")[0]
    assert "- 美股没有更新，环境变量 TUSHARE_TOKEN 不存在或为空" in head
    assert "没有出报告" not in head
    assert "- A 股交易日历缺失" in head and "- 美股交易日历" not in head
    markets = ["market/cn", "market/hk", "market/us"]
    assert first["fetch_failed"] == [*markets, "csindex/H00300"]
    assert first["fetch_errors"] == {"csindex/H00300": "retry"}
    assert first["fetch_lost"] == ["csindex/000300"]
    assert first["market_update"]["us"]["missing_env"] == ["TUSHARE_TOKEN"]
    # The flow panel hears of sources only, with the same reason.
    reason = updates.FAULTS["retry"]
    assert first["market_flows"]["failed_reasons"] == {"csindex/H00300": reason}
    assert "可以重试：csindex/H00300。" in text and "上期" not in text.split("刷新失败")[1][:80]

    stamp += timedelta(days=21)
    monkeypatch.delenv(updates.ENV)
    second, text = packet(False)
    assert second["fetch_failed"] == [] and "刷新失败" not in text
    assert "上次存档后有 2 周没有出报告" in text and "本次未安排更新" in text
