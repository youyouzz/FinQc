"""F3 seasonal factors: causality, worked examples, offsets, decision window, models.

Plan: `docs/factor-loop/families/F3-季节性.md`.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
import pytest

from finqc.features import stock
from finqc.features.registry import FEATURES
from finqc.models.combine import (
    F3_IC,
    F3_ONLY,
    MODELS,
    US_COMBINED,
    US_COMBINED_F3,
    US_PRICE,
    Component,
    rank_scores,
)
from finqc.strategies.multifactor import MultiFactorParams, factor_values

SEASONAL = (
    "seasonal_same_month",
    "seasonal_same_month_ex1",
    "seasonal_other_month",
    "seasonal_diff",
)
OLD = ("momentum", "reversal", "volatility", "high_proximity", "max_return")
F2 = ("resid_momentum", "resid_momentum_raw", "market_beta", "idio_vol", "idio_vol_1y")

# Small "years": 40 sessions, a "month" of 5, up to 10 years, at least 3.
Y, M = 40, 5


def _small(name: str) -> Callable[[Any], Any]:
    fn = stock.FACTORS[name]
    return lambda c: fn(c, years=10, month=M, year=Y, min_years=3)  # type: ignore[call-arg]


SMALL = {name: _small(name) for name in SEASONAL}


def _panel(rows: int = 600, cols: int = 6, seed: int = 0) -> pd.DataFrame:
    """Random closes: column 0 lists at row 200, column 1 halts rows 300-309, ~5% holes."""
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0003, 0.02, (rows, cols))
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(returns, axis=0)),
        columns=[f"S{i}" for i in range(cols)],
    )
    close = close.mask(rng.random((rows, cols)) < 0.05)
    close.iloc[:200, 0] = np.nan
    close.iloc[300:310, 1] = np.nan
    return close


PANEL = _panel()
# Three years just available (row 120), the late lister's third year (320+), during the halt,
# the first sessions after it, and the last row.
TIMES = (120, 125, 200, 305, 310, 311, 330, 400, 599)


def _assert_rows_equal(a: pd.Series, b: pd.Series, exact: bool = False) -> None:
    assert list(a.index) == list(b.index)
    for x, y in zip(a.to_numpy(), b.to_numpy(), strict=True):
        if exact:
            assert (np.isnan(x) and np.isnan(y)) or x == y
        else:
            assert (np.isnan(x) and np.isnan(y)) or x == pytest.approx(
                y, rel=1e-12, abs=1e-15
            )


# --- causality -----------------------------------------------------------------------------


@pytest.mark.parametrize("name", SEASONAL)
def test_truncated_history_gives_the_same_value(name: str) -> None:
    fn = SMALL[name]
    full = fn(PANEL)
    for t in TIMES:
        _assert_rows_equal(fn(PANEL.iloc[: t + 1]).iloc[-1], full.iloc[t])


@pytest.mark.parametrize("name", SEASONAL)
def test_changing_later_closes_does_not_change_the_value(name: str) -> None:
    """Catches a lag shifted the wrong way (e.g. `shift(-k)`)."""
    fn = SMALL[name]
    full = fn(PANEL)
    rng = np.random.default_rng(1)
    for t in TIMES:
        later = PANEL.copy()
        later.iloc[t + 1 :] *= rng.uniform(0.5, 1.5, later.iloc[t + 1 :].shape)
        later = later.mask(
            (rng.random(later.shape) < 0.2) & (np.arange(len(later)) > t)[:, None]
        )
        _assert_rows_equal(fn(later).iloc[t], full.iloc[t])


def test_values_exist_where_the_tests_look() -> None:
    same = SMALL["seasonal_same_month"](PANEL)
    assert same.iloc[119].isna().all()  # Two years at most.
    assert same.iloc[125].notna().sum() >= 4
    assert np.isnan(same.iloc[305]["S1"])  # Halted: no close today.
    assert np.isnan(same.iloc[300]["S0"])  # Late lister: only two years by row 300.
    assert not np.isnan(same.iloc[400]["S0"])
    for name in SEASONAL:
        assert SMALL[name](PANEL).iloc[599].notna().sum() >= 5, name


# --- worked examples -----------------------------------------------------------------------


def _seasonal_series(rows: int, rise: float = 0.10) -> pd.Series:
    """Closes that rise `rise` in total over sessions 40k .. 40k - 5 before the last row."""
    last = rows - 1
    step = np.zeros(rows)
    for r in range(1, rows):
        if (last - r) % Y >= Y - M:  # r in (last - 40k, last - 40k + 5].
            step[r] = math.log(1 + rise) / M
    return pd.Series(100 * np.exp(np.cumsum(step)))


def _at_end(name: str, close: pd.Series) -> float:
    return float(SMALL[name](close).iloc[-1])


def test_a_stock_that_rises_in_the_same_month_every_year() -> None:
    close = _seasonal_series(10 * Y + 1)
    assert _at_end("seasonal_same_month", close) == pytest.approx(math.log(1.1))
    assert _at_end("seasonal_same_month_ex1", close) == pytest.approx(math.log(1.1))
    assert _at_end("seasonal_other_month", close) == pytest.approx(0.0, abs=1e-15)
    assert _at_end("seasonal_diff", close) == pytest.approx(math.log(1.1))


def test_other_months_are_a_monthly_average() -> None:
    """A steady drift d per session: s_k = 5d, o_k = 35d / 7 = 5d, the diff is 0."""
    d = 0.001
    close = pd.Series(100 * np.exp(d * np.arange(6 * Y + 1)))
    assert _at_end("seasonal_same_month", close) == pytest.approx(M * d)
    assert _at_end("seasonal_other_month", close) == pytest.approx(M * d)
    assert _at_end("seasonal_diff", close) == pytest.approx(0.0, abs=1e-12)


def test_minimum_years() -> None:
    two, three = _seasonal_series(2 * Y + 1), _seasonal_series(3 * Y + 1)
    assert np.isnan(_at_end("seasonal_same_month", two))
    assert _at_end("seasonal_same_month", three) == pytest.approx(math.log(1.1))
    # Years 2 and 3 only: too few without year 1; o_k and s_k - o_k start at k = 2 too.
    for name in ("seasonal_same_month_ex1", "seasonal_other_month", "seasonal_diff"):
        assert np.isnan(_at_end(name, three)), name
        assert not np.isnan(_at_end(name, _seasonal_series(4 * Y + 1))), name


def test_a_missing_end_drops_only_that_year() -> None:
    rng = np.random.default_rng(3)
    close = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.02, 4 * Y + 1))))
    last = len(close) - 1
    log = np.log(close.to_numpy())

    def s(k: int) -> float:
        return float(log[last - Y * k + M] - log[last - Y * k])

    assert _at_end("seasonal_same_month", close) == pytest.approx(
        np.mean([s(1), s(2), s(3), s(4)])
    )
    gap = close.copy()
    gap.iloc[last - 2 * Y + M] = np.nan  # The end of year 2's window.
    assert _at_end("seasonal_same_month", gap) == pytest.approx(
        np.mean([s(1), s(3), s(4)])
    )
    # Year 1 present, year 2 gone: only years 3 and 4 remain without year 1.
    assert np.isnan(_at_end("seasonal_same_month_ex1", gap))
    gap.iloc[last - 3 * Y] = np.nan  # The start of year 3's window: two years left.
    assert np.isnan(_at_end("seasonal_same_month", gap))


def test_closes_not_positive_count_as_missing() -> None:
    close = _seasonal_series(5 * Y + 1)
    for bad in (0.0, -1.0):
        broken, blank = close.copy(), close.copy()
        broken.iloc[len(close) - 1 - 2 * Y] = bad
        blank.iloc[len(close) - 1 - 2 * Y] = np.nan
        for name in SEASONAL:
            a, b = _at_end(name, broken), _at_end(name, blank)
            assert (np.isnan(a) and np.isnan(b)) or a == b, (name, bad)


def test_parameters_are_checked() -> None:
    with pytest.raises(ValueError):
        stock.seasonal_same_month(PANEL, month=40, year=40)
    with pytest.raises(ValueError):
        stock.seasonal_diff(PANEL, min_years=0)


# --- trading-day offsets with the plan's defaults (252, 21, 20 years) -----------------------


def _long(rows: int, seed: int) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.015, rows))))


@pytest.mark.parametrize("rows", [stock.SEASONAL_WINDOW, 3000])
def test_default_offsets_match_an_explicit_loop(rows: int) -> None:
    close = _long(rows, 5)
    log = np.log(close.to_numpy())
    last = rows - 1
    ks = [k for k in range(1, 21) if last - 252 * k >= 0]
    s = {k: log[last - 252 * k + 21] - log[last - 252 * k] for k in ks}
    o = {k: (log[last - 252 * (k - 1)] - log[last - 252 * k + 21]) / 11 for k in ks}
    expected = {
        "seasonal_same_month": np.mean([s[k] for k in ks]),
        "seasonal_same_month_ex1": np.mean([s[k] for k in ks if k > 1]),
        "seasonal_other_month": np.mean([o[k] for k in ks if k > 1]),
        "seasonal_diff": np.mean([s[k] - o[k] for k in ks if k > 1]),
    }
    for name in SEASONAL:
        got = float(stock.FACTORS[name](close).iloc[-1])  # type: ignore[arg-type]
        assert got == pytest.approx(expected[name], rel=1e-12, abs=1e-15), name


def test_offsets_are_aligned_to_the_window_edges() -> None:
    """A jump into session -252k is outside year k's window; one into -252k + 1 is inside."""
    flat = pd.Series(np.full(4 * 252 + 1, 100.0))
    last = len(flat) - 1

    def jump_at(row: int) -> pd.Series:
        moved = flat.copy()
        moved.iloc[row:] *= math.e  # Log return 1 from row - 1 to row.
        return moved

    def same(close: pd.Series) -> float:
        return float(stock.seasonal_same_month(close).iloc[-1])

    assert same(flat) == 0.0
    assert same(jump_at(last - 2 * 252)) == 0.0  # Before year 2's window starts.
    assert same(jump_at(last - 2 * 252 + 1)) == pytest.approx(1 / 4)  # First day in.
    assert same(jump_at(last - 2 * 252 + 21)) == pytest.approx(1 / 4)  # Last day in.
    assert same(jump_at(last - 2 * 252 + 22)) == 0.0  # The day after.
    other = stock.seasonal_other_month(jump_at(last - 2 * 252 + 22)).iloc[-1]
    assert other == pytest.approx(1 / 11 / 3)  # In year 2's other months (k = 2, 3, 4).
    other = stock.seasonal_other_month(jump_at(last - 252 + 22)).iloc[-1]
    assert other == 0.0  # Year 1's other months are not used.


