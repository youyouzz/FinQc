"""The `pooled@1` DSR variance of `finqc.research.overfit` on synthetic run directories."""

from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from finqc.research.overfit import (
    counted_trials,
    deflated,
    pooled_sharpes,
    read_trials,
    sharpe_variance,
    window_equity,
)
from finqc.research.stats import (
    deflated_sharpe,
    expected_max_sharpe,
    probabilistic_sharpe,
    sharpe,
)

SESSIONS = pd.bdate_range("2011-01-03", "2021-12-31")
START, END = pd.Timestamp("2011-01-07"), pd.Timestamp("2019-12-31")
FIELDS = ["trial_id", "kind", "run_dir", "status"]


def _run(root: Path, name: str, returns: np.ndarray, params: str = "") -> Path:
    """A run directory with `result.json` (daily equity) and `summary.json` (configuration)."""
    run = root / name
    run.mkdir(parents=True)
    equity = 1_000_000 * np.cumprod(np.concatenate([[1.0], 1 + returns]))
    daily = [
        {"session": str(d.date()), "equity": str(v)}
        for d, v in zip(SESSIONS, equity, strict=True)
    ]
    (run / "result.json").write_text(json.dumps({"daily": daily, "fills": []}))
    (run / "summary.json").write_text(
        json.dumps({"strategy_version": "s:v1", "params": params or name})
    )
    return run


def _returns(seed: int, mean: float = 0.0004) -> np.ndarray:
    return np.random.default_rng(seed).normal(mean, 0.01, len(SESSIONS) - 1)


def _trials(path: Path, rows: list[dict[str, str]]) -> Path:
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _window_sharpe(run: Path) -> float:
    curve = window_equity(run, START, END)
    return sharpe(curve.pct_change().dropna().to_numpy())


def test_pooled_threshold_matches_expected_max_sharpe(tmp_path: Path) -> None:
    runs = [_run(tmp_path, f"r{i}", _returns(i, 0.0002 * i)) for i in range(5)]
    pool = pooled_sharpes([str(r) for r in runs], START, END)
    expected = [_window_sharpe(r) for r in runs]
    assert list(pool.sharpes.values()) == pytest.approx(expected)
    assert pool.variance == pytest.approx(np.var(expected, ddof=1))
    chosen = _returns(99)
    dsr, threshold = deflated(chosen, list(pool.sharpes.values()), 48)
    assert threshold == pytest.approx(expected_max_sharpe(48, pool.variance))
    assert dsr == pytest.approx(probabilistic_sharpe(chosen, threshold))
    # With n_trials equal to the pool size it is the textbook DSR on the pool.
    assert deflated(chosen, expected, 5) == pytest.approx(
        deflated_sharpe(chosen, expected)
    )
    assert sharpe_variance([0.1]) == 0.0


def test_data_after_the_end_cannot_change_the_pool(tmp_path: Path) -> None:
    base = _returns(1)
    wild = base.copy()
    after = SESSIONS[1:] > END
    wild[after] = np.random.default_rng(3).normal(0.05, 0.2, after.sum())
    calm = pooled_sharpes(
        [
            str(_run(tmp_path / "a", "x", base)),
            str(_run(tmp_path / "a", "y", _returns(2))),
        ],
        START,
        END,
    )
    stormy = pooled_sharpes(
        [
            str(_run(tmp_path / "b", "x", wild)),
            str(_run(tmp_path / "b", "y", _returns(2))),
        ],
        START,
        END,
    )
    assert list(calm.sharpes.values()) == list(stormy.sharpes.values())
    # The cut is applied before the Sharpe: a loader that leaks later sessions is refused.
    with pytest.raises(ValueError):
        pooled_sharpes(
            [str(tmp_path / "a" / "x")],
            START,
            END,
            load=lambda run, start, end: window_equity(
                run, start, END + pd.Timedelta(days=30)
            ),
        )
    with pytest.raises(ValueError):
        window_equity(tmp_path / "a" / "x", START, pd.NaT)  # type: ignore[arg-type]


def test_counted_trials_filter_kind_and_status(tmp_path: Path) -> None:
    rows = [
        {"kind": "backtest", "status": "ok", "run_dir": "a"},
        {"kind": "backtest", "status": "failed", "run_dir": "b"},
        {"kind": "baseline", "status": "ok", "run_dir": "c"},
        {"kind": "ic", "status": "ok", "run_dir": "d"},
        {"kind": "recheck", "status": "ok", "run_dir": "e"},
        {"kind": "backtest", "status": "abandoned", "run_dir": "f"},
        {"kind": "backtest", "status": "ok", "run_dir": ""},
        {"kind": "backtest", "status": "ok", "run_dir": "a"},
    ]
    assert counted_trials(rows) == ["a", "f", "a"]
    one = _trials(tmp_path / "one.csv", [{**r, "trial_id": "t"} for r in rows])
    header_only = _trials(tmp_path / "header.csv", [])
    assert read_trials([one, header_only, tmp_path / "missing.csv"]) == ["a", "f", "a"]


