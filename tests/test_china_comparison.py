"""A figure read from a sentence is the printed one or missing, never another number.

Wordings are combined rather than listed, and checked down to the cells a reader sees. An amount
and the comparison beside it are taken together or not at all."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from itertools import product

import pytest

from finqc.features import macro_watch, pit
from finqc.ingest.china import FEEDS, comparison, mof, pbc, storage
from finqc.research import china_macro as cli
from finqc.research import china_report as cr
from finqc.research import macro_watch as review

NOW = datetime(2026, 12, 26, 12, tzinfo=storage.LOCAL)
DAY = date(2026, 11, 30)
#: Between an amount and its comparison, or between two items.
JOINTS = ("，", "", "；", "、", "和", "，其中", "。")
SINCE = ("同比", "比上年同期", "较上年同期", "同口径", "同比同口径")
UNITS = ("亿元", "万亿元")
SIGNS = {"多增": 1, "少增": -1, "多减": -1, "少减": 1, "增长": 1, "下降": -1}
FLAT = ("持平", "零增长")
UNREAD = comparison.UNREAD
#: What a reader sees of an item that was not taken: no amount either, and the reason.
GAP = ("—", UNREAD)

FLOWS = {
    "tsf_flow": "社会融资规模增量累计为",
    "real_rmb_loans": "对实体经济发放的人民币贷款增加",
    "corp_bond_net": "企业债券净融资",
    "gov_bond_net": "政府债券净融资",
    "equity": "非金融企业境内股票融资",
}
ITEMS = [k for k in FLOWS if k != "tsf_flow"]


def _row(values: dict, unread: list[str], period: str = "2026-11") -> dict:
    row = {
        "id": 1,
        "period": period,
        "published": "2026-12-18",
        "seen": "2026-12-20T09:00:00+08:00",
        "url": "https://www.pbc.gov.cn/x",
        "values": values,
    }
    return row | ({"unread": unread} if unread else {})


def _cells(feed: str, key: str, now: dict, before: dict) -> tuple[str, str] | None:
    """An item's amount and change in the report, with last year's amount there to be misused."""
    body = cr.section(feed, FEEDS[feed], {"2026-11": now, "2025-11": before}, "2026-12-26")
    name = FEEDS[feed]["fields"][key][0]
    match = re.search(rf"^\|{re.escape(name)}（[^|]*\|([^|]*)\|[^|]*\|(.*)\|$", body, re.MULTILINE)
    return match and match.groups()


def _money(first: str, second: str = "") -> tuple[dict, list[str]]:
    """A PBC release with one passage in place of an item. `first` replaces the total's own."""
    total = first or "社会融资规模增量累计为30.21万亿元，比上年同期少3.18万亿元"
    text = (
        f"(M2)余额100万亿元。二、前十一个月增量2026年前十一个月{total}。其中，委托贷款增加1875亿元，"
        f"同比多增777亿元；{second or '信托贷款减少1950亿元，同比多减4953亿元'}；"
        "未贴现的银行承兑汇票减少759亿元，同比多减2364亿元。三、广义货币增长7.1%"
    )
    unread: list[str] = []
    return pbc._values(pbc._Page(text), DAY, unread), unread


def _shown(key: str, phrase: str) -> tuple[tuple[str, str] | None, str]:
    """The cells of the report, and the comparison or the reason in the tracking table."""
    values, unread = _money(phrase, "") if key == "tsf_flow" else _money("", phrase)
    now = _row(values, unread)
    before = _row({f"{k}_ytd": 1.5 for k in FLOWS}, [], "2025-11")
    rows: dict = {}
    macro_watch._official({"pbc_money": {"2026-11": now, "2025-11": before}}, NOW, rows)
    row = rows.get(f"cn:pbc_money.{key}_ytd", {})
    watch = review.comparison(row) if "value" in row else row.get("note", "")
    return _cells("pbc_money", f"{key}_ytd", now, before), watch


def _amounts():
    for verb, unit in product(SIGNS, UNITS):
        number = "3.45" if unit == "万亿元" else "345"
        yield verb + number + unit, SIGNS[verb] * (34_500 if unit == "万亿元" else 345)
    for verb in FLAT:
        yield verb, 0.0


def _announced(words: str, value: float) -> tuple[str, str]:
    """A flow is compared by an amount: 增长345亿元 is not a form of the release."""
    return GAP if words[:2] in ("增长", "下降") else ("2.5", f"{cr.credit_change(value)}（公布）")


@pytest.mark.parametrize("joint", JOINTS)
@pytest.mark.parametrize("key", FLOWS)
def test_a_credit_change_is_the_printed_one_or_missing(key, joint) -> None:
    for since, (words, value) in product(SINCE, _amounts()):
        cells, watch = _shown(key, f"{FLOWS[key]}2.5万亿元{joint}{since}{words}")
        right = _announced(words, value) if joint in ("，", "") else GAP
        assert cells == right, (since, words)
        told = UNREAD if right == GAP else f"公报同比增减 {cr.credit_change(value)}"
        assert watch in ("", told), (since, words)


