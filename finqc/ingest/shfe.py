"""SHFE weekly bulletins for the opt-in long-term job. Stored as macro vintages."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from lxml import html

from finqc.ingest.macro_common import Fetched, Source, http_get

BASE = "https://www.shfe.com.cn/data/tradedata/future"
#: Stored columns follow this order, so a new product goes at the end.
PRODUCTS = {
    "al": ("沪铝", "元/吨"),
    "ao": ("氧化铝", "元/吨"),
    "cu": ("沪铜", "元/吨"),
    "zn": ("沪锌", "元/吨"),
    "ni": ("沪镍", "元/吨"),
    "sn": ("沪锡", "元/吨"),
    "rb": ("螺纹钢", "元/吨"),
    "au": ("沪金", "元/克"),
    "ag": ("沪银", "元/千克"),
    "hc": ("热卷", "元/吨"),
}
#: Warehouse reports in tonnes: name and the exchange folder of the page. Bonded copper trades
#: on INE, whose warehouses are bonded ones, but SHFE serves its page. The steel pages list
#: warrants only, without a stock total, and are not read.
STOCKS = {
    "al": ("沪铝", "shfe"),
    "ao": ("氧化铝", "shfe"),
    "cu": ("沪铜", "shfe"),
    "zn": ("沪锌", "shfe"),
    "ni": ("沪镍", "shfe"),
    "sn": ("沪锡", "shfe"),
    "bc": ("国际铜保税仓库", "ine"),
}
FIELDS = (
    "contract", "close", "change", "settlement",
    "near", "near_settlement", "far", "far_settlement",
)
#: A spread leg holds at least this share of the main contract's open interest. Gold, silver
#: and rebar list months that hardly trade, so the next two calendar months are not a spread.
ACTIVE_LEG = 0.10
QUOTE_COLUMNS = tuple(f"{code}_{key}" for code in PRODUCTS for key in FIELDS)
STOCK_COLUMNS = ("stock", "warrants", "stock_change", "warrants_change")


def url(series: str, day: date) -> str:
    if series == "weekly":
        return f"{BASE}/weeklydata/{day:%Y%m%d}.dat"
    if series not in STOCKS:
        raise ValueError("unknown SHFE series")
    return f"{BASE}/stockdata/weeklystock_{day:%Y%m%d}/ZH/{STOCKS[series][1]}/{series}.html"


def _number(raw: object) -> float:
    try:
        value = float(str(raw).strip().replace(",", ""))
    except ValueError:
        return math.nan
    return value if math.isfinite(value) else math.nan


def parse_quotes(data: dict[str, Any], day: date) -> pd.DataFrame:
    """Use an active, traded contract outside the delivery month. Keep exchange changes."""
    if str(data.get("report_date")) != day.strftime("%Y%m%d"):
        raise ValueError("SHFE report date mismatch")
    months = pd.period_range(day, periods=13, freq="M")[1:]
    codes = [m.strftime("%y%m") for m in months]
    quotes: dict[str, dict[str, dict]] = {code: {} for code in PRODUCTS}
    for row in data["o_cursor"]:
        code = row["PRODUCTID"].strip().removesuffix("_f")
        symbol = row["INSTRUMENTID"].strip()
        if (
            code not in quotes
            or not symbol.startswith(code)
            or symbol[len(code) :] not in codes
        ):
            continue
        month = symbol[len(code) :]
        if month in quotes[code]:
            raise ValueError("duplicate SHFE contract")
        values = {
            k: _number(row.get(k))
            for k in (
                "VOLUME",
                "OPENINTEREST",
                "SETTLEMENTPRICE",
                "CLOSEPRICE",
                "PRICECHG",
            )
        }
        if all(
            values[k] > 0
            for k in ("VOLUME", "OPENINTEREST", "SETTLEMENTPRICE", "CLOSEPRICE")
        ):
            quotes[code][month] = values

    result: dict[str, float] = {}
    for code, contracts in quotes.items():
        if not contracts:
            continue
        month = max(
            contracts,
            key=lambda m: (
                contracts[m]["OPENINTEREST"],
                contracts[m]["VOLUME"],
                -codes.index(m),
            ),
        )
        main = contracts[month]
        result[f"{code}_contract"] = int(month)
        result[f"{code}_close"] = main["CLOSEPRICE"]
        result[f"{code}_change"] = main["PRICECHG"]
        result[f"{code}_settlement"] = main["SETTLEMENTPRICE"]
        floor = ACTIVE_LEG * main["OPENINTEREST"]
        active = [m for m in codes if m in contracts and contracts[m]["OPENINTEREST"] >= floor]
        for leg, m in zip(("near", "far"), active, strict=False):
            result[f"{code}_{leg}"] = int(m)
            result[f"{code}_{leg}_settlement"] = contracts[m]["SETTLEMENTPRICE"]
    if not result:
        raise ValueError("no valid contracts in SHFE bulletin")
    return pd.DataFrame([{"date": day, **result}], columns=["date", *QUOTE_COLUMNS])


def _single_region(rows: list[list[str]]) -> list[list[str]]:
    """The subtotal of a table without a grand total, if one region is all there is.

    The bonded copper page of December 2025 lists Shanghai only and ends at 合计. The first
    warehouse of a region has one more cell, the region's name."""
    subtotals = [r for r in rows if r and r[0] == "合计"]
    stores = [r for r in rows if len(r) in (10, 11) and r[0] != "合计"]
    if len(subtotals) != 1 or sum(len(r) == 11 for r in stores) != 1:
        return []
    sums = [sum(_number(x) for x in column) for column in zip(*(r[-9:] for r in stores))]
    return subtotals if sums == [_number(x) for x in subtotals[0][1:]] else []


