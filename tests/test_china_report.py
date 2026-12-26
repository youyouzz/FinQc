"""Pure rendering tests for the China macro report. No files, network or real data."""

from __future__ import annotations

import copy
from datetime import date, timedelta

import pytest

from finqc.ingest.china import FEEDS as REGISTRY
from finqc.ingest.china import customs, mof, nbs, pbc
from finqc.research import china_report as cr

FEEDS = {
    "safe_fx": {
        "fields": {
            "usd_cny": ("美元中间价", "元", "forex"),
            "hkd_cny": ("港元中间价", "元", "forex"),
        }
    },
    "safe_flows": {
        "fields": {
            "settled": ("结汇", "亿元", "forex"),
            "sold": ("售汇", "亿元", "forex"),
        }
    },
    "nbs_year": {
        "fields": {
            "births": ("出生人口", "万人", "population"),
            "deaths": ("死亡人口", "万人", "population"),
            "population": ("年末人口", "万人", "population"),
            "birth_rate": ("出生率", "‰", "population"),
        }
    },
    "nbs_quarter": {
        "fields": {
            "gdp": ("GDP 累计", "亿元", "economy"),
            "income_median": ("人均收入中位数", "元", "income"),
        }
    },
    "nbs_month": {
        "fields": {
            "cpi_yoy": ("CPI 同比", "%", "prices"),
            "ppi_yoy": ("PPI 同比", "%", "prices"),
            "investment": ("固定资产投资", "亿元", "economy"),
            "investment_yoy": ("固定资产投资同比", "%", "economy"),
            "home_sales_yoy": ("商品房销售额同比", "%", "property"),
            "retail_ytd_yoy": ("社零累计同比", "%", "economy"),
            "net_change": ("净变动", "亿元", "economy"),
        }
    },
    "pbc_money": {"fields": {"m2": ("M2", "万亿元", "money")}},
    "mof_debt": {"fields": {"local_debt": ("地方政府债务余额", "亿元", "debt")}},
    "mof_fiscal": {
        "fields": {
            "fiscal_revenue": ("一般公共预算收入", "亿元", "fiscal"),
            "tax_revenue": ("税收收入", "亿元", "tax"),
            "land_revenue": ("土地出让收入", "亿元", "fiscal"),
        }
    },
    "customs_trade": {"fields": {"trade_balance": ("贸易差额", "亿元", "trade")}},
}


def _row(rid, period, values):
    return {
        "id": rid,
        "url": f"https://www.stats.gov.cn/{period}",
        "published": f"{period[:4]}-12-31",
        "values": values,
    }


def _rows(series, start_id=1):
    return {
        p: _row(start_id + i, p, v) for i, (p, v) in enumerate(sorted(series.items()))
    }


def _fx(days=400, end=date(2026, 12, 23)):
    out = {}
    for i in range(days):
        d = end - timedelta(days=i)
        if d.weekday() < 5:
            out[d.isoformat()] = {
                "usd_cny": 7.0 + 0.001 * (i % 30),
                "hkd_cny": 0.9 + 0.0001 * (i % 30),
            }
    return _rows(out, 1000)


def _data():
    return {
        "safe_fx": _fx(),
        "safe_flows": _rows(
            {
                "2026-10": {"settled": 15000, "sold": 14000},
                "2026-11": {"settled": 16000, "sold": 15500},
            }
        ),
        "nbs_quarter": _rows(
            {
                "2025-Q3": {"gdp": 1000.0, "income_median": 100.0},
                "2025-Q4": {"gdp": 1400.0},
                "2026-Q3": {"gdp": 1050.0, "income_median": 104.0},
            },
            100,
        ),
        "nbs_month": _rows(
            {
                "2025-10": {"investment": 100.0},
                "2025-11": {"investment": 110.0},
                "2026-10": {"retail_ytd_yoy": 3.0, "home_sales_yoy": -5.0},
                "2026-11": {
                    "cpi_yoy": 0.5,
                    "ppi_yoy": -2.0,
                    "investment": 99.0,
                    "investment_yoy": -2.0,
                },
            },
            200,
        ),
        "pbc_money": _rows({"2026-09": {"m2": 330.0}}, 300),
        "mof_debt": _rows({"2026-09": {"local_debt": 500.0}}, 400),
        "mof_fiscal": _rows(
            {
                "2025-10": {"tax_revenue": 100.0, "land_revenue": 50.0},
                "2026-10": {"tax_revenue": 102.0, "land_revenue": 40.0},
            },
            500,
        ),
        "customs_trade": _rows({"2026-11": {"trade_balance": 7000}}, 600),
    }


