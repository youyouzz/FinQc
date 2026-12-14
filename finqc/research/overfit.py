"""How much of a chosen backtest's result could be luck from trying many variants?

    python -m finqc.research.overfit --select <run dir> <run dir> [<run dir> ...]

Reads the daily equity of every run (`result.json` from `finqc.research.us_equity` or the older
`us_momentum` runner), cuts all of them to a common window, drops runs whose configuration
repeats another's, and reports:

- for the selected run: Sharpe, probabilistic Sharpe (P(true Sharpe > 0)) and deflated Sharpe
  (P(true Sharpe > the best of the trials by luck)). The number of trials is the number of runs
  given, or `--n-trials` (e.g. every backtest tried so far, as `docs/factor-loop/README.md`
  requires); the spread of trial Sharpes always comes from the runs given;
- for the set of trials: the probability of backtest overfitting (PBO).

Writes `summary.json` under `data/runs/overfit/`.
"""

from __future__ import annotations

import argparse
import json
import math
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


def deflated(
    returns: np.ndarray, trial_sharpes: list[float], n_trials: int
) -> tuple[float, float]:
    """(DSR, luck benchmark) against the best of `n_trials` trials with the given Sharpe spread.

    Same as `finqc.research.stats.deflated_sharpe` when `n_trials == len(trial_sharpes)`.
    """
    variance = float(np.var(trial_sharpes, ddof=1)) if len(trial_sharpes) > 1 else 0.0
    threshold = expected_max_sharpe(n_trials, variance)
    return probabilistic_sharpe(returns, threshold), threshold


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
    parser.add_argument("--output", type=Path, default=Path("data/runs/overfit"))
    args = parser.parse_args()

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
    run_dir = args.output / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    run_dir.mkdir(parents=True)
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, default=str) + "\n"
    )
    print(
        json.dumps(
            {k: v for k, v in summary.items() if k != "runs"}, indent=2, default=str
        )
    )
    print(f"-> {run_dir}")


if __name__ == "__main__":
    np.seterr(all="ignore")
    main()
