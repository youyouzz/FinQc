"""Synthetic industrial releases, with no access to the network or the real store."""

from datetime import date, datetime, timedelta
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from finqc.features import pit
from finqc.ingest.china import FEEDS, nbs_property, select, storage
from finqc.ingest.china import nbs_industry as nbs

NOV = date(2026, 11, 30)
FEB = date(2026, 2, 28)
OCT = date(2026, 10, 31)


@pytest.fixture(autouse=True)
def pauses(monkeypatch):
    """A run of its own: no earlier refusal by the site, and no real waiting."""
    waits = []
    monkeypatch.setattr(nbs_property, "_refused", [])
    monkeypatch.setattr(nbs_property.time, "sleep", waits.append)
    return waits


def table(caption, rows):
    html = "".join(
        "<tr>" + "".join(f"<td><span>{v}</span></td>" for v in row) + "</tr>"
        for row in rows
    )
    return f"<p>{caption}</p><table>{html}</table>"


def article(pages, title, published, body, number=0):
    url = f"{published:%Y%m}/t{published:%Y%m%d}_{len(pages)}.html"
    index = nbs.URL + (f"index_{number}.html" if number else "")
    pages[index] = pages.get(index, "") + (
        f'<li><a href="./{url}" title="{title}">省略…</a><span>{published}</span></li>'
    )
    pages[nbs.URL + url] = (
        f'<meta name="ArticleTitle" content="{title}">'
        f'<meta name="PubDate" content="{published:%Y/%m/%d} 09:30">'
        f'<div class="txt-content">{body}</div>'
    )
    return nbs.URL + url


def output(m=11, combined=False):
    header = ["指标", f"1—{m}月"] if combined else ["指标", f"{m}月", f"1—{m}月"]
    rows = [header, ["绝对量", "同比增长（%）"] * (len(header) - 1)]
    for name in nbs.VALUE_ADDED.values():
        rows.append([name, *([] if combined else ["…", 3.7]), "…", 4.2])
    for i, (name, unit) in enumerate(nbs.PRODUCTS.values()):
        label = "其中：" + name if "原铝" in name else name
        rows.append(
            [f"{label}（{unit}）", *([] if combined else [20 + i, -2]), 123 + i, 5.5]
        )
    return (
        "41个大类行业中有31个行业增加值保持同比增长。621种产品中有302种产品产量同比增长。"
        + table(f"2026年1—{m}月份规模以上工业生产主要数据", rows)
    )


def capacity(q="三"):
    head = ["产能利用率（%）", "比上年同期增减（百分点）"]
    if q == "一":
        rows = [["行业", *head]]
    else:
        rows = [["行业", f"{q}季度", "前三季度"], head * 2]
    rows.extend(
        [name, 70 + i / 10, -1.3, *([] if q == "一" else [90, 0.1])]
        for i, name in enumerate(nbs.CAPACITY.values())
    )
    return table(f"2026年{q}季度规模以上工业产能利用率", rows)


def profit(m=10, annual=False):
    period = "2026年" + ("" if annual else f"1—{m}月份") + "规模以上工业企业"
    body = (
        "营业收入利润率为5.20%，同比提高0.23个百分点。资产负债率为59%，同比持平。"
        "应收账款3.4万亿元，同比下降1.9%；产成品存货1.3万亿元，增长4.5%。"
        "产成品存货周转天数为22天，同比减少0.2天；应收账款平均回收期为70天，同比增加1.4天。"
    )
    if m != 2:
        body += f"{m}月份，受原材料价格影响，规模以上工业企业利润同比下降3.7%。"
    columns = ["营业收入", "营业成本", "利润总额"]
    total = ["总计", 4000, 8.2, 3000, 2, 410, 5.3]
    summary = [["分组", *columns], ["金额(亿元)", "同比增长(%)"] * 3, total]
    for name, value in zip(nbs.SECTORS.values(), (70, 310, 30), strict=True):
        summary.append([name, 100, 1, 80, 2, value, 1.1])
    ratios = [
        [
            "分组",
            "营业收入利润率",
            "资产负债率",
            "产成品存货周转天数",
            "应收账款平均回收期",
        ],
        ["全年" if annual else f"1-{m}月", *[f"{m}月末"] * 3],
        ["（%）", "（%）", "（天）", "（天）"],
        ["总计", 5.2, 59, 22, 70],
    ]
    detail = [
        ["行业", *columns],
        ["金额", "同比增长"] * 3,
        ["(亿元)", "(%)"] * 3,
        total,
    ]
    for code, label in reversed(nbs.DIVISIONS.items()):
        growth = {"25": "（注1）", "39": 50, "36": -8}.get(code, 1)
        detail.append([label, 100, 1, 80, 2, 10, growth])
    return (
        body
        + table(period + "主要财务指标", summary)
        + table(period + "经济效益指标", ratios)
        + table(period + "主要财务指标（分行业）", detail)
    )


