"""SHFE weekly bulletins for the opt-in long-term job. Stored as macro vintages.

    python -m finqc.ingest.shfe --weeks 13 [--series zn ni] [--root data/macro]

adds past weeks of the warehouse reports, one page per product and week (see `backfill`).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from lxml import html

from finqc.ingest.macro_common import (
    Fetched,
    MacroError,
    Source,
    http_get,
    http_request,
    read_vintage,
    vintages,
)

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
#: Warehouse reports in tonnes: name, the exchange folder of the page, and the product as the
#: page prints it. Bonded copper trades on INE, whose warehouses are bonded ones, but SHFE serves
#: its page. The steel pages list warrants only, without a stock total, and are not read.
STOCKS = {
    "al": ("沪铝", "shfe", "铝"),
    "ao": ("氧化铝", "shfe", "氧化铝(仓库)"),
    "cu": ("沪铜", "shfe", "铜"),
    "zn": ("沪锌", "shfe", "锌"),
    "ni": ("沪镍", "shfe", "镍"),
    "sn": ("沪锡", "shfe", "锡"),
    "bc": ("国际铜保税仓库", "ine", "铜(BC)"),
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
#: Backfilled weeks. A vintage of `shfe_stock` is one report and its last vintage is the current
#: week, so past weeks fetched later go to a series of their own, with all of them in one vintage.
#: They only lengthen the history of a product and never become its current report.
STOCK_HISTORY = "shfe_stock_history"
PAUSE = 5.0  # seconds before each request of a backfill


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


def parse_stock(content: bytes, day: date, code: str) -> pd.DataFrame:
    """Extract the warehouse total, excluding the separate factory warrant table.

    Every page has the same layout, so the table must name the product of `code` in tonnes."""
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
    product = [r for r in rows if any("单位" in cell for cell in r)]
    expected = [STOCKS[code][2], "单位：吨"]
    if product != [expected]:
        raise ValueError(f"SHFE page for {code} shows {product}, expected {expected}")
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


def _friday() -> date:
    """The last completed Friday. Friday's reports are out by 18:00 in Shanghai."""
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    closed = now.date() - timedelta(days=int(now.hour < 18))
    return closed - timedelta(days=(closed.weekday() - 4) % 7)


def _week(series: str, friday: date, pause: float = 0) -> Fetched | None:
    """The report of the week that ends on `friday`. A short holiday week may end earlier.

    With a `pause`, no two requests are closer than that: a transient failure is tried again
    after at least as long, and a rate limit (429) is not tried again."""
    for offset in range(5):
        day = friday - timedelta(days=offset)
        path = url(series, day)
        time.sleep(pause)
        try:
            response = http_request(path, backoff=pause, retry=()) if pause else http_get(path)
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                continue
            raise
        if series == "weekly":
            return path, parse_quotes(response.json(), day)
        return path, parse_stock(response.content, day, series)
    return None


def fetch(series: str) -> Fetched:
    found = _week(series, _friday())
    if found is None:
        raise ValueError("no SHFE report for the completed week")
    return found


def _frames(paths: Sequence[Path], failed: dict[str, str]) -> list[pd.DataFrame]:
    """The readable vintages. A damaged one is named in `failed`."""
    frames = []
    for path in paths:
        try:
            frames.append(read_vintage(path))
        except Exception as error:  # noqa: BLE001 -- pyarrow raises many kinds
            failed["/".join(path.parts[-3:])] = f"unreadable: {error}"
    return frames


def backfill(
    root: Path, codes: Sequence[str], weeks: int, pause: float = PAUSE
) -> list[dict[str, Any]]:
    """Fetch the warehouse reports missing from the `weeks` weeks before the last completed one.

    Weeks already stored are not requested again. A refused or failed request ends the run; the
    weeks read so far are kept. Two weeks in a row without a usable page end the product: the
    site goes no further back, or answers with something else. A damaged weekly file is named
    and its week fetched again; a damaged backfill is named and left alone. The rows carry
    today's fetch time, so no earlier decision time ever sees them."""
    from finqc.ingest import macro, macro_batch  # `macro` registers this module

    latest = _friday()
    results: list[dict[str, Any]] = []
    for code in codes:
        result: dict[str, Any] = {"series": code, "added": 0, "no_report": [], "failed": {}}
        results.append(result)
        stop = False
        with macro_batch.series_lock(root, STOCK_HISTORY, code):
            stored = vintages(root / STOCK_HISTORY / code)
            old = _frames(stored[-1:], result["failed"])
            if stored and not old:
                continue
            weekly = _frames(vintages(root / "shfe_stock" / code), result["failed"])
            have = {d.isocalendar()[:2] for f in old + weekly for d in f["date"]}
            new: list[Fetched] = []
            misses = 0
            for n in range(1, weeks + 1):
                friday = latest - timedelta(weeks=n)
                if friday.isocalendar()[:2] in have:
                    misses = 0
                    continue
                found = None
                try:
                    found = _week(code, friday, pause)
                    if found is None:
                        result["no_report"].append(friday.isoformat())
                except (requests.RequestException, MacroError) as error:
                    result["failed"][friday.isoformat()] = str(error)
                    stop = True
                    break
                except Exception as error:  # noqa: BLE001 -- the other weeks are still wanted
                    result["failed"][friday.isoformat()] = str(error)
                if found is None:
                    misses += 1
                    if misses == 2:
                        break
                    continue
                misses = 0
                new.append(found)
            if new:
                frame = pd.concat([*old, *(f for _, f in new)]).sort_values("date")
                # File names carry whole seconds. Rounded up, no reading shows before it arrived.
                now = datetime.now(UTC) + timedelta(microseconds=999_999)
                record = macro.store(
                    root,
                    STOCK_HISTORY,
                    code,
                    new[0][0],
                    frame.reset_index(drop=True),
                    now.replace(microsecond=0),
                    columns=STOCK_COLUMNS,
                )
                result |= record | {"added": len(new)}
        if stop:
            break
    return results


SOURCES = {
    "shfe": Source(QUOTE_COLUMNS, ("weekly",), fetch),
    "shfe_stock": Source(STOCK_COLUMNS, tuple(STOCKS), fetch),
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Add past weeks of the SHFE warehouse reports to the stored ones."
    )
    parser.add_argument("--weeks", type=int, required=True, help="weeks before the current one")
    parser.add_argument("--series", nargs="+", choices=tuple(STOCKS), default=tuple(STOCKS))
    parser.add_argument("--root", type=Path, default=Path("data/macro"))
    parser.add_argument("--pause", type=float, default=PAUSE, help="seconds before a request")
    args = parser.parse_args(argv)
    if args.weeks < 1 or args.pause < 1:
        parser.error("--weeks and --pause must be at least 1")
    results = backfill(args.root, args.series, args.weeks, args.pause)
    for result in results:
        print(json.dumps(result, ensure_ascii=False))
    return int(len(results) < len(args.series) or any(r["failed"] for r in results))


if __name__ == "__main__":
    sys.exit(main())
