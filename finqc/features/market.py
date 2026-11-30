"""Market-level factors built from point-in-time data: the US regime and its exposure factor.

A market-level factor has one value per session for the whole market, so it cannot rank stocks;
strategies use it as an overlay that scales total equity exposure (see
`finqc.strategies.overlay`). Each session's value uses only data published by that session's
close: local closes at lag 0, FRED series with `pit.LAGS["fred"]`.

Inputs, from the friend's `market_signals` (see docs/market-signals.md):

- SPY: distance to the 200-day average and drawdown from the running high;
- VIX (FRED VIXCLS);
- high-yield spread and its three-month change (FRED BAMLH0A0HYM2, only the last ~3 years are
  published, so earlier sessions have no credit input and the credit alert stays off);
- 10-year minus 3-month Treasury spread (FRED T10Y3M);
- breadth: RSP vs SPY three-month relative return.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from finqc.features import macro, pit, price, regime

INDEX = "SPY.US"
EQUAL_WEIGHT = "RSP.US"


def _fred(series: str, root: Path) -> pd.Series | None:
    try:
        return pit.macro_aligned("fred", series, market="us", root=root)
    except FileNotFoundError:
        return None


def us_regime_inputs(*, root: Path = pit.DATA) -> pd.DataFrame:
    """`RegimeInputs` columns per US session, as known at each close."""
    spy = pit.close("us", INDEX, root=root)
    rsp = pit.close("us", EQUAL_WEIGHT, root=root)
    columns: dict[str, pd.Series] = {
        "ma200_gap": price.ma_gap(spy),
        "drawdown": price.drawdown(spy),
        "breadth_3m": price.relative_return(rsp, spy).reindex(spy.index),
    }
    for name, series in (("vix", "VIXCLS"), ("term_spread", "T10Y3M")):
        aligned = _fred(series, root)
        if aligned is not None:
            columns[name] = aligned.reindex(spy.index)
    try:
        hy = pit.macro("fred", "BAMLH0A0HYM2", root=root)
    except FileNotFoundError:
        hy = None
    if hy is not None:
        for name, values in (("hy_spread", hy), ("hy_3m_change", macro.change(hy))):
            aligned = pit.align(values, "us", lag_sessions=pit.LAGS["fred"], root=root)
            columns[name] = aligned.reindex(spy.index)
    return pd.DataFrame(columns, index=spy.index)


def us_regime(
    *,
    root: Path = pit.DATA,
    thresholds: regime.RegimeThresholds = regime.DEFAULT_THRESHOLDS,
) -> pd.DataFrame:
    """Alert states (with hysteresis) and advice per US session."""
    return regime.alert_series(us_regime_inputs(root=root), thresholds)


def us_exposure(
    *,
    root: Path = pit.DATA,
    thresholds: regime.RegimeThresholds = regime.DEFAULT_THRESHOLDS,
    params: regime.ExposureParams = regime.DEFAULT_EXPOSURE,
) -> pd.Series:
    """US equity exposure factor in [0, 1] per session (`us_exposure@1` by default)."""
    return regime.exposure(us_regime(root=root, thresholds=thresholds), params)
