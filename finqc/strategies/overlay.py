"""Exposure overlay: scale a stock selection by a market-level factor in [0, 1].

Stock factors decide which names to hold and their relative weights; a market factor such as
`finqc.features.market.us_exposure` decides how much of the book is invested. The rest stays in
cash. Pure functions with no engine dependency.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping
from datetime import date
from decimal import ROUND_DOWN, Decimal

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