def _coverage(data):
    return {
        k: {
            "latest": max(r) if r else None,
            "missing": [],
            "missing_fields": [],
            "error": None,
        }
        for k, r in data.items()
    }


def test_version_and_titles() -> None:
    assert cr.VERSION == "china_macro_report@3"
    assert next(iter(cr.TITLES)) == "safe_fx" and cr.TITLES["nbs_year"] == "人口"


def test_render_returns_markdown_and_sections_in_title_order() -> None:
    feeds = {k: v for k, v in FEEDS.items() if k != "nbs_year"}
    data = _data()
    md, sections = cr.render(feeds, data, _coverage(data), "2026-12-24")
    assert list(sections) == [k for k in cr.TITLES if k in feeds]
    assert md.startswith(cr.HEADER + "\n\n报告日期 2026-12-24（北京时间）")
    assert f"`{cr.VERSION}`" in md
    for feed, body in sections.items():
        assert f"## {cr.TITLES[feed]}\n\n{body}" in md
    # Cross-feed block follows the FX section; limits close the report.
    assert (
        md.index("## 美元与港元")
        < md.index("## 同期交叉观察")
        < md.index("## 银行结售汇")
    )
    assert md.rstrip().endswith(cr.LIMITS)
    assert "## 相对上份综合报告" not in md
    assert "首次采集前" not in md


def test_render_is_pure() -> None:
    data = _data()
    cov = _coverage(data)
    cached = {"pbc_money": "旧正文"}
    before = copy.deepcopy((FEEDS, data, cov, cached))
    first = cr.render(FEEDS | {}, data, cov, "2026-12-24", cached=cached)
    assert (FEEDS, data, cov, cached) == before
    assert cr.render(FEEDS | {}, data, cov, "2026-12-24", cached=cached) == first


def test_cached_sections_are_reused_without_recomputing(monkeypatch) -> None:
    data = _data()
    calls = []
    real = cr.section

    def spy(feed, spec, rows, day):
        calls.append(feed)
        return real(feed, spec, rows, day)

    monkeypatch.setattr(cr, "section", spy)
    monkeypatch.setattr(cr.demography, "analysis", lambda rows, day: "人口分析")
    md, sections = cr.render(
        FEEDS,
        data,
        _coverage(data),
        "2026-12-24",
        cached={"pbc_money": "缓存正文", "unknown": "x"},
    )
    assert "pbc_money" not in calls and "safe_fx" in calls
    assert sections["pbc_money"] == "缓存正文"
    assert "## 货币与信用\n\n缓存正文" in md
    assert "unknown" not in sections


def test_year_on_year_table_units_and_missing_values() -> None:
    rows = _rows(
        {
            "2025-11": {"cpi_yoy": 0.2, "investment": 100.0, "net_change": -3.0},
            "2026-11": {
                "cpi_yoy": 0.5,
                "investment": 99.0,
                "net_change": 2.0,
                "ppi_yoy": None,
            },
        }
    )
    body = cr.section("nbs_month", FEEDS["nbs_month"], rows, "2026-12-24")
    assert body.startswith(
        "观察期 **2026-11**　[原始发布](https://www.stats.gov.cn/2026-11) · 2026-12-31"
    )
    assert "|CPI 同比（%）|0.5|0.2|+0.30 个百分点|" in body
    assert "|固定资产投资（亿元）|99|100|-1.00%|" in body
    assert "|净变动（亿元）|2|-3|+5.00 亿元|" in body
    # None is a missing value: no row, no zero.
    assert "PPI" not in body and "CPI 同比 +0.5%，PPI" not in body


def test_published_growth_replaces_two_period_arithmetic() -> None:
    fields = nbs.FEEDS["nbs_month"]["fields"] | nbs.FEEDS["nbs_quarter"]["fields"]
    trade = customs.FEEDS["customs_trade"]["fields"]
    money = pbc.FEEDS["pbc_money"]["fields"]
    budget = mof.FEEDS["mof_fiscal"]["fields"]
    known = {k for spec in REGISTRY.values() for k in spec["fields"]}
    assert cr.PUBLISHED.keys() | set(cr.PUBLISHED.values()) <= known
    # A level whose own rate is stored beside it is never recomputed from two releases.
    for spec in (fields, trade, money, budget):
        assert {k for k in spec if k + "_yoy" in spec} <= cr.PUBLISHED.keys()
    # Every pair names a level and a rate, never two columns of the same kind.
    for level, rate in cr.PUBLISHED.items():
        spec = (fields | trade | money | budget)[rate]
        assert spec[1] == ("个百分点" if level.startswith("sales_rate") else "%")
    rows = _rows(
        {
            "2025-11": {"investment": 110.0, "sales_rate": 97.2, "income": 100.0},
            "2026-11": {
                "investment": 99.0,
                "investment_yoy": -2.0,
                "sales_rate": 96.4,
                "sales_rate_change": -0.6,
                "income": 105.0,
                "income_yoy": 4.4,
                "new_starts": 40.0,
                "new_starts_yoy": -24.8,
            },
        }
    )
    body = cr.section("nbs_month", {"fields": fields}, rows, "2026-12-24")
    assert "|固定资产投资（不含农户，累计）（亿元）|99|110|-2%（公布）|" in body
    assert "|工业产品销售率（当月）（%）|96.4|97.2|-0.6 个百分点（公布）|" in body
    assert "（累计）（元）|105|100|+4.4%（公布，实际）|" in body
    # The published rate needs no copy of last year's figure.
    assert "|房屋新开工面积（累计）（万平方米）|40|—|-24.8%（公布）|" in body


