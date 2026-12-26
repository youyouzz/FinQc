"""The year-on-year comparison printed right after an item's own amount in a release.

One rule for the central bank and the finance ministry. A figure is taken only when the item, its
amount and the comparison follow each other in one clause, with no other item or amount between.
When the text does compare with a year before in some other way, the item is unread: nothing is
guessed, and a report must not put its own calculation in the place of a printed figure.

`item` is the match of a name with its amount in `text`, so that both sides of it can be read.
"""

from __future__ import annotations

import re
from unicodedata import normalize

#: Shown in the place of a figure that is printed but was not read.
UNREAD = "原文有同比，未能识别"
#: Where an item's name may start, so that 高等教育支出 or 地方政府债券净融资 is not taken for
#: the shorter name inside it.
START = r"(?:(?<![\u4e00-\u9fff])|(?<=其中)|(?<=[和及与]))"
_YEAR = "(?:同比|[比较](?:上年|去年)(?:同期)?|[与和](?:上年|去年)(?:同期)?(?=持平))"
_BASIS = "(?:按?(?:同|可比)口径)"
_SINCE = f"^,?(?:{_BASIS}?{_YEAR}{_BASIS}?|{_BASIS})"
_NUMBER = r"(\d+(?:\.\d+)?)"
#: What may follow. "1.5%左右", "1.5%和3%" or "1.5%、3%" is not one plain figure.
_END = r"(?=[,;。(]|、(?!\d)|$)"
_GROWTH = re.compile(f"{_SINCE}(?:增长{_NUMBER}(%|倍)|下降{_NUMBER}%|持平|零增长){_END}")
_CHANGE = re.compile(
    f"{_SINCE}(?:(多增|少增|多减|少减|多|少){_NUMBER}(万?)亿元|持平|零增长){_END}"
)
#: Any sign of a comparison with a year before, once those with another period are taken out.
_VISIBLE = re.compile(
    "同比|(?:上年|去年)(?![末底])|(?:同|可比)口径|持平|增长|下降|多增|少增|多减|少减"
)
_OTHER = re.compile(
    "(?:环比|[比较与和](?:上[月季]末?|年初|(?:上年|去年)[末底]))"
    "(?:持平|零?增长|下降|[多少][增减])"
)


def _after(text: str, item: re.Match) -> str:
    return normalize("NFKC", text[item.end() :])


def _shared(text: str, item: re.Match) -> bool:
    """Whether the amount before is joined to this one without a comparison of its own. What
    follows may then speak of both, or of their sum."""
    before = normalize("NFKC", text[max(0, item.start() - 200) : item.start()])
    joined = re.search("([^,;。、]*元)[、和及与]$", before)
    return joined is not None and not _VISIBLE.search(_OTHER.sub("", joined[1]))


def growth(text: str, item: re.Match) -> float | None:
    """Announced growth in %, None when it is not certain."""
    match = _GROWTH.match(_after(text, item))
    if not match or _shared(text, item):
        return None
    if match[3]:
        return -float(match[3])
    return float(match[1] or 0) * (100 if match[2] == "倍" else 1)


def difference(text: str, item: re.Match, *, falling: bool = False) -> float | None:
    """Announced difference from a year before in 亿元, None when it is not certain.

    `falling` says that the amount itself is a decrease. There 多 alone can mean a larger fall."""
    match = _CHANGE.match(_after(text, item))
    if not match or _shared(text, item) or (falling and match[1] in ("多", "少")):
        return None
    value = round(float(match[2] or 0) * (10_000 if match[3] else 1), 6)
    return -value if match[1] in ("少增", "多减", "少") else value


def visible(text: str, item: re.Match) -> bool:
    """Whether the text compares with a year before, for this item or for a list it is in.

    Reads on to the end of the clause, across other items, and into the next one when that has a
    comparison but no amount before it: 两项同比分别增长 speaks of the items just named."""
    first, *rest = re.split("[;。]", _OTHER.sub("", _after(text, item)))
    if _VISIBLE.search(first):
        return True
    following = next(filter(None, rest), "")
    found = _VISIBLE.search(following)
    return found is not None and not re.search(
        r"\d万?亿元", following[: found.start()]
    )