# --- the decision window -------------------------------------------------------------------


def _closes_at(
    close: pd.DataFrame, t: int, window: int
) -> dict[str, list[float | None]]:
    """What the engine hands over: `window` closes ending at t, none before the listing."""
    closes: dict[str, list[float | None]] = {}
    for symbol in map(str, close.columns):
        part = close[symbol].iloc[max(0, t - window + 1) : t + 1]
        first = part.first_valid_index()
        if first is None:
            continue
        closes[symbol] = [None if np.isnan(v) else float(v) for v in part.loc[first:]]
    return closes


@pytest.mark.parametrize("rows", [5100, 3000])
def test_factor_values_on_the_decision_window_match_the_full_panel(rows: int) -> None:
    rng = np.random.default_rng(9)
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.015, (rows, 8)), axis=0)),
        columns=[f"S{i}" for i in range(8)],
    )
    close = close.mask(rng.random(close.shape) < 0.03)
    close.iloc[: rows - 900, 2] = np.nan  # Three years and a bit.
    close.iloc[: rows - 600, 3] = np.nan  # Two years: no seasonal value.
    close.iloc[-1, 4] = np.nan  # No close at the decision.
    window = stock.window_for(SEASONAL)
    assert window == stock.SEASONAL_WINDOW == 5041
    closes = _closes_at(close, rows - 1, window)
    values = factor_values(closes, (*SEASONAL, *OLD))
    traded = [s for s in closes if closes[s][-1] is not None]
    assert list(values.index) == traded and "S4" not in traded
    for name in SEASONAL:
        expected = stock.FACTORS[name](close).iloc[-1][traded]
        _assert_rows_equal(values[name], expected, exact=True)
        assert values[name].notna().sum() >= 5  # S2 has 3 years: 2 without year 1.
        assert values[name].isna()["S3"]
    # The one-year factors see the last 253 closes only, exactly as with a 253 window.
    short = factor_values(_closes_at(close, rows - 1, stock.WINDOW), OLD)
    for name in OLD:
        _assert_rows_equal(values[name], short[name], exact=True)


