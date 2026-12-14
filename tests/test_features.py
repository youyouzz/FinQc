from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from finqc.features import fundamentals, macro, pit, price, regime, stock
from finqc.features.registry import FEATURES


def _series(values: list[float], start: str = "2024-01-01") -> pd.Series:
    return pd.Series(
        values, index=pd.bdate_range(start, periods=len(values)), dtype=float
    )


def _same(a: float, b: float) -> bool:
    return (np.isnan(a) and np.isnan(b)) or a == pytest.approx(b, rel=1e-12, abs=1e-12)


# ---------- worked examples ----------


def test_price_examples() -> None:
    close = _series([10, 11, 12, 9, 13])
    assert price.sma(close, 3).tolist()[2:] == pytest.approx([11, 32 / 3, 34 / 3])
    assert price.ma_gap(close, 3).iloc[-1] == pytest.approx(13 / (34 / 3) - 1)
    # Average (n=2): -, 10.5, 11.5, 10.5, 11 -> above, above, below, above
    assert price.ma_streak(close, 2).tolist()[1:] == [1, 2, -1, 1]
    assert np.isnan(price.ma_streak(close, 2).iloc[0])
    assert price.drawdown(close).tolist() == pytest.approx([0, 0, 0, -0.25, 0])
    assert price.trailing_return(close, 2).iloc[-1] == pytest.approx(13 / 12 - 1)


def test_relative_return_joins_on_common_sessions() -> None:
    a = _series([100, 110, 121])
    b = pd.Series([50.0, 50.0], index=a.index[[0, 2]])
    # Common sessions: day 0 and day 2 -> a +21%, b flat.
    assert price.relative_return(a, b, 1).dropna().tolist() == pytest.approx([0.21])


def test_macro_examples() -> None:
    s = _series([3, 1, 2, 5, 4])
    assert macro.rolling_percentile(s, window=3, min_periods=3).tolist()[
        2:
    ] == pytest.approx([100 / 3, 200 / 3, 100 / 3])
    # Earlier values strictly below the current one, current excluded.
    assert macro.expanding_percentile(s, min_periods=2).tolist()[2:] == pytest.approx(
        [50, 100, 75]
    )
    assert macro.change(s, 2).tolist()[2:] == pytest.approx([-1, 4, 2])
    assert macro.ratio_to_rolling_max(s, 2).tolist()[2:] == pytest.approx(
        [2 / 3, 1, 0.8]
    )


def test_erp_and_eps_carry_the_other_series_forward() -> None:
    pe = _series([10, 20, -1])
    yields = pd.Series([3.0], index=pe.index[:1])
    assert macro.erp(pe, yields).tolist()[:2] == pytest.approx([7, 2])
    assert np.isnan(macro.erp(pe, yields).iloc[2])
    prices = pd.Series([1000.0, 1100.0], index=pe.index[:2])
    assert macro.eps_from_pe(prices, pe).tolist()[:2] == pytest.approx([100, 55])


def test_missing_observations_are_skipped() -> None:
    s = _series([1, np.nan, 3, 2])
    assert macro.change(s, 1).tolist()[2:] == pytest.approx([2, -1])
    assert np.isnan(macro.change(s, 1).iloc[1])


# ---------- causality ----------

rng = np.random.default_rng(7)
RANDOM = _series(list(100 * np.exp(np.cumsum(rng.normal(0, 0.02, 300)))))
RANDOM_B = _series(list(100 * np.exp(np.cumsum(rng.normal(0, 0.02, 300)))))
GAPPY = RANDOM.copy()
GAPPY.iloc[rng.choice(300, 30, replace=False)] = np.nan

