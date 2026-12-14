"""Rank buffer and minimum hold (`buffer@1`, `docs/factor-loop/families/F5-降换手持仓.md` section 6)."""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pytest
from trademaster.backtest import (
    BacktestDay,
    DailyPrice,
    Feature,
    Instrument,
    Policy,
    Snapshot,
    backtest,
)

from finqc.engine import snapshot as producer
from finqc.engine.adapters import MARKET_CAP, MonthlySelection, MultiFactor
from finqc.models.combine import Component, Composite
from finqc.models.weighting import ModelSchedule, WeightResult
from finqc.research.us_equity import buffer_rule, construction_path, selection_rows
from finqc.strategies.buffer import (
    BufferRule,
    Selection,
    buffered_selection,
    equal_weights,
)
from finqc.strategies.multifactor import MultiFactorParams, multifactor_weights
from finqc.strategies.overlay import VolTarget
from finqc.strategies.portfolio import equal_weight_top, monthly_rebalance_sessions

INVESTED = Decimal("0.98")


def kept(sel: Selection) -> set[str]:
    return set(sel.kept_rank) | set(sel.kept_locked)


def by_rank(n: int) -> dict[str, float]:
    """`n` stocks R01 (best) to Rn with distinct scores."""
    return {f"R{i:02d}": float(n - i) for i in range(1, n + 1)}


# --- 1. the same as the top N with X = N and m = 0 ----------------------------------------------


def random_case(rng: random.Random) -> tuple[dict[str, float], dict[str, int], int]:
    n = rng.randint(0, 80)
    holdings = rng.randint(1, 20)
    scores: dict[str, float] = {}
    for i in range(n):
        u = rng.random()
        if u < 0.1:
            scores[f"S{i:03d}"] = float("nan")
        elif u < 0.12:
            scores[f"S{i:03d}"] = rng.choice([float("inf"), float("-inf")])
        else:
            scores[f"S{i:03d}"] = round(rng.uniform(-0.5, 0.5), 1)  # Many ties.
    pool = [f"S{i:03d}" for i in range(90)]  # Some previous holdings have no score.
    previous = {
        s: rng.randint(0, 6) for s in rng.sample(pool, rng.randint(0, holdings))
    }
    return scores, previous, holdings


def test_exit_at_holdings_without_lock_is_the_top_n() -> None:
    rng = random.Random(20261214)
    for _ in range(1000):
        scores, previous, holdings = random_case(rng)
        rule = BufferRule(exit_rank=holdings, min_hold=0)
        sel = buffered_selection(scores, previous, holdings, rule)
        top = equal_weight_top(scores, holdings, INVESTED)
        assert set(sel.holdings) == set(top)
        weights = equal_weights(sel.holdings, holdings, INVESTED)
        assert list(weights.items()) == list(top.items())  # Same order and values.
        assert not sel.kept_locked


def test_first_rebalance_is_the_top_n() -> None:
    scores = by_rank(30)
    sel = buffered_selection(scores, {}, 5, BufferRule(exit_rank=20, min_hold=3))
    assert sel.holdings == ("R01", "R02", "R03", "R04", "R05")
    assert sel.entered == sel.holdings
    assert sel.ages == dict.fromkeys(sel.holdings, 0)


# --- 2. buffer boundary -------------------------------------------------------------------------


def test_buffer_keeps_rank_x_and_sells_rank_x_plus_one() -> None:
    scores = by_rank(20)
    rule = BufferRule(exit_rank=8)
    sel = buffered_selection(scores, {"R08": 2, "R09": 2, "R02": 0}, 5, rule)
    assert sel.kept_rank == ("R02", "R08")
    assert sel.exited_rank == ("R09",)
    # The fill takes the best of the stocks not kept, all within the top N.
    assert sel.entered == ("R01", "R03", "R04")
    assert all(sel.ranks[s] <= 5 for s in sel.entered)
    assert "R09" not in sel.holdings  # Sold on rank, not bought back the same day.
    assert sel.holdings == ("R01", "R02", "R03", "R04", "R08")
    assert sel.ages == {"R01": 0, "R02": 1, "R03": 0, "R04": 0, "R08": 3}


