"""Run a US large-cap stock strategy on a published snapshot and summarize it.

    python -m finqc.research.us_equity data/snapshots/us-top1000-<hash>            # multi-factor
    python -m finqc.research.us_equity <snapshot> --strategy momentum               # 12-1 only
    python -m finqc.research.us_equity <snapshot> --weights reversal=0,momentum=2   # reweighted
    python -m finqc.research.us_equity <snapshot> --overlay                         # + us_exposure
    python -m finqc.research.us_equity <snapshot> --model combined                  # + fundamentals
    python -m finqc.research.us_equity <snapshot> --vol-target 0.15 --schedule daily_close
    python -m finqc.research.us_equity <snapshot> --universe-skip 500                # mid caps
    python -m finqc.research.us_equity <snapshot> --model combined_icw   # point-in-time weights
    python -m finqc.research.us_equity <snapshot> --model combined --buffer-exit 75 --min-hold 3
    python -m finqc.research.us_equity <snapshot> --strategy universe --weighting cap  # top 500
    python -m finqc.research.us_equity <snapshot> --strategy universe --universe 1000
    python -m finqc.research.us_equity <snapshot> --model combined --weighting cap --max-weight 0.1
    python -m finqc.research.us_equity <snapshot> --strategy universe --weighting cap \
        --tilt cap_tilt_qp@1 --tilt-k 1.5 --tilt-signals gp,buyback  # D2 tilt
    python -m finqc.research.us_equity <snapshot> --strategy universe --weighting cap \
        --tilt cap_tilt_gpv_sn50@1                                      # D7 in-sector tilt
    python -m finqc.research.us_equity <snapshot> --slippage-bp 20            # double costs

Writes the replayable TradeMaster bundle (`request.json`, `result.json`) and `summary.json`
under `data/runs/us-equity/`. Benchmarks are SPY and `--benchmark` (adjusted closes from the same
cleaned data). A weighted model (`finqc.models.weighting`) also writes `weights.csv` and
`ic_history.csv`; its history comes from `finqc.research.factor_ic.ic_history` on the same
snapshot. `--strategy universe` holds every stock in the universe, weighted equally or, with
`--weighting cap`, by as-of market cap (`cap_weight@1`, optionally at most `--max-weight` each);
`--weighting cap` also weights the multi-factor holdings by market cap. A `buffer@1` construction (`--buffer-exit`, `--min-hold`) also writes
`selections.csv`, what happened to each stock involved at each rebalance. A `cap_tilt_qp@1` tilt
(`--tilt`, universe strategy with `--weighting cap`; `finqc.strategies.tilt`) scores the universe
on the statements known at each rebalance and writes `tilts.csv`, one row per rebalance and stock.
A `cap_tilt_gpv_sn50@1` tilt (`finqc.strategies.sector_tilt`) does the same inside today's sector
labels (`pit.us_sector_labels`) for ranks 51 and below; its `tilts.csv` has its own columns and
`summary.json` checks that frozen weights and sector totals equal the plain cap weights.
`--fundamentals-vintage` pins the statement download used; `--slippage-bp` sets the per-side cost
(default 10 bp). Options left at their defaults add nothing to the recorded params, so earlier
runs keep their configuration hash.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import Any

import duckdb

from finqc.engine import Policy, Snapshot, backtest
from finqc.engine.adapters import Momentum, MonthlySelection, MultiFactor, Universe
from finqc.features import fundamentals as fundamental_data
from finqc.features import market, pit, regime
from finqc.features.tilt_scores import DEFAULT_FINANCIALS_RATIO
from finqc.models import weighting
from finqc.models.combine import MODELS, Composite
from finqc.research import factor_ic
from finqc.strategies import sector_tilt
from finqc.strategies.buffer import ACTIONS, BufferRule, Selection
from finqc.strategies.momentum import MomentumParams
from finqc.strategies.multifactor import MultiFactorParams
from finqc.strategies.overlay import ExposureSchedule, VolTarget
from finqc.strategies.portfolio import (
    CAP_WEIGHT,
    WEIGHTINGS,
    monthly_rebalance_sessions,
)
from finqc.strategies.sector_tilt import SectorTiltParams
from finqc.strategies.tilt import (
    DEFAULT_K,
    FLOOR,
    LOG_COLUMNS,
    TILTS,
    TiltParams,
    parse_signals,
)

STRATEGY_VERSIONS = {
    "momentum": "us_momentum_12_1:v1",
    "multifactor": "us_multifactor:v1",
    "universe": "us_universe:v1",
}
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
DEFAULT_SLIPPAGE_BP = Decimal(10)
VINTAGE_FORMAT = "%Y%m%dT%H%M%SZ"  # Fundamentals download names, e.g. 20261130T144616Z.
DEFAULT_SIGNALS = "gp,buyback"


def cost_policy(slippage_bp: Decimal) -> Policy:
    """`POLICY` with `slippage_bp` per side (whole ppm only); only the slippage changes."""
    ppm = slippage_bp * 100
    if slippage_bp < 0 or ppm != ppm.to_integral_value():
        raise ValueError("slippage must be >= 0 bp in steps of 0.01 bp")
    return replace(POLICY, slippage_ppm=int(ppm))


def cost_params(slippage_bp: Decimal) -> dict[str, Any]:
    """Params entry for a non-default cost (empty at the default 10 bp)."""
    if slippage_bp == DEFAULT_SLIPPAGE_BP:
        return {}
    return {"slippage_bp": f"{slippage_bp.normalize():f}"}


def parse_vintage(text: str) -> datetime:
    """`20261130T144616Z` -> that UTC time (`pit.fundamentals(vintage=...)` cutoff)."""
    return datetime.strptime(text, VINTAGE_FORMAT).replace(tzinfo=UTC)


def tilt_params(
    tilt: TiltParams | None, table: fundamental_data.FundamentalTable | None
) -> dict[str, Any]:
    """Params entries of a tilt run (empty without a tilt)."""
    if tilt is None:
        return {}
    assert table is not None
    params = tilt.describe()
    params["fundamentals_vintage"] = table.vintage
    if table.availability != pit.VENDOR:
        params["fundamentals_availability"] = table.availability
    return params


def sector_tilt_params(
    tilt: SectorTiltParams | None,
    table: fundamental_data.FundamentalTable | None,
    labels: Any,
) -> dict[str, Any]:
    """Params entries of a `cap_tilt_gpv_sn50@1` run (empty without it)."""
    if tilt is None:
        return {}
    assert table is not None and labels is not None
    params = tilt.describe()
    params["fundamentals_vintage"] = table.vintage
    if table.availability != pit.VENDOR:
        params["fundamentals_availability"] = table.availability
    params["sector_labels"] = labels.attrs["labels"]
    params["sector_labels_sha256"] = labels.attrs["sha256"]
    return params


SECTOR_TILT_ROW_COLUMNS = [
    "session",
    "instrument_id",
    "market_cap",
    *sector_tilt.LOG_COLUMNS,
    "cap_weight",
    "weight",
]


def sector_tilt_rows(log: Sequence[tuple[date, Any]]) -> list[dict[str, Any]]:
    """`tilts.csv` rows of a `cap_tilt_gpv_sn50@1` run: one per rebalance and stock."""
    rows: list[dict[str, Any]] = []
    for session, table in log:
        for symbol, row in table.iterrows():
            rows.append({
                "session": session.isoformat(),
                "instrument_id": symbol,
                **{c: row[c] for c in SECTOR_TILT_ROW_COLUMNS[2:]},
            })  # fmt: skip
    return rows


def sector_tilt_path(log: Sequence[tuple[date, Any]]) -> dict[str, Any]:
    """Averages over the rebalances of a `cap_tilt_gpv_sn50@1` run, and the F8 check.

    Active share against the cap weights (both normalized to 1); stocks cut to zero (m = 0) in
    scored groups, their count and cap weight (normalized); the cap weight of stocks with
    m > 3; pinned (whole-share) stock-rebalances; groups that fell back to cap weights; and the
    largest exact deviation, over all rebalances, of a frozen stock's weight and of a group's
    total from the plain cap weights (both must be 0).
    """
    active, zeroed, zeroed_w, high_w = [], [], [], []
    pinned, frozen, sums = 0, Decimal(0), Decimal(0)
    fallback: list[str] = []
    for session, result in log:
        table = result.table
        cap = table["cap_weight"] / table["cap_weight"].sum()
        weight = table["weight"] / table["weight"].sum()
        scored = table["group"].str.startswith(sector_tilt.SCORED)
        cut = scored & (table["m"] == 0)
        active.append(0.5 * float((weight - cap).abs().sum()))
        zeroed.append(float(cut.sum()))
        zeroed_w.append(float(cap[cut].sum()))
        high_w.append(float(cap[scored & (table["m"] > 3)].sum()))
        pinned += int(table["pinned"].sum())
        frozen = max(frozen, result.max_frozen_diff)
        sums = max(sums, result.max_group_sum_diff)
        fallback += [f"{session.isoformat()} {g}" for g in result.fallback_groups]

    def mean(values: list[float]) -> float | None:
        return sum(values) / len(values) if values else None

    return {
        "rebalances": len(log),
        "mean_active_share": mean(active),
        "mean_zeroed_count": mean(zeroed),
        "mean_zeroed_cap_weight": mean(zeroed_w),
        "mean_cap_weight_m_above_3": mean(high_w),
        "pinned_stock_rebalances": pinned,
        "fallback_groups": fallback,
        "f8": {
            "max_abs_frozen_diff": str(frozen),
            "max_abs_sector_sum_diff": str(sums),
            "ok": frozen == 0 and sums == 0,
        },
    }


def tilt_rows(log: Sequence[tuple[date, Any]]) -> list[dict[str, Any]]:
    """`tilts.csv` rows: one per rebalance and stock of the universe."""
    rows: list[dict[str, Any]] = []
    for session, table in log:
        for symbol, row in table.iterrows():
            rows.append({
                "session": session.isoformat(),
                "instrument_id": symbol,
                "market_cap": row["market_cap"],
                **{c: row[c] for c in LOG_COLUMNS},
                "cap_weight": row["cap_weight"],
                "weight": row["weight"],
            })  # fmt: skip
    return rows


TILT_ROW_COLUMNS = [
    "session",
    "instrument_id",
    "market_cap",
    *LOG_COLUMNS,
    "cap_weight",
    "weight",
]


def tilt_path(log: Sequence[tuple[date, Any]]) -> dict[str, Any]:
    """Averages over the rebalances: active share against the cap weights (half the summed
    absolute difference, both normalized to 1), and the cap weight (normalized) of stocks at the
    multiplier floor and of `financial_proxy@1` stocks."""
    active, floor, financial = [], [], []
    for _, table in log:
        cap = table["cap_weight"] / table["cap_weight"].sum()
        weight = table["weight"] / table["weight"].sum()
        active.append(0.5 * float((weight - cap).abs().sum()))
        floor.append(float(cap[table["m"] <= FLOOR].sum()))
        financial.append(float(cap[table["financial"].astype(bool)].sum()))

    def mean(values: list[float]) -> float | None:
        return sum(values) / len(values) if values else None

    return {
        "rebalances": len(log),
        "mean_active_share": mean(active),
        "mean_cap_weight_at_floor": mean(floor),
        "mean_cap_weight_financial_proxy": mean(financial),
    }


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


def benchmark(
    clean: Path, start: date, end: date, symbol: str = "SPY.US"
) -> list[tuple[date, float]]:
    relation = duckdb.sql(f"""
        SELECT session, adj_close FROM read_parquet('{clean / "daily.parquet"}')
        WHERE symbol = '{symbol}' AND session BETWEEN DATE '{start}' AND DATE '{end}'
          AND adj_close IS NOT NULL
        ORDER BY session
    """)
    assert relation is not None
    return relation.fetchall()


def parse_weights(base: Composite, text: str) -> Composite:
    """`base` with weights overridden by `factor=weight,...`; the version records them."""
    if not text:
        return base
    weights = {}
    for item in text.split(","):
        name, _, value = item.partition("=")
        weights[name.strip()] = float(value)
    tag = ",".join(f"{k}={v:g}" for k, v in sorted(weights.items()))
    return base.reweighted(weights, f"{base.version}+{tag}")


def buffer_rule(
    exit_rank: int | None, min_hold: int | None, holdings: int
) -> BufferRule | None:
    """The `buffer@1` rule from `--buffer-exit` and `--min-hold`, or None if neither is given.

    A missing exit rank defaults to `holdings` (no buffer), a missing minimum hold to 0.
    """
    if exit_rank is None and min_hold is None:
        return None
    rule = BufferRule(
        exit_rank=holdings if exit_rank is None else exit_rank,
        min_hold=0 if min_hold is None else min_hold,
    )
    if rule.exit_rank < holdings:
        raise ValueError("--buffer-exit must be at least --holdings")
    return rule


def selection_rows(log: Sequence[tuple[date, Selection]]) -> list[dict[str, Any]]:
    """One row per rebalance and stock involved: session, symbol, rank, age, action.

    `rank` is empty for a stock without a score; `age` is the rebalances held through at the
    decision (0 for a new holding).
    """
    rows: list[dict[str, Any]] = []
    before: dict[str, int] = {}
    for session, sel in log:
        groups = dict(zip(ACTIONS, (sel.kept_rank, sel.kept_locked, sel.entered,
                                    sel.exited_rank, sel.exited_forced), strict=True))  # fmt: skip
        for action, symbols in groups.items():
            for symbol in symbols:
                exited = action.startswith("exited")
                rows.append({
                    "session": session.isoformat(),
                    "symbol": symbol,
                    "rank": sel.ranks.get(symbol, ""),
                    "age": before[symbol] + 1 if exited else sel.ages[symbol],
                    "action": action,
                })  # fmt: skip
        before = sel.ages
    return rows


def construction_path(
    log: Sequence[tuple[date, Selection]], holdings: int
) -> dict[str, Any]:
    """Averages over the rebalances after the first (which only buys), and forced exits."""
    later = [sel for _, sel in log[1:]]
    held = [sel for sel in later if sel.holdings]

    def mean(values: list[float]) -> float | None:
        return sum(values) / len(values) if values else None

    return {
        "rebalances": len(log),
        "mean_entered": mean([len(sel.entered) for sel in later]),
        "mean_holding_rank": mean(
            [
                sum(sel.ranks[s] for s in sel.holdings) / len(sel.holdings)
                for sel in held
            ]
        ),
        "mean_share_ranked_beyond_holdings": mean(
            [
                sum(sel.ranks[s] > holdings for s in sel.holdings) / len(sel.holdings)
                for sel in held
            ]
        ),
        "mean_kept_locked": mean([len(sel.kept_locked) for sel in later]),
        "exited_forced": sum(len(sel.exited_forced) for _, sel in log),
    }


def weighting_params(weighting: str, max_weight: Decimal | None) -> dict[str, Any]:
    """How holdings are weighted, for `summary.json` params.

    Empty for equal weighting, so a default multi-factor run keeps the params (and the
    `finqc.research.overfit.config`) of runs made before cap weighting existed.
    """
    if weighting == "equal":
        return {}
    return {
        "holding_weights": CAP_WEIGHT,
        "max_weight": None if max_weight is None else str(max_weight),
    }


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
    parser.add_argument(
        "--strategy", choices=sorted(STRATEGY_VERSIONS), default="multifactor"
    )
    parser.add_argument(
        "--model",
        choices=sorted({*MODELS, *weighting.WEIGHTED_MODELS}),
        default="price",
    )
    parser.add_argument(
        "--weights",
        default="",
        help="multi-factor weights, e.g. momentum=2,reversal=0 (others keep 1)",
    )
    parser.add_argument("--output", type=Path, default=Path("data/runs/us-equity"))
    parser.add_argument("--clean", type=Path, default=Path("data/market/us/clean"))
    parser.add_argument("--initial-cash", type=int, default=1_000_000)
    parser.add_argument("--universe", type=int, default=MomentumParams.universe_size)
    parser.add_argument("--holdings", type=int, default=MomentumParams.holdings)
    parser.add_argument(
        "--universe-skip",
        type=int,
        default=0,
        help="multi-factor and universe: skip the largest N stocks (500 = ranks 501-1000)",
    )
    parser.add_argument(
        "--weighting",
        choices=WEIGHTINGS,
        default="equal",
        help="universe and multi-factor: weight holdings equally or by market cap",
    )
    parser.add_argument(
        "--max-weight",
        type=Decimal,
        help="with --weighting cap: at most this weight per stock, e.g. 0.10",
    )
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
    parser.add_argument(
        "--vol-target",
        type=float,
        help="scale holdings so their recent volatility runs at this annual level (e.g. 0.15)",
    )
    parser.add_argument(
        "--schedule",
        choices=("week_end", "daily_close"),
        default="week_end",
        help="decision days; stock selection stays on the first week-end of each month",
    )
    parser.add_argument(
        "--benchmark", default="SPY.US", help="second benchmark symbol, e.g. IJH.US"
    )
    parser.add_argument(
        "--buffer-exit",
        type=int,
        help="multi-factor buffer@1: keep holdings ranked within this (>= --holdings)",
    )
    parser.add_argument(
        "--min-hold",
        type=int,
        help="multi-factor buffer@1: keep new holdings for this many rebalances",
    )
    parser.add_argument(
        "--availability",
        choices=pit.AVAILABILITY_RULES,
        default=pit.VENDOR,
        help="statement availability rule: vendor dates or conservative@1 (estimated +120d)",
    )
    parser.add_argument(
        "--tilt",
        choices=(*TILTS, sector_tilt.TILT),
        help="universe strategy with --weighting cap: tilt the cap weights "
        f"(D2 {TILTS[0]}, D7 {sector_tilt.TILT})",
    )
    parser.add_argument(
        "--tilt-k",
        type=float,
        help=f"with --tilt: multiplier slope k >= 0 (default {DEFAULT_K:g}; "
        f"{sector_tilt.DEFAULT_K:g} for {sector_tilt.TILT})",
    )
    parser.add_argument(
        "--tilt-signals",
        help=f"with --tilt: scores averaged into z, gp and/or buyback (default {DEFAULT_SIGNALS})",
    )
    parser.add_argument(
        "--financials-ratio",
        type=float,
        help="with --tilt: financial_proxy@1 assets / revenue ratio "
        f"(default {DEFAULT_FINANCIALS_RATIO:g})",
    )
    parser.add_argument(
        "--fundamentals-vintage",
        help="fundamentals download to use, e.g. 20261130T144616Z (default: the latest)",
    )
    parser.add_argument(
        "--slippage-bp",
        type=Decimal,
        default=DEFAULT_SLIPPAGE_BP,
        help="cost per side in basis points (default 10)",
    )
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    args = parser.parse_args()
    try:
        policy = cost_policy(args.slippage_bp)
    except ValueError as error:
        parser.error(f"--slippage-bp: {error}")
    tilt_options = (args.tilt_k, args.tilt_signals, args.financials_ratio)
    tilt: TiltParams | None = None
    in_sector: SectorTiltParams | None = None
    if args.tilt is None and any(v is not None for v in tilt_options):
        parser.error("--tilt-k, --tilt-signals and --financials-ratio need --tilt")
    if args.tilt == sector_tilt.TILT:
        if (
            args.strategy != "universe"
            or args.weighting != "cap"
            or args.max_weight is not None
        ):
            parser.error(
                "--tilt needs --strategy universe --weighting cap and no --max-weight"
            )
        if args.tilt_signals is not None or args.financials_ratio is not None:
            parser.error(
                f"{sector_tilt.TILT} takes neither --tilt-signals nor --financials-ratio"
            )
        try:
            in_sector = SectorTiltParams(
                k=sector_tilt.DEFAULT_K if args.tilt_k is None else args.tilt_k
            )
        except ValueError as error:
            parser.error(f"--tilt: {error}")
    elif args.tilt is not None:
        if (
            args.strategy != "universe"
            or args.weighting != "cap"
            or args.max_weight is not None
        ):
            parser.error(
                "--tilt needs --strategy universe --weighting cap and no --max-weight"
            )
        try:
            tilt = TiltParams(
                k=DEFAULT_K if args.tilt_k is None else args.tilt_k,
                signals=parse_signals(args.tilt_signals or DEFAULT_SIGNALS),
                financials_ratio=DEFAULT_FINANCIALS_RATIO
                if args.financials_ratio is None
                else args.financials_ratio,
            )
        except ValueError as error:
            parser.error(f"--tilt: {error}")
    vintage = None
    if args.fundamentals_vintage is not None:
        try:
            vintage = parse_vintage(args.fundamentals_vintage)
        except ValueError:
            parser.error("--fundamentals-vintage must look like 20261130T144616Z")

    def load_fundamentals() -> fundamental_data.FundamentalTable:
        table = fundamental_data.FundamentalTable(
            pit.fundamentals(
                "us",
                root=args.data_root,
                availability=args.availability,
                vintage=vintage,
            )
        )
        if (
            vintage is not None
            and table.vintage != f"{args.fundamentals_vintage}.parquet"
        ):
            parser.error(
                f"--fundamentals-vintage {args.fundamentals_vintage}: found {table.vintage}"
            )
        return table

    try:
        construction = buffer_rule(args.buffer_exit, args.min_hold, args.holdings)
    except ValueError as error:
        parser.error(str(error))
    if construction is not None and args.strategy != "multifactor":
        parser.error(
            "--buffer-exit and --min-hold apply to the multi-factor strategy only"
        )
    if args.weighting != "equal" and args.strategy == "momentum":
        parser.error("--weighting applies to the universe and multi-factor strategies")
    if args.max_weight is not None and (
        args.weighting != "cap" or not 0 < args.max_weight <= 1
    ):
        parser.error("--max-weight needs --weighting cap and must be in (0, 1]")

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
    rebalance_on = frozenset(
        monthly_rebalance_sessions(snapshot.sessions, snapshot.next_session)
    )
    vol_target = None if args.vol_target is None else VolTarget(target=args.vol_target)
    risk = {
        "vol_target": vol_target.__dict__ if vol_target else None,
        "schedule": args.schedule,
    }
    strategy: MonthlySelection
    params: dict[str, Any]
    if args.strategy == "momentum" and args.universe_skip:
        parser.error("--universe-skip applies to the multi-factor strategy only")
    spec = weighting.WEIGHTED_MODELS.get(args.model)
    if args.strategy == "universe" and (args.weights or args.model != "price"):
        parser.error("the universe strategy takes neither --model nor --weights")
    if spec and (args.weights or args.universe_skip or args.strategy != "multifactor"):
        parser.error(
            "a weighted model takes neither --weights nor --universe-skip, "
            "and needs the multi-factor strategy"
        )
    models = None
    table: fundamental_data.FundamentalTable | None = None
    if args.strategy == "momentum":
        momentum = MomentumParams(universe_size=args.universe, holdings=args.holdings)
        strategy = Momentum(
            momentum,
            exposure=schedule,
            vol_target=vol_target,
            rebalance_on=rebalance_on,
        )
        params = {k: str(v) for k, v in momentum.__dict__.items()}
    elif args.strategy == "universe":
        tilted = tilt is not None or in_sector is not None
        table = load_fundamentals() if tilted else None
        labels = pit.us_sector_labels(root=args.data_root) if in_sector else None
        universe = Universe(
            universe_size=args.universe,
            universe_skip=args.universe_skip,
            weighting=args.weighting,
            max_weight=args.max_weight,
            exposure=schedule,
            vol_target=vol_target,
            rebalance_on=rebalance_on,
            tilt=tilt,
            fundamentals=table,
            sector_tilt=in_sector,
            sectors=None
            if labels is None
            else {str(k): v for k, v in labels["sector"].items()},
        )
        strategy = universe
        params = {
            "universe_size": str(universe.universe_size),
            "universe_skip": str(universe.universe_skip),
            "invested": str(universe.invested),
            "holding_weights": "equal",
            "max_weight": None,
            **weighting_params(args.weighting, args.max_weight),
            **tilt_params(tilt, table),
            **sector_tilt_params(in_sector, table, labels),
        }
    else:
        model = spec.base if spec else parse_weights(MODELS[args.model], args.weights)
        multifactor = MultiFactorParams(
            universe_size=args.universe,
            holdings=args.holdings,
            universe_skip=args.universe_skip,
            model=model,
        )
        table = None
        if multifactor.fundamental_factors:
            table = load_fundamentals()
        if spec:
            # The same snapshot object as the backtest, so no row is realized after its end.
            history = factor_ic.ic_history(snapshot, spec.base, args.universe, table)
            models = weighting.schedule(spec, history, sorted(rebalance_on))
        strategy = MultiFactor(
            multifactor,
            exposure=schedule,
            fundamentals=table,
            vol_target=vol_target,
            rebalance_on=rebalance_on,
            models=models,
            construction=construction,
            weighting=args.weighting,
            max_weight=args.max_weight,
        )
        params = {k: str(v) for k, v in multifactor.__dict__.items() if k != "model"}
        params["model"] = spec.version if spec else multifactor.model.version
        params["components"] = [c.__dict__ for c in multifactor.model.components]
        params["min_coverage"] = multifactor.model.min_coverage
        params["fundamentals_vintage"] = table.vintage if table else None
        if table is not None and table.availability != pit.VENDOR:
            params["fundamentals_availability"] = table.availability
        if spec:
            params["weighting"] = spec.describe()
        if construction is not None:
            params["construction"] = dict(construction.__dict__)
        params.update(weighting_params(args.weighting, args.max_weight))
    if args.fundamentals_vintage is not None and table is None:
        parser.error("--fundamentals-vintage needs a run that reads fundamentals")
    params.update(cost_params(args.slippage_bp))
    started = datetime.now(UTC)
    result = backtest(
        snapshot,
        strategy,
        schedule=args.schedule,
        initial_cash=args.initial_cash,
        policy=policy,
        detail=True,
    )
    elapsed = (datetime.now(UTC) - started).total_seconds()
    # The config hash keeps runs started in the same second apart.
    config = hashlib.sha256(
        json.dumps([params, overlay, risk], sort_keys=True, default=str).encode()
    ).hexdigest()[:6]
    run_dir = args.output / (
        f"{started:%Y%m%dT%H%M%SZ}-{args.strategy}-{config}-{snapshot.snapshot_id[:12]}"
    )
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
    other = benchmark(args.clean, window[0][0], window[-1][0], args.benchmark)

    traded = sum(
        Decimal(f["quantity"]) * Decimal(f["price"]) / 100_000_000 for f in result.fills
    )
    avg_equity = sum(v for _, v in window) / len(window)
    years = (window[-1][0] - window[0][0]).days / 365.25
    summary: dict[str, Any] = {
        "strategy_version": STRATEGY_VERSIONS[args.strategy],
        "params": params,
        "overlay": overlay,
        "risk": risk,
        "policy": {k: str(v) for k, v in policy.__dict__.items()},
        "snapshot_id": snapshot.snapshot_id,
        "trademaster_commit": git_commit(Path("TradeMaster")),
        "finqc_commit": git_commit(Path(".")),
        "engine": result.summary,
        "measured_from": window[0][0].isoformat(),
        "measured_to": window[-1][0].isoformat(),
        "strategy": performance([d for d, _ in window], [v for _, v in window]),
        "spy": performance([d for d, _ in spy], [v for _, v in spy]),
        "benchmark": {
            "symbol": args.benchmark,
            **performance([d for d, _ in other], [v for _, v in other]),
        },
        "annual_turnover": float(traded) / 2 / avg_equity / years,
        "elapsed_seconds": elapsed,
    }
    if spec and models:
        summary["weighting_path"] = weighting.weighting_path(spec, models.results)
        weighting.weights_frame(spec, models.results).to_csv(run_dir / "weights.csv")
        history.frame().to_csv(run_dir / "ic_history.csv")
    if tilt is not None:
        assert isinstance(strategy, Universe)
        summary["tilt_path"] = tilt_path(strategy.tilt_log)
        with (run_dir / "tilts.csv").open("w", newline="") as file:
            writer = csv.DictWriter(file, TILT_ROW_COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(tilt_rows(strategy.tilt_log))
    if in_sector is not None:
        assert isinstance(strategy, Universe)
        summary["tilt_path"] = sector_tilt_path(strategy.sector_tilt_log)
        with (run_dir / "tilts.csv").open("w", newline="") as file:
            writer = csv.DictWriter(file, SECTOR_TILT_ROW_COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(sector_tilt_rows(strategy.tilt_log))
    if construction is not None:
        assert isinstance(strategy, MultiFactor)
        log = strategy.selection_log
        summary["construction_path"] = construction_path(log, args.holdings)
        with (run_dir / "selections.csv").open("w", newline="") as file:
            writer = csv.DictWriter(
                file,
                ["session", "symbol", "rank", "age", "action"],
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(selection_rows(log))
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, default=str) + "\n"
    )
    print(json.dumps({k: summary[k] for k in ("measured_from", "measured_to", "strategy", "spy",
                                               "annual_turnover")}, indent=2))  # fmt: skip
    print(f"engine status: {result.summary['status']}, fills: {len(result.fills)}, "
          f"{elapsed:.0f}s -> {run_dir}")  # fmt: skip


if __name__ == "__main__":
    main()