def test_old_factors_are_unchanged_on_a_long_panel() -> None:
    close = _panel(rows=5100, cols=60, seed=11)
    names = (*OLD, *F2)
    long = stock.latest(close, names)
    short = stock.latest(close.iloc[-stock.WINDOW :], names)
    assert long.notna().to_numpy().sum() > 500
    for name in names:
        _assert_rows_equal(long[name], short[name], exact=True)


def test_window_follows_the_model() -> None:
    assert stock.window_for(()) == stock.window_for(US_COMBINED.factors) == 253
    assert stock.window_for(["book_to_price", *F2]) == 253
    assert stock.window_for(["momentum", "seasonal_diff"]) == 5041
    assert MultiFactorParams(model=US_COMBINED).window == 253
    assert MultiFactorParams(model=US_PRICE).window == 253
    assert MultiFactorParams(model=US_COMBINED_F3).window == 5041
    assert MultiFactorParams(model=F3_ONLY).window == 5041
    assert MultiFactorParams(model=US_COMBINED_F3, window=300).window == 300
    # Zero-weight seasonal factors need no long window.
    off = US_COMBINED_F3.reweighted({"seasonal_same_month": 0.0}, "x@1")
    assert MultiFactorParams(model=off).window == 253
    with pytest.raises(ValueError):
        MultiFactorParams(model=US_COMBINED, window=-1)


