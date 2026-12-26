"""The announced change of an item is the printed one or missing, never another number.

Wordings are combined rather than listed, and checked down to the cell a reader sees."""

from __future__ import annotations

import re
from datetime import date, datetime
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

FLOWS = {
    "tsf_flow": "社会融资规模增量累计为",
    "real_rmb_loans": "对实体经济发放的人民币贷款增加",
    "corp_bond_net": "企业债券净融资",
    "gov_bond_net": "政府债券净融资",
    "equity": "非金融企业境内股票融资",
}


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


def _cell(feed: str, key: str, now: dict, before: dict) -> str | None:
    """The change column of one item, with last year's amount there to be misused."""
    body = cr.section(feed, FEEDS[feed], {"2026-11": now, "2025-11": before}, "2026-12-26")
    name = FEEDS[feed]["fields"][key][0]
    match = re.search(rf"^\|{re.escape(name)}（[^|]*\|[^|]*\|[^|]*\|(.*)\|$", body, re.MULTILINE)
    return match and match[1]


def _money(first: str, second: str = "") -> tuple[dict, list[str]]:
    """A PBC release with one passage in place of an item. `first` replaces the total's own."""
    total = first or "社会融资规模增量累计为30.21万亿元，比上年同期少3.18万亿元"
    text = (
        f"(M2)余额100万亿元。2026年前十一个月{total}。其中，委托贷款增加1875亿元，"
        f"同比多增777亿元；{second or '信托贷款减少1950亿元，同比多减4953亿元'}；"
        "未贴现的银行承兑汇票减少759亿元，同比多减2364亿元。"
    )
    unread: list[str] = []
    return pbc._values(pbc._Page(text), DAY, unread), unread


def _shown(key: str, phrase: str) -> tuple[str | None, str]:
    values, unread = _money(phrase, "") if key == "tsf_flow" else _money("", phrase)
    now = _row(values, unread)
    before = _row({f"{k}_ytd": 1.5 for k in FLOWS}, [], "2025-11")
    rows: dict = {}
    macro_watch._official({"pbc_money": {"2026-11": now, "2025-11": before}}, NOW, rows)
    row = rows.get(f"cn:pbc_money.{key}_ytd")
    watch = review.comparison(row) if row and "value" in row else ""
    return _cell("pbc_money", f"{key}_ytd", now, before), watch


def _amounts():
    for verb, unit in product(SIGNS, UNITS):
        number = "3.45" if unit == "万亿元" else "345"
        yield verb + number + unit, SIGNS[verb] * (34_500 if unit == "万亿元" else 345)
    for verb in FLAT:
        yield verb, 0.0


@pytest.mark.parametrize("joint", JOINTS)
@pytest.mark.parametrize("key", FLOWS)
def test_a_credit_change_is_the_printed_one_or_missing(key, joint) -> None:
    read = 0
    for since, (words, value) in product(SINCE, _amounts()):
        cell, watch = _shown(key, f"{FLOWS[key]}2.5万亿元{joint}{since}{words}")
        right = cr.credit_change(value)
        # A total ends with its sentence, and then the whole passage stays unread.
        cut = key == "tsf_flow" and joint == "。"
        assert cell in ((None,) if cut else (f"{right}（公布）", UNREAD)), (since, words, cell)
        assert watch in (f"公报同比增减 {right}", UNREAD, ""), (since, words, watch)
        read += cell == f"{right}（公布）"
    assert read == (len(SINCE) * 10 if joint in ("，", "") else 0)


@pytest.mark.parametrize("joint", JOINTS)
@pytest.mark.parametrize("key", [k for k in FLOWS if k != "tsf_flow"])
def test_the_next_items_credit_change_is_never_taken(key, joint) -> None:
    after = "对实体经济发放的外币贷款折合人民币增加2589亿元，"
    for since, (words, _) in product(SINCE, _amounts()):
        cell, watch = _shown(key, f"{FLOWS[key]}2.5万亿元{joint}{after}{since}{words}")
        apart = joint in ("；", "。")
        own = {"+1.00 万亿元（自算）"} if apart else {UNREAD}
        assert cell in own, (since, words, cell)
        assert watch in ("", "缺公布的同比增减" if apart else UNREAD), (since, words, watch)


@pytest.mark.parametrize("joint", JOINTS)
@pytest.mark.parametrize("key", [k for k in FLOWS if k != "tsf_flow"])
def test_a_credit_change_after_a_joined_item_stays_with_its_own(key, joint) -> None:
    before = "对实体经济发放的外币贷款折合人民币增加2589亿元"
    for since, (words, value) in product(SINCE, _amounts()):
        cell, _ = _shown(key, f"{before}{joint}{FLOWS[key]}2.5万亿元，{since}{words}")
        # Without any mark the name is part of a longer one. The passage ends with its sentence.
        kept = joint not in ("", "。")
        right = {f"{cr.credit_change(value)}（公布）", UNREAD} if kept else {None}
        assert cell in right, (since, words, cell)


def _budget(phrase: str) -> tuple[dict, list[str]]:
    text = (
        "1-11月，全国一般公共预算收入90亿元，税收收入80亿元。"
        "1-11月，全国一般公共预算支出150亿元，同比增长7.7%。主要支出科目情况如下："
        f"1.文化旅游体育与传媒支出3亿元，同比下降4.5%。2.{phrase}。"
        "3.债务付息支出12亿元，同比增长4.2%。"
        "全国政府性基金预算支出30亿元，同比下降3%。其中，教育支出2亿元，同比增长8%。"
    )
    unread: list[str] = []
    return mof._fiscal(text, DAY, unread), unread


