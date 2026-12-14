"""D7 diagnostics G1-G8 and failure rules F1-F8 (fundamental loop, `cap_tilt_gpv_sn50@1`).

Plan: `docs/fundamental-loop/directions/D7-行业内盈利价值倾斜.md`, 计划 第 7 节 (G1-G8) and 第 8 节
(F1-F8). The definitions below are the plan's; nothing here was tuned on D7 results.

The tilted run (`--run`, the main configuration D7-B01) is compared with the reference run
(`--reference`, R0e4) on the same research snapshot over `--start`..`--end` (never after
2019-12-31). `--extra` runs (e.g. D2-B01-elig4) only get the G7 report.

Common definitions (plan 第 7 节):
  w_it      position market value / equity at a session's close (`result.json`);
  a_it      w_D7,it - w_R0e4,it;
  r_it      the stock's simple return from the snapshot's adjusted closes (missing counts 0);
  r_ref,t   the reference run's daily return (its equity);
  c_it      a_i,t-1 * (r_it - r_ref,t); sum c over stocks and sessions; the gap to the sum of
            the two runs' daily return differences is reported as the residual.
  Groups of session t are those of the latest rebalance on or before t-1 (`tilts.csv`: group,
  rank, m; a D2-style `tilts.csv` without them gets rank from `market_cap` and the group from
  today's labels), sector / industry from `pit.us_sector_labels()`.

G1  sum c, residual; top 5 stocks and their share; sum c and share by sector, by rank segment
    (1-50, 51-100, 101-200, 201-300, 301-500) and by m bucket (0, (0,1], (1,3], (3,4]; frozen
    groups apart);
G2  weights only: cross-sectional correlation of D7's target active weights with those of the
    same rule on z = g only and z = v only (needs D7's `g`, `v` columns; pins ignored);
G3  weights only: weight-averaged log market cap of ranks 51-500, D7 target minus cap weights;
    mean target active weight per rank segment;
G4  annual turnover minus the reference's; top-50 boundary crossings and m = 0 boundary
    crossings per rebalance;
G5  GE (rank, m, target active, sum c, from when it left the top 50); BWA, OKE, FMC, HEI, J;
    unlabeled group (active and sum c, should be 0); list L's sum c;
G6  share of the log excess over the reference in calendar 2011, 2014-06-01..2016-02-29 and
    calendar 2016;
G7  per run: CAGR, turnover, holdings, top-10 weight, TE and beta vs SPY and vs the reference,
    realized-gain share and taxed CAGR (as `d2_diagnostics.py`); DCA XIRR from `--spy-compare`;
G8  PBO of {R0e4, D7-B01} from `--overfit-4c`.

Failure rules (any holding -> "未通过，关闭"; F8 is a bug check):
  F1  excess over the reference minus the mechanical part < +0.25 pp. Excess: the spy_compare
      point estimate (`series[run].lump_sum.cagr - series[ref].lump_sum.cagr`) when
      `--spy-compare` is given, else the same CAGR on this window. Mechanical part: n_t = sum_i
      a_it (net active weight, i.e. the cash difference), cagr(r_ref + n_t-1 * r_ref) -
      cagr(r_ref) (sum_t n_t-1 r_ref,t compounded per trading day);
  F2  CAGR difference to SPY without the top excess year <= 0 (`--spy-compare`);
  F3  any of gates 1-6 fails: gates 1-3 from `--spy-compare` for `--run`, gate 4 from
      `--overfit-m` (pooled DSR >= 0.95, PBO <= 0.5, the run's Sharpe highest in M), gates 5-6
      as gate 1 for `--robust-label` series (`--spy-compare` may be given twice);
  F4  with sum c > 0, more than 50% of sum c in: the top 5 stocks; any sector; rank 51-100 or
      301-500; m = 0 or m > 3; any total assets / revenue quintile; the energy-like group
      (`d2_diagnostics.py`'s corrected rule);
  F5  without the top 5 contributors (their c_it taken out of D7's daily returns), the CAGR
      difference to the reference < +0.25 pp;
  F6  without calendar 2011 (both series), the CAGR difference to the reference < +0.25 pp;
  F7  list L (today's Communication Services; Technology with industry Electronic Gaming &
      Multimedia or Media & Entertainment; no label) holds more than 50% of sum c;
  F8  `summary.json` `tilt_path.f8.ok` is false.
A rule whose inputs were not given is reported as "未判" (not evaluated).

Usage (repository root):
  .venv/bin/python notebooks/d7_diagnostics.py --run D7-B01=<run dir> --reference R0e4=<run dir> \\
      [--extra D2-B01-elig4=<run dir>] [--spy-compare <summary.json> ...] \\
      [--robust-label D7-R01 --robust-label D7-R02] [--overfit-m <summary.json>] \\
      [--overfit-4c <summary.json>] [--end 2019-12-31] \\
      [--output data/runs/fundamental-loop/D7/diagnostics]
Prints markdown; writes `<output>/<UTC timestamp>/summary.json` and `report.md`.
Shared readers come from `notebooks/d2_diagnostics.py` (same directory).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import d2_diagnostics as d2

from finqc.features import pit
from finqc.features.fundamentals import FundamentalTable
from finqc.research.stats import cagr, cagr_difference_interval
from finqc.strategies import sector_tilt as st

LAST_ALLOWED = d2.LAST_ALLOWED
GuardError = d2.GuardError
THRESHOLD = 0.0025  # F1, F5, F6: +0.25 pp.
HALF = 0.5
TOP = 5
RANK_SEGMENTS = ((1, 50), (51, 100), (101, 200), (201, 300), (301, 500))
WATCH = ("GE.US", "BWA.US", "OKE.US", "FMC.US", "HEI.US", "J.US")
L_INDUSTRIES = ("Electronic Gaming & Multimedia", "Media & Entertainment")
G6_WINDOWS = {
    "2011": ("2011-01-01", "2011-12-31"),
    "oil 2014-06-01..2016-02-29": ("2014-06-01", "2016-02-29"),
    "2016": ("2016-01-01", "2016-12-31"),
}
HOLDS, FAILS, OPEN = "成立", "不成立", "未判"


# --- labels per rebalance ---------------------------------------------------------------------


def with_d7_columns(
    tilts: pd.DataFrame, labels: pd.DataFrame
) -> tuple[pd.DataFrame, bool]:
    """`tilts.csv` with rank, sector, industry and group; True if the file had D7's columns."""
    out = tilts.copy()
    native = {"rank", "group", "sector"} <= set(out.columns)
    if not native:
        caps = out["market_cap"].astype(float)
        order = out.assign(_cap=-caps).sort_values(["session", "_cap", "instrument_id"])
        out["rank"] = order.groupby("session").cumcount().add(1).reindex(out.index)
        out["sector"] = labels["sector"].reindex(out["instrument_id"]).to_numpy()
        out["group"] = [
            st.group_of(int(r), None if pd.isna(s) else str(s))
            for r, s in zip(out["rank"], out["sector"], strict=True)
        ]
    out["industry"] = labels["industry"].reindex(out["instrument_id"]).to_numpy()
    out["sector"] = out["sector"].where(out["sector"].notna(), None)
    return out, native