def test_holdings_are_at_most_the_scored_stocks() -> None:
    scores = {"A": 0.3, "B": float("nan"), "C": 0.1, "D": 0.2}
    sel = buffered_selection(scores, {"E": 1}, 5, BufferRule(exit_rank=10))
    assert sel.holdings == ("A", "D", "C")
    assert sel.exited_forced == ("E",)
    assert sel.ranks == {"A": 1, "D": 2, "C": 3}


def test_ties_rank_by_id() -> None:
    sel = buffered_selection(
        {"B": 0.1, "A": 0.1, "C": 0.2}, {}, 2, BufferRule(exit_rank=2)
    )
    assert sel.ranks == {"C": 1, "A": 2, "B": 3}
    assert sel.holdings == ("C", "A")


# --- 3. minimum hold ----------------------------------------------------------------------------


def test_lock_holds_until_age_m_then_applies_the_rank_rule() -> None:
    scores = by_rank(40)
    rule = BufferRule(exit_rank=6, min_hold=3)
    # Ages before this rebalance 0 and 1 become 1 and 2: below m, kept however bad the rank.
    sel = buffered_selection(scores, {"R40": 0, "R30": 1, "R20": 2}, 5, rule)
    assert sel.kept_locked == ("R30", "R40")
    assert sel.exited_rank == ("R20",)  # Age 3 = m: the rank rule applies.
    assert sel.ages["R40"] == 1 and sel.ages["R30"] == 2
    assert sel.holdings == ("R01", "R02", "R03", "R30", "R40")
    # A locked holding ranked within X counts as kept on rank.
    sel = buffered_selection(scores, {"R06": 0}, 5, rule)
    assert sel.kept_rank == ("R06",) and not sel.kept_locked


def test_locked_holding_without_a_score_is_sold() -> None:
    scores = by_rank(10)
    sel = buffered_selection(
        scores, {"GONE": 0, "R09": 0}, 5, BufferRule(exit_rank=5, min_hold=3)
    )
    assert sel.exited_forced == ("GONE",)
    assert sel.kept_locked == ("R09",)
    assert "GONE" not in sel.holdings and "GONE" not in sel.ages


def test_ages_count_rebalances_and_restart_after_an_exit() -> None:
    rule = BufferRule(exit_rank=5, min_hold=2)
    good, bad = by_rank(20), {**by_rank(20), "R03": -100.0}
    path = [good, good, bad, bad, good]
    previous: dict[str, int] = {}
    ages = []
    for scores in path:
        sel = buffered_selection(scores, previous, 5, rule)
        ages.append(sel.ages.get("R03"))
        previous = sel.ages
    # Bought, kept at age 1 < m, sold on rank at age 2 = m, then bought back at age 0.
    assert ages == [0, 1, None, None, 0]
    rule = BufferRule(exit_rank=5, min_hold=3)
    previous, ages, r06 = {}, [], []
    for scores in [*path, good, good, good]:
        sel = buffered_selection(scores, previous, 5, rule)
        ages.append(sel.ages.get("R03"))
        r06.append(sel.ages.get("R06"))
        previous = sel.ages
    # Locked at age 2 < 3, sold at 3. R06 replaces it and is itself locked (ranked 6 > X)
    # until age 3, when R03 comes back at age 0.
    assert ages == [0, 1, 2, None, None, None, 0, 1]
    assert r06 == [None, None, None, 0, 1, 2, None, None]


# --- 4. monotonicity, 5. determinism ------------------------------------------------------------


def test_kept_set_grows_with_exit_rank_and_min_hold() -> None:
    rng = random.Random(7)
    for _ in range(300):
        scores, previous, holdings = random_case(rng)
        exits = sorted(rng.sample(range(holdings, holdings + 60), 3))
        holds = sorted(rng.sample(range(8), 3))
        for m in holds:
            sets = [
                kept(buffered_selection(scores, previous, holdings, BufferRule(exit_rank=x, min_hold=m)))
                for x in exits
            ]  # fmt: skip
            assert sets[0] <= sets[1] <= sets[2]
        for x in exits:
            sets = [
                kept(buffered_selection(scores, previous, holdings, BufferRule(exit_rank=x, min_hold=m)))
                for m in holds
            ]  # fmt: skip
            assert sets[0] <= sets[1] <= sets[2]


