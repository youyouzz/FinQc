"""国家外汇管理局。中间价按每 100 美元、港元折人民币列示，新交易日在前；外储和银行收付取月度公告，黄金取官方储备资产表。

Migrated from PersonalAgent `sources/macro/safe.py`.
"""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Callable, Iterator
from datetime import date
from typing import Any
from urllib.parse import urljoin
from zipfile import BadZipFile

from finqc.ingest.macro_common import xlsx_grid

URL = "https://www.safe.gov.cn/AppStructured/hlw/RMBQuery.do"
FEEDS: dict[str, dict[str, Any]] = {
    "safe_fx": {
        "freq": "D",
        "fields": {
            "usd_cny": ("每美元人民币中间价", "元", "forex"),
            "hkd_cny": ("每港元人民币中间价", "元", "forex"),
        },
    },
    "safe_reserves": {
        "lag": 5,
        "freq": "M",
        "history": 13,
        "fields": {
            "reserves": ("月末外汇储备", "亿美元", "forex"),
        },
    },
    "safe_gold": {
        "lag": 5,
        "freq": "M",
        "history": 13,
        "fields": {
            "gold_ounces": ("月末黄金储备数量", "万盎司", "forex"),
            "gold_usd": ("月末黄金储备价值", "亿美元", "forex"),
        },
    },
    "safe_flows": {
        "lag": 9,
        "freq": "M",
        "history": 13,
        "fields": {
            "settled": ("银行结汇（当月）", "亿元", "forex"),
            "sold": ("银行售汇（当月）", "亿元", "forex"),
            "receipts": ("银行代客涉外收入（当月）", "亿元", "forex"),
            "payments": ("银行代客对外付款（当月）", "亿元", "forex"),
        },
    },
}


def fetch(feed_id: str, start: date, end: date, get: Callable[..., Any]) -> Any:
    """`safe_fx` returns a list (empty if SAFE has no quotes); monthly feeds a generator."""
    if feed_id == "safe_gold":
        return _gold(start, end, get)
    if feed_id != "safe_fx":
        return _monthly(feed_id, start, end, get)
    html = get(
        URL,
        data={
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "queryYN": "true",
        },
    )
    html = re.sub(r"<!--.*?-->", "", html, flags=re.DOTALL)
    if "没有查询到符合条件的数据" in html and "人民币汇率中间价列表" not in html:
        return []
    table = re.search(
        r'<table\b[^>]*\bid=["\']InfoTable["\'][^>]*>(.*?)</table>',
        html,
        re.DOTALL | re.IGNORECASE,
    )
    if not table:
        raise ValueError("外汇局未返回中间价表")
    headers = [
        s.strip()
        for s in re.findall(
            r"<th\b[^>]*>(.*?)</th>", table[1], re.DOTALL | re.IGNORECASE
        )
    ]
    day, usd, hkd = (headers.index(name) for name in ("日期", "美元", "港元"))
    rows = []
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table[1], re.DOTALL | re.IGNORECASE):
        cols = re.findall(r"<td\b[^>]*>(.*?)</td>", tr, re.DOTALL | re.IGNORECASE)
        if not cols:
            continue
        if len(cols) <= max(day, usd, hkd):
            raise ValueError("中间价表列不完整")
        when = date.fromisoformat(cols[day].strip())
        u, h = (round(float(cols[i]) / 100, 8) for i in (usd, hkd))
        if not (start <= when <= end and 1 < u < 20 and h > 0 and 6 < u / h < 10):
            raise ValueError("中间价日期、单位或交叉汇率异常")
        rows.append(
            {
                "period": when.isoformat(),
                "published": when.isoformat(),
                "url": URL,
                "values": {"usd_cny": u, "hkd_cny": h},
            }
        )
    if not rows or (end - start).days >= 28 and len(rows) < (end - start).days * 0.35:
        raise ValueError("中间价返回覆盖异常，暂不标记区间已检查")
    return rows


