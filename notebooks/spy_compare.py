"""Compare backtests with SPY and RSP buy-and-hold: lump sum and monthly DCA (fundamental loop).

Shared by every direction of `docs/fundamental-loop/README.md` (基准, 候选门槛). For each run
(daily equity from `result.json`) and for the benchmarks SPY.US and RSP.US (adjusted closes from
`<clean>/daily.parquet`, read only up to `--end`), on the sessions all of them share inside
`--start`..`--end`, every curve normalized to 1 at the first common session:

Lump sum
  CAGR, annualized volatility, Sharpe (zero risk-free rate, daily mean / sd * sqrt(252), as in
  `finqc.research.us_equity.performance`), max drawdown, calendar-year returns (a year cut by the
  window is marked `*`), CAGR per `--segment`; and versus SPY:
  gate 1  CAGR difference > 0 and the lower end of its 90% block bootstrap interval > -1 pp
          (`finqc.research.stats.cagr_difference_interval`, paired, Politis-White block length);
  gate 2  CAGR difference per segment >= -1 pp, and > 0 after dropping the calendar year that
          contributes most to the excess (largest sum of log1p(run) - log1p(SPY) over its days;
          that year's days are dropped from both series);
  gate 3  max drawdown no worse than SPY's + 5 pp.
  Gates 4-6 (DSR/PBO, filing-date and cost robustness) come from other tools.

Monthly DCA
  $1,000 invested at the close of the first common session of each calendar month in the window
  (the window's first session counts for its month), units = 1000 / that day's normalized
  equity. Reports final value, total invested, XIRR (actual/365 on the dated cash flows, final
  value as the last inflow, solved by bisection) and the max drawdown of the account value
  (contributions offset falls, so it is milder than the lump-sum drawdown).

CAGR everywhere here is per trading day: prod(1 + r) ** (252 / n) - 1 over the n daily returns
(stats.cagr); it differs from us_equity's calendar-day CAGR by a few bp, but it is what the
interval, the segments and the dropped-year number use, so all differences add up.

Segments are given as dates; a segment holds the daily returns dated inside it (2016-01-01:
2019-12-31 runs from the 2015-12-31 close to the 2019-12-31 close).

Window guard (refuses with exit code 2):
- `--end` after 2022-12-30 (the loop never sees US returns after 2022);
- `--end` after the last session of any run's snapshot (found from the run's `request.json`
  `snapshot_path`, checked against its `snapshot_id`; last session = the manifest's last
  `close_times` key, or `source_evidence.end` if earlier), or of any `--snapshot` given; with no
  runs, at least one `--snapshot` is required;
- `--start` before a run's `measured_from` (the close before its first fill), or unknown;
- a segment outside `--start`..`--end`.
Run equity is cut to the window as soon as it is read (`overfit.window_equity`); benchmarks are
filtered to the window inside the parquet read.

Usage (repository root):
  .venv/bin/python notebooks/spy_compare.py <run_dir> [<run_dir> ...] --start 2011-01-07 \\
      --end 2019-12-31 [--segment 2011-01-07:2015-12-31 --segment 2016-01-01:2019-12-31] \\
      [--label NAME ...] [--snapshot DIR] [--clean data/market/us/clean] \\
      [--output data/runs/fundamental-loop/spy-compare]
Prints markdown tables; writes `<output>/<UTC timestamp>/summary.json`.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from finqc.research.compare import measured_from
from finqc.research.overfit import window_equity
from finqc.research.stats import cagr, cagr_difference_interval

TRADING_DAYS = 252
HARD_END = pd.Timestamp("2022-12-30")  # Loop rule: no US returns after 2022, ever.
BENCHMARKS = ("SPY.US", "RSP.US")
REFERENCE = "SPY.US"
GATE1_LOWER = -0.01
GATE2_SEGMENT = -0.01
GATE3_EXTRA_DRAWDOWN = 0.05
DCA_AMOUNT = 1000.0


class GuardError(Exception):
    """The requested window is not allowed for these runs or snapshots."""


# --- window guard ------------------------------------------------------------------------------


def snapshot_last_session(snapshot: Path) -> pd.Timestamp:
    """Last session of a snapshot directory: its last `close_times` key, or the cut-off `end`."""
    manifest = json.loads((snapshot / "manifest.json").read_text())
    last = pd.Timestamp(max(manifest["close_times"]))
    end = (manifest.get("source_evidence") or {}).get("end")
    return min(last, pd.Timestamp(end)) if end else last


def run_snapshot(run: Path) -> Path:
    """The snapshot directory a run used, from `request.json` (`snapshot_path` is relative to
    the run directory), checked against the recorded snapshot id."""
    request_path = run / "request.json"
    if not request_path.exists():
        raise GuardError(f"{run}: no request.json, cannot find its snapshot")
    request = json.loads(request_path.read_text())
    path = request.get("snapshot_path")
    if not path:
        raise GuardError(f"{run}: request.json has no snapshot_path")
    snapshot = (run / path).resolve().parent
    manifest_path = snapshot / "manifest.json"
    if not manifest_path.exists():
        raise GuardError(f"{run}: snapshot manifest {manifest_path} not found")
    recorded = request.get("snapshot_id")
    if recorded:
        found = json.loads(manifest_path.read_text()).get("snapshot_id")
        if found != recorded:
            raise GuardError(
                f"{run}: request snapshot_id {recorded} != manifest snapshot_id {found}"
            )
    return snapshot


def check_window(
    runs: list[Path],
    snapshots: list[Path],
    start: pd.Timestamp,
    end: pd.Timestamp,
    segments: list[tuple[pd.Timestamp, pd.Timestamp]],
) -> dict[str, Any]:
    """Raise `GuardError` unless the window is allowed; return what was checked."""
    if end > HARD_END:
        raise GuardError(
            f"--end {end.date()} is after {HARD_END.date()}: never allowed"
        )
    if start >= end:
        raise GuardError("--start must be before --end")
    for lo, hi in segments:
        if lo > hi or lo < start or hi > end:
            raise GuardError(
                f"segment {lo.date()}:{hi.date()} is not inside {start.date()}:{end.date()}"
            )
    if not runs and not snapshots:
        raise GuardError("with no runs, pass --snapshot to bound the window")
    checked: dict[str, Any] = {"hard_end": str(HARD_END.date()), "snapshots": {}}
    used = [(str(run), run_snapshot(run)) for run in runs]
    used += [(str(s), s) for s in snapshots]
    for owner, snapshot in used:
        if not (snapshot / "manifest.json").exists():
            raise GuardError(f"{snapshot}: no manifest.json")
        last = snapshot_last_session(snapshot)
        checked["snapshots"][owner] = {
            "snapshot": str(snapshot),
            "last_session": str(last.date()),
        }
        if end > last:
            raise GuardError(
                f"--end {end.date()} is after {snapshot.name}'s last session {last.date()}"
            )
    checked["measured_from"] = {}
    for run in runs:
        first = measured_from(run)
        if first is None:
            raise GuardError(f"{run}: no measured_from in summary.json")
        checked["measured_from"][str(run)] = str(first.date())
        if start < first:
            raise GuardError(
                f"--start {start.date()} is before {run.name}'s first trade ({first.date()})"
            )
    return checked


# --- data --------------------------------------------------------------------------------------


def benchmark_closes(
    clean: Path, symbols: tuple[str, ...], start: pd.Timestamp, end: pd.Timestamp
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Adjusted closes (sessions x symbols) in `start`..`end`, filtered inside the read, and the
    number of imprecise rows per symbol (kept, but reported)."""
    table = pq.read_table(
        clean / "daily.parquet",
        columns=["symbol", "session", "adj_close", "price_imprecise", "adj_imprecise"],
        filters=[
            ("symbol", "in", list(symbols)),
            ("session", ">=", start.date()),
            ("session", "<=", end.date()),
        ],
    )
    rows = table.to_pandas()
    rows["session"] = pd.to_datetime(rows["session"])
    if len(rows) and rows["session"].max() > end:
        raise GuardError("benchmark read returned sessions after --end")
    rows = rows[rows["adj_close"].notna()]
    imprecise = (
        (rows["price_imprecise"] | rows["adj_imprecise"])
        .groupby(rows["symbol"])
        .sum()
        .astype(int)
        .to_dict()
    )
    closes = rows.pivot(index="session", columns="symbol", values="adj_close")
    missing = [s for s in symbols if s not in closes]
    if missing:
        raise SystemExit(f"no adjusted closes for {missing} in the window")
    return closes[list(symbols)].sort_index(), imprecise