def survey(last=NOV, revised=49.3):
    html = ""
    dates = [
        date(
            last.year - 1 + (last.month - 1 + i) // 12, (last.month - 1 + i) % 12 + 1, 1
        )
        for i in range(13)
    ]
    for i, labels in enumerate(
        (list(nbs.SURVEY.values())[:6], list(nbs.SURVEY.values())[6:]), 1
    ):
        rows = (
            [["单位：%"], ["", "PMI", ""], labels[1:]]
            if i == 1
            else [["单位：%"], ["", *labels]]
        )
        for d in dates:
            values = [41 + j + i for j in range(len(labels))]
            if i == 1 and d.month == 10:
                values[0] = revised
            rows.append([f"{d.year}年{d.month}月", *values])
        html += table(f"表{i}中国制造业PMI指数（经季节调整）", rows)
    return html + table("表3中国非制造业主要分类指数（经季节调整）", [["新订单", 85]])


def test_shared_listing_and_periods():
    pages = {}
    article(
        pages,
        "2026年1—11月份规模以上工业增加值增长3.7%",
        date(2026, 12, 15),
        output() * 2,
    )
    article(pages, "2026年11月中国采购经理指数运行情况", NOV, survey() * 2, 1)
    article(
        pages,
        "2026年1—10月份全国规模以上工业企业利润增长5.3%",
        date(2026, 11, 27),
        profit() * 2,
        1,
    )
    article(
        pages,
        "2026年三季度全国规模以上工业产能利用率为70%",
        date(2026, 10, 19),
        capacity() * 2,
        1,
    )
    get = Mock(side_effect=pages.__getitem__, now=datetime(2026, 12, 26, tzinfo=storage.LOCAL))
    assert set(select("industry")) == nbs.FEEDS.keys() - {"nbs_cpi"}
    for feed, day in (
        ("nbs_output", NOV),
        ("nbs_profit", OCT),
        ("nbs_pmi", NOV),
        ("nbs_capacity", date(2026, 9, 30)),
    ):
        (row,) = FEEDS[feed]["fetch"](feed, day, day, get)
        assert storage.missing_fields(FEEDS[feed], row["period"], row["values"]) == (
            ["profit_25_ytd_yoy"] if feed == "nbs_profit" else []
        )
        storage.validate(
            feed, FEEDS[feed], row, datetime(2026, 12, 26, tzinfo=storage.LOCAL)
        )
    assert get.call_count == 6
    assert row["period"] == "2026-Q3"
    assert row["values"]["capacity_39"] == 71.8
    assert row["values"]["capacity_39_yoy_change"] == -1.3
    assert len(row["values"]) == 38


def test_output_monthly_and_combined_columns():
    values = nbs._output(output(), NOV)
    assert [
        values["primary_aluminium" + s] for s in ("", "_yoy", "_ytd", "_ytd_yoy")
    ] == [24, -2, 127, 5.5]
    assert values["electronics_yoy"] == 3.7 and values["electronics_ytd_yoy"] == 4.2
    assert values["industries_total"] == 41 and values["products_growing"] == 302
    assert values["hydropower"] == 32
    for combined in (False, True):
        feb = nbs._output(output(2, combined), FEB)
        assert feb["cement_ytd"] == 128 and feb["cement_ytd_yoy"] == 5.5
        assert not {"cement", "cement_yoy", "auto_yoy"} & feb.keys()
        assert not storage.missing_fields(FEEDS["nbs_output"], "2026-02", feb)


def test_profit_uses_published_changes_and_handles_notes():
    v = nbs._profit(profit(), OCT)
    assert (v["profit_ytd"], v["profit_ytd_yoy"], v["profit_yoy"]) == (410, 5.3, -3.7)
    assert (v["revenue_ytd"], v["revenue_ytd_yoy"]) == (4000, 8.2)
    assert (v["profit_margin_yoy_change"], v["debt_ratio_yoy_change"]) == (0.23, 0)
    assert (v["inventory_days_yoy_change"], v["receivable_days_yoy_change"]) == (
        -0.2,
        1.4,
    )
    assert (v["receivables_yoy"], v["finished_inventory_yoy"]) == (-1.9, 4.5)
    assert v["profit_39_ytd_yoy"] == 50 and v["profit_36_ytd_yoy"] == -8
    assert v["profit_25_ytd"] == 10 and "profit_25_ytd_yoy" not in v
    assert v["profit_mining_ytd"] == 70 and v["profit_utilities_ytd_yoy"] == 1.1
    feb = nbs._profit(profit(2), FEB)
    assert "profit_yoy" not in feb
    assert storage.missing_fields(FEEDS["nbs_profit"], "2026-02", feb) == [
        "profit_25_ytd_yoy"
    ]
    assert nbs._profit(profit(12, True), date(2026, 12, 31)) == v
    assert nbs._capacity(capacity("一"), date(2026, 3, 31))["capacity"] == 70


