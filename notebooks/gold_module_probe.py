"""Exploratory probe of a gold monitoring module.

NOT preregistered. Every number printed here is exploratory and must not go into
ledger/experiments. The test list (38 rule variants) is written in
docs/macro-modules/gold_empirical.md.

Holdout: no gold return statistic is computed on data before 1993-01. Earlier World Bank
prices are loaded only to warm up 10/12-month lookbacks for signals dated 1993 onward.

Inputs (all public, cached under <cache_dir>):
  fred/<ID>.csv              FRED fredgraph.csv (DFII10, DTWEXBGS, DTWEXM, GVZCLS, DFF, DGS2,
                             DGS10, TB3MS, DEXCHUS)
  wb/CMO-...Monthly.xlsx     World Bank Pink Sheet (monthly AVERAGE gold, silver, copper)
  cftc/{disagg,legacy}_gold.csv  CFTC Socrata COT, COMEX gold (088691)
  gpr/data_gpr_export.dta    Caldara-Iacoviello geopolitical risk index (monthly)
  ff/F-F_Research_Data_Factors.csv  Ken French monthly market factor
  china/*.csv                optional, written by the AKShare helper (see CHINA_HELPER)
Local: data/market/us/clean/daily.parquet (GLD, SLV, GDX, BIL adjusted closes, 2010+).

Parts (numbering follows the note): T1 fair-value gap, T2 trend, T3 froth count, T4 volatility
state, T5 positioning, T6 conditioning on other modules' states, T7 ratios, T8 China tags,
T9 2024-2026 case study, then the module's CURRENT STATE.

Usage (repository root):  .venv/bin/python notebooks/gold_module_probe.py <cache_dir>
"""

from __future__ import annotations

import io
import math
import re
import sys
import warnings
import zipfile
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import requests
from lxml import etree

warnings.filterwarnings("ignore", message="Sorting by default")

FRED_IDS = [
    "DFII10",  # 10Y TIPS yield, percent, daily
    "DTWEXBGS",  # nominal broad dollar index, Jan 2006 = 100, daily from 2006
    "DTWEXM",  # major-currency dollar index, Mar 1973 = 100, daily to Jan 2020
    "GVZCLS",  # CBOE gold ETF volatility index, annualised percent, daily from 2008-06
    "DFF",  # effective fed funds rate, percent, daily
    "DGS2",  # 2Y Treasury yield, percent
    "DGS10",  # 10Y Treasury yield, percent
    "TB3MS",  # 3-month T-bill, percent, monthly average
    "DEXCHUS",  # CNY per USD, daily noon buying rate
]
WB_PAGE = "https://www.worldbank.org/en/research/commodity-markets"
WB_FALLBACK = (
    "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/"
    "related/CMO-Historical-Data-Monthly.xlsx"
)
GPR_URL = "https://www.matteoiacoviello.com/gpr_files/data_gpr_export.dta"
FF_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip"
CFTC_URL = "https://publicreporting.cftc.gov/resource/{}.json"
GOLD_CODE = "088691"
US_CLEAN = Path("data/market/us/clean/daily.parquet")
OZ_G = 31.1034768  # grams per troy ounce
FIRST_SIGNAL = pd.Timestamp(
    "1993-01-31"
)  # first signal date allowed on World Bank data
RNG_SEED = 20261202

CHINA_HELPER = '''"""China demand tags via AKShare. Run in a THROWAWAY venv (never the project .venv):
python3 -m venv /tmp/aksenv && /tmp/aksenv/bin/pip install akshare
/tmp/aksenv/bin/python -I fetch_china.py <cache_dir>
"""
import sys
from pathlib import Path

import akshare as ak
import pandas as pd

out = Path(sys.argv[1]) / "china"
out.mkdir(parents=True, exist_ok=True)
# Shanghai Gold Benchmark (SGE public page), CNY per gram, AM and PM fixes, from 2016-04
ak.spot_golden_benchmark_sge().to_csv(out / "sge_benchmark.csv", index=False)
# PBoC gold reserves (10k troy oz) and FX reserves (USD 100m), monthly, Sina mirror of SAFE data
ak.macro_china_foreign_exchange_gold().to_csv(out / "pboc_gold.csv", index=False)
# SSE gold ETF shares outstanding (codes 518xxx) at month ends, SSE public page
rows = []
for m in pd.date_range("2016-01-31", pd.Timestamp.today(), freq="ME"):
    for back in range(0, 8):
        d = (m - pd.Timedelta(days=back)).strftime("%Y%m%d")
        try:
            df = ak.fund_etf_scale_sse(date=d)
        except Exception:
            continue
        if len(df):
            sel = df[df["基金代码"].astype(str).str.startswith("518")]
            for _, r in sel.iterrows():
                rows.append((m.date(), d, str(r["基金代码"]), float(r["基金份额"])))
            break
pd.DataFrame(rows, columns=["month", "stat_date", "code", "shares"]).to_csv(
    out / "sse_gold_etf_shares.csv", index=False
)
'''

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 200)


# ---------------------------------------------------------------- downloads


def _get(url: str, **kw) -> requests.Response:
    r = requests.get(
        url, timeout=120, **kw
    )  # default client UA; FRED rejects custom ones
    r.raise_for_status()
    return r


def fetch(cache: Path) -> None:
    """Download every public input once; later runs read the cache."""
    for sub in ("fred", "wb", "gpr", "ff", "cftc", "china"):
        (cache / sub).mkdir(parents=True, exist_ok=True)
    for sid in FRED_IDS:
        path = cache / "fred" / f"{sid}.csv"
        if not path.exists():
            path.write_text(
                _get(
                    "https://fred.stlouisfed.org/graph/fredgraph.csv",
                    params={"id": sid},
                ).text
            )
    wb = cache / "wb" / "CMO-Historical-Data-Monthly.xlsx"
    if not wb.exists():
        page = _get(WB_PAGE).text
        m = re.search(r"https://[^\"']*CMO-Historical-Data-Monthly\.xlsx", page)
        wb.write_bytes(_get(m.group(0) if m else WB_FALLBACK).content)
    gpr = cache / "gpr" / "data_gpr_export.dta"
    if not gpr.exists():
        gpr.write_bytes(_get(GPR_URL).content)
    ff = cache / "ff" / "F-F_Research_Data_Factors.csv"
    if not ff.exists():
        with zipfile.ZipFile(io.BytesIO(_get(FF_URL).content)) as z:
            ff.write_bytes(z.read("F-F_Research_Data_Factors.csv"))
    cot = {
        "disagg": (
            "72hh-3qpy",
            "open_interest_all,m_money_positions_long_all,m_money_positions_short_all",
        ),
        "legacy": (
            "6dca-aqww",
            "open_interest_all,noncomm_positions_long_all,noncomm_positions_short_all",
        ),
    }
    for name, (dataset, cols) in cot.items():
        path = cache / "cftc" / f"{name}_gold.csv"
        if not path.exists():
            params = {
                "$select": "report_date_as_yyyy_mm_dd," + cols,
                "$where": f"cftc_contract_market_code='{GOLD_CODE}'",
                "$order": "report_date_as_yyyy_mm_dd",
                "$limit": 50000,
            }
            pd.DataFrame(_get(CFTC_URL.format(dataset), params=params).json()).to_csv(
                path, index=False
            )
    if not (cache / "china" / "sge_benchmark.csv").exists():
        (cache / "china" / "fetch_china.py").write_text(CHINA_HELPER)
        print(
            "China tags missing: run cache/china/fetch_china.py in a throwaway AKShare venv"
        )


# ---------------------------------------------------------------- loaders


def fred(cache: Path, sid: str) -> pd.Series:
    d = pd.read_csv(cache / "fred" / f"{sid}.csv", na_values=".")
    d.columns = ["date", "v"]
    s = pd.Series(d["v"].astype(float).to_numpy(), index=pd.to_datetime(d["date"]))
    return s.dropna().rename(sid)