def rank_segment(rank: float) -> str:
    for lo, hi in RANK_SEGMENTS:
        if lo <= rank <= hi:
            return f"{lo}-{hi}"
    return "NA"


def m_bucket(group: str, m: float) -> str:
    if not str(group).startswith(st.SCORED):
        return "frozen"
    if m == 0:
        return "m=0"
    if m <= 1:
        return "m(0,1]"
    if m <= 3:
        return "m(1,3]"
    return "m(3,4]"


def per_rebalance(tilts: pd.DataFrame, column: str) -> pd.DataFrame:
    """Labels (rebalances x instruments) of one column of the extended `tilts.csv`."""
    frame = tilts.pivot(index="session", columns="instrument_id", values=column)
    return frame.astype(object).where(frame.notna(), "NA")


def in_list_l(sector: object, industry: object) -> bool:
    if sector is None or (isinstance(sector, float) and math.isnan(sector)):
        return True
    return sector == "Communication Services" or (
        sector == "Technology" and industry in L_INDUSTRIES
    )


# --- weights-only parts (G2, G3, G4) ----------------------------------------------------------


def leg_correlations(tilts: pd.DataFrame) -> dict[str, Any]:
    """G2: correlation of D7's target active weights with those under g only and v only."""
    if not {"g", "v", "z"} <= set(tilts.columns):
        return {"note": "tilts.csv has no g / v columns (not a D7 run): skipped"}
    rows = []
    scored = tilts[tilts["group"].astype(str).str.startswith(st.SCORED)]
    for _, d in scored.groupby("session"):
        act = {"z": d["weight"] - d["cap_weight"]}  # D7's own targets.
        for leg in ("g", "v"):  # Same rule, z replaced by one leg (pins not replayed).
            z = d[leg].astype(float).fillna(0.0)
            m = (1 + st.DEFAULT_K * z).clip(st.FLOOR, st.CEILING)
            size = d["market_cap"].astype(float) * m
            total = d["cap_weight"].groupby(d["group"]).transform("sum")
            w = total * size / size.groupby(d["group"]).transform("sum")
            act[leg] = w - d["cap_weight"]
        a = pd.DataFrame(act)
        rows.append(
            {"z_vs_g_only": a["z"].corr(a["g"]), "z_vs_v_only": a["z"].corr(a["v"])}
        )
    return {str(k): float(v) for k, v in pd.DataFrame(rows).mean().items()}


