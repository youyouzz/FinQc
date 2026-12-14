"""F2 residual factors: definitions, causality, reference regressions, decision window, models.

Plan: `docs/factor-loop/families/F2-残差动量和特质波动.md`.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest

from finqc.features import stock
from finqc.features.registry import FEATURES
from finqc.models.combine import (
    F2_IC,
    MODELS,
    US_COMBINED,
    US_COMBINED_F2,
    US_COMBINED_F2_IV,
    US_COMBINED_F2_IV1Y,
    US_COMBINED_F2_RM,
    US_COMBINED_F2_RM_ADD,
)
from finqc.strategies.multifactor import MultiFactorParams, factor_values

NEW = ("resid_momentum", "resid_momentum_raw", "market_beta", "idio_vol", "idio_vol_1y")

# Short windows so most rows of a 300-row panel have values; 8 stocks, so 3 make a market.
SMALL: dict[str, Callable[[pd.DataFrame], pd.DataFrame]] = {
    "resid_momentum": lambda c: stock.resid_momentum(
        c, lookback=60, skip=5, min_obs=45, min_formation=40, min_stocks=3
    ),
    "resid_momentum_raw": lambda c: stock.resid_momentum_raw(
        c, lookback=60, skip=5, min_obs=45, min_formation=40, min_stocks=3
    ),
    "market_beta": lambda c: stock.market_beta(
        c, lookback=60, min_obs=45, min_stocks=3
    ),
    "idio_vol": lambda c: stock.idio_vol(c, n=21, min_obs=15, min_stocks=3),
    "idio_vol_1y": lambda c: stock.idio_vol_1y(c, n=60, min_obs=45, min_stocks=3),
}


# Plan defaults (252 / 21 / 200 / 180, idio_vol 21 / 15) with a market of 3 stocks.
def _default(name: str) -> Callable[[pd.DataFrame], pd.DataFrame]:
    fn = stock.FACTORS[name]
    return lambda c: fn(c, min_stocks=3)  # type: ignore[call-arg]


DEFAULT = {name: _default(name) for name in NEW}


def _panel(rows: int = 300, cols: int = 8, seed: int = 0) -> pd.DataFrame:
    """Random closes: column 0 lists late (row 100), column 1 halts rows 150-159, ~5% holes."""
    rng = np.random.default_rng(seed)
    market = rng.normal(0.0004, 0.01, rows)
    beta = rng.uniform(0.5, 1.8, cols)
    returns = market[:, None] * beta + rng.normal(0.0002, 0.015, (rows, cols))
    close = pd.DataFrame(
        100 * np.cumprod(1 + returns, axis=0),
        columns=[f"S{i}" for i in range(cols)],
    )
    holes = rng.random((rows, cols)) < 0.05
    close = close.mask(holes)
    close.iloc[:100, 0] = np.nan
    close.iloc[150:160, 1] = np.nan
    return close


PANEL = _panel()
# Window just full for most stocks, first windows for the late lister, during the halt, the
# first sessions after it, and the last row.
TIMES = (64, 70, 160, 165, 166, 199, 205, 260, 299)


def _assert_rows_equal(a: pd.Series, b: pd.Series) -> None:
    assert list(a.index) == list(b.index)
    for x, y in zip(a.to_numpy(), b.to_numpy(), strict=True):
        assert (np.isnan(x) and np.isnan(y)) or x == pytest.approx(
            y, rel=1e-12, abs=1e-15
        )


# --- causality -----------------------------------------------------------------------------


@pytest.mark.parametrize("name", NEW)
@pytest.mark.parametrize("factors", [SMALL, DEFAULT], ids=["small", "default"])
def test_truncated_history_gives_the_same_value(
    name: str, factors: dict[str, Callable[[pd.DataFrame], pd.DataFrame]]
) -> None:
    fn = factors[name]
    full = fn(PANEL)
    assert full.notna().to_numpy().sum() > 0
    for t in TIMES:
        _assert_rows_equal(fn(PANEL.iloc[: t + 1]).iloc[-1], full.iloc[t])


@pytest.mark.parametrize("name", NEW)
@pytest.mark.parametrize("factors", [SMALL, DEFAULT], ids=["small", "default"])
def test_changing_later_closes_does_not_change_the_value(
    name: str, factors: dict[str, Callable[[pd.DataFrame], pd.DataFrame]]
) -> None:
    """Catches a formation window shifted the wrong way (e.g. `shift(-21)`)."""
    fn = factors[name]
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
    small = SMALL["resid_momentum"](PANEL)
    assert small.iloc[160].notna().sum() >= 5
    assert np.isnan(small.iloc[155]["S1"])  # Halted: no close today.
    assert not np.isnan(small.iloc[205]["S0"])  # The late lister is scored by then.
    assert DEFAULT["resid_momentum"](PANEL).iloc[299].notna().sum() >= 6
    assert DEFAULT["idio_vol"](PANEL).iloc[166].notna().sum() >= 6


# --- reference: one stock at a time with lstsq ----------------------------------------------


def _reference_market(close: pd.DataFrame, min_stocks: int) -> np.ndarray:
    r = (close / close.shift(1) - 1).to_numpy()
    out = np.full(len(r), np.nan)
    for i, row in enumerate(r):
        have = row[~np.isnan(row)]
        if len(have) >= min_stocks:
            out[i] = have.mean()
    return out


def _reference(
    close: pd.DataFrame, t: int, lookback: int, skip: int, min_stocks: int
) -> dict[str, dict[str, float]]:
    """Beta, SSR, residual momentum (scaled and raw) at row t by explicit lstsq per stock."""
    m = _reference_market(close, min_stocks)
    r = (close / close.shift(1) - 1).to_numpy()
    out: dict[str, dict[str, float]] = {}
    rows = np.arange(t - lookback + 1, t + 1)  # k = lookback - 1 .. 0
    formation = rows[: lookback - skip]  # k = lookback - 1 .. skip
    for j, symbol in enumerate(close.columns):
        ok = ~np.isnan(r[rows, j]) & ~np.isnan(m[rows])
        x, y = m[rows][ok], r[rows, j][ok]
        if len(x) < 3:
            out[symbol] = {"n": float(len(x))}
            continue
        design = np.column_stack([np.ones(len(x)), x])
        coef, *_ = np.linalg.lstsq(design, y, rcond=None)
        beta = float(coef[1])
        ssr = float(((y - design @ coef) ** 2).sum())
        fok = ~np.isnan(r[formation, j]) & ~np.isnan(m[formation])
        e = r[formation, j][fok] - beta * m[formation][fok]
        width = lookback - skip
        out[symbol] = {
            "n": float(len(x)),
            "beta": beta,
            "ssr": ssr,
            "n_f": float(len(e)),
            "resid_momentum": e.mean() / e.std(ddof=1) * math.sqrt(width),
            "resid_momentum_raw": e.mean() * width,
            "idio_vol": math.sqrt(ssr / (len(x) - 2)) * math.sqrt(252),
        }
    return out


@pytest.mark.parametrize(
    ("lookback", "skip", "t"),
    [(60, 5, 70), (60, 5, 165), (60, 5, 299), (252, 21, 299), (252, 21, 280)],
)
def test_vectorized_fit_matches_lstsq_per_stock(
    lookback: int, skip: int, t: int
) -> None:
    ref = _reference(PANEL, t, lookback, skip, 3)
    fit = stock._market_fit(PANEL, lookback, skip, 3)
    kw = {"min_obs": 1, "min_formation": 3, "min_stocks": 3}
    rm = stock.resid_momentum(PANEL, lookback, skip, **kw).iloc[t]
    raw = stock.resid_momentum_raw(PANEL, lookback, skip, **kw).iloc[t]
    vol = stock.idio_vol_1y(PANEL, n=lookback, min_obs=3, min_stocks=3).iloc[t]
    checked = 0
    for symbol, want in ref.items():
        if want["n"] < 10 or np.isnan(PANEL[symbol].iloc[t]):
            continue
        assert fit.n[symbol].iloc[t] == want["n"]
        assert fit.n_f[symbol].iloc[t] == want["n_f"]
        assert fit.beta[symbol].iloc[t] == pytest.approx(want["beta"], rel=1e-10)
        assert fit.ssr[symbol].iloc[t] == pytest.approx(want["ssr"], rel=1e-10)
        assert rm[symbol] == pytest.approx(want["resid_momentum"], rel=1e-10)
        assert raw[symbol] == pytest.approx(want["resid_momentum_raw"], rel=1e-10)
        assert vol[symbol] == pytest.approx(want["idio_vol"], rel=1e-10)
        checked += 1
    assert checked >= 6


@pytest.mark.parametrize("t", [70, 160, 166, 299])
def test_one_month_idio_vol_matches_lstsq(t: int) -> None:
    ref = _reference(PANEL, t, 21, 0, 3)
    vol = stock.idio_vol(PANEL, min_stocks=3).iloc[t]
    checked = 0
    for symbol, want in ref.items():
        if want["n"] < 15 or np.isnan(PANEL[symbol].iloc[t]):
            assert np.isnan(vol[symbol])
            continue
        assert vol[symbol] == pytest.approx(want["idio_vol"], rel=1e-10)
        checked += 1
    assert checked >= 5


# --- the decision window is long enough -----------------------------------------------------


def test_factor_values_on_the_decision_window_match_the_full_panel() -> None:
    """`stock.WINDOW` closes per stock, right-aligned, as the adapter and `factor_ic` pass them."""
    close = _panel(rows=420, cols=60, seed=4)
    close.iloc[:250, 2] = np.nan  # Lists late: a short window, too young for the year.
    close.iloc[:170, 3] = (
        np.nan
    )  # Young at t = 300 (one-month factor only), old at 419.
    close.iloc[-1, 4] = np.nan  # No close at the decision: not scored.
    for t in (300, 419):
        closes: dict[str, list[float | None]] = {}
        for symbol in map(str, close.columns):
            window = close[symbol].iloc[max(0, t - stock.WINDOW + 1) : t + 1]
            first = window.first_valid_index()
            if first is None:
                continue
            kept = window.loc[first:]  # The engine has no closes before the listing.
            closes[symbol] = [None if np.isnan(v) else float(v) for v in kept]
        values = factor_values(closes, NEW)
        traded = [s for s in closes if closes[s][-1] is not None]
        assert list(values.index) == traded
        for name in NEW:
            expected = stock.FACTORS[name](close[list(closes)].iloc[: t + 1]).iloc[-1]
            got = values[name]
            assert got.notna().sum() >= 50, name
            for symbol in traded:
                x, y = got[symbol], expected[symbol]
                assert (np.isnan(x) and np.isnan(y)) or x == pytest.approx(
                    y, rel=1e-9, abs=1e-12
                ), (name, t, symbol)


# --- worked examples -----------------------------------------------------------------------


def _with_exact_stock(
    others: np.ndarray, alpha: float, beta: float, first: str = "X"
) -> pd.DataFrame:
    """Panel where stock `first` returns exactly alpha + beta * (equal-weighted panel return)."""
    n = others.shape[1] + 1
    # r = alpha + beta * (r + S) / n  =>  r = (alpha + beta * S / n) / (1 - beta / n).
    exact = (alpha + beta * others.sum(axis=1) / n) / (1 - beta / n)
    returns = np.column_stack([exact, others])
    close = 100 * np.cumprod(1 + returns, axis=0)
    columns = [first, *(f"O{i}" for i in range(others.shape[1]))]
    return pd.DataFrame(close, columns=columns)


def test_beta_of_a_levered_stock() -> None:
    rng = np.random.default_rng(2)
    market = rng.normal(0, 0.01, 300)
    others = market[:, None] + rng.normal(0, 0.01, (300, 40))
    noisy = 2 * others.mean(axis=1) + rng.normal(0, 0.002, 300)
    close = pd.DataFrame(100 * np.cumprod(1 + np.column_stack([noisy, others]), axis=0))
    beta = stock.market_beta(close, min_stocks=3).iloc[-1][0]
    assert beta == pytest.approx(2, abs=0.1)


def test_a_stock_exactly_on_the_market_line() -> None:
    rng = np.random.default_rng(3)
    others = rng.normal(0.0005, 0.012, (300, 7))
    close = _with_exact_stock(others, alpha=0.001, beta=1.5)
    returns = close / close.shift(1) - 1
    residual = returns["X"] - 1.5 * stock.market_return(close, 3)
    assert residual.iloc[1:].to_numpy() == pytest.approx(0.001, abs=1e-14)
    last = {name: fn(close).iloc[-1]["X"] for name, fn in DEFAULT.items()}
    assert last["market_beta"] == pytest.approx(1.5, rel=1e-10)
    assert np.isnan(last["resid_momentum"])  # Residual sd is zero.
    assert last["resid_momentum_raw"] == pytest.approx(0.001 * 231, rel=1e-10)
    assert last["idio_vol"] == pytest.approx(0, abs=1e-10)
    assert last["idio_vol_1y"] == pytest.approx(0, abs=1e-10)
    # The other stocks are scored as usual.
    assert DEFAULT["resid_momentum"](close).iloc[-1].drop("X").notna().all()


def test_the_intercept_is_not_subtracted() -> None:
    """Twin stocks with the same formation-period returns and opposite last months.

    With the intercept fitted over (almost) the same window and subtracted, the formation sum of
    residuals would be minus the last month's: a reversal signal that ranks the twins far apart.
    Keeping the intercept, their residual momentum nearly agrees.
    """
    rng = np.random.default_rng(6)
    rows = 300
    factor = rng.normal(0.0005, 0.01, rows)
    others = factor[:, None] + rng.normal(0, 0.012, (rows, 40))
    market = others.mean(axis=1)  # The twins' extra returns cancel in the market.
    common = market + 0.001 + rng.normal(0, 0.003, rows)
    up, down = common.copy(), common.copy()
    up[-21:] += 0.01
    down[-21:] -= 0.01
    returns = np.column_stack([up, down, others])
    close = pd.DataFrame(
        100 * np.cumprod(1 + returns, axis=0),
        columns=["UP", "DOWN", *(f"O{i}" for i in range(40))],
    )
    raw = stock.resid_momentum_raw(close, min_stocks=3).iloc[-1]
    scaled = stock.resid_momentum(close, min_stocks=3).iloc[-1]
    assert raw["UP"] == pytest.approx(raw["DOWN"], abs=0.02)
    assert raw["UP"] > 0.1  # The alpha of 0.001 a day over 231 days is kept.
    assert scaled["UP"] > 0 and scaled["DOWN"] > 0

    # The trap, computed explicitly: subtracting the fitted intercept splits the twins apart,
    # by about 231 x 2 x 0.01 x 21 / 252 = 0.385, and ranks the recent winner lower.
    m = stock.market_return(close, 3).to_numpy()[-252:]
    design = np.column_stack([np.ones(252), m])
    trapped = {}
    for symbol in ("UP", "DOWN"):
        r = (close[symbol] / close[symbol].shift(1) - 1).to_numpy()[-252:]
        coef, *_ = np.linalg.lstsq(design, r, rcond=None)
        trapped[symbol] = (r - design @ coef)[:231].sum()
    assert trapped["DOWN"] - trapped["UP"] > 0.3


def test_market_needs_min_stocks() -> None:
    close = pd.DataFrame(
        {
            "A": [10.0, 11.0, 12.1, 13.31, 14.0],
            "B": [20.0, np.nan, 22.0, 24.2, 26.62],
            "C": [5.0, 5.0, np.nan, 5.5, 5.5],
        }
    )
    m = stock.market_return(close, min_stocks=2)
    # Daily returns: row 1 A .1, C 0; row 2 A .1 only; row 3 A .1, B .1; row 4 all three.
    assert np.isnan(m.iloc[0]) and np.isnan(m.iloc[2])
    assert m.iloc[1] == pytest.approx(0.05)
    assert m.iloc[3] == pytest.approx(0.1)
    assert m.iloc[4] == pytest.approx((14 / 13.31 - 1 + 0.1 + 0) / 3)
    assert stock.market_return(close, min_stocks=1).iloc[2] == pytest.approx(0.1)
    assert (
        stock.market_beta(close, lookback=3, min_obs=2, min_stocks=4).isna().all().all()
    )


def test_column_order_does_not_matter() -> None:
    order = list(PANEL.columns[::-1])
    for fn in (*SMALL.values(), *DEFAULT.values()):
        a = fn(PANEL).iloc[[166, 299]]
        b = fn(PANEL[order]).iloc[[166, 299]][list(PANEL.columns)]
        for row in range(2):
            _assert_rows_equal(a.iloc[row], b.iloc[row])


def test_cross_sectional_factors_need_a_panel() -> None:
    with pytest.raises(TypeError):
        stock.resid_momentum(PANEL["S2"])  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        stock.resid_momentum(PANEL, lookback=21, skip=21)


# --- registry and models -------------------------------------------------------------------


def test_new_factors_are_registered_as_cross_sectional() -> None:
    for name in NEW:
        spec = FEATURES[f"{name}@1"]
        assert spec.scope == "cross_section" and spec.fn is stock.FACTORS[name]
    assert stock.CROSS_SECTIONAL == frozenset(NEW)
    assert {s.id for s in FEATURES.values() if s.scope == "cross_section"} == set(NEW)


def test_f2_models() -> None:
    assert {
        "f2_ic": F2_IC,
        "combined_f2_rm": US_COMBINED_F2_RM,
        "combined_f2_rm_add": US_COMBINED_F2_RM_ADD,
        "combined_f2_iv": US_COMBINED_F2_IV,
        "combined_f2_iv1y": US_COMBINED_F2_IV1Y,
        "combined_f2": US_COMBINED_F2,
    }.items() <= MODELS.items()
    assert set(MODELS) >= {"price", "combined", "f1_ic", "combined_f1", "f1_only"}
    assert len(F2_IC.factors) == 10 and F2_IC.min_coverage == 0.5
    MultiFactorParams(model=F2_IC)  # Every factor is known.

    base = {c.factor: (c.weight, c.direction) for c in US_COMBINED.components}

    def changes(model: object) -> dict[str, tuple[float, int]]:
        assert isinstance(model, type(US_COMBINED))
        assert model.min_coverage == 0.6
        mine = {c.factor: (c.weight, c.direction) for c in model.components}
        return {
            f: mine.get(f, (0.0, 0))
            for f in set(base) | set(mine)
            if mine.get(f) != base.get(f)
        }

    third = 1 / 3
    assert changes(US_COMBINED_F2_RM) == {
        "momentum": (0.0, 0),
        "resid_momentum": (0.5, 1),
    }
    assert changes(US_COMBINED_F2_RM_ADD) == {
        "momentum": (third, 1),
        "high_proximity": (third, 1),
        "resid_momentum": (third, 1),
    }
    assert changes(US_COMBINED_F2_IV) == {
        "max_return": (0.0, 0),
        "idio_vol": (0.5, -1),
    }
    assert changes(US_COMBINED_F2_IV1Y) == {
        "volatility": (0.0, 0),
        "idio_vol_1y": (0.5, -1),
    }
    assert changes(US_COMBINED_F2) == {
        "momentum": (0.0, 0),
        "resid_momentum": (0.5, 1),
        "volatility": (0.0, 0),
        "idio_vol_1y": (0.5, -1),
    }
    versions = [m.version for m in MODELS.values()]
    assert len(set(versions)) == len(versions)
