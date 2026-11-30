from __future__ import annotations

import math

import pandas as pd
import pytest

from finqc.features import regime, valuation_bands
from finqc.features.regime import RegimeInputs, RegimeThresholds
from finqc.features.valuation_bands import (
    CSI300_V2,
    CSI_DIVIDEND,
    band_of,
    month_end_targets,
    month_ends,
    target_weight,
)

TH = RegimeThresholds()


# ---------- regime alerts ----------


@pytest.mark.parametrize(
    ("previous", "gap", "active"),
    [
        (False, -0.005, False),  # inside the band: does not enter
        (False, -0.011, True),  # below -1%: enters
        (True, 0.005, True),  # back above the average but inside +1%: stays
        (True, 0.011, False),  # above +1%: clears
    ],
)
def test_ma200_hysteresis(previous: bool, gap: float, active: bool) -> None:
    prev = frozenset({regime.BELOW_MA200}) if previous else frozenset()
    got = regime.alerts(RegimeInputs(ma200_gap=gap), prev, TH)
    assert (regime.BELOW_MA200 in got) is active


@pytest.mark.parametrize(
    ("previous", "inputs", "alert", "active"),
    [
        (False, RegimeInputs(vix=29.9), regime.VIX_PANIC, False),
        (False, RegimeInputs(vix=30.0), regime.VIX_PANIC, True),
        (True, RegimeInputs(vix=25.0), regime.VIX_PANIC, True),
        (True, RegimeInputs(vix=24.9), regime.VIX_PANIC, False),
        (False, RegimeInputs(hy_spread=5.5), regime.HY_STRESS, True),
        (False, RegimeInputs(hy_spread=4.0, hy_3m_change=1.0), regime.HY_STRESS, True),
        (False, RegimeInputs(hy_spread=5.2, hy_3m_change=0.8), regime.HY_STRESS, False),
        (True, RegimeInputs(hy_spread=5.0, hy_3m_change=0.0), regime.HY_STRESS, True),
        (True, RegimeInputs(hy_spread=4.0, hy_3m_change=0.75), regime.HY_STRESS, True),
        (True, RegimeInputs(hy_spread=4.9, hy_3m_change=0.7), regime.HY_STRESS, False),
        (False, RegimeInputs(term_spread=-0.01), regime.CURVE_INVERTED, True),
        (True, RegimeInputs(term_spread=0.05), regime.CURVE_INVERTED, True),
        (True, RegimeInputs(term_spread=0.1), regime.CURVE_INVERTED, False),
        (
            False,
            RegimeInputs(breadth_3m=-0.031, drawdown=-0.04),
            regime.NARROW_BREADTH,
            True,
        ),
        (
            False,
            RegimeInputs(breadth_3m=-0.031, drawdown=-0.05),
            regime.NARROW_BREADTH,
            False,
        ),
        (
            True,
            RegimeInputs(breadth_3m=-0.021, drawdown=-0.06),
            regime.NARROW_BREADTH,
            True,
        ),
        (
            True,
            RegimeInputs(breadth_3m=-0.019, drawdown=-0.01),
            regime.NARROW_BREADTH,
            False,
        ),
        (
            True,
            RegimeInputs(breadth_3m=-0.05, drawdown=-0.07),
            regime.NARROW_BREADTH,
            False,
        ),
    ],
)
def test_alert_enter_and_stay(
    previous: bool, inputs: RegimeInputs, alert: str, active: bool
) -> None:
    prev = frozenset({alert}) if previous else frozenset()
    assert (alert in regime.alerts(inputs, prev, TH)) is active


def test_missing_inputs_keep_previous_state() -> None:
    prev = frozenset(regime.ALERTS)
    assert regime.alerts(RegimeInputs(), prev, TH) == prev
    assert regime.alerts(RegimeInputs(vix=float("nan")), frozenset(), TH) == frozenset()
    # Breadth needs both inputs; one alone keeps the previous state.
    assert regime.NARROW_BREADTH in regime.alerts(
        RegimeInputs(breadth_3m=0.1), frozenset({regime.NARROW_BREADTH}), TH
    )


@pytest.mark.parametrize(
    ("inputs", "expected"),
    [
        (
            RegimeInputs(drawdown=-0.20, ma200_gap=-0.1, hy_spread=6.0),
            "buy_opportunity",
        ),
        (RegimeInputs(vix=31, ma200_gap=-0.1), "buy_opportunity"),
        (RegimeInputs(drawdown=-0.1, vix=20, ma200_gap=-0.001), "wait"),
        (RegimeInputs(ma200_gap=0.02, hy_spread=5.6), "wait"),
        (RegimeInputs(ma200_gap=0.02, hy_spread=5.2), "buy"),
        (RegimeInputs(), "buy"),
    ],
)
def test_advice_priority(inputs: RegimeInputs, expected: str) -> None:
    assert regime.advice(inputs, TH) == expected


def test_alert_series_walks_hysteresis() -> None:
    idx = pd.bdate_range("2026-01-05", periods=5)
    df = pd.DataFrame({"ma200_gap": [0.0, -0.02, 0.005, float("nan"), 0.02]}, index=idx)
    out = regime.alert_series(df, TH)
    assert out[regime.BELOW_MA200].tolist() == [False, True, True, True, False]
    assert out["advice"].tolist() == ["buy", "wait", "buy", "buy", "buy"]
    assert list(out.columns) == [*regime.ALERTS, "advice"]


