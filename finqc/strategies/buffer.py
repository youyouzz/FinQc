"""Turnover-reducing portfolio construction (`buffer@1`): a rank buffer and a minimum hold.

The composite scores are unchanged; only the step from scores to holdings differs from
`equal_weight_top`. At each rebalance, with N target holdings, exit rank X >= N and minimum
hold m >= 0 (in rebalances):

1. every previous holding ages by one rebalance;
2. a previous holding without a score today (out of the universe, no close today, too few
   factors) is sold, locked or not;
3. the other previous holdings are kept while their rank is at most X or their age is below m;
4. the remaining slots go to the best-ranked stocks not kept (age 0); they always rank within
   the top N, so a holding sold on rank is never bought back the same day;
5. every holding gets `invested / N`, rounded down to the engine's weight step.

With X = N and m = 0 the holdings are exactly `equal_weight_top`'s. The first rebalance (no
previous holdings) takes the top N. State is the previous intended holdings and their ages, so
it depends only on past decisions, never on fills. Design and tests:
`docs/factor-loop/families/F5-降换手持仓.md` sections 2, 3 and 6.

Pure functions with no engine dependency.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from math import isfinite

from finqc.strategies.portfolio import WEIGHT_STEP

VERSION = "buffer@1"
ACTIONS = ("kept_rank", "kept_locked", "entered", "exited_rank", "exited_forced")


@dataclass(frozen=True, kw_only=True)
class BufferRule:
    """`exit_rank` X (absolute rank, at least the target holdings) and `min_hold` m."""

    version: str = VERSION
    exit_rank: int
    min_hold: int = 0
    entry: str = "fill_best"
    reweight: str = "equal"

    def __post_init__(self) -> None:
        if self.version != VERSION:
            raise ValueError(f"only {VERSION} is implemented")
        if self.exit_rank < 1:
            raise ValueError("exit_rank must be positive")
        if self.min_hold < 0:
            raise ValueError("min_hold must be nonnegative")
        if self.entry != "fill_best":
            raise ValueError("entry must be 'fill_best'")
        if self.reweight != "equal":
            raise ValueError("reweight must be 'equal'")


@dataclass(frozen=True)
class Selection:
    """One rebalance: the new holdings (best rank first), their ages, every scored stock's rank,
    and what happened to each stock involved.

    `kept_rank`: previous holdings ranked within X; `kept_locked`: previous holdings ranked
    below X but still younger than m; `entered`: new holdings; `exited_rank`: previous
    holdings ranked below X and at least m old; `exited_forced`: previous holdings without a
    score today. Each tuple is in rank order (`exited_forced` by symbol).
    """

    holdings: tuple[str, ...]
    ages: dict[str, int]
    ranks: dict[str, int]
    kept_rank: tuple[str, ...]
    kept_locked: tuple[str, ...]
    entered: tuple[str, ...]
    exited_rank: tuple[str, ...]
    exited_forced: tuple[str, ...]


def ranks(scores: Mapping[str, float]) -> dict[str, int]:
    """Rank 1 for the best finite score; ties broken by ID, as in `equal_weight_top`."""
    ranked = sorted((-s, symbol) for symbol, s in scores.items() if isfinite(s))
    return {symbol: i for i, (_, symbol) in enumerate(ranked, start=1)}


def buffered_selection(
    scores: Mapping[str, float],
    previous: Mapping[str, int],
    holdings: int,
    rule: BufferRule,
) -> Selection:
    """Apply `rule` at one rebalance.

    `scores` are today's composite scores (non-finite ones are ignored); `previous` maps the
    previous intended holdings (already without those dropped between rebalances) to the
    rebalances each has been held through.
    """
    if holdings < 1:
        raise ValueError("holdings must be positive")
    if rule.exit_rank < holdings:
        raise ValueError("exit_rank must be at least the target holdings")
    if len(previous) > holdings:
        raise ValueError("more previous holdings than target holdings")
    if any(age < 0 for age in previous.values()):
        raise ValueError("ages must be nonnegative")
    rank = ranks(scores)
    aged = {symbol: age + 1 for symbol, age in previous.items()}
    forced = sorted(s for s in aged if s not in rank)
    scored = sorted((s for s in aged if s in rank), key=rank.__getitem__)
    kept_rank = [s for s in scored if rank[s] <= rule.exit_rank]
    kept_locked = [
        s for s in scored if rank[s] > rule.exit_rank and aged[s] < rule.min_hold
    ]
    kept = set(kept_rank) | set(kept_locked)
    exited_rank = [s for s in scored if s not in kept]
    slots = holdings - len(kept)
    entered = [s for s in sorted(rank, key=rank.__getitem__) if s not in kept][:slots]
    held = sorted([*kept, *entered], key=rank.__getitem__)
    ages = {s: aged[s] if s in kept else 0 for s in held}
    return Selection(
        holdings=tuple(held),
        ages=ages,
        ranks=rank,
        kept_rank=tuple(kept_rank),
        kept_locked=tuple(kept_locked),
        entered=tuple(entered),
        exited_rank=tuple(exited_rank),
        exited_forced=tuple(forced),
    )


def equal_weights(
    symbols: Iterable[str], holdings: int, invested: Decimal
) -> dict[str, Decimal]:
    """`invested / holdings` on each symbol, in the given order, as in `equal_weight_top`."""
    weight = (invested / holdings).quantize(WEIGHT_STEP, rounding=ROUND_DOWN)
    return {symbol: weight for symbol in symbols}
