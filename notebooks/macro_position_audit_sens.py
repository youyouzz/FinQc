"""Auditor's sensitivity checks on notebooks/macro_position_probe.py (exploratory, not preregistered).
Reuses the probe's data build only; analog / Mahalanobis / evaluation code is re-implemented here.
Usage (repo root): .venv/bin/python <this> <macropos_cache>"""
import math, sys
from pathlib import Path
import numpy as np, pandas as pd

sys.path.insert(0, "notebooks")
import macro_position_probe as m  # noqa: E402

CACHE = Path(sys.argv[1])
NOW, START = m.NOW, m.START
F, O, pillars, revised, extras, lastobs = m.build(CACHE)
cols = [f for fs in pillars.values() for f in fs]
F = F[cols].copy()
sign = {f: s for fs in pillars.values() for f, s in fs.items()}


def hdr(t):
    print("\n" + "=" * 100 + "\n" + t + "\n" + "=" * 100)


def mn(d):
    return d.year * 12 + d.month


# ----------------------------------------------------------- A. CPI base effect
hdr("A. 2025-10 CPI interpolated base: effect on current readings")
cache_fred = lambda sid: m.mfirst_to_end(m.fred(CACHE, sid))
def alt_yoy(sid):
    s = cache_fred(sid)
    full = s.reindex(pd.date_range(s.index[0], s.index[-1], freq="ME"))
    r = [full[pd.Timestamp(f"{y}-10-31")] / full[pd.Timestamp(f"{y}-09-30")] for y in range(2010, 2025) if y != 2020]
    full[pd.Timestamp("2025-10-31")] = full[pd.Timestamp("2025-09-30")] * np.median(r)
    return (full / full.shift(12) - 1) * 100

idx = F.index
cpi_alt = alt_yoy("CPIAUCNS").reindex(idx).shift(1)
core_alt = alt_yoy("CPILFENS").reindex(idx).shift(1)
Fa = F.copy()
Fa["cpi_yoy"] = cpi_alt
Fa["core_accel"] = F["core_accel"] + F["core_yoy"] - core_alt
Fa["real_ff"] = F["real_ff"] + F["core_yoy"] - core_alt
Fa["real_m2_yoy"] = F["real_m2_yoy"] + F["cpi_yoy"] - cpi_alt
Fa["core_yoy"] = core_alt
for f in ("cpi_yoy", "core_yoy", "core_accel", "real_ff", "real_m2_yoy"):
    print(f"  {f:12s} now {F[f].loc[NOW]:6.2f} -> {Fa[f].loc[NOW]:6.2f}; exp pct {100*m.expanding_pct(F[f]).loc[NOW]:5.1f} -> {100*m.expanding_pct(Fa[f]).loc[NOW]:5.1f}")
for lab, FF_ in (("probe", F), ("alt base", Fa)):
    P = m.signed_pct_frame(FF_, pillars); PS = m.pillar_scores(P, pillars)
    ip = FF_["indpro_yoy"]; ur3l = FF_["unrate"].rolling(3).mean(); cy = FF_["core_yoy"]
    g1 = ip - ip.shift(6); g2 = -(ur3l - ur3l.shift(6))
    gsig = (g1 / g1.expanding(36).std() + g2 / g2.expanding(36).std()) / 2
    isig = cy - cy.shift(6)
    print(f"  [{lab}] pillar scores NOW: " + ", ".join(f"{c[:2]} {PS[c].loc[NOW]:.1f}" for c in PS.columns)
          + f" | growth {gsig.loc[NOW]:+.2f}, infl 6m chg {isig.loc[NOW]:+.2f} -> {'G+' if gsig.loc[NOW] > 0 else 'G-'} {'I+' if isig.loc[NOW] > 0 else 'I-'}")
    print(f"      last 12m isig: " + ", ".join(f"{d:%y-%m} {isig.loc[d]:+.2f}" for d in isig.index[-12:]))
Zd = m.normalise(F.loc[START:NOW], "z"); Za = m.normalise(Fa.loc[START:NOW], "z")
a0, _, _ = m.analogs_now(Zd, pillars, k=10); a1, _, _ = m.analogs_now(Za, pillars, k=10)
print("  analogs probe :", " ".join(f"{d:%Y-%m}" for d in a0))
print("  analogs altCPI:", " ".join(f"{d:%Y-%m}" for d in a1), f"overlap {m.overlap(a1, a0)}")