# --- metrics -----------------------------------------------------------------------------------


def max_drawdown(values: pd.Series) -> float:
    return float((values / values.cummax() - 1).min())


def calendar_years(curve: pd.Series) -> dict[str, float]:
    """Return per calendar year, from the previous year's last close.

    The first year starts from the window's first close, so it is always cut and labelled
    `<year>*` (and left out if that close is its only session, i.e. the window starts at a year
    end); the last year is labelled `*` if the window ends before December 29.
    """
    out: dict[str, float] = {}
    base = float(curve.iloc[0])
    first, last = curve.index[0], curve.index[-1]
    for year, part in curve.groupby(pd.DatetimeIndex(curve.index).year):
        if year == first.year and len(part) == 1:
            continue
        partial = year == first.year or (
            year == last.year and (last.month, last.day) < (12, 29)
        )
        out[f"{year}{'*' if partial else ''}"] = float(part.iloc[-1]) / base - 1
        base = float(part.iloc[-1])
    return out


def segment_cagr(returns: pd.Series, lo: pd.Timestamp, hi: pd.Timestamp) -> float:
    """CAGR of the daily returns dated inside `lo`..`hi`; NaN if there are none."""
    part = returns.loc[lo:hi].to_numpy()
    return cagr(part, TRADING_DAYS) if len(part) else float("nan")


