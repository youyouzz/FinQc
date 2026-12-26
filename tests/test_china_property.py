"""Synthetic NBS property releases only: parsing, the release list and the report sections."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from finqc.features import pit
from finqc.ingest.china import FEEDS, storage
from finqc.ingest.china import nbs_property as prop
from finqc.research import china_report as report

FUNDS = [
    ["房地产开发投资（亿元）", "500", "-9.0"],
    ["其中：住宅", "400", "-9.5"],
    ["房地产开发企业本年到位资金（亿元）", "1000", "-10.0"],
    ["其中：国内贷款", "150", "-12.5"],
    ["利用外资", "2", "-50.0"],
    ["自筹资金", "350", "-8.0"],
    ["定金及预收款", "300", "3.0"],
    ["个人按揭贷款", "120", "-11.0"],
]
RESALE = ["二手房交易网签面积（万平方米）", "800", "6.5"]
HEAD = ["指标", "绝对量", "同比增长（%）"]


def table(rows: list[list[str]]) -> str:
    return (
        "<table>"
        + "".join(
            "<tr>" + "".join(f"<td><span>{c}</span></td>" for c in row) + "</tr>"
            for row in rows
        )
        + "</table>"
    )


def page(when: str, body: str) -> str:
    # The site prints everything twice, for desktop and for phones.
    return f'<meta name="PubDate" content="{when} 10:00">{body}{body}'


def index(*items: tuple[str, str, str]) -> str:
    return "".join(
        f"""<li><a class="fl" href="./{link}" target="_blank" title='{title}'>{title}</a>
        <span>{day}</span></li>"""
        for day, link, title in items
    )


def funds_page(span: str, when: str, rows: list[list[str]]) -> str:
    return page(
        when, f"<p>表1 {span}全国房地产开发和销售情况</p>" + table([HEAD, *rows])
    )


def city_table(moves: list[tuple[str, str]], average: bool = True) -> str:
    width = 4 if average else 3
    names = ["城市", "环比", "同比", "1—11月平均"][:width]
    units = ["上月=100", "上年同月=100", "上年同期=100"][: width - 1]
    cells = [
        [f"城 {i}", mom, yoy, "98.0"][:width] for i, (mom, yoy) in enumerate(moves)
    ]
    rows = [cells[i] + cells[i + 35] for i in range(35)]
    return table([names * 2, units * 2, *rows])


NEW = [("100.3", "101.0")] * 10 + [("100.0", "100.0")] * 5 + [("99.8", "97.1")] * 55
OLD = [("100.1", "99.0")] * 2 + [("99.6", "95.2")] * 33 + [("99.5", "94.8")] * 35


def homes_page(month: str, when: str, **kwargs) -> str:
    sizes = table([["城市", "90m2及以下"], ["北京", "99.9"]])
    return page(
        when,
        f"<p>表1：{month}70个大中城市新建商品住宅销售价格指数</p>"
        + city_table(NEW, **kwargs)
        + f"<p>表2：{month}70个大中城市二手住宅销售价格指数</p>"
        + city_table(OLD, **kwargs)
        + f"<p>表3：{month}70个大中城市新建商品住宅销售价格分类指数（一）</p>"
        + sizes,
    )


NOV, OCT, FEB, YEAR, HOMES = (
    "202612/t20261214_9.html",
    "202611/t20261116_8.html",
    "202603/t20260316_7.html",
    "202601/t20260119_6.html",
    "202612/t20261214_5.html",
)


@pytest.fixture
def site() -> dict[str, str]:
    first = index(
        ("2026-12-24", "202612/t20261223_1.html", "2026年12月中旬流通领域价格"),
        ("2026-12-15", NOV, "2026年1—11月份全国房地产市场基本情况"),
        ("2026-12-15", HOMES, "2026年11月份70个大中城市商品住宅销售价格变动情况"),
    )
    second = index(
        ("2026-11-16", OCT, "2026年1—10月份全国房地产市场基本情况"),
        ("2026-03-16", FEB, "2026年1—2月份全国房地产市场基本情况"),
        ("2026-01-19", YEAR, "2025年全国房地产市场基本情况"),
        ("2025-12-15", "202512/t20251215_4.html", "2025年11月份其他稿件"),
    )
    return {
        prop.URL: first,
        prop.URL + "index_1.html": second,
        prop.URL + NOV: funds_page("2026年1—11月份", "2026/12/15", [*FUNDS, RESALE]),
        prop.URL + OCT: funds_page("2026年1—10月份", "2026/11/16", [*FUNDS, RESALE]),
        prop.URL + FEB: funds_page("2026年1—2月份", "2026/03/16", FUNDS),
        prop.URL + YEAR: funds_page("2025年", "2026/01/19", FUNDS),
        prop.URL + HOMES: homes_page("2026年11月", "2026/12/15"),
    }


def fetch(feed: str, site: dict[str, str], start: date, end: date) -> list[dict]:
    return list(prop.fetch(feed, start, end, site.__getitem__))


def test_funds_keep_published_growth_and_leave_early_resale_empty(site) -> None:
    rows = fetch("nbs_property", site, date(2025, 12, 31), date(2026, 11, 30))
    assert [r["period"] for r in rows] == ["2026-11", "2026-10", "2026-02", "2025-12"]
    latest = rows[0]
    assert latest["published"] == "2026-12-15" and latest["url"] == prop.URL + NOV
    assert latest["values"].keys() == FEEDS["nbs_property"]["fields"].keys()
    assert latest["values"]["property_funds"] == 1000
    assert latest["values"]["property_deposits_yoy"] == 3.0
    assert (latest["values"]["resale_area"], latest["values"]["resale_area_yoy"]) == (
        800,
        6.5,
    )
    # The housing ministry's series starts with the January-August 2026 release.
    for row in rows[2:]:
        assert not {"resale_area", "resale_area_yoy"} & row["values"].keys()
        assert row["values"]["property_loans"] == 150
    assert (
        fetch("nbs_property", site, date(2026, 11, 30), date(2026, 11, 30)) == rows[:1]
    )


@pytest.mark.parametrize(
    ("title", "last"),
    [
        ("2026年1—2月份全国房地产市场基本情况", date(2026, 2, 28)),
        ("2026年上半年全国房地产市场基本情况", date(2026, 6, 30)),
        ("2026年前三季度全国房地产市场基本情况", date(2026, 9, 30)),
        ("2025年全国房地产市场基本情况", date(2025, 12, 31)),
        ("2026年1—11月份全国固定资产投资基本情况", None),
    ],
)
def test_title_names_the_year_to_date_period(title, last) -> None:
    ((_, _, printed),) = prop.listing(index(("2026-12-15", NOV, title)))
    period, _, _ = prop._RELEASES["nbs_property"]
    assert period(printed) == last


def test_missing_foreign_growth_is_left_out_not_zero(site) -> None:
    site[prop.URL + NOV] = site[prop.URL + NOV].replace("-50.0", "…")
    (row,) = fetch("nbs_property", site, date(2026, 11, 30), date(2026, 11, 30))
    assert row["values"]["property_foreign"] == 2
    assert "property_foreign_yoy" not in row["values"]


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ("2026/12/15", "2026/12/14", "发布日期"),
        ("表1 2026年1—11月份", "表1 2026年1—10月份", "年份或月份"),
        ("到位资金（亿元）", "到位资金（万元）", "单位"),
        ("定金及预收款", "定金", "定金及预收款"),
        (">300<", ">900<", "大于合计"),
        ("绝对量", "当月量", "未找到"),
    ],
)
def test_changed_funds_table_raises(site, before, after, message) -> None:
    site[prop.URL + NOV] = site[prop.URL + NOV].replace(before, after)
    with pytest.raises(ValueError, match=message):
        fetch("nbs_property", site, date(2026, 11, 30), date(2026, 11, 30))


def test_two_copies_of_a_table_must_agree(site) -> None:
    site[prop.URL + NOV] = site[prop.URL + NOV].replace("-12.5", "-21.5", 1)
    with pytest.raises(ValueError, match="不一致"):
        fetch("nbs_property", site, date(2026, 11, 30), date(2026, 11, 30))


def test_breadth_and_median_of_the_seventy_cities(site) -> None:
    (row,) = fetch("nbs_home_prices", site, date(2026, 11, 30), date(2026, 11, 30))
    values = row["values"]
    assert values.keys() == FEEDS["nbs_home_prices"]["fields"].keys()
    assert [values[f"new_home_mom_{k}"] for k in ("up", "flat", "down")] == [10, 5, 55]
    assert (values["new_home_mom_median"], values["new_home_yoy_median"]) == (
        -0.2,
        -2.9,
    )
    assert [values[f"resale_home_yoy_{k}"] for k in ("up", "flat", "down")] == [
        0,
        0,
        70,
    ]
    # An even count: the middle of -0.4 and -0.5, and of -4.8 and -5.2.
    assert (values["resale_home_mom_median"], values["resale_home_yoy_median"]) == (
        -0.45,
        -5.0,
    )


def test_january_has_no_average_column_and_old_weights_are_not_joined() -> None:
    link = "202602/t20260213_2.html"
    site = {
        prop.URL: index(
            ("2026-02-13", link, "2026年1月份70个大中城市商品住宅销售价格变动情况"),
            (
                "2026-01-19",
                "202601/t20260119_3.html",
                "2025年12月份70个大中城市商品住宅销售价格变动情况",
            ),
        ),
        prop.URL + link: homes_page("2026年1月", "2026/02/13", average=False),
    }
    (row,) = fetch("nbs_home_prices", site, date(2025, 12, 31), date(2026, 1, 31))
    assert row["period"] == "2026-01" and row["values"]["new_home_mom_down"] == 55
    assert fetch("nbs_home_prices", {}, date(2025, 12, 31), date(2025, 12, 31)) == []


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ("<span>城 7</span>", "<span>城 8</span>", "70 城"),
        ("上年同月=100", "上年=100", "列顺序"),
        ("二手住宅销售价格指数", "二手住宅价格", "二手"),
        ("表1：2026年11月", "表1：2026年10月", "年份或月份"),
        ("99.8", "…", "指数异常"),
    ],
)
def test_changed_city_table_raises(site, before, after, message) -> None:
    site[prop.URL + HOMES] = site[prop.URL + HOMES].replace(before, after)
    with pytest.raises(ValueError, match=message):
        fetch("nbs_home_prices", site, date(2026, 11, 30), date(2026, 11, 30))


def test_release_list_must_be_readable_ordered_and_unique(site) -> None:
    span = date(2026, 11, 30), date(2026, 11, 30)
    with pytest.raises(ValueError, match="目录"):
        fetch("nbs_property", {prop.URL: "<noscript>验证</noscript>"}, *span)
    disordered = site[prop.URL + "index_1.html"] + site[prop.URL]
    with pytest.raises(ValueError, match="顺序"):
        fetch("nbs_property", {prop.URL: disordered}, *span)
    title = "2026年1—11月份全国房地产市场基本情况"
    twice = site[prop.URL] + index(("2026-12-14", "202612/t20261214_3.html", title))
    with pytest.raises(ValueError, match="重复"):
        fetch(
            "nbs_property",
            site | {prop.URL: twice},
            date(2026, 10, 31),
            date(2026, 11, 30),
        )


def test_report_sections_through_storage_and_pit(site, tmp_path) -> None:
    now = datetime(2026, 12, 26, 4, tzinfo=UTC)
    data = {}
    for feed, start in (
        ("nbs_property", date(2025, 12, 31)),
        ("nbs_home_prices", date(2026, 11, 30)),
    ):
        rows = {
            r["period"]: dict(r, feed=feed, id=i, seen=now.isoformat())
            for i, r in enumerate(fetch(feed, site, start, date(2026, 11, 30)), 1)
        }
        storage.write_vintage(tmp_path, feed, FEEDS[feed], rows, now)
        assert (
            pit.china_releases(
                [feed], datetime(2026, 12, 25, tzinfo=UTC), root=tmp_path
            )
            == {}
        )
        data |= pit.china_releases([feed], now, root=tmp_path)

    funds = report.section(
        "nbs_property", FEEDS["nbs_property"], data["nbs_property"], "2026-12-26"
    )
    assert (
        "|到位资金|2026-11（亿元）|公布同比|2026-10 公布同比|2025-11 公布同比|" in funds
    )
    assert "|定金及预收款|300|+3.0%|+3.0%|—|" in funds
    assert "现有 2 期" in funds and "|2026-11|800|+6.5%|" in funds
    assert "|指标|本期|上年同期|变动|" not in funds  # no growth from two printed levels

    homes = report.section(
        "nbs_home_prices",
        FEEDS["nbs_home_prices"],
        data["nbs_home_prices"],
        "2026-12-26",
    )
    assert (
        "|2026-11|10 / 5 / 55|-0.20%|10 / 5 / 55|-2.90%|2 / 0 / 68|-0.45%|0 / 0 / 70|-5.00%|"
        in homes
    )

    # February has no earlier release in its year.
    early = {k: v for k, v in data["nbs_property"].items() if k <= "2026-02"}
    text = report.section("nbs_property", FEEDS["nbs_property"], early, "2026-03-20")
    assert "|上期公布同比|2025-02 公布同比|" in text and "网签" not in text


def test_contracts_and_receipts_side_by_side(site) -> None:
    (row,) = fetch("nbs_property", site, date(2026, 11, 30), date(2026, 11, 30))
    sales = {"home_sales": 900.0, "home_sales_yoy": -4.0}
    data = {
        "nbs_property": {"2026-11": row},
        "nbs_month": {"2026-11": {"values": sales}},
    }
    (line,) = report.synthesis(data)
    assert "新建商品房销售额 900 亿元，同比 -4.0%" in line
    assert "定金及预收款 300 亿元，同比 +3.0%" in line
    assert "个人按揭贷款 120 亿元，同比 -11.0%" in line
    data["nbs_month"]["2026-11"]["values"] = {"home_sales": 900.0}
    assert list(report.synthesis(data)) == []
