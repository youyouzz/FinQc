"""What this run refreshed: markets, sources and trading calendars, for the head of the brief.

Only observed facts. A missing credential is named when the variable is absent from the
environment. What the job reports is matched against known names and never repeated as it is."""

from __future__ import annotations

import os
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from finqc.features import instruments, pit
from finqc.ingest import macro
from finqc.ingest.china import storage
from finqc.ingest.faults import CREDENTIALS, fault

#: Set by jobs/long_term.sh on every path: ``none`` (markets were not asked for),
#: ``skipped <variables>`` or ``ran;<step>=ok|failed;fetch <source>/<series>=<kind>;...`` with
#: the steps of jobs/daily.sh and the series its macro step could not refresh.
ENV = "FINQC_MARKET_UPDATE"
MARKETS = {"cn": "A 股", "hk": "港股", "us": "美股"}
STEPS = {"update": "下载", "quality": "质量检查", "clean": "清洗"}
#: Steps outside the markets, and what stays as it was when they fail.
JOBS = {
    "us fundamentals": "美股财报更新失败，沿用旧版本",
    "macro update": "宏观日更没有走完，只在日更里抓取的来源沿用旧版本",
}

#: Why a source kept its old version, in the order shown: what to retry, then what to look into.
FAULTS = {
    "retry": "网络或服务器故障，可以重试",
    "credential": "环境变量不存在或为空",
    "refused": "服务器拒绝请求，核对地址和访问权限",
    "rejected": "新数据没有通过入库检查，核对来源",
    "source": "没有登记来源",
    "other": "解析失败或其他错误，核对来源格式和抓取程序",
    "unknown": "没有记录原因，单独运行该来源查看",
}


def bulletin_faults(keys: list[str], root: Path) -> dict[str, str]:
    """`china_macro.refresh_due` returns keys alone; the reasons are in its check record.

    That record can be the very thing that failed, so nothing about it may stop the brief."""
    try:
        failures = storage.check_state(root)["failures"]
    except (OSError, ValueError, KeyError, TypeError):
        failures = None
    result = {}
    for key in keys:
        try:
            result[key] = fault(failures[key.partition("/")[2]]["detail"])
        except (KeyError, TypeError):
            result[key] = "unknown"
    return result


def _parts(report: str) -> tuple[str, dict[str, str]]:
    """The head of the job's report and its ``<name>=<result>`` parts. Others are left out."""
    head, *rows = report.split(";")
    pairs = (row.rpartition("=") for row in rows)
    return head.strip() or "none", {name: value for name, _, value in pairs if name}


def _state(market: str, report: str) -> dict:
    """What the job did for one market. A failed step leaves the earlier clean data in place.

    Anything the report does not state in the known form is an update that did not finish."""
    head, results = _parts(report)
    if head == "none":
        return {"status": "none"}
    if head.startswith("skipped "):
        named = head.split()
        missing = [n for n in CREDENTIALS if n in named and not os.environ.get(n)]
        if missing:
            return {"status": "skipped", "missing_env": missing}
    if head == "ran":
        for step in STEPS:
            if results.get(f"{market} {step}") == "failed":
                return {"status": "failed", "step": step}
        if results.get(f"{market} clean") == "ok":
            return {"status": "ok"}
    return {"status": "unfinished"}


def job_faults(report: str) -> dict[str, str]:
    """The series the daily macro step could not refresh, or stored with a weaker column."""
    head, results = _parts(report)
    found = {}
    for name, kind in results.items() if head == "ran" else ():
        step, _, key = name.partition(" ")
        source, _, series = key.partition("/")
        known = source in macro.SOURCES and series in macro.SOURCES[source].series
        if step == "fetch" and known and (kind in FAULTS or kind == "lost"):
            found[key] = kind
    return found


def unretried(report: str, requested: Iterable[tuple[str, str]]) -> dict[str, str]:
    """`job_faults` without the series the brief asks for itself: its own result is newer."""
    again = {f"{source}/{series}" for source, series in requested}
    return {k: v for k, v in job_faults(report).items() if k not in again}


def failed_jobs(report: str) -> list[str]:
    """Failed steps of the daily job that no market and no single series accounts for."""
    head, results = _parts(report)
    failed = [job for job in JOBS if head == "ran" and results.get(job) == "failed"]
    if any(kind != "lost" for kind in job_faults(report).values()):
        failed = [job for job in failed if job != "macro update"]
    return failed


def job_lines(jobs: list[str]) -> list[str]:
    return [f"- {JOBS[job]}。" for job in jobs]


def _missed(market: str, day: date, closed: date, root: Path) -> dict:
    """Sessions closed since `day`. Weekdays stand in where the local calendar does not reach."""
    try:
        calendar = pit.sessions(market, root=root)
    except (FileNotFoundError, ValueError):  # not stored, or a market `pit` has none for
        calendar = pd.DatetimeIndex([])
    last = calendar[-1].date() if len(calendar) else None
    known = (calendar > pd.Timestamp(day)) & (calendar <= pd.Timestamp(closed))
    beyond = pd.bdate_range(max(day, last or day) + timedelta(days=1), closed)
    return {
        "missed": int(known.sum()) + len(beyond),
        "estimated": len(beyond) > 0,
        "calendar_end": last and str(last),
    }


