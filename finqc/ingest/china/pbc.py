"""人民银行金融统计报告及金融机构人民币信贷收支表。

Migrated from PersonalAgent `sources/macro/pbc.py`.
"""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Callable, Iterator
from datetime import date
from html import unescape
from html.parser import HTMLParser
from typing import Any
from unicodedata import normalize
from urllib.parse import urljoin

from . import comparison

INDEX = "https://www.pbc.gov.cn/diaochatongjisi/116219/116225/index.html"
FEEDS: dict[str, dict[str, Any]] = {
    "pbc_money": {
        "lag": 8,
        "freq": "M",
        "optional": {f"{i:02}": ("fx_reserves",) for i in range(1, 13) if i % 3},
        "announced": {
            f"{key}_yoy_diff": f"{key}_ytd"
            for key in ("tsf_flow", "real_rmb_loans", "corp_bond_net", "gov_bond_net", "equity")
        },
        "fields": {
            "m0": ("M0余额", "万亿元", "money"),
            "m0_yoy": ("M0余额同比", "%", "money"),
            "m1": ("M1余额（新口径）", "万亿元", "money"),
            "m1_yoy": ("M1余额同比（新口径）", "%", "money"),
            "m2": ("M2余额", "万亿元", "money"),
            "m2_yoy": ("M2余额同比", "%", "money"),
            "loans": ("人民币贷款余额", "万亿元", "debt"),
            "loans_yoy": ("人民币贷款余额同比", "%", "debt"),
            "deposits": ("人民币存款余额", "万亿元", "money"),
            "deposits_yoy": ("人民币存款余额同比", "%", "money"),
            "household_loans_ytd": ("住户人民币贷款年内累计增减", "万亿元", "debt"),
            "hh_short_ytd": ("住户人民币短期贷款累计增减", "万亿元", "debt"),
            "hh_ml_ytd": ("住户人民币中长期贷款累计增减", "万亿元", "debt"),
            "hh_deposits_ytd": ("住户人民币存款累计增减", "万亿元", "money"),
            "nonbank_deposits_ytd": (
                "非银行业金融机构人民币存款累计增减",
                "万亿元",
                "money",
            ),
            "corp_loans_ytd": ("企（事）业单位人民币贷款累计增减", "万亿元", "debt"),
            "corp_short_ytd": ("企（事）业单位短期贷款累计增减", "万亿元", "debt"),
            "corp_ml_ytd": ("企（事）业单位中长期贷款累计增减", "万亿元", "debt"),
            "bills_ytd": ("企（事）业单位票据融资累计增减", "万亿元", "debt"),
            "tsf_flow_ytd": ("社会融资规模累计增量", "万亿元", "debt"),
            "gov_bond_net_ytd": ("政府债券累计净融资", "万亿元", "debt"),
            "gov_bond_net_yoy_diff": (
                "政府债券累计净融资同比增减（公报）",
                "亿元",
                "debt",
            ),
            "real_rmb_loans_ytd": (
                "对实体经济发放的人民币贷款累计增减",
                "万亿元",
                "debt",
            ),
            "corp_bond_net_ytd": ("企业债券累计净融资", "万亿元", "debt"),
            "equity_ytd": ("非金融企业境内股票融资（累计）", "万亿元", "debt"),
            "tsf_flow_yoy_diff": ("社会融资规模增量同比增减（公报）", "亿元", "debt"),
            "real_rmb_loans_yoy_diff": (
                "对实体经济发放的人民币贷款同比增减（公报）",
                "亿元",
                "debt",
            ),
            "corp_bond_net_yoy_diff": (
                "企业债券累计净融资同比增减（公报）",
                "亿元",
                "debt",
            ),
            "equity_yoy_diff": ("非金融企业境内股票融资同比增减（公报）", "亿元", "debt"),
            "tsf": ("社会融资规模存量", "万亿元", "debt"),
            "tsf_yoy": ("社会融资规模存量同比", "%", "debt"),
            "gov_bonds": ("社融中政府债券余额", "万亿元", "debt"),
            "gov_bonds_yoy": ("社融中政府债券余额同比", "%", "debt"),
            "fx_reserves": ("央行季末外汇储备余额", "万亿美元", "money"),
            "interbank_rate": ("同业拆借月加权平均利率", "%", "money"),
            "repo_rate": ("质押式回购月加权平均利率", "%", "money"),
        },
    },
    "pbc_household": {
        "lag": 12,
        "freq": "M",
        "history": 13,
        "fields": {
            "hh_deposits": ("住户存款余额", "亿元", "money"),
            "hh_demand": ("住户活期存款余额", "亿元", "money"),
            "hh_time_other": ("住户定期及其他存款余额", "亿元", "money"),
            "hh_loans": ("住户贷款余额", "亿元", "debt"),
            "hh_short": ("住户短期贷款余额", "亿元", "debt"),
            "hh_short_consumer": ("住户短期消费贷款余额", "亿元", "debt"),
            "hh_short_operating": ("住户短期经营贷款余额", "亿元", "debt"),
            "hh_ml": ("住户中长期贷款余额", "亿元", "debt"),
            "hh_ml_consumer": ("住户中长期消费贷款余额", "亿元", "debt"),
            "hh_ml_operating": ("住户中长期经营贷款余额", "亿元", "debt"),
        },
    },
}

