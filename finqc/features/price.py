"""Price-trend features on one close series indexed by session.

All functions are causal: the value at a session uses only that session and earlier ones, so
recomputing on a truncated history gives the same last value. Windows count sessions, not
calendar days. Results are fractions (0.05 = 5%), not percentages.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def sma(close: pd.Series, n: int) -> pd.Series:
    """Simple moving average over the last `n` sessions (NaN until `n` are available)."""
    return close.rolling(n, min_periods=n).mean()


def ma_gap(close: pd.Series, n: int = 200) -> pd.Series:
    """Distance of the close from its `n`-session moving average: close / sma - 1."""
    return close / sma(close, n) - 1


def ma_streak(close: pd.Series, n: int = 200) -> pd.Series:
    """Sessions in a row on the same side of the `n`-session average: +k above, -k at or below.

    The count restarts after any session without a moving average or close.
    """
    average = sma(close, n)
    valid = average.notna() & close.notna()
    side = pd.Series(np.where(close > average, 1.0, -1.0), index=close.index).where(
        valid
    )
    run = side.ne(side.shift()).cumsum()
    length = side.groupby(run).cumcount() + 1
    streak = length * side
    streak.name = close.name
    return streak


def drawdown(close: pd.Series) -> pd.Series:
    """Distance below the highest close so far: close / running max - 1 (0 at a new high)."""
    return close / close.cummax() - 1


def trailing_return(close: pd.Series, n: int) -> pd.Series:
    """Return over the last `n` sessions: close / close `n` sessions earlier - 1."""
    return close / close.shift(n) - 1


def relative_return(a: pd.Series, b: pd.Series, n: int = 63) -> pd.Series:
    """Return of `a` relative to `b` over `n` common sessions: (1 + ra) / (1 + rb) - 1.

    The series are inner-joined on their dates first, so `n` counts sessions both have. With
    `a` = RSP and `b` = SPY this is the equal-weight breadth gauge (63 sessions ≈ 3 months).
    """
    joined = pd.concat([a, b], axis=1, join="inner").dropna()
    ratio = joined.iloc[:, 0] / joined.iloc[:, 1]
    return (ratio / ratio.shift(n) - 1).rename(None)
