"""D2 diagnostics and non-gate reports (fundamental loop, `cap_tilt_qp@1`).

Plan: `docs/fundamental-loop/directions/D2-盈利回购倾斜.md`, 计划 第 6 节 (6) and 第 7 节 (D1-D5).
Each tilted run is compared with the reference run (the R0e cap-weight replica) on the same
research snapshot, over `--start`..`--end` (never after 2019-12-31):

Active contribution of stock i on session t: c_it = (w_tilt,i,t-1 - w_ref,i,t-1) * r_it, where w is
position market value / equity at a session's close (`result.json` positions and daily) and r the
stock's simple return from the snapshot's adjusted closes (missing returns count 0; the gap to the
runs' own daily return difference is reported as the residual). Groups are those of the latest
rebalance (`tilts.csv` of the tilted run) on or before t-1.

D1  drop the 5 stocks with the largest sum c_i: their share of sum c, and the tilted run's CAGR
    difference to SPY and to the reference after subtracting their c_it from its daily returns;
D2  total assets / revenue quintiles (Q1 lowest) among the rebalance universe with both > 0,
    others NA (statements as known at the rebalance, `FundamentalTable.at`): mean active weight,
    sum c, share of sum c;
D3  share of the log excess over the reference inside the oil-crash window, from 2014-06-01 and
    from 2014-07-01, to 2016-02-29;
D4  `financial_proxy@1` groups (from `tilts.csv`), gross margin (gross profit / revenue)
    quintiles, an energy-like group (trailing 252-session correlation of daily returns in excess
    of SPY with XLE.US's return in excess of SPY >= 0.4, at least 126 paired returns; the
    plan's raw correlation >= 0.6 mostly measured market beta), and concentration of the active weights (mean
    share of the 10 largest |active weights| in sum |active weights|, mean Herfindahl of
    |active| / sum |active|);
D5  BRK (BRK-A, BRK-B): rebalances in the universe and flagged financial, mean target active
    weight (`tilts.csv` weight - cap_weight), and, if any class was actually held, the mean
    active weight and sum c (at the default $1M capital one BRK-A share costs more than its
    cap weight, so the engine may never fill it).
`--returns excess` (added after the first run, see the plan's 结果): r_it is replaced by r_it - r_bt,
where r_bt is the reference's stock return (its previous-close weights renormalised to 1). With raw
returns an overweight is credited with the market's rise, and the credits only cancel across the
whole book (net active weight is not zero when the runs hold different cash); the per-stock and
per-group shares, and D1, then mostly measure the size of the overweights. The plan's rule is
evaluated on whichever returns were asked for; `raw` is the pre-registered default.
Rule (plan 第 7 节): with sum c > 0, the D1 share > 0.5 or any D2 group's share > 0.5 flags an
"industry / stock bet".

Non-gate reports per run (tilted and reference): CAGR (per trading day, as `spy_compare.py`),
annual turnover (`summary.json`), mean holdings and top-10 weight, tracking error (sd of the
daily return difference * sqrt(252)) and beta against SPY and the reference, and tax sensitivity:
realized gains (average cost, fills net of slippage and fees, basis carried from before the
window) as a share of the window's gain, and a rough taxed CAGR (20% of each calendar year's net
realized gain, losses carried forward, taken out on the year's last session).

Usage (repository root):
  .venv/bin/python notebooks/d2_diagnostics.py --run D2-B01=<run dir> [--run D2-B02=<run dir> ...] \\
      --reference R0e=<run dir> [--start 2011-01-07] [--end 2019-12-31] \\
      [--clean data/market/us/clean] [--output data/runs/fundamental-loop/D2/diagnostics]
Prints markdown tables; writes `<output>/<UTC timestamp>/summary.json`.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from finqc.features import pit
from finqc.features.fundamentals import FundamentalTable
from finqc.research.stats import cagr, cagr_difference_interval

LAST_ALLOWED = pd.Timestamp("2019-12-31")  # The loop's research segment ends here.
TRADING_DAYS = 252
OIL_STARTS = ("2014-06-01", "2014-07-01")
OIL_END = "2016-02-29"
ENERGY_PROXY = "XLE.US"
ENERGY_CORR = (
    0.4  # On returns in excess of SPY; the plan's raw 0.6 flagged most stocks.
)
ENERGY_WINDOW = 252
ENERGY_MIN_PAIRS = 126
TAX_RATE = 0.2
BRK_PREFIX = "BRK-"  # BRK-A.US, BRK-B.US (not BRKL, BRKR).
TOP = 5
SEED = 20261214


class GuardError(Exception):
    pass


# --- reading ----------------------------------------------------------------------------------


def parse_run(text: str) -> tuple[str, Path]:
    label, sep, path = text.partition("=")
    if not sep or not label or not path:
        raise argparse.ArgumentTypeError("use LABEL=<run dir>")
    return label, Path(path)


def snapshot_of(run: Path) -> tuple[Path, str]:
    """The run's snapshot directory and id (checked against the snapshot's manifest)."""
    request = json.loads((run / "request.json").read_text())
    directory = (run / request["snapshot_path"]).resolve().parent
    manifest = json.loads((directory / "manifest.json").read_text())
    if manifest["snapshot_id"] != request["snapshot_id"]:
        raise GuardError(f"{run}: snapshot id differs from {directory}/manifest.json")
    return directory, str(request["snapshot_id"])


class Run:
    """Daily equity, weights and fills of one run, cut at `end`."""

    def __init__(self, label: str, path: Path, end: pd.Timestamp) -> None:
        self.label, self.path = label, path
        raw = json.loads((path / "result.json").read_text())
        self.summary = json.loads((path / "summary.json").read_text())
        daily = pd.DataFrame(raw["daily"])
        daily["session"] = pd.to_datetime(daily["session"])
        daily = daily[daily["session"] <= end]
        self.equity = daily.set_index("session")["equity"].astype(float)
        positions = pd.DataFrame(raw["positions"])
        positions["session"] = pd.to_datetime(positions["session"])
        positions = positions[positions["session"] <= end]
        values = positions.pivot_table(
            index="session",
            columns="instrument_id",
            values="market_value",
            aggfunc="sum",
        ).astype(float)
        self.weights = values.div(self.equity.reindex(values.index), axis=0).fillna(0.0)
        fills = pd.DataFrame(raw["fills"])
        fills["session"] = pd.to_datetime(fills["session"])
        fills = fills[fills["session"] <= end]
        self.fills = fills.sort_values("session", kind="stable").reset_index(drop=True)
        del raw
        tilts = path / "tilts.csv"
        self.tilts = (
            pd.read_csv(tilts, parse_dates=["session"]) if tilts.exists() else None
        )
        if self.tilts is not None:
            self.tilts = self.tilts[self.tilts["session"] <= end]


def stock_returns(
    snapshot: Path, instruments: list[str], end: pd.Timestamp
) -> pd.DataFrame:
    """Simple daily returns (sessions x instruments) from the snapshot's adjusted closes."""
    features = next(snapshot.glob("features-*.parquet"))
    con = duckdb.connect()
    con.execute("SET TimeZone='America/New_York'")
    con.register("wanted", pd.DataFrame({"instrument_id": instruments}))
    rows = con.execute(
        f"""
        SELECT f.instrument_id, CAST(f.available_at AS DATE) AS session, f.value
        FROM read_parquet('{features}') f JOIN wanted USING (instrument_id)
        WHERE f.name = '__adjusted_close__' AND CAST(f.available_at AS DATE) <= DATE '{end.date()}'
        """
    ).df()
    rows["session"] = pd.to_datetime(rows["session"])
    closes = rows.pivot(index="session", columns="instrument_id", values="value")
    closes = closes.sort_index()
    return closes / closes.shift(1) - 1