_MONTHS = {"一季度": 3, "第一季度": 3, "上半年": 6, "前三季度": 9, "全年": 12, "": 12}
_NUMBER = r"(\d+(?:\.\d+)?)"
_LOWER = frozenset({"减少", "-", "−"})
_AMOUNT = rf"(?P<amount>{comparison.NUMBER})(?P<unit>万?亿元)"
_RISE = "(?P<sign>增加|减少)"
_NET = "净融资为?(?P<sign>[-−+]?)"
#: The flows with an announced difference: words that betray the item, name up to the amount.
#: The name of the total has the span of the release in front.
_FLOWS = {
    "tsf_flow": ("社会融资规模增量", "为(?P<sign>[-−+]?)"),
    "real_rmb_loans": (
        "对实体经济发放的人民币贷款",
        "对实体经济发放的人民币贷款" + _RISE,
    ),
    "corp_bond_net": ("企业债券", "企业债券" + _NET),
    "gov_bond_net": ("政府债券", "政府债券" + _NET),
    "equity": ("企业境内股票", "非金融企业境内股票融资为?(?P<sign>[-−+]?)"),
}
#: The rest of the list.
_OTHER_FLOWS = (
    "对实体经济发放的外币贷款折合人民币",
    "委托贷款",
    "信托贷款",
    "未贴现的银行承兑汇票",
)
_DEPOSITS = {"hh_deposits_ytd": "住户存款", "nonbank_deposits_ytd": "非银行业金融机构存款"}
#: Loans by borrower, the total first, then the kinds listed below it.
_DEPARTMENTS = {
    "住户贷款": {
        "household_loans_ytd": "住户贷款",
        "hh_short_ytd": "短期贷款",
        "hh_ml_ytd": "中长期贷款",
    },
    "企(事)业单位贷款": {
        "corp_loans_ytd": "企(事)业单位贷款",
        "corp_short_ytd": "短期贷款",
        "corp_ml_ytd": "中长期贷款",
        "bills_ytd": "票据融资",
    },
}
#: Every name in these lists. Another one may say that the amounts are of another period.
_LISTED = frozenset(
    {"非金融企业存款", "财政性存款", *_DEPOSITS.values()}.union(
        *(names.values() for names in _DEPARTMENTS.values())
    )
)
_BORROWERS = "|".join(map(re.escape, (*_DEPARTMENTS, "非银行业金融机构贷款")))


def _report(title: str) -> date | None:
    match = re.fullmatch(
        r"(\d{4})年(\d{1,2}月|第一季度|一季度|上半年|前三季度|全年)?"
        r"金融统计数据报告",
        "".join(title.split()),
    )
    if match:
        year_text, span = match.groups("")
        month = int(span[:-1]) if span.endswith("月") else _MONTHS[span]
        year = int(year_text)
        return date(year, month, monthrange(year, month)[1])
    return None