@pytest.mark.parametrize(
    "func,page,last,before,after",
    [
        (nbs._output, output(), NOV, "万吨", "千吨"),
        (nbs._output, output(), NOV, "同比增长", "环比增长"),
        (nbs._capacity, capacity(), date(2026, 9, 30), "三季度", "四季度"),
        (nbs._capacity, capacity(), date(2026, 9, 30), "百分点", "%"),
        (nbs._profit, profit(), OCT, "亿元", "万元"),
        (nbs._profit, profit(), OCT, "同比减少0.2天", "同比减少0.2%"),
        (nbs._profit, profit(), OCT, "为70天", "为79天"),
        (nbs._profit, profit(), OCT, "（注1）", "异常"),
        (nbs._profit, profit(), OCT, ">制造业<", ">其他行业<"),
        (nbs._pmi, survey(), NOV, "出厂价格", "存货价格"),
        (nbs._pmi, survey(), NOV, "2026年1月", "2026年2月"),
    ],
)
def test_drift_rejected(func, page, last, before, after):
    with pytest.raises((ValueError, KeyError)):
        func(page.replace(before, after), last)


def test_mobile_conflict_and_directory_failures():
    with pytest.raises(ValueError, match="重复版本"):
        nbs._output(output() + output().replace("5.5", "6.1"), NOV)
    get = Mock(return_value="验证")
    for feed in nbs.FEEDS:
        with pytest.raises(ValueError, match="目录"):
            list(nbs.fetch(feed, NOV, NOV, get))
    get.assert_called_once()
    for change in (
        lambda page: page.replace("2026/12/15", "2026/12/16"),
        lambda page: page.replace("2026年11月", "2025年11月"),
        lambda page: page.replace("ArticleTitle", "OtherTitle"),
        lambda page: page.replace("PubDate", "OtherDate"),
        lambda page: "验证码",
    ):
        nbs_property._refused.clear()  # each case is a run of its own
        pages = {}
        url = article(
            pages, "2026年11月份规模以上工业增加值", date(2026, 12, 15), output()
        )
        pages[url] = change(pages[url])
        with pytest.raises(ValueError, match="可能要求验证"):
            list(nbs.fetch("nbs_output", NOV, NOV, pages.__getitem__))


def test_survey_one_page_and_revised_overlap_are_point_in_time(tmp_path):
    feeds = select("industry")
    feed = "nbs_pmi"
    feeds = {feed: feeds[feed]}
    now = datetime(2026, 12, 3, 10, tzinfo=storage.LOCAL)
    state = {}
    for day, value in ((now, 49.3), (now + timedelta(days=31), 49.7)):
        pages = {}
        last = NOV if day == now else date(2026, 12, 31)
        article(
            pages,
            f"2026年{last.month}月中国采购经理指数运行情况",
            last,
            survey(last, value),
        )
        client = Mock(side_effect=pages.__getitem__, requests=2, now=day)
        known = pit.china_releases(feeds, day, root=tmp_path)
        result = storage.update(tmp_path, feeds, known, state, day, client)
        assert not result["errors"] and client.call_count == 2
    assert not pit.china_releases(feeds, now - timedelta(seconds=1), root=tmp_path)
    first = pit.china_releases(feeds, now, root=tmp_path)[feed]
    assert len(first) == 13 and len(first["2026-11"]["values"]) == 14
    assert first["2025-11"]["published"] == "2026-11-30"
    assert first["2026-10"]["values"]["pmi"] == 49.3
    assert first["2026-11"]["values"]["pmi_finished_inventory"] == 48
    latest = pit.china_releases(feeds, day, root=tmp_path)[feed]
    assert latest["2026-10"]["values"]["pmi"] == 49.7
    assert latest["2026-10"]["published"] == "2026-12-31"
    assert latest["2026-11"]["seen"] == now.isoformat()


def test_survey_delayed_february_is_not_dated_as_month_end():
    pages = {}
    article(pages, "2026年2月中国采购经理指数运行情况", date(2026, 3, 4), survey(FEB))
    (row,) = nbs.fetch("nbs_pmi", FEB, FEB, pages.__getitem__)
    assert row["published"] == "2026-03-04" and row["period"] == "2026-02"
    assert nbs._issue("2026年全国规模以上工业企业利润增长1%") == (
        "nbs_profit",
        date(2026, 12, 31),
    )