def adjusted_closes(
    clean: Path, symbol: str, start: pd.Timestamp, end: pd.Timestamp
) -> pd.Series:
    """Adjusted closes of one symbol, precise rows only, read inside `start`..`end`."""
    table = pq.read_table(
        clean / "daily.parquet",
        columns=["symbol", "session", "adj_close", "price_imprecise", "adj_imprecise"],
        filters=[
            ("symbol", "=", symbol),
            ("session", ">=", start.date()),
            ("session", "<=", end.date()),
        ],
    ).to_pandas()
    table["session"] = pd.to_datetime(table["session"])
    if len(table) and table["session"].max() > end:
        raise GuardError(f"{symbol}: read returned sessions after --end")
    keep = table["adj_close"].notna() & ~(
        table["price_imprecise"].fillna(False) | table["adj_imprecise"].fillna(False)
    )
    return table[keep].set_index("session")["adj_close"].sort_index()


def symbols(clean: Path) -> pd.Series:
    frame = pd.read_parquet(
        clean / "instruments.parquet", columns=["instrument_id", "symbol"]
    )
    return frame.drop_duplicates("instrument_id").set_index("instrument_id")["symbol"]


# --- statistics -------------------------------------------------------------------------------


def track(a: pd.Series, b: pd.Series) -> dict[str, float]:
    diff = a - b
    var = float(b.var(ddof=1))
    return {
        "tracking_error": float(diff.std(ddof=1)) * math.sqrt(TRADING_DAYS),
        "beta": float(a.cov(b)) / var if var else float("nan"),
    }