def lump_sum(
    curve: pd.Series, segments: list[tuple[pd.Timestamp, pd.Timestamp]]
) -> dict[str, Any]:
    returns = curve.pct_change().dropna()
    sd = float(returns.std(ddof=1))
    return {
        "cagr": cagr(returns.to_numpy(), TRADING_DAYS),
        "volatility": sd * math.sqrt(TRADING_DAYS),
        "sharpe": float(returns.mean()) / sd * math.sqrt(TRADING_DAYS)
        if sd
        else float("nan"),
        "max_drawdown": max_drawdown(curve),
        "calendar_years": calendar_years(curve),
        "segments": {
            _segment_name(lo, hi): segment_cagr(returns, lo, hi) for lo, hi in segments
        },
    }


def versus_reference(
    curve: pd.Series,
    reference: pd.Series,
    segments: list[tuple[pd.Timestamp, pd.Timestamp]],
    *,
    block_length: float | None,
    replications: int,
    seed: int,
) -> dict[str, Any]:
    a = curve.pct_change().dropna()
    b = reference.pct_change().dropna()
    interval = cagr_difference_interval(
        a.to_numpy(),
        b.to_numpy(),
        block_length=block_length,
        replications=replications,
        confidence=0.90,
        periods_per_year=TRADING_DAYS,
        seed=seed,
    )
    by_segment = {
        _segment_name(lo, hi): segment_cagr(a, lo, hi) - segment_cagr(b, lo, hi)
        for lo, hi in segments
    }
    years = pd.DatetimeIndex(a.index).year
    excess = pd.Series(np.log1p(a) - np.log1p(b), index=a.index).groupby(years).sum()
    top_year = int(excess.index[int(np.argmax(excess.to_numpy()))])
    keep = years != top_year
    if keep.sum() >= 2:
        ex_top = cagr(a[keep].to_numpy()) - cagr(b[keep].to_numpy())
    else:
        ex_top = float("nan")
    extra_drawdown = max_drawdown(curve) - max_drawdown(reference)
    return {
        "cagr_difference": asdict(interval),
        "cagr_difference_by_segment": by_segment,
        "excess_log_return_by_year": {str(y): float(v) for y, v in excess.items()},
        "top_excess_year": top_year,
        "cagr_difference_without_top_year": ex_top,
        "max_drawdown_minus_reference": extra_drawdown,
        "gates": {
            "gate1_cagr_difference_positive": interval.difference > 0,
            "gate1_interval_lower_above_-1pp": interval.lower > GATE1_LOWER,
            "gate2_segments_at_least_-1pp": all(
                v >= GATE2_SEGMENT for v in by_segment.values()
            )
            if by_segment
            else None,
            "gate2_positive_without_top_year": bool(ex_top > 0),
            "gate3_drawdown_within_reference_plus_5pp": extra_drawdown
            >= -GATE3_EXTRA_DRAWDOWN,
        },
    }


