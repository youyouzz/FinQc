"""Stock factors, their combination, and the multi-factor strategy on the engine."""

from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from trademaster.backtest import (
    DailyPrice,
    Feature,
    Instrument,
    Policy,
    Snapshot,
    backtest,
)

from finqc.engine import snapshot as producer
from finqc.engine.adapters import MARKET_CAP, MultiFactor
from finqc.features import stock
from finqc.models.combine import US_PRICE, Component, Composite, rank_scores
from finqc.strategies.momentum import MomentumParams, momentum_weights
from finqc.strategies.multifactor import MultiFactorParams, multifactor_weights

CLOSE = pd.Series([10.0, 11, 12, 9, 13])


# --- stock factors ----------------------------------------------------------------------------


def test_stock_factor_examples() -> None:
    assert stock.momentum(CLOSE, 3, 1).iloc[-1] == pytest.approx(9 / 11 - 1)
    assert stock.reversal(CLOSE, 2).iloc[-1] == pytest.approx(13 / 12 - 1)
    assert stock.high_proximity(CLOSE, 3, 2).tolist()[2:] == pytest.approx([1, 0.75, 1])
    assert stock.max_return(CLOSE, 2, 2).iloc[-1] == pytest.approx(13 / 9 - 1)
    returns = [12 / 11 - 1, 9 / 12 - 1, 13 / 9 - 1]
    assert stock.volatility(CLOSE, 3, 2).iloc[-1] == pytest.approx(
        float(np.std(returns, ddof=1)) * math.sqrt(252)
    )


def test_stock_factors_need_a_close_today() -> None:
    halted = CLOSE.copy()
    halted.iloc[-1] = np.nan
    for name, fn in stock.FACTORS.items():
        assert np.isnan(fn(halted.to_frame()).to_numpy()[-1, 0]), name


def test_panel_matches_one_stock_at_a_time() -> None:
    rng = np.random.default_rng(3)
    panel = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.02, (300, 3)), axis=0)),
        columns=list("ABC"),
    )
    panel.iloc[rng.choice(300, 20, replace=False), 1] = np.nan
    # Cross-sectional factors depend on the whole panel (tests/test_residual_factors.py).
    names = tuple(n for n in stock.FACTORS if n not in stock.CROSS_SECTIONAL)
    latest = stock.latest(panel, names)
    for name in names:
        fn = stock.FACTORS[name]
        for symbol in panel:
            expected = fn(panel[[symbol]]).to_numpy()[-1, 0]
            actual = latest[name].to_numpy()[list(latest.index).index(symbol)]
            assert (np.isnan(expected) and np.isnan(actual)) or actual == pytest.approx(
                expected
            )


# --- combination ------------------------------------------------------------------------------


def test_rank_scores_flip_low_is_good_factors_and_drop_incomplete_stocks() -> None:
    model = Composite(
        "t@1", (Component("momentum", 2, +1), Component("volatility", 1, -1))
    )
    values = pd.DataFrame(
        {"momentum": [0.3, 0.1, 0.2, 0.5], "volatility": [0.2, 0.1, 0.3, np.nan]},
        index=list("ABCD"),
    )
    scores = rank_scores(values, model)
    assert list(scores.index) == ["A", "B", "C"]  # D lacks volatility.
    # Momentum ranks A 1.0, B 1/3, C 2/3; low volatility ranks B 1.0, A 2/3, C 1/3.
    expected = {
        "A": (2 * (1 - 0.5) + (2 / 3 - 0.5)) / 3,
        "B": (2 * (1 / 3 - 0.5) + (1 - 0.5)) / 3,
        "C": (2 * (2 / 3 - 0.5) + (1 / 3 - 0.5)) / 3,
    }
    assert scores.to_dict() == pytest.approx(expected)
    # A zero weight takes the factor out entirely, including its missing values.
    only = model.reweighted({"volatility": 0}, "t@2")
    assert list(rank_scores(values, only).sort_values().index) == ["B", "C", "A", "D"]


