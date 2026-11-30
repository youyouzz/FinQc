"""Run the US large-cap 12-1 momentum strategy on a published snapshot and summarize it.

    python -m finqc.research.us_momentum data/snapshots/us-top1000-<hash>

Writes the replayable TradeMaster bundle (`request.json`, `result.json`) and `summary.json`
under `data/runs/us-momentum/`. The benchmark is SPY's adjusted close from the same cleaned data.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import Any

import duckdb

from finqc.engine import Policy, Snapshot, backtest
from finqc.engine.adapters import Momentum
from finqc.features import market, regime
from finqc.strategies.momentum import MomentumParams
from finqc.strategies.overlay import ExposureSchedule

STRATEGY_VERSION = "us_momentum_12_1:v1"
TRADING_DAYS = 252

# Costs are an assumption, not a broker schedule: prices are adjusted, so per-share fees
# cannot be modeled and all costs go into slippage.
POLICY = Policy(
    commission_ppm=0,
    minimum_commission=0,
    sell_stamp_duty_ppm=0,
    sse_transfer_fee_ppm=0,
    slippage_ppm=1_000,  # 10 bp per side.
    buy_cap_ppm=50_000,  # Buys may fill up to 5% above the prior close.
    max_attempts=5,
    enforce_price_limits=False,
)


def performance(sessions: Sequence[date], values: Sequence[float]) -> dict[str, float]:
    """Annualized return and volatility, Sharpe (zero risk-free rate) and max drawdown."""
    returns = [b / a - 1 for a, b in pairwise(values)]
    years = (sessions[-1] - sessions[0]).days / 365.25
    mean = sum(returns) / len(returns)
    vol = math.sqrt(sum((r - mean) ** 2 for r in returns) / (len(returns) - 1))
    peak, drawdown = values[0], 0.0
    for value in values:
        peak = max(peak, value)
        drawdown = min(drawdown, value / peak - 1)
    return {
        "total_return": values[-1] / values[0] - 1,
        "cagr": (values[-1] / values[0]) ** (1 / years) - 1,
        "volatility": vol * math.sqrt(TRADING_DAYS),
        "sharpe": mean / vol * math.sqrt(TRADING_DAYS) if vol else float("nan"),
        "max_drawdown": drawdown,
    }


def benchmark(clean: Path, start: date, end: date) -> list[tuple[date, float]]:
    relation = duckdb.sql(f"""
        SELECT session, adj_close FROM read_parquet('{clean / "daily.parquet"}')
        WHERE symbol = 'SPY.US' AND session BETWEEN DATE '{start}' AND DATE '{end}'
          AND adj_close IS NOT NULL
        ORDER BY session
    """)
    assert relation is not None
    return relation.fetchall()


def git_commit(path: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--output", type=Path, default=Path("data/runs/us-momentum"))
    parser.add_argument("--clean", type=Path, default=Path("data/market/us/clean"))
    parser.add_argument("--initial-cash", type=int, default=1_000_000)
    parser.add_argument("--universe", type=int, default=MomentumParams.universe_size)
    parser.add_argument("--holdings", type=int, default=MomentumParams.holdings)
    parser.add_argument(
        "--overlay",
        action="store_true",
        help="scale holdings by the us_exposure market factor",
    )
    parser.add_argument(
        "--risk-off",
        type=float,
        default=regime.DEFAULT_EXPOSURE.risk_off,
        help="exposure while a risk-off alert is active (with --overlay)",
    )
    parser.add_argument(
        "--no-opportunity-override",
        action="store_true",
        help="stay at the risk-off exposure through deep drawdowns and VIX panics",
    )
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    args = parser.parse_args()

    params = MomentumParams(universe_size=args.universe, holdings=args.holdings)
    overlay: dict[str, Any] | None = None
    schedule = None
    if args.overlay:
        exposure_params = regime.ExposureParams(
            risk_off=args.risk_off,
            opportunity_overrides=not args.no_opportunity_override,
        )
        exposure = market.us_exposure(root=args.data_root, params=exposure_params)
        schedule = ExposureSchedule(
            {d.date(): float(v) for d, v in zip(exposure.index, exposure, strict=True)}
        )
        overlay = {
            "factor": exposure_params.version,
            "thresholds": regime.DEFAULT_THRESHOLDS.version,
            "params": {k: str(v) for k, v in exposure_params.__dict__.items()},
            "invested_share": float(exposure.mean()),
        }
    snapshot = Snapshot.open(args.snapshot)
    started = datetime.now(UTC)
    result = backtest(
        snapshot,
        Momentum(params, exposure=schedule),
        schedule="week_end",
        initial_cash=args.initial_cash,
        policy=POLICY,
        detail=True,
    )
    elapsed = (datetime.now(UTC) - started).total_seconds()
    run_dir = args.output / f"{started:%Y%m%dT%H%M%SZ}-{snapshot.snapshot_id[:12]}"
    result.save(run_dir)

    equity = [
        (date.fromisoformat(str(r["session"])), float(r["equity"]))
        for r in result.equity
    ]
    first_fill = min(date.fromisoformat(str(f["session"])) for f in result.fills)
    # Measure from the close before the first fill, when the account was still all cash.
    invested = [row for row in equity if row[0] >= first_fill]
    start_index = max(0, equity.index(invested[0]) - 1)
    window = equity[start_index:]
    spy = benchmark(args.clean, window[0][0], window[-1][0])

    traded = sum(
        Decimal(f["quantity"]) * Decimal(f["price"]) / 100_000_000 for f in result.fills
    )
    avg_equity = sum(v for _, v in window) / len(window)
    years = (window[-1][0] - window[0][0]).days / 365.25
    summary: dict[str, Any] = {
        "strategy_version": STRATEGY_VERSION,
        "params": {k: str(v) for k, v in params.__dict__.items()},
        "overlay": overlay,
        "policy": {k: str(v) for k, v in POLICY.__dict__.items()},
        "snapshot_id": snapshot.snapshot_id,
        "trademaster_commit": git_commit(Path("TradeMaster")),
        "finqc_commit": git_commit(Path(".")),
        "engine": result.summary,
        "measured_from": window[0][0].isoformat(),
        "measured_to": window[-1][0].isoformat(),
        "strategy": performance([d for d, _ in window], [v for _, v in window]),
        "spy": performance([d for d, _ in spy], [v for _, v in spy]),
        "annual_turnover": float(traded) / 2 / avg_equity / years,
        "elapsed_seconds": elapsed,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, default=str) + "\n"
    )
    print(json.dumps({k: summary[k] for k in ("measured_from", "measured_to", "strategy", "spy",
                                               "annual_turnover")}, indent=2))  # fmt: skip
    print(f"engine status: {result.summary['status']}, fills: {len(result.fills)}, "
          f"{elapsed:.0f}s -> {run_dir}")  # fmt: skip


if __name__ == "__main__":
    main()
