"""Market breadth, ETF creations and independent channel evidence, as known at a cutoff.

All returns and intensities are fractions. A group is one benchmark in one currency.
Secondary-market turnover, issuer share changes and company trades are different evidence.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd

from finqc.features import instruments, monitor, pit
from finqc.features import macro_inputs as mi

#: @3: a quote past the end of the trading calendar says so, instead of an incomplete window.
#: Hong Kong funds read their own quotes against the Hong Kong calendar, and a 252-session high
#: needs all 252 sessions.
VERSION = "market_flows@3"
WINDOWS = (5, 20)
YEAR = 252  # sessions
CURRENCY = {"cn": "CNY", "us": "USD", "hk": "HKD"}
BRK = "BRK-B.US"


def _amounts(daily: pd.Series, opening: float) -> dict:
    net = float(daily.sum())
    biggest = int(daily.abs().argmax())
    rest = net - float(daily.iloc[biggest])
    return {
        "net": net,
        "opening": opening,
        "intensity": net / opening,
        "positive": int((daily > 0).sum()),
        "negative": int((daily < 0).sum()),
        "largest_day": str(daily.index[biggest].date()),
        "excluding_largest": rest,
        "flips": net * rest < 0,
    }


def _product(window: pd.DataFrame) -> tuple[dict, pd.Series | None]:
    """Calendar-aligned rows. Split is new units per old unit on the event day."""
    shares, nav = window.shares, window.nav
    split = window.split.iloc[1:]
    if not (shares > 0).all():
        return {"status": "gap"}, None
    assets = shares * nav
    if ((window.aum <= 0) | ((assets / window.aum - 1).abs() > 0.0001)).any():
        return {"status": "mismatch"}, None
    # Provider parsers decide whether a split ratio can be trusted.
    if not (split > 0).all():
        return {"status": "event"}, None
    change = shares.iloc[1:] - shares.shift().iloc[1:] * split
    row = {"share_change": float(shares.iloc[-1] / shares.iloc[0] / split.prod() - 1)}
    if not (nav > 0).all():
        return dict(row, status="shares"), None
    daily = nav.iloc[1:] * change
    opening = window.aum.iloc[0]
    if pd.isna(opening):
        opening = assets.iloc[0]
    return dict(row, status="ok", **_amounts(daily, float(opening))), daily


def group_window(frames: dict[str, pd.DataFrame], dates: pd.DatetimeIndex) -> dict:
    """Sum daily amounts first. Always use the very same members for the denominator."""
    products = {}
    daily = []
    members = []
    for symbol, frame in frames.items():
        row, amounts = _product(frame.reindex(dates))
        products[symbol] = row
        if amounts is not None:
            daily.append(amounts)
            members.append(symbol)
    result = {
        "start": str(dates[0].date()),
        "end": str(dates[-1].date()),
        "products": products,
        "members": members,
    }
    if daily:
        opening = sum(products[s]["opening"] for s in members)
        result.update(_amounts(pd.concat(daily, axis=1).sum(axis=1), opening))
    return result


def _from_high(closes: pd.Series) -> float | None:
    """Last close against the highest of the last 252. None for a shorter history."""
    window = closes.iloc[-YEAR:]
    return float(window.iloc[-1] / window.max() - 1) if len(window) == YEAR else None


def _us_from_high(when: datetime, root: Path) -> dict[str, float | None]:
    """`prices_panel` measures its drawdown from the whole stored history instead."""
    symbols = sorted(s for s in instruments.fund_symbols() | {BRK} if s.endswith(".US"))
    try:
        frame = pit.watch_prices("us", symbols, when, root=root)
    except FileNotFoundError:
        return {}
    return {str(s): _from_high(g.adjusted) for s, g in frame.groupby("symbol")}


def _calendar(market: pit.CalendarMarket, root: Path) -> pd.DatetimeIndex:
    try:
        return pit.sessions(market, root=root)
    except FileNotFoundError:
        return pd.DatetimeIndex([])


def _stale(day: date, closed: date, calendar: pd.DatetimeIndex | None) -> bool:
    # Count missed sessions across long holidays. Fall back if the calendar ran out.
    if calendar is None or calendar.empty or calendar[-1].date() < closed:
        return pit.stale_on(day, closed, 7)
    return (
        int(((calendar > pd.Timestamp(day)) & (calendar <= pd.Timestamp(closed))).sum())
        > 5
    )


def _quote(
    group: dict,
    prices: dict,
    when: datetime,
    root: Path,
    failed: set[str],
    calendar: pd.DatetimeIndex | None,
) -> dict:
    if code := group.get("tr"):
        src = f"csindex/{code}"
        try:
            values = pit.released("csindex", code, mi.D1, when, "close", root=root)
        except (FileNotFoundError, KeyError):
            return {"source": src, "status": "missing"}
        if values.empty:
            return {"source": src, "status": "missing"}
        quote = {
            "source": src,
            "refresh_failed": src in failed,
            "day": str(values.index[-1].date()),
            "vintage": values.attrs["vintage"],
        }
        for n, key in zip(WINDOWS, ("week", "twenty")):
            if len(values) > n and values.iloc[-n - 1] > 0:
                quote[key] = float(values.iloc[-1] / values.iloc[-n - 1] - 1)
                quote[key + "_start"] = str(values.index[-n - 1].date())
        quote["from_high"] = _from_high(values)
    else:
        available = [s for s in group["symbols"] if prices.get(s, {}).get("day")]
        if not available:
            return {"status": "missing", "source": group["symbols"][0]}
        symbol = max(available, key=lambda s: prices[s]["day"])
        q = prices[symbol]
        quote = {"source": symbol, "day": q["day"], "vintage": q.get("clean")}
        for k in ("week", "week_start", "twenty", "twenty_start", "from_high"):
            if k in q:
                quote[k] = q[k]
    market = instruments.security_market(group["symbols"][0])
    assert market is not None
    closed = pit.closed_day(market, when)
    day = date.fromisoformat(quote["day"])
    if day > closed:
        return {"status": "missing"}
    if _stale(day, closed, calendar):
        return {k: quote[k] for k in ("day", "source", "vintage")} | {"status": "stale"}
    if market == "hk" and (calendar is None or pd.Timestamp(day) not in calendar):
        return {k: quote[k] for k in ("day", "source", "vintage")} | {
            "status": "calendar"
        }
    # A suspension or a missing row must not lengthen one leg of a comparison.
    # An empty calendar is one that should be there: it cannot vouch for any window.
    if calendar is not None:
        sessions = calendar[calendar <= pd.Timestamp(quote["day"])]
        for n, key in zip(WINDOWS, ("week", "twenty")):
            if (
                len(sessions) <= n
                or str(sessions[-1].date()) != quote["day"]
                or (quote.get(key + "_start") != str(sessions[-n - 1].date()))
            ):
                quote.pop(key, None)
                quote.pop(key + "_start", None)
        if calendar.empty or day > calendar[-1].date():
            return dict(quote, status="calendar")
    return dict(quote, status="ok" if "twenty" in quote else "gap")


def _funds(
    group: dict,
    when: datetime,
    root: Path,
    failed: set[str],
    calendar: pd.DatetimeIndex,
) -> dict:
    frames: dict[str, pd.DataFrame] = {}
    sources: dict[str, dict] = {}
    market = instruments.security_market(group["symbols"][0])
    assert market is not None
    closed = pit.closed_day(market, when)
    for symbol in group["symbols"]:
        src = f"etf/{symbol}"
        refresh_failed = src in failed or f"nav/{symbol}" in failed
        try:
            df = pit.released_frame("etf", symbol, mi.D0, when, root=root).loc[
                : str(closed)
            ]
        except FileNotFoundError:
            df = pd.DataFrame()
        if df.empty:
            sources[symbol] = {"status": "failed" if refresh_failed else "missing"}
            continue
        day = df.index[-1].date()
        info = sources[symbol] = {
            "day": str(day),
            "vintage": df.attrs["vintage"],
            "refresh_failed": refresh_failed,
            "status": "ok",
        }
        if df.nav.notna().any():
            info["nav_day"] = str(df.index[df.nav.notna()][-1].date())
        if _stale(day, closed, calendar):
            info["status"] = "stale"
        elif df.index[-1] not in calendar:
            info["status"] = "calendar"
        else:
            frames[symbol] = df
    result = {"sources": sources}
    if not frames:
        return result
    # If all NAVs lag the shares, use the last priced session. Never bridge an inner hole.
    latest = max(df.index[-1] for df in frames.values())
    priced = [
        df.index[df.nav.notna()][-1] for df in frames.values() if df.nav.notna().any()
    ]
    end = max(priced, default=latest)
    if _stale(end.date(), closed, calendar) or end not in calendar:
        end = latest
    observed = calendar[calendar <= end]
    for n in WINDOWS:
        if len(observed) > n:
            result[str(n)] = group_window(frames, observed[-n - 1 :])
    return result


COMPARISONS = (
    ("ndx", "sp500"),
    ("equal", "sp500"),
    ("russell", "sp500"),
    ("berkshire", "sp500"),
    ("cn_div", "csi300"),
    ("cn_div_low", "cn_div"),
    ("cn_div_100", "cn_div"),
)


def comparisons(rows: dict) -> dict:
    """A percentage point gap requires the same currency, start and end dates."""
    result = {}
    for left, right in COMPARISONS:
        a, b = rows[left]["quote"], rows[right]["quote"]
        if (
            a.get("day") != b.get("day")
            or rows[left]["currency"] != rows[right]["currency"]
        ):
            continue
        gap = {}
        for key in ("week", "twenty"):
            start = key + "_start"
            if key in a and key in b and a.get(start) and a[start] == b.get(start):
                gap[key] = 100 * (a[key] - b[key])
        if gap:
            result[f"{left}/{right}"] = dict(day=a["day"], **gap)
    return result


def _ici(when: datetime, root: Path) -> dict:
    try:
        data = pit.released_frame("ici", "combined", mi.D0, when, root=root)
    except FileNotFoundError:
        return {"status": "missing"}
    data = data[data.published <= when.date().toordinal()]
    if data.empty:
        return {"status": "missing"}
    last = data.iloc[-1]
    day = data.index[-1].date()
    return {
        "day": str(day),
        "published": str(date.fromordinal(int(last.published))),
        "status": "stale" if pit.stale_on(day, when.date(), 15) else "ok",
        "mutual": float(last.mutual),
        "issuance": float(last.issuance),
        "combined": float(last.mutual + last.issuance),
        "vintage": data.attrs["vintage"],
    }


def _hk_from_high(
    when: datetime, root: Path, prices: dict, calendar: pd.DatetimeIndex
) -> dict[str, float | None]:
    """Require all 252 HK sessions, without extending the window across suspensions."""
    symbols = sorted(
        s
        for s in instruments.fund_symbols()
        if s.endswith(".HK") and prices.get(s, {}).get("day")
    )
    if not symbols or len(calendar) < YEAR:
        return {}
    try:
        frame = pit.watch_prices("hk", symbols, when, root=root)
    except FileNotFoundError:
        return {}
    result = {}
    for symbol, history in frame.groupby("symbol"):
        quote = prices[str(symbol)]
        if quote.get("clean") != frame.attrs.get("clean"):
            continue
        day = pd.Timestamp(quote["day"])
        dates = calendar[calendar <= day][-YEAR:]
        closes = history.set_index("session").adjusted.reindex(dates)
        if closes.notna().all():
            result[str(symbol)] = _from_high(closes)
    return result


def panel(
    when: datetime,
    root: Path,
    *,
    prices: dict | None = None,
    failed: tuple[str, ...] = (),
) -> dict:
    """Use only public ids and names, even when reusing a long-term quote batch."""
    if when.utcoffset() is None:
        raise ValueError("a timezone-aware cutoff is required")
    groups = instruments.fund_groups()
    if prices is None:
        public = instruments.resolve({})
        tickers = instruments.fund_symbols() | {BRK}
        prices = monitor.prices_panel(
            {
                "public": {
                    s: public[instruments.security_id(s)]["name"]
                    for s in sorted(tickers)
                    if not s.endswith((".SH", ".SZ"))
                }
            },
            when,
            root,
            financials=False,
        )
    calendars = {
        "us": _calendar("us", root),
        "cn": _calendar("cn", root),
        "hk": _calendar("hk", root),
    }
    highs = _us_from_high(when, root) | _hk_from_high(
        when, root, prices, calendars["hk"]
    )
    prices = {s: dict(q, from_high=highs.get(s)) for s, q in prices.items()}
    hk_errors = pit.hk_fund_errors(when, root=root)
    errors = set(failed)
    rows = {}
    for key, group in groups.items():
        market = instruments.security_market(group["symbols"][0])
        assert market is not None  # validated by the public registry
        calendar = calendars[market]
        row = rows[key] = {
            "name": group["name"],
            "tag": group["tag"],
            "currency": CURRENCY[market],
            "expected": list(group["symbols"]),
            "quote": _quote(group, prices, when, root, errors, calendar),
        }
        if market != "hk":  # HK has exchange prices only, no shares or NAV feed.
            row.update(_funds(group, when, root, errors, calendar))
        elif reason := hk_errors.get(group["symbols"][0]):
            # A failed update may have left an older clean quote in the weekly batch.
            row["quote"] = {
                "status": "missing",
                "source": group["symbols"][0],
                "refresh_failed": True,
                "error": reason,
            }
        quote = row["quote"]
        # Preserve each listed product's return without counting the same benchmark twice.
        if not group.get("tr") and len(group["symbols"]) > 1:
            row["other_quotes"] = {
                symbol: _quote(
                    {"symbols": [symbol]}, prices, when, root, errors, calendar
                )
                for symbol in group["symbols"]
                if symbol != quote.get("source")
            }
        if (change := group.get("method_change")) and quote.get(
            "twenty_start", change
        ) < change <= quote["day"]:
            row["method_change"] = change
    rows["berkshire"] = {
        "name": "伯克希尔 B",
        "tag": "企业",
        "currency": "USD",
        "quote": _quote(
            {"symbols": [BRK]}, prices, when, root, errors, calendars["us"]
        ),
    }
    return {
        "version": VERSION,
        "instruments_version": instruments.version(),
        "as_of": when.isoformat(),
        "calendars": {
            market: str(days[-1].date()) if len(days) else None
            for market, days in calendars.items()
        },
        "groups": rows,
        "comparisons": comparisons(rows),
        "ici": _ici(when, root),
        "channels": channels(when, root, errors),
    }


# Stored amounts retain the source's native scale. Balance changes do not measure trades.
R = pit.Release
CHANNELS = {
    "南向当日净买入": mi.SOUTHBOUND,
    "沪深融资余额": mi.CN_MARGIN,
    "美国商业银行存款余额": mi.fred("DPSACBW027SBOG", R("W", 10), "十亿美元"),
    "其中大额定存": mi.fred("LTDACBW027SBOG", R("W", 10), "十亿美元"),
    "美国零售货基月均余额": mi.fred("RMFNS", R("M", 22), "十亿美元"),
    "美国货基月末投资": mi.Raw("ofr_mmf", "holdings", R("M", 20), "total", "美元"),
    "美国券商客户应收（含融资）": mi.fred("BOGZ1FL663067003Q", R("Q", 80), "百万美元"),
    "外资净买美国长期证券": mi.Raw(
        "tic_inflow", "us_securities", R("M", 52), "total_net", "百万美元"
    ),
    "其中美国国债": mi.Raw(
        "tic_inflow", "us_securities", R("M", 52), "treas_net", "百万美元"
    ),
    "其中美国股票": mi.Raw(
        "tic_inflow", "us_securities", R("M", 52), "eqty_net", "百万美元"
    ),
    "美国居民净买海外长期证券": mi.Raw(
        "tic_outflow", "foreign_securities", R("M", 52), "total_net", "百万美元"
    ),
    "外资持有美国短债的变化": mi.Raw(
        "tic_bills", "us_bills", R("M", 52), "total_net", "百万美元"
    ),
    "英格兰银行黄金托管量": mi.Raw("boe_gold", "custody", R("M", 10), "tonnes", "吨"),
}
CONTRACTS = {
    "cftc_disagg": {
        "gold": "黄金",
        "silver": "白银",
        "copper": "铜",
        "wti": "WTI 原油",
    },
    "cftc_tff": {
        "sp500": "标普500",
        "nasdaq100": "纳指100",
        "russell2000": "罗素2000",
        "ust2": "2年美债",
        "ust5": "5年美债",
        "ust10": "10年美债",
        "ust30": "30年美债",
    },
}


def _channels() -> dict[str, mi.Raw]:
    specs = CHANNELS.copy()
    for source, contracts in CONTRACTS.items():
        actor = "管理基金" if source == "cftc_disagg" else "杠杆基金"
        for code, name in contracts.items():
            specs[name + " " + actor + "净多仓"] = mi.Raw(
                source, code, R("W", 0), "net", "手"
            )
    return specs


def channel_inputs() -> list[tuple[str, str]]:
    return list(dict.fromkeys((r.source, r.series) for r in _channels().values()))


def _daily_window(series: pd.Series, n: int, *, flow: bool) -> dict:
    """The sum of the last n daily flows, or the change of a balance over n sessions."""
    if flow:
        part = series.iloc[-n:]
        return {"start": str(part.index[0].date()), "sum": float(part.sum())}
    base = series.iloc[-n - 1]
    return {
        "start": str(series.index[-n - 1].date()),
        "change": float(series.iloc[-1] / base - 1),
    }


def channels(when: datetime, root: Path, failed: set[str]) -> dict:
    result = {}
    frames = {}
    for label, raw in _channels().items():
        source, code, rule = raw.source, raw.series, raw.release
        key = (source, code, rule)
        path = f"{source}/{code}"
        row: dict = {"source": path, "unit": raw.unit, "refresh_failed": path in failed}
        result[label] = row
        if key not in frames:
            try:
                df = pit.released_frame(source, code, rule, when, root=root)
                if source == mi.SOUTHBOUND.source:
                    df = df.loc[: str(pit.closed_day("hk", when))]
                if source in CONTRACTS:
                    prefix = "mm" if source == "cftc_disagg" else "lev"
                    df["net"] = df[prefix + "_long"] - df[prefix + "_short"]
                    df["oi_share"] = df["net"] / df["oi"]
            except (FileNotFoundError, KeyError):
                df = pd.DataFrame()
            frames[key] = df
        df = frames[key]
        series = df.get(raw.column, pd.Series(dtype=float)).dropna()
        if series.empty:
            row["status"] = "failed" if path in failed else "missing"
            continue
        day = series.index[-1].date()
        row.update(day=str(day), vintage=df.attrs["vintage"])
        if pit.stale_on(day, when.date(), mi.max_age(rule), rule.period):
            row["status"] = "stale"
            continue
        row.update(status="ok", value=float(series.iloc[-1]))
        if len(series) > 1:
            row.update(
                prior=float(series.iloc[-2]), prior_day=str(series.index[-2].date())
            )
        if source in CONTRACTS:
            shares = df.oi_share[series.index]
            row["oi_share"] = float(shares.iloc[-1])
            if len(series) > 1:
                row["prior_oi_share"] = float(shares.iloc[-2])
        if rule.period == "D":
            row["windows"] = {
                str(n): _daily_window(series, n, flow=raw == mi.SOUTHBOUND)
                for n in WINDOWS
                if len(series) > n
            }
    return result
