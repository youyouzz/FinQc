"""Exploratory probe: China and Hong Kong pillars for the macro position indicator.

NOT preregistered, descriptive only; nothing here goes into ledger/. The design and the check list
were written into docs/macro-position/cnhk_probe.md (section 0) before this script was first run.
It extends notebooks/macro_position_probe.py (US pillars) to China / HK and to the US -> CN/HK
transmission. A-share 2011-2026 and HK 2010-2026 were already examined in earlier rounds.

What it prints
  1  per-factor table: history start, publication lag, current value, three-window midrank
     percentiles (full / since 2010 / last 10 years), window-sensitivity flag, conservative
     extremeness E, number of past episodes at least as extreme, anchored gap
  2  pillar readings (median of signed percentiles) at month ends and now
  3  D1 internal co-movement (pillar vs list), D2 episode readings, D4 transmission strength
  4  the current China / HK position

Inputs
  local   data/macro/csindex/000300 (close, PE), data/macro/eastmoney/treasury_yields (CGB 2Y/10Y,
          UST 10Y), data/market/cn/full-a (Tushare raw + updates, clean/exclusions.parquet),
          data/market/hk/clean/daily.parquet, data/market/us/clean/daily.parquet (SPY).
          DuckDB memory_limit 2GB, only the needed columns.
  cache   <cache>/fred/*.csv        FRED fredgraph.csv (downloaded when missing)
          <cache>/tushare/*.csv     Tushare Pro (token from TUSHARE_TOKEN, never printed):
                                    cn_m, sf_month, cn_pmi, cn_ppi, cn_cpi, cn_gdp, shibor_lpr,
                                    shibor, hibor, fx_daily USDCNH.FXCM, margin, moneyflow_hsgt,
                                    index_dailybasic 000300.SH, index_global HSI
          <cache>/hkma/*.json       HKMA open API (interbank liquidity 2002+, daily FX 1981+)
          <cache>/cfets/fr_*.json   ChinaMoney FR007 history (2006+), as in rates_fx_module_probe.py
          <cache>/ext/*.csv         AKShare 1.20.73, fetched once from a throwaway virtualenv
                                    (AKShare is not a FinQc dependency), see AKSHARE_CALLS
          <cache>/cn_daily_aggregates.parquet, hk_daily_local.parquet: built here on first run
          with the same SQL as notebooks/equity_cn_hk_module_probe.py (copied below).

Point in time (decision = month end): CPI, PPI, M1/M2, TSF lag 1 month; official PMI lag 0; Caixin
PMI lag 1; GDP quarter end + 1 month; HSI dividend yield lag 1 month; FRED H.10 FX / broad dollar
7 days; market prices, HIBOR, FR007, aggregate balance, margin and southbound same day.
Percentiles: midrank, current value excluded, expanding from the series start for history.

Usage (repository root):  .venv/bin/python notebooks/macro_position_cnhk_probe.py <cache_dir>
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import requests

from finqc.ingest.tables import tushare_scan

CSINDEX_300 = Path("data/macro/csindex/000300")
YIELDS = Path("data/macro/eastmoney/treasury_yields")
CN_RAW = Path("data/market/cn/full-a/raw")
CN_EXCL = Path("data/market/cn/full-a/clean/exclusions.parquet")
HK_DAILY = Path("data/market/hk/clean/daily.parquet")
US_DAILY = Path("data/market/us/clean/daily.parquet")
FRED_IDS = ["DGS10", "DGS1MO", "SOFR", "DTWEXBGS", "DEXCHUS", "DEXHKUS", "VIXCLS"]
HKMA_LIQ = (
    "https://api.hkma.gov.hk/public/market-data-and-statistics/"
    "daily-monetary-statistics/daily-figures-interbank-liquidity"
)
HKMA_ER = (
    "https://api.hkma.gov.hk/public/market-data-and-statistics/"
    "monthly-statistical-bulletin/er-ir/er-eeri-daily"
)
CFETS_URL = "https://www.chinamoney.com.cn/ags/ms/cm-u-bk-currency/FrrHis"
# How <cache>/ext was filled (AKShare 1.20.73, throwaway virtualenv; run with python -I):
AKSHARE_CALLS = {
    "southbound.csv": 'ak.stock_hsgt_hist_em(symbol="南向资金")  # Eastmoney, net buy, CNY 100m',
    "hsi_gxl.csv": "ak.stock_hk_gxl_lg()  # legulegu, HSI monthly dividend yield",
    "hsahp_sina.csv": 'ak.index_hk_daily_sina(symbol="HSAHP")  # AH premium, label only',
    "caixin_pmi.csv": "ak.macro_china_pmi_manufacturing_cx()  # Caixin manufacturing PMI",
    "cny_fixing.csv": "ak.fx_central_parity_safe()  # SAFE central parity, CNY per 100 USD",
    "lpr_long.csv": "ak.interest_rate_lpr_em()  # LPR and benchmark lending rates",
    "rrr.csv": "ak.macro_china_reserve_requirement_ratio()  # RRR changes",
}
MIN_PIT = 36  # months of history before an expanding percentile exists
MIN_WINDOW = 60  # months for a window to count in the conservative extremeness E
WINDOWS = {"full": None, "2010+": "2010-01-01", "10y": "2016-12-01"}
D1_START = "2012-01-31"
SEED = 20261206

pd.set_option("display.width", 230)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 300)


# ---------------------------------------------------------------- downloads


def _get(url: str, **params) -> requests.Response:
    for attempt in range(4):
        try:
            r = requests.get(url, params=params, timeout=60)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    raise RuntimeError("unreachable")


def _year_chunks(start: int, end: int, step: int = 1) -> list[tuple[str, str]]:
    return [
        (f"{y}0101", f"{min(y + step - 1, end)}1231")
        for y in range(start, end + 1, step)
    ]


def fetch_tushare(cache: Path, gaps: list[str]) -> None:
    out = cache / "tushare"
    out.mkdir(parents=True, exist_ok=True)
    token = os.environ.get("TUSHARE_TOKEN")
    todo: dict[str, list[tuple[str, dict]]] = {
        "cn_m": [("cn_m", {"start_m": "199001", "end_m": "202612"})],
        "sf_month": [("sf_month", {"start_m": "200001", "end_m": "202612"})],
        "cn_pmi": [("cn_pmi", {"start_m": "200501", "end_m": "202612"})],
        "cn_ppi": [("cn_ppi", {"start_m": "199001", "end_m": "202612"})],
        "cn_cpi": [("cn_cpi", {"start_m": "199001", "end_m": "202612"})],
        "cn_gdp": [("cn_gdp", {"start_q": "1990Q1", "end_q": "2026Q4"})],
        "shibor_lpr": [
            ("shibor_lpr", {"start_date": "20130101", "end_date": "20261231"})
        ],
        "shibor": [
            ("shibor", {"start_date": a, "end_date": b})
            for a, b in _year_chunks(2006, 2026, 3)
        ],
        "hibor": [
            ("hibor", {"start_date": a, "end_date": b})
            for a, b in _year_chunks(2002, 2026, 3)
        ],
        "usdcnh": [
            ("fx_daily", {"ts_code": "USDCNH.FXCM", "start_date": a, "end_date": b})
            for a, b in _year_chunks(2010, 2026)
        ],
        "margin": [
            ("margin", {"start_date": a, "end_date": b})
            for a, b in _year_chunks(2010, 2026)
        ],
        "hsgt": [
            ("moneyflow_hsgt", {"start_date": f"{y}{m1}", "end_date": f"{y}{m2}"})
            for y in range(2014, 2027)
            for m1, m2 in (
                ("0101", "0331"),
                ("0401", "0630"),
                ("0701", "0930"),
                ("1001", "1231"),
            )
        ],
        "idx300": [
            (
                "index_dailybasic",
                {"ts_code": "000300.SH", "start_date": a, "end_date": b},
            )
            for a, b in _year_chunks(2004, 2026, 3)
        ],
        "hsi": [
            ("index_global", {"ts_code": "HSI", "start_date": a, "end_date": b})
            for a, b in _year_chunks(1980, 2026, 8)
        ],
    }
    missing = [k for k in todo if not (out / f"{k}.csv").exists()]
    if not missing:
        return
    if not token:
        gaps.append(f"Tushare: TUSHARE_TOKEN not set, missing {missing}")
        return
    import tushare as ts

    pro = ts.pro_api(token)
    for key in missing:
        parts = []
        try:
            for api, kw in todo[key]:
                df = getattr(pro, api)(**kw)
                if len(df):
                    parts.append(df)
                time.sleep(0.4)
            pd.concat(parts, ignore_index=True).drop_duplicates().to_csv(
                out / f"{key}.csv", index=False
            )
        except Exception as e:  # noqa: BLE001 - one failing endpoint must not stop the rest
            gaps.append(
                f"Tushare {key}: {type(e).__name__} {str(e).replace(token, '***')[:100]}"
            )


def fetch_hkma(cache: Path, gaps: list[str]) -> None:
    (cache / "hkma").mkdir(parents=True, exist_ok=True)
    jobs = {
        "liquidity.json": (
            HKMA_LIQ,
            "end_of_date",
            "end_of_date,hibor_overnight,hibor_fixing_1m,closing_balance",
        ),
        "er_daily.json": (HKMA_ER, "end_of_day", "end_of_day,usd"),
    }
    for name, (url, key, fields) in jobs.items():
        path = cache / "hkma" / name
        if path.exists():
            continue
        try:
            records, offset = [], 0
            while True:
                d = _get(
                    url,
                    pagesize=1000,
                    offset=offset,
                    fields=fields,
                    sortby=key,
                    sortorder="asc",
                ).json()
                batch = d["result"]["records"]
                records += batch
                if len(batch) < 1000:
                    break
                offset += 1000
                time.sleep(0.3)
            path.write_text(json.dumps(records))
        except (requests.RequestException, KeyError, ValueError) as e:
            gaps.append(f"HKMA {name}: {type(e).__name__}")


def fetch_cfets(cache: Path, gaps: list[str]) -> None:
    cf = cache / "cfets"
    cf.mkdir(parents=True, exist_ok=True)
    this_year = pd.Timestamp.today().year
    for year in range(2006, this_year + 1):
        path = cf / f"fr_{year}.json"
        if path.exists() and year < this_year:
            continue
        try:
            d = _get(
                CFETS_URL, lang="CN", startDate=f"{year}-01-01", endDate=f"{year}-12-31"
            ).json()
            path.write_text(json.dumps(d.get("records", [])))
            time.sleep(1.5)
        except (requests.RequestException, ValueError) as e:
            gaps.append(f"ChinaMoney FR007 {year}: {type(e).__name__}")
            break


def fetch(cache: Path) -> list[str]:
    gaps: list[str] = []
    (cache / "fred").mkdir(parents=True, exist_ok=True)
    for sid in FRED_IDS:
        path = cache / "fred" / f"{sid}.csv"
        if not path.exists():
            try:
                path.write_text(
                    _get("https://fred.stlouisfed.org/graph/fredgraph.csv", id=sid).text
                )
            except requests.RequestException as e:
                gaps.append(f"FRED {sid}: {type(e).__name__}")
    fetch_tushare(cache, gaps)
    fetch_hkma(cache, gaps)
    fetch_cfets(cache, gaps)
    for name in AKSHARE_CALLS:
        if not (cache / "ext" / name).exists():
            gaps.append(f"AKShare {name}: not in <cache>/ext (run the throwaway fetch)")
    return gaps


# ---------------------------------------------------------------- loaders


def fred(cache: Path, sid: str) -> pd.Series:
    path = cache / "fred" / f"{sid}.csv"
    if not path.exists():
        return pd.Series(dtype=float)
    d = pd.read_csv(path, na_values=".")
    d.columns = ["date", "v"]
    return pd.Series(
        d["v"].astype(float).to_numpy(), index=pd.to_datetime(d["date"]), name=sid
    ).dropna()


def tsh(cache: Path, key: str) -> pd.DataFrame | None:
    path = cache / "tushare" / f"{key}.csv"
    return pd.read_csv(path) if path.exists() else None


def ext(cache: Path, name: str) -> pd.DataFrame | None:
    path = cache / "ext" / name
    return pd.read_csv(path) if path.exists() else None


def latest_vintage(directory: Path) -> pd.DataFrame:
    d = pd.read_parquet(max(directory.glob("*.parquet")))
    d.index = pd.to_datetime(d["date"])
    return d.drop(columns="date").sort_index()


def hkma(cache: Path, name: str, key: str) -> pd.DataFrame:
    path = cache / "hkma" / name
    if not path.exists():
        return pd.DataFrame()
    d = pd.DataFrame(json.loads(path.read_text()))
    d.index = pd.to_datetime(d.pop(key))
    return d.apply(pd.to_numeric, errors="coerce").sort_index()


def cfets_fr007(cache: Path) -> pd.Series:
    rows = []
    for path in sorted((cache / "cfets").glob("fr_*.json")):
        for rec in json.loads(path.read_text()):
            m = rec.get("frValueMap") or {}
            v = m.get("FR007")
            if v and v != "---":
                rows.append((m["date"], float(v)))
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series(dict(rows))
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def con_(cache: Path) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET memory_limit='2GB'")
    con.execute("SET threads=2")
    con.execute("SET preserve_insertion_order=false")
    (cache / "duckdb_tmp").mkdir(exist_ok=True)
    con.execute(f"SET temp_directory='{cache / 'duckdb_tmp'}'")
    return con


def cn_aggregates(cache: Path) -> pd.DataFrame:
    """Daily full-A turnover and breadth (same SQL as equity_cn_hk_module_probe.py)."""
    path = cache / "cn_daily_aggregates.parquet"
    if path.exists():
        return pd.read_parquet(path)
    con = con_(cache)
    drop = f"""(SELECT ts_code, start_date, end_date FROM '{CN_EXCL}'
                WHERE rule IN ('not_in_stock_basic', 'bj_pre_bse'))"""
    noadj = f"(SELECT ts_code, start_date, end_date FROM '{CN_EXCL}')"
    con.execute(f"""
        CREATE TEMP TABLE d AS
        SELECT ts_code, trade_date, strptime(trade_date, '%Y%m%d')::DATE AS dt, close, amount
        FROM {tushare_scan(CN_RAW, "daily")} WHERE vol > 0 AND close > 0
    """)
    con.execute(f"""
        DELETE FROM d WHERE EXISTS (SELECT 1 FROM {drop} x
            WHERE x.ts_code = d.ts_code AND d.dt BETWEEN x.start_date AND x.end_date)
    """)
    agg = con.execute(f"""
        SELECT d.dt, sum(d.amount) * 1e3 AS amount_cny,
               sum(CASE WHEN b.circ_mv > 0 THEN d.amount END) * 1e3
                   / (sum(CASE WHEN b.circ_mv > 0 THEN b.circ_mv END) * 1e4) AS turnover,
               sum(CASE WHEN b.circ_mv > 0 THEN b.circ_mv END) * 1e4 AS circ_cny,
               count(*) AS n_traded
        FROM d LEFT JOIN (SELECT ts_code, trade_date, circ_mv
                          FROM {tushare_scan(CN_RAW, "daily_basic")}) b
          USING (ts_code, trade_date)
        GROUP BY d.dt ORDER BY d.dt
    """).df()
    breadth = con.execute(f"""
        WITH x AS (
            SELECT d.ts_code, d.dt, d.close * f.adj_factor AS px
            FROM d JOIN (SELECT ts_code, trade_date, adj_factor
                         FROM {tushare_scan(CN_RAW, "adj_factor")}) f
              USING (ts_code, trade_date)
            WHERE f.adj_factor > 0 AND NOT EXISTS (SELECT 1 FROM {noadj} x
                WHERE x.ts_code = d.ts_code AND d.dt BETWEEN x.start_date AND x.end_date)
        ), w AS (
            SELECT dt, px, avg(px) OVER win AS sma, count(*) OVER win AS n
            FROM x WINDOW win AS (PARTITION BY ts_code ORDER BY dt
                                  ROWS BETWEEN 199 PRECEDING AND CURRENT ROW)
        )
        SELECT dt, avg(CASE WHEN px > sma THEN 1.0 ELSE 0.0 END) AS breadth200
        FROM w WHERE n = 200 GROUP BY dt ORDER BY dt
    """).df()
    out = agg.merge(breadth, on="dt", how="left")
    out["dt"] = pd.to_datetime(out["dt"])
    out = out.set_index("dt").sort_index()
    out.to_parquet(path)
    return out


def hk_local(cache: Path) -> pd.DataFrame:
    """Daily HK breadth (previous month-end top 200 above their 200-day SMA) and total market
    cap (same SQL as equity_cn_hk_module_probe.py, keyed by instrument_id)."""
    path = cache / "hk_daily_local.parquet"
    if path.exists():
        return pd.read_parquet(path)
    con = con_(cache)
    con.execute(f"""
        CREATE TEMP TABLE b AS
        SELECT instrument_id AS iid, session, adj_close, market_cap FROM '{HK_DAILY}'
        WHERE tradable AND NOT coalesce(price_imprecise, false)
          AND NOT coalesce(adj_imprecise, false) AND adj_close > 0
    """)
    con.execute(f"""
        CREATE TEMP TABLE me AS
        SELECT max(session) AS me FROM (SELECT DISTINCT session FROM '{HK_DAILY}')
        GROUP BY year(session), month(session)
    """)
    con.execute("""
        CREATE TEMP TABLE rk AS
        SELECT b.session AS me, iid,
               rank() OVER (PARTITION BY b.session ORDER BY market_cap DESC) AS rk
        FROM b JOIN me ON b.session = me.me WHERE market_cap > 0
    """)
    con.execute(f"""
        CREATE TEMP TABLE s AS
        SELECT s.session, m.me AS prev_me
        FROM (SELECT DISTINCT session FROM '{HK_DAILY}') s
        ASOF LEFT JOIN me m ON s.session > m.me
    """)
    breadth = con.execute("""
        WITH u AS (SELECT DISTINCT iid FROM rk WHERE rk <= 250),
        w AS (
            SELECT b.iid, b.session, b.adj_close,
                   avg(adj_close) OVER win AS sma, count(*) OVER win AS n
            FROM b JOIN u USING (iid)
            WINDOW win AS (PARTITION BY b.iid ORDER BY b.session
                           ROWS BETWEEN 199 PRECEDING AND CURRENT ROW)
        )
        SELECT w.session, avg(CASE WHEN adj_close > sma THEN 1.0 ELSE 0.0 END) AS breadth200
        FROM w JOIN s USING (session)
        JOIN rk ON rk.iid = w.iid AND rk.me = s.prev_me AND rk.rk <= 200
        WHERE n = 200 GROUP BY w.session ORDER BY w.session
    """).df()
    mcap = con.execute(f"""
        SELECT session, sum(market_cap) AS mcap_hkd FROM '{HK_DAILY}'
        WHERE tradable AND market_cap > 0 GROUP BY session
    """).df()
    out = breadth.merge(mcap, on="session", how="outer")
    out["session"] = pd.to_datetime(out["session"])
    out = out.set_index("session").sort_index()
    out.to_parquet(path)
    return out


def spy_close() -> pd.Series:
    con = duckdb.connect()
    con.execute("SET memory_limit='2GB'")
    df = con.execute(
        f"SELECT session, adj_close FROM '{US_DAILY}' WHERE symbol = 'SPY.US' "
        "AND NOT coalesce(adj_imprecise, false) ORDER BY session"
    ).df()
    return pd.Series(df["adj_close"].to_numpy(), index=pd.to_datetime(df["session"]))


# ---------------------------------------------------------------- series helpers


def month_ends(start: str, end: pd.Timestamp) -> pd.DatetimeIndex:
    return pd.date_range(start, end, freq="ME")


def daily_at(
    s: pd.Series, dates: pd.DatetimeIndex, max_age: int = 12, lag_days: int = 0
):
    """Last observation at or before each date (minus a publication lag), NaN if stale."""
    s = s.dropna().sort_index()
    s = s[~s.index.duplicated(keep="last")]
    if lag_days:
        s.index = s.index + pd.Timedelta(days=lag_days)
    pos = s.index.searchsorted(dates, side="right") - 1
    ok = pos >= 0
    vals = np.full(len(dates), np.nan)
    vals[ok] = s.to_numpy()[pos[ok]]
    when = np.full(len(dates), np.datetime64("NaT", "ns"))
    when[ok] = s.index.to_numpy()[pos[ok]]
    age = (dates.to_numpy() - when) / np.timedelta64(1, "D")
    vals[~(age <= max_age)] = np.nan
    return pd.Series(vals, index=dates)


def monthly_at(s: pd.Series, dates: pd.DatetimeIndex, lag: int) -> pd.Series:
    """Monthly series indexed by reference month end, known `lag` months later."""
    s = s.dropna().copy()
    s.index = s.index.to_period("M").to_timestamp("M") + pd.offsets.MonthEnd(lag)
    s = s[~s.index.duplicated(keep="last")]
    return s.reindex(dates)


def ym(col: pd.Series) -> pd.DatetimeIndex:
    return pd.to_datetime(col.astype(str), format="%Y%m") + pd.offsets.MonthEnd(0)


def midrank(hist: np.ndarray, x: float) -> float:
    hist = hist[~np.isnan(hist)]
    if len(hist) == 0 or np.isnan(x):
        return np.nan
    return 100 * ((hist < x).sum() + 0.5 * (hist == x).sum()) / len(hist)


def pit_pct(s: pd.Series, min_n: int = MIN_PIT) -> pd.Series:
    """Expanding midrank percentile, current value excluded."""
    v = s.to_numpy(dtype=float)
    out = np.full(len(v), np.nan)
    seen: list[float] = []
    for i, x in enumerate(v):
        if np.isnan(x):
            continue
        if len(seen) >= min_n:
            out[i] = midrank(np.asarray(seen), x)
        seen.append(x)
    return pd.Series(out, index=s.index)


def episodes_as_extreme(hist: pd.Series, x: float, high: bool, gap: int = 6) -> int:
    """Separate past episodes (months merged when < gap months apart) at least as extreme."""
    h = hist.dropna()
    hit = h[h >= x] if high else h[h <= x]
    if hit.empty:
        return 0
    m = hit.index.to_period("M").astype(int)
    return int(1 + (np.diff(m) > gap).sum())


def ar1_neff(s: pd.Series) -> tuple[float, float]:
    x = s.dropna().to_numpy()
    if len(x) < 24:
        return np.nan, np.nan
    rho = float(np.corrcoef(x[1:], x[:-1])[0, 1])
    return rho, len(x) * (1 - rho) / (1 + rho)


def spearman(a: pd.Series, b: pd.Series) -> tuple[float, int]:
    d = pd.concat([a, b], axis=1).dropna()
    if len(d) < 24:
        return np.nan, len(d)
    r = d.rank()
    return float(np.corrcoef(r.iloc[:, 0], r.iloc[:, 1])[0, 1]), len(d)


# ---------------------------------------------------------------- factor construction


class Factor:
    def __init__(
        self,
        fid,
        pillar,
        name,
        sign,
        monthly,
        now_val,
        now_date,
        lag,
        start,
        anchor=None,
        counted=True,
        note="",
        cut=None,
    ):
        self.fid, self.pillar, self.name, self.sign = fid, pillar, name, sign
        # first month-end row that already contains the current observation (history stops
        # before it); default: the month of the current observation
        self.cut = (
            cut
            if cut is not None
            else (
                now_date + pd.offsets.MonthEnd(0)
                if pd.notna(now_date)
                else pd.Timestamp.max
            )
        )
        self.monthly = monthly  # month-end values as known at each month end
        self.now_val, self.now_date = now_val, now_date
        self.lag, self.start, self.anchor = lag, start, anchor
        self.counted, self.note = counted, note


def last_obs(s: pd.Series) -> tuple[float, pd.Timestamp]:
    s = s.dropna()
    return (float(s.iloc[-1]), s.index[-1]) if len(s) else (np.nan, pd.NaT)


def build(cache: Path) -> tuple[list[Factor], dict]:
    today = pd.Timestamp.today().normalize()
    me = month_ends("2002-01-31", today - pd.offsets.MonthEnd(1))
    F: list[Factor] = []
    aux: dict = {"me": me}

    # ---- China macro (Tushare)
    cpi = tsh(cache, "cn_cpi")
    cpi = pd.Series(cpi["nt_yoy"].to_numpy(), ym(cpi["month"])).sort_index()
    ppi = tsh(cache, "cn_ppi")
    ppi = pd.Series(ppi["ppi_yoy"].to_numpy(), ym(ppi["month"])).sort_index()
    pmi = tsh(cache, "cn_pmi")
    pmi = pd.Series(pmi["pmi010000"].to_numpy(), ym(pmi["month"])).sort_index()
    m = tsh(cache, "cn_m")
    m.index = ym(m["month"])
    m = m.sort_index()
    sf = tsh(cache, "sf_month")
    sf.index = ym(sf["month"])
    sf = sf.sort_index()
    gdp = tsh(cache, "cn_gdp")
    q = gdp["quarter"].astype(str)
    gdp.index = pd.PeriodIndex(q.str[:4] + "Q" + q.str[-1], freq="Q").to_timestamp("Q")
    gdp = gdp.sort_index()
    cum = gdp["gdp"].astype(float)
    qv = cum - cum.groupby(cum.index.year).shift(1).fillna(
        0
    )  # single-quarter nominal GDP
    qv[cum.index.quarter == 1] = cum[cum.index.quarter == 1]
    gdp_nom_yoy = (qv / qv.shift(4) - 1) * 100
    gdp_4q = qv.rolling(4).sum()
    aux["gdp_nom_yoy"] = gdp_nom_yoy

    def add_m(fid, pil, name, s, lag, sign, anchor=None, counted=True, note=""):
        mon = monthly_at(s, me, lag)
        v, d = last_obs(s)
        F.append(
            Factor(
                fid,
                pil,
                name,
                sign,
                mon,
                v,
                d,
                f"L{lag}",
                s.dropna().index[0],
                anchor,
                counted,
                note,
                cut=d + pd.offsets.MonthEnd(lag),
            )
        )

    add_m("a1", "A-温度", "官方制造业 PMI", pmi, 0, +1, 50)
    cx = ext(cache, "caixin_pmi.csv")
    if cx is not None:
        cxs = pd.Series(
            cx["制造业PMI"].to_numpy(), pd.to_datetime(cx["日期"])
        ).sort_index()
        add_m("a2", "A-温度", "财新制造业 PMI", cxs, 1, +1, 50)
    add_m("a3", "A-温度", "PPI 同比", ppi, 1, +1, 0)
    add_m("a4", "A-温度", "CPI 同比", cpi, 1, +1, 2.0)
    add_m("a5", "A-温度", "M1 同比（2025-01 新口径断点）", m["m1_yoy"], 1, +1)
    add_m("a6", "A-温度", "M1 − M2 同比", m["m1_yoy"] - m["m2_yoy"], 1, +1, 0)
    # TSF stock: Tushare has it monthly only from 2015 (December values before), and the stock
    # jumps by CNY 28trn in 2017-01 (definition change), so the direct y/y is wrong through 2017.
    # Rule: direct y/y from 2018-01 (both ends on the new definition); before 2017 approximate
    # growth as 12-month flow / stock 12 months earlier (stock log-linearly interpolated between
    # published points); 2017 left empty. (Rebuilding the stock backwards from flows failed:
    # -59% gap against the published 2002 stock.) The overlap check is printed in section 6.
    sf = sf.reindex(pd.date_range(sf.index[0], sf.index[-1], freq="ME"))
    flow = sf["inc_month"].astype(float)
    stk = sf["stk_endval"].astype(float) * 1e4  # trillion -> CNY 100m
    stk_i = np.exp(np.log(stk).interpolate(limit_area="inside"))
    direct = (stk / stk.shift(12) - 1) * 100
    approx = flow.rolling(12).sum() / stk_i.shift(12) * 100
    both = pd.concat([direct[:"2016-12"], approx[:"2016-12"]], axis=1).dropna()
    aux["tsf_overlap"] = (
        len(both),
        float((both.iloc[:, 1] - both.iloc[:, 0]).mean()),
        float((both.iloc[:, 1] - both.iloc[:, 0]).abs().max()),
        float(both.corr().iloc[0, 1]),
    )
    tsf_yoy = pd.concat([approx[:"2016-12"], direct["2018-01":]])
    add_m(
        "a7", "A-温度", "社融存量同比（2016 前为增量近似，2017 空缺）", tsf_yoy, 1, +1
    )
    flow12 = flow.rolling(12).sum()
    # 4-quarter nominal GDP known at the TSF reference month (GDP of quarter Q is published about
    # a month after the quarter, i.e. before the TSF of the following month).
    g4 = gdp_4q.copy()
    g4.index = g4.index + pd.offsets.MonthEnd(1)
    g4m = g4.reindex(flow12.index.union(g4.index)).ffill().reindex(flow12.index)
    impulse = (flow12 - flow12.shift(12)) / g4m * 100
    add_m("a8", "A-温度", "信用脉冲（12 个月社融增量变化 / GDP）", impulse, 1, +1, 0)

    # ---- China rates
    y = latest_vintage(YIELDS)
    cgb10 = y["cn10y"].dropna()
    ust10_em = y["us10y"].dropna()
    fr007 = cfets_fr007(cache)
    short_src = "FR007"
    if fr007.empty:
        sh = tsh(cache, "shibor")
        fr007 = pd.Series(
            sh["1w"].to_numpy(), pd.to_datetime(sh["date"].astype(str))
        ).sort_index()
        short_src = "Shibor 1W（FR007 未取得）"
    aux["short_src"] = short_src
    fr_m = fr007.resample("ME").mean()
    fr_now = fr007[fr007.index >= fr007.index[-1] - pd.Timedelta(days=30)].mean()

    def add_d(
        fid,
        pil,
        name,
        s,
        sign,
        anchor=None,
        counted=True,
        note="",
        lag_days=0,
        lag_label="L0",
    ):
        mon = daily_at(s, me, lag_days=lag_days)
        v, d = last_obs(s)
        F.append(
            Factor(
                fid,
                pil,
                name,
                sign,
                mon,
                v,
                d,
                lag_label,
                s.dropna().index[0],
                anchor,
                counted,
                note,
            )
        )

    add_d("a9", "A-松紧", "中债 10Y", cgb10, +1)
    cgb6 = cgb10 - daily_at(cgb10, cgb10.index - pd.DateOffset(months=6), 10).to_numpy()
    add_d("a10", "A-松紧", "中债 10Y 6 个月变化", cgb6, +1, 0)
    cpi_known = monthly_at(cpi, me, 1)
    ppi_known = monthly_at(ppi, me, 1)
    rr_cpi = fr_m.reindex(me) - cpi_known
    rr_ppi = fr_m.reindex(me) - ppi_known
    for fid, name, mon, infl in (
        ("a11", f"实际短端利率（{short_src} 月均 − CPI）", rr_cpi, cpi),
        ("a12", f"实际短端利率（{short_src} 月均 − PPI）", rr_ppi, ppi),
    ):
        iv, idt = last_obs(infl)
        F.append(
            Factor(
                fid,
                "A-松紧",
                name,
                +1,
                mon,
                fr_now - iv,
                idt,
                "L1",
                mon.dropna().index[0],
                0,
                cut=idt + pd.offsets.MonthEnd(1),
            )
        )
    # quarterly nominal GDP y/y carried to the two following months, then known one month later
    gq = gdp_nom_yoy.dropna()
    gm = gq.reindex(pd.date_range(gq.index[0], me[-1], freq="ME")).ffill(limit=2)
    g_known = monthly_at(gm, me, 1)
    rg = daily_at(cgb10, me) - g_known
    gv, gd = last_obs(gdp_nom_yoy)
    F.append(
        Factor(
            "a13",
            "A-松紧",
            "r − g（中债 10Y − 名义 GDP 同比）",
            +1,
            rg,
            float(cgb10.iloc[-1]) - gv,
            gd,
            "Q+1",
            rg.dropna().index[0],
            0,
            cut=gd + pd.offsets.MonthEnd(1),
        )
    )

    # ---- China markets
    agg = cn_aggregates(cache)
    idx = tsh(cache, "idx300")
    idx = pd.Series(
        idx["pe_ttm"].to_numpy(), pd.to_datetime(idx["trade_date"].astype(str))
    )
    idx = idx.sort_index()
    idx = idx[~idx.index.duplicated()]
    ey = 100 / idx
    add_d("b1", "B", "沪深 300 盈利收益率 1/PE_TTM", ey, -1)
    add_d("b2", "B", "全 A 高于 200 日线占比", agg["breadth200"] * 100, +1, 50)
    add_d(
        "b3",
        "B",
        "全 A 换手（20 日均，%/日）",
        agg["turnover"].rolling(20).mean() * 100,
        +1,
        note="结构性上漂",
    )
    mg = tsh(cache, "margin")
    mg["dt"] = pd.to_datetime(mg["trade_date"].astype(str))
    mg = mg[mg["exchange_id"].isin(["SSE", "SZSE"])]
    both = mg.groupby("dt")["exchange_id"].nunique()
    rz = mg.groupby("dt")["rzye"].sum()[both == 2]
    circ = agg["circ_cny"].reindex(rz.index)
    add_d("b4", "B", "融资余额 / 流通市值（%）", (rz / circ * 100).dropna(), +1)
    c300 = latest_vintage(CSINDEX_300)["close"].dropna()
    add_d(
        "b5",
        "B",
        "沪深 300 相对 200 日线（%）",
        (c300 / c300.rolling(200).mean() - 1) * 100,
        +1,
        0,
    )
    add_d(
        "bx1",
        "B",
        "内资 ERP（1/PE − 中债 10Y）",
        (ey - cgb10.reindex(ey.index).ffill()),
        -1,
        counted=False,
        note="中债 10Y 主支柱在 A",
    )
    add_d(
        "bx2",
        "B",
        "外资 ERP（1/PE − 美债 10Y）",
        (ey - ust10_em.reindex(ey.index).ffill()),
        -1,
        counted=False,
        note="美债 10Y 主支柱在美国",
    )
    hs = tsh(cache, "hsgt")
    hs["dt"] = pd.to_datetime(hs["trade_date"].astype(str))
    hs = hs.drop_duplicates("dt").set_index("dt").sort_index()
    north = hs["north_money"].astype(float)[:"2024-08-16"]
    north20 = north.rolling(20).sum() / 100  # CNY 100m
    add_d(
        "bx3",
        "B",
        "北向 20 日净买入（亿元，2024-08 停发）",
        north20,
        +1,
        counted=False,
        note="历史，当前缺",
    )

    # ---- HK funding / peg
    liq = hkma(cache, "liquidity.json", "end_of_date")
    sofr = fred(cache, "SOFR")
    bill = fred(cache, "DGS1MO")
    usd1m = pd.concat([bill[:"2018-04-02"], sofr["2018-04-03":]]).sort_index()
    h1 = liq["hibor_fixing_1m"].dropna()
    usd_on_h = usd1m.reindex(h1.index.union(usd1m.index)).ffill().reindex(h1.index)
    add_d(
        "c1", "C", "1M HIBOR − 美元 1M（2018-04 前为 1M 国库券）", h1 - usd_on_h, +1, 0
    )
    er = hkma(cache, "er_daily.json", "end_of_day")
    usdhkd = er["usd"].dropna() if "usd" in er else fred(cache, "DEXHKUS")
    band = ((usdhkd - 7.75) / 0.10 * 100)[
        "2005-05-18":
    ]  # band in force since 2005-05-18
    mon = daily_at(band, me)
    v, d = last_obs(band)
    F.append(
        Factor(
            "c2",
            "C",
            "美元兑港币在 7.75–7.85 区间位置（%）",
            -1,
            mon,
            v,
            d,
            "L0",
            band.index[0],
            (0, 100),
            note="制度锚",
        )
    )
    ab = liq["closing_balance"].dropna()
    ab = ab[ab > 0]
    lab = np.log(ab)
    ab6 = (
        lab - daily_at(lab, lab.index - pd.DateOffset(months=6), 10).to_numpy()
    ) * 100
    add_d("c3", "C", "总结余 6 个月对数变化（%）", ab6, -1)
    h3m = h1 - daily_at(h1, h1.index - pd.DateOffset(months=3), 10).to_numpy()
    add_d("c4", "C", "1M HIBOR 3 个月变化", h3m, +1, 0)
    add_d(
        "cx1",
        "C",
        "总结余（亿港元）",
        ab / 100,
        -1,
        counted=False,
        note="体制断点，只展示",
    )

    # ---- HK markets
    gx = ext(cache, "hsi_gxl.csv")
    gx = pd.Series(gx["股息率"].to_numpy(), pd.to_datetime(gx["日期"])).sort_index()
    gx = gx[gx > 0]
    add_m("d1", "D", "恒指股息率（%）", gx, 1, -1)
    hk = hk_local(cache)
    add_d("d2", "D", "港股前 200 高于 200 日线占比", hk["breadth200"] * 100, +1, 50)
    hsi = tsh(cache, "hsi")
    hsi = pd.Series(
        hsi["close"].to_numpy(), pd.to_datetime(hsi["trade_date"].astype(str))
    )
    hsi = hsi.sort_index()
    hsi = hsi[~hsi.index.duplicated()]
    add_d(
        "d3",
        "D",
        "恒指相对 200 日线（%）",
        (hsi / hsi.rolling(200).mean() - 1) * 100,
        +1,
        0,
    )
    sb = ext(cache, "southbound.csv")
    sb = pd.Series(
        sb["当日成交净买额"].to_numpy(), pd.to_datetime(sb["日期"])
    ).sort_index()
    mc = hk["mcap_hkd"].reindex(sb.index.union(hk.index)).ffill().reindex(sb.index)
    sb20 = sb.rolling(20).sum() * 1e8 / mc * 100
    add_d("d4", "D", "南向 20 日净买入 / 港股总市值（%）", sb20.dropna(), +1)
    gx_m = monthly_at(gx, me, 1)
    hk_erp = gx_m - 0.7 * daily_at(ust10_em, me) - 0.3 * daily_at(cgb10, me)
    gv, gd = last_obs(gx)
    F.append(
        Factor(
            "dx1",
            "D",
            "港股 ERP（股息率 − 0.7×美债 − 0.3×中债）",
            -1,
            hk_erp,
            gv - 0.7 * ust10_em.iloc[-1] - 0.3 * cgb10.iloc[-1],
            gd,
            "L1",
            hk_erp.dropna().index[0],
            counted=False,
            note="含美债、中债 10Y",
            cut=gd + pd.offsets.MonthEnd(1),
        )
    )
    ah = ext(cache, "hsahp_sina.csv")
    if ah is not None:
        ahs = pd.Series(ah["close"].to_numpy(), pd.to_datetime(ah["date"]))
        v, d = last_obs(ahs)
        F.append(
            Factor(
                "dx2",
                "D",
                "AH 溢价指数（2026-07 起）",
                -1,
                daily_at(ahs, me),
                v,
                d,
                "L0",
                ahs.index[0],
                counted=False,
                note="短历史，标签",
            )
        )

    # ---- Transmission list
    spread = (cgb10 - ust10_em.reindex(cgb10.index).ffill()).dropna()
    add_d("t1", "T", "中美 10Y 利差（中债 − 美债）", spread, -1, counted=False)
    fx = ext(cache, "cny_fixing.csv")
    fix = (
        pd.Series(fx["美元"].to_numpy() / 100, pd.to_datetime(fx["日期"]))
        .sort_index()
        .dropna()
    )
    fix6 = (
        np.log(fix)
        - np.log(daily_at(fix, fix.index - pd.DateOffset(months=6), 10).to_numpy())
    ) * 100
    add_d(
        "t2",
        "T",
        "美元兑人民币中间价 6 个月变化（%，+ = 贬值）",
        fix6,
        +1,
        counted=False,
    )
    cnh = tsh(cache, "usdcnh")
    cnh["dt"] = pd.to_datetime(cnh["trade_date"].astype(str))
    cnh = (
        cnh[cnh["dt"].dt.day_of_week < 5]
        .drop_duplicates("dt")
        .set_index("dt")
        .sort_index()
    )
    cnh = ((cnh["bid_close"] + cnh["ask_close"]) / 2).astype(float)
    cnh_fix = ((cnh - fix.reindex(cnh.index)) * 1e4).dropna()  # pips
    add_d("t3", "T", "CNH − 中间价（pips）", cnh_fix, +1, counted=False)
    dxy = fred(cache, "DTWEXBGS")
    dxy6 = (
        np.log(dxy)
        - np.log(daily_at(dxy, dxy.index - pd.DateOffset(months=6), 10).to_numpy())
    ) * 100
    add_d(
        "t4",
        "T",
        "广义美元 6 个月变化（%）",
        dxy6,
        +1,
        counted=False,
        lag_days=7,
        lag_label="7 天",
    )
    vix = fred(cache, "VIXCLS")
    add_d("t5", "T", "VIX", vix, +1, counted=False)
    add_d("t6", "T", "美债 10Y", ust10_em, +1, counted=False)

    aux.update(
        {
            "cgb10": cgb10,
            "ust10": ust10_em,
            "h1": h1,
            "usd1m": usd1m,
            "hsi": hsi,
            "c300": c300,
            "fix": fix,
            "cnh": cnh,
            "dxy": dxy,
            "vix": vix,
            "ab": ab,
            "usdhkd": usdhkd,
            "fr007": fr007,
            "sb": sb,
            "hk": hk,
            "agg": agg,
            "sofr": sofr,
            "bill": bill,
        }
    )
    lpr = tsh(cache, "shibor_lpr")
    aux["lpr"] = pd.Series(
        lpr["1y"].to_numpy(), pd.to_datetime(lpr["date"].astype(str))
    ).sort_index()
    rrr = ext(cache, "rrr.csv")
    aux["rrr"] = rrr
    return F, aux


# ---------------------------------------------------------------- reporting


def factor_table(F: list[Factor]) -> pd.DataFrame:
    rows = []
    for f in F:
        h = f.monthly.dropna()
        h = h[
            h.index < f.cut
        ]  # history excludes the row holding the current observation
        x = f.now_val
        r = {
            "id": f.fid,
            "pillar": f.pillar,
            "factor": f.name,
            "start": f.start.strftime("%Y-%m") if pd.notna(f.start) else "",
            "lag": f.lag,
            "as_of": f.now_date.strftime("%Y-%m-%d") if pd.notna(f.now_date) else "",
            "now": x,
        }
        pcts, ns = {}, {}
        for w, start in WINDOWS.items():
            hw = h if start is None else h[start:]
            pcts[w], ns[w] = midrank(hw.to_numpy(), x), len(hw)
            r[f"P_{w}"] = pcts[w]
        r["n_full"] = ns["full"]
        valid = [p for w, p in pcts.items() if ns[w] >= MIN_WINDOW and not np.isnan(p)]
        r["win_sens"] = "是" if valid and max(valid) - min(valid) > 40 else ""
        r["E"] = min(abs(p - 50) for p in valid) if valid else np.nan
        r["episodes"] = (
            episodes_as_extreme(h, x, high=pcts["full"] >= 50)
            if not np.isnan(pcts["full"])
            else np.nan
        )
        rho, neff = ar1_neff(h)
        r["rho1"], r["n_eff"] = rho, neff
        if isinstance(f.anchor, tuple):
            r["gap"] = x  # band position itself
        elif f.anchor is not None:
            r["gap"] = x - f.anchor
        else:
            r["gap"] = np.nan
        r["signed"] = (
            f.sign * (pcts["full"] - 50) if not np.isnan(pcts["full"]) else np.nan
        )
        r["counted"] = "计" if f.counted else "展示"
        r["note"] = f.note
        rows.append(r)
    return pd.DataFrame(rows)


def signed_history(f: Factor) -> pd.Series:
    if isinstance(f.anchor, tuple):  # regime anchor: band position itself
        return f.sign * (f.monthly.clip(0, 100) - 50)
    return f.sign * (pit_pct(f.monthly) - 50)


PILLARS = {
    "A-温度": ["A-温度"],
    "A-松紧": ["A-松紧"],
    "A-合并（+ = 更热且更松）": ["A-温度", "A-松紧"],
    "B 中国市场（+ = 热/贵）": ["B"],
    "C 香港资金（+ = 紧）": ["C"],
    "D 香港市场（+ = 热/贵）": ["D"],
}


DROP: set[str] = set()  # members removed by the post-run redundancy rule (section 6)


def pillar_members(F, parts):
    out = []
    for f in F:
        if f.counted and f.pillar in parts and f.fid not in DROP:
            flip = -1 if (len(parts) > 1 and f.pillar == "A-松紧") else 1
            out.append((f, flip))
    return out


def pillar_history(F) -> pd.DataFrame:
    cols = {}
    for pname, parts in PILLARS.items():
        mem = pillar_members(F, parts)
        sh = pd.concat([flip * signed_history(f) for f, flip in mem], axis=1)
        need = math.ceil(len(mem) / 2)
        cols[pname] = sh.median(axis=1).where(sh.notna().sum(axis=1) >= need)
    return pd.DataFrame(cols)


def pillar_now(F, tab: pd.DataFrame) -> pd.DataFrame:
    rows = []
    s = tab.set_index("id")
    for pname, parts in PILLARS.items():
        mem = pillar_members(F, parts)
        for w in WINDOWS:
            vals = []
            for f, flip in mem:
                if isinstance(f.anchor, tuple):
                    v = f.sign * (min(max(f.now_val, 0), 100) - 50)
                else:
                    p = s.loc[f.fid, f"P_{w}"]
                    v = f.sign * (p - 50) if not np.isnan(p) else np.nan
                vals.append(flip * v)
            v = np.array([x for x in vals if not np.isnan(x)])
            rows.append(
                {
                    "pillar": pname,
                    "window": w,
                    "median": np.median(v) if len(v) else np.nan,
                    "min": v.min() if len(v) else np.nan,
                    "max": v.max() if len(v) else np.nan,
                    "n": len(v),
                    "members": ", ".join(
                        f"{f.fid}:{vals[i]:+.0f}"
                        for i, (f, _) in enumerate(mem)
                        if not np.isnan(vals[i])
                    ),
                }
            )
    return pd.DataFrame(rows)


def comovement(F, start: str, rng: np.random.Generator) -> pd.DataFrame:
    """D1: within-pillar co-movement of oriented 3-month changes and of oriented levels."""
    blocks = {
        "A-温度": ["A-温度"],
        "A-松紧": ["A-松紧"],
        "A-合并": ["A-温度", "A-松紧"],
        "B": ["B"],
        "C": ["C"],
        "D": ["D"],
    }
    allcols = {}
    for f in F:
        if f.counted:
            allcols[f.fid] = (f.pillar, f)
    rows = []
    for bname, parts in blocks.items():
        mem = pillar_members(F, parts)
        ch = pd.DataFrame(
            {f.fid: flip * f.sign * f.monthly.diff(3) for f, flip in mem}
        )[start:]
        lv = pd.DataFrame({f.fid: flip * signed_history(f) for f, flip in mem})[start:]
        res = {"block": bname, "k": len(mem)}
        for tag, d in (("chg3m", ch), ("level", lv)):
            c = d.rank().corr(min_periods=24).to_numpy()
            off = c[~np.eye(len(c), dtype=bool)]
            res[f"{tag}_signed"] = np.nanmean(off)
            res[f"{tag}_abs"] = np.nanmean(np.abs(off))
        cc = ch.dropna()
        res["n_complete"] = len(cc)
        if len(cc) >= 36 and cc.shape[1] >= 2:
            z = ((cc - cc.mean()) / cc.std()).to_numpy()
            ev = np.linalg.eigvalsh(np.corrcoef(z.T))[::-1]
            res["pc1_share"] = ev[0] / ev.sum()
            null = []
            for _ in range(500):
                zs = np.column_stack(
                    [np.roll(z[:, j], rng.integers(len(z))) for j in range(z.shape[1])]
                )
                null.append(np.linalg.eigvalsh(np.corrcoef(zs.T))[-1] / z.shape[1])
            res["pc1_null95"] = float(np.quantile(null, 0.95))
        n_eff = res["n_complete"] / 3
        res["se_corr"] = 1 / math.sqrt(n_eff) if n_eff > 0 else np.nan
        ok1 = res["chg3m_signed"] >= 0.25
        ok2 = res.get("pc1_share", 0) > res.get("pc1_null95", 1)
        res["verdict"] = "支柱" if ok1 and ok2 else ("弱支柱" if ok1 or ok2 else "清单")
        rows.append(res)
    # between-block mean correlation of oriented 3m changes
    ch_all = pd.DataFrame({f.fid: f.sign * f.monthly.diff(3) for f in F if f.counted})[
        start:
    ]
    c = ch_all.rank().corr(min_periods=24)
    pil = {f.fid: f.pillar for f in F if f.counted}
    between = [
        c.loc[a, b]
        for a in c.index
        for b in c.columns
        if a < b and pil[a] != pil[b] and not np.isnan(c.loc[a, b])
    ]
    rows.append(
        {
            "block": "支柱之间（对照）",
            "chg3m_signed": np.mean(between),
            "chg3m_abs": np.mean(np.abs(between)),
        }
    )
    return pd.DataFrame(rows), c


EPISODES = [
    ("E1", "2015-05", "B 中国市场（+ = 热/贵）", ">=", 30),
    ("E2", "2015-08", "t2", "pct>=", 90),
    ("E3a", "2016-01", "B 中国市场（+ = 热/贵）", "<=", -10),
    ("E3b", "2016-01", "t3", "pct>=", 90),
    ("E4a", "2018-12", "B 中国市场（+ = 热/贵）", "<=", -30),
    ("E4b", "2018-12", "A-温度", "<=", -10),
    ("E5", "2020-02", "A-温度", "<=", -30),
    ("E6", "2022-06", "C 香港资金（+ = 紧）", "<=", -30),
    ("E7a", "2022-10", "B 中国市场（+ = 热/贵）", "<=", -30),
    ("E7b", "2022-10", "D 香港市场（+ = 热/贵）", "<=", -30),
    ("E8", "2024-01", "B 中国市场（+ = 热/贵）", "<=", -30),
    ("E9a", "2024-08", "B 中国市场（+ = 热/贵）", "<=", -30),
    ("E9b", "2024-08", "A-温度", "<=", -30),
    ("E10", "2024-10", "B 中国市场（+ = 热/贵）", "rise>=", 20),
    ("E11", "2025-05", "C 香港资金（+ = 紧）", "<=", -30),
    ("E12", "2026-01", "B 中国市场（+ = 热/贵）", ">=", 30),
]


def episode_checks(PH: pd.DataFrame, F) -> pd.DataFrame:
    fac = {f.fid: f for f in F}
    rows = []
    for eid, month, what, op, thr in EPISODES:
        t = pd.Timestamp(month) + pd.offsets.MonthEnd(0)
        if op == "pct>=":
            s = pit_pct(fac[what].monthly)
        else:
            s = PH[what]
        if op == "rise>=":
            s = s - s.shift(2)
        v = s.get(t, np.nan)
        cond = (s >= thr) if op in (">=", "pct>=", "rise>=") else (s <= thr)
        base = float(cond[s.notna()].mean())
        if np.isnan(v):
            verdict = "无数据"
        elif bool(cond.get(t, False)):
            verdict = "命中"
        elif (v > (50 if op == "pct>=" else 0)) == (op in (">=", "pct>=", "rise>=")):
            verdict = "方向对"
        else:
            verdict = "不符"
        rows.append(
            {
                "id": eid,
                "month": month,
                "what": what,
                "rule": f"{op}{thr}",
                "value": v,
                "verdict": verdict,
                "base_rate": base,
            }
        )
    return pd.DataFrame(rows)


def rolling_beta(y: pd.Series, x: pd.Series, w: int) -> tuple[pd.Series, pd.Series]:
    d = pd.concat([y, x], axis=1, sort=True).dropna()
    d.columns = ["y", "x"]
    cov = d["y"].rolling(w).cov(d["x"])
    var = d["x"].rolling(w).var()
    corr = d["y"].rolling(w).corr(d["x"])
    return cov / var, corr


def transmission(aux) -> pd.DataFrame:
    wk = lambda s: s.dropna().resample("W-FRI").last()
    spy = spy_close()
    pairs = {
        "Δ中债10Y ~ Δ美债10Y": (wk(aux["cgb10"]).diff(), wk(aux["ust10"]).diff()),
        "Δ1M HIBOR ~ Δ美元1M": (wk(aux["h1"]).diff(), wk(aux["usd1m"]).diff()),
        "恒指周收益 ~ SPY": (np.log(wk(aux["hsi"])).diff(), np.log(wk(spy)).diff()),
        "沪深300周收益 ~ SPY": (np.log(wk(aux["c300"])).diff(), np.log(wk(spy)).diff()),
        "Δlog 中间价 ~ Δlog 广义美元": (
            np.log(wk(aux["fix"])).diff(),
            np.log(wk(aux["dxy"])).diff(),
        ),
        "Δlog CNH ~ Δlog 广义美元": (
            np.log(wk(aux["cnh"])).diff(),
            np.log(wk(aux["dxy"])).diff(),
        ),
    }
    rows = []
    for name, (yv, xv) in pairs.items():
        r = {"pair": name}
        for w in (13, 26, 156):
            b, c = rolling_beta(yv, xv, w)
            r[f"beta{w}"], r[f"corr{w}"] = b.dropna().iloc[-1], c.dropna().iloc[-1]
            if w == 26:
                hist = b["2010":].dropna()
                r["beta26_pct_2010+"] = midrank(
                    hist.iloc[:-1].to_numpy(), hist.iloc[-1]
                )
                hc = c["2010":].dropna()
                r["corr26_pct_2010+"] = midrank(hc.iloc[:-1].to_numpy(), hc.iloc[-1])
        d = pd.concat([yv, xv], axis=1, sort=True).dropna()["2010":]
        r["beta_full2010+"] = (
            np.cov(d.iloc[:, 0], d.iloc[:, 1])[0, 1] / d.iloc[:, 1].var()
        )
        r["last_week"] = d.index[-1].strftime("%Y-%m-%d")
        rows.append(r)
    return pd.DataFrame(rows)


def us_links(PH: pd.DataFrame, F) -> pd.DataFrame:
    fac = {f.fid: f for f in F}
    us = {
        "美债10Y分位": pit_pct(fac["t6"].monthly),
        "广义美元6m": fac["t4"].monthly,
        "VIX": fac["t5"].monthly,
    }
    rows = []
    for p in PH.columns:
        r = {"pillar": p}
        for k, s in us.items():
            a, n = spearman(PH[p]["2010":], s["2010":])
            b, _ = spearman(PH[p].diff(3)["2010":], s.diff(3)["2010":])
            r[f"{k} 水平"], r[f"{k} 3m变化"] = a, b
        r["n"], r["se(3m)"] = n, 1 / math.sqrt(max(n / 3, 1))
        rows.append(r)
    return pd.DataFrame(rows)


def extreme_episodes(s: pd.Series, thr: float = 40, gap: int = 3) -> list[str]:
    """Months with |reading| >= thr grouped into episodes (gap months or more apart)."""
    hit = s[s.abs() >= thr].dropna()
    if hit.empty:
        return []
    out, start, prev = [], hit.index[0], hit.index[0]
    per = hit.index.to_period("M").astype(int)
    for i in range(1, len(hit) + 1):
        if i == len(hit) or per[i] - per[i - 1] > gap:
            seg = hit[start:prev]
            peak = seg.abs().idxmax()
            out.append(
                f"{start:%Y-%m}..{prev:%Y-%m} (peak {seg[peak]:+.0f} {peak:%Y-%m})"
            )
            if i < len(hit):
                start = hit.index[i]
        if i < len(hit):
            prev = hit.index[i]
    return out


def post_run(F, aux, tab, PH) -> None:
    """Section 6 of the note: additions made after the first run (labelled there)."""
    print("\n== 6. POST-RUN ADDITIONS (not in the pre-written list)")
    n, bias, mx, cor = aux["tsf_overlap"]
    print(
        f"   6a. TSF growth: flow-based approximation vs direct y/y on the {n}-month overlap before 2017 (December points and 2015-16 months): "
        f"mean diff {bias:+.2f}pp, max |diff| {mx:.2f}pp, corr {cor:.3f}"
    )
    print(
        "\n   6b. unprompted extremes: every episode with |pillar| >= 40 (full-sample "
        "expanding percentiles)"
    )
    for p in PH.columns:
        print(f"   {p}: " + "; ".join(extreme_episodes(PH[p])))
    print(
        "\n   6c. redundancy rule from methodology.md 2.3 (|corr of oriented 3m changes| > 0.8 "
        "inside a pillar, 2012+): drop the later id"
    )
    ch = pd.DataFrame({f.fid: f.sign * f.monthly.diff(3) for f in F if f.counted})[
        D1_START:
    ]
    c = ch.rank().corr(min_periods=24)
    pil = {f.fid: f.pillar for f in F if f.counted}
    for x, y in (("B", "D"), ("B", "A-温度"), ("C", "D"), ("A-松紧", "C")):
        v = [
            c.loc[a, b]
            for a in c.index
            for b in c.columns
            if pil[a] == x and pil[b] == y
        ]
        print(
            f"   6c0. mean oriented 3m-change corr between {x} and {y}: {np.nanmean(v):+.2f}"
        )
    sub = {"A-温度": "A", "A-松紧": "A"}
    for a in c.index:
        for b in c.columns:
            if a < b and sub.get(pil[a], pil[a]) == sub.get(pil[b], pil[b]):
                flip = -1 if pil[a] != pil[b] else 1  # A-合并 flips the tightness block
                if flip * c.loc[a, b] > 0.8:
                    later = max(a, b, key=lambda x: (x[0], int(x[1:])))
                    print(f"      {a}~{b}: {c.loc[a, b]:+.2f} -> drop {later}")
                    DROP.add(later)
    PH2 = pillar_history(F)
    pn2 = pillar_now(F, tab)
    print("   pillar readings now after dropping", sorted(DROP))
    print(pn2.round(1).to_string(index=False))
    print(
        "   month-end differences vs baseline (max |diff| since 2013):",
        (PH2 - PH)["2013":].abs().max().round(0).to_dict(),
    )
    rng = np.random.default_rng(SEED)
    cm, _ = comovement(F, D1_START, rng)
    print("   D1 after dropping redundant members:")
    print(cm.round(3).to_string(index=False))
    DROP.clear()


def main() -> None:
    cache = Path(sys.argv[1])
    cache.mkdir(parents=True, exist_ok=True)
    gaps = fetch(cache)
    print("== data gaps:", gaps or "none")
    F, aux = build(cache)
    print(f"short rate source: {aux['short_src']}")

    tab = factor_table(F)
    print(
        "\n== 1. factor table (P = midrank percentile of the current value; windows: full / "
        "2010+ / last 10y; E = conservative extremeness; episodes = past separate episodes at "
        "least as extreme)"
    )
    cols = [
        "id",
        "factor",
        "start",
        "lag",
        "as_of",
        "now",
        "P_full",
        "P_2010+",
        "P_10y",
        "n_full",
        "win_sens",
        "E",
        "episodes",
        "rho1",
        "n_eff",
        "gap",
        "signed",
        "counted",
    ]
    print(tab[cols].round(2).to_string(index=False))

    PH = pillar_history(F)
    print("\n== 2a. pillar readings now (median of signed percentiles, by window)")
    pn = pillar_now(F, tab)
    print(pn.round(1).to_string(index=False))
    print("\n== 2b. pillar readings at month ends (full-sample expanding percentiles)")
    show = [
        "2007-10",
        "2008-10",
        "2009-07",
        "2011-09",
        "2013-06",
        "2014-12",
        "2015-05",
        "2015-08",
        "2016-01",
        "2017-12",
        "2018-10",
        "2018-12",
        "2020-02",
        "2020-12",
        "2021-02",
        "2022-04",
        "2022-06",
        "2022-10",
        "2023-06",
        "2024-01",
        "2024-08",
        "2024-09",
        "2024-10",
        "2025-04",
        "2025-05",
        "2025-08",
        "2026-01",
        "2026-06",
        "2026-09",
        "2026-10",
        "2026-11",
    ]
    idx = [pd.Timestamp(s) + pd.offsets.MonthEnd(0) for s in show]
    print(PH.reindex(idx).round(0).to_string())
    print(
        "\n   pillar history percentiles of the latest month-end reading (own history)"
    )
    for p in PH.columns:
        s = PH[p].dropna()
        print(
            f"   {p}: start {s.index[0]:%Y-%m}, last {s.iloc[-1]:+.0f} at {s.index[-1]:%Y-%m}, "
            f"P{midrank(s.iloc[:-1].to_numpy(), s.iloc[-1]):.0f}; |score|>=30 share "
            f"{(s.abs() >= 30).mean():.2f}"
        )

    print("\n== 3a. D1 internal co-movement (Spearman, oriented; from", D1_START, ")")
    rng = np.random.default_rng(SEED)
    cm, cmat = comovement(F, D1_START, rng)
    print(cm.round(3).to_string(index=False))
    print("\n   D1 long-history subset from 2006-01 (series available then)")
    cm06, _ = comovement(F, "2006-01-31", rng)
    print(
        cm06[
            [
                "block",
                "k",
                "chg3m_signed",
                "chg3m_abs",
                "level_signed",
                "n_complete",
                "pc1_share",
                "pc1_null95",
                "verdict",
            ]
        ]
        .round(3)
        .to_string(index=False)
    )
    print("\n   oriented 3m-change correlation matrix (counted factors, 2012+)")
    print(cmat.round(2).to_string())

    print("\n== 3b. D2 episode readings (rules written before the run)")
    ep = episode_checks(PH, F)
    print(ep.round(2).to_string(index=False))
    print("   verdicts:", ep["verdict"].value_counts().to_dict())

    print(
        "\n== 3c. D4 transmission strength (weekly; current rolling beta / corr and its "
        "percentile in its own 2010+ history)"
    )
    print(transmission(aux).round(2).to_string(index=False))
    print(
        "\n   monthly Spearman of pillar readings with US variables (2010+; se(3m) = "
        "1/sqrt(n/3))"
    )
    print(us_links(PH, F).round(2).to_string(index=False))

    post_run(F, aux, tab, PH)

    print("\n== 4. labels")
    lpr = aux["lpr"]
    chg = lpr[lpr.diff() != 0]
    print(
        f"   1Y LPR {lpr.iloc[-1]:.2f}% (as of {lpr.index[-1]:%Y-%m-%d}); last change "
        f"{chg.index[-1]:%Y-%m-%d}"
    )
    if aux["rrr"] is not None:
        r0 = aux["rrr"].iloc[0]
        print(
            f"   RRR (large banks) latest change: {r0.iloc[0]} effective {r0.iloc[1]} -> "
            f"{r0.iloc[3]}%"
        )
    print(
        f"   FR007 latest {aux['fr007'].iloc[-1]:.2f} ({aux['fr007'].index[-1]:%Y-%m-%d}); "
        f"USDHKD latest {aux['usdhkd'].iloc[-1]:.4f} ({aux['usdhkd'].index[-1]:%Y-%m-%d}); "
        f"aggregate balance HK${aux['ab'].iloc[-1] / 1000:.1f}bn "
        f"({aux['ab'].index[-1]:%Y-%m-%d})"
    )

    print(
        "\n== 5. CURRENT China / HK position (pillar median, full-sample window; "
        "[min, max] of members)"
    )
    full = pn[pn["window"] == "full"].set_index("pillar")
    for p in PILLARS:
        r = full.loc[p]
        alt = pn[(pn["pillar"] == p)].set_index("window")["median"]
        print(
            f"   {p}: {r['median']:+.0f} [{r['min']:+.0f}, {r['max']:+.0f}]  "
            f"(2010+ {alt['2010+']:+.0f}, 10y {alt['10y']:+.0f})  members {r['members']}"
        )
    top = tab.dropna(subset=["E"]).sort_values("E", ascending=False).head(8)
    print("\n   most extreme factors by conservative extremeness E:")
    for _, r in top.iterrows():
        print(
            f"   {r['id']} {r['factor']}: {r['now']:.2f} (as of {r['as_of']}), P_full "
            f"{r['P_full']:.0f} / 2010+ {r['P_2010+']:.0f} / 10y {r['P_10y']:.0f}, E {r['E']:.0f}"
            f", episodes {r['episodes']}"
        )


if __name__ == "__main__":
    main()