@pytest.mark.parametrize(
    "phrase, expected",
    [
        ("由上月下降1.5%转为增长20.4%", 20.4),
        ("由上月增长2.8%转为下降1.5%", -1.5),
        ("由负转正，增长4.9%", 4.9),
        ("由正转负，同比下降1.6%", -1.6),
        ("由上月增长2%转为持平", 0),
        ("持平", 0),
        ("下降4.3%，降幅比上月收窄1.2个百分点", -4.3),
        ("增长5.1%，增速比上月回落1.2个百分点", 5.1),
        ("降幅较上月收窄0.8个百分点，下降1.1%", -1.1),
        ("由负转正", None),
        ("增速加快2.5个百分点", None),
        ("增速回落2.5个百分点", None),
        ("降幅收窄1.2个百分点", None),
        ("由上月下降1.5%转为正增长", None),
        ("低于上月，汽车制造业增长6.8%", None),
        ("增长约两成", None),
        ("增长2.5个百分点", None),
    ],
)
def test_monthly_profit_takes_only_the_current_signed_rate(phrase, expected):
    text = profit().replace("利润同比下降3.7%", "利润同比" + phrase)
    v = nbs._profit(text, OCT)
    assert v.get("profit_yoy") == expected
    assert v["profit_ytd_yoy"] == 5.3 and v["profit_39_ytd"] == 10
    assert storage.missing_fields(FEEDS["nbs_profit"], "2026-10", v) == (
        ["profit_25_ytd_yoy", "profit_yoy"]
        if expected is None
        else ["profit_25_ytd_yoy"]
    )


def test_annual_profit_comparisons_and_unknown_change():
    body = (
        profit(12, True)
        .replace("同比提高", "比上年提高")
        .replace("同比持平", "比上年末上升0.3个百分点")
        .replace("同比下降1.9%", "比上年末下降1.9%")
        .replace("，增长4.5%", "，比上年增长4.5%")
        .replace("同比减少", "比上年末减少")
        .replace("同比增加", "比上年增加")
    )
    v = nbs._profit(body, date(2026, 12, 31))
    assert v["profit_margin_yoy_change"] == 0.23 and v["debt_ratio_yoy_change"] == 0.3
    assert v["receivables_yoy"] == -1.9 and v["finished_inventory_yoy"] == 4.5
    assert (
        v["receivable_days_yoy_change"] == 1.4
        and v["inventory_days_yoy_change"] == -0.2
    )
    assert v["profit_yoy"] == -3.7
    partial = nbs._profit(
        body.replace("比上年提高0.23个百分点", "比上年略有提高"), date(2026, 12, 31)
    )
    assert (
        partial.pop("profit_margin") == 5.2
        and "profit_margin_yoy_change" not in partial
    )
    assert len(partial) == len(v) - 2


def test_missing_rows_and_cells_keep_independent_readings():
    page = (
        output()
        .replace("焦炭", "新产品")
        .replace("规模以上工业发电量", "发电量")
        .replace(">24<", ">…<")
    )
    v = nbs._output(page, NOV)
    assert v["power_generation"] == 30 and v["primary_aluminium_yoy"] == -2
    assert storage.missing_fields(FEEDS["nbs_output"], "2026-11", v) == [
        "coke",
        "coke_yoy",
        "coke_ytd",
        "coke_ytd_yoy",
        "primary_aluminium",
    ]
    v = nbs._capacity(capacity().replace("医药制造业", "新行业"), date(2026, 9, 30))
    assert v["capacity"] == 70 and "capacity_27" not in v and len(v) == 36
    v = nbs._profit(profit().replace("其他采矿业", "新行业"), OCT)
    assert v["profit_mining_ytd"] == 70
    assert storage.missing_fields(FEEDS["nbs_profit"], "2026-10", v) == [
        "profit_12_ytd",
        "profit_12_ytd_yoy",
        "profit_25_ytd_yoy",
    ]


def test_survey_uses_labels_and_requires_only_six_series():
    page = survey().replace("从业人员", "其他项目")
    v = nbs._pmi(page, NOV)[NOV]
    assert len(v) == 13 and "pmi_employment" not in v
    assert v["pmi_finished_inventory"] == 48 and v["pmi_delivery"] == 47
    page = (
        survey()
        .replace("<td><span>从业人员</span></td>", "")
        .replace(
            "<td><span>46</span></td><td><span>47</span></td></tr>",
            "<td><span>47</span></td></tr>",
        )
    )
    assert nbs._pmi(page, NOV)[NOV] == v
    blank = survey().replace(">47<", ">…<")
    with pytest.raises(ValueError):
        nbs._pmi(blank, NOV)  # The ex-factory price is required in the second table.
    with pytest.raises(ValueError):
        nbs._pmi(survey().replace("原材料库存", "生产"), NOV)