@pytest.mark.parametrize("joint", JOINTS)
@pytest.mark.parametrize("key", ITEMS)
def test_the_next_items_credit_change_is_never_taken(key, joint) -> None:
    after = "对实体经济发放的外币贷款折合人民币增加2589亿元，"
    for since, (words, _) in product(SINCE, _amounts()):
        cells, watch = _shown(key, f"{FLOWS[key]}2.5万亿元{joint}{after}{since}{words}")
        apart = joint in ("；", "。") and _announced(words, 0) != GAP
        assert cells == (("2.5", "+1.00 万亿元（自算）") if apart else GAP), (since, words)
        assert watch in ("", "缺公布的同比增减" if apart else UNREAD), (since, words)


@pytest.mark.parametrize("joint", JOINTS)
@pytest.mark.parametrize("key", ITEMS)
def test_a_credit_change_after_a_joined_item_stays_with_its_own(key, joint) -> None:
    before = "对实体经济发放的外币贷款折合人民币增加2589亿元"
    for since, (words, value) in product(SINCE, _amounts()):
        cells, _ = _shown(key, f"{before}{joint}{FLOWS[key]}2.5万亿元，{since}{words}")
        assert cells == (_announced(words, value) if joint in ("；", "。") else GAP), (since, words)


def _budget(phrase: str, printed: dict | None = None) -> tuple[dict, list[str]]:
    text = (
        "1-11月，全国一般公共预算收入90亿元，税收收入80亿元。"
        "1-11月，全国一般公共预算支出150亿元，同比增长7.7%。主要支出科目情况如下："
        f"1.文化旅游体育与传媒支出3亿元，同比下降4.5%。2.{phrase}。"
        "3.债务付息支出12亿元，同比增长4.2%。"
        "全国政府性基金预算支出30亿元，同比下降3%。其中，教育支出2亿元，同比增长8%。"
    )
    unread: list[str] = []
    return mof._fiscal(text, DAY, unread, printed), unread


def _spending(key: str, phrase: str) -> tuple[str, str] | None:
    values, unread = _budget(phrase)
    before = _row(dict.fromkeys(mof.SPENDING_ITEMS, 8.0), [], "2025-11")
    return _cells("mof_fiscal", key, _row(values, unread), before)


def _rates():
    for verb, unit in product(SIGNS, UNITS):
        yield f"{verb}1.2{unit}", GAP  # an amount is not a growth rate
    for verb in ("增长", "下降"):
        yield f"{verb}1.5%", ("10", f"{SIGNS[verb] * 1.5:+g}%（公布）")
    for verb in FLAT:
        yield verb, ("10", "+0%（公布）")


@pytest.mark.parametrize("joint", JOINTS)
@pytest.mark.parametrize("key", mof.SPENDING_ITEMS)
def test_spending_growth_is_the_printed_one_or_missing(key, joint) -> None:
    name = mof.SPENDING_ITEMS[key]
    for amount, since, (words, right) in product(("10亿元", "0.001万亿元"), SINCE, _rates()):
        cells = _spending(key, f"{name}{amount}{joint}{since}{words}")
        # The ministry prints 亿元. An item in another unit is not read at all.
        read = amount == "10亿元" and joint in ("，", "")
        assert cells == (right if read else GAP), (amount, since, words)


@pytest.mark.parametrize("joint", JOINTS)
@pytest.mark.parametrize("key", mof.SPENDING_ITEMS)
def test_the_next_items_growth_is_never_taken(key, joint) -> None:
    name, other = mof.SPENDING_ITEMS[key], "文化旅游体育与传媒支出"
    for since, (words, right) in product(SINCE, _rates()):
        apart = joint in ("；", "。") and right != GAP
        cells = _spending(key, f"{name}10亿元{joint}{other}9亿元，{since}{words}")
        assert cells == (("10", "+25.00%（自算）") if apart else GAP), (since, words)
        cells = _spending(key, f"{other}9亿元{joint}{name}10亿元，{since}{words}")
        assert cells == (right if apart else GAP), (since, words)


@pytest.mark.parametrize("joint", ["和", "及", "与", "、", "以及", "，"])
@pytest.mark.parametrize("since", ["同比", "比上年同期", "较去年同期", "按可比口径"])
def test_names_that_share_an_amount_leave_both_items_missing(joint, since) -> None:
    for one, other in (("corp_bond_net", "gov_bond_net"), ("gov_bond_net", "corp_bond_net")):
        first, second = (FLOWS[k].removesuffix("净融资") for k in (one, other))
        for left in (first, first + "净融资"):
            phrase = f"{left}{joint}{second}净融资为15.85万亿元，{since}多4594亿元"
            values, unread = _money("", phrase)
            assert not {f"{one}_ytd", f"{other}_ytd"} & values.keys(), phrase
            assert {f"{k}_{end}" for k in (one, other) for end in ("ytd", "yoy_diff")} <= {*unread}
            assert _shown(one, phrase) == (GAP, _shown(one, phrase)[1])
            assert _shown(other, phrase)[0] == GAP
    for one, other in (("science", "education"), ("education", "science")):
        first, second = mof.SPENDING_ITEMS[one], mof.SPENDING_ITEMS[other]
        for left in (first, first.removesuffix("支出")):
            phrase = f"{left}{joint}{second}20亿元，{since}增长1.5%"
            assert _spending(one, phrase) == _spending(other, phrase) == GAP, phrase


