"""Exploratory probe of the proposed rates / FX / money monitoring module.

NOT preregistered. Every number is exploratory and must not go into ledger/experiments. The design
under test is section 8 of docs/macro-modules/rates_fx_money_module.md; the results note is
docs/macro-modules/rates_fx_empirical.md (test list written before the first run).

Tests
  T1 duration timing (trend, carry, equity, commodity, vote) on a rebuilt constant-maturity 10Y
  T2 dollar predictability and the dollar state as a conditioning variable
  T3 realised 10Y rates volatility as a state label, against VIX
  T4 funding / dollar-liquidity alerts with a month-end filter, listed since 2018
  T5 policy-stance labels (2Y - fed funds, real policy rate)
  T6 real-time inflation-regime rules for the sign of the stock-bond correlation
  T7 China / HK block information coefficients
  T8 structure: are the three proposed scores distinct?
  and finally the module's current state.

Holdout: no statistic uses bond, dollar or US-equity data before 1993-01 (1973-1992 reserved).
Point in time: FRED daily series usable the next business day, H.10 FX / dollar 7 days after the
observation, H.4.1 weekly reserves the Friday after the Wednesday, monthly CPI one month later.
Inputs are public (FRED fredgraph.csv, Ken French factors, HKMA API, ChinaMoney FR007 history)
plus local data (US ETF closes, CSI total-return indices, Eastmoney yields).

Usage (repository root):  .venv/bin/python notebooks/rates_fx_module_probe.py <cache_dir>
"""

from __future__ import annotations

import io
import json
import math
import sys
import time
import warnings
import zipfile
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import requests

FRED_IDS = [
    "DGS10",
    "DGS2",
    "DGS3MO",
    "DTB3",
    "DTB4WK",
    "DFF",
    "EFFR",
    "IORB",
    "IOER",
    "SOFR",
    "SOFR99",
    "RPONTTLD",  # billions of dollars
    "RRPONTTLD",  # billions of dollars
    "WRESBAL",  # millions of dollars, week average ending Wednesday
    "DCPF3M",
    "DTWEXM",
    "DTWEXBGS",
    "DEXCHUS",
    "DEXHKUS",
    "DEXJPUS",
    "VIXCLS",
    "BAA10Y",
    "DCOILWTICO",
    "CPIAUCSL",
    "CPILFESL",
    "DFII10",
    "THREEFYTP10",
    "IR3TIB01USM156N",
    "IR3TIB01DEM156N",
    "IR3TIB01GBM156N",
    "IR3TIB01CAM156N",
    "IR3TIB01JPM156N",
]
FF_BASE = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
FF_FILES = {
    "F-F_Research_Data_Factors.csv": "F-F_Research_Data_Factors_CSV.zip",
    "F-F_Research_Data_Factors_daily.csv": "F-F_Research_Data_Factors_daily_CSV.zip",
}
HKMA_URL = (
    "https://api.hkma.gov.hk/public/market-data-and-statistics/"
    "daily-monetary-statistics/daily-figures-interbank-liquidity"
)
CFETS_URL = "https://www.chinamoney.com.cn/ags/ms/cm-u-bk-currency/FrrHis"
US_CLEAN = Path("data/market/us/clean/daily.parquet")
CSI300_TR = Path("data/macro/csindex/H00300")
CSIDIV_TR = Path("data/macro/csindex/H00922")
CN_YIELDS = Path("data/macro/eastmoney/treasury_yields")
ETFS = ["SPY", "IEF", "TLT", "LQD", "HYG", "EEM", "FXI", "ASHR", "EWH", "GLD"]

HOLDOUT_END = "1992-12-31"
EVAL_START = "1993-01-31"
SEED = 20261202

warnings.filterwarnings("ignore", message="Sorting by default")
warnings.filterwarnings("ignore", category=pd.errors.PerformanceWarning)
pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 200)


# ---------------------------------------------------------------- downloads and loaders


def _get(url: str, **params) -> requests.Response:
    """GET with a few polite retries (FRED occasionally drops connections)."""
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


def fetch(cache: Path) -> list[str]:
    """Download missing public files into the cache; return a list of unreachable sources."""
    gaps = []
    (cache / "fred").mkdir(parents=True, exist_ok=True)
    for sid in FRED_IDS:
        path = cache / "fred" / f"{sid}.csv"
        if not path.exists():
            path.write_text(
                _get("https://fred.stlouisfed.org/graph/fredgraph.csv", id=sid).text
            )
    (cache / "ff").mkdir(parents=True, exist_ok=True)
    for name, zname in FF_FILES.items():
        path = cache / "ff" / name
        if not path.exists():
            with zipfile.ZipFile(io.BytesIO(_get(FF_BASE + zname).content)) as z:
                path.write_bytes(z.read(name))
    hk = cache / "hkma" / "liquidity.json"
    if not hk.exists():
        hk.parent.mkdir(parents=True, exist_ok=True)
        try:
            records, offset = [], 0
            while True:
                d = _get(
                    HKMA_URL,
                    pagesize=1000,
                    offset=offset,
                    fields="end_of_date,hibor_overnight,hibor_fixing_1m,closing_balance",
                ).json()
                batch = d["result"]["records"]
                records += batch
                if len(batch) < 1000:
                    break
                offset += 1000
            hk.write_text(json.dumps(records))
        except (requests.RequestException, KeyError, ValueError) as e:
            gaps.append(f"HKMA API: {type(e).__name__}")
    cf = cache / "cfets"
    cf.mkdir(parents=True, exist_ok=True)
    for year in range(2006, pd.Timestamp.today().year + 1):
        path = cf / f"fr_{year}.json"
        if path.exists():
            continue
        try:
            d = _get(
                CFETS_URL,
                lang="CN",
                startDate=f"{year}-01-01",
                endDate=f"{year}-12-31",
            ).json()
            path.write_text(json.dumps(d.get("records", [])))
            time.sleep(1.5)
        except (requests.RequestException, ValueError) as e:
            gaps.append(f"ChinaMoney FR007 {year}: {type(e).__name__}")
            break
    return gaps


def fred(cache: Path, sid: str) -> pd.Series:
    d = pd.read_csv(cache / "fred" / f"{sid}.csv", na_values=".")
    d.columns = ["date", "v"]
    return pd.Series(
        d["v"].astype(float).to_numpy(), index=pd.to_datetime(d["date"]), name=sid
    ).dropna()


def ff_monthly(cache: Path) -> pd.DataFrame:
    rows = []
    for line in (
        (cache / "ff" / "F-F_Research_Data_Factors.csv").read_text().splitlines()
    ):
        if "Annual" in line:
            break
        p = [x.strip() for x in line.split(",")]
        if len(p) == 5 and len(p[0]) == 6 and p[0].isdigit():
            rows.append((p[0], float(p[1]), float(p[4])))
    df = pd.DataFrame(rows, columns=["ym", "mkt_rf", "rf"])
    df.index = pd.to_datetime(df["ym"], format="%Y%m") + pd.offsets.MonthEnd(0)
    return df[["mkt_rf", "rf"]] / 100


def ff_daily(cache: Path) -> pd.DataFrame:
    rows = []
    for line in (
        (cache / "ff" / "F-F_Research_Data_Factors_daily.csv").read_text().splitlines()
    ):
        p = [x.strip() for x in line.split(",")]
        if len(p) == 5 and len(p[0]) == 8 and p[0].isdigit():
            rows.append((p[0], float(p[1]), float(p[4])))
    df = pd.DataFrame(rows, columns=["d", "mkt_rf", "rf"])
    df.index = pd.to_datetime(df["d"], format="%Y%m%d")
    return df[["mkt_rf", "rf"]] / 100


def hkma(cache: Path) -> pd.DataFrame:
    path = cache / "hkma" / "liquidity.json"
    if not path.exists():
        return pd.DataFrame()
    d = pd.DataFrame(json.loads(path.read_text()))
    d.index = pd.to_datetime(d.pop("end_of_date"))
    return d.apply(pd.to_numeric, errors="coerce").sort_index()


def cfets_fr007(cache: Path, key: str = "FR007") -> pd.Series:
    rows = []
    for path in sorted((cache / "cfets").glob("fr_*.json")):
        for rec in json.loads(path.read_text()):
            m = rec.get("frValueMap") or {}
            v = m.get(key)
            if v and v != "---":
                rows.append((m["date"], float(v)))
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series(dict(rows))
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def latest_vintage(directory: Path) -> pd.DataFrame:
    d = pd.read_parquet(max(directory.glob("*.parquet")))
    d.index = pd.to_datetime(d["date"])
    return d.drop(columns="date")


