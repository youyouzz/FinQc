"""Synthetic NBS releases only. Exercise the public fetch interface without network access.

Migrated from PersonalAgent `tests/test_macro_nbs.py`.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from urllib.error import HTTPError

import pytest

from finqc.features import pit
from finqc.ingest.china import FEEDS, nbs, nbs_property, storage, web
from finqc.ingest.china.comparison import gap
from finqc.ingest.china.storage import missing_fields
from finqc.research import china_macro


@pytest.fixture(autouse=True)
def pauses(monkeypatch) -> list[float]:
    """A run of its own: no earlier refusal by the site, and no real waiting."""
    waits: list[float] = []
    monkeypatch.setattr(nbs_property, "_refused", [])
    monkeypatch.setattr(nbs_property.time, "sleep", waits.append)
    return waits


def release(when: date, rows: list[list[str]], body: str = "") -> dict[str, str]:
    stamp = when.strftime("%Y%m%d")
    last = when.replace(day=1) - timedelta(days=1)
    link = f"{stamp[:6]}/t{stamp}_123.html"
    item = f'<li><a href="./{link}">国民经济运行</a><span>{when}</span></li>'
    header = [
        ["指标", f"{last.month}月", f"1—{last.month}月"],
        ["绝对量", "同比增长（%）"] * 2,
    ]
    table = "".join(
        "<tr>" + "".join(f"<td><span>{c}</span></td>" for c in row) + "</tr>"
        for row in header + rows
    )
    page = (
        f'<title>{last.year}年经济运行</title><meta name="PubDate" '
        f'content="{when:%Y/%m/%d} 10:00"><div class="txt-content"><p>{body}</p>'
        f"<p>附表 {last.year}年1—{last.month}月份主要指标数据</p><table>{table}</table></div>"
    )
    return {nbs.URL: item, nbs.URL + link: page}


def fetch(
    feed: str, pages: dict[str, str], start: date, end: date | None = None
) -> list:
    return list(nbs.fetch("nbs_" + feed, start, end or start, pages.__getitem__))


def test_new_year_release_and_cumulative_quarter() -> None:
    body = (
        "年末全国人口（说明）130000万人，出生人口900万人，人口出生率为6.92‰；"
        "死亡人口1040万人，人口死亡率为8.00‰；人口自然增长率为-1.08‰。"
        "16—59岁人口81000万人，60岁及以上人口32000万人，其中65岁及以上人口22000万人。"
        "城镇人口占全国人口的比重（城镇化率）为65.0%。"
    )
    rows = [
        ["一、国内生产总值（亿元）", "150（四季度）", "3.2", "540", "4.1"],
        ["十四、居民收入和支出（元/人）", "", "", "", ""],
        ["全国居民人均可支配收入", "…", "…", "50000", "3.7"],
        ["城镇居民", "…", "…", "60000", "3.3"],
        ["工资性收入", "…", "…", "28000", "4.1"],
        ["经营净收入", "…", "…", "9000", "5.0"],
        ["财产净收入", "…", "…", "4000", "-0.2"],
        ["转移净收入", "…", "…", "9000", "4.4"],
        ["全国居民人均可支配收入中位数", "…", "…", "42000", "4.5"],
        ["全国居民人均消费支出", "…", "…", "30000", "2.0"],
        ["城镇居民", "…", "…", "40000", "1.5"],
        ["农民工月均收入水平（元/人）", "…", "…", "5100", "2.1"],
    ]
    pages = release(date(2026, 1, 17), rows, body)
    last = date(2025, 12, 31)
    (annual,) = fetch("year", pages, last)
    assert (annual["period"], annual["published"]) == ("2025", "2026-01-17")
    assert annual["values"]["natural_growth"] == -1.08
    assert annual["values"]["population_65_plus"] == 22000
    assert annual["values"].keys() == nbs.FEEDS["nbs_year"]["fields"].keys()
    (quarter,) = fetch("quarter", pages, last)
    assert quarter["period"] == "2025-Q4"
    assert quarter["values"] == {
        "gdp": 540,
        "gdp_yoy": 4.1,
        "income": 50000,
        "income_yoy": 3.7,
        "income_median": 42000,
        "income_median_yoy": 4.5,
        "consumption": 30000,
        "consumption_yoy": 2.0,
        "wage_income": 28000,
        "wage_income_yoy": 4.1,
        "business_income": 9000,
        "business_income_yoy": 5.0,
        "property_income": 4000,
        "property_income_yoy": -0.2,
        "transfer_income": 9000,
        "transfer_income_yoy": 4.4,
    }
    spec = nbs.FEEDS["nbs_quarter"]
    # The full-year table has annual migrant figures only, which are another definition.
    assert not missing_fields(spec, "2025-Q4", quarter["values"])
    rows.pop(1)
    rows.pop()
    for row in rows[1:]:
        row[0] += "（元）"
    rows += [
        ["外出务工农村劳动力（万人，二季度末）", "…", "…", "19000", "0.6"],
        ["外出务工农村劳动力月均收入（元/人，二季度）", "…", "…", "5000", "2.8"],
    ]
    half = release(date(2026, 7, 16), rows)
    values = fetch("quarter", half, date(2026, 6, 30))[0]["values"]
    assert values == quarter["values"] | {
        "migrant_workers": 19000,
        "migrant_workers_yoy": 0.6,
        "migrant_wage": 5000,
        "migrant_wage_yoy": 2.8,
    }
    assert values.keys() == spec["fields"].keys()
    assert fetch("quarter", half, date(2026, 7, 1), date(2026, 9, 17)) == []


def month_rows() -> list[list[str]]:
    return [
        ["一、规模以上工业增加值", "…", "3.0", "…", "4.1"],
        ["产品销售率（%）", "96.0", "-0.4(百分点)", "95.5", "0.2（百分点）"],
        ["出口交货值（亿元）", "1300", "-2.5", "3600", "1.5"],
        ["二、服务业生产指数", "…", "4.4", "…", "4.8"],
        ["全国城镇调查失业率（%）", "5.0", "-0.1（百分点）", "5.2", "…"],
        ["社会消费品零售总额（亿元）", "4000", "3.6", "8100", "4.7"],
        ["固定资产投资（不含农户）（亿元）", "…", "…", "9999", "-0.5"],
        ["房地产开发投资（亿元）", "…", "…", "1500", "-3.0"],
        ["房屋施工面积（万平方米）", "…", "…", "60000", "-9.0"],
        ["房屋新开工面积（万平方米）", "…", "…", "1300", "-20.5"],
        ["房屋竣工面积（万平方米）", "…", "…", "1200", "-15.0"],
        ["新建商品房销售面积（万平方米）", "…", "…", "700", "-5.1"],
        ["新建商品房销售额（亿元）", "…", "…", "720", "-4.9"],
        ["商品房待售面积（万平方米）", "…", "…", "7800", "0.6"],
        ["八、居民消费价格", "…", "0.0", "…", "0.9"],
        ["衣着", "…", "1.6", "…", "1.4"],
        ["九、工业生产者出厂价格", "…", "-1.1", "…", "-1.9"],
        ["生产资料", "…", "-1.0", "…", "-1.8"],
        ["采掘", "…", "-6.0", "…", "-7.0"],
        ["原材料", "…", "2.1", "…", "1.0"],
        ["加工", "…", "0.4", "…", "0.1"],
        ["生活资料", "…", "-1.3", "…", "-1.5"],
        ["衣着", "…", "-0.7", "…", "-0.5"],
        ["十、工业生产者购进价格", "…", "-0.9", "…", "-1.2"],
    ]


CORE = "扣除食品和能源价格后的核心CPI同比"


def test_separate_month_and_ytd_columns() -> None:
    rows = month_rows()
    body = f"3月份，全国居民消费价格（CPI）同比持平。分类别看，衣着价格上涨1.6%。3月份{CORE}上涨0.7%。"
    pages = release(date(2026, 4, 15), rows, body)
    (month,) = fetch("month", pages, date(2026, 3, 31))
    values = month["values"]
    assert values.keys() == nbs.FEEDS["nbs_month"]["fields"].keys()
    assert (values["ppi_mining_yoy"], values["ppi_consumer_yoy"]) == (-6, -1.3)
    assert (values["ppirm_yoy"], values["core_cpi_yoy"]) == (-0.9, 0.7)
    assert (values["sales_rate"], values["sales_rate_change"]) == (96, -0.4)
    assert (values["sales_rate_ytd"], values["sales_rate_ytd_change"]) == (95.5, 0.2)
    assert (values["export_delivery_yoy"], values["export_delivery_ytd_yoy"]) == (
        -2.5,
        1.5,
    )
    assert (values["services_yoy"], values["services_ytd_yoy"]) == (4.4, 4.8)
    assert (values["new_starts"], values["new_starts_yoy"]) == (1300, -20.5)
    assert (values["unsold_area"], values["unsold_area_yoy"]) == (7800, 0.6)
    assert (values["retail_yoy"], values["retail_ytd_yoy"]) == (3.6, 4.7)
    assert (values["ppi_yoy"], values["cpi_yoy"], values["unemployment"]) == (
        -1.1,
        0,
        5,
    )
    for row in rows[:4] + rows[5:6]:
        row[1] = row[2] = "…"
    body = f"1—2月份，全国居民消费价格（CPI）同比上涨0.8%，其中2月份上涨1.3%。{CORE}上涨1.1%。"
    feb = release(date(2026, 3, 15), rows, body)
    (month,) = fetch("month", feb, date(2026, 2, 28))
    values = month["values"]
    assert month["period"] == "2026-02"
    assert values["industrial_ytd_yoy"] == 4.1 and values["services_ytd_yoy"] == 4.8
    assert values["ppi_raw_yoy"] == 2.1  # prices do have a February figure
    spec = nbs.FEEDS["nbs_month"]
    assert set(spec["optional"]["02"]) == spec["fields"].keys() - values.keys()
    assert not missing_fields(spec, "2026-02", values)


def test_row_names_stay_whole_and_repeats_need_their_section() -> None:
    rows = [
        ["一、规模以上工业增加值", "…", "5.0", "…", "5.1"],
        ["计算机、通信和其他电子设备制造业", "…", "9.0", "…", "9.5"],
        ["通信和其他电子设备制造业", "…", "1.0", "…", "1.5"],
        ["分经济类型", "", "", "", ""],
        ["八、居民消费价格", "…", "0.6", "…", "0.9"],
        ["衣着", "…", "1.1", "…", "1.4"],
        ["九、工业生产者出厂价格", "…", "5.3", "…", "2.9"],
        ["衣着", "…", "-1.3", "…", "-1.1"],
        ["十四、居民收入和支出（元/人）", "", "", "", ""],
        ["城镇居民", "…", "…", "42000", "4.5"],
        ["城镇居民", "…", "…", "26000", "3.9"],
    ]
    pages = release(date(2026, 12, 15), rows)
    page = next(p for url, p in pages.items() if url != nbs.URL)
    data = nbs.table_rows(page, date(2026, 11, 30))
    assert data["计算机、通信和其他电子设备制造业"][1] == "9.0"
    assert data["通信和其他电子设备制造业"][1] == "1.0"
    assert data["规模以上工业增加值/计算机、通信和其他电子设备制造业"][1] == "9.0"
    assert data["居民消费价格/衣着"][1] == "1.1"
    assert data["工业生产者出厂价格/衣着"][1] == "-1.3"
    # A name that could mean two rows answers for neither. The repeat by itself stops nothing.
    assert data["衣着"] == data["居民收入和支出（元/人）/城镇居民"] == []


@pytest.mark.parametrize("name", ["房屋新开工面积（万平方米）", "采掘", "居民消费价格"])
def test_repeated_row_that_is_read_stops_the_release(name: str) -> None:
    rows = month_rows()
    at = next(i for i, r in enumerate(rows) if r[0].split("、")[-1] == name)
    rows.insert(at + 1, [name, "…", "9.9", "12345", "9.9"])
    with pytest.raises(ValueError, match=name):
        fetch("month", release(date(2026, 12, 15), rows), date(2026, 11, 30))


@pytest.mark.parametrize(
    ("workers", "wage"),
    [
        ("二季度末", "二季度"),
        ("前三季度末", "前三季度"),
        ("全年", "全年"),
        ("三季度", "三季度末"),
    ],
)
def test_migrant_rows_must_name_the_quarter_of_the_release(
    workers: str, wage: str
) -> None:
    def quarter(workers: str, wage: str) -> dict[str, float]:
        rows = [
            ["一、国内生产总值（亿元）", "…", "…", "540", "4.1"],
            ["十四、居民收入和支出（元/人）", "", "", "", ""],
            ["全国居民人均可支配收入", "…", "…", "50000", "3.7"],
            ["全国居民人均可支配收入中位数", "…", "…", "42000", "4.5"],
            ["全国居民人均消费支出", "…", "…", "30000", "2.0"],
            [f"外出务工农村劳动力（万人，{workers}）", "…", "…", "19270", "0.4"],
            [
                f"外出务工农村劳动力月均收入（元/人，{wage}）",
                "…",
                "…",
                "5155",
                "2.9",
            ],
        ]
        pages = release(date(2026, 10, 20), rows)
        return fetch("quarter", pages, date(2026, 9, 30))[0]["values"]

    migrant = {
        "migrant_workers": 19270,
        "migrant_workers_yoy": 0.4,
        "migrant_wage": 5155,
        "migrant_wage_yoy": 2.9,
    }
    right, wrong = quarter("三季度末", "三季度"), quarter(workers, wage)
    # Another span is another figure: the rest of the release stands and the gap is listed.
    assert right == wrong | migrant and not wrong.keys() & migrant.keys()
    spec = nbs.FEEDS["nbs_quarter"]
    assert migrant.keys() <= set(missing_fields(spec, "2026-Q3", wrong))


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        # The sentence with the figure names the month itself.
        (f"11月份{CORE}下降0.2%。", -0.2),
        (f"11月份，{CORE}持平。", 0),
        # Wording of 2025-09 and 2026-09: the cumulative rate first, then the month.
        (
            (
                "<p>前三季度，全国居民消费价格（CPI）同比上涨0.9%。</p>"
                "<p>11月份，全国居民消费价格同比上涨0.9%，环比上涨0.2%。"
                f"前三季度，{CORE}上涨1.1%，涨幅比上年同期扩大0.5个百分点。"
                "其中，11月份核心CPI同比上涨1.0%，比上月扩大0.1个百分点。</p>"
            ),
            1,
        ),
        # Wording of 2024-11, 2025-10 and 2026-11. The month stands at the head of the paragraph
        # only, and is not carried over.
        (
            (
                "11月份，全国居民消费价格（CPI）同比上涨0.2%，上月为下降0.3%；环比下降0.6%。"
                f"分类别看，衣着价格上涨1.1%。{CORE}上涨0.3%，涨幅比上月扩大0.1个百分点。"
                "1—11月份，全国居民消费价格同比上涨0.3%。"
            ),
            None,
        ),
        (f"11月份，全国居民消费价格同比上涨0.6%。{CORE}下降0.2%。", None),
        # Whatever span comes in between, in whatever words.
        *(
            (f"11月份，全国居民消费价格同比上涨0.9%。{span}，{CORE}上涨1.1%。", None)
            for span in ("前三季度", "前11个月", "前十一个月", "前三季", "上月", "全年", "今年以来")
        ),
        *(
            (f"11月份，{CORE[:-4]}比年初回落。{span}，{CORE}上涨1.1%。其中，11月份同比上涨1.0%。", None)
            for span in ("前三季度", "前十一个月", "上月")
        ),
        (f"11月份，全国居民消费价格同比上涨0.9%，前十一个月{CORE}上涨1.1%。", None),
        (f"11月份，全国居民消费价格同比上涨0.9%，{CORE}上涨0.8%。", None),
        # Cumulative only.
        (
            (
                "11月份，全国城镇调查失业率为5.1%。全年居民消费价格（CPI）与上年持平。"
                "扣除食品和能源价格后的核心CPI上涨0.7%。11月份，居民消费价格同比上涨0.8%。"
            ),
            None,
        ),
        (f"1—11月份，全国居民消费价格同比上涨0.9%。{CORE}上涨0.8%。", None),
        (f"1–11月份{CORE}上涨0.6%。", None),
        # Month-on-month, with and without saying so in the same clause.
        ("从环比看，11月份核心CPI上涨0.2%。", None),
        ("11月份核心CPI环比上涨0.2%。", None),
        ("11月份核心CPI上涨0.2%。", None),
        # Another year.
        ("上年11月份核心CPI同比上涨0.6%。", None),
        ("2025年11月份核心CPI同比上涨0.6%。", None),
        (f"上年前三季度{CORE}上涨0.5%。其中，11月份核心CPI同比上涨0.6%。", None),
        (f"上年前三季度{CORE}上涨0.5%。<br>其中，11月份核心CPI同比上涨0.6%。", None),
        # Not one plain figure of its own.
        ("11月份核心CPI同比上涨1.0%左右。", None),
        ("11月份核心CPI同比上涨1.0%和0.9%。", None),
        ("11月份服务价格和核心CPI同比上涨1.0%。", None),
        # Two different answers are no answer.
        ("11月份核心CPI同比上涨1.0%。11月份核心CPI同比上涨0.9%。", None),
    ],
)
def test_core_cpi_is_the_month_alone(body: str, expected: float | None) -> None:
    pages = release(date(2026, 12, 15), month_rows(), body)
    (month,) = fetch("month", pages, date(2026, 11, 30))
    assert month["values"].get("core_cpi_yoy") == expected
    # A figure is printed, so a gap has its reason.
    assert month.get("unread") == (["core_cpi_yoy"] if expected is None else None)
    if expected is None:
        assert "写明本期月份" in gap(month, "core_cpi_yoy")


def test_a_core_cpi_without_a_figure_is_not_an_unread_one() -> None:
    pages = release(date(2026, 12, 15), month_rows(), "核心CPI温和回升。")
    (month,) = fetch("month", pages, date(2026, 11, 30))
    assert "core_cpi_yoy" not in month["values"] and "unread" not in month


def test_a_core_cpi_left_out_is_no_reason_to_ask_again_every_week() -> None:
    spec, now = nbs.FEEDS["nbs_month"], datetime(2026, 12, 26)
    known = {
        p: {"values": dict.fromkeys(spec["fields"], 1)} for p, _ in storage.periods(spec, now)
    }
    checks = {
        p: {"checked": (now - timedelta(days=8)).isoformat(), "found": True} for p in known
    }
    del known["2026-11"]["values"]["core_cpi_yoy"]
    known["2026-11"]["unread"] = ["core_cpi_yoy"]
    assert not storage.due_ranges(checks, spec, known, now)
    del known["2026-11"]["values"]["services_yoy"]
    assert [list(g) for g in storage.due_ranges(checks, spec, known, now)] == [["2026-11"]]


def test_dropped_row_is_a_gap_but_an_unreadable_one_stops_the_release() -> None:
    rows = [r for r in month_rows() if not r[0].startswith("房屋新开工")]
    (month,) = fetch("month", release(date(2026, 12, 15), rows), date(2026, 11, 30))
    assert missing_fields(nbs.FEEDS["nbs_month"], "2026-11", month["values"]) == [
        "core_cpi_yoy",
        "new_starts",
        "new_starts_yoy",
    ]
    rows[1][2] = "-0.4"  # no longer stated in percentage points
    with pytest.raises(ValueError, match="产品销售率"):
        fetch("month", release(date(2026, 12, 15), rows), date(2026, 11, 30))


def test_pagination_skips_census_and_navigation() -> None:
    pages = release(date(2025, 12, 15), [])
    pages[nbs.URL] += (
        '<li><a href="./202412/t20241226_1.html">全国经济普查</a>2024-12-26</li>'
        '<li><a href="https://example.org">经济事务部</a></li>'
    )
    pages[nbs.URL + "index_1.html"] = release(date(2025, 1, 17), [])[nbs.URL]
    assert fetch("month", pages, date(2025, 1, 31)) == []


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ("2026/01/16", "2026/01/15", "没有要取的"),
        ("2025年", "2024年", "年份"),
        ("同比增长", "环比增长", "列顺序"),
        ("亿元", "万元", "国内生产总值"),
    ],
)
def test_invalid_page_date_headers_and_units_raise(
    before: str, after: str, message: str
) -> None:
    pages = release(date(2026, 1, 16), [["国内生产总值（亿元）", "…", "…", "50", "1"]])
    bad = {k: v.replace(before, after) for k, v in pages.items()}
    with pytest.raises(ValueError, match=message):
        fetch("quarter", bad, date(2025, 12, 31))


@pytest.mark.parametrize("answer", [403, "<p>请证明您不是机器人</p>"])
def test_a_refused_release_keeps_the_ones_before_and_ends_the_run(
    answer, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(nbs, "_values", lambda *args: {"cpi_yoy": 1.0})
    pages = release(date(2026, 12, 15), [], "同比上涨1.0%。")
    older = release(date(2026, 11, 16), [], "同比上涨1.0%。")
    pages[nbs.URL] += older.pop(nbs.URL)
    refused, asked = next(iter(older)), []

    def download(client, url, data, encoding):
        client.requests += 1
        asked.append(url)
        if url == refused:
            if isinstance(answer, str):
                return answer
            raise HTTPError(url, answer, "", None, None)
        return pages[url]

    monkeypatch.setattr(web.Client, "_download", download)
    feeds = {
        "nbs_month": dict(FEEDS["nbs_month"], history=2),
        "customs_trade": dict(FEEDS["customs_trade"], history=1),
        "nbs_output": dict(FEEDS["nbs_output"], history=1),
    }
    now = datetime(2026, 12, 26, 12, tzinfo=storage.LOCAL)
    result = china_macro.refresh(tmp_path, feeds, now)
    assert asked == [nbs.URL, next(u for u in pages if u != nbs.URL), refused]
    assert "不再请求" in result["errors"]["customs_trade"]
    assert "不再请求" in result["errors"]["nbs_output"]
    data = pit.china_releases(feeds, now, root=tmp_path)
    assert list(data["nbs_month"]) == ["2026-11"]


def test_blocked_index_raises() -> None:
    with pytest.raises(ValueError, match="目录"):
        fetch("month", {nbs.URL: "<noscript>验证</noscript>"}, date(2025, 12, 31))