def test_duplicates_count_once_and_missing_dirs_are_reported(tmp_path: Path) -> None:
    a = _run(tmp_path, "a", _returns(1))
    b = _run(tmp_path, "b", _returns(2))
    listed = [str(a), str(b), str(a), str(tmp_path / "." / "b"), str(tmp_path / "gone")]
    pool = pooled_sharpes(listed, START, END)
    assert list(pool.sharpes) == [str(a), str(b)]
    assert pool.listed == 5
    assert pool.skipped == [{"run_dir": str(tmp_path / "gone"), "reason": "missing"}]


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "finqc.research.overfit", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _summary(output: Path) -> dict:
    (folder,) = list(output.iterdir())
    return json.loads((folder / "summary.json").read_text())


def test_cli_default_is_unchanged_and_pooled_adds_fields(tmp_path: Path) -> None:
    family = [
        _run(tmp_path / "family", f"f{i}", _returns(10 + i, 0.0005)) for i in range(3)
    ]
    others = [
        _run(tmp_path / "loop", f"o{i}", _returns(20 + i, 0.0001 * i)) for i in range(4)
    ]
    names = [str(r) for r in family]
    out = tmp_path / "out-default"
    done = _cli(
        *names, "--select", names[0], "--end", "2019-12-31", "--output", str(out)
    )
    assert done.returncode == 0, done.stderr
    plain = _summary(out)
    curves = pd.DataFrame({r.name: window_equity(r, START, END) for r in family})
    returns = curves.pct_change().dropna()
    trial = [sharpe(returns[c].to_numpy()) for c in returns]
    dsr, threshold = deflated_sharpe(returns["f0"].to_numpy(), trial)
    assert plain["dsr"] == pytest.approx(dsr)
    assert plain["luck_sharpe_annual"] == pytest.approx(threshold * math.sqrt(252))
    assert plain["dsr_variance"] == "runs@1"
    assert not any(k.startswith("pool") for k in plain)

    factor = _trials(
        tmp_path / "factor.csv",
        [
            {"trial_id": r.name, "kind": "backtest", "run_dir": str(r), "status": "ok"}
            for r in others
        ]
        + [
            {
                "trial_id": "x",
                "kind": "backtest",
                "run_dir": str(tmp_path / "gone"),
                "status": "ok",
            }
        ],
    )
    fundamental = _trials(tmp_path / "fundamental.csv", [])
    out = tmp_path / "out-pooled"
    args = [
        *names,
        "--select",
        names[0],
        "--n-trials",
        "48",
        "--dsr-variance",
        "pooled@1",
    ]
    pool_args = ["--pool", str(factor), str(fundamental), "--output", str(out)]
    refused = _cli(*args, *pool_args)
    assert refused.returncode == 2 and "--end" in refused.stderr
    done = _cli(*args, "--end", "2019-12-31", *pool_args)
    assert done.returncode == 0, done.stderr
    pooled = _summary(out)
    for key in ("window", "runs", "psr", "trial_sharpes_annual", "pbo"):
        assert pooled[key] == plain[key]
    # The runs@1 fields stay as they were, here with 48 trials paid for.
    old_dsr, old_luck = deflated(returns["f0"].to_numpy(), trial, 48)
    assert pooled["dsr"] == pytest.approx(old_dsr)
    assert pooled["luck_sharpe_annual"] == pytest.approx(old_luck * math.sqrt(252))
    expected = [_window_sharpe(r) for r in others]
    variance = float(np.var(expected, ddof=1))
    assert pooled["dsr_variance"] == "pooled@1"
    assert pooled["pool_size"] == 4 and pooled["pool_listed"] == 5
    assert pooled["pooled_sharpe_variance"] == pytest.approx(variance)
    luck = expected_max_sharpe(48, variance)
    assert pooled["pooled_luck_sharpe_annual"] == pytest.approx(luck * math.sqrt(252))
    assert pooled["pooled_dsr"] == pytest.approx(
        probabilistic_sharpe(returns["f0"].to_numpy(), luck)
    )
    assert pooled["pool_skipped"] == [
        {"run_dir": str(tmp_path / "gone"), "reason": "missing"}
    ]
    assert pooled["pool_window"] == ["2011-01-07", "2019-12-31"]
