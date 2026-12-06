"""Exploratory: how much of NFCI / STLFSI4 / KCFSI is spanned by 2 market series (BAA-10Y spread, VIX)? Final vintages; not PIT."""
import pandas as pd, numpy as np
import sys as _sys
D = _sys.argv[1].rstrip("/") + "/"  # <cache_dir>/dl/fred, e.g. scratchpad/macropos/dl/fred
def load(s):
    x = pd.read_csv(D + s + ".csv", na_values="."); x.columns = ["date", s]
    x["date"] = pd.to_datetime(x["date"]); return x.set_index("date")[s].dropna()
w = lambda s: load(s).resample("W-FRI").last()
X = pd.concat([w("BAA10Y"), w("VIXCLS")], axis=1, sort=True).dropna()
def r2(y, X):
    d = pd.concat([y, X], axis=1).dropna(); A = np.column_stack([np.ones(len(d)), d.iloc[:, 1:].values])
    b, *_ = np.linalg.lstsq(A, d.iloc[:, 0].values, rcond=None); e = d.iloc[:, 0].values - A @ b
    return 1 - e.var() / d.iloc[:, 0].var(), len(d), d.index.min().date()
for s in ["NFCI", "ANFCI", "STLFSI4"]:
    y = w(s)
    print(s, "levels R2=%.2f n=%d from %s" % r2(y, X), "| 4w changes R2=%.2f n=%d from %s" % r2(y.diff(4), X.diff(4)))
k = load("KCFSI").resample("MS").last(); Xm = X.resample("MS").mean()
print("KCFSI monthly levels R2=%.2f n=%d from %s" % r2(k, Xm))
c = pd.concat([w("NFCI"), w("STLFSI4"), load("KCFSI").resample("W-FRI").ffill()], axis=1).dropna()
print("pairwise corr levels\n", c.corr().round(2)); print("pairwise corr 4w changes\n", c.diff(4).corr().round(2))