#: A comparison with a year before in words the release does not use today.
WHEN = ["上年同期", "去年同期", "2025年同期", "2025年前十一个月", "2025年"]
OTHER_WORDS = [
    "，较{}少约{}",
    "，较{}增加{}",
    "，比{}减少{}",
    "，相当于{}的{}",
    "，为{}的0.74倍",
    "，为{}的101.5%",
    "，{}为{}",
    "（{}为{}）",
    "。上述项目较{}均有增加",
]


@pytest.mark.parametrize("words", OTHER_WORDS)
def test_a_comparison_in_other_words_is_never_worked_out(words) -> None:
    for when in WHEN:
        tail = words.format(when, "3.95万亿元")
        cells, watch = _shown("real_rmb_loans", f"{FLOWS['real_rmb_loans']}2.5万亿元{tail}")
        assert (cells, watch) == (GAP, UNREAD), tail
        for figure in ("1.5%", "9亿元"):
            tail = words.format(when, figure)
            assert _spending("education", "教育支出10亿元" + tail) == GAP, tail
    for when in WHEN:
        phrase = f"与{when}相比，{FLOWS['real_rmb_loans']}2.5万亿元，少3.95万亿元"
        assert _shown("real_rmb_loans", phrase) == (GAP, UNREAD)
        assert _spending("education", f"与{when}相比，教育支出10亿元，增长1.5%") == GAP
        assert _spending("education", f"与{when}相比：教育支出10亿元") == GAP


@pytest.mark.parametrize(
    "tail",
    [
        "（其中短期贷款1.5万亿元，同比多增900亿元），同比少增3.95万亿元",
        "，其中短期贷款1.5万亿元，同比多增900亿元",
        "，同比由负转正",
        "，增幅由负转正",
        "，上年同期为零",
        "，同比少增3.95万亿元（可比口径少增4万亿元）",
        "，同比少增3.95万亿元，同口径少增4万亿元",
        "，同比少增约3.95万亿元",
        "，同比少增3.95万亿元左右",
        "、1.2万亿元，同比分别少增3.95万亿元、多增2万亿元",
    ],
)
def test_anything_beside_one_amount_and_one_comparison_is_a_gap(tail) -> None:
    assert _shown("real_rmb_loans", f"{FLOWS['real_rmb_loans']}2.5万亿元{tail}") == (GAP, UNREAD)
    tail = tail.replace("万亿元", "亿元").replace("少增3.95亿元", "增长1.5%")
    assert _spending("education", f"教育支出10亿元{tail}") == GAP


def test_full_width_figures_and_line_breaks_read_the_same() -> None:
    phrase = "对实体经济发放的人民币贷款增加２．５ 万亿元\n， 比上 年同期 少增３．９５ 万亿元"
    assert _shown("real_rmb_loans", phrase)[0] == ("2.5", "-3.95 万亿元（公布）")
    assert _spending("education", "教育支出１０亿元，同比增长１．５％") == ("10", "+1.5%（公布）")


#: The same span as the release, an earlier one, and other ways of writing either.
SPANS = (
    "1-11月，", "1—10月，", "1至10月", "前三季度，", "前三季度", "前十个月，", "前三季，", "上半年，",
    "10月份，", "10月当月", "今年以来，", "累计", "截至10月末，", "2026年", "2025年全年，", "其中，1-9月，",
)


@pytest.mark.parametrize("span", SPANS)
def test_an_item_with_a_span_of_its_own_is_a_gap(span) -> None:
    for tail in ("", "，同比增长1.5%", "，同比多增345亿元"):
        # A year named outright may be the one compared with.
        why = UNREAD if tail or re.search(r"\d年", span) else comparison.UNREAD_ITEM
        budget = tail.replace("多增345亿元", "下降1.5%")
        assert _spending("education", f"{span}教育支出2.5亿元{budget}") == ("—", why)
        money = tail.replace("增长1.5%", "少增1.5万亿元")
        for key in ITEMS:
            cells, watch = _shown(key, f"{span}{FLOWS[key]}2.5万亿元{money}")
            assert cells == ("—", why) and watch in ("", why)
    # At the head of a list it holds for the list, not for what was said before.
    first = "企业债券净融资2万亿元，同比多100亿元"
    values, unread = _money("", f"{first}；{span}增减如下：政府债券净融资2.5万亿元")
    assert values["corp_bond_net_ytd"] == 2 and "gov_bond_net_ytd" not in values
    assert unread[0] == "gov_bond_net_ytd"


