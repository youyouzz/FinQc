"""Synthetic PBC financial statistics reports. No network.

Migrated from PersonalAgent `tests/test_macro_pbc.py`.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urljoin

import pytest

from finqc.ingest.china import pbc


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
                其中，对实体经济发放的人民币贷款增加3万亿元；企业债券净融资－25亿元；
                政府债券净融资2万亿元，同比少0.15万亿元；非金融企业境内股票融资310亿元。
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
                "fx_reserves": 3.1,
                "interbank_rate": 1.3,
                "repo_rate": 1.45,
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
        "政府债券净融资200亿元，同比多50亿元。"
        "11月份人民币贷款增加3万亿元。分部门看，住户贷款增加5亿元。"
        "前两个月人民币存款增加200亿元。其中，住户存款增加180亿元。"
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
