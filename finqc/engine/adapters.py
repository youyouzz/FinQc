"""Thin TradeMaster wrappers around the pure strategy cores."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from trademaster.backtest import BacktestDay

from finqc.strategies.momentum import (
    MomentumParams,
    drop_untraded,
    is_rebalance,
    momentum_weights,
    select_universe,
)
from finqc.strategies.overlay import ExposureSchedule, scale

MARKET_CAP = "market_cap"  # Snapshot feature: eligible stocks' market cap, else None.


class Momentum:
    """`on_close` callback for `trademaster.backtest.backtest(..., schedule="week_end")`.

    With an `exposure` schedule (a market-level factor in [0, 1]), the momentum selection is
    scaled by the exposure at each decision; a change in exposure alone re-targets the book.
    """

    def __init__(
        self,
        params: MomentumParams | None = None,
        exposure: ExposureSchedule | None = None,
    ) -> None:
        self.params = params or MomentumParams()
        self.exposure = exposure
        self.last_rebalance: date | None = None
        self.targets: dict[str, Decimal] = {}  # The selection before the overlay.
        self.applied: float | None = None

    def on_close(self, day: BacktestDay) -> dict[str, Decimal] | None:
        selection = self._select(day)
        if self.exposure is None:
            return selection
        level = self.exposure.at(day.session)
        if selection is None and level == self.applied:
            return None  # Keep the active targets.
        self.applied = level
        return scale(self.targets, level)

    def _select(self, day: BacktestDay) -> dict[str, Decimal] | None:
        """New unscaled targets, or None to keep the current selection."""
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
