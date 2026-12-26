"""用合成公报检查财政部口径、目录翻页和日期边界。

Migrated from PersonalAgent `tests/test_macro_mof.py`.
"""

from __future__ import annotations

from datetime import date

import pytest

from finqc.ingest.china import mof


def index(*titles: str) -> str:
    return "var countPage = 2\n" + "".join(
        f'<a href="./report{i}.htm" title="{title}">{title}</a>'
        for i, title in enumerate(titles)
    )


def report(title: str, published: str, body: str) -> str:
    return (
        f'<meta name="ArticleTitle" content="{title}"/>'
        f'<meta name="PubDate" content="{published} 15:00:00"/>{body}'
    )


def test_period_filter_and_pagination() -> None:
    base = "https://gks.mof.gov.cn/tongjishuju/"
    title = "2025年一季度财政收支情况"
    pages = {
        base: index("2025年上半年财政收支情况", "2025年1-4月财政收支情况"),
        base + "index_1.htm": index(title, "2025年1-2月财政收支情况"),
        base + "report0.htm": report(
            title,
            "2025-04-22",
            """
            一季度，全国一般公共预算收入<span>100</span>亿元，全国税收收入80亿元；
            非税收入20亿元。地方一般公共预算本级收入60亿元。国内增值税30亿元。
            证券交易印花税2亿元。出口货物退增值税、消费税3.5亿元。
            全国一般公共预算支出105亿元，债务付息支出4亿元。
            全国政府性基金预算收入21亿元。国有土地使用权出让收入相关支出9亿元。
        """,
        ),
    }
    rows = list(
        mof.fetch("mof_fiscal", date(2025, 3, 31), date(2025, 4, 29), pages.pop)
    )
    assert not pages
    assert rows == [
        {
            "period": "2025-03",
            "published": "2025-04-22",
            "url": base + "report0.htm",
            "values": {
                "fiscal_revenue": 100,
                "tax_revenue": 80,
                "non_tax": 20,
                "local_revenue": 60,
                "vat": 30,
                "securities_stamp_tax": 2,
                "export_rebate": 3.5,
                "fiscal_spending": 105,
                "interest": 4,
                "fund_revenue": 21,
                "land_spending": 9,
            },
        }
    ]


def test_january_gap_and_year_end() -> None:
    day = date(2025, 1, 31)
    page = index("2025年1-2月财政收支情况", "2024年财政收支情况")
    assert list(mof.fetch("mof_fiscal", day, day, lambda _: page)) == []
    assert mof._period("2024年财政收支情况", "财政收支情况") == date(2024, 12, 31)
    assert mof._period("2024年前三季度财政收支情况", "财政收支情况") == date(
        2024, 9, 30
    )
    assert mof._period("2024年1-2月财政收支情况", "财政收支情况") == date(2024, 2, 29)


def test_debt_flows_are_monthly() -> None:
    day = date(2025, 2, 28)
    title = "2025年2月地方政府债券发行和债务余额情况"
    body = """
        2025年2月，全国发行新增债券5亿元。全国发行再融资债券7亿元。合计，全国发行地方政府债券12亿元。
        2025年1-2月，全国发行新增地方政府债券11亿元。全国发行地方政府债券合计24亿元。
        2025年1-2月，地方政府债券到期偿还本金9亿元。2月当月到期偿还本金4亿元。
        2025年1-2月，地方政府债券支付利息3亿元。其中，2月当月地方政府债券支付利息1亿元。
        截至2025年2月末，全国地方政府债务余额100亿。其中，一般债务30亿元，专项债务70亿元。
    """
    pages = iter([index(title), report(title, "2025-03-25", body)])
    (row,) = mof.fetch("mof_debt", day, day, lambda _: next(pages))
    assert row["values"] == {
        "local_debt": 100,
        "general_debt": 30,
        "special_debt": 70,
        "local_new": 5,
        "local_issuance": 12,
        "local_refinancing": 7,
        "local_interest": 1,
        "local_principal": 4,
    }
    with pytest.raises(ValueError):
        mof._debt(body.replace("100亿", "100万元"), day)
    with pytest.raises(ValueError):
        mof._debt(body.replace("12亿元", "12万元"), day)


def test_january_debt_service() -> None:
    values = mof._debt(
        "2025年1月，全国发行新增地方政府债券1亿元。全国发行地方政府债券合计3亿元。"
        "2025年1月，地方政府债券到期偿还本金2亿元。2025年1月，地方政府债券支付利息1亿元。"
        "截至2025年1月末，全国地方政府债务余额99亿元。",
        date(2025, 1, 31),
    )
    assert (values["local_principal"], values["local_interest"]) == (2, 1)


_TITLE = "2025年上半年财政收支情况"
_BODY = (
    "1-6月，全国一般公共预算收入9亿元，全国税收收入7亿元。全国一般公共预算支出10亿元。"
)


@pytest.mark.parametrize(
    "detail",
    [
        report(_TITLE, "2025-06-01", _BODY),
        report("其他标题", "2025-07-01", _BODY),
        report(_TITLE, "2025-07-01", _BODY.replace("1-6月", "1-5月")),
        report(_TITLE, "2025-07-01", _BODY.replace("9亿元", "9万元")),
    ],
)
def test_reject_invalid_release(detail: str) -> None:
    day = date(2025, 6, 30)
    pages = iter([index(_TITLE), detail])
    with pytest.raises(ValueError):
        list(mof.fetch("mof_fiscal", day, day, lambda _: next(pages)))


