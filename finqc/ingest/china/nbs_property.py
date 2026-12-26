"""统计局每月两份房地产稿：“全国房地产市场基本情况”和“70 个大中城市商品住宅销售价格”。

两份稿不在经济运行发布会栏目，从“最新发布”目录按标题查找。取初次发布值，按统计期末筛选。
目录重复或不再往前就报错，只停当前这一组。统计局网站的每次请求都经过这里的 `read`，经济运行稿、
海关、工业和旬价也一样。正常返回而且有要取的目录或稿件，才算正常。正常返回但正文是 0 字节，只停当前这一组。
其余情况，包括任何 4xx、5xx 和连接失败，一小时内都不再请求这个网站。真的改了版面也这样处理：分不清是改版还是
验证页时，宁可停一轮。

到位资金是年初至当月累计，1—2 月合并发布，没有单独 1 月。同比取公布的可比口径。二手房网签首期是
2026 年 1—8 月，2026 年 9 月 15 日公布，更早各期一律留空，不拼接其他来源。施工、新开工、竣工、待售和
销售已在经济运行稿的附表里，这里不重复取。

70 城稿只有逐城指数，没有各线城市平均。存涨、平、跌城数和 70 城变动幅度的中位数，不存逐城指数。
2026 年 1 月起改用 2025 年基期和新权数，只取此后各期，不与旧权数相接。
"""

from __future__ import annotations

import re
import time
import zlib
from collections.abc import Callable, Iterator
from datetime import date, datetime
from statistics import median
from typing import Any

from . import nbs
from .storage import LOCAL, month_end
from .web import OffSite, Stopped

URL = "https://www.stats.gov.cn/sj/zxfb/"
#: Thirteen months of releases take about 14 list pages.
MAX_PAGES = 30
#: Seconds to wait after each request that reached the site.
PAUSE = 2.0
CITIES = 70

_FUNDS = {
    "房地产开发企业本年到位资金（亿元）": ("property_funds", "房企到位资金"),
    "国内贷款": ("property_loans", "到位资金中的国内贷款"),
    "利用外资": ("property_foreign", "到位资金中的利用外资"),
    "自筹资金": ("property_self_raised", "到位资金中的自筹资金"),
    "定金及预收款": ("property_deposits", "到位资金中的定金及预收款"),
    "个人按揭贷款": ("property_mortgages", "到位资金中的个人按揭贷款"),
}
_RESALE = {"二手房交易网签面积（万平方米）": ("resale_area", "城镇二手房网签面积")}
#: First period with resales, published on 2026-09-15.
RESALE_FROM = date(2026, 8, 31)
#: Rows a release may omit or print without a number.
_OPTIONAL = {"property_foreign", "resale_area"}
_HOMES = {"新建商品": ("new_home", "新建商品住宅"), "二手": ("resale_home", "二手住宅")}
_CHANGES = {"mom": "环比", "yoy": "同比"}

FEEDS: dict[str, dict[str, Any]] = {
    "nbs_property": {
        "version": "nbs_property@1",
        "lag": 13,
        "freq": "M",
        "history": 13,
        "skip_months": (1,),
        "since": dict.fromkeys(("resale_area", "resale_area_yoy"), f"{RESALE_FROM:%Y-%m}"),
        "fields": {
            key + suffix: (label + name, unit or level, "property")
            for rows, level in ((_FUNDS, "亿元"), (_RESALE, "万平方米"))
            for key, label in rows.values()
            for suffix, name, unit in (("", "（累计）", ""), ("_yoy", "累计同比", "%"))
        },
    },
    "nbs_home_prices": {
        "version": "nbs_home_prices@1",
        "lag": 13,
        "freq": "M",
        "history": 12,
        "fields": {
            f"{home}_{change}_{key}": (f"{label}{span}{name}", unit, "property")
            for home, label in _HOMES.values()
            for change, span in _CHANGES.items()
            for key, name, unit in (
                ("up", "上涨城数", "城"),
                ("flat", "持平城数", "城"),
                ("down", "下跌城数", "城"),
                ("median", "变动的 70 城中位数", "%"),
            )
        },
    },
}


