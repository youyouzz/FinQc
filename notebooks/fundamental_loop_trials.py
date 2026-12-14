"""Append one run to `docs/fundamental-loop/trials.csv` from a `spy_compare.py` summary.

    .venv/bin/python notebooks/fundamental_loop_trials.py \
        --summary data/runs/fundamental-loop/spy-compare/<ts>/summary.json --label <label> \
        --direction D1 --trial-id D1-B01 --kind backtest --config "<the us_equity command>" \
        [--status ok] [--note "..."]

Window figures (CAGR, Sharpe, max drawdown, CAGR difference to SPY and its 90% interval lower
bound) come from the spy_compare summary, so every row of the loop is measured the same way;
the snapshot, FinQc commit and annual turnover come from the run's own `summary.json` and
`request.json`. The window is written into `note`.
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import UTC, datetime
from pathlib import Path

TRIALS = Path("docs/fundamental-loop/trials.csv")
COLUMNS = [
    "time_utc",
    "direction",
    "trial_id",
    "kind",
    "config",
    "snapshot",
    "finqc_commit",
    "run_dir",
    "cagr",
    "spy_cagr",
    "excess_cagr",
    "excess_lo90",
    "sharpe",
    "max_drawdown",
    "turnover",
    "status",
    "note",
]
KINDS = ("baseline", "backtest", "recheck", "robustness", "validation", "diagnostic")
STATUSES = ("ok", "failed", "abandoned")


def row(args: argparse.Namespace) -> dict[str, str]:
    compare = json.loads(Path(args.summary).read_text())
    run = Path(compare["runs"][args.label])
    series = compare["series"][args.label]
    lump = series["lump_sum"]
    diff = series["versus_spy"]["cagr_difference"]
    summary = json.loads((run / "summary.json").read_text())
    request = json.loads((run / "request.json").read_text())
    snapshot = Path(
        str(request.get("snapshot_path", summary.get("snapshot_id", "")))
    ).name
    window = f"{compare['args']['start']}..{compare['args']['end']}"
    note = f"window {window}; spy_compare {Path(args.summary).parent.name}"
    if args.note:
        note = f"{note}; {args.note}"
    return {
        "time_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "direction": args.direction,
        "trial_id": args.trial_id,
        "kind": args.kind,
        "config": args.config,
        "snapshot": snapshot,
        "finqc_commit": str(summary.get("finqc_commit", ""))[:7],
        "run_dir": str(run).rstrip("/"),
        "cagr": f"{lump['cagr']:.6f}",
        "spy_cagr": f"{diff['cagr_b']:.6f}",
        "excess_cagr": f"{diff['difference']:.6f}",
        "excess_lo90": f"{diff['lower']:.6f}",
        "sharpe": f"{lump['sharpe']:.4f}",
        "max_drawdown": f"{lump['max_drawdown']:.4f}",
        "turnover": f"{summary.get('annual_turnover', float('nan')):.3f}",
        "status": args.status,
        "note": note,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--summary", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--direction", required=True)
    parser.add_argument("--trial-id", required=True)
    parser.add_argument("--kind", choices=KINDS, required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--status", choices=STATUSES, default="ok")
    parser.add_argument("--note", default="")
    parser.add_argument("--trials", type=Path, default=TRIALS)
    args = parser.parse_args()
    with args.trials.open() as fh:
        header = next(csv.reader(fh))
    if header != COLUMNS:
        parser.error(f"{args.trials} header differs from the README columns")
    out = row(args)
    with args.trials.open("a", newline="") as fh:
        csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n").writerow(out)
    print(
        f"{out['trial_id']}: CAGR {float(out['cagr']):.2%}, vs SPY "
        f"{float(out['excess_cagr']):+.2%} (lo90 {float(out['excess_lo90']):+.2%})"
    )


if __name__ == "__main__":
    main()