def test_spending_shows_the_rate_the_ministry_announced() -> None:
    rows = _rows(
        {
            "2025-11": {"fund_spending": 100.0, "fiscal_spending": 100.0},
            "2026-11": {
                "fund_spending": 90.0,
                "fund_spending_yoy": -8.5,
                "fiscal_spending": 103.0,
            },
        }
    )
    body = cr.section("mof_fiscal", REGISTRY["mof_fiscal"], rows, "2026-12-24")
    assert "|全国政府性基金预算支出（累计）（亿元）|90|100|-8.5%（公布）|" in body
    # A release read before the rate was collected still compares the two amounts.
    assert "|全国一般公共预算支出（累计）（亿元）|103|100|+3.00%（自算）|" in body


def test_core_cpi_has_a_section_of_its_own() -> None:
    core = {"core_cpi_mom": -0.1, "core_cpi_yoy": 0.8, "core_cpi_ytd_yoy": 1.0}
    rows = _rows({"2025-11": dict.fromkeys(core, 0.5), "2026-11": core})
    body = cr.section("nbs_cpi", REGISTRY["nbs_cpi"], rows, "2026-12-24")
    assert "核心 CPI 同比 +0.8%" in body and "观察期 **2026-11**" in body
    assert "|核心居民消费价格环比（%）|-0.1|0.5|-0.60 个百分点|" in body
    assert "|核心居民消费价格年初至当月平均同比（%）|1|0.5|+0.50 个百分点|" in body


def test_month_notes_state_price_stages_output_and_housing() -> None:
    values = {
        "cpi_yoy": 0.6,
        "ppi_yoy": 5.3,
        "ppi_mining_yoy": 22.8,
        "ppi_raw_yoy": 11.6,
        "ppi_processing_yoy": 3.0,
        "ppi_consumer_yoy": -0.4,
        "ppirm_yoy": 8.4,
        "services_ytd_yoy": 5.2,
        "export_delivery_ytd_yoy": 6.3,
        "sales_rate_ytd": 95.4,
        "sales_rate_ytd_change": -0.1,
    }
    for i, key in enumerate(
        ("new_starts", "construction_area", "completions", "unsold_area")
    ):
        values |= {key: 5000.0 + i, key + "_yoy": -10.0 - i}
    text = "\n".join(cr.insights("nbs_month", _rows({"2026-02": values})))
    assert "采掘 +22.8%，原材料 +11.6%，加工 +3%，生活资料 -0.4%" in text
    assert "购进价格同比 +8.4%，减出厂价格为 **+3.1 个百分点**" in text
    # February carries only the January-February total.
    assert "年初累计服务业生产指数同比 +5.2%" in text and "当月服务业" not in text
    assert "较上年同期 -0.1 个百分点" in text
    assert "房屋新开工 5,000 万平方米（公布同比 -10%）" in text
    assert "月末商品房待售 5,003 万平方米（公布同比 -13%）" in text
    values |= {
        "services_yoy": 4.3,
        "export_delivery_yoy": 18.6,
        "sales_rate": 96.4,
        "sales_rate_change": -0.6,
    }
    text = "\n".join(cr.insights("nbs_month", _rows({"2026-11": values})))
    assert "当月服务业生产指数同比 +4.3%" in text and "年初累计服务业" not in text
    del values["completions_yoy"]
    text = "\n".join(cr.insights("nbs_month", _rows({"2026-11": values})))
    assert "新开工" not in text  # one missing item: the table still lists the rest