# ---- the site, shared with nbs, nbs_industry and finqc.ingest.nbs_tenday -----------------


#: When and why the site turned a request away. It holds for `REFUSAL` seconds, longer than a
#: run takes, so a process that stays up asks again later.
_refused: list[tuple[float, str]] = []
REFUSAL = 3600.0

_LINK = r"""href=["']\./(\d{6}/t\d{8}_\d+\.html)["']"""


def entries(index: str) -> Iterator[tuple[date, str, str]]:
    """Publication day, address and code of each item of a list that has a release and a day."""
    for item in re.findall(r"<li\b[^>]*>(.*?)</li>", index, re.DOTALL | re.IGNORECASE):
        link, stamp = re.search(_LINK, item), re.search(r"\d{4}-\d{2}-\d{2}", item)
        if link and stamp:
            yield date.fromisoformat(stamp[0]), link[1], item


def _stamp(page: str, day: date) -> re.Match | None:
    """The publication time, in the header or above the text. Older releases have only that."""
    return re.search(
        rf"""(?:name=["']PubDate["']\s+content=["']|>\s*)({day:%Y/%m/%d} \d{{2}}:\d{{2}})""",
        page,
        re.IGNORECASE,
    )


def article[T](day: date, read_title: Callable[[str], T], expected: T) -> Callable[[str], bool]:
    """Whether a page is the release that was asked for: titles that read as expected, published
    on the day in the list, and figures in a table or in the text.

    `read_title` returns nothing for a title of another kind, such as the name of the site. All
    the others have to agree. The parsers hold the names of the tables to the same period."""

    def wanted(page: str) -> bool:
        header = r"""name=["']ArticleTitle["']\s+content=["']([^"']+)|<title[^>]*>(.*?)</title>"""
        found = re.finditer(header, page, re.DOTALL | re.IGNORECASE)
        titles = [nbs._text(match[1] or match[2] or "") for match in found]
        if {read_title(t) or None for t in titles} - {None} != {expected} or not _stamp(page, day):
            return False
        # Titles have figures too: 增长4.6%.
        body = re.sub(r"(?is)<(script|style|title)\b.*?</\1>", "", page)
        text = nbs._text(body)
        for title in titles:
            text = text.replace(title.removesuffix("-国家统计局"), "")
        cell = r"<td\b[^>]*>(?:\s|&nbsp;|<[^>]+>)*-?\d+(?:\.\d+)?(?:\s|&nbsp;|<[^>]+>)*</td>"
        return bool(
            re.search(r"\d(?:%|‰|万|亿|元|个百分点)", text)
            or re.search(cell, body, re.IGNORECASE)
        )

    return wanted


def read(get: Callable[[str], str], url: str, wanted: Callable[[str], object]) -> str:
    """One list or release of the site, with a pause after each request that was not a cache hit.

    Every request to the site goes through here. The first refusal ends them for the rest of the
    run, for the bulletins and the ten-day prices alike.

    `wanted` tells whether the page has what its reader came for. An answer of no bytes at all
    only fails the group that asked for it. Everything else counts as a refusal: any HTTP error,
    a failed connection, a blank page or one without what was wanted. That includes a release in
    a new layout: a check cannot be told from it for certain, and stopping once too often costs
    a day, asking on could cost the access."""
    if _refused and time.monotonic() - _refused[0][0] >= REFUSAL:
        _refused.clear()
    if _refused:
        raise Stopped(f"统计局本轮已停止访问，不再请求（{_refused[0][1]}）")
    before = getattr(get, "requests", None)
    try:
        page = get(url)
    except Stopped:  # nothing was asked for
        raise
    except (UnicodeDecodeError, OffSite):
        page = "?"  # not text, or a redirect to another site
    except (EOFError, zlib.error) as error:
        # A cut gzip body. The updater would not catch these and every later group would be lost.
        _refused.append((time.monotonic(), "页面传输不完整"))
        raise ValueError(f"统计局页面传输不完整：{url}") from error
    except Exception as error:
        status = getattr(error, "code", None)
        _refused.append((time.monotonic(), f"HTTP {status}" if status else "请求失败"))
        raise
    finally:
        if before is None or getattr(get, "requests", None) != before:
            time.sleep(PAUSE)
    if not page:
        raise ValueError(f"统计局返回空页：{url}")
    try:
        found = page != "?" and wanted(page)
    except ValueError:  # a day or a month that is none
        found = False
    if not found:
        _refused.append((time.monotonic(), "返回的页面里没有要取的目录或稿件"))
        raise ValueError(f"统计局返回的页面里没有要取的目录或稿件，可能要求验证，也可能改了版面：{url}")
    return page


