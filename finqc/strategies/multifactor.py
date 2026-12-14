"""Multi-factor stock selection: as-of market caps and adjusted closes -> target weights.

Pure functions with no engine dependency. At each monthly rebalance: take the largest stocks by
market cap, compute the price factors from the trailing closes they need (`finqc.features.stock`),
add the fundamental factors known at the decision (`finqc.features.fundamentals`, computed by the
caller), combine them into one cross-sectional score (`finqc.models.combine`), and hold the top
names equally weighted. A stock without a close today is never scored.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

import numpy as np
import pandas as pd

from finqc.features import fundamentals, stock
from finqc.models.combine import US_PRICE, Composite, rank_scores
from finqc.strategies.portfolio import equal_weight_top


@dataclass(frozen=True)
class MultiFactorParams:
    universe_size: int = 500  # Rank only the largest N eligible stocks by market cap.
    holdings: int = 50
    invested: Decimal = Decimal("0.98")  # Total target weight; the rest stays in cash.
    universe_skip: int = (
        0  # Skip the largest N first (500: ranks 501 to 500 + universe_size).
    )
    model: Composite = field(default=US_PRICE)
    # Closes per stock handed to the factors; 0 (the default): what the model's price factors
    # need (`stock.window_for`), 253 for one-year factors and 5041 with seasonal ones.
    window: int = 0

    def __post_init__(self) -> None:
        if not 0 < self.holdings <= self.universe_size:
            raise ValueError("holdings must be positive and at most universe_size")
        if not 0 < self.invested <= 1:
            raise ValueError("invested must be in (0, 1]")
        if self.universe_skip < 0:
            raise ValueError("universe_skip must be nonnegative")
        unknown = (
            set(self.model.factors) - set(stock.FACTORS) - set(fundamentals.FACTORS)
        )
        if unknown:
            raise ValueError(f"unknown stock factors: {sorted(unknown)}")
        if self.window < 0:
            raise ValueError("window must be nonnegative")
        if self.window == 0:
            object.__setattr__(self, "window", stock.window_for(self.price_factors))

    @property
    def price_factors(self) -> tuple[str, ...]:
        return tuple(f for f in self.model.factors if f in stock.FACTORS)

    @property
    def fundamental_factors(self) -> tuple[str, ...]:
        return tuple(f for f in self.model.factors if f in fundamentals.FACTORS)


def factor_values(
    closes: Mapping[str, Sequence[float | None]],
    factors: tuple[str, ...],
    fundamental: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Raw factor values per stock (rows) with a close today.

    Price factors come from the calendar-aligned close windows ending today; any other factor
    is taken from `fundamental` (rows stocks, columns factors).
    """
    # Right-align on the last session, so a shorter window lines up with the others.
    panel = pd.DataFrame(
        {
            symbol: pd.Series(
                np.array(history, dtype=float), index=range(-len(history), 0)
            )
            for symbol, history in closes.items()
        }
    )
    traded = panel.columns[panel.iloc[-1].notna()] if len(panel) else panel.columns
    values = stock.latest(panel, tuple(f for f in factors if f in stock.FACTORS))
    # Without price factors `latest` has no rows; keep one row per stock for the others.
    values = values.reindex(panel.columns)
    others = [f for f in factors if f not in stock.FACTORS]
    if others:
        if fundamental is None:
            raise ValueError(f"factors need fundamental data: {others}")
        values = values.join(fundamental.reindex(values.index)[others])
    return values.loc[traded, list(factors)]


def multifactor_scores(
    closes: Mapping[str, Sequence[float | None]],
    params: MultiFactorParams,
    fundamental: pd.DataFrame | None = None,
) -> pd.Series:
    """Composite score per stock. `closes` are calendar-aligned windows ending today."""
    if not closes:
        return pd.Series(dtype=float)
    values = factor_values(closes, params.model.factors, fundamental)
    return rank_scores(values, params.model)


def multifactor_weights(
    closes: Mapping[str, Sequence[float | None]],
    params: MultiFactorParams,
    fundamental: pd.DataFrame | None = None,
) -> dict[str, Decimal]:
    """Equal weights on the `holdings` best composite scores, ties broken by ID."""
    scores = multifactor_scores(closes, params, fundamental)
    return equal_weight_top(
        {str(k): float(v) for k, v in scores.items()}, params.holdings, params.invested
    )
