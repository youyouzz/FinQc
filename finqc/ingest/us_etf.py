"""State Street US-listed ETFs: official daily shares outstanding, NAV and net assets.

`fetch_us` downloads the issuer's NAV-history workbook of one fund (SPY, SPYM, XL*, BIL, JNK, ...);
`parse_us` reads the same workbook when it was saved by hand from the fund page. Both only return
a frame: storing vintages, scheduling and flow estimates belong to the caller.

Columns: ``date`` (New York trading day, no timezone, ascending), ``shares``, ``nav`` (USD per
share), ``aum`` (USD net assets) and ``split`` (new shares per old share, normally 1), all as
printed for that day. A missing ``split`` marks an unresolved change. Keep disclosed values
for the common shares × NAV versus reported assets check in features.market_flows.

The ratio is read from the table itself, not from a corporate-action list: a history the issuer
has already restated shows no jump and keeps ``split`` 1. The file is today's restated history.
`end` drops days that had not closed by then; it does not recover what was published at the time.

Use: the site terms cover personal and internal use, and the workbook itself forbids passing its
contents to third parties. Neither mentions automated collection, which is not permission: fetch
the few funds needed, on demand, stop when refused, and keep the tables out of Git and reports.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

import numpy as np
import pandas as pd

BASE = "https://www.ssga.com/library-content/products/fund-data/etfs/us"
FIELDS = {"Shares Outstanding": "shares", "NAV": "nav", "Total Net Assets": "aum"}
VALUES = list(FIELDS.values())
SPLIT_RATIOS = (1.5, 2, 3, 4, 5, 8, 10)  # and their inverses; any other jump stays NaN


def _ticker(symbol: str) -> str:
    match = re.fullmatch(r"([A-Z]{1,5})\.US", symbol)
    if match is None:
        raise ValueError(f"expected a symbol like SPY.US, got {symbol!r}")
    return match[1]


def url(symbol: str) -> str:
    return f"{BASE}/navhist-us-en-{_ticker(symbol).lower()}.xlsx"


def fetch_us(symbol: str, end: datetime) -> pd.DataFrame:
    """Download one fund's workbook. Raises when State Street does not serve the symbol."""
    from finqc.ingest.macro import http_get

    return parse_us(http_get(url(symbol), browser=False).content, symbol, end)


def parse_us(content: bytes, symbol: str, end: datetime) -> pd.DataFrame:
    """Read the bytes of a navhist workbook, keeping days closed (16:00 New York) by `end`."""
    from finqc.ingest.macro import MacroError, xlsx_grid

    ticker = _ticker(symbol)
    if end.utcoffset() is None:
        raise ValueError("end needs a timezone")
    if not content.startswith(b"PK"):
        raise MacroError(f"{symbol}: not an xlsx workbook")
    grid = xlsx_grid(content, "navhist")
    rows = [{k: v.strip() for k, v in grid[n].items()} for n in sorted(grid)]
    printed = next((r.get("B", "") for r in rows if r.get("A") == "Ticker Symbol:"), "")
    if printed.rstrip("®") != ticker:
        raise MacroError(f"{symbol}: workbook is for {printed!r}")
    head = next(
        (i for i, r in enumerate(rows) if {"Date", *FIELDS} <= set(r.values())), None
    )
    if head is None:
        raise MacroError(f"{symbol}: navhist columns changed")
    where = {label: column for column, label in rows[head].items()}
    # The disclaimers under the table only fill the date column.
    rows = [r for r in rows[head + 1 :] if any(where[label] in r for label in FIELDS)]
    dates = pd.Series([r.get(where["Date"]) for r in rows], dtype=object)
    table = pd.DataFrame(
        {"date": pd.to_datetime(dates, format="%d-%b-%Y")}
        | {
            name: pd.to_numeric(
                pd.Series([r.get(where[label]) for r in rows]), errors="coerce"
            )
            for label, name in FIELDS.items()
        }
    ).sort_values("date", ignore_index=True)
    if table.empty or table["date"].isna().any() or table["date"].duplicated().any():
        raise MacroError(f"{symbol}: empty table, or missing or repeated dates")

    table[VALUES] = table[VALUES].where(table[VALUES] > 0)
    gap = (table["nav"] * table["shares"] / table["aum"] - 1).abs()
    table.loc[gap.isna(), ["shares", "aum"]] = (
        np.nan
    )  # cannot be checked against each other
    # Preserve disclosed values. The shared window check excludes any AUM mismatch.
    table["split"] = _split(table["nav"], table["shares"])
    closed = (
        table["date"].dt.tz_localize("America/New_York") + pd.Timedelta(hours=16) <= end
    )
    return table[closed].reset_index(drop=True)


def _split(nav: pd.Series, shares: pd.Series) -> pd.Series:
    nav, shares = nav / nav.shift(), shares / shares.shift()
    # No split: NAV is calm, or it moved a lot while shares did not (a crash, or an in-kind
    # payout such as XLF handing out XLRE on 2016-09-19).
    calm = nav.between(1 / 1.15, 1.15) & shares.between(1 / 1.45, 1.45)
    moved = nav.between(0.7, 1.4) & shares.between(1 / 1.15, 1.15)
    split = pd.Series(np.nan, index=nav.index).mask(calm | moved, 1.0)
    for ratio in (r for k in SPLIT_RATIOS for r in (float(k), 1 / k)):
        both = (nav * ratio).between(0.9, 1.1) & (shares / ratio).between(0.9, 1.1)
        split = split.mask(both, ratio)
    return split


def _history(symbol: str) -> tuple[str, pd.DataFrame]:
    frame = fetch_us(symbol, datetime.now(UTC)).dropna(subset=VALUES, how="all").copy()
    if not frame.shares.notna().any():
        raise ValueError("no valid ETF shares")
    frame["date"] = frame.date.dt.date
    return url(symbol), frame


# Issuer coverage. Only registered public instruments are requested by the research panel.
TICKERS = (
    "SPY",
    "SPYM",
    "JNK",
    "BIL",
    "GLD",
    "XLK",
    "XLF",
    "XLC",
    "XLY",
    "XLP",
    "XLV",
    "XLI",
    "XLE",
    "XLB",
    "XLU",
    "XLRE",
)
SYMBOLS = tuple(t + ".US" for t in TICKERS)
SOURCES = {"etf": (("shares", "nav", "aum", "split"), SYMBOLS, _history)}
