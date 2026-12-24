"""Catalog of features by `id@version`.

Bump a feature's version whenever its definition or defaults change, so experiment records that
cite `id@version` stay reproducible.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from finqc.features import fundamentals, macro, market, price, stock


@dataclass(frozen=True)
class FeatureSpec:
    id: str
    version: str
    scope: Literal["market", "instrument", "fundamental"]
    fn: Callable[..., Any]
    description: str

    @property
    def key(self) -> str:
        return f"{self.id}@{self.version}"


_SPECS: tuple[FeatureSpec, ...] = (
    FeatureSpec(
        "sma", "1", "instrument", price.sma, "simple moving average over n sessions"
    ),
    FeatureSpec(
        "ma_gap", "1", "instrument", price.ma_gap, "close / n-session average - 1"
    ),
    FeatureSpec(
        "ma_streak",
        "1",
        "instrument",
        price.ma_streak,
        "signed sessions on one side of the average",
    ),
    FeatureSpec(
        "drawdown", "1", "instrument", price.drawdown, "close / running max - 1"
    ),
    FeatureSpec(
        "trailing_return",
        "1",
        "instrument",
        price.trailing_return,
        "return over n sessions",
    ),
    FeatureSpec(
        "relative_return",
        "1",
        "instrument",
        price.relative_return,
        "a vs b return over n sessions",
    ),
    FeatureSpec(
        "rolling_percentile",
        "1",
        "market",
        macro.rolling_percentile,
        "share of the trailing window below the current value",
    ),
    FeatureSpec(
        "expanding_percentile",
        "1",
        "market",
        macro.expanding_percentile,
        "share of all earlier observations below the current value",
    ),
    FeatureSpec(
        "change", "1", "market", macro.change, "difference over n observations"
    ),
    FeatureSpec(
        "erp", "1", "market", macro.erp, "earnings yield minus bond yield (pp)"
    ),
    FeatureSpec(
        "eps_from_pe", "1", "market", macro.eps_from_pe, "index earnings = price / PE"
    ),
    FeatureSpec(
        "ratio_to_rolling_max",
        "1",
        "market",
        macro.ratio_to_rolling_max,
        "current value / max of the trailing window",
    ),
    FeatureSpec(
        "us_exposure",
        "1",
        "market",
        market.us_exposure,
        "US equity exposure in [0, 1] from the SPY / VIX / credit regime",
    ),
    FeatureSpec(
        "momentum",
        "1",
        "instrument",
        stock.momentum,
        "return from 252 to 21 sessions ago",
    ),
    FeatureSpec(
        "reversal",
        "1",
        "instrument",
        stock.reversal,
        "return over the last 21 sessions",
    ),
    FeatureSpec(
        "volatility",
        "1",
        "instrument",
        stock.volatility,
        "annualized std of daily returns over 252 sessions",
    ),
    FeatureSpec(
        "high_proximity",
        "1",
        "instrument",
        stock.high_proximity,
        "close / highest close of 252 sessions",
    ),
    FeatureSpec(
        "max_return",
        "1",
        "instrument",
        stock.max_return,
        "largest daily return over 21 sessions",
    ),
)

# Fundamental factors: statement items as known at the session (`FundamentalTable.at`) and the
# as-of market cap, combined by `fundamentals.factors`; definitions in that module's docstring.
_SPECS += tuple(
    FeatureSpec(
        name,
        "1",
        "fundamental",
        fundamentals.factors,
        fundamentals.CHANGE_DESCRIPTIONS.get(
            name, f"{name} from TTM statements known at the session"
        ),
    )
    for name in fundamentals.FACTORS
)

FEATURES: dict[str, FeatureSpec] = {spec.key: spec for spec in _SPECS}