def test_quarter_notes_separate_real_nominal_and_migrant_figures() -> None:
    values = {
        "gdp": 1050.0,
        "income": 1000.0,
        "income_yoy": 4.4,
        "income_median": 830.0,
        "income_median_yoy": 4.6,
        "consumption": 650.0,
        "consumption_yoy": 2.7,
        "wage_income": 570.0,
        "wage_income_yoy": 5.3,
        "business_income": 160.0,
        "business_income_yoy": 6.6,
        "property_income": 80.0,
        "property_income_yoy": 1.6,
        "transfer_income": 190.0,
        "transfer_income_yoy": 5.7,
        "migrant_workers": 19270.0,
        "migrant_workers_yoy": 0.4,
        "migrant_wage": 5155.0,
        "migrant_wage_yoy": 2.9,
    }
    rows = _rows(
        {"2025-Q3": {"gdp": 1000.0, "income_median": 700.0}, "2026-Q3": values}
    )
    text = "\n".join(cr.insights("nbs_quarter", rows))
    assert "收入累计实际同比 +4.4%" in text and "中位数名义同比 +4.6%" in text
    assert "工资性收入 +5.3%（占 57.0%）" in text and "财产净收入 +1.6%" in text
    assert "19,270 万人，同比 +0.4%，当季月均收入 5,155 元，同比 +2.9%" in text
    # The cross-check takes the published median growth, not 830 over 700.
    text = "\n".join(cr.synthesis({"nbs_quarter": rows}))
    assert "人均收入中位数分别变化 +5.0%、+4.6%" in text
    for key in ("migrant_workers", "migrant_wage"):
        del values[key]
    assert "外出务工" not in "\n".join(cr.insights("nbs_quarter", rows))


def test_permille_and_missing_prior() -> None:
    rows = _rows(
        {"2024": {"birth_rate": 6.4}, "2025": {"birth_rate": 6.0, "births": 900}}
    )
    spec = {
        "fields": {k: FEEDS["nbs_year"]["fields"][k] for k in ("births", "birth_rate")}
    }
    body = cr.section("nbs_month", spec, rows, "2026-12-24")
    assert "|出生率（‰）|6|6.4|-0.40 千分点|" in body
    assert "|出生人口（万人）|900|—|—|" in body


def test_empty_section_makes_no_inference() -> None:
    assert (
        cr.section("mof_debt", FEEDS["mof_debt"], {}, "2026-12-24") == cr.EMPTY_SECTION
    )


def test_change_handles_missing_and_non_positive_base() -> None:
    rows = _rows({"2025-11": {"a": 0, "b": 10}, "2026-11": {"a": 5, "b": 11, "c": 1}})
    assert cr.change(rows, "a", "2026-11") is None
    assert cr.change(rows, "b", "2026-11") == pytest.approx(10.0)
    assert cr.change(rows, "c", "2026-11") is None
    assert cr.change(rows, "b", "2027-11") is None


def test_flatten_drops_missing_values() -> None:
    data = {
        "x": _rows({"2026-01": {"a": 1, "b": None}}),
        "y": _rows({"2026-02": {"a": 2}}),
    }
    assert cr.flatten(data) == {"a": {"2026-01": 1, "2026-02": 2}}


def test_monthly_divergence_check_and_price_gap() -> None:
    rows = _data()["nbs_month"]
    notes = list(cr.insights("nbs_month", rows))
    text = "\n".join(notes)
    assert "CPI 同比 +0.5%，PPI 同比 -2%，相差 +2.5 个百分点" in text
    assert "方向不同" in text
    assert "**口径核查**" in text
    assert "|固定资产投资|-10.00%|-2.0%|-8.00|" in text


def test_consistency_warning() -> None:
    rows = _rows({"2026-11": {"trade_total": 100, "exports": 60, "imports": 30}})
    assert any("**需复核**" in n for n in cr.insights("customs_trade", rows))
    rows = _rows({"2026-11": {"trade_total": 90, "exports": 60, "imports": 30}})
    assert not any("需复核" in n for n in cr.insights("customs_trade", rows))


def test_births_scenarios_need_three_years() -> None:
    two = _rows(
        {
            "2024": {"births": 954},
            "2025": {"births": 900, "deaths": 1100, "population": 140000},
        }
    )
    text = "\n".join(cr.insights("nbs_year", two))
    assert "自然增减 **-200 万人**" in text and "连续三届" not in text
    three = _rows(
        {
            "2023": {"births": 902},
            "2024": {"births": 954},
            "2025": {"births": 900, "deaths": 1100, "population": 140000},
        }
    )
    text = "\n".join(cr.insights("nbs_year", three))
    assert "连续三届出生合计" in text and "+0% 时 -0.1%" in text


def test_population_section_delegates_to_demography(monkeypatch) -> None:
    seen = []
    monkeypatch.setattr(
        cr.demography, "analysis", lambda rows, day: seen.append((rows, day)) or "分龄"
    )
    rows = _rows({"2025": {"births": 900, "population": 140000}})
    body = cr.section("nbs_year", FEEDS["nbs_year"], rows, "2026-12-24")
    assert body.endswith("\n\n分龄") and seen == [(rows, "2026-12-24")]


