"""中国宏观观察报告的纯渲染。不读写文件、数据库或网络，没有副作用。

迁移自 PersonalAgent ``skills/macro-analysis/scripts/report.py``。章节文字、分析与
校验沿用原版；缓存、存储、增量判断、预测存档与回测评分由调用方负责，本模块只
接收已按 as-of 过滤的输入并返回 markdown。

输入结构与原版相同：

- ``feeds``：``{feed: spec}``，``spec["fields"]`` 为 ``{key: (名称, 单位, 模块)}``。
- ``data``：``{feed: {period: row}}``，``row`` 含 ``id``、``url``、``published`` 与
  ``values``（``{key: number}``）。缺失的值不出现或为 ``None``，一律不填零。
- ``coverage``：``{feed: {latest, missing, missing_fields, error, ...}}``，日频另有
  ``unquoted_weekdays``。

章节文字、计算或依赖版本变化时升 ``VERSION``；调用方用 :func:`section_version`
作为章节缓存键的一部分。
"""

from __future__ import annotations

import hashlib
import math
import re
from datetime import date

from finqc.ingest.china import mof, nbs_industry
from finqc.ingest.china.comparison import MISMATCH, UNREAD, UNREAD_ITEM, gap
from finqc.models import china_macro, cohort_factors, demography
from finqc.models.china_macro import baselines, forward, fx_stats, growth

VERSION = "china_macro_report@3"

_INDUSTRY_TITLES = {
    "nbs_profit": "利润、回款与库存",
    "nbs_output": "工业增加值与实物产量",
    "nbs_capacity": "产能利用率",
    "nbs_pmi": "制造业调查",
}

TITLES = {
    "safe_fx": "美元与港元",
    "safe_reserves": "外汇储备",
    "safe_gold": "黄金储备",
    "safe_flows": "银行结售汇",
    "nbs_year": "人口",
    "nbs_quarter": "经济与居民收入",
    "nbs_month": "物价、需求、就业与住房",
    "nbs_cpi": "核心 CPI",
    "nbs_property": "房企到位资金与二手房网签",
    "nbs_home_prices": "70 城住宅价格",
    "pbc_money": "货币与信用",
    "pbc_household": "住户人民币存贷款余额",
    "mof_debt": "地方政府债务",
    "mof_fiscal": "财政与税收",
    "customs_trade": "货物贸易",
    **_INDUSTRY_TITLES,
}

HEADER = "# 中国宏观经济观察"
HISTORICAL_NOTE = (
    "仅显示截至当日已在本地留存且已公开的版本。首次采集前的发布历史不能完整重建。"
)
NO_NEWS = "本次没有新增或修订的观测。"
EMPTY_SECTION = "没有可用观测，本节不作推断。"
LIMITS = (
    "同一公报的分项校验只能发现不一致。海关数据取自统计局附表，央行及外汇局披露的外储同源。"
    "表中“变动”标“公布”的取公报同比，其余按两期原公布值计算，不含基期修订。"
    "货币与信用的年内累计增减可正可负，变动列差额，不算百分比。"
    "标“自算”的没有取得公布值，由两期已舍入的数算出，末位可能差 1。"
    f"标“{UNREAD}”“{UNREAD_ITEM}”或“{MISMATCH}”的留空，不用自算值代替。"
    "月度是自然月，累计从年初起算。金额同比按原值重算时可能受修订、舍入及口径调整影响。"
    "未取得的值不填零。汇率变化取基准日或之前最近报价，超过十天不使用。"
)
# A level and the growth its own release prints beside it. Last year's total is restated every
# year, so dividing two releases gives another figure. A level without an entry is recomputed.
PUBLISHED = {
    **{
        k: k + "_yoy"
        for k in (
            "retail",
            "retail_ytd",
            "investment",
            "property_investment",
            "home_sales_area",
            "home_sales",
            "construction_area",
            "new_starts",
            "completions",
            "unsold_area",
            "export_delivery",
            "export_delivery_ytd",
            "gdp",
            "income",
            "income_median",
            "consumption",
            "wage_income",
            "business_income",
            "property_income",
            "transfer_income",
            "migrant_workers",
            "migrant_wage",
            "m0",
            "m1",
            "m2",
            "loans",
            "deposits",
            "tsf",
            "gov_bonds",
            "fiscal_spending",
            "fund_spending",
            "local_fund_spending",
            *mof.SPENDING_ITEMS,
            "trade_total",
            "exports",
            "imports",
        )
    },
    "sales_rate": "sales_rate_change",
    "sales_rate_ytd": "sales_rate_ytd_change",
    "trade_total_ytd": "trade_total_yoy_ytd",
    "exports_ytd": "exports_yoy_ytd",
    "imports_ytd": "imports_yoy_ytd",
}
# Nominal levels whose published growth is real, and those beside them whose growth is nominal.
REAL = frozenset({"gdp", "income", "consumption"})
NOMINAL = frozenset(
    {
        "income_median",
        "wage_income",
        "business_income",
        "property_income",
        "transfer_income",
    }
)
# A signed year-to-date credit flow and the difference its release prints, in 亿元.
DIFFERENCES = {
    "tsf_flow_ytd": "tsf_flow_yoy_diff",
    "real_rmb_loans_ytd": "real_rmb_loans_yoy_diff",
    "gov_bond_net_ytd": "gov_bond_net_yoy_diff",
    "corp_bond_net_ytd": "corp_bond_net_yoy_diff",
    "equity_ytd": "equity_yoy_diff",
}
_LEVEL = {change: level for level, change in (PUBLISHED | DIFFERENCES).items()}
# Read for the change column of their level alone, without a row of their own.
_CHANGE_ONLY = frozenset(DIFFERENCES.values()) | {k + "_yoy" for k in mof.SPENDING_ITEMS}
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def flatten(data: dict) -> dict:
    """``{feed: {period: row}}`` → ``{key: {period: value}}``，跳过缺值。"""
    series: dict = {}
    for rows in data.values():
        for period, row in rows.items():
            for key, value in row["values"].items():
                if _number(value):
                    series.setdefault(key, {})[period] = value
    return series


def fmt(value) -> str:
    return f"{value:,.5f}".rstrip("0").rstrip(".")


def credit_change(value: float) -> str:
    """A difference in 亿元 as the PBC prints one: in 万亿元 with two decimals from there on."""
    if abs(value) >= 10_000:
        return f"{value / 10_000:+,.2f} 万亿元"
    return f"{value:+,.0f} 亿元"