CASES: dict[str, Callable[[pd.Series, pd.Series], pd.Series]] = {
    "sma": lambda s, _: price.sma(s, 20),
    "ma_gap": lambda s, _: price.ma_gap(s, 20),
    "ma_streak": lambda s, _: price.ma_streak(s, 20),
    "drawdown": lambda s, _: price.drawdown(s),
    "trailing_return": lambda s, _: price.trailing_return(s, 15),
    "relative_return": lambda s, b: price.relative_return(s, b, 15),
    "rolling_percentile": lambda s, _: macro.rolling_percentile(s, 60, 20),
    "expanding_percentile": lambda s, _: macro.expanding_percentile(s, 30),
    "change": lambda s, _: macro.change(s, 15),
    "erp": lambda s, b: macro.erp(s / 5, b / 40),
    "eps_from_pe": lambda s, b: macro.eps_from_pe(b, s / 5),
    "ratio_to_rolling_max": lambda s, _: macro.ratio_to_rolling_max(s, 40),
    # The exposure factor's computation: hysteresis replayed over price and VIX-like inputs.
    "us_exposure": lambda s, b: regime.exposure(
        regime.alert_series(
            pd.DataFrame(
                {
                    "ma200_gap": price.ma_gap(s, 20),
                    "drawdown": price.drawdown(s),
                    "vix": b.reindex(s.index) / 3,
                }
            )
        )
    ),
    "momentum": lambda s, _: stock.momentum(s, 40, 5),
    "reversal": lambda s, _: stock.reversal(s, 10),
    "volatility": lambda s, _: stock.volatility(s, 30, 20),
    "high_proximity": lambda s, _: stock.high_proximity(s, 30, 20),
    "max_return": lambda s, _: stock.max_return(s, 10, 7),
    # Cross-sectional factors: the stock and the other series as a two-stock panel.
    "resid_momentum": lambda s, b: stock.resid_momentum(
        pd.DataFrame({"s": s, "b": b}), 40, 5, 30, 25, min_stocks=1
    )["s"],
    "resid_momentum_raw": lambda s, b: stock.resid_momentum_raw(
        pd.DataFrame({"s": s, "b": b}), 40, 5, 30, 25, min_stocks=1
    )["s"],
    "market_beta": lambda s, b: stock.market_beta(
        pd.DataFrame({"s": s, "b": b}), 40, 30, min_stocks=1
    )["s"],
    "idio_vol": lambda s, b: stock.idio_vol(
        pd.DataFrame({"s": s, "b": b}), 10, 7, min_stocks=1
    )["s"],
    "idio_vol_1y": lambda s, b: stock.idio_vol_1y(
        pd.DataFrame({"s": s, "b": b}), 40, 30, min_stocks=1
    )["s"],
    # Seasonal factors with 30-session "years" and 3-session "months": values from row 90.
    "seasonal_same_month": lambda s, _: stock.seasonal_same_month(
        s, years=6, month=3, year=30, min_years=3
    ),
    "seasonal_same_month_ex1": lambda s, _: stock.seasonal_same_month_ex1(
        s, years=6, month=3, year=30, min_years=3
    ),
    "seasonal_other_month": lambda s, _: stock.seasonal_other_month(
        s, years=6, month=3, year=30, min_years=3
    ),
    "seasonal_diff": lambda s, _: stock.seasonal_diff(
        s, years=6, month=3, year=30, min_years=3
    ),
}


def test_every_registered_feature_has_a_causality_case() -> None:
    # Statement-based scopes are tested for point-in-time use elsewhere: `fundamental` in
    # tests/test_fundamentals.py, `fundamental_score` in tests/test_cap_tilt.py and
    # tests/test_sector_tilt.py. `reference` (today's static labels, no time axis) in
    # tests/test_sector_tilt.py.
    series = {
        spec.id
        for spec in FEATURES.values()
        if spec.scope not in ("fundamental", "fundamental_score", "reference")
    }
    assert series == set(CASES)
    assert {s.id for s in FEATURES.values() if s.scope == "fundamental"} == set(
        fundamentals.FACTORS
    )
    assert all(key.endswith("@1") for key in FEATURES)


@pytest.mark.parametrize("name", sorted(CASES))
@pytest.mark.parametrize("series", [RANDOM, GAPPY], ids=["dense", "gappy"])
def test_feature_is_causal(name: str, series: pd.Series) -> None:
    fn = CASES[name]
    full = fn(series, RANDOM_B)
    for k in (25, 61, 150, 299):
        part = fn(series.iloc[:k], RANDOM_B.iloc[:k])
        when = series.index[k - 1]
        expected = full.get(when, np.nan)
        actual = part.get(when, np.nan)
        assert _same(float(actual), float(expected)), (name, k)


# ---------- point-in-time reader ----------


def _write_macro(
    root: Path, source: str, series: str, fetched: str, rows: dict
) -> None:
    folder = root / "macro" / source / series
    folder.mkdir(parents=True, exist_ok=True)
    table = pa.table(
        {
            "date": pa.array(rows["date"], pa.date32()),
            **{k: v for k, v in rows.items() if k != "date"},
        }
    )
    pq.write_table(table, folder / f"{fetched}.parquet")


def _write_us_calendar(root: Path, days: list[str]) -> None:
    folder = root / "market" / "us" / "tushare" / "us_tradecal"
    folder.mkdir(parents=True, exist_ok=True)
    pq.write_table(
        pa.table({"cal_date": days, "is_open": [1] * len(days), "pretrade_date": days}),
        folder / "cal.parquet",
    )