def test_fx_section_rates() -> None:
    rows = _fx()
    body = cr.section("safe_fx", FEEDS["safe_fx"], rows, "2026-12-24")
    assert body.startswith("观察期 **2026-12-23**")
    assert "|美元|7|" in body and "|港元|0.9|" in body
    assert "**7.7778 港元/美元**" in body
    assert (
        "macro_watch" in body
    )  # the year's actual return is computed once, over there
    assert "|指标|本期|" not in body  # FX section has no generic table
    # Under three years of history: no percentile is shown.
    assert body.count("|—|—|—|") == 2


def test_cross_feed_uses_latest_common_period() -> None:
    lines = list(cr.synthesis(_data()))
    text = "\n".join(lines)
    # mof_fiscal latest 2026-10, nbs_month latest 2026-11 → compare 2026-10.
    assert "2026-10 累计税收按两期原值计算同比 +2.0%，同期社零名义同比 +3.0%" in text
    assert (
        "2026-10 商品房销售额累计同比 -5.0%，土地出让收入累计同比 -20.0%。商品房销售额与土地出让收入同时下降"
        in text
    )
    # customs 2026-11 & flows 2026-11.
    assert "2026-11 货物贸易差额 +7,000 亿元，银行结售汇差额 +500 亿元" in text
    # Rolling four-quarter GDP: 1400 - 1000 + 1050 = 1450.
    assert "2026-Q3 累计名义 GDP 与人均收入中位数分别变化 +5.0%、+4.0%" in text
    assert f"2026-09 末 M2 为近四季名义 GDP 的 {10000 * 330 / 1450:.2f} 倍" in text
    assert f"{100 * 500 / 1450:.1f}%" in text


def test_cross_feed_skips_without_common_period_or_values() -> None:
    data = _data()
    data["safe_flows"] = _rows({"2026-10": {"settled": 1, "sold": 2}})
    data["nbs_quarter"]["2025-Q4"]["values"] = {}
    text = "\n".join(cr.synthesis(data))
    assert "货物贸易差额" not in text
    assert "M2 为近四季" not in text
    assert list(cr.synthesis({})) == []


def test_summary_historical_and_bad_day() -> None:
    data = _data()
    cov = _coverage(data)
    md, _ = cr.render(FEEDS, data, cov, "2026-12-24", summary="货币与信用更新 1 期。")
    assert "## 相对上份综合报告\n\n货币与信用更新 1 期。" in md
    md, _ = cr.render(FEEDS, data, cov, "2026-12-24", summary="")
    assert f"## 相对上份综合报告\n\n{cr.NO_NEWS}" in md
    md, _ = cr.render(FEEDS, data, cov, "2026-06-30", historical=True)
    assert cr.HISTORICAL_NOTE in md and "相对上份综合报告" not in md
    with pytest.raises(ValueError):
        cr.render(FEEDS, data, cov, "2026-06-30", historical=True, summary="x")
    for bad in ("2026-6-30", "2026-02-30", "20261224"):
        with pytest.raises(ValueError):
            cr.render(FEEDS, data, cov, bad)


def test_coverage_warnings() -> None:
    data = _data()
    cov = _coverage(data)
    cov["safe_fx"]["unquoted_weekdays"] = 3
    cov["pbc_money"]["error"] = "HTTP 503"
    cov["mof_debt"] = {
        "latest": None,
        "missing": ["2026-10"],
        "missing_fields": [],
        "error": None,
    }
    cov["customs_trade"]["missing"] = ["2026-10"]
    cov["safe_flows"]["missing_fields"] = ["sold"]
    md, _ = cr.render(FEEDS, data, cov, "2026-12-24")
    block = md.split("## 覆盖与缺口\n\n")[1].split("\n\n")[0]
    assert "- 汇率区间内周一至周五共有 3 天无报价" in block
    assert "- 货币与信用更新受阻，HTTP 503。有历史数据时沿用旧值。" in block
    assert "- 地方政府债务尚无可用数据。" in block
    assert "- 货物贸易未取得 2026-10，可能尚未发布或目录覆盖不全。" in block
    assert "- 银行结售汇最新一期未列出 售汇。" in block
    md, _ = cr.render(FEEDS, data, _coverage(data), "2026-12-24")
    assert "## 覆盖与缺口" not in md