def test_full_row_names_ignore_main_bulletin_key_changes(monkeypatch):
    def unexpected(*args):
        pytest.fail("The main bulletin table cannot identify the industry rows")

    monkeypatch.setattr(nbs.nbs, "table_rows", unexpected)
    partial = table(
        "2026年11月份规模以上工业生产主要数据",
        [
            ["指标", "11月", "1-11月"],
            ["绝对量", "同比增长(%)"] * 2,
            ["规模以上工业增加值", "…", 1, "…", 2],
            ["其中：高技术制造业", "…", 3, "…", 4],
            ["汽车制造业", "…", 5, "…", 6],
            ["计算机、通信和其他电子设备制造业", "…", 7, "…", 8],
            ["通信和其他电子设备制造业", "…", 9, "…", 10],
        ],
    )
    assert nbs._output(partial, NOV)["electronics_yoy"] == 7
    assert nbs._profit(profit(), OCT)["profit_39_ytd_yoy"] == 50


def test_one_bad_article_keeps_older_months_and_does_not_rescan_history(
    tmp_path, caplog
):
    pages = {}
    for m in (10, 9, 8):
        body = profit(m)
        if m == 9:
            body = body.replace("营业成本", "未知列")
        article(
            pages,
            f"2026年1—{m}月份全国规模以上工业企业利润",
            date(2026, m + 1, 27),
            body,
            10 - m,
        )
    feed = "nbs_profit"
    feeds = {feed: dict(FEEDS[feed], history=3)}
    state = {}
    now = datetime(2026, 11, 28, tzinfo=storage.LOCAL)
    get = Mock(side_effect=pages.__getitem__, requests=6, now=now)
    storage.update(tmp_path, feeds, {}, state, now, get)
    known = pit.china_releases(feeds, now, root=tmp_path)
    assert set(known[feed]) == {"2026-10", "2026-08"}
    assert "2026-09" in caplog.text and "列顺序" in caplog.text
    assert not state["checks"][feed]["2026-09"]["found"]
    get.reset_mock()
    storage.update(tmp_path, feeds, known, state, now + timedelta(days=1), get)
    get.assert_not_called()


def test_recent_damaged_article_has_backoff_and_explicit_retry(tmp_path, monkeypatch):
    from finqc.ingest.china import web
    from finqc.research import china_macro as cli

    pages = {}
    url = article(
        pages,
        "2026年1—10月份全国规模以上工业企业利润",
        date(2026, 11, 27),
        profit().replace("营业成本", "未知列"),
    )
    calls = []

    def saved(client, url, *args):
        calls.append(url)
        client.requests += 1
        return pages[url]

    monkeypatch.setattr(web.Client, "_download", saved)
    feed = "nbs_profit"
    feeds = {feed: dict(FEEDS[feed], history=1)}
    now = datetime(2026, 11, 27, 12, tzinfo=storage.LOCAL)
    for i in range(3):
        result = cli.refresh(tmp_path, feeds, now + timedelta(days=i))
        assert "2026-10" in result["errors"][feed]
        assert len(calls) == 2
    pages[url] = pages[url].replace("未知列", "营业成本")
    later = now + timedelta(days=2, hours=1)
    result = cli.refresh(tmp_path, feeds, later, retry=True)
    assert not result["errors"] and len(calls) == 4
    assert "2026-10" in pit.china_releases(feeds, later, root=tmp_path)[feed]
    assert not storage.check_state(tmp_path)["failures"]


RELEASES = {
    "nbs_output": ("2026年1—11月份规模以上工业增加值增长3.7%", date(2026, 12, 15), output),
    "nbs_profit": ("2026年1—10月份全国规模以上工业企业利润", date(2026, 11, 27), profit),
    "nbs_capacity": ("2026年三季度全国规模以上工业产能利用率为70%", date(2026, 10, 19), capacity),
    "nbs_pmi": ("2026年11月中国采购经理指数运行情况", NOV, survey),
    "nbs_cpi": ("2026年11月份居民消费价格同比上涨0.6%", date(2026, 12, 9), lambda: cpi()),
}