def size_and_segments(tilts: pd.DataFrame) -> dict[str, Any]:
    """G3: log-cap tilt of ranks 51-500 and mean target active weight per rank segment."""
    diffs, seg = [], []
    for _, d in tilts.groupby("session"):
        w0 = d["cap_weight"] / d["cap_weight"].sum()
        w = d["weight"] / d["weight"].sum()
        rest = d["rank"] > st.FROZEN_TOP
        lc = np.log(d["market_cap"].astype(float))
        diffs.append(
            float((w[rest] * lc[rest]).sum() / w[rest].sum())
            - float((w0[rest] * lc[rest]).sum() / w0[rest].sum())
        )
        seg.append((w - w0).groupby(d["rank"].map(rank_segment)).sum())
    return {
        "log_cap_51_500_minus_reference": float(np.mean(diffs)),
        "mean_target_active_by_rank_segment": {
            str(k): float(v) for k, v in pd.DataFrame(seg).mean().items()
        },
    }


def crossings(tilts: pd.DataFrame) -> dict[str, Any]:
    """G4: per rebalance, stocks crossing the top-50 line and the m = 0 line."""
    rank = tilts.pivot(index="session", columns="instrument_id", values="rank")
    top = (rank <= st.FROZEN_TOP).astype(float).where(rank.notna())
    zero = (
        (tilts["group"].astype(str).str.startswith(st.SCORED) & (tilts["m"] == 0))
        .astype(float)
        .groupby([tilts["session"], tilts["instrument_id"]])
        .first()
        .unstack()
    )

    def count(frame: pd.DataFrame) -> float:
        both = frame.notna() & frame.shift().notna()
        return float(((frame.diff() != 0) & both).sum(axis=1).iloc[1:].mean())

    return {"top50_crossings_per_rebalance": count(top),
            "m0_crossings_per_rebalance": count(zero)}  # fmt: skip


# --- returns-based parts ----------------------------------------------------------------------


def verdict(condition: bool | None) -> str:
    return OPEN if condition is None else (HOLDS if condition else FAILS)


