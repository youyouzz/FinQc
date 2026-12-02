"""Exploratory probe: are macro-monitor module states useful as RISK forecasters?

NOT preregistered. Nothing here may go into ledger/experiments. Results note:
docs/macro-modules/risk_forecast_empirical.md (design written before the first run).

For six targets (US equity, rebuilt 10Y Treasury, HYG, GLD, CSI 300 TR, EWH) and two horizons
(21 and 63 sessions, weekly decision dates) the script compares, strictly out of sample with
expanding windows:
  - forward realised volatility: HAR baseline on own trailing vol vs baseline + one module state;
  - forward max-drawdown events: base rate and an own-vol logistic vs own-vol + one module state;
then a volatility-targeting overlay check, and finally the CURRENT risk forecasts.

Helper functions and signal definitions copied (not imported) from the module probes under audit:
  rates_fx_module_probe.py: fred loader, ff_daily, known, monthly_release, splice_dollar,
    par_price / cm_bond_returns (rebuilt 10Y), rv10 definition, funding alert F6, inflation I1;
  gold_module_probe.py: GVZ one-session lag and expanding percentile;
  equity_cn_hk_module_probe.py: legulegu CSI 300 PE and HSI dividend-yield loaders (one-month lag).

Holdout: no fit or statistic uses data before 1993-01 (look-back inputs may read 1990-1992).
No LLM calls; deterministic numpy / pandas only.

Usage (repository root):  .venv/bin/python notebooks/risk_forecast_probe.py <cache_dir>
"""

from __future__ import annotations

import io
import shutil
import sys
import time
import zipfile
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import requests

US_CLEAN = "data/market/us/clean/daily.parquet"
CSINDEX = Path("data/macro/csindex")
FRED_IDS = [
    "VIXCLS",
    "VXVCLS",
    "BAA10Y",
    "DGS10",
    "DCPF3M",
    "DTB3",
    "DTWEXM",
    "DTWEXBGS",
    "CPILFESL",
    "GVZCLS",
]
FF_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_daily_CSV.zip"
FF_NAME = "F-F_Research_Data_Factors_daily.csv"
EXT_FILES = [
    "lg_pe_csi300.csv",
    "hsi_gxl.csv",
]  # AKShare outputs cached by the CN/HK probe
SIBLINGS = ["equity_us", "rates_fx", "gold", "equity_cn_hk", "."]

HOLDOUT_START = pd.Timestamp("1993-01-01")
LOAD_START = "1990-01-01"
HORIZONS = {"1M": 21, "3M": 63}
MIN_TRAIN = 156  # weekly rows before the first forecast
NW_LAG = {"1M": 8, "3M": 26}
# Weeks spanned by one forward window (21 / 63 sessions): overlap length for the conservative
# n/q t-statistic added in the audit (iid variance inflated by q, i.e. n/q effective obs).
OVERLAP = {"1M": 5, "3M": 13}
BLOCK = {"1M": 26, "3M": 52}
N_BOOT = 2000
RIDGE = 1.0
SUBPERIODS = [
    ("<=2007", "1900-01-01", "2007-12-31"),
    ("2008-16", "2008-01-01", "2016-12-31"),
    ("2017-26", "2017-01-01", "2100-01-01"),
]

COMMON = ["trend", "vix", "vixts", "baa", "rv10", "fund", "usd", "infl"]
# Challenger inputs chosen AFTER the first run (for the current-forecast printout and the
# forward ledger proposal only): (vol state, event state); None = own-vol model only.
CHALLENGER = {"US_EQ": ("vix", None), "HYG": ("combo", "trend"), "GLD": ("gvz", "gvz")}
ASSETS = {
    "US_EQ": {
        "dd": {"1M": 0.05, "3M": 0.10},
        "extra": [],
        "combo": ["vix", "baa", "trend"],
    },
    "UST10": {
        "dd": {"1M": 0.03, "3M": 0.05},
        "extra": [],
        "combo": ["rv10", "vix", "infl"],
    },
    "HYG": {
        "dd": {"1M": 0.03, "3M": 0.05},
        "extra": [],
        "combo": ["vix", "baa", "trend"],
    },
    "GLD": {
        "dd": {"1M": 0.05, "3M": 0.10},
        "extra": ["gvz"],
        "combo": ["gvz", "usd", "trend"],
    },
    "CSI300": {
        "dd": {"1M": 0.08, "3M": 0.15},
        "extra": ["val"],
        "combo": ["val", "trend", "vix"],
    },
    "EWH": {
        "dd": {"1M": 0.06, "3M": 0.12},
        "extra": ["val"],
        "combo": ["vix", "trend", "usd"],
    },
}

pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 400)


# ---------------------------------------------------------------- cache and loaders


def _get(url: str, **params) -> requests.Response:
    """GET with polite retries (no custom headers: FRED refused a custom User-Agent before)."""
    for attempt in range(5):
        try:
            r = requests.get(url, params=params, timeout=60)
            r.raise_for_status()
            time.sleep(0.5)
            return r
        except requests.RequestException:
            if attempt == 4:
                raise
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("unreachable")


def _sibling(cache: Path, sub: str, name: str) -> Path | None:
    """Find a read-only copy of a file in the other probes' caches next to ours."""
    for sib in SIBLINGS:
        p = cache.parent / sib / sub / name
        if p.exists() and p.stat().st_size > 0:
            return p
    return None


def fetch(cache: Path) -> list[str]:
    """Fill the cache: copy from sibling caches when present, else download public files."""
    gaps = []
    (cache / "fred").mkdir(parents=True, exist_ok=True)
    for sid in FRED_IDS:
        path = cache / "fred" / f"{sid}.csv"
        if path.exists():
            continue
        src = _sibling(cache, "fred", f"{sid}.csv")
        if src is not None:
            shutil.copyfile(src, path)
        else:
            url = "https://fred.stlouisfed.org/graph/fredgraph.csv"
            path.write_text(_get(url, id=sid).text)
    (cache / "ff").mkdir(parents=True, exist_ok=True)
    path = cache / "ff" / FF_NAME
    if not path.exists():
        src = _sibling(cache, "ff", FF_NAME)
        if src is not None:
            shutil.copyfile(src, path)
        else:
            with zipfile.ZipFile(io.BytesIO(_get(FF_URL).content)) as z:
                path.write_bytes(z.read(FF_NAME))
    (cache / "ext").mkdir(parents=True, exist_ok=True)
    for name in EXT_FILES:
        path = cache / "ext" / name
        if path.exists():
            continue
        src = _sibling(cache, "ext", name)
        if src is not None:
            shutil.copyfile(src, path)
        else:
            gaps.append(
                f"{name}: not cached (AKShare source, run the CN/HK probe fetcher)"
            )
    return gaps


