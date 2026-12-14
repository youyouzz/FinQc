"""Thin TradeMaster wrappers around the pure strategy cores."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pandas as pd
from trademaster.backtest import BacktestDay

from finqc.features.fundamentals import FundamentalTable, factors
from finqc.models.weighting import ModelSchedule
from finqc.strategies.buffer import (
    BufferRule,
    Selection,
    buffered_selection,
)
from finqc.strategies.momentum import MomentumParams, momentum_weights
from finqc.strategies.multifactor import (
    MultiFactorParams,
    multifactor_scores,
    multifactor_weights,
)
from finqc.strategies.overlay import (
    ExposureSchedule,
    VolTarget,
    portfolio_vol,
    scale,
    vol_exposure,
)
from finqc.strategies.portfolio import (
    WEIGHTINGS,
    cap_weights,
    drop_untraded,
    holding_weights,
    is_rebalance,
    select_universe,
)
from finqc.strategies.sector_tilt import (
    SectorTilt,
    SectorTiltParams,
    sector_tilted_weights,
)
from finqc.strategies.tilt import TiltParams, tilt_multipliers, tilted_caps

MARKET_CAP = "market_cap"  # Snapshot feature: eligible stocks' market cap, else None.

Closes = dict[str, tuple[float | None, ...]]
Caps = dict[str, float | None]


class MonthlySelection:
    """`on_close` callback for `trademaster.backtest.backtest(..., schedule="week_end")`.

    At each rebalance (the sessions in `rebalance_on`, else the first decision of each month),
    the `universe_size` stocks after the largest `universe_skip` by market cap are handed with their trailing `window`
    adjusted closes and as-of market caps to `weights`; between rebalances, holdings that stop
    trading are dropped. With `rebalance_on`, the selection is the same under the `week_end` and
    `daily_close` schedules; only the overlays and exits are checked more often.

    Overlays multiply: an `exposure` schedule (a market-level factor in [0, 1]) and a
    `vol_target` on the selection's own recent volatility. A change in the overlay level alone
    re-targets the book.
    """

    universe_size: int
    universe_skip: int = 0
    window: int

    def __init__(
        self,
        exposure: ExposureSchedule | None = None,
        vol_target: VolTarget | None = None,
        rebalance_on: frozenset[date] | None = None,
    ) -> None:
        self.exposure = exposure
        self.vol_target = vol_target
        self.rebalance_on = rebalance_on
        self.last_rebalance: date | None = None
        self.targets: dict[str, Decimal] = {}  # The selection before the overlay.
        self.applied: float | None = None

    def weights(self, session: date, closes: Closes, caps: Caps) -> dict[str, Decimal]:
        raise NotImplementedError

    def on_close(self, day: BacktestDay) -> dict[str, Decimal] | None:
        selection = self._select(day)
        if self.exposure is None and self.vol_target is None:
            return selection
        level = self.level(day)
        if selection is None and level == self.applied:
            return None  # Keep the active targets.
        self.applied = level
        return scale(self.targets, level)

    def level(self, day: BacktestDay) -> float:
        """Share of the selection to invest at this decision."""
        level = 1.0 if self.exposure is None else self.exposure.at(day.session)
        if self.vol_target is not None:
            closes = {
                symbol: day.closes(symbol, adjusted=True, limit=self.vol_target.closes)
                for symbol in self.targets
                if symbol in day.instruments
            }
            vol = portfolio_vol(closes, self.targets, self.vol_target)
            level *= vol_exposure(vol, self.vol_target)
        return round(level, 10)

    def _is_rebalance(self, session: date) -> bool:
        if self.rebalance_on is not None:
            return session in self.rebalance_on
        return is_rebalance(session, self.last_rebalance)

    def _select(self, day: BacktestDay) -> dict[str, Decimal] | None:
        """New unscaled targets, or None to keep the current selection."""
        if not self._is_rebalance(day.session):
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
        caps = day.scores(MARKET_CAP)
        universe = select_universe(caps, self.universe_size, self.universe_skip)
        closes = {
            symbol: day.closes(symbol, adjusted=True, limit=self.window)
            for symbol in universe
        }
        self.last_rebalance = day.session
        self.targets = self.weights(day.session, closes, {s: caps[s] for s in universe})
        return self.targets


class Momentum(MonthlySelection):
    """12-1 momentum (`finqc.strategies.momentum`)."""

    def __init__(
        self,
        params: MomentumParams | None = None,
        exposure: ExposureSchedule | None = None,
        vol_target: VolTarget | None = None,
        rebalance_on: frozenset[date] | None = None,
    ) -> None:
        super().__init__(exposure, vol_target, rebalance_on)
        self.params = params or MomentumParams()
        self.universe_size = self.params.universe_size
        self.window = self.params.window

    def weights(self, session: date, closes: Closes, caps: Caps) -> dict[str, Decimal]:
        return momentum_weights(closes, self.params)


class MultiFactor(MonthlySelection):
    """Composite of stock factors (`finqc.strategies.multifactor`).

    Fundamental factors need `fundamentals`, the statements as known at each session; their
    price ratios use the snapshot's as-of market cap. With `models` (a weighted model,
    `finqc.models.weighting`), each rebalance uses the composite scheduled for that session in
    place of `params.model`, whose factors it may only reweight. With `construction` (a
    `buffer@1` rule, `finqc.strategies.buffer`), the scores (from the scheduled model, if any)
    become holdings through the rank buffer and minimum hold instead of the top `holdings`; each
    rebalance is appended to `selection_log`. With `weighting="cap"`, the holdings are weighted
    by their as-of market cap (`cap_weight@1`, at most `max_weight` each) summing to
    `params.invested`, instead of `params.invested / params.holdings` each.
    """

    def __init__(
        self,
        params: MultiFactorParams | None = None,
        exposure: ExposureSchedule | None = None,
        fundamentals: FundamentalTable | None = None,
        vol_target: VolTarget | None = None,
        rebalance_on: frozenset[date] | None = None,
        models: ModelSchedule | None = None,
        construction: BufferRule | None = None,
        weighting: str = "equal",
        max_weight: Decimal | None = None,
    ) -> None:
        super().__init__(exposure, vol_target, rebalance_on)
        self.params = params or MultiFactorParams()
        self.fundamentals = fundamentals
        self.models = models
        self.construction = construction
        self.weighting = weighting
        self.max_weight = max_weight
        check_weighting(weighting, max_weight)
        # Rebalances each intended holding was held through (with `construction`).
        self.ages: dict[str, int] = {}
        self.selection_log: list[tuple[date, Selection]] = []
        self.universe_size = self.params.universe_size
        self.universe_skip = self.params.universe_skip
        self.window = self.params.window
        if self.params.fundamental_factors and fundamentals is None:
            raise ValueError("the model uses fundamental factors; pass `fundamentals`")
        if models is not None and not models.factors <= set(self.params.model.factors):
            raise ValueError(
                "scheduled models may only reweight the params model's factors"
            )
        if construction is not None and construction.exit_rank < self.params.holdings:
            raise ValueError("construction.exit_rank must be at least params.holdings")

    def weights(self, session: date, closes: Closes, caps: Caps) -> dict[str, Decimal]:
        """Targets for the rebalance at `session`.

        With `construction`, the previous intended holdings are `self.targets`: `_select` calls
        this method before it assigns the new targets, and between rebalances it has already
        removed the holdings `drop_untraded` exited (tests/test_buffer.py checks the order).
        """
        params = self.params
        if self.models is not None:
            params = replace(params, model=self.models.at(session))
        fundamental = fundamental_values(self.fundamentals, session, caps)
        if self.construction is None:
            chosen = multifactor_weights(closes, params, fundamental)
            if self.weighting == "equal":
                return chosen
            return holding_weights(
                list(chosen),
                caps,
                params.holdings,
                params.invested,
                self.weighting,
                self.max_weight,
            )
        scores = multifactor_scores(closes, params, fundamental)
        previous = {s: self.ages.get(s, 0) for s in self.targets}
        selection = buffered_selection(
            {str(k): float(v) for k, v in scores.items()},
            previous,
            params.holdings,
            self.construction,
        )
        self.ages = dict(selection.ages)
        self.selection_log.append((session, selection))
        return holding_weights(
            selection.holdings,
            caps,
            params.holdings,
            params.invested,
            self.weighting,
            self.max_weight,
        )


class Universe(MonthlySelection):
    """The whole universe: the `universe_size` stocks after the largest `universe_skip` by as-of
    market cap that have a close at the rebalance, weighted equally or by market cap
    (`cap_weight@1`, at most `max_weight` each), summing to `invested`.

    With `weighting="cap"`, `universe_size=500` and no overlay this replicates a cap-weighted
    large-cap index rebalanced monthly. Calendar, exits and overlays are `MonthlySelection`'s.

    With `tilt` (`cap_tilt_qp@1`, `finqc.strategies.tilt`; needs `weighting="cap"`, no
    `max_weight`, and `fundamentals`), each rebalance scores the held stocks on the statements
    known at the session (`fundamentals.at`) and weights cap * multiplier instead of cap. Each
    rebalance appends its session and a frame (`LOG_COLUMNS` plus `market_cap`, `cap_weight`
    and `weight`) to `tilt_log`.

    With `sector_tilt` (`cap_tilt_gpv_sn50@1`, `finqc.strategies.sector_tilt`; same conditions,
    plus `sectors`, today's sector label per stock), each rebalance tilts ranks 51 and below
    inside their sector on the statements known at the session. Its whole-share rule reads the
    account equity and the unadjusted closes at the decision. Each rebalance appends its session
    and the strategy's table to `tilt_log`, and its `SectorTilt` to `sector_tilt_log`.
    """

    window = 1  # Only today's close: is the stock trading?

    def __init__(
        self,
        universe_size: int = 500,
        universe_skip: int = 0,
        weighting: str = "equal",
        max_weight: Decimal | None = None,
        invested: Decimal = Decimal("0.98"),
        exposure: ExposureSchedule | None = None,
        vol_target: VolTarget | None = None,
        rebalance_on: frozenset[date] | None = None,
        tilt: TiltParams | None = None,
        fundamentals: FundamentalTable | None = None,
        sector_tilt: SectorTiltParams | None = None,
        sectors: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(exposure, vol_target, rebalance_on)
        if (tilt is not None or sector_tilt is not None) and (
            weighting != "cap" or max_weight is not None or fundamentals is None
        ):
            raise ValueError(
                "a tilt needs cap weighting without max_weight, and fundamentals"
            )
        if tilt is not None and sector_tilt is not None:
            raise ValueError("choose one tilt")
        if sector_tilt is not None and sectors is None:
            raise ValueError("a sector tilt needs sector labels")
        self.tilt = tilt
        self.fundamentals = fundamentals
        self.sector_tilt = sector_tilt
        self.sectors = sectors
        self.tilt_log: list[tuple[date, pd.DataFrame]] = []
        self.sector_tilt_log: list[tuple[date, SectorTilt]] = []
        self._day: BacktestDay | None = None
        if universe_size < 1 or universe_skip < 0:
            raise ValueError(
                "universe_size must be positive, universe_skip nonnegative"
            )
        if not 0 < invested <= 1:
            raise ValueError("invested must be in (0, 1]")
        check_weighting(weighting, max_weight)
        self.universe_size = universe_size
        self.universe_skip = universe_skip
        self.weighting = weighting
        self.max_weight = max_weight
        self.invested = invested

    def on_close(self, day: BacktestDay) -> dict[str, Decimal] | None:
        self._day = day  # The sector tilt's whole-share rule reads the account.
        return super().on_close(day)

    def weights(self, session: date, closes: Closes, caps: Caps) -> dict[str, Decimal]:
        held = [s for s in caps if closes[s] and closes[s][-1] is not None]
        if not held:
            return {}
        if self.sector_tilt is not None:
            return self._sector_weights(session, held, caps)
        if self.tilt is None:
            return holding_weights(
                held, caps, len(held), self.invested, self.weighting, self.max_weight
            )
        assert self.fundamentals is not None  # Checked in __init__.
        held_caps = {s: caps[s] for s in held}
        table = tilt_multipliers(self.fundamentals.at(session, held), self.tilt)
        weights = cap_weights(tilted_caps(held_caps, table["m"]), self.invested)
        plain = cap_weights(held_caps, self.invested)
        table["market_cap"] = pd.Series(held_caps, dtype=float)
        table["cap_weight"] = [float(plain.get(s, 0)) for s in table.index]
        table["weight"] = [float(weights.get(s, 0)) for s in table.index]
        self.tilt_log.append((session, table))
        return weights

    def _sector_weights(
        self, session: date, held: list[str], caps: Caps
    ) -> dict[str, Decimal]:
        assert self.fundamentals is not None and self.sector_tilt is not None
        assert self.sectors is not None  # Checked in __init__.
        equity, prices = None, None
        day = self._day
        if day is not None and day.session == session:
            equity = day.account.equity
            prices = {s: day.closes(s, adjusted=False, limit=1)[-1] for s in held}
        result = sector_tilted_weights(
            {s: caps[s] for s in held},
            self.fundamentals.at(session, held),
            {s: self.sectors.get(s) for s in held},
            self.sector_tilt,
            self.invested,
            equity,
            prices,
        )
        self.tilt_log.append((session, result.table))
        self.sector_tilt_log.append((session, result))
        return result.weights


def check_weighting(weighting: str, max_weight: Decimal | None) -> None:
    if weighting not in WEIGHTINGS:
        raise ValueError(f"weighting must be one of {WEIGHTINGS}")
    if max_weight is not None and (weighting != "cap" or not 0 < max_weight <= 1):
        raise ValueError(
            "max_weight applies to cap weighting only and must be in (0, 1]"
        )


def fundamental_values(
    table: FundamentalTable | None, session: date, caps: Caps
) -> pd.DataFrame | None:
    """Fundamental factors of the stocks in `caps` as known at `session`'s close."""
    if table is None:
        return None
    return factors(table.at(session, caps), caps)