@pytest.mark.parametrize("feed", RELEASES)
def test_a_release_waits_for_its_printed_time(feed, tmp_path, monkeypatch):
    from finqc.ingest.china import web
    from finqc.research import china_macro as cli

    title, day, body = RELEASES[feed]
    pages, calls = {}, []
    url = article(pages, title, day, body())
    article(pages, "其他稿件", date(2025, 1, 2), "")  # the list ends here

    def saved(client, url, *args):
        calls.append(url)
        client.requests += 1
        return pages[url]

    monkeypatch.setattr(web.Client, "_download", saved)
    feeds = {feed: dict(FEEDS[feed], history=1)}
    due = datetime(day.year, day.month, day.day, 9, 30, tzinfo=storage.LOCAL)

    def stored(root, now):
        calls.clear()
        nbs_property._refused.clear()  # each run is a process of its own
        errors = cli.refresh(root, feeds, now)["errors"]
        return bool(pit.china_releases(feeds, now, root=root).get(feed)), errors

    # Up a minute early it is no release yet, and no fault of the page either.
    early, errors = stored(tmp_path, due - timedelta(minutes=1))
    assert not early and "解析失败" not in str(errors) and not nbs_property._refused
    assert "rejected" not in str(storage.check_state(tmp_path).get("failures"))
    # The next day it is asked for again, although the period has been looked for.
    assert stored(tmp_path, due + timedelta(days=1)) == (True, {})
    assert stored(tmp_path / "on time", due) == (True, {})
    # A time that is none leaves the period out and says so.
    pages[url] = pages[url].replace(" 09:30", " 29:80")
    found, errors = stored(tmp_path / "no time", due + timedelta(hours=3))
    assert not found and "发布时间不成立" in errors[feed] and calls[-1] == url
    assert not nbs_property._refused


@pytest.mark.parametrize("feed", RELEASES)
def test_the_titles_of_a_release_agree(feed):
    title, day, body = RELEASES[feed]
    pages = {}
    page = pages[article(pages, title, day, body())]
    wanted = nbs_property.article(day, nbs._issue, nbs._issue(nbs._text(title)))
    site = "<title>{} - 国家统计局</title>"
    assert wanted(page) and wanted(page + site.format(title)) and wanted(page + site.format("数据"))
    for other in (title.replace("2026", "2025"), RELEASES["nbs_cpi"][0].replace("11", "10")):
        assert not wanted(page + site.format(other)) and not wanted(site.format(other) + page)


def test_combined_update_reuses_the_directory_after_http_cache_eviction(
    tmp_path, monkeypatch
):
    from finqc.ingest.china import web
    from finqc.research import china_macro as cli

    calls = []

    def saved(client, url, *args):
        calls.append(url)
        client.requests += 1
        return "index"

    monkeypatch.setattr(web.Client, "_download", saved)

    def scan(feed, start, end, get):
        assert get(nbs.URL) == "index"
        for i in range(34):
            get(f"{nbs.URL}202610/t20261019_{feed}_{i}.html")
        assert get(nbs.URL + "index_1.html") == "index"
        return []

    now = datetime(2026, 12, 26, tzinfo=storage.LOCAL)
    for i, order in enumerate(
        [("nbs_output", "nbs_property"), ("nbs_property", "nbs_output")]
    ):
        calls.clear()
        feeds = {
            feed: dict(FEEDS["nbs_output"], fetch=scan, history=1) for feed in order
        }
        result = cli.refresh(tmp_path / str(i), feeds, now)
        assert (
            result["requests"] == 70 and len(set(calls)) == 70 and not result["errors"]
        )


def test_industry_pauses_and_stops_with_the_property_releases(
    tmp_path, monkeypatch, pauses
):
    from finqc.ingest.china import web
    from finqc.research import china_macro as cli

    pages = {}
    article(
        pages, "2026年1—10月份全国规模以上工业企业利润", date(2026, 11, 27), profit()
    )
    calls = []

    def saved(client, url, *args):
        calls.append(url)
        client.requests += 1
        if refused:
            raise HTTPError(url, 429, "Too Many Requests", None, None)
        return pages[url]

    monkeypatch.setattr(web.Client, "_download", saved)
    now = datetime(2026, 11, 27, 12, tzinfo=storage.LOCAL)
    feeds = {"nbs_profit": dict(FEEDS["nbs_profit"], history=1)}
    refused = False
    assert not cli.refresh(tmp_path / "open", feeds, now)["errors"]
    # One list page and one article, with a pause after each.
    assert len(calls) == 2 and pauses == [nbs_property.PAUSE] * 2

    # The site turns the property scan away, so industry does not ask again in this run.
    calls.clear()
    refused = True
    feeds = {"nbs_property": FEEDS["nbs_property"]} | feeds
    result = cli.refresh(tmp_path / "refused", feeds, now)
    assert result["errors"].keys() == feeds.keys() and len(calls) == 1


