"""Monthly selection through the engine: halts, delistings, decision schedule, look-ahead.

One synthetic market with a stock that halts mid-month and on a rebalance day, and one that is
delisted, run with `MultiFactor` on two price factors.
"""

from __future__ import annotations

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
from finqc.engine.adapters import MARKET_CAP, MultiFactor
from finqc.models.combine import Component, Composite
from finqc.models.weighting import ModelSchedule, WeightResult
from finqc.strategies.multifactor import MultiFactorParams
from finqc.strategies.overlay import VolTarget
from finqc.strategies.portfolio import monthly_rebalance_sessions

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
    """Records each decision, the previous selection `weights` sees, and what it returns."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.decisions: list[date] = []
        self.seen: dict[date, set[str]] = {}
        self.chosen: dict[date, dict[str, Decimal]] = {}

    def on_close(self, day: BacktestDay) -> dict[str, Decimal] | None:
        self.decisions.append(day.session)
        return super().on_close(day)

    def weights(self, session: date, closes: Any, caps: Any) -> dict[str, Decimal]:
        self.seen[session] = set(self.targets)
        self.chosen[session] = super().weights(session, closes, caps)
        return self.chosen[session]


def run(
    snap: Snapshot,
    schedule: Literal["week_end", "daily_close"] = "week_end",
    **kwargs: Any,
) -> tuple[Any, Recording]:
    on = frozenset(monthly_rebalance_sessions(snap.sessions, snap.next_session))
    strategy = Recording(PARAMS, rebalance_on=on, **kwargs)
    result = backtest(snap, strategy, schedule=schedule, initial_cash=1_000_000,
                      policy=ZERO, detail=True)  # fmt: skip
    assert result.summary["status"] == "completed"
    return result, strategy


@pytest.fixture(scope="module")
def full(tmp_path_factory: pytest.TempPathFactory) -> Snapshot:
    return make_snapshot(tmp_path_factory.mktemp("monthly") / "full")


@pytest.fixture(scope="module")
def plain(full: Snapshot) -> tuple[Any, Recording]:
    return run(full)


def test_holdings_that_stop_trading_leave_before_the_next_rebalance(
    plain: tuple[Any, Recording],
) -> None:
    _, strategy = plain
    index = {d: i for i, d in enumerate(DAYS)}
    assert list(strategy.chosen) == REBALANCES
    assert strategy.seen[REBALANCES[0]] == set()
    dropped_any: set[str] = set()
    for before, session in pairwise(REBALANCES):
        held = set(strategy.chosen[before])
        between = [d for d in strategy.decisions if before < d < session]
        dropped = {s for s in held if any(not traded(s, index[d]) for d in between)}
        assert strategy.seen[session] == held - dropped
        dropped_any |= dropped
    assert {HALT, GONE} <= dropped_any
    # Halted on the rebalance day itself, HALT has no close and is not selected.
    assert HALT not in strategy.chosen[REBALANCES[15]]


def test_scheduled_models_replace_the_params_model(
    full: Snapshot, plain: tuple[Any, Recording]
) -> None:
    reversal_only = MODEL.reweighted({"max_return": 0}, "t_rev@1")

    def schedule(odd: Composite, even: Composite) -> ModelSchedule:
        return ModelSchedule(
            WeightResult(d, odd if i % 2 else even, 0, None, {})
            for i, d in enumerate(REBALANCES)
        )

    same, _ = run(full, models=schedule(MODEL, MODEL))
    assert same.fills == plain[0].fills and same.equity == plain[0].equity
    _, mixed = run(full, models=schedule(MODEL, reversal_only))
    assert mixed.chosen != plain[1].chosen


def test_truncated_and_perturbed_futures_give_the_same_past(
    full: Snapshot, plain: tuple[Any, Recording], tmp_path: Path
) -> None:
    c = REBALANCES[16]
    cut = DAYS.index(c)
    assert LAST_GONE < cut
    variants = {
        "cut": make_snapshot(tmp_path / "cut", cut=cut),
        "noise": make_snapshot(tmp_path / "noise", perturb_after=cut),
    }
    full_result, full_strategy = plain

    def through(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # `batch_id` hashes the snapshot id, which differs by construction.
        return [
            {k: v for k, v in r.items() if k != "batch_id"}
            for r in rows
            if date.fromisoformat(str(r["session"])) <= c
        ]

    expected = {d: w for d, w in full_strategy.chosen.items() if d <= c}
    assert len(expected) == 17
    for name, snap in variants.items():
        result, strategy = run(snap)
        assert {d: w for d, w in strategy.chosen.items() if d <= c} == expected, name
        assert through(result.equity) == through(full_result.equity), name
        assert through(result.fills) == through(full_result.fills), name
        if name == "noise":
            assert strategy.chosen != full_strategy.chosen
    assert len(through(full_result.fills)) > 50


def test_week_end_and_daily_close_select_the_same_names(
    full: Snapshot, plain: tuple[Any, Recording]
) -> None:
    """Checking the overlay every day does not move the monthly selection."""
    _, daily = run(full, schedule="daily_close", vol_target=VolTarget(target=0.15))
    assert len(daily.decisions) > 4 * len(plain[1].decisions)
    assert daily.chosen == plain[1].chosen