def parse_stock(content: bytes, day: date) -> pd.DataFrame:
    """Extract the warehouse total, excluding the separate factory warrant table."""
    page = html.fromstring(content.decode("utf-8"))
    if day.isoformat() not in page.text_content():
        raise ValueError("SHFE stock date mismatch")
    tables = page.xpath("//table[.//tr/*[normalize-space(.)='本周库存']]")
    if len(tables) != 1:
        raise ValueError("ambiguous SHFE warehouse table")
    rows = [
        ["".join(c.itertext()).strip() for c in tr.xpath("./td|./th")]
        for tr in tables[0].xpath(".//tr")
    ]
    totals = [r for r in rows if r and r[0] == "总计"] or _single_region(rows)
    if (
        len(totals) != 1
        or len(totals[0]) != 10
        or rows[0][2:5] != ["上周库存", "本周库存", "库存增减"]
        or rows[1][:6] != ["小计", "期货"] * 3
    ):
        raise ValueError("unexpected SHFE stock columns")
    old, old_w, stock, warrants, delta, delta_w = (
        int(x.replace(",", "")) for x in totals[0][1:7]
    )
    if not (
        0 <= warrants <= stock
        and 0 <= old_w <= old
        and stock - old == delta
        and warrants - old_w == delta_w
    ):
        raise ValueError("SHFE stock totals do not reconcile")
    return pd.DataFrame(
        [(day, stock, warrants, delta, delta_w)], columns=["date", *STOCK_COLUMNS]
    )


def fetch(series: str) -> Fetched:
    """Start on the last completed Friday. A short holiday week may end earlier."""
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    closed = now.date() - timedelta(days=int(now.hour < 18))
    friday = closed - timedelta(days=(closed.weekday() - 4) % 7)
    for offset in range(5):
        day = friday - timedelta(days=offset)
        path = url(series, day)
        try:
            response = http_get(path)
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                continue
            raise
        if series == "weekly":
            return path, parse_quotes(response.json(), day)
        return path, parse_stock(response.content, day)
    raise ValueError("no SHFE report for the completed week")


SOURCES = {
    "shfe": Source(QUOTE_COLUMNS, ("weekly",), fetch),
    "shfe_stock": Source(STOCK_COLUMNS, tuple(STOCKS), fetch),
}
