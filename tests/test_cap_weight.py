"""Market-cap weights (`cap_weight@1`), the whole-universe adapter, and cap-weighted multi-factor."""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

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
from finqc.engine.adapters import MARKET_CAP, MonthlySelection, MultiFactor, Universe
from finqc.models.combine import Component, Composite
from finqc.research.us_equity import weighting_params
from finqc.strategies.multifactor import MultiFactorParams, multifactor_weights
from finqc.strategies.overlay import VolTarget
from finqc.strategies.portfolio import (
    CAP_WEIGHT,
    WEIGHT_STEP,
    cap_weights,
    holding_weights,
    monthly_rebalance_sessions,
    select_universe,
)

INVESTED = Decimal("0.98")
NAN = float("nan")


def total(weights: dict[str, Decimal]) -> Decimal:
    return sum(weights.values(), Decimal(0))


# --- cap_weights ------------------------------------------------------------------------------


def test_weights_are_proportional_to_caps() -> None:
    w = cap_weights({"A": 3.0, "B": 2.0, "C": 1.0}, Decimal("0.6"))
    assert w == {"A": Decimal("0.3"), "B": Decimal("0.2"), "C": Decimal("0.1")}
    w = cap_weights({"A": 7.0, "B": 3.0, "C": 11.0}, INVESTED)
    for s, cap in {"A": 7.0, "B": 3.0, "C": 11.0}.items():
        assert float(w[s]) == pytest.approx(0.98 * cap / 21, abs=1e-8)


def test_bad_caps_get_no_weight() -> None:
    caps = {
        "A": 3.0,
        "B": None,
        "C": NAN,
        "D": 0.0,
        "E": -5.0,
        "F": float("inf"),
        "G": 1.0,
    }
    w = cap_weights(caps, Decimal(1))
    assert w == {"A": Decimal("0.75"), "G": Decimal("0.25")}
    assert cap_weights({"A": None, "B": NAN}, INVESTED) == {}
    assert cap_weights({}, INVESTED) == {}


def test_sum_never_exceeds_invested_and_weights_are_on_the_step() -> None:
    rng = random.Random(7)
    for _ in range(300):
        n = rng.randint(1, 60)
        caps = {f"S{i:02d}": rng.lognormvariate(0, 2) for i in range(n)}
        invested = Decimal(str(round(rng.uniform(0.01, 1), rng.randint(1, 12))))
        cap = rng.choice([None, Decimal(str(round(rng.uniform(0.005, 0.5), 4)))])
        w = cap_weights(caps, invested, cap)
        assert total(w) <= invested
        assert all(v > 0 and v % WEIGHT_STEP == 0 for v in w.values())
        if cap is not None:
            assert all(v <= cap for v in w.values())
        # Rounding loses less than one step per name, unless the cap leaves cash.
        if cap is None or cap * n >= invested:
            assert invested - total(w) < WEIGHT_STEP * (n + 1)


def test_max_weight_caps_and_redistributes_until_stable() -> None:
    # A's share 0.8 is capped at 0.4; the excess makes B (0.6 * 10/20 = 0.3) fine.
    w = cap_weights(
        {"A": 80.0, "B": 10.0, "C": 5.0, "D": 5.0}, Decimal(1), Decimal("0.4")
    )
    assert w == {"A": Decimal("0.4"), "B": Decimal("0.3"), "C": Decimal("0.15"),
                 "D": Decimal("0.15")}  # fmt: skip
    # Capping A pushes B over the cap in a second pass: A, B at 0.3, C and D share 0.4.
    w = cap_weights(
        {"A": 60.0, "B": 25.0, "C": 10.0, "D": 5.0}, Decimal(1), Decimal("0.3")
    )
    assert w["A"] == w["B"] == Decimal("0.3")
    assert float(w["C"]) == pytest.approx(0.4 * 10 / 15, abs=1e-8)
    assert float(w["D"]) == pytest.approx(0.4 * 5 / 15, abs=1e-8)
    assert total(w) <= 1
    # A cap above every share changes nothing.
    caps = {"A": 3.0, "B": 2.0, "C": 1.0}
    assert cap_weights(caps, INVESTED, Decimal("0.9")) == cap_weights(caps, INVESTED)


def test_infeasible_cap_leaves_cash() -> None:
    w = cap_weights({"A": 5.0, "B": 1.0, "C": 1.0}, INVESTED, Decimal("0.2"))
    assert w == {"A": Decimal("0.2"), "B": Decimal("0.2"), "C": Decimal("0.2")}
    # Exactly feasible: everyone at the cap, nothing left.
    w = cap_weights({"A": 5.0, "B": 1.0}, Decimal("0.5"), Decimal("0.25"))
    assert w == {"A": Decimal("0.25"), "B": Decimal("0.25")}


