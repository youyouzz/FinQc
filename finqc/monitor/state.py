"""Today's market state for the daily monitor: indicators, alerts, advice and valuation targets.

Everything is read through `finqc.features.pit`, computed with `finqc.features` and judged with
`finqc.strategies`, so the monitor runs the same definitions as backtests. Each series is cut at
the latest session its market should have closed by `now` (see `freshness.expected_session`);
macro series use the latest vintage fetched by `now`, or the latest vintage with a note when
none was fetched that early (a historical rerun). Any input that is missing is listed in
`missing` and its part of the report degrades instead of failing.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from finqc.features import macro, pit, price
from finqc.features.registry import FEATURES
from finqc.monitor import freshness
from finqc.strategies import regime, valuation_bands
from finqc.strategies.regime import RegimeInputs, RegimeThresholds
from finqc.strategies.valuation_bands import ValuationBandsParams

US_INDICES = {"SPY.US": "SPY", "QQQ.US": "QQQ"}
BREADTH = (
    "RSP.US",
    "SPY.US",
)  # Equal weight vs cap weight S&P 500; judged on SPY's drawdown.
CSI300 = "000300.SH"
VALUATIONS: tuple[tuple[str, str, ValuationBandsParams], ...] = (
    ("沪深300", "000300", valuation_bands.CSI300_V2),
    ("中证红利", "000922", valuation_bands.CSI_DIVIDEND),
)
SHARED_ALERTS = frozenset({regime.VIX_PANIC, regime.HY_STRESS, regime.CURVE_INVERTED})


@dataclass(frozen=True)
class Value:
    """A number and the date of the observation it comes from."""

    value: float | None = None
    date: date | None = None

    @property
    def ok(self) -> bool:
        return self.value is not None


def last(series: pd.Series | None) -> Value:
    if series is None:
        return Value()
    known = series.dropna()
    if known.empty:
        return Value()
    return Value(float(known.iloc[-1]), pd.Timestamp(known.index[-1]).date())


@dataclass(frozen=True)
class IndexState:
    symbol: str
    name: str
    close: Value
    ma200_gap: Value
    ma200_streak: Value
    drawdown: Value
    inputs: RegimeInputs | None = None
    alerts: frozenset[str] = frozenset()
    advice: regime.Advice | None = None
    previous_alerts: frozenset[str] = frozenset()  # At the session before the latest.


@dataclass(frozen=True)
class UsState:
    session: date
    indices: tuple[IndexState, ...]
    vix: Value
    vix_pctile: Value
    vix_label: str | None
    hy_spread: Value
    hy_3m_change: Value
    term_spread: Value
    breadth_3m: Value


@dataclass(frozen=True)
class ValuationState:
    name: str
    code: str
    version: str
    erp: Value
    pctile: Value
    eps_ratio: Value | None  # None when the rule has no earnings check.
    target: float | None  # Target stock weight % if the month ended on the latest data.
    label: str | None
    signal_date: date | None  # Latest month-end signal.
    signal_target: float | None
    signal_pctile: float | None

    @property
    def changed(self) -> bool | None:
        if self.target is None or self.signal_target is None:
            return None
        return self.target != self.signal_target


@dataclass(frozen=True)
class CnState:
    session: date
    csi300: IndexState
    cn10y: Value
    us10y: Value
    valuations: tuple[ValuationState, ...]


@dataclass
class MarketState:
    now: datetime
    us: UsState
    cn: CnState
    versions: dict[str, str]
    features: list[str]
    checks: list[freshness.Check] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def alerts(self) -> dict[str, frozenset[str]]:
        return {i.symbol: i.alerts for i in self.us.indices}

    @property
    def previous_alerts(self) -> dict[str, frozenset[str]]:
        return {i.symbol: i.previous_alerts for i in self.us.indices}


def _feature_key(fn: Callable[..., Any]) -> str:
    for key, spec in FEATURES.items():
        if spec.fn is fn:
            return key
    raise KeyError(fn.__name__)


USED_FEATURES = sorted(
    _feature_key(fn)
    for fn in (
        price.ma_gap,
        price.ma_streak,
        price.drawdown,
        price.relative_return,
        macro.rolling_percentile,
        macro.change,
        macro.erp,
        macro.expanding_percentile,
        macro.eps_from_pe,
        macro.ratio_to_rolling_max,
    )
)


class _Reader:
    """pit reads cut at a market's expected session; failures are collected, not raised."""

    def __init__(self, root: Path, now: datetime, cutoffs: Mapping[str, date]) -> None:
        self.root, self.now, self.cutoffs = root, now, cutoffs
        self.missing: list[str] = []
        self.notes: list[str] = []
        # label -> (market, macro source or None for local market data, latest data date)
        self.dates: dict[str, tuple[pit.Market, str | None, date | None]] = {}

    def _cut(self, series: pd.Series, market: str) -> pd.Series:
        return pit.asof(series, pd.Timestamp(self.cutoffs[market]))

    def close(self, market: pit.Market, symbol: str, label: str) -> pd.Series | None:
        try:
            series = self._cut(pit.close(market, symbol, root=self.root), market)
        except (FileNotFoundError, KeyError) as error:
            self.missing.append(f"{label}（{error}）")
            self.dates[label] = (market, None, None)
            return None
        self.dates[label] = (market, None, last(series).date)
        return series

    def macro(
        self, source: str, series: str, column: str, label: str, market: pit.Market
    ) -> pd.Series | None:
        try:
            try:
                values = pit.macro(
                    source, series, column, vintage=self.now, root=self.root
                )
            except FileNotFoundError:
                values = pit.macro(source, series, column, root=self.root)
                note = "历史重算：部分宏观数据使用了晚于该日期抓取的修订版本"
                if note not in self.notes:
                    self.notes.append(note)
        except (FileNotFoundError, KeyError) as error:
            self.missing.append(f"{label}（{error}）")
            self.dates[label] = (market, source, None)
            return None
        cut = self._cut(values, market)
        self.dates[label] = (market, source, last(cut).date)
        return cut


