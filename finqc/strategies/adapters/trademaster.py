"""Thin TradeMaster wrappers around the pure strategy cores."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from trademaster.backtest import BacktestDay

from finqc.strategies.core.momentum import (
    MomentumParams,
    drop_untraded,
    is_rebalance,
    momentum_weights,
    select_universe,
)

MARKET_CAP = "market_cap"  # Snapshot feature: eligible stocks' market cap, else None.


class Momentum:
    """`on_close` callback for `trademaster.backtest.backtest(..., schedule="week_end")`."""

    def __init__(self, params: MomentumParams | None = None) -> None:
        self.params = params or MomentumParams()
        self.last_rebalance: date | None = None
        self.targets: dict[str, Decimal] = {}

    def on_close(self, day: BacktestDay) -> dict[str, Decimal] | None:
        if not is_rebalance(day.session, self.last_rebalance):
            latest = {
                symbol: day.closes(symbol, adjusted=True, limit=1)[-1]
                if symbol in day.instruments
                else None
                for symbol in self.targets
            }
            reduced = drop_untraded(self.targets, latest)
            if reduced is None:
                return None  # Keep the active targets.
            self.targets = reduced
            return reduced
        universe = select_universe(day.scores(MARKET_CAP), self.params.universe_size)
        closes = {
            symbol: day.closes(symbol, adjusted=True, limit=self.params.window)
            for symbol in universe
        }
        self.last_rebalance = day.session
        self.targets = momentum_weights(closes, self.params)
        return self.targets