def fred(cache: Path, sid: str) -> pd.Series:
    d = pd.read_csv(cache / "fred" / f"{sid}.csv", na_values=".")
    d.columns = ["date", "v"]
    s = pd.Series(
        d["v"].astype(float).to_numpy(), index=pd.to_datetime(d["date"]), name=sid
    )
    return s.dropna().loc[LOAD_START:]


def ff_daily(cache: Path) -> pd.DataFrame:
    rows = []
    for line in (cache / "ff" / FF_NAME).read_text().splitlines():
        p = [x.strip() for x in line.split(",")]
        if len(p) == 5 and len(p[0]) == 8 and p[0].isdigit():
            rows.append((p[0], float(p[1]), float(p[4])))
    df = pd.DataFrame(rows, columns=["d", "mkt_rf", "rf"])
    df.index = pd.to_datetime(df["d"], format="%Y%m%d")
    return (df[["mkt_rf", "rf"]] / 100).loc[LOAD_START:]


def etf_closes(symbols: list[str]) -> pd.DataFrame:
    con = duckdb.connect()
    con.execute("SET memory_limit='1500MB'")
    names = ",".join(f"'{s}.US'" for s in symbols)
    df = con.execute(
        f"select symbol, session, adj_close from '{US_CLEAN}' where symbol in ({names}) "
        "and not coalesce(adj_imprecise, false) and adj_close > 0"
    ).df()
    con.close()
    wide = df.pivot(index="session", columns="symbol", values="adj_close")
    wide.columns = [c.removesuffix(".US") for c in wide.columns]
    wide.index = pd.to_datetime(wide.index)
    return wide.sort_index()


def latest_vintage(directory: Path) -> pd.DataFrame:
    d = pd.read_parquet(max(directory.glob("*.parquet")))
    d.index = pd.to_datetime(d["date"])
    return d.drop(columns="date")


# ---------------------------------------------------------------- point-in-time helpers


def known(s: pd.Series, bdays: int = 1, days: int = 0) -> pd.Series:
    """Re-date a series to the date it becomes usable (observation date + publication lag)."""
    out = s.dropna().copy()
    out.index = out.index + pd.offsets.BDay(bdays) + pd.Timedelta(days=days)
    return out[~out.index.duplicated(keep="last")].sort_index()


def monthly_release(s: pd.Series, lag_months: int = 1) -> pd.Series:
    """Monthly series dated at the start of the reference month -> usable lag_months after the
    reference month ends (CPI for October is used from the end of November)."""
    out = s.copy()
    out.index = out.index + pd.offsets.MonthEnd(0)
    return out.shift(lag_months, freq="ME")


def asof(s: pd.Series, dates: pd.DatetimeIndex) -> pd.Series:
    """Latest usable value at or before each date."""
    s = s.dropna().sort_index()
    return s.reindex(s.index.union(dates)).ffill().reindex(dates)


def expanding_pct(s: pd.Series, min_obs: int) -> pd.Series:
    """Percentile rank (0-100) of each value among strictly earlier values."""
    s = s.dropna()
    vals = s.to_numpy()
    out = np.full(len(vals), np.nan)
    hist = np.sort(vals[:0])
    for i, v in enumerate(vals):
        if i >= min_obs:
            out[i] = 100 * np.searchsorted(hist, v, side="right") / len(hist)
        hist = np.insert(hist, np.searchsorted(hist, v), v)
    return pd.Series(out, index=s.index)


def splice_dollar(cache: Path) -> pd.Series:
    old, new = fred(cache, "DTWEXM"), fred(cache, "DTWEXBGS")
    idx = old.index.union(new.index)
    lo = np.log(old).diff().reindex(idx)
    ln = np.log(new).diff().reindex(idx)
    chg = lo.where(idx < "2006-01-03", ln)
    return np.exp(chg.fillna(0).cumsum()) * 100


def par_price(c: np.ndarray, y: np.ndarray, n: float | np.ndarray) -> np.ndarray:
    """Price per 1 of a semiannual bond with annual coupon c, yield y, n years left."""
    m = 2 * np.asarray(n, dtype=float)
    v = (1 + y / 2) ** (-m)
    with np.errstate(divide="ignore", invalid="ignore"):
        p = np.where(np.abs(y) < 1e-9, 1 + c / 2 * m, c / y * (1 - v) + v)
    return p


def cm_bond_returns(yields_pct: pd.Series, maturity: float = 10.0) -> pd.Series:
    """Total return of a constant-maturity par bond rolled every observation: bought at par at
    y(t-1), repriced at y(t) with the elapsed time removed, plus accrued coupon."""
    y = yields_pct.dropna() / 100
    dt = y.index.to_series().diff().dt.days.to_numpy() / 365.25
    c = y.shift(1).to_numpy()
    p = par_price(c, y.to_numpy(), maturity - dt)
    return pd.Series(p - 1 + c * dt, index=y.index).iloc[1:]


# ---------------------------------------------------------------- data assembly


