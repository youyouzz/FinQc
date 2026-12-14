"""`cap_tilt_gpv_sn50@1`: in-sector profitability + value tilt on market-cap weights, top 50 frozen.

Plan: `docs/fundamental-loop/directions/D7-行业内盈利价值倾斜.md` (计划, 第 2 节). Pure functions with
no engine dependency. At a rebalance, with w0 the plain `cap_weight@1` weights of the universe:

- the 50 largest stocks (by cap, ties by ID), stocks without a sector label and the Financial
  Services and Real Estate sectors keep w0 exactly;
- every other sector g is a group: its stocks are scored against each other
  (`gp_value_score@1`), m = min(max(1 + k z, 0), 4), and the group's total w0 is shared out in
  proportion to cap * m, so every sector keeps its cap-weight total exactly;
- a stock whose w0 buys less than 1.05 shares at the decision (account equity times w0 below
  1.05 times its unadjusted close) is pinned at w0 and left out of the sharing, so both books
  hold the same cash for it (whole-share rule).

z <= -1/3 gives m = 0: about the worst third (by count) of each group's scorable stocks are cut
out. With k = 0, or in a group where every m is 1, the weights are w0 exactly.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from typing import Any

import numpy as np
import pandas as pd

from finqc.features.tilt_scores import (
    DEFAULT_FINANCIALS_RATIO,
    FINANCIAL_PROXY,
    GP_VALUE_SCORE,
    MIN_SCORED,
    financial_proxy,
    gp_value_score,
)
from finqc.strategies.portfolio import CAP_WEIGHT, WEIGHT_STEP, cap_weights

TILT = "cap_tilt_gpv_sn50@1"
SECTOR_LABEL = "sector_label@1"
DEFAULT_K = 3.0
FLOOR = 0.0
CEILING = 4.0
FROZEN_TOP = 50
NEUTRAL_SECTORS = ("Financial Services", "Real Estate")
WHOLE_SHARE_MARGIN = Decimal("1.05")
TOP = "top50"
UNLABELED = "unlabeled"
NEUTRAL = "neutral"
SCORED = "scored:"  # Prefix of a scored group; the sector name follows.
FROZEN_GROUPS = (TOP, UNLABELED, NEUTRAL)
LOG_COLUMNS = (
    "rank",
    "sector",
    "group",
    "financial",
    "eligible",
    "gpa",
    "bp",
    "g",
    "v",
    "z",
    "m",
    "pinned",
)


@dataclass(frozen=True)
class SectorTiltParams:
    """Slope k >= 0 (3 in the plan; 0 only for the identity check)."""

    k: float = DEFAULT_K

    def __post_init__(self) -> None:
        if not (math.isfinite(self.k) and self.k >= 0):
            raise ValueError("k must be a finite number >= 0")

    def describe(self) -> dict[str, Any]:
        """Run-record fields (`summary.json` params)."""
        return {
            "tilt": TILT,
            "tilt_k": f"{self.k:g}",
            "tilt_floor": f"{FLOOR:g}",
            "tilt_ceiling": f"{CEILING:g}",
            "tilt_frozen_top": str(FROZEN_TOP),
            "tilt_neutral_sectors": list(NEUTRAL_SECTORS),
            "tilt_min_scored": str(MIN_SCORED),
            "tilt_whole_share_margin": str(WHOLE_SHARE_MARGIN),
            "sector_label": SECTOR_LABEL,
            "gp_value_score": GP_VALUE_SCORE,
            "financial_proxy": FINANCIAL_PROXY,
            "financials_ratio": f"{DEFAULT_FINANCIALS_RATIO:g}",
            "weighting_reference": CAP_WEIGHT,
        }


@dataclass(frozen=True)
class SectorTilt:
    """One rebalance: the tilted weights, the plain cap weights w0, the per-stock table
    (`LOG_COLUMNS` plus market_cap, cap_weight, weight) and the exact F8 deviations."""

    weights: dict[str, Decimal]
    reference: dict[str, Decimal]
    table: pd.DataFrame
    max_frozen_diff: Decimal
    max_group_sum_diff: Decimal
    fallback_groups: tuple[str, ...]


def ranked(caps: Mapping[str, float | None]) -> list[str]:
    """Stocks with a positive finite cap, largest first, ties by ID (`cap_weights` order)."""
    return [
        s
        for _, s in sorted(
            (-cap, s)
            for s, cap in caps.items()
            if cap is not None and math.isfinite(cap) and cap > 0
        )
    ]


def group_of(rank: int, sector: str | None) -> str:
    if rank <= FROZEN_TOP:
        return TOP
    if sector is None:
        return UNLABELED
    if sector in NEUTRAL_SECTORS:
        return NEUTRAL
    return SCORED + sector


def _label(value: object) -> str | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    text = str(value).strip()
    return text or None


def unaffordable(
    reference: Mapping[str, Decimal],
    equity: Decimal | None,
    prices: Mapping[str, float | None] | None,
) -> frozenset[str]:
    """Stocks whose plain cap weight buys less than `WHOLE_SHARE_MARGIN` shares at `equity`."""
    if equity is None or prices is None:
        return frozenset()
    out = set()
    for s, w in reference.items():
        price = prices.get(s)
        if price is None or not math.isfinite(price) or price <= 0:
            continue
        if w * equity < WHOLE_SHARE_MARGIN * Decimal(price):
            out.add(s)
    return frozenset(out)


def allocate(
    total: Decimal, sizes: Mapping[str, Decimal], order: list[str]
) -> dict[str, Decimal]:
    """`total` (a multiple of `WEIGHT_STEP`) shared in proportion to `sizes`, on the weight
    step, summing to `total` exactly: shares rounded down, the leftover steps to the largest
    remainders (ties in `order`). Zero sizes get zero."""
    positive = [s for s in order if sizes[s] > 0]
    whole = sum((sizes[s] for s in positive), Decimal(0))
    if whole <= 0:
        raise ValueError("nothing to allocate to")
    exact = {s: total * sizes[s] / whole for s in positive}
    out = {s: Decimal(0) for s in order}
    for s in positive:
        out[s] = exact[s].quantize(WEIGHT_STEP, rounding=ROUND_DOWN)
    left = int((total - sum(out.values(), Decimal(0))) / WEIGHT_STEP)
    if left < 0 or left > len(positive):
        raise ArithmeticError("weight steps do not add up")
    position = {s: i for i, s in enumerate(order)}
    by_remainder = sorted(positive, key=lambda s: (-(exact[s] - out[s]), position[s]))
    for s in by_remainder[:left]:
        out[s] += WEIGHT_STEP
    return out


def sector_tilt_table(
    caps: Mapping[str, float | None],
    items: pd.DataFrame,
    sectors: Mapping[str, object],
    params: SectorTiltParams,
) -> pd.DataFrame:
    """Rank, sector, group, financials flag, scores and multiplier per stock (ranked order)."""
    order = ranked(caps)
    cap = pd.Series({s: float(caps[s] or 0.0) for s in order}, dtype=float)
    rows = items.reindex(order)
    labels = {s: _label(sectors.get(s)) for s in order}
    rank = pd.Series(range(1, len(order) + 1), index=order, dtype=int)
    group = pd.Series(
        [group_of(int(rank[s]), labels[s]) for s in order], index=order, dtype=object
    )
    nan = pd.Series(np.nan, index=order)
    score = pd.DataFrame(
        {
            "eligible": False,
            "gpa": nan,
            "bp": nan,
            "g": nan,
            "v": nan,
            "z": 0.0,
        },
        index=order,
    )
    for name in sorted(set(group)):
        if not name.startswith(SCORED):
            continue
        members = [s for s in order if group[s] == name]
        part = gp_value_score(rows.loc[members], cap.loc[members])
        score.loc[members, list(part.columns)] = part
    z = score["z"].astype(float)
    m = (1 + params.k * z).clip(lower=FLOOR, upper=CEILING)
    m = m.where(group.str.startswith(SCORED), 1.0)
    return pd.DataFrame(
        {
            "rank": rank,
            "sector": pd.Series(labels, dtype=object),
            "group": group,
            "financial": financial_proxy(rows),
            "eligible": score["eligible"].astype(bool),
            "gpa": score["gpa"].astype(float),
            "bp": score["bp"].astype(float),
            "g": score["g"].astype(float),
            "v": score["v"].astype(float),
            "z": z,
            "m": m.astype(float),
            "pinned": False,
        },
        index=order,
    )


def sector_tilted_weights(
    caps: Mapping[str, float | None],
    items: pd.DataFrame,
    sectors: Mapping[str, object],
    params: SectorTiltParams,
    invested: Decimal,
    equity: Decimal | None = None,
    prices: Mapping[str, float | None] | None = None,
) -> SectorTilt:
    """`cap_tilt_gpv_sn50@1` weights of the stocks in `caps`.

    `items`: statement items known at the decision (`FundamentalTable.at`); `sectors`: today's
    sector label per stock (`pit.us_sector_labels`); `equity` and `prices` (account equity and
    unadjusted closes at the decision) feed the whole-share rule, which is off without them.
    """
    order = ranked(caps)
    reference = cap_weights({s: caps[s] for s in order}, invested)
    w0 = {s: reference.get(s, Decimal(0)) for s in order}
    table = sector_tilt_table(caps, items, sectors, params)
    pinned = unaffordable(reference, equity, prices)
    table["pinned"] = [s in pinned for s in order]
    groups: dict[str, str] = {
        s: str(g) for s, g in zip(order, table["group"], strict=True)
    }
    mult: dict[str, float] = {
        s: float(m) for s, m in zip(order, table["m"], strict=True)
    }
    size_of = {s: float(caps[s] or 0.0) for s in order}
    weights = dict(w0)
    fallback: list[str] = []
    for name in sorted(set(groups.values())):
        if not name.startswith(SCORED):
            continue
        free = [s for s in order if groups[s] == name and s not in pinned]
        if not free or all(mult[s] == 1.0 for s in free):
            continue
        rest = sum((w0[s] for s in free), Decimal(0))
        sizes = {s: Decimal(size_of[s]) * Decimal(mult[s]) for s in free}
        if rest <= 0 or sum(sizes.values(), Decimal(0)) <= 0:
            fallback.append(name)
            continue
        weights.update(allocate(rest, sizes, free))
    frozen = [s for s in order if groups[s] in FROZEN_GROUPS or s in pinned]
    max_frozen = max((abs(weights[s] - w0[s]) for s in frozen), default=Decimal(0))
    max_sum = Decimal(0)
    for name in set(groups.values()):
        members = [s for s in order if groups[s] == name]
        diff = abs(
            sum((weights[s] for s in members), Decimal(0))
            - sum((w0[s] for s in members), Decimal(0))
        )
        max_sum = max(max_sum, diff)
    table["market_cap"] = [size_of[s] for s in order]
    table["cap_weight"] = [float(w0[s]) for s in order]
    table["weight"] = [float(weights[s]) for s in order]
    return SectorTilt(
        weights={s: weights[s] for s in order if weights[s] > 0},
        reference=reference,
        table=table,
        max_frozen_diff=max_frozen,
        max_group_sum_diff=max_sum,
        fallback_groups=tuple(fallback),
    )
