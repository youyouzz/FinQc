"""财政部国库司、债务管理司。财政收支为年内累计，地方债分当月发行与偿付、累计还本来源和月末存量。

Migrated from PersonalAgent `sources/macro/mof.py`.
"""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Callable, Iterator
from datetime import date
from html import unescape
from typing import Any
from urllib.parse import urljoin

from . import comparison

_FISCAL = {
    "fiscal_revenue": "全国一般公共预算收入",
    "fiscal_spending": "全国一般公共预算支出",
    "central_revenue": "中央一般公共预算收入",
    "local_revenue": "地方一般公共预算本级收入",
    "central_spending": "中央一般公共预算本级支出",
    "local_spending": "地方一般公共预算支出",
    "non_tax": "非税收入",
    "interest": "债务付息支出",
    "fund_revenue": "全国政府性基金预算收入",
    "fund_spending": "全国政府性基金预算支出",
    "central_fund_revenue": "中央政府性基金预算收入",
    "local_fund_revenue": "地方政府性基金预算本级收入",
    "central_fund_spending": "中央政府性基金预算本级支出",
    "local_fund_spending": "地方政府性基金预算支出",
    "land_revenue": "国有土地使用权出让收入",
    "land_spending": "国有土地使用权出让收入相关支出",
}
SPENDING_ITEMS = {
    "education": "教育支出",
    "science": "科学技术支出",
    "social_security": "社会保障和就业支出",
    "health": "卫生健康支出",
    "environment": "节能环保支出",
    "urban": "城乡社区支出",
    "agriculture": "农林水支出",
    "transport": "交通运输支出",
}
#: The rest of the spending passage of a release: the totals and the items not kept.
_OTHER_SPENDING = (
    "全国一般公共预算支出",
    "中央一般公共预算本级支出",
    "地方一般公共预算支出",
    "文化旅游体育与传媒支出",
    "债务付息支出",
)
#: Spending whose announced growth is kept too, for restated bases.
_TOTALS_YOY = ("fiscal_spending", "fund_spending", "local_fund_spending")
SPENDING_YOY = (*_TOTALS_YOY, *SPENDING_ITEMS)
_TAX = {
    "tax_revenue": "税收收入",
    "vat": "国内增值税",
    "consumption_tax": "国内消费税",
    "corporate_tax": "企业所得税",
    "personal_tax": "个人所得税",
    "import_tax": "进口货物增值税、消费税",
    "tariff": "关税",
    "export_rebate": "出口退税",
    "urban_tax": "城市维护建设税",
    "vehicle_tax": "车辆购置税",
    "stamp_tax": "印花税",
    "securities_stamp_tax": "证券交易印花税",
    "resource_tax": "资源税",
    "deed_tax": "契税",
    "property_tax": "房产税",
    "land_use_tax": "城镇土地使用税",
    "land_vat": "土地增值税",
    "farmland_tax": "耕地占用税",
    "environment_tax": "环境保护税",
    "other_tax": "车船税、船舶吨税、烟叶税等其他各项税收收入合计",
}
_DEBT = {
    "local_debt": "地方政府债务余额（月末）",
    "general_debt": "地方政府一般债务余额（月末）",
    "special_debt": "地方政府专项债务余额（月末）",
    "local_issuance": "地方政府债券发行（当月）",
    "local_new": "新增地方政府债券发行（当月）",
    "new_special": "新增地方政府专项债券发行（当月）",
    "principal_refinanced_ytd": "地方政府债券发行再融资债券还本（累计）",
    "principal_fiscal_ytd": "地方政府债券安排财政资金等还本（累计）",
    "local_refinancing": "再融资债券发行（当月）",
    "local_principal": "地方政府债券到期偿还本金（当月）",
    "local_interest": "地方政府债券支付利息（当月）",
}
FEEDS: dict[str, dict[str, Any]] = {
    "mof_fiscal": {
        "lag": 12,
        "freq": "M",
        "history": 24,
        "skip_months": (1,),
        # Not the totals: a growth of theirs that the amounts do not reproduce marks a restated
        # base, and the reports then leave out what they would have worked out from it.
        "announced": {key + "_yoy": key for key in SPENDING_ITEMS},
        "fields": {
            key: (name + "（累计）", "亿元", group)
            for group, fields in (
                ("fiscal", _FISCAL),
                ("fiscal", SPENDING_ITEMS),
                ("tax", _TAX),
            )
            for key, name in fields.items()
        }
        | {
            key + "_yoy": ((_FISCAL | SPENDING_ITEMS)[key] + "累计同比", "%", "fiscal")
            for key in SPENDING_YOY
        },
    },
    "mof_debt": {
        "lag": 15,
        "freq": "M",
        "history": 24,
        "fields": {key: (name, "亿元", "debt") for key, name in _DEBT.items()}
        | {
            "issue_rate": ("地方政府债券平均发行利率（当月）", "%", "debt"),
            "issue_term": ("地方政府债券平均发行期限（当月）", "年", "debt"),
            "stock_rate": ("地方政府债券平均利率（月末）", "%", "debt"),
            "stock_term": ("地方政府债券剩余平均年限（月末）", "年", "debt"),
        },
    },
}

