"""国家统计局经济运行发布会。取初次发布值，按统计期末筛选。

人口自 2021 年、月季自 2024 年起。12 月、四季度和人口取次年 1 月的全年稿。综合稿无单独
1 月（含价格），2 月工业、服务业和社零仅录 1—2 月累计，不把累计当作当月。核心 CPI 只在正文里，
只取写明本期月份的那一句，其余月份留缺并写原因。

Migrated from PersonalAgent `sources/macro/nbs.py`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from html import unescape
from typing import Any

URL = "https://www.stats.gov.cn/sj/xwfbh/fbhwd/"

FEEDS: dict[str, dict[str, Any]] = {
    "nbs_year": {
        "lag": 10,
        "freq": "Y",
        "history": 5,
        "retain_from": 2025,
        "fields": {
            "births": ("出生人口", "万人", "population"),
            "deaths": ("死亡人口", "万人", "population"),
            "population": ("年末全国人口", "万人", "population"),
            "birth_rate": ("人口出生率", "‰", "population"),
            "death_rate": ("人口死亡率", "‰", "population"),
            "natural_growth": ("人口自然增长率", "‰", "population"),
            "population_16_59": ("16—59岁人口", "万人", "population"),
            "population_60_plus": ("60岁及以上人口", "万人", "population"),
            "population_65_plus": ("65岁及以上人口", "万人", "population"),
            "urbanization": ("常住人口城镇化率", "%", "population"),
        },
    },
    "nbs_quarter": {
        "lag": 10,
        "freq": "Q",
        # The full-year release prints annual migrant-worker figures instead.
        "optional": {
            "Q4": (
                "migrant_workers",
                "migrant_workers_yoy",
                "migrant_wage",
                "migrant_wage_yoy",
            )
        },
        "fields": {
            "gdp": ("国内生产总值（现价累计）", "亿元", "economy"),
            "gdp_yoy": ("国内生产总值（实际累计同比）", "%", "economy"),
            "income": ("全国居民人均可支配收入（累计）", "元", "income"),
            "income_yoy": ("全国居民人均可支配收入（实际累计同比）", "%", "income"),
            "income_median": ("全国居民人均可支配收入中位数（累计）", "元", "income"),
            "income_median_yoy": (
                "全国居民人均可支配收入中位数（名义累计同比）",
                "%",
                "income",
            ),
            "consumption": ("全国居民人均消费支出（累计）", "元", "income"),
            "consumption_yoy": ("全国居民人均消费支出（实际累计同比）", "%", "income"),
            "wage_income": ("人均工资性收入（累计）", "元", "income"),
            "wage_income_yoy": ("人均工资性收入（名义累计同比）", "%", "income"),
            "business_income": ("人均经营净收入（累计）", "元", "income"),
            "business_income_yoy": ("人均经营净收入（名义累计同比）", "%", "income"),
            "property_income": ("人均财产净收入（累计）", "元", "income"),
            "property_income_yoy": ("人均财产净收入（名义累计同比）", "%", "income"),
            "transfer_income": ("人均转移净收入（累计）", "元", "income"),
            "transfer_income_yoy": ("人均转移净收入（名义累计同比）", "%", "income"),
            "migrant_workers": ("外出务工农村劳动力（季末）", "万人", "employment"),
            "migrant_workers_yoy": ("外出务工农村劳动力同比", "%", "employment"),
            "migrant_wage": ("外出务工农村劳动力月均收入（当季）", "元", "employment"),
            "migrant_wage_yoy": (
                "外出务工农村劳动力月均收入同比",
                "%",
                "employment",
            ),
        },
    },
    "nbs_month": {
        "lag": 10,
        "freq": "M",
        "skip_months": (1,),
        "optional": {
            "02": (
                "industrial_yoy",
                "retail",
                "retail_yoy",
                "services_yoy",
                "sales_rate",
                "sales_rate_change",
                "export_delivery",
                "export_delivery_yoy",
                "core_cpi_yoy",
            ),
            # Quarter-end releases may give only the cumulative core rate; December does.
            "03": ("core_cpi_yoy",),
            "06": ("core_cpi_yoy",),
            "12": ("core_cpi_yoy",),
        },
        "fields": {
            "cpi_yoy": ("居民消费价格当月同比", "%", "prices"),
            "core_cpi_yoy": ("核心居民消费价格当月同比", "%", "prices"),
            "ppi_yoy": ("工业生产者出厂价格当月同比", "%", "prices"),
            "ppi_mining_yoy": ("采掘工业出厂价格当月同比", "%", "prices"),
            "ppi_raw_yoy": ("原材料工业出厂价格当月同比", "%", "prices"),
            "ppi_processing_yoy": ("加工工业出厂价格当月同比", "%", "prices"),
            "ppi_consumer_yoy": ("生活资料出厂价格当月同比", "%", "prices"),
            "ppirm_yoy": ("工业生产者购进价格当月同比", "%", "prices"),
            "industrial_yoy": ("规模以上工业增加值当月同比", "%", "economy"),
            "industrial_ytd_yoy": ("规模以上工业增加值累计同比", "%", "economy"),
            "sales_rate": ("工业产品销售率（当月）", "%", "economy"),
            "sales_rate_change": (
                "工业产品销售率较上年同期（当月）",
                "个百分点",
                "economy",
            ),
            "sales_rate_ytd": ("工业产品销售率（累计）", "%", "economy"),
            "sales_rate_ytd_change": (
                "工业产品销售率较上年同期（累计）",
                "个百分点",
                "economy",
            ),
            "export_delivery": ("工业出口交货值（当月）", "亿元", "economy"),
            "export_delivery_yoy": ("工业出口交货值当月同比", "%", "economy"),
            "export_delivery_ytd": ("工业出口交货值（累计）", "亿元", "economy"),
            "export_delivery_ytd_yoy": ("工业出口交货值累计同比", "%", "economy"),
            "services_yoy": ("服务业生产指数当月同比", "%", "economy"),
            "services_ytd_yoy": ("服务业生产指数累计同比", "%", "economy"),
            "retail": ("社会消费品零售总额（当月）", "亿元", "economy"),
            "retail_yoy": ("社会消费品零售总额当月同比", "%", "economy"),
            "retail_ytd": ("社会消费品零售总额（累计）", "亿元", "economy"),
            "retail_ytd_yoy": ("社会消费品零售总额累计同比", "%", "economy"),
            "investment": ("固定资产投资（不含农户，累计）", "亿元", "economy"),
            "investment_yoy": ("固定资产投资（不含农户）累计同比", "%", "economy"),
            "property_investment": ("房地产开发投资（累计）", "亿元", "property"),
            "property_investment_yoy": ("房地产开发投资累计同比", "%", "property"),
            "construction_area": ("房屋施工面积（累计）", "万平方米", "property"),
            "construction_area_yoy": ("房屋施工面积累计同比", "%", "property"),
            "new_starts": ("房屋新开工面积（累计）", "万平方米", "property"),
            "new_starts_yoy": ("房屋新开工面积累计同比", "%", "property"),
            "completions": ("房屋竣工面积（累计）", "万平方米", "property"),
            "completions_yoy": ("房屋竣工面积累计同比", "%", "property"),
            "unsold_area": ("商品房待售面积（期末）", "万平方米", "property"),
            "unsold_area_yoy": ("商品房待售面积同比", "%", "property"),
            "home_sales_area": ("新建商品房销售面积（累计）", "万平方米", "property"),
            "home_sales_area_yoy": ("新建商品房销售面积累计同比", "%", "property"),
            "home_sales": ("新建商品房销售额（累计）", "亿元", "property"),
            "home_sales_yoy": ("新建商品房销售额累计同比", "%", "property"),
            "unemployment": ("全国城镇调查失业率（当月）", "%", "employment"),
        },
    },
}

# Rows read alongside the required ones, as a pattern for the full row name (`section/name`
# where two sections share names) and one field per column: month, its growth, year to date,
# its growth. Housing stock and migrant workers are period-end figures and the migrant wage is
# a quarter's average, although all three sit in the year-to-date columns. 本季度 stands for the
# quarter of the release: the same row for another span is another figure.
_PPI = "工业生产者出厂价格/"
_ROWS: dict[str, dict[str, tuple[str | None, ...]]] = {
    "M": {
        "产品销售率（%）": (
            "sales_rate",
            "sales_rate_change",
            "sales_rate_ytd",
            "sales_rate_ytd_change",
        ),
        "出口交货值（亿元）": (
            "export_delivery",
            "export_delivery_yoy",
            "export_delivery_ytd",
            "export_delivery_ytd_yoy",
        ),
        "服务业生产指数": (None, "services_yoy", None, "services_ytd_yoy"),
        "房屋施工面积（万平方米）": (
            None,
            None,
            "construction_area",
            "construction_area_yoy",
        ),
        "房屋新开工面积（万平方米）": (None, None, "new_starts", "new_starts_yoy"),
        "房屋竣工面积（万平方米）": (None, None, "completions", "completions_yoy"),
        "商品房待售面积（万平方米）": (None, None, "unsold_area", "unsold_area_yoy"),
        _PPI + "采掘": (None, "ppi_mining_yoy", None, None),
        _PPI + "原材料": (None, "ppi_raw_yoy", None, None),
        _PPI + "加工": (None, "ppi_processing_yoy", None, None),
        _PPI + "生活资料": (None, "ppi_consumer_yoy", None, None),
        "工业生产者购进价格": (None, "ppirm_yoy", None, None),
    },
    "Q": {
        "全国居民人均可支配收入(（元）)?": (None, None, None, "income_yoy"),
        "全国居民人均可支配收入中位数(（元）)?": (
            None,
            None,
            None,
            "income_median_yoy",
        ),
        "全国居民人均消费支出(（元）)?": (None, None, None, "consumption_yoy"),
        "工资性收入(（元）)?": (None, None, "wage_income", "wage_income_yoy"),
        "经营净收入(（元）)?": (None, None, "business_income", "business_income_yoy"),
        "财产净收入(（元）)?": (None, None, "property_income", "property_income_yoy"),
        "转移净收入(（元）)?": (None, None, "transfer_income", "transfer_income_yoy"),
        "外出务工农村劳动力（万人，本季度末）": (
            None,
            None,
            "migrant_workers",
            "migrant_workers_yoy",
        ),
        "外出务工农村劳动力月均收入（元/人，本季度）": (
            None,
            None,
            "migrant_wage",
            "migrant_wage_yoy",
        ),
    },
}


def _text(fragment: str) -> str:
    return (
        "".join(unescape(re.sub(r"<[^>]+>", "", fragment)).split())
        .replace("—", "-")
        .replace("－", "-")
    )


def _named(rows: list[list[str]]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    repeated = set()
    section = ""
    for row in rows:
        if len(row) != 5:
            continue
        title, *cells = row
        name = re.sub(r"^[一二三四五六七八九十]+、", "", title)
        if name != title:
            section, keys = name, [name]
        else:
            keys = [name, f"{section}/{name}"]
        for key in keys:
            if key in result:
                repeated.add(key)
            result[key] = cells
    return {k: [] if k in repeated else v for k, v in result.items()}


def table_rows(page: str, last: date) -> dict[str, list[str]]:
    """Cells of the main table: month, its growth, year to date, its growth.

    Keys are the full printed row name without its leading section number, so a name with 、
    inside stays whole. A row below a numbered heading also has the key `heading/name`. A name
    printed more than once (衣着 under both CPI and PPI) keeps its bare key without any cells,
    so reading it fails and a caller has to use the longer one. That one is empty too if the
    heading itself has the name twice."""
    # 前面可能另有环比表，移动版也会重复整张表。
    for table in re.finditer(r"<table\b.*?</table>", page, re.DOTALL | re.IGNORECASE):
        rows = [
            [
                _text(c)
                for c in re.findall(
                    r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.DOTALL | re.IGNORECASE
                )
            ]
            for row in re.findall(
                r"<tr\b[^>]*>(.*?)</tr>", table[0], re.DOTALL | re.IGNORECASE
            )
        ]
        if len(rows) < 2 or rows[0] != ["指标", f"{last.month}月", f"1-{last.month}月"]:
            continue
        if rows[1] != ["绝对量", "同比增长（%）"] * 2:
            raise ValueError("统计局主要指标表单位或列顺序变化")
        caption = _text(page[: table.start()])[-60:]
        if not re.search(rf"{last.year}年(?:1-)?{last.month}月", caption):
            raise ValueError("统计局附表年份或月份不符")
        return _named(rows)
    raise ValueError(f"未找到统计局 {last:%Y-%m} 主要指标表")


def _annual(page: str) -> dict[str, float]:
    body = _text(page)
    patterns = {
        "population": r"年末全国人口(?:（[^）]*）)?(\d+)万人",
        "births": r"出生人口(\d+)万人",
        "deaths": r"死亡人口(\d+)万人",
        "population_16_59": r"16-59岁(?:的?劳动年龄)?人口(?:为)?(\d+)万人",
        "population_60_plus": r"60岁及以上人口(?:为)?(\d+)万人",
        "population_65_plus": r"65岁及以上人口(?:为)?(\d+)万人",
        "birth_rate": r"人口出生率为([\d.]+)‰",
        "death_rate": r"人口死亡率为([\d.]+)‰",
        "natural_growth": r"人口自然增长率为(-?[\d.]+)‰",
        "urbanization": r"城镇化率）为([\d.]+)%",
    }
    values = {}
    for key, pattern in patterns.items():
        match = re.search(pattern, body)
        if not match:
            raise ValueError(f"统计局全年稿人口指标或单位未识别：{key}")
        values[key] = float(match[1])
    return values


def _printed(freq: str, data: dict[str, list[str]], last: date) -> dict[str, float]:
    """The rows of `_ROWS`. A dropped row or an ellipsis leaves the field out, so one retired
    indicator cannot block a release. A repeated row or any other unreadable cell stops it."""
    values = {}
    quarter = "一二三四"[(last.month - 1) // 3] + "季度"
    for pattern, keys in _ROWS[freq].items():
        pattern = pattern.replace("本季度", quarter)
        found = [cells for name, cells in data.items() if re.fullmatch(pattern, name)]
        if len(found) > 1 or [] in found:
            raise ValueError(f"统计局附表指标重复：{pattern}")
        for key, cell in zip(keys, found[0] if found else (), strict=False):
            if key is None or not cell.strip("…"):
                continue
            unit = r"[（(]百分点[）)]" if key.endswith("_change") else ""
            match = re.fullmatch(r"(-?\d+(?:\.\d+)?)" + unit, cell)
            if not match:
                raise ValueError(f"统计局附表指标、单位或数值异常：{pattern}")
            values[key] = float(match[1])
    return values


def _core_cpi(page: str, month: int) -> dict[str, float]:
    """Core CPI for the month alone, printed only in the text.

    A figure counts only if its own sentence opens with this very month: 9月份核心CPI同比上涨1.0%.
    Nothing is carried over from the sentences before. An ordinary month names the month once, at
    the head of the paragraph, and so has a gap: whose month the later sentences speak of has to
    be guessed from every span in between."""
    own = re.compile(
        rf"(?:其中，?)?{month}月份，?(?:扣除食品和能源价格后?的)?"
        r"核心CPI同比(?:(上涨|下降)(\d+(?:\.\d+)?)%|持平)(?=，|$)"
    )
    # A sentence about another year hands that year on to the ones after it.
    another_year = re.compile(r"(?:^|。)[^。，]*(?<![与比较])(?:上年|去年|\d{4}年)")
    found = set()
    for block in re.split(r"(?i)</?(?:p|div|h\d|li|td|tr)\b[^>]*>", page):
        text = _text(block)
        for sentence in re.finditer("[^。；]+", text):
            match = own.match(sentence[0])
            if match and not another_year.search(text[: sentence.start()]):
                found.add(float(match[2] or 0) * (-1 if match[1] == "下降" else 1))
    return {"core_cpi_yoy": found.pop()} if len(found) == 1 else {}


def _parse(freq: str, page: str, last: date) -> dict[str, Any]:
    """Figures of a release, and `unread` for a core CPI it prints that was not taken."""
    values = _values(freq, page, last)
    if freq != "M":
        return {"values": values}
    core = _core_cpi(page, last.month)
    printed = re.search(r"核心CPI[^。；]*\d%", _text(page))
    gap = {"unread": ["core_cpi_yoy"]} if printed and not core else {}
    return {"values": values | core} | gap


def _values(freq: str, page: str, last: date) -> dict[str, float]:
    if freq == "Y":
        if not re.search(rf"<title>\s*{last.year}年", page, re.IGNORECASE):
            raise ValueError("统计局全年稿标题年份不符")
        return _annual(page)
    data = table_rows(page, last)

    def number(label: str, col: int) -> float:
        row = data.get(label)
        if not row or not re.fullmatch(r"-?\d+(?:\.\d+)?", row[col]):
            raise ValueError(f"统计局附表指标、单位或数值异常：{label}")
        return float(row[col])

    # 列顺序依次为当月量、当月同比、累计量、累计同比。失业率取水平。
    if freq == "Q":
        # 部分期次把“元”分列在各行，而非统一标在分组标题。
        unit = "" if "居民收入和支出（元/人）" in data else "（元）"
        return {
            "gdp": number("国内生产总值（亿元）", 2),
            "gdp_yoy": number("国内生产总值（亿元）", 3),
            "income": number("全国居民人均可支配收入" + unit, 2),
            "income_median": number("全国居民人均可支配收入中位数" + unit, 2),
            "consumption": number("全国居民人均消费支出" + unit, 2),
            **_printed(freq, data, last),
        }

    industry, retail = "规模以上工业增加值", "社会消费品零售总额（亿元）"
    values = {
        "cpi_yoy": number("居民消费价格", 1),
        "ppi_yoy": number("工业生产者出厂价格", 1),
        "unemployment": number("全国城镇调查失业率（%）", 0),
        "industrial_ytd_yoy": number(industry, 3),
        "retail_ytd": number(retail, 2),
        "retail_ytd_yoy": number(retail, 3),
    }
    if last.month != 2:
        values.update(
            industrial_yoy=number(industry, 1),
            retail=number(retail, 0),
            retail_yoy=number(retail, 1),
        )
    for key, label in (
        ("investment", "固定资产投资（不含农户）（亿元）"),
        ("property_investment", "房地产开发投资（亿元）"),
        ("home_sales_area", "新建商品房销售面积（万平方米）"),
        ("home_sales", "新建商品房销售额（亿元）"),
    ):
        values[key] = number(label, 2)
        values[key + "_yoy"] = number(label, 3)
    return values | _printed(freq, data, last)


def fetch(
    feed_id: str, start: date, end: date, get: Callable[..., Any]
) -> Iterator[dict[str, Any]]:
    return releases(FEEDS[feed_id]["freq"], start, end, get, _parse)


def releases(
    freq: str,
    start: date,
    end: date,
    get: Callable[..., Any],
    parse: Callable[[str, str, date], dict[str, Any]],
) -> Iterator[dict[str, Any]]:
    from .nbs_property import read  # which imports this module

    first = date(2021, 12, 31) if freq == "Y" else date(2024, 1, 1)
    if end < first:
        raise ValueError(f"统计局该序列仅支持 {first.year} 年起")
    start = max(start, first)
    step = {"M": 1, "Q": 3, "Y": 12}[freq]
    page = 0
    previous = date.max
    while start <= end:
        index = read(get, URL + (f"index_{page}.html" if page else ""))
        found = False
        for item in re.findall(
            r"<li\b[^>]*>(.*?)</li>", index, re.IGNORECASE | re.DOTALL
        ):
            if "经济" not in item or "经济普查" in item:
                continue
            link = re.search(r"""href=["']\./(\d{6}/t\d{8}_\d+\.html)["']""", item)
            stamp = re.search(r"\d{4}-\d{2}-\d{2}", item)
            if not link and not stamp:  # 页脚的国际组织导航
                continue
            if not link or not stamp:
                raise ValueError("统计局经济运行稿目录缺少链接或发布日期")
            found = True
            published = date.fromisoformat(stamp[0])
            last = published.replace(day=1) - timedelta(days=1)
            if last >= previous:
                raise ValueError("统计局经济运行稿目录期次重复或顺序异常")
            previous = last
            if last < start:
                return
            if last > end or last.month % step or last.month == 1:
                continue
            url = URL + link[1]
            article = read(get, url)
            # 旧版只有正文时间戳，迁站后的网址日期可能晚于实际发布日期。
            if not re.search(
                rf'(?:name="PubDate" content="|>\s*){published:%Y/%m/%d} \d{{2}}:\d{{2}}',
                article,
            ):
                raise ValueError(f"统计局稿件发布日期不符或访问受阻：{url}")
            period = {
                "Y": str(last.year),
                "Q": f"{last.year}-Q{last.month // 3}",
                "M": last.strftime("%Y-%m"),
            }[freq]
            yield {
                "period": period,
                "published": stamp[0],
                "url": url,
            } | parse(freq, article, last)
            if last == start:
                return
        if not found:
            raise ValueError("未读到统计局经济运行发布会目录")
        page += 1