def test_recheck_with_lost_fields_preserves_good_version_and_delays_retry(
    tmp_path, monkeypatch
):
    from finqc.ingest.china import web
    from finqc.research import china_macro as cli

    pages = {}
    url = article(
        pages, "2026年1—10月份全国规模以上工业企业利润", date(2026, 11, 27), profit()
    )

    def saved(client, url, *args):
        client.requests += 1
        return pages[url]

    monkeypatch.setattr(web.Client, "_download", saved)
    feed = "nbs_profit"
    feeds = {feed: dict(FEEDS[feed], history=2)}
    now = datetime(2026, 11, 27, 12, tzinfo=storage.LOCAL)
    good = cli.refresh(tmp_path, {feed: dict(feeds[feed], history=1)}, now)
    assert good["new"] == 104
    pages[url] = pages[url].replace("同比下降3.7%", "同比降幅收窄0.9个百分点")
    check = now + timedelta(days=7)
    result = cli.refresh(tmp_path, feeds, check)
    assert "2026-10" in result["errors"][feed]
    assert (
        pit.china_releases(feeds, check, root=tmp_path)[feed]["2026-10"]["values"][
            "profit_yoy"
        ]
        == -3.7
    )
    assert cli.refresh(tmp_path, feeds, check + timedelta(days=1))["requests"] == 0


HEADLINE = [
    ["居民消费价格", -0.2, 0.6, 0.9],
    ["其中：城市", -0.2, 0.7, 0.9],
    ["农村", -0.1, 0.6, 0.7],
    ["其中：食品", -0.6, -3.7, -1.4],
    ["非食品", -0.1, 1.6, 1.3],
    ["其中：消费品", -0.3, 0.4, 0.9],
    ["服务", -0.1, 1.0, 0.8],
    ["其中：不包括食品和能源", -0.1, 0.8, 1.1],
]
CATEGORIES = [
    ["按类别分", "", "", ""],
    ["一、食品烟酒及在外餐饮", -0.4, -2.1, -0.6],
    ["其中：猪肉", -2.5, -9.0, -12.2],
]


def cpi(m=11, *, rows=None, order=(0, 1, 2), year=2026):
    """A CPI release, with its table twice as the site has it. January has two columns."""
    names = ["环比涨跌幅（%）", "同比涨跌幅（%）", f"1—{m}月同比涨跌幅（%）"]
    order = [i for i in order if m != 1 or i != 2]
    body = [["", *(names[i] for i in order)]]
    body += [[r[0], *(r[1 + i] for i in order)] for r in rows or HEADLINE + CATEGORIES]
    text = f"{m}月份，全国居民消费价格同比上涨0.6%。1—{m}月平均，全国居民消费价格比上年同期上涨0.9%。"
    return text + table(f"{year}年{m}月份居民消费价格主要数据", body) * 2


CORE = {"core_cpi_mom": -0.1, "core_cpi_yoy": 0.8, "core_cpi_ytd_yoy": 1.1}


