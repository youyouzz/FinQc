"""Combine stock factors into one score per stock, cross-sectionally.

Each factor is turned into a percentile rank within the day's universe (robust to outliers and
to factors on different scales), flipped where low values are good, centered on zero, and
averaged with fixed weights. A stock needs every factor with nonzero weight to get a score.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Component:
    factor: str  # A name in `finqc.features.stock.FACTORS`.
    weight: float = 1.0
    direction: int = 1  # +1: high values are good; -1: low values are good.

    def __post_init__(self) -> None:
        if self.direction not in (1, -1):
            raise ValueError("direction must be +1 or -1")
        if self.weight < 0:
            raise ValueError("weight must be nonnegative")


@dataclass(frozen=True)
class Composite:
    version: str
    components: tuple[Component, ...]

    def __post_init__(self) -> None:
        names = [c.factor for c in self.components]
        if len(set(names)) != len(names):
            raise ValueError("each factor may appear once")
        if not any(c.weight > 0 for c in self.components):
            raise ValueError("at least one weight must be positive")

    @property
    def factors(self) -> tuple[str, ...]:
        return tuple(c.factor for c in self.components if c.weight > 0)

    def reweighted(self, weights: dict[str, float], version: str) -> Composite:
        """A copy with new weights (unlisted factors keep theirs) under a new version."""
        unknown = set(weights) - {c.factor for c in self.components}
        if unknown:
            raise ValueError(f"unknown factors: {sorted(unknown)}")
        return Composite(
            version,
            tuple(
                Component(c.factor, weights.get(c.factor, c.weight), c.direction)
                for c in self.components
            ),
        )


# Price-only US composite: equal weights on five classic anomalies.
US_PRICE = Composite(
    "us_price_composite@1",
    (
        Component("momentum", 1.0, +1),
        Component("high_proximity", 1.0, +1),
        Component("volatility", 1.0, -1),
        Component("max_return", 1.0, -1),
        Component("reversal", 1.0, -1),
    ),
)


def rank_scores(values: pd.DataFrame, model: Composite) -> pd.Series:
    """Composite score per stock from one cross-section (rows stocks, columns factors).

    Each factor times its direction is ranked to a percentile in (0, 1] with ties averaged and
    centered to (-0.5, 0.5], so 0.5 is always the best stock. Stocks missing any weighted factor
    are dropped before ranking.
    """
    used = [c for c in model.components if c.weight > 0]
    complete = values[[c.factor for c in used]].dropna()
    if complete.empty:
        return pd.Series(dtype=float, name=model.version)
    total = sum(c.weight for c in used)
    score = sum(
        c.weight * ((c.direction * complete[c.factor]).rank(pct=True) - 0.5)
        for c in used
    )
    return pd.Series(score / total, index=complete.index, name=model.version)