def test_dict_order_does_not_matter() -> None:
    rng = random.Random(11)
    for _ in range(200):
        scores, previous, holdings = random_case(rng)
        rule = BufferRule(
            exit_rank=holdings + rng.randint(0, 10), min_hold=rng.randint(0, 3)
        )
        expected = buffered_selection(scores, previous, holdings, rule)
        s_items, p_items = list(scores.items()), list(previous.items())
        rng.shuffle(s_items)
        rng.shuffle(p_items)
        assert (
            buffered_selection(dict(s_items), dict(p_items), holdings, rule) == expected
        )


def test_validation() -> None:
    with pytest.raises(ValueError):
        BufferRule(exit_rank=10, min_hold=-1)
    with pytest.raises(ValueError):
        BufferRule(exit_rank=10, entry="other")
    with pytest.raises(ValueError):
        BufferRule(exit_rank=10, reweight="drift")
    with pytest.raises(ValueError):
        BufferRule(version="buffer@2", exit_rank=10)
    with pytest.raises(ValueError):
        buffered_selection(by_rank(10), {}, 5, BufferRule(exit_rank=4))
    with pytest.raises(ValueError):
        buffered_selection(
            by_rank(10), dict.fromkeys("ABC", 0), 2, BufferRule(exit_rank=4)
        )
    with pytest.raises(ValueError):
        MultiFactor(MultiFactorParams(universe_size=40, holdings=5, model=MODEL),
                    construction=BufferRule(exit_rank=4))  # fmt: skip


# --- command line -----------------------------------------------------------------------------


def test_command_line_rule_and_params() -> None:
    assert buffer_rule(None, None, 50) is None
    rule = buffer_rule(75, None, 50)
    assert rule == buffer_rule(75, 0, 50)
    assert rule is not None
    assert dict(rule.__dict__) == {
        "version": "buffer@1",
        "exit_rank": 75,
        "min_hold": 0,
        "entry": "fill_best",
        "reweight": "equal",
    }
    assert buffer_rule(None, 3, 50) == BufferRule(exit_rank=50, min_hold=3)
    with pytest.raises(ValueError):
        buffer_rule(40, None, 50)


def test_selection_rows_and_path() -> None:
    rule = BufferRule(exit_rank=3, min_hold=2)
    first = buffered_selection({"A": 3.0, "B": 2.0, "C": 1.0, "D": 0.0}, {}, 2, rule)
    second = buffered_selection(
        {"C": 3.0, "D": 2.0, "A": 1.0, "E": 0.5}, first.ages, 2, rule
    )
    log = [(date(2020, 1, 3), first), (date(2020, 2, 7), second)]
    assert (
        second.kept_rank == ("A",)
        and second.kept_locked == ()
        and second.exited_forced == ("B",)
    )
    rows = selection_rows(log)
    assert rows[2:] == [
        {"session": "2020-02-07", "symbol": "A", "rank": 3, "age": 1, "action": "kept_rank"},
        {"session": "2020-02-07", "symbol": "C", "rank": 1, "age": 0, "action": "entered"},
        {"session": "2020-02-07", "symbol": "B", "rank": "", "age": 1, "action": "exited_forced"},
    ]  # fmt: skip
    path = construction_path(log, 2)
    assert path["mean_entered"] == 1
    assert path["mean_holding_rank"] == 2
    assert path["mean_share_ranked_beyond_holdings"] == 0.5
    assert path["exited_forced"] == 1


# --- 6 to 10. the adapter on a synthetic snapshot ---------------------------------------------

STOCKS = 60
UNIVERSE = 40
HOLD = 5
HALT = "S03"  # Halted mid-month for two weeks, and again on one rebalance day.
GONE = "S07"  # Delisted in the middle of a month.
MODEL = Composite(
    "t_short@1",
    (Component("reversal", 1.0, -1), Component("max_return", 1.0, -1)),
    min_coverage=0.5,  # Either factor will do, so a stock is scored again soon after a halt.
)
RULE = BufferRule(exit_rank=HOLD + 5, min_hold=2)


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    d = start
    while len(days) < count:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