def share(part: float, whole: float) -> float | None:
    return part / whole if whole > 0 else None


def realized_gains(fills: pd.DataFrame, start: pd.Timestamp) -> dict[int, float]:
    """Realized gain (engine money units) per calendar year of the sells after `start`; average
    cost basis per instrument from every fill before each sell, fees included."""
    held: dict[str, tuple[float, float]] = {}  # instrument -> (quantity, cost)
    out: dict[int, float] = {}
    records = fills.to_dict("records")
    for f in records:
        instrument = str(f["instrument_id"])
        quantity = float(f["quantity"])
        gross = quantity * float(f["price"])
        fees = sum(
            float(f[k]) for k in ("slippage", "commission", "tax", "transfer_fee")
        )
        q, cost = held.get(instrument, (0.0, 0.0))
        if f["side"] == "buy":
            held[instrument] = (q + quantity, cost + gross + fees)
            continue
        basis = cost * quantity / q if q > 0 else 0.0
        held[instrument] = (q - quantity, cost - basis)
        session = pd.Timestamp(f["session"])
        if session > start:
            out[session.year] = out.get(session.year, 0.0) + gross - fees - basis
    return out


def tax_report(
    equity: pd.Series, returns: pd.Series, fills: pd.DataFrame
) -> dict[str, Any]:
    """Realized-gain share of the window's gain and a rough taxed CAGR (see the docstring)."""
    sessions = pd.DatetimeIndex(equity.index)
    realized = realized_gains(fills, sessions[0])
    gain = float(equity.iloc[-1] - equity.iloc[0])
    values = equity.to_numpy(dtype=float)
    taxed = returns.to_numpy(
        dtype=float
    ).copy()  # returns[j] is the return of sessions[j + 1].
    years = sessions.year.to_numpy()[1:]
    carry = 0.0
    for year in sorted(set(years.tolist())):
        net = realized.get(year, 0.0) + carry
        carry = min(0.0, net)
        tax = TAX_RATE * max(0.0, net)
        last = int(np.flatnonzero(years == year)[-1])
        taxed[last] -= (
            tax / values[last]
        )  # values[last] is the previous session's equity.
    return {
        "realized_gain_share": share(sum(realized.values()), gain) if gain else None,
        "taxed_cagr": cagr(taxed),
        "tax_rate": TAX_RATE,
    }


def groups_table(
    active: pd.DataFrame, contrib: pd.DataFrame, labels: pd.DataFrame, total: float
) -> dict[str, dict[str, Any]]:
    """Per group label (sessions x instruments frame of labels): mean summed active weight,
    sum of contributions, share of the total."""
    out: dict[str, dict[str, Any]] = {}
    for name in sorted(pd.unique(labels.to_numpy().ravel())):
        mask = labels == name
        c = float(contrib.where(mask, 0.0).to_numpy().sum())
        out[str(name)] = {
            "mean_active_weight": float(active.where(mask, 0.0).sum(axis=1).mean()),
            "contribution": c,
            "share": share(c, total),
        }
    return out


def quintiles(values: pd.Series) -> pd.Series:
    """Q1..Q5 by equal-count rank buckets of the finite values; NA otherwise."""
    finite = values[np.isfinite(values.to_numpy(dtype=float))]
    labels = dict.fromkeys(values.index, "NA")
    if len(finite) >= 5:
        ranks = finite.rank(method="first").to_numpy()
        buckets = np.ceil(ranks * 5 / len(finite)).astype(int).clip(1, 5)
        labels.update(zip(finite.index, (f"Q{b}" for b in buckets), strict=True))
    return pd.Series(labels, index=values.index, dtype=object)


# --- per tilted run ---------------------------------------------------------------------------