def _computed_change(value: float, old: float) -> str:
    """The difference of two totals in 万亿元. From one 万亿元 on they are printed with two
    decimals, below that in whole 亿元, and the difference is no finer than the coarser one."""
    if max(abs(value), abs(old)) >= 1:
        return f"{value - old:+,.2f} 万亿元（自算）"
    return credit_change(10_000 * (value - old)) + "（自算）"


def _change_cell(feed: str, key: str, unit: str, row: dict, old: float | None) -> str:
    """The printed comparison. Without one, the difference of two releases, marked as such where
    the release usually prints it. Never a calculation in the place of a figure left unread."""
    v = row["values"][key]
    if why := gap(row, DIFFERENCES.get(key, PUBLISHED.get(key))):
        return why
    # Signed credit flows need absolute differences even with a positive base.
    if feed == "pbc_money" and key.endswith("_ytd"):
        reported = row["values"].get(DIFFERENCES.get(key, ""))
        if _number(reported):
            return credit_change(reported) + "（公布）"
        return "—" if old is None else _computed_change(v, old)
    announced = row["values"].get(PUBLISHED.get(key, ""))
    if _number(announced):
        if unit == "%":
            return f"{announced:+g} 个百分点（公布）"
        kind = "，实际" if key in REAL else "，名义" if key in NOMINAL else ""
        return f"{announced:+g}%（公布{kind}）"
    if old is None:
        return "—"
    if unit in ("%", "‰", "个百分点"):
        return f"{v - old:+.2f}" + (" 千分点" if unit == "‰" else " 个百分点")
    own = "（自算）" if feed == "mof_fiscal" and key in mof.SPENDING_YOY else ""
    if old <= 0 or v < 0:
        return f"{v - old:+,.2f} {unit}{own}"
    return f"{growth(v, old):+.2f}%{own}"


def change(rows: dict, key: str, p: str):
    """同一期间相对上年同期的原值增速（%），任一端缺失或基期非正时为 ``None``。"""
    old = rows.get(forward(p, -1), {}).get("values", {}).get(key)
    current = rows.get(p, {}).get("values", {}).get(key)
    if not (_number(current) and _number(old)) or old <= 0:
        return None
    return growth(current, old)


def rate_table(rows: dict):
    series = flatten({"fx": rows})
    p = max(rows)
    v = rows[p]["values"]
    yield "银行实际成交需另外计入点差和费用。正变动表示外币相对人民币升值。"
    yield "\n|中间价|人民币元|7日|30日|90日|1年|3年分位|5年分位|10年分位|"
    yield "|---|---:|---:|---:|---:|---:|---:|---:|---:|"
    for key, name in (("usd_cny", "美元"), ("hkd_cny", "港元")):
        stats = fx_stats(series[key])
        values = [
            f"{stats['changes'][k]:+.2f}%" if k in stats["changes"] else "—"
            for k in ("7日", "30日", "90日", "1年")
        ]
        values += [
            f"{stats['ranks'][k]:.1f}%" if k in stats["ranks"] else "—"
            for k in (3, 5, 10)
        ]
        yield f"|{name}|{fmt(v[key])}|" + "|".join(values) + "|"
    cross = v["usd_cny"] / v["hkd_cny"]
    yield (
        f"\n两项中间价折算约 **{cross:.4f} 港元/美元**。两种资产都承受人民币升值风险。"
        "分位为历史报价不高于当前价的比例。"
    )
    yield (
        "\n过去一年折成人民币的回报和盈亏平衡汇率见宏观跟踪（`finqc.research.macro_watch`），"
        "自定情景用 `finqc.research.china_macro fx`。"
    )


def property_funds(rows: dict):
    """到位资金分项和二手房网签。同比只用公布值，不重算。"""
    p = max(rows)
    v = rows[p]["values"]
    earlier = max((q for q in rows if q[:4] == p[:4] and q < p), default=None)
    others = [(q, rows.get(q, {}).get("values", {})) for q in (earlier, forward(p, -1))]
    yield (
        "均为年初至当月累计，同比是统计局公布的可比口径，不用两期原值相减。"
        "分项没有列全，相加小于合计。"
    )
    yield (
        f"\n|到位资金|{p}（亿元）|公布同比|"
        + "|".join(f"{q} 公布同比" if q else "上期公布同比" for q, _ in others)
        + "|\n|---|---:|---:|---:|---:|"
    )
    for key, name in (
        ("property_funds", "合计"),
        ("property_loans", "国内贷款"),
        ("property_self_raised", "自筹资金"),
        ("property_deposits", "定金及预收款"),
        ("property_mortgages", "个人按揭贷款"),
        ("property_foreign", "利用外资"),
    ):
        if not _number(v.get(key)):
            continue
        rates = [x.get(key + "_yoy") for x in (v, *(old for _, old in others))]
        cells = [f"{x:+.1f}%" if _number(x) else "—" for x in rates]
        yield f"|{name}|{v[key]:,.0f}|" + "|".join(cells) + "|"
    resale = [q for q in sorted(rows) if _number(rows[q]["values"].get("resale_area"))]
    if resale:
        yield (
            f"\n**城镇二手房网签面积**（住房城乡建设部数据，不限住宅）2026 年 9 月 15 日首次公布，"
            f"首期是 1—8 月累计，现有 {len(resale)} 期，这里不算历史分位。原稿没有说明同比是否按可比口径。"
        )
        yield "\n|年初累计至|万平方米|公布同比|\n|---|---:|---:|"
        for q in resale[-6:]:
            old = rows[q]["values"]
            rate = old.get("resale_area_yoy")
            shown = f"{rate:+.1f}%" if _number(rate) else "—"
            yield f"|{q}|{old['resale_area']:,.0f}|{shown}|"


def home_prices(rows: dict):
    """70 城涨平跌城数和变动幅度的中位数，最近六期。"""
    yield (
        "城数依次为上涨、持平、下跌。中位数由公布的逐城指数算出，不是全国均价的变动，"
        "也不是统计局另行公布的各线城市平均。指数只有一位小数，持平也包含当月无成交的城市。"
    )
    groups = [
        (f"{home}_{span}", name + label)
        for home, name in (("new_home", "新房"), ("resale_home", "二手"))
        for span, label in (("mom", "环比"), ("yoy", "同比"))
    ]
    yield (
        "\n|统计期|"
        + "|".join(f"{name}城数|中位数" for _, name in groups)
        + "|\n|---|"
        + "---:|" * (2 * len(groups))
    )
    for q in sorted(rows)[-6:]:
        v = rows[q]["values"]
        cells = []
        for key, _ in groups:
            counts = [v.get(f"{key}_{side}") for side in ("up", "flat", "down")]
            middle = v.get(f"{key}_median")
            cells.append(
                " / ".join(f"{x:.0f}" for x in counts)
                if all(_number(x) for x in counts)
                else "—"
            )
            cells.append(f"{middle:+.2f}%" if _number(middle) else "—")
        yield f"|{q}|" + "|".join(cells) + "|"
    yield "\n2026 年 1 月起改用 2025 年基期和新权数，更早的期次没有接入。"


