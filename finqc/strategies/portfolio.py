"""Portfolio construction shared by stock strategies: calendar, universe, weights.

Pure functions with no engine dependency.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import ROUND_DOWN, Decimal
from math import isfinite

WEIGHT_STEP = Decimal("0.00000001")  # Engines accept weights in multiples of 1e-8.


def is_rebalance(session: date, last_rebalance: date | None) -> bool:
    """Rebalance at the first decision of each calendar month."""
    return last_rebalance is None or (session.year, session.month) != (
        last_rebalance.year,
        last_rebalance.month,
    )


def monthly_rebalance_sessions(
    sessions: Sequence[date], next_session: date
) -> list[date]:
    """First week-end session of each month: TradeMaster's `week_end` rule plus `is_rebalance`.

    A session ends its week when the following session (`next_session` after the last one)
    falls in a different ISO week.
    """
    following = (*sessions[1:], next_session)
    out: list[date] = []
    for session, after in zip(sessions, following, strict=True):
        if session.isocalendar()[:2] == after.isocalendar()[:2]:
            continue
        if is_rebalance(session, out[-1] if out else None):
            out.append(session)
    return out


def select_universe(
    market_caps: Mapping[str, float | None], size: int, skip: int = 0
) -> list[str]:
    """Instruments ranked `skip + 1` to `skip + size` by known positive market cap.

    Ties are broken by ID. `skip=0` takes the largest `size`.
    """
    ranked = sorted(
        (-cap, symbol)
        for symbol, cap in market_caps.items()
        if cap is not None and isfinite(cap) and cap > 0
    )
    return [symbol for _, symbol in ranked[skip : skip + size]]


def drop_untraded(
    targets: Mapping[str, Decimal], latest_close: Mapping[str, float | None]
) -> dict[str, Decimal] | None:
    """Between rebalances, exit targets that have no close today (halted or delisted).

    Returns the reduced targets, or None when every target still trades. Freed weight stays in
    cash until the next rebalance.
    """
    kept = {s: w for s, w in targets.items() if latest_close.get(s) is not None}
    return kept if len(kept) < len(targets) else None


def equal_weight_top(
    scores: Mapping[str, float], holdings: int, invested: Decimal
) -> dict[str, Decimal]:
    """Equal weights summing to at most `invested` on the `holdings` highest finite scores.

    Ties are broken by ID.
    """
    ranked = sorted((-s, symbol) for symbol, s in scores.items() if isfinite(s))
    weight = (invested / holdings).quantize(WEIGHT_STEP, rounding=ROUND_DOWN)
    return {symbol: weight for _, symbol in ranked[:holdings]}