def test_baselines_and_scores() -> None:
    data = _data()
    data["mof_debt"] = _rows(
        {
            str(y) + "-09": {"local_debt": 100.0 * 1.1 ** (y - 2022)}
            for y in range(2022, 2027)
        },
        700,
    )
    scores = [
        {
            "metric": "local_debt",
            "target": "2026-09",
            "estimate": 150.0,
            "actual": 146.41,
            "error": 3.59,
        },
        {"metric": "local_debt", "target": "2027-09"},  # not yet released
        {
            "metric": "other",
            "target": "2026-09",
            "estimate": 1.0,
            "actual": 1.0,
            "error": 0.0,
        },
    ]
    md, _ = cr.render(FEEDS, data, _coverage(data), "2026-12-24", scores=scores)
    assert "## 下一年同期间的机械基线" in md
    assert "|地方政府债务余额|2026-09|2027-09|161.05 亿元|近3次同期间增幅中位数|" in md
    assert "|CPI 同比|2026-11|2027-11|0.5 %|同比增速不变|" in md
    review = md.split("### 历史预测复盘\n\n")[1]
    assert review.startswith(
        "- 2026-09 地方政府债务余额，估计 150.00，首次取得值 146.41，误差 +3.59。\n\n"
    )
    assert "other" not in review
    md, _ = cr.render(FEEDS, data, _coverage(data), "2026-12-24")
    assert "尚无预测目标期已发布的可比样本。" in md


def test_no_baselines_without_history() -> None:
    feeds = {"safe_flows": FEEDS["safe_flows"]}
    data = {"safe_flows": _data()["safe_flows"]}
    md, sections = cr.render(feeds, data, _coverage(data), "2026-12-24")
    assert "机械基线" not in md and "历史预测复盘" not in md
    assert list(sections) == ["safe_flows"]
    # Without the FX feed the cross-feed block follows the first section.
    assert "同期交叉观察" not in md


def test_release_summary() -> None:
    data = {"pbc_money": _rows({"2026-09": {"m2": 1}, "2026-10": {"m2": 2}}, 10)}
    keys = cr.release_keys({"pbc_money": {}, "mof_debt": {}}, data)
    assert keys == {"pbc_money": 11, "mof_debt": 0}
    assert cr.release_summary(data, keys, None, {}) == "初次建立本地观察基线。"
    assert cr.release_summary(data, keys, {"pbc_money": 11}, {}) == cr.NO_NEWS
    assert (
        cr.release_summary(data, keys, {"pbc_money": 9}, {"pbc_money": "2026-09"})
        == "货币与信用新增 1 期，最新到 2026-10。历史补录或修订：货币与信用 1 期。"
    )
    # A period that only gained fields is listed apart from restated ones.
    assert (
        cr.release_summary(
            data, keys, {"pbc_money": 9}, {"pbc_money": "2026-10"}, {"pbc_money": 1}
        )
        == "历史补录或修订：货币与信用 1 期。旧期补读新字段，旧值未变：货币与信用 1 期。"
    )


def test_release_summary_counts_many_groups_and_names_only_changed_ones() -> None:
    feeds = ("safe_fx", "pbc_money", "mof_debt", "mof_fiscal")
    data = {k: _rows({"2026-10": {"x": 1}, "2026-11": {"x": 2}}, 10) for k in feeds}
    keys = cr.release_keys({key: {} for key in feeds}, data)
    before = dict.fromkeys(feeds, 10)
    prior = dict.fromkeys(feeds, "2026-10")
    text = cr.release_summary(data, keys, before, prior)
    assert text == "4 组公报有新一期，期次见各节。"
    text = cr.release_summary(data, keys, before | {"mof_debt": 9}, prior)
    assert text == "4 组公报有新一期，期次见各节。历史补录或修订：地方政府债务 1 期。"
    # Some titles hold a "、" of their own.
    text = cr.release_summary(data, keys, before | {"mof_debt": 9, "mof_fiscal": 9}, prior)
    assert text.endswith("历史补录或修订：地方政府债务 1 期，财政与税收 1 期。")
    text = cr.release_summary(data, keys, before | {"mof_debt": 11}, prior)
    assert text.count("新增 1 期，最新到 2026-11") == 3


def test_section_version_tracks_population_vintage() -> None:
    spec = FEEDS["nbs_year"]
    vintage = cr.cohort_factors.VINTAGE
    before = cr.section_version("nbs_year", spec, "2026-01-01")
    after = cr.section_version("nbs_year", spec, vintage)
    assert before != after and after.startswith(f"{cr.VERSION}/nbs_year/")
    money = FEEDS["pbc_money"]
    assert cr.section_version("pbc_money", money, "2026-01-01") == cr.section_version(
        "pbc_money", money, vintage
    )
    changed = {"fields": {"m2": ("M2", "亿元", "money")}}
    assert cr.section_version("pbc_money", changed, vintage) != cr.section_version(
        "pbc_money", money, vintage
    )