def rebalance_groups(
    run: Run,
    table: FundamentalTable,
    returns: pd.DataFrame,
    energy: pd.Series,
    market: pd.Series,
) -> dict[str, pd.DataFrame]:
    """Group labels per rebalance (rows) and instrument (columns)."""
    assert run.tilts is not None
    out: dict[str, dict[Any, pd.Series]] = {
        "assets_to_revenue": {},
        "gross_margin": {},
        "financial_proxy": {},
        "energy_like": {},
    }
    for session, frame in run.tilts.groupby("session"):
        names = list(frame["instrument_id"])
        items = table.at(pd.Timestamp(str(session)).date(), names)
        revenue = items["revenue"].where(items["revenue"] > 0)
        assets = items["total_assets"].where(items["total_assets"] > 0)
        out["assets_to_revenue"][session] = quintiles(assets / revenue)
        out["gross_margin"][session] = quintiles(items["gross_profit"] / revenue)
        flag = frame.set_index("instrument_id")["financial"].astype(bool)
        out["financial_proxy"][session] = flag.map({True: "financial", False: "other"})
        # Returns in excess of SPY on both sides, so the market factor does not count.
        past = returns.loc[:session].iloc[-ENERGY_WINDOW:].reindex(columns=names)
        spy = market.reindex(past.index)
        past = past.sub(spy, axis=0)
        xle = energy.reindex(past.index) - spy
        pairs = past.notna().mul(xle.notna(), axis=0).sum()
        corr = past.corrwith(xle)
        hit = (corr >= ENERGY_CORR) & (pairs >= ENERGY_MIN_PAIRS)
        out["energy_like"][session] = hit.map({True: "energy_like", False: "other"})
    return {k: pd.DataFrame(v).T.sort_index() for k, v in out.items()}


def labels_by_day(
    by_rebalance: pd.DataFrame,
    window: pd.DatetimeIndex,
    days: pd.DatetimeIndex,
    columns: pd.Index,
) -> pd.DataFrame:
    """Per day of `days` (all but the first session of `window`), the labels of the latest
    rebalance on or before the previous session; NA before the first rebalance and for stocks
    outside that rebalance's universe."""
    frame = by_rebalance.reindex(columns=columns).sort_index()
    previous = window[window.get_indexer(days) - 1]
    rows = frame.index.searchsorted(previous, side="right") - 1
    out = pd.DataFrame("NA", index=days, columns=columns, dtype=object)
    found = rows >= 0
    out.iloc[np.flatnonzero(found)] = frame.iloc[rows[found]].to_numpy()
    return out.fillna("NA")