def test_ties_and_input_order_do_not_matter() -> None:
    caps = {"B": 2.0, "A": 2.0, "C": 1.0, "D": 2.0}
    w = cap_weights(caps, INVESTED)
    assert w["A"] == w["B"] == w["D"]
    assert list(w) == ["A", "B", "D", "C"]  # Largest cap first, ties by ID.
    shuffled = dict(reversed(list(caps.items())))
    assert cap_weights(shuffled, INVESTED) == w
    assert list(cap_weights(shuffled, INVESTED)) == list(w)
    w = cap_weights({"A": 1.0, "B": 1.0, "C": 1.0}, Decimal(1))
    assert set(w.values()) == {Decimal("0.33333333")}


def test_validation() -> None:
    with pytest.raises(ValueError):
        cap_weights({"A": 1.0}, Decimal(0))
    with pytest.raises(ValueError):
        cap_weights({"A": 1.0}, Decimal("1.1"))
    with pytest.raises(ValueError):
        cap_weights({"A": 1.0}, INVESTED, Decimal(0))
    with pytest.raises(ValueError):
        holding_weights(["A"], {"A": 1.0}, 1, INVESTED, "inverse")
    with pytest.raises(ValueError):
        Universe(weighting="equal", max_weight=Decimal("0.1"))
    with pytest.raises(ValueError):
        Universe(weighting="value")
    with pytest.raises(ValueError):
        MultiFactor(weighting="cap", max_weight=Decimal(2))


def test_holding_weights_equal_is_the_slot_weight() -> None:
    w = holding_weights(["A", "B"], {}, 3, Decimal("0.9"))
    assert w == {"A": Decimal("0.3"), "B": Decimal("0.3")}
    w = holding_weights(
        ["A", "B"], {"A": 3.0, "B": 1.0, "C": 9.0}, 3, Decimal("0.8"), "cap"
    )
    assert w == {"A": Decimal("0.6"), "B": Decimal("0.2")}


def test_summary_params() -> None:
    assert weighting_params("equal", None) == {}
    assert weighting_params("cap", None) == {
        "holding_weights": CAP_WEIGHT,
        "max_weight": None,
    }
    assert weighting_params("cap", Decimal("0.10")) == {
        "holding_weights": CAP_WEIGHT,
        "max_weight": "0.10",
    }


# --- the adapters on the engine ---------------------------------------------------------------

STOCKS = 10
HALT = "S03"  # No close for a few sessions inside one month.


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    d = start
    while len(days) < count:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


DAYS = weekdays(date(2015, 1, 1), 200)  # About 9 months.
REBALANCES = monthly_rebalance_sessions(DAYS, DAYS[-1] + timedelta(days=3))
R = [DAYS.index(d) for d in REBALANCES]
HALTED = set(range(R[3] + 4, R[3] + 9))


def paths() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(11)
    steps = rng.normal(0.0004, 0.02, (len(DAYS), STOCKS))
    return {f"S{i:02d}": 50 * np.exp(np.cumsum(steps[:, i])) for i in range(STOCKS)}


def make_snapshot(directory: Path) -> Snapshot:
    rows, features = [], []
    for i, d in enumerate(DAYS):
        for symbol, px in paths().items():
            if symbol == HALT and i in HALTED:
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
            cap = 1e9 * (1 + int(symbol[1:])) ** 2 * px[i] / px[0]
            features.append(Feature(symbol, MARKET_CAP, cap, producer._close_time(d)))
    instruments = [
        Instrument(s, venue="nyse", buy_lot_size=1, settlement="t0", currency="USD")
        for s in paths()
    ]
    return Snapshot.create(
        directory,
        sessions=DAYS,
        next_session=DAYS[-1] + timedelta(days=3),
        instruments=instruments,
        daily=rows,
        features=features,
        close_times={d: producer._close_time(d) for d in DAYS},
    )


ZERO = Policy(commission_ppm=0, minimum_commission=0, sell_stamp_duty_ppm=0,
              sse_transfer_fee_ppm=0, buy_cap_ppm=100_000, enforce_price_limits=False)  # fmt: skip
MODEL = Composite("t_short@1", (Component("reversal", 1.0, -1),))
PARAMS = MultiFactorParams(universe_size=8, holdings=4, model=MODEL)