# --- registry and models -------------------------------------------------------------------


def test_seasonal_factors_are_registered_per_instrument() -> None:
    for name in SEASONAL:
        spec = FEATURES[f"{name}@1"]
        assert spec.scope == "instrument" and spec.fn is stock.FACTORS[name]
        assert stock.WINDOWS[name] == stock.SEASONAL_WINDOW
        assert name not in stock.CROSS_SECTIONAL
    assert set(stock.WINDOWS) == set(SEASONAL)


def test_us_combined_is_unchanged() -> None:
    assert US_COMBINED.version == "us_combined@1" and US_COMBINED.min_coverage == 0.6
    fifth, third = 1 / 5, 1 / 3
    expected = [
        ("book_to_price", fifth, 1),
        ("earnings_yield", fifth, 1),
        ("sales_to_price", fifth, 1),
        ("cash_flow_yield", fifth, 1),
        ("ebit_to_ev", fifth, 1),
        ("gross_profitability", third, 1),
        ("roe", third, 1),
        ("accruals", third, -1),
        ("asset_growth", 0.5, -1),
        ("share_growth", 0.5, -1),
        ("momentum", 0.5, 1),
        ("high_proximity", 0.5, 1),
        ("volatility", 0.5, -1),
        ("max_return", 0.5, -1),
        ("reversal", 0.0, -1),
    ]
    assert [(c.factor, c.weight, c.direction) for c in US_COMBINED.components] == (
        expected
    )


def test_f3_models() -> None:
    assert {
        "f3_ic": F3_IC,
        "combined_f3": US_COMBINED_F3,
        "f3_only": F3_ONLY,
    }.items() <= MODELS.items()
    assert F3_IC.version == "us_f3_ic@1" and F3_IC.min_coverage == 0.5
    assert {c.factor: c.direction for c in F3_IC.components} == {
        "seasonal_same_month": 1,
        "seasonal_same_month_ex1": 1,
        "seasonal_other_month": -1,
        "seasonal_diff": 1,
        "momentum": 1,
        "high_proximity": 1,
        "reversal": -1,
        "volatility": -1,
        "max_return": -1,
    }
    assert all(c.weight == 1.0 for c in F3_IC.components)
    assert US_COMBINED_F3.version == "us_combined_f3@1"
    assert US_COMBINED_F3.min_coverage == 0.5
    assert US_COMBINED_F3.components[: len(US_COMBINED.components)] == (
        US_COMBINED.components
    )
    assert US_COMBINED_F3.components[len(US_COMBINED.components) :] == (
        Component("seasonal_same_month", 1.0, 1),
        Component("seasonal_same_month_ex1", 0.0, 1),
        Component("seasonal_other_month", 0.0, -1),
        Component("seasonal_diff", 0.0, 1),
    )
    assert F3_ONLY.version == "us_f3_only@1"
    assert F3_ONLY.components == (Component("seasonal_same_month", 1.0, 1),)
    versions = [m.version for m in MODELS.values()]
    assert len(set(versions)) == len(versions)
    for model in (F3_IC, US_COMBINED_F3, F3_ONLY):
        MultiFactorParams(model=model)  # Every factor is known.


@pytest.mark.parametrize("seed", range(5))
def test_without_seasonal_values_the_combined_models_agree(seed: int) -> None:
    """No stock has a seasonal value before 2013: `us_combined_f3@1` must score as the base."""
    rng = np.random.default_rng(seed)
    names = list(US_COMBINED.factors)
    values = pd.DataFrame(
        rng.normal(size=(300, len(names))),
        columns=names,
        index=[f"S{i}" for i in range(300)],
    )
    values = values.mask(rng.random(values.shape) < 0.3)  # Coverage near the 3.0 cut.
    base = rank_scores(values, US_COMBINED)
    for name in SEASONAL:
        values[name] = np.nan
    f3 = rank_scores(values, US_COMBINED_F3)
    assert 0 < len(base) < 300
    assert list(f3.index) == list(base.index)
    assert (f3.to_numpy() == base.to_numpy()).all()