# ----------------------------------------------------------- B. unusualness reconciliation
hdr("B. Unusualness: why P0 (demo) vs P66 (probe) vs 'never before' (tips-gold)")


def d2_expanding(X, min_hist=60, shrink=None, z_min=36):
    X = X.loc[START:NOW]
    mu = X.expanding(min_periods=z_min).mean(); sd = X.expanding(min_periods=z_min).std()
    out = pd.Series(np.nan, index=X.index)
    for i, t in enumerate(X.index):
        if i < min_hist:
            continue
        Z = ((X.iloc[: i + 1] - mu.loc[t]) / sd.loc[t]).clip(-3, 3).fillna(0).to_numpy(float)
        c, _ = m.lw_cov(Z, shrink)
        z = Z[-1]
        out.loc[t] = float(z @ np.linalg.solve(c, z))
    return out


def report(lab, X, **kw):
    d2 = d2_expanding(X, **kw)
    pc = m.expanding_pct(d2, min_n=60)
    p = X.shape[1]
    print(f"  {lab:46s} p={p:2d} d2 NOW {d2.loc[NOW]:6.1f} (chi2 mean {p}), expanding pct {100*pc.loc[NOW]:5.1f}; 2026-09 pct {100*pc.loc[pd.Timestamp('2026-09-30')]:5.1f}")
    return d2

report("probe 32 factors (replicate)", F)
gold_f = ["real_gold", "gold_12m", "copper_gold"]
report("32 minus gold-linked (real_gold, gold_12m, Cu/Au)", F.drop(columns=gold_f))
report("32 minus P7 and Cu/Au", F.drop(columns=list(pillars["P7 commodities/gold (hot)"]) + ["copper_gold"]))
report("32 minus P6 valuation", F.drop(columns=list(pillars["P6 valuation/risk appetite (rich)"])))
# demo core6 analog built from probe inputs
core6 = pd.DataFrame({
    "ff": F["ff"], "ff_12m": F["ff"] - F["ff"].shift(12), "slope_10y_ff": extras["gs10"] - F["ff"],
    "cpi_yoy": F["cpi_yoy"], "un_12m": F["unrate"] - F["unrate"].shift(12), "eq_mom12": F["eq_mom12"]})
report("demo-like core6 from probe inputs", core6)
core6b = core6.assign(real_gold=F["real_gold"], cape=F["cape"])
report("core6 + real_gold + CAPE", core6b)
report("only real_gold, cape, real10_gap, mich1y, copper_gold", F[["real_gold", "cape", "real10_gap", "mich1y", "copper_gold"]])
print("  core6 z NOW (1973+ full sample):", Zc := m.normalise(core6.loc[START:NOW], "z").loc[NOW].round(2).to_dict())
zn = m.normalise(F.loc[START:NOW], "z").loc[NOW]
print("  32-factor z NOW, |z|>=1:", zn[zn.abs() >= 1].round(2).to_dict(), f"; sum z^2 {float((zn**2).sum()):.1f}")

# joint tail: real rates and real gold
print("\n  joint tail check (tips-gold claim 'high real rates + high gold never before'):")
rg = F["real_gold"]; r10 = F["real10"]
for thr_rg in (rg.loc[NOW], rg.loc[:NOW].quantile(0.90), rg.loc[START:NOW].quantile(0.75)):
    both = (r10 >= r10.loc[NOW]) & (rg >= thr_rg)
    mm = both[both].index
    eps = []
    for d in mm:
        if eps and mn(d) - mn(eps[-1][-1]) <= 6:
            eps[-1].append(d)
        else:
            eps.append([d])
    print(f"   real10 proxy >= {r10.loc[NOW]:.2f} and real_gold >= {thr_rg:.1f}: {len(mm)} months, episodes: "
          + ", ".join(f"{e[0]:%Y-%m}..{e[-1]:%Y-%m}" for e in eps))
dfii = extras["dfii10"]
both = (dfii >= 2.0) & (rg >= rg.loc["2003-01-31":NOW].quantile(0.75))
print(f"   DFII10 >= 2.0 and real_gold >= its 2003+ P75: first month {both[both].index.min():%Y-%m}, months {int(both.sum())}")