class _Page(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__()
        self.meta: dict[str | None, str] = {}
        self.anchor: tuple[dict[str, str | None], int] | None = None
        self.reports: list[tuple[date, str]] = []
        self.next_page: str | None = None
        self.text: list[str] = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "meta":
            found = dict(attrs)
            self.meta[found.get("name")] = found.get("content", "") or ""
        elif tag == "a":
            self.anchor = dict(attrs), len(self.text)

    def handle_data(self, data: str) -> None:
        self.text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag != "a" or not self.anchor:
            return
        attrs, pos = self.anchor
        self.anchor = None
        label = attrs.get("title") or "".join(self.text[pos:]).strip()
        if label == "下一页":
            path = attrs.get("tagname") or attrs.get("href")
            if path and not path.startswith("["):
                self.next_page = _url(path)
        report = _report(label)
        if report:
            self.reports.append((report, _url(attrs["href"])))  # type: ignore[arg-type]


def _url(path: str) -> str:
    url = urljoin(INDEX, path)
    if not url.startswith(urljoin(INDEX, "./")):
        raise ValueError("央行公报链接超出调查统计司数据解读栏目")
    return url


def _amount(match: re.Match) -> float:
    value = float(match["amount"]) / (1 if match["unit"] == "万亿元" else 10000)
    return -value if match["sign"] in _LOWER else value


def _parts(sentence: str, names: dict[str, str]) -> tuple[dict[str, float], list[str]]:
    """The changes in a list such as 短期贷款减少1亿元,中长期贷款增加2亿元, and the keys in it
    that were not taken. One part in another form or of another name leaves the whole list unread:
    it may speak of the names around it."""
    parts = [p for p in sentence.split(",") if p not in ("", "其中")]
    found = [re.fullmatch(f"(?P<name>[^、和及与\\d]+?){_RISE}{_AMOUNT}", p) for p in parts]
    read = {m["name"]: _amount(m) for m in found if m}
    if len(read) < len(parts) or not read.keys() <= _LISTED:
        return {}, [key for key, name in names.items() if name in sentence]
    return {key: read[name] for key, name in names.items() if name in read}, [
        key for key, name in names.items() if name not in read and name in sentence
    ]


def _flows(
    text: str,
    when: date,
    unread: list[str] | None = None,
    printed: dict[str, float] | None = None,
) -> dict[str, float]:
    # Only January's monthly figure is also a year-to-date figure.
    months = (*"一二三四五六七八九十", "十一", "十二")
    spans = [f"前{months[when.month - 1]}个月"]
    spans.extend(k for k, m in _MONTHS.items() if k and m == when.month)
    if when.month == 1:
        spans.append("1月份?")
    elif when.month == 2:
        spans.append("前两个月")
    span = "(?:" + "|".join(spans) + ")"
    values: dict[str, float] = {}
    digits: dict[str, float] = {}
    gaps: list[str] = []

    cumulative = "(?:累计)?" if when.month == 1 else "累计"
    total = f"{when.year}年{span}社会融资规模增量{cumulative}"
    # Up to the next heading, since a comparison may follow in a sentence of its own.
    if flow := re.search(rf"{total}为[-−+]?\d.*?(?=[一二三四五六七八九十]+、|$)", text):
        items = {
            key: (words, (total if key == "tsf_flow" else "") + name + _AMOUNT)
            for key, (words, name) in _FLOWS.items()
        }
        others = f"(?:{'|'.join(_OTHER_FLOWS)}){_RISE}{_AMOUNT}"
        for key, match in comparison.read(flow[0], items, others, comparison.DIFFERENCE).items():
            # Of an amount that is itself a decrease, 多 alone can mean a larger fall.
            if not isinstance(match, str) and match["sign"] == "减少" and match["verb"] in ("多", "少"):
                match = comparison.UNREAD
            if isinstance(match, str):
                gaps.append(key + "_ytd")
                if match == comparison.UNREAD:
                    gaps.append(key + "_yoy_diff")
                continue
            values[key + "_ytd"] = _amount(match)
            step = comparison.last_digit(match["amount"], 1 if match["unit"] == "万亿元" else 1e-4)
            digits[key + "_ytd"] = step
            if match["since"]:
                # Use the announced difference: subtracting rounded totals loses precision.
                values[key + "_yoy_diff"] = comparison.difference(match)
                digits[key + "_yoy_diff"] = (
                    comparison.last_digit(match["by"], 10_000 if match["wan"] else 1)
                    if match["by"]
                    else 10_000 * step  # 持平, to the digits of the amount
                )

    # A department paragraph may omit the year, but must not describe last year.
    span = rf"(?<!\d)(?<!\d{{4}}年)(?:{when.year}年)?" + span
    change = r"(?:增加|减少)[\d.]+万?亿元。"
    lists: list[tuple[str, dict[str, str]]] = []
    if loans := re.search(span + "人民币贷款" + change + r"分部门看,(住户贷款[^。]+)", text):
        known = True
        for sentence in loans[1].split(";"):
            known &= re.match(f"(?:{_BORROWERS}){_RISE}", sentence) is not None
            named = [d for d in _DEPARTMENTS if d in sentence]
            for department in named:
                names = _DEPARTMENTS[department]
                if not known or len(named) > 1 or not sentence.startswith(department):
                    gaps += names  # no telling whose maturities these are, or of which period
                    continue
                own, _, terms = sentence.partition(",")
                key = next(iter(names))
                lists += [(own, {key: names[key]}), (terms, names)]
    if deposits := re.search(span + "人民币存款" + change + r"其中,([^。]+)", text):
        lists.append((deposits[1], _DEPOSITS))
    for sentence, names in lists:
        read, missed = _parts(sentence, names)
        values |= read
        gaps += missed
    if unread is not None:
        unread += [key for key in dict.fromkeys(gaps) if key not in values]
    if printed is not None:
        printed |= digits
    return values


def _values(
    page: _Page,
    when: date,
    unread: list[str] | None = None,
    printed: dict[str, float] | None = None,
) -> dict[str, float]:
    title = page.meta.get("ArticleTitle")
    if title and _report(title) != when:
        raise ValueError("央行公报标题与目录不符")
    text = normalize("NFKC", "".join("".join(page.text).split()))
    values = {}
    # 社融中“对实体经济发放的人民币贷款余额”与全口径人民币贷款余额不同。
    labels = {
        "tsf": "社会融资规模存量",
        "gov_bonds": "政府债券余额",
        "m0": r"\(M0\)余额",
        "m2": r"\(M2\)余额",
        "loans": "月末人民币贷款余额",
        "deposits": "月末人民币存款余额",
    }
    if when.year >= 2025:  # 不接入旧口径，也不从文末回溯表推算同比。
        labels["m1"] = r"\(M1\)余额"
    for key, label in labels.items():
        match = re.search(label + "为?" + _NUMBER + "万亿元", text)
        if not match:
            continue
        if comparison.shared(text, match):
            if unread is not None:
                unread.append(key)
            continue
        values[key] = float(match[1])
        if (rate := comparison.growth(text, match)) is not None:
            values[key + "_yoy"] = rate
        elif unread is not None and comparison.visible(text, match):
            unread.append(key + "_yoy")
    if "m2" not in values:
        raise ValueError("央行金融统计报告未找到M2余额")
    values.update(_flows(text, when, unread, printed))
    for key, pattern in (
        ("fx_reserves", "国家外汇储备余额为?" + _NUMBER + "万亿美元"),
        ("interbank_rate", "同业拆借月?加权平均利率为" + _NUMBER + "%"),
        ("repo_rate", "质押式(?:债券)?回购月?加权平均利率为" + _NUMBER + "%"),
    ):
        match = re.search(pattern, text)
        if match:
            values[key] = float(match[1])
    return values


_CREDIT_INDEX = "https://www.pbc.gov.cn/diaochatongjisi/116219/116319/index.html"
_CREDIT_TITLE = "金融机构人民币信贷收支表"
_ROWS = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.DOTALL | re.IGNORECASE)
_CELLS = re.compile(r"<td\b[^>]*>(.*?)</td>", re.DOTALL | re.IGNORECASE)


