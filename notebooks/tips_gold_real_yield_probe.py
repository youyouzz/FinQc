"""Exploratory probe for docs/tips-gold-2026/gold_real_yield.md (NOT preregistered).

Run from /Volumes/RC20/FinQc:  .venv/bin/python <this file> <tips cache dir>
Inputs (cache): wb/CMO-Historical-Data-Monthly.xlsx, fred/*.csv, shiller/ie_data.csv,
local data/market/us/clean/daily.parquet (GLD).
Blocks (test count printed at the end):
  A valuation levels (real gold / CPI, gold/M2, gold/S&P) -- descriptive
  B pre-2022 TIPS level models and the 2022-26 gap
  C change betas by period, monthly (WB avg) with real-rate proxies back to 1971
  D weekly GLD betas on dTIPS and dDollar by window, incl. 2026 sub-windows
"""
import importlib.util
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

CACHE = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("g", "notebooks/gold_module_probe.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
NTEST = 0


def fred(sid):
    d = pd.read_csv(CACHE / "fred" / f"{sid}.csv", na_values=".")
    d.columns = ["date", "v"]
    return pd.Series(d["v"].astype(float).to_numpy(), index=pd.to_datetime(d["date"])).dropna()


def mavg(s):  # monthly average, month-end index
    return s.resample("ME").mean()


def mly(s):  # monthly series dated 1st -> month-end
    s = s.copy()
    s.index = s.index + pd.offsets.MonthEnd(0)
    return s


def ols(y, X, nw_lags=0):
    X = np.column_stack([np.ones(len(y)), X])
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ b
    n, k = X.shape
    XtXi = np.linalg.inv(X.T @ X)
    S = (X * e[:, None]).T @ (X * e[:, None])
    for L in range(1, nw_lags + 1):
        w = 1 - L / (nw_lags + 1)
        G = (X[L:] * e[L:, None]).T @ (X[:-L] * e[:-L, None])
        S += w * (G + G.T)
    se = np.sqrt(np.diag(XtXi @ S @ XtXi))
    r2 = 1 - e.var() / y.var()
    return b, b / se, r2, e


wb = g.world_bank(CACHE)
gold = wb["gold"].astype(float).dropna()
cpi = mly(fred("CPIAUCNS"))
m2 = mly(fred("M2SL"))
tips_d = fred("DFII10")
tips = mavg(tips_d)
dollar = mavg(fred("DTWEXBGS"))
gs10 = mly(fred("GS10"))
expinf = mly(fred("EXPINF10YR"))
cpisa = mly(fred("CPIAUCSL"))

# S&P monthly average: Shiller P to 2023-09, FRED SP500 monthly avg afterwards (spliced at overlap)
sh = pd.read_csv(CACHE / "shiller" / "ie_data.csv").dropna(subset=["Date", "P"])
sh = sh[pd.to_numeric(sh["P"], errors="coerce").notna()]
yr = sh["Date"].astype(float)
idx = pd.to_datetime(
    [f"{int(y)}-{int(round((y - int(y)) * 100)):02d}-01" for y in yr]
) + pd.offsets.MonthEnd(0)
spx_sh = pd.Series(sh["P"].astype(float).to_numpy(), index=idx)
spx_fr = mavg(fred("SP500"))
ov = spx_sh.index.intersection(spx_fr.index)
ratio = (spx_fr[ov] / spx_sh[ov]).median()
spx = pd.concat([spx_sh, spx_fr[spx_fr.index > spx_sh.index[-1]] / ratio])
print(f"S&P splice: overlap months {len(ov)}, FRED/Shiller median ratio {ratio:.4f}")

last = gold.index[-1]
print(f"\nLatest WB gold month {last.date()}: {gold.iloc[-1]:.0f}")
cpi_last = cpi.reindex(gold.index).ffill()
m2_last = m2.reindex(gold.index).ffill()
print(f"CPI used for {last.date()}: {cpi_last.iloc[-1]} (latest CPI obs {cpi.index[-1].date()})")

# ---------------------------------------------------------------- A valuation
print("\n=== A. Valuation levels (descriptive) ===")
SPOT = 3797.0  # TE close 2026-12-04
real = gold / cpi_last
for start in ("1975-01", "1971-01"):
    r = real[start:]
    mu = r.mean()
    print(
        f"real gold (gold/CPI-U NSA) since {start}: mean {mu:.2f}, median {r.median():.2f}, "
        f"now {r.iloc[-1]:.2f} (pct {(r <= r.iloc[-1]).mean():.3f}), spot-based {SPOT / cpi.iloc[-1]:.2f}, "
        f"max {r.max():.2f} {r.idxmax().date()}, Jan80 {real['1980-01'].iloc[0]:.2f}, Sep11 {real['2011-09'].iloc[0]:.2f}, "
        f"Feb26 {real['2026-02'].iloc[0]:.2f}; gold price at mean ratio = {mu * cpi.iloc[-1]:.0f}"
    )
mu75 = real["1975-01":].mean()
print("10y annualised nominal return if real ratio reverts to X with 2.5% CPI:")
for endr in (mu75, 5.0, 7.3, 9.0, real.iloc[-1]):
    endp = cpi.iloc[-1] * 1.025**10 * endr
    print(f"  end ratio {endr:.2f}: end price {endp:.0f}, ann {np.exp(np.log(endp / SPOT) / 10) - 1:+.2%}")
gm2 = (gold / m2_last)["1960-01":]
gsp = (gold / spx.reindex(gold.index))["1960-01":].dropna()
for name, s in (("gold/M2($bn)", gm2), ("gold/S&P", gsp)):
    for start in ("1960-01", "1990-01", "2003-01"):
        x = s[start:]
        print(
            f"{name} since {start}: now {x.iloc[-1]:.4f} pct {(x <= x.iloc[-1]).mean():.3f}; mean {x.mean():.4f}; "
            f"Sep11 {s['2011-09'].iloc[0]:.4f}; Feb26 {s['2026-02'].iloc[0]:.4f}; max {x.max():.4f} {x.idxmax().date()}"
        )
print(f"gold/S&P latest month {gsp.index[-1].date()} = {gsp.iloc[-1]:.3f}; spot/SP500(12-03 7405.98) = {SPOT / 7405.98:.3f}")
print(f"gold at 1990+ median gold/M2 = {gm2['1990':].median() * m2.iloc[-1]:.0f}; at 2003+ median = {gm2['2003':].median() * m2.iloc[-1]:.0f}")

# ---------------------------------------------------------------- B TIPS level models
print("\n=== B. Pre-2022 TIPS level models (monthly avg, fit 2003-01..2021-12) ===")
df = pd.DataFrame({"lg": np.log(gold), "lr": np.log(real), "tips": tips, "ld": np.log(dollar)}).dropna(
    subset=["lg", "tips"]
)
fit = df["2003":"2021"]
tips_now_m = df["tips"].iloc[-1]
specs = {
    "M1 ln gold ~ TIPS": ("lg", ["tips"], fit),
    "M2 ln real gold ~ TIPS": ("lr", ["tips"], fit),
    "M3 ln real gold ~ TIPS + ln dollar (2006-21)": ("lr", ["tips", "ld"], fit.dropna()),
    "M4 ln gold ~ TIPS (2008-21)": ("lg", ["tips"], df["2008":"2021"]),
}
for name, (yv, xs, d) in specs.items():
    NTEST += 1
    b, t, r2, e = ols(d[yv].to_numpy(), d[xs].to_numpy(), nw_lags=12)
    full = df.dropna(subset=[yv] + xs)
    pred = b[0] + full[xs].to_numpy() @ b[1:]
    resid = full[yv] - pred
    if yv == "lr":
        mult = cpi_last.reindex(full.index)
        fitted_price = np.exp(pred) * mult
    else:
        fitted_price = np.exp(pred)
    fp = pd.Series(np.asarray(fitted_price), index=full.index)
    # fitted at TIPS 2.95 (spot daily) with latest other regressors
    x_now = full[xs].iloc[-1].to_numpy().copy()
    x_now[0] = 2.95
    p295 = np.exp(b[0] + x_now @ b[1:]) * (cpi.iloc[-1] if yv == "lr" else 1)
    peak = resid["2025-06":].idxmax()
    print(
        f"{name}: slope TIPS {b[1]:+.3f} (HAC t {t[1]:.1f}, spurious-regression caveat) -> {np.expm1(b[1]):+.1%} per +1pp; "
        f"R2 {r2:.2f}; resid sd {e.std():.3f}"
    )
    print(
        f"   latest {full.index[-1].date()} TIPS {full['tips'].iloc[-1]:.2f}: fitted {fp.iloc[-1]:.0f} vs actual {gold.iloc[-1]:.0f}; "
        f"resid {resid.iloc[-1]:+.3f} log ({np.expm1(resid.iloc[-1]):+.0%}); at TIPS 2.95 fitted {p295:.0f}"
    )
    print(
        f"   resid Dec-2021 {resid['2021-12'].iloc[0]:+.3f}; peak {peak.date()} {resid[peak]:+.3f}; "
        f"share of 2021-12->peak gap closed by latest: {(resid[peak] - resid.iloc[-1]) / (resid[peak] - resid['2021-12'].iloc[0]):.0%}"
    )
    for m in ("2022-12", "2023-12", "2024-12", "2025-06", "2025-12", "2026-01", "2026-02", "2026-06", "2026-10"):
        print(f"      {m}: resid {resid[m].iloc[0]:+.3f}, fitted {fp[m].iloc[0]:.0f}, TIPS {full['tips'][m].iloc[0]:.2f}")

# ---------------------------------------------------------------- C change betas by period
print("\n=== C. Quarterly change betas: dln gold (q avg) on d real-rate proxy, by period ===")
q = pd.DataFrame(
    {
        "lg": np.log(gold),
        "r_bk": gs10 - (np.log(cpisa).diff(12) * 100),  # 10y nominal minus trailing 12m CPI
        "r_cl": gs10 - expinf,  # 10y nominal minus Cleveland Fed 10y expected inflation
        "tips": tips,
    }
)
qa = q.resample("QE").mean()
dq = qa.diff().dropna(how="all")
periods = [
    ("1972-1979", "1972", "1979"),
    ("1980-1989", "1980", "1989"),
    ("1990-1996", "1990", "1996"),
    ("1997-2002", "1997", "2002"),
    ("2003-2007", "2003", "2007"),
    ("2008-2012", "2008", "2012"),
    ("2013-2021", "2013", "2021"),
    ("2022-2025", "2022", "2025"),
    ("2026Q1-Q4*", "2026", "2026"),
]
for proxy in ("r_bk", "r_cl", "tips"):
    print(f" proxy {proxy}:")
    for lab, a, z in periods:
        d = dq.loc[a:z, ["lg", proxy]].dropna()
        lv = qa.loc[a:z, ["lg", proxy]].dropna()
        if len(d) < 6:
            continue
        NTEST += 1
        b, t, r2, _ = ols(d["lg"].to_numpy(), d[[proxy]].to_numpy(), nw_lags=1)
        print(
            f"   {lab:11s} n={len(d):3d} beta {b[1]*100:+6.1f}%/pp (t {t[1]:+.1f}, R2 {r2:.2f}); level corr ln gold vs proxy {lv.corr().iloc[0, 1]:+.2f}"
        )
print(" (*2026 quarter-4 = Oct-Nov average of available months)")

# ---------------------------------------------------------------- D weekly GLD
print("\n=== D. Weekly GLD betas (Fri closes): dln GLD ~ dTIPS(pp) + dln broad dollar ===")
con = duckdb.connect()
con.execute("SET memory_limit='1500MB'")
gld = con.execute(
    "select session, adj_close from 'data/market/us/clean/daily.parquet' where symbol='GLD.US' "
    "and not coalesce(adj_imprecise,false) order by session"
).df()
con.close()
gld = pd.Series(gld["adj_close"].to_numpy(), index=pd.to_datetime(gld["session"]))
print(f"GLD last {gld.index[-1].date()} {gld.iloc[-1]:.2f}")
w = pd.DataFrame(
    {"g": np.log(gld), "t": tips_d, "d": np.log(fred("DTWEXBGS")), "be": fred("T10YIE"), "n": fred("DGS10")}
).ffill().resample("W-FRI").last()
dw = w.diff().dropna()
wins = [
    ("2016-2021", "2016-01-01", "2021-12-31"),
    ("2022-2024", "2022-01-01", "2024-12-31"),
    ("2025", "2025-01-01", "2025-12-31"),
    ("2026-01-02..02-27 (run to peak wk)", "2026-01-02", "2026-02-27"),
    ("2026-03-06..06-26", "2026-03-06", "2026-06-26"),
    ("2026-07-03..11-27", "2026-07-03", "2026-11-27"),
    ("2026-03-06..11-27", "2026-03-06", "2026-11-27"),
]
for lab, a, z in wins:
    d = dw.loc[a:z]
    NTEST += 2
    b1, t1, r21, _ = ols(d["g"].to_numpy(), d[["t"]].to_numpy(), nw_lags=2)
    b2, t2, r22, _ = ols(d["g"].to_numpy(), d[["t", "d"]].to_numpy(), nw_lags=2)
    cum_t = w["t"].loc[:z].iloc[-1] - w["t"].loc[:a].iloc[-2] if len(w["t"].loc[:a]) > 1 else np.nan
    cum_g = w["g"].loc[:z].iloc[-1] - w["g"].loc[:a].iloc[-2]
    print(
        f" {lab:36s} n={len(d):3d} | TIPS only: {b1[1]*100:+6.1f}%/pp t {t1[1]:+.1f} R2 {r21:.2f} | "
        f"+dollar: TIPS {b2[1]*100:+6.1f}%/pp t {t2[1]:+.1f}, dollar elast {b2[2]:+.2f} t {t2[2]:+.1f}, R2 {r22:.2f} | "
        f"cum dTIPS {cum_t:+.2f}pp cum dln GLD {cum_g:+.3f}; implied at 2016-21 beta"
    )
# 2016-21 beta applied to 2026 cumulative moves
d0 = dw.loc["2016":"2021"]
b0, *_ = ols(d0["g"].to_numpy(), d0[["t", "d"]].to_numpy())
for a, z in (("2026-01-02", "2026-11-27"), ("2026-02-27", "2026-11-27"), ("2021-12-31", "2026-01-30")):
    dt = w["t"][z] - w["t"][a] if a in w.index else w["t"].loc[:z].iloc[-1] - w["t"].loc[:a].iloc[-1]
    dd = w["d"].loc[:z].iloc[-1] - w["d"].loc[:a].iloc[-1]
    dg = w["g"].loc[:z].iloc[-1] - w["g"].loc[:a].iloc[-1]
    dt = w["t"].loc[:z].iloc[-1] - w["t"].loc[:a].iloc[-1]
    print(
        f" {a}->{z}: dTIPS {dt:+.2f}pp, dln$ {dd:+.3f}, dln GLD {dg:+.3f}; 2016-21 betas imply {b0[1]*dt + b0[2]*dd:+.3f} "
        f"(TIPS part {b0[1]*dt:+.3f}, $ part {b0[2]*dd:+.3f})"
    )
# rolling 26w beta path (TIPS + dollar) at month ends 2025-2026
print(" rolling 26w betas (TIPS %/pp, dollar elast, R2) at month ends:")
for me in pd.date_range("2025-06-30", "2026-11-30", freq="ME"):
    d = dw.loc[:me].iloc[-26:]
    b, t, r2, _ = ols(d["g"].to_numpy(), d[["t", "d"]].to_numpy())
    print(f"   {me.date()}: {b[1]*100:+6.1f}  {b[2]:+.2f}  {r2:.2f}")
# breakeven vs real decomposition 2026
for a, z in (("2026-01-02", "2026-11-27"), ("2026-02-27", "2026-11-27")):
    sub = w.loc[:z]
    s0 = w.loc[:a].iloc[-1]
    s1 = sub.iloc[-1]
    print(f" {a}->{z}: d10Y {s1.n - s0.n:+.2f}, dTIPS {s1.t - s0.t:+.2f}, dBE {s1.be - s0.be:+.2f}")
print(f"\nTotal regressions/tests in blocks B-D: {NTEST}")