@pytest.mark.parametrize(
    ("feed", "key", "delta"),
    [
        ("pbc_money", "m2_yoy", "+1.00 个百分点"),
        ("mof_fiscal", "tax_revenue", "+10.00%"),
        ("mof_debt", "local_debt", "+10.00%"),
        ("safe_flows", "settled", "+10.00%"),
    ],
)
def test_financial_sections_keep_annual_changes(feed, key, delta) -> None:
    from finqc.ingest.china import FEEDS as registered

    rows = _rows({"2025-11": {key: 10}, "2026-11": {key: 11}})
    text = cr.section(feed, registered[feed], rows, "2026-12-20")
    assert "|指标|本期|上年同期|变动|" in text
    assert f"|11|10|{delta}|" in text


def test_credit_share_requires_the_announced_signed_difference() -> None:
    from finqc.ingest.china import FEEDS as registered

    rows = _rows(
        {
            "2025-11": {
                "gov_bond_net_ytd": 6.7,
                "gov_bond_net_yoy_diff": 3000,
                "hh_deposits_ytd": 1.5,
            },
            "2026-11": {
                "gov_bond_net_ytd": 6,
                "tsf_flow_ytd": 15,
                "gov_bond_net_yoy_diff": -6930,
                "hh_deposits_ytd": 1,
                "corp_loans_ytd": 5,
            },
        }
    )
    text = cr.section("pbc_money", registered["pbc_money"], rows, "2026-12-20")
    assert "占 40.0%" in text and "同比 -6,930 亿元" in text
    assert (
        "企（事）业单位含机关团体" in text
        and "住户人民币存款累计增减（万亿元）|1|1.5|-0.50 万亿元（自算）|" in text
    )
    # The announced change stands beside its level, without a row of its own.
    assert "|6|6.7|-6,930 亿元（公布）|" in text
    assert "|-6,930|" not in text
    assert "-7,000" not in text
    del rows["2026-11"]["values"]["gov_bond_net_yoy_diff"]
    assert "占 40.0%" not in "\n".join(cr.insights("pbc_money", rows))


def test_credit_flows_never_pass_off_a_rounded_difference_as_announced() -> None:
    from finqc.ingest.china import FEEDS as registered

    def table(latest: dict, before: dict) -> str:
        rows = _rows({"2025-11": before, "2026-11": latest} if before else {"2026-11": latest})
        return cr.section("pbc_money", registered["pbc_money"], rows, "2026-12-20")

    # The PBC said 3.95 less, where the two printed totals differ by 3.94.
    level, before = {"real_rmb_loans_ytd": 10.99}, {"real_rmb_loans_ytd": 14.93}
    announced = level | {"real_rmb_loans_yoy_diff": -39500}
    row = "|对实体经济发放的人民币贷款累计增减（万亿元）|10.99|"
    assert row + "14.93|-3.95 万亿元（公布）|" in table(announced, before)
    assert row + "—|-3.95 万亿元（公布）|" in table(announced, {})
    assert row + "14.93|-3.94 万亿元（自算）|" in table(level, before)
    assert row + "—|—|" in table(level, {})
    # Below one trillion the totals are printed in whole 亿元.
    text = table({"bills_ytd": 0.1234}, {"bills_ytd": -0.05})
    assert "|0.1234|-0.05|+1,734 亿元（自算）|" in text
    assert "|3.07|2.24|+8,286 亿元（公布）|" in table(
        {"corp_bond_net_ytd": 3.07, "corp_bond_net_yoy_diff": 8286}, {"corp_bond_net_ytd": 2.24}
    )


def test_quarterly_income_parts_say_their_growth_is_nominal() -> None:
    from finqc.ingest.china import FEEDS as registered

    rows = _rows({"2026-Q3": {"income": 100, "income_yoy": 4.4, "wage_income": 60, "wage_income_yoy": 5.3}})
    text = cr.section("nbs_quarter", registered["nbs_quarter"], rows, "2026-12-20")
    assert "|100|—|+4.4%（公布，实际）|" in text and "|60|—|+5.3%（公布，名义）|" in text


def test_spending_by_function_shows_the_announced_growth_once() -> None:
    from finqc.ingest.china import FEEDS as registered

    values = {"education": 38430, "education_yoy": 1.5, "fiscal_revenue": 1}
    text = cr.section("mof_fiscal", registered["mof_fiscal"], _rows({"2026-11": values}), "2026-12-26")
    assert "|教育支出（累计）（亿元）|38,430|—|+1.5%（公布）|" in text
    assert "教育支出累计同比" not in text