def test_macro_reads_latest_or_requested_vintage(tmp_path: Path) -> None:
    d = [date(2024, 1, 2), date(2024, 1, 3)]
    _write_macro(
        tmp_path,
        "fred",
        "VIXCLS",
        "20240104T120000Z",
        {"date": d, "value": [12.0, 13.0]},
    )
    _write_macro(
        tmp_path,
        "fred",
        "VIXCLS",
        "20240105T120000Z",
        {"date": d, "value": [12.0, 13.5]},
    )
    latest = pit.macro("fred", "VIXCLS", root=tmp_path)
    assert latest.tolist() == [12.0, 13.5]
    older = pit.macro(
        "fred", "VIXCLS", vintage=datetime(2024, 1, 4, 18, tzinfo=UTC), root=tmp_path
    )
    assert older.tolist() == [12.0, 13.0]
    with pytest.raises(FileNotFoundError):
        pit.macro(
            "fred", "VIXCLS", vintage=datetime(2024, 1, 1, tzinfo=UTC), root=tmp_path
        )
    with pytest.raises(FileNotFoundError):
        pit.macro("fred", "T10Y3M", root=tmp_path)
    with pytest.raises(KeyError):
        pit.macro("fred", "VIXCLS", "pe", root=tmp_path)


def test_align_applies_the_publication_lag(tmp_path: Path) -> None:
    # Sessions skip Monday 2024-01-15 (holiday); FRED has an observation on it anyway.
    days = ["20240111", "20240112", "20240116", "20240117"]
    _write_us_calendar(tmp_path, days)
    observed = [
        date(2024, 1, 11),
        date(2024, 1, 12),
        date(2024, 1, 15),
        date(2024, 1, 16),
    ]
    _write_macro(
        tmp_path,
        "fred",
        "BAMLH0A0HYM2",
        "20240118T000000Z",
        {"date": observed, "value": [3.0, None, 3.2, 3.3]},
    )
    lag0 = pit.align(
        pit.macro("fred", "BAMLH0A0HYM2", root=tmp_path),
        "us",
        lag_sessions=0,
        root=tmp_path,
    )
    assert lag0.tolist() == [3.0, 3.0, 3.3, 3.3]
    lagged = pit.macro_aligned("fred", "BAMLH0A0HYM2", market="us", root=tmp_path)
    assert list(pd.DatetimeIndex(lagged.index).strftime("%Y%m%d")) == days
    # Session d sees observations dated on or before the previous session.
    assert np.isnan(lagged.iloc[0])
    assert lagged.tolist()[1:] == [3.0, 3.0, 3.3]


def test_us_close_skips_imprecise_rows_and_asof_truncates(tmp_path: Path) -> None:
    folder = tmp_path / "market" / "us" / "clean"
    folder.mkdir(parents=True)
    pq.write_table(
        pa.table(
            {
                "symbol": ["SPY.US", "SPY.US", "SPY.US", "QQQ.US"],
                "session": pa.array(
                    [
                        date(2024, 1, 2),
                        date(2024, 1, 3),
                        date(2024, 1, 4),
                        date(2024, 1, 2),
                    ],
                    pa.date32(),
                ),
                "close": [470.0, 468.0, 467.0, 400.0],
                "adj_close": [460.0, 458.0, 0.4, 390.0],
                "price_imprecise": [False, False, False, False],
                "adj_imprecise": [False, False, True, False],
            }
        ),
        folder / "daily.parquet",
    )
    adjusted = pit.close("us", "SPY.US", root=tmp_path)
    assert adjusted.tolist() == [460.0, 458.0]
    assert adjusted.name == "SPY.US"
    assert pit.close("us", "SPY.US", adjusted=False, root=tmp_path).tolist() == [
        470,
        468,
        467,
    ]
    assert pit.asof(adjusted, "2024-01-02").tolist() == [460.0]
    with pytest.raises(KeyError):
        pit.close("us", "RSP.US", root=tmp_path)


def test_cn_index_close_and_sessions(tmp_path: Path) -> None:
    index_dir = tmp_path / "market" / "cn" / "full-a" / "raw" / "index_daily"
    index_dir.mkdir(parents=True)
    for name in ("a", "b"):  # Overlapping content-addressed objects repeat rows.
        pq.write_table(
            pa.table(
                {
                    "ts_code": ["000300.SH", "000300.SH", "000016.SH"],
                    "trade_date": ["20240103", "20240102", "20240102"],
                    "close": [3400.0, 3390.0, 2400.0],
                }
            ),
            index_dir / f"{name}.parquet",
        )
    cal_dir = tmp_path / "market" / "cn" / "full-a" / "raw" / "trade_cal"
    cal_dir.mkdir(parents=True)
    pq.write_table(
        pa.table(
            {
                "exchange": ["SSE", "SSE", "SSE", "SZSE"],
                "cal_date": ["20240101", "20240102", "20240103", "20240102"],
                "is_open": [0, 1, 1, 1],
            }
        ),
        cal_dir / "cal.parquet",
    )
    closes = pit.close("cn", "000300.SH", root=tmp_path)
    assert closes.tolist() == [3390.0, 3400.0]
    assert list(pit.sessions("cn", root=tmp_path).strftime("%Y%m%d")) == [
        "20240102",
        "20240103",
    ]