#: What may stand before an item without a word on its period, and what is not known to.
KNOWN = ("", "其中，", "其中：", "3.")
UNKNOWN = (
    "上期：", "上期数据如下：", "本期：", "上年同期：", "前三季度：", "1至9月份：", "上期", "其中，上期：",
    "以下为上期数据；", "以下为上期数据。", "上期情况如下。其中，", "上期其他项目9亿元；", "其他项目9亿元。",
)


@pytest.mark.parametrize("lead", [*KNOWN, *UNKNOWN])
def test_an_item_is_read_after_the_words_of_the_releases_only(lead) -> None:
    for told in (False, True):
        phrase = f"{lead}教育支出10亿元" + told * "，同比下降8.6%"
        values, unread = _budget(phrase + "。3.科学技术支出5亿元，同比增长2%")
        if lead in KNOWN:
            assert values["education"] == 10 and values["science"] == 5 and not unread
        else:
            # Nor what comes after it, for the words may speak of the whole list.
            assert not {"education", "education_yoy", "science", "science_yoy"} & values.keys()
            assert {"education", "science"} <= {*unread}
        phrase = f"{lead}企业债券净融资2万亿元" + told * "，同比多100亿元"
        values, unread = _money("", phrase + "；政府债券净融资3万亿元，同比多200亿元")
        read = {"corp_bond_net_ytd", "gov_bond_net_ytd"}
        assert read & values.keys() == (read if lead in KNOWN else set()), phrase
        assert read & {*unread} == (set() if lead in KNOWN else read), phrase


def test_spending_items_belong_to_the_span_of_their_total() -> None:
    text = (
        "1-11月，全国一般公共预算收入90亿元，税收收入80亿元。（二）支出情况。{}全国一般公共预算支出150亿元。"
        "主要支出科目情况如下：1.教育支出10亿元，同比增长1.5%。"
    )
    for span, read in (("1-11月，", True), ("", True), ("1-10月，", False), ("上期：", False)):
        unread: list[str] = []
        values = mof._fiscal(text.format(span), DAY, unread)
        assert ("education" in values) == read and ("education" in unread) != read, span


def test_an_item_in_another_form_says_so_without_a_comparison() -> None:
    values, unread = _money("", "政府债券净融资约2.5万亿元")
    assert unread == ["gov_bond_net_ytd"] and "gov_bond_net_ytd" not in values
    assert _shown("gov_bond_net", "政府债券净融资约2.5万亿元") == (
        ("—", comparison.UNREAD_ITEM),
        comparison.UNREAD_ITEM,
    )
    # An item the release leaves out is a plain gap, without a row.
    assert _shown("gov_bond_net", "其他融资2亿元")[0] is None


@pytest.mark.parametrize(
    ("after", "rate", "seen"),
    [
        ("，按可比口径同比增长1.5%。", 1.5, True),
        ("，同比增长1.3倍；", 130, True),
        ("，与上年同期持平（上年为增长2%）", 0, True),
        ("，同比增长1.5%，同口径增长2%", 1.5, True),
        ("，同比增长约1.5%", None, True),
        ("，同比增长1.5%左右", None, True),
        ("，同比基本持平", None, True),
        ("，同比分别增长1.5%和3%", None, True),
        ("、其他支出9亿元；两项同比分别增长1.5%、3%", None, True),
        ("，增长1.5%", None, True),
        ("（上年同期8亿元）", None, True),
        ("，较2025年同期增加1.5%", None, True),
        ("，为2025年的101.5%", None, True),
        ("，环比增长1.5%", None, False),
        ("，比上年末增长1.5%", None, False),
        ("。前十一个月贷款增加2亿元", None, False),
        ("。其他支出9亿元，同比增长3%", None, False),
        ("", None, False),
    ],
)
def test_the_growth_of_a_total_is_plain_or_unread(after, rate, seen) -> None:
    text = "预算支出10亿元" + after
    item = re.search("预算支出10亿元", text)
    assert comparison.growth(text, item) == rate
    assert comparison.visible(text, item) == seen


def test_a_balance_shared_with_another_item_is_not_read() -> None:
    page = "(M2)余额100万亿元，同比增长8%。{}政府债券余额144万亿元，同比增长12%。"
    unread: list[str] = []
    assert pbc._values(pbc._Page(page.format("")), DAY, unread)["gov_bonds"] == 144
    values = pbc._values(pbc._Page(page.format("企业债券和")), DAY, unread)
    assert not {"gov_bonds", "gov_bonds_yoy"} & values.keys() and unread == ["gov_bonds"]


def test_a_longer_name_is_another_item() -> None:
    values, _ = _budget("教育支出3.84万亿元，同比增长1.5%，其中高等教育支出3000亿元，同比增长5%")
    assert not {"education", "education_yoy"} & values.keys()
    values, _ = _money("", "地方政府债券净融资2万亿元，同比多9亿元")
    assert not {"gov_bond_net_ytd", "gov_bond_net_yoy_diff"} & values.keys()