def etf_closes(symbols: list[str]) -> pd.DataFrame:
    con = duckdb.connect()
    con.execute("SET memory_limit='1500MB'")
    names = ",".join(f"'{s}.US'" for s in symbols)
    df = con.execute(
        f"select symbol, session, adj_close from '{US_CLEAN}' where symbol in ({names}) "
        "and not coalesce(adj_imprecise, false)"
    ).df()
    con.close()
    wide = df.pivot(index="session", columns="symbol", values="adj_close")
    wide.columns = [c.removesuffix(".US") for c in wide.columns]
    wide.index = pd.to_datetime(wide.index)
    return wide.sort_index()


# ---------------------------------------------------------------- point-in-time helpers


def known(s: pd.Series, bdays: int = 1, days: int = 0) -> pd.Series:
    """Re-date a series to the date it becomes usable (observation date + publication lag)."""
    out = s.copy()
    out.index = out.index + pd.offsets.BDay(bdays) + pd.Timedelta(days=days)
    return out[~out.index.duplicated(keep="last")]


def me(s: pd.Series) -> pd.Series:
    """Last usable value in each calendar month."""
    return s.resample("ME").last()


def monthly_release(s: pd.Series, lag_months: int = 1) -> pd.Series:
    """Monthly series dated at the start of the reference month -> usable lag_months later."""
    out = s.copy()
    out.index = out.index + pd.offsets.MonthEnd(0)
    return out.shift(lag_months, freq="ME")


def expanding_flag(
    x: pd.Series, start: str, q: float, min_obs: int = 36
) -> tuple[pd.Series, pd.Series]:
    """x_t above the q-quantile of its own history from `start` to t-1 (no full-sample stats)."""
    x = x.dropna()
    hist = x.loc[start:]
    thr = hist.expanding(min_obs).quantile(q).shift(1)
    flag = (hist > thr).where(thr.notna())
    return flag, thr


def splice_dollar(cache: Path) -> pd.Series:
    old, new = fred(cache, "DTWEXM"), fred(cache, "DTWEXBGS")
    idx = old.index.union(new.index)
    lo = np.log(old).diff().reindex(idx)
    ln = np.log(new).diff().reindex(idx)
    chg = lo.where(idx < "2006-01-03", ln)
    return np.exp(chg.fillna(0).cumsum()) * 100


def iorb_spliced(cache: Path) -> pd.Series:
    s = pd.concat([fred(cache, "IOER"), fred(cache, "IORB")])
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return s.asfreq("D").ffill()


# ---------------------------------------------------------------- bond construction


def par_price(c: np.ndarray, y: np.ndarray, n: float | np.ndarray) -> np.ndarray:
    """Price per 1 of a semiannual bond with annual coupon c, yield y, n years left."""
    m = 2 * np.asarray(n, dtype=float)
    v = (1 + y / 2) ** (-m)
    with np.errstate(divide="ignore", invalid="ignore"):
        p = np.where(np.abs(y) < 1e-9, 1 + c / 2 * m, c / y * (1 - v) + v)
    return p


def cm_bond_returns(yields_pct: pd.Series, maturity: float = 10.0) -> pd.Series:
    """Total return of a constant-maturity par bond rolled every observation (monthly or
    daily): bought at par at y(t-1), repriced at y(t) with the elapsed time removed."""
    y = yields_pct.dropna() / 100
    dt = y.index.to_series().diff().dt.days.to_numpy() / 365.25
    c = y.shift(1).to_numpy()
    p = par_price(c, y.to_numpy(), maturity - dt)
    return pd.Series(p - 1 + c * dt, index=y.index)


# ---------------------------------------------------------------- statistics


def sharpe(x) -> float:
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    return float(x.mean() / x.std(ddof=1) * math.sqrt(12)) if len(x) > 2 else np.nan


def maxdd(excess) -> float:
    w = np.cumprod(1 + np.asarray(excess, dtype=float))
    return float((w / np.maximum.accumulate(w) - 1).min())


def boot_sharpe_diff(
    a: np.ndarray, b: np.ndarray, reps: int = 2000, block: float = 12.0
) -> tuple[float, float, float]:
    """Stationary block bootstrap (Politis-Romano) 95% interval of Sharpe(a) - Sharpe(b);
    also the share of draws <= 0."""
    rng = np.random.default_rng(SEED)
    n = len(a)
    diffs = np.empty(reps)
    for k in range(reps):
        jump = rng.random(n) < 1 / block
        jump[0] = True
        starts = rng.integers(0, n, n)
        idx = np.empty(n, dtype=int)
        cur = 0
        for t in range(n):
            cur = starts[t] if jump[t] else (cur + 1) % n
            idx[t] = cur
        diffs[k] = sharpe(a[idx]) - sharpe(b[idx])
    return (
        float(np.quantile(diffs, 0.025)),
        float(np.quantile(diffs, 0.975)),
        float((diffs <= 0).mean()),
    )


def spearman(x: pd.Series, y: pd.Series) -> tuple[float, int]:
    d = pd.concat([x, y], axis=1).dropna()
    if len(d) < 24:
        return np.nan, len(d)
    r = d.rank()
    return float(np.corrcoef(r.iloc[:, 0], r.iloc[:, 1])[0, 1]), len(d)


def t_from_ic(ic: float, n: int, h: int = 1) -> float:
    neff = n / h
    if not np.isfinite(ic) or neff < 4:
        return np.nan
    return ic * math.sqrt(neff - 2) / math.sqrt(max(1e-12, 1 - ic**2))


def welch_t(a: pd.Series, b: pd.Series, h: int = 1) -> float:
    a, b = a.dropna(), b.dropna()
    if len(a) < 3 or len(b) < 3:
        return np.nan
    se = math.sqrt(a.var() / (len(a) / h) + b.var() / (len(b) / h))
    return float((a.mean() - b.mean()) / se) if se > 0 else np.nan


def ols_nw(
    y: np.ndarray, x: np.ndarray, lags: int = 3
) -> tuple[np.ndarray, np.ndarray]:
    """OLS with Newey-West standard errors; returns (beta, t)."""
    a = np.column_stack([np.ones(len(x)), x])
    beta = np.linalg.lstsq(a, y, rcond=None)[0]
    u = y - a @ beta
    xu = a * u[:, None]
    s = xu.T @ xu
    for lag in range(1, lags + 1):
        w = 1 - lag / (lags + 1)
        g = xu[lag:].T @ xu[:-lag]
        s += w * (g + g.T)
    inv = np.linalg.inv(a.T @ a)
    cov = inv @ s @ inv
    return beta, beta / np.sqrt(np.diag(cov))


def fwd_sum(x: pd.Series, h: int) -> pd.Series:
    """Sum of x over months t+1..t+h aligned at t."""
    return x[::-1].rolling(h).sum()[::-1].shift(-1)


# ---------------------------------------------------------------- shared data


class Data:
    def __init__(self, cache: Path):
        self.cache = cache
        f = lambda sid: fred(cache, sid)
        self.f = f
        ffm, ffd = ff_monthly(cache), ff_daily(cache)
        self.etf = etf_closes(ETFS + ["BIL"])
        # Daily US equity total return: Ken French market, SPY after the file ends
        spy = self.etf["SPY"].pct_change()
        eq_d = (ffd["mkt_rf"] + ffd["rf"]).copy()
        tail = spy.loc[spy.index > eq_d.index[-1]].dropna()
        self.eq_daily = pd.concat([eq_d, tail])
        bill = f("DTB4WK")
        rf_d = ffd["rf"]
        rf_tail = (bill / 100 / 252).reindex(tail.index, method="ffill")
        self.rf_daily = pd.concat([rf_d, rf_tail])
        # Monthly risk-free and equity excess
        rf_m = ffm["rf"]
        bill_m = (bill.resample("ME").mean() / 1200).loc[rf_m.index[-1] :].iloc[1:]
        self.rf_m = pd.concat([rf_m, bill_m])
        eq_m_tail = (1 + tail).resample("ME").prod() - 1
        eq_m_tail = eq_m_tail.loc[eq_m_tail.index > ffm.index[-1]]
        self.eq_ex_m = pd.concat(
            [ffm["mkt_rf"], eq_m_tail - self.rf_m.reindex(eq_m_tail.index)]
        )
        # Drop a month that has not finished yet
        today_me = pd.Timestamp.today().normalize() + pd.offsets.MonthEnd(0)
        self.eq_ex_m = self.eq_ex_m.loc[self.eq_ex_m.index < today_me]
        # Rebuilt 10Y: monthly returns from actual month-end yields (performance)
        self.y10 = f("DGS10")
        y10_me = self.y10.resample("ME").last()
        self.bond_m = cm_bond_returns(y10_me).loc[lambda s: s.index < today_me]
        self.bond_ex_m = (self.bond_m - self.rf_m.reindex(self.bond_m.index)).dropna()
        # Daily rebuilt 10Y
        self.bond_d = cm_bond_returns(self.y10)
        self.dollar = splice_dollar(cache)


