"""Synthetic NBS property releases only: parsing, the release list and the report sections."""

from __future__ import annotations

import re
import zlib
from datetime import UTC, date, datetime, timedelta
from urllib.error import HTTPError, URLError

import pytest

from finqc.features import pit
from finqc.ingest import nbs_tenday
from finqc.ingest.china import FEEDS, nbs, storage, web
from finqc.ingest.china import nbs_property as prop
from finqc.research import china_macro as cli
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


def page(title: str, when: str, body: str) -> str:
    # The site prints everything twice, for desktop and for phones.
    text = f'<div class="txt-content">{body}</div>'
    head = f'<title>{title} - 国家统计局</title><meta name="PubDate" content="{when} 10:00">'
    return head + text + text


def index(*items: tuple[str, str, str]) -> str:
    return "".join(
        f"""<li><a class="fl" href="./{link}" target="_blank" title='{title}'>{title}</a>
        <span>{day}</span></li>"""
        for day, link, title in items
    )


def funds_page(span: str, when: str, rows: list[list[str]]) -> str:
    return page(
        f"{span}全国房地产市场基本情况",
        when,
        f"<p>表1 {span}全国房地产开发和销售情况</p>" + table([HEAD, *rows]),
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
        f"{month}70个大中城市商品住宅销售价格变动情况",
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


@pytest.fixture(autouse=True)
def pauses(monkeypatch) -> list[float]:
    """A run of its own: no earlier refusal, a fixed clock and no real waiting."""
    waits: list[float] = []
    monkeypatch.setattr(prop, "_refused", [])
    monkeypatch.setattr(prop.time, "sleep", waits.append)
    now = datetime(2026, 12, 26, 12, tzinfo=storage.LOCAL)
    monkeypatch.setattr(prop, "_now", lambda: now)
    return waits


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
        ("2026/12/15", "2026/12/14", "没有要取的"),
        ("表1 2026年1—11月份", "表1 2026年1—10月份", "年份或月份"),
        ("到位资金（亿元）", "到位资金（万元）", "单位"),
        ("定金及预收款", "定金", "定金及预收款"),
        (">300<", ">900<", "大于合计"),
        ("绝对量", "当月量", "未找到"),
        (">120<", ">-120<", "个人按揭贷款"),
        (">800<", ">-800<", "二手房"),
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


def test_a_repeated_row_must_repeat_its_reading(site) -> None:
    span = date(2026, 11, 30), date(2026, 11, 30)

    def printed(*extra: list[str]) -> list[dict]:
        # 住宅 repeats under other totals with its own readings, as it does in every release.
        other = ["其中：住宅", "700", "1.0"]
        rows = [*FUNDS[:2], other, *FUNDS[2:], RESALE, *extra]
        text = funds_page("2026年1—11月份", "2026/12/15", rows)
        return fetch("nbs_property", site | {prop.URL + NOV: text}, *span)

    (row,) = printed(["个人按揭贷款", "120", "-11.0"])
    assert row["values"]["property_mortgages"] == 120
    with pytest.raises(ValueError, match="两个读数：个人按揭贷款"):
        printed(["个人按揭贷款", "90", "-15.0"])
    with pytest.raises(ValueError, match="两个读数：二手房"):
        printed(["二手房交易网签面积（万平方米）", "801", "6.5"])


def test_funding_sources_are_read_below_their_total(site) -> None:
    rows = [FUNDS[-1], *FUNDS[:-1]]
    site[prop.URL + NOV] = funds_page("2026年1—11月份", "2026/12/15", rows)
    with pytest.raises(ValueError, match="异常：个人按揭贷款"):
        fetch("nbs_property", site, date(2026, 11, 30), date(2026, 11, 30))


def test_resales_before_the_first_published_period_stay_empty(site) -> None:
    site[prop.URL + FEB] = funds_page("2026年1—2月份", "2026/03/16", [*FUNDS, RESALE])
    (row,) = fetch("nbs_property", site, date(2026, 2, 28), date(2026, 2, 28))
    assert row["values"]["property_funds"] == 1000
    assert not {"resale_area", "resale_area_yoy"} & row["values"].keys()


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
        ("<span>城 7</span>", "<span></span>", "城名"),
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


def test_both_city_tables_list_the_same_cities(site) -> None:
    site[prop.URL + HOMES] = re.sub(
        "表2：.*?表3：",
        lambda resale: resale[0].replace("城 7<", "城 99<"),
        site[prop.URL + HOMES],
        flags=re.DOTALL,
    )
    with pytest.raises(ValueError, match="城市不同"):
        fetch("nbs_home_prices", site, date(2026, 11, 30), date(2026, 11, 30))


def test_cities_are_counted_on_the_printed_index() -> None:
    cities = {f"城{i}": ["99.96" if i < 40 else "100.04", "100.0"] for i in range(70)}
    values = prop._breadth("new_home", cities)
    assert [values[f"new_home_mom_{k}"] for k in ("up", "flat", "down")] == [30, 0, 40]
    assert [values[f"new_home_yoy_{k}"] for k in ("up", "flat", "down")] == [0, 70, 0]
    assert values["new_home_mom_median"] == -0.04


def test_release_list_must_be_readable_ordered_and_unique(site) -> None:
    span = date(2026, 11, 30), date(2026, 11, 30)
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


class Endless(BaseException):
    """Not an Exception, so no error handling can turn a missing page limit into a pass."""


class Site:
    """The site as `web.Client` sees it: a cache, and a count of the requests that got out."""

    def __init__(self, answer, limit: int = 100) -> None:
        self.answer, self.limit = answer, limit
        self.requests = 0
        self.cache: dict[str, str] = {}
        self.asked: list[str] = []

    def __call__(self, url: str) -> str:
        if url not in self.cache:
            self.requests += 1
            self.asked.append(url)
            if self.requests > self.limit:
                raise Endless
            self.cache[url] = self.answer(url)
        return self.cache[url]


OTHER = "2026年11月份其他稿件"


def daily(page: int) -> str:
    """Fifteen releases of the same day with new addresses on every page."""
    return index(
        *(
            ("2026-12-24", f"202612/t20261224_{page}{i:02}.html", OTHER)
            for i in range(15)
        )
    )


@pytest.mark.parametrize(
    ("answer", "message", "requests"),
    [
        (lambda url: daily(0), "第 2 页与前面重复", 2),
        (
            lambda url: daily(
                int(url.split("index_")[1][:-5]) if "index_" in url else 0
            ),
            f"{prop.MAX_PAGES} 页",
            prop.MAX_PAGES,
        ),
        (
            lambda url: (
                index(("2026-12-25", "202612/t20261225_2.html", OTHER))
                if "index_1" in url
                else daily(0)
            ),
            "没有往前推进",
            2,
        ),
        (lambda url: "" if "index_1" in url else daily(0), "返回空页", 2),
    ],
    ids=["repeated", "endless", "backwards", "empty"],
)
def test_a_list_that_stops_moving_back_is_an_error(answer, message, requests) -> None:
    site = Site(answer)
    with pytest.raises(ValueError, match=message):
        list(prop.fetch("nbs_home_prices", date(2026, 1, 31), date(2026, 11, 30), site))
    assert site.requests == requests


def test_an_entry_pushed_to_the_next_page_is_read_once(site) -> None:
    # A release published during the walk moves the last entry of each page to the next one.
    title = "2026年1—11月份全国房地产市场基本情况"
    site[prop.URL + "index_1.html"] = (
        index(("2026-12-15", NOV, title)) + site[prop.URL + "index_1.html"]
    )
    rows = fetch("nbs_property", site, date(2026, 10, 31), date(2026, 11, 30))
    assert [row["period"] for row in rows] == ["2026-11", "2026-10"]


def update(tmp_path, get, now: datetime, feeds: dict | None = None) -> dict:
    feeds = feeds or {k: FEEDS[k] for k in prop.FEEDS}
    known = pit.china_releases(feeds, now, root=tmp_path)
    return storage.update(tmp_path, feeds, known, {}, now, get)


@pytest.mark.parametrize("broken", ["repeats", "cut"])
def test_a_broken_list_leaves_only_its_own_groups_missing(broken, tmp_path) -> None:
    def answer(url: str) -> str:
        if broken == "cut":
            raise zlib.error("incomplete or truncated stream")
        return daily(0)

    def healthy(feed, start, end, get):
        yield {
            "period": "2026-11",
            "published": "2026-12-15",
            "url": "https://www.stats.gov.cn/x.html",
            "values": {"cpi_yoy": 0.1},
        }

    now = datetime(2026, 12, 26, 12, tzinfo=storage.LOCAL)
    # The broken groups come first, so the healthy one shows that the update went on.
    feeds = {k: FEEDS[k] for k in prop.FEEDS} | {
        "nbs_month": dict(FEEDS["nbs_month"], history=1, fetch=healthy)
    }
    result = update(tmp_path, Site(answer), now, feeds)
    assert result["errors"].keys() == prop.FEEDS.keys()
    assert all("统计局" in text for text in result["errors"].values())
    assert pit.china_releases(feeds, now, root=tmp_path).keys() == {"nbs_month"}


def test_periods_outside_the_request_are_not_read(site, tmp_path) -> None:
    # Mid-month start: October came out inside the window but its period ended before it.
    rows = fetch("nbs_property", site, date(2026, 11, 1), date(2026, 11, 30))
    assert [row["period"] for row in rows] == ["2026-11"]

    # January 2026 is missing and December 2025, with the old weights, comes out late.
    title = "{}份70个大中城市商品住宅销售价格变动情况"
    late, february = "202602/t20260212_4.html", "202603/t20260316_2.html"
    pages = {
        prop.URL: index(
            ("2026-03-16", february, title.format("2026年2月")),
            ("2026-02-12", late, title.format("2025年12月")),
            ("2026-01-15", "202601/t20260115_1.html", OTHER),
        ),
        prop.URL + february: homes_page("2026年2月", "2026/03/16"),
        prop.URL + late: homes_page("2025年12月", "2026/02/12"),
    }
    now = datetime(2026, 3, 20, 12, tzinfo=storage.LOCAL)
    feeds = {"nbs_home_prices": FEEDS["nbs_home_prices"]}
    get = Site(pages.__getitem__)
    assert update(tmp_path, get, now, feeds)["errors"] == {}
    stored = pit.china_releases(feeds, now, root=tmp_path)["nbs_home_prices"]
    assert list(stored) == ["2026-02"]
    assert prop.URL + late not in get.asked


def test_a_page_up_before_its_release_time_waits(site, tmp_path, monkeypatch) -> None:
    def at(*clock: int) -> datetime:
        now = datetime(2026, 12, *clock, tzinfo=storage.LOCAL)
        monkeypatch.setattr(prop, "_now", lambda: now)
        return now

    feeds = {"nbs_property": dict(FEEDS["nbs_property"], history=2)}
    get = Site(site.__getitem__)
    early = at(15, 9, 59)
    assert update(tmp_path, get, early, feeds)["errors"] == {}
    known = pit.china_releases(feeds, early, root=tmp_path)["nbs_property"]
    assert list(known) == ["2026-10"]
    # The missing period is asked for again the next day.
    due = storage.due_ranges(
        {
            "2026-10": {"checked": early.isoformat(), "found": True},
            "2026-11": {"checked": early.isoformat(), "found": False},
        },
        feeds["nbs_property"],
        known,
        at(16, 9, 0),
    )
    assert [list(group) for group in due] == [["2026-11"]]
    at(15, 10, 0)
    assert len(fetch("nbs_property", site, date(2026, 10, 31), date(2026, 11, 30))) == 2


def test_a_row_first_printed_in_september_is_not_missing_before_that() -> None:
    spec = FEEDS["nbs_property"]
    resale = {"resale_area", "resale_area_yoy"}
    without = {k: 1.0 for k in spec["fields"].keys() - resale}
    assert not storage.missing_fields(spec, "2026-07", without)
    assert not storage.missing_fields(spec, "2025-11", without)
    # Later releases have the row, whatever the month: next July is not excused.
    for period in ("2026-08", "2026-11", "2027-07"):
        assert storage.missing_fields(spec, period, without) == sorted(resale)
    assert storage.missing_fields(spec, "2026-07", {}) == sorted(without)

    # Without the rule July would be read again every week for figures it never had.
    now = datetime(2026, 9, 12, 12, tzinfo=storage.LOCAL)
    periods = dict(storage.periods(spec, now))
    checked = {
        p: {"checked": (now - timedelta(days=8)).isoformat(), "found": True} for p in periods
    }
    known = {p: {"values": without} for p in periods}
    due = storage.due_ranges(checked, spec, known, now)
    assert [list(group) for group in due] == [["2026-08"]]


def test_pauses_follow_requests_and_not_cache_hits(site, pauses) -> None:
    get = Site(site.__getitem__)
    span = date(2026, 11, 30), date(2026, 11, 30)
    list(prop.fetch("nbs_property", *span, get))
    list(prop.fetch("nbs_home_prices", *span, get))
    # One list page for both, and one article each.
    assert get.requests == 3 and pauses == [prop.PAUSE] * 3


@pytest.mark.parametrize("status", [403, 429, 405, 412, 503, None, 404, 500])
def test_a_refusal_ends_the_run_for_every_group(status, site) -> None:
    def answer(url: str) -> str:
        if status is None:
            return "<noscript>请完成验证</noscript>"
        raise HTTPError(url, status, "", None, None)

    span = date(2026, 11, 30), date(2026, 11, 30)
    first, second = Site(answer), Site(site.__getitem__)
    with pytest.raises((ValueError, HTTPError)):
        list(prop.fetch("nbs_property", *span, first))
    assert first.requests == 1
    with pytest.raises(ValueError, match="不再请求"):
        list(prop.fetch("nbs_home_prices", *span, second))
    assert second.requests == 0


@pytest.mark.parametrize(
    "error",
    [URLError("refused"), TimeoutError(), ConnectionResetError(), EOFError(), zlib.error()],
)
def test_a_failed_connection_ends_the_run_for_every_group(error, site) -> None:
    def answer(url: str) -> str:
        raise error

    with pytest.raises((OSError, ValueError)):
        prop.read(answer, prop.URL, prop.listing)
    with pytest.raises(web.Stopped, match="不再请求"):
        prop.read(site.__getitem__, prop.URL, prop.listing)


def test_a_refusal_wears_off_in_a_process_that_stays_up(site, monkeypatch) -> None:
    clock = [100.0]
    monkeypatch.setattr(prop.time, "monotonic", lambda: clock[0])
    listed = prop.listing
    with pytest.raises(ValueError, match="要求验证"):
        prop.read(lambda url: "请完成验证", prop.URL, listed)
    clock[0] += prop.REFUSAL - 1
    with pytest.raises(ValueError, match="不再请求"):
        prop.read(site.__getitem__, prop.URL, listed)
    clock[0] += 1
    assert prop.read(site.__getitem__, prop.URL, listed) == site[prop.URL]


#: What the reader of the November release asks for.
WANTED = prop.article(date(2026, 12, 15), lambda title: "房地产市场基本情况" in title, True)


def test_a_release_about_drones_is_not_a_check(site) -> None:
    words = "民用无人机产量增长，受煤矿安全检查影响，原煤产量下降。"
    page = site[prop.URL + NOV] + words
    assert prop.read(lambda url: page, prop.URL + NOV, WANTED) == page


def test_a_release_has_its_title_its_day_and_figures() -> None:
    title = "2026年1—11月份全国房地产市场基本情况"
    stamp = '<meta name="PubDate" content="2026/12/15 10:00">'
    figure, cell = "<p>同比下降9.5%。</p>", "<table><td><span>400</span></td></table>"
    meta = f'<meta name="ArticleTitle" content="{title}">'
    for head in (meta, f"<title>{title} - 国家统计局</title>"):
        for body in (figure, cell):
            assert WANTED(head + stamp + body)
    # Older releases print the time above the text only.
    assert WANTED(meta + "<p>2026/12/15 10:00</p>" + figure)
    for lacking in (
        stamp + figure,
        meta + figure,
        meta + stamp,
        meta + stamp.replace("12/15", "12/16") + figure,
        '<meta name="ArticleTitle" content="国家统计局">' + stamp + figure,
        # A check can carry the address, the title and the day it was asked for.
        meta + stamp + f"<h1>{title}</h1><p>请在60秒内完成验证</p><script>w=100%;h=400</script>",
    ):
        assert not WANTED(lacking)
    growth = "11月份经济运行增长4.6%"
    titled = f"<title>{growth} - 国家统计局</title>{stamp}<h1>{growth}</h1>"
    wanted = prop.article(date(2026, 12, 15), lambda text: "经济" in text, True)
    assert not wanted(titled + "请完成验证") and wanted(titled + "<p>工业增长4.6%</p>")


def column(name: str, body: str = "<ul><li>新版目录</li></ul>") -> str:
    """Another page of the site, or a list in a new layout: the tags of its publishing system."""
    tags = "".join(
        f'<meta name="Column{tag}" content="{name}">'
        for tag in ("Name", "Type", "Description", "Keywords")
    )
    return f"<html><title>\n{name} - 国家统计局\n</title>{tags}{body}</html>"


BARE = "<html><title>{}</title><p>{}</p></html>"
FOOTER = '<a href="/wzgl/202306/t20230613_1940500.html">网站地图</a>'
#: Pages without the list that was asked for, whatever they are and whatever tags they carry.
CHECKS = [
    column("数据发布"),
    column("最新发布", '<div class="txt-content">请完成验证</div>'),
    '<meta name="SiteDomain" content="www.stats.gov.cn">',
    '<meta name="SiteDomain" content="www.stats.gov.cn"><p>请完成验证</p>',
    # A list the site still prints as one, without the titles the reader needs.
    index(("2026-11-16", OCT, "")).replace("title=", "rel="),
    BARE.format("访问受限 - 国家统计局", "请拖动滑块完成人机校验"),
    BARE.format("国家统计局", "请稍候，正在进行安全检查"),
    BARE.format("数据发布 - 国家统计局", "新版目录") + FOOTER,
    '<meta name="ColumnName" content="数据发布"><p>改版</p>',
    '<meta name="ArticleTitle" content="安全验证">请完成验证',
    '<meta content="安全校验" name="ArticleTitle">请稍等',
    '<meta name="ArticleTitle" content="安全检查"><p>按住下方按钮，确认您不是机器人</p>',
    '<meta name="ArticleTitle" content="国家统计局"><p>系统检测到异常流量，确认您是真人后继续</p>',
    '<meta name="ArticleTitle" content="国家统计局"><meta name="PubDate" content="2026/11/16 10:00">滑块',
    "<html>请稍候</html>",
    "Please verify you are human",
    "<script>location.reload()</script>",
]


@pytest.mark.parametrize(
    ("body", "message", "shared"),
    [
        ("", "返回空页", False),
        *((page, "可能要求验证", True) for page in (" ", " \n", "\t\r\n", "\u3000", "\ufeff")),
        *((page, "可能要求验证", True) for page in CHECKS),
    ],
)
def test_only_a_page_of_no_bytes_spares_the_other_groups(
    body, message, shared, site, tmp_path, monkeypatch, pauses
) -> None:
    """The funds need the second list page, the home prices of November only the first."""
    site[prop.URL + "index_1.html"] = body
    client = Site(site.__getitem__)
    monkeypatch.setattr(web, "Client", lambda: client)
    feeds = {
        "nbs_property": dict(FEEDS["nbs_property"], history=2),
        "nbs_home_prices": dict(FEEDS["nbs_home_prices"], history=1),
    }
    now = datetime(2026, 12, 26, 12, tzinfo=storage.LOCAL)
    result = cli.refresh(tmp_path, feeds, now)
    assert message in result["errors"]["nbs_property"]
    assert ("nbs_home_prices" in result["errors"]) == shared
    data = pit.china_releases(feeds, now, root=tmp_path)
    # What was read before the bad page is kept either way.
    assert "2026-11" in data["nbs_property"]
    assert ("nbs_home_prices" in data) == (not shared)
    assert pauses == [prop.PAUSE] * client.requests


SITE = [k for k in FEEDS if k.startswith("nbs_")] + ["customs_trade"]


@pytest.mark.parametrize(
    "answer", [400, 403, 404, 410, 429, 500, 503, " \n", CHECKS[0], CHECKS[2], CHECKS[-3]]
)
@pytest.mark.parametrize("first", SITE)
def test_the_first_refusal_ends_every_request_to_the_site(
    first, answer, tmp_path, monkeypatch
) -> None:
    asked = []

    def download(client, url, data, encoding):
        client.requests += 1
        asked.append(url)
        if isinstance(answer, str):
            return answer
        raise HTTPError(url, answer, "", None, None)

    monkeypatch.setattr(web.Client, "_download", download)
    feeds = {k: FEEDS[k] for k in dict.fromkeys([first, *SITE, "mof_fiscal"])}
    now = datetime(2026, 12, 26, 12, tzinfo=storage.LOCAL)
    result = cli.refresh(tmp_path, feeds, now)
    assert result["errors"].keys() == feeds.keys()
    assert sum("stats.gov.cn" in url for url in asked) == 1
    assert "stats.gov.cn" not in asked[-1]  # the other sites are asked as usual
    # The ten-day prices of the weekly run come from the same site.
    asked.clear()
    with pytest.raises(ValueError, match="不再请求"):
        nbs_tenday.fetch("prices")
    assert asked == []


def test_a_release_in_a_new_layout_does_not_hold_up_the_others_for_good(site, tmp_path) -> None:
    feeds = {k: FEEDS[k] | {"history": 1} for k in prop.FEEDS}
    site[prop.URL + NOV] = "<title>改版</title><p>新的版面</p>"
    now = datetime(2026, 12, 26, 12, tzinfo=storage.LOCAL)

    def run(hours: float) -> tuple[set[str], list[str], list[str]]:
        """What failed, what is stored and what was asked, some time after the first run."""
        prop._refused.clear()  # each run is a process of its own
        get, when = Site(site.__getitem__), now + timedelta(hours=hours)
        known = pit.china_releases(feeds, when, root=tmp_path)
        state = storage.check_state(tmp_path)
        result = storage.update(tmp_path, feeds, known, state, when, get)
        return set(result["errors"]), list(pit.china_releases(feeds, when, root=tmp_path)), get.asked

    # The changed release comes first and ends the requests to the site for this run.
    assert run(0) == ({*prop.FEEDS}, [], [prop.URL, prop.URL + NOV])
    # Within the hour nothing is asked, for no group.
    assert run(0.5) == ({*prop.FEEDS}, [], [])
    # After it the others go first and get theirs.
    failed, stored, asked = run(24)
    assert (failed, stored) == ({"nbs_property"}, ["nbs_home_prices"])
    assert asked[:2] == [prop.URL, prop.URL + HOMES] and asked[-1] == prop.URL + NOV


def test_groups_that_fail_themselves_take_turns_after_the_others(site, tmp_path) -> None:
    """Two releases in a new layout. The one stopped along keeps the place of its own last try."""
    feeds = {k: FEEDS[k] | {"history": 1} for k in ("nbs_property", "nbs_cpi", "nbs_home_prices")}
    core = "202612/t20261209_7.html"
    listed = ("2026-12-09", core, "2026年11月份居民消费价格同比上涨0.6%")
    site[prop.URL] = site[prop.URL].replace("</ul>", "") + index(listed)
    healthy = dict(site)
    broken = {prop.URL + NOV: "<p>新的版面</p>", prop.URL + core: "<p>新的版面</p>"}
    now = datetime(2026, 12, 26, 12, tzinfo=storage.LOCAL)

    def run(hours: float, pages: dict[str, str]) -> tuple[list[str], dict[str, str]]:
        prop._refused.clear()  # each run is a process of its own
        get, when = Site((healthy | pages).__getitem__), now + timedelta(hours=hours)
        known = pit.china_releases(feeds, when, root=tmp_path)
        state = storage.check_state(tmp_path)
        storage.update(tmp_path, feeds, known, state, when, get)
        names = {prop.URL + NOV: "nbs_property", prop.URL + core: "nbs_cpi"}
        marks = {k: v["asked"] for k, v in state["failures"].items() if "asked" in v}
        return [names.get(url, "") for url in get.asked if url in names], marks

    def at(hours: float) -> str:
        return (now + timedelta(hours=hours)).isoformat()

    assert run(0, broken) == (["nbs_property"], {"nbs_property": at(0)})
    # Stopped with the first, the other two go before it. The prices are stored on the way.
    assert run(24, broken) == (["nbs_cpi"], {"nbs_property": at(0), "nbs_cpi": at(24)})
    assert run(48, broken) == (["nbs_property"], {"nbs_property": at(48), "nbs_cpi": at(24)})
    assert "nbs_home_prices" in pit.china_releases(feeds, now + timedelta(hours=48), root=tmp_path)
    asked, marks = run(72, broken)
    assert (asked, marks) == (["nbs_cpi"], {"nbs_property": at(48), "nbs_cpi": at(72)})
    # A group that is well again gets its page in its next turn and loses the mark.
    assert run(96, {}) == (["nbs_property", "nbs_cpi"], {"nbs_cpi": at(96)})


@pytest.mark.parametrize("error", [web.OffSite("x"), UnicodeDecodeError("gb18030", b"", 0, 1, "")])
def test_an_answer_that_is_no_page_of_the_site_is_a_refusal(error, site) -> None:
    def answer(url: str) -> str:
        raise error

    with pytest.raises(ValueError, match="可能要求验证"):
        prop.read(answer, prop.URL, prop.listing)
    with pytest.raises(web.Stopped, match="不再请求"):
        prop.read(site.__getitem__, prop.URL, prop.listing)


def test_release_tables_are_read_without_the_shared_row_reader(
    site, monkeypatch
) -> None:
    # `nbs.table_rows` belongs to the economy release and its row names may change.
    monkeypatch.setattr(nbs, "table_rows", None)
    span = date(2026, 11, 30), date(2026, 11, 30)
    for feed in prop.FEEDS:
        (row,) = fetch(feed, site, *span)
        assert row["values"].keys() == FEEDS[feed]["fields"].keys()


def test_definitions_have_versions_that_invalidate_their_section() -> None:
    for feed in prop.FEEDS:
        spec = FEEDS[feed]
        assert spec["version"] == f"{feed}@1"
        changed = dict(spec, version=f"{feed}@2")
        assert report.section_version(feed, spec, "2026-12-26") != (
            report.section_version(feed, changed, "2026-12-26")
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
    assert "2026 年 9 月 15 日首次公布，首期是 1—8 月累计" in funds
    assert "口径 `nbs_property@1`" in funds.splitlines()[0]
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
    assert "口径 `nbs_home_prices@1`" in homes.splitlines()[0]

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