_INDEX = {
    "mof_fiscal": ("https://gks.mof.gov.cn/tongjishuju/", "财政收支情况"),
    "mof_debt": ("https://zwgls.mof.gov.cn/tjsj/", "地方政府债券发行和债务余额情况"),
}
_MONTHS = {"一季度": 3, "第一季度": 3, "上半年": 6, "前三季度": 9, "全年": 12, "": 12}
_AMOUNT = r"(\d+(?:\.\d+)?)亿元"


def _period(title: str, suffix: str) -> date:
    year, label = title[: -len(suffix)].split("年", 1)
    month = _MONTHS.get(label)
    if month is None:
        match = re.fullmatch(r"(?:1[-—－至])?(\d{1,2})月", label)
        if not match:
            raise ValueError(f"无法识别财政部期别：{title}")
        month = int(match[1])
    return date(int(year), month, monthrange(int(year), month)[1])


def _fiscal(
    text: str,
    period: date,
    unread: list[str] | None = None,
    printed: dict[str, float] | None = None,
) -> dict[str, float]:
    # 往年标题有时只写“11月”，正文须明确为 1-11 月累计。
    spans = [f"1-{period.month}月"] + [
        k for k, m in _MONTHS.items() if k and m == period.month
    ]
    if period.month == 12:
        spans.append(f"{period.year}年")
    text = re.sub(r"1[—－至](?=\d+月)", "1-", text)
    if not any(span + "，全国一般公共预算收入" in text for span in spans):
        raise ValueError("财政收支正文累计期别不符")
    text = text.replace("出口货物退增值税、消费税", "出口退税")
    values = {}
    for key, name in {**_FISCAL, **_TAX}.items():
        # 证券交易印花税是印花税子项，不能代替总额。
        match = re.search(r"(?<!证券交易)" + name + _AMOUNT, text)
        if match:
            values[key] = float(match[1])
    gaps: list[str] = []
    digits: dict[str, float] = {}
    for key in _TOTALS_YOY:
        if match := re.search(_FISCAL[key] + _AMOUNT, text):
            if (rate := comparison.growth(text, match)) is not None:
                values[key + "_yoy"] = rate
            elif comparison.visible(text, match):
                gaps.append(key + "_yoy")
    # Limit spending functions to the general budget, before the fund budget. The sentence opens
    # with the span of the release or with the total. Any other word stays, and nothing is read.
    general = re.search("[^。]*全国一般公共预算支出.*?(?=全国政府性基金预算|$)", text)
    general = re.sub(f"^(?:{'|'.join(spans)})，", "", general[0] if general else "")
    items = {
        key: (name.removesuffix("支出"), f"{name}(?P<amount>{comparison.NUMBER})亿元")
        for key, name in SPENDING_ITEMS.items()
    }
    others = f"(?:{'|'.join(_OTHER_SPENDING)}){comparison.NUMBER}亿元"
    for key, match in comparison.read(general, items, others, comparison.GROWTH).items():
        if isinstance(match, str):
            gaps += [key, key + "_yoy"] if match == comparison.UNREAD else [key]
            continue
        values[key] = float(match["amount"])
        digits[key] = comparison.last_digit(match["amount"])
        if match["since"]:
            values[key + "_yoy"] = comparison.rate(match)
            rate = match["up"] or match["down"] or "0.0"
            digits[key + "_yoy"] = comparison.last_digit(rate, 100 if match["times"] == "倍" else 1)
    if unread is not None:
        unread += gaps
    if printed is not None:
        printed |= digits
    if not {"fiscal_revenue", "fiscal_spending", "tax_revenue"} <= values.keys():
        raise ValueError("财政收支主要金额或单位缺失")
    return values