# ---------------------------------------------------------------- T1 duration timing


def duration_signals(d: Data) -> pd.DataFrame:
    """Signals at month end t (each daily input re-dated by one business day), +1 = long."""
    s = pd.DataFrame(index=d.bond_ex_m.index)
    y10k = me(known(d.y10))
    rf = d.rf_m
    ex_sig = (cm_bond_returns(y10k) - rf.reindex(y10k.index)).reindex(s.index)
    trend = (1 + ex_sig).rolling(12).apply(np.prod, raw=True) - 1
    s["S1_trend"] = np.sign(trend)
    slope = me(known(d.f("DGS10"))) - me(known(d.f("DGS3MO")))
    slope = slope.reindex(s.index)
    s["S2_carry"] = np.sign(slope - slope.rolling(60).mean())
    eq_idx = me(known((1 + d.eq_daily).cumprod())).reindex(s.index)
    rf12 = rf.rolling(12).sum().reindex(s.index)
    eq12 = eq_idx / eq_idx.shift(12) - 1 - rf12
    s["S3_equity"] = -np.sign(eq12 - eq12.rolling(60).mean())
    oil = me(known(d.f("DCOILWTICO"))).reindex(s.index)
    o12 = np.log(oil / oil.shift(12))
    s["S4_commodity"] = -np.sign(o12 - o12.rolling(60).mean())
    s = s.replace(0, np.nan)
    s["S5_vote"] = s[["S1_trend", "S2_carry", "S3_equity", "S4_commodity"]].mean(
        axis=1, skipna=False
    )
    return s


PERIODS = [
    ("1993-2026", EVAL_START, "2026-12-31"),
    ("1993-2007", EVAL_START, "2007-12-31"),
    ("2008-2019", "2008-01-31", "2019-12-31"),
    ("2020-2026", "2020-01-31", "2026-12-31"),
]


def perf_rows(name: str, mult: pd.Series, ex: pd.Series, boot: bool) -> dict:
    d = pd.concat([mult.rename("m"), ex.rename("x")], axis=1).dropna()
    strat, bench = (d["m"] * d["x"]).to_numpy(), d["x"].to_numpy()
    row = {
        "rule": name,
        "from": d.index[0].strftime("%Y-%m"),
        "months": len(d),
        "ann_ex_%": 1200 * strat.mean(),
        "vol_%": 100 * math.sqrt(12) * strat.std(ddof=1),
        "sharpe": sharpe(strat),
        "sharpe_bench": sharpe(bench),
        "d_sharpe": sharpe(strat) - sharpe(bench),
        "maxdd_%": 100 * maxdd(strat),
        "maxdd_bench_%": 100 * maxdd(bench),
        "avg_mult": d["m"].mean(),
        "turnover/yr": 12 * d["m"].diff().abs().mean(),
    }
    overlay = strat - bench
    row["overlay_t"] = overlay.mean() / overlay.std(ddof=1) * math.sqrt(len(overlay))
    if boot:
        lo, hi, p = boot_sharpe_diff(strat, bench)
        row.update({"d_sharpe_lo95": lo, "d_sharpe_hi95": hi, "p(d<=0)": p})
    return row


def t1(d: Data) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    sig = duration_signals(d)
    mult = 1 + 0.5 * sig.shift(1)  # signal at t-1 sets month-t exposure
    ex = d.bond_ex_m.loc[EVAL_START:]
    full = pd.DataFrame(
        [perf_rows(c, mult[c].loc[EVAL_START:], ex, True) for c in sig.columns]
    )
    sub = []
    for c in sig.columns:
        for label, a, b in PERIODS[1:]:
            r = perf_rows(c, mult[c].loc[a:b], ex.loc[a:b], False)
            sub.append(
                {"rule": c, "period": label}
                | {
                    k: r[k]
                    for k in (
                        "months",
                        "sharpe",
                        "sharpe_bench",
                        "d_sharpe",
                        "overlay_t",
                    )
                }
            )
    # Check that the rebuilt bond tracks IEF / TLT, then the ETF cross-check
    px = d.etf[["IEF", "TLT"]].resample("ME").last().pct_change()
    px = px.loc[px.index < pd.Timestamp.today().normalize() + pd.offsets.MonthEnd(0)]
    rf = d.rf_m.reindex(px.index)
    etf_rows = []
    for sym in ("IEF", "TLT"):
        exs = (px[sym] - rf).dropna().loc["2010-02-28":]
        for c in sig.columns:
            r = perf_rows(c, mult[c], exs, True)
            etf_rows.append({"etf": sym} | r)
    track = pd.DataFrame(
        {
            "corr_with_rebuilt_10Y": [
                px[s].corr(d.bond_m.reindex(px.index)) for s in ("IEF", "TLT")
            ],
            "beta": [
                np.polyfit(
                    d.bond_m.reindex(px.index).loc["2010-02":].dropna(),
                    px[s]
                    .loc["2010-02":]
                    .reindex(d.bond_m.reindex(px.index).loc["2010-02":].dropna().index),
                    1,
                )[0]
                for s in ("IEF", "TLT")
            ],
        },
        index=["IEF", "TLT"],
    )
    return full, pd.DataFrame(sub), pd.DataFrame(etf_rows), track


# ---------------------------------------------------------------- T2 dollar


def dollar_signals(d: Data) -> pd.DataFrame:
    s = pd.DataFrame()
    dk = me(known(d.dollar, bdays=0, days=7))
    s["D1_dollar_6m"] = np.log(dk / dk.shift(6))
    y2 = me(known(d.f("DGS2")))
    s["D2_us2y_3m"] = y2 - y2.shift(3)
    us = monthly_release(d.f("IR3TIB01USM156N"), 2)
    foreign = pd.concat(
        [
            monthly_release(d.f(sid), 2).reindex(us.index).ffill(limit=2)
            for sid in ("IR3TIB01DEM156N", "IR3TIB01GBM156N", "IR3TIB01CAM156N")
        ]
        + [monthly_release(d.f("IR3TIB01JPM156N"), 2).reindex(us.index)],
        axis=1,
    ).mean(axis=1)
    diff = us - foreign
    s["D3_rate_diff"] = diff
    s["D4_rate_diff_6m"] = diff - diff.shift(6)
    return s


def t2(d: Data) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    s = dollar_signals(d)
    dm = d.dollar.resample("ME").last()
    dm = dm.loc[dm.index < pd.Timestamp.today().normalize() + pd.offsets.MonthEnd(0)]
    lr = np.log(dm).diff()
    targets = {1: fwd_sum(lr, 1), 3: fwd_sum(lr, 3)}
    rows = []
    for c in s.columns:
        for h, y in targets.items():
            for label, a, b in (
                ("1993-2026", EVAL_START, "2026-12-31"),
                ("1993-2007", EVAL_START, "2007-12-31"),
                ("2008-2026", "2008-01-31", "2026-12-31"),
            ):
                ic, n = spearman(s[c].loc[a:b], y.loc[a:b])
                rows.append(
                    {
                        "signal": c,
                        "h": h,
                        "period": label,
                        "n": n,
                        "IC": ic,
                        "t": t_from_ic(ic, n, h),
                    }
                )
    ic = pd.DataFrame(rows)
    # Dollar state conditioning: up-trend if D1 > 0 at t; returns over t+1
    state = (s["D1_dollar_6m"] > 0).where(s["D1_dollar_6m"].notna())
    px = d.etf[["EEM", "FXI", "ASHR", "EWH", "GLD", "SPY"]].resample("ME").last()
    rets = pd.concat(
        [px.pct_change().shift(-1), d.eq_ex_m.shift(-1).rename("US_eq_ex_1993+")],
        axis=1,
    )
    cond = []
    for c in rets.columns:
        start = EVAL_START if c.startswith("US_eq") else "2010-01-31"
        x = pd.concat([state.rename("up"), rets[c].rename("r")], axis=1).loc[start:]
        x = x.dropna()
        up, dn = x.loc[x["up"] == 1, "r"], x.loc[x["up"] == 0, "r"]
        cond.append(
            {
                "asset": c,
                "from": x.index[0].strftime("%Y-%m"),
                "n_up": len(up),
                "n_down": len(dn),
                "mean_up_%/m": 100 * up.mean(),
                "mean_down_%/m": 100 * dn.mean(),
                "diff_%/m": 100 * (up.mean() - dn.mean()),
                "welch_t": welch_t(up, dn),
            }
        )
    # Contemporaneous check: dollar up-trend months vs same-month asset returns is not the test;
    # record share of months in up-trend instead
    share = pd.DataFrame(
        {
            "share_up_1993+": [state.loc[EVAL_START:].mean()],
            "share_up_2010+": [state.loc["2010-01-31":].mean()],
        }
    )
    return ic, pd.DataFrame(cond), share