def load_returns(cache: Path) -> tuple[dict[str, pd.Series], dict]:
    """Daily simple total returns per target on its own calendar, plus unit checks."""
    checks = {}
    etf = etf_closes(["SPY", "IEF", "HYG", "GLD", "EWH"])
    ff = ff_daily(cache)
    us = ff["mkt_rf"] + ff["rf"]
    spy = etf["SPY"].pct_change().dropna()
    both = pd.concat([us, spy], axis=1, join="inner").dropna()
    checks["corr(French mkt, SPY) daily"] = float(both.corr().iloc[0, 1])
    us = pd.concat([us, spy.loc[spy.index > us.index[-1]]])
    checks["US_EQ French end / SPY splice to"] = (
        f"{ff.index[-1].date()} / {us.index[-1].date()}"
    )
    bond = cm_bond_returns(fred(cache, "DGS10"))
    ief = etf["IEF"].pct_change().dropna()
    both = pd.concat([bond, ief], axis=1, join="inner").dropna()
    checks["corr(rebuilt 10Y, IEF) daily"] = float(both.corr().iloc[0, 1])
    checks["beta(IEF on rebuilt 10Y)"] = float(
        np.cov(both.iloc[:, 1], both.iloc[:, 0])[0, 1] / both.iloc[:, 0].var()
    )
    csi = latest_vintage(CSINDEX / "H00300")["close"].dropna()
    rets = {
        "US_EQ": us,
        "UST10": bond,
        "HYG": etf["HYG"].dropna().pct_change().dropna(),
        "GLD": etf["GLD"].dropna().pct_change().dropna(),
        "CSI300": csi.pct_change().dropna(),
        "EWH": etf["EWH"].dropna().pct_change().dropna(),
    }
    for k, r in rets.items():
        # Holdout (audit 2026-12-02): the max is taken over 1993+ only.
        checks[f"{k} span / max |daily ret| 1993+"] = (
            f"{r.index[0].date()} to {r.index[-1].date()} / "
            f"{r.loc[HOLDOUT_START:].abs().max():.3f}"
        )
    return rets, checks


def ext_csv(cache: Path, name: str) -> pd.DataFrame | None:
    p = cache / "ext" / name
    return pd.read_csv(p) if p.exists() else None


def macro_features(cache: Path) -> dict[str, pd.Series]:
    """Daily module-state series re-dated to the day they become usable (index = usable date)."""
    f = {}
    vix = fred(cache, "VIXCLS")
    vxv = fred(cache, "VXVCLS")
    f["vix"] = known(np.log(vix))
    ratio = pd.concat([vix, vxv], axis=1, join="inner").dropna()
    f["vixts"] = known(np.log(ratio.iloc[:, 0] / ratio.iloc[:, 1]))
    f["baa"] = known(fred(cache, "BAA10Y").diff(63))
    y10 = fred(cache, "DGS10")
    f["rv10"] = known(np.log((y10.diff() * 100).rolling(21).std()))
    # Funding alert F6 (rates_fx probe): 5-day mean of 3M AA financial CP minus 3M bill > 50bp.
    cp, bill = fred(cache, "DCPF3M"), fred(cache, "DTB3")
    idx = cp.index.union(bill.index)
    spread = 100 * (cp.reindex(idx).ffill(limit=3) - bill.reindex(idx).ffill(limit=3))
    spread = spread.loc[cp.index[0] :]
    sm = spread.rolling(5).mean()
    f["fund"] = known((sm > 50).astype(float).where(sm.notna()))
    usd = splice_dollar(cache)
    f["usd"] = known(np.log(usd / usd.shift(63)), bdays=0, days=7)
    core = monthly_release(fred(cache, "CPILFESL"), 1)
    # Date-based 12-month change (audit 2026-12-02): October 2025 was never published, so a
    # positional shift(12) compared Nov 2025 - Oct 2026 with the month 13 months earlier.
    yoy = 100 * (core / core.shift(12, freq="ME") - 1)
    f["infl"] = (yoy > 3).astype(float).where(yoy.notna())
    f["_core_yoy"] = yoy.dropna()
    # GVZ: FRED value usable the next session; expanding percentile from 2008-06, min 252 obs.
    f["gvz"] = expanding_pct(known(fred(cache, "GVZCLS")), 252)
    f["_gvz_level"] = known(fred(cache, "GVZCLS"))
    lg = ext_csv(cache, "lg_pe_csi300.csv")
    if lg is not None:
        pe = pd.Series(
            lg["滚动市盈率"].astype(float).to_numpy(), index=pd.to_datetime(lg["日期"])
        ).dropna()
        pe = pe[pe > 0]
        # Month-end PE usable from the next session; percentile of month-end history, min 36.
        f["val_CSI300"] = known(expanding_pct(pe, 36))
        f["_pe_csi300"] = known(pe)
    gxl = ext_csv(cache, "hsi_gxl.csv")
    if gxl is not None:
        dy = pd.Series(
            gxl["股息率"].astype(float).to_numpy(), index=pd.to_datetime(gxl["日期"])
        ).dropna()
        dy = dy[(dy > 0) & (dy.index >= HOLDOUT_START)]
        # Month-end value used only from the end of the following month (one-month lag). Snap
        # to month end first: leap-year Feb-28 rows would otherwise collide with January.
        dy.index = dy.index + pd.offsets.MonthEnd(0) + pd.offsets.MonthEnd(1)
        f["val_EWH"] = 100 - expanding_pct(dy, 36)
        f["_dy_hsi"] = dy
    return f