@pytest.mark.parametrize("m", [1, 2, 11, 12])
def test_core_cpi_of_a_month_is_the_row_of_its_own_release(m):
    pages = {}
    published = date(2026 + m // 12, m % 12 + 1, 9)
    last = storage.month_end(2026, m)
    explained = "国家统计局城市司首席统计师解读"
    article(pages, f"{explained}2026年{m}月份CPI和PPI数据", published, "解读", 0)
    article(pages, f"2026年{m}月份工业生产者出厂价格同比上涨5.3%", published, "出厂", 0)
    title = f"2026年{m}月份居民消费价格同比上涨0.6%"
    url = article(pages, title, published, cpi(m).replace("1—12月同比", "2026年"), 0)
    get = Mock(side_effect=pages.__getitem__, now=datetime(2027, 1, 26, tzinfo=storage.LOCAL))
    (row,) = nbs.fetch("nbs_cpi", last, last, get)
    # January has no figure for the year to date, and is no poorer for it.
    expected = {k: v for k, v in CORE.items() if m != 1 or "ytd" not in k}
    assert row == {
        "period": f"2026-{m:02}",
        "published": published.isoformat(),
        "url": url,
        "values": expected,
    }
    spec = FEEDS["nbs_cpi"]
    assert not storage.missing_fields(spec, row["period"], row["values"])
    storage.validate("nbs_cpi", spec, row, datetime(2027, 1, 26, tzinfo=storage.LOCAL))


@pytest.mark.parametrize("order", [(1, 0, 2), (2, 1, 0), (0, 2, 1)])
def test_core_cpi_columns_go_by_their_header(order):
    assert nbs._core_cpi(cpi(order=order), NOV) == CORE


def test_a_core_row_outside_the_headline_group_is_another_figure():
    again = ["其中：不包括食品和能源", 9.1, 9.2, 9.3]
    assert nbs._core_cpi(cpi(rows=HEADLINE + CATEGORIES + [again]), NOV) == CORE
    # The label stands among the headline rows or not at all.
    with pytest.raises(ValueError, match="读到 0 行"):
        nbs._core_cpi(cpi(rows=HEADLINE[:-1] + CATEGORIES + [again]), NOV)


def _headline(*rows):
    return {"rows": [*rows, *CATEGORIES]}


@pytest.mark.parametrize(
    ("changes", "before", "after", "reason"),
    [
        (_headline(*HEADLINE[:-1]), "", "", "读到 0 行"),
        (_headline(*HEADLINE, HEADLINE[-1]), "", "", "读到 2 行"),
        ({}, "其中：不包括食品和能源", "其中：不包括食品", "读到 0 行"),
        ({}, "按类别分", "分类别", "分组"),
        ({}, "<span>居民消费价格</span>", "<span>总指数</span>", "分组"),
        ({}, "环比涨跌幅（%）", "同比涨跌幅（%）", "列未识别"),  # twice the same
        ({}, "<span>同比涨跌幅（%）", "<span>涨跌幅（%）", "列未识别"),
        ({}, "环比涨跌幅（%）", "环比涨跌幅（百分点）", "列未识别"),
        ({}, "1—11月同比", "1—10月同比", "列未识别"),
        ({}, "1—11月同比", "2026年", "列未识别"),  # only December has the whole year
        ({}, "2026年11月份居民", "2026年10月份居民", "期别不符"),
        ({}, "2026年11月份居民", "2025年11月份居民", "期别不符"),
        ({"order": (0, 1)}, "", "", "列未识别"),  # no year to date, but it is not January
        ({}, "<span>0.8</span>", "<span>…</span>", "非数值"),
    ],
)
def test_an_unknown_cpi_table_leaves_its_whole_period_out(
    tmp_path, monkeypatch, changes, before, after, reason
):
    """The reason is told, and the months before it still come in."""
    from finqc.ingest.china import web
    from finqc.research import china_macro as cli

    pages = {}
    broken = cpi(**changes).replace(before, after) if before else cpi(**changes)
    titles = {11: broken, 10: cpi(10)}
    for m, body in titles.items():
        title = f"2026年{m}月份居民消费价格同比上涨0.6%"
        article(pages, title, date(2026, m + 1, 9), body)

    def saved(client, url, *args):
        client.requests += 1
        return pages[url]

    monkeypatch.setattr(web.Client, "_download", saved)
    feeds = {"nbs_cpi": dict(FEEDS["nbs_cpi"], history=2)}
    now = datetime(2026, 12, 26, tzinfo=storage.LOCAL)
    result = cli.refresh(tmp_path, feeds, now)
    known = pit.china_releases(feeds, now, root=tmp_path)["nbs_cpi"]
    assert {p: r["values"] for p, r in known.items()} == {"2026-10": CORE}
    assert "2026-11" in result["errors"]["nbs_cpi"] and reason in result["errors"]["nbs_cpi"]
    assert result["requests"] == 3 and cli._failed(result) == ["nbs_cpi"]
    # Not asked for again on the days after.
    assert cli.refresh(tmp_path, feeds, now + timedelta(days=1))["requests"] == 0


def test_core_cpi_shares_the_directory_and_the_stop(tmp_path, monkeypatch):
    from finqc.ingest.china import web
    from finqc.research import china_macro as cli

    pages = {}
    article(pages, "2026年1—11月份规模以上工业增加值增长3.7%", date(2026, 12, 15), output())
    title = "2026年11月份居民消费价格同比上涨0.6%"
    url = article(pages, title, date(2026, 12, 9), cpi())
    calls = []

    def saved(client, url, *args):
        calls.append(url)
        client.requests += 1
        return pages[url]

    monkeypatch.setattr(web.Client, "_download", saved)
    now = datetime(2026, 12, 26, tzinfo=storage.LOCAL)
    feeds = {k: dict(FEEDS[k], history=1) for k in ("nbs_output", "nbs_cpi")}
    assert not cli.refresh(tmp_path / "open", feeds, now)["errors"]
    assert len(calls) == 3  # one list page for both

    # A check in the place of the article ends the requests for the groups after it as well.
    calls.clear()
    pages[url] = "请完成验证"
    feeds = dict(reversed(feeds.items()))
    result = cli.refresh(tmp_path / "check", feeds, now)
    assert calls == [nbs.URL, url] and result["errors"].keys() == feeds.keys()