def _titled(index: str) -> list[tuple[date, str, str]]:
    return [
        (day, URL + path, nbs._text(title[3]))
        for day, path, item in entries(index)
        if (title := re.search(_LINK + r"""[^>]*?\btitle=(["'])(.*?)\2""", item, re.DOTALL))
    ]


def listing(index: str) -> list[tuple[date, str, str]]:
    """Publication day, address and title of each release on one page, newest first."""
    found = _titled(index)
    days = [day for day, _, _ in found]
    if days != sorted(days, reverse=True):
        raise ValueError("统计局最新发布目录顺序异常")
    return found


def releases(
    get: Callable[[str], str], start: date, period: Callable[[str], date | None]
) -> Iterator[tuple[date, date, str]]:
    """Walk the list back and yield (period end, publication day, address), newest first.

    `period` reads the period end from a title, None for other releases. A release follows its
    period, so the walk ends at the first one published by `start`. A release may come out late,
    so the caller still checks the period. A list that stops moving back is an error."""
    seen: dict[date, str] = {}
    links: set[str] = set()
    oldest = date.max
    for page in range(MAX_PAGES):
        found = listing(read(get, URL + (f"index_{page}.html" if page else ""), _titled))
        # A release published during the walk shifts entries to the next page, so an overlap is
        # normal and a page without anything new is not.
        if links.issuperset(url for _, url, _ in found):
            raise ValueError(f"统计局最新发布目录第 {page + 1} 页与前面重复")
        if found[-1][0] > oldest:
            raise ValueError(f"统计局最新发布目录第 {page + 1} 页没有往前推进")
        oldest = found[-1][0]
        for published, url, title in found:
            links.add(url)
            if published <= start:
                return
            last = period(title)
            if last is None or seen.get(last) == url:
                continue
            if last in seen:
                raise ValueError(f"统计局 {title} 目录期次重复")
            seen[last] = url
            yield last, published, url
    raise ValueError(f"统计局最新发布目录翻了 {MAX_PAGES} 页仍未到 {start}")


def published_at(page: str, day: date, url: str) -> datetime:
    """Publication time on the article. The address may carry an earlier date."""
    stamp = _stamp(page, day)
    if stamp is None:
        raise ValueError(f"统计局稿件发布日期不符：{url}")
    try:
        return datetime.strptime(stamp[1], "%Y/%m/%d %H:%M").replace(tzinfo=LOCAL)
    except ValueError as error:
        raise ValueError(f"统计局稿件发布时间不成立：{stamp[1]}") from error


def _now() -> datetime:
    return datetime.now(LOCAL)


def is_out(page: str, day: date, url: str, get: object) -> bool:
    """Whether the release time printed on a page has come, by the clock of the run if `get` has
    one. The store keeps the day only, so a page that is up early waits for the next check."""
    return published_at(page, day, url) <= (getattr(get, "now", None) or _now())


