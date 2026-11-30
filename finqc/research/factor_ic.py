"""Evaluate stock factors on a snapshot: monthly rank IC, quintile spreads, factor correlation.

    python -m finqc.research.factor_ic data/snapshots/us-top1000-<hash> [--model combined]

At every monthly rebalance the backtest would make (first week-end decision of each month), take
the same universe the strategies use (largest `--universe` stocks by as-of market cap), compute
each factor and the composite exactly as `finqc.strategies.multifactor` does, and measure the
return to the next rebalance close (each factor's IC uses the stocks that have it). A stock whose
listing ends in between is valued at its last close. Factors are direction-adjusted (`--model`,
see `finqc.models.combine.MODELS`), so a positive IC means the factor works in the intended
direction.

This is a descriptive tool with no costs or trading rules. Results are exploratory unless the
run was preregistered; do not use it on a holdout period.

Writes `summary.json` and `monthly.csv` under `data/runs/factor-ic/`.
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import UTC, date, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

import pandas as pd

from finqc.engine import Snapshot
from finqc.engine.adapters import MARKET_CAP, fundamental_values
from finqc.features import pit, stock
from finqc.features.fundamentals import FACTORS as FUNDAMENTAL_FACTORS
from finqc.features.fundamentals import FundamentalTable
from finqc.models.combine import MODELS, Composite, rank_scores
from finqc.strategies.multifactor import factor_values
from finqc.strategies.portfolio import is_rebalance, select_universe

COMPOSITE = "composite"


def rebalance_sessions(sessions: tuple[date, ...]) -> list[date]:
    """First week-end session of each month, as the `week_end` schedule plus monthly rule."""
    ends = [
        d
        for d, n in zip(sessions, (*sessions[1:], None), strict=True)
        if n is None or d.isocalendar()[:2] != n.isocalendar()[:2]
    ]
    out: list[date] = []
    for d in ends:
        if is_rebalance(d, out[-1] if out else None):
            out.append(d)
    return out


def exit_close(snapshot: Snapshot, symbol: str, start: date, end: date) -> float | None:
    """Last available adjusted close of `symbol` from `start` through `end`."""
    sessions = snapshot.sessions
    lo, hi = sessions.index(start), sessions.index(end)
    for i in range(hi, lo - 1, -1):
        day = snapshot.day(sessions[i])
        if symbol in day.instruments:
            window = day.closes(symbol, adjusted=True, limit=i - lo + 1)
            return next((c for c in reversed(window) if c is not None), None)
    return None


def cross_section(
    snapshot: Snapshot,
    session: date,
    following: date,
    universe_size: int,
    model: Composite,
    table: FundamentalTable | None = None,
) -> pd.DataFrame:
    """Direction-adjusted factors, composite and forward return per stock at one rebalance."""
    day = snapshot.day(session)
    universe = select_universe(day.scores(MARKET_CAP), universe_size)
    closes = {s: day.closes(s, adjusted=True, limit=stock.WINDOW) for s in universe}
    caps = day.scores(MARKET_CAP)
    fundamental = fundamental_values(table, session, {s: caps[s] for s in universe})
    values = factor_values(closes, model.factors, fundamental)
    out = pd.DataFrame(
        {
            c.factor: c.direction * values[c.factor]
            for c in model.components
            if c.weight > 0
        }
    )
    out[COMPOSITE] = rank_scores(values, model)
    later = snapshot.day(following)
    gap = snapshot.sessions.index(following) - snapshot.sessions.index(session) + 1
    forward: dict[str, float] = {}
    for symbol in universe:
        entry = closes[symbol][-1]
        if entry is None:
            continue
        if symbol in later.instruments:
            window = later.closes(symbol, adjusted=True, limit=gap)
            last = next((c for c in reversed(window) if c is not None), None)
        else:
            last = exit_close(snapshot, symbol, session, following)
        if last is not None:
            forward[symbol] = last / entry - 1
    out["forward"] = pd.Series(forward)
    return out


def summarize(monthly: pd.DataFrame) -> dict[str, Any]:
    """IC mean, IR, t-stat and hit rate per factor, plus yearly mean IC."""
    stats: dict[str, Any] = {}
    for name, ic in monthly.filter(like="ic_").items():
        ic = ic.dropna()
        sd = ic.std()
        stats[str(name)[3:]] = {
            "mean_ic": ic.mean(),
            "ic_ir_annual": ic.mean() / sd * math.sqrt(12) if sd else float("nan"),
            "t_stat": ic.mean() / sd * math.sqrt(len(ic)) if sd else float("nan"),
            "hit_rate": (ic > 0).mean(),
            "q5_minus_q1_monthly": monthly[f"spread_{str(name)[3:]}"].mean(),
            "by_year": {
                str(y): v
                for y, v in ic.groupby(pd.DatetimeIndex(ic.index).year).mean().items()
            },
        }
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--universe", type=int, default=500)
    parser.add_argument("--model", choices=sorted(MODELS), default="price")
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--output", type=Path, default=Path("data/runs/factor-ic"))
    args = parser.parse_args()

    snapshot = Snapshot.open(args.snapshot)
    model = MODELS[args.model]
    table = None
    if any(f in FUNDAMENTAL_FACTORS for f in model.factors):
        table = FundamentalTable(pit.fundamentals("us", root=args.data_root))
    dates = rebalance_sessions(snapshot.sessions)
    names = [*model.factors, COMPOSITE]
    rows: list[dict[str, Any]] = []
    correlations: list[pd.DataFrame] = []
    for session, following in pairwise(dates):
        if (args.start and session < args.start) or (args.end and following > args.end):
            continue
        xs = cross_section(snapshot, session, following, args.universe, model, table)
        xs = xs[xs["forward"].notna()]
        if len(xs) < 50:
            continue
        ranks = xs.rank(pct=True)
        row: dict[str, Any] = {"session": session, "stocks": len(xs)}
        for name in names:
            row[f"ic_{name}"] = ranks[name].corr(ranks["forward"])
            top = xs.loc[ranks[name] > 0.8, "forward"].mean()
            bottom = xs.loc[ranks[name] <= 0.2, "forward"].mean()
            row[f"spread_{name}"] = top - bottom
        rows.append(row)
        correlations.append(ranks[list(model.factors)].corr())
        print(f"{session} {len(xs)} stocks  composite IC {row['ic_composite']:+.3f}")

    monthly = pd.DataFrame(rows).set_index("session")
    summary = {
        "snapshot_id": snapshot.snapshot_id,
        "model": model.version,
        "components": [c.__dict__ for c in model.components],
        "fundamentals_vintage": table.vintage if table else None,
        "universe": args.universe,
        "months": len(monthly),
        "from": str(monthly.index[0]),
        "to": str(monthly.index[-1]),
        "factors": summarize(monthly),
        "mean_rank_correlation": pd.concat(correlations)
        .groupby(level=0)
        .mean()
        .round(3)
        .to_dict(),
        "note": "exploratory unless preregistered; no costs",
    }
    run_dir = (
        args.output / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{snapshot.snapshot_id[:12]}"
    )
    run_dir.mkdir(parents=True)
    monthly.to_csv(run_dir / "monthly.csv")
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, default=str) + "\n"
    )
    report = pd.DataFrame(summary["factors"]).T.drop(columns="by_year")
    print(report.to_string(float_format=lambda v: f"{v:.3f}"))
    print(pd.DataFrame(summary["mean_rank_correlation"]).to_string())
    print(f"-> {run_dir}")


if __name__ == "__main__":
    main()
