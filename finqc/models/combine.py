"""Combine stock factors into one score per stock, cross-sectionally.

Each factor is turned into a percentile rank within the day's universe (robust to outliers and
to factors on different scales), flipped where low values are good, centered on zero, and
averaged with fixed weights. A stock is scored when the factors it has carry at least
`min_coverage` of the total weight; its score averages over those factors only.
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
    min_coverage: float = (
        1.0  # Share of total weight a stock's available factors must carry.
    )

    def __post_init__(self) -> None:
        if not 0 < self.min_coverage <= 1:
            raise ValueError("min_coverage must be in (0, 1]")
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
            self.min_coverage,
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

    Stocks whose available factors carry less than `model.min_coverage` of the weight are
    dropped first. Each factor times its direction is then ranked among the remaining stocks to
    a percentile in (0, 1] with ties averaged and centered to (-0.5, 0.5], so 0.5 is always the
    best stock. A stock's score is the weighted mean over the factors it has.
    """
    used = [c for c in model.components if c.weight > 0]
    weights = pd.Series({c.factor: c.weight for c in used})
    frame = values[list(weights.index)]
    present = frame.notna().mul(weights).sum(axis=1)
    frame = frame[present >= model.min_coverage * weights.sum() - 1e-12]
    if frame.empty:
        return pd.Series(dtype=float, name=model.version)
    ranks = pd.DataFrame(
        {c.factor: (c.direction * frame[c.factor]).rank(pct=True) - 0.5 for c in used}
    )
    carried = ranks.notna().mul(weights).sum(axis=1)
    score = ranks.fillna(0).mul(weights).sum(axis=1) / carried
    return pd.Series(score, index=frame.index, name=model.version)


def _family(weight: float, *factors: tuple[str, int]) -> tuple[Component, ...]:
    """Split one family's weight equally among its factors."""
    return tuple(Component(f, weight / len(factors), d) for f, d in factors)


# Price and fundamentals: five families with equal weight. Reversal is left out (weak IC and
# the main source of turnover in `us_price_composite@1`). A stock needs 60% of the weight.
US_COMBINED = Composite(
    "us_combined@1",
    (
        *_family(
            1.0,
            ("book_to_price", +1),
            ("earnings_yield", +1),
            ("sales_to_price", +1),
            ("cash_flow_yield", +1),
            ("ebit_to_ev", +1),
        ),
        *_family(1.0, ("gross_profitability", +1), ("roe", +1), ("accruals", -1)),
        *_family(1.0, ("asset_growth", -1), ("share_growth", -1)),
        *_family(1.0, ("momentum", +1), ("high_proximity", +1)),
        *_family(1.0, ("volatility", -1), ("max_return", -1)),
        Component("reversal", 0.0, -1),
    ),
    min_coverage=0.6,
)

# F1 "fundamental change" family (`docs/factor-loop/families/F1-基本面变化.md`).

# Evaluation only (`finqc.research.factor_ic`): the six change factors next to the level and
# price factors they may duplicate. Its composite has no meaning; never backtest it.
F1_IC = Composite(
    "f1_ic@1",
    (
        Component("roa_change", 1.0, +1),
        Component("gm_change", 1.0, +1),
        Component("gp_change", 1.0, +1),
        Component("sue", 1.0, +1),
        Component("roa_accel", 1.0, +1),
        Component("earnings_accel", 1.0, +1),
        Component("roe", 1.0, +1),
        Component("gross_profitability", 1.0, +1),
        Component("momentum", 1.0, +1),
        Component("high_proximity", 1.0, +1),
        Component("earnings_yield", 1.0, +1),
        Component("volatility", 1.0, -1),
    ),
    min_coverage=0.5,
)

# `us_combined@1` unchanged plus a sixth family of equal weight. The two accelerations carry no
# weight; `--weights` turns them on.
US_COMBINED_F1 = Composite(
    "us_combined_f1@1",
    (
        *US_COMBINED.components,
        *_family(1.0, ("roa_change", +1), ("gm_change", +1), ("sue", +1)),
        Component("roa_accel", 0.0, +1),
        Component("earnings_accel", 0.0, +1),
    ),
    min_coverage=0.6,
)

# The three change factors alone; a stock needs two of the three.
F1_ONLY = Composite(
    "us_f1_only@1",
    (
        Component("roa_change", 1.0, +1),
        Component("gm_change", 1.0, +1),
        Component("sue", 1.0, +1),
    ),
    min_coverage=0.6,
)

# F2 "residual momentum and idiosyncratic volatility" family
# (`docs/factor-loop/families/F2-残差动量和特质波动.md`). Each composite is `us_combined@1` with
# the momentum or low-risk family changed as named; the other families, the zero-weight
# reversal and `min_coverage` are the same.