DAYS = weekdays(date(2015, 1, 1), 440)  # About 20 months.
REBALANCES = monthly_rebalance_sessions(DAYS, DAYS[-1] + timedelta(days=3))
R = [DAYS.index(d) for d in REBALANCES]
HALTED = {*range(R[6] + 8, R[6] + 14), R[15]}  # Session indices without a HALT row.
LAST_GONE = R[14] + 8
CASHOUT = 21  # `finqc.engine.snapshot.Rules.cashout`.


def traded(symbol: str, i: int) -> bool:
    halted = symbol == HALT and i in HALTED
    return not halted and not (symbol == GONE and i > LAST_GONE)


def market(perturb_after: int | None = None) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(2026)
    drift = rng.normal(0.0003, 0.0006, STOCKS)
    vol = rng.uniform(0.01, 0.04, STOCKS)
    steps = rng.normal(drift, vol, (len(DAYS), STOCKS))
    paths = {f"S{i:02d}": 50 * np.exp(np.cumsum(steps[:, i])) for i in range(STOCKS)}
    # Smooth decliners score well on both short-term factors, so they are usually held.
    paths[HALT] = 50 * np.exp(-0.002 * np.arange(len(DAYS)))
    paths[GONE] = 40 * np.exp(-0.0015 * np.arange(len(DAYS)))
    if perturb_after is not None:
        noise = np.random.default_rng(99)
        for px in paths.values():
            px[perturb_after + 1 :] = noise.uniform(
                1, 200, len(DAYS) - perturb_after - 1
            )
    return paths


def make_snapshot(
    directory: Path, cut: int | None = None, perturb_after: int | None = None
) -> Snapshot:
    """The synthetic market through session index `cut`, or with every price and market cap
    after `perturb_after` replaced by random numbers."""
    last = len(DAYS) - 1 if cut is None else cut
    days = DAYS[: last + 1]
    paths = market(perturb_after)
    caps_noise = np.random.default_rng(5)
    rows, features = [], []
    for i, d in enumerate(days):
        for symbol, px in paths.items():
            if symbol == GONE and i > LAST_GONE:
                # Sell-only at the last close, as `finqc.engine.snapshot` writes it.
                if i <= LAST_GONE + CASHOUT:
                    final = Decimal(str(round(px[LAST_GONE], 4)))
                    rows.append(
                        DailyPrice(d, symbol, final, final, buy_at_open="no",
                                   buy_reason="delisted", evidence="synthetic cash-out")
                    )  # fmt: skip
                continue
            if not traded(symbol, i):  # A halt, as `finqc.engine.snapshot` writes one.
                rows.append(
                    DailyPrice(d, symbol, None, None, buy_at_open="no", sell_at_open="no",
                               buy_reason="no_price", sell_reason="no_price",
                               evidence="synthetic halt", suspended=True)
                )  # fmt: skip
                continue
            price = Decimal(str(round(px[i], 4)))
            rows.append(
                DailyPrice(d, symbol, price, price, evidence="synthetic",
                           adjusted_close=float(px[i]))
            )  # fmt: skip
            size = (30 if symbol in (HALT, GONE) else 1) * (1 + int(symbol[1:]))
            cap = 1e9 * size * px[i] / px[0]
            if perturb_after is not None and i > perturb_after:
                cap = 1e9 * caps_noise.uniform(1, 100)
            features.append(Feature(symbol, MARKET_CAP, cap, producer._close_time(d)))
    following = DAYS[last + 1] if last + 1 < len(DAYS) else days[-1] + timedelta(days=3)
    instruments = [
        Instrument(s, venue="nyse", buy_lot_size=1, settlement="t0", currency="USD",
                   delisted_on=DAYS[LAST_GONE + CASHOUT + 1] if s == GONE else None)
        for s in paths
    ]  # fmt: skip
    return Snapshot.create(
        directory,
        sessions=days,
        next_session=following,
        instruments=instruments,
        daily=rows,
        features=features,
        close_times={d: producer._close_time(d) for d in days},
    )


