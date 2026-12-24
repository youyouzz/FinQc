"""Recent daily shares of mainland-listed ETFs from the two exchanges, with optional NAV.

`fetch_cn` returns one frame per symbol: ``date`` (naive midnight, the trading day), ``shares``
(units), ``nav`` (CNY per unit), ``aum`` (CNY) and ``split`` (new units per old unit that day).
It stores nothing. ``frame.attrs`` holds ``source`` and, if NAV was requested but refused,
``nav_error``.

- Calendar: SZSE month list. Both exchanges share it.
- SSE: one table of all ETFs per day, so requests do not grow with the number of symbols. It
  needs a Referer, reports units of 10,000 (the response carries no unit), and answers a blank
  date with the latest day, so every row's date is checked. Exchange-traded money funds such as
  511880 are not in this table.
- SZSE: one query per symbol, 20 rows a page, unit label checked.
- NAV: Tushare ``fund_nav`` (https://tushare.pro/document/2?doc_id=119). Match the fund,
  observation day and actual disclosure, never the cumulative or adjusted NAV.

Shares appear after the close, sometimes the next morning, so the newest session may be absent.
Any other hole is an error. `end` bounds the trading day only. When a value became available is
the caller's fetch time.

The exchanges do not publish split ratios here, and ordinary creations can move a small fund's
shares by half or more in one day. ``split`` is therefore 1 on an ordinary day and NaN, not a
guess, on the first row and on any day that may be a split, until the caller passes the announced
ratio in `splits`. Without NAV only share moves of 1.5 times or more are caught. Do not fill it.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from finqc.ingest.macro_cnhk import TushareClient, tushare_rows
from finqc.ingest.macro_common import USER_AGENT

SHANGHAI = ZoneInfo("Asia/Shanghai")
COLUMNS = ("date", "shares", "nav", "aum", "split")
MAX_SESSIONS = 30
TIMEOUT = 30
RETRIES = 3
PAUSE = 0.3  # seconds before every exchange request

SSE_URL = "https://query.sse.com.cn/commonQuery.do"
SSE_PAGE = "https://www.sse.com.cn/market/funddata/volumn/etfvolumn/"
SSE_ROWS = 5000
SZSE_URL = "https://www.szse.cn/api/report/ShowReport/data"
SZSE_PAGE = "https://www.szse.cn/market/fund/volume/etf/index.html"
CALENDAR_URL = "https://www.szse.cn/api/report/exchange/onepersistenthour/monthList"

SHARE_JUMP = 1.5  # one-day share ratio that needs an explanation when NAV is unknown
NAV_JUMP = 1.15  # review unusual NAV changes, including small splits

_session = requests.Session()  # one connection per host for the day-by-day tables


class EtfError(RuntimeError):
    pass


def _get(url: str, params: Mapping[str, object], referer: str) -> Any:
    host = urlparse(url).hostname
    problem = ""
    for attempt in range(RETRIES):
        time.sleep(PAUSE + 3 * attempt)
        try:
            response = _session.get(
                url,
                params={k: str(v) for k, v in params.items()},
                headers={"User-Agent": USER_AGENT, "Referer": referer},
                timeout=TIMEOUT,
            )
        except requests.RequestException as error:
            problem = type(error).__name__
            continue
        if response.status_code == 429 or response.status_code >= 500:
            problem = f"HTTP {response.status_code}"
            continue
        if response.status_code != 200:
            raise EtfError(f"{host}: HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError:
            raise EtfError(f"{host}: response is not JSON") from None
    raise EtfError(f"{host}: {problem} after {RETRIES} attempts")


def _units(raw: object) -> float:
    """'6,369,945.49' in units of 10,000 -> 63699454900.0."""
    try:
        value = Decimal(str(raw).replace(",", "")) * 10_000
    except InvalidOperation:
        value = Decimal(0)
    if not value.is_finite() or value <= 0:
        raise EtfError(f"invalid ETF share count: {raw!r}")
    return float(value)


def trading_days(last: date, count: int) -> list[date]:
    """The `count` sessions up to and including `last`, oldest first."""
    month = pd.Period(last, freq="M")
    days: list[date] = []
    for _ in range(4):
        payload = _get(CALENDAR_URL, {"month": month}, SZSE_PAGE)
        rows = {r["jyrq"]: r["jybz"] for r in payload.get("data") or []}
        calendar = [
            month.start_time.date() + timedelta(n) for n in range(month.days_in_month)
        ]
        if set(rows) != {d.isoformat() for d in calendar}:
            raise EtfError(f"SZSE calendar is incomplete for {month}")
        days = [d for d in calendar if rows[d.isoformat()] == "1" and d <= last] + days
        if len(days) >= count:
            return days[-count:]
        month -= 1
    raise EtfError(f"SZSE calendar has fewer than {count} sessions before {last}")


def parse_sse(payload: Any, day: date, codes: Collection[str]) -> dict[str, float]:
    """Shares of `codes` on `day`; empty when the exchange has published nothing for it."""
    try:
        rows, total = payload["result"], payload["pageHelp"]["total"]
        listed = {r["SEC_CODE"]: r["TOT_VOL"] for r in rows}
        dates = {r["STAT_DATE"] for r in rows}
    except (KeyError, TypeError):
        raise EtfError(f"SSE {day}: unexpected response") from None
    if dates - {day.isoformat()}:
        raise EtfError(f"SSE {day}: response is for {sorted(dates)}")
    if not len(listed) == len(rows) == total:
        raise EtfError(
            f"SSE {day}: {len(listed)} distinct of {len(rows)} rows, {total} expected"
        )
    # A bad cell is a gap for just that fund. _hole checks each history.
    result = {}
    for code in codes:
        if code in listed:
            try:
                result[code] = _units(listed[code])
            except EtfError:
                continue
    return result


def fetch_sse(
    codes: Collection[str], days: Sequence[date]
) -> dict[str, dict[date, float]]:
    shares: dict[str, dict[date, float]] = {code: {} for code in codes}
    for day in days:
        params = {
            "isPagination": "true",
            "pageHelp.pageSize": SSE_ROWS,
            "pageHelp.pageNo": 1,
            "sqlId": "COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L",
            "STAT_DATE": day.isoformat(),
        }
        for code, units in parse_sse(
            _get(SSE_URL, params, SSE_PAGE), day, codes
        ).items():
            shares[code][day] = units
    return shares


def fetch_szse(code: str, days: Sequence[date]) -> dict[date, float]:
    rows: list[dict[str, str]] = []
    page = pages = 1
    while page <= pages:
        params = {
            "SHOWTYPE": "JSON",
            "CATALOGID": "scsj_fund_jjgm",
            "TABKEY": "tab1",
            "jjlb": "ETF",
            "txtDm": code,
            "txtStart": days[0].isoformat(),
            "txtEnd": days[-1].isoformat(),
            "PAGENO": page,
        }
        try:
            block = _get(SZSE_URL, params, SZSE_PAGE)[0]
            meta = block["metadata"]
            total, pages = meta["recordcount"], meta["pagecount"]
            unit = meta["cols"]["current_size"]
            rows += block["data"]
        except (KeyError, IndexError, TypeError):
            raise EtfError(f"SZSE {code}: unexpected response") from None
        if block.get("error"):
            raise EtfError(f"SZSE {code}: {block['error']}")
        if "万份" not in unit or total > len(days):
            raise EtfError(
                f"SZSE {code}: unit {unit!r}, {total} rows for {len(days)} sessions"
            )
        page += 1
    shares = {
        date.fromisoformat(r["size_date"]): _units(r["current_size"]) for r in rows
    }
    # The newest rows can carry padded codes ("159919  ").
    if {str(r["fund_code"]).strip() for r in rows} - {code} or set(shares) - set(days):
        raise EtfError(f"SZSE {code}: rows for another fund or day")
    if not len(shares) == len(rows) == total:
        raise EtfError(
            f"SZSE {code}: {len(shares)} distinct of {len(rows)} rows, {total} expected"
        )
    return shares


def _hole(shares: Mapping[date, float], days: Sequence[date]) -> str | None:
    """A fund may start inside the window and lack the newest session, nothing else."""
    if not shares:
        return "not in the exchange's ETF table"
    missing = [d for d in days if d > min(shares) and d not in shares]
    if missing in ([], [days[-1]]):
        return None
    return "no shares on " + ", ".join(d.isoformat() for d in missing)


def nav_client() -> TushareClient | None:
    """The rate-limited official client, or None without ``TUSHARE_TOKEN``."""
    if not os.environ.get("TUSHARE_TOKEN"):
        return None
    from trademaster.research.tushare import RateLimitedTushareClient

    return RateLimitedTushareClient.from_environment(minimum_interval_seconds=0.4)


def add_nav(
    frame: pd.DataFrame, symbol: str, client: TushareClient, cutoff: date
) -> pd.DataFrame:
    """NET_ASSET is often missing. Never invent an independent AUM check."""
    first, last = (f"{d:%Y%m%d}" for d in frame["date"].iloc[[0, -1]])
    fields = "ts_code,nav_date,ann_date,unit_nav,net_asset"
    rows = tushare_rows(
        client, "fund_nav", fields, ts_code=symbol, start_date=first, end_date=last
    )
    if rows.empty:
        return frame
    if set(rows["ts_code"]) != {symbol}:
        raise EtfError("unexpected NAV symbol")
    issued = pd.to_datetime(rows["ann_date"], format="%Y%m%d", errors="coerce")
    rows = rows.loc[issued <= pd.Timestamp(cutoff)].copy()
    rows.index = pd.to_datetime(rows.nav_date, format="%Y%m%d")
    if rows.index.has_duplicates:
        raise EtfError("ambiguous NAV date")
    values = rows[["unit_nav", "net_asset"]].apply(pd.to_numeric, errors="coerce")
    values = values.reindex(frame["date"]).reset_index(drop=True)
    return frame.assign(
        nav=values.unit_nav.where(values.unit_nav > 0), aum=values.net_asset
    )


def split_flags(frame: pd.DataFrame) -> pd.Series:
    """1, or NaN on the first row and on a day that may be a split."""
    shares, nav = (frame[c] / frame[c].shift() for c in ("shares", "nav"))
    by_nav = (nav >= NAV_JUMP) | (nav <= 1 / NAV_JUMP)
    by_shares = (shares >= SHARE_JUMP) | (shares <= 1 / SHARE_JUMP)
    doubtful = by_nav.where(nav.notna(), by_shares) | shares.isna()
    return pd.Series(1.0, index=frame.index).mask(doubtful)


def fetch_cn(
    symbols: list[str],
    end: datetime,
    *,
    sessions: int = 25,
    client: TushareClient | None = None,
    errors: dict[str, str] | None = None,
    splits: Mapping[str, Mapping[date, float]] | None = None,
) -> dict[str, pd.DataFrame]:
    """The last `sessions` trading days up to `end`; the newest may not be published yet.

    Pass ``client=nav_client()`` for NAV and AUM. A refused NAV request leaves NaN and
    ``attrs["nav_error"]`` and stops further NAV requests; it does not discard the shares.
    Any fund without usable shares fails the call. Pass a dict as `errors` to get the other
    funds instead, with the reason for each one left out.
    """
    if end.tzinfo is None:
        raise ValueError("end needs a timezone")
    bad = [s for s in symbols if not re.fullmatch(r"\d{6}\.(SH|SZ)", s)]
    if bad or not symbols or len(set(symbols)) != len(symbols):
        raise ValueError(
            f"symbols must be distinct codes like 510300.SH, got {bad or symbols}"
        )
    if not 2 <= sessions <= MAX_SESSIONS:
        raise ValueError(f"sessions must be between 2 and {MAX_SESSIONS}")

    local = end.astimezone(SHANGHAI)
    days = trading_days(local.date() - timedelta(days=int(local.hour < 15)), sessions)
    codes = [s[:6] for s in symbols if s.endswith(".SH")]
    try:
        sse = fetch_sse(codes, days) if codes else {}
    except EtfError as error:
        if errors is None:
            raise
        sse = {}
        errors.update({s: str(error) for s in symbols if s.endswith(".SH")})
    shares = {}
    for symbol in symbols:
        try:
            shares[symbol] = (
                sse.get(symbol[:6], {})
                if symbol.endswith(".SH")
                else fetch_szse(symbol[:6], days)
            )
        except EtfError as error:
            if errors is None:
                raise
            shares[symbol] = {}
            errors[symbol] = str(error)
    holes = {s: hole for s in symbols if (hole := _hole(shares[s], days))}
    if errors is not None:
        errors.update(holes | errors)  # a failed request explains the hole better
    elif holes:
        raise EtfError("; ".join(f"{s}: {hole}" for s, hole in holes.items()))

    frames: dict[str, pd.DataFrame] = {}
    nav_error = ""
    for symbol in symbols:
        if symbol in holes:
            continue
        found = sorted(shares[symbol].items())
        frame = pd.DataFrame(
            {
                "date": pd.to_datetime([d for d, _ in found]),
                "shares": [units for _, units in found],
                "nav": float("nan"),
                "aum": float("nan"),
            }
        )
        if client is not None and not nav_error:
            try:
                frame = add_nav(frame, symbol, client, local.date())
            except (EtfError, ValueError, KeyError, TypeError) as error:
                frame.attrs["nav_error"] = f"invalid fund_nav: {error}"
            except RuntimeError as error:
                nav_error = f"fund_nav: {error}"
        frame["split"] = split_flags(frame)
        for day, ratio in (splits or {}).get(symbol, {}).items():
            if not 0 < ratio < float("inf"):
                raise ValueError(f"invalid split for {symbol} on {day}: {ratio}")
            frame.loc[frame["date"] == pd.Timestamp(day), "split"] = float(ratio)
        frame.attrs["source"] = SSE_PAGE if symbol.endswith(".SH") else SZSE_PAGE
        if nav_error:
            frame.attrs["nav_error"] = nav_error
        frames[symbol] = frame[list(COLUMNS)]
    return frames