# isolation: nearest-neighbour distance (pillar Euclid) for core6 vs 32
g32 = m.groups_of(cols, pillars)
def nn_pct(Z, groups):
    A = Z.to_numpy(float); ms = np.array([mn(d) for d in Z.index]); nn = []
    for i, t in enumerate(Z.index):
        if t < pd.Timestamp("1980-01-31"):
            continue
        cand = A[: max(0, i - 36 + 1)]
        if len(cand) < 24:
            continue
        nn.append(np.nanmin(m.pillar_dist(cand, A[i], groups, "pillar")))
    nn = np.array(nn)
    return nn[-1], 100 * (nn <= nn[-1]).mean()
print("  nearest-analog isolation pct (high = poor analogs): 32f %.2f / P%.0f" % nn_pct(Zd, g32),
      "; core6 %.2f / P%.0f" % nn_pct(m.normalise(core6.loc[START:NOW], "z"), [np.arange(6)]))


# ----------------------------------------------------------- C. analog stress test
hdr("C. Analog list stability (top 10, full-sample z 1973+, exclude 36m, gap 12)")
base, _, _ = m.analogs_now(Zd, pillars, k=10)
def show(lab, Z, pil, mode="pillar"):
    a, d, _ = m.analogs_now(Z, pil, k=10, mode=mode)
    print(f"  {lab:40s} ov {m.overlap(a, base):2d}/10 top5-ov {m.overlap(a[:5], base[:5]):d}/5 | " + " ".join(f"{x:%y-%m}" for x in a))
    return a
print("  baseline:", " ".join(f"{x:%Y-%m}" for x in base))
def drop(fs):
    pil = {p: {f: s for f, s in v.items() if f not in fs} for p, v in pillars.items()}
    pil = {p: v for p, v in pil.items() if v}
    kc = [f for v in pil.values() for f in v]
    return Zd[kc], pil
show("drop gold-linked (3)", *drop(gold_f))
show("drop P6 valuation", *drop(list(pillars["P6 valuation/risk appetite (rich)"])))
show("drop gold-linked + P6", *drop(gold_f + list(pillars["P6 valuation/risk appetite (rich)"])))
show("drop revised (10 [rev])", *drop(list(revised)))
show("factor-equal distance", Zd, pillars, mode="factor")
# Mahalanobis distance analogs (full-sample LW cov, NaN->0)
X0 = Zd.fillna(0).to_numpy(float); c, _ = m.lw_cov(X0); ci = np.linalg.inv(c)
cand = Zd.loc[: NOW - pd.offsets.MonthEnd(36)]
dd = X0[: len(cand)] - X0[-1]
dist = np.sqrt(np.einsum("ij,jk,ik->i", dd, ci, dd))
sel = m.thin_select(dist, np.array([mn(d) for d in cand.index]), 10, 12)
am = [cand.index[i] for i in sel]
print(f"  {'Mahalanobis (LW) distance':40s} ov {m.overlap(am, base):2d}/10 top5-ov {m.overlap(am[:5], base[:5])}/5 | " + " ".join(f"{x:%y-%m}" for x in am))
show("core6 (demo-like) 1973+", m.normalise(core6.loc[START:NOW], "z"), {"all": {c_: 1 for c_ in core6.columns}})
# core6 from 1962 (probe inputs allow it)
Z62 = m.normalise(core6.loc["1962-01-31":NOW], "z")
a62, _, _ = m.analogs_now(Z62, {"all": {c_: 1 for c_ in core6.columns}}, k=10)
print(f"  {'core6 1962+':40s} ov {m.overlap(a62, base):2d}/10 | " + " ".join(f"{x:%y-%m}" for x in a62))
# 32 factors where available from 1962 (window effect on the candidate pool)
Z62f = m.normalise(F.loc["1962-01-31":NOW], "z")
a62f, _, _ = m.analogs_now(Z62f, pillars, k=10)
print(f"  {'32 factors, window 1962+':40s} ov {m.overlap(a62f, base):2d}/10 | " + " ".join(f"{x:%y-%m}" for x in a62f))
# dates as of 2026-09 (demo date)
a09, _, _ = m.analogs_now(Zd, pillars, k=10, now=pd.Timestamp("2026-09-30"))
print(f"  {'32 factors, as of 2026-09':40s} ov {m.overlap(a09, base):2d}/10 | " + " ".join(f"{x:%y-%m}" for x in a09))
# month-to-month stability of the top-5 over the last 12 months
print("  top-5 analogs by decision month (probe spec):")
prev = None
for t in F.index[-12:]:
    a, _, _ = m.analogs_now(Zd, pillars, k=5, now=t)
    print(f"   {t:%Y-%m}: " + " ".join(f"{x:%y-%m}" for x in a) + (f"  (ov with prev {m.overlap(a, prev)}/5)" if prev else ""))
    prev = a
