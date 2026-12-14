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

Writes `summary.json` and `monthly.csv` under `data/runs/factor-ic/`. `monthly.csv` also counts,
per factor, the stocks that have it and a forward return (`n_<factor>`), and gives the session
that ends each row's forward returns (`realized`).

A weighted model (`finqc.models.weighting.WEIGHTED_MODELS`, e.g. `--model combined_icw`) scores
each month with the weights the backtest would use at that rebalance, from the history of its
base model's factor ICs (`ic_history`) built from the snapshot's first rebalance regardless of
`--start`. Its run adds `weights.csv`, `ic_history.csv`, the stocks with a composite score
(`scored_composite`) and the weighting path in `summary.json`.
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, date, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from finqc.engine import Snapshot
from finqc.engine.adapters import MARKET_CAP, fundamental_values
from finqc.features import pit, stock
from finqc.features.fundamentals import FACTORS as FUNDAMENTAL_FACTORS
from finqc.features.fundamentals import FundamentalTable
from finqc.models.combine import MODELS, Composite, rank_scores
from finqc.models.weighting import (
    WEIGHTED_MODELS,
    ICHistory,
    WeightingSpec,
    WeightResult,
    weighting_path,
    weights_at,
    weights_frame,
)
from finqc.strategies.multifactor import factor_values
from finqc.strategies.portfolio import monthly_rebalance_sessions, select_universe

COMPOSITE = "composite"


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
    # Closes per stock as `MultiFactorParams.window` decides them (253, or 5041 if seasonal).
    limit = stock.window_for(model.factors)
    closes = {s: day.closes(s, adjusted=True, limit=limit) for s in universe}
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


def monthly_sections(
    snapshot: Snapshot,
    model: Composite,
    universe_size: int,
    table: FundamentalTable | None = None,
    start: date | None = None,
    end: date | None = None,
    min_stocks: int = 50,
) -> Iterator[tuple[date, date, pd.DataFrame]]:
    """(rebalance, next rebalance, `cross_section`) for every month with `min_stocks` forward
    returns, formed on or after `start` and realized (next rebalance) on or before `end`."""
    dates = monthly_rebalance_sessions(snapshot.sessions, snapshot.next_session)
    for session, following in pairwise(dates):
        if (start and session < start) or (end and following > end):
            continue
        xs = cross_section(snapshot, session, following, universe_size, model, table)
        if xs["forward"].notna().sum() < min_stocks:
            continue
        yield session, following, xs


def month_row(
    xs: pd.DataFrame, factors: Sequence[str]
) -> tuple[dict[str, Any], pd.DataFrame]:
    """One month's IC and Q5-Q1 spread per factor and the composite, the stocks with each
    factor, and the factors' rank correlation, over the stocks with a forward return."""
    xs = xs[xs["forward"].notna()]
    ranks = xs.rank(pct=True)
    row: dict[str, Any] = {"stocks": len(xs)}
    for name in [*factors, COMPOSITE]:
        row[f"ic_{name}"] = ranks[name].corr(ranks["forward"])
        top = xs.loc[ranks[name] > 0.8, "forward"].mean()
        bottom = xs.loc[ranks[name] <= 0.2, "forward"].mean()
        row[f"spread_{name}"] = top - bottom
    for name in factors:  # Stocks with the factor and a forward return.
        row[f"n_{name}"] = int(xs[name].notna().sum())
    return row, ranks[list(factors)].corr()


def history_from(
    sections: Iterable[tuple[date, date, pd.DataFrame]], factors: Sequence[str]
) -> ICHistory:
    """The monthly factor ICs and rank correlations of `sections` (from `monthly_sections`)."""
    sessions, realized, ics, correlations = [], [], [], []
    for session, following, xs in sections:
        row, corr = month_row(xs, factors)
        sessions.append(session)
        realized.append(following)
        ics.append([row[f"ic_{f}"] for f in factors])
        correlations.append(corr.loc[list(factors), list(factors)].to_numpy())
    k = len(factors)
    return ICHistory(
        sessions,
        realized,
        np.array(ics, dtype=float).reshape(len(sessions), k),
        np.array(correlations, dtype=float).reshape(len(sessions), k, k),
        factors,
    )


def ic_history(
    snapshot: Snapshot,
    model: Composite,
    universe_size: int,
    table: FundamentalTable | None = None,
    end: date | None = None,
    min_stocks: int = 50,
) -> ICHistory:
    """Every month's IC and rank correlation of `model`'s factors on `snapshot`, from its first
    rebalance; rows realized after `end` are left out. Row k is formed at rebalance d_k and
    realized at d_{k+1} (`finqc.models.weighting.ICHistory`)."""
    sections = monthly_sections(
        snapshot, model, universe_size, table, end=end, min_stocks=min_stocks
    )
    return history_from(sections, model.factors)