# ---------------------------------------------------------------- T3 rates volatility


def rv10_daily(d: Data) -> pd.Series:
    return (d.y10.diff() * 100).rolling(21).std()


def t3(d: Data) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    rv = me(known(rv10_daily(d)))
    vix = me(known(d.f("VIXCLS")))
    rv_hi, _ = expanding_flag(rv, EVAL_START, 0.8)
    vix_hi, _ = expanding_flag(vix, EVAL_START, 0.8)
    eq_vol = d.eq_daily.resample("ME").std() * math.sqrt(252)
    baa = d.f("BAA10Y").resample("ME").last()
    out = pd.DataFrame(
        {
            "eq_ex_1m": d.eq_ex_m.shift(-1),
            "eq_ex_3m": fwd_sum(d.eq_ex_m, 3),
            "bond_ex_1m": d.bond_ex_m.shift(-1),
            "bond_ex_3m": fwd_sum(d.bond_ex_m, 3),
            "d_baa10y_1m": baa.diff().shift(-1),
            "d_baa10y_3m": (baa.shift(-3) - baa),
            "eq_vol_next": eq_vol.shift(-1),
        }
    )
    px = d.etf[["LQD", "HYG"]].resample("ME").last().pct_change()
    for sym in ("LQD", "HYG"):
        out[f"{sym}_ex_1m"] = (px[sym] - d.rf_m.reindex(px.index)).shift(-1)
    rows = []
    for name, flag in (("R1_rv10_high", rv_hi), ("R2_vix_high", vix_hi)):
        for c in out.columns:
            h = 3 if c.endswith("3m") else 1
            x = pd.concat([flag.rename("f"), out[c].rename("y")], axis=1).dropna()
            hi, lo = x.loc[x["f"] == 1, "y"], x.loc[x["f"] == 0, "y"]
            rows.append(
                {
                    "state": name,
                    "outcome": c,
                    "n_high": len(hi),
                    "n_low": len(lo),
                    "mean_high": hi.mean(),
                    "mean_low": lo.mean(),
                    "diff": hi.mean() - lo.mean(),
                    "welch_t": welch_t(hi, lo, h),
                }
            )
    # 2x2 cells
    x = pd.concat(
        [
            rv_hi.rename("rv"),
            vix_hi.rename("vix"),
            out[["eq_ex_1m", "eq_vol_next", "bond_ex_1m", "d_baa10y_1m"]],
        ],
        axis=1,
    ).dropna()
    cells = x.groupby(["rv", "vix"]).agg(
        n=("eq_ex_1m", "size"),
        eq_ex_1m=("eq_ex_1m", "mean"),
        eq_vol_next=("eq_vol_next", "mean"),
        bond_ex_1m=("bond_ex_1m", "mean"),
        d_baa10y_1m=("d_baa10y_1m", "mean"),
    )
    # Does RV10 add to VIX for next-month equity vol and return? (continuous, NW t)
    z = (
        pd.concat(
            [
                np.log(rv).rename("log_rv10"),
                np.log(vix).rename("log_vix"),
                np.log(eq_vol).rename("log_eqvol_now"),
                np.log(out["eq_vol_next"]).rename("y_vol"),
                out["eq_ex_1m"].rename("y_ret"),
            ],
            axis=1,
        )
        .loc["1996-01-31":]
        .dropna()
    )
    reg = []
    for yname in ("y_vol", "y_ret"):
        for cols in (
            ["log_vix"],
            ["log_vix", "log_rv10"],
            ["log_vix", "log_eqvol_now", "log_rv10"],
        ):
            beta, t = ols_nw(z[yname].to_numpy(), z[cols].to_numpy())
            yhat = np.column_stack([np.ones(len(z)), z[cols].to_numpy()]) @ beta
            r2 = (
                1
                - ((z[yname] - yhat) ** 2).sum()
                / ((z[yname] - z[yname].mean()) ** 2).sum()
            )
            reg.append(
                {
                    "y": yname,
                    "x": "+".join(cols),
                    "n": len(z),
                    "R2": r2,
                    "b_rv10": beta[-1] if "log_rv10" in cols else np.nan,
                    "t_rv10": t[-1] if "log_rv10" in cols else np.nan,
                    "t_vix": t[1],
                }
            )
    agree = pd.DataFrame(
        {
            "share_rv_high": [rv_hi.mean()],
            "share_vix_high": [vix_hi.mean()],
            "P(vix_high|rv_high)": [x.loc[x["rv"] == 1, "vix"].mean()],
            # 1993+ only (audit 2026-12-02: the full-sample version read 1990-1992 holdout data)
            "corr(log rv, log vix) 1993+": [
                np.log(rv).loc[EVAL_START:].corr(np.log(vix).loc[EVAL_START:])
            ],
        }
    )
    return pd.DataFrame(rows), cells, pd.DataFrame(reg), agree


# ---------------------------------------------------------------- T4 funding alerts


EPISODES = [
    ("Sep 2019 repo", "2019-09-01", "2019-10-31"),
    ("Mar 2020 dash for cash", "2020-03-01", "2020-04-30"),
    ("Mar 2023 SVB", "2023-03-01", "2023-04-30"),
    ("Oct-Dec 2025 funding", "2025-10-01", "2025-12-31"),
]


def calendar_flag(idx: pd.DatetimeIndex) -> pd.Series:
    """True on month-end / month-start / mid-month settlement business days."""
    s = pd.Series(idx, index=idx)
    ym = idx.to_period("M")
    g = s.groupby(ym)
    last = s == g.transform("max")
    rank = g.cumcount()
    first2 = rank < 2
    mid = pd.Series(False, index=idx)
    for _, days in s.groupby(ym):
        later = days[days.dt.day >= 15]
        if len(later):
            mid.loc[later.iloc[0]] = True
    return last | first2 | mid


def funding_frame(d: Data) -> pd.DataFrame:
    f = d.f
    idx = f("EFFR").loc["2008-10-01":].index.union(f("SOFR").index)
    x = pd.DataFrame(index=idx)
    ior = iorb_spliced(d.cache)
    x["iorb"] = ior.reindex(idx)
    x["sofr_iorb_bp"] = 100 * (f("SOFR").reindex(idx) - x["iorb"])
    x["sofr99_iorb_bp"] = 100 * (f("SOFR99").reindex(idx) - x["iorb"])
    x["effr_iorb_bp"] = 100 * (f("EFFR").reindex(idx) - x["iorb"])
    x["repo_ops_bn"] = f("RPONTTLD").reindex(idx).fillna(0)
    cp = f("DCPF3M").reindex(idx).ffill(limit=3)
    bill = f("DTB3").reindex(idx).ffill(limit=3)
    x["cp_bill_bp"] = 100 * (cp - bill)
    x["calendar"] = calendar_flag(idx)
    return x


def alerts(d: Data) -> tuple[pd.DataFrame, pd.DataFrame]:
    x = funding_frame(d)
    a = pd.DataFrame(index=x.index)
    nc = ~x["calendar"]
    a["F1_sofr_iorb>5"] = nc & (x["sofr_iorb_bp"] > 5)
    a["F2_effr_iorb>0"] = nc & (x["effr_iorb_bp"] > 0)
    a["F3_repo>10bn"] = nc & (x["repo_ops_bn"] > 10)
    month_end = x["calendar"] & (
        x.index.to_series().groupby(x.index.to_period("M")).transform("max") == x.index
    )
    me_vals = x.loc[month_end, "repo_ops_bn"]
    prior_max = me_vals.rolling(12).max().shift(1)
    f4 = (me_vals > prior_max) & (me_vals > 5)
    a["F4_monthend_repo_record"] = f4.reindex(x.index, fill_value=False)
    a["F6_cp_bill>50"] = x["cp_bill_bp"].rolling(5).mean() > 50
    # F5 weekly reserves, re-dated to the Friday after the Wednesday
    res = d.f("WRESBAL")
    chg = res / res.shift(13) - 1
    f5 = known(chg < -0.10, bdays=0, days=2)
    f5 = f5[f5]
    a["F5_reserves_13w<-10%"] = False
    for dt in f5.index:
        pos = a.index.searchsorted(dt)
        if pos < len(a):
            a.iloc[pos, a.columns.get_loc("F5_reserves_13w<-10%")] = True
    values = {
        "F1_sofr_iorb>5": x["sofr_iorb_bp"],
        "F2_effr_iorb>0": x["effr_iorb_bp"],
        "F3_repo>10bn": x["repo_ops_bn"],
        "F4_monthend_repo_record": x["repo_ops_bn"],
        "F5_reserves_13w<-10%": (100 * known(chg, bdays=0, days=2)).reindex(
            x.index, method="ffill"
        ),
        "F6_cp_bill>50": x["cp_bill_bp"].rolling(5).mean(),
    }
    return a, pd.DataFrame(values)


