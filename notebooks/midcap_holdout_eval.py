"""Evaluation of the US midcap holdout test (ranks 501-1000, combined + 15% vol target).

Preregistration: ledger/experiments/20261130-us-midcap-combined-voltarget.md; original result:
ledger/experiments/20261130-us-midcap-combined-voltarget-result.md. The original evaluation
script was not kept; this rewrites it from the method stated in the result file:

  window 2011-01-07 close to 2026-11-25, daily simple returns, zero risk-free rate;
  PSR = finqc.research.stats.probabilistic_sharpe on the daily returns;
  benchmarks (IJH, SPY) = adjusted closes from data/market/us/clean/daily.parquet;
  criteria: 1. PSR(S*) >= 0.95; 2. Sharpe(S*) >= Sharpe(IJH); 3. MDD(S*) <= MDD(S0) * 2/3.

Validation: on the original runs (data/runs/us-equity/20261201T020419Z-multifactor-{6098d9,018b43}-
180b1a00efba) it reproduces data/runs/holdout-logs/evaluation.json exactly (max abs diff 0).
The benchmark numbers read today's clean data, so they match only while IJH/SPY history is
unchanged.

Each run pair is S* then S0, i.e. us_equity on a full us-top1000 snapshot with
  --model combined --universe-skip 500 --schedule daily_close --benchmark IJH.US
plus --vol-target 0.15 for S*.

Recheck of 2026-12-14 (after the clean ruleset 2 / snapshot v2 data fix, FinQc a7506e9):
  --pair original  data/runs/us-equity/...6098d9-180b1a00efba data/runs/us-equity/...018b43-180b1a00efba
  --pair prefix    data/runs/midcap-recheck/prefix/s_star/<run> data/runs/midcap-recheck/prefix/s0/<run>
  --pair repaired  data/runs/midcap-recheck/s_star/<run> data/runs/midcap-recheck/s0/<run>
"prefix" was built from the same raw data as "repaired" but with the clean.py and snapshot.py of
a7506e9^ (imported as modules from `git show a7506e9^:<path>`; clean output hash 2777fab6e507,
snapshot id e197faa2f588...), to separate the raw-data refresh from the fix itself.

Usage (repository root):
  .venv/bin/python notebooks/midcap_holdout_eval.py --pair NAME S_STAR S0 [--pair ...] \
      [--check data/runs/holdout-logs/evaluation.json] [--output FILE]
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from finqc.research.overfit import equity
from finqc.research.stats import probabilistic_sharpe
from finqc.research.us_equity import benchmark

START, END = date(2011, 1, 7), date(2026, 11, 25)
METRICS = ("cagr", "volatility", "sharpe", "max_drawdown", "psr")


def stats(eq: pd.Series) -> dict[str, float]:
    eq = eq[(eq.index >= pd.Timestamp(START)) & (eq.index <= pd.Timestamp(END))]
    r = eq.pct_change().dropna().to_numpy()
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    return {
        "cagr": float((eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1),
        "volatility": float(r.std(ddof=1) * np.sqrt(252)),
        "sharpe": float(r.mean() / r.std(ddof=1) * np.sqrt(252)),
        "max_drawdown": float((eq / eq.cummax() - 1).min()),
        "psr": probabilistic_sharpe(r),
    }


def bench(symbol: str, clean: Path) -> pd.Series:
    rows = benchmark(clean, START, END, symbol)
    return pd.Series(
        [float(v) for _, v in rows], index=pd.to_datetime([d for d, _ in rows])
    )


def evaluate(s_star: Path, s0: Path, clean: Path) -> dict:
    p: dict[str, dict[str, Any]] = {
        "S*": stats(equity(s_star)),
        "S0": stats(equity(s0)),
        "IJH": stats(bench("IJH.US", clean)),
        "SPY": stats(bench("SPY.US", clean)),
    }
    limit = p["S0"]["max_drawdown"] * 2 / 3
    p["criteria"] = {
        "1_psr_at_least_0.95": p["S*"]["psr"] >= 0.95,
        "2_sharpe_at_least_ijh": p["S*"]["sharpe"] >= p["IJH"]["sharpe"],
        "3_drawdown_within_two_thirds_of_s0": p["S*"]["max_drawdown"] >= limit,
        "drawdown_limit": limit,
    }
    p["runs"] = {"S*": str(s_star), "S0": str(s0)}
    return p


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--pair",
        nargs=3,
        action="append",
        required=True,
        metavar=("NAME", "S_STAR", "S0"),
    )
    ap.add_argument("--clean", type=Path, default=Path("data/market/us/clean"))
    ap.add_argument(
        "--check", type=Path, help="evaluation.json to compare the first pair against"
    )
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()

    out = {name: evaluate(Path(a), Path(b), args.clean) for name, a, b in args.pair}
    names = list(out)
    if args.check:
        ref = json.loads(args.check.read_text())["performance"]
        first = out[names[0]]
        diff = max(abs(first[k][m] - ref[k][m]) for k in ref for m in ref[k])
        print(f"check {names[0]} against {args.check}: max abs diff {diff:.3g}")
    for k in ("S*", "S0", "IJH", "SPY"):
        print(k)
        for m in METRICS:
            print(f"  {m:<13}" + "".join(f"{out[n][k][m]:>10.4f}" for n in names))
    print("criteria")
    for c in out[names[0]]["criteria"]:
        cells = (out[n]["criteria"][c] for n in names)
        print(
            f"  {c:<36}"
            + "".join(
                f"{v:>10.4f}" if isinstance(v, float) else f"{v!s:>10}" for v in cells
            )
        )
    print("columns: " + ", ".join(names))
    if args.output:
        args.output.write_text(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
