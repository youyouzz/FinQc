"""The candidate-versus-baseline comparison CLI on synthetic run directories."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from finqc.research.compare import compare

UNIT = 100_000_000  # TradeMaster's fixed-8 amounts.


def _run(
    root: Path,
    name: str,
    returns: np.ndarray,
    trade_share: float,
    sessions: pd.DatetimeIndex,
) -> Path:
    """A run directory shaped like `us_equity`'s: result.json (daily, fills) and summary.json.

    Each month-start session trades `trade_share` of equity on each side (buys and sells).
    """
    run = root / name
    run.mkdir()
    equity = 1_000_000 * np.cumprod(np.concatenate([[1.0], 1 + returns]))
    daily = [
        {"session": str(d.date()), "equity": str(round(v * UNIT))}
        for d, v in zip(sessions, equity, strict=True)
    ]
    fills = []
    month = None
    for i, d in enumerate(sessions[1:], start=1):
        if d.month != month:
            month = d.month
            value = trade_share * equity[i - 1]
            for side in ("buy", "sell"):
                fills.append(
                    {
                        "session": str(d.date()),
                        "side": side,
                        "quantity": 100,
                        "price": str(round(value / 100 * UNIT)),
                    }
                )
    (run / "result.json").write_text(json.dumps({"daily": daily, "fills": fills}))
    (run / "summary.json").write_text(
        json.dumps({"measured_from": str(sessions[0].date()), "snapshot_id": "snap"})
    )
    return run


@pytest.fixture
def runs(tmp_path: Path) -> tuple[Path, Path]:
    rng = np.random.default_rng(11)
    sessions = pd.bdate_range("2012-01-02", periods=1501)
    base = rng.normal(0.0004, 0.01, 1500)
    cand = 0.8 * base + rng.normal(0.0016, 0.006, 1500)
    return (
        _run(tmp_path, "candidate", cand, 0.3, sessions),
        _run(tmp_path, "baseline", base, 0.25, sessions),
    )


def test_compare_reports_the_gate_numbers(runs: tuple[Path, Path]) -> None:
    candidate, baseline = runs
    result = compare(candidate, baseline, replications=500)
    assert result["sessions"] == 1501 and result["same_snapshot"]
    diff = result["sharpe_difference"]
    assert diff["lower"] > 0 and diff["replications"] == 500
    assert diff["difference"] == pytest.approx(
        result["candidate_stats"]["sharpe_annual"]
        - result["baseline_stats"]["sharpe_annual"]
    )
    # 30% vs 25% per side each month: about 3.6 and 3.0 a year, ratio 1.2.
    assert result["candidate_stats"]["annual_turnover"] == pytest.approx(3.6, rel=0.15)
    assert result["turnover_ratio"] == pytest.approx(1.2, rel=0.05)
    assert all(result["gates"].values())
    reverse = compare(baseline, candidate, replications=500)
    assert not reverse["gates"]["sharpe_difference_positive"]


def test_compare_respects_the_window(runs: tuple[Path, Path]) -> None:
    candidate, baseline = runs
    result = compare(
        candidate,
        baseline,
        pd.Timestamp("2013-01-01"),
        pd.Timestamp("2014-12-31"),
        replications=200,
    )
    assert result["window"] == ["2013-01-01", "2014-12-31"]


def test_compare_cli_prints_and_writes_json(
    runs: tuple[Path, Path], tmp_path: Path
) -> None:
    candidate, baseline = runs
    output = tmp_path / "out" / "compare.json"
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "finqc.research.compare",
            str(candidate),
            str(baseline),
            "--end",
            "2015-06-30",
            "--replications",
            "300",
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    printed = json.loads(done.stdout)
    assert printed == json.loads(output.read_text())
    assert printed["window"][1] == "2015-06-30"
    assert set(printed["gates"]) == {
        "sharpe_difference_positive",
        "interval_lower_above_-0.05",
        "turnover_at_most_1.5x",
    }
