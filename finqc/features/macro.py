"""Macro and valuation features on date-indexed series.

All functions are causal: the value at a date uses only that date and earlier observations.
Missing observations are skipped (the computation runs on the non-missing points and the result
keeps the input's index), so a series with gaps behaves like the friend's `dropna()`-ed series.
Percentiles are on a 0–100 scale; spreads and yields are in percentage points.
"""

from __future__ import annotations

from bisect import bisect_left, insort

import numpy as np
import pandas as pd

TEN_YEARS = 2520  # sessions
THREE_MONTHS = 63  # sessions
THREE_YEARS = 732  # sessions, as in the CSI 300 earnings check


def rolling_percentile(
    s: pd.Series, window: int = TEN_YEARS, min_periods: int = 252
) -> pd.Series:
    """Share (0–100) of the last `window` observations, the current one included, that are
    strictly below the current value. Used for VIX against its last ten years.
    """
    known = s.dropna()

    def share_below(values: np.ndarray) -> float:
        return float((values < values[-1]).mean() * 100)

    result = known.rolling(window, min_periods=min_periods).apply(share_below, raw=True)
    return result.reindex(s.index)


def expanding_percentile(s: pd.Series, min_periods: int = 488) -> pd.Series:
    """Share (0–100) of all earlier observations strictly below the current value.

    The current observation is excluded from the history, and the value is NaN until
    `min_periods` earlier observations exist (488 sessions ≈ 2 years).
    """
    known = s.dropna()
    history: list[float] = []
    out = np.full(len(known), np.nan)
    for i, value in enumerate(known.to_numpy(dtype=float)):
        if i >= min_periods:
            out[i] = bisect_left(history, value) / i * 100
        insort(history, value)
    return pd.Series(out, index=known.index, name=s.name).reindex(s.index)


def change(s: pd.Series, n: int = THREE_MONTHS) -> pd.Series:
    """Difference from the observation `n` observations earlier (e.g. 3-month spread change)."""
    known = s.dropna()
    return (known - known.shift(n)).reindex(s.index)


def _carry(values: pd.Series, onto: pd.Index) -> pd.Series:
    """Last known value of `values` at or before each date of `onto`."""
    known = values.dropna()
    return known.reindex(known.index.union(onto)).ffill().reindex(onto)


def erp(pe: pd.Series, yield_pct: pd.Series) -> pd.Series:
    """Equity risk premium in percentage points: earnings yield 100 / PE minus the bond yield.

    Indexed like `pe`; the yield carries forward from its last observation. Non-positive PE
    gives NaN.
    """
    earnings_yield = 100 / pe.where(pe > 0)
    return earnings_yield - _carry(yield_pct, pe.index)


def eps_from_pe(price: pd.Series, pe: pd.Series) -> pd.Series:
    """Index earnings in index points: price / trailing PE, indexed like `pe`."""
    return _carry(price, pe.index) / pe.where(pe > 0)


def ratio_to_rolling_max(s: pd.Series, window: int = THREE_YEARS) -> pd.Series:
    """Current value over the highest of the last `window` + 1 observations (current included).

    NaN until `window` earlier observations exist. With EPS this is the CSI 300 earnings check.
    """
    known = s.dropna()
    peak = known.rolling(window + 1, min_periods=window + 1).max()
    return (known / peak).reindex(s.index)
