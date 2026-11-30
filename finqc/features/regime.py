"""US market regime: alert states with hysteresis, a buy / wait advice, and an exposure factor.

Rules follow the friend's `market_signals` daily report (`signals.py`, README "各项信号" and
"每日建议"), re-expressed as pure functions over numbers. Only rule semantics are reused; none of
that project's personal allocation, holdings or goals. `exposure` turns the regime into a
market-level factor in [0, 1] that a strategy multiplies into its stock weights.

Units follow `finqc.features`: `ma200_gap`, `drawdown` and `breadth_3m` are fractions
(`-0.2` = -20%, `drawdown` is `close / running max - 1`, so it is <= 0); `vix` is the index level;
`hy_spread`, `hy_3m_change` and `term_spread` are in percentage points.

Alerts use separate enter and stay conditions: an inactive alert turns on only when its enter
condition holds, an active one stays on while its looser stay condition holds. This avoids
repeated notifications around a threshold. When an alert's inputs are missing (None or NaN) the
alert keeps its previous state: a data gap is not evidence that the condition changed.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, fields
from typing import Literal

import pandas as pd

Advice = Literal["buy_opportunity", "wait", "buy"]

BELOW_MA200 = "below_ma200"
VIX_PANIC = "vix_panic"
HY_STRESS = "hy_stress"
CURVE_INVERTED = "curve_inverted"
NARROW_BREADTH = "narrow_breadth"
ALERTS = (BELOW_MA200, VIX_PANIC, HY_STRESS, CURVE_INVERTED, NARROW_BREADTH)


@dataclass(frozen=True)
class RegimeThresholds:
    version: str = "us_regime@1"
    # 200-day moving average: enter below -band, stay while below +band (percent of the average).
    ma200_band_pct: float = 1.0
    # A drawdown of at least this fraction from the running high is a buying opportunity.
    drawdown_opportunity: float = 0.20
    # VIX: panic at or above `vix_panic`, stays on down to `vix_panic - vix_stay_margin`.
    vix_panic: float = 30.0
    vix_stay_margin: float = 5.0
    vix_complacent: float = 13.0  # Report label only; no alert.
    # High-yield spread: level or three-month rise (percentage points).
    hy_stress_level: float = 5.5
    hy_3m_jump: float = 1.0
    hy_level_stay_margin: float = 0.5
    hy_jump_stay_margin: float = 0.25
    # 10-year minus 3-month Treasury spread (percentage points).
    curve_enter_below: float = 0.0
    curve_stay_below: float = 0.1
    # Breadth: RSP/SPY three-month relative return below the threshold while the index is near
    # its high (drawdown smaller than `near_high`).
    breadth_enter: float = -0.03
    breadth_stay: float = -0.02
    breadth_near_high: float = 0.05
    breadth_near_high_stay: float = 0.07


DEFAULT_THRESHOLDS = RegimeThresholds()


@dataclass(frozen=True)
class RegimeInputs:
    ma200_gap: float | None = None
    drawdown: float | None = None
    vix: float | None = None
    hy_spread: float | None = None
    hy_3m_change: float | None = None
    term_spread: float | None = None
    breadth_3m: float | None = None


INPUT_FIELDS = tuple(f.name for f in fields(RegimeInputs))


def _num(value: float | None) -> float | None:
    if value is None:
        return None
    value = float(value)
    return None if math.isnan(value) else value


def _clean(inputs: RegimeInputs) -> RegimeInputs:
    return RegimeInputs(**{name: _num(getattr(inputs, name)) for name in INPUT_FIELDS})


def _conditions(
    x: RegimeInputs, th: RegimeThresholds
) -> dict[str, tuple[bool, bool] | None]:
    """(enter, stay) per alert, or None when the inputs are missing."""
    band = th.ma200_band_pct / 100
    out: dict[str, tuple[bool, bool] | None] = dict.fromkeys(ALERTS)
    if x.ma200_gap is not None:
        out[BELOW_MA200] = (x.ma200_gap < -band, x.ma200_gap < band)
    if x.vix is not None:
        out[VIX_PANIC] = (
            x.vix >= th.vix_panic,
            x.vix >= th.vix_panic - th.vix_stay_margin,
        )
    if x.hy_spread is not None or x.hy_3m_change is not None:
        level, change = x.hy_spread, x.hy_3m_change
        out[HY_STRESS] = (
            (level is not None and level >= th.hy_stress_level)
            or (change is not None and change >= th.hy_3m_jump),
            (
                level is not None
                and level >= th.hy_stress_level - th.hy_level_stay_margin
            )
            or (
                change is not None and change >= th.hy_3m_jump - th.hy_jump_stay_margin
            ),
        )
    if x.term_spread is not None:
        out[CURVE_INVERTED] = (
            x.term_spread < th.curve_enter_below,
            x.term_spread < th.curve_stay_below,
        )
    if x.breadth_3m is not None and x.drawdown is not None:
        out[NARROW_BREADTH] = (
            x.breadth_3m < th.breadth_enter and -x.drawdown < th.breadth_near_high,
            x.breadth_3m < th.breadth_stay and -x.drawdown < th.breadth_near_high_stay,
        )
    return out


def alerts(
    inputs: RegimeInputs,
    previous: frozenset[str] = frozenset(),
    th: RegimeThresholds = DEFAULT_THRESHOLDS,
) -> frozenset[str]:
    """Active alert ids after today's inputs, given yesterday's active set."""
    active = set()
    for name, cond in _conditions(_clean(inputs), th).items():
        if cond is None:
            if name in previous:
                active.add(name)
        elif cond[0] or (name in previous and cond[1]):
            active.add(name)
    return frozenset(active)


def advice(inputs: RegimeInputs, th: RegimeThresholds = DEFAULT_THRESHOLDS) -> Advice:
    """Today's advice for one index, in the friend's priority order.

    1. Drawdown of at least `drawdown_opportunity` or VIX in panic -> buy_opportunity.
    2. Close below the 200-day average (gap < 0, no band) -> wait.
    3. High-yield spread stress (the enter condition, no hysteresis) -> wait.
    4. Otherwise -> buy.

    Like the original, advice reads today's raw conditions, not the hysteresis alert states.
    Missing inputs simply do not trigger their condition.
    """
    x = _clean(inputs)
    if (x.drawdown is not None and -x.drawdown >= th.drawdown_opportunity) or (
        x.vix is not None and x.vix >= th.vix_panic
    ):
        return "buy_opportunity"
    if x.ma200_gap is not None and x.ma200_gap < 0:
        return "wait"
    hy = _conditions(x, th)[HY_STRESS]
    if hy is not None and hy[0]:
        return "wait"
    return "buy"


def vix_state(
    vix: float | None, th: RegimeThresholds = DEFAULT_THRESHOLDS
) -> str | None:
    """Report label: "panic", "complacent" or "normal"; None when missing."""
    value = _num(vix)
    if value is None:
        return None
    if value >= th.vix_panic:
        return "panic"
    if value <= th.vix_complacent:
        return "complacent"
    return "normal"


def alert_series(
    df: pd.DataFrame,
    th: RegimeThresholds = DEFAULT_THRESHOLDS,
    initial: Iterable[str] = (),
) -> pd.DataFrame:
    """Walk the hysteresis day by day over a session-ordered table of `RegimeInputs` columns.

    Missing columns count as missing inputs. Returns one boolean column per alert id plus an
    `advice` column, on the input index.
    """
    if not df.index.is_monotonic_increasing:
        raise ValueError("rows must be in session order")
    present = [name for name in INPUT_FIELDS if name in df.columns]
    previous = frozenset(initial)
    rows = []
    for values in df[present].itertuples(index=False, name=None):
        x = RegimeInputs(**dict(zip(present, values, strict=True)))
        previous = alerts(x, previous, th)
        rows.append(
            {**{name: name in previous for name in ALERTS}, "advice": advice(x, th)}
        )
    return pd.DataFrame(rows, index=df.index, columns=[*ALERTS, "advice"])


@dataclass(frozen=True)
class ExposureParams:
    """How the regime scales equity exposure.

    Any alert in `risk_off_alerts` cuts exposure to `risk_off`; the friend's "buy opportunity"
    (a deep drawdown or VIX panic) restores full exposure when `opportunity_overrides` is set,
    mirroring the advice order (opportunity first, then wait, then buy).
    """

    version: str = "us_exposure@1"
    risk_off: float = 0.0
    risk_off_alerts: tuple[str, ...] = (BELOW_MA200, HY_STRESS)
    opportunity_overrides: bool = True

    def __post_init__(self) -> None:
        if not 0 <= self.risk_off <= 1:
            raise ValueError("risk_off must be within [0, 1]")
        unknown = set(self.risk_off_alerts) - set(ALERTS)
        if unknown:
            raise ValueError(f"unknown alerts: {sorted(unknown)}")


DEFAULT_EXPOSURE = ExposureParams()


def exposure(
    states: pd.DataFrame, params: ExposureParams = DEFAULT_EXPOSURE
) -> pd.Series:
    """Target equity exposure in [0, 1] per session from an `alert_series` table."""
    risk_off = states[list(params.risk_off_alerts)].any(axis=1)
    out = pd.Series(1.0, index=states.index, name=params.version)
    out[risk_off] = params.risk_off
    if params.opportunity_overrides:
        out[states["advice"] == "buy_opportunity"] = 1.0
    return out