def xirr(dates: list[pd.Timestamp], flows: list[float]) -> float:
    """Annual rate r with sum(flow / (1 + r) ** (days / 365)) = 0, by bisection.

    The flows must change sign; with outflows first and one final inflow the root is unique.
    """
    t = np.array([(d - dates[0]).days / 365.0 for d in dates])
    cash = np.array(flows, dtype=float)

    def npv(rate: float) -> float:
        return float(np.sum(cash * np.exp(-np.log1p(rate) * t)))

    lo, hi = -0.99, 1.0
    while npv(hi) > 0 and hi < 1e6:
        hi *= 2
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return float("nan")
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if f_mid == 0 or hi - lo < 1e-12:
            return mid
        if (f_mid > 0) == (f_lo > 0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    return (lo + hi) / 2


def contribution_days(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """First session of each calendar month in `index`."""
    frame = pd.Series(index, index=index)
    return pd.DatetimeIndex(frame.groupby([index.year, index.month]).first().to_numpy())


def dca(curve: pd.Series) -> dict[str, Any]:
    days = contribution_days(pd.DatetimeIndex(curve.index))
    units = pd.Series(0.0, index=curve.index)
    units.loc[days] = DCA_AMOUNT / curve.loc[days].to_numpy()
    account = units.cumsum() * curve
    final = float(account.iloc[-1])
    invested = DCA_AMOUNT * len(days)
    dates = [*days, curve.index[-1]]
    flows = [-DCA_AMOUNT] * len(days) + [final]
    return {
        "contributions": len(days),
        "total_invested": invested,
        "final_value": final,
        "xirr": xirr(list(dates), flows),
        "account_max_drawdown": max_drawdown(account),
    }


def _segment_name(lo: pd.Timestamp, hi: pd.Timestamp) -> str:
    return f"{lo.date()}:{hi.date()}"


def _segment(text: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    lo, sep, hi = text.partition(":")
    if not sep:
        raise argparse.ArgumentTypeError("a segment is START:END")
    return pd.Timestamp(lo), pd.Timestamp(hi)


# --- report ------------------------------------------------------------------------------------


def _pct(value: float | None, digits: int = 2) -> str:
    if value is None or not math.isfinite(value):
        return "n/a"
    return f"{100 * value:.{digits}f}%"


def _pp(value: float) -> str:
    return "n/a" if not math.isfinite(value) else f"{100 * value:+.2f} pp"


def _flag(value: bool | None) -> str:
    return "n/a" if value is None else ("pass" if value else "FAIL")


def markdown(summary: dict[str, Any]) -> str:
    series = summary["series"]
    names = list(series)
    lines = [
        (
            f"Window {summary['window'][0]} .. {summary['window'][1]} "
            f"({summary['sessions']} sessions, {summary['sessions'] - 1} daily returns); "
            "CAGR per trading day (252/n); Sharpe rf = 0."
        ),
        "",
        "### Lump sum",
        "",
        "| series | CAGR | vol | Sharpe | max DD |"
        + "".join(f" {s} |" for s in summary["segments"]),
        "|---|---:|---:|---:|---:|" + "---:|" * len(summary["segments"]),
    ]
    for name in names:
        ls = series[name]["lump_sum"]
        seg = "".join(f" {_pct(ls['segments'][s])} |" for s in summary["segments"])
        lines.append(
            f"| {name} | {_pct(ls['cagr'])} | {_pct(ls['volatility'])} | "
            f"{ls['sharpe']:.3f} | {_pct(ls['max_drawdown'])} |{seg}"
        )
    years = list(series[names[0]]["lump_sum"]["calendar_years"])
    lines += [
        "",
        "Calendar-year returns (`*` = year cut by the window):",
        "",
        "| year |" + "".join(f" {n} |" for n in names),
        "|---|" + "---:|" * len(names),
    ]
    for year in years:
        cells = "".join(
            f" {_pct(series[n]['lump_sum']['calendar_years'][year], 1)} |"
            for n in names
        )
        lines.append(f"| {year} |{cells}")
    versus = [n for n in names if "versus_spy" in series[n]]
    if versus:
        lines += [
            "",
            "### Versus SPY (candidate gates 1-3, docs/fundamental-loop/README.md)",
            "",
            "| series | CAGR diff | 90% interval | gate 1 |"
            + "".join(f" diff {s} |" for s in summary["segments"])
            + " drop year | diff w/o it | gate 2 | DD - SPY DD | gate 3 |",
            "|---|---:|---|---|"
            + "---:|" * len(summary["segments"])
            + "---:|---:|---|---:|---|",
        ]
        for name in versus:
            v = series[name]["versus_spy"]
            d = v["cagr_difference"]
            g = v["gates"]
            gate1 = (
                g["gate1_cagr_difference_positive"]
                and g["gate1_interval_lower_above_-1pp"]
            )
            seg_ok = g["gate2_segments_at_least_-1pp"]
            gate2 = (
                None
                if seg_ok is None
                else seg_ok and g["gate2_positive_without_top_year"]
            )
            segs = "".join(
                f" {_pp(v['cagr_difference_by_segment'][s])} |"
                for s in summary["segments"]
            )
            lines.append(
                f"| {name} | {_pp(d['difference'])} | "
                f"[{_pp(d['lower'])}, {_pp(d['upper'])}] | {_flag(gate1)} |{segs} "
                f"{v['top_excess_year']} | {_pp(v['cagr_difference_without_top_year'])} | "
                f"{_flag(gate2)} | {_pp(v['max_drawdown_minus_reference'])} | "
                f"{_flag(g['gate3_drawdown_within_reference_plus_5pp'])} |"
            )
        lines += [
            "",
            (
                "Gate 1: diff > 0 and interval lower > -1 pp. Gate 2: every segment diff "
                ">= -1 pp and diff without the top excess year > 0 (n/a without --segment). "
                "Gate 3: max DD no worse than SPY's + 5 pp. Benchmark rows are reference only."
            ),
        ]
    lines += [
        "",
        f"### Monthly DCA (${DCA_AMOUNT:,.0f} at the first session of each month)",
        "",
        "| series | contributions | invested | final value | XIRR | account max DD |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name in names:
        d = series[name]["dca"]
        lines.append(
            f"| {name} | {d['contributions']} | {d['total_invested']:,.0f} | "
            f"{d['final_value']:,.0f} | {_pct(d['xirr'])} | "
            f"{_pct(d['account_max_drawdown'])} |"
        )
    return "\n".join(lines)


# --- main --------------------------------------------------------------------------------------


def build(args: argparse.Namespace) -> dict[str, Any]:
    runs: list[Path] = args.runs
    labels = args.label or [run.name for run in runs]
    if len(labels) != len(runs):
        raise GuardError("give one --label per run (or none)")
    if len(set(labels)) != len(labels) or set(labels) & set(BENCHMARKS):
        raise GuardError(
            "labels must be distinct and differ from the benchmark symbols"
        )
    segments: list[tuple[pd.Timestamp, pd.Timestamp]] = args.segment or []
    guard = check_window(runs, args.snapshot or [], args.start, args.end, segments)

    curves = {
        label: window_equity(run, args.start, args.end)
        for label, run in zip(labels, runs, strict=True)
    }
    closes, imprecise = benchmark_closes(args.clean, BENCHMARKS, args.start, args.end)
    frame = pd.DataFrame({**curves, **{s: closes[s] for s in BENCHMARKS}}).dropna()
    if frame.index.max() > args.end or frame.index.min() < args.start:
        raise GuardError("data outside the window reached the comparison")
    if len(frame) < 30:
        raise SystemExit(f"only {len(frame)} common sessions in the window")
    frame = frame / frame.iloc[0]

    series: dict[str, Any] = {
        str(name): {
            "kind": "benchmark" if name in BENCHMARKS else "run",
            "lump_sum": lump_sum(frame[name], segments),
            "dca": dca(frame[name]),
        }
        for name in frame
    }
    reference_xirr = series[REFERENCE]["dca"]["xirr"]
    for name, entry in series.items():
        if name == REFERENCE:
            continue
        entry["versus_spy"] = versus_reference(
            frame[name],
            frame[REFERENCE],
            segments,
            block_length=args.block_length,
            replications=args.replications,
            seed=args.seed,
        )
        entry["versus_spy"]["dca_xirr_difference"] = (
            entry["dca"]["xirr"] - reference_xirr
        )
    return {
        "tool": "notebooks/spy_compare.py",
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "args": {
            "start": str(args.start.date()),
            "end": str(args.end.date()),
            "clean": str(args.clean),
            "block_length": args.block_length,
            "replications": args.replications,
            "seed": args.seed,
        },
        "runs": {label: str(run) for label, run in zip(labels, runs, strict=True)},
        "guard": guard,
        "window": [str(frame.index[0].date()), str(frame.index[-1].date())],
        "sessions": len(frame),
        "segments": [_segment_name(lo, hi) for lo, hi in segments],
        "benchmark_imprecise_rows": imprecise,
        "series": series,
        "note": "CAGR = prod(1+r)^(252/n)-1 on common sessions; gates 4-6 not computed here",
    }


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", type=Path, nargs="*")
    parser.add_argument("--start", type=pd.Timestamp, required=True)
    parser.add_argument("--end", type=pd.Timestamp, required=True)
    parser.add_argument("--segment", type=_segment, action="append")
    parser.add_argument("--label", action="append")
    parser.add_argument(
        "--snapshot",
        type=Path,
        action="append",
        help="snapshot directory that also bounds --end (required with no runs)",
    )
    parser.add_argument("--clean", type=Path, default=Path("data/market/us/clean"))
    parser.add_argument(
        "--output", type=Path, default=Path("data/runs/fundamental-loop/spy-compare")
    )
    parser.add_argument("--block-length", type=float)
    parser.add_argument("--replications", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=20261214)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    try:
        summary = build(args)
    except GuardError as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(markdown(summary))
    out = args.output / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    out.mkdir(parents=True, exist_ok=False)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    print(f"\n-> {out / 'summary.json'}")
    return 0


if __name__ == "__main__":
    np.seterr(all="ignore")
    sys.exit(main())