def tables(page: str) -> Iterator[tuple[str, list[list[str]]]]:
    """Text just before each table, and its rows. The page repeats every table for phones."""
    for table in re.finditer(r"<table\b.*?</table>", page, re.DOTALL | re.IGNORECASE):
        rows = [
            [
                nbs._text(cell)
                for cell in re.findall(
                    r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.DOTALL | re.IGNORECASE
                )
            ]
            for row in re.findall(
                r"<tr\b[^>]*>(.*?)</tr>", table[0], re.DOTALL | re.IGNORECASE
            )
        ]
        before = page[max(0, table.start() - 20_000) : table.start()]
        yield nbs._text(before)[-80:], rows


def single[T](copies: list[T], name: str) -> T:
    """The one reading shared by the desktop and phone copies of a table."""
    if not copies:
        raise ValueError(f"未找到统计局{name}")
    if any(copy != copies[0] for copy in copies):
        raise ValueError(f"统计局{name}在同一页内不一致")
    return copies[0]


def number(cell: str) -> float | None:
    return float(cell) if re.fullmatch(r"-?\d+(?:\.\d+)?", cell) else None


# ---- 房地产市场基本情况 ------------------------------------------------------------------


def _year_to_date(text: str, name: str) -> date | None:
    match = re.search(
        rf"(\d{{4}})年(?:(?:1-)?(\d{{1,2}})月份|(一季度|上半年|前三季度))?{name}", text
    )
    if not match:
        return None
    month = {"一季度": 3, "上半年": 6, "前三季度": 9, None: 12}[match[3]]
    return month_end(int(match[1]), int(match[2] or month))


def _readings(rows: list[list[str]]) -> dict[str, list[str]]:
    """Cells of the wanted rows by their full label.

    Funding sources count only directly below their total. Rows such as 住宅 repeat under
    several totals and are not read."""
    total, *sources = _FUNDS
    found: dict[str, list[str]] = {}
    grouped = set()
    inside = False
    for row in rows[1:]:
        label = re.sub(r"^其中[：:]", "", row[0]) if row else ""
        inside = label == total or (inside and label in sources)
        if inside:
            grouped.add(label)
        if label not in _FUNDS and label not in _RESALE:
            continue
        if found.setdefault(label, row[1:]) != row[1:]:
            raise ValueError(f"统计局房地产附表同一指标有两个读数：{label}")
    return {k: v for k, v in found.items() if k in grouped or k not in sources}


def _funds(page: str, last: date) -> dict[str, float]:
    copies = []
    wanted = _FUNDS | (_RESALE if last >= RESALE_FROM else {})
    for caption, rows in tables(page):
        if not rows or rows[0] != ["指标", "绝对量", "同比增长（%）"]:
            continue
        if _year_to_date(caption, "全国房地产开发和销售情况$") != last:
            raise ValueError("统计局房地产附表年份或月份不符")
        data = _readings(rows)
        values = {}
        for label, (key, _) in wanted.items():
            cells = data.get(label)
            if cells is None and key in _OPTIONAL:
                continue
            if cells is None or len(cells) != 2:
                raise ValueError(f"统计局房地产附表指标、单位或数值异常：{label}")
            for name, cell in zip((key, key + "_yoy"), cells, strict=True):
                value = number(cell)
                if value is not None and (value >= 0 or name != key):
                    values[name] = value
                elif (
                    value is not None
                    or key not in _OPTIONAL
                    or cell not in ("", "…", "-")
                ):
                    raise ValueError(f"统计局房地产附表指标、单位或数值异常：{label}")
        parts = [values.get(key, 0) for key, _ in _FUNDS.values()]
        if sum(parts[1:]) > parts[0] + len(parts):  # 亿元取整
            raise ValueError("到位资金分项之和大于合计")
        copies.append(values)
    return single(copies, "房地产开发和销售附表")


# ---- 70 个大中城市住宅价格 ----------------------------------------------------------------