def asset_frame(
    name: str, r: pd.Series, feats: dict[str, pd.Series], h: int, dd: float
) -> pd.DataFrame:
    """Weekly decision rows for one target and horizon: targets, own vol, module states."""
    r = r.sort_index()
    lr = np.log1p(r)
    days = lr.index
    sq = lr**2
    d = pd.DataFrame(index=days)
    for k, n in (("rv_w", 5), ("rv_m", 21), ("rv_q", 63)):
        d[k] = np.sqrt(252 * sq.rolling(n).mean())
    logp = lr.cumsum()
    sma = np.exp(logp).rolling(200).mean()
    d["trend"] = (np.exp(logp) < sma).astype(float).where(sma.notna())
    # Weekly decision dates: last session of each W-FRI week on this calendar.
    wk = pd.Series(days, index=days).groupby(days.to_period("W-FRI")).max()
    dec = pd.DatetimeIndex(wk.to_numpy())
    pos = days.get_indexer(dec)
    w = d.loc[dec].copy()
    lp = logp.to_numpy()
    sqa = sq.to_numpy()
    n = len(days)
    fwd_rv = np.full(len(dec), np.nan)
    fwd_dd = np.full(len(dec), np.nan)
    end = np.full(len(dec), np.datetime64("NaT", "ns"), dtype="datetime64[ns]")
    for i, p in enumerate(pos):
        if p + h < n:
            fwd_rv[i] = np.sqrt(252 / h * sqa[p + 1 : p + h + 1].sum())
            path = lp[p + 1 : p + h + 1] - lp[p]
            peak = np.maximum.accumulate(np.maximum(path, 0.0))
            fwd_dd[i] = np.exp(path - peak).min() - 1
            end[i] = days[p + h].to_datetime64()
    w["y_vol"] = np.log(fwd_rv)
    w["fwd_rv"] = fwd_rv
    w["fwd_dd"] = fwd_dd
    w["y_evt"] = np.where(np.isnan(fwd_dd), np.nan, (fwd_dd <= -dd).astype(float))
    w["end"] = end
    w["lrv_avg"] = np.log((w["rv_w"] + w["rv_m"] + w["rv_q"]) / 3)
    for k in ("rv_w", "rv_m", "rv_q"):
        w["l" + k] = np.log(w[k].clip(lower=1e-4))
    for k in COMMON:
        if k != "trend":
            w[k] = asof(feats[k], dec)
    if name == "GLD":
        w["gvz"] = asof(feats["gvz"], dec)
    if f"val_{name}" in feats:
        w["val"] = asof(feats[f"val_{name}"], dec)
    # Rows before the holdout start never enter fits or statistics.
    return w.loc[w.index >= HOLDOUT_START]


def add_combo(w: pd.DataFrame, comps: list[str]) -> pd.Series:
    """Equal-weight mean of expanding z-scores (history up to t-1, min 52 weekly obs)."""
    zs = []
    for c in comps:
        x = w[c]
        valid = x.dropna()
        mu = valid.expanding(52).mean().shift(1)
        sd = valid.expanding(52).std().shift(1)
        zs.append(((valid - mu) / sd.replace(0, np.nan)).reindex(w.index))
    return pd.concat(zs, axis=1).mean(axis=1, skipna=False)


# ---------------------------------------------------------------- models


MIN_CLASS = 5  # fewer events (or non-events) than this in training -> use the base rate


def logit_fit(X: np.ndarray, y: np.ndarray, b0: np.ndarray | None) -> np.ndarray:
    """Ridge logistic regression by damped Newton (backtracking on the penalised
    log-likelihood). Slopes carry the ridge penalty; the intercept a tiny one for stability."""
    k = X.shape[1]
    pen = np.full(k, RIDGE)
    pen[0] = 1e-4
    ybar = np.clip(y.mean(), 1e-3, 1 - 1e-3)

    def obj(b: np.ndarray) -> float:
        z = X @ b
        return float(y @ z - np.logaddexp(0, z).sum() - 0.5 * pen @ (b * b))

    start = np.zeros(k)
    start[0] = np.log(ybar / (1 - ybar))
    b = start if b0 is None or not np.all(np.isfinite(b0)) else b0.copy()
    if obj(b) < obj(start):
        b = start
    f_old = obj(b)
    for _ in range(50):
        p = 1 / (1 + np.exp(-np.clip(X @ b, -35, 35)))
        g = X.T @ (y - p) - pen * b
        hess = (X * (p * (1 - p))[:, None]).T @ X + np.diag(pen)
        step = np.linalg.solve(hess, g)
        a = 1.0
        while a > 1e-6:
            f_new = obj(b + a * step)
            if f_new >= f_old - 1e-12:
                break
            a /= 2
        b = b + a * step
        if abs(f_new - f_old) < 1e-10 or np.max(np.abs(a * step)) < 1e-8:
            break
        f_old = f_new
    return b


def logit_predict(
    Z: np.ndarray, yt: np.ndarray, zi: np.ndarray, b0
) -> tuple[float, object]:
    """Probability for one row; base rate when either class is too rare to fit a slope."""
    pos = yt.sum()
    if pos < MIN_CLASS or len(yt) - pos < MIN_CLASS:
        return float(yt.mean()), None
    b = logit_fit(Z, yt, b0)
    return float(1 / (1 + np.exp(-np.clip(zi @ b, -35, 35)))), b


def oos_forecasts(w: pd.DataFrame, xcols: list[str], kind: str) -> pd.DataFrame:
    """Expanding-window, refit-weekly forecasts. kind: 'vol' (OLS of log fwd RV), 'logit'
    (event probability) or 'rate' (event base rate). A row trains only once end <= t."""
    dates = w.index.to_numpy()
    end = w["end"].to_numpy()
    ycol = "y_vol" if kind == "vol" else "y_evt"
    y = w[ycol].to_numpy()
    X = w[xcols].to_numpy() if xcols else np.zeros((len(w), 0))
    ok = ~np.isnan(X).any(axis=1)
    has_y = ~np.isnan(y)
    out = np.full(len(w), np.nan)
    out_var = np.full(len(w), np.nan)
    b_prev = None
    for i in range(len(w)):
        if not ok[i]:
            continue
        tr = ok & has_y & (end <= dates[i])
        idx = np.flatnonzero(tr)
        if len(idx) < MIN_TRAIN:
            continue
        yt = y[idx]
        if kind == "rate":
            out[i] = yt.mean()
            continue
        Xt = X[idx]
        mu, sd = Xt.mean(axis=0), Xt.std(axis=0)
        sd[sd == 0] = 1.0
        Z = np.column_stack([np.ones(len(idx)), (Xt - mu) / sd])
        zi = np.concatenate([[1.0], (X[i] - mu) / sd])
        if kind == "vol":
            beta, *_ = np.linalg.lstsq(Z, yt, rcond=None)
            res = yt - Z @ beta
            s2 = res.var(ddof=Z.shape[1])
            out[i] = zi @ beta
            out_var[i] = np.exp(2 * out[i] + 2 * s2)
        else:
            out[i], b_prev = logit_predict(Z, yt, zi, b_prev)
    res = pd.DataFrame({"f": out}, index=w.index)
    if kind == "vol":
        res["var"] = out_var
    else:
        res["f"] = res["f"].clip(1e-4, 1 - 1e-4)
    return res


