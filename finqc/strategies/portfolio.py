"""Portfolio construction shared by stock strategies: calendar, universe, weights.

Pure functions with no engine dependency. Weighting schemes: `equal_weight_top` (equal weights
on the best scores) and `cap_weights` (`cap_weight@1`, proportional to market cap with an
optional per-name cap).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import ROUND_DOWN, Decimal
from math import ceil, isfinite

WEIGHT_STEP = Decimal("0.00000001")  # Engines accept weights in multiples of 1e-8.
CAP_WEIGHT = "cap_weight@1"
WEIGHTINGS = ("equal", "cap")  # Ways to weight a set of holdings (`holding_weights`).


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


def cap_weights(
    caps: Mapping[str, float | None],
    invested: Decimal,
    max_weight: Decimal | None = None,
) -> dict[str, Decimal]:
    """`cap_weight@1`: weights proportional to market cap, summing to at most `invested`.

    Only positive finite caps count; others get no weight. With `max_weight`, a name whose share
    would exceed it gets exactly `max_weight` and the excess goes to the uncapped names in
    proportion to their caps, repeated until no uncapped name exceeds it. If `max_weight` times
    the number of names is below `invested`, every name gets `max_weight` and the rest stays in
    cash. Weights are rounded down to the engine's weight step (names rounded to zero are
    left out), so equal caps get equal weights and the result does not depend on input order;
    it is keyed largest cap first, ties by ID.
    """
    if not 0 < invested <= 1:
        raise ValueError("invested must be in (0, 1]")
    if max_weight is not None and max_weight <= 0:
        raise ValueError("max_weight must be positive")
    ranked = sorted(
        (-cap, symbol)
        for symbol, cap in caps.items()
        if cap is not None and isfinite(cap) and cap > 0
    )
    size = {symbol: Decimal(-cap) for cap, symbol in ranked}  # Exact binary values.
    capped: set[str] = set()
    while True:
        free = [s for s in size if s not in capped]
        rest = invested - (max_weight or 0) * len(capped)
        total = sum((size[s] for s in free), Decimal(0))
        over = {
            s
            for s in free
            if max_weight is not None and rest * size[s] > max_weight * total
        }
        if not over:
            break
        capped |= over
    exact = {
        s: max_weight
        if s in capped and max_weight is not None
        else rest * size[s] / total
        for s in size
    }
    weights = {
        s: w.quantize(WEIGHT_STEP, rounding=ROUND_DOWN) for s, w in exact.items()
    }
    # Division rounds to the context precision, possibly up; never exceed `invested`.
    excess = sum(weights.values(), Decimal(0)) - invested
    for s in list(weights)[: max(0, ceil(excess / WEIGHT_STEP))]:
        weights[s] -= WEIGHT_STEP
    return {s: w for s, w in weights.items() if w > 0}


def holding_weights(
    symbols: Sequence[str],
    caps: Mapping[str, float | None],
    slots: int,
    invested: Decimal,
    weighting: str = "equal",
    max_weight: Decimal | None = None,
) -> dict[str, Decimal]:
    """Weights on chosen `symbols`: `invested / slots` each (as `equal_weight_top`), or
    `cap_weights` on their `caps` (`max_weight` applies to cap weighting only)."""
    if weighting == "equal":
        weight = (invested / slots).quantize(WEIGHT_STEP, rounding=ROUND_DOWN)
        return {symbol: weight for symbol in symbols}
    if weighting == "cap":
        return cap_weights({s: caps.get(s) for s in symbols}, invested, max_weight)
    raise ValueError(f"weighting must be one of {WEIGHTINGS}")