def diagnose(
    tilted: d2.Run,
    reference: d2.Run,
    tilts: pd.DataFrame,
    labels: pd.DataFrame,
    window: pd.DatetimeIndex,
    spy: pd.Series,
    stock: pd.DataFrame,
    table: FundamentalTable,
    energy: pd.Series,
    market: pd.Series,
    names: pd.Series,
) -> dict[str, Any]:
    days = window[1:]
    columns = tilted.weights.columns.union(reference.weights.columns)
    wt = tilted.weights.reindex(index=window, columns=columns).fillna(0.0)
    wr = reference.weights.reindex(index=window, columns=columns).fillna(0.0)
    active = (wt - wr).shift(1).loc[days]
    rt = tilted.equity.loc[window].pct_change().loc[days]
    rr = reference.equity.loc[window].pct_change().loc[days]
    rs = spy.loc[days]
    r = stock.reindex(index=days, columns=columns).fillna(0.0)
    contrib = active * r.sub(rr, axis=0)
    per_stock = contrib.sum()
    total = float(per_stock.sum())
    residual = float((rt - rr).sum()) - total

    def lab(frame: pd.DataFrame) -> pd.DataFrame:
        return d2.labels_by_day(frame, window, days, columns)

    tilts = tilts.copy()
    tilts["segment"] = tilts["rank"].map(rank_segment)
    tilts["m_bucket"] = [
        m_bucket(g, m) for g, m in zip(tilts["group"], tilts["m"], strict=True)
    ]
    tilts["sector_label"] = tilts["sector"].fillna("<no label>")
    by_day = {
        "sector": lab(per_rebalance(tilts, "sector_label")),
        "rank_segment": lab(per_rebalance(tilts, "segment")),
        "m_bucket": lab(per_rebalance(tilts, "m_bucket")),
        "group": lab(per_rebalance(tilts, "group")),
    }
    tilted.tilts = (
        tilts  # `d2.rebalance_groups` reads the run's tilts (financial column).
    )
    extra = d2.rebalance_groups(tilted, table, stock, energy, market)
    by_day["assets_to_revenue"] = lab(extra["assets_to_revenue"])
    by_day["energy_like"] = lab(extra["energy_like"])
    groups = {k: d2.groups_table(active, contrib, v, total) for k, v in by_day.items()}

    top = per_stock.sort_values(ascending=False).head(TOP)
    top_share = d2.share(float(top.sum()), total)
    without_top = rt - contrib[top.index].sum(axis=1)

    in_l = pd.Series(
        [
            in_list_l(labels["sector"].get(i), labels["industry"].get(i))
            for i in columns
        ],
        index=columns,
    )
    l_contrib = float(per_stock[in_l].sum())

    # F1: mechanical part = sum_t n_t-1 r_ref,t compounded per trading day and annualized.
    net = active.sum(axis=1)
    mechanical = cagr((net * rr).to_numpy())
    excess_here = cagr(rt.to_numpy()) - cagr(rr.to_numpy())
    interval = cagr_difference_interval(
        rt.to_numpy(), rr.to_numpy(), replications=2000, confidence=0.90, seed=d2.SEED
    )
    # F5, F6
    f5 = cagr(without_top.to_numpy()) - cagr(rr.to_numpy())
    keep = pd.DatetimeIndex(days).year != 2011
    f6 = cagr(rt[keep].to_numpy()) - cagr(rr[keep].to_numpy())

    # F4 shares
    candidates: dict[str, float | None] = {"top5": top_share}
    for name, g in groups["sector"].items():
        candidates[f"sector {name}"] = g["share"]
    for key in ("51-100", "301-500"):
        candidates[f"rank {key}"] = groups["rank_segment"].get(key, {}).get("share")
    candidates["m=0"] = groups["m_bucket"].get("m=0", {}).get("share")
    candidates["m>3"] = groups["m_bucket"].get("m(3,4]", {}).get("share")
    for name, g in groups["assets_to_revenue"].items():
        candidates[f"assets/revenue {name}"] = g["share"]
    candidates["energy_like"] = (
        groups["energy_like"].get("energy_like", {}).get("share")
    )
    over = {k: v for k, v in candidates.items() if v is not None and v > HALF}

    # G5
    sym_to_id = {
        s: i
        for i, s in names.items()
        if i in set(columns) | set(tilts["instrument_id"])
    }
    watch: dict[str, Any] = {}
    for symbol in WATCH:
        iid = sym_to_id.get(symbol)
        if iid is None:
            watch[symbol] = None
            continue
        t = tilts[tilts["instrument_id"] == iid].sort_values("session")
        out_top = t[t["rank"] > st.FROZEN_TOP]
        watch[symbol] = {
            "rebalances": len(t),
            "first_outside_top50": None
            if out_top.empty
            else str(out_top["session"].iloc[0].date()),
            "rebalances_outside_top50": len(out_top),
            "mean_rank_outside_top50": float(out_top["rank"].mean())
            if len(out_top)
            else None,
            "mean_target_active_outside_top50": float(
                (out_top["weight"] - out_top["cap_weight"]).mean()
            )
            if len(out_top)
            else None,
            "min_target_active": float((t["weight"] - t["cap_weight"]).min())
            if len(t)
            else None,
            "max_target_active": float((t["weight"] - t["cap_weight"]).max())
            if len(t)
            else None,
            "m_range": [float(out_top["m"].min()), float(out_top["m"].max())]
            if len(out_top)
            else None,
            "contribution": float(per_stock.get(iid, 0.0)),
        }
    unlabeled = groups["group"].get(st.UNLABELED, {})

    # G6
    log_excess = pd.Series(
        np.log1p(rt.to_numpy()) - np.log1p(rr.to_numpy()), index=days
    )
    whole = float(log_excess.sum())
    g6 = {
        k: {"log_excess": float(log_excess.loc[a:b].sum()),
            "share": d2.share(float(log_excess.loc[a:b].sum()), whole) if whole > 0 else None}
        for k, (a, b) in G6_WINDOWS.items()
    }  # fmt: skip

    return {
        "versus_reference": {
            "cagr_difference": excess_here,
            "interval_90": [interval.lower, interval.upper],
            "cagr_difference_spy": cagr(rt.to_numpy()) - cagr(rs.to_numpy()),
        },
        "mean_net_active_weight": float(net.mean()),
        "mechanical_part": mechanical,
        "G1": {
            "contribution_total": total,
            "residual": residual,
            "top5": [
                {
                    "instrument_id": i,
                    "symbol": names.get(i, i),
                    "contribution": float(v),
                }
                for i, v in top.items()
            ],
            "top5_share": top_share,
            "by_sector": groups["sector"],
            "by_rank_segment": groups["rank_segment"],
            "by_m_bucket": groups["m_bucket"],
        },
        "G5": {
            "watch": watch,
            "unlabeled_group": unlabeled,
            "list_L_contribution": l_contrib,
            "list_L_share": d2.share(l_contrib, total),
        },
        "G6": g6,
        "F4_groups": {
            "assets_to_revenue": groups["assets_to_revenue"],
            "energy_like": groups["energy_like"],
            "shares": candidates,
            "over_half": over,
        },
        "F5_cagr_difference_without_top5": f5,
        "F6_cagr_difference_without_2011": f6,
        "excess_here": excess_here,
    }


