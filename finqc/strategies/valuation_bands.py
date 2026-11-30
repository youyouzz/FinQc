"""Equity-bond yield spread valuation bands: a month-end target stock weight for an index.

Rule source: the friend's `market_signals` CSI 300 valuation strategy v2 (`cn_market.py`,
README "沪深300 估值策略 v2"); only the rule semantics are reused.

- The equity-bond spread is the index earnings yield (100 / PE) minus the 10-year government
  bond yield. Its percentile is computed by `finqc.features` from history strictly before each
  day, and only after `min_history` sessions of history.
- On the last session of each month the percentile picks a base stock weight from `bands`
  (lower percentile bound -> stock weight in percent); the rest is held in a bond ETF.
- Earnings check (v2): when index earnings (price / PE) are below `threshold` of their maximum
  over the past `window_days` sessions, the weight drops by `cut_pp` points (one band), floored
  at 0. A missing earnings ratio means no cut.

The signal is fixed at the month-end close; execution timing is the caller's choice (the
original executes over the following sessions, its backtest on the next session).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

Band = tuple[float, float]  # (lower percentile bound, stock weight in percent)


@dataclass(frozen=True)
class EpsCut:
    window_days: int = 732  # About three years of sessions, current session included.
    threshold: float = 0.95
    cut_pp: float = 25.0


@dataclass(frozen=True)
class ValuationBandsParams:
    version: str = "csi300_valuation@2"
    bands: tuple[Band, ...] = ((80, 100), (60, 75), (40, 50), (20, 25), (0, 0))
    eps_cut: EpsCut | None = EpsCut()
    min_history: int = (
        488  # About two years of sessions before a percentile is meaningful.
    )

    def __post_init__(self) -> None:
        if not self.bands or min(lo for lo, _ in self.bands) != 0:
            raise ValueError("bands must include a band starting at percentile 0")


CSI300_V2 = ValuationBandsParams()
CSI_DIVIDEND = ValuationBandsParams(version="csi_dividend_valuation@1", eps_cut=None)


def _label(lo: float, hi: float) -> str:
    if hi == 100:
        return f"≥{lo:g}"
    if lo == 0:
        return f"<{hi:g}"
    return f"{lo:g}–{hi:g}"


def band_of(pctile: float, bands: tuple[Band, ...]) -> tuple[float, str]:
    """(stock weight %, band label such as "60–80") for a percentile in [0, 100]."""
    if pctile is None or math.isnan(pctile):
        raise ValueError("percentile is missing")
    ordered = sorted(bands, key=lambda b: -b[0])
    for k, (lo, weight) in enumerate(ordered):
        if pctile >= lo:
            hi = ordered[k - 1][0] if k else 100
            return float(weight), _label(lo, hi)
    raise ValueError(f"percentile below every band: {pctile}")


def eps_cut_applies(eps_ratio: float | None, cut: EpsCut | None) -> bool:
    if cut is None or eps_ratio is None or math.isnan(eps_ratio):
        return False
    return eps_ratio < cut.threshold


def target_weight(
    pctile: float, eps_ratio: float | None, params: ValuationBandsParams = CSI300_V2
) -> tuple[float, str]:
    """(final stock weight %, label); the label notes an earnings-check cut."""
    base, label = band_of(pctile, params.bands)
    if params.eps_cut is not None and eps_cut_applies(eps_ratio, params.eps_cut):
        return max(0.0, base - params.eps_cut.cut_pp), f"{label}（盈利检查降档）"
    return base, label


def month_ends(
    index: pd.DatetimeIndex, sessions: pd.DatetimeIndex | None = None
) -> pd.DatetimeIndex:
    """Dates in `index` that are the last session of their month.

    With `sessions` (the exchange calendar, which is known in advance) a date is a month end when
    the next calendar session falls in another month, so a series truncated at a month end still
    flags it. Without it, the next date in `index` decides. Either way the last date of the
    calendar used is never flagged, since its month may not be over: pass a calendar that
    extends past the data.
    """
    calendar = pd.DatetimeIndex(
        sessions if sessions is not None else index
    ).sort_values()
    period = calendar.to_period("M")
    last = calendar[:-1][period[:-1] != period[1:]]
    return index[index.isin(last)]


def month_end_targets(
    pctile: pd.Series,
    eps_ratio: pd.Series | None = None,
    params: ValuationBandsParams = CSI300_V2,
    *,
    sessions: pd.DatetimeIndex | None = None,
) -> pd.Series:
    """Target stock weight % on each month-end session with a percentile; other days are absent."""
    days = month_ends(pd.DatetimeIndex(pctile.index), sessions)
    ratios = eps_ratio.reindex(days) if eps_ratio is not None else None
    out = {}
    for day in days:
        p = float(pctile.loc[day])
        if math.isnan(p):
            continue
        r = None if ratios is None else float(ratios.loc[day])
        out[day] = target_weight(p, r, params)[0]
    return pd.Series(out, dtype="float64", name=params.version)