def _spending_table(rows: dict, p: str):
    year, month = map(int, p.split("-"))
    if month < 2:
        return

    def endpoint(key, m):
        label = f"{year}-{m:02}"
        current = rows.get(label, {}).get("values", {})
        prior = rows.get(forward(label, -1), {}).get("values", {})
        raw, announced = change(rows, key, label), current.get(key + "_yoy")
        if raw is None or not _number(announced) or abs(raw - announced) > 0.1 + 1e-9:
            return current.get(key), None
        return current[key], prior[key]

    def spending(key, first, last):
        # Both endpoints must pass the cumulative base check before differencing.
        value, base = endpoint(key, last)
        if not _number(value):
            return "—"
        rate = None
        if first == 1:
            rate = rows[p]["values"].get(key + "_yoy")
        else:
            before, old = endpoint(key, first - 1)
            if not _number(before):
                return "—"
            value -= before
            if base is not None and old is not None and base > old:
                rate = growth(value, base - old)
        shown = f"{rate:+.1f}%" if _number(rate) else "—"
        return f"{value:,.0f}（{shown}）"

    if month == 2:
        periods = [(1, 2)]
        yield "1—2 月合并发布，单位为亿元，括号内为公报累计同比。"
    else:
        periods = [(month, month)]
        if month >= 4:
            periods = [(month - 1, month - 1), (month, month), (month - 1, month)]
        yield (
            "支出按累计原值差分，单位为亿元，括号内为重算同比。"
            "基数缺失或非正、公报累计同比缺失，或任一端累计同比与公报相差超过 0.1 个百分点时，"
            "不列重算同比。1—2 月合并发布。政府性基金预算支出可能含银行注资。"
        )
    lines = [
        "|统计期|全国一般公共预算|全国政府性基金预算|其中地方基金预算|",
        "|---|---:|---:|---:|",
    ]
    for first, last in periods:
        label = f"{year}-{first:02}" + (
            f" 至 {last:02} 月合计" if first != last else ""
        )
        cells = [
            spending(key, first, last)
            for key in ("fiscal_spending", "fund_spending", "local_fund_spending")
        ]
        lines.append(f"|{label}|" + "|".join(cells) + "|")
    yield "\n".join(lines)


def _balance_table(spec: dict, rows: dict, p: str) -> str:
    year, month = map(int, p.split("-"))
    previous = f"{year}-{month - 1:02}" if month > 1 else f"{year - 1}-12"
    table = ["|指标|本月末|上月末|较上月增减|上年同期|", "|---|---:|---:|---:|---:|"]
    prior = rows.get(previous, {}).get("values", {})
    annual = rows.get(forward(p, -1), {}).get("values", {})
    for key, (name, unit, _) in spec["fields"].items():
        value = rows[p]["values"].get(key)
        if not _number(value):
            continue
        old = prior.get(key)
        cells = [
            f"{name}（{unit}）",
            fmt(value),
            fmt(old) if _number(old) else "—",
            f"{value - old:+,.2f}" if _number(old) else "—",
            fmt(annual[key]) if _number(annual.get(key)) else "—",
        ]
        table.append("|" + "|".join(cells) + "|")
    return "\n".join(table)


