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
    get = Mock(side_effect=pages.__getitem__)
    assert set(select("industry")) == set(nbs.FEEDS)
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


def test_mobile_conflict_and_directory_failures(caplog):
    with pytest.raises(ValueError, match="重复版本"):
        nbs._output(output() + output().replace("5.5", "6.1"), NOV)
    get = Mock(return_value="验证")
    for feed in nbs.FEEDS:
        with pytest.raises(ValueError, match="目录"):
            list(nbs.fetch(feed, NOV, NOV, get))
    get.assert_called_once()
    for before, after in (
        ("2026/12/15", "2026/12/16"),
        ("2026年11月", "2025年11月"),
        ("ArticleTitle", "OtherTitle"),
        ("PubDate", "OtherDate"),
    ):
        nbs_property._refused.clear()  # each case is a run of its own
        pages = {}
        url = article(
            pages, "2026年11月份规模以上工业增加值", date(2026, 12, 15), output()
        )
        pages[url] = pages[url].replace(before, after)
        assert not list(nbs.fetch("nbs_output", NOV, NOV, pages.__getitem__))
        assert "标题" in caplog.text or "发布日期" in caplog.text
        caplog.clear()
        pages[url] = "验证码"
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
        client = Mock(side_effect=pages.__getitem__, requests=2)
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
    get = Mock(side_effect=pages.__getitem__, requests=6)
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