# --- external summaries (F1 point estimate, F2, F3, G7 DCA, G8) -------------------------------


def series_of(spy_compares: list[dict[str, Any]], label: str) -> dict[str, Any] | None:
    for s in spy_compares:
        if label in s.get("series", {}):
            return dict(s["series"][label])
    return None


def gate1(entry: dict[str, Any] | None) -> bool | None:
    if entry is None or "versus_spy" not in entry:
        return None
    g = entry["versus_spy"]["gates"]
    return bool(
        g["gate1_cagr_difference_positive"] and g["gate1_interval_lower_above_-1pp"]
    )


def rules(
    run_label: str,
    ref_label: str,
    d: dict[str, Any],
    summary: dict[str, Any],
    spy_compares: list[dict[str, Any]],
    robust: list[str],
    overfit_m: dict[str, Any] | None,
    run_dir_name: str,
) -> dict[str, Any]:
    main = series_of(spy_compares, run_label)
    ref = series_of(spy_compares, ref_label)
    if main is not None and ref is not None:
        excess, source = (
            main["lump_sum"]["cagr"] - ref["lump_sum"]["cagr"],
            "spy_compare",
        )
    else:
        excess, source = d["excess_here"], "this window"
    f1 = excess - d["mechanical_part"]
    out: dict[str, Any] = {
        "F1": {"excess": excess, "excess_source": source, "mechanical": d["mechanical_part"],
               "value": f1, "verdict": verdict(f1 < THRESHOLD)},
    }  # fmt: skip
    if main is not None and "versus_spy" in main:
        ex_top = main["versus_spy"]["cagr_difference_without_top_year"]
        out["F2"] = {"value": ex_top, "verdict": verdict(ex_top <= 0)}
    else:
        out["F2"] = {
            "verdict": OPEN,
            "note": "needs --spy-compare with the run's label",
        }
    gates: dict[str, bool | None] = {}
    if main is not None and "versus_spy" in main:
        g = main["versus_spy"]["gates"]
        gates["1"] = gate1(main)
        gates["2"] = bool(
            g["gate2_segments_at_least_-1pp"] and g["gate2_positive_without_top_year"]
        )
        gates["3"] = bool(g["gate3_drawdown_within_reference_plus_5pp"])
    if overfit_m is not None:
        sharpes = overfit_m.get("trial_sharpes_annual", {})
        best = max(sharpes, key=lambda k: sharpes[k]) if sharpes else None
        dsr = overfit_m.get("pooled_dsr")
        pbo = overfit_m.get("pbo", {}).get("pbo")
        gates["4"] = bool(
            dsr is not None
            and dsr >= 0.95
            and pbo is not None
            and pbo <= 0.5
            and best == overfit_m.get("selected") == run_dir_name
        )
        out["gate4"] = {"pooled_dsr": dsr, "pbo_M": pbo, "best_in_M": best,
                        "selected": overfit_m.get("selected")}  # fmt: skip
    for k, label in zip(("5", "6"), robust, strict=False):
        gates[k] = gate1(series_of(spy_compares, label))
    known = [gates.get(k) for k in ("1", "2", "3", "4", "5", "6")]
    if any(v is False for v in known):
        f3: bool | None = True
    elif all(v is True for v in known):
        f3 = False
    else:
        f3 = None
    out["F3"] = {"gates": gates, "verdict": verdict(f3)}
    total = d["G1"]["contribution_total"]
    over = d["F4_groups"]["over_half"] if total > 0 else {}
    out["F4"] = {"contribution_total": total, "over_half": over,
                 "verdict": verdict(total > 0 and bool(over))}  # fmt: skip
    out["F5"] = {"value": d["F5_cagr_difference_without_top5"],
                 "verdict": verdict(d["F5_cagr_difference_without_top5"] < THRESHOLD)}  # fmt: skip
    out["F6"] = {"value": d["F6_cagr_difference_without_2011"],
                 "verdict": verdict(d["F6_cagr_difference_without_2011"] < THRESHOLD)}  # fmt: skip
    l_share = d["G5"]["list_L_share"]
    out["F7"] = {"share": l_share,
                 "verdict": verdict(total > 0 and l_share is not None and l_share > HALF)}  # fmt: skip
    f8 = summary.get("tilt_path", {}).get("f8")
    out["F8"] = (
        {"f8": f8, "verdict": verdict(not f8.get("ok"))}
        if isinstance(f8, dict)
        else {
            "verdict": OPEN,
            "note": "summary.json has no tilt_path.f8 (not a D7 run)",
        }
    )
    holds = [
        k
        for k in ("F1", "F2", "F3", "F4", "F5", "F6", "F7")
        if out[k]["verdict"] == HOLDS
    ]
    out["conclusion"] = (
        "F8 holds: implementation bug, fix and recheck" if out["F8"]["verdict"] == HOLDS
        else f"未通过，关闭 ({', '.join(holds)})" if holds
        else "F1-F7 none holds" if all(out[k]["verdict"] == FAILS for k in
                                       ("F1", "F2", "F3", "F4", "F5", "F6", "F7"))
        else "open: some rules not evaluated"
    )  # fmt: skip
    return out