def insights(feed: str, rows: dict):
    p = max(rows)
    v = rows[p]["values"]

    def has(*names):
        return all(_number(v.get(k)) for k in names)

    if feed == "safe_fx" and has("usd_cny", "hkd_cny"):
        yield from rate_table(rows)
    if feed == "nbs_property":
        yield from property_funds(rows)
    if feed == "nbs_home_prices":
        yield from home_prices(rows)
    if has("settled", "sold"):
        text = f"{p} 银行结售汇差额 **{v['settled'] - v['sold']:+,.0f} 亿元**"
        if has("receipts", "payments"):
            text += (
                f"，银行代客涉外收付款差额 **{v['receipts'] - v['payments']:+,.0f} 亿元**。"
                "结售汇含银行自身和客户，按兑换时点统计。涉外收付款只计代客业务，按收付时点统计"
            )
        yield text + "。"
    if feed == "safe_gold":
        yield "来源为国家外汇管理局《官方储备资产》。数量和美元价值分别列示，仅供本机研究。"
    if has("reserves"):
        yield f"月末外储 {v['reserves']:,.0f} 亿美元，汇率折算和资产价格变化也会影响余额。"
    if has("births", "deaths", "population") and v["population"] > 0:
        yield (
            f"出生 {v['births']:g} 万人，死亡 {v['deaths']:g} 万人，"
            f"自然增减 **{v['births'] - v['deaths']:+g} 万人**。"
        )
        yield (
            "若公布数相对实际数高估 5% 或 10%，对应出生基数为 "
            + "、".join(f"{v['births'] / k:.1f} 万人" for k in (1.05, 1.10))
            + "。两者都是假设，单一公报无法识别高报幅度。"
        )
        if has("population_65_plus"):
            yield f"65 岁及以上占年末人口 {100 * v['population_65_plus'] / v['population']:.1f}%。"
        earlier = [
            rows.get(forward(p, -n), {}).get("values", {}).get("births") for n in (1, 2)
        ]
        if v["births"] > 0 and all(_number(b) for b in earlier):
            base = v["births"] + sum(earlier)
            out = earlier[1]
            cases = [
                f"{r:+.0%} 时 {100 * (v['births'] * (1 + r) - out) / base:+.1f}%"
                for r in (-0.10, 0, 0.05)
            ]
            yield (
                "以连续三届出生合计近似婴幼儿需求基数。若下年出生同比变化为 "
                + "、".join(cases)
                + "。未调整死亡及迁移。"
            )
    if has("income", "income_median", "consumption") and v["income"] > 0:
        yield (
            f"可支配收入中位数为平均数的 **{100 * v['income_median'] / v['income']:.1f}%**，"
            f"人均消费支出占人均收入 {100 * v['consumption'] / v['income']:.1f}%。"
            "均值变化不一定代表典型家庭。"
        )
    if has("income_yoy", "income_median_yoy", "consumption_yoy"):
        yield (
            f"人均可支配收入累计实际同比 {v['income_yoy']:+g}%，人均消费支出实际同比 "
            f"{v['consumption_yoy']:+g}%，收入中位数名义同比 {v['income_median_yoy']:+g}%。"
        )
    sources = {
        "wage_income": "工资性收入",
        "business_income": "经营净收入",
        "property_income": "财产净收入",
        "transfer_income": "转移净收入",
    }
    if has("income", *sources, *(k + "_yoy" for k in sources)) and v["income"] > 0:
        yield (
            "四类收入的名义同比及占比："
            + "，".join(
                f"{name} {v[k + '_yoy']:+g}%（占 {100 * v[k] / v['income']:.1f}%）"
                for k, name in sources.items()
            )
            + "。"
        )
    if has(
        "migrant_workers", "migrant_workers_yoy", "migrant_wage", "migrant_wage_yoy"
    ):
        yield (
            f"季末外出务工农村劳动力 {v['migrant_workers']:,.0f} 万人，"
            f"同比 {v['migrant_workers_yoy']:+g}%，当季月均收入 {v['migrant_wage']:,.0f} 元，"
            f"同比 {v['migrant_wage_yoy']:+g}%。人数为季末时点，与年报的农民工口径不同，不相减。"
        )
    if has("cpi_yoy", "ppi_yoy"):
        yield (
            f"CPI 同比 {v['cpi_yoy']:+g}%，PPI 同比 {v['ppi_yoy']:+g}%，"
            f"相差 {v['cpi_yoy'] - v['ppi_yoy']:+.1f} 个百分点。"
        )
        if v["cpi_yoy"] * v["ppi_yoy"] < 0:
            yield "消费端与出厂价格方向不同，需要分开判断居民购买力和工业企业的价格压力。"
    if has("core_cpi_yoy"):
        yield f"扣除食品和能源的核心 CPI 同比 {v['core_cpi_yoy']:+g}%。"
    stages = {
        "ppi_mining_yoy": "采掘",
        "ppi_raw_yoy": "原材料",
        "ppi_processing_yoy": "加工",
        "ppi_consumer_yoy": "生活资料",
    }
    if has(*stages):
        yield (
            "PPI 分环节同比："
            + "，".join(f"{name} {v[k]:+g}%" for k, name in stages.items())
            + "。"
        )
    if has("ppirm_yoy", "ppi_yoy"):
        yield (
            f"工业生产者购进价格同比 {v['ppirm_yoy']:+g}%，减出厂价格为 "
            f"**{v['ppirm_yoy'] - v['ppi_yoy']:+.1f} 个百分点**。"
            "两者篮子不同，差额只比较涨幅，不等于企业毛利的变化。"
        )
    if has("industrial_yoy", "retail_yoy"):
        yield (
            f"当月规上工业增加值实际同比 {v['industrial_yoy']:+g}%，"
            f"社零名义同比 {v['retail_yoy']:+g}%。价格口径和行业范围不同。"
        )
    # February has no figures for the month alone.
    for span, ytd in (("当月", ""), ("年初累计", "_ytd")):
        rate, gap = f"sales_rate{ytd}", f"sales_rate{ytd}_change"
        services, export = f"services{ytd}_yoy", f"export_delivery{ytd}_yoy"
        if has(rate, gap, services, export):
            yield (
                f"{span}服务业生产指数同比 {v[services]:+g}%，工业出口交货值同比 "
                f"{v[export]:+g}%，工业产品销售率 {v[rate]:g}%，较上年同期 {v[gap]:+g} 个百分点。"
            )
            break
    areas = {
        "new_starts": "房屋新开工",
        "construction_area": "施工",
        "completions": "竣工",
        "unsold_area": "月末商品房待售",
    }
    if has(*areas, *(k + "_yoy" for k in areas)):
        yield (
            "年初累计"
            + "，".join(
                f"{name} {v[k]:,.0f} 万平方米（公布同比 {v[k + '_yoy']:+g}%）"
                for k, name in areas.items()
            )
            + "。施工面积含本年已竣工和中途停工的房屋，待售是存量，都不能用两期相减推算单月。"
        )
    if has("home_sales", "home_sales_area") and v["home_sales_area"] > 0:
        yield (
            f"累计商品房成交均价约 {10000 * v['home_sales'] / v['home_sales_area']:,.0f} 元/平方米，"
            "城市与户型构成会改变均价。"
        )
    if has("m1_yoy", "m2_yoy"):
        yield (
            f"M1 与 M2 同比增速相差 **{v['m1_yoy'] - v['m2_yoy']:+.1f} 个百分点**。"
            "仅用新口径 M1，不能据此直接推断资金去向。"
        )
    if has("gov_bonds", "tsf") and v["tsf"] > 0:
        yield (
            f"社融存量中政府债券占 {100 * v['gov_bonds'] / v['tsf']:.1f}%。"
            "此余额已包含地方政府债券，不与地方债务余额相加。"
        )
    if (
        has("tsf_flow_ytd", "gov_bond_net_ytd", "gov_bond_net_yoy_diff")
        and v["tsf_flow_ytd"] > 0
    ):
        yield (
            f"截至 {p}，年内社融增量 {fmt(v['tsf_flow_ytd'])} 万亿元，"
            f"其中政府债券净融资 {fmt(v['gov_bond_net_ytd'])} 万亿元，"
            f"占 {100 * v['gov_bond_net_ytd'] / v['tsf_flow_ytd']:.1f}%，"
            f"政府债券净融资同比 {v['gov_bond_net_yoy_diff']:+,.0f} 亿元（公报）。"
        )
    if has("corp_loans_ytd"):
        yield "企（事）业单位含机关团体。按部门列示的人民币贷款与社融中的实体贷款统计范围不同。"
    if feed == "pbc_household":
        yield "人民银行《金融机构人民币信贷收支表》按期限和用途分列月末余额。中长期消费贷款还包括住房贷款以外的消费贷款。"
    if has("local_refinancing", "local_issuance") and v["local_issuance"] > 0:
        yield (
            f"{p} 地方债发行 {fmt(v['local_issuance'])} 亿元，"
            f"其中再融资债券 {fmt(v['local_refinancing'])} 亿元，"
            f"占 {100 * v['local_refinancing'] / v['local_issuance']:.1f}%。"
        )
    if has("issue_rate", "stock_rate"):
        yield (
            f"{p} 地方政府债券当月平均发行利率 {v['issue_rate']:.2f}%，"
            f"月末存量平均利率 {v['stock_rate']:.2f}%。"
        )
    if has("fiscal_spending", "fund_spending"):
        yield from _spending_table(rows, p)
    if (
        has("fiscal_revenue", "fiscal_spending", "tax_revenue", "interest")
        and v["fiscal_revenue"] > 0
    ):
        rev, spend, interest = v["fiscal_revenue"], v["fiscal_spending"], v["interest"]
        yield (
            f"累计支出减收入为 **{spend - rev:,.0f} 亿元**，未计调入资金及结转，不能等同法定赤字。"
            f"税收占收入 {100 * v['tax_revenue'] / rev:.1f}%，付息占收入 {100 * interest / rev:.1f}%。"
        )
    if has("exports", "imports"):
        yield (
            f"当月货物贸易差额为 **{v['exports'] - v['imports']:+,.0f} 亿元**。"
            "出口额变化同时包含价格、数量和汇率因素。"
        )
    if feed == "nbs_month":
        titles = {
            "investment": "固定资产投资",
            "property_investment": "房地产投资",
            "home_sales": "商品房销售额",
            "home_sales_area": "商品房销售面积",
        }
        divergences = []
        for k, title in titles.items():
            calc = change(rows, k, p)
            announced = v.get(k + "_yoy")
            if calc is not None and _number(announced) and abs(calc - announced) >= 0.5:
                divergences.append(
                    f"|{title}|{calc:+.2f}%|{announced:+.1f}%|{calc - announced:+.2f}|"
                )
        if divergences:
            yield (
                "**口径核查**　下列增速相差至少 0.5 个百分点，可能涉及基期修订或统计范围变化。"
                "趋势优先采用公报可比同比，差异本身不能证明造假。"
            )
            yield (
                "|指标|按原值重算|公报可比同比|差值（百分点）|\n|---|---:|---:|---:|\n"
                + "\n".join(divergences)
            )
    for total, a, b in (
        ("population", "population_16_59", "population_60_plus"),
        ("fiscal_revenue", "tax_revenue", "non_tax"),
        ("fiscal_revenue", "central_revenue", "local_revenue"),
        ("local_debt", "general_debt", "special_debt"),
        ("trade_total", "exports", "imports"),
    ):
        if not has(total, a, b):
            continue
        if total == "population":
            odd = v[a] + v[b] > v[total] + 1
        else:
            odd = abs(v[total] - v[a] - v[b]) > 1
        if odd:
            yield f"**需复核**　{total} 与 {a}、{b} 的分项关系异常，先检查单位与范围。"


