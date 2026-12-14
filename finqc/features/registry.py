"""Catalog of features by `id@version`.

Bump a feature's version whenever its definition or defaults change, so experiment records that
cite `id@version` stay reproducible.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from finqc.features import fundamentals, macro, market, pit, price, stock, tilt_scores


@dataclass(frozen=True)
class FeatureSpec:
    id: str
    version: str
    scope: Literal[
        "market",
        "instrument",
        "cross_section",
        "fundamental",
        "fundamental_score",
        "reference",
    ]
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
    # F2: regressions on the panel's equal-weighted market return, so they depend on the universe
    # (`stock.CROSS_SECTIONAL`); `docs/factor-loop/families/F2-残差动量和特质波动.md`.
    FeatureSpec(
        "resid_momentum",
        "1",
        "cross_section",
        stock.resid_momentum,
        "mean / sd of r - beta*m over sessions 21..251 back x sqrt(231); beta on 252 sessions",
    ),
    FeatureSpec(
        "resid_momentum_raw",
        "1",
        "cross_section",
        stock.resid_momentum_raw,
        "mean of r - beta*m over sessions 21..251 back x 231 (unscaled residual momentum)",
    ),
    FeatureSpec(
        "market_beta",
        "1",
        "cross_section",
        stock.market_beta,
        "slope of daily returns on the equal-weighted panel return over 252 sessions",
    ),
    FeatureSpec(
        "idio_vol",
        "1",
        "cross_section",
        stock.idio_vol,
        "annualized residual sd of a 21-session market regression",
    ),
    FeatureSpec(
        "idio_vol_1y",
        "1",
        "cross_section",
        stock.idio_vol_1y,
        "annualized residual sd of the 252-session market regression",
    ),
    # F3: a stock's own returns in the same stretch of past years, 252 * k sessions back, k <= 20,
    # at least 3 years; `docs/factor-loop/families/F3-季节性.md`.
    FeatureSpec(
        "seasonal_same_month",
        "1",
        "instrument",
        stock.seasonal_same_month,
        "mean log return over sessions 252k..252k-21 back, k = 1..20, at least 3 years",
    ),
    FeatureSpec(
        "seasonal_same_month_ex1",
        "1",
        "instrument",
        stock.seasonal_same_month_ex1,
        "seasonal_same_month over k = 2..20 (without the year inside momentum), at least 3",
    ),
    FeatureSpec(
        "seasonal_other_month",
        "1",
        "instrument",
        stock.seasonal_other_month,
        "mean monthly log return over sessions 252k-21..252(k-1) back, k = 2..20, at least 3",
    ),
    FeatureSpec(
        "seasonal_diff",
        "1",
        "instrument",
        stock.seasonal_diff,
        "mean of same-month minus other-month log return over k = 2..20, at least 3 years",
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

# D2 profitability / buyback tilt (`docs/fundamental-loop/directions/D2-盈利回购倾斜.md`): flags
# and scores of the statement items known at the session (`FundamentalTable.at`), the scores
# ranked within the universe (`tilt_scores`). Scope `fundamental_score`; point-in-time use is
# tested in tests/test_cap_tilt.py.
_SPECS += (
    FeatureSpec(
        "financial_proxy",
        "1",
        "fundamental_score",
        tilt_scores.financial_proxy,
        "revenue missing or <= 0, assets / revenue > 6, gross profit >= 0.97 x revenue, "
        "or gross profit <= 0",
    ),
    FeatureSpec(
        "profitability_score",
        "1",
        "fundamental_score",
        tilt_scores.profitability_score,
        "gross profit / assets ranked to [-1, 1] among non-financial_proxy stocks; else 0",
    ),
    FeatureSpec(
        "buyback_score",
        "1",
        "fundamental_score",
        tilt_scores.buyback_score,
        "-share_growth ranked to [-1, 1] within the universe; missing 0",
    ),
)

# D7 in-sector profitability + value tilt (`docs/fundamental-loop/directions/D7-行业内盈利价值倾斜.md`):
# today's sector labels (not point-in-time) and the score ranked within one group of stocks.
# Point-in-time use is tested in tests/test_sector_tilt.py.
_SPECS += (
    FeatureSpec(
        "sector_label",
        "1",
        "reference",
        pit.us_sector_labels,
        "today's IndexOne sector / industry per US instrument (not point-in-time, not GICS)",
    ),
    FeatureSpec(
        "gp_value_score",
        "1",
        "fundamental_score",
        tilt_scores.gp_value_score,
        "pct of (pct gross profit / assets + pct book / market cap) / 2 among non-financial_proxy "
        "stocks with assets, book > 0 in the given group; 0 otherwise or if fewer than 3",
    ),
)

FEATURES: dict[str, FeatureSpec] = {spec.key: spec for spec in _SPECS}
