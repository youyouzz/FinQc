"""D1 co-movement test for every block of the macro position map (pillar or checklist).

    .venv/bin/python -W ignore notebooks/macro_position_coherence.py [--asof 2026-12-10]
        [--regions us,cnhk,intl] [--starts 1990-01-01,2012-01-01]

The rule is the one written before the China / Hong Kong probe looked at data
(docs/macro-position/cnhk_probe.md §0.4 D1, implemented in `macro_position_cnhk_probe.py`):
the scored members of a block (direction ≠ 0, not grade C) are oriented by their direction;
on month ends from `start`, the pairwise Spearman correlations of their 3-month changes are
averaged (signed). A block is a pillar when that mean is ≥ 0.25 and the first eigenvalue's
share of the complete-case correlation matrix beats the 95th percentile of 500 independent
circular shifts of the columns; one of the two → weak pillar; neither → checklist. The mean of
oriented levels is printed for reference only (persistence inflates it).

`verdict_signed` adds one condition found missing on 2026-12-10: the eigenvalue test counts only
when all members load on the first component with the same sign (a pair moving strongly against
each other, such as 2Y − policy rate and the inverted 10Y − policy rate curve, otherwise passes
it). See docs/macro-position/intl.md §3.1.

Reads the stored data through the report (point in time as of `--asof`); computes nothing that
is not already in the report's month-end histories.
"""

from __future__ import annotations

import argparse
import math

import numpy as np
import pandas as pd

from finqc.research import macro_position as report

SEED = 20261210
SHIFTS = 500


def block_stats(history: pd.DataFrame, rng: np.random.Generator) -> dict[str, float | int | str]:
    """D1 statistics of one block (columns = oriented month-end histories)."""
    out: dict[str, float | int | str] = {"k": history.shape[1]}
    changes = history.diff(3)
    for tag, frame in (("chg3m", changes), ("level", history)):
        c = frame.rank().corr(min_periods=24).to_numpy()
        off = c[~np.eye(len(c), dtype=bool)]
        out[f"{tag}_signed"] = float(np.nanmean(off)) if off.size else float("nan")
    complete = changes.dropna()
    out["n"] = len(complete)
    out["start"] = complete.index[0].date().isoformat() if len(complete) else "-"
    share = null95 = float("nan")
    if len(complete) >= 36 and complete.shape[1] >= 2:
        z = ((complete - complete.mean()) / complete.std()).to_numpy()
        values, vectors = np.linalg.eigh(np.corrcoef(z.T))
        share = float(values[-1] / z.shape[1])
        loading = vectors[:, -1]
        out["pc1_same_sign"] = bool((loading > 0).all() or (loading < 0).all())
        null = [
            np.linalg.eigvalsh(np.corrcoef(np.column_stack(
                [np.roll(z[:, j], rng.integers(len(z))) for j in range(z.shape[1])]).T))[-1]
            / z.shape[1]
            for _ in range(SHIFTS)
        ]
        null95 = float(np.quantile(null, 0.95))
    out["pc1_share"], out["pc1_null95"] = share, null95
    out["se_corr"] = 1 / math.sqrt(len(complete) / 3) if len(complete) else float("nan")
    ok1 = out["chg3m_signed"] >= 0.25  # type: ignore[operator]
    ok2 = share > null95
    out["verdict"] = "支柱" if ok1 and ok2 else ("弱支柱" if ok1 or ok2 else "清单")
    # The eigenvalue test is blind to sign: two members moving strongly against each other
    # also give a large first eigenvalue. Counted only when every member loads on the first
    # component with the same sign (added 2026-12-10, after the D1 rule was written).
    ok2s = ok2 and bool(out.get("pc1_same_sign", False))
    out["verdict_signed"] = "支柱" if ok1 and ok2s else ("弱支柱" if ok1 or ok2s else "清单")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--asof", default=pd.Timestamp.today().date().isoformat())
    parser.add_argument("--regions", default=",".join(report.DEFAULT_REGIONS))
    parser.add_argument("--starts", default="1990-01-01,2012-01-01")
    args = parser.parse_args()
    rep = report.build(args.asof, [r for r in args.regions.split(",") if r])
    fs = report.merge([report.region(r) for r in rep.regions])
    rows = []
    for start in args.starts.split(","):
        rng = np.random.default_rng(SEED)
        for code, pillar in fs.pillars.items():
            if pillar.kind == "evidence":
                continue
            members = [
                r for r in rep.readings.values()
                if r.factor.pillar == code and r.factor.direction != 0 and r.grade != "C"
                and not r.missing
            ]
            if len(members) < 2:
                rows.append({"start_from": start, "block": code, "kind": pillar.kind,
                             "k": len(members), "verdict": "（成员 < 2）"})
                continue
            history = pd.concat(
                {r.factor.id: r.history * r.factor.direction for r in members}, axis=1, sort=True
            )
            history = history[history.index.is_month_end][start:]
            rows.append({"start_from": start, "block": code, "kind": pillar.kind,
                         **block_stats(history, rng)})
    table = pd.DataFrame(rows).drop(columns=["se_corr"])
    with pd.option_context("display.width", 220, "display.max_columns", 20):
        print(table.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