def test_more_of_a_falling_amount_is_not_guessed() -> None:
    values, unread = _money("", "对实体经济发放的人民币贷款减少200亿元，同比多90亿元")
    assert not {"real_rmb_loans_ytd", "real_rmb_loans_yoy_diff"} & values.keys()
    assert unread == ["real_rmb_loans_ytd", "real_rmb_loans_yoy_diff"]


LOANS = (
    "住户贷款减少1.8万亿元，其中，短期贷款减少1.64万亿元，中长期贷款减少1658亿元；"
    "企(事)业单位贷款增加12.8万亿元，其中，短期贷款增加4.6万亿元，中长期贷款增加7.15万亿元，"
    "票据融资增加9366亿元；非银行业金融机构贷款减少1531亿元"
)
DEPOSITS = "住户存款增加10.13万亿元，财政性存款增加3.06万亿元，非银行业金融机构存款增加5.25万亿元"
SECTORS = {
    "household_loans_ytd": -1.8,
    "hh_short_ytd": -1.64,
    "hh_ml_ytd": -0.1658,
    "corp_loans_ytd": 12.8,
    "corp_short_ytd": 4.6,
    "corp_ml_ytd": 7.15,
    "bills_ytd": 0.9366,
    "hh_deposits_ytd": 10.13,
    "nonbank_deposits_ytd": 5.25,
}


@pytest.mark.parametrize(
    ("old", "new", "lost"),
    [
        ("", "", set()),
        ("短期贷款减少1.64万亿元，中长", "短期贷款和中长", {"hh_short_ytd", "hh_ml_ytd"}),
        ("短期贷款减少1.64万亿元，中长", "短期贷款，中长", {"hh_short_ytd", "hh_ml_ytd"}),
        ("减少1658亿元；", "减少1658亿元，", {k for k in SECTORS if "deposits" not in k}),
        ("短期贷款增加4.6万亿元，中长", "短期和中长", {"corp_ml_ytd", "bills_ytd"}),
        ("财政性存款", "单位存款及财政性存款", {"hh_deposits_ytd", "nonbank_deposits_ytd"}),
        ("中长期贷款减少1658", "前三季度中长期贷款减少1658", {"hh_short_ytd", "hh_ml_ytd"}),
        ("短期贷款减少1.64", "上期：短期贷款减少1.64", {"hh_short_ytd", "hh_ml_ytd"}),
        ("财政性存款增加", "上期财政性存款增加", {"hh_deposits_ytd", "nonbank_deposits_ytd"}),
        ("企(事)业单位贷款增加", "以下为上期；企(事)业单位贷款增加", {k for k in SECTORS if k[:4] in ("corp", "bill")}),
        ("中长期贷款减少1658", "前三季度，中长期贷款减少1658", {"hh_short_ytd", "hh_ml_ytd"}),
        ("非银行业金融机构存款增加", "1-9月非银行业金融机构存款增加", {"hh_deposits_ytd", "nonbank_deposits_ytd"}),
        ("住户存款增加10.13", "住户存款和单位存款增加10.13", {"hh_deposits_ytd", "nonbank_deposits_ytd"}),
    ],
)
def test_a_list_of_loans_or_deposits_is_read_whole_or_not(old, new, lost) -> None:
    text = (
        "(M2)余额100万亿元。前十一个月人民币存款增加23.03万亿元。其中，" + DEPOSITS
        + "。前十一个月人民币贷款增加11.64万亿元。分部门看，" + LOANS + "。"
    ).replace(old, new, 1)
    unread: list[str] = []
    values = pbc._values(pbc._Page(text), DAY, unread)
    assert set(unread) == lost
    # One that is not even named in full is missing without a note.
    absent = {"corp_short_ytd"} if "短期和" in new else set()
    assert {k: v for k, v in values.items() if k != "m2"} == {
        k: v for k, v in SECTORS.items() if k not in lost | absent
    }


def _release(words: str, *, year: int = 2026, amount: str = "10", **values) -> dict:
    printed: dict[str, float] = {}
    read, unread = _budget(f"教育支出{amount}亿元" + words, printed)
    url = "https://gks.mof.gov.cn/tongjishuju/x.htm"
    record = {
        "period": f"{year}-11", "published": f"{year}-12-18", "url": url, "values": read | values
    } | ({"printed": printed} if printed else {})
    return record | ({"unread": unread} if unread else {})


def _store(root, feed: str, when: datetime, *records) -> dict:
    get = type("Get", (), {"requests": 0})()
    spec = dict(FEEDS[feed], history=13, fetch=lambda *_: iter(records))
    # Only the periods given: the rest of the calendar is not what is tested.
    known = pit.china_releases([feed], when, root=root)
    with storage.lock(root):
        state = storage.check_state(root)
        return storage.update(root, {feed: spec}, known, state, when, get, force=True)