def unquoted(symbols: Iterable[str], flows: dict | None = None) -> set[str]:
    """Registered funds whose missing quote is no gap in this run.

    Mainland funds are followed through their share counts. Hong Kong funds have no quotes until
    their download is switched on. After that the flow panel carries an error for a failed one."""
    failed = {
        row["quote"].get("source")
        for row in (flows or {}).get("groups", {}).values()
        if row["quote"].get("error")
    }
    return {
        s
        for s in instruments.fund_symbols().intersection(symbols)
        if instruments.security_market(s) != "us" and s not in failed
    }


def markets(
    prices: dict, when: datetime, root: Path, report: str, flows: dict | None = None
) -> dict[str, dict]:
    """Per market: what the job did, and how far the quotes used in this packet reach."""
    quiet = unquoted(prices, flows)
    result = {}
    for market in MARKETS:
        closed = pit.closed_day(market, when)
        mine = {
            symbol: row
            for symbol, row in prices.items()
            if instruments.security_market(symbol) == market
        }
        rows = [row for symbol, row in mine.items() if "day" in row or symbol not in quiet]
        days = [row["day"] for row in rows if "day" in row]
        state = _state(market, report)
        state |= {"closed": str(closed), "expected": len(rows), "quoted": len(days)}
        if market == "hk":
            state["unserved"] = len(mine) - len(rows)
        if days:
            latest = max(days)
            state |= {"day": latest, "behind": sum(d < latest for d in days)}
            state |= _missed(market, date.fromisoformat(latest), closed, root)
        result[market] = state
    return result


def unfinished(states: dict[str, dict]) -> list[str]:
    """Markets the job was asked to update and did not."""
    return [
        f"market/{m}" for m, s in states.items() if s["status"] not in ("none", "ok")
    ]


def _did(state: dict) -> str:
    # Cleaned data that is out of date or damaged gives no quote at all.
    kept = "，沿用上次清洗后的数据" if "day" in state else ""
    if state["status"] == "skipped":
        names = "、".join(state["missing_env"])
        return f"没有更新，环境变量 {names} 不存在或为空"
    if state["status"] == "failed":
        return f"更新中断在{STEPS[state['step']]}{kept}"
    return {
        "none": "本次未安排更新",
        "ok": "已更新",
        "unfinished": f"更新没有走完{kept}",
    }[state["status"]]


def _reach(state: dict) -> str:
    waiting = f"{n} 只港股基金暂无行情" if (n := state.get("unserved")) else ""
    if "day" not in state and not state["expected"]:
        return waiting or "本期没有需要报价的标的"
    text = _quoted(state)
    return f"{text}。另有 {waiting}" if waiting else text


def _quoted(state: dict) -> str:
    if "day" not in state:
        return "没有可用报价"
    text = f"报价截至 {state['day']}"
    if state["estimated"]:
        end = state["calendar_end"]
        known = f"本地交易日历只到 {end}" if end else "没有本地交易日历"
        text += f"，其后最多缺 {state['missed']} 个交易日（{known}，按工作日估计）"
    elif state["missed"]:
        text += f"，其后缺 {state['missed']} 个已收盘的交易日"
    else:
        text += "，已含最近的收盘日"
    gaps = []
    if absent := state["expected"] - state["quoted"]:
        gaps.append(f"{absent} 只没有报价")
    if state["behind"]:
        gaps.append(f"{state['behind']} 只停在更早日期")
    total = f"。共 {state['expected']} 只标的"
    return text + (f"{total}，其中 " + "，".join(gaps) if gaps else "")


def market_lines(states: dict[str, dict]) -> list[str]:
    return [f"- {MARKETS[m]}{_did(s)}。{_reach(s)}。" for m, s in states.items()]


def skipped_weeks(old: dict, when: date) -> int:
    """Whole calendar weeks without a packet since the previous one."""
    if not old.get("as_of"):
        return 0
    before = date.fromisoformat(old["as_of"])
    weeks = [d - timedelta(days=d.weekday()) for d in (before, when)]
    return max((weeks[1] - weeks[0]).days // 7 - 1, 0)


def fault_lines(faults: dict[str, str], lost: list[str], old: dict) -> list[str]:
    """Failed sources by what to do about them. `old` is the previous packet."""
    lines = []
    earlier = set(old.get("fetch_failed", []))
    if faults:
        lines.append(f"- 刷新失败 {len(faults)} 项，保留旧版本或空值。")
    for kind, text in FAULTS.items():
        keys = [k for k, v in faults.items() if v == kind]
        if not keys:
            continue
        again = [k for k in keys if k in earlier]
        line = f"  - {text}：{'、'.join(keys)}。"
        if again:
            same = "都" if len(again) == len(keys) else f" {'、'.join(again)} 也"
            line += f"上期{same}没有更新。"
        lines.append(line)
    if lost:
        lines.append(f"- 已更新，但有列比上一版少：{'、'.join(lost)}。")
    return lines