def world_bank(cache: Path) -> pd.DataFrame:
    """Monthly averages: gold and silver USD/troy oz, copper USD/metric ton, month-end index."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rel_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    z = zipfile.ZipFile(cache / "wb" / "CMO-Historical-Data-Monthly.xlsx")
    shared = [
        "".join(si.itertext())
        for si in etree.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns)
    ]
    book = etree.fromstring(z.read("xl/workbook.xml"))
    rels = etree.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    rid = next(
        s.get(rel_ns)
        for s in book.find("m:sheets", ns)
        if s.get("name") == "Monthly Prices"
    )
    target = next(r.get("Target") for r in rels if r.get("Id") == rid)
    sheet = etree.fromstring(z.read("xl/" + target.removeprefix("/xl/")))
    grid: dict[int, dict[str, str]] = {}
    for row in sheet.iter(f"{{{ns['m']}}}row"):
        for c in row.findall("m:c", ns):
            v = c.find("m:v", ns)
            if v is None:
                continue
            ref = c.get("r")
            col = ref.rstrip("0123456789")
            grid.setdefault(int(ref[len(col) :]), {})[col] = (
                shared[int(v.text)] if c.get("t") == "s" else v.text
            )
    head_row = next(r for r, cells in grid.items() if "Gold" in cells.values())
    cols = {
        name: next(k for k, v in grid[head_row].items() if v == name)
        for name in ("Gold", "Silver", "Copper")
    }
    units = {name: grid[head_row + 1].get(col) for name, col in cols.items()}
    assert units == {
        "Gold": "($/troy oz)",
        "Silver": "($/troy oz)",
        "Copper": "($/mt)",
    }, units
    recs = []
    for cells in grid.values():
        key = cells.get("A", "")
        if re.fullmatch(r"\d{4}M\d{2}", key):
            recs.append(
                {
                    "month": pd.Timestamp(f"{key[:4]}-{key[5:]}-01")
                    + pd.offsets.MonthEnd(0),
                    **{
                        n.lower(): pd.to_numeric(cells.get(c), errors="coerce")
                        for n, c in cols.items()
                    },
                }
            )
    return pd.DataFrame(recs).set_index("month").sort_index()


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


def cot(cache: Path, name: str) -> pd.DataFrame:
    """Net long / open interest for managed money (disagg) or non-commercials (legacy).
    Positions are as of Tuesday and released Friday: 'avail' = report date + 3 days."""
    d = pd.read_csv(cache / "cftc" / f"{name}_gold.csv")
    d["report"] = pd.to_datetime(d["report_date_as_yyyy_mm_dd"])
    pre = "m_money" if name == "disagg" else "noncomm"
    d["net_oi"] = (
        d[f"{pre}_positions_long_all"] - d[f"{pre}_positions_short_all"]
    ) / d["open_interest_all"]
    d["avail"] = d["report"] + pd.Timedelta(days=3)
    return d[["report", "avail", "net_oi"]].sort_values("report").reset_index(drop=True)


def gpr(cache: Path) -> pd.DataFrame:
    d = pd.read_stata(cache / "gpr" / "data_gpr_export.dta")
    d.index = pd.to_datetime(d["month"]) + pd.offsets.MonthEnd(0)
    return d[["GPR", "GPRT", "GPRA"]].dropna()


def ff_monthly(cache: Path) -> pd.DataFrame:
    rows = []
    for line in (
        (cache / "ff" / "F-F_Research_Data_Factors.csv").read_text().splitlines()
    ):
        parts = [p.strip() for p in line.split(",")]
        if "Annual" in line:
            break
        if len(parts) == 5 and len(parts[0]) == 6 and parts[0].isdigit():
            rows.append((parts[0], float(parts[1]), float(parts[4])))
    df = pd.DataFrame(rows, columns=["ym", "mkt_rf", "rf"])
    df.index = pd.to_datetime(df["ym"], format="%Y%m") + pd.offsets.MonthEnd(0)
    return df[["mkt_rf", "rf"]] / 100


def broad_dollar(cache: Path) -> pd.Series:
    """Daily broad dollar, DTWEXBGS from 2006, DTWEXM log changes spliced before."""
    new, old = fred(cache, "DTWEXBGS"), fred(cache, "DTWEXM")
    old = old.loc[: new.index[0]]
    scaled = old / old.iloc[-1] * new.iloc[0]
    return pd.concat([scaled.iloc[:-1], new]).rename("dollar")


# ---------------------------------------------------------------- statistics


def ols(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    a = np.column_stack([np.ones(len(y)), x])
    b = np.linalg.lstsq(a, y, rcond=None)[0]
    return b, y - a @ b


def nw_t(x: np.ndarray | pd.Series, y: np.ndarray | pd.Series, lags: int) -> float:
    """Newey-West t-statistic of the slope in y = a + b x."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    a = np.column_stack([np.ones(len(y)), x])
    b, u = ols(x, y)
    xu = a * u[:, None]
    s = xu.T @ xu
    for lag in range(1, lags + 1):
        w = 1 - lag / (lags + 1)
        g = xu[lag:].T @ xu[:-lag]
        s += w * (g + g.T)
    inv = np.linalg.inv(a.T @ a)
    v = inv @ s @ inv
    return float(b[1] / math.sqrt(v[1, 1]))


def nw_coef(x: np.ndarray, y: np.ndarray, lags: int) -> tuple[np.ndarray, np.ndarray]:
    """OLS with intercept; returns coefficients and Newey-West t-statistics."""
    a = np.column_stack([np.ones(len(y)), x])
    b, u = ols(x, y)
    xu = a * u[:, None]
    s = xu.T @ xu
    for lag in range(1, lags + 1):
        g = xu[lag:].T @ xu[:-lag]
        s += (1 - lag / (lags + 1)) * (g + g.T)
    inv = np.linalg.inv(a.T @ a)
    return b, b / np.sqrt(np.diag(inv @ s @ inv))


def spearman(a: pd.Series, b: pd.Series) -> float:
    return float(a.rank().corr(b.rank()))


def t_eff(r: float, n: int, h: int) -> float:
    """t of a correlation r on the effective sample n/h (h = periods each target overlaps).
    Audit 2026-12-02: Newey-West t with about h lags is oversized on these samples (simulated
    rejection 9-19% at a nominal 5% for persistent signals), so t_n/h is the one to read."""
    ne = n / h
    if not np.isfinite(r) or ne < 4:
        return float("nan")
    return float(r * math.sqrt(ne - 2) / math.sqrt(max(1e-12, 1 - r**2)))


def known(s: pd.Series, bdays: int = 1, days: int = 0) -> pd.Series:
    """Re-date a series to when it is published (FRED daily: next business day; H.10: +7 days)."""
    out = s.copy()
    out.index = out.index + pd.offsets.BDay(bdays) + pd.Timedelta(days=days)
    return out[~out.index.duplicated(keep="last")]


def sharpe(x: np.ndarray | pd.Series, ppy: int = 12) -> float:
    x = np.asarray(x, dtype=float)
    sd = x.std(ddof=1)
    return float(x.mean() / sd * math.sqrt(ppy)) if sd > 0 else float("nan")


def maxdd(total: np.ndarray | pd.Series) -> float:
    w = np.cumprod(1 + np.asarray(total, dtype=float))
    return float((w / np.maximum.accumulate(w) - 1).min())


def boot_sharpe_diff(
    a: np.ndarray, b: np.ndarray, block: int = 12, n: int = 2000
) -> tuple[float, float, float]:
    """Stationary bootstrap (Politis-Romano) of Sharpe(a) - Sharpe(b) on paired monthly
    excess returns. Returns the 5th and 95th percentiles and the share of draws > 0."""
    rng = np.random.default_rng(RNG_SEED)
    t = len(a)
    out = np.empty(n)
    for i in range(n):
        idx = np.empty(t, dtype=int)
        idx[0] = rng.integers(t)
        jump = rng.random(t) < 1 / block
        starts = rng.integers(t, size=t)
        for k in range(1, t):
            idx[k] = starts[k] if jump[k] else (idx[k - 1] + 1) % t
        out[i] = sharpe(a[idx]) - sharpe(b[idx])
    return (
        float(np.percentile(out, 5)),
        float(np.percentile(out, 95)),
        float((out > 0).mean()),
    )


def exp_q(s: pd.Series, q: float, min_obs: int) -> pd.Series:
    """Expanding quantile of strictly earlier observations."""
    return s.expanding(min_periods=min_obs).quantile(q).shift(1)


def exp_pct(s: pd.Series, min_obs: int) -> pd.Series:
    """Expanding percentile rank of today's value among all values up to today."""
    return s.expanding(min_periods=min_obs).rank(pct=True)


def fwd_daily(p: pd.Series, h: int) -> pd.Series:
    """Return from the next session's close to h sessions later (entry at t+1)."""
    return p.shift(-1 - h) / p.shift(-1) - 1


def fwd_maxdd_daily(p: pd.Series, h: int) -> pd.Series:
    """Worst close over (t+1, t+1+h] relative to the entry close at t+1."""
    entry = p.shift(-1)
    fut_min = p[::-1].rolling(h, min_periods=h).min()[::-1].shift(-2)
    return fut_min / entry - 1


def fmt(df: pd.DataFrame, nd: int = 3) -> str:
    return df.round(nd).to_string()


# ---------------------------------------------------------------- shared series


def month_first_close(p: pd.Series) -> pd.Series:
    """Close of the first session of each month, indexed at that month's end."""
    g = p.groupby(p.index.to_period("M"))
    s = g.first()
    s.index = s.index.to_timestamp("M")
    return s


def month_last_close(p: pd.Series) -> pd.Series:
    return p.resample("ME").last()


def completed_month_close(p: pd.Series) -> pd.Series:
    """Month-end closes, dropping the final month if its last business day is not in p."""
    me = month_last_close(p)
    if p.index[-1] < p.index[-1] + pd.offsets.BMonthEnd(0):
        me = me.iloc[:-1]
    return me


def twap_hold(avg: pd.Series) -> pd.Series:
    """World Bank data: position decided at end of month t, executed at the month t+1 average,
    held to the month t+2 average. No overlap with any price used by the signal."""
    return avg.shift(-2) / avg.shift(-1) - 1


def twap_fwd(avg: pd.Series, h: int) -> pd.Series:
    return avg.shift(-1 - h) / avg.shift(-1) - 1


