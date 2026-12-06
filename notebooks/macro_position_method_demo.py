"""Descriptive demo for docs/macro-position/methodology.md (exploratory, not preregistered).

1. Same current value, different windows -> different percentiles.
2. Mahalanobis "unusualness" of the whole US state vector, expanding mean/cov.
3. Nearest-neighbour analogs: Euclidean vs Mahalanobis, leave-one-variable-out,
   exclusion of the last 36 months, clustering into episodes, forward 12m outcomes.

Monthly data, CURRENT FRED vintages (CPI / UNRATE are revised: real-time values differ).
Usage: python methodology_demo.py <tips_cache_dir> <macropos_dl_dir>
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

TIPS = Path(sys.argv[1])
DL = Path(sys.argv[2])


def fred(name: str, folder: Path) -> pd.Series:
    df = pd.read_csv(folder / f"{name}.csv")
    s = pd.to_numeric(df.iloc[:, 1], errors="coerce")
    s.index = pd.to_datetime(df.iloc[:, 0])
    return s.dropna()


def monthly(s: pd.Series) -> pd.Series:
    out = s.resample("MS").mean()
    return out.dropna()


def yoy_by_date(s: pd.Series) -> pd.Series:
    """12-month % change aligned by date, not by row (FRED lacks CPI 2025-10)."""
    lag = s.copy()
    lag.index = lag.index + pd.DateOffset(years=1)
    return (s / lag.reindex(s.index) - 1).dropna() * 100


def chg_by_date(s: pd.Series, years: int = 1) -> pd.Series:
    lag = s.copy()
    lag.index = lag.index + pd.DateOffset(years=years)
    return (s - lag.reindex(s.index)).dropna()


ff = fred("FEDFUNDS", TIPS / "fred")
gs10 = fred("GS10", TIPS / "fred")
un = fred("UNRATE", TIPS / "fred")
cpi = fred("CPIAUCSL", TIPS / "fred")
exp10 = fred("EXPINF10YR", TIPS / "fred")
baa = monthly(fred("BAA10Y", DL / "fred"))
dfii = monthly(fred("DFII10", TIPS / "fred"))

sh = pd.read_csv(TIPS / "shiller" / "ie_data.csv")
sh = sh[pd.to_numeric(sh["Date"], errors="coerce").notna()]
d = sh["Date"].astype(float)
yr = d.astype(int)
mo = ((d - yr) * 100).round().astype(int)
spx_sh = pd.Series(
    sh["P"].astype(float).to_numpy(),
    index=pd.to_datetime(dict(year=yr, month=mo, day=1)),
)
spx_fred = monthly(fred("SP500", TIPS / "fred"))
spx = pd.concat([spx_sh[spx_sh.index < "2023-10-01"], spx_fred[spx_fred.index >= "2023-10-01"]])

cpi_yoy = yoy_by_date(cpi)
real10 = (gs10 - exp10).dropna()

# ---------------------------------------------------------------- 1. windows
print("=== 1. Percentile of the latest value under different windows (share of history below) ===")


def pct(s: pd.Series, start: str | None) -> tuple[float, int]:
    h = s if start is None else s[s.index >= start]
    v = h.iloc[-1]
    hist = h.iloc[:-1]
    return float((hist < v).mean() * 100), len(hist)


series = {
    "FEDFUNDS": ff,
    "GS10": gs10,
    "real10 (GS10-Cleveland EXPINF10YR)": real10,
    "DFII10 (monthly)": dfii,
    "CPI yoy": cpi_yoy,
    "UNRATE": un,
    "BAA10Y (monthly)": baa,
}
for name, s in series.items():
    row = [f"{name:38s} last={s.index[-1]:%Y-%m} value={s.iloc[-1]:.2f}"]
    for start, lab in [(None, "full"), ("1990-01-01", "1990+"), ("2006-01-01", "20y"), ("2016-01-01", "10y")]:
        p, n = pct(s, start)
        row.append(f"{lab}:P{p:.0f}(n={n},since {s[s.index >= (start or '1800')].index[0]:%Y})")
    print("  ".join(row))

# ---------------------------------------------------------------- state vector
state = pd.concat(
    {
        "ff": ff,
        "ff_12m": chg_by_date(ff),
        "slope": (gs10 - ff),
        "cpi_yoy": cpi_yoy,
        "un_12m": chg_by_date(un),
        "spx_12m": np.log(spx).pipe(lambda x: chg_by_date(x)) * 100,
    },
    axis=1,
).dropna()
state = state[state.index >= "1962-01-01"]
print(f"\nstate vector: {state.index[0]:%Y-%m}..{state.index[-1]:%Y-%m}, n={len(state)}")
print("latest:", state.iloc[-1].round(2).to_dict())

# ---------------------------------------------------------------- 2. Mahalanobis unusualness
print("\n=== 2. Mahalanobis unusualness (expanding mean/cov, min 120 months) ===")
X = state.to_numpy()
d2 = np.full(len(X), np.nan)
for t in range(120, len(X)):
    h = X[:t]
    mu = h.mean(0)
    cov = np.cov(h, rowvar=False)
    inv = np.linalg.pinv(cov)
    z = X[t] - mu
    d2[t] = z @ inv @ z
d2s = pd.Series(d2, index=state.index).dropna()
cur = d2s.iloc[-1]
exp_pct = float((d2s.iloc[:-1] < cur).mean() * 100)
print(f"current D2={cur:.1f} (chi2_6 median≈5.35, 95%≈12.6); share of past months below: {exp_pct:.0f}%")
# contributions: z_i * (inv z)_i on the last expanding fit
h = X[:-1]
mu, inv = h.mean(0), np.linalg.pinv(np.cov(h, rowvar=False))
z = X[-1] - mu
contrib = z * (inv @ z)
print("contribution to D2 by variable:", dict(zip(state.columns, contrib.round(2))))
print("standardized z (vs full history):", dict(zip(state.columns, (z / h.std(0)).round(2))))
top = d2s.sort_values(ascending=False).head(10)
print("most unusual months:", ", ".join(f"{i:%Y-%m}({v:.0f})" for i, v in top.items()))
print("D2 percentile by year-end of a few dates:",
      {k: round(float((d2s[:k].iloc[:-1] < d2s[:k].iloc[-1]).mean() * 100)) for k in ["2008-11", "2020-04", "2022-10", "2026-10"]})

# ---------------------------------------------------------------- 3. analogs
print("\n=== 3. Nearest-neighbour analogs (exclude last 36 months; top 5% of eligible months) ===")
fwd = pd.concat(
    {
        "spx_fwd12": (np.log(spx).shift(-12, freq="MS") - np.log(spx)).reindex(state.index) * 100,
        "ff_fwd12": (ff.shift(-12, freq="MS") - ff).reindex(state.index),
        "un_fwd12": (un.shift(-12, freq="MS") - un).reindex(state.index),
    },
    axis=1,
)
Z = (state - state.mean()) / state.std()
eligible = Z.index[:-37]  # exclude current month and the 36 before it


def neighbours(cols: list[str], metric: str, frac: float = 0.05) -> pd.Series:
    A = Z.loc[eligible, cols].to_numpy()
    q = Z[cols].iloc[-1].to_numpy()
    if metric == "euclid":
        dist = np.sqrt(((A - q) ** 2).sum(1))
    else:
        inv = np.linalg.pinv(np.cov(Z[cols].to_numpy(), rowvar=False))
        diff = A - q
        dist = np.sqrt(np.einsum("ij,jk,ik->i", diff, inv, diff))
    s = pd.Series(dist, index=eligible).sort_values()
    return s.head(max(1, int(round(frac * len(s)))))


def episodes(idx: pd.Index, gap: int = 6) -> list[list[pd.Timestamp]]:
    out: list[list[pd.Timestamp]] = []
    for t in sorted(idx):
        if out and (t.year - out[-1][-1].year) * 12 + t.month - out[-1][-1].month <= gap:
            out[-1].append(t)
        else:
            out.append([t])
    return out


cols = list(state.columns)
base = {}
for metric in ("euclid", "mahal"):
    nb = neighbours(cols, metric)
    base[metric] = set(nb.index)
    eps = episodes(nb.index)
    print(f"\n[{metric}] {len(nb)} months -> {len(eps)} episodes:")
    for e in eps:
        o = fwd.loc[e].median()
        print(f"  {e[0]:%Y-%m}..{e[-1]:%Y-%m} ({len(e):2d}m)  fwd12 med: spx {o.spx_fwd12:+.1f}%  ff {o.ff_fwd12:+.2f}  un {o.un_fwd12:+.2f}")
    # episode-level outcomes (each episode one vote)
    ep_med = pd.DataFrame([fwd.loc[e].median() for e in eps])
    print("  episode-level fwd12 spx: min %.1f median %.1f max %.1f | unconditional median %.1f, IQR [%.1f, %.1f]" % (
        ep_med.spx_fwd12.min(), ep_med.spx_fwd12.median(), ep_med.spx_fwd12.max(),
        fwd.spx_fwd12.median(), fwd.spx_fwd12.quantile(.25), fwd.spx_fwd12.quantile(.75)))
    print("  episode-level fwd12 ff : min %.2f median %.2f max %.2f | unconditional median %.2f" % (
        ep_med.ff_fwd12.min(), ep_med.ff_fwd12.median(), ep_med.ff_fwd12.max(), fwd.ff_fwd12.median()))
    print("  episode-level fwd12 un : min %.2f median %.2f max %.2f | unconditional median %.2f" % (
        ep_med.un_fwd12.min(), ep_med.un_fwd12.median(), ep_med.un_fwd12.max(), fwd.un_fwd12.median()))


def jacc(a: set, b: set) -> float:
    return len(a & b) / len(a | b)


print(f"\nJaccard(euclid, mahal) month sets: {jacc(base['euclid'], base['mahal']):.2f}")
print("leave-one-variable-out (euclid): Jaccard with full set, and episode starts")
for c in cols:
    nb = neighbours([x for x in cols if x != c], "euclid")
    eps = episodes(nb.index)
    print(f"  drop {c:8s}: J={jacc(base['euclid'], set(nb.index)):.2f}  episodes: {', '.join(f'{e[0]:%Y-%m}' for e in eps)}")

# sensitivity to exclusion window
for excl in (0, 12, 36, 60):
    elig = Z.index[: len(Z) - 1 - excl]
    A = Z.loc[elig].to_numpy()
    q = Z.iloc[-1].to_numpy()
    s = pd.Series(np.sqrt(((A - q) ** 2).sum(1)), index=elig).sort_values()
    nb = s.head(int(round(0.05 * len(s))))
    share_recent = (nb.index >= "2021-01-01").mean()
    print(f"exclude last {excl:2d}m: {len(episodes(nb.index))} episodes, share of picks after 2021: {share_recent:.0%}")

# ---------------------------------------------------------------- 4. base rates and a second vector
print("\n=== 4. Base rates and a market-price state vector ===")
print(f"base rate ff_fwd12 > 0: {(fwd.ff_fwd12.dropna() > 0).mean():.0%}; spx_fwd12 < 0: {(fwd.spx_fwd12.dropna() < 0).mean():.0%}")
mkt = pd.concat(
    {
        "real10": real10,
        "real10_12m": chg_by_date(real10),
        "baa10y": baa,
        "slope": (gs10 - ff),
        "cpi_yoy": cpi_yoy,
        "spx_12m": np.log(spx).pipe(lambda x: chg_by_date(x)) * 100,
    },
    axis=1,
    sort=True,
).dropna()
print(f"vector B: {mkt.index[0]:%Y-%m}..{mkt.index[-1]:%Y-%m}, n={len(mkt)}; latest", mkt.iloc[-1].round(2).to_dict())
XB = mkt.to_numpy()
d2b = np.full(len(XB), np.nan)
for t in range(60, len(XB)):
    h = XB[:t]
    inv = np.linalg.pinv(np.cov(h, rowvar=False))
    z = XB[t] - h.mean(0)
    d2b[t] = z @ inv @ z
d2b = pd.Series(d2b, index=mkt.index).dropna()
h = XB[:-1]
z = XB[-1] - h.mean(0)
inv = np.linalg.pinv(np.cov(h, rowvar=False))
print(f"vector B current D2={d2b.iloc[-1]:.1f}, share of past months below {(d2b.iloc[:-1] < d2b.iloc[-1]).mean():.0%}")
print("vector B contributions:", dict(zip(mkt.columns, (z * (inv @ z)).round(2))))
print("vector B z:", dict(zip(mkt.columns, (z / h.std(0)).round(2))))
# same vector, window since 2003 (TIPS era) for mean/cov
m2 = mkt[mkt.index >= "2003-01-01"].to_numpy()
h2 = m2[:-1]; z2 = m2[-1] - h2.mean(0); inv2 = np.linalg.pinv(np.cov(h2, rowvar=False))
d2_cur2 = z2 @ inv2 @ z2
hist2 = [(m2[t] - h2.mean(0)) @ inv2 @ (m2[t] - h2.mean(0)) for t in range(len(h2))]
print(f"vector B, mean/cov from 2003+ only: D2={d2_cur2:.1f}, share of 2003+ months below (in-sample cov) {np.mean(np.array(hist2) < d2_cur2):.0%}")
