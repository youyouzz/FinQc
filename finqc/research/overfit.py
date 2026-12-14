"""How much of a chosen backtest's result could be luck from trying many variants?

    python -m finqc.research.overfit --select <run dir> <run dir> [<run dir> ...]

Reads the daily equity of every run (`result.json` from `finqc.research.us_equity` or the older
`us_momentum` runner), cuts all of them to a common window, drops runs whose configuration
repeats another's, and reports:

- for the selected run: Sharpe, probabilistic Sharpe (P(true Sharpe > 0)) and deflated Sharpe
  (P(true Sharpe > the best of the trials by luck)). The number of trials is the number of runs
  given, or `--n-trials` (e.g. every backtest tried so far, as `docs/factor-loop/README.md`
  requires); the spread of trial Sharpes comes from the DSR variance rule (`--dsr-variance`);
- for the set of trials: the probability of backtest overfitting (PBO).

DSR variance rules (the "trial Sharpe variance" in the luck threshold):

- `runs@1` (default, the original behaviour): the sample variance of the Sharpe ratios of the
  distinct runs given. Runs of one family are often near-identical, so this is tiny and DSR is
  close to 1 (`docs/factor-loop/待拍板.md` item 5).
- `pooled@1` (`docs/fundamental-loop/README.md`, 试验怎么计数): the sample variance of the Sharpe
  ratios of every counted trial in the `--pool` CSVs (`trials.csv` rows with `kind=backtest` and
  `status!=failed`; each row's `run_dir` is resolved from the working directory). Every pooled
  curve is cut to `--start`..`--end` before anything is computed from it (`--end` is required),
  and its per-period Sharpe is computed like the runs' trial Sharpes. Run dirs listed twice count
  once; rows whose `run_dir` does not exist are skipped and reported. The `runs@1` fields of the
  output are kept unchanged; the pooled numbers are added as `pooled_*` fields.

Writes `summary.json` under `data/runs/overfit/`.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from finqc.research.stats import (
    expected_max_sharpe,
    pbo,
    probabilistic_sharpe,
    sharpe,
)

TRADING_DAYS = 252
RUNS_VARIANCE = "runs@1"
POOLED_VARIANCE = "pooled@1"
DSR_VARIANCE_RULES = (RUNS_VARIANCE, POOLED_VARIANCE)


def equity(run: Path) -> pd.Series:
    raw = json.loads((run / "result.json").read_text())
    rows = pd.DataFrame(raw["daily"])
    series = pd.Series(
        rows["equity"].astype(float).to_numpy(), index=pd.to_datetime(rows["session"])
    )
    return series.sort_index()


def config(run: Path) -> str:
    summary = json.loads((run / "summary.json").read_text())
    keys = ("strategy_version", "params", "overlay", "risk")
    return json.dumps({k: summary.get(k) for k in keys}, sort_keys=True, default=str)


def sharpe_variance(trial_sharpes: Sequence[float]) -> float:
    """Sample variance (ddof 1) of per-period trial Sharpes; 0 for fewer than two."""
    return float(np.var(trial_sharpes, ddof=1)) if len(trial_sharpes) > 1 else 0.0


def deflated(
    returns: np.ndarray, trial_sharpes: Sequence[float], n_trials: int
) -> tuple[float, float]:
    """(DSR, luck benchmark) against the best of `n_trials` trials with the given Sharpe spread.

    Same as `finqc.research.stats.deflated_sharpe` when `n_trials == len(trial_sharpes)`.
    With `pooled@1` the trial Sharpes are the pool's (`pooled_sharpes`).
    """
    threshold = expected_max_sharpe(n_trials, sharpe_variance(trial_sharpes))
    return probabilistic_sharpe(returns, threshold), threshold


def counted_trials(rows: Iterable[Mapping[str, str | None]]) -> list[str]:
    """`run_dir` of every counted trial: `kind=backtest` and `status!=failed`, in order.

    Rows without a `run_dir` are dropped (they cannot be pooled); duplicates are kept here and
    removed by `pooled_sharpes`.
    """
    dirs = []
    for row in rows:
        if (row.get("kind") or "").strip() != "backtest":
            continue
        if (row.get("status") or "").strip() == "failed":
            continue
        run_dir = (row.get("run_dir") or "").strip()
        if run_dir:
            dirs.append(run_dir)
    return dirs


def read_trials(paths: Sequence[Path]) -> list[str]:
    """`counted_trials` of several `trials.csv` files; a missing or header-only file adds none."""
    dirs: list[str] = []
    for path in paths:
        if not path.exists():
            continue
        with path.open(newline="") as handle:
            dirs.extend(counted_trials(csv.DictReader(handle)))
    return dirs


def window_equity(run: Path, start: pd.Timestamp, end: pd.Timestamp) -> pd.Series:
    """The run's daily equity cut to `start`..`end` (inclusive); nothing outside is returned."""
    if pd.isna(end):
        raise ValueError("the pooled window needs an end date")
    return equity(run).loc[start:end]


