"""Exploratory: episode-level track record of classic composite alert rules vs NBER recessions.
NOT preregistered. Uses FRED final vintages except SAHMREALTIME (real-time). Monthly resample = mean."""
import pandas as pd, numpy as np, sys
import sys as _sys
D = _sys.argv[1].rstrip("/") + "/"  # <cache_dir>/dl/fred, e.g. scratchpad/macropos/dl/fred
def load(s):
    x = pd.read_csv(D + s + ".csv", na_values=".")
    x.columns = ["date", s]; x["date"] = pd.to_datetime(x["date"])
    return x.set_index("date")[s].dropna()
def monthly(s):
    return load(s).resample("MS").mean()
rec = monthly("USREC")
starts = rec.index[(rec == 1) & (rec.shift(1) == 0)]
def episodes(cond, gap=3):
    cond = cond.dropna().astype(bool)
    eps = []; cur = None; last = None
    for d, v in cond.items():
        if v:
            if cur is None or (d - last).days > 31 * gap: 
                if cur is not None: eps.append((cur, last))
                cur = d
            last = d
    if cur is not None: eps.append((cur, last))
    return eps
def score(name, cond, win=(0, 24), note=""):
    cond = cond.dropna()
    lo, hi = cond.index.min(), cond.index.max()
    eps = episodes(cond)
    hits, fa, leads, falses = 0, 0, [], []
    for a, b in eps:
        # recession start within [a - 12m, a + win] (allow coincident/lagging detection)
        nxt = [s for s in starts if a - pd.DateOffset(months=12) <= s <= a + pd.DateOffset(months=win[1])]
        if nxt:
            hits += 1; leads.append((nxt[0].year - a.year) * 12 + nxt[0].month - a.month)
        elif a + pd.DateOffset(months=win[1]) <= rec.index.max():
            fa += 1; falses.append(f"{a:%Y-%m}..{b:%Y-%m}")
        else:
            fa += 0  # still open window
    rs = [s for s in starts if lo + pd.DateOffset(months=12) <= s <= hi]
    missed = [s.strftime("%Y-%m") for s in rs if not any(a - pd.DateOffset(months=win[1]) <= s <= b + pd.DateOffset(months=12) for a, b in eps)]
    open_eps = [a.strftime("%Y-%m") for a, b in eps if a + pd.DateOffset(months=win[1]) > rec.index.max() and not [s for s in starts if s >= a - pd.DateOffset(months=12)]]
    print(f"{name:34s} {lo:%Y-%m}..{hi:%Y-%m} episodes={len(eps):2d} hit={hits:2d} false={fa:2d} "
          f"lead(rec_start - signal, months) median={np.median(leads) if leads else float('nan'):+.0f} "
          f"recessions_in_sample={len(rs)} missed={missed} still_open={open_eps} {note}\n      false episodes: {falses}")
    return eps
print("NBER recession starts:", [s.strftime("%Y-%m") for s in starts])
print("rule: signal episode counts as hit if an NBER recession starts between 12m before and 24m after episode start\n")
score("Sahm real-time >=0.5", monthly("SAHMREALTIME") >= 0.5, note="(real-time series)")
e = score("10Y-3M <0 (monthly mean)", monthly("T10Y3M") < 0)
for a, b in e: print("   inversion", a.strftime("%Y-%m"), "->", b.strftime("%Y-%m"))
score("CFNAI-MA3 < -0.7", monthly("CFNAIMA3") < -0.7, note="(final vintage)")
score("Chauvet-Piger prob > 50", monthly("RECPROUSM156N") > 50, note="(final vintage, smoothed)")
cli = monthly("USALOLITOAASTSAM")
score("OECD CLI US < 99.5", cli < 99.5, note="(final vintage)")
score("NFCI > 0", monthly("NFCI") > 0, note="(final vintage)")
score("ANFCI > 0", monthly("ANFCI") > 0, note="(final vintage)")
score("STLFSI4 > 0", monthly("STLFSI4") > 0, note="(v4 final)")
score("KCFSI > 0", monthly("KCFSI") > 0, note="(final vintage)")
print()
n = load("NFCI"); a = load("ANFCI"); st = load("STLFSI4")
for lab, s in [("NFCI", n), ("ANFCI", a), ("STLFSI4", st)]:
    w = s["2022-03-01":"2023-12-31"]
    print(f"{lab} 2022-03..2023-12: max={w.max():.3f} on {w.idxmax():%Y-%m-%d}, min={w.min():.3f}, share>0={(w>0).mean():.0%}; latest={s.iloc[-1]:.3f} ({s.index[-1]:%Y-%m-%d}); "
          f"full-sample pct rank of latest={(s < s.iloc[-1]).mean():.0%}; median={s.median():.3f}")
print("NFCI 2008 max", n["2008"].max(), "2020 max", n["2020"].max(), "2023-03 max", n["2023-03"].max())
t = load("T10Y3M"); inv = t["2022-07-01":]
print("10Y-3M daily: first <0 after 2022-07:", inv[inv < 0].index.min().date(), "last <0:", inv[inv < 0].index.max().date(), "min", inv.min(), "latest", t.iloc[-1], t.index[-1].date())
sr = load("SAHMREALTIME"); print("Sahm real-time 2024-2025 max", sr["2024":"2025"].max(), sr["2024":"2025"].idxmax().date(), "months >=0.5:", list(sr[sr >= 0.5]["2023":].index.strftime("%Y-%m")))
print("CLI US latest", cli.dropna().iloc[-1], cli.dropna().index[-1].date(), " min 2022-24", cli["2022":"2024"].min(), cli["2022":"2024"].idxmin().date())
