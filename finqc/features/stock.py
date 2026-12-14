"""Stock-level price factors on a panel of adjusted closes.

Every function takes adjusted closes as a Series (one stock) or a DataFrame (sessions x stocks,
calendar-aligned, missing sessions as NaN) and returns the factor at every session, using only
closes up to that session. A stock without a close today gets NaN, so a halted or delisted stock
is never scored. Values are raw quantities; whether high or low is good is decided by the model
that combines them (`finqc.models.combine`).

The US snapshot carries only prices and market caps, so this module covers price-based
anomalies. Value and quality factors need fundamentals and are not here yet.

References: Jegadeesh & Titman (1993) momentum; Jegadeesh (1990) short-term reversal;
Ang, Hodrick, Xing & Zhang (2006) low volatility; George & Hwang (2004) 52-week high;
Bali, Cakici & Whitelaw (2011) maximum daily return.

Cross-sectional factors (`CROSS_SECTIONAL`): `resid_momentum`, `resid_momentum_raw`,
`market_beta`, `idio_vol` and `idio_vol_1y` regress each stock's daily returns on the market
return, the equal-weighted daily return of all stocks in the panel (`market_return`). A stock's
value therefore depends on which other stocks the panel holds; these functions take a DataFrame
only, and the caller passes the decision-day universe (the same panel the strategy scores).
Residuals subtract beta times the market but keep the intercept, so the 12-1 residual sum is not
minus the last month's (the estimation and formation windows nearly coincide). Definitions and
design choices: `docs/factor-loop/families/F2-残差动量和特质波动.md`. References: Blitz, Huij &
Martens (2011) residual momentum; Gutierrez & Pirinsky (2007); Chaves (2016) idiosyncratic
momentum against the market alone; Ang, Hodrick, Xing & Zhang (2006) idiosyncratic volatility.

Seasonal factors (`seasonal_same_month`, `seasonal_same_month_ex1`, `seasonal_other_month`,
`seasonal_diff`) average a stock's own returns in the same stretch of past years: the month that
followed the session 252 * k sessions ago, against the other months of those years. Trading-day
offsets stand in for calendar months because the panel carries no dates. They need up to 20
years of closes (`SEASONAL_WINDOW`), far more than the one year the factors above use; `WINDOWS`
and `window_for` say how many closes each factor needs, and `latest` hands every factor only its
own window, so a long panel leaves the one-year factors unchanged. Definitions and design
choices: `docs/factor-loop/families/F3-季节性.md`. References: Heston & Sadka (2008) same-month
seasonality; Keloharju, Linnainmaa & Nyberg (2016) same-month versus other-month returns.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass

import numpy as np
import pandas as pd

YEAR = 252
MONTH = 21
WINDOW = YEAR + 1  # Closes every factor below needs: today plus one year back.


def _today[Panel: (pd.Series, pd.DataFrame)](values: Panel, close: Panel) -> Panel:
    return values.where(close.notna())


def _returns[Panel: (pd.Series, pd.DataFrame)](close: Panel) -> Panel:
    return close / close.shift(1) - 1


def momentum[Panel: (pd.Series, pd.DataFrame)](
    close: Panel, lookback: int = YEAR, skip: int = MONTH
) -> Panel:
    """Return from `lookback` sessions ago to `skip` sessions ago (12-1 by default)."""
    return _today(close.shift(skip) / close.shift(lookback) - 1, close)


def reversal[Panel: (pd.Series, pd.DataFrame)](close: Panel, n: int = MONTH) -> Panel:
    """Return over the last `n` sessions; recent winners tend to give some of it back."""
    return _today(close / close.shift(n) - 1, close)


def volatility[Panel: (pd.Series, pd.DataFrame)](
    close: Panel, n: int = YEAR, min_periods: int = 200
) -> Panel:
    """Annualized standard deviation of daily returns over `n` sessions."""
    vol = _returns(close).rolling(n, min_periods=min_periods).std() * math.sqrt(YEAR)
    return _today(vol, close)


def high_proximity[Panel: (pd.Series, pd.DataFrame)](
    close: Panel, n: int = YEAR, min_periods: int = 200
) -> Panel:
    """Close / highest close of the last `n` sessions (1 at a new 52-week high)."""
    return _today(close / close.rolling(n, min_periods=min_periods).max(), close)


def max_return[Panel: (pd.Series, pd.DataFrame)](
    close: Panel, n: int = MONTH, min_periods: int = 15
) -> Panel:
    """Largest single-day return over the last `n` sessions (lottery-like stocks)."""
    return _today(_returns(close).rolling(n, min_periods=min_periods).max(), close)


# --- cross-sectional factors: regressions on the panel's equal-weighted market return -------


def market_return(close: pd.DataFrame, min_stocks: int = 50) -> pd.Series:
    """Mean daily return of the panel's stocks that have one; NaN when fewer than `min_stocks`."""
    returns = _returns(close)
    return returns.mean(axis=1).where(returns.notna().sum(axis=1) >= min_stocks)