def diagnose(
    tilted: Run,
    reference: Run,
    window: pd.DatetimeIndex,
    spy: pd.Series,
    stock: pd.DataFrame,
    table: FundamentalTable,
    energy: pd.Series,
    market: pd.Series,
    names: pd.Series,
    returns: str = "raw",
) -> dict[str, Any]:
    days = window[1:]
    columns = tilted.weights.columns.union(reference.weights.columns)
    wt = tilted.weights.reindex(index=window, columns=columns).fillna(0.0)
    wr = reference.weights.reindex(index=window, columns=columns).fillna(0.0)
    active = (wt - wr).shift(1).loc[days]  # Weights at the previous close.
    r = stock.reindex(index=days, columns=columns).fillna(0.0)
    held = wr.shift(1).loc[days]
    benchmark = (held * r).sum(axis=1) / held.sum(axis=1).where(lambda x: x > 0)
    if returns == "excess":
        r = r.sub(benchmark.fillna(0.0), axis=0)
    contrib = active * r
    per_stock = contrib.sum()
    total = float(per_stock.sum())
    rt = tilted.equity.loc[window].pct_change().loc[days]
    rr = reference.equity.loc[window].pct_change().loc[days]
    rs = spy.loc[days]

    # D1: drop the top 5 contributors.
    top = per_stock.sort_values(ascending=False).head(TOP)
    adjusted = rt - contrib[top.index].sum(axis=1)
    d1: dict[str, Any] = {
        "stocks": [
            {"instrument_id": i, "symbol": names.get(i, i), "contribution": float(v)}
            for i, v in top.items()
        ],
        "share_of_total": share(float(top.sum()), total),
        "cagr_difference_spy": cagr(adjusted.to_numpy()) - cagr(rs.to_numpy()),
        "cagr_difference_reference": cagr(adjusted.to_numpy()) - cagr(rr.to_numpy()),
    }

    # Groups: D2 and D4.
    grouped = rebalance_groups(tilted, table, stock, energy, market)
    groups = {
        name: groups_table(
            active, contrib, labels_by_day(g, window, days, columns), total
        )
        for name, g in grouped.items()
    }

    # D3: oil window.
    log_excess = pd.Series(
        np.log1p(rt.to_numpy()) - np.log1p(rr.to_numpy()), index=rt.index
    )
    whole = float(log_excess.sum())
    d3 = {}
    for start in OIL_STARTS:
        inside = float(log_excess.loc[start:OIL_END].sum())
        d3[f"{start}..{OIL_END}"] = {
            "log_excess": inside,
            "share_of_total": share(inside, whole) if whole > 0 else None,
        }

    # D4 concentration.
    magnitude = active.abs()
    sums = magnitude.sum(axis=1)
    live = sums > 0
    top10 = (
        magnitude[live].apply(lambda row: row.nlargest(10).sum(), axis=1) / sums[live]
    )
    herfindahl = (magnitude[live].div(sums[live], axis=0) ** 2).sum(axis=1)

    # D5: BRK.
    brk_ids = [i for i, symbol in names.items() if str(symbol).startswith(BRK_PREFIX)]
    brk = [c for c in columns if c in set(brk_ids)]
    assert tilted.tilts is not None
    in_window = tilted.tilts[tilted.tilts["session"] >= window[0]]
    brk_targets = in_window[in_window["instrument_id"].isin(brk_ids)]
    target_active = (
        (brk_targets["weight"] - brk_targets["cap_weight"])
        .groupby(brk_targets["session"])
        .sum()
    )
    flagged = int(
        brk_targets.loc[brk_targets["financial"].astype(bool), "session"].nunique()
    )
    rebalances = int(in_window["session"].nunique())

    interval = cagr_difference_interval(
        rt.to_numpy(), rr.to_numpy(), replications=2000, confidence=0.90, seed=SEED
    )
    years = pd.DatetimeIndex(rt.index).year
    excess_year = log_excess.groupby(years).sum()
    best = int(excess_year.index[int(np.argmax(excess_year.to_numpy()))])
    keep = years != best
    rule_hit = total > 0 and (
        (d1["share_of_total"] or 0) > 0.5
        or any((g["share"] or 0) > 0.5 for g in groups["assets_to_revenue"].values())
    )
    return {
        "versus_reference": {
            "cagr_difference": interval.difference,
            "interval_90": [interval.lower, interval.upper],
            "best_year": best,
            "cagr_difference_without_best_year": cagr(rt[keep].to_numpy())
            - cagr(rr[keep].to_numpy()),
            "cagr_difference_spy": cagr(rt.to_numpy()) - cagr(rs.to_numpy()),
        },
        "returns": returns,
        "mean_net_active_weight": float(active.sum(axis=1).mean()),
        "contribution_total": total,
        "residual": float((rt - rr).sum()) - total,
        "D1_drop_top5": d1,
        "D2_assets_to_revenue": groups["assets_to_revenue"],
        "D3_oil_window": d3,
        "D4_financial_proxy": groups["financial_proxy"],
        "D4_gross_margin": groups["gross_margin"],
        "D4_energy_like": groups["energy_like"],
        "D4_concentration": {
            "mean_top10_share_of_abs_active": float(top10.mean())
            if len(top10)
            else 0.0,
            "mean_herfindahl_of_abs_active": float(herfindahl.mean())
            if len(herfindahl)
            else 0.0,
            "mean_active_share": float((sums / 2).mean()),
        },
        "D5_brk": {
            "instruments": {i: names.get(i, i) for i in brk_ids},
            "held_instruments": brk,
            "rebalances_in_universe": int(brk_targets["session"].nunique()),
            "mean_target_active_weight": float(target_active.mean())
            if len(target_active)
            else 0.0,
            "mean_active_weight": float(active[brk].sum(axis=1).mean()) if brk else 0.0,
            "contribution": float(per_stock[brk].sum()) if brk else 0.0,
            "rebalances_flagged_financial": flagged,
            "rebalances": rebalances,
        },
        "industry_or_stock_bet": bool(rule_hit),
    }