# Each manufacturing division appears once. The other two sectors have published totals.
PROFIT_GROUP_VERSION = "nbs_profit_groups@2"
PROFIT_GROUPS = {
    "原材料制造（不含燃料加工）": ("20", "26", "29", "30", "31", "32"),
    "石油、煤炭及其他燃料加工业": ("25",),
    "电子": ("39",),
    "其余装备": ("33", "34", "35", "36", "37", "38", "40"),
    "消费品": (
        "13",
        "14",
        "15",
        "16",
        "17",
        "18",
        "19",
        "21",
        "22",
        "23",
        "24",
        "27",
        "28",
    ),
    "其他制造（含修理、废弃资源）": ("41", "42", "43"),
}


def _reading(v, key, unit="", *, signed=False):
    value = v.get(key)
    if not _number(value):
        return "—"
    return ("+" if signed and value > 0 else "") + fmt(value) + unit


def _profit_distribution(v):
    total = v.get("profit_ytd")
    if not _number(total) or total <= 0:
        return

    def base(key):
        amount, rate = v.get(key), v.get(key + "_yoy")
        if _number(amount) and _number(rate) and rate != -100:
            prior = amount / (1 + rate / 100)
            if prior > 0:
                return prior
        return None

    denominator = base("profit_ytd")
    groups = {
        "采矿业": ("mining",),
        "公用事业": ("utilities",),
        "制造业（小计）": ("manufacturing",),
        **{"　" + name: codes for name, codes in PROFIT_GROUPS.items()},
    }
    yield "\n|行业|累计利润（亿元）|占全部工业|公布同比|估算拉动（百分点）|"
    yield "|---|---:|---:|---:|---:|"
    amounts, contributions, blank = [], [], []
    for name, codes in groups.items():
        keys = [f"profit_{code}_ytd" for code in codes]
        if not all(_number(v.get(k)) for k in keys):
            yield f"|{name}|—|—|—|—|"
            continue
        amount = sum(v[k] for k in keys)
        prior = [base(k) for k in keys]
        growth = "—"
        if len(keys) == 1:
            # The table prints a note instead of a rate. Why is not stored, so it is not said.
            rated = _number(v.get(keys[0] + "_yoy"))
            growth = (
                _reading(v, keys[0] + "_yoy", "%", signed=True)
                if rated
                else "未列可比同比"
            )
        pull = "—"
        if codes != ("manufacturing",):
            amounts.append(amount)
        if denominator and None not in prior:
            contribution = 100 * (amount - sum(prior)) / denominator
            pull = f"{contribution:+.2f}"
            if codes != ("manufacturing",):
                contributions.append(contribution)
        elif denominator and codes != ("manufacturing",):
            blank.append(name.strip())
        share = f"{100 * amount / total:.1f}%"
        if codes == ("25",) and prior == [None]:
            share = "—"
        yield f"|{name}|{amount:,.1f}|{share}|{growth}|{pull}|"
    last = len(amounts) == len(groups) - 1
    if last:
        error = round(total - sum(amounts), 1)
        residual = (
            f"{v['profit_ytd_yoy'] - sum(contributions):+.2f}" if denominator else "—"
        )
        named = f"未列拉动的组（{'；'.join(blank)}）及" if blank else ""
        yield f"|{named}舍入差|{error:+.1f}|—|—|{residual}|"
    yield (
        f"\n分组 `{PROFIT_GROUP_VERSION}`。三大门类取原表，制造业下分六组，小计不重复相加。"
        "用本期利润和公布同比反推上年可比基数，以各组可比增量除以上年全部工业可比利润估算拉动。"
        "组内有行业反推不出基数时，该组拉动留空。"
        + (
            "末行的金额是尾差，拉动是全部工业减去已列各组的余数，包含未列拉动的各组全部行业和舍入差。"
            if last and denominator
            else ""
        )
    )
    # The mining divisions are left out: the published growth of the sector already has them.
    unrated = [
        nbs_industry.DIVISIONS[code]
        for codes in PROFIT_GROUPS.values()
        for code in codes
        if _number(v.get(f"profit_{code}_ytd"))
        and not _number(v.get(f"profit_{code}_ytd_yoy"))
    ]
    if unrated:
        yield (
            "\n制造业里原表未列可比同比的行业："
            + "；".join(unrated)
            + "。所在的组拉动留空，"
            + (
                "该组全部行业的增量都在末行。"
                if last and denominator
                else "本期不列拉动的余数，该组的增量没有单独列出。"
            )
        )