def first_session_hold(p: pd.Series) -> pd.Series:
    """Daily data: month-end signal, entry at the close of the first session of month t+1,
    exit at the close of the first session of month t+2."""
    f = month_first_close(p)
    return f.shift(-2) / f.shift(-1) - 1


def first_session_fwd(p: pd.Series, h: int) -> pd.Series:
    f = month_first_close(p)
    return f.shift(-1 - h) / f.shift(-1) - 1


# ---------------------------------------------------------------- T1 fair-value gap


def rolling_fit(
    y: pd.Series, x: pd.DataFrame, window: int
) -> tuple[pd.DataFrame, pd.Series]:
    """Rolling OLS ending at each date (in-window R2 and betas) and the out-of-sample
    residual e_t = y_t - b_{t-1} x_t (intercept estimated but not subtracted)."""
    yv, xv = y.to_numpy(), x.to_numpy()
    rows, oos = [], pd.Series(np.nan, index=y.index)
    for j in range(window - 1, len(y)):
        sl = slice(j - window + 1, j + 1)
        b, u = ols(xv[sl], yv[sl])
        r2 = 1 - u.var() / yv[sl].var()
        rows.append((y.index[j], r2, *b, u.std(ddof=x.shape[1] + 1)))
        if j + 1 < len(y):
            oos.iloc[j + 1] = yv[j + 1] - xv[j + 1] @ b[1:]
    fit = pd.DataFrame(
        rows, columns=["date", "r2", "alpha", *x.columns, "resid_sd"]
    ).set_index("date")
    return fit, oos


def gap_z(oos: pd.Series, fit: pd.DataFrame, k: int) -> pd.Series:
    sd = fit["resid_sd"].shift(1).reindex(oos.index)
    return oos.rolling(k).sum() / (sd * math.sqrt(k))


def t1_weekly(px: pd.DataFrame, cache: Path) -> dict:
    gld = px["GLD"].resample("W-FRI").last()
    wk = pd.DataFrame(
        {
            "y": np.log(gld).diff(),
            "d_tips": fred(cache, "DFII10").resample("W-FRI").last().diff(),
            "d_usd": np.log(fred(cache, "DTWEXBGS").resample("W-FRI").last()).diff(),
        }
    ).dropna()
    fit, oos = rolling_fit(wk["y"], wk[["d_tips", "d_usd"]], 156)
    out = {"fit": fit, "oos": oos, "wk": wk}
    out["gap13"] = gap_z(oos, fit, 13)
    out["gap26"] = gap_z(oos, fit, 26)
    # Static contemporaneous fits by period (context for the post-2022 break)
    static = []
    for a, b in (
        ("2010", "2021"),
        ("2010", "2015"),
        ("2016", "2021"),
        ("2022", "2026"),
        ("2022", "2024"),
        ("2025", "2026"),
        ("2026", "2026"),
    ):
        d = wk.loc[a:b]
        beta, u = ols(d[["d_tips", "d_usd"]].to_numpy(), d["y"].to_numpy())
        static.append(
            {
                "period": f"{a}-{b}",
                "weeks": len(d),
                "R2_%": 100 * (1 - u.var() / d["y"].var()),
                "b_tips(per 100bp)": beta[1],
                "b_usd": beta[2],
                "alpha_ann_%": 100 * 52 * beta[0],
            }
        )
    out["static"] = pd.DataFrame(static).set_index("period")
    # Forward GLD returns starting one week after the signal (FRED data usable next session)
    rows = []
    for name in ("gap13", "gap26"):
        for h in (4, 13, 26, 52):
            fwd = gld.shift(-1 - h) / gld.shift(-1) - 1
            d = pd.concat([out[name], fwd], axis=1).dropna()
            d.columns = ["s", "f"]
            nonover = d.iloc[::h]
            rows.append(
                {
                    "signal": name,
                    "h_weeks": h,
                    "n": len(d),
                    "IC": spearman(d["s"], d["f"]),
                    "NW_t": nw_t(d["s"], d["f"], h + int(name[3:])),
                    "t_n/h": t_eff(spearman(d["s"], d["f"]), len(d), h),
                    "IC_nonoverlap": spearman(nonover["s"], nonover["f"]),
                    "n_nonoverlap": len(nonover),
                    "fwd%_gap>1.5": 100 * d.loc[d["s"] > 1.5, "f"].mean(),
                    "fwd%_gap<-1.5": 100 * d.loc[d["s"] < -1.5, "f"].mean(),
                    "fwd%_all": 100 * d["f"].mean(),
                }
            )
    out["pred"] = pd.DataFrame(rows)
    # Calendar-year attribution: log return = real-yield part + dollar part + residual
    b_prev = fit[["d_tips", "d_usd"]].shift(1).reindex(wk.index)
    attr = pd.DataFrame(
        {
            "gold": wk["y"],
            "real_yield": b_prev["d_tips"] * wk["d_tips"],
            "dollar": b_prev["d_usd"] * wk["d_usd"],
        }
    ).dropna()
    attr["residual"] = attr["gold"] - attr["real_yield"] - attr["dollar"]
    # Weeks are bucketed by the year of their ending Friday, so a year's first week can hold up
    # to four sessions of the previous year (audit: the week to 2026-01-02 holds 29-31 Dec 2025)
    out["attr"] = 100 * attr.groupby(attr.index.year).sum()
    out["attr_weekly"] = 100 * attr
    out["cum_resid"] = oos.dropna().cumsum()
    return out


def t1_monthly(wb: pd.DataFrame, cache: Path) -> dict:
    m = pd.DataFrame(
        {
            "gold": wb["gold"],
            "tips": fred(cache, "DFII10").resample("ME").mean(),
            "usd": broad_dollar(cache).resample("ME").mean(),
        }
    ).loc["2003-01":]
    d = pd.DataFrame(
        {
            "y": np.log(m["gold"]).diff(),
            "d_tips": m["tips"].diff(),
            "d_usd": np.log(m["usd"]).diff(),
        }
    ).dropna()
    fit, oos = rolling_fit(d["y"], d[["d_tips", "d_usd"]], 60)
    g3 = gap_z(oos, fit, 3)
    rows = []
    for h in (1, 3, 6, 12):
        f = twap_fwd(wb["gold"], h)
        x = pd.concat([g3, f], axis=1).dropna()
        x.columns = ["s", "f"]
        rows.append(
            {
                "signal": "gap3m (WB monthly avg)",
                "h_months": h,
                "n": len(x),
                "from": x.index[0].strftime("%Y-%m"),
                "IC": spearman(x["s"], x["f"]),
                "NW_t": nw_t(x["s"], x["f"], h + 3),
                "t_n/h": t_eff(spearman(x["s"], x["f"]), len(x), h),
            }
        )
    return {"fit": fit, "gap3": g3, "pred": pd.DataFrame(rows)}


# ---------------------------------------------------------------- T2 trend


def trend_weights(p: pd.Series, rets: pd.Series) -> pd.DataFrame:
    """Monthly long/flat weights from month-end (or monthly average) prices p."""
    w = pd.DataFrame(index=p.index)
    w["R1_tsmom12"] = (p / p.shift(12) > 1).astype(float)
    w["R2_sma10"] = (p > p.rolling(10).mean()).astype(float)
    w["R3_tsmom6"] = (p / p.shift(6) > 1).astype(float)
    w["R4_ma3_12"] = (p.rolling(3).mean() > p.rolling(12).mean()).astype(float)
    w["R5_state"] = (w["R1_tsmom12"] + w["R2_sma10"]) / 2
    vol = rets.rolling(12).std()
    w["_vol"] = vol
    w.loc[p.shift(12).isna(), :] = np.nan
    return w


def vol_scale(w: pd.DataFrame, start: pd.Timestamp) -> pd.Series:
    """R6: R1 x min(1.5, sigma*/sigma_hat), sigma* = expanding median of sigma_hat from start."""
    vol = w["_vol"].loc[start:]
    target = vol.expanding(min_periods=12).median().shift(1)
    scale = (target / vol).clip(upper=1.5).fillna(1.0)
    return (w["R1_tsmom12"].loc[start:] * scale).rename("R6_volscaled")


def perf_table(
    weights: pd.DataFrame,
    hold: pd.Series,
    rf: pd.Series,
    ppy: int,
    periods: list[tuple[str, str]],
    boot: bool = True,
) -> pd.DataFrame:
    rows = []
    ex_bh = (hold - rf).dropna()
    for name in ["buy&hold", *weights.columns]:
        w = (
            pd.Series(1.0, index=ex_bh.index)
            if name == "buy&hold"
            else weights[name].reindex(ex_bh.index)
        )
        d = pd.concat([w.rename("w"), ex_bh.rename("bh"), rf.rename("rf")], axis=1)
        d = d.dropna()
        ex = d["w"] * d["bh"]
        row = {
            "rule": name,
            "from": d.index[0].strftime("%Y-%m"),
            "to": d.index[-1].strftime("%Y-%m"),
            "n": len(d),
            "ann_ex_%": 100 * ppy * ex.mean(),
            "vol_%": 100 * math.sqrt(ppy) * ex.std(),
            "sharpe": sharpe(ex, ppy),
            "maxdd_%": 100 * maxdd(ex + d["rf"]),
            "expo": d["w"].mean(),
            "turn/yr": ppy * d["w"].diff().abs().mean(),
        }
        for a, b in periods:
            sub = d.loc[a:b]
            row[f"SR {a[:4]}-{b[2:4]}"] = sharpe(sub["w"] * sub["bh"], ppy)
        if boot and name != "buy&hold":
            lo, hi, share = boot_sharpe_diff(ex.to_numpy(), d["bh"].to_numpy())
            row["dSR_5%"], row["dSR_95%"], row["P(dSR>0)"] = lo, hi, share
        rows.append(row)
    return pd.DataFrame(rows).set_index("rule")