def _stored(root, feed: str, when: datetime) -> dict:
    return pit.china_releases([feed], when, root=root).get(feed, {})


def test_an_unread_item_is_kept_and_named_until_it_is_read(tmp_path) -> None:
    first = _store(tmp_path, "mof_fiscal", NOW, _release("，同比增长约1.5%"))
    row = _stored(tmp_path, "mof_fiscal", NOW)["2026-11"]
    assert first["errors"] == {"mof_fiscal": f"教育支出（累计） 2026-11：{UNREAD}"}
    assert row["unread"] == ["education", "education_yoy"] and "education" not in row["values"]
    assert all(isinstance(v, float) for v in row["values"].values())
    fields = FEEDS["mof_fiscal"]["fields"]
    assert pit.china_fields(NOW, root=tmp_path)["mof_fiscal"] == fields.keys()
    result = cli.execute(cli.parse(["status", "--module", "fiscal", "--data-dir", str(tmp_path)]), NOW)
    # The error was of that run. What stays is the note on the row, and `status` tells it.
    assert not result["errors"] and list(result["untaken"].values()) == [[first["errors"]["mof_fiscal"]]]
    assert not {"education", "education_yoy"} & {*result["coverage"]["mof_fiscal"]["missing_fields"]}

    # The same page again is no new edition. One the parser can read is, and is not stale.
    later = NOW.replace(hour=13)
    again = _store(tmp_path, "mof_fiscal", later, _release("，同比增长约1.5%"))
    assert not again["filled"] and again["errors"] == first["errors"]
    later = NOW.replace(hour=14)
    third = _store(tmp_path, "mof_fiscal", later, _release("，同比增长1.5%"))
    row = _stored(tmp_path, "mof_fiscal", later)["2026-11"]
    assert (third["filled"], third["revised"], third["errors"]) == (2, 0, {})
    assert "unread" not in row and row["values"]["education_yoy"] == 1.5


def test_an_unread_item_is_no_reason_to_ask_again_every_week() -> None:
    spec = FEEDS["mof_fiscal"]
    known = {
        p: {"values": dict.fromkeys(spec["fields"], 1)} for p, _ in storage.periods(spec, NOW)
    }
    asked = (NOW - timedelta(days=8)).isoformat()
    checks = {p: {"checked": asked, "found": True} for p in known}
    latest = max(known)
    del known[latest]["values"]["education_yoy"]
    known[latest]["unread"] = ["education_yoy"]
    assert not storage.due_ranges(checks, spec, known, NOW)
    del known[latest]["values"]["interest"]
    assert [list(g) for g in storage.due_ranges(checks, spec, known, NOW)] == [[latest]]


def _bonds(phrase: str, period: str = "2026-11") -> dict:
    """企业债券净融资 as a stored release has it, with the digits it was printed with."""
    printed: dict[str, float] = {}
    text = f"{period[:4]}年前十一个月社会融资规模增量累计为30万亿元，同比持平。其中，企业债券净融资{phrase}。"
    values = pbc._flows(text, date(int(period[:4]), 11, 30), [], printed)
    assert printed.keys() <= values.keys() and "corp_bond_net_ytd" in values
    return _row(values, [], period) | {"printed": printed}


def _refused(feed: str, now: dict, prior: dict) -> set[str]:
    rows = [now, prior]
    digits = comparison.coarsest(FEEDS[feed], rows)
    return set(comparison.mismatched(FEEDS[feed], now, prior, digits))


@pytest.mark.parametrize(
    ("phrase", "before", "right"),
    [
        ("10.99万亿元，同比少增3.95万亿元", "14.93万亿元", True),  # as 2026-11 prints it
        ("10.99万亿元，同比少增3.96万亿元", "14.93万亿元", False),
        ("5895亿元，同比多增1691亿元", "4204亿元", True),
        ("5895亿元，同比多增1692亿元", "4204亿元", True),
        ("5895亿元，同比多增1693亿元", "4204亿元", False),
        ("1.07万亿元，同比多增1627亿元", "9123亿元", True),
        ("1.07万亿元，同比多增1629亿元", "9123亿元", False),
        ("15.85万亿元，同比多增4594亿元", "13.15万亿元", False),  # two items in one
        ("-200亿元，同比少700亿元", "500亿元", True),
        ("-200亿元，同比多700亿元", "500亿元", False),
        ("2.5万亿元，同比持平", "2.5万亿元", True),
        ("2.50万亿元，同比持平", "2.52万亿元", False),
        # The digits printed count, not the size of the figure.
        ("149360亿元，同比少增20亿元", "14.93万亿元", False),
        ("10.99万亿元，同比少增39540亿元", "14.93万亿元", False),
        ("10.99万亿元，同比少增39500亿元", "14.93万亿元", True),
        ("109900亿元，同比少增39500亿元", "14.93万亿元", False),
        ("10.9万亿元，同比少增4.0万亿元", "14.93万亿元", True),
        ("10.90万亿元，同比少增4.00万亿元", "14.93万亿元", False),
        # Another direction only as far as rounding explains it.
        ("14.93万亿元，同比少增20亿元", "14.93万亿元", True),
        ("14.94万亿元，同比少增20亿元", "14.93万亿元", False),
    ],
)
def test_a_credit_difference_leads_back_to_last_years_amount(phrase, before, right) -> None:
    now, prior = _bonds(phrase), _bonds(before, "2025-11")
    pair = {"corp_bond_net_ytd", "corp_bond_net_yoy_diff"}
    assert _refused("pbc_money", now, prior) == (set() if right else pair)
    assert not _refused("pbc_money", now, _row({}, [], "2025-11"))
    # Without its change there is nothing to check the amount by.
    alone = _bonds(phrase.partition("，")[0])
    assert _refused("pbc_money", alone, prior) == {"corp_bond_net_ytd"}
    # That was not kept in older versions, so there it says nothing.
    del alone["printed"]
    assert not _refused("pbc_money", alone, prior)