def _profit_readings(v):
    yield "|规上工业企业|本期|公布同比|"
    yield "|---|---:|---:|"
    for key, (name, unit) in nbs_industry.FINANCIALS.items():
        delta = {"%": "个百分点", "天": "天"}.get(unit)
        change = _reading(
            v, key + ("_yoy_change" if delta else "_yoy"), delta or "%", signed=True
        )
        yield f"|{name}|{_reading(v, key, unit)}|{change}|"
    if _number(v.get("profit_yoy")):
        yield f"|利润总额（当月）|—|{_reading(v, 'profit_yoy', '%', signed=True)}|"
    yield "\n平均回收期和周转天数只与上年同月比较，天数变化取公报可比口径。"
    yield from _profit_distribution(v)


def _output_readings(v, combined):
    if combined:
        yield "1—2 月合并发布，未列单月读数。\n"
    yield "|规上工业增加值|当月实际同比|累计实际同比|"
    yield "|---|---:|---:|"
    for key, name in nbs_industry.VALUE_ADDED.items():
        monthly = _reading(v, key + "_yoy", "%", signed=True)
        cumulative = _reading(v, key + "_ytd_yoy", "%", signed=True)
        yield f"|{name}|{monthly}|{cumulative}|"
    breadth = []
    for key, label in (("industries", "行业增加值"), ("products", "产品产量")):
        count, total = v.get(key + "_growing"), v.get(key + "_total")
        if _number(count) and _number(total):
            breadth.append(f"{label}同比增长 {count:g}/{total:g}")
    if breadth:
        yield (
            "\n" + ("1—2 月" if combined else "当月") + "，" + "，".join(breadth) + "。"
        )
    yield "\n|产品（单位）|当月产量|公布同比|累计产量|累计公布同比|"
    yield "|---|---:|---:|---:|---:|"
    for key, (name, unit) in nbs_industry.PRODUCTS.items():
        monthly = _reading(v, key + "_yoy", "%", signed=True)
        cumulative = _reading(v, key + "_ytd_yoy", "%", signed=True)
        yield f"|{name}（{unit}）|{_reading(v, key)}|{monthly}|{_reading(v, key + '_ytd')}|{cumulative}|"


def _industry_readings(feed, period, v):
    if feed == "nbs_profit":
        if period.endswith("-02"):
            yield "1—2 月合并发布，未列单月利润。\n"
        yield from _profit_readings(v)
    elif feed == "nbs_output":
        yield from _output_readings(v, period.endswith("-02"))
    elif feed == "nbs_capacity":
        yield "产能利用率未季调，只与上年同季比较。\n"
        yield "|行业|当季|比上年同季（百分点）|"
        yield "|---|---:|---:|"
        for key, name in nbs_industry.CAPACITY.items():
            change = _reading(v, key + "_yoy_change", signed=True)
            yield f"|{name}|{_reading(v, key, '%')}|{change}|"
    else:
        yield "指数已季调。购进价格、出厂价格和产成品库存均不参与合成制造业 PMI。\n"
        yield "|调查指标|本月（%）|"
        yield "|---|---:|"
        for key, name in nbs_industry.SURVEY.items():
            yield f"|{name}|{_reading(v, key)}|"


def section(feed: str, spec: dict, rows: dict, day: str) -> str:
    """一个公报组的章节正文（不含标题）。"""
    if not rows:
        return EMPTY_SECTION
    p = max(rows)
    row = rows[p]
    if feed in _INDUSTRY_TITLES:
        source = f"统计期 **{p}**　[国家统计局]({row['url']}) · {row['published']} 发布"
        body = "\n".join(_industry_readings(feed, p, row["values"]))
        if feed == "nbs_profit":
            missing = [
                period
                for period, item in sorted(rows.items())
                if not period.endswith("-02")
                and not _number(item["values"].get("profit_yoy"))
            ]
            if missing:
                body += (
                    "\n\n" + "、".join(missing) + " 未取得可确认的当月利润同比，留空。"
                )
        return source + "\n\n" + body
    lines = [f"观察期 **{p}**　[原始发布]({row['url']}) · {row['published']}"]
    if "version" in spec:
        lines[0] += f" · 口径 `{spec['version']}`"
    notes = list(insights(feed, rows))
    if feed in ("safe_fx", "nbs_property", "nbs_home_prices"):  # own tables
        return lines[0] + "\n\n" + "\n".join(notes)
    lines += notes
    if feed in ("pbc_household", "safe_gold"):
        lines.append(_balance_table(spec, rows, p))
        return "\n\n".join(lines)
    table = ["|指标|本期|上年同期|变动|", "|---|---:|---:|---:|"]
    prior = rows.get(forward(p, -1), {}).get("values", {})
    for key, (name, unit, _) in spec["fields"].items():
        v = row["values"].get(key)
        why = gap(row, key, DIFFERENCES.get(key, PUBLISHED.get(key)))
        if key in _CHANGE_ONLY or not (_number(v) or why):
            continue
        old = prior.get(key)
        if not _number(old):
            old = None
        delta = _change_cell(feed, key, unit, row, old) if _number(v) else why
        now, shown = (fmt(x) if _number(x) else "—" for x in (v, old))
        table.append(f"|{name}（{unit}）|{now}|{shown}|{delta}|")
    lines.append("\n".join(table))
    if feed == "nbs_year":
        lines.append(demography.analysis(rows, day))
    return "\n\n".join(lines)


