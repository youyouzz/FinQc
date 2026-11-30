"""Exposure overlays: scale a stock selection by a level in [0, 1]; the rest stays in cash.

Stock factors decide which names to hold and their relative weights; overlays decide how much of
the book is invested:

- `ExposureSchedule`: a market-level factor such as `finqc.features.market.us_exposure`, known
  per session in advance;
- `VolTarget`: volatility targeting on the selection itself. The selection's recent volatility
  is estimated from its holdings' trailing daily returns (the larger of a short and a longer
  window, so it reacts fast and releases slowly), and exposure is `target / volatility`, capped
  at 1 and rounded to `step` so small changes in volatility do not trade.

Pure functions with no engine dependency.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal

import numpy as np

from finqc.strategies.portfolio import WEIGHT_STEP


class ExposureSchedule:
    """Exposure per session; a session takes the latest value at or before it (1.0 before any)."""

    def __init__(self, values: Mapping[date, float]) -> None:
        items = sorted(values.items())
        for day, value in items:
            if not 0 <= value <= 1:
                raise ValueError(f"exposure on {day} is outside [0, 1]: {value}")
        self._days = [day for day, _ in items]
        self._values = [value for _, value in items]

    def at(self, session: date) -> float:
        index = bisect_right(self._days, session) - 1
        return self._values[index] if index >= 0 else 1.0


def scale(weights: Mapping[str, Decimal], exposure: float) -> dict[str, Decimal]:
    """Multiply every weight by `exposure`, rounded down to the engine's weight step.

    Names whose scaled weight rounds to zero are kept at zero, so the engine exits them.
    """
    if not 0 <= exposure <= 1:
        raise ValueError(f"exposure is outside [0, 1]: {exposure}")
    factor = Decimal(str(exposure))
    return {
        symbol: (weight * factor).quantize(WEIGHT_STEP, rounding=ROUND_DOWN)
        for symbol, weight in weights.items()
    }


@dataclass(frozen=True)
class VolTarget:
    version: str = "vol_target@1"
    target: float = 0.15  # Annualized volatility the invested book should run at.
    windows: tuple[int, ...] = (
        21,
        63,
    )  # Sessions of daily returns; the largest estimate wins.
    step: float = 0.1  # Exposure is rounded to a multiple of this.
    min_share: float = (
        0.75  # Share of a window's days that must have a portfolio return.
    )

    def __post_init__(self) -> None:
        if not self.target > 0:
            raise ValueError("target must be positive")
        if not self.windows or min(self.windows) < 2:
            raise ValueError("windows must be at least two sessions")
        if not 0 < self.step <= 1:
            raise ValueError("step must be in (0, 1]")

    @property
    def closes(self) -> int:
        """Closes needed per holding: the longest window of returns plus one."""
        return max(self.windows) + 1


def portfolio_vol(
    closes: Mapping[str, Sequence[float | None]],
    weights: Mapping[str, Decimal],
    params: VolTarget,
) -> float | None:
    """Annualized volatility of the weighted holdings over their trailing daily returns.

    `closes` are calendar-aligned windows ending today. A day's portfolio return averages the
    holdings that have a return that day, by weight. Returns the largest estimate across
    `params.windows`, or None when no window has enough days.
    """
    held = [s for s, w in weights.items() if w > 0 and s in closes]
    if not held:
        return None
    n = params.closes
    prices = np.full((n, len(held)), np.nan)
    for j, symbol in enumerate(held):
        history = np.array(closes[symbol][-n:], dtype=float)
        prices[n - len(history) :, j] = history
    returns = prices[1:] / prices[:-1] - 1
    w = np.array([float(weights[s]) for s in held])
    present = ~np.isnan(returns)
    total = present @ w
    daily = np.where(
        total > 0, np.nan_to_num(returns) @ w / np.where(total > 0, total, 1), np.nan
    )
    estimates = []
    for window in params.windows:
        recent = daily[-window:]
        recent = recent[~np.isnan(recent)]
        if len(recent) >= max(2, math.ceil(params.min_share * window)):
            estimates.append(float(np.std(recent, ddof=1)) * math.sqrt(252))
    return max(estimates) if estimates else None


def vol_exposure(vol: float | None, params: VolTarget) -> float:
    """`target / vol` capped at 1 and rounded to `params.step`; 1 when vol is unknown or 0."""
    if vol is None or vol <= 0:
        return 1.0
    steps = round(min(1.0, params.target / vol) / params.step)
    return round(min(1.0, steps * params.step), 10)