# Residual sums of squares below this share of the returns' raw sum of squares are rounding noise
# from the summation formulas (an exact linear fit leaves ~1e-16 of it), so they count as zero.
_ROUNDING = 1e-12


@dataclass(frozen=True)
class _MarketFit:
    """Rolling OLS of each stock's daily return on the market return, one row per session.

    Estimation window E: the last `lookback` daily returns (k = 0 .. lookback - 1). Formation
    window F: k = skip .. lookback - 1. Only pairs with both returns present count.
    """

    n: pd.DataFrame  # Valid pairs in E.
    beta: pd.DataFrame  # Slope on E; NaN when the market's variance on E is ~0.
    ssr: pd.DataFrame  # Residual sum of squares on E (intercept fitted).
    n_f: pd.DataFrame  # Valid pairs in F.
    sum_e: pd.DataFrame  # Sum over F of r - beta * m (intercept kept).
    var_e: pd.DataFrame  # Sample variance (ddof=1) over F of r - beta * m.


def _market_fit(
    close: pd.DataFrame, lookback: int, skip: int, min_stocks: int
) -> _MarketFit:
    """Vectorized rolling sums; no loop over stocks or sessions."""
    if not isinstance(close, pd.DataFrame):
        raise TypeError("cross-sectional factors need a DataFrame of closes")
    if not 0 <= skip < lookback:
        raise ValueError("need 0 <= skip < lookback")
    r = _returns(close).to_numpy(dtype=float)
    m = market_return(close, min_stocks).to_numpy(dtype=float)[:, None]
    valid = ~np.isnan(r) & ~np.isnan(m)
    ry = np.where(valid, r, 0.0)
    mx = np.where(valid, m, 0.0)

    def sums(x: np.ndarray, window: int) -> np.ndarray:
        frame = pd.DataFrame(x, index=close.index, columns=close.columns)
        return frame.rolling(window, min_periods=1).sum().to_numpy()

    def moments(window: int) -> tuple[np.ndarray, ...]:
        return tuple(
            sums(x, window)
            for x in (valid.astype(float), ry, mx, ry * ry, mx * mx, ry * mx)
        )

    with np.errstate(divide="ignore", invalid="ignore"):
        n, sy, sx, syy, sxx, sxy = moments(lookback)
        cxx = sxx - sx * sx / n
        cxy = sxy - sy * sx / n
        cyy = syy - sy * sy / n
        beta = np.where(cxx / (n - 1) > 1e-16, cxy / cxx, np.nan)
        ssr = cyy - beta * cxy
        ssr = np.where(ssr <= _ROUNDING * syy, 0.0, ssr)

        width = lookback - skip
        shifted = [
            pd.DataFrame(x).shift(skip).to_numpy() for x in moments(width)
        ]  # Row t sums k = skip .. lookback - 1.
        n_f, fy, fx, fyy, fxx, fxy = shifted
        sum_e = fy - beta * fx
        sum_e2 = fyy - 2 * beta * fxy + beta * beta * fxx
        dev = sum_e2 - sum_e * sum_e / n_f
        dev = np.where(dev <= _ROUNDING * fyy, 0.0, dev)
        var_e = dev / (n_f - 1)

    def frame(x: np.ndarray) -> pd.DataFrame:
        return pd.DataFrame(x, index=close.index, columns=close.columns)

    return _MarketFit(
        frame(n),
        frame(beta),
        frame(ssr),
        frame(np.nan_to_num(n_f)),
        frame(sum_e),
        frame(var_e),
    )


