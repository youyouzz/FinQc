"""Figures printed in the sentences of a release, each with the comparison beside it.

One rule for the central bank and the finance ministry: the right figure or none.

`read` takes the items that have an amount and a comparison of their own. The whole clause must
be a lead-in the releases use, the name, one amount and one comparison. A second name, a second
amount, a bracket or any other word leaves both figures unread, here and in every clause after
it. `growth` serves balances and totals whose amount is read elsewhere.

A report may work out a change itself only when the release prints none. So an amount without a
comparison is taken only if no comparison is left over anywhere in the passage. What counts as
one is wide on purpose: a gap that names the release to look at costs little.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from unicodedata import normalize

#: Shown in the place of a figure that is printed but was not taken.
UNREAD = "原文有同比，未能识别"
UNREAD_ITEM = "原文有此项，句式不同，未能识别"
MISMATCH = "公布值与库内上年值不符，未采用，请核对原文"
UNCHECKED = "原文未印同比，无法核对，未采用"

#: Percentage points by which an announced growth may miss the one worked out from the two
#: stored amounts. To be changed here, and nowhere else, if it turns out to refuse right figures.
#: In the fiscal releases on file the total, the central and local parts and the interest of the
#: general budget miss by 0.07 at most, for the interest of 2026-02, which is rounding. The limit
#: is about seven times that. Two lines of the fund budget with a restated base, in 2025-12, miss
#: by 0.33 and 4.75. The eight items themselves could not be measured, since no two of those
#: releases are a year apart.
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
#: All that stands before a name in the ten releases on file, six of the bank's and four of the
#: ministry's. Anything else may say that the figures are of another period.
_LEAD = r"(?:其中[,:]|\d+\.|分中央和地方看,|主要支出科目情况如下:)*"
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


def _compares(text: str) -> bool:
    return re.search(_SIGN, _OTHER.sub("", text)) is not None


def _odd(clause: str) -> bool:
    """Whether a clause in another form may compare. There a year named outright does too."""
    return _compares(clause) or re.search(r"\d{4}年", clause) is not None


def read(
    passage: str, items: Mapping[str, tuple[str, str]], others: str, change: str
) -> dict[str, re.Match | str]:
    """Each named item's own clause, or the reason why it was not taken.

    `items` maps a key to the words that betray the item anywhere, and to the pattern of its
    name and amount. `others` is the pattern of the items the release lists among them. An item
    the passage does not name is left out.

    The passage opens with its total and the span of the release. It is read for as long as
    every clause is one of these items in its full form. The first other clause ends that, for
    what it says may hold for all that follows: 上期数据如下, or a span of time."""
    clauses = [c for c in re.split("[;。]", normalize("NFKC", passage)) if c]
    forms = {key: own for key, (_, own) in items.items()} | {"": others}
    matches = [
        {
            key: match
            for key, form in forms.items()
            if (match := re.fullmatch(f"{_LEAD}{form}(?:,?{change})?", clause))
        }
        for clause in clauses
    ]
    end = next((i for i, match in enumerate(matches) if not match), len(clauses))
    left = any(_odd(c) for c, match in zip(clauses, matches, strict=True) if not match)
    found: dict[str, re.Match | str] = {}
    for key, (words, _) in items.items():
        named = [i for i, clause in enumerate(clauses) if words in clause]
        if not named:
            continue
        match = matches[named[0]].get(key)
        if match and len(named) == 1 and named[0] < end and (match["since"] or not left):
            found[key] = match
        else:
            odd = left or any(_odd(clauses[i]) for i in named)
            found[key] = UNREAD if odd else UNREAD_ITEM
    return found


def last_digit(number: str, factor: float = 1) -> float:
    """What one step in the last printed digit is worth: 100 亿元 in 3.95万亿元."""
    return factor * 10 ** -len(number.partition(".")[2])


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
    """Why a stored release lacks one of these fields, None when it simply has no such figure.

    Ask with an amount and its change: an amount refused by itself had none beside it."""
    if refused := set(row.get("mismatch", ())).intersection(fields):
        return MISMATCH if any("_yoy" in f for f in refused) else UNCHECKED
    unread = set(row.get("unread", ())).intersection(fields)
    return (UNREAD if any("_yoy" in f for f in unread) else UNREAD_ITEM) if unread else None


def _apparent(value: float, unit: str, change: bool) -> float:
    """The last digit of a stored figure whose print is not known, from the figure alone.

    The central bank prints 0.01万亿元 or whole 亿元, so 14.93 counts as the former and 0.5895 as
    the latter, and a difference of 39,500 亿元 as 3.95万亿元. A growth has one decimal."""
    if change and unit == "亿元" and abs(value) >= 10_000 and value % 100 == 0:
        return 100
    places = len(f"{value:.8f}".rstrip("0").partition(".")[2])
    return 10.0 ** -max(places, {"万亿元": 2, "%": 1}.get(unit, 0))


def coarsest(spec: Mapping, rows: Iterable[Mapping]) -> dict[str, float]:
    """The coarsest last digit each compared field has had in the store.

    An approximation, for releases stored before `printed` was kept with them: a figure is taken
    for as rough as the roughest one of its field, so more passes than the print would allow."""
    result: dict[str, float] = {}
    pairs = spec.get("announced", {})
    for field in {*pairs, *pairs.values()}:
        unit = spec["fields"][field][1]
        steps = [
            row.get("printed", {}).get(field) or _apparent(row["values"][field], unit, field in pairs)
            for row in rows
            if field in row["values"]
        ]
        result[field] = max(steps, default=0.0)
    return result


def _computed(spec: Mapping, change: str, now: float, old: float) -> float | None:
    """The change of an amount in the unit its announced change has."""
    if spec["fields"][change][1] != "%":
        return 10_000 * (now - old)
    return 100 * (now / old - 1) if old > 0 else None


def mismatched(
    spec: Mapping, row: Mapping, prior: Mapping, digits: Mapping[str, float]
) -> dict[str, float]:
    """The figures of a release whose announced change does not lead back to last year's amount,
    and the amounts it prints without any change to check them by.

    `spec["announced"]` maps a change to its amount. Which of the two is wrong cannot be told,
    or whether last year's was restated, so both are given up. A difference may be off by the
    rounding of the three figures, as printed or else as in `digits`. A growth may be off by
    `GROWTH_GAP`, but point the other way only as far as rounding explains it."""

    def half(release: Mapping, field: str) -> float:
        return release.get("printed", {}).get(field, digits[field]) / 2

    bad: dict[str, float] = {}
    values, before = row["values"], prior.get("values", {})
    for change, level in spec.get("announced", {}).items():
        if level not in values or level not in before:
            continue
        if change not in values:
            # A release stored before `printed` was kept may have had one that was not read then.
            if level in row.get("printed", {}):
                bad[level] = values[level]
            continue
        now, old, told = values[level], before[level], values[change]
        own = _computed(spec, change, now, old)
        if own is None:
            right = False
        elif spec["fields"][change][1] == "%":
            rounding = 100 * (half(row, level) + half(prior, level) * now / old) / old
            opposite = own * told < 0 and abs(own - told) > rounding + half(row, change) + 1e-6
            right = abs(own - told) <= GROWTH_GAP and not opposite
        else:
            rounding = 10_000 * (half(row, level) + half(prior, level)) + half(row, change)
            right = abs(own - told) <= rounding + 1e-6
        if not right:
            bad |= {level: now, change: told}
    return bad


def sides(spec: Mapping, change: str, row: Mapping, prior: Mapping) -> str:
    """The figures that did not agree: the announced change, if any, and the one worked out."""
    level = spec["announced"][change]
    now, told = (row["mismatch"].get(f) for f in (level, change))
    unit, scale = spec["fields"][change][1], spec["fields"][level][1]
    text = "" if told is None else f"公布 {told:+,.10g}{unit}，"
    text += f"本期 {now:,.10g}{scale}"
    old = prior.get("values", {}).get(level)
    if old is None:
        return text + "，库内现无上年同期值"
    own = _computed(spec, change, now, old)
    worked = "不能自算" if own is None else f"自算 {own:+,.2f}{unit}"
    return f"{text}，上年同期 {old:,.10g}{scale}，{worked}"