def test_reject_invalid_index() -> None:
    day = date(2025, 6, 30)
    with pytest.raises(ValueError):
        list(mof.fetch("mof_fiscal", day, day, lambda _: "<html>异常</html>"))


def test_spending_functions_are_general_budget_ytd_and_growth_is_published() -> None:
    text = (
        "1-2月，全国一般公共预算收入9亿元，税收收入8亿元。"
        "1-2月，全国一般公共预算支出15亿元，同比增长1.2%。"
        "教育支出1亿元，同比增长1.5%。科学技术支出2亿元。社会保障和就业支出3亿元，同比零增长。"
        "卫生健康支出4亿元。节能环保支出5亿元。城乡社区支出6亿元。"
        "农林水支出7亿元。交通运输支出8亿元，同比下降5.6%。"
        "1-2月，全国政府性基金预算支出4亿元，同比下降0.3%。"
        "地方政府性基金预算支出2亿元，同比零增长。交通运输支出12亿元，同比增长9%。"
    )
    day = date(2026, 2, 28)
    values = mof._fiscal(text, day)
    assert [values[key] for key in mof.SPENDING_ITEMS] == list(range(1, 9))
    assert values["fiscal_spending_yoy"] == 1.2
    assert values["fund_spending_yoy"] == -0.3
    assert values["local_fund_spending_yoy"] == 0
    assert (values["education_yoy"], values["social_security_yoy"]) == (1.5, 0)
    assert values["transport_yoy"] == -5.6 and "science_yoy" not in values
    # The fund budget's own transport line never stands in.
    cut = mof._fiscal(text.replace("交通运输支出8亿元，同比下降5.6%。", ""), day)
    assert not {"transport", "transport_yoy"} & cut.keys()


def test_annual_spending_growth_uses_full_year_wording() -> None:
    text = (
        "2025年，全国一般公共预算收入90亿元，税收收入80亿元。"
        "全国一般公共预算支出105亿元，比上年增长1%。"
        "全国政府性基金预算支出40亿元，比上年下降5.3%。"
        "地方政府性基金预算支出20亿元，比上年同期增长11.3%。"
    )
    day = date(2025, 12, 31)
    values = mof._fiscal(text, day)
    assert values["fiscal_spending_yoy"] == 1
    assert values["fund_spending_yoy"] == -5.3
    assert values["local_fund_spending_yoy"] == 11.3
    multiple = mof._fiscal(text.replace("增长11.3%", "增长1.3倍"), day)
    assert multiple["local_fund_spending_yoy"] == 130


@pytest.mark.parametrize(("m", "label"), [(1, "新增债券"), (10, "新增地方政府债券")])
def test_debt_monthly_issuance_and_stock_are_distinct_from_ytd_service(
    m, label
) -> None:
    month = f"2026年{m}月"
    span = month if m == 1 else "2026年1-10月"
    body = (
        f"{month}，全国发行{label}50亿元，其中一般债券30亿元、专项债券20亿元。"
        "全国发行再融资债券30亿元，其中一般债券10亿元、专项债券20亿元。"
        "全国发行地方政府债券合计80亿元。"
        f"{month}，地方政府债券平均发行期限15.1年。"
        f"{month}，地方政府债券平均发行利率1.9%。"
        "2026年1-10月，地方政府债券平均发行利率2.5%。"
        f"{span}，地方政府债券到期偿还本金60亿元，其中发行再融资债券偿还本金45亿元、"
        "安排财政资金等偿还本金15亿元。10月当月到期偿还本金5亿元。"
        f"截至{month}末，全国地方政府债务余额100亿元。"
        f"截至{month}末，地方政府债券剩余平均年限8.9年，其中一般债券5年；平均利率2.7%。"
    )
    day = date(2026, m, 31)
    values = mof._debt(body, day)
    assert values["new_special"] == 20
    assert values["issue_rate"] == 1.9 and values["issue_term"] == 15.1
    assert values["stock_rate"] == 2.7 and values["stock_term"] == 8.9
    assert values["principal_refinanced_ytd"] == 45
    assert values["principal_fiscal_ytd"] == 15
    assert values["local_principal"] == (60 if m == 1 else 5)
    assert "issue_rate" not in mof._debt(body.replace("1.9%", "190基点"), day)
    # A figure for two names, a loose one or parts that miss their total leave a gap.
    for old, new, lost in (
        ("利率1.9%", "利率1.9%左右", {"issue_rate"}),
        ("；平均利率2.7%", "；其中一般债券平均利率2.7%", {"stock_rate"}),
        ("30亿元、专项债券20亿元", "和专项债券50亿元", {"new_special"}),
        ("专项债券20亿元", "专项债券23亿元", {"new_special"}),
        ("偿还本金45亿元、", "和", {"principal_refinanced_ytd", "principal_fiscal_ytd"}),
        ("偿还本金15亿元", "偿还本金17亿元", {"principal_refinanced_ytd", "principal_fiscal_ytd"}),
    ):
        assert body.count(old) >= 1
        assert values.keys() - mof._debt(body.replace(old, new, 1), day).keys() == lost, new