# --- output -----------------------------------------------------------------------------------


def _pp(value: float | None) -> str:
    return "—" if value is None or not math.isfinite(value) else f"{value * 100:+.2f}"


def _pct(value: float | None) -> str:
    return "—" if value is None or not math.isfinite(value) else f"{value * 100:.1f}%"


def markdown(s: dict[str, Any]) -> str:
    d, f = s["diagnostics"], s["rules"]
    v = d["versus_reference"]
    lines = [
        (
            f"Window {s['window'][0]}..{s['window'][1]} ({s['sessions']} sessions); "
            f"run {s['run']}; reference {s['reference']}. Contributions in pp (sums of daily "
            "c_it)."
        ),
        "",
        (
            f"vs reference {_pp(v['cagr_difference'])} pp [{_pp(v['interval_90'][0])}, "
            f"{_pp(v['interval_90'][1])}]; vs SPY {_pp(v['cagr_difference_spy'])}; mean net "
            f"active weight {_pp(d['mean_net_active_weight'])} pp; mechanical part "
            f"{_pp(d['mechanical_part'])}."
        ),
        "",
        "| rule | value | verdict |",
        "|---|---|---|",
    ]
    show = {
        "F1": lambda x: f"excess {_pp(x['excess'])} ({x['excess_source']}) − mechanical "
        f"{_pp(x['mechanical'])} = {_pp(x['value'])} (< +0.25 holds)",
        "F2": lambda x: f"without top year vs SPY {_pp(x.get('value'))}",
        "F3": lambda x: "gates " + ", ".join(f"{k}:{"?" if b is None else "pass" if b else "fail"}"
                                            for k, b in x["gates"].items()),
        "F4": lambda x: f"sum c {_pp(x['contribution_total'])}; over 50%: "
        + (", ".join(f"{k} {_pct(p)}" for k, p in x["over_half"].items()) or "none"),
        "F5": lambda x: f"without top 5 vs ref {_pp(x['value'])}",
        "F6": lambda x: f"without 2011 vs ref {_pp(x['value'])}",
        "F7": lambda x: f"list L share {_pct(x['share'])}",
        "F8": lambda x: json.dumps(x.get("f8")) if x.get("f8") else x.get("note", ""),
    }  # fmt: skip
    for k, fn in show.items():
        lines.append(f"| {k} | {fn(f[k])} | {f[k]['verdict']} |")
    lines += ["", f"**Conclusion**: {f['conclusion']}", ""]
    g1 = d["G1"]
    lines.append(
        f"G1: sum c {_pp(g1['contribution_total'])}, residual {_pp(g1['residual'])}; top 5 "
        + ", ".join(f"{x['symbol']} {_pp(x['contribution'])}" for x in g1["top5"])
        + f" (share {_pct(g1['top5_share'])})"
    )
    for key in ("by_sector", "by_rank_segment", "by_m_bucket"):
        lines += [
            "",
            f"| G1 {key} | mean active (pp) | sum c (pp) | share |",
            "|---|---:|---:|---:|",
        ]
        for name, g in g1[key].items():
            lines.append(f"| {name} | {_pp(g['mean_active_weight'])} | {_pp(g['contribution'])} "
                         f"| {_pct(g['share'])} |")  # fmt: skip
    for key in ("assets_to_revenue", "energy_like"):
        lines += [
            "",
            f"| F4 {key} | mean active (pp) | sum c (pp) | share |",
            "|---|---:|---:|---:|",
        ]
        for name, g in d["F4_groups"][key].items():
            lines.append(f"| {name} | {_pp(g['mean_active_weight'])} | {_pp(g['contribution'])} "
                         f"| {_pct(g['share'])} |")  # fmt: skip
    lines += ["", f"G2: {json.dumps(s['G2'])}", f"G3: {json.dumps(s['G3'])}",
              f"G4: {json.dumps(s['G4'])}", f"G5: {json.dumps(d['G5'], default=str)}",
              f"G6: {json.dumps(d['G6'])}", f"G8: {json.dumps(s['G8'])}", "",
              ("| G7 run | CAGR | turnover | holdings | top-10 | TE SPY | beta SPY | TE ref | "
               "beta ref | realized share | taxed CAGR | DCA XIRR |"),
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]  # fmt: skip
    for label, r in s["G7"].items():
        ref = r.get("versus_reference", {})
        t = r["annual_turnover"]
        lines.append(
            f"| {label} | {_pct(r['cagr'])} | {'—' if t is None else f'{t:.2f}'} | "
            f"{r['mean_holdings']:.0f} | {_pct(r['mean_top10_weight'])} | "
            f"{_pct(r['versus_spy']['tracking_error'])} | {r['versus_spy']['beta']:.3f} | "
            f"{_pct(ref.get('tracking_error'))} | {ref.get('beta', float('nan')):.3f} | "
            f"{_pct(r['realized_gain_share'])} | {_pct(r['taxed_cagr'])} | {_pct(r.get('dca_xirr'))} |"
        )
    return "\n".join(lines)