# distance gap: how separated are rank 1..30?
_, _, dist_all = m.analogs_now(Zd, pillars, k=10)
ds = np.sort(dist_all[~np.isnan(dist_all)])
print(f"  sorted distances: #1 {ds[0]:.2f}, #10 {ds[9]:.2f}, #50 {ds[49]:.2f}, #100 {ds[99]:.2f}, median {np.median(ds):.2f}")


# ----------------------------------------------------------- D. recession-within-12m replication
hdr("D. Analog rec12 Brier skill: replication and sensitivity (eval 1990-01..2025-11 unless stated)")
sahm_rt = pd.read_csv(CACHE / "dl" / "fred" / "SAHMREALTIME.csv", na_values=".")
sahm_rt = pd.Series(sahm_rt.iloc[:, 1].astype(float).to_numpy(), index=pd.to_datetime(sahm_rt.iloc[:, 0]) + pd.offsets.MonthEnd(0)).reindex(F.index).ffill().shift(1)  # 2025-10 missing: carry forward
y_all = O["rec12"]
X_all = F.loc[START:NOW]
mon = np.array([mn(d) for d in X_all.index])
yv = y_all.reindex(X_all.index).to_numpy(float)


def nw_t(d, L):
    d = d[~np.isnan(d)]; n = len(d); e = d - d.mean()
    v = e @ e / n
    for l in range(1, L + 1):
        v += 2 * (1 - l / (L + 1)) * (e[l:] @ e[:-l]) / n
    return d.mean() / math.sqrt(v / n)