def episode_of(start: pd.Timestamp, end: pd.Timestamp) -> str:
    for name, a, b in EPISODES:
        if start <= pd.Timestamp(b) and end >= pd.Timestamp(a):
            return name
    if start.year == 2026 or end.year == 2026:
        return "2026 (no dated episode)"
    return "FALSE ALARM"


def spells(
    flag: pd.Series, gap: int = 10
) -> list[tuple[pd.Timestamp, pd.Timestamp, int]]:
    days = flag[flag].index
    out = []
    pos = {dt: i for i, dt in enumerate(flag.index)}
    for dt in days:
        if out and pos[dt] - pos[out[-1][1]] <= gap:
            out[-1] = (out[-1][0], dt, out[-1][2] + 1)
        else:
            out.append((dt, dt, 1))
    return out


def t4(d: Data) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    a, vals = alerts(d)
    a = a.loc["2018-04-03":]
    rows = []
    for c in a.columns:
        for s, e, n in spells(a[c]):
            v = vals[c].loc[s:e]
            rows.append(
                {
                    "rule": c,
                    "start": s.date(),
                    "end": e.date(),
                    "alert_days": n,
                    "peak": v.min() if c.startswith("F5") else v.max(),
                    "episode": episode_of(s, e),
                }
            )
    sp = pd.DataFrame(rows)
    summary = []
    for c in a.columns:
        sub = sp.loc[sp["rule"] == c] if len(sp) else sp
        caught = [n for n, _, _ in EPISODES if (sub["episode"] == n).any()]
        summary.append(
            {
                "rule": c,
                "alert_days": int(a[c].sum()),
                "spells": len(sub),
                "false_alarm_spells": int((sub["episode"] == "FALSE ALARM").sum()),
                "spells_2026": int((sub["episode"] == "2026 (no dated episode)").sum()),
                "episodes_caught": ", ".join(caught) if caught else "-",
            }
        )
    # Monthly: alert month t (by the usable date, i.e. +1 business day) vs month t+1 outcomes
    usable = a.copy()
    usable.index = usable.index + pd.offsets.BDay(1)
    am = usable.resample("ME").max().astype(float)
    am["ANY"] = am.max(axis=1)
    am["ANY_excl_F2"] = am.drop(columns=["F2_effr_iorb>0", "ANY"]).max(axis=1)
    px = d.etf[["SPY", "HYG", "LQD"]].resample("ME").last().pct_change()
    rf = d.rf_m.reindex(px.index)
    baa = d.f("BAA10Y").resample("ME").last().diff()
    outc = pd.DataFrame(
        {
            "SPY_ex": px["SPY"] - rf,
            "HYG_ex": px["HYG"] - rf,
            "LQD_ex": px["LQD"] - rf,
            "d_BAA10Y": baa,
        }
    )
    outc = outc.loc[
        outc.index < pd.Timestamp.today().normalize() + pd.offsets.MonthEnd(0)
    ]
    pred = []
    for c in ["ANY", "ANY_excl_F2", "F1_sofr_iorb>5", "F3_repo>10bn", "F6_cp_bill>50"]:
        for timing, shift in (("same month", 0), ("next month", -1)):
            for o in outc.columns:
                x = (
                    pd.concat(
                        [am[c].rename("f"), outc[o].shift(shift).rename("y")], axis=1
                    )
                    .loc["2018-05-31":]
                    .dropna()
                )
                on, off = x.loc[x["f"] == 1, "y"], x.loc[x["f"] == 0, "y"]
                pred.append(
                    {
                        "alert": c,
                        "timing": timing,
                        "outcome": o,
                        "n_alert": len(on),
                        "n_other": len(off),
                        "mean_alert": on.mean(),
                        "mean_other": off.mean(),
                        "welch_t": welch_t(on, off),
                    }
                )
    # Calendar filter effect: how many raw days exceed the thresholds on calendar days
    x = funding_frame(d).loc["2018-04-03":]
    cal = pd.DataFrame(
        {
            "rule": ["SOFR-IORB>5bp", "EFFR-IORB>0bp", "repo>10bn"],
            "days_calendar": [
                int(((x["sofr_iorb_bp"] > 5) & x["calendar"]).sum()),
                int(((x["effr_iorb_bp"] > 0) & x["calendar"]).sum()),
                int(((x["repo_ops_bn"] > 10) & x["calendar"]).sum()),
            ],
            "days_non_calendar": [
                int(((x["sofr_iorb_bp"] > 5) & ~x["calendar"]).sum()),
                int(((x["effr_iorb_bp"] > 0) & ~x["calendar"]).sum()),
                int(((x["repo_ops_bn"] > 10) & ~x["calendar"]).sum()),
            ],
        }
    )
    return sp, pd.DataFrame(summary), pd.DataFrame(pred), cal


# ---------------------------------------------------------------- T5 policy stance


def stance_inputs(d: Data) -> pd.DataFrame:
    s = pd.DataFrame()
    y2 = me(known(d.f("DGS2")))
    ffr = me(known(d.f("DFF")))
    s["path_2y_ff"] = y2 - ffr
    # asfreq keeps unpublished months (October 2025 CPI was never released) as NaN rows, so the
    # positional 12-month shift below compares the same calendar month.
    core = monthly_release(d.f("CPILFESL"), 1).asfreq("ME")
    head = monthly_release(d.f("CPIAUCSL"), 1).asfreq("ME")
    s["core_yoy"] = 100 * (core / core.shift(12) - 1)
    s["head_yoy"] = 100 * (head / head.shift(12) - 1)
    s["real_policy"] = ffr - s["core_yoy"]
    return s


def t5(d: Data) -> pd.DataFrame:
    s = stance_inputs(d)
    lab = pd.DataFrame(index=s.index)
    p = s["path_2y_ff"]
    lab["P1_path"] = np.select(
        [p > 0.25, p < -0.25], ["hikes priced", "cuts priced"], "neutral"
    )
    lab.loc[p.isna(), "P1_path"] = None
    r = s["real_policy"]
    lab["P2_real_rate"] = np.select(
        [r > 1, r < 0], ["restrictive", "accommodative"], "neutral"
    )
    lab.loc[r.isna(), "P2_real_rate"] = None
    rows = []
    for h in (6, 12):
        outs = {
            "bond_ex": fwd_sum(d.bond_ex_m, h),
            "eq_ex": fwd_sum(d.eq_ex_m, h),
        }
        for c in lab.columns:
            for label, a, b in (
                ("1993-2026", EVAL_START, "2026-12-31"),
                ("1993-2007", EVAL_START, "2007-12-31"),
                ("2008-2026", "2008-01-31", "2026-12-31"),
            ):
                for state in sorted(lab[c].dropna().unique()):
                    row = {"label": c, "h": h, "period": label, "state": state}
                    for o, y in outs.items():
                        x = pd.concat([lab[c].rename("s"), y.rename("y")], axis=1)
                        x = x.loc[a:b].dropna()
                        v = x.loc[x["s"] == state, "y"]
                        rest = x.loc[x["s"] != state, "y"]
                        row["n"] = len(v)
                        row[f"{o}_ann_%"] = 100 * v.mean() * 12 / h
                        row[f"{o}_t_vs_rest"] = welch_t(v, rest, h)
                    rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- T6 inflation regime


def stock_bond_corr(d: Data) -> pd.DataFrame:
    eq = (1 + d.eq_daily).resample("W-FRI").prod() - 1
    bd = (1 + d.bond_d).resample("W-FRI").prod() - 1
    w = pd.concat([eq.rename("eq"), bd.rename("bd")], axis=1).dropna()
    w = w.loc[w.index <= d.eq_daily.index[-1]]
    trail = w["eq"].rolling(52).corr(w["bd"])
    fwd = trail.shift(-52)
    out = pd.DataFrame({"trail": trail, "fwd": fwd})
    return out.resample("ME").last()


