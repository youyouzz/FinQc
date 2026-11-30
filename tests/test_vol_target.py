"""Volatility targeting on the selection, rebalance dates, and the adapter on the engine."""

from __future__ import annotations

import math
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import numpy as np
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
from finqc.engine.adapters import MARKET_CAP, Momentum
from finqc.strategies.momentum import MomentumParams
from finqc.strategies.overlay import VolTarget, portfolio_vol, vol_exposure
from finqc.strategies.portfolio import is_rebalance, monthly_rebalance_sessions

HALF = Decimal("0.5")


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    d = start
    while len(days) < count:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def test_rebalance_sessions_are_the_first_week_end_of_each_month() -> None:
    days = weekdays(
        date(2024, 1, 1), 60
    )  # 2024-01-01 .. 2024-03-22, Fridays end each week.
    got = monthly_rebalance_sessions(days, days[-1] + timedelta(days=3))
    assert got == [date(2024, 1, 5), date(2024, 2, 2), date(2024, 3, 1)]
    fridays = [d for d in days if d.weekday() == 4]
    expected: list[date] = []
    for d in fridays:
        if is_rebalance(d, expected[-1] if expected else None):
            expected.append(d)
    assert got == expected
    # The last session ends its week only if the next session is in another week.
    cut = days[:-1]  # Ends on Thursday 2024-03-21.
    assert monthly_rebalance_sessions(cut, date(2024, 3, 22)) == got
    assert monthly_rebalance_sessions(days[:40], date(2024, 3, 4))[-1] == date(
        2024, 2, 2
    )


def test_portfolio_vol_weights_holdings_and_takes_the_largest_window() -> None:
    params = VolTarget(windows=(4, 8), min_share=1.0)
    up_down = [100.0]
    for i in range(8):
        up_down.append(up_down[-1] * (1.02 if i % 2 else 0.98))
    calm = [100.0] * 9
    closes: dict[str, list[float | None]] = {"A": up_down, "B": calm}
    a = np.diff(up_down) / up_down[:-1]
    expected = max(float(np.std(0.5 * a[-n:], ddof=1)) * math.sqrt(252) for n in (4, 8))
    assert portfolio_vol(closes, {"A": HALF, "B": HALF}, params) == pytest.approx(
        expected
    )
    # A missing close removes that holding from the day's average instead of the day.
    gappy = dict(closes, B=[*calm[:-1], None])
    assert portfolio_vol(gappy, {"A": HALF, "B": HALF}, params) is not None
    assert portfolio_vol(closes, {}, params) is None
    assert portfolio_vol({"A": up_down[-3:]}, {"A": HALF}, params) is None  # Too short.


def test_exposure_is_capped_and_rounded() -> None:
    params = VolTarget(target=0.15, step=0.1)
    assert vol_exposure(None, params) == 1.0
    assert vol_exposure(0.10, params) == 1.0
    assert vol_exposure(0.15, params) == 1.0
    assert vol_exposure(0.30, params) == 0.5
    assert vol_exposure(0.40, params) == 0.4  # 0.375 rounds to 0.4.
    assert vol_exposure(0.60, params) == 0.2  # 0.25 rounds half to even: 0.2.
    with pytest.raises(ValueError):
        VolTarget(target=0)


def test_daily_vol_target_cuts_exposure_after_a_volatility_spike(
    tmp_path: Path,
) -> None:
    """Calm trends, then large daily swings from day 80: the book is cut within days."""
    n = 120
    days = weekdays(date(2024, 1, 1), n)
    swing = [0.0 if i < 80 else (0.05 if i % 2 else -0.05) for i in range(n)]
    paths: dict[str, list[float]] = {}
    for symbol, drift in (("A", 0.002), ("B", 0.001), ("C", -0.001)):
        px = [100.0]
        for i in range(1, n):
            px.append(px[-1] * (1 + drift + swing[i]))
        paths[symbol] = px
    rows = [
        DailyPrice(d, s, Decimal(str(round(px[i], 4))), Decimal(str(round(px[i], 4))),
                   evidence="synthetic", adjusted_close=float(px[i]))
        for i, d in enumerate(days) for s, px in paths.items()
    ]  # fmt: skip
    snap = Snapshot.create(
        tmp_path / "snap",
        sessions=days,
        next_session=days[-1] + timedelta(days=3),
        instruments=[
            Instrument(s, venue="nyse", buy_lot_size=1, settlement="t0", currency="USD")
            for s in paths
        ],
        daily=rows,
        features=[
            Feature(s, MARKET_CAP, 1e9, producer._close_time(d))
            for d in days
            for s in paths
        ],
        close_times={d: producer._close_time(d) for d in days},
    )
    zero = Policy(commission_ppm=0, minimum_commission=0, sell_stamp_duty_ppm=0,
                  sse_transfer_fee_ppm=0, buy_cap_ppm=100_000, enforce_price_limits=False)  # fmt: skip
    params = MomentumParams(
        universe_size=3, holdings=2, lookback=20, skip=1, invested=Decimal(1)
    )
    rebalance_on = frozenset(
        monthly_rebalance_sessions(days, days[-1] + timedelta(days=3))
    )
    strategy = Momentum(params, vol_target=VolTarget(target=0.15, windows=(5, 20)),
                        rebalance_on=rebalance_on)  # fmt: skip
    result = backtest(snap, strategy, schedule="daily_close", initial_cash=100_000,
                      policy=zero, detail=True)  # fmt: skip

    assert result.summary["status"] == "completed"
    sells = sorted(
        date.fromisoformat(f["session"]) for f in result.fills if f["side"] == "sell"
    )
    first_cut = next(d for d in sells if d > days[80])
    assert (
        first_cut <= days[86]
    )  # Within a few sessions of the spike, not at month end.
    assert strategy.applied is not None and strategy.applied < 0.5
    # The selection itself still changed only on rebalance dates.
    assert strategy.last_rebalance in rebalance_on


def test_universe_skip_takes_the_next_ranks() -> None:
    from finqc.strategies.portfolio import select_universe

    caps = {"A": 5.0, "B": 4.0, "C": 3.0, "D": 2.0, "E": None}
    assert select_universe(caps, 2, skip=1) == ["B", "C"]
    assert select_universe(caps, 10, skip=3) == ["D"]