def resid_momentum(
    close: pd.DataFrame,
    lookback: int = YEAR,
    skip: int = MONTH,
    min_obs: int = 200,
    min_formation: int = 180,
    min_stocks: int = 50,
) -> pd.DataFrame:
    """12-1 residual momentum: mean / sd of r - beta * m over the formation window, x sqrt(231).

    Beta is fitted with an intercept on the last `lookback` returns; the residual keeps the
    intercept. Without missing days this is Blitz et al.'s residual sum / residual sd.
    """
    fit = _market_fit(close, lookback, skip, min_stocks)
    sd = fit.var_e.pow(0.5)
    value = fit.sum_e / fit.n_f / sd * math.sqrt(lookback - skip)
    ok = (fit.n >= min_obs) & (fit.n_f >= min_formation) & (sd > 1e-12)
    return _today(value.where(ok), close)


def resid_momentum_raw(
    close: pd.DataFrame,
    lookback: int = YEAR,
    skip: int = MONTH,
    min_obs: int = 200,
    min_formation: int = 180,
    min_stocks: int = 50,
) -> pd.DataFrame:
    """Mean of r - beta * m over the formation window x 231, not scaled by residual volatility."""
    fit = _market_fit(close, lookback, skip, min_stocks)
    value = fit.sum_e / fit.n_f * (lookback - skip)
    ok = (fit.n >= min_obs) & (fit.n_f >= min_formation) & fit.beta.notna()
    return _today(value.where(ok), close)


def market_beta(
    close: pd.DataFrame, lookback: int = YEAR, min_obs: int = 200, min_stocks: int = 50
) -> pd.DataFrame:
    """Slope of daily returns on the market return over `lookback` sessions."""
    fit = _market_fit(close, lookback, 0, min_stocks)
    return _today(fit.beta.where(fit.n >= min_obs), close)


def _residual_vol(
    close: pd.DataFrame, n: int, min_obs: int, min_stocks: int
) -> pd.DataFrame:
    fit = _market_fit(close, n, 0, min_stocks)
    vol = (fit.ssr / (fit.n - 2)).pow(0.5) * math.sqrt(YEAR)
    return _today(vol.where((fit.n >= max(min_obs, 3)) & fit.beta.notna()), close)


def idio_vol(
    close: pd.DataFrame, n: int = MONTH, min_obs: int = 15, min_stocks: int = 50
) -> pd.DataFrame:
    """Annualized residual sd of a one-month market regression (Ang et al. 2006)."""
    return _residual_vol(close, n, min_obs, min_stocks)


def idio_vol_1y(
    close: pd.DataFrame, n: int = YEAR, min_obs: int = 200, min_stocks: int = 50
) -> pd.DataFrame:
    """Annualized residual sd of the one-year market regression (`volatility` without beta)."""
    return _residual_vol(close, n, min_obs, min_stocks)


# --- seasonal factors: same stretch of past years, per stock ---------------------------------

SEASONAL_YEARS = 20  # K_max: the most past years a seasonal average uses.
SEASONAL_WINDOW = YEAR * SEASONAL_YEARS + 1  # Closes the seasonal factors need: 5041.


def _check_seasonal(years: int, month: int, year: int, min_years: int) -> None:
    if not 0 < month < year:
        raise ValueError("need 0 < month < year")
    if years < 1 or min_years < 1:
        raise ValueError("years and min_years must be positive")


def _log_close[Panel: (pd.Series, pd.DataFrame)](close: Panel) -> Panel:
    """ln(close); closes that are missing or not positive give NaN."""
    return np.log(close.where(close > 0))  # type: ignore[return-value]


def _same_period[Panel: (pd.Series, pd.DataFrame)](
    log: Panel, k: int, month: int, year: int
) -> Panel:
    """s_k: log return from `year * k` to `year * k - month` sessions ago."""
    return log.shift(year * k - month) - log.shift(year * k)


def _other_months[Panel: (pd.Series, pd.DataFrame)](
    log: Panel, k: int, month: int, year: int
) -> Panel:
    """o_k: log return from `year * k - month` to `year * (k - 1)` sessions ago, per month."""
    months = (year - month) / month  # 231 / 21 = 11 by default.
    return (log.shift(year * (k - 1)) - log.shift(year * k - month)) / months


def _year_mean[Panel: (pd.Series, pd.DataFrame)](
    close: Panel, terms: list[Panel], min_years: int
) -> Panel:
    """Mean of the terms present at each row; NaN with fewer than `min_years`, or no close."""
    total = (close * 0.0).fillna(0.0)
    count = total.copy()
    for term in terms:
        total = total + term.fillna(0.0)
        count = count + term.notna()
    return _today((total / count).where(count >= min_years), close)