def fit_now(w: pd.DataFrame, xcols: list[str], kind: str) -> tuple[float, float]:
    """Forecast at the last row using every row whose forward window has closed."""
    last = w.iloc[[-1]]
    t = last.index[0]
    ycol = "y_vol" if kind == "vol" else "y_evt"
    tr = w[(w["end"] <= t) & w[ycol].notna()].dropna(subset=xcols)
    if kind == "rate":
        return float(tr[ycol].mean()), np.nan
    if last[xcols].isna().any(axis=None) or len(tr) < MIN_TRAIN:
        return np.nan, np.nan
    Xt = tr[xcols].to_numpy()
    mu, sd = Xt.mean(axis=0), Xt.std(axis=0)
    sd[sd == 0] = 1.0
    Z = np.column_stack([np.ones(len(tr)), (Xt - mu) / sd])
    zi = np.concatenate([[1.0], (last[xcols].to_numpy()[0] - mu) / sd])
    yt = tr[ycol].to_numpy()
    if kind == "vol":
        beta, *_ = np.linalg.lstsq(Z, yt, rcond=None)
        s2 = (yt - Z @ beta).var(ddof=Z.shape[1])
        return float(np.sqrt(np.exp(2 * zi @ beta + 2 * s2))), np.nan
    return logit_predict(Z, yt, zi, None)[0], np.nan


# ---------------------------------------------------------------- statistics


def nw_t(d: np.ndarray, lag: int) -> float:
    """t-statistic of the mean of d with a Newey-West (Bartlett) standard error."""
    d = d[~np.isnan(d)]
    n = len(d)
    if n < 20:
        return np.nan
    e = d - d.mean()
    s = e @ e / n
    for k in range(1, min(lag, n - 1) + 1):
        s += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n
    return float(d.mean() / np.sqrt(s / n)) if s > 0 else np.nan


def nq_t(d: np.ndarray, q: int) -> float:
    """Conservative t of the mean of d: iid standard error with n/q effective observations."""
    d = d[~np.isnan(d)]
    if len(d) < 20 or d.std(ddof=1) == 0:
        return np.nan
    return float(d.mean() / (d.std(ddof=1) / np.sqrt(len(d) / q)))


def dummy_t(y: np.ndarray, on: np.ndarray, lag: int) -> float:
    """Newey-West t of the slope in y = a + b * on (difference of means, serial correlation)."""
    if on.sum() < 5 or (~on).sum() < 5:
        return np.nan
    X = np.column_stack([np.ones(len(y)), on.astype(float)])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    u = y - X @ beta
    n = len(y)
    xu = X * u[:, None]
    s = xu.T @ xu / n
    for k in range(1, min(lag, n - 1) + 1):
        g = xu[k:].T @ xu[:-k] / n
        s += (1 - k / (lag + 1)) * (g + g.T)
    xxi = np.linalg.inv(X.T @ X / n)
    v = xxi @ s @ xxi / n
    return float(beta[1] / np.sqrt(v[1, 1])) if v[1, 1] > 0 else np.nan


def qlike(rv2: np.ndarray, f2: np.ndarray) -> np.ndarray:
    x = rv2 / f2
    return x - np.log(x) - 1


def block_boot_skill(
    lb: np.ndarray, lc: np.ndarray, block: int, seed: int = 7
) -> tuple:
    """95% circular block-bootstrap interval of skill = 1 - mean(lc)/mean(lb)."""
    rng = np.random.default_rng(seed)
    n = len(lb)
    nb = int(np.ceil(n / block))
    out = np.empty(N_BOOT)
    for j in range(N_BOOT):
        starts = rng.integers(0, n, nb)
        idx = ((starts[:, None] + np.arange(block)[None, :]) % n).ravel()[:n]
        out[j] = 1 - lc[idx].mean() / lb[idx].mean()
    return float(np.percentile(out, 2.5)), float(np.percentile(out, 97.5))


def sub_mask(index: pd.DatetimeIndex, lo: str, hi: str) -> np.ndarray:
    return np.asarray((index >= lo) & (index <= hi))


# ---------------------------------------------------------------- evaluation


def eval_vol(w: pd.DataFrame, base: pd.DataFrame, cand: pd.DataFrame, hz: str) -> dict:
    m = base["f"].notna() & cand["f"].notna() & w["y_vol"].notna()
    y = w.loc[m, "y_vol"].to_numpy()
    rv2 = np.exp(2 * y)
    fb, fc = base.loc[m, "f"].to_numpy(), cand.loc[m, "f"].to_numpy()
    vb, vc = base.loc[m, "var"].to_numpy(), cand.loc[m, "var"].to_numpy()
    # Benchmark for baseline R2: expanding mean of the realised log vol known at t.
    ybar = expanding_known_mean(w, "y_vol").loc[m].to_numpy()
    qb, qc = qlike(rv2, vb), qlike(rv2, vc)
    mse_b, mse_c = (y - fb) ** 2, (y - fc) ** 2
    row = {
        "n": int(m.sum()),
        "from": w.index[m][0].date() if m.any() else None,
        "R2_base": 1 - mse_b.mean() / np.nanmean((y - ybar) ** 2),
        "R2_gain": 1 - mse_c.mean() / mse_b.mean(),
        "QL_base": qb.mean(),
        "dQL%": 100 * (qc.mean() / qb.mean() - 1),
        "t_QL": nw_t(qb - qc, NW_LAG[hz]),
        "t_MSE": nw_t(mse_b - mse_c, NW_LAG[hz]),
        "t_QL_nq": nq_t(qb - qc, OVERLAP[hz]),
    }
    idx = w.index[m]
    for lab, lo, hi in SUBPERIODS:
        s = sub_mask(idx, lo, hi)
        if s.sum() >= 52:
            row[f"dQL% {lab}"] = 100 * (qc[s].mean() / qb[s].mean() - 1)
            row[f"t {lab}"] = nw_t(qb[s] - qc[s], NW_LAG[hz])
    return row