def test_composite_validation() -> None:
    with pytest.raises(ValueError):
        Component("momentum", 1, 0)
    with pytest.raises(ValueError):
        Composite("x@1", (Component("momentum", 0),))
    with pytest.raises(ValueError):
        Composite("x@1", (Component("momentum"), Component("momentum")))
    with pytest.raises(ValueError):
        US_PRICE.reweighted({"value": 1}, "x@2")
    with pytest.raises(ValueError):
        MultiFactorParams(model=Composite("x@1", (Component("dividend_yield"),)))


# --- strategy core ----------------------------------------------------------------------------


def test_momentum_only_composite_picks_the_momentum_portfolio() -> None:
    rng = np.random.default_rng(11)
    paths = 100 * np.exp(
        np.cumsum(rng.normal(0.0003, 0.02, (stock.WINDOW, 40)), axis=0)
    )
    closes: dict[str, list[float | None]] = {
        f"S{i:02d}": list(paths[:, i]) for i in range(40)
    }
    closes["S00"][-1] = None  # Halted today: never selected.
    momentum_only = US_PRICE.reweighted(
        {f: 0.0 for f in US_PRICE.factors if f != "momentum"}, "momentum_only@1"
    )
    params = MultiFactorParams(universe_size=40, holdings=10, model=momentum_only)
    picked = multifactor_weights(closes, params)
    assert picked == momentum_weights(
        closes, MomentumParams(universe_size=40, holdings=10)
    )
    assert "S00" not in picked
    assert sum(picked.values()) <= Decimal("0.98")


# --- adapter on the engine ---------------------------------------------------------------------


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    d = start
    while len(days) < count:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def test_adapter_holds_the_best_composite_names(tmp_path: Path) -> None:
    """Steady risers A and B beat a noisy decliner C and a noisy flat D."""
    n = 300
    days = weekdays(date(2023, 1, 2), n)
    rng = np.random.default_rng(5)
    paths = {
        "A": 100 * np.exp(np.arange(n) * 0.002),
        "B": 100 * np.exp(np.arange(n) * 0.0015),
        "C": 100 * np.exp(np.cumsum(rng.normal(-0.002, 0.04, n))),
        "D": 100 * np.exp(np.cumsum(rng.normal(0, 0.04, n))),
    }
    rows = [
        DailyPrice(d, s, Decimal(str(round(px[i], 4))), Decimal(str(round(px[i], 4))),
                   evidence="synthetic", adjusted_close=float(px[i]))
        for i, d in enumerate(days) for s, px in paths.items()
    ]  # fmt: skip
    features = [
        Feature(s, MARKET_CAP, 1e9, producer._close_time(d))
        for d in days
        for s in paths
    ]
    snap = Snapshot.create(
        tmp_path / "snap",
        sessions=days,
        next_session=days[-1] + timedelta(days=3),
        instruments=[
            Instrument(s, venue="nyse", buy_lot_size=1, settlement="t0", currency="USD")
            for s in paths
        ],
        daily=rows,
        features=features,
        close_times={d: producer._close_time(d) for d in days},
    )
    zero = Policy(commission_ppm=0, minimum_commission=0, sell_stamp_duty_ppm=0,
                  sse_transfer_fee_ppm=0, buy_cap_ppm=100_000, enforce_price_limits=False)  # fmt: skip
    model = US_PRICE.reweighted({"reversal": 0}, "no_reversal@1")
    strategy = MultiFactor(MultiFactorParams(universe_size=4, holdings=2, model=model))
    result = backtest(snap, strategy, schedule="week_end", initial_cash=100_000,
                      policy=zero, detail=True)  # fmt: skip

    assert result.summary["status"] == "completed"
    bought = {f["instrument_id"] for f in result.fills if f["side"] == "buy"}
    assert bought == {"A", "B"}
    assert set(strategy.targets) == {"A", "B"}
