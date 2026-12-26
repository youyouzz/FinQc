"""人民银行金融统计报告及金融机构人民币信贷收支表。

Migrated from PersonalAgent `sources/macro/pbc.py`.
"""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Callable, Iterator
from datetime import date
from html.parser import HTMLParser
from typing import Any
from unicodedata import normalize
from urllib.parse import urljoin

INDEX = "https://www.pbc.gov.cn/diaochatongjisi/116219/116225/index.html"
FEEDS: dict[str, dict[str, Any]] = {
    "pbc_money": {
        "lag": 8,
        "freq": "M",
        "optional": {f"{i:02}": ("fx_reserves",) for i in range(1, 13) if i % 3},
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
            "tsf": ("社会融资规模存量", "万亿元", "debt"),
            "tsf_yoy": ("社会融资规模存量同比", "%", "debt"),
            "gov_bonds": ("社融中政府债券余额", "万亿元", "debt"),
            "gov_bonds_yoy": ("社融中政府债券余额同比", "%", "debt"),
            "fx_reserves": ("央行季末外汇储备余额", "万亿美元", "money"),
            "interbank_rate": ("同业拆借月加权平均利率", "%", "money"),
            "repo_rate": ("质押式回购月加权平均利率", "%", "money"),
        },
    }
}

_MONTHS = {"一季度": 3, "第一季度": 3, "上半年": 6, "前三季度": 9, "全年": 12, "": 12}
_NUMBER = r"(\d+(?:\.\d+)?)"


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


def _flows(text: str, when: date) -> dict[str, float]:
    # Only January's monthly figure is also a year-to-date figure.
    months = "一 [两二] 三 四 五 六 七 八 九 十 十一 十二".split()
    spans = [f"前{months[when.month - 1]}个月"]
    spans.extend(k for k, m in _MONTHS.items() if k and m == when.month)
    if when.month == 1:
        spans.append("1月份?")
    span = r"(?<!\d)(?:" + "|".join(spans) + ")"
    values: dict[str, float] = {}

    def read(key, section, label, sign="(增加|减少)", unit="万亿元"):
        match = re.search(label + sign + _NUMBER + "(万?亿元)", section)
        if match:
            value = float(match[2])
            if match[3] != unit:
                value = value / 10000 if unit == "万亿元" else round(value * 10000, 6)
            values[key] = -value if match[1] in ("减少", "-", "−", "少") else value

    cumulative = "(?:累计)?" if when.month == 1 else "累计"
    flow = re.search(
        f"{when.year}年"
        + span
        + "社会融资规模增量"
        + cumulative
        + r"为([\d.]+万?亿元[^。]*。其中,[^。]+)",
        text,
    )
    if flow:
        body = flow[1]
        read("tsf_flow_ytd", body, "^", "([-−+]?)")
        read("real_rmb_loans_ytd", body, "对实体经济发放的人民币贷款")
        for key, label in (
            ("corp_bond_net_ytd", "企业债券净融资"),
            ("gov_bond_net_ytd", "政府债券净融资"),
            ("equity_ytd", "非金融企业境内股票融资"),
        ):
            read(key, body, label + "为?", "([-−+]?)")
        # Use the announced difference: subtracting rounded totals loses precision.
        read(
            "gov_bond_net_yoy_diff",
            body,
            r"政府债券净融资[^,;]*,同比",
            "(多|少)",
            "亿元",
        )

    change = r"(?:增加|减少)[\d.]+万?亿元。"
    loans = re.search(span + "人民币贷款" + change + r"分部门看,(住户贷款[^。]+)", text)
    if loans:
        household, _, corporate = loans[1].partition("企(事)业单位贷款")
        read("household_loans_ytd", household, "^住户贷款")
        corporate = corporate.partition(";")[0]
        read("corp_loans_ytd", corporate, "^")
        read("bills_ytd", corporate, "票据融资")
        for key, section in (("hh", household.partition(";")[0]), ("corp", corporate)):
            read(key + "_short_ytd", section, "短期贷款")
            read(key + "_ml_ytd", section, "中长期贷款")
    deposits = re.search(span + "人民币存款" + change + r"其中,([^。]+)", text)
    if deposits:
        read("hh_deposits_ytd", deposits[1], "住户存款")
        read("nonbank_deposits_ytd", deposits[1], "非银行业金融机构存款")
    return values


def _values(page: _Page, when: date) -> dict[str, float]:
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
        match = re.search(
            label + "为?" + _NUMBER + r"万亿元(?:,同比(增长|下降)" + _NUMBER + "%)?",
            text,
        )
        if match:
            values[key] = float(match[1])
            if match[2]:
                values[key + "_yoy"] = float(match[3]) * (
                    -1 if match[2] == "下降" else 1
                )
    if "m2" not in values:
        raise ValueError("央行金融统计报告未找到M2余额")
    values.update(_flows(text, when))
    for key, pattern in (
        ("fx_reserves", "国家外汇储备余额为?" + _NUMBER + "万亿美元"),
        ("interbank_rate", "同业拆借月?加权平均利率为" + _NUMBER + "%"),
        ("repo_rate", "质押式(?:债券)?回购月?加权平均利率为" + _NUMBER + "%"),
    ):
        match = re.search(pattern, text)
        if match:
            values[key] = float(match[1])
    return values


def fetch(
    feed_id: str, start: date, end: date, get: Callable[..., Any]
) -> Iterator[dict[str, Any]]:
    """Filter by observation month-end, not the publication day in the following month."""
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
            yield {
                "period": when.isoformat()[:7],
                "published": published.isoformat(),
                "url": link,
                "values": _values(article, when),
            }
        if min(when for when, _ in page.reports) <= start:
            break
        url = page.next_page