def test_vix_state_labels() -> None:
    assert regime.vix_state(30, TH) == "panic"
    assert regime.vix_state(13, TH) == "complacent"
    assert regime.vix_state(20, TH) == "normal"
    assert regime.vix_state(None, TH) is None


# ---------- valuation bands ----------


@pytest.mark.parametrize(
    ("pctile", "weight", "label"),
    [
        (100, 100, "≥80"),
        (80, 100, "≥80"),
        (79.9, 75, "60–80"),
        (60, 75, "60–80"),
        (45, 50, "40–60"),
        (20, 25, "20–40"),
        (19.9, 0, "<20"),
        (0, 0, "<20"),
    ],
)
def test_band_table(pctile: float, weight: float, label: str) -> None:
    assert band_of(pctile, CSI300_V2.bands) == (weight, label)


def test_band_of_rejects_missing_percentile() -> None:
    with pytest.raises(ValueError):
        band_of(float("nan"), CSI300_V2.bands)


@pytest.mark.parametrize(
    ("pctile", "ratio", "weight"),
    [
        (85, 0.96, 100),  # earnings fine
        (85, 0.94, 75),  # one band down
        (25, 0.90, 0),  # 25 - 25
        (10, 0.50, 0),  # floored at 0
        (65, float("nan"), 75),  # missing ratio: no cut
        (65, None, 75),
    ],
)
def test_eps_cut(pctile: float, ratio: float | None, weight: float) -> None:
    assert target_weight(pctile, ratio, CSI300_V2)[0] == weight


def test_eps_cut_label_and_dividend_variant() -> None:
    assert target_weight(85, 0.9, CSI300_V2)[1] == "≥80（盈利检查降档）"
    assert target_weight(85, 0.5, CSI_DIVIDEND) == (100, "≥80")


def test_month_end_targets_only_on_month_ends() -> None:
    idx = pd.bdate_range("2026-01-26", "2026-03-04")
    pctile = pd.Series(70.0, index=idx)
    ratio = pd.Series(1.0, index=idx)
    ratio[pd.Timestamp("2026-02-27")] = 0.9
    pctile[pd.Timestamp("2026-01-30")] = float("nan")  # no percentile yet: no signal
    out = month_end_targets(pctile, ratio, CSI300_V2)
    # Jan 30 lacks a percentile; Feb 27 is the last session of February; March is not over.
    assert out.index.tolist() == [pd.Timestamp("2026-02-27")]
    assert out.iloc[0] == 50
    assert out.name == "csi300_valuation@2"


def test_month_ends_with_calendar_flag_truncated_series() -> None:
    calendar = pd.bdate_range("2026-01-26", "2026-02-06")
    truncated = calendar[calendar <= pd.Timestamp("2026-01-30")]
    assert month_ends(truncated).tolist() == []
    assert month_ends(truncated, calendar).tolist() == [pd.Timestamp("2026-01-30")]


def test_params_require_zero_band() -> None:
    with pytest.raises(ValueError):
        valuation_bands.ValuationBandsParams(bands=((50, 100), (20, 50)))
    assert not math.isnan(CSI300_V2.eps_cut.threshold if CSI300_V2.eps_cut else 0.0)


# ---------- exposure factor and overlay ----------


def test_exposure_cuts_on_risk_off_and_restores_on_opportunity() -> None:
    from finqc.features.regime import ExposureParams, exposure

    states = pd.DataFrame(
        {
            **{a: [False] * 4 for a in regime.ALERTS},
            "advice": ["buy", "wait", "buy_opportunity", "buy"],
        }
    )
    states.loc[1, regime.BELOW_MA200] = True
    states.loc[2, regime.BELOW_MA200] = True
    states.loc[3, regime.HY_STRESS] = True
    assert exposure(states).tolist() == [1.0, 0.0, 1.0, 0.0]
    half = ExposureParams(risk_off=0.5, opportunity_overrides=False)
    assert exposure(states, half).tolist() == [1.0, 0.5, 0.5, 0.5]
    with pytest.raises(ValueError):
        ExposureParams(risk_off=1.5)


def test_overlay_scales_weights_and_schedule_carries_forward() -> None:
    from datetime import date
    from decimal import Decimal

    from finqc.strategies.overlay import ExposureSchedule, scale

    weights = {"A": Decimal("0.49000000"), "B": Decimal("0.49000000")}
    assert scale(weights, 0.5) == {
        "A": Decimal("0.24500000"),
        "B": Decimal("0.24500000"),
    }
    assert scale(weights, 0.0) == {"A": Decimal("0E-8"), "B": Decimal("0E-8")}
    schedule = ExposureSchedule({date(2026, 1, 5): 0.0, date(2026, 1, 7): 1.0})
    assert schedule.at(date(2026, 1, 2)) == 1.0
    assert schedule.at(date(2026, 1, 6)) == 0.0
    assert schedule.at(date(2026, 1, 9)) == 1.0
    with pytest.raises(ValueError):
        ExposureSchedule({date(2026, 1, 5): 1.2})