def synthesis(data: dict):
    """跨公报观察，只比较两组都有的最近共同期。"""

    def comparable(left, right):
        return max(data.get(left, {}).keys() & data.get(right, {}).keys(), default=None)

    p = comparable("mof_fiscal", "nbs_month")
    if p:
        a = change(data["mof_fiscal"], "tax_revenue", p)
        b = data["nbs_month"][p]["values"].get("retail_ytd_yoy")
        if a is not None and _number(b):
            yield (
                f"{p} 累计税收按两期原值计算同比 {a:+.1f}%，同期社零名义同比 {b:+.1f}%。"
                "税率、退税、征管及消费结构均会影响两者的差距。"
            )
        land = change(data["mof_fiscal"], "land_revenue", p)
        sales = data["nbs_month"][p]["values"].get("home_sales_yoy")
        if land is not None and _number(sales):
            result = (
                "商品房销售额与土地出让收入同时下降"
                if max(land, sales) < 0
                else "两者传导还要看供地节奏与回款时滞"
            )
            yield f"{p} 商品房销售额累计同比 {sales:+.1f}%，土地出让收入累计同比 {land:+.1f}%。{result}。"
    p = comparable("nbs_month", "nbs_property")
    if p:
        v = data["nbs_month"][p]["values"] | data["nbs_property"][p]["values"]
        pairs = [
            f"{name} {v[key]:,.0f} 亿元，同比 {v[key + '_yoy']:+.1f}%"
            for key, name in (
                ("home_sales", "新建商品房销售额"),
                ("property_deposits", "房企到位的定金及预收款"),
                ("property_mortgages", "个人按揭贷款"),
            )
            if _number(v.get(key)) and _number(v.get(key + "_yoy"))
        ]
        if len(pairs) == 3:
            yield (
                f"{p} 年初累计，"
                + "；".join(pairs)
                + "。同比均为公布值。销售额是合同总价款，后两项是房企实际到位的资金。"
            )
    p = comparable("customs_trade", "safe_flows")
    if p:
        trade, flows = (
            data["customs_trade"][p]["values"],
            data["safe_flows"][p]["values"],
        )
        if _number(trade.get("trade_balance")) and all(
            _number(flows.get(k)) for k in ("settled", "sold")
        ):
            yield (
                f"{p} 货物贸易差额 {trade['trade_balance']:+,.0f} 亿元，"
                f"银行结售汇差额 {flows['settled'] - flows['sold']:+,.0f} 亿元。"
                "贸易与换汇的时间、主体和项目不同，不能据此直接估算资本外逃。"
            )
    quarters = data.get("nbs_quarter")
    if not quarters:
        return
    q = max(quarters)
    gdp = quarters[q]["values"].get("gdp")
    if not _number(gdp) or not gdp:
        return
    income = quarters[q]["values"].get("income_median_yoy")
    if not _number(income):
        income = change(quarters, "income_median", q)
    nominal = change(quarters, "gdp", q)
    if income is not None and nominal is not None:
        yield (
            f"{q} 累计名义 GDP 与人均收入中位数分别变化 {nominal:+.1f}%、{income:+.1f}%。"
            "GDP 按原发布数计算，中位数优先取公布的名义同比，未校正人口变化。"
        )
    if int(q[-1]) < 4:
        prev = quarters.get(forward(q, -1), {}).get("values", {}).get("gdp")
        annual = (
            quarters.get(forward(q, -1)[:4] + "-Q4", {}).get("values", {}).get("gdp")
        )
        gdp = (
            annual - prev + gdp
            if _number(annual) and _number(prev) and annual and prev
            else None
        )
    end = f"{q[:4]}-{3 * int(q[-1]):02}"
    money = data.get("pbc_money", {}).get(end, {}).get("values", {})
    debt = data.get("mof_debt", {}).get(end, {}).get("values", {})
    if gdp and gdp > 0 and _number(money.get("m2")) and _number(debt.get("local_debt")):
        yield (
            f"{end} 末 M2 为近四季名义 GDP 的 {10000 * money['m2'] / gdp:.2f} 倍，"
            f"地方政府显性债务相当于近四季 GDP 的 {100 * debt['local_debt'] / gdp:.1f}%。"
            "GDP 按累计金额拼接，债务仅含地方显性余额。"
        )


def release_keys(feeds: dict, data: dict) -> dict[str, int]:
    """每组可见的最大版本 id，供调用方判断增量与写 ``summary`` 基线。"""
    return {
        k: max((r["id"] for r in data.get(k, {}).values()), default=0) for k in feeds
    }


#: Groups with nothing but new periods are named up to this many.
NAMED = 3


def release_summary(
    data: dict,
    keys: dict,
    previous: dict | None,
    prior: dict,
    filled: dict[str, int | None] | None = None,
) -> str:
    """相对上份综合报告的变化文字。纯函数，存储查询由调用方完成。

    ``keys`` 为本次 :func:`release_keys`；``previous`` 为上份综合报告的 keys，首次为
    ``None``；``prior[feed]`` 为上份报告时该组已有的最大期间（没有则省略或 ``None``）；
    ``filled[feed]`` 为其中只补读了新字段、旧值未变的期数，单独列出，不算修订；历史版本
    读不出、分不清时为 ``None``，照写不分。
    只新增期次的组超过 :data:`NAMED` 个时只报组数，各组期次在自己的章节里。
    """
    if previous is None:
        return "初次建立本地观察基线。"
    fresh, revised, read, unknown = [], [], [], []
    for k, end in keys.items():
        old = previous.get(k, 0)
        if end <= old:
            continue
        periods = [p for p, row in data[k].items() if row["id"] > old]
        title, added = TITLES.get(k, k), (filled or {}).get(k, 0)
        if added is None:
            unknown.append(title)
            added = 0
        old_periods = sum(1 for p in periods if p <= (prior.get(k) or ""))
        if new := len(periods) - old_periods:
            fresh.append(f"{title}新增 {new} 期，最新到 {max(data[k])}")
        if old_periods > added:
            revised.append(f"{title} {old_periods - added} 期")
        if added:
            read.append(f"{title} {added} 期")
    if len(fresh) > NAMED:
        fresh = [f"{len(fresh)} 组公报有新一期，期次见各节"]
    news = ["；".join(fresh)] if fresh else []
    if revised:
        news.append("历史补录或修订：" + "，".join(revised))
    if read:
        news.append("旧期补读新字段，旧值未变：" + "，".join(read))
    if unknown:
        news.append("、".join(unknown) + "有历史版本读不出，这次分不清补录和修订，都计入上面的期数")
    return "。".join(news) + "。" if news else NO_NEWS