def block_p(d, b=36, reps=2000, seed=1):
    d = d[~np.isnan(d)]; n = len(d); rng = np.random.default_rng(seed); dm = d - d.mean(); cnt = 0
    for _ in range(reps):
        st = rng.integers(0, n, size=n // b + 1)
        s = np.concatenate([dm[(np.arange(s0, s0 + b)) % n] for s0 in st])[:n]
        cnt += s.mean() >= d.mean()
    return cnt / reps


def run(Fx, pil, k=5, gap=12, mode="pillar", ev=("1990-01-31", "2025-11-30"), base_lag=12, kind="level"):
    X = Fx.loc[START:NOW]
    kc = [f for v in pil.values() for f in v]
    X = X[kc]
    g = m.groups_of(kc, pil)
    mu = X.expanding(min_periods=36).mean(); sd = X.expanding(min_periods=36).std()
    C12 = X - X.shift(12); sdc = C12.expanding(min_periods=36).std()
    evs = X.loc[ev[0]:ev[1]].index
    P, B, Y = [], [], []
    for t in evs:
        i = X.index.get_loc(t)
        base = np.nanmean(yv[: i - base_lag + 1])
        Z = (((X.iloc[: i + 1] - mu.loc[t]) / sd.loc[t]) if kind == "level" else (C12.iloc[: i + 1] / sdc.loc[t])).clip(-3, 3).to_numpy(float)
        cand = Z[: i - 36 + 1]
        dist = m.pillar_dist(cand, Z[i], g, mode)
        sel = m.thin_select(dist, mon[: i - 36 + 1], k, gap)
        ys = yv[sel]; ys = ys[~np.isnan(ys)]
        P.append((ys.sum() + 2 * base) / (len(ys) + 2)); B.append(base); Y.append(yv[i])
    return np.array(P), np.array(B), np.array(Y), evs


def score(lab, P, B, Y, evs=None, extra=""):
    mm = ~np.isnan(Y)
    bp, bb = ((P - Y) ** 2)[mm].mean(), ((B - Y) ** 2)[mm].mean()
    d = ((B - Y) ** 2 - (P - Y) ** 2)[mm]
    print(f"  {lab:44s} BSS {100*(1-bp/bb):+6.1f}%  Brier {bp:.3f}/{bb:.3f}  t(n/12) {m.eff_t(d,12):+.2f}  NW12 {nw_t(d,12):+.2f}  NW36 {nw_t(d,36):+.2f}  blk36 p {block_p(d):.3f} {extra}")
    return d

P0, B0, Y0, E0 = run(F, pillars)
d0 = score("S1 replicate (k5 gap12 pillar)", P0, B0, Y0)
for k in (3, 7, 10, 20):
    score(f"S1 k={k}", *run(F, pillars, k=k)[:3])
score("S1 k=5 gap=0", *run(F, pillars, gap=0)[:3])
score("S1 k=20 gap=0 (=S2)", *run(F, pillars, k=20, gap=0)[:3])
score("S1 factor-equal distance", *run(F, pillars, mode="factor")[:3])
for a in ("1985-01-31", "1995-01-31", "2000-01-31"):
    score(f"S1 eval from {a[:7]}", *run(F, pillars, ev=(a, "2025-11-30"))[:3])
score("S1 base rate from months <= t-24", *run(F, pillars, base_lag=24)[:3])
# labour data: drop final-vintage activity series, use real-time Sahm
Frt = F.copy(); Frt["sahm_rt"] = sahm_rt
pil_rt = {p: dict(v) for p, v in pillars.items()}
for f in ("payrolls_yoy", "indpro_yoy", "houst_yoy", "unrate", "sahm_gap"):
    pil_rt["P3 growth/labour (strong)"].pop(f)
pil_rt["P3 growth/labour (strong)"]["sahm_rt"] = -1
pil_rt["P5 dollar/liquidity (tight)"].pop("real_m2_yoy")
score("S1 real-time labour (Sahm RT; drop PAYEMS/INDPRO/HOUST/UR/M2)", *run(Frt, pil_rt)[:3])
pil_nop3 = {p: v for p, v in pillars.items() if not p.startswith("P3")}
score("S1 without P3 growth pillar", *run(F, pil_nop3)[:3])
pil_nog = {p: {f: s for f, s in v.items() if f not in gold_f} for p, v in pillars.items()}
score("S1 without gold-linked factors", *run(F, pil_nog)[:3])

# baselines: expanding logistic on real-time predictors
def logit_path(cols_x, ev=("1990-01-31", "2025-11-30")):
    Xb = pd.concat(cols_x, axis=1).loc[START:NOW].to_numpy(float)
    evs = X_all.loc[ev[0]:ev[1]].index
    out = []
    for t in evs:
        i = X_all.index.get_loc(t)
        xs, ys = Xb[: i - 12 + 1], yv[: i - 12 + 1]
        mm = ~np.isnan(xs).any(1) & ~np.isnan(ys)
        A = np.column_stack([np.ones(mm.sum()), xs[mm]]); b = np.zeros(A.shape[1])
        for _ in range(100):
            p = 1 / (1 + np.exp(-A @ b)); W = p * (1 - p)
            step = np.linalg.solve(A.T @ (A * W[:, None]) + 1e-6 * np.eye(A.shape[1]), A.T @ (ys[mm] - p))
            b += step
            if np.abs(step).max() < 1e-9:
                break
        xi = Xb[i]
        out.append(np.nan if np.isnan(xi).any() else float(1 / (1 + np.exp(-(b[0] + xi @ b[1:])))))
    return np.array(out)

slope = F["slope_10y3m"]
pc = logit_path([slope]); ps = logit_path([sahm_rt]); pcs = logit_path([slope, sahm_rt])
print("  -- baselines (expanding logistic, fitted on outcomes known by t-12) --")
score("curve 10Y-3M logistic", pc, B0, Y0)
score("Sahm real-time logistic", ps, B0, Y0)
score("curve + Sahm RT logistic", pcs, B0, Y0)
print("  -- S1 vs baselines (positive = S1 better) --")
for lab, q in (("curve", pc), ("Sahm RT", ps), ("curve+Sahm", pcs)):
    d = ((q - Y0) ** 2 - (P0 - Y0) ** 2)[~np.isnan(Y0)]
    print(f"   S1 vs {lab:10s}: mean d {d.mean():+.4f}, t(n/12) {m.eff_t(d,12):+.2f}, NW36 {nw_t(d,36):+.2f}")
# where does the skill come from: recession episodes
inrec = extras["usrec"].reindex(E0).to_numpy(float)
print("  -- S1 Brier gain by window (sum of d, positive = analog better) --")
for a, b in (("1990-01", "1992-12"), ("1993-01", "1999-12"), ("2000-01", "2002-12"), ("2003-01", "2006-12"),
             ("2007-01", "2009-12"), ("2010-01", "2018-12"), ("2019-01", "2020-12"), ("2021-01", "2025-11")):
    mm = (E0 >= a) & (E0 <= pd.Timestamp(b) + pd.offsets.MonthEnd(0))
    dd_ = ((B0 - Y0) ** 2 - (P0 - Y0) ** 2)[mm]
    print(f"   {a}..{b}: n {mm.sum():3d}, sum d {np.nansum(dd_):+6.2f}, mean P {np.nanmean(P0[mm]):.2f}, mean base {np.nanmean(B0[mm]):.2f}, rec12 share {np.nanmean(Y0[mm]):.2f}")
print(f"   total sum d {np.nansum(d0):+.2f}")
# pre-recession months (rec12 = 1 and not yet in recession): the forecasting-relevant cases
pre = (Y0 == 1) & (inrec == 0)
print(f"  pre-recession months (rec12=1, not in recession at t): n {pre.sum()}, mean S1 P {P0[pre].mean():.2f}, base {B0[pre].mean():.2f}, curve {pc[pre].mean():.2f}, SahmRT {ps[pre].mean():.2f}")
calm = (Y0 == 0) & (inrec == 0)
print(f"  calm months (rec12=0, not in recession): n {calm.sum()}, mean S1 P {P0[calm].mean():.2f}, base {B0[calm].mean():.2f}, curve {pc[calm].mean():.2f}, SahmRT {ps[calm].mean():.2f}")
# current S1 reading
i = X_all.index.get_loc(NOW)
print(f"  S1 rec12 probability at NOW is reported by probe as ~21%; curve logistic NOW {logit_path([slope], ev=('2026-11-30','2026-11-30'))[0]:.2f}, Sahm RT NOW {logit_path([sahm_rt], ev=('2026-11-30','2026-11-30'))[0]:.2f}")

hdr("E. Is the rec12 skill just a mis-calibrated expanding base rate?")
mm = ~np.isnan(Y0)
def brier(q): return ((q - Y0) ** 2)[mm].mean()
orc = np.full_like(Y0, np.nanmean(Y0))
print(f"  eval-period rec12 frequency {np.nanmean(Y0):.3f}; expanding base mean {np.nanmean(B0):.3f}")
print(f"  Brier: expanding base {brier(B0):.3f}, S1 {brier(P0):.3f}, ORACLE constant (eval-period mean, look-ahead) {brier(orc):.3f}")
for W in (120, 240):
    rb = []
    for t in E0:
        i = X_all.index.get_loc(t)
        rb.append(np.nanmean(yv[max(0, i - 12 - W + 1): i - 12 + 1]))
    rb = np.array(rb)
    d = ((rb - Y0) ** 2 - (P0 - Y0) ** 2)[mm]
    print(f"  rolling {W}m base rate: Brier {brier(rb):.3f}; S1 vs it: BSS {100*(1-brier(P0)/brier(rb)):+.1f}%, t(n/12) {m.eff_t(d,12):+.2f}, NW36 {nw_t(d,36):+.2f}")
d = ((orc - Y0) ** 2 - (P0 - Y0) ** 2)[mm]
print(f"  S1 vs oracle constant: BSS {100*(1-brier(P0)/brier(orc)):+.1f}%, t(n/12) {m.eff_t(d,12):+.2f}")
# discrimination (rank) - AUC of S1 vs curve vs SahmRT, excluding months already in recession
def auc(q, sel):
    pos = q[sel & (Y0 == 1)]; neg = q[sel & (Y0 == 0)]
    return np.mean([(p > n_) + 0.5 * (p == n_) for p in pos for n_ in neg])
sel = mm & (inrec == 0)
print(f"  AUC (months not in recession at t): S1 {auc(P0, sel):.2f}, curve {auc(pc, sel):.2f}, SahmRT {auc(ps, sel):.2f}, base {auc(B0, sel):.2f}")
print(f"  AUC (all months): S1 {auc(P0, mm):.2f}, curve {auc(pc, mm):.2f}, SahmRT {auc(ps, mm):.2f}")
