"""Is each input as recent as it should be?

The latest session a market should have data for is the last session whose close (plus a short
buffer) has passed: US 16:15 New York, CN 15:05 Shanghai. Exchange calendars come from
`finqc.features.pit.sessions`; past their last date (calendars are downloaded with the market
data and can lag), weekdays stand in for sessions and the result is marked as estimated.

Macro inputs may trail by their publication lag (`pit.LAGS`): FRED posts the next morning,
China Securities Index and Eastmoney publish after the close.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from finqc.features import pit

CLOSES: dict[pit.Market, tuple[str, time]] = {
    "us": ("America/New_York", time(16, 15)),
    "cn": ("Asia/Shanghai", time(15, 5)),
}
MARKET_NAMES = {"us": "美股", "cn": "境内"}


def calendar(
    market: pit.Market, until: date, *, root: Path = pit.DATA
) -> tuple[list[date], date]:
    """Sessions through `until`, extended with weekdays past the calendar's last date.

    Returns the sessions and the calendar's last real date.
    """
    try:
        real = [d.date() for d in pit.sessions(market, root=root)]
    except FileNotFoundError:
        real = []
    end = real[-1] if real else date.min
    days = [d for d in real if d <= until]
    day = max(end, days[-1] if days else date.min)
    if day == date.min:
        day = until - timedelta(days=30)
    while day < until:
        day += timedelta(days=1)
        if day > end and day.weekday() < 5:
            days.append(day)
    return days, end


@dataclass(frozen=True)
class Expected:
    session: date
    estimated: bool  # True when the session lies past the downloaded calendar.


def expected_session(
    market: pit.Market, now: datetime, *, root: Path = pit.DATA
) -> Expected:
    """The latest session of `market` whose close (plus buffer) is at or before `now`."""
    zone, cutoff = CLOSES[market]
    local = now.astimezone(ZoneInfo(zone))
    day = local.date() if local.time() >= cutoff else local.date() - timedelta(days=1)
    days, end = calendar(market, day, root=root)
    if not days:
        raise ValueError(f"no {market} session on or before {day}")
    return Expected(days[-1], days[-1] > end)


@dataclass(frozen=True)
class Check:
    label: str
    market: pit.Market
    last: date | None
    expected: date
    allowed: date  # Oldest data date that is still current, given the publication lag.
    estimated: bool

    @property
    def stale(self) -> bool:
        return self.last is None or self.last < self.allowed


def check(
    label: str,
    market: pit.Market,
    last: date | None,
    now: datetime,
    *,
    lag: int = 0,
    root: Path = pit.DATA,
) -> Check:
    """Compare an input's latest data date with the session it should have reached."""
    expected = expected_session(market, now, root=root)
    days, _ = calendar(market, expected.session, root=root)
    allowed = days[max(0, len(days) - 1 - lag)]
    return Check(label, market, last, expected.session, allowed, expected.estimated)


def warnings(checks: list[Check]) -> list[str]:
    """One report line per stale input, plus a note when calendars had to be estimated."""
    lines = []
    for c in checks:
        if not c.stale:
            continue
        have = c.last.isoformat() if c.last else "无数据"
        lines.append(
            f"⚠️ 数据未更新：{c.label} 最新 {have}，应至少到 {c.allowed.isoformat()}"
        )
    estimated = sorted({MARKET_NAMES[c.market] for c in checks if c.estimated})
    if estimated:
        lines.append(
            "ℹ️ "
            + "、".join(estimated)
            + " 交易日历未覆盖最近日期，按工作日估算（节假日休市可忽略）"
        )
    return lines


def to_date(value: pd.Timestamp | None) -> date | None:
    return None if value is None else pd.Timestamp(value).date()