def _index_state(symbol: str, name: str, close: pd.Series | None) -> IndexState:
    if close is None:
        return IndexState(symbol, name, Value(), Value(), Value(), Value())
    return IndexState(
        symbol,
        name,
        last(close),
        last(price.ma_gap(close)),
        last(price.ma_streak(close)),
        last(price.drawdown(close)),
    )


def _valuation(
    reader: _Reader,
    name: str,
    code: str,
    params: ValuationBandsParams,
    cn10y: pd.Series | None,
) -> ValuationState:
    pe = reader.macro("csindex", code, "pe", f"{name} PE（中证 {code}）", "cn")
    px = reader.macro("csindex", code, "close", f"{name} 点位（中证 {code}）", "cn")
    empty = ValuationState(
        name,
        code,
        params.version,
        Value(),
        Value(),
        None if params.eps_cut is None else Value(),
        None,
        None,
        None,
        None,
        None,
    )
    if pe is None or cn10y is None:
        return empty
    erp = macro.erp(pe, cn10y)
    pctile = macro.expanding_percentile(erp, min_periods=params.min_history)
    ratio: pd.Series | None = None
    if params.eps_cut is not None and px is not None:
        ratio = macro.ratio_to_rolling_max(
            macro.eps_from_pe(px, pe), params.eps_cut.window_days
        )
    latest = last(pctile)
    ratio_now = last(ratio) if params.eps_cut is not None else None
    target = label = None
    if latest.ok:
        assert latest.value is not None
        target, label = valuation_bands.target_weight(
            latest.value, ratio_now.value if ratio_now else None, params
        )
    calendar, _ = freshness.calendar("cn", reader.cutoffs["cn"], root=reader.root)
    signals = valuation_bands.month_end_targets(
        pctile.dropna(), ratio, params, sessions=pd.DatetimeIndex(calendar)
    )
    signal = last(signals)
    signal_pctile = None
    if signal.date is not None:
        signal_pctile = float(pctile.loc[pd.Timestamp(signal.date)])
    return ValuationState(
        name,
        code,
        params.version,
        last(erp),
        latest,
        ratio_now,
        target,
        label,
        signal.date,
        signal.value,
        signal_pctile,
    )


def _on(series: pd.Series | None, index: pd.Index) -> pd.Series | None:
    """Latest observation at or before each date of `index` (None stays None)."""
    if series is None:
        return None
    known = series.dropna()
    return known.reindex(known.index.union(index)).ffill().reindex(index)


def _regime_history(
    close: pd.Series,
    inputs: Mapping[str, pd.Series | None],
    thresholds: RegimeThresholds,
) -> pd.DataFrame:
    """Replay the alert hysteresis over the whole history of one index.

    The active alerts then depend only on the data, not on which days the monitor happened to
    run, and match what `regime.alert_series` gives a backtest.
    """
    columns: dict[str, pd.Series] = {
        "ma200_gap": price.ma_gap(close),
        "drawdown": price.drawdown(close),
    }
    for name, series in inputs.items():
        on = _on(series, close.index)
        if on is not None:
            columns[name] = on
    return regime.alert_series(pd.DataFrame(columns, index=close.index), thresholds)