def window_sharpe(curve: pd.Series) -> float:
    """Per-period Sharpe of the curve's simple daily returns, as for the runs' trial Sharpes."""
    return sharpe(curve.pct_change().dropna().to_numpy())


@dataclass(frozen=True)
class Pool:
    """Per-period research-window Sharpe of each distinct pooled run, and what was skipped."""

    sharpes: dict[str, float]
    skipped: list[dict[str, str]] = field(default_factory=list)
    listed: int = 0  # Counted rows before deduplication and skipping.

    @property
    def variance(self) -> float:
        return sharpe_variance(list(self.sharpes.values()))


def pooled_sharpes(
    run_dirs: Sequence[str],
    start: pd.Timestamp,
    end: pd.Timestamp,
    *,
    load: Callable[[Path, pd.Timestamp, pd.Timestamp], pd.Series] = window_equity,
) -> Pool:
    """`pooled@1`: the window Sharpe of each distinct existing run dir in `run_dirs`.

    `load` returns a run's equity already cut to the window (default `window_equity`); the Sharpe
    is computed from that cut curve only. A run dir listed twice (same resolved path) counts once;
    one that does not exist, or has fewer than three sessions in the window, is skipped.
    """
    sharpes: dict[str, float] = {}
    seen: set[Path] = set()
    skipped: list[dict[str, str]] = []
    for run_dir in run_dirs:
        path = Path(run_dir)
        key = path.resolve()
        if key in seen:
            continue
        seen.add(key)
        if not path.is_dir():
            skipped.append({"run_dir": run_dir, "reason": "missing"})
            continue
        curve = load(path, start, end).dropna()
        if len(curve) and (curve.index[0] < start or curve.index[-1] > end):
            raise ValueError(
                f"{run_dir}: the loader returned sessions outside the window"
            )
        if len(curve) < 3:
            skipped.append(
                {"run_dir": run_dir, "reason": "fewer than 3 sessions in window"}
            )
            continue
        value = window_sharpe(curve)
        if not math.isfinite(value):
            skipped.append({"run_dir": run_dir, "reason": "Sharpe undefined"})
            continue
        sharpes[run_dir] = value
    return Pool(sharpes=sharpes, skipped=skipped, listed=len(run_dirs))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", type=Path, nargs="+")
    parser.add_argument("--select", type=Path, required=True)
    parser.add_argument(
        "--start", type=pd.Timestamp, default=pd.Timestamp("2011-01-07")
    )
    parser.add_argument("--end", type=pd.Timestamp)
    parser.add_argument("--blocks", type=int, default=16)
    parser.add_argument(
        "--n-trials",
        type=int,
        help="trials the DSR pays for (default: the number of distinct runs given)",
    )
    parser.add_argument(
        "--dsr-variance",
        choices=DSR_VARIANCE_RULES,
        default=RUNS_VARIANCE,
        help="trial Sharpe variance for the DSR luck threshold (see the module docstring)",
    )
    parser.add_argument(
        "--pool",
        type=Path,
        nargs="+",
        default=[],
        help="trials.csv files whose counted trials make the pooled@1 variance",
    )
    parser.add_argument("--output", type=Path, default=Path("data/runs/overfit"))
    args = parser.parse_args()
    pooled = args.dsr_variance == POOLED_VARIANCE
    if pooled and args.end is None:
        parser.error("--dsr-variance pooled@1 needs --end")
    if pooled and not args.pool:
        parser.error("--dsr-variance pooled@1 needs --pool <trials.csv> [...]")
    if args.pool and not pooled:
        parser.error("--pool is only used with --dsr-variance pooled@1")

    runs: dict[str, Path] = {}
    for run in [args.select, *args.runs]:
        runs.setdefault(config(run), run)  # Keep the first run of each configuration.
    names = [run.name for run in runs.values()]
    curves = pd.DataFrame({run.name: equity(run) for run in runs.values()})
    curves = curves.loc[args.start : args.end].dropna()
    returns = curves.pct_change().dropna()
    trial_sharpes = [sharpe(returns[c].to_numpy()) for c in returns]
    chosen = returns[args.select.name].to_numpy()
    n_trials = len(trial_sharpes) if args.n_trials is None else args.n_trials
    if n_trials < len(trial_sharpes):
        parser.error("--n-trials is smaller than the number of distinct runs given")
    dsr, threshold = deflated(chosen, trial_sharpes, n_trials)
    overfit = pbo(returns.to_numpy(), blocks=args.blocks)
    summary: dict[str, Any] = {
        "window": [str(returns.index[0].date()), str(returns.index[-1].date())],
        "trials": len(names),
        "n_trials": n_trials,
        "runs": names,
        "selected": args.select.name,
        "selected_sharpe_annual": sharpe(chosen) * math.sqrt(TRADING_DAYS),
        "psr": probabilistic_sharpe(chosen),
        "dsr": dsr,
        "luck_sharpe_annual": threshold * math.sqrt(TRADING_DAYS),
        "trial_sharpes_annual": {
            n: s * math.sqrt(TRADING_DAYS)
            for n, s in zip(names, trial_sharpes, strict=True)
        },
        "pbo": overfit,
        "note": "in-sample overfitting check on the runs given",
    }
    summary["dsr_variance"] = args.dsr_variance
    if pooled:
        pool = pooled_sharpes(read_trials(args.pool), args.start, args.end)
        if len(pool.sharpes) < 2:
            parser.error("the pool has fewer than two usable runs")
        pooled_dsr, pooled_threshold = deflated(
            chosen, list(pool.sharpes.values()), n_trials
        )
        summary.update(
            {
                "pool_files": [str(p) for p in args.pool],
                "pool_window": [str(args.start.date()), str(args.end.date())],
                "pool_listed": pool.listed,
                "pool_size": len(pool.sharpes),
                "pooled_sharpe_variance": pool.variance,
                "pooled_sharpe_variance_annual": pool.variance * TRADING_DAYS,
                "pooled_luck_sharpe_annual": pooled_threshold * math.sqrt(TRADING_DAYS),
                "pooled_dsr": pooled_dsr,
                "pool_skipped": pool.skipped,
                "pool_sharpes_annual": {
                    k: v * math.sqrt(TRADING_DAYS) for k, v in pool.sharpes.items()
                },
            }
        )
    run_dir = args.output / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    run_dir.mkdir(parents=True)
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, default=str) + "\n"
    )
    print(
        json.dumps(
            {
                k: v
                for k, v in summary.items()
                if k not in ("runs", "pool_sharpes_annual")
            },
            indent=2,
            default=str,
        )
    )
    print(f"-> {run_dir}")


if __name__ == "__main__":
    np.seterr(all="ignore")
    main()