def _spending(key: str, phrase: str) -> str | None:
    values, unread = _budget(phrase)
    before = _row(dict.fromkeys(mof.SPENDING_ITEMS, 8.0), [], "2025-11")
    return _cell("mof_fiscal", key, _row(values, unread), before)


def _rates():
    for verb, unit in product(SIGNS, UNITS):
        yield f"{verb}1.2{unit}", None  # an amount is not a growth rate
    for verb in ("增长", "下降"):
        yield f"{verb}1.5%", SIGNS[verb] * 1.5
    for verb in FLAT:
        yield verb, 0.0


@pytest.mark.parametrize("joint", JOINTS)
@pytest.mark.parametrize("key", mof.SPENDING_ITEMS)
def test_spending_growth_is_the_printed_one_or_missing(key, joint) -> None:
    name, read = mof.SPENDING_ITEMS[key], 0
    for amount, since, (words, value) in product(("10亿元", "0.001万亿元"), SINCE, _rates()):
        cell = _spending(key, f"{name}{amount}{joint}{since}{words}")
        right = None if value is None else f"{value:+g}%（公布）"
        # The ministry prints 亿元. An item in another unit is not read at all.
        allowed = (right, UNREAD) if amount == "10亿元" else (None,)
        assert cell in allowed, (amount, since, words, cell)
        read += cell is not None and cell == right
    assert read == (len(SINCE) * 4 if joint in ("，", "") else 0)


@pytest.mark.parametrize("joint", JOINTS)
@pytest.mark.parametrize("key", mof.SPENDING_ITEMS)
def test_the_next_items_growth_is_never_taken(key, joint) -> None:
    name = mof.SPENDING_ITEMS[key]
    for since, (words, value) in product(SINCE, _rates()):
        cell = _spending(key, f"{name}10亿元{joint}其他支出9亿元，{since}{words}")
        own = "+25.00%（自算）" if joint in ("；", "。") else UNREAD
        assert cell == own, (since, words, cell)
        cell = _spending(key, f"其他支出9亿元{joint}{name}10亿元，{since}{words}")
        right = {UNREAD if value is None else f"{value:+g}%（公布）", UNREAD}
        assert cell in (right if joint else {None}), (since, words, cell)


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
        ("，环比增长1.5%", None, False),
        ("，比上年末增长1.5%", None, False),
        ("。其他支出9亿元，同比增长3%", None, False),
        ("", None, False),
    ],
)
def test_only_a_plain_comparison_is_read(after, rate, seen) -> None:
    text = "教育支出10亿元" + after
    item = re.match("教育支出10亿元", text)
    assert comparison.growth(text, item) == rate
    assert comparison.visible(text, item) == seen


def test_a_longer_name_is_another_item() -> None:
    values, _ = _budget("教育支出3.84万亿元，同比增长1.5%，其中高等教育支出3000亿元，同比增长5%")
    assert not {"education", "education_yoy"} & values.keys()
    values, _ = _money("", "地方政府债券净融资2万亿元，同比多9亿元")
    assert not {"gov_bond_net_ytd", "gov_bond_net_yoy_diff"} & values.keys()


def test_more_of_a_falling_amount_is_not_guessed() -> None:
    values, unread = _money("", "对实体经济发放的人民币贷款减少200亿元，同比多90亿元")
    assert "real_rmb_loans_yoy_diff" not in values and unread == ["real_rmb_loans_yoy_diff"]


def _release(words: str) -> dict:
    values, unread = _budget("教育支出10亿元" + words)
    url = "https://gks.mof.gov.cn/tongjishuju/x.htm"
    record = {"period": "2026-11", "published": "2026-12-18", "url": url, "values": values}
    return record | ({"unread": unread} if unread else {})


def test_an_unread_comparison_is_kept_and_named_until_it_is_read(tmp_path) -> None:
    get = type("Get", (), {"requests": 0})()
    spec = dict(FEEDS["mof_fiscal"], history=1)
    feeds = {"mof_fiscal": spec}

    def store(words, when):
        spec["fetch"] = lambda *_: iter([_release(words)])
        known = pit.china_releases(feeds, when, root=tmp_path)
        with storage.lock(tmp_path):
            state = storage.check_state(tmp_path)
            return storage.update(tmp_path, feeds, known, state, when, get, force=True)

    first = store("，同比增长约1.5%", NOW)
    row = pit.china_releases(feeds, NOW, root=tmp_path)["mof_fiscal"]["2026-11"]
    assert not first["errors"] and row["unread"] == ["education_yoy"]
    assert all(isinstance(v, float) for v in row["values"].values())
    assert pit.china_fields(NOW, root=tmp_path)["mof_fiscal"] == spec["fields"].keys()
    result = cli.execute(cli.parse(["status", "--module", "fiscal", "--data-dir", str(tmp_path)]), NOW)
    cover = result["coverage"]["mof_fiscal"]
    assert cover["unread"] == ["education_yoy"] and "education_yoy" not in cover["missing_fields"]
    warning = "\n".join(cr._warnings(result["coverage"], spec["fields"]))
    assert f"{UNREAD}：教育支出累计同比" in warning

    # The same page again is no new edition. One the parser can read is, and is not stale.
    later = NOW.replace(hour=13)
    again = store("，同比增长约1.5%", later)
    assert not again["filled"] and not again["errors"]
    later = NOW.replace(hour=14)
    third = store("，同比增长1.5%", later)
    row = pit.china_releases(feeds, later, root=tmp_path)["mof_fiscal"]["2026-11"]
    assert (third["filled"], third["revised"], third["errors"]) == (1, 0, {})
    assert "unread" not in row and row["values"]["education_yoy"] == 1.5
