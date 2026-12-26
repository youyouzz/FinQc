"""What this run refreshed: markets, sources and trading calendars, for the head of the brief.

Only observed facts. A missing credential is named when the variable is absent from the
environment; the text of an exception is sorted into a kind and never stored or shown."""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from finqc.features import instruments, pit
from finqc.ingest.china import storage

#: Set by jobs/long_term.sh on every path: ``none`` (markets were not asked for),
#: ``skipped <variables>`` or ``ran;<step>=ok|failed;...`` with the steps of jobs/daily.sh.
ENV = "FINQC_MARKET_UPDATE"
MARKETS = {"cn": "A 股", "hk": "港股", "us": "美股"}
STEPS = {"update": "下载", "quality": "质量检查", "clean": "清洗"}
CREDENTIALS = ("TUSHARE_TOKEN", "INDEXONE_API_KEY")

#: Why a source kept its old version, in the order shown: what to retry, then what to look into.
FAULTS = {
    "retry": "网络或服务器故障，可以重试",
    "credential": "环境变量不存在或为空",
    "refused": "服务器拒绝请求，核对地址和访问权限",
    "rejected": "新数据没有通过入库检查，核对来源",
    "source": "没有登记来源",
    "other": "解析失败或其他错误，核对来源格式和抓取程序",
}
_PATTERNS = {
    "source": r"^no registered source$",
    "rejected": (
        r"last vintage|^no values in |vintage \S+ is older|older ETF observations"
        r"|no valid ETF shares|返回旧稿或字段缺失"
    ),
    "refused": r"HTTP (?:Error )?4(?!29)\d\d|\b4(?!29)\d\d Client Error",
    "retry": (
        r"HTTP (?:Error )?(?:429|5\d\d)|\b(?:429 Client|5\d\d Server) Error"
        r"|failed earlier in this run|time[d ]*-?out|after \d+ attempts|Max retries"
        r"|Connection|RemoteDisconnected|IncompleteRead|URLError|SSLError"
    ),
}


def fault(detail: str) -> str:
    """The kind of a fetch error, from the text the downloader left."""
    if any(name in detail and not os.environ.get(name) for name in CREDENTIALS):
        return "credential"
    for kind, pattern in _PATTERNS.items():
        if re.search(pattern, detail, re.IGNORECASE):
            return kind
    return "other"


def bulletin_faults(keys: list[str], root: Path) -> dict[str, str]:
    """`china_macro.refresh_due` returns keys alone; the reasons are in its check record."""
    failures = storage.check_state(root).get("failures", {})
    return {
        key: fault(failures.get(key.partition("/")[2], {}).get("detail", ""))
        for key in keys
    }


def _state(market: str, report: str) -> dict:
    """What the job did for one market. A failed step leaves the earlier clean data in place."""
    head, *steps = report.split(";")
    status, *missing = head.split()
    if status == "skipped":
        return {"status": "skipped", "missing_env": missing}
    if status != "ran":
        return {"status": "none"}
    results = dict(s.rsplit("=", 1) for s in steps if s.startswith(f"{market} "))
    for step in STEPS:
        if results.get(f"{market} {step}") == "failed":
            return {"status": "failed", "step": step}
    done = results.get(f"{market} clean") == "ok"
    return {"status": "ok" if done else "unfinished"}


def _missed(market: str, day: date, closed: date, root: Path) -> dict:
    """Sessions closed since `day`. Weekdays stand in where the local calendar does not reach."""
    calendar = pd.DatetimeIndex([])
    if market != "hk":  # not stored for research use
        try:
            calendar = pit.sessions(market, root=root)
        except FileNotFoundError:
            pass
    last = calendar[-1].date() if len(calendar) else None
    known = (calendar > pd.Timestamp(day)) & (calendar <= pd.Timestamp(closed))
    beyond = pd.bdate_range(max(day, last or day) + timedelta(days=1), closed)
    return {
        "missed": int(known.sum()) + len(beyond),
        "estimated": len(beyond) > 0,
        "calendar_end": last and str(last),
    }


def markets(prices: dict, when: datetime, root: Path, report: str) -> dict[str, dict]:
    """Per market: what the job did, and how far the quotes used in this packet reach."""
    funds = instruments.fund_symbols()
    result = {}
    for market in MARKETS:
        closed = pit.closed_day(market, when)
        # Mainland funds are followed through their share counts, without stored quotes.
        rows = [
            row
            for symbol, row in prices.items()
            if instruments.security_market(symbol) == market
            and ("day" in row or symbol not in funds)
        ]
        days = [row["day"] for row in rows if "day" in row]
        state = _state(market, report or "none")
        state |= {"closed": str(closed), "expected": len(rows), "quoted": len(days)}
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
    if state["status"] == "skipped":
        names = "、".join(state["missing_env"])
        return f"没有更新，环境变量 {names} 不存在或为空"
    if state["status"] == "failed":
        return f"更新中断在{STEPS[state['step']]}，沿用上次清洗后的数据"
    return {
        "none": "本次未安排更新",
        "ok": "已更新",
        "unfinished": "更新没有走完，沿用上次清洗后的数据",
    }[state["status"]]


def _reach(state: dict) -> str:
    if "day" not in state:
        return "没有可用报价" if state["expected"] else "本期没有需要报价的标的"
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