def t6(d: Data) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    c = stock_bond_corr(d)
    s = stance_inputs(d)
    core, head = s["core_yoy"], s["head_yoy"]
    rules = pd.DataFrame(
        {
            "I1_core>3": core > 3,
            "I2_head>3": head > 3,
            "I3_core>2.5&rising": (core > 2.5) & (core - core.shift(6) > 0),
            "I4_head>2.5&rising": (head > 2.5) & (head - head.shift(6) > 0),
            "I5_persistence": c["trail"] > 0,
        }
    ).where(core.notna())
    x = pd.concat([rules, (c["fwd"] > 0).rename("fwd_pos"), c["fwd"]], axis=1)
    x = x.loc["1994-01-31":].dropna(subset=["fwd", "I1_core>3"])
    rows = []
    for r in rules.columns:
        pr, tr = x[r].astype(bool), x["fwd_pos"].astype(bool)
        rows.append(
            {
                "rule": r,
                "months": len(x),
                "hit_rate": float((pr == tr).mean()),
                "pred_pos": int(pr.sum()),
                "true_pos": int((pr & tr).sum()),
                "false_pos": int((pr & ~tr).sum()),
                "missed_pos": int((~pr & tr).sum()),
                "mean_fwd_corr_if_on": float(x.loc[pr, "fwd"].mean())
                if pr.any()
                else np.nan,
                "mean_fwd_corr_if_off": float(x.loc[~pr, "fwd"].mean()),
                "rule_switches": int((pr != pr.shift()).sum() - 1),
            }
        )
    base = pd.DataFrame(
        {
            "share_fwd_pos": [float(x["fwd_pos"].mean())],
            "fwd_sign_switches": [
                int((x["fwd_pos"] != x["fwd_pos"].shift()).sum() - 1)
            ],
            "always_negative_hit": [float((~x["fwd_pos"].astype(bool)).mean())],
            "window": [f"{x.index[0]:%Y-%m}..{x.index[-1]:%Y-%m}"],
        }
    )
    # Years with positive trailing correlation, for the note
    yearly = c["trail"].loc["1994":].resample("YE").last().round(2)
    yearly.index = yearly.index.year
    # Year-by-year view: share of months with a positive forward sign vs the rules
    by_year = (
        x.assign(core=core.reindex(x.index))
        .astype({r: float for r in rules.columns} | {"fwd_pos": float})
        .groupby(x.index.year)[
            ["fwd_pos", "I1_core>3", "I3_core>2.5&rising", "I5_persistence", "core"]
        ]
        .mean()
    )
    return (
        pd.DataFrame(rows),
        base.assign(
            positive_years=" ".join(str(y) for y, v in yearly.items() if v > 0)
        ),
        by_year,
    )


# ---------------------------------------------------------------- T7 China / HK


def china_signals(d: Data) -> pd.DataFrame:
    cn = latest_vintage(CN_YIELDS)
    s = pd.DataFrame()
    cn10 = me(known(cn["cn10y"].dropna()))
    us10 = me(known(d.y10))
    s["C1_neg_cgb10y"] = -cn10
    s["C2_neg_cgb10y_6m"] = -(cn10 - cn10.shift(6))
    spread = cn10 - us10
    s["C3_cnus_spread_6m"] = spread - spread.shift(6)
    cny = me(known(d.f("DEXCHUS"), bdays=0, days=7))
    s["C4_cny_appr_6m"] = -np.log(cny / cny.shift(6))
    hkd = me(known(d.f("DEXHKUS"), bdays=0, days=7))
    s["C5_hkd_dist_785"] = 7.85 - hkd
    fr = cfets_fr007(d.cache)
    if len(fr):
        fr20 = me(known(fr.rolling(20).mean()))
        s["C6_neg_fr007_3m"] = -(fr20 - fr20.shift(3))
    hk = hkma(d.cache)
    if len(hk):
        gap = hk["hibor_fixing_1m"] - d.f("DTB4WK").reindex(hk.index, method="ffill")
        s["C7_neg_hibor_bill"] = -me(known(gap.dropna()))
    return s


def t7(d: Data) -> pd.DataFrame:
    s = china_signals(d)
    lvl = pd.DataFrame(
        {
            "CSI300TR": latest_vintage(CSI300_TR)["close"].resample("ME").last(),
            "CSIDivTR": latest_vintage(CSIDIV_TR)["close"].resample("ME").last(),
            "EWH": d.etf["EWH"].resample("ME").last(),
        }
    )
    lvl = lvl.loc[lvl.index < pd.Timestamp.today().normalize() + pd.offsets.MonthEnd(0)]
    lr = np.log(lvl).diff()
    rows = []
    for tgt in lvl.columns:
        for h in (1, 3):
            y = fwd_sum(lr[tgt], h)
            for c in s.columns:
                for label, a, b in (
                    ("full", "2006-01-31", "2026-12-31"),
                    ("2006-2015", "2006-01-31", "2015-12-31"),
                    ("2016-2026", "2016-01-31", "2026-12-31"),
                ):
                    ic, n = spearman(s[c].loc[a:b], y.loc[a:b])
                    rows.append(
                        {
                            "target": tgt,
                            "h": h,
                            "signal": c,
                            "period": label,
                            "n": n,
                            "IC": ic,
                            "t": t_from_ic(ic, n, h),
                        }
                    )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- T8 structure


BLOCKS = {
    "US rates pressure": ["d_us2y", "d_us10y", "d_slope", "d_path", "dlog_rv10"],
    "funding/dollar stress": [
        "d_effr_iorb",
        "d_cp_bill",
        "dlog_reserves",
        "dlog_dollar",
        "d_baa10y",
    ],
    "China/HK ease": ["d_cgb10y", "dlog_usdcny", "d_usdhkd", "d_hibor_bill", "d_fr007"],
}


def weekly_changes(d: Data) -> pd.DataFrame:
    f = d.f
    cn = latest_vintage(CN_YIELDS)["cn10y"].dropna()
    ior = iorb_spliced(d.cache)
    hk = hkma(d.cache)
    fr = cfets_fr007(d.cache)

    def wk(s: pd.Series) -> pd.Series:
        return s.dropna().resample("W-FRI").last()

    lv = pd.DataFrame(
        {
            "us2y": wk(f("DGS2")),
            "us10y": wk(d.y10),
            "slope": wk(f("DGS10") - f("DGS3MO")),
            "path": wk(f("DGS2") - f("EFFR")),
            "rv10": wk(rv10_daily(d)),
            "effr_iorb": wk(f("EFFR") - ior.reindex(f("EFFR").index)),
            "cp_bill": wk(f("DCPF3M") - f("DTB3")),
            "reserves": wk(f("WRESBAL")),
            "dollar": wk(f("DTWEXBGS")),
            "baa10y": wk(f("BAA10Y")),
            "cgb10y": wk(cn),
            "usdcny": wk(f("DEXCHUS")),
            "usdhkd": wk(f("DEXHKUS")),
            "hibor_bill": wk(
                hk["hibor_fixing_1m"] - f("DTB4WK").reindex(hk.index, method="ffill")
            )
            if len(hk)
            else np.nan,
            "fr007": wk(fr.rolling(5).mean()) if len(fr) else np.nan,
        }
    ).loc["2010-01-01":"2026-11-27"]
    ch = pd.DataFrame(index=lv.index)
    for c in lv.columns:
        if c in ("rv10", "reserves", "dollar", "usdcny"):
            ch[f"dlog_{c}"] = np.log(lv[c]).diff()
        else:
            ch[f"d_{c}"] = lv[c].diff()
    return ch.dropna()