class Recorder:
    """Mixin: each decision's as-of caps and returned targets, and each rebalance's inputs."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.caps: dict[date, dict[str, float | None]] = {}
        self.returned: dict[date, dict[str, Decimal] | None] = {}
        self.chosen: dict[date, dict[str, Decimal]] = {}

    def on_close(self, day: BacktestDay) -> dict[str, Decimal] | None:
        self.caps[day.session] = dict(day.scores(MARKET_CAP))
        out = super().on_close(day)  # type: ignore[misc]
        self.returned[day.session] = out
        return out  # type: ignore[no-any-return]

    def weights(self, session: date, closes: Any, caps: Any) -> dict[str, Decimal]:
        out = super().weights(session, closes, caps)  # type: ignore[misc]
        self.chosen[session] = out
        return out  # type: ignore[no-any-return]


class RecordingUniverse(Recorder, Universe):
    pass


class RecordingMultiFactor(Recorder, MultiFactor):
    pass


class Reference(MonthlySelection):
    """`MultiFactor.weights` before cap weighting existed (prices only)."""

    def __init__(self, params: MultiFactorParams, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params = params
        self.universe_size = params.universe_size
        self.window = params.window

    def weights(self, session: date, closes: Any, caps: Any) -> dict[str, Decimal]:
        return multifactor_weights(closes, self.params, None)


def run(snap: Snapshot, strategy: MonthlySelection) -> Any:
    result = backtest(snap, strategy, schedule="week_end", initial_cash=1_000_000,
                      policy=ZERO, detail=True)  # fmt: skip
    assert result.summary["status"] == "completed"
    return result


def same_run(left: Any, right: Any) -> bool:
    return bool(left.fills == right.fills and left.equity == right.equity)


@pytest.fixture(scope="module")
def snap(tmp_path_factory: pytest.TempPathFactory) -> Snapshot:
    return make_snapshot(tmp_path_factory.mktemp("cap_weight") / "snap")


@pytest.fixture(scope="module")
def on(snap: Snapshot) -> frozenset[date]:
    return frozenset(monthly_rebalance_sessions(snap.sessions, snap.next_session))


def traded_on(session: date) -> set[str]:
    i = DAYS.index(session)
    return {s for s in paths() if not (s == HALT and i in HALTED)}


def test_universe_holds_every_name_and_cap_weights_follow_caps(
    snap: Snapshot, on: frozenset[date]
) -> None:
    strategy = RecordingUniverse(universe_size=50, weighting="cap", rebalance_on=on)
    result = run(snap, strategy)
    assert sorted(strategy.chosen) == REBALANCES
    for session, chosen in strategy.chosen.items():
        assert set(chosen) == traded_on(session) == set(paths())
        caps = {s: strategy.caps[session][s] for s in chosen}
        assert chosen == cap_weights(caps, INVESTED)
        assert strategy.returned[session] == chosen
        # Bigger company, bigger weight.
        order = sorted(chosen, key=lambda s: caps[s] or 0)
        assert [chosen[s] for s in order] == sorted(chosen.values())
    bought = {f["instrument_id"] for f in result.fills if f["side"] == "buy"}
    assert bought == set(paths())


def test_universe_takes_the_ranked_slice_and_equal_weights(
    snap: Snapshot, on: frozenset[date]
) -> None:
    strategy = RecordingUniverse(universe_size=4, universe_skip=2, rebalance_on=on)
    run(snap, strategy)
    for session, chosen in strategy.chosen.items():
        assert list(chosen) == select_universe(strategy.caps[session], 4, 2)
        assert set(chosen.values()) == {(INVESTED / 4).quantize(WEIGHT_STEP)}


def test_universe_drops_halted_names_until_the_next_rebalance(
    snap: Snapshot, on: frozenset[date]
) -> None:
    strategy = RecordingUniverse(
        universe_size=50, weighting="cap", max_weight=Decimal("0.2"), rebalance_on=on
    )
    run(snap, strategy)
    first_halt = min(d for d in strategy.returned if DAYS.index(d) in HALTED)
    reduced = strategy.returned[first_halt]
    before = strategy.chosen[REBALANCES[3]]
    assert reduced == {
        s: w for s, w in before.items() if s != HALT
    }  # Freed weight: cash.
    assert all(w <= Decimal("0.2") for w in before.values())
    assert HALT in strategy.chosen[REBALANCES[4]]


def test_universe_overlay_scales_the_selection(
    snap: Snapshot, on: frozenset[date]
) -> None:
    vol = VolTarget(target=0.05)  # Far below the market's volatility: cut exposure.
    strategy = RecordingUniverse(
        universe_size=50, weighting="cap", vol_target=vol, rebalance_on=on
    )
    run(snap, strategy)
    assert strategy.applied is not None and strategy.applied < 1
    last = REBALANCES[-1]
    out = strategy.returned[last]
    assert out is not None and set(out) == set(strategy.chosen[last])
    assert total(out) < total(strategy.chosen[last])


def test_default_multifactor_is_unchanged_and_cap_weighting_reweights_the_same_names(
    snap: Snapshot, on: frozenset[date]
) -> None:
    reference = run(snap, Reference(PARAMS, rebalance_on=on))
    assert len(reference.fills) > 20
    assert same_run(run(snap, MultiFactor(PARAMS, rebalance_on=on)), reference)
    assert same_run(
        run(snap, MultiFactor(PARAMS, rebalance_on=on, weighting="equal")), reference
    )
    equal = RecordingMultiFactor(PARAMS, rebalance_on=on)
    cap = RecordingMultiFactor(PARAMS, rebalance_on=on, weighting="cap")
    run(snap, equal)
    assert not same_run(run(snap, cap), reference)
    for session, chosen in cap.chosen.items():
        assert set(chosen) == set(equal.chosen[session])
        caps = {s: cap.caps[session][s] for s in chosen}
        assert chosen == cap_weights(caps, PARAMS.invested)
