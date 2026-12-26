"""Industrial output, profits, capacity, manufacturing surveys and the core CPI from NBS releases.

Each has a release of its own in the list of new ones. The main monthly release has no core CPI
in its table. The CPI release has it as a row, about a week earlier, and in January too."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from datetime import date
from typing import Any
from weakref import WeakKeyDictionary

from . import nbs, nbs_property, storage
from .storage import month_end
from .web import Stopped

URL = "https://www.stats.gov.cn/sj/zxfb/"

PRODUCTS = {
    "crude_steel": ("粗钢", "万吨"),
    "pig_iron": ("生铁", "万吨"),
    "steel_products": ("钢材", "万吨"),
    "nonferrous_metals": ("十种有色金属", "万吨"),
    "primary_aluminium": ("原铝(电解铝)", "万吨"),
    "cement": ("水泥", "万吨"),
    "vehicles": ("汽车", "万辆"),
    "new_energy_vehicles": ("新能源汽车", "万辆"),
    "integrated_circuits": ("集成电路", "亿块"),
    "solar_cells": ("太阳能电池(光伏电池)", "万千瓦"),
    "power_generation": ("规模以上工业发电量", "亿千瓦时"),
    "thermal_power": ("火力发电量", "亿千瓦时"),
    "hydropower": ("水力发电量", "亿千瓦时"),
    "raw_coal": ("原煤", "万吨"),
    "coke": ("焦炭", "万吨"),
    "crude_oil_processed": ("原油加工量", "万吨"),
}
# GB/T 4754 divisions. Use the whole row label, never the row position.
DIVISIONS = {
    "06": "煤炭开采和洗选业",
    "07": "石油和天然气开采业",
    "08": "黑色金属矿采选业",
    "09": "有色金属矿采选业",
    "10": "非金属矿采选业",
    "11": "开采专业及辅助性活动",
    "12": "其他采矿业",
    "13": "农副食品加工业",
    "14": "食品制造业",
    "15": "酒、饮料和精制茶制造业",
    "16": "烟草制品业",
    "17": "纺织业",
    "18": "纺织服装、服饰业",
    "19": "皮革、毛皮、羽毛及其制品和制鞋业",
    "20": "木材加工和木、竹、藤、棕、草制品业",
    "21": "家具制造业",
    "22": "造纸和纸制品业",
    "23": "印刷和记录媒介复制业",
    "24": "文教、工美、体育和娱乐用品制造业",
    "25": "石油、煤炭及其他燃料加工业",
    "26": "化学原料和化学制品制造业",
    "27": "医药制造业",
    "28": "化学纤维制造业",
    "29": "橡胶和塑料制品业",
    "30": "非金属矿物制品业",
    "31": "黑色金属冶炼和压延加工业",
    "32": "有色金属冶炼和压延加工业",
    "33": "金属制品业",
    "34": "通用设备制造业",
    "35": "专用设备制造业",
    "36": "汽车制造业",
    "37": "铁路、船舶、航空航天和其他运输设备制造业",
    "38": "电气机械和器材制造业",
    "39": "计算机、通信和其他电子设备制造业",
    "40": "仪器仪表制造业",
    "41": "其他制造业",
    "42": "废弃资源综合利用业",
    "43": "金属制品、机械和设备修理业",
    "44": "电力、热力生产和供应业",
    "45": "燃气生产和供应业",
    "46": "水的生产和供应业",
}
SECTORS = {
    "mining": "采矿业",
    "manufacturing": "制造业",
    "utilities": "电力、热力、燃气及水生产和供应业",
}
VALUE_ADDED = {
    "output": "规模以上工业增加值",
    "high_tech": "高技术制造业",
    "auto": DIVISIONS["36"],
    "electronics": DIVISIONS["39"],
}
_BREADTH = {
    "industries_growing": ("增加值同比增长行业数", "个"),
    "industries_total": ("统计行业数", "个"),
    "products_growing": ("产量同比增长产品数", "种"),
    "products_total": ("统计产品数", "种"),
}
CAPACITY = {
    "capacity": "工业",
    **{"capacity_" + k: name for k, name in SECTORS.items()},
    **{
        "capacity_" + k: DIVISIONS[k]
        for k in [
            "06",
            "07",
            "14",
            "17",
            "26",
            "27",
            "28",
            "30",
            "31",
            "32",
            "34",
            "35",
            "36",
            "38",
            "39",
        ]
    },
}
FINANCIALS = {
    "profit_ytd": ("利润总额（累计）", "亿元"),
    "revenue_ytd": ("营业收入（累计）", "亿元"),
    "profit_margin": ("营业收入利润率（累计）", "%"),
    "receivables": ("应收账款（月末）", "万亿元"),
    "receivable_days": ("应收账款平均回收期", "天"),
    "finished_inventory": ("产成品存货（月末）", "万亿元"),
    "inventory_days": ("产成品存货周转天数", "天"),
    "debt_ratio": ("资产负债率（月末）", "%"),
}
SURVEY = {
    "pmi": "PMI",
    "pmi_production": "生产",
    "pmi_new_orders": "新订单",
    "pmi_raw_inventory": "原材料库存",
    "pmi_employment": "从业人员",
    "pmi_delivery": "供应商配送时间",
    "pmi_export_orders": "新出口订单",
    "pmi_imports": "进口",
    "pmi_purchases": "采购量",
    "pmi_input_prices": "主要原材料购进价格",
    "pmi_output_prices": "出厂价格",
    "pmi_finished_inventory": "产成品库存",
    "pmi_backlogs": "在手订单",
    "pmi_expectations": "生产经营活动预期",
}


def _output_fields():
    fields = {k: (*label, "industry") for k, label in _BREADTH.items()}
    for suffix, period in (("", "当月"), ("_ytd", "累计")):
        for key, (name, unit) in PRODUCTS.items():
            fields[key + suffix] = (name + period, unit, "industry")
            fields[key + suffix + "_yoy"] = (name + period + "同比", "%", "industry")
        for key, name in VALUE_ADDED.items():
            label = name if key == "output" else name + "增加值"
            fields[key + suffix + "_yoy"] = (label + period + "同比", "%", "industry")
    return fields


def _profit_fields():
    fields = {"profit_yoy": ("利润总额当月同比", "%", "industry")}
    items = FINANCIALS | {
        f"profit_{code}_ytd": (name + "利润总额（累计）", "亿元")
        for code, name in (SECTORS | DIVISIONS).items()
    }
    for key, (name, unit) in items.items():
        fields[key] = (name, unit, "industry")
        delta = {"天": "天", "%": "个百分点"}.get(unit)
        suffix = "_yoy_change" if delta else "_yoy"
        fields[key + suffix] = (name + "同比", delta or "%", "industry")
    return fields


_OUTPUT = _output_fields()
FEEDS: dict[str, dict[str, Any]] = {
    "nbs_output": {
        "version": "nbs_output@2",
        "freq": "M",
        "lag": 14,
        "history": 13,
        "skip_months": (1,),
        "fields": _OUTPUT,
        "optional": {
            "02": tuple(k for k in _OUTPUT if "_ytd" not in k and k not in _BREADTH)
        },
    },
    "nbs_profit": {
        "version": "nbs_profit@2",
        "freq": "M",
        "lag": 27,
        "history": 13,
        "skip_months": (1,),
        "fields": _profit_fields(),
        "optional": {"02": ("profit_yoy",)},
    },
    "nbs_capacity": {
        "version": "nbs_capacity@2",
        "freq": "Q",
        "lag": 14,
        "history": 5,
        "fields": {
            k + suffix: (name + "产能利用率" + label, unit, "industry")
            for k, name in CAPACITY.items()
            for suffix, label, unit in (
                ("", "（当季）", "%"),
                ("_yoy_change", "同比", "个百分点"),
            )
        },
    },
    "nbs_pmi": {
        "version": "nbs_pmi@2",
        "freq": "M",
        "lag": 0,
        "history": 13,
        "fields": {
            k: ("制造业调查·" + name, "%", "industry") for k, name in SURVEY.items()
        },
    },
    "nbs_cpi": {
        "version": "nbs_cpi@1",
        "freq": "M",
        "lag": 9,
        "history": 13,
        "fields": {
            "core_cpi_mom": ("核心居民消费价格环比", "%", "prices"),
            "core_cpi_yoy": ("核心居民消费价格当月同比", "%", "prices"),
            "core_cpi_ytd_yoy": ("核心居民消费价格年初至当月平均同比", "%", "prices"),
        },
        "optional": {"01": ("core_cpi_ytd_yoy",)},
    },
}

_PUNCT = str.maketrans("（）：％–−", "():%--")


def _text(fragment: str) -> str:
    return nbs._text(fragment).translate(_PUNCT)


def _number(value: str) -> float:
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", value):
        raise ValueError(f"统计局附表数据非数值：{value[:20]}")
    return float(value)


_BLANK = {"", "…", "...", "-"}


def _cells(values: dict, keys, cells, *, required=False):
    for key, raw in zip(keys, cells, strict=True):
        if required or raw not in _BLANK:
            values[key] = _number(raw)


def _tables(page: str):
    # Preserve full labels, multi-row headers and mobile copies for comparison.
    tables = []
    end = 0
    for match in re.finditer(r"<table\b.*?</table>", page, re.DOTALL | re.IGNORECASE):
        caption = _text(page[end : match.start()])[-80:]
        rows = [
            [
                _text(c)
                for c in re.findall(
                    r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.DOTALL | re.IGNORECASE
                )
            ]
            for row in re.findall(
                r"<tr\b[^>]*>(.*?)</tr>", match[0], re.DOTALL | re.IGNORECASE
            )
        ]
        tables.append((caption, rows))
        end = match.end()
    return tables


def _table(tables, caption: str):
    copies = [rows for text, rows in tables if re.search(caption + "$", text)]
    if not copies or not copies[0]:
        raise ValueError(f"统计局附表或期别不符：{caption}")
    if any(rows != copies[0] for rows in copies[1:]):
        raise ValueError("统计局附表重复版本不一致")
    return copies[0]


def _named(rows, width: int):
    result = {}
    for row in rows:
        if len(row) != width:
            continue
        name = row[0].removeprefix("其中:")
        if name in result:
            raise ValueError(f"统计局工业附表重复行：{name}")
        result[name] = row[1:]
    return result


def _output(page: str, last: date) -> dict[str, float]:
    m = last.month
    rows = _table(
        _tables(page), rf"{last.year}年(?:1-)?{m}月份?(?:全国)?规模以上工业生产主要数据"
    )
    combined = m == 2 and rows[0] == ["指标", "1-2月"]
    header = ["指标", f"{m}月", f"1-{m}月"]
    pairs = 1 if combined else 2
    if (not combined and rows[0] != header) or rows[1] != [
        "绝对量",
        "同比增长(%)",
    ] * pairs:
        raise ValueError("统计局工业生产表单位或列顺序变化")
    data = _named(rows[2:], 1 + pairs * 2)
    values = {}
    for key, label in VALUE_ADDED.items():
        row = data[label]
        values[key + "_ytd_yoy"] = _number(row[-1])
        if m != 2:
            values[key + "_yoy"] = _number(row[1])
    for key, (label, unit) in PRODUCTS.items():
        row = data.get(f"{label}({unit})")
        if row is None and key == "power_generation":
            row = data.get(f"发电量({unit})")
        if row is None:
            if any(name.startswith(label + "(") for name in data):
                raise ValueError(f"统计局工业产品单位变化：{label}")
            continue
        _cells(values, (key + "_ytd", key + "_ytd_yoy"), row[-2:])
        if m != 2:
            _cells(values, (key, key + "_yoy"), row[:2])
    body = _text(page)
    for key, pattern in (
        ("industries", r"(\d+)个大类行业中有(\d+)个行业增加值(?:保持)?同比增长"),
        ("products", r"(\d+)种产品中有(\d+)种产品产量(?:保持)?同比增长"),
    ):
        match = re.search(pattern, body)
        if match:
            total, growing = map(int, match.groups())
            if not 0 <= growing <= total or not total:
                raise ValueError("统计局增长行业或产品数超出范围")
            values[key + "_total"], values[key + "_growing"] = total, growing
    return values


def _capacity(page: str, last: date) -> dict[str, float]:
    q = "一二三四"[last.month // 3 - 1] + "季度"
    rows = _table(
        _tables(page), rf"{last.year}年第?{q}(?:全国)?(?:规模以上)?工业产能利用率"
    )
    units = ["产能利用率(%)", "比上年同期增减(百分点)"]
    if q == "一季度" and rows[0] == ["行业", *units]:
        data = _named(rows[1:], 3)
    elif rows[0][:2] == ["行业", q] and rows[1] == units * (len(rows[0]) - 1):
        data = _named(rows[2:], len(rows[1]) + 1)
    else:
        raise ValueError("统计局产能利用率季度、单位或列顺序变化")
    values = {}
    for key, name in CAPACITY.items():
        required = name == "工业" or name in SECTORS.values()
        if name not in data and not required:
            continue
        _cells(values, (key, key + "_yoy_change"), data[name][:2], required=required)
    return values


def _pmi(page: str, last: date) -> dict[date, dict[str, float]]:
    tables = _tables(page)
    periods = [
        month_end(
            last.year - 1 + (last.month - 1 + i) // 12, (last.month - 1 + i) % 12 + 1
        )
        for i in range(13)
    ]
    values: dict[date, dict[str, float]] = {d: {} for d in periods}
    required = {
        "pmi",
        "pmi_production",
        "pmi_new_orders",
        "pmi_input_prices",
        "pmi_output_prices",
        "pmi_finished_inventory",
    }
    for i, keys in enumerate((list(SURVEY)[:6], list(SURVEY)[6:]), 1):
        rows = _table(tables, rf"表{i}中国制造业PMI.*?\(经季节调整\)")
        header = [s for row in rows[:-13] for s in row if s]
        if not header or header[0] != "单位:%" or len(set(header)) != len(header):
            raise ValueError("统计局制造业调查表头或单位变化")
        columns = {SURVEY[k]: k for k in keys}
        fields = [columns.get(label) for label in header[1:]]
        if required.intersection(keys) - set(fields):
            raise ValueError("统计局制造业调查缺少主要指标")
        for d, row in zip(periods, rows[-13:], strict=True):
            if row[0] != f"{d.year}年{d.month}月" or len(row) != len(fields) + 1:
                raise ValueError("统计局制造业调查月份或列数异常")
            for k, raw in zip(fields, row[1:], strict=True):
                if k is None or (k not in required and raw in _BLANK):
                    continue
                v = _number(raw)
                if not 0 <= v <= 100:
                    raise ValueError("统计局制造业调查指数超出范围")
                values[d][k] = v
    return values


def _change(text: str, unit: str) -> float | None:
    if re.match(r"持平(?=[，。；]|$)", text):
        return 0.0
    match = re.match(
        r"(增长|上升|提高|增加|下降|降低|减少)(\d+(?:\.\d+)?)(%|天|个百分点)", text
    )
    if not match:
        return None
    if match[3] != unit:
        if unit == "%":
            return None
        raise ValueError("统计局工业利润稿同比单位变化")
    return float(match[2]) * (-1 if match[1] in ("下降", "降低", "减少") else 1)


def _monthly_profit(body: str, month: int) -> float | None:
    # Only the signed rate for this month is a level. Never search past an
    # unrecognised clause for a rate that may belong to another industry.
    prefix = (
        rf"(?<![\d-]){month}月份?，(?:受[^。；]*?影响，)?(?:全国)?规模以上工业企业利润(?:总额)?"
        r"(?:同比|与上年同期(?=持平))"
        r"(?:由上月(?:(?:增长|下降)\d+(?:\.\d+)?%|持平)转为"
        r"|由(?:负转正|正转负|增转降|降转增)，(?:同比)?"
        r"|(?:增速|降幅|增幅)(?:比上月|较上月)?(?:加快|回落|收窄|扩大)\d+(?:\.\d+)?个百分点，(?:同比)?)?"
    )
    match = re.search(prefix, body)
    return _change(body[match.end() :], "%") if match else None


def _profit(page: str, last: date) -> dict[str, float]:
    tables = _tables(page)
    m = last.month
    period = f"1-{m}月份?" if m != 12 else r"(?:1-12月份?|全年)?"
    caption = rf"{last.year}年{period}(?:全国)?规模以上工业企业"
    summary = _table(tables, caption + "主要财务指标")
    ratios = _table(tables, caption + "经济效益指标")
    detail = _table(tables, caption + r"主要财务指标\(分行业\)")
    columns = ["营业收入", "营业成本", "利润总额"]
    if summary[:2] != [["分组", *columns], ["金额(亿元)", "同比增长(%)"] * 3] or detail[
        :3
    ] != [["行业", *columns], ["金额", "同比增长"] * 3, ["(亿元)", "(%)"] * 3]:
        raise ValueError("统计局工业利润表单位或列顺序变化")
    total = _named(summary[2:], 7)
    industries = _named(detail[3:], 7)
    if total["总计"] != industries["总计"]:
        raise ValueError("统计局工业利润表总计不符")
    values = dict(
        zip(
            ("revenue_ytd", "revenue_ytd_yoy"),
            map(_number, total["总计"][:2]),
            strict=True,
        )
    )
    for code, name in {"": "总计", **SECTORS}.items():
        key = f"profit_{code}_ytd" if code else "profit_ytd"
        _cells(values, (key, key + "_yoy"), total[name][-2:], required=True)
    for code, name in DIVISIONS.items():
        if name not in industries:
            continue
        amount, growth = industries[name][-2:]
        key = f"profit_{code}_ytd"
        if re.fullmatch(r"\(注\d+\)", growth):
            growth = ""
        _cells(values, (key, key + "_yoy"), (amount, growth))

    body = _text(page)
    if m != 2 and (rate := _monthly_profit(body, m)) is not None:
        values["profit_yoy"] = rate
    comparison = r"(?:同比|比上年(?:同期|末)?)" if m == 12 else "(?:同比)"
    for key, name in (
        ("receivables", "应收账款"),
        ("finished_inventory", "产成品存货"),
    ):
        match = re.search(
            name + r"(?:为)?(\d+(?:\.\d+)?)万亿元，" + comparison + "?", body
        )
        if not match:
            raise ValueError(f"统计局工业企业余额或单位未识别：{name}")
        values[key] = _number(match[1])
        if (rate := _change(body[match.end() :], "%")) is not None:
            values[key + "_yoy"] = rate

    levels = _named(ratios[3:], len(ratios[0]))["总计"]
    for key, name, unit in (
        ("profit_margin", "营业收入利润率", "%"),
        ("debt_ratio", "资产负债率", "%"),
        ("inventory_days", "产成品存货周转天数", "天"),
        ("receivable_days", "应收账款平均回收期", "天"),
    ):
        col = ratios[0][1:].index(name)
        dates = {f"1-{m}月"} if key == "profit_margin" else {f"{m}月末"}
        if m == 12:
            dates.add("全年" if key == "profit_margin" else "年末")
        if ratios[1][col] not in dates or ratios[2][col] != f"({unit})":
            raise ValueError(f"统计局工业效益表统计期或单位变化：{name}")
        values[key] = _number(levels[col])
        match = re.search(name + rf"为(\d+(?:\.\d+)?){unit}，" + comparison, body)
        if match:
            if _number(match[1]) != values[key]:
                raise ValueError(f"统计局工业效益正文与附表不符：{name}")
            delta = _change(body[match.end() :], "个百分点" if unit == "%" else "天")
            if delta is not None:
                values[key + "_yoy_change"] = delta
    return values


def _core_cpi(page: str, last: date) -> dict[str, float]:
    """The one row without food and energy, among the headline rows above the categories.

    Other rows begin with 其中 as well, so the whole name counts, and its group. A column is
    known by its header alone. January has none for the year to date."""
    m = last.month
    table = _table(_tables(page), rf"{last.year}年{m}月份?居民消费价格主要数据")
    rows = [row for row in table if row]
    spans = {"环比": "core_cpi_mom", "同比": "core_cpi_yoy", f"1-{m}月同比": "core_cpi_ytd_yoy"}
    if m == 12:  # the average of the whole year
        spans[f"{last.year}年"] = "core_cpi_ytd_yoy"
    columns = {span + "涨跌幅(%)": key for span, key in spans.items()}
    fields = [columns.get(name) for name in rows[0][1:]]
    expected = {*spans.values()} - ({"core_cpi_ytd_yoy"} if m == 1 else set())
    if None in fields or len({*fields}) != len(fields) or expected - {*fields}:
        raise ValueError(f"统计局居民消费价格表的列未识别：{'、'.join(rows[0][1:])}")
    names = [row[0] for row in rows]
    if names.count("居民消费价格") != 1 or names.count("按类别分") != 1:
        raise ValueError("统计局居民消费价格表的分组未识别")
    group = rows[names.index("居民消费价格") : names.index("按类别分")]
    found = [cells for name, *cells in group if name == "其中:不包括食品和能源"]
    if len(found) != 1 or len(found[0]) != len(fields):
        raise ValueError(f"统计局居民消费价格表里“其中：不包括食品和能源”应有一行，读到 {len(found)} 行")
    values: dict[str, float] = {}
    _cells(values, fields, found[0], required=True)
    return values


def _issue(title: str) -> tuple[str, date] | None:
    # Some titles describe a cumulative period, even when the table also has monthly data.
    match = re.match(
        r"(\d{4})年(?:1-)?(?:(\d{1,2})月份?|第?([一二三四])季度|全年)?(?:全国)?(.+)",
        title,
    )
    if not match:
        return None
    year, month, quarter, topic = match.groups()
    if topic.startswith("规模以上工业增加值") and month:
        feed = "nbs_output"
    elif topic.startswith("规模以上工业企业利润") and not quarter:
        feed = "nbs_profit"
    elif topic.startswith(("规模以上工业产能利用率", "工业产能利用率")) and quarter:
        feed = "nbs_capacity"
        month = 3 * ("一二三四".index(quarter) + 1)
    elif topic.startswith("中国采购经理指数运行情况") and month:
        feed = "nbs_pmi"
    elif topic.startswith("居民消费价格") and month:
        feed = "nbs_cpi"
    else:
        return None
    return feed, month_end(int(year), int(month or 12))


# The HTTP client's 32-entry LRU can evict the first index pages during backfill.
# Keep just the parsed listing for the lifetime of this run's client.
_DIRECTORIES: WeakKeyDictionary = WeakKeyDictionary()


def _listing(index: str):
    entries = []
    dates = []
    for item in re.findall(r"<li\b[^>]*>(.*?)</li>", index, re.IGNORECASE | re.DOTALL):
        link = re.search(r"""href=["']\./(\d{6}/t\d{8}_\d+\.html)["']""", item)
        stamp = re.search(r"\d{4}-\d{2}-\d{2}", item)
        title = re.search(r"""title=["']([^"']+)["']""", item)
        issue = _issue(_text(title[1] if title else item))
        if issue and not (link and stamp):
            raise ValueError("统计局数据发布目录缺少链接或发布日期")
        if link and stamp:
            published = date.fromisoformat(stamp[0])
            dates.append(published)
            if issue:
                entries.append((*issue, published, URL + link[1]))
    if not dates:
        raise ValueError("未读到统计局数据发布目录")
    return min(dates), entries


def _releases(feed: str, start: date, get: Callable[..., Any]):
    directory = _DIRECTORIES.setdefault(get, {})
    previous = date.max
    seen = set()
    for number in range(32):
        if number not in directory:
            url = URL + (f"index_{number}.html" if number else "")
            # A page that could not be read stops all these scans in this run.
            directory[number] = None
            directory[number] = _listing(
                nbs_property.read(get, url, lambda page: any(nbs_property.entries(page)))
            )
        if directory[number] is None:
            raise Stopped(f"统计局数据发布目录第 {number + 1} 页本次没有读到，不再请求")
        oldest, entries = directory[number]
        if oldest >= previous:
            raise ValueError("统计局数据发布目录未向前翻页")
        previous = oldest
        for kind, last, published, url in entries:
            if kind != feed or last < start or url in seen:
                continue
            if last.month in FEEDS[feed].get("skip_months", ()):
                continue
            seen.add(url)
            yield last, published, url
            if last == start:
                return
        if oldest < start:
            return
    raise ValueError("统计局数据发布目录超过回补范围")


class ReleaseClient:
    """Share index pages across NBS modules and remember malformed articles by period."""

    def __init__(self, get, state, feeds, now, retry, known):
        self.get = get
        self.known = known
        self.pages = {}
        self.now = now
        self.today = now.date()
        self.rejected = {}
        self.candidates = {}
        for feed in FEEDS.keys() & feeds.keys():
            previous = state.get("failures", {}).get(feed, {}).get("rejected", {})
            if not previous:
                continue
            checks = state["checks"][feed]
            self.candidates[feed] = dict(storage.periods(feeds[feed], now))
            for period in self.candidates[feed]:
                if period in previous:
                    if retry:
                        checks.pop(period, None)
                    else:
                        self.rejected.setdefault(feed, {})[period] = previous[period]

    @property
    def requests(self):
        return self.get.requests

    def __call__(self, url, *args, **kwargs):
        if url != URL and not url.startswith(URL + "index_"):
            return self.get(url, *args, **kwargs)
        if url not in self.pages:
            self.pages[url] = None
            self.pages[url] = self.get(url, *args, **kwargs)
        if self.pages[url] is None:
            raise Stopped("统计局数据发布目录本次没有读到，不再请求")
        return self.pages[url]

    def cooling(self, feed, day):
        item = self.rejected.get(feed, {}).get(_period(feed, day))
        return item and (self.today - date.fromisoformat(item["date"])).days < 7

    def reject(self, feed, period, reason):
        self.rejected.setdefault(feed, {})[period] = {
            "date": self.today.isoformat(),
            "reason": reason,
        }

    def accept(self, feed, period, published, values):
        # Apply the store's stale-page rule here so a failed recheck also
        # records its check time and does not cancel the next range.
        old = self.known.get(feed, {}).get(period)
        if old and (
            old["published"] > published or old["values"].keys() - values.keys()
        ):
            self.reject(feed, period, "返回旧稿或字段缺失，保留原版本")
            return False
        self.rejected.get(feed, {}).pop(period, None)
        return True

    def save_errors(self, root, state, result, now):
        # A normal return lets storage record the gap and keep every valid period.
        # Add the cause to the same check file so offline status also explains it.
        changed = False
        for feed, rejected in self.rejected.items():
            if not rejected or feed not in result["checked"]:
                continue
            detail = "；".join(
                f"{p} {r['reason']}" for p, r in sorted(rejected.items())
            )
            if feed in result["errors"]:
                detail = result["errors"][feed] + "；" + detail
            result["errors"][feed] = detail
            state["failures"][feed] = state["failures"].get(feed, {}) | {
                "checked": now.isoformat(),
                "detail": detail,
                "rejected": rejected,
            }
            changed = True
        if changed:
            storage.write_json(storage.folder(root) / "checks.json", state)


def _period(feed, day):
    return f"{day.year}-Q{day.month // 3}" if feed == "nbs_capacity" else f"{day:%Y-%m}"


def fetch(
    feed_id: str, start: date, end: date, get: Callable[..., Any]
) -> Iterator[dict[str, Any]]:
    client = get if isinstance(get, ReleaseClient) else None
    if client and feed_id in client.candidates:
        days = [d for d in client.candidates[feed_id].values() if start <= d <= end]
        if days and all(client.cooling(feed_id, day) for day in days):
            return
    parsed = set()
    for last, published, url in _releases(feed_id, start, get):
        if feed_id == "nbs_pmi":
            # Prefer the newest issue for overlapping months, including corrections.
            if month_end(last.year - 1, last.month) > end or last in parsed:
                continue
        elif last > end:
            continue
        if client and client.cooling(feed_id, last):
            continue
        page = nbs_property.read(
            get, url, nbs_property.article(published, _issue, (feed_id, last))
        )
        period = _period(feed_id, last)
        try:
            if published < last:
                raise ValueError("发布日期不符")
            if not nbs_property.is_out(page, published, url, get):
                continue
            if feed_id == "nbs_pmi":
                observations = _pmi(page, last)
            else:
                parser = {
                    "nbs_output": _output,
                    "nbs_profit": _profit,
                    "nbs_capacity": _capacity,
                    "nbs_cpi": _core_cpi,
                }[feed_id]
                observations = {last: parser(page, last)}
        except (KeyError, ValueError, IndexError) as exc:
            # Transport errors and verification pages still stop the source.
            reason = f"稿件解析失败，{exc!s}"[:160]
            logging.getLogger(__name__).warning(
                "%s %s %s %s", feed_id, period, reason, url
            )
            if client:
                client.reject(feed_id, period, reason)
            continue
        for day, values in reversed(observations.items()):
            if day in parsed or not start <= day <= end:
                continue
            parsed.add(day)
            period = _period(feed_id, day)
            if client and not client.accept(
                feed_id, period, published.isoformat(), values
            ):
                continue
            yield {
                "period": period,
                "published": published.isoformat(),
                "url": url,
                "values": values,
            }
        if min(observations) <= start:
            return
