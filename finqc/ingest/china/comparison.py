"""Figures printed in the sentences of a release, each with the comparison beside it.

One rule for the central bank and the finance ministry: the right figure or none.

`read` takes the items that have an amount and a comparison of their own. The whole clause must
be the name, one amount and one comparison. A second name, a second amount, a bracket or any
other word leaves both figures unread. `growth` serves balances and totals whose amount is read
elsewhere.

A report may work out a change itself only when the release prints none. So an amount without a
comparison is taken only if no comparison is left over anywhere in the passage. What counts as
one is wide on purpose: a gap that names the release to look at costs little.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from unicodedata import normalize

#: Shown in the place of a figure that is printed but was not taken.
UNREAD = "原文有同比，未能识别"
UNREAD_ITEM = "原文有此项，句式不同，未能识别"
MISMATCH = "公布值与库内上年值不符，未采用，请核对原文"
#: Fields that are left out for a reason of their own.
_WHY = {"core_cpi_yoy": "原文没有一句写明本期月份的核心 CPI 同比，未采用"}

#: Percentage points by which an announced growth may miss the one worked out from the two
#: stored amounts. In the six fiscal releases on file (2025-03 to 2026-11) the total, the central
#: and local parts and the interest of the general budget miss by 0.07 at most, which is rounding.
#: The limit is about seven times that. Two lines of the fund budget with a restated base, in
#: 2025-12, miss by 0.33 and 4.75. The eight items themselves could not be measured, since no two
#: of those releases are a year apart.
GROWTH_GAP = 0.5

NUMBER = r"\d+(?:\.\d+)?"
_YEAR = "(?:同比|[比较](?:上年|去年)(?:同期)?|[与和](?:上年|去年)(?:同期)?(?=持平))"
_BASIS = "(?:按?(?:同|可比)口径)"
_SINCE = f"(?:{_BASIS}?{_YEAR}{_BASIS}?|{_BASIS})"
#: The two printed forms, 同比增长1.5% and 同比多增345亿元.
GROWTH = (
    f"(?P<since>{_SINCE})(?:增长(?P<up>{NUMBER})(?P<times>%|倍)|下降(?P<down>{NUMBER})%"
    "|持平|零增长)"
)
DIFFERENCE = (
    f"(?P<since>{_SINCE})(?:(?P<verb>[多少][增减]?)(?P<by>{NUMBER})(?P<wan>万?)亿元"
    "|持平|零增长)"
)
_LEAD = r"(?:其中,|\d+\.|分中央和地方看,)*"
#: A span of time. The one in the first clause is the release's own, and items have none.
_SPAN = re.compile(r"月|季|半年|全年|年内|以来|累计|截至|\d年")
_WAY = "(?:增长|下降|增加|减少|[多少][增减]?)"
#: Any sign of a comparison, once those with another period are taken out. A flow such as
#: 贷款增加2亿元 is an amount.
_SIGN = (
    r"同比|同期|口径|可比|(?:上|去|前)年(?![末底])|持平|增长|下降|增加|减少"
    r"|[多少高低](?=[增减\d])|\d(?:%|倍)|转[正负增减]|[增降]幅|增速|翻番"
)
_OTHER = re.compile(
    "(?:环比|[比较与和](?:上[月季]末?|年初|(?:上年|去年)[末底]))"
    f"(?:持平|零增长|{_WAY}(?:{NUMBER}(?:%|倍|个百分点|万?亿元))?)"
    f"|(?:增加|减少){NUMBER}万?亿元"
)
#: One item with one amount and at most one comparison. What it compares is its own.
_PLAIN = re.compile(
    rf"{_LEAD}(?:\d{{4}}年)?(?:\d+月份?)?(?:(?!{_SIGN})[^\d,])+(?:增加|减少)?[-−+]?{NUMBER}万?亿元"
    f"(?:,?{_SINCE}(?:{_WAY}{NUMBER}(?:%|倍|万?亿元)|持平|零增长))?"
)


def _compares(text: str) -> bool:
    return re.search(_SIGN, _OTHER.sub("", text)) is not None


def _odd(clause: str) -> bool:
    """Whether a clause in another form may compare. There a year named outright does too."""
    return _compares(clause) or re.search(r"\d{4}年", clause) is not None


def read(
    passage: str, items: Mapping[str, tuple[str, str]], change: str
) -> dict[str, re.Match | str]:
    """Each named item's own clause, or the reason why it was not taken.

    `items` maps a key to the words that betray the item anywhere, and to the pattern of its
    name and amount. An item the passage does not name is left out.

    The passage opens with its total and the span of the release. A span named after that holds
    for all that follows, so none of it is taken, not even when it is the same one again."""
    clauses = [c for c in re.split("[;。:]", normalize("NFKC", passage)) if c]
    left = any(_odd(c) for c in clauses if not _PLAIN.fullmatch(c))
    dated = next((i for i, c in enumerate(clauses) if i and _SPAN.search(c)), len(clauses))
    found: dict[str, re.Match | str] = {}
    for key, (words, own) in items.items():
        named = [c for c in clauses if words in c]
        if not named:
            continue
        match = re.fullmatch(f"{_LEAD}{own}(?:,?{change})?", named[0])
        plain = match and len(named) == 1 and clauses.index(named[0]) < dated
        if match and plain and (match["since"] or not left):
            found[key] = match
        else:
            found[key] = UNREAD if left or any(map(_odd, named)) else UNREAD_ITEM
    return found


def rate(match: re.Match) -> float:
    """The growth in % of a match of `GROWTH`."""
    if match["down"]:
        return -float(match["down"])
    return float(match["up"] or 0) * (100 if match["times"] == "倍" else 1)


def difference(match: re.Match) -> float:
    """The difference in 亿元 of a match of `DIFFERENCE`."""
    value = round(float(match["by"] or 0) * (10_000 if match["wan"] else 1), 6)
    return -value if match["verb"] in ("少增", "多减", "少") else value


def _after(text: str, item: re.Match) -> str:
    return normalize("NFKC", text[item.end() :])


def shared(text: str, item: re.Match) -> bool:
    """Whether the name or the amount is joined to the one before it, without a comparison
    between. Then the figures may speak of both, or of their sum."""
    before = normalize("NFKC", text[max(0, item.start() - 200) : item.start()])
    joined = re.search("([^,;。:、]*)[、和及与]$", before)
    if joined is None:
        return False
    name_only = not re.search(r"\d", joined[1])
    return name_only or (joined[1].endswith("元") and not _compares(joined[1]))


def growth(text: str, item: re.Match) -> float | None:
    """Announced growth in % right after an amount, None when it is not certain."""
    # "1.5%左右", "1.5%和3%" or "1.5%、3%" is not one plain figure.
    match = re.match(rf",?{GROWTH}(?=[,;。(]|、(?!\d)|$)", _after(text, item))
    return rate(match) if match and not shared(text, item) else None


def visible(text: str, item: re.Match) -> bool:
    """Whether the text compares with a year before, for this item or for a list it is in.

    Reads on to the end of the clause, across other items, and into the next one when that has a
    comparison but no amount before it: 两项同比分别增长 speaks of the items just named."""
    first, *rest = re.split("[;。]", _OTHER.sub("", _after(text, item)))
    if re.search(_SIGN, first):
        return True
    following = next(filter(None, rest), "")
    found = re.search(_SIGN, following)
    return found is not None and not re.search(
        r"\d万?亿元", following[: found.start()]
    )


def gap(row: Mapping, *fields: str | None) -> str | None:
    """Why a stored release lacks one of these fields, None when it simply has no such figure."""
    if not set(row.get("mismatch", ())).isdisjoint(fields):
        return MISMATCH
    unread = set(row.get("unread", ())).intersection(fields)
    if not unread:
        return None
    own = next((_WHY[f] for f in fields if f in unread and f in _WHY), None)
    return own or (UNREAD if any("_yoy" in f for f in unread) else UNREAD_ITEM)


def _half_unit(amount: float) -> float:
    """Rounding of a printed amount in 亿元: 0.01万亿元 from one 万亿元 on, else 1亿元."""
    return 50 if abs(amount) >= 10_000 else 0.5


def mismatched(spec: Mapping, values: Mapping, prior: Mapping) -> list[str]:
    """Fields whose announced change does not lead back to last year's stored amount.

    `spec["announced"]` maps a change to its amount. Which of the two is wrong cannot be told,
    or whether last year's was restated, so both are given up."""
    bad = []
    for change, level in spec.get("announced", {}).items():
        if change not in values or level not in values or level not in prior:
            continue
        now, old, printed = values[level], prior[level], values[change]
        if spec["fields"][change][1] == "%":
            right = old > 0 and abs(100 * (now / old - 1) - printed) <= GROWTH_GAP
        else:
            now, old = 10_000 * now, 10_000 * old
            limit = sum(map(_half_unit, (now, old, printed)))
            right = abs(now - old - printed) <= limit + 1e-6
        if not right:
            bad += [level, change]
    return bad