def _debt(text: str, period: date) -> dict[str, float]:
    month = f"{period.year}年{period.month}月"
    # 第二节也有相同字段，是累计值。只读取当月段内的发行额。
    issue = text.partition(month + "，全国发行")[2].partition(f"{period.year}年")[0]
    balance = text.partition(f"截至{month}末，全国地方政府债务余额")[2]
    paid = (
        month + "，地方政府债券"
        if period.month == 1
        else f"(?<!\\d){period.month}月当月"
    )
    span = month if period.month == 1 else f"{period.year}年1-{period.month}月"
    service = text.partition(span + "，地方政府债券到期偿还本金")[2].partition("。")[0]
    patterns = {
        "local_issuance": (issue, "全国发行地方政府债券(?:合计)?"),
        "local_new": (issue, "^新增(?:地方政府)?债券"),
        "local_refinancing": (issue, "全国发行再融资债券"),
        "local_principal": (text, paid + "到期偿还本金"),
        "local_interest": (text, paid + "(?:地方政府债券)?支付利息"),
        "general_debt": (balance, "一般债务"),
        "special_debt": (balance, "专项债务"),
    }
    values = {}
    for key, (section, pattern) in patterns.items():
        match = re.search(pattern + _AMOUNT, section)
        if match:
            values[key] = float(match[1])
    # These come in twos that add up to the total in front of them, or not at all.
    for section, pattern, keys in (
        (
            issue,
            f"新增(?:地方政府)?债券{_AMOUNT}，其中一般债券{_AMOUNT}、专项债券{_AMOUNT}。",
            (None, "new_special"),
        ),
        (
            service,
            f"{_AMOUNT}，其中发行再融资债券偿还本金{_AMOUNT}、安排财政资金等偿还本金{_AMOUNT}$",
            ("principal_refinanced_ytd", "principal_fiscal_ytd"),
        ),
    ):
        if match := re.match(pattern, section):
            total, *parts = map(float, match.groups())
            if abs(total - sum(parts)) <= 1.5:  # 亿元取整
                values |= {k: v for k, v in zip(keys, parts, strict=True) if k}
    # Repeated issuance statistics later in the bulletin cover the whole year to date.
    stock = balance.partition(f"截至{month}末，地方政府债券")[2].partition("。")[0]
    for key, section, label, unit in (
        ("issue_rate", text, month + "，地方政府债券平均发行利率", "%"),
        ("issue_term", text, month + "，地方政府债券平均发行期限", "年"),
        ("stock_rate", stock, "(?:^|；)平均利率", "%"),
        ("stock_term", stock, "(?:^|；)剩余平均年限", "年"),
    ):
        match = re.search(
            label + r"(\d+(?:\.\d+)?)" + unit + "(?=[，。；]|$)",
            section,
        )
        if match:
            values[key] = float(match[1])
    # 个别公报的余额简写为“亿。”，其余分项仍标明“亿元”。
    total = re.match(r"(\d+(?:\.\d+)?)亿(?:元|(?=。))", balance)
    if not total or "local_issuance" not in values:
        raise ValueError("地方债当月发行或月末余额的期别、金额或单位不符")
    values["local_debt"] = float(total[1])
    return values


def fetch(
    feed_id: str, start: date, end: date, get: Callable[..., Any]
) -> Iterator[dict[str, Any]]:
    """按目录从新到旧读取，范围只约束统计期末，发布日期取自公报元数据。"""
    base, suffix = _INDEX[feed_id]
    page = 0
    while True:
        index = get(base + (f"index_{page}.htm" if page else ""))
        links = re.findall(
            r'<a\s+href="([^"]+)"[^>]*>([^<]*?' + suffix + r")</a>", index
        )
        if not links:
            raise ValueError(f"未识别财政部目录：{base} 第{page + 1}页")
        for href, title in links:
            period = _period(title, suffix)
            if period < start:
                return
            if period > end:
                continue
            url = urljoin(base, href)
            if not url.startswith(base) or not url.endswith(".htm"):
                raise ValueError(f"财政部公报链接异常：{title}")
            raw = get(url)
            published = re.search(r'name="PubDate" content="(\d{4}-\d\d-\d\d)', raw)
            if (
                not published
                or date.fromisoformat(published[1]) < period
                or f'name="ArticleTitle" content="{title}"' not in raw
            ):
                raise ValueError(f"财政部公报标题或发布日期异常：{url}")
            text = re.sub(r"\s+", "", unescape(re.sub(r"<[^>]+>", "", raw)))
            unread: list[str] = []
            printed: dict[str, float] = {}
            values = (
                _fiscal(text, period, unread, printed)
                if feed_id == "mof_fiscal"
                else _debt(text, period)
            )
            record = {
                "period": period.strftime("%Y-%m"),
                "published": published[1],
                "url": url,
                "values": values,
            }
            notes = {"unread": unread, "printed": printed}
            yield record | {k: v for k, v in notes.items() if v}
        page += 1
        if period == start:
            return
        pages = re.search(r"var\s+countPage\s*=\s*(\d+)", index)
        if not pages:
            raise ValueError(f"未识别财政部目录页数：{base}")
        if page >= int(pages[1]):
            return
