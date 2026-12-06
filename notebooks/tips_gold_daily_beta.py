"""Block E (exploratory): daily dln GLD on dDFII10 and dln broad dollar, by quarter 2016Q1..2026Q4. Run from repo root."""
import sys, duckdb, numpy as np, pandas as pd
C = sys.argv[1]
def fred(s):
    d = pd.read_csv(f"{C}/fred/{s}.csv", na_values="."); d.columns = ["date", "v"]
    return pd.Series(d.v.astype(float).values, index=pd.to_datetime(d.date)).dropna()
con = duckdb.connect(); con.execute("SET memory_limit='1500MB'")
g = con.execute("select session, adj_close from 'data/market/us/clean/daily.parquet' where symbol='GLD.US' and not coalesce(adj_imprecise,false)").df()
g = pd.Series(g.adj_close.values, index=pd.to_datetime(g.session)).sort_index()
df = pd.DataFrame({"g": np.log(g), "t": fred("DFII10"), "d": np.log(fred("DTWEXBGS"))}).dropna().diff().dropna()
def ols(y, X):
    X = np.column_stack([np.ones(len(y)), X]); b = np.linalg.lstsq(X, y, rcond=None)[0]; e = y - X @ b
    V = np.linalg.inv(X.T @ X) * (e @ e) / (len(y) - X.shape[1]); return b, b / np.sqrt(np.diag(V)), 1 - e.var() / y.var()
rows = []
for q, d in df["2016":].groupby(df["2016":].index.to_period("Q")):
    b, t, r2 = ols(d.g.values, d[["t"]].values); b2, t2, r22 = ols(d.g.values, d[["t", "d"]].values)
    rows.append((str(q), len(d), b[1]*100, t[1], r2, b2[1]*100, b2[2], r22, d.g.corr(d.t)))
out = pd.DataFrame(rows, columns=["q", "n", "bTIPS%/pp", "t", "R2", "bTIPS|$", "b$", "R2_2", "corr"]).round(2)
print(out.to_string(index=False))
yr = df["2016":].groupby(df["2016":].index.year).apply(lambda d: pd.Series({"n": len(d), "corr": d.g.corr(d.t), "b": ols(d.g.values, d[["t"]].values)[0][1]*100})).round(2)
print(yr.to_string()); print("tests:", len(out) * 2 + len(yr))