def _active(history: pd.DataFrame, row: int) -> frozenset[str]:
    if len(history) < abs(row):
        return frozenset()
    return frozenset(a for a in regime.ALERTS if bool(history[a].iloc[row]))


def _num(value: Value) -> float | None:
    if value.value is None or math.isnan(value.value):
        return None
    return value.value


def build(
    *,
    root: Path = pit.DATA,
    now: datetime | None = None,
    thresholds: RegimeThresholds = regime.DEFAULT_THRESHOLDS,
) -> MarketState:
    """Compute the market state as known at `now` (default: the current time).

    Alerts replay the hysteresis over each index's full history, so they need no saved state.
    """
    now = now or datetime.now(UTC)
    expected = {m: freshness.expected_session(m, now, root=root) for m in ("us", "cn")}
    reader = _Reader(root, now, {m: e.session for m, e in expected.items()})

    # US
    closes = {
        s: reader.close("us", s, f"美股行情 {s}") for s in (*US_INDICES, BREADTH[0])
    }
    vix = reader.macro("fred", "VIXCLS", "value", "VIX（FRED VIXCLS）", "us")
    hy = reader.macro(
        "fred", "BAMLH0A0HYM2", "value", "高收益债利差（FRED BAMLH0A0HYM2）", "us"
    )
    term = reader.macro(
        "fred", "T10Y3M", "value", "10年-3个月利差（FRED T10Y3M）", "us"
    )
    vix_now = last(vix)
    vix_pctile = last(macro.rolling_percentile(vix)) if vix is not None else Value()
    hy_now = last(hy)
    hy_change = last(macro.change(hy)) if hy is not None else Value()
    term_now = last(term)
    rsp, spy = closes[BREADTH[0]], closes[BREADTH[1]]
    breadth_series = (
        price.relative_return(rsp, spy) if rsp is not None and spy is not None else None
    )
    breadth = last(breadth_series) if breadth_series is not None else Value()

    indices = []
    for symbol, name in US_INDICES.items():
        base = _index_state(symbol, name, closes[symbol])
        inputs = RegimeInputs(
            ma200_gap=_num(base.ma200_gap),
            drawdown=_num(base.drawdown),
            vix=_num(vix_now),
            hy_spread=_num(hy_now),
            hy_3m_change=_num(hy_change),
            term_spread=_num(term_now),
            breadth_3m=_num(breadth) if symbol == BREADTH[1] else None,
        )
        active = previous_active = frozenset[str]()
        close = closes[symbol]
        if close is not None:
            history = _regime_history(
                close,
                {
                    "vix": vix,
                    "hy_spread": hy,
                    "hy_3m_change": macro.change(hy) if hy is not None else None,
                    "term_spread": term,
                    "breadth_3m": breadth_series if symbol == BREADTH[1] else None,
                },
                thresholds,
            )
            active, previous_active = _active(history, -1), _active(history, -2)
        advice = regime.advice(inputs, thresholds) if base.close.ok else None
        indices.append(
            IndexState(
                symbol,
                name,
                base.close,
                base.ma200_gap,
                base.ma200_streak,
                base.drawdown,
                inputs,
                active,
                advice,
                previous_active,
            )
        )
    us = UsState(
        expected["us"].session,
        tuple(indices),
        vix_now,
        vix_pctile,
        regime.vix_state(_num(vix_now), thresholds),
        hy_now,
        hy_change,
        term_now,
        breadth,
    )

    # CN
    csi = reader.close("cn", CSI300, f"A 股指数 {CSI300}")
    cn10y = reader.macro(
        "eastmoney", "treasury_yields", "cn10y", "中国10年国债（东方财富）", "cn"
    )
    us10y = reader.macro(
        "eastmoney", "treasury_yields", "us10y", "美国10年国债（东方财富）", "cn"
    )
    valuations = tuple(_valuation(reader, n, c, p, cn10y) for n, c, p in VALUATIONS)
    cn = CnState(
        expected["cn"].session,
        _index_state(CSI300, "沪深300", csi),
        last(cn10y),
        last(us10y),
        valuations,
    )

    checks = [
        freshness.check(
            label, market, day, now, lag=pit.LAGS[source] if source else 0, root=root
        )
        for label, (market, source, day) in reader.dates.items()
    ]
    versions = {"us_regime": thresholds.version}
    versions.update({p.version.split("@")[0]: p.version for _, _, p in VALUATIONS})
    return MarketState(
        now, us, cn, versions, list(USED_FEATURES), checks, reader.missing, reader.notes
    )