def seasonal_same_month[Panel: (pd.Series, pd.DataFrame)](
    close: Panel,
    years: int = SEASONAL_YEARS,
    month: int = MONTH,
    year: int = YEAR,
    min_years: int = 3,
) -> Panel:
    """Mean of s_k over k = 1 .. `years`: the month after the session k years ago.

    Heston & Sadka (2008), Keloharju et al. (2016) same-month return. Needs `min_years` years.
    """
    _check_seasonal(years, month, year, min_years)
    log = _log_close(close)
    terms = [_same_period(log, k, month, year) for k in range(1, years + 1)]
    return _year_mean(close, terms, min_years)


def seasonal_same_month_ex1[Panel: (pd.Series, pd.DataFrame)](
    close: Panel,
    years: int = SEASONAL_YEARS,
    month: int = MONTH,
    year: int = YEAR,
    min_years: int = 3,
) -> Panel:
    """`seasonal_same_month` without year 1, which lies inside the 12-1 momentum window."""
    _check_seasonal(years, month, year, min_years)
    log = _log_close(close)
    terms = [_same_period(log, k, month, year) for k in range(2, years + 1)]
    return _year_mean(close, terms, min_years)


def seasonal_other_month[Panel: (pd.Series, pd.DataFrame)](
    close: Panel,
    years: int = SEASONAL_YEARS,
    month: int = MONTH,
    year: int = YEAR,
    min_years: int = 3,
) -> Panel:
    """Mean of o_k over k = 2 .. `years`: the other months of past years, per month.

    Keloharju et al. (2016) other-month return, skipping the last 11 months (year 1).
    """
    _check_seasonal(years, month, year, min_years)
    log = _log_close(close)
    terms = [_other_months(log, k, month, year) for k in range(2, years + 1)]
    return _year_mean(close, terms, min_years)


def seasonal_diff[Panel: (pd.Series, pd.DataFrame)](
    close: Panel,
    years: int = SEASONAL_YEARS,
    month: int = MONTH,
    year: int = YEAR,
    min_years: int = 3,
) -> Panel:
    """Mean of s_k - o_k over k = 2 .. `years` with both present: same month minus the others."""
    _check_seasonal(years, month, year, min_years)
    log = _log_close(close)
    terms = [
        _same_period(log, k, month, year) - _other_months(log, k, month, year)
        for k in range(2, years + 1)
    ]
    return _year_mean(close, terms, min_years)


FACTORS: dict[str, Callable[[pd.DataFrame], pd.DataFrame]] = {
    "momentum": momentum,
    "reversal": reversal,
    "volatility": volatility,
    "high_proximity": high_proximity,
    "max_return": max_return,
    "resid_momentum": resid_momentum,
    "resid_momentum_raw": resid_momentum_raw,
    "market_beta": market_beta,
    "idio_vol": idio_vol,
    "idio_vol_1y": idio_vol_1y,
    "seasonal_same_month": seasonal_same_month,
    "seasonal_same_month_ex1": seasonal_same_month_ex1,
    "seasonal_other_month": seasonal_other_month,
    "seasonal_diff": seasonal_diff,
}

# Factors whose value depends on the other stocks in the panel (through `market_return`).
CROSS_SECTIONAL = frozenset(
    {"resid_momentum", "resid_momentum_raw", "market_beta", "idio_vol", "idio_vol_1y"}
)

# Closes per stock a factor needs, when not `WINDOW`.
WINDOWS: dict[str, int] = {
    "seasonal_same_month": SEASONAL_WINDOW,
    "seasonal_same_month_ex1": SEASONAL_WINDOW,
    "seasonal_other_month": SEASONAL_WINDOW,
    "seasonal_diff": SEASONAL_WINDOW,
}


def window_for(factors: Iterable[str]) -> int:
    """Closes per stock the price factors among `factors` need (`WINDOW` if there are none)."""
    return max(
        (WINDOWS.get(name, WINDOW) for name in factors if name in FACTORS),
        default=WINDOW,
    )


def latest(close: pd.DataFrame, factors: tuple[str, ...]) -> pd.DataFrame:
    """Each factor's value at the last session: one row per stock, one column per factor.

    Each factor sees only its own window (the last `WINDOWS.get(name, WINDOW)` rows), so a
    panel made longer for the seasonal factors leaves the others exactly as on 253 rows.
    """
    return pd.DataFrame(
        {
            name: FACTORS[name](close.iloc[-WINDOWS.get(name, WINDOW) :]).iloc[-1]
            for name in factors
        }
    )
