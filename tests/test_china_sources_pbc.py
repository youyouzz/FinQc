"""Synthetic PBC financial statistics reports. No network.

Migrated from PersonalAgent `tests/test_macro_pbc.py`.
"""

from __future__ import annotations

from datetime import date, datetime
from urllib.parse import urljoin

import pytest

from finqc.ingest.china import pbc, storage


def _fetch(pages: dict[str, str], start: date, end: date) -> list:
    urls = {urljoin(pbc.INDEX, path): page for path, page in pages.items()}
    return list(pbc.fetch("pbc_money", start, end, urls.pop))


def test_combined_report_uses_observation_end_and_published_yoy() -> None:
    day = date(2026, 3, 31)
    rows = _fetch(
        {
            "index.html": """
                <a href="later">2026年4月金融统计数据报告</a>
                <a href="q1" title="2026年一季度金融统计数据报告">摘要</a>
                <a href="other">2026年一季度地区社会融资规模增量统计表</a>
                <a href="older">2026年2月金融统计数据报告</a>
                <a tagname="unused">下一页</a>""",
            "q1": """
                <meta content="2026-04-10" name="PubDate">
                <meta name="ArticleTitle" content="2026年一季度金融统计数据报告">
                社会融资规模存量为500万亿元，同比增长7%。
                对实体经济发放的人民币贷款余额为210万亿元，同比增长5%；
                政府债券余额为90万亿元，同比增长10%。
                广义货币（<b>M2</b>）余额&nbsp;300万亿元,同比增长8%。
                狭义货币(M1)余额100万亿元，同比下降0.2%。
                流通中货币(M0)余额15万亿元，同比增长9.5%。
                本外币存款余额360万亿元。月末人民币存款余额350万亿元，同比增长6%。
                月末人民币贷款余额260万亿元，同比增长4%。
                初步统计，2026年一季度社会融资规模增量累计为9万亿元，同比多200亿元。
                其中，对实体经济发放的人民币贷款增加3万亿元，同比少增0.42万亿元；
                企业债券净融资－25亿元，同比少30亿元；
                政府债券净融资2万亿元，同比少0.15万亿元；非金融企业境内股票融资310亿元，同比多12亿元。
                一季度人民币存款增加9万亿元。其中，住户存款增加2万亿元，非银行业金融机构存款减少500亿元。
                一季度人民币贷款增加5万亿元。分部门看，住户贷款减少2500亿元，
                其中，短期贷款减少3000亿元，中长期贷款增加500亿元；
                企（事）业单位贷款增加5万亿元，其中，短期贷款增加1万亿元，
                中长期贷款增加4.1万亿元，票据融资减少1000亿元。
                同业拆借月加权平均利率为1.3%，质押式债券回购月加权平均利率为1.45%。
                国家外汇储备余额为3.1万亿美元。""",
        },
        day,
        day,
    )
    assert rows == [
        {
            "period": "2026-03",
            "published": "2026-04-10",
            "url": urljoin(pbc.INDEX, "q1"),
            "values": {
                "tsf": 500,
                "tsf_yoy": 7,
                "gov_bonds": 90,
                "gov_bonds_yoy": 10,
                "m0": 15,
                "m0_yoy": 9.5,
                "m1": 100,
                "m1_yoy": -0.2,
                "m2": 300,
                "m2_yoy": 8,
                "loans": 260,
                "loans_yoy": 4,
                "deposits": 350,
                "deposits_yoy": 6,
                "household_loans_ytd": -0.25,
                "hh_short_ytd": -0.3,
                "hh_ml_ytd": 0.05,
                "hh_deposits_ytd": 2,
                "nonbank_deposits_ytd": -0.05,
                "corp_loans_ytd": 5,
                "corp_short_ytd": 1,
                "corp_ml_ytd": 4.1,
                "bills_ytd": -0.1,
                "tsf_flow_ytd": 9,
                "real_rmb_loans_ytd": 3,
                "corp_bond_net_ytd": -0.0025,
                "gov_bond_net_ytd": 2,
                "gov_bond_net_yoy_diff": -1500,
                "equity_ytd": 0.031,
                "tsf_flow_yoy_diff": 200,
                "real_rmb_loans_yoy_diff": -4200,
                "corp_bond_net_yoy_diff": -30,
                "equity_yoy_diff": 12,
                "fx_reserves": 3.1,
                "interbank_rate": 1.3,
                "repo_rate": 1.45,
            },
            # What one step in the last printed digit is worth, in the unit of the field.
            "printed": {
                "tsf_flow_ytd": 1,
                "tsf_flow_yoy_diff": 1,
                "real_rmb_loans_ytd": 1,
                "real_rmb_loans_yoy_diff": 100,
                "corp_bond_net_ytd": 0.0001,
                "corp_bond_net_yoy_diff": 1,
                "gov_bond_net_ytd": 1,
                "gov_bond_net_yoy_diff": 100,
                "equity_ytd": 0.0001,
                "equity_yoy_diff": 1,
            },
        }
    ]
    assert set(rows[0]["values"]) == set(pbc.FEEDS["pbc_money"]["fields"])