def test_monthly_balance_tables_compare_exact_previous_month_across_years() -> None:
    from finqc.ingest.china import FEEDS as registered

    rows = _rows(
        {
            "2025-12": {"gold_ounces": 100, "gold_usd": 190.5},
            "2026-01": {"gold_ounces": 105, "gold_usd": 181},
        }
    )
    text = cr.section("safe_gold", registered["safe_gold"], rows, "2026-02-10")
    assert "国家外汇管理局《官方储备资产》" in text
    assert "|105|100|+5.00|" in text and "|181|190.5|-9.50|" in text
    rows = _rows(
        {
            "2025-01": {"hh_ml_consumer": 75},
            "2025-11": {"hh_ml_consumer": 50},
            "2026-01": {"hh_ml_consumer": 90},
        }
    )
    text = cr.section("pbc_household", registered["pbc_household"], rows, "2026-02-10")
    assert "住房贷款以外" in text and "|较上月增减|上年同期|" in text
    assert "|90|—|—|75|" in text


def test_client_flows_and_bank_conversions_stay_separate() -> None:
    rows = _rows(
        {"2026-10": {"settled": 30, "sold": 20, "receipts": 40, "payments": 60}}
    )
    text = "\n".join(cr.insights("safe_flows", rows))
    assert "银行结售汇差额 **+10 亿元**" in text
    assert "银行代客涉外收付款差额 **-20 亿元**" in text
    assert "兑换时点" in text and "收付时点" in text and "未结汇" not in text


def test_budget_differences_check_both_bases_and_do_not_average_rates() -> None:
    rows = _rows(
        {
            "2025-09": {"fiscal_spending": 100, "fund_spending": 100},
            "2025-10": {"fiscal_spending": 200, "fund_spending": 150},
            "2025-11": {"fiscal_spending": 300, "fund_spending": 250},
            "2026-09": {
                "fiscal_spending": 100,
                "fiscal_spending_yoy": 0,
                "fund_spending": 100,
                "fund_spending_yoy": 0,
            },
            "2026-10": {
                "fiscal_spending": 220,
                "fiscal_spending_yoy": 10,
                "fund_spending": 180,
                "fund_spending_yoy": 20,
            },
            "2026-11": {
                "fiscal_spending": 330,
                "fiscal_spending_yoy": 10,
                "fund_spending": 255,
                "fund_spending_yoy": 2,
            },
        }
    )
    text = "\n".join(cr.insights("mof_fiscal", rows))
    assert "|2026-10|120（+20.0%）|80（+60.0%）|—|" in text
    assert "|2026-11|110（+10.0%）|75（-25.0%）|—|" in text
    assert "|2026-10 至 11 月合计|230（+15.0%）|155（+3.3%）|—|" in text
    rows["2026-10"]["values"]["fund_spending_yoy"] = 19.8
    del rows["2026-09"]["values"]["fiscal_spending_yoy"]
    text = "\n".join(cr.insights("mof_fiscal", rows))
    assert "|2026-11|110（+10.0%）|75（—）|" in text
    assert "|2026-10 至 11 月合计|230（—）|155（+3.3%）|" in text
    del rows["2026-10"]
    assert "|2026-11|—|—|—|" in "\n".join(cr.insights("mof_fiscal", rows))


def test_budget_does_not_invent_january_or_february_spending() -> None:
    rows = _rows(
        {
            "2025-02": {"fiscal_spending": 100, "fund_spending": 100},
            "2026-02": {
                "fiscal_spending": 105,
                "fund_spending": 90,
                "fiscal_spending_yoy": 4.7,
                "fund_spending_yoy": -10,
            },
        }
    )
    text = "\n".join(cr.insights("mof_fiscal", rows))
    assert "|2026-01 至 02 月合计|105（+4.7%）|90（-10.0%）|" in text
    assert "|2026-01|" not in text and "|2026-02|" not in text
    rows.update(_rows({"2026-03": {"fiscal_spending": 110, "fund_spending": 100}}))
    text = "\n".join(cr.insights("mof_fiscal", rows))
    assert "|2026-03|5（—）|10（—）|" in text and "|2026-02" not in text


def test_local_issuance_uses_the_months_own_rate_and_amount() -> None:
    rows = _rows(
        {
            "2026-08": {
                "issue_rate": 2.3,
                "stock_rate": 3.1,
                "local_refinancing": 30,
                "local_issuance": 120,
            }
        }
    )
    text = "\n".join(cr.insights("mof_debt", rows))
    assert "再融资债券 30 亿元，占 25.0%" in text
    assert "当月平均发行利率 2.30%，月末存量平均利率 3.10%" in text
