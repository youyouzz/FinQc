"""Shared point statistics: parity with the formulas they replaced. Synthetic data only."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from finqc.features import basic_stats, monitor, pit
from finqc.features import macro_inputs as mi
from finqc.features import macro_position as mp
from finqc.ingest import macro
from finqc.models import china_macro

NOW = datetime(2025, 5, 5, 14, 0, tzinfo=UTC)


def _old_midrank(history: np.ndarray, value: float) -> float:
    if len(history) == 0 or math.isnan(value):
        return float("nan")
    below = float(np.sum(history < value))
    equal = float(np.sum(history == value))
    return 100.0 * (below + 0.5 * equal) / len(history)


def _same(a: float, b: float) -> bool:
    return (math.isnan(a) and math.isnan(b)) or a == b


def test_midrank_ties_empty_and_nan() -> None:
    f = basic_stats.midrank_percentile
    assert f(np.array([1.0, 2.0, 2.0, 3.0]), 2.0) == 50.0
    assert f(np.array([1.0, 2.0, 3.0]), 0.0) == 0.0
    assert f(np.array([1.0, 2.0, 3.0]), 9.0) == 100.0
    assert f(np.array([5.0]), 5.0) == 50.0
    assert math.isnan(f(np.array([]), 1.0))
    assert math.isnan(f(np.array([1.0, 2.0]), float("nan")))
    # NaN in the history is neither below nor equal but still counts in the base.
    assert f(np.array([1.0, float("nan"), 3.0, 4.0]), 3.0) == 37.5


def test_midrank_matches_macro_position_and_original() -> None:
    rng = np.random.default_rng(0)
    for _ in range(200):
        history = rng.integers(0, 6, rng.integers(0, 30)).astype(float)
        if len(history) and rng.random() < 0.3:
            history[rng.integers(len(history))] = np.nan
        value = float(rng.choice([*range(-1, 7), np.nan]))
        new = basic_stats.midrank_percentile(history, value)
        assert _same(new, _old_midrank(history, value))
        assert _same(new, mp.midrank_percentile(history, value))


def test_midrank_never_reads_beyond_the_given_history() -> None:
    values = np.array([3.0, 1.0, 4.0, 1.0, 5.0, 9.0, 2.0, 6.0])
    before = [
        basic_stats.midrank_percentile(values[:i], values[i]) for i in range(1, 6)
    ]
    changed = values.copy()
    changed[6:] = [-100.0, 100.0]
    after = [
        basic_stats.midrank_percentile(changed[:i], changed[i]) for i in range(1, 6)
    ]
    assert before == after


@pytest.mark.parametrize(
    ("current", "base"),
    [
        (105.0, 100.0),
        (80.0, 100.0),
        (0.0, 3.0),
        (7, 3),
        (1e-12, 1e-12),
        (np.float64(1.1), np.float64(0.7)),
    ],
)
def test_changes_bit_identical_to_replaced_formulas(
    current: float, base: float
) -> None:
    assert basic_stats.relative_change(current, base) == current / base - 1
    assert basic_stats.percent_change(current, base) == 100 * (current / base - 1)
    assert china_macro.growth(current, base) == 100 * (current / base - 1)


@pytest.mark.parametrize("base", [0.0, -1.0, float("nan"), -0.0])
def test_changes_need_a_positive_base(base: float) -> None:
    assert basic_stats.relative_change(1.0, base) is None
    assert basic_stats.percent_change(1.0, base) is None
    assert china_macro.growth(1.0, base) is None


def test_nan_current_propagates() -> None:
    assert math.isnan(basic_stats.percent_change(float("nan"), 2.0))  # type: ignore[arg-type]


def _store(root: Path, source: str, name: str, frame: pd.DataFrame) -> None:
    macro.store(root / "macro", source, name, "synthetic", frame, NOW)


def test_monitor_yoy_skips_nonpositive_prior(tmp_path: Path) -> None:
    spec = monitor.Series("x", "x", pit.Release("M", 15), yoy=True)
    dates = pd.to_datetime(["2024-03-01", "2025-03-01"]).date
    for prior, expected in ((0.0, None), (-80.0, None), (80.0, 25.0)):
        root = tmp_path / str(prior)
        frame = pd.DataFrame({"date": dates, "value": [prior, 100.0]})
        _store(root, "fred", "x", frame)
        row = monitor.macro_panel([spec], NOW, root)[spec.key]
        assert row["day"] == "2025-03-01"
        assert row.get("value") == expected


def test_monitor_pink_sheet_changes_are_fractions(tmp_path: Path) -> None:
    spec = monitor.Series.of(mi.pink_sheet("copper", "美元/吨"), "铜")
    dates = pd.to_datetime(["2024-03-01", "2025-02-01", "2025-03-01"]).date
    _store(
        tmp_path,
        "worldbank",
        "cmo",
        pd.DataFrame(
            {"date": dates}
            | {
                column: [-5.0, 80.0, 100.0] if column == "copper" else [1.0, 2.0, 3.0]
                for column in macro.WORLDBANK_LABELS
            }
        ),
    )
    row = monitor.macro_panel([spec], NOW, tmp_path)[spec.key]
    assert row["value"] == 100.0
    assert row["mom"] == 100.0 / 80.0 - 1
    assert "yoy" not in row  # negative base is skipped, as before
