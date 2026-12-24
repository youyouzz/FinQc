"""Stock-level price factors on a panel of adjusted closes.

Every function takes adjusted closes as a Series (one stock) or a DataFrame (sessions x stocks,
calendar-aligned, missing sessions as NaN) and returns the factor at every session, using only
closes up to that session. A stock without a close today gets NaN, so a halted or delisted stock
is never scored. Values are raw quantities; whether high or low is good is decided by the model
that combines them (`finqc.models.combine`).

The US snapshot carries only prices and market caps, so this module covers price-based
anomalies. Value, quality and investment factors are in `finqc.features.fundamentals`.

References: Jegadeesh & Titman (1993) momentum; Jegadeesh (1990) short-term reversal;
Ang, Hodrick, Xing & Zhang (2006) low volatility; George & Hwang (2004) 52-week high;
Bali, Cakici & Whitelaw (2011) maximum daily return.
"""

from __future__ import annotations

import math
from collections.abc import Callable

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


FACTORS: dict[str, Callable[[pd.DataFrame], pd.DataFrame]] = {
    "momentum": momentum,
    "reversal": reversal,
    "volatility": volatility,
    "high_proximity": high_proximity,
    "max_return": max_return,
}


def latest(close: pd.DataFrame, factors: tuple[str, ...]) -> pd.DataFrame:
    """Each factor's value at the last session: one row per stock, one column per factor."""
    return pd.DataFrame({name: FACTORS[name](close).iloc[-1] for name in factors})
