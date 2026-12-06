"""Lag-1 autocorrelation and AR(1) effective sample size of monthly levels (exploratory)."""
import sys
from pathlib import Path
import numpy as np, pandas as pd
T = Path(sys.argv[1])
def f(n, folder):
    d = pd.read_csv(folder / f"{n}.csv"); s = pd.to_numeric(d.iloc[:, 1], errors="coerce"); s.index = pd.to_datetime(d.iloc[:, 0]); return s.dropna().resample("MS").mean().dropna()
for name, folder in [("DFII10", T/"fred"), ("GS10", T/"fred"), ("FEDFUNDS", T/"fred"), ("UNRATE", T/"fred"), ("BAA10Y", Path(sys.argv[2])/"fred")]:
    s = f(name, folder); x = s.diff().dropna()
    r = s.autocorr(1); n = len(s); neff = n * (1 - r) / (1 + r)
    print(f"{name:9s} {s.index[0]:%Y-%m}..{s.index[-1]:%Y-%m} n={n} rho1={r:.3f} n_eff(AR1)={neff:.1f}  | 12m-change rho1={s.diff(12).autocorr(1):.3f}")