def t8(
    d: Data,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    ch = weekly_changes(d)
    order = [c for b in BLOCKS.values() for c in b if c in ch.columns]
    ch = ch[order]
    # Descriptive standardisation over the window (structure only, not a signal)
    z = (ch - ch.mean()) / ch.std()
    corr = z.corr()
    blk = {c: b for b, cols in BLOCKS.items() for c in cols}
    within, between = [], []
    for i, a in enumerate(order):
        for b in order[i + 1 :]:
            (within if blk[a] == blk[b] else between).append(abs(corr.loc[a, b]))
    per_block = {
        f"within_{b.split()[0].split('/')[0]}": np.mean(
            [
                abs(corr.loc[a, c])
                for i, a in enumerate(cols)
                for c in cols[i + 1 :]
                if a in corr and c in corr
            ]
        )
        for b, cols in BLOCKS.items()
    }
    block_stats = pd.DataFrame(
        {
            **{k: [v] for k, v in per_block.items()},
            "mean_abs_corr_within": [np.mean(within)],
            "mean_abs_corr_between": [np.mean(between)],
            "weeks": [len(z)],
            "window": [f"{z.index[0]:%Y-%m-%d}..{z.index[-1]:%Y-%m-%d}"],
        }
    )
    eig = np.linalg.eigvalsh(corr.to_numpy())[::-1]
    rng = np.random.default_rng(SEED)
    null = []
    arr = z.to_numpy()
    for _ in range(200):
        perm = np.column_stack(
            [rng.permutation(arr[:, j]) for j in range(arr.shape[1])]
        )
        null.append(np.linalg.eigvalsh(np.corrcoef(perm.T))[::-1])
    null95 = np.quantile(np.array(null), 0.95, axis=0)
    pca = pd.DataFrame(
        {
            "eigenvalue": eig,
            "share_%": 100 * eig / eig.sum(),
            "null95_eig": null95,
            "above_null": eig > null95,
        },
        index=[f"PC{i + 1}" for i in range(len(eig))],
    )
    _, vecs = np.linalg.eigh(corr.to_numpy())
    vecs = vecs[:, ::-1][:, :4]
    load = pd.DataFrame(vecs, index=order, columns=["PC1", "PC2", "PC3", "PC4"])
    load = load * np.sign(load.loc["d_us10y"]).replace(0, 1)
    load["block"] = [blk[c] for c in order]
    # Block composites (orientation: positive = more pressure / stress / ease)
    sign = {
        "d_slope": -1,
        "dlog_reserves": -1,
        "d_cgb10y": -1,
        "d_hibor_bill": -1,
        "d_fr007": -1,
    }
    comp = pd.DataFrame(
        {
            b: pd.concat([z[c] * sign.get(c, 1) for c in cols if c in z], axis=1).mean(
                axis=1
            )
            for b, cols in BLOCKS.items()
        }
    )
    comp_corr = comp.corr()
    # Monthly robustness: eigenvalues of month-end changes
    m = ch.resample("ME").sum()
    mz = (m - m.mean()) / m.std()
    meig = np.linalg.eigvalsh(mz.corr().to_numpy())[::-1]
    monthly = pd.DataFrame(
        {"eigenvalue": meig[:6], "share_%": 100 * meig[:6] / meig.sum()},
        index=[f"PC{i + 1}" for i in range(6)],
    )
    return corr, block_stats, pca, load, comp_corr.join(monthly, how="outer")


# ---------------------------------------------------------------- current state


def label3(x: float, lo: float, hi: float, names: tuple[str, str, str]) -> str:
    if not np.isfinite(x):
        return "n/a"
    return names[0] if x < lo else names[2] if x > hi else names[1]


def current_state(d: Data) -> None:
    f = d.f
    print("\n" + "=" * 100)
    print(
        "CURRENT STATE OF THE RATES / FX / MONEY MODULE (illustrative fixed thresholds, untested)"
    )
    print("=" * 100)

    def last(s: pd.Series) -> tuple[float, str]:
        s = s.dropna()
        return float(s.iloc[-1]), s.index[-1].strftime("%Y-%m-%d")

    def ago(s: pd.Series, days: int) -> float:
        s = s.dropna()
        return float(s.loc[: s.index[-1] - pd.Timedelta(days=days)].iloc[-1])

    votes = {}
    # A policy stance
    y2, dt2 = last(f("DGS2"))
    effr, dte = last(f("EFFR"))
    path = y2 - effr
    st = stance_inputs(d)
    real, core = st["real_policy"].dropna().iloc[-1], st["core_yoy"].dropna().iloc[-1]
    d2_3m = y2 - ago(f("DGS2"), 91)
    la = label3(
        path,
        -0.25,
        0.25,
        ("easing (cuts priced)", "neutral", "tightening (hikes priced)"),
    )
    votes["A"] = {"easing (cuts priced)": -1, "neutral": 0}.get(la, 1)
    print(
        f"A policy stance   2Y {y2:.2f} ({dt2}) - EFFR {effr:.2f} ({dte}) = {100 * path:+.0f}bp -> {la}"
    )
    print(
        f"                  2Y 3m change {100 * d2_3m:+.0f}bp; real policy rate (DFF - core CPI y/y "
        f"{core:.2f}%) = {real:+.2f}% -> {label3(real, 0, 1, ('accommodative', 'neutral', 'restrictive'))}"
    )
    # B curve
    y10, dt10 = last(d.y10)
    d10_6m = y10 - ago(d.y10, 182)
    slope, _ = last(f("DGS10") - f("DGS3MO"))
    rr, dtr = last(f("DFII10"))
    tp, dtp = last(f("THREEFYTP10"))
    lb = label3(100 * d10_6m, -50, 50, ("easing", "neutral", "tightening"))
    votes["B"] = {"easing": -1, "neutral": 0}.get(lb, 1)
    print(
        f"B curve           10Y {y10:.2f} ({dt10}), 6m change {100 * d10_6m:+.0f}bp -> {lb}; "
        f"10Y-3M {100 * slope:+.0f}bp; real 10Y {rr:.2f} ({dtr}); Kim-Wright TP {tp:.2f} ({dtp}, label only)"
    )
    # C rates vol
    rv = rv10_daily(d).dropna()
    rvm = me(known(rv)).loc[EVAL_START:]
    pct = float((rvm.iloc[:-1] < rv.iloc[-1]).mean())
    lc = "stress" if pct > 0.95 else "elevated" if pct > 0.80 else "normal"
    votes["C"] = {"normal": 0, "elevated": 1, "stress": 1}[lc]
    print(
        f"C rates vol       RV10 {rv.iloc[-1]:.1f}bp/day ({rv.index[-1]:%Y-%m-%d}), percentile vs 1993+ "
        f"month-ends {100 * pct:.0f} -> {lc}"
    )
    # D funding
    a, _ = alerts(d)
    x = funding_frame(d)
    lastd = x.index[-1]
    recent = a.loc[a.index >= a.index[-5]]
    active = [c for c in a.columns if recent[c].any()]
    me_recent = x.loc[x["calendar"]].iloc[-3:]
    res = f("WRESBAL")
    ld = "stress" if len(active) >= 2 else "elevated" if active else "normal"
    votes["D"] = {"normal": 0, "elevated": 1, "stress": 1}[ld]
    print(
        f"D funding         ({lastd:%Y-%m-%d}) SOFR-IORB {x['sofr_iorb_bp'].dropna().iloc[-1]:+.0f}bp, "
        f"EFFR-IORB {x['effr_iorb_bp'].dropna().iloc[-1]:+.0f}bp, repo ops ${x['repo_ops_bn'].iloc[-1]:.1f}bn, "
        f"CP-bill {x['cp_bill_bp'].dropna().iloc[-1]:+.0f}bp; reserves ${res.iloc[-1] / 1e6:.2f}tn "
        f"(13w {100 * (res.iloc[-1] / res.iloc[-14] - 1):+.1f}%)"
    )
    print(
        "                  last calendar days: "
        + "; ".join(
            f"{i:%m-%d} SOFR-IORB {r.sofr_iorb_bp:+.0f}bp repo ${r.repo_ops_bn:.0f}bn"
            for i, r in me_recent.iterrows()
        )
    )
    print(
        f"                  active alerts (last 5 sessions): {active or 'none'} -> {ld}"
    )
    # E credit
    baa, dtb = last(f("BAA10Y"))
    print(
        f"E credit          BAA-10Y {baa:.2f} ({dtb}), 3m change {100 * (baa - ago(f('BAA10Y'), 91)):+.0f}bp (confirmation only)"
    )
    # F dollar
    dol, dtd = last(f("DTWEXBGS"))
    d6 = math.log(dol / ago(f("DTWEXBGS"), 182))
    d3 = math.log(dol / ago(f("DTWEXBGS"), 91))
    jpy, dtj = last(f("DEXJPUS"))
    j10 = math.log(jpy / ago(f("DEXJPUS"), 14))
    lf = "up-trend (tightening)" if d6 > 0 else "down-trend (easing)"
    votes["F"] = 1 if d6 > 0.03 else -1 if d6 < -0.03 else 0
    print(
        f"F dollar          broad {dol:.2f} ({dtd}) 6m {100 * d6:+.1f}% 3m {100 * d3:+.1f}% -> state {lf}; "
        f"alert 3m>+4%: {'ON' if d3 > 0.04 else 'off'}; USDJPY {jpy:.2f} ({dtj}) 2w {100 * j10:+.1f}%"
    )
    # G1 China
    cn = latest_vintage(CN_YIELDS)
    cn10 = cn["cn10y"].dropna()
    c6 = cn10.iloc[-1] - float(
        cn10.loc[: cn10.index[-1] - pd.Timedelta(days=182)].iloc[-1]
    )
    spread = cn10.iloc[-1] - y10
    cny, dtc = last(f("DEXCHUS"))
    cny6 = math.log(cny / ago(f("DEXCHUS"), 182))
    fr = cfets_fr007(d.cache)
    g1 = label3(100 * c6, -20, 20, ("easing", "neutral", "tightening"))
    votes["G1"] = {"easing": 1, "neutral": 0}.get(g1, -1)
    fr_txt = (
        f"FR007 20d {fr.rolling(20).mean().iloc[-1]:.2f}% ({fr.index[-1]:%Y-%m-%d}, 3m "
        f"{100 * (fr.rolling(20).mean().iloc[-1] - fr.rolling(20).mean().iloc[-64]):+.0f}bp)"
        if len(fr)
        else "FR007 n/a"
    )
    dr = cfets_fr007(d.cache, "FDR007")
    if len(dr):
        fr_txt += f"; DR007 {dr.iloc[-1]:.2f}% (label only, history from 2017)"
    print(
        f"G1 China          CGB10Y {cn10.iloc[-1]:.3f} ({cn10.index[-1]:%Y-%m-%d}) 6m {100 * c6:+.0f}bp -> {g1}; "
        f"CN-US 10Y {100 * spread:+.0f}bp; USDCNY {cny:.4f} ({dtc}) 6m {100 * cny6:+.1f}%; {fr_txt}"
    )
    # G2 HK
    hkd, dth = last(f("DEXHKUS"))
    hk = hkma(d.cache)
    if len(hk):
        hb = hk.dropna(subset=["hibor_fixing_1m"]).iloc[-1]
        bill = f("DTB4WK").iloc[-1]
        gap = hb["hibor_fixing_1m"] - bill
        g2 = (
            "weak-side stress"
            if hkd >= 7.845
            else "weak-side watch"
            if hkd >= 7.835
            else "normal"
        )
        votes["G2"] = 1 if hkd >= 7.835 and gap < 0 else 0
        print(
            f"G2 Hong Kong      USDHKD {hkd:.4f} ({dth}) distance to 7.85 {10000 * (7.85 - hkd):.0f} pips -> {g2}; "
            f"1M HIBOR {hb['hibor_fixing_1m']:.2f} - 1M bill {bill:.2f} = {100 * gap:+.0f}bp; "
            f"aggregate balance HK${hb['closing_balance'] / 1000:.1f}bn ({hk.index[-1]:%Y-%m-%d})"
        )
    # Inflation regime label
    c = stock_bond_corr(d)["trail"].dropna()
    head = st["head_yoy"].dropna().iloc[-1]
    core_rising = st["core_yoy"].dropna().diff(6).iloc[-1] > 0
    print(
        f"Inflation regime  trailing 52w stock-bond corr {c.iloc[-1]:+.2f} ({c.index[-1]:%Y-%m}) -> "
        f"{'POSITIVE (rates shocks hit both; duration not a hedge)' if c.iloc[-1] > 0 else 'NEGATIVE (duration hedges equities)'}; "
        f"core CPI {core:.2f}% ({'rising' if core_rising else 'falling'} over 6m), headline {head:.2f}% -> "
        f"I1 (core>3) says {'positive' if core > 3 else 'negative'}, "
        f"I3 says {'positive' if core > 2.5 and core_rising else 'negative'}"
    )
    # Duration tilt
    sig = duration_signals(d).dropna()
    sl = sig.iloc[-1]
    print(
        f"Duration tilt     signals at {sig.index[-1]:%Y-%m-%d}: trend {sl['S1_trend']:+.0f} carry {sl['S2_carry']:+.0f} "
        f"equity {sl['S3_equity']:+.0f} commodity {sl['S4_commodity']:+.0f} -> vote {sl['S5_vote']:+.2f}, "
        f"multiplier {1 + 0.5 * sl['S5_vote']:.2f}x (trend-only {1 + 0.5 * sl['S1_trend']:.2f}x)"
    )
    # Scores
    us = np.mean([votes["A"], votes["B"], votes["C"]])
    fund = np.mean([votes["D"], votes["F"]])
    china = np.mean([votes["G1"], votes.get("G2", 0)])
    print(
        f"Scores (equal-weight sub-block votes, labels only): US rates pressure {us:+.2f}; "
        f"funding & dollar stress {fund:+.2f}; China/HK ease {china:+.2f}"
    )


# ---------------------------------------------------------------- main


def show(title: str, df: pd.DataFrame, digits: int = 3) -> None:
    print(f"\n=== {title} ===")
    print(
        df.round(digits).to_string(
            index=isinstance(df.index, pd.MultiIndex)
            or df.index.name is not None
            or not isinstance(df.index, pd.RangeIndex)
        )
    )


def main() -> None:
    cache = Path(sys.argv[1])
    gaps = fetch(cache)
    d = Data(cache)
    print("Unreachable sources:", gaps or "none")
    print(
        f"Data ends: DGS10 {d.y10.index[-1]:%Y-%m-%d}, FF {ff_monthly(cache).index[-1]:%Y-%m}, "
        f"US equity daily {d.eq_daily.index[-1]:%Y-%m-%d}, dollar {d.dollar.index[-1]:%Y-%m-%d}, "
        f"bond monthly {d.bond_ex_m.index[-1]:%Y-%m}"
    )

    full, sub, etf, track = t1(d)
    show("T1 duration timing 1993-2026 (rebuilt 10Y, multiplier 1 + 0.5*signal)", full)
    show("T1 by subperiod", sub)
    show("T1 rebuilt 10Y vs ETFs (monthly, 2010+)", track)
    show("T1 cross-check on IEF / TLT excess returns (2010+)", etf)

    ic, cond, share = t2(d)
    show(
        "T2 dollar: Spearman IC of signal vs next 1m / 3m broad-dollar log change",
        ic.pivot_table(index=["signal", "h"], columns="period", values=["IC", "t"]),
    )
    show("T2 dollar state (6m change > 0) and next-month returns", cond)
    show("T2 share of months in dollar up-trend", share)

    rows, cells, reg, agree = t3(d)
    show(
        "T3 rates-vol and VIX states (expanding 80th pct from 1993, labels 1996+)",
        rows,
        4,
    )
    show("T3 2x2 cells (rv, vix) -> next month", cells, 4)
    show("T3 does RV10 add to VIX? next-month log equity vol / return, NW t", reg)
    show("T3 overlap of states", agree)

    sp, summ, pred, cal = t4(d)
    show("T4 calendar filter: threshold days on calendar vs other days, 2018-04+", cal)
    show("T4 alert spells since 2018-04 (gap <= 10 business days merged)", sp, 1)
    show("T4 alert summary", summ)
    show(
        "T4 alert months vs other months (2018-05+): same month and next month",
        pred.pivot_table(
            index=["alert", "outcome"],
            columns="timing",
            values=["n_alert", "mean_alert", "mean_other", "welch_t"],
        ),
        4,
    )

    show("T5 policy-stance labels: forward excess returns by state", t5(d))

    rules, base, by_year = t6(d)
    show(
        "T6 inflation-regime rules vs sign of forward 52w stock-bond correlation", rules
    )
    show("T6 base rates", base)
    show(
        "T6 by year: share of months positive forward sign / rule on, mean core CPI",
        by_year,
        2,
    )

    t7r = t7(d)
    show(
        "T7 China/HK: Spearman IC, h = 1 month",
        t7r.loc[t7r["h"] == 1].pivot_table(
            index="signal", columns=["target", "period"], values="IC"
        ),
    )
    show(
        "T7 China/HK: Spearman IC, h = 3 months",
        t7r.loc[t7r["h"] == 3].pivot_table(
            index="signal", columns=["target", "period"], values="IC"
        ),
    )
    show(
        "T7 full-sample t (effective n = n/h)",
        t7r.loc[t7r["period"] == "full"].pivot_table(
            index="signal", columns=["target", "h"], values=["n", "t"]
        ),
        2,
    )
    sig_counts = (t7r["t"].abs() > 2).groupby(t7r["period"]).agg(["sum", "size"])
    show("T7 count of |t| > 2 by period", sig_counts)

    corr, bstats, pca, load, comp = t8(d)
    show("T8 correlation of weekly changes", corr, 2)
    show("T8 within vs between block", bstats)
    show("T8 PCA eigenvalues vs permutation null", pca)
    show("T8 loadings", load)
    show("T8 block composites correlation and monthly eigenvalues", comp)

    current_state(d)


if __name__ == "__main__":
    main()