# Evaluation only (`finqc.research.factor_ic`): the five new factors next to the five price
# factors. Its composite has no meaning; never backtest it.
F2_IC = Composite(
    "us_f2_ic@1",
    (
        Component("momentum", 1.0, +1),
        Component("high_proximity", 1.0, +1),
        Component("volatility", 1.0, -1),
        Component("max_return", 1.0, -1),
        Component("reversal", 1.0, -1),
        Component("resid_momentum", 1.0, +1),
        Component("resid_momentum_raw", 1.0, +1),
        Component("idio_vol", 1.0, -1),
        Component("idio_vol_1y", 1.0, -1),
        Component("market_beta", 1.0, -1),
    ),
    min_coverage=0.5,
)


def _combined_f2(
    version: str,
    momentum: tuple[tuple[str, int], ...],
    low_risk: tuple[tuple[str, int], ...],
) -> Composite:
    """`us_combined@1` with its momentum and low-risk families replaced."""
    fixed = US_COMBINED.components
    return Composite(
        version,
        (
            *fixed[:10],  # Value, quality and investment, as in `us_combined@1`.
            *_family(1.0, *momentum),
            *_family(1.0, *low_risk),
            Component("reversal", 0.0, -1),
        ),
        min_coverage=0.6,
    )


_MOMENTUM = (("momentum", +1), ("high_proximity", +1))
_LOW_RISK = (("volatility", -1), ("max_return", -1))
US_COMBINED_F2_RM = _combined_f2(
    "us_combined_f2_rm@1", (("resid_momentum", +1), ("high_proximity", +1)), _LOW_RISK
)
US_COMBINED_F2_RM_ADD = _combined_f2(
    "us_combined_f2_rm_add@1", (*_MOMENTUM, ("resid_momentum", +1)), _LOW_RISK
)
US_COMBINED_F2_IV = _combined_f2(
    "us_combined_f2_iv@1", _MOMENTUM, (("volatility", -1), ("idio_vol", -1))
)
US_COMBINED_F2_IV1Y = _combined_f2(
    "us_combined_f2_iv1y@1", _MOMENTUM, (("idio_vol_1y", -1), ("max_return", -1))
)
US_COMBINED_F2 = _combined_f2(
    "us_combined_f2@1",
    (("resid_momentum", +1), ("high_proximity", +1)),
    (("idio_vol_1y", -1), ("max_return", -1)),
)

# F3 "seasonality" family (`docs/factor-loop/families/F3-季节性.md`). The seasonal factors need
# at least 3 years of history, so no stock has them before 2013 in the discovery snapshot.

# Evaluation only (`finqc.research.factor_ic`): the four seasonal factors next to the five price
# factors. Its composite has no meaning; never backtest it.
F3_IC = Composite(
    "us_f3_ic@1",
    (
        Component("seasonal_same_month", 1.0, +1),
        Component("seasonal_same_month_ex1", 1.0, +1),
        Component("seasonal_other_month", 1.0, -1),
        Component("seasonal_diff", 1.0, +1),
        Component("momentum", 1.0, +1),
        Component("high_proximity", 1.0, +1),
        Component("reversal", 1.0, -1),
        Component("volatility", 1.0, -1),
        Component("max_return", 1.0, -1),
    ),
    min_coverage=0.5,
)

# `us_combined@1` unchanged plus a sixth "seasonal" family of equal weight. The other seasonal
# factors carry no weight; `--weights` turns them on. 0.5 of the total weight 6 is the same 3.0
# that `us_combined@1` asks (0.6 of 5), so without seasonal values the two select alike.
US_COMBINED_F3 = Composite(
    "us_combined_f3@1",
    (
        *US_COMBINED.components,
        Component("seasonal_same_month", 1.0, +1),
        Component("seasonal_same_month_ex1", 0.0, +1),
        Component("seasonal_other_month", 0.0, -1),
        Component("seasonal_diff", 0.0, +1),
    ),
    min_coverage=0.5,
)

# The same-month seasonal factor alone.
F3_ONLY = Composite(
    "us_f3_only@1", (Component("seasonal_same_month", 1.0, +1),), min_coverage=1.0
)

MODELS = {
    "price": US_PRICE,
    "combined": US_COMBINED,
    "f1_ic": F1_IC,
    "combined_f1": US_COMBINED_F1,
    "f1_only": F1_ONLY,
    "f2_ic": F2_IC,
    "combined_f2_rm": US_COMBINED_F2_RM,
    "combined_f2_rm_add": US_COMBINED_F2_RM_ADD,
    "combined_f2_iv": US_COMBINED_F2_IV,
    "combined_f2_iv1y": US_COMBINED_F2_IV1Y,
    "combined_f2": US_COMBINED_F2,
    "f3_ic": F3_IC,
    "combined_f3": US_COMBINED_F3,
    "f3_only": F3_ONLY,
}