def raw_values(xs: pd.DataFrame, model: Composite) -> pd.DataFrame:
    """Undo the direction adjustment of `cross_section` (exact: the directions are +-1)."""
    return pd.DataFrame(
        {c.factor: c.direction * xs[c.factor] for c in model.components if c.weight > 0}
    )


def weighted_months(
    snapshot: Snapshot,
    spec: WeightingSpec,
    universe_size: int,
    table: FundamentalTable | None = None,
    start: date | None = None,
    end: date | None = None,
    min_stocks: int = 50,
) -> tuple[list[dict[str, Any]], list[pd.DataFrame], ICHistory, list[WeightResult]]:
    """Monthly rows, correlations, the IC history and the weights of a weighted model.

    One pass over the snapshot: the history is built from its first rebalance whatever
    `start` is; each reported month's composite is scored with the weights the backtest uses
    at that rebalance (`weights_at` on the same history).
    """
    sections = list(
        monthly_sections(
            snapshot, spec.base, universe_size, table, end=end, min_stocks=min_stocks
        )
    )
    history = history_from(sections, spec.factors)
    rows: list[dict[str, Any]] = []
    correlations: list[pd.DataFrame] = []
    results: list[WeightResult] = []
    for session, following, xs in sections:
        if start and session < start:
            continue
        result = weights_at(spec, history, session)
        xs = xs.copy()
        xs[COMPOSITE] = rank_scores(raw_values(xs, spec.base), result.model)
        row, corr = month_row(xs, spec.factors)
        scored = xs.loc[xs["forward"].notna(), COMPOSITE].notna().sum()
        rows.append(
            {
                "session": session,
                **row,
                "realized": following,
                "scored_composite": int(scored),
            }
        )
        correlations.append(corr)
        results.append(result)
        print(
            f"{session} {row['stocks']} stocks  composite IC {row['ic_composite']:+.3f}"
        )
    return rows, correlations, history, results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--universe", type=int, default=500)
    parser.add_argument(
        "--model", choices=sorted({*MODELS, *WEIGHTED_MODELS}), default="price"
    )
    parser.add_argument(
        "--availability", choices=pit.AVAILABILITY_RULES, default=pit.VENDOR
    )
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--output", type=Path, default=Path("data/runs/factor-ic"))
    args = parser.parse_args()

    snapshot = Snapshot.open(args.snapshot)
    spec = WEIGHTED_MODELS.get(args.model)
    model = spec.base if spec else MODELS[args.model]
    table = None
    if any(f in FUNDAMENTAL_FACTORS for f in model.factors):
        table = FundamentalTable(
            pit.fundamentals("us", root=args.data_root, availability=args.availability)
        )
    rows: list[dict[str, Any]] = []
    correlations: list[pd.DataFrame] = []
    if spec is None:
        for session, following, xs in monthly_sections(
            snapshot, model, args.universe, table, args.start, args.end
        ):
            row, corr = month_row(xs, model.factors)
            rows.append({"session": session, **row, "realized": following})
            correlations.append(corr)
            print(
                f"{session} {row['stocks']} stocks  composite IC {row['ic_composite']:+.3f}"
            )
    else:
        rows, correlations, history, results = weighted_months(
            snapshot, spec, args.universe, table, args.start, args.end
        )

    monthly = pd.DataFrame(rows).set_index("session")
    summary = {
        "snapshot_id": snapshot.snapshot_id,
        "model": spec.version if spec else model.version,
        "components": [c.__dict__ for c in model.components],
        "fundamentals_vintage": table.vintage if table else None,
        "fundamentals_availability": table.availability if table else None,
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
    if spec:
        summary["weighting"] = spec.describe()
        summary["weighting_path"] = weighting_path(spec, results)
    run_dir = (
        args.output / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{snapshot.snapshot_id[:12]}"
    )
    run_dir.mkdir(parents=True)
    monthly.to_csv(run_dir / "monthly.csv")
    if spec:
        weights_frame(spec, results).to_csv(run_dir / "weights.csv")
        history.frame().to_csv(run_dir / "ic_history.csv")
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, default=str) + "\n"
    )
    report = pd.DataFrame(summary["factors"]).T.drop(columns="by_year")
    print(report.to_string(float_format=lambda v: f"{v:.3f}"))
    print(pd.DataFrame(summary["mean_rank_correlation"]).to_string())
    print(f"-> {run_dir}")


if __name__ == "__main__":
    main()