def expanding_known_mean(w: pd.DataFrame, ycol: str) -> pd.Series:
    """Mean of all targets whose window closed by t (the naive no-information forecast)."""
    dates = w.index.to_numpy()
    end = w["end"].to_numpy()
    y = w[ycol].to_numpy()
    order = np.argsort(end)
    end_sorted = end[order]
    y_sorted = y[order]
    valid = ~np.isnat(end_sorted)
    cs = np.cumsum(np.where(valid, y_sorted, 0.0))
    cnt = np.cumsum(valid)
    k = np.searchsorted(end_sorted[valid], dates, side="right")
    out = np.where(
        k > 0,
        cs[np.maximum(k - 1, 0)] / np.maximum(cnt[np.maximum(k - 1, 0)], 1),
        np.nan,
    )
    return pd.Series(out, index=w.index)


def eval_evt(
    w: pd.DataFrame,
    rate: pd.DataFrame,
    ov: pd.DataFrame,
    cand: pd.DataFrame | None,
    hz: str,
) -> dict:
    c = ov if cand is None else cand
    m = rate["f"].notna() & ov["f"].notna() & c["f"].notna() & w["y_evt"].notna()
    y = w.loc[m, "y_evt"].to_numpy()
    br = (rate.loc[m, "f"].to_numpy() - y) ** 2
    bo = (ov.loc[m, "f"].to_numpy() - y) ** 2
    bc = (c.loc[m, "f"].to_numpy() - y) ** 2
    row = {
        "n": int(m.sum()),
        "from": w.index[m][0].date() if m.any() else None,
        "event%": 100 * y.mean(),
        "B_rate": br.mean(),
        "B_ov": bo.mean(),
        "BSS_ov_vs_rate": 1 - bo.mean() / br.mean(),
    }
    if cand is not None:
        lo, hi = block_boot_skill(bo, bc, BLOCK[hz])
        row.update(
            {
                "B_cand": bc.mean(),
                "BSS_vs_rate": 1 - bc.mean() / br.mean(),
                "BSS_vs_ov": 1 - bc.mean() / bo.mean(),
                "CI_lo": lo,
                "CI_hi": hi,
                "t_vs_ov": nw_t(bo - bc, NW_LAG[hz]),
                "t_nq_vs_ov": nq_t(bo - bc, OVERLAP[hz]),
            }
        )
        idx = w.index[m]
        for lab, a, b in SUBPERIODS:
            s = sub_mask(idx, a, b)
            if s.sum() >= 52 and y[s].sum() > 0:
                row[f"BSS {lab}"] = 1 - bc[s].mean() / bo[s].mean()
    return row


def reliability(w: pd.DataFrame, fc: pd.DataFrame, label: str) -> pd.DataFrame:
    m = fc["f"].notna() & w["y_evt"].notna()
    p, y = fc.loc[m, "f"], w.loc[m, "y_evt"]
    bins = pd.cut(p, [0, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0], include_lowest=True)
    g = pd.DataFrame({"p": p, "y": y, "bin": bins}).groupby("bin", observed=True)
    t = g.agg(n=("y", "size"), mean_fcst=("p", "mean"), obs_freq=("y", "mean"))
    t.insert(0, "model", label)
    return t


# ---------------------------------------------------------------- overlay


def overlay(
    r: pd.Series, w: pd.DataFrame, fcs: dict[str, pd.DataFrame], start: pd.Timestamp
) -> pd.DataFrame:
    """Weekly vol-target overlay; weight decided at t from sqrt(variance forecast), traded at
    the close of t+1, earning returns from t+2 to the next weight change."""
    r = r.sort_index()
    rv21 = np.sqrt(252 * (np.log1p(r) ** 2).rolling(21).mean())
    tgt = rv21.loc[HOLDOUT_START:].expanding(252).median()
    rows = {}
    end = r.index[-1]
    common = None
    for f in fcs.values():
        ok = f["var"].dropna().index
        common = ok if common is None else common.intersection(ok)
    common = common[common >= start]
    days = r.loc[common[0] :].index
    variants = {"buy&hold": None, **fcs}
    for name, f in variants.items():
        if f is None:
            wt = pd.Series(1.0, index=common)
        else:
            sig = np.sqrt(f.loc[common, "var"])
            wt = np.minimum(1.0, asof(tgt, common) / sig)
        daily_w = wt.reindex(days).ffill().shift(2)  # decided at t, earns from t+2
        daily_w = daily_w.fillna(0.0) if name != "buy&hold" else daily_w.fillna(1.0)
        cost = 0.001 * daily_w.diff().abs().fillna(0.0)
        ret = (daily_w * r.loc[days] - cost).loc[days[2] : end]
        wealth = (1 + ret).cumprod()
        mdd = (wealth / wealth.cummax() - 1).min()
        ann = wealth.iloc[-1] ** (252 / len(ret)) - 1
        vol = ret.std() * np.sqrt(252)
        lr = np.log1p(ret)
        blocks = np.arange(len(lr)) // 21
        m_vol = np.sqrt(252 * (lr**2).groupby(blocks).mean())
        roll = np.sqrt(252 * (lr**2).rolling(21).mean())
        rows[name] = {
            "from": days[0].date(),
            "ann_ret%": 100 * ann,
            "vol%": 100 * vol,
            "ret/vol": ann / vol,
            "maxDD%": 100 * mdd,
            "avg_w": daily_w.loc[ret.index].mean(),
            "sd_21d_vol%": 100 * m_vol.std(),
            "p95_21d_vol%": 100 * roll.quantile(0.95),
        }
    return pd.DataFrame(rows).T


# ---------------------------------------------------------------- main


