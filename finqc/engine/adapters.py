"""Thin TradeMaster wrappers around the pure strategy cores."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from trademaster.backtest import BacktestDay

from finqc.strategies.momentum import MomentumParams, momentum_weights
from finqc.strategies.multifactor import MultiFactorParams, multifactor_weights
from finqc.strategies.overlay import ExposureSchedule, scale
from finqc.strategies.portfolio import drop_untraded, is_rebalance, select_universe

MARKET_CAP = "market_cap"  # Snapshot feature: eligible stocks' market cap, else None.


class MonthlySelection:
    """`on_close` callback for `trademaster.backtest.backtest(..., schedule="week_end")`.

    At the first decision of each month, the largest `universe_size` stocks by market cap are
    handed with their trailing `window` adjusted closes to `weights`; between rebalances, holdings
    that stop trading are dropped. With an `exposure` schedule (a market-level factor in [0, 1]),
    the selection is scaled by the exposure at each decision; a change in exposure alone
    re-targets the book.
    """

    universe_size: int
    window: int

    def __init__(self, exposure: ExposureSchedule | None = None) -> None:
        self.exposure = exposure
        self.last_rebalance: date | None = None
        self.targets: dict[str, Decimal] = {}  # The selection before the overlay.
        self.applied: float | None = None

    def weights(
        self, closes: dict[str, tuple[float | None, ...]]
    ) -> dict[str, Decimal]:
        raise NotImplementedError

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
        universe = select_universe(day.scores(MARKET_CAP), self.universe_size)
        closes = {
            symbol: day.closes(symbol, adjusted=True, limit=self.window)
            for symbol in universe
        }
        self.last_rebalance = day.session
        self.targets = self.weights(closes)
        return self.targets


class Momentum(MonthlySelection):
    """12-1 momentum (`finqc.strategies.momentum`)."""

    def __init__(
        self,
        params: MomentumParams | None = None,
        exposure: ExposureSchedule | None = None,
    ) -> None:
        super().__init__(exposure)
        self.params = params or MomentumParams()
        self.universe_size = self.params.universe_size
        self.window = self.params.window

    def weights(
        self, closes: dict[str, tuple[float | None, ...]]
    ) -> dict[str, Decimal]:
        return momentum_weights(closes, self.params)


class MultiFactor(MonthlySelection):
    """Composite of stock factors (`finqc.strategies.multifactor`)."""

    def __init__(
        self,
        params: MultiFactorParams | None = None,
        exposure: ExposureSchedule | None = None,
    ) -> None:
        super().__init__(exposure)
        self.params = params or MultiFactorParams()
        self.universe_size = self.params.universe_size
        self.window = self.params.window

    def weights(
        self, closes: dict[str, tuple[float | None, ...]]
    ) -> dict[str, Decimal]:
        return multifactor_weights(closes, self.params)