def test_an_amount_stored_without_its_digits_is_as_rough_as_the_roughest() -> None:
    """Rows of older versions. 1.07 stands for 0.01万亿元, so 9,123 is taken to be that rough too."""
    now, prior = _bonds("1.07万亿元，同比多增1629亿元"), _bonds("9123亿元", "2025-11")
    assert _refused("pbc_money", now, prior)
    del prior["printed"]
    assert not _refused("pbc_money", now, prior)
    # No further than that: the two examples of the review are refused either way.
    for phrase in ("149360亿元，同比少增20亿元", "10.99万亿元，同比少增39540亿元"):
        prior = _bonds("14.93万亿元", "2025-11")
        del prior["printed"]
        assert _refused("pbc_money", _bonds(phrase), prior)
    # A round amount is not taken for a rougher print than there is.
    now, prior = _bonds("20万亿元，同比多增1.9万亿元"), _bonds("18万亿元", "2025-11")
    del now["printed"], prior["printed"]
    assert _refused("pbc_money", now, prior)


@pytest.mark.parametrize(
    ("now", "old", "printed", "right"),
    [
        (38_430, 37_862, 1.5, True),
        (38_430, 37_862, 2.0, True),
        (38_430, 37_862, 2.1, False),
        (38_430, 37_862, 0.1, False),  # the growth of the next item
        (47_334, 37_862, 1.2, False),  # two items in one
        (38_430, 0, 1.5, False),
        # Within the limit but the other way, more than rounding explains.
        (37_943, 37_862, -0.2, False),
        (37_863, 37_862, -0.1, False),
        (37_872, 37_862, 0, True),
        (301, 300.8, -0.0, True),
    ],
)
def test_a_spending_growth_leads_back_to_last_years_amount(now, old, printed, right) -> None:
    row = _row({"education": now, "education_yoy": printed}, [])
    prior = _row({"education": old}, [], "2025-11")
    pair = {"education", "education_yoy"}
    assert _refused("mof_fiscal", row, prior) == (set() if right else pair)


def test_a_figure_at_odds_with_the_store_is_a_gap_with_its_reason(tmp_path) -> None:
    """Whatever the parser took. Here the sentence itself has the wrong amount."""
    feed = "mof_fiscal"
    told = (
        f"教育支出（累计） 2026-11：{comparison.MISMATCH}"
        "（公布 +1.5%，本期 10亿元，上年同期 8亿元，自算 +25.00%）"
    )
    before = _release("，同比增长2%", year=2025, amount="8")
    wrong = _release("，同比增长1.5%")
    result = _store(tmp_path, feed, NOW, before, wrong)
    rows = _stored(tmp_path, feed, NOW)
    assert result["errors"] == {feed: told}
    # The figures refused are kept for the check by hand, and listed from the store.
    assert rows["2026-11"]["mismatch"] == {"education": 10, "education_yoy": 1.5}
    assert rows["2025-11"]["printed"] == {"education": 1, "education_yoy": 1}
    assert "printed" not in rows["2026-11"]
    assert not {"education", "education_yoy"} & rows["2026-11"]["values"].keys()
    assert rows["2026-11"]["values"]["fiscal_spending"] == 150
    assert _cells(feed, "education", rows["2026-11"], rows["2025-11"]) == ("—", comparison.MISMATCH)
    status = cli.parse(["status", "--module", "fiscal", "--data-dir", str(tmp_path)])
    shown = cli.execute(status, NOW)
    assert shown["untaken"] == {feed: [told]}
    assert "education" not in shown["coverage"][feed]["missing_fields"]

    # The same page again: told again, stored once.
    later = NOW.replace(hour=13)
    again = _store(tmp_path, feed, later, before, wrong)
    assert again["errors"] == {feed: told} and not again["filled"] + again["revised"]
    assert _stored(tmp_path, feed, later)["2026-11"]["id"] == rows["2026-11"]["id"]
    # The release corrected, the figures come in.
    later = NOW.replace(hour=14)
    right = _release("，同比增长1.5%", amount="8.12")
    assert not _store(tmp_path, feed, later, before, right)["errors"]
    row = _stored(tmp_path, feed, later)["2026-11"]
    assert row["values"]["education"] == 8.12 and "mismatch" not in row