def test_pagination_and_financial_report_only() -> None:
    rows = _fetch(
        {
            "index.html": '<a href="first">2025年上半年金融统计数据报告</a>'
            '<a tagname="page2.html">下一页</a>',
            "page2.html": '<a href="first">2025年上半年金融统计数据报告</a>'
            '<a href="stock">2025年6月社会融资规模存量统计数据报告</a>'
            '<a href="flow">2025年上半年社会融资规模增量统计数据报告</a>'
            '<a href="second">2025年5月金融统计数据报告</a>'
            '<a tagname="unused">下一页</a>',
            "first": '<meta name="PubDate" content="2025-07-08">(M2)余额320万亿元。'
            "上半年人民币贷款增加10万亿元。分部门看，住户贷款增加1.2万亿元。",
            "second": '<meta name="PubDate" content="2025-06-09">(M2)余额310万亿元。',
        },
        date(2025, 5, 31),
        date(2025, 6, 30),
    )
    assert [r["period"] for r in rows] == ["2025-06", "2025-05"]
    assert [r["published"] for r in rows] == ["2025-07-08", "2025-06-09"]
    assert rows[0]["values"] == {"m2": 320, "household_loans_ytd": 1.2}
    assert rows[1]["values"] == {"m2": 310}


def test_old_m1_and_monthly_loan_change_are_excluded() -> None:
    rows = _fetch(
        {
            "index.html": '<a href="annual">2024年金融统计数据报告</a>',
            "annual": '<meta name="PubDate" content="2025-01-10">(M2)余额300万亿元。'
            "(M1)余额60万亿元，同比下降2%。11月份人民币贷款增加1万亿元。"
            "分部门看，住户贷款增加100亿元。",
        },
        date(2024, 12, 1),
        date(2024, 12, 31),
    )
    assert rows[0]["period"] == "2024-12"
    assert rows[0]["values"] == {"m2": 300}


_Q3 = '<a href="q3">2026年前三季度金融统计数据报告</a>'


def test_unpublished_is_empty() -> None:
    assert _fetch({"index.html": _Q3}, date(2026, 10, 1), date(2026, 10, 31)) == []


def test_unreadable_index_raises() -> None:
    day = date(2026, 9, 30)
    with pytest.raises(ValueError):
        _fetch({"index.html": "访问失败"}, day, day)


@pytest.mark.parametrize(
    "article",
    [
        "",
        '<meta name="PubDate" content="2026-10-12">无正文',
        (
            '<meta name="PubDate" content="2026-10-12">'
            '<meta name="ArticleTitle" content="2026年8月金融统计数据报告">(M2)余额1万亿元'
        ),
    ],
)
def test_bad_article_raises(article: str) -> None:
    day = date(2026, 9, 30)
    with pytest.raises(ValueError):
        _fetch({"index.html": _Q3, "q3": article}, day, day)


def test_link_outside_section_raises() -> None:
    day = date(2026, 9, 30)
    index = _Q3.replace('href="q3"', 'href="https://example.org/q3"')
    with pytest.raises(ValueError):
        _fetch({"index.html": index}, day, day)


def test_only_january_accepts_monthly_flows_as_ytd() -> None:
    page = pbc._Page(
        "(M2)余额100万亿元。初步统计，2026年1月份社会融资规模增量为5050亿元。"
        "其中，对实体经济发放的人民币贷款减少9亿元；企业债券净融资100亿元；"
        "政府债券净融资200亿元，同比多50亿元。二、贷款和存款情况"
        "2025年1月份人民币贷款增加3万亿元。分部门看，住户贷款增加7亿元。"
        "11月份人民币贷款增加3万亿元。分部门看，住户贷款增加5亿元。"
        "2025年前两个月人民币存款增加100亿元。其中，住户存款增加90亿元。"
        "2026年前两个月人民币存款增加200亿元。其中，住户存款增加180亿元。"
    )
    assert pbc._values(page, date(2026, 1, 31)) == {
        "m2": 100,
        "tsf_flow_ytd": 0.505,
        "real_rmb_loans_ytd": -0.0009,
        "corp_bond_net_ytd": 0.01,
        "gov_bond_net_ytd": 0.02,
        "gov_bond_net_yoy_diff": 50,
    }
    assert pbc._values(page, date(2026, 2, 28)) == {"m2": 100, "hh_deposits_ytd": 0.018}
    assert pbc._values(page, date(2026, 11, 30)) == {"m2": 100}


