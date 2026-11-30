"""Multi-factor stock selection: as-of market caps and adjusted closes -> target weights.

Pure functions with no engine dependency. At each monthly rebalance: take the largest stocks by
market cap, compute each stock factor from the trailing year of closes
(`finqc.features.stock`), combine them into one cross-sectional score (`finqc.models.combine`),
and hold the top names equally weighted.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal

import numpy as np
import pandas as pd

from finqc.features import stock
from finqc.models.combine import US_PRICE, Composite, rank_scores
from finqc.strategies.portfolio import equal_weight_top


@dataclass(frozen=True)
class MultiFactorParams:
    universe_size: int = 500  # Rank only the largest N eligible stocks by market cap.
    holdings: int = 50
    invested: Decimal = Decimal("0.98")  # Total target weight; the rest stays in cash.
    model: Composite = field(default=US_PRICE)
    window: int = stock.WINDOW  # Closes per stock handed to the factors.

    def __post_init__(self) -> None:
        if not 0 < self.holdings <= self.universe_size:
            raise ValueError("holdings must be positive and at most universe_size")
        if not 0 < self.invested <= 1:
            raise ValueError("invested must be in (0, 1]")
        unknown = set(self.model.factors) - set(stock.FACTORS)
        if unknown:
            raise ValueError(f"unknown stock factors: {sorted(unknown)}")


def factor_values(
    closes: Mapping[str, Sequence[float | None]], factors: tuple[str, ...]
) -> pd.DataFrame:
    """Raw factor values per stock (rows) from calendar-aligned close windows ending today."""
    # Right-align on the last session, so a shorter window lines up with the others.
    panel = pd.DataFrame(
        {
            symbol: pd.Series(
                np.array(history, dtype=float), index=range(-len(history), 0)
            )
            for symbol, history in closes.items()
        }
    )
    return stock.latest(panel, factors)


def multifactor_scores(
    closes: Mapping[str, Sequence[float | None]], params: MultiFactorParams
) -> pd.Series:
    """Composite score per stock. `closes` are calendar-aligned windows ending today."""
    if not closes:
        return pd.Series(dtype=float)
    return rank_scores(factor_values(closes, params.model.factors), params.model)


def multifactor_weights(
    closes: Mapping[str, Sequence[float | None]], params: MultiFactorParams
) -> dict[str, Decimal]:
    """Equal weights on the `holdings` best composite scores, ties broken by ID."""
    scores = multifactor_scores(closes, params)
    return equal_weight_top(
        {str(k): float(v) for k, v in scores.items()}, params.holdings, params.invested
    )