def show(title: str, df: pd.DataFrame, digits: int = 3) -> None:
    print(f"\n=== {title} ===")
    if df is None or len(df) == 0:
        print("  (empty)")
        return
    print(df.round(digits).to_string())


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: .venv/bin/python notebooks/risk_forecast_probe.py <cache_dir>")
    cache = Path(sys.argv[1])
    cache.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    gaps = fetch(cache)
    for g in gaps:
        print("GAP:", g)
    rets, checks = load_returns(cache)
    feats = macro_features(cache)
    print("=== Data checks ===")
    for k, v in checks.items():
        print(f"  {k}: {v if isinstance(v, str) else round(v, 4)}")
    for k in ["vix", "vixts", "baa", "rv10", "fund", "usd", "infl", "gvz"]:
        s = feats[k].dropna()
        print(
            f"  feature {k}: usable {s.index[0].date()} to {s.index[-1].date()}, "
            f"last {s.iloc[-1]:.3f}, median since 1993 {s.loc['1993':].median():.3f}"
        )
    for k in ["val_CSI300", "val_EWH"]:
        if k in feats:
            s = feats[k].dropna()
            print(
                f"  feature {k}: usable {s.index[0].date()} to {s.index[-1].date()}, last {s.iloc[-1]:.1f}"
            )
    fund = feats["fund"].dropna()
    print(f"  funding alert F6 share of days on since 1997: {100 * fund.mean():.1f}%")

    vol_rows, evt_rows, base_rows, rel_tabs, ov_tabs, now_rows = [], [], [], [], [], []
    store = {}
    for name, spec in ASSETS.items():
        states = COMMON + spec["extra"]
        for hz, h in HORIZONS.items():
            w = asset_frame(name, rets[name], feats, h, spec["dd"][hz])
            w["combo"] = add_combo(w, spec["combo"])
            har = ["lrv_w", "lrv_m", "lrv_q"]
            base_v = oos_forecasts(w, har, "vol")
            rate = oos_forecasts(w, [], "rate")
            ov = oos_forecasts(w, ["lrv_avg"], "logit")
            # Baseline-only rows (baseline quality on its own full OOS sample).
            br = eval_evt(w, rate, ov, None, hz)
            m = base_v["f"].notna() & w["y_vol"].notna()
            ybar = expanding_known_mean(w, "y_vol").loc[m]
            br.update(
                {
                    "asset": name,
                    "h": hz,
                    "R2_HAR_vs_mean": 1
                    - ((w.loc[m, "y_vol"] - base_v.loc[m, "f"]) ** 2).mean()
                    / ((w.loc[m, "y_vol"] - ybar) ** 2).mean(),
                }
            )
            base_rows.append(br)
            cands = {}
            for s in states + ["combo"]:
                cv = oos_forecasts(w, har + [s], "vol")
                ce = oos_forecasts(w, ["lrv_avg", s], "logit")
                cands[s] = (cv, ce)
                rv = eval_vol(w, base_v, cv, hz)
                rv.update({"asset": name, "h": hz, "state": s})
                vol_rows.append(rv)
                re_ = eval_evt(w, rate, ov, ce, hz)
                re_.update({"asset": name, "h": hz, "state": s})
                evt_rows.append(re_)
            rel_tabs.append(
                pd.concat(
                    [
                        reliability(w, ov, "own-vol"),
                        reliability(w, cands["combo"][1], "combo"),
                    ]
                ).assign(asset=name, h=hz)
            )
            store[(name, hz)] = (w, base_v, rate, ov, cands)
            # Current forecasts (fit on every closed window).
            now = {"asset": name, "h": hz, "date": w.index[-1].date()}
            now["RV_q now %"] = 100 * w["rv_q"].iloc[-1]
            now["vol HAR %"] = 100 * fit_now(w, har, "vol")[0]
            now["vol combo %"] = 100 * fit_now(w, har + ["combo"], "vol")[0]
            now["median fwd vol %"] = 100 * w["fwd_rv"].median()
            now["DD thr"] = f"-{100 * spec['dd'][hz]:.0f}%"
            now["P base rate"] = fit_now(w, [], "rate")[0]
            now["P own-vol"] = fit_now(w, ["lrv_avg"], "logit")[0]
            now["P combo"] = fit_now(w, ["lrv_avg", "combo"], "logit")[0]
            cv, ce = CHALLENGER.get(name, (None, None))
            now["challenger"] = f"{cv or '-'}/{ce or '-'}"
            now["vol chall. %"] = (
                100 * fit_now(w, har + [cv], "vol")[0] if cv else np.nan
            )
            now["P chall."] = fit_now(w, ["lrv_avg", ce], "logit")[0] if ce else np.nan
            now_rows.append(now)
        print(f"  ... {name} done ({time.time() - t0:.0f}s)")

    vol = pd.DataFrame(vol_rows).set_index(["asset", "h", "state"])
    evt = pd.DataFrame(evt_rows).set_index(["asset", "h", "state"])
    base = pd.DataFrame(base_rows).set_index(["asset", "h"])
    show(
        "Baselines: HAR OOS R2 of log vol vs expanding mean; event Brier of base rate and own-vol logit",
        base[
            [
                "n",
                "from",
                "R2_HAR_vs_mean",
                "event%",
                "B_rate",
                "B_ov",
                "BSS_ov_vs_rate",
            ]
        ],
    )
    show(
        "Volatility: baseline + one state vs HAR baseline (positive R2_gain / negative dQL% = better)",
        vol,
    )
    show("Events: own-vol + one state vs own-vol logit (BSS_vs_ov > 0 = better)", evt)

    # Compact grids for the note.
    for hz in HORIZONS:
        g = vol.xs(hz, level="h")["dQL%"].unstack("asset")
        tq = vol.xs(hz, level="h")["t_QL"].unstack("asset")
        show(f"Grid dQL% (vol, {hz}); NW t below", g, 1)
        show(f"Grid t_QL (vol, {hz})", tq, 1)
        ge = evt.xs(hz, level="h")["BSS_vs_ov"].unstack("asset") * 100
        te = evt.xs(hz, level="h")["t_vs_ov"].unstack("asset")
        show(f"Grid BSS vs own-vol % (events, {hz})", ge, 1)
        show(f"Grid t vs own-vol (events, {hz})", te, 1)

    passed_v = vol[(vol["t_QL"] >= 2)]
    passed_e = evt[(evt["t_vs_ov"] >= 2)]
    show("Vol candidates with NW t_QL >= 2", passed_v)
    show("Event candidates with NW t >= 2", passed_e)
    print(
        f"\n  count |t|>=2 (either sign): vol {int((vol['t_QL'].abs() >= 2).sum())} of {len(vol)}, "
        f"events {int((evt['t_vs_ov'].abs() >= 2).sum())} of {len(evt)}"
    )

    show("Reliability (own-vol logit vs combo logit)", pd.concat(rel_tabs))

    # Overlay, two blocks on their own common windows: (a) HAR vs the pre-specified combo;
    # (b) HAR vs the single state with the highest 1M QLIKE t (ex-post selection, optimistic).
    # Changed after the first run: selection by t instead of the lowest dQL%, because dQL% on
    # unequal samples picked short-sample states (vixts) over long-sample ones.
    for name in ASSETS:
        w, base_v, rate, ov, cands = store[(name, "1M")]
        v1 = vol.xs((name, "1M"), level=("asset", "h")).drop(index="combo")
        best = v1["t_QL"].idxmax()
        tab_a = overlay(
            rets[name], w, {"HAR": base_v, "combo": cands["combo"][0]}, HOLDOUT_START
        )
        tab_b = overlay(
            rets[name],
            w,
            {"HAR": base_v, f"best:{best} (ex post)": cands[best][0]},
            HOLDOUT_START,
        ).drop(index="buy&hold")
        ov_tabs.append(
            pd.concat([tab_a.assign(block="a"), tab_b.assign(block="b")]).assign(
                asset=name
            )
        )
    show(
        "Vol-target overlay (weekly, min(1, target/sigma_1M), 10bp; block a: HAR vs combo, "
        "block b: HAR vs ex-post best state, each on its own common window)",
        pd.concat(ov_tabs),
        3,
    )

    # Label restatement check (added after the first run; descriptive). For the labels cited by
    # the module notes: the raw contrast, then the contrast of the OOS baseline RESIDUAL
    # (realised minus own-vol forecast). If the label only restates vol clustering, the residual
    # contrast is near zero.
    rows = []
    checks = [
        ("US_EQ", "1M", "VIX>=30", "vix", lambda x: x >= np.log(30)),
        ("US_EQ", "1M", "VIX/VIX3M>1", "vixts", lambda x: x > 0),
        ("US_EQ", "3M", "VIX>=30", "vix", lambda x: x >= np.log(30)),
        ("GLD", "1M", "GVZ pct>90", "gvz", lambda x: x > 90),
        ("GLD", "3M", "GVZ pct>90", "gvz", lambda x: x > 90),
        ("HYG", "1M", "VIX>=30", "vix", lambda x: x >= np.log(30)),
        ("UST10", "1M", "RV10 > expanding 80th pct", "rv10", None),
        ("CSI300", "3M", "val pct>66.7", "val", lambda x: x > 200 / 3),
        ("EWH", "3M", "VIX>=30", "vix", lambda x: x >= np.log(30)),
    ]
    for name, hz, lab, col, fn in checks:
        w, base_v, rate, ov, cands = store[(name, hz)]
        x = w[col]
        if fn is None:
            thr = x.dropna().expanding(156).quantile(0.8).shift(1).reindex(w.index)
            flag = (x > thr).astype(float).where(thr.notna() & x.notna())
        else:
            flag = fn(x).astype(float).where(x.notna())
        m = base_v["f"].notna() & ov["f"].notna() & w["y_vol"].notna() & flag.notna()
        f_on = flag[m].astype(bool)
        y_v, f_v = w.loc[m, "y_vol"], base_v.loc[m, "f"]
        y_e, p_e = w.loc[m, "y_evt"], ov.loc[m, "f"]
        res_v = y_v - f_v
        on, off = f_on, ~f_on
        rows.append(
            {
                "asset": name,
                "h": hz,
                "label": lab,
                "n_on": int(on.sum()),
                "n_off": int(off.sum()),
                "fwd vol on %": 100 * np.exp(y_v[on]).mean(),
                "fwd vol off %": 100 * np.exp(y_v[off]).mean(),
                "HAR fcst on %": 100 * np.exp(f_v[on]).mean(),
                "resid logvol on-off": res_v[on].mean() - res_v[off].mean(),
                "t resid": dummy_t(res_v.to_numpy(), on.to_numpy(), NW_LAG[hz]),
                "event on %": 100 * y_e[on].mean(),
                "event off %": 100 * y_e[off].mean(),
                "own-vol P on %": 100 * p_e[on].mean(),
                "event-P on (pp)": 100 * (y_e[on] - p_e[on]).mean(),
                "event-P off (pp)": 100 * (y_e[off] - p_e[off]).mean(),
            }
        )
    show(
        "Label restatement check (OOS sample; resid = realised log vol minus HAR forecast; "
        "event-P = realised event minus own-vol probability)",
        pd.DataFrame(rows).set_index(["asset", "h", "label"]),
        3,
    )
    for name in ["US_EQ", "GLD"]:
        w = store[(name, "1M")][0]
        other = "vix" if name == "US_EQ" else "gvz"
        cc = w[["lrv_m", "lrv_avg", other]].dropna().corr()
        print(
            f"  corr {name}: {other} vs log RV_m {cc.loc[other, 'lrv_m']:.2f}, vs log own-vol avg {cc.loc[other, 'lrv_avg']:.2f}"
        )

    # Current state inputs and forecasts.
    print(
        "\n=== Current module states (usable as of the last session of each target) ==="
    )
    for name, spec in ASSETS.items():
        w = store[(name, "1M")][0]
        last = w.iloc[-1]
        cols = ["rv_w", "rv_m", "rv_q", *COMMON, *spec["extra"], "combo"]
        vals = ", ".join(f"{c}={last[c]:.3f}" for c in cols if c in last.index)
        print(f"  {name} {w.index[-1].date()}: {vals}")
    print(
        f"  levels: VIX {np.exp(feats['vix'].iloc[-1]):.2f}, GVZ {feats['_gvz_level'].iloc[-1]:.2f}"
        + (
            f", CSI300 PE {feats['_pe_csi300'].iloc[-1]:.2f}"
            if "_pe_csi300" in feats
            else ""
        )
        + (f", HSI DY {feats['_dy_hsi'].iloc[-1]:.2f}%" if "_dy_hsi" in feats else "")
        + f", core CPI y/y {feats['_core_yoy'].iloc[-1]:.2f}% (usable "
        f"{feats['_core_yoy'].index[-1].date()})"
    )
    show(
        "CURRENT RISK FORECASTS (vol annualised %; P = probability of maxDD <= threshold within h)",
        pd.DataFrame(now_rows).set_index(["asset", "h"]),
        3,
    )
    print(f"\nRuntime {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