@pytest.mark.parametrize(
    ("loans", "diff"),
    [
        ("增加10.99万亿元,同比少增3.95万亿元", -39500),
        ("增加4.9万亿元,同比多增3178亿元", 3178),
        ("减少200亿元,同比多减1.2万亿元", -12000),
        ("减少200亿元,同比少减90亿元", 90),
        ("增加10.99万亿元", None),
    ],
)
def test_loan_changes_keep_the_announced_sign_and_unit(loans, diff) -> None:
    page = pbc._Page(
        "(M2)余额100万亿元。2026年前十一个月社会融资规模增量累计为30.21万亿元,"
        "比上年同期少3.18万亿元。其中,对实体经济发放的人民币贷款" + loans +
        ";对实体经济发放的外币贷款折合人民币增加2589亿元,同比多增3957亿元;"
        "企业债券净融资3.07万亿元,同比多8286亿元。"
    )
    values = pbc._values(page, date(2026, 11, 30))
    # The next item's change must not fill in for a missing one.
    assert values.get("real_rmb_loans_yoy_diff") == diff
    assert values["tsf_flow_yoy_diff"] == -31800
    assert values["corp_bond_net_yoy_diff"] == 8286


def _credit_table() -> str:
    def row(*columns):
        return "<tr>" + "".join(f"<td>{v}</td>" for v in columns) + "</tr>"

    rows = [
        row("金融机构人民币信贷收支表"),
        row("单位：亿元"),
        row("项目 Item", *(f"2026.{m:02d}" for m in range(1, 13))),
    ]
    for label, value in (
        ("1.住户存款", 50.01),
        ("（1）活期存款", 20),
        ("（2）定期及其他存款", 30),
        ("1.住户贷款", 21),
        ("（1）短期贷款", 7),
        ("消费贷款", 3),
        ("经营贷款", 4),
        ("（2）中长期贷款", 14),
        ("消费贷款", 8),
        ("经营贷款", 6),
        ("2.企（事）业单位贷款", 100),
        ("（1）短期贷款", 50),
    ):
        rows.append(row(label, 2 * int(value), *([""] * 8), value, "", ""))
    return "<table>" + "".join(rows) + "</table>"


def test_household_first_check_waits_until_day_twelve() -> None:
    spec = dict(pbc.FEEDS["pbc_household"], history=1)
    assert not storage.due_ranges({}, spec, {}, datetime(2026, 12, 11))
    assert storage.due_ranges({}, spec, {}, datetime(2026, 12, 12)) == [
        {"2026-11": date(2026, 11, 30)}
    ]


def test_household_directory_scopes_year_table_and_month() -> None:
    from unittest.mock import Mock, call

    tree = """
        <a href='/diaochatongjisi/116219/116319/y/index.html'>2026年统计数据</a>
        <a href='/diaochatongjisi/116219/116319/y/a/index.html'>金融机构信贷收支统计</a>
        <a href='/diaochatongjisi/116219/116319/old/index.html'>2025年统计数据</a>
        <a href='/diaochatongjisi/116219/116319/old/a/index.html'>金融机构信贷收支统计</a>
    """
    path = "/diaochatongjisi/attachDir/2026/11/20261114150300321.htm"
    index = f"""
        <tr><td>存款类金融机构人民币信贷收支表</td></tr>
        <tr><td>金融机构人民币信贷收支表<br>RMB</td><td><a href="{path}">htm</a></td></tr>
    """
    get = Mock(side_effect=[tree, index, _credit_table()])
    (record,) = pbc.fetch("pbc_household", date(2026, 10, 31), date(2026, 12, 31), get)
    assert get.call_args_list == [
        call(pbc._CREDIT_INDEX),
        call(urljoin(pbc._CREDIT_INDEX, "y/a/index.html")),
        call(urljoin(pbc._CREDIT_INDEX, path), encoding="gb18030"),
    ]
    assert record["period"] == "2026-10" and record["published"] == "2026-11-14"
    assert record["values"] == {
        "hh_deposits": 50.01,
        "hh_demand": 20,
        "hh_time_other": 30,
        "hh_loans": 21,
        "hh_short": 7,
        "hh_short_consumer": 3,
        "hh_short_operating": 4,
        "hh_ml": 14,
        "hh_ml_consumer": 8,
        "hh_ml_operating": 6,
    }


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("亿元", "万元"),
        ("2026.10", "2026.1"),
        ("（2）定期及其他存款", "定期存款"),
        (">50.01<", ">50.02<"),
        (">14<", ">15<"),
        (">8<", ">7<"),
        (">3<", "><"),
        ("消费贷款", "经营贷款"),
    ],
)
def test_household_rejects_bad_labels_units_and_totals(old, new) -> None:
    with pytest.raises(ValueError):
        pbc._credit_table(_credit_table().replace(old, new), 2026)