def section_version(feed: str, spec: dict, day: str) -> str:
    """章节缓存键中与代码、字段和报告日有关的部分。

    调用方需再拼上该组可见数据的版本（如 :func:`release_keys` 的值）。人口章节在
    分龄参数核对日前后输出不同，因此键里包含 ``day >= VINTAGE``。
    """
    parts = [VERSION, china_macro.VERSION, china_macro.FX_VERSION, repr(spec["fields"])]
    if "version" in spec:
        parts.append(spec["version"])
    if feed == "nbs_profit":
        parts.extend((PROFIT_GROUP_VERSION, repr(PROFIT_GROUPS)))
    if feed == "nbs_year":
        parts += [
            demography.VERSION,
            cohort_factors.VERSION,
            str(day >= cohort_factors.VINTAGE),
        ]
    digest = hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]
    return f"{VERSION}/{feed}/{digest}"


def _warnings(coverage: dict, fields: dict):
    for k, c in coverage.items():
        title = TITLES.get(k, k)
        if c.get("unquoted_weekdays") and c.get("latest"):
            yield (
                f"汇率区间内周一至周五共有 {c['unquoted_weekdays']} 天无报价，包含节假日。"
                "休市与漏报暂未逐日区分，不补零。"
            )
        if c.get("error"):
            yield f"{title}更新受阻，{c['error']}。有历史数据时沿用旧值。"
        elif not c.get("latest"):
            yield f"{title}尚无可用数据。"
        elif c.get("missing"):
            yield (
                f"{title}未取得 "
                + "、".join(c["missing"])
                + "，可能尚未发布或目录覆盖不全。"
            )
        if c.get("latest") and c.get("missing_fields"):
            names = (fields[f][0] if f in fields else f for f in c["missing_fields"])
            yield f"{title}最新一期未列出 " + "、".join(names) + "。"
        refused = [*c.get("unread", ()), *c.get("mismatch", ())]
        reasons: dict[str, list[str]] = {}
        for f in refused:
            if _LEVEL.get(f) not in refused:  # else named with its amount
                why = gap(c, f, DIFFERENCES.get(f, PUBLISHED.get(f)))
                reasons.setdefault(why, []).append(fields[f][0] if f in fields else f)
        for why, names in reasons.items():
            yield f"{title}最新一期{why}：" + "、".join(names) + "。留空，不用两期原值代替。"


def _baseline_block(data: dict, fields: dict, scores) -> list[str]:
    projections = [row for row in baselines(flatten(data)) if row[0] in fields]
    if not projections:
        return []
    table = "\n".join(
        f"|{fields[k][0]}|{p}|{t}|{fmt(round(v, 2))} {fields[k][1]}|{method}|"
        for k, p, t, v, method in projections
    )
    scored = [r for r in scores if r.get("metric") in fields and "actual" in r]
    review = "\n".join(
        f"- {r['target']} {fields[r['metric']][0]}，估计 {r['estimate']:.2f}，"
        f"首次取得值 {r['actual']:.2f}，误差 {r['error']:+.2f}。"
        for r in scored[:6]
    )
    lost = sorted({r["metric"] for r in scores if r.get("status") == "unreadable"} & set(fields))
    if lost:
        names = "、".join(fields[k][0] for k in lost)
        review = f"{review}\n\n{names}有历史版本读不出，这次没有复核。".strip()
    return [
        "## 下一年同期间的机械基线",
        "下表只延续历史变化，未估计政策冲击、统计偏差或概率。实绩按后续首次取得的公布值复核。",
        "|指标|基期|目标期|推算|假设|\n|---|---|---|---:|---|\n" + table,
        "### 历史预测复盘",
        review or "尚无预测目标期已发布的可比样本。",
    ]


def render(
    feeds: dict,
    data: dict,
    coverage: dict,
    day: str,
    *,
    summary: str | None = None,
    scores=(),
    cached: dict[str, str] | None = None,
    historical: bool = False,
) -> tuple[str, dict[str, str]]:
    """渲染完整报告，返回 ``(markdown, {feed: 章节正文})``。

    - ``day``：上海时区报告日 ``YYYY-MM-DD``，只用于标注与人口参数适用性判断。
    - ``summary``：非 ``None`` 时输出“相对上份综合报告”，空串按无增量处理；
      可用 :func:`release_summary` 生成。
    - ``scores``：已过滤到截止时点的原版 backtest 结果列表，只展示已有实绩的前 6 条。
    - ``cached``：调用方已验证版本的章节正文，按 feed 命中即原样复用，不重算。
    - ``historical``：as-of 历史报告，加注本地留存限制；此时不得传 ``summary``。

    只渲染 ``feeds`` 中且在 :data:`TITLES` 内的组，顺序同 :data:`TITLES`。
    """
    if not (isinstance(day, str) and _DAY.fullmatch(day)):
        raise ValueError(f"报告日须为 YYYY-MM-DD：{day!r}")
    date.fromisoformat(day)
    if historical and summary is not None:
        raise ValueError("历史报告不与上份综合报告比较")
    cached = cached or {}
    fields = {k: v for spec in feeds.values() for k, v in spec["fields"].items()}
    parts = [
        HEADER,
        (
            f"报告日期 {day}（北京时间）。各表使用各自最新统计期，跨表比较取最近共同期。"
            f"计算版本 `{VERSION}`。"
        ),
    ]
    if historical:
        parts.append(HISTORICAL_NOTE)
        if not any(data.values()):
            parts.append(
                "截至指定日期，所选公报均无可见的本地快照，不能用后来取得的数据补算。"
            )
    if summary is not None:
        parts += ["## 相对上份综合报告", summary or NO_NEWS]
    warnings = list(_warnings(coverage, fields))
    if warnings:
        parts += ["## 覆盖与缺口", "\n".join("- " + line for line in warnings)]
    combined = list(synthesis(data))
    sections: dict[str, str] = {}
    first_industry = next((k for k in _INDUSTRY_TITLES if k in feeds), None)
    for feed, title in TITLES.items():
        if feed not in feeds:
            continue
        if feed in cached:
            block = cached[feed]
        else:
            block = section(feed, feeds[feed], data.get(feed, {}), day)
        sections[feed] = block
        if feed in _INDUSTRY_TITLES:
            if feed == first_industry:
                parts.append("## 工业企业")
            parts += ["### " + title, block]
        else:
            parts += ["## " + title, block]
        if combined and (feed == "safe_fx" or "safe_fx" not in feeds):
            parts += ["## 同期交叉观察", "\n".join("- " + line for line in combined)]
            combined = []
    if combined:
        parts += ["## 同期交叉观察", "\n".join("- " + line for line in combined)]
    parts += _baseline_block(data, fields, scores)
    parts += ["## 口径与证据限制", LIMITS]
    return "\n\n".join(parts) + "\n", sections