def report(
    run: Run, window: pd.DatetimeIndex, spy: pd.Series, ref: Run | None
) -> dict[str, Any]:
    days = window[1:]
    returns = run.equity.loc[window].pct_change().loc[days]
    weights = run.weights.reindex(index=window).fillna(0.0)
    out: dict[str, Any] = {
        "cagr": cagr(returns.to_numpy()),
        "annual_turnover": run.summary.get("annual_turnover"),
        "mean_holdings": float((weights > 0).sum(axis=1).mean()),
        "mean_top10_weight": float(
            weights.apply(lambda row: row.nlargest(10).sum(), axis=1).mean()
        ),
        "versus_spy": track(returns, spy.loc[days]),
        **tax_report(run.equity.loc[window], returns, run.fills),
    }
    if ref is not None:
        out["versus_reference"] = track(
            returns, ref.equity.loc[window].pct_change().loc[days]
        )
    return out


# --- output -----------------------------------------------------------------------------------


def _pp(value: float | None) -> str:
    return "—" if value is None or not math.isfinite(value) else f"{value * 100:+.2f}"


def _pct(value: float | None) -> str:
    return "—" if value is None or not math.isfinite(value) else f"{value * 100:.1f}%"


def markdown(summary: dict[str, Any]) -> str:
    intro = (
        f"Window {summary['window'][0]}..{summary['window'][1]}, "
        f"reference {summary['reference']}. Contributions are sums of daily active "
        "contributions over the window, in pp."
    )
    header = (
        "| run | CAGR | turnover | holdings | top-10 | TE SPY | beta SPY | TE ref | "
        "realized share | taxed CAGR |"
    )
    lines = [intro, "", header, "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for label, r in summary["reports"].items():
        ref = r.get("versus_reference", {})
        turnover = r["annual_turnover"]
        lines.append(
            f"| {label} | {_pct(r['cagr'])} | "
            f"{'—' if turnover is None else f'{turnover:.2f}'} | {r['mean_holdings']:.0f} | "
            f"{_pct(r['mean_top10_weight'])} | {_pct(r['versus_spy']['tracking_error'])} | "
            f"{r['versus_spy']['beta']:.3f} | {_pct(ref.get('tracking_error'))} | "
            f"{_pct(r['realized_gain_share'])} | {_pct(r['taxed_cagr'])} |"
        )
    for label, d in summary["diagnostics"].items():
        v = d["versus_reference"]
        lines += ["", f"### {label} vs reference", ""]
        lines.append(
            f"CAGR difference {_pp(v['cagr_difference'])} pp "
            f"[{_pp(v['interval_90'][0])}, {_pp(v['interval_90'][1])}], without best year "
            f"{v['best_year']}: {_pp(v['cagr_difference_without_best_year'])}; vs SPY "
            f"{_pp(v['cagr_difference_spy'])}. Returns {d['returns']}, mean net active weight "
            f"{_pp(d['mean_net_active_weight'])} pp. Sum of contributions {_pp(d['contribution_total'])}"
            f" pp, residual {_pp(d['residual'])} pp. Industry / stock bet rule: "
            f"{'TRIGGERED' if d['industry_or_stock_bet'] else 'not triggered'}."
        )
        d1 = d["D1_drop_top5"]
        lines.append("")
        lines.append(
            "D1 top 5: "
            + ", ".join(f"{s['symbol']} {_pp(s['contribution'])}" for s in d1["stocks"])
            + f"; share {_pct(d1['share_of_total'])}; without them vs SPY "
            f"{_pp(d1['cagr_difference_spy'])}, vs ref {_pp(d1['cagr_difference_reference'])}"
        )
        for key in ("D2_assets_to_revenue", "D4_financial_proxy", "D4_gross_margin",
                    "D4_energy_like"):  # fmt: skip
            header = f"| {key} | mean active weight (pp) | sum of contributions (pp) | share |"
            lines += ["", header, "|---|---:|---:|---:|"]
            for name, g in d[key].items():
                lines.append(f"| {name} | {_pp(g['mean_active_weight'])} | "
                             f"{_pp(g['contribution'])} | {_pct(g['share'])} |")  # fmt: skip
        lines.append("")
        for window, o in d["D3_oil_window"].items():
            lines.append(f"D3 oil {window}: log excess {_pp(o['log_excess'])}, "
                         f"share {_pct(o['share_of_total'])}")  # fmt: skip
        c = d["D4_concentration"]
        lines.append(
            f"D4 concentration: active share {_pct(c['mean_active_share'])}, top-10 share of "
            f"|active| {_pct(c['mean_top10_share_of_abs_active'])}, Herfindahl "
            f"{c['mean_herfindahl_of_abs_active']:.3f}"
        )
        b = d["D5_brk"]
        lines.append(
            f"D5 BRK {sorted(b['instruments'].values())}: in the universe at "
            f"{b['rebalances_in_universe']}/{b['rebalances']} rebalances, flagged financial "
            f"at {b['rebalances_flagged_financial']}; mean target active weight "
            f"{_pp(b['mean_target_active_weight'])}; held {len(b['held_instruments'])} "
            f"class(es), mean active weight {_pp(b['mean_active_weight'])}, contribution "
            f"{_pp(b['contribution'])}"
        )
    return "\n".join(lines)


# --- main -------------------------------------------------------------------------------------


def build(args: argparse.Namespace) -> dict[str, Any]:
    if args.end > LAST_ALLOWED:
        raise GuardError(
            "--end after 2019-12-31: D2 diagnostics stay in the research segment"
        )
    if args.start >= args.end:
        raise GuardError("--start must be before --end")
    ref_label, ref_path = args.reference
    snapshot, snapshot_id = snapshot_of(ref_path)
    for _, path in args.run:
        if snapshot_of(path)[1] != snapshot_id:
            raise GuardError(f"{path}: not on the reference's snapshot")
    reference = Run(ref_label, ref_path, args.end)
    runs = [Run(label, path, args.end) for label, path in args.run]
    for run in runs:
        if run.tilts is None:
            raise GuardError(f"{run.path}: no tilts.csv (not a cap_tilt_qp@1 run)")
    spy = adjusted_closes(args.clean, "SPY.US", args.start, args.end)
    common = reference.equity.index
    for run in runs:
        common = common.intersection(run.equity.index)
    window = common.intersection(spy.index)
    window = window[(window >= args.start) & (window <= args.end)]
    if len(window) < 30:
        raise GuardError("fewer than 30 common sessions in the window")
    spy_returns = spy.pct_change()
    lookback = args.start - pd.Timedelta(
        days=400
    )  # Trailing 252 sessions for the energy proxy.
    xle = adjusted_closes(args.clean, ENERGY_PROXY, lookback, args.end).pct_change()
    spy_long = adjusted_closes(args.clean, "SPY.US", lookback, args.end).pct_change()
    instruments = sorted(
        set(reference.weights.columns)
        .union(*(set(r.weights.columns) for r in runs))
        .union(*(set(r.tilts["instrument_id"]) for r in runs if r.tilts is not None))
    )
    stock = stock_returns(snapshot, instruments, args.end)
    names = symbols(args.clean)
    params = runs[0].summary["params"] if runs else {}
    vintage = params.get("fundamentals_vintage")
    cutoff = (
        datetime.strptime(vintage.removesuffix(".parquet"), "%Y%m%dT%H%M%SZ").replace(
            tzinfo=UTC
        )
        if vintage
        else None
    )
    availability = params.get("fundamentals_availability", pit.VENDOR)
    table = FundamentalTable(
        pit.fundamentals("us", vintage=cutoff, availability=availability)
    )
    return {
        "tool": "notebooks/d2_diagnostics.py",
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "window": [str(window[0].date()), str(window[-1].date())],
        "sessions": len(window),
        "snapshot": str(snapshot),
        "snapshot_id": snapshot_id,
        "reference": f"{ref_label}={ref_path}",
        "runs": {r.label: str(r.path) for r in runs},
        "fundamentals": {"vintage": table.vintage, "availability": table.availability},
        "reports": {
            reference.label: report(reference, window, spy_returns, None),
            **{r.label: report(r, window, spy_returns, reference) for r in runs},
        },
        "diagnostics": {
            r.label: diagnose(
                r,
                reference,
                window,
                spy_returns,
                stock,
                table,
                xle,
                spy_long,
                names,
                args.returns,
            )
            for r in runs
        },
    }


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", type=parse_run, action="append", required=True)
    parser.add_argument("--reference", type=parse_run, required=True)
    parser.add_argument(
        "--start", type=pd.Timestamp, default=pd.Timestamp("2011-01-07")
    )
    parser.add_argument("--end", type=pd.Timestamp, default=LAST_ALLOWED)
    parser.add_argument("--clean", type=Path, default=Path("data/market/us/clean"))
    parser.add_argument("--returns", choices=("raw", "excess"), default="raw")
    parser.add_argument(
        "--output", type=Path, default=Path("data/runs/fundamental-loop/D2/diagnostics")
    )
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