def test_an_amount_without_a_comparison_needs_a_year_without_an_amount(tmp_path) -> None:
    feed = "mof_fiscal"
    alone = _release("")
    assert not _store(tmp_path, feed, NOW, alone)["errors"]
    assert _stored(tmp_path, feed, NOW)["2026-11"]["values"]["education"] == 10

    # Last year's amount comes in, and the release has nothing that could be checked by it.
    later = NOW.replace(hour=13)
    before = _release("，同比增长2%", year=2025, amount="8")
    result = _store(tmp_path, feed, later, before, alone)
    told = (
        f"教育支出（累计） 2026-11：{comparison.UNCHECKED}"
        "（本期 10亿元，上年同期 8亿元，自算 +25.00%）"
    )
    assert "原文未印同比，无法核对" in told and result["errors"] == {feed: told}
    rows = _stored(tmp_path, feed, later)
    assert rows["2026-11"]["mismatch"] == {"education": 10}
    assert "education" not in rows["2026-11"]["values"]
    assert _cells(feed, "education", rows["2026-11"], rows["2025-11"]) == ("—", comparison.UNCHECKED)
    status = cli.parse(["status", "--module", "fiscal", "--data-dir", str(tmp_path)])
    assert cli.execute(status, later)["untaken"] == {feed: [told]}
    # The same pages again: told again, stored once.
    last = NOW.replace(hour=14)
    assert _store(tmp_path, feed, last, before, alone)["errors"] == {feed: told}
    assert _stored(tmp_path, feed, last)["2026-11"]["id"] == rows["2026-11"]["id"]


def test_a_flow_without_a_comparison_is_told_in_the_tracking_table() -> None:
    now = _row({}, []) | {"mismatch": {"corp_bond_net_ytd": 2.5}}
    before = _row({"corp_bond_net_ytd": 1.5}, [], "2025-11")
    assert _cells("pbc_money", "corp_bond_net_ytd", now, before) == ("—", comparison.UNCHECKED)
    now["mismatch"] = {"gov_bond_net_ytd": 2.5}
    rows: dict = {}
    macro_watch._official({"pbc_money": {"2026-11": now, "2025-11": before}}, NOW, rows)
    assert rows["cn:pbc_money.gov_bond_net_ytd"]["note"] == comparison.UNCHECKED


def test_last_years_amount_checks_what_was_stored_before_it(tmp_path) -> None:
    feed = "mof_fiscal"
    assert not _store(tmp_path, feed, NOW, _release("，同比增长1.5%"))["errors"]
    assert _stored(tmp_path, feed, NOW)["2026-11"]["values"]["education"] == 10
    later = NOW.replace(hour=13)
    before = _release("，同比增长2%", year=2025, amount="8")
    result = _store(tmp_path, feed, later, before)
    row = _stored(tmp_path, feed, later)["2026-11"]
    assert comparison.MISMATCH in result["errors"][feed]
    assert row["mismatch"] == {"education": 10, "education_yoy": 1.5}
    assert "education" not in row["values"]
    # As it was known at the time.
    assert _stored(tmp_path, feed, NOW)["2026-11"]["values"]["education"] == 10


def test_a_figure_given_up_is_no_measure_for_the_next_year() -> None:
    spec = FEEDS["mof_fiscal"]
    rows = {
        r["period"]: r
        for r in (
            _release("，同比增长2%", year=2024, amount="8"),
            _release("，同比增长1.5%", year=2025, amount="10"),
            _release("，同比增长1.5%", amount="8.3"),
        )
    }
    updates = dict(rows)
    storage._refuse_mismatches(spec, {}, updates)
    assert {p for p, r in updates.items() if "mismatch" in r} == {"2025-11"}
    assert updates["2026-11"] == rows["2026-11"]


def test_a_release_with_a_gap_is_not_a_failed_download(tmp_path, monkeypatch, capsys) -> None:
    result = {
        "errors": {"mof_fiscal": "gap", "pbc_money": "HTTP 403；gap", "mof_debt": "HTTP 403"},
        "gaps": {"mof_fiscal": "gap", "pbc_money": "gap"},
    }
    monkeypatch.setattr(cli, "refresh", lambda *_, **__: result)
    assert cli.refresh_due(tmp_path) == ["cn_official/mof_debt", "cn_official/pbc_money"]
    monkeypatch.setattr(cli, "execute", lambda *_, **__: result)
    assert cli.main(["update"]) == 1
    result["errors"] = dict(result["gaps"])
    assert cli.main(["update"]) == 0 and "gap" in capsys.readouterr().out