ZERO = Policy(commission_ppm=0, minimum_commission=0, sell_stamp_duty_ppm=0,
              sse_transfer_fee_ppm=0, buy_cap_ppm=100_000, enforce_price_limits=False)  # fmt: skip
PARAMS = MultiFactorParams(universe_size=UNIVERSE, holdings=HOLD, model=MODEL)


class Recording(MultiFactor):
    """Records each decision session and the previous selection `weights` sees."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.decisions: list[date] = []
        self.seen: dict[date, set[str]] = {}

    def on_close(self, day: BacktestDay) -> dict[str, Decimal] | None:
        self.decisions.append(day.session)
        return super().on_close(day)

    def weights(self, session: date, closes: Any, caps: Any) -> dict[str, Decimal]:
        self.seen[session] = set(self.targets)
        return super().weights(session, closes, caps)


class Reference(MonthlySelection):
    """`MultiFactor.weights` as it was before `construction` (prices only, no models)."""

    def __init__(self, params: MultiFactorParams, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params = params
        self.universe_size = params.universe_size
        self.window = params.window

    def weights(self, session: date, closes: Any, caps: Any) -> dict[str, Decimal]:
        return multifactor_weights(closes, self.params, None)


def run(
    snap: Snapshot,
    strategy: MonthlySelection,
    schedule: Literal["week_end", "daily_close"] = "week_end",
) -> Any:
    result = backtest(snap, strategy, schedule=schedule, initial_cash=1_000_000,
                      policy=ZERO, detail=True)  # fmt: skip
    assert result.summary["status"] == "completed"
    return result


def same_run(left: Any, right: Any) -> bool:
    return left.fills == right.fills and left.equity == right.equity


def rebalance_on(snap: Snapshot) -> frozenset[date]:
    return frozenset(monthly_rebalance_sessions(snap.sessions, snap.next_session))


@pytest.fixture(scope="module")
def full(tmp_path_factory: pytest.TempPathFactory) -> Snapshot:
    return make_snapshot(tmp_path_factory.mktemp("buffer") / "full")


@pytest.fixture(scope="module")
def buffered(full: Snapshot) -> tuple[Any, Recording]:
    strategy = Recording(PARAMS, rebalance_on=rebalance_on(full), construction=RULE)
    return run(full, strategy), strategy


def test_the_synthetic_market_exercises_every_branch(
    buffered: tuple[Any, Recording],
) -> None:
    _, strategy = buffered
    log = [sel for _, sel in strategy.selection_log]
    assert len(log) == len(REBALANCES) >= 19
    assert sum(len(s.holdings) == HOLD for s in log) >= 17
    assert any(sel.ranks[s] > HOLD for sel in log for s in sel.kept_rank)
    assert sum(len(s.kept_locked) for s in log) >= 3
    assert sum(len(s.exited_rank) for s in log) >= 10
    forced = [(d, s) for d, sel in strategy.selection_log for s in sel.exited_forced]
    assert (REBALANCES[15], HALT) in forced  # Halted on the rebalance day itself.


def test_weights_sees_the_previous_selection_less_dropped_holdings(
    buffered: tuple[Any, Recording],
) -> None:
    """`_select` calls `weights` before it assigns the new targets (section 6, item 6)."""
    _, strategy = buffered
    index = {d: i for i, d in enumerate(DAYS)}
    log = strategy.selection_log
    assert [d for d, _ in log] == REBALANCES
    assert strategy.seen[REBALANCES[0]] == set()
    dropped_any: set[str] = set()
    for (before, prev), (session, sel) in pairwise(log):
        between = [d for d in strategy.decisions if before < d < session]
        dropped = {
            s for s in prev.holdings if any(not traded(s, index[d]) for d in between)
        }
        assert strategy.seen[session] == set(prev.holdings) - dropped
        # The rule's previous holdings are exactly those targets.
        involved = {
            *sel.kept_rank,
            *sel.kept_locked,
            *sel.exited_rank,
            *sel.exited_forced,
        }
        assert involved == strategy.seen[session]
        dropped_any |= dropped
    assert {HALT, GONE} <= dropped_any
    # HALT was held into its mid-month halt and is not a previous holding at the next
    # rebalance; when it is next held, it is a new holding of age 0.
    assert HALT in log[6][1].holdings
    assert HALT not in strategy.seen[REBALANCES[7]]
    back = next(sel for _, sel in log[7:] if HALT in sel.holdings)
    assert HALT in back.entered and back.ages[HALT] == 0


def test_no_construction_and_exit_at_holdings_reproduce_the_engine_run(
    full: Snapshot, buffered: tuple[Any, Recording]
) -> None:
    on = rebalance_on(full)
    reference = run(full, Reference(PARAMS, rebalance_on=on))
    assert len(reference.fills) > 50
    assert same_run(run(full, MultiFactor(PARAMS, rebalance_on=on)), reference)
    assert same_run(
        run(full, MultiFactor(PARAMS, rebalance_on=on, construction=None)), reference
    )
    exact = MultiFactor(
        PARAMS, rebalance_on=on, construction=BufferRule(exit_rank=HOLD, min_hold=0)
    )
    assert same_run(run(full, exact), reference)
    assert len(exact.selection_log) == len(REBALANCES)
    # The buffer does change the run, and buys fewer names than the top N.
    result, strategy = buffered
    assert not same_run(result, reference)
    entered = sum(len(sel.entered) for _, sel in strategy.selection_log)
    assert entered < sum(len(sel.entered) for _, sel in exact.selection_log)


def test_construction_scores_with_the_scheduled_model(full: Snapshot) -> None:
    """With both `models` and `construction`, the buffer ranks by the scheduled composite."""
    on = rebalance_on(full)
    reversal_only = MODEL.reweighted({"max_return": 0}, "t_rev@1")
    models = ModelSchedule(
        WeightResult(d, MODEL if i % 2 else reversal_only, 0, None, {})
        for i, d in enumerate(sorted(on))
    )
    plain = run(full, MultiFactor(PARAMS, rebalance_on=on))
    weighted = run(full, MultiFactor(PARAMS, rebalance_on=on, models=models))
    assert not same_run(weighted, plain)
    both = MultiFactor(PARAMS, rebalance_on=on, models=models,
                       construction=BufferRule(exit_rank=HOLD, min_hold=0))  # fmt: skip
    assert same_run(run(full, both), weighted)


def test_truncated_and_perturbed_futures_give_the_same_past(
    full: Snapshot, buffered: tuple[Any, Recording], tmp_path: Path
) -> None:
    c = REBALANCES[16]
    cut = DAYS.index(c)
    assert LAST_GONE < cut
    variants = {
        "cut": make_snapshot(tmp_path / "cut", cut=cut),
        "noise": make_snapshot(tmp_path / "noise", perturb_after=cut),
    }
    full_result, full_strategy = buffered

    def through(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # `batch_id` hashes the snapshot id, which differs by construction.
        return [
            {k: v for k, v in r.items() if k != "batch_id"}
            for r in rows
            if date.fromisoformat(str(r["session"])) <= c
        ]

    expected = [(d, sel) for d, sel in full_strategy.selection_log if d <= c]
    assert len(expected) == 17
    for name, snap in variants.items():
        strategy = MultiFactor(
            PARAMS, rebalance_on=rebalance_on(snap), construction=RULE
        )
        result = run(snap, strategy)
        assert [(d, s) for d, s in strategy.selection_log if d <= c] == expected, name
        assert through(result.equity) == through(full_result.equity), name
        assert through(result.fills) == through(full_result.fills), name
        if name == "noise":
            assert strategy.selection_log[17:] != full_strategy.selection_log[17:]
    assert len(through(full_result.fills)) > 50


def test_week_end_and_daily_close_select_the_same_names(
    full: Snapshot, buffered: tuple[Any, Recording]
) -> None:
    """Section 6, item 10. Every halt here spans a week end, so both schedules drop it before
    the next rebalance; a halt that starts and ends between two week ends would be dropped only
    by `daily_close`, and the stock would then come back as a new holding (age 0)."""
    _, week_end = buffered
    daily = MultiFactor(PARAMS, rebalance_on=rebalance_on(full), construction=RULE,
                        vol_target=VolTarget(target=0.15))  # fmt: skip
    run(full, daily, schedule="daily_close")
    assert daily.selection_log == week_end.selection_log