def t2(wb: pd.DataFrame, px: pd.DataFrame, cache: Path) -> dict:
    out = {}
    # Data set A: World Bank monthly average, TWAP execution
    avg = wb["gold"]
    w = trend_weights(avg, avg.pct_change())
    wa = w.drop(columns="_vol").loc[FIRST_SIGNAL:]
    wa["R6_volscaled"] = vol_scale(w, FIRST_SIGNAL)
    rf = (fred(cache, "TB3MS").resample("ME").last() / 1200).shift(-1)
    hold = twap_hold(avg).loc[FIRST_SIGNAL:]
    out["A"] = perf_table(
        wa,
        hold,
        rf.reindex(hold.index),
        12,
        [
            ("1993-01", "2000-12"),
            ("2001-01", "2011-12"),
            ("2012-01", "2019-12"),
            ("2020-01", "2026-12"),
        ],
    )
    out["A_weights"] = wa
    # Data set B: GLD month-end signal, entry at the first session of the next month
    gld = px["GLD"]
    me = completed_month_close(gld)
    wgt = trend_weights(me, me.pct_change())
    start = pd.Timestamp("2011-01-31")
    wbld = wgt.drop(columns="_vol").loc[start:]
    wbld["R6_volscaled"] = vol_scale(wgt, start)
    hold_b = first_session_hold(gld).loc[start:]
    rf_b = first_session_hold(px["BIL"]).reindex(hold_b.index)
    out["B"] = perf_table(
        wbld, hold_b, rf_b, 12, [("2011-01", "2018-12"), ("2019-01", "2026-12")]
    )
    out["B_weights"] = wbld
    # Replication of the survey's [local] figure: same-close execution (no one-day lag)
    hold_c = (me.shift(-1) / me - 1).loc[start:]
    rf_c = month_last_close(px["BIL"]).pct_change().shift(-1).reindex(hold_c.index)
    out["B_replication"] = perf_table(
        wbld[["R1_tsmom12", "R2_sma10"]], hold_c, rf_c, 12, [], boot=False
    )
    # R7: GLD daily, close above its 200-day average, entry at the next close
    sma = gld.rolling(200).mean()
    w7 = (gld > sma).astype(float).where(sma.notna())
    r = gld.pct_change()
    rbil = px["BIL"].pct_change()
    pos = w7.shift(2)  # signal at t-2 close, entered at t-1 close, earns day t
    d = pd.DataFrame({"w": pos, "r": r, "rf": rbil}).loc["2011-01-01":].dropna()
    ex = d["w"] * (d["r"] - d["rf"])
    exbh = d["r"] - d["rf"]
    mon = pd.DataFrame(
        {
            "s": (1 + ex).resample("ME").prod() - 1,
            "b": (1 + exbh).resample("ME").prod() - 1,
        }
    )
    lo, hi, share = boot_sharpe_diff(mon["s"].to_numpy(), mon["b"].to_numpy())
    out["R7"] = pd.DataFrame(
        [
            {
                "rule": "buy&hold (daily)",
                "ann_ex_%": 100 * 252 * exbh.mean(),
                "vol_%": 100 * math.sqrt(252) * exbh.std(),
                "sharpe": sharpe(exbh, 252),
                "maxdd_%": 100 * maxdd(d["r"]),
                "expo": 1.0,
                "turn/yr": 0.0,
            },
            {
                "rule": "R7_sma200d",
                "ann_ex_%": 100 * 252 * ex.mean(),
                "vol_%": 100 * math.sqrt(252) * ex.std(),
                "sharpe": sharpe(ex, 252),
                "maxdd_%": 100 * maxdd(ex + d["rf"]),
                "expo": d["w"].mean(),
                "turn/yr": 252 * d["w"].diff().abs().mean(),
                "dSR_5%": lo,
                "dSR_95%": hi,
                "P(dSR>0)": share,
            },
        ]
    ).set_index("rule")
    out["R7_w"] = w7
    return out


# ---------------------------------------------------------------- T3 froth, T4 vol state


def froth(px: pd.DataFrame, cache: Path, cot_d: pd.DataFrame) -> pd.DataFrame:
    gld = px["GLD"]
    idx = gld.index
    f = pd.DataFrame(index=idx)
    f["ext"] = gld / gld.rolling(200).mean() - 1
    f["C1_ext"] = f["ext"] > exp_q(f["ext"], 0.95, 126)
    # GVZ is published on FRED with a one-session delay: use yesterday's value
    gvz = fred(cache, "GVZCLS").reindex(idx, method="ffill").shift(1)
    f["gvz"] = gvz
    f["gvz_jump"] = np.log(gvz).diff(5)
    f["C2_gvz"] = (gvz > exp_q(gvz, 0.90, 126)) | (
        f["gvz_jump"] > exp_q(f["gvz_jump"], 0.95, 126)
    )
    f["gsr"] = gld / px["SLV"]
    f["C3_gsr_low"] = f["gsr"] < exp_q(f["gsr"], 0.05, 126)
    wk = cot_d.set_index("avail")["net_oi"]
    thr = exp_q(wk, 0.90, 52)
    f["cot"] = wk.reindex(idx, method="ffill")
    f["cot_thr"] = thr.reindex(idx, method="ffill")
    f["C5_cot"] = f["cot"] > f["cot_thr"]
    comps = ["C1_ext", "C2_gvz", "C3_gsr_low", "C5_cot"]
    valid = pd.DataFrame(
        {
            "C1_ext": exp_q(f["ext"], 0.95, 126).notna(),
            "C2_gvz": exp_q(gvz, 0.90, 126).notna(),
            "C3_gsr_low": exp_q(f["gsr"], 0.05, 126).notna(),
            "C5_cot": f["cot_thr"].notna(),
        }
    )
    f["n_valid"] = valid.sum(axis=1)
    f["count"] = (f[comps] & valid).sum(axis=1)
    f["rv20"] = np.log(gld).diff().rolling(20).std() * math.sqrt(252)
    for h in (21, 63, 126):
        f[f"fwd{h}"] = fwd_daily(gld, h)
    f["mdd63"] = fwd_maxdd_daily(gld, 63)
    return f