def _plain(fragment: str) -> str:
    return "".join(unescape(re.sub(r"<[^>]+>", "", fragment)).split())


def _credit_table(html: str, year: int) -> dict[date, dict[str, float]]:
    rows = [[_plain(c) for c in _CELLS.findall(row)] for row in _ROWS.findall(html)]
    rows = [r for r in rows if r and any(r)]
    if not any(r[0] == _CREDIT_TITLE for r in rows) or not any(
        "单位：亿元" in r for r in rows
    ):
        raise ValueError("央行信贷收支表名称或单位不符")
    header = next((r for r in rows if r[0].startswith("项目")), [])
    if header[1:13] != [f"{year}.{m:02}" for m in range(1, 13)]:
        raise ValueError("央行信贷收支表月份不符")

    def block(fields):
        labels = list(fields.values())
        starts = [i for i, row in enumerate(rows) if row[0].startswith(labels[0])]
        if len(starts) != 1:
            raise ValueError(f"央行信贷收支表缺少或重复列示{labels[0]}")
        part = rows[starts[0] : starts[0] + len(labels)]
        if len(part) != len(labels) or any(
            not r[0].startswith(label) or len(r) < 13 for r, label in zip(part, labels)
        ):
            raise ValueError(f"央行信贷收支表{labels[0]}分项不符")
        return dict(zip(fields, part, strict=True))

    # Consumption and operating loans repeat under both maturities.
    fields = block(
        {
            "hh_deposits": "1.住户存款",
            "hh_demand": "（1）活期存款",
            "hh_time_other": "（2）定期及其他存款",
        }
    ) | block(
        {
            "hh_loans": "1.住户贷款",
            "hh_short": "（1）短期贷款",
            "hh_short_consumer": "消费贷款",
            "hh_short_operating": "经营贷款",
            "hh_ml": "（2）中长期贷款",
            "hh_ml_consumer": "消费贷款",
            "hh_ml_operating": "经营贷款",
        }
    )
    result = {}
    for month in range(1, 13):
        cells = {key: row[month] for key, row in fields.items()}
        if not any(cells.values()):
            continue
        if any(not re.fullmatch(_NUMBER, c) for c in cells.values()):
            raise ValueError("央行住户存贷款金额缺失或格式异常")
        amounts = {key: float(c) for key, c in cells.items()}
        for total, a, b in (
            ("hh_deposits", "hh_demand", "hh_time_other"),
            ("hh_loans", "hh_short", "hh_ml"),
            ("hh_short", "hh_short_consumer", "hh_short_operating"),
            ("hh_ml", "hh_ml_consumer", "hh_ml_operating"),
        ):
            # Each amount is rounded to the nearest 0.01 hundred million yuan.
            if abs(amounts[total] - amounts[a] - amounts[b]) >= 0.015:
                raise ValueError("央行住户存贷款分项与合计不符")
        day = date(year, month, monthrange(year, month)[1])
        result[day] = amounts
    if not result:
        raise ValueError("央行住户存贷款无有效月份")
    return result


