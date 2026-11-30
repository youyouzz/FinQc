"""Cross-sectional price momentum: as-of market caps and adjusted closes -> target weights.

Pure functions with no engine dependency. The classic 12-1 setup: rank the largest stocks by
their return from 252 sessions ago to 21 sessions ago (skipping the most recent month, which
tends to reverse), hold the top names equally weighted, and rebalance once a month.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from math import isfinite

from finqc.strategies.portfolio import (
    WEIGHT_STEP,
    drop_untraded,
    equal_weight_top,
    is_rebalance,
    select_universe,
)

__all__ = [
    "WEIGHT_STEP",
    "MomentumParams",
    "drop_untraded",
    "is_rebalance",
    "momentum_score",
    "momentum_weights",
    "select_universe",
]


@dataclass(frozen=True)
class MomentumParams:
    universe_size: int = 500  # Rank only the largest N eligible stocks by market cap.
    holdings: int = 50
    lookback: int = 252  # Sessions from the start of the formation window to today.
    skip: int = 21  # Most recent sessions excluded from the formation window.
    invested: Decimal = Decimal("0.98")  # Total target weight; the rest stays in cash.

    def __post_init__(self) -> None:
        if not 0 < self.holdings <= self.universe_size:
            raise ValueError("holdings must be positive and at most universe_size")
        if not 0 <= self.skip < self.lookback:
            raise ValueError("skip must be nonnegative and shorter than lookback")
        if not 0 < self.invested <= 1:
            raise ValueError("invested must be in (0, 1]")

    @property
    def window(self) -> int:
        """Closes needed per stock: today plus `lookback` sessions back."""
        return self.lookback + 1


def momentum_score(
    closes: Sequence[float | None], params: MomentumParams
) -> float | None:
    """Formation-window return, or None when the stock lacks a usable price history.

    `closes` holds the trailing `params.window` adjusted closes ending today, with missing
    sessions kept as None. The stock must also have a close today, so a halted or delisted
    stock is never bought.
    """
    if len(closes) != params.window:
        return None
    start, end, today = closes[0], closes[-1 - params.skip], closes[-1]
    if start is None or end is None or today is None or start <= 0 or end <= 0:
        return None
    score = end / start - 1
    return score if isfinite(score) else None


def momentum_weights(
    closes: Mapping[str, Sequence[float | None]], params: MomentumParams
) -> dict[str, Decimal]:
    """Equal weights on the `holdings` highest-scoring stocks, ties broken by ID."""
    scores = {
        symbol: score
        for symbol, history in closes.items()
        if (score := momentum_score(history, params)) is not None
    }
    return equal_weight_top(scores, params.holdings, params.invested)
