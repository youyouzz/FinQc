"""Cross-sectional price momentum: as-of market caps and adjusted closes -> target weights.

Pure functions with no engine dependency. The classic 12-1 setup: rank the largest stocks by
their return from 252 sessions ago to 21 sessions ago (skipping the most recent month, which
tends to reverse), hold the top names equally weighted, and rebalance once a month.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, Decimal
from math import isfinite

WEIGHT_STEP = Decimal("0.00000001")  # Engines accept weights in multiples of 1e-8.


@dataclass(frozen=True)
class MomentumParams:
    universe_size: int = 500  # Rank only the largest N eligible stocks by market cap.
    holdings: int = 50
    lookback: int = 252  # Sessions from the start of the formation window to today.
    skip: int = 21  # Most recent sessions excluded from the formation window.
    invested: Decimal = Decimal("0.98")  # Total target weight; the rest stays in cash.

    def __post_init__(self) -> None:
        if not 0 < self.holdings <= self.universe_size:
            raise ValueError("holdings must be positive and at most universe_size")
        if not 0 <= self.skip < self.lookback:
            raise ValueError("skip must be nonnegative and shorter than lookback")
        if not 0 < self.invested <= 1:
            raise ValueError("invested must be in (0, 1]")

    @property
    def window(self) -> int:
        """Closes needed per stock: today plus `lookback` sessions back."""
        return self.lookback + 1


def is_rebalance(session: date, last_rebalance: date | None) -> bool:
    """Rebalance at the first decision of each calendar month."""
    return last_rebalance is None or (session.year, session.month) != (
        last_rebalance.year,
        last_rebalance.month,
    )


def select_universe(market_caps: Mapping[str, float | None], size: int) -> list[str]:
    """The `size` largest instruments with a known positive market cap, ties broken by ID."""
    ranked = sorted(
        (-cap, symbol)
        for symbol, cap in market_caps.items()
        if cap is not None and isfinite(cap) and cap > 0
    )
    return [symbol for _, symbol in ranked[:size]]


def momentum_score(
    closes: Sequence[float | None], params: MomentumParams
) -> float | None:
    """Formation-window return, or None when the stock lacks a usable price history.

    `closes` holds the trailing `params.window` adjusted closes ending today, with missing
    sessions kept as None. The stock must also have a close today, so a halted or delisted
    stock is never bought.
    """
    if len(closes) != params.window:
        return None
    start, end, today = closes[0], closes[-1 - params.skip], closes[-1]
    if start is None or end is None or today is None or start <= 0 or end <= 0:
        return None
    score = end / start - 1
    return score if isfinite(score) else None


def drop_untraded(
    targets: Mapping[str, Decimal], latest_close: Mapping[str, float | None]
) -> dict[str, Decimal] | None:
    """Between rebalances, exit targets that have no close today (halted or delisted).

    Returns the reduced targets, or None when every target still trades. Freed weight stays in
    cash until the next rebalance.
    """
    kept = {s: w for s, w in targets.items() if latest_close.get(s) is not None}
    return kept if len(kept) < len(targets) else None


def momentum_weights(
    closes: Mapping[str, Sequence[float | None]], params: MomentumParams
) -> dict[str, Decimal]:
    """Equal weights on the `holdings` highest-scoring stocks, ties broken by ID."""
    scored = [
        (-score, symbol)
        for symbol, history in closes.items()
        if (score := momentum_score(history, params)) is not None
    ]
    winners = [symbol for _, symbol in sorted(scored)[: params.holdings]]
    weight = (params.invested / params.holdings).quantize(
        WEIGHT_STEP, rounding=ROUND_DOWN
    )
    return {symbol: weight for symbol in winners}
