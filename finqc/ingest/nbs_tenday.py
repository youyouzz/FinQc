"""NBS ten-day market prices of producer goods: two steel, two coking and two other coal lines.

"流通领域重要生产资料市场价格变动情况" covers the first, middle or last ten days of a month and
comes out on the 4th, 14th or 24th, later around holidays. It is signed by 中国统计信息服务中心 and
卓创资讯; each row keeps the number of its byline in `SIGNERS`. Only the numbers of six products
are stored, with the address of the page.

Prices are dealers' nationwide wholesale and sales prices including freight, margin and tax.
They are not mine or port prices, and thermal coal here is not what a miner earns on its
long-term contracts. SHFE rebar and hot coil are closing and settlement prices of one contract
month at its delivery places: compare the direction, do not read the difference as a basis.

A column stands for one product and one specification. When the bureau changes a specification the
column is left empty, with a warning, so two goods are never joined into one line. Use the
published change: the bureau computes it on a comparable basis, two printed levels are not.
"""

from __future__ import annotations

import re
import sys
import unicodedata
from datetime import date, datetime, timedelta
from itertools import islice
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from finqc.ingest.china import web
from finqc.ingest.china.nbs import _text
from finqc.ingest.china.nbs_property import (
    URL,
    article,
    number,
    published_at,
    read,
    releases,
    single,
    tables,
)
from finqc.ingest.china.storage import month_end
from finqc.ingest.macro_common import Fetched, MacroError, Source

#: Number stored with each row -> byline as printed, and how to cite it. Add a new number when
#: the byline changes; editing an old one would relabel stored rows.
SIGNERS = {
    1: (
        "中国统计信息服务中心卓创资讯",
        "国家统计局网站，中国统计信息服务中心、卓创资讯",
    )
}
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
#: Vintages hold numbers only: publication time as YYYYMMDDHHMM, the date and serial number in
#: the page's address, which cannot be derived from the period, and the byline's number.
PAGE = ("published", "page_day", "page_id", "signed")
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


def _whole(value: Any) -> int | None:
    """A stored whole number, None for a gap, a fraction or an infinity. Nothing is rounded."""
    try:
        return int(value) if float(value).is_integer() else None
    except (TypeError, ValueError):
        return None


def _time(value: Any, form: str, digits: int) -> pd.Timestamp | None:
    """A time stored as digits, None when the cell does not hold one."""
    text = str(_whole(value))
    stamp = pd.to_datetime(text, format=form, errors="coerce")
    return None if pd.isna(stamp) or len(text) != digits else stamp


def released(row: pd.Series) -> pd.Timestamp | None:
    """The release time printed on the page of a stored row, in Shanghai time."""
    return _time(row["published"], "%Y%m%d%H%M", 12)


def fault(row: pd.Series) -> str | None:
    """Which part of a row's page is unusable. A price without its page cannot be cited."""
    bad = {
        "发布时间": released(row) is None,
        "原页日期": _time(row["page_day"], "%Y%m%d", 8) is None,
        "原页编号": (_whole(row["page_id"]) or 0) <= 0,
        "署名": row["signed"] not in SIGNERS,
    }
    names = [name for name, wrong in bad.items() if wrong]
    return "原页信息不可用：" + "、".join(names) if names else None


def _plain(text: str) -> str:
    """One form for full-width and half-width characters, without footnote marks such as 注2.

    Sizes, grades and heat values stay as they are: those are different goods."""
    return re.sub(r"注\d+", "", unicodedata.normalize("NFKC", text))


def signed(page: str) -> float:
    """Number of the page's byline. An unknown one stops the source until it is added."""
    text = re.sub("[、，]", "", _text(page))
    found = [key for key, (byline, _) in SIGNERS.items() if byline in text]
    if len(found) != 1:
        raise ValueError("统计局旬价稿署名变化")
    return float(found[0])


def _printed(rows: list[list[str]]) -> dict[tuple[str, str], list[str]]:
    """Cells by product and specification, for every specification of the wanted products."""
    names = {name for name, _ in PRODUCTS.values()}
    found: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        match = re.fullmatch(r"([^(]+)\((.+)\)", _plain(row[0])) if row else None
        if match is None or match[1] not in names:
            continue
        cells = [_plain(cell) for cell in row[1:]]
        if found.setdefault((match[1], match[2]), cells) != cells:
            raise ValueError(f"统计局旬价同一规格有两个读数：{row[0]}")
    return found


def parse(page: str, last: date) -> dict[str, float]:
    copies = []
    changed = {}
    for caption, rows in tables(page):
        head = [_plain(cell) for cell in rows[0]] if rows else []
        if head[:1] != ["产品名称"]:
            continue
        if head[1:] != [
            "单位",
            "本期价格(元)",
            "比上期价格涨跌(元)",
            "涨跌幅(%)",
        ]:
            raise ValueError("统计局旬价表列顺序变化")
        if period(caption) != last:
            raise ValueError("统计局旬价表期次不符")
        printed = _printed(rows[1:])
        values: dict[str, float] = {}
        for key, (name, spec) in PRODUCTS.items():
            cells = printed.get((name, _plain(spec)))
            if cells is None:
                others = "、".join(other for found, other in printed if found == name)
                changed[name] = f"由“{spec}”变为“{others or '未列出'}”"
                continue
            numbers = [number(cell) for cell in cells[1:]]
            if len(numbers) != 3 or cells[0] != "吨" or None in numbers:
                raise ValueError(f"统计局旬价单位或数值异常：{name}")
            values |= {
                key + field: x
                for field, x in zip(FIELDS, numbers, strict=True)
                if x is not None
            }
            if values[key] <= 0:
                raise ValueError(f"统计局旬价单位或数值异常：{name}")
        if not values:
            raise ValueError("统计局旬价表没有可用品种")
        copies.append(values)
    for name, how in changed.items():
        print(f"nbs_tenday: {last} {name}规格{how}，本期留空", file=sys.stderr)
    return single(copies, "旬价表") | {"signed": signed(page)}


def fetch(series: str) -> Fetched:
    """The latest `KEEP` ten-day periods, one row each, dated by the period's last day."""
    get = web.Client()  # the one the bulletins use: an answer of the site is never asked for again
    start = datetime.now(ZoneInfo("Asia/Shanghai")).date() - timedelta(days=75)
    rows: list[dict[str, Any]] = []
    for last, day, address in islice(releases(get, start, period), KEEP):
        page = read(get, address, article(day, period, last))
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
    rows.sort(key=lambda row: row["date"])  # an old period may come out late
    frame = pd.DataFrame(rows).reindex(columns=["date", *COLUMNS])
    return rows[-1]["address"], frame


SOURCES = {"nbs_tenday": Source(COLUMNS, ("prices",), fetch, fault)}