def _month(text: str) -> date | None:
    match = re.search(
        r"(\d{4})年(\d{1,2})月份?70个大中城市商品住宅销售价格变动情况", text
    )
    return month_end(int(match[1]), int(match[2])) if match else None


def _cities(rows: list[list[str]]) -> dict[str, list[str]]:
    """Each city's printed monthly and yearly index.

    Two half-tables of 35 cities side by side. January has no year-to-date column."""
    half = len(rows[0]) // 2 if len(rows) > 2 else 0
    if (
        not half
        or rows[0] != rows[0][:half] * 2
        or rows[0][:3] != ["城市", "环比", "同比"]
        or rows[1] != rows[1][: half - 1] * 2
        or rows[1][:2] != ["上月=100", "上年同月=100"]
    ):
        raise ValueError("统计局 70 城价格表列顺序变化")
    cells = [
        row[i : i + half] for row in rows[2:] if len(row) == 2 * half for i in (0, half)
    ]
    table = {cell[0]: cell[1:3] for cell in cells}
    if len(cells) != CITIES or len(table) != CITIES or "" in table:
        raise ValueError(
            f"统计局 70 城价格表读到 {len(cells)} 城，城名有空缺、重复或遗漏"
        )
    return table


def _breadth(home: str, cities: dict[str, list[str]]) -> dict[str, float]:
    """Cities are counted on the printed index; only the median is rounded."""
    values: dict[str, float] = {}
    for col, change in enumerate(_CHANGES):
        cells = [number(row[col]) for row in cities.values()]
        index = [x for x in cells if x is not None and 50 < x < 200]
        if len(index) != CITIES:
            raise ValueError("统计局 70 城价格指数异常")
        values |= {
            f"{home}_{change}_up": sum(x > 100 for x in index),
            f"{home}_{change}_flat": sum(x == 100 for x in index),
            f"{home}_{change}_down": sum(x < 100 for x in index),
            f"{home}_{change}_median": round(median(index) - 100, 2),
        }
    return values


def _homes(page: str, last: date) -> dict[str, float]:
    copies: dict[str, list[dict[str, list[str]]]] = {name: [] for name in _HOMES}
    for caption, rows in tables(page):
        # The tables by dwelling size end in 分类指数 and are skipped.
        match = re.search(
            r"(\d{4})年(\d{1,2})月份?70个大中城市(新建商品|二手)住宅销售价格指数$",
            caption,
        )
        if not match:
            continue
        if month_end(int(match[1]), int(match[2])) != last:
            raise ValueError("统计局 70 城价格表年份或月份不符")
        copies[match[3]].append(_cities(rows))
    found = {name: single(copies[name], f"70 城{name}住宅价格表") for name in _HOMES}
    if len({frozenset(table) for table in found.values()}) != 1:
        raise ValueError("统计局 70 城新建和二手两张表的城市不同")
    result: dict[str, float] = {}
    for name, (home, _) in _HOMES.items():
        result |= _breadth(home, found[name])
    return result


_RELEASES: dict[str, tuple[Callable, Callable, date]] = {
    "nbs_property": (
        lambda title: _year_to_date(title, "全国房地产市场基本情况"),
        _funds,
        date(2024, 1, 1),
    ),
    "nbs_home_prices": (_month, _homes, date(2026, 1, 31)),
}


def fetch(
    feed_id: str, start: date, end: date, get: Callable[..., Any]
) -> Iterator[dict[str, Any]]:
    period, parse, first = _RELEASES[feed_id]
    start = max(start, first)
    if end < start:
        return
    for last, published, url in releases(get, start, period):
        if not start <= last <= end:
            continue
        page = read(get, url, article(published, period, last))
        if is_out(page, published, url, get):
            yield {
                "period": last.strftime("%Y-%m"),
                "published": published.isoformat(),
                "url": url,
                "values": parse(page, last),
            }
        if last == start:
            return