def _household(
    start: date, end: date, get: Callable[..., Any]
) -> Iterator[dict[str, Any]]:
    # The navigation tree links to each year's directory, including older numeric paths.
    links = re.findall(
        r"""href=['"](/diaochatongjisi/116219/116319/[\w/]+/index\.html)['"][^>]*>\s*([^<]+?)\s*</a>""",
        get(_CREDIT_INDEX),
    )
    years = {
        int(label[:4]): path
        for path, label in links
        if re.fullmatch(r"\d{4}年统计数据", label)
    }
    if not years:
        raise ValueError("未识别央行统计数据年度目录")
    for year in range(end.year, start.year - 1, -1):
        if year > max(years):
            continue
        base = years[year].removesuffix("index.html")
        paths = {
            path
            for path, label in links
            if path.startswith(base) and label == "金融机构信贷收支统计"
        }
        if len(paths) != 1:
            raise ValueError(f"未识别央行{year}年金融机构信贷收支统计目录")
        index = get(urljoin(_CREDIT_INDEX, paths.pop()))
        tables = [
            row for row in _ROWS.findall(index) if _plain(row).startswith(_CREDIT_TITLE)
        ]
        if len(tables) != 1:
            raise ValueError("未识别唯一的金融机构人民币信贷收支表")
        link = re.search(
            r"""href=['"](/diaochatongjisi/attachDir/\d{4}/\d{2}/(\d{8})\d+\.htm)['"]""",
            tables[0],
        )
        if not link:
            raise ValueError("央行信贷收支表缺少带日期的 HTM 链接")
        url = urljoin(_CREDIT_INDEX, link[1])
        published = date.fromisoformat(link[2])
        data = _credit_table(get(url, encoding="gb18030"), year)
        if max(data) > published:
            raise ValueError("央行信贷收支表版本日期早于观测期末")
        for day, values in data.items():
            if start <= day <= end:
                yield {
                    "period": day.strftime("%Y-%m"),
                    "published": published.isoformat(),
                    "url": url,
                    "values": values,
                }


def fetch(
    feed_id: str, start: date, end: date, get: Callable[..., Any]
) -> Iterator[dict[str, Any]]:
    """Filter by observation month-end, not the publication day in the following month."""
    if feed_id == "pbc_household":
        yield from _household(start, end, get)
        return
    url: str | None = INDEX
    seen = set()
    while url:
        if url in seen:
            raise ValueError("央行公报目录分页循环")
        seen.add(url)
        page = _Page(get(url))
        if not page.reports:
            raise ValueError("未识别央行公报目录")
        for when, link in page.reports:
            if not start <= when <= end or link in seen:
                continue
            seen.add(link)
            article = _Page(get(link))
            published = date.fromisoformat(article.meta.get("PubDate", ""))
            if published < when:
                raise ValueError("央行公报发布日期早于观测期末")
            unread: list[str] = []
            printed: dict[str, float] = {}
            record = {
                "period": when.isoformat()[:7],
                "published": published.isoformat(),
                "url": link,
                "values": _values(article, when, unread, printed),
            }
            notes = {"unread": unread, "printed": printed}
            yield record | {k: v for k, v in notes.items() if v}
        if min(when for when, _ in page.reports) <= start:
            break
        url = page.next_page