def froth_episodes(f: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    comps = ["C1_ext", "C2_gvz", "C3_gsr_low", "C5_cot"]
    eps, summ = [], []
    base = f.loc[f["n_valid"] == 4]
    for k in range(1, 5):
        hit = f["count"] >= k
        prior = hit.shift(1).rolling(21, min_periods=1).max().fillna(0).astype(bool)
        starts = f.index[hit & ~prior]
        for t in starts:
            r = f.loc[t]
            eps.append(
                {
                    "level": k,
                    "date": t.date(),
                    "count": int(r["count"]),
                    "n_valid": int(r["n_valid"]),
                    "fired": "+".join(c.split("_")[0] for c in comps if r[c]),
                    "ext_%": 100 * r["ext"],
                    "gvz": r["gvz"],
                    "fwd1m_%": 100 * r["fwd21"],
                    "fwd3m_%": 100 * r["fwd63"],
                    "fwd6m_%": 100 * r["fwd126"],
                    "mdd3m_%": 100 * r["mdd63"],
                    "FP": bool(r["fwd63"] > 0) if pd.notna(r["fwd63"]) else None,
                }
            )
        e = [x for x in eps if x["level"] == k]
        done = [x for x in e if x["FP"] is not None]
        summ.append(
            {
                "level": f">={k}",
                "episodes": len(e),
                "with_3m_fwd": len(done),
                "false_pos(fwd3m>0)": sum(x["FP"] for x in done),
                "mean_fwd3m_%": np.mean([x["fwd3m_%"] for x in done])
                if done
                else np.nan,
                "mean_mdd3m_%": np.mean([x["mdd3m_%"] for x in done])
                if done
                else np.nan,
                "days_at_level_%": 100 * (base["count"] >= k).mean(),
            }
        )
    summ.append(
        {
            "level": "all days (4 valid)",
            "episodes": np.nan,
            "with_3m_fwd": base["fwd63"].notna().sum(),
            "false_pos(fwd3m>0)": np.nan,
            "mean_fwd3m_%": 100 * base["fwd63"].mean(),
            "mean_mdd3m_%": 100 * base["mdd63"].mean(),
            "days_at_level_%": 100.0,
        }
    )
    extra = {
        "share_days_fwd3m>0_%": 100 * (base["fwd63"].dropna() > 0).mean(),
    }
    s = pd.DataFrame(summ).set_index("level")
    s.attrs.update(extra)
    return pd.DataFrame(eps), s


def froth_components(f: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for c in ["C1_ext", "C2_gvz", "C3_gsr_low", "C5_cot", "count>=2"]:
        flag = f["count"] >= 2 if c == "count>=2" else f[c]
        d = f.loc[f["n_valid"] == 4]
        fl = flag.reindex(d.index).astype(bool)
        on, off = d.loc[fl], d.loc[~fl]
        rows.append(
            {
                "component": c,
                "days_on_%": 100 * fl.mean(),
                "fwd1m_on_%": 100 * on["fwd21"].mean(),
                "fwd1m_off_%": 100 * off["fwd21"].mean(),
                "fwd3m_on_%": 100 * on["fwd63"].mean(),
                "fwd3m_off_%": 100 * off["fwd63"].mean(),
                "mdd3m_on_%": 100 * on["mdd63"].mean(),
                "mdd3m_off_%": 100 * off["mdd63"].mean(),
                "NW_t(fwd3m on dummy)": nw_t(
                    fl.loc[d["fwd63"].notna()].astype(float),
                    d["fwd63"].dropna(),
                    63,
                ),
                "t_n/h": t_eff(
                    fl.loc[d["fwd63"].notna()].astype(float).corr(d["fwd63"].dropna()),
                    int(d["fwd63"].notna().sum()),
                    63,
                ),
            }
        )
    return pd.DataFrame(rows).set_index("component")


def t4(f: pd.DataFrame) -> pd.DataFrame:
    rows = []
    specs = {
        "GVZ pct": exp_pct(f["gvz"].dropna(), 126).reindex(f.index),
        "RV20 pct": exp_pct(f["rv20"].dropna(), 126).reindex(f.index),
    }
    for name, pct in specs.items():
        bucket = pd.cut(pct, [0, 0.5, 0.9, 1.0001], labels=["<50", "50-90", ">90"])
        d = pd.DataFrame(
            {"b": bucket, "f21": f["fwd21"], "f63": f["fwd63"], "m": f["mdd63"]}
        ).dropna()
        hi = (d["b"] == ">90").astype(float)
        t_hi = nw_t(hi, d["f63"], 63)
        t_hi_eff = t_eff(hi.corr(d["f63"]), len(d), 63)
        for b, g in d.groupby("b", observed=True):
            rows.append(
                {
                    "state": name,
                    "bucket": b,
                    "days": len(g),
                    "fwd1m_%": 100 * g["f21"].mean(),
                    "fwd3m_%": 100 * g["f63"].mean(),
                    "P(fwd3m>0)": (g["f63"] > 0).mean(),
                    "mdd3m_%": 100 * g["m"].mean(),
                    "P(mdd3m<-10%)": (g["m"] < -0.10).mean(),
                    "NW_t(>90 dummy, fwd3m)": t_hi,
                    "t_n/h": t_hi_eff,
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- T5 positioning


def quintile_table(
    sig: pd.Series, fwd: dict[str, pd.Series], q: pd.Series
) -> pd.DataFrame:
    d = pd.concat([sig.rename("s"), q.rename("q"), *fwd.values()], axis=1)
    d.columns = ["s", "q", *fwd.keys()]
    d = d.dropna()
    t = d.groupby("q").mean()
    t.insert(0, "n", d.groupby("q").size())
    return t


def t5(px: pd.DataFrame, cot_d: pd.DataFrame, cot_l: pd.DataFrame, wb: pd.DataFrame):
    out = {}
    gld = px["GLD"]
    # P1/P2: disaggregated, released Friday, entry at the next session
    wk = cot_d.set_index("avail")["net_oi"]
    sess = gld.index
    pos = sess.searchsorted(wk.index)  # first session on/after availability
    valid = pos < len(sess)
    entry_dates = sess[pos[valid]]
    sig = pd.Series(wk.to_numpy()[valid], index=entry_dates)
    sig = sig[~sig.index.duplicated(keep="last")]
    fwd = {
        f"fwd{w}w_%": 100 * fwd_daily(gld, 5 * w).reindex(sig.index)
        for w in (13, 26, 52)
    }
    chg = sig.diff(13)
    rows = []
    tables = {}
    for name, s in (("P1 level", sig), ("P2 13w change", chg)):
        s2 = s.loc["2010-01-01":]
        full_q = pd.qcut(s2, 5, labels=False) + 1
        exp_q5 = np.ceil(exp_pct(s, 52) * 5).clip(1, 5).loc["2010-01-01":]
        tables[f"{name} full-sample quintiles"] = quintile_table(s2, fwd, full_q)
        tables[f"{name} expanding quintiles"] = quintile_table(s2, fwd, exp_q5)
        dec = exp_pct(s, 52).loc["2010-01-01":]
        for w in (13, 26, 52):
            f = fwd[f"fwd{w}w_%"]
            d = pd.concat(
                [s2.rename("s"), f.rename("f"), dec.rename("p")], axis=1
            ).dropna()
            rows.append(
                {
                    "signal": name,
                    "h": f"{w}w",
                    "n": len(d),
                    "IC": spearman(d["s"], d["f"]),
                    "NW_t": nw_t(d["s"], d["f"], w),
                    "t_n/h": t_eff(spearman(d["s"], d["f"]), len(d), w),
                    "IC_early": spearman(d.loc[:"2017", "s"], d.loc[:"2017", "f"]),
                    "IC_late": spearman(d.loc["2018":, "s"], d.loc["2018":, "f"]),
                    "fwd_bottom_dec_%": d.loc[d["p"] <= 0.1, "f"].mean(),
                    "n_bottom": int((d["p"] <= 0.1).sum()),
                    "fwd_top_dec_%": d.loc[d["p"] > 0.9, "f"].mean(),
                    "n_top": int((d["p"] > 0.9).sum()),
                    "fwd_all_%": d["f"].mean(),
                }
            )
    # P3/P4: legacy non-commercial net/OI, month-end value already released, WB TWAP returns
    lg = cot_l.set_index("avail")["net_oi"]
    lm = lg.resample("ME").last().ffill()
    for name, s in (("P3 legacy level", lm), ("P4 legacy 3m change", lm.diff(3))):
        pct = exp_pct(s.dropna(), 24)
        for h in (3, 6, 12):
            f = 100 * twap_fwd(wb["gold"], h)
            d = pd.concat([s.rename("s"), f.rename("f"), pct.rename("p")], axis=1)
            d = d.loc[FIRST_SIGNAL:].dropna()
            rows.append(
                {
                    "signal": name,
                    "h": f"{h}m",
                    "n": len(d),
                    "IC": spearman(d["s"], d["f"]),
                    "NW_t": nw_t(d["s"], d["f"], max(h + 1, 12)),
                    "t_n/h": t_eff(spearman(d["s"], d["f"]), len(d), h),
                    "IC_early": spearman(
                        d.loc["1993":"2009", "s"], d.loc["1993":"2009", "f"]
                    ),
                    "IC_late": spearman(d.loc["2010":, "s"], d.loc["2010":, "f"]),
                    "fwd_bottom_dec_%": d.loc[d["p"] <= 0.1, "f"].mean(),
                    "n_bottom": int((d["p"] <= 0.1).sum()),
                    "fwd_top_dec_%": d.loc[d["p"] > 0.9, "f"].mean(),
                    "n_top": int((d["p"] > 0.9).sum()),
                    "fwd_all_%": d["f"].mean(),
                }
            )
    out["ic"] = pd.DataFrame(rows)
    out["tables"] = tables
    out["legacy_monthly"] = lm
    out["disagg_daily_pct"] = exp_pct(wk, 52)
    return out


# ---------------------------------------------------------------- T6 conditioning


def module_states(cache: Path, start: str = "1990-01-31") -> pd.DataFrame:
    """Imported states, built with the rates/FX module's proposed definitions (month end).
    `start` only sets the first month of the output index (the holdout runner passes an
    earlier one); every state is computed from the full input series either way."""
    m = pd.DataFrame(index=pd.date_range(start, pd.Timestamp.today(), freq="ME"))
    # Audit 2026-12-02: re-dated to publication (H.10 dollar +7 days, other FRED daily +1
    # business day), as in the rates/FX module; month-end values were used unlagged before.
    usd = known(broad_dollar(cache), bdays=0, days=7).resample("ME").last()
    m["usd_6m_%"] = 100 * (usd / usd.shift(6) - 1)
    tips = known(fred(cache, "DFII10")).resample("ME").last()
    m["tips_lvl"] = tips
    m["tips_6m_pp"] = tips - tips.shift(6)
    ffr = known(fred(cache, "DFF")).resample("ME").mean()
    m["ffr_12m_pp"] = ffr - ffr.shift(12)
    m["y2_minus_ffr_pp"] = known(fred(cache, "DGS2")).resample("ME").mean() - ffr
    m["dollar"] = np.where(m["usd_6m_%"] > 0, "up", "down")
    m.loc[m["usd_6m_%"].isna(), "dollar"] = None
    m["real_yield"] = np.where(m["tips_6m_pp"] > 0, "up", "down")
    m.loc[m["tips_6m_pp"].isna(), "real_yield"] = None
    m["fed_cycle"] = np.select(
        [m["ffr_12m_pp"] < -0.25, m["ffr_12m_pp"] > 0.25],
        ["easing", "tightening"],
        "neutral",
    )
    m.loc[m["ffr_12m_pp"].isna(), "fed_cycle"] = None
    m["fed_path"] = np.select(
        [m["y2_minus_ffr_pp"] < -0.25, m["y2_minus_ffr_pp"] > 0.25],
        ["easing", "tightening"],
        "neutral",
    )
    m.loc[m["y2_minus_ffr_pp"].isna(), "fed_path"] = None
    return m.dropna(how="all")


def t6(
    wb: pd.DataFrame,
    st: pd.DataFrame,
    g: pd.DataFrame,
    ffm: pd.DataFrame,
    cache: Path,
) -> dict:
    avg = wb["gold"]
    nxt = 100 * twap_hold(avg)  # next month (TWAP) return for a state known at t
    # Gold over the same 6 months as the state window; holdout: none starting before 1993
    same6 = 100 * (avg / avg.shift(6) - 1)
    same6.loc[:"1993-06"] = np.nan
    rows = []
    for col, start in (
        ("dollar", "1993-01"),
        ("real_yield", "2003-07"),
        ("fed_cycle", "1993-01"),
        ("fed_path", "1993-01"),
    ):
        d = pd.concat([st[col], nxt.rename("nxt"), same6.rename("same6")], axis=1)
        d = d.loc[start:].dropna()
        for lvl, gg in d.groupby(col):
            dummy = (d[col] == lvl).astype(float)
            rows.append(
                {
                    "state": col,
                    "level": lvl,
                    "months": len(gg),
                    "next_month_%": gg["nxt"].mean(),
                    "next_ann_%": 12 * gg["nxt"].mean(),
                    "NW_t(level vs rest)": nw_t(dummy, d["nxt"], 2),
                    "same_6m_%": gg["same6"].mean(),
                }
            )
    out = {"split": pd.DataFrame(rows)}
    # S5 geopolitical response by Fed cycle (state known at the end of the previous month)
    shock = np.log(g["GPRT"]).diff()
    shock = (shock - shock.loc["1993":].mean()) / shock.loc["1993":].std()
    same = 100 * (avg / avg.shift(1) - 1)
    same.loc[:"1993-01"] = (
        np.nan
    )  # holdout: the January 1993 return starts in December 1992
    nxt3 = 100 * (avg.shift(-3) / avg - 1)
    regime = st["fed_cycle"].shift(1)
    rows = []
    for name, y in (("same month", same), ("next 3 months", nxt3)):
        d = pd.concat([shock.rename("z"), y.rename("y"), regime.rename("r")], axis=1)
        d = d.loc["1993-01":].dropna()
        for lvl in ("easing", "neutral", "tightening", "all"):
            sub = d if lvl == "all" else d.loc[d["r"] == lvl]
            b, _ = ols(sub[["z"]].to_numpy(), sub["y"].to_numpy())
            rows.append(
                {
                    "horizon": name,
                    "fed_cycle": lvl,
                    "months": len(sub),
                    "beta_%_per_sd": b[1],
                    "NW_t": nw_t(sub["z"], sub["y"], 3 if name != "same month" else 1),
                    "t_n/h": t_eff(
                        sub["z"].corr(sub["y"]),
                        len(sub),
                        3 if name != "same month" else 1,
                    ),
                }
            )
    out["gpr"] = pd.DataFrame(rows)
    # Interaction: does the same-month response differ between easing and tightening?
    # Controls (same month): change in the log broad dollar and in the 10Y yield (avg).
    usd_m = np.log(broad_dollar(cache).resample("ME").mean()).diff()
    y10_m = fred(cache, "DGS10").resample("ME").mean().diff()
    d = pd.concat(
        [
            shock.rename("z"),
            same.rename("y"),
            regime.rename("r"),
            usd_m.rename("usd"),
            y10_m.rename("y10"),
        ],
        axis=1,
    ).loc["1993-01":]
    d = d.loc[d["r"].isin(["easing", "tightening"])].dropna()
    tight = (d["r"] == "tightening").astype(float)
    rows = []
    for label, extra in (("no controls", []), ("controls: dUSD, d10Y", ["usd", "y10"])):
        x = np.column_stack([d["z"], d["z"] * tight, tight, *[d[c] for c in extra]])
        b, t = nw_coef(x, d["y"].to_numpy(), 2)
        rows.append(
            {
                "spec": label,
                "months": len(d),
                "beta_easing": b[1],
                "t_easing": t[1],
                "beta_tight_minus_easing": b[2],
                "t_difference": t[2],
                "beta_tightening": b[1] + b[2],
            }
        )
    out["gpr_interaction"] = pd.DataFrame(rows)
    # S6 equity stress months: gold around the stress month (avg(t+1)/avg(t-1) covers month t)
    around = 100 * (avg.shift(-1) / avg.shift(1) - 1)
    around.loc[:"1993-01"] = np.nan  # holdout
    d = pd.concat(
        [
            (ffm["mkt_rf"] <= -0.05).rename("stress"),
            around.rename("gold"),
            regime.rename("r"),
            (100 * ffm["mkt_rf"]).rename("eq"),
        ],
        axis=1,
    )
    d = d.loc["1993-01":].dropna()
    rows = []
    for lvl in ("easing", "neutral", "tightening", "all"):
        sub = d if lvl == "all" else d.loc[d["r"] == lvl]
        s = sub.loc[sub["stress"].astype(bool)]
        rows.append(
            {
                "fed_cycle": lvl,
                "stress_months": len(s),
                "gold_%_in_stress": s["gold"].mean(),
                "share_gold_up": (s["gold"] > 0).mean(),
                "gold_%_other": sub.loc[~sub["stress"].astype(bool), "gold"].mean(),
                "eq_%_in_stress": s["eq"].mean(),
            }
        )
    out["stress"] = pd.DataFrame(rows)
    return out


# ---------------------------------------------------------------- T7 ratios


def t7(
    wb: pd.DataFrame, px: pd.DataFrame, ffm: pd.DataFrame, cache: Path
) -> pd.DataFrame:
    rows = []
    gsr = wb["gold"] / wb["silver"]
    gsr_pct = exp_pct(gsr.loc[FIRST_SIGNAL:], 24)
    gold_f3 = 100 * twap_fwd(wb["gold"], 3)
    eq = (1 + ffm["mkt_rf"] + ffm["rf"]).cumprod()
    eq_f3 = 100 * (eq.shift(-3) / eq - 1)
    y10 = fred(cache, "DGS10").resample("ME").mean()
    gc = np.log(wb["gold"] / wb["copper"]).diff(3)
    dy_next = y10.shift(-4) - y10.shift(
        -1
    )  # skip one month: no overlap with the signal
    dy_same = y10 - y10.shift(3)
    gdx = month_last_close(px["GDX"]) / month_last_close(px["GLD"])
    gdx_chg = np.log(gdx).diff(3)
    gld_f3 = 100 * first_session_fwd(px["GLD"], 3)
    specs = [
        ("G1 GSR pct -> gold fwd 3m (WB TWAP)", gsr_pct, gold_f3, "1995-01", 12),
        ("G2 GSR pct -> US equity fwd 3m", gsr_pct, eq_f3, "1995-01", 12),
        ("G3 d3m ln(gold/copper) -> next 3m d10Y (pp)", gc, dy_next, "1993-01", 6),
        ("G3' same, contemporaneous d10Y (context)", gc, dy_same, "1993-04", 3),
        ("G4 d3m ln(GDX/GLD) -> GLD fwd 3m", gdx_chg, gld_f3, "2010-04", 6),
    ]
    for name, s, f, start, lag in specs:
        d = pd.concat([s.rename("s"), f.rename("f")], axis=1).loc[start:].dropna()
        rows.append(
            {
                "spec": name,
                "n": len(d),
                "from": d.index[0].strftime("%Y-%m"),
                "IC": spearman(d["s"], d["f"]),
                "pearson": d["s"].corr(d["f"]),
                "NW_t": nw_t(d["s"], d["f"], lag),
                "t_n/h": t_eff(spearman(d["s"], d["f"]), len(d), 3),
                "IC_first_half": spearman(
                    d["s"].iloc[: len(d) // 2], d["f"].iloc[: len(d) // 2]
                ),
                "IC_second_half": spearman(
                    d["s"].iloc[len(d) // 2 :], d["f"].iloc[len(d) // 2 :]
                ),
            }
        )
    return pd.DataFrame(rows).set_index("spec")


# ---------------------------------------------------------------- T8 China tags


def china(cache: Path, wb: pd.DataFrame) -> pd.DataFrame | None:
    base = cache / "china"
    if not (base / "sge_benchmark.csv").exists():
        return None
    sge = pd.read_csv(base / "sge_benchmark.csv")
    sge.columns = ["date", "pm", "am"]
    sge.index = pd.to_datetime(sge["date"])
    cny = fred(cache, "DEXCHUS").reindex(sge.index, method="ffill")
    usd_oz = sge["pm"] * OZ_G / cny
    m = pd.DataFrame({"sge_usd_avg": usd_oz.resample("ME").mean()})
    m["sge_days"] = usd_oz.resample("ME").count()
    m["london_avg"] = wb["gold"].reindex(m.index)
    m["premium_%"] = 100 * (m["sge_usd_avg"] / m["london_avg"] - 1)
    m["premium_$"] = m["sge_usd_avg"] - m["london_avg"]
    m.loc[m["sge_days"] < 10, ["premium_%", "premium_$"]] = np.nan
    pb = pd.read_csv(base / "pboc_gold.csv", dtype=str)
    pb.columns = ["period", "gold_10k_oz", "fx_usd_100m"]
    ym = pb["period"].str.split(".", expand=True)
    pb.index = pd.to_datetime(
        ym[0] + "-" + ym[1].str.zfill(2) + "-01"
    ) + pd.offsets.MonthEnd(0)
    pb = pb.sort_index()
    m_pb = pb["gold_10k_oz"].astype(float) * 10000 * OZ_G / 1e6  # tonnes
    m["pboc_t"] = m_pb.reindex(m.index)
    m["pboc_chg_t"] = m_pb.diff().reindex(m.index)
    up = (m_pb.diff() > 0).astype(int)
    streak = up.groupby((up == 0).cumsum()).cumsum()
    m["pboc_streak"] = streak.reindex(m.index)
    sh = pd.read_csv(base / "sse_gold_etf_shares.csv", dtype={"code": str})
    sh["month"] = pd.to_datetime(sh["month"])
    s880 = sh.loc[sh["code"] == "518880"].set_index("month")["shares"]
    s880 = s880.reindex(pd.date_range(s880.index[0], s880.index[-1], freq="ME"))
    m["etf518880_shares_bn"] = (s880 / 1e9).reindex(m.index)
    m["etf518880_3m_%"] = 100 * (s880 / s880.shift(3) - 1).reindex(m.index)
    m["n_sse_gold_etfs"] = sh.groupby("month")["code"].nunique().reindex(m.index)
    # C6 tag: premium outside its expanding 10th-90th band (monthly, min 24 months)
    p = m["premium_%"].dropna()
    m["prem_lo"] = exp_q(p, 0.10, 24).reindex(m.index)
    m["prem_hi"] = exp_q(p, 0.90, 24).reindex(m.index)
    m["C6_prem"] = np.select(
        [m["premium_%"] > m["prem_hi"], m["premium_%"] < m["prem_lo"]],
        ["high", "low"],
        "",
    )
    m["gold_fwd3m_%"] = 100 * twap_fwd(wb["gold"], 3).reindex(m.index)
    return m


# ---------------------------------------------------------------- main


def main() -> None:
    cache = Path(sys.argv[1])
    fetch(cache)
    wb = world_bank(cache)
    px = etf_closes(["GLD", "SLV", "GDX", "BIL"])
    cot_d, cot_l = cot(cache, "disagg"), cot(cache, "legacy")
    g = gpr(cache)
    ffm = ff_monthly(cache)
    print("Data coverage")
    print(
        f"  World Bank monthly avg gold {wb['gold'].first_valid_index().date()} .. "
        f"{wb['gold'].last_valid_index().date()} (stats from 1993 only)"
    )
    print(
        f"  GLD daily {px['GLD'].first_valid_index().date()} .. {px.index[-1].date()}"
    )
    for sid in ("DFII10", "DTWEXBGS", "GVZCLS", "DFF", "DGS2"):
        s = fred(cache, sid)
        print(f"  {sid} {s.index[0].date()} .. {s.index[-1].date()} last={s.iloc[-1]}")
    print(
        f"  COT disagg {cot_d['report'].iloc[0].date()} .. {cot_d['report'].iloc[-1].date()}; "
        f"legacy {cot_l['report'].iloc[0].date()} .. {cot_l['report'].iloc[-1].date()}"
    )
    print(
        f"  GPR {g.index[0].date()} .. {g.index[-1].date()}; FF to {ffm.index[-1].date()}"
    )

    print(
        "\n=== T1 fair-value gap (weekly GLD on dTIPS10 and dln broad dollar, 156w) ==="
    )
    fv = t1_weekly(px, cache)
    fit = fv["fit"]
    ye = fit.groupby(fit.index.year).last()
    ye["cum_resid_%"] = 100 * fv["cum_resid"].groupby(fv["cum_resid"].index.year).last()
    print(
        "Rolling window ending at each year end (b_tips: log return per 1pp; b_usd: elasticity)"
    )
    print(fmt(ye[["r2", "d_tips", "d_usd", "alpha", "cum_resid_%"]]))
    print("Rolling R2 average by period:")
    for a, b in (("2013", "2021"), ("2022", "2024"), ("2025", "2026")):
        sub = fit.loc[a:b]
        print(
            f"  {a}-{b}: R2 {sub['r2'].mean():.3f}, b_tips {sub['d_tips'].mean():.3f}, "
            f"b_usd {sub['d_usd'].mean():.3f}"
        )
    print("Static contemporaneous fits by period:")
    print(fmt(fv["static"]))
    print(
        "Attribution of GLD log return (%, out-of-sample betas), weeks grouped by the year of "
        "their ending Friday:"
    )
    print(fmt(fv["attr"], 1))
    aw = fv["attr_weekly"]
    gw = px["GLD"].resample("W-FRI").last()
    first26 = gw.loc["2026"].index[0]
    peak26 = gw.loc["2026"].idxmax()
    extra = pd.DataFrame(
        {
            f"2026 from {first26.date()} close": aw.loc[aw.index > first26].sum(),
            f"2026 from peak week close {peak26.date()}": aw.loc[
                aw.index > peak26
            ].sum(),
        }
    ).T
    print(fmt(extra, 1))
    print("Gap prediction tests (negative IC = mean reversion):")
    print(fmt(fv["pred"].set_index(["signal", "h_weeks"])))
    fvm = t1_monthly(wb, cache)
    print("Monthly-average version (60m window, 3m gap):")
    print(fmt(fvm["pred"].set_index("h_months")))
    fm = fvm["fit"]
    print(
        "  monthly rolling R2 by period: "
        + ", ".join(
            f"{a}-{b} {fm.loc[a:b, 'r2'].mean():.2f}"
            for a, b in (("2008", "2012"), ("2013", "2021"), ("2022", "2026"))
        )
    )

    print("\n=== T2 trend ===")
    tr = t2(wb, px, cache)
    print("A: World Bank monthly average gold, TWAP execution, cash = TB3MS")
    print(fmt(tr["A"], 2))
    print("B: GLD month-end signal, first-session execution, cash = BIL")
    print(fmt(tr["B"], 2))
    print("B replication of the survey's timing (enter at the signal month-end close):")
    print(fmt(tr["B_replication"], 2))
    print("R7: GLD daily 200-day average")
    print(fmt(tr["R7"], 2))

    print(
        "\n=== T3 froth / crowding count (components C1 ext, C2 GVZ, C3 GSR, C5 COT) ==="
    )
    f = froth(px, cache, cot_d)
    first4 = f.index[f["n_valid"] == 4][0]
    print(
        f"All four components valid from {first4.date()}; C4 ETF holdings: no permitted source"
    )
    eps, summ = froth_episodes(f)
    print(fmt(summ, 1))
    print(
        f"share of all days with fwd 3m > 0: {summ.attrs['share_days_fwd3m>0_%']:.1f}%"
    )
    print(eps.to_string(index=False, float_format=lambda v: f"{v:.1f}"))
    print("Components, all days with 4 valid components:")
    print(fmt(froth_components(f), 2))
    print("Selected dates:")
    for d in (
        "2011-08-22",
        "2020-08-06",
        "2025-10-17",
        "2025-10-20",
        "2026-01-28",
        "2026-01-29",
    ):
        r = f.loc[:d].iloc[-1]
        print(
            f"  {f.loc[:d].index[-1].date()} ext {100 * r['ext']:.1f}% GVZ {r['gvz']:.1f} "
            f"GSR {r['gsr']:.2f} COT {100 * r['cot']:.1f}% count {int(r['count'])}"
            f"/{int(r['n_valid'])} fwd3m {100 * r['fwd63']:.1f}% mdd3m {100 * r['mdd63']:.1f}%"
        )
    # Checks of the survey's [local] claims (raw GVZ on its own date, all history to date)
    raw = fred(cache, "GVZCLS")
    for d in ("2026-01-28", "2026-01-29"):
        h = raw.loc[:d]
        print(
            f"  GVZ {d}: {h.iloc[-1]:.1f}, percentile since 2008-06 "
            f"{100 * (h < h.iloc[-1]).mean():.1f}, median {h.median():.1f}"
        )
    print(
        f"  max 200d extension {100 * f['ext'].max():.1f}% on {f['ext'].idxmax().date()}; "
        f"max RV20 {100 * f['rv20'].max():.1f}% on {f['rv20'].idxmax().date()}"
    )

    print("\n=== T4 volatility state ===")
    print(t4(f).round(3).to_string(index=False))

    print("\n=== T5 positioning ===")
    p5 = t5(px, cot_d, cot_l, wb)
    print(p5["ic"].round(3).to_string(index=False))
    for k, v in p5["tables"].items():
        print(k)
        print(fmt(v, 2))

    print("\n=== T6 conditioning on imported states ===")
    st = module_states(cache)
    c6 = t6(wb, st, g, ffm, cache)
    print(c6["split"].round(3).to_string(index=False))
    print("S5 gold return on standardised dln GPR-threats, by Fed cycle at t-1:")
    print(c6["gpr"].round(3).to_string(index=False))
    print("Easing vs tightening interaction (same month, Fed cycle at t-1):")
    print(c6["gpr_interaction"].round(3).to_string(index=False))
    print("S6 equity stress months (FF market excess <= -5%):")
    print(c6["stress"].round(3).to_string(index=False))

    print("\n=== T7 ratios ===")
    print(fmt(t7(wb, px, ffm, cache)))

    print("\n=== T8 China demand tags ===")
    cn = china(cache, wb)
    if cn is None:
        print("not available (run the AKShare helper)")
    else:
        p = cn.dropna(subset=["premium_%", "gold_fwd3m_%"])
        print(
            f"premium months {len(p)} from {p.index[0].date()}; mean {p['premium_%'].mean():.2f}%"
            f" (${p['premium_$'].mean():.1f}/oz); IC premium -> gold fwd 3m "
            f"{spearman(p['premium_%'], p['gold_fwd3m_%']):.3f} "
            f"NW t {nw_t(p['premium_%'], p['gold_fwd3m_%'], 12):.2f}, t_n/h "
            f"{t_eff(spearman(p['premium_%'], p['gold_fwd3m_%']), len(p), 3):.2f}"
        )
        print(
            "C6 high-premium months: fwd3m "
            f"{p.loc[p['C6_prem'] == 'high', 'gold_fwd3m_%'].mean():.2f}% "
            f"(n={int((p['C6_prem'] == 'high').sum())}); low: "
            f"{p.loc[p['C6_prem'] == 'low', 'gold_fwd3m_%'].mean():.2f}% "
            f"(n={int((p['C6_prem'] == 'low').sum())}); all {p['gold_fwd3m_%'].mean():.2f}%"
        )
        cols = ["premium_%", "premium_$", "C6_prem", "pboc_chg_t", "pboc_streak"]
        cols += ["etf518880_shares_bn", "etf518880_3m_%"]
        print(fmt(cn[cols].loc["2023-01":], 2))

    print("\n=== T9 case study 2024-01 .. latest ===")
    gld = px["GLD"]
    me = month_last_close(gld)
    cs = pd.DataFrame(index=me.loc["2024-01":].index)
    cs["GLD"] = me
    cs["m/m_%"] = 100 * me.pct_change()
    cs["WB_avg"] = wb["gold"]
    wkfit = fv["fit"]
    cs["gap26_z"] = fv["gap26"].resample("ME").last()
    cs["gap13_z"] = fv["gap13"].resample("ME").last()
    cs["R2_156w"] = wkfit["r2"].resample("ME").last()
    cs["b_tips"] = wkfit["d_tips"].resample("ME").last()
    wbg = tr["B_weights"]
    cs["tsmom12"] = wbg["R1_tsmom12"]
    cs["sma10"] = wbg["R2_sma10"]
    cs["sma200d"] = tr["R7_w"].resample("ME").last()
    gvz_pct = exp_pct(f["gvz"].dropna(), 126)
    cs["GVZ"] = f["gvz"].resample("ME").last()
    cs["GVZ_pct"] = gvz_pct.resample("ME").last()
    cs["RV20_%"] = 100 * f["rv20"].resample("ME").last()
    cs["froth_max"] = f["count"].resample("ME").max()
    cs["froth_end"] = f["count"].resample("ME").last()
    comp = f[["C1_ext", "C2_gvz", "C3_gsr_low", "C5_cot"]].resample("ME").max()
    cs["fired_in_month"] = comp.apply(
        lambda r: "+".join(c.split("_")[0] for c in comp.columns if r[c]), axis=1
    )
    cs["ext200_%"] = 100 * f["ext"].resample("ME").last()
    cs["COT_%OI"] = 100 * f["cot"].resample("ME").last()
    cs["COT_pct"] = p5["disagg_daily_pct"].resample("ME").last()
    cs = cs.join(
        st[
            [
                "usd_6m_%",
                "tips_6m_pp",
                "ffr_12m_pp",
                "y2_minus_ffr_pp",
                "fed_cycle",
                "fed_path",
            ]
        ]
    )
    gz = np.log(g["GPRT"]).diff()
    cs["GPRT_z"] = ((gz - gz.loc["1993":].mean()) / gz.loc["1993":].std()).reindex(
        cs.index
    )
    if cn is not None:
        cs = cs.join(cn[["premium_%", "pboc_chg_t", "etf518880_3m_%"]])
    print(fmt(cs, 2))
    cs.to_csv(cache / "case_study_2024_2026.csv")  # scratch copy for the note's table

    print("\n=== CURRENT STATE (gold module prototype) ===")
    last = f.index[-1]
    r = f.iloc[-1]
    print(f"Latest GLD session: {last.date()}  GLD {gld.iloc[-1]:.2f}")
    print(
        f"Fair-value gap: 13w z {fv['gap13'].dropna().iloc[-1]:+.2f}, 26w z "
        f"{fv['gap26'].dropna().iloc[-1]:+.2f} (week {fv['gap26'].dropna().index[-1].date()}); "
        f"rolling 156w R2 {wkfit['r2'].iloc[-1]:.2f}, b_tips {wkfit['d_tips'].iloc[-1]:+.3f}, "
        f"b_usd {wkfit['d_usd'].iloc[-1]:+.2f}"
    )
    me_last = wbg.index[-1]
    prov = pd.Series(gld.iloc[-1], index=[last])
    me_prov = (
        pd.concat([me.iloc[:-1], prov]) if me.index[-1].month == last.month else me
    )
    ts_prov = me_prov.iloc[-1] / me_prov.iloc[-13] - 1
    sma_prov = me_prov.iloc[-1] / me_prov.iloc[-10:].mean() - 1
    print(
        f"Trend (last completed month-end {me_last.date()}): TSMOM12 {int(wbg['R1_tsmom12'].iloc[-1])}, "
        f"SMA10 {int(wbg['R2_sma10'].iloc[-1])}, state {wbg['R5_state'].iloc[-1]:.1f}; "
        f"provisional at {last.date()}: 12m {100 * ts_prov:+.1f}%, vs 10m avg {100 * sma_prov:+.1f}%; "
        f"200d rule {int(tr['R7_w'].iloc[-1])} (ext {100 * r['ext']:+.1f}%)"
    )
    gp = gvz_pct.iloc[-1]
    rvp = exp_pct(f["rv20"].dropna(), 126).iloc[-1]
    label = "stress" if gp > 0.9 else "elevated" if gp > 0.5 else "calm"
    print(
        f"Volatility: GVZ {r['gvz']:.1f} (expanding pct {100 * gp:.0f}, {label}); "
        f"RV20 {100 * r['rv20']:.1f}% (pct {100 * rvp:.0f})"
    )
    print(
        f"Froth count {int(r['count'])}/{int(r['n_valid'])}: C1 ext {100 * r['ext']:+.1f}% "
        f"[{bool(r['C1_ext'])}], C2 GVZ {r['gvz']:.1f} jump5d {r['gvz_jump']:+.2f} "
        f"[{bool(r['C2_gvz'])}], C3 GLD/SLV {r['gsr']:.2f} [{bool(r['C3_gsr_low'])}], "
        f"C5 COT net/OI {100 * r['cot']:.1f}% (thr {100 * r['cot_thr']:.1f}%) "
        f"[{bool(r['C5_cot'])}]; C4 ETF holdings n/a"
    )
    s = st.dropna(subset=["dollar"]).iloc[-1]
    print(
        f"Imported states ({st.dropna(subset=['dollar']).index[-1].date()}): dollar {s['dollar']} "
        f"({s['usd_6m_%']:+.1f}% 6m); real yield {s['real_yield']} (DFII10 {s['tips_lvl']:.2f}%, "
        f"{s['tips_6m_pp']:+.2f}pp 6m); Fed cycle {s['fed_cycle']} (FFR {s['ffr_12m_pp']:+.2f}pp "
        f"12m); Fed path {s['fed_path']} (2Y-FFR {s['y2_minus_ffr_pp']:+.2f}pp)"
    )
    if cn is not None:
        c = cn.dropna(subset=["premium_%"]).iloc[-1]
        pb = cn.dropna(subset=["pboc_t"]).iloc[-1]
        et = cn.dropna(subset=["etf518880_shares_bn"]).iloc[-1]
        print(
            f"Demand tags: Shanghai premium {c['premium_%']:+.2f}% (${c['premium_$']:+.1f}/oz, "
            f"{cn.dropna(subset=['premium_%']).index[-1].strftime('%Y-%m')}, C6 '{c['C6_prem']}'); "
            f"PBoC {pb['pboc_t']:.0f}t, {pb['pboc_chg_t']:+.1f}t m/m, streak {int(pb['pboc_streak'])} "
            f"({cn.dropna(subset=['pboc_t']).index[-1].strftime('%Y-%m')}); 518880 shares "
            f"{et['etf518880_shares_bn']:.2f}bn, {et['etf518880_3m_%']:+.1f}% 3m "
            f"({cn.dropna(subset=['etf518880_shares_bn']).index[-1].strftime('%Y-%m')}); "
            "Western ETF holdings n/a; central-bank (WGC) n/a"
        )
    else:
        print("Demand tags: not available (China helper not run)")


if __name__ == "__main__":
    main()