def _monthly(
    feed_id: str, start: date, end: date, get: Callable[..., Any]
) -> Iterator[dict[str, Any]]:
    root = "https://www.safe.gov.cn"
    path = "/safe/sjjd/index.html"
    reserve = feed_id == "safe_reserves"
    pattern = (
        r'href="(/safe/\d{4}/\d{4}/\d+\.html)"\s+title="国家外汇管理局公布'
        r"(\d{4})年(\d{1,2})月" + ("末外汇储备规模" if reserve else "银行结售汇")
    )
    for _ in range(8):
        index = get(root + path)
        if "数据解读" not in index:
            raise ValueError("外汇局数据解读栏目不可用")
        for link, year, month in re.findall(pattern, index):
            d = date(int(year), int(month), monthrange(int(year), int(month))[1])
            if d < start:
                return
            if d > end:
                continue
            raw = get(root + link)
            pub = re.search(r'name="PubDate" content="([\d-]+)', raw)
            body = re.sub(r"\s+|<[^>]+>", "", raw)
            label = f"{year}年{month}月"
            if reserve:
                match = re.search(label + r"末，我国外汇储备规模为([\d.]+)亿美元", body)
            else:
                match = re.search(
                    label + r"，银行结汇([\d.]+)亿元人民币，售汇([\d.]+)亿元人民币",
                    body,
                )
            if not pub or not match:
                raise ValueError(f"外汇局{label}公告日期、金额或单位不符")
            names = ("reserves",) if reserve else ("settled", "sold")
            values = dict(zip(names, map(float, match.groups())))
            if not reserve:
                flows = re.search(
                    label
                    + r"，银行代客涉外收入([\d.]+)亿元人民币，对外付款([\d.]+)亿元人民币",
                    body,
                )
                if flows:
                    values.update(receipts=float(flows[1]), payments=float(flows[2]))
            yield {
                "period": d.strftime("%Y-%m"),
                "published": pub[1],
                "url": root + link,
                "values": values,
            }
            if d == start:
                return
        more = re.search(r'href="(/safe/sjjd/index_\d+\.html)" title="下一页"', index)
        if not more:
            return
        path = more[1]


_GOLD_INDEX = "https://www.safe.gov.cn/safe/whcb/index.html"


def _gold_table(
    grid: dict[int, dict[str, str]], year: int
) -> dict[date, dict[str, float]]:
    def find(label):
        rows = [
            i for i, row in grid.items() if "".join(row.get("A", "").split()) == label
        ]
        if len(rows) != 1:
            raise ValueError(f"外汇局官方储备资产表缺少或重复列示{label}")
        return rows[0]

    find("官方储备资产")
    header, gold = find("项目Item"), find("4.黄金")
    result = {}
    # Each month spans USD and SDR columns. Read only the labelled USD column.
    for month in range(1, 13):
        column = chr(ord("B") + (month - 1) * 2)
        if (
            grid[header].get(column, "").strip() != f"{year}.{month:02}"
            or grid[header + 1].get(column, "").strip() != "亿美元"
        ):
            raise ValueError("外汇局官方储备资产表月份或币种不符")
        usd = grid[gold].get(column, "").strip()
        quantity = grid[gold + 2].get(column, "").strip()
        if not usd and not quantity:
            continue
        ounces = re.fullmatch(r"(\d+(?:\.\d+)?)万盎司", quantity)
        if not ounces or not re.fullmatch(r"\d+(?:\.\d+)?", usd):
            raise ValueError("外汇局黄金储备金额或数量单位不符")
        day = date(year, month, monthrange(year, month)[1])
        result[day] = {"gold_ounces": float(ounces[1]), "gold_usd": float(usd)}
    if not result:
        raise ValueError("外汇局黄金储备无有效月份")
    return result


def _gold(start: date, end: date, get: Callable[..., Any]) -> Iterator[dict[str, Any]]:
    links = re.findall(
        r'href="(/safe/\d{4}/\d{4}/\d+\.html)"\s+title="官方储备资产（(\d{4})年）"',
        get(_GOLD_INDEX),
    )
    years = {int(year): path for path, year in links}
    if not years:
        raise ValueError("未识别外汇局官方储备资产目录")
    for year in range(end.year, start.year - 1, -1):
        if year > max(years):
            continue
        page = get(urljoin(_GOLD_INDEX, years[year]))
        pub = re.search(r'name="PubDate" content="([\d-]+)', page)
        file = re.search(r'href="(/safe/file/file/\d{8}/\w+\.xlsx)"', page)
        if (
            not pub
            or not file
            or f'name="ArticleTitle" content="官方储备资产（{year}年）"' not in page
        ):
            raise ValueError("外汇局官方储备资产表标题、日期或附件不符")
        published = date.fromisoformat(pub[1])
        url = urljoin(_GOLD_INDEX, file[1])
        content = get(url, encoding="bytes")
        try:
            grid = xlsx_grid(content, "Sheet1")
        except (BadZipFile, SyntaxError, StopIteration) as exc:
            raise ValueError("未识别外汇局官方储备资产工作簿") from exc
        data = _gold_table(grid, year)
        if max(data) > published:
            raise ValueError("外汇局官方储备资产表版本日期早于观测期末")
        for day, values in data.items():
            if start <= day <= end:
                yield {
                    "period": day.strftime("%Y-%m"),
                    "published": published.isoformat(),
                    "url": url,
                    "values": values,
                }
