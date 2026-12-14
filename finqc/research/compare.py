"""Compare a candidate backtest with a baseline on the days both cover: the candidate gate numbers.

    python -m finqc.research.compare <candidate run dir> <baseline run dir> [--start] [--end]

Reads the daily equity and fills of both runs (`result.json` from `finqc.research.us_equity`),
cuts them to their common sessions from the later of the two `measured_from` dates (the close
before each run's first fill, from `summary.json`), and reports for each run the annualized
return, annualized Sharpe and annual turnover, then the Sharpe difference with a block bootstrap
interval (`finqc.research.stats.sharpe_difference_interval`) and the turnover ratio.

It also checks the two gates of `docs/factor-loop/README.md` that these numbers decide:
Sharpe difference > 0 with the interval's lower end > -0.05, and annual turnover at most 1.5
times the baseline's. DSR and PBO come from `finqc.research.overfit`. Prints JSON; `--output`
also writes it to a file.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pandas as pd

from finqc.research.overfit import equity
from finqc.research.stats import sharpe, sharpe_difference_interval

TRADING_DAYS = 252
LOWER_BOUND_FLOOR = -0.05
TURNOVER_CAP = 1.5


def traded_value(run: Path) -> pd.Series:
    """Traded value per session, in the same fixed-8 units as `equity` (price is fixed-8)."""
    fills = json.loads((run / "result.json").read_text())["fills"]
    if not fills:
        return pd.Series(dtype=float)
    rows = pd.DataFrame(fills)
    value = rows["quantity"].astype(float) * rows["price"].astype(float)
    return value.groupby(pd.to_datetime(rows["session"])).sum().sort_index()


def measured_from(run: Path) -> pd.Timestamp | None:
    path = run / "summary.json"
    if not path.exists():
        return None
    value = json.loads(path.read_text()).get("measured_from")
    return pd.Timestamp(value) if value else None


def snapshot_id(run: Path) -> str | None:
    path = run / "summary.json"
    if not path.exists():
        return None
    value = json.loads(path.read_text()).get("snapshot_id")
    return str(value) if value else None


def describe(curve: pd.Series, traded: pd.Series) -> dict[str, float]:
    """Annualized return (CAGR), annual Sharpe and annual turnover over the curve's window.

    Turnover counts fills after the first close (that close is the base of the first return)
    up to the last: half the traded value over the average equity, per year, as in `us_equity`.
    """
    returns = curve.pct_change().dropna()
    years = (curve.index[-1] - curve.index[0]).days / 365.25
    in_window = traded[
        (traded.index > curve.index[0]) & (traded.index <= curve.index[-1])
    ]
    return {
        "annual_return": float((curve.iloc[-1] / curve.iloc[0]) ** (1 / years) - 1),
        "sharpe_annual": sharpe(returns.to_numpy()) * math.sqrt(TRADING_DAYS),
        "annual_turnover": float(in_window.sum()) / 2 / float(curve.mean()) / years,
    }


def compare(
    candidate: Path,
    baseline: Path,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
    *,
    block_length: float | None = None,
    replications: int = 2000,
    confidence: float = 0.90,
    seed: int = 20261214,
) -> dict[str, Any]:
    curves = pd.DataFrame(
        {"candidate": equity(candidate), "baseline": equity(baseline)}
    )
    curves = curves.dropna()
    starts = [
        t
        for t in (start, measured_from(candidate), measured_from(baseline))
        if t is not None
    ]
    if starts:
        curves = curves.loc[max(starts) :]
    curves = curves.loc[:end]
    if len(curves) < 4:
        raise ValueError("fewer than four common sessions")
    returns = curves.pct_change().dropna()
    interval = sharpe_difference_interval(
        returns["candidate"].to_numpy(),
        returns["baseline"].to_numpy(),
        block_length=block_length,
        replications=replications,
        confidence=confidence,
        periods_per_year=TRADING_DAYS,
        seed=seed,
    )
    cand = describe(curves["candidate"], traded_value(candidate))
    base = describe(curves["baseline"], traded_value(baseline))
    ratio = (
        cand["annual_turnover"] / base["annual_turnover"]
        if base["annual_turnover"] > 0
        else float("nan")
    )
    snapshots = {"candidate": snapshot_id(candidate), "baseline": snapshot_id(baseline)}
    return {
        "candidate": str(candidate),
        "baseline": str(baseline),
        "window": [str(curves.index[0].date()), str(curves.index[-1].date())],
        "sessions": len(curves),
        "snapshot_id": snapshots,
        "same_snapshot": snapshots["candidate"] == snapshots["baseline"],
        "candidate_stats": cand,
        "baseline_stats": base,
        "sharpe_difference": asdict(interval),
        "turnover_ratio": ratio,
        "gates": {
            "sharpe_difference_positive": interval.difference > 0,
            f"interval_lower_above_{LOWER_BOUND_FLOOR}": interval.lower
            > LOWER_BOUND_FLOOR,
            f"turnover_at_most_{TURNOVER_CAP}x": bool(ratio <= TURNOVER_CAP),
        },
        "note": "discovery-sample gates only; DSR and PBO come from finqc.research.overfit",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("candidate", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--start", type=pd.Timestamp)
    parser.add_argument("--end", type=pd.Timestamp)
    parser.add_argument(
        "--block-length",
        type=float,
        help="mean block length in sessions (default: Politis-White automatic)",
    )
    parser.add_argument("--replications", type=int, default=2000)
    parser.add_argument("--confidence", type=float, default=0.90)
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument("--output", type=Path, help="also write the JSON to this file")
    args = parser.parse_args()
    result = compare(
        args.candidate,
        args.baseline,
        args.start,
        args.end,
        block_length=args.block_length,
        replications=args.replications,
        confidence=args.confidence,
        seed=args.seed,
    )
    text = json.dumps(result, indent=2, default=str) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