# --- main -------------------------------------------------------------------------------------


def load_json(path: Path | None) -> dict[str, Any] | None:
    return None if path is None else dict(json.loads(path.read_text()))


def build(args: argparse.Namespace) -> dict[str, Any]:
    if args.end > LAST_ALLOWED:
        raise GuardError(
            "--end after 2019-12-31: D7 diagnostics stay in the research segment"
        )
    if args.start >= args.end:
        raise GuardError("--start must be before --end")
    run_label, run_path = args.run
    ref_label, ref_path = args.reference
    snapshot, snapshot_id = d2.snapshot_of(ref_path)
    for _, path in [args.run, *args.extra]:
        if d2.snapshot_of(path)[1] != snapshot_id:
            raise GuardError(f"{path}: not on the reference's snapshot")
    spy_compares = [load_json(p) or {} for p in args.spy_compare]
    for sc in spy_compares:
        if sc.get("window", ["", "9999"])[1] > str(LAST_ALLOWED.date()):
            raise GuardError("a --spy-compare summary reaches past 2019-12-31")
    overfit_m, overfit_4c = load_json(args.overfit_m), load_json(args.overfit_4c)
    for o in (overfit_m, overfit_4c):
        if o is not None and o.get("window", ["", "9999"])[1] > str(
            LAST_ALLOWED.date()
        ):
            raise GuardError("an --overfit summary reaches past 2019-12-31")
    reference = d2.Run(ref_label, ref_path, args.end)
    tilted = d2.Run(run_label, run_path, args.end)
    extras = [d2.Run(label, path, args.end) for label, path in args.extra]
    if tilted.tilts is None:
        raise GuardError(f"{run_path}: no tilts.csv")
    labels = pit.us_sector_labels()
    tilts, native = with_d7_columns(tilted.tilts, labels)
    spy = d2.adjusted_closes(args.clean, "SPY.US", args.start, args.end)
    common = reference.equity.index.intersection(tilted.equity.index)
    for e in extras:
        common = common.intersection(e.equity.index)
    window = common.intersection(spy.index)
    window = window[(window >= args.start) & (window <= args.end)]
    if len(window) < 30:
        raise GuardError("fewer than 30 common sessions in the window")
    spy_returns = spy.pct_change()
    lookback = args.start - pd.Timedelta(days=400)
    xle = d2.adjusted_closes(
        args.clean, d2.ENERGY_PROXY, lookback, args.end
    ).pct_change()
    spy_long = d2.adjusted_closes(args.clean, "SPY.US", lookback, args.end).pct_change()
    instruments = sorted(
        set(reference.weights.columns) | set(tilted.weights.columns)
        | set(tilts["instrument_id"])
    )  # fmt: skip
    stock = d2.stock_returns(snapshot, instruments, args.end)
    names = d2.symbols(args.clean)
    params = tilted.summary.get("params", {})
    vintage = params.get("fundamentals_vintage")
    cutoff = (
        datetime.strptime(vintage.removesuffix(".parquet"), "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        if vintage else None
    )  # fmt: skip
    table = FundamentalTable(
        pit.fundamentals("us", vintage=cutoff,
                         availability=params.get("fundamentals_availability", pit.VENDOR))
    )  # fmt: skip
    in_window = tilts[tilts["session"] >= window[0]]
    d = diagnose(tilted, reference, tilts, labels, window, spy_returns, stock, table, xle,
                 spy_long, names)  # fmt: skip
    g7 = {r.label: d2.report(r, window, spy_returns, None if r is reference else reference)
          for r in (tilted, reference, *extras)}  # fmt: skip
    for label, r in g7.items():
        entry = series_of(spy_compares, label)
        r["dca_xirr"] = None if entry is None else entry["dca"]["xirr"]
    turnover = g7[run_label]["annual_turnover"], g7[ref_label]["annual_turnover"]
    g4 = crossings(in_window)
    g4["turnover_minus_reference"] = (
        None if None in turnover else float(turnover[0]) - float(turnover[1])  # type: ignore[arg-type]
    )
    g8 = (
        {"pbo": overfit_4c.get("pbo"), "runs": overfit_4c.get("runs")}
        if overfit_4c is not None else {"note": "needs --overfit-4c"}
    )  # fmt: skip
    return {
        "tool": "notebooks/d7_diagnostics.py",
        "created_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "window": [str(window[0].date()), str(window[-1].date())],
        "sessions": len(window),
        "snapshot": str(snapshot),
        "snapshot_id": snapshot_id,
        "run": f"{run_label}={run_path}",
        "reference": f"{ref_label}={ref_path}",
        "extra": {r.label: str(r.path) for r in extras},
        "tilts_format": "D7"
        if native
        else "derived (no D7 columns: rank from market_cap, group from today's labels)",
        "sector_labels_sha256": labels.attrs["sha256"],
        "fundamentals": {"vintage": table.vintage, "availability": table.availability},
        "inputs": {
            "spy_compare": [str(p) for p in args.spy_compare],
            "overfit_m": str(args.overfit_m),
            "overfit_4c": str(args.overfit_4c),
            "robust_labels": args.robust_label,
        },
        "rules": rules(
            run_label,
            ref_label,
            d,
            tilted.summary,
            spy_compares,
            args.robust_label,
            overfit_m,
            run_path.name,
        ),
        "diagnostics": d,
        "G2": leg_correlations(in_window),
        "G3": size_and_segments(in_window),
        "G4": g4,
        "G7": g7,
        "G8": g8,
    }


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", type=d2.parse_run, required=True)
    parser.add_argument("--reference", type=d2.parse_run, required=True)
    parser.add_argument("--extra", type=d2.parse_run, action="append", default=[])
    parser.add_argument("--spy-compare", type=Path, action="append", default=[])
    parser.add_argument("--robust-label", action="append", default=[],
                        help="spy_compare labels for gates 5 and 6, in that order")  # fmt: skip
    parser.add_argument("--overfit-m", type=Path)
    parser.add_argument("--overfit-4c", type=Path)
    parser.add_argument(
        "--start", type=pd.Timestamp, default=pd.Timestamp("2011-01-07")
    )
    parser.add_argument("--end", type=pd.Timestamp, default=LAST_ALLOWED)
    parser.add_argument("--clean", type=Path, default=Path("data/market/us/clean"))
    parser.add_argument(
        "--output", type=Path, default=Path("data/runs/fundamental-loop/D7/diagnostics")
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    try:
        summary = build(args)
    except GuardError as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    text = markdown(summary)
    print(text)
    out = args.output / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    out.mkdir(parents=True, exist_ok=False)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    (out / "report.md").write_text(text + "\n")
    print(f"\n-> {out / 'summary.json'}")
    return 0


if __name__ == "__main__":
    np.seterr(all="ignore")
    sys.exit(main())
