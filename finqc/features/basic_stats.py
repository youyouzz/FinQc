"""Point statistics shared by several panels. Pure functions, no I/O, no state.

Callers choose the history and the base; these functions never look past what they are
given, so causality is the caller's responsibility (pass history strictly before the
decision date when the current value must be excluded).

- `midrank_percentile`: 0–100 rank of a value in a history, ties counted half.
- `relative_change` / `percent_change`: change against a positive base, as a fraction or in
  percent. A missing, zero or negative base gives ``None``; ``NaN`` is not a positive base.

Other percentile definitions stay with their owners on purpose: `features.macro` ranks
strictly below (rolling window includes the current value, expanding history excludes it),
and `models.china_macro.fx_stats` counts at-or-below including the current value.
"""

from __future__ import annotations

import math

import numpy as np


def midrank_percentile(history: np.ndarray, value: float) -> float:
    """Share (0–100) of `history` below `value`, ties counted half."""
    if len(history) == 0 or math.isnan(value):
        return float("nan")
    below = float(np.sum(history < value))
    equal = float(np.sum(history == value))
    return 100.0 * (below + 0.5 * equal) / len(history)


def relative_change(current: float, base: float) -> float | None:
    """`current / base - 1` (0.05 = +5%), or ``None`` unless `base` > 0."""
    return current / base - 1 if base > 0 else None


def percent_change(current: float, base: float) -> float | None:
    """`100 * (current / base - 1)` (5.0 = +5%), or ``None`` unless `base` > 0."""
    change = relative_change(current, base)
    return None if change is None else 100 * change
