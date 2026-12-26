"""NBS ten-day market prices of producer goods: two steel, two coking and two other coal lines.

"流通领域重要生产资料市场价格变动情况" covers the first, middle or last ten days of a month and
comes out on the 4th, 14th or 24th, later around holidays. It is signed by 中国统计信息服务中心 and
卓创资讯 (`SIGNED`); only the numbers of six products are stored, with the address of the page.

Prices are dealers' nationwide wholesale and sales prices including freight, margin and tax.
They are not mine or port prices, and thermal coal here is not what a miner earns on its
long-term contracts.

A column stands for one product and one specification. When the bureau changes a specification the
column is left empty, with a warning, so two goods are never joined into one line. Use the
published change: the bureau computes it on a comparable basis, two printed levels are not.
"""

from __future__ import annotations

import re
import sys
from datetime import date, datetime, timedelta
from itertools import islice
from zoneinfo import ZoneInfo

import pandas as pd

from finqc.ingest.china.nbs_property import (
    URL,
    number,
    published_at,
    releases,
    single,
    tables,
)
from finqc.ingest.china.storage import month_end
from finqc.ingest.macro_common import Fetched, MacroError, Source, http_get

SIGNED = "国家统计局网站，中国统计信息服务中心、卓创资讯"
UNIT = "元/吨"
#: Column -> product and specification as printed, after `nbs._text`.
PRODUCTS = {
    "rebar": ("螺纹钢", "Φ20mm，HRB400E"),
    "hot_coil": ("热轧普通板卷", "4.75-11.5mm，Q235"),
    "coking_coal": ("焦煤", "主焦煤"),
    "coke": ("焦炭", "准一级冶金焦"),
    "anthracite": ("无烟煤", "洗中块"),
    "sx5500": ("山西优混", "5500大卡"),
}
FIELDS = ("", "_change", "_pct")
#: Vintages hold numbers only: publication time as YYYYMMDDHHMM, and the date and serial number
#: in the page's address, which cannot be derived from the period.
PAGE = ("published", "page_day", "page_id")
COLUMNS = tuple(key + field for key in PRODUCTS for field in FIELDS) + PAGE
#: Releases read each time, a month of them. A weekly job that misses two runs loses nothing.
KEEP = 3


def period(title: str) -> date | None:
    """Last day of the ten-day period named in a title."""
    match = re.search(
        r"(\d{4})年(\d{1,2})月([上中下])旬流通领域重要生产资料市场价格变动情况", title
    )
    if not match:
        return None
    end = month_end(int(match[1]), int(match[2]))
    return {"上": end.replace(day=10), "中": end.replace(day=20), "下": end}[match[3]]


def url(page_day: float, page_id: float) -> str:
    return f"{URL}{int(page_day) // 100}/t{int(page_day)}_{int(page_id)}.html"


def _plain(text: str) -> str:
    """Older pages use half-width punctuation and footnote marks such as 注2."""
    return re.sub(r"注\d+", "", text.translate(str.maketrans("(),", "（），")))


def parse(page: str, last: date) -> dict[str, float]:
    copies = []
    changed = {}
    for caption, rows in tables(page):
        head = [_plain(cell) for cell in rows[0]] if rows else []
        if head[:1] != ["产品名称"]:
            continue
        if head[1:] != [
            "单位",
            "本期价格（元）",
            "比上期价格涨跌（元）",
            "涨跌幅（%）",
        ]:
            raise ValueError("统计局旬价表列顺序变化")
        if period(caption) != last:
            raise ValueError("统计局旬价表期次不符")
        printed: dict[str, tuple[str, list[str]]] = {}
        for row in rows[1:]:
            match = re.fullmatch(r"([^（]+)（(.+)）", _plain(row[0]))
            if match and len(row) == 5:
                printed[match[1]] = match[2], row[1:]
        values = {}
        for key, (name, spec) in PRODUCTS.items():
            found, cells = printed.get(name, ("未列出", []))
            if found != spec:
                changed[name] = f"由“{spec}”变为“{found}”"
                continue
            numbers = [number(cell) for cell in cells[1:]]
            if cells[0] != "吨" or None in numbers or not numbers[0]:
                raise ValueError(f"统计局旬价单位或数值异常：{name}")
            values |= {
                key + field: x
                for field, x in zip(FIELDS, numbers, strict=True)
                if x is not None
            }
        if not values:
            raise ValueError("统计局旬价表没有可用品种")
        copies.append(values)
    for name, how in changed.items():
        print(f"nbs_tenday: {last} {name}规格{how}，本期留空", file=sys.stderr)
    return single(copies, "旬价表")


def fetch(series: str) -> Fetched:
    """The latest `KEEP` ten-day periods, one row each, dated by the period's last day."""

    def get(address: str) -> str:
        return http_get(address).content.decode("utf-8-sig")

    start = datetime.now(ZoneInfo("Asia/Shanghai")).date() - timedelta(days=75)
    rows = []
    for last, day, address in islice(releases(get, start, period), KEEP):
        page = get(address)
        when = published_at(page, day, address)
        page_day, page_id = re.findall(r"t(\d{8})_(\d+)\.html$", address)[0]
        rows.append(
            {
                "date": last,
                **parse(page, last),
                "published": float(f"{when:%Y%m%d%H%M}"),
                "page_day": float(page_day),
                "page_id": float(page_id),
                "address": address,
            }
        )
    if len(rows) < KEEP:
        raise MacroError(f"only {len(rows)} ten-day releases in the NBS list")
    frame = pd.DataFrame(rows[::-1]).reindex(columns=["date", *COLUMNS])
    return rows[0]["address"], frame


SOURCES = {"nbs_tenday": Source(COLUMNS, ("prices",), fetch)}
