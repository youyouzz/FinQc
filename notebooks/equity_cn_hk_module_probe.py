"""Exploratory probe: a China A-share and Hong Kong equity market-state module.

NOT preregistered. Every number here is exploratory and must not go into ledger/experiments.
A-share history 2011-2026 was already examined in earlier work, so nothing here is
out-of-sample. The test list was written into
docs/macro-modules/equity_cn_hk_empirical.md before this script was run.

Inputs
  local   data/macro/csindex/{H00300,H00922,000300,000922} (latest vintage), China / US yields
          (data/macro/eastmoney/treasury_yields), Tushare A-share tables under
          data/market/cn/full-a (raw + updates, clean/exclusions.parquet applied),
          data/market/hk/clean/daily.parquet, data/market/us/clean/daily.parquet (EWH, SPY).
  cache   <cache>/fred/*.csv  FRED fredgraph.csv (downloaded here when missing).
          <cache>/ext/*.csv   public series fetched once with AKShare by
                              notebooks/equity_cn_hk_fetch.py, run from a separate throwaway
                              virtualenv (AKShare is not a project dependency; see that file's
                              header and AKSHARE_CALLS below). Missing files only disable the
                              signals that need them.

Point-in-time rules (decision at the last session D of each month, trade at the next session's
close, hold to the next decision's execution):
  index PE, China yields, margin balances: usable from the next session (D uses D-1);
  FRED 10Y: lagged 1 day; FRED broad dollar: lagged 7 days; VIX: same US date (known before the
  HK / US execution close); HSI dividend yield (monthly): lagged one month; legulegu monthly
  CSI 300 PE: month-end value (it is computed from that close; execution is a session later);
  local market tables (turnover, limits, breadth, southbound): known after the close of D.
Percentiles are expanding, exclude the current value, and need about three years of history
(732 sessions daily, 36 months monthly).

Usage (repository root):  .venv/bin/python notebooks/equity_cn_hk_module_probe.py <cache_dir>
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import requests

from finqc.features import pit
from finqc.features.macro import (
    eps_from_pe,
    expanding_percentile,
    ratio_to_rolling_max,
)
from finqc.features.valuation_bands import CSI300_V2, CSI_DIVIDEND, target_weight
from finqc.ingest.tables import tushare_scan

CSINDEX = Path("data/macro/csindex")
YIELDS = Path("data/macro/eastmoney/treasury_yields")
CN_ROOT = Path("data/market/cn/full-a")
CN_RAW = CN_ROOT / "raw"
CN_EXCL = CN_ROOT / "clean" / "exclusions.parquet"
HK_DAILY = Path("data/market/hk/clean/daily.parquet")
US_DAILY = Path("data/market/us/clean/daily.parquet")
FRED_IDS = ["VIXCLS", "DTWEXBGS", "DGS10", "DGS3MO"]
MIN_DAILY = 732  # sessions of history before a daily percentile exists (about 3 years)
MIN_MONTHLY = 36  # months of history before a monthly percentile exists
COST = 0.001  # one-way cost per unit of exposure change
SUBPERIODS = (
    ("2006-2012", "2006-01-01", "2012-12-31"),
    ("2013-2019", "2013-01-01", "2019-12-31"),
    ("2020-2026", "2020-01-01", "2026-12-31"),
)
EPISODES = [
    "2015-06-12",
    "2016-01-28",
    "2018-12-28",
    "2022-10-31",
    "2024-09-13",
    "2025-04-08",
    "2026-01-14",
]
# How <cache>/ext was filled (AKShare 1.20.73 via notebooks/equity_cn_hk_fetch.py):
AKSHARE_CALLS = {
    "margin_sh.csv": "ak.stock_margin_sse_js()",
    "margin_sz.csv": "ak.stock_margin_szse_js()",
    "southbound.csv": 'ak.stock_hsgt_hist_em(symbol="南向资金")',
    "hsi_gxl.csv": "ak.stock_hk_gxl_lg()",
    "hibor_3m.csv": 'ak.interest_rate_interbank_em(market="香港银行同业拆借市场", '
    'symbol="Hibor港币", indicator="3月")',
    "new_accounts.csv": "ak.stock_account_statistics_em()",
    "hsahp_sina.csv": 'ak.index_hk_daily_sina(symbol="HSAHP")',
    "hsi_sina.csv": 'ak.index_hk_daily_sina(symbol="HSI")',
    "csi_H00905.csv": 'ak.index_hist_csindex(symbol="H00905", start_date="20050101", '
    'end_date="20261201")',
    "csi_H00852.csv": 'ak.index_hist_csindex(symbol="H00852", ...)',
    "csi_000905.csv": 'ak.index_hist_csindex(symbol="000905", ...)',
    "csi_000852.csv": 'ak.index_hist_csindex(symbol="000852", ...)',
    "lg_pe_csi300.csv": 'ak.stock_index_pe_lg(symbol="沪深300")',
}

pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 400)


# ---------------------------------------------------------------- generic helpers


def con_() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET memory_limit='1500MB'")
    con.execute("SET threads=2")
    con.execute("SET preserve_insertion_order=false")
    return con


def fetch_fred(cache: Path) -> None:
    (cache / "fred").mkdir(parents=True, exist_ok=True)
    for sid in FRED_IDS:
        path = cache / "fred" / f"{sid}.csv"
        if not path.exists():
            r = requests.get(
                "https://fred.stlouisfed.org/graph/fredgraph.csv",
                params={"id": sid},
                timeout=60,
            )
            r.raise_for_status()
            path.write_text(r.text)


def fred(cache: Path, sid: str) -> pd.Series:
    d = pd.read_csv(cache / "fred" / f"{sid}.csv", na_values=".")
    d.columns = ["date", "v"]
    return pd.Series(
        d["v"].astype(float).to_numpy(), index=pd.to_datetime(d["date"]), name=sid
    ).dropna()


def latest_vintage(directory: Path) -> pd.DataFrame:
    d = pd.read_parquet(max(directory.glob("*.parquet")))
    d.index = pd.to_datetime(d["date"])
    return d.drop(columns="date").sort_index()


def ext(cache: Path, name: str) -> pd.DataFrame | None:
    path = cache / "ext" / name
    return pd.read_csv(path) if path.exists() else None


def next_session(s: pd.Series, cal: pd.DatetimeIndex) -> pd.Series:
    """Re-index observations to the first calendar session strictly after their date."""
    s = s.dropna().sort_index()
    pos = cal.searchsorted(s.index, side="right")
    keep = pos < len(cal)
    out = pd.Series(s.to_numpy()[keep], index=cal[pos[keep]], name=s.name)
    return out[~out.index.duplicated(keep="last")]


def shift_days(s: pd.Series, days: int) -> pd.Series:
    out = s.dropna().copy()
    out.index = out.index + pd.Timedelta(days=days)
    return out


def asof_on(s: pd.Series, dates: pd.DatetimeIndex, max_age: int = 10) -> pd.Series:
    """Last observation at or before each date; NaN when older than `max_age` days."""
    s = s.dropna().sort_index()
    pos = s.index.searchsorted(dates, side="right") - 1
    vals = np.where(pos >= 0, s.to_numpy()[np.clip(pos, 0, None)], np.nan)
    when = np.where(
        pos >= 0, s.index.to_numpy()[np.clip(pos, 0, None)], np.datetime64("NaT", "ns")
    )
    age = (dates.to_numpy() - when) / np.timedelta64(1, "D")
    vals = np.where(age <= max_age, vals, np.nan)
    return pd.Series(vals.astype(float), index=dates, name=s.name)


def change_over(s: pd.Series, days: int, ratio: bool) -> pd.Series:
    """Change of a daily series versus its value `days` calendar days earlier."""
    s = s.dropna().sort_index()
    past = asof_on(s, s.index - pd.Timedelta(days=days), max_age=10)
    past.index = s.index
    return s / past - 1 if ratio else s - past


def pct(s: pd.Series, min_periods: int = MIN_DAILY) -> pd.Series:
    return expanding_percentile(s.dropna(), min_periods=min_periods)


def tercile(p: pd.Series) -> pd.Series:
    """Generic map of a bullish-oriented percentile to exposure 0.4 / 0.7 / 1.0."""
    out = pd.Series(
        np.where(p >= 200 / 3, 1.0, np.where(p >= 100 / 3, 0.7, 0.4)), p.index
    )
    return out.where(p.notna())


def tercile_score(p: pd.Series) -> pd.Series:
    out = pd.Series(
        np.where(p >= 200 / 3, 1.0, np.where(p >= 100 / 3, 0.0, -1.0)), p.index
    )
    return out.where(p.notna())


def band_state(px: pd.Series, n: int = 200, band: float = 0.01) -> pd.Series:
    """1/0 trend state: price vs its n-day SMA with +-band hysteresis, replayed day by day."""
    px = px.dropna()
    sma = px.rolling(n, min_periods=n).mean()
    state, out = np.nan, []
    for p, m in zip(px.to_numpy(), sma.to_numpy()):
        if np.isnan(m):
            out.append(np.nan)
            continue
        if np.isnan(state):
            state = 1.0 if p > m else 0.0
        elif state == 1.0 and p < m * (1 - band):
            state = 0.0
        elif state == 0.0 and p > m * (1 + band):
            state = 1.0
        out.append(state)
    return pd.Series(out, index=px.index)


def month_ends(cal: pd.DatetimeIndex, last_data: pd.Timestamp) -> pd.DatetimeIndex:
    """Last session of each calendar month, up to the last data date; a month whose last
    session is after the data is dropped (its month-end has not happened yet)."""
    cal = cal.sort_values()
    per = cal.to_period("M")
    ends = cal[np.r_[per[1:] != per[:-1], True]]
    return ends[ends <= last_data]


def ols(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    a = np.column_stack([np.ones(len(x)), x])
    beta = np.linalg.lstsq(a, y, rcond=None)[0]
    resid = y - a @ beta
    s2 = resid @ resid / (len(y) - a.shape[1])
    se = np.sqrt(np.diag(s2 * np.linalg.inv(a.T @ a)))
    return beta, beta / se


def spearman_nw(x: pd.Series, y: pd.Series, lag: int) -> tuple[float, float, int]:
    """Spearman IC and a Newey-West t-stat of the mean product of standardized ranks."""
    d = pd.concat([x, y], axis=1).dropna()
    n = len(d)
    if n < 24 or d.iloc[:, 0].nunique() < 2:
        return np.nan, np.nan, n
    r = d.rank()
    z = (r - r.mean()) / r.std(ddof=0)
    p = (z.iloc[:, 0] * z.iloc[:, 1]).to_numpy()
    ic = float(p.mean())
    e = p - ic
    var = e @ e / n
    for k in range(1, lag + 1):
        var += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n
    return ic, ic / math.sqrt(var / n), n


def sharpe(x: pd.Series) -> float:
    x = x.dropna()
    return float(x.mean() / x.std(ddof=1) * math.sqrt(12)) if len(x) > 12 else np.nan


def maxdd(total: pd.Series) -> float:
    w = (1 + total.dropna()).cumprod()
    return float((w / w.cummax() - 1).min()) if len(w) else np.nan


# ---------------------------------------------------------------- A-share local aggregates


def cn_aggregates(cache: Path) -> pd.DataFrame:
    """Daily full-market turnover, limit-up/down shares, below-book share and breadth."""
    path = cache / "cn_daily_aggregates.parquet"
    if path.exists():
        return pd.read_parquet(path)
    con = con_()
    (cache / "duckdb_tmp").mkdir(exist_ok=True)
    con.execute(f"SET temp_directory='{cache / 'duckdb_tmp'}'")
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
        SELECT d.dt,
               sum(d.amount) * 1e3 AS amount_cny,
               sum(CASE WHEN b.circ_mv > 0 THEN d.amount END) * 1e3
                   / (sum(CASE WHEN b.circ_mv > 0 THEN b.circ_mv END) * 1e4) AS turnover,
               sum(CASE WHEN b.circ_mv > 0 THEN b.circ_mv END) * 1e4 AS circ_cny,
               avg(CASE WHEN l.up_limit IS NULL THEN NULL
                        WHEN abs(d.close - l.up_limit) < 0.005 THEN 1.0 ELSE 0.0 END) AS limitup,
               avg(CASE WHEN l.down_limit IS NULL THEN NULL
                        WHEN abs(d.close - l.down_limit) < 0.005 THEN 1.0 ELSE 0.0 END)
                   AS limitdown,
               avg(CASE WHEN b.pb > 0 AND b.pb < 1 THEN 1.0 WHEN b.pb > 0 THEN 0.0 END)
                   AS below_book,
               count(*) AS n_traded
        FROM d
        LEFT JOIN (SELECT ts_code, trade_date, circ_mv, pb
                   FROM {tushare_scan(CN_RAW, "daily_basic")}) b USING (ts_code, trade_date)
        LEFT JOIN (SELECT ts_code, trade_date, up_limit, down_limit
                   FROM {tushare_scan(CN_RAW, "stk_limit")}) l USING (ts_code, trade_date)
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
            SELECT dt, px,
                   avg(px) OVER win AS sma, count(*) OVER win AS n
            FROM x WINDOW win AS (PARTITION BY ts_code ORDER BY dt
                                  ROWS BETWEEN 199 PRECEDING AND CURRENT ROW)
        )
        SELECT dt, avg(CASE WHEN px > sma THEN 1.0 ELSE 0.0 END) AS breadth200,
               count(*) AS n_breadth
        FROM w WHERE n = 200 GROUP BY dt ORDER BY dt
    """).df()
    out = agg.merge(breadth, on="dt", how="left")
    out["dt"] = pd.to_datetime(out["dt"])
    out = out.set_index("dt").sort_index()
    out.to_parquet(path)
    return out


# ---------------------------------------------------------------- HK local index and breadth


def hk_local(cache: Path) -> pd.DataFrame:
    """Daily cap-weighted top-100 total-return index (members fixed at the previous month end,
    weights = previous-day market cap), breadth of the previous month-end top 200, and total
    market cap. Keyed by instrument_id: a reused ticker would chain two companies' prices."""
    path = cache / "hk_daily_local.parquet"
    if path.exists():
        return pd.read_parquet(path)
    con = con_()
    (cache / "duckdb_tmp").mkdir(exist_ok=True)
    con.execute(f"SET temp_directory='{cache / 'duckdb_tmp'}'")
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
    idx = con.execute("""
        WITH r AS (
            SELECT iid, session,
                   adj_close / lag(adj_close) OVER w - 1 AS ret,
                   lag(market_cap) OVER w AS w0
            FROM b WINDOW w AS (PARTITION BY iid ORDER BY session)
        )
        SELECT r.session, sum(r.w0 * r.ret) / sum(r.w0) AS ret_cw100, count(*) AS n_cw
        FROM r JOIN s USING (session)
        JOIN rk ON rk.iid = r.iid AND rk.me = s.prev_me AND rk.rk <= 100
        WHERE r.ret IS NOT NULL AND r.w0 > 0
        GROUP BY r.session ORDER BY r.session
    """).df()
    breadth = con.execute("""
        WITH u AS (SELECT DISTINCT iid FROM rk WHERE rk <= 250),
        w AS (
            SELECT b.iid, b.session, b.adj_close,
                   avg(adj_close) OVER win AS sma, count(*) OVER win AS n
            FROM b JOIN u USING (iid)
            WINDOW win AS (PARTITION BY b.iid ORDER BY b.session
                           ROWS BETWEEN 199 PRECEDING AND CURRENT ROW)
        )
        SELECT w.session, avg(CASE WHEN adj_close > sma THEN 1.0 ELSE 0.0 END) AS breadth200,
               count(*) AS n_breadth
        FROM w JOIN s USING (session)
        JOIN rk ON rk.iid = w.iid AND rk.me = s.prev_me AND rk.rk <= 200
        WHERE n = 200 GROUP BY w.session ORDER BY w.session
    """).df()
    mcap = con.execute(f"""
        SELECT session, sum(market_cap) AS mcap_hkd FROM '{HK_DAILY}'
        WHERE tradable AND market_cap > 0 GROUP BY session
    """).df()
    out = idx.merge(breadth, on="session", how="outer").merge(
        mcap, on="session", how="outer"
    )
    out["session"] = pd.to_datetime(out["session"])
    out = out.set_index("session").sort_index()
    out["tr_cw100"] = (1 + out["ret_cw100"].fillna(0)).cumprod()
    out.to_parquet(path)
    return out


def us_closes(symbols: list[str]) -> pd.DataFrame:
    con = con_()
    names = ",".join(f"'{s}.US'" for s in symbols)
    df = con.execute(
        f"SELECT symbol, session, adj_close FROM '{US_DAILY}' WHERE symbol IN ({names}) "
        "AND NOT coalesce(adj_imprecise, false)"
    ).df()
    wide = df.pivot(index="session", columns="symbol", values="adj_close")
    wide.columns = [c.removesuffix(".US") for c in wide.columns]
    wide.index = pd.to_datetime(wide.index)
    return wide.sort_index()


# ---------------------------------------------------------------- monthly evaluation frame


class Target:
    """A total-return series on its own calendar, with monthly decision / execution dates."""

    def __init__(
        self, name: str, tr: pd.Series, cal: pd.DatetimeIndex, cash: pd.Series
    ):
        tr = tr.dropna().sort_index()
        self.name, self.tr = name, tr
        cal = cal[(cal >= tr.index[0])]
        self.cal = cal
        self.dec = month_ends(cal, tr.index[-1])
        pos = cal.searchsorted(self.dec, side="right")
        ok = pos < len(cal)
        exe = pd.Series(pd.NaT, index=self.dec)
        exe[ok] = cal[pos[ok]]
        tr_exe = asof_on(
            tr, pd.DatetimeIndex(exe.fillna(pd.Timestamp("2100-01-01"))), 0
        )
        tr_exe.index = self.dec
        tr_exe[exe.isna() | (exe > tr.index[-1])] = np.nan
        self.r1 = (
            tr_exe.shift(-1) / tr_exe - 1
        )  # held from execution after D to the next one
        self.r3 = tr_exe.shift(-3) / tr_exe - 1
        self.cash = asof_on(cash, self.dec, max_age=40) / 100 / 12
        self.tr_dec = asof_on(tr, self.dec, 5)

    def trend_10m_gap(self) -> pd.Series:
        return self.tr_dec / self.tr_dec.rolling(10).mean() - 1


def backtest(t: Target, expo: pd.Series, start: str | None = None) -> dict:
    d = pd.concat(
        [expo.reindex(t.dec).rename("e"), t.r1.rename("r"), t.cash.rename("c")], axis=1
    )
    d["c"] = d["c"].fillna(0.0)
    d = d.dropna(subset=["e", "r"])
    if start:
        d = d.loc[start:]
    if len(d) < 24:
        return {}
    turn = d["e"].diff().abs().fillna(d["e"].iloc[0])
    ex = d["e"] * (d["r"] - d["c"]) - COST * turn
    bh = d["r"] - d["c"]
    total = ex + d["c"]
    return {
        "from": d.index[0].strftime("%Y-%m"),
        "months": len(d),
        "sharpe": sharpe(ex),
        "sharpe_bh": sharpe(bh),
        "ann_ret_%": 100 * ((1 + total).prod() ** (12 / len(d)) - 1),
        "ann_ret_bh_%": 100 * ((1 + d["r"]).prod() ** (12 / len(d)) - 1),
        "maxdd": maxdd(total),
        "maxdd_bh": maxdd(d["r"]),
        "avg_expo": d["e"].mean(),
        "turn/yr": 12 * turn.iloc[1:].mean(),
        "alpha_t": _alpha_t(bh, ex) if d["e"].nunique() > 1 else np.nan,
    }


def _alpha_t(bh: pd.Series, ex: pd.Series) -> float:
    _, tstat = ols(bh.to_numpy()[:, None], ex.to_numpy())
    return float(tstat[0])


def evaluate(
    targets: dict[str, Target],
    rules: dict[str, dict[str, pd.Series]],
    ic_signals: dict[str, dict[str, pd.Series]],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """rules[rule][target] = monthly exposure; ic_signals[signal][target] = monthly signal."""
    ic_rows, bt_rows, sub_rows = [], [], []
    for sig, per_t in ic_signals.items():
        for tn, x in per_t.items():
            t = targets[tn]
            x = x.reindex(t.dec)
            ic1, t1, n1 = spearman_nw(x, t.r1, lag=1)
            ic3, t3, _n3 = spearman_nw(x, t.r3, lag=3)
            row = {
                "signal": sig,
                "target": tn,
                "n": n1,
                "IC1": ic1,
                "t1": t1,
                "IC3": ic3,
                "t3": t3,
            }
            for label, a, b in SUBPERIODS:
                ic, ts, n = spearman_nw(x.loc[a:b], t.r1.loc[a:b], lag=1)
                row[f"IC1_{label[:4]}"] = ic if n >= 24 else np.nan
                row[f"t_{label[:4]}"] = ts if n >= 24 else np.nan
            ic_rows.append(row)
    for rule, per_t in rules.items():
        for tn, e in per_t.items():
            t = targets[tn]
            res = backtest(t, e)
            if not res:
                continue
            bt_rows.append({"rule": rule, "target": tn, **res})
            for label, a, b in SUBPERIODS:
                ee = e.reindex(t.dec).loc[a:b]
                if ee.notna().sum() < 24:
                    continue
                sub = backtest(t, ee.dropna())
                if sub:
                    sub_rows.append(
                        {
                            "rule": rule,
                            "target": tn,
                            "period": label,
                            "months": sub["months"],
                            "sharpe": sub["sharpe"],
                            "sharpe_bh": sub["sharpe_bh"],
                            "maxdd": sub["maxdd"],
                            "maxdd_bh": sub["maxdd_bh"],
                            "avg_expo": sub["avg_expo"],
                        }
                    )
    return pd.DataFrame(ic_rows), pd.DataFrame(bt_rows), pd.DataFrame(sub_rows)


# ---------------------------------------------------------------- A-share signals


def cn_daily_signals(cache: Path, cal: pd.DatetimeIndex) -> pd.DataFrame:
    """Daily A-share market-wide and CSI 300 signals on the CN calendar (as known at close)."""
    agg = cn_aggregates(cache)
    y = latest_vintage(YIELDS)
    cn10 = next_session(y["cn10y"], cal)
    us10 = shift_days(fred(cache, "DGS10"), 1)
    out = pd.DataFrame(index=cal[cal >= "2005-01-01"])
    pe = next_session(latest_vintage(CSINDEX / "000300")["pe"], cal)
    days = out.index
    pe_d = asof_on(pe, days, 10)
    cn10_d = asof_on(cn10, days, 10)
    us10_d = asof_on(us10, days, 10)
    out["ey"] = 100 / pe_d
    out["erp_dom"] = out["ey"] - cn10_d
    out["erp_for"] = out["ey"] - us10_d
    out["ey_pct"] = pct(out["ey"])
    out["erp_dom_pct"] = pct(out["erp_dom"])
    out["erp_for_pct"] = pct(out["erp_for"])
    a = agg.reindex(days)
    out["amount_tn"] = a["amount_cny"] / 1e12
    out["turnover"] = a["turnover"]
    for c in ("turnover", "limitup", "limitdown"):
        out[f"{c}20"] = a[c].rolling(20, min_periods=15).mean()
    out["breadth200"] = a["breadth200"]
    out["below_book"] = a["below_book"]
    out["turnover_pct_inv"] = pct(-out["turnover20"])
    out["turnover_pct"] = 100 - out["turnover_pct_inv"]
    out["limitup_pct_inv"] = pct(-out["limitup20"])
    out["limitdown_pct"] = pct(out["limitdown20"])
    out["breadth_pct"] = pct(out["breadth200"])
    out["below_book_pct"] = pct(out["below_book"])
    sh, sz = ext(cache, "margin_sh.csv"), ext(cache, "margin_sz.csv")
    if sh is not None and sz is not None:

        def side(df: pd.DataFrame, col: str) -> pd.Series:
            return pd.Series(
                df[col].astype(float).to_numpy(), index=pd.to_datetime(df["日期"])
            )

        bal = pd.concat([side(sh, "融资余额"), side(sz, "融资余额")], axis=1, sort=True)
        buy = pd.concat(
            [side(sh, "融资买入额"), side(sz, "融资买入额")], axis=1, sort=True
        )
        # Both exchanges must report the day. Each print is divided by the float cap and
        # turnover of its own date, then used from the next session (published next morning).
        # (Dividing by the previous session's cap mismatched dates whenever a print was
        # missing, including every session after the series ends on 2026-11-05.)
        bal = bal.dropna().sum(axis=1)
        buy = buy.dropna().sum(axis=1)
        ratio = next_session(bal / agg["circ_cny"].reindex(bal.index), cal)
        share = next_session(buy / agg["amount_cny"].reindex(buy.index), cal)
        out["margin_ratio"] = asof_on(ratio, days, 5)
        fin_share = asof_on(share, days, 5)
        out["fin_share20"] = fin_share.rolling(20, min_periods=15).mean()
        out["margin_pct_inv"] = pct(-out["margin_ratio"])
        out["fin_share_pct_inv"] = pct(-out["fin_share20"])
    return out


def index_valuation(
    name: str, pe: pd.Series, close: pd.Series, cal: pd.DatetimeIndex, cache: Path
) -> pd.DataFrame:
    """Daily valuation percentiles for one index plus the existing csi300_valuation@2 weight."""
    y = latest_vintage(YIELDS)
    days = cal[cal >= "2005-01-01"]
    pe_d = asof_on(next_session(pe, cal), days, 10)
    cn10 = asof_on(next_session(y["cn10y"], cal), days, 10)
    us10 = asof_on(shift_days(fred(cache, "DGS10"), 1), days, 10)
    out = pd.DataFrame(index=days)
    ey = 100 / pe_d.where(pe_d > 0)
    out["ey_pct"] = pct(ey)
    out["erp_dom"] = ey - cn10
    out["erp_dom_pct"] = pct(out["erp_dom"])
    out["erp_for_pct"] = pct(ey - us10)
    # Existing rule exactly as the library defines it (2-year minimum, earnings check).
    params = CSI_DIVIDEND if name == "H00922" else CSI300_V2
    p2 = expanding_percentile(out["erp_dom"].dropna(), min_periods=params.min_history)
    close_d = asof_on(close, days, 10)
    eps_ratio = ratio_to_rolling_max(eps_from_pe(close_d, pe_d).dropna())
    w = []
    for d in p2.index:
        p = p2.loc[d]
        if np.isnan(p):
            w.append(np.nan)
            continue
        r = eps_ratio.get(d, np.nan)
        w.append(
            target_weight(float(p), None if np.isnan(r) else float(r), params)[0] / 100
        )
    out["v2_weight"] = pd.Series(w, index=p2.index).reindex(days)
    return out


def legu_monthly_erp(
    cache: Path, dec: pd.DatetimeIndex, cal: pd.DatetimeIndex
) -> pd.Series:
    """Long-history CSI 300 ERP percentile from legulegu month-end TTM PE (2005-04 on)."""
    lg = ext(cache, "lg_pe_csi300.csv")
    if lg is None:
        return pd.Series(np.nan, index=dec)
    pe = pd.Series(
        lg["滚动市盈率"].astype(float).to_numpy(), index=pd.to_datetime(lg["日期"])
    )
    cn10 = next_session(latest_vintage(YIELDS)["cn10y"], cal)
    pe_m = asof_on(pe, dec, 5)
    erp = 100 / pe_m - asof_on(cn10, dec, 10)
    return expanding_percentile(erp.dropna(), min_periods=MIN_MONTHLY).reindex(dec)


# ---------------------------------------------------------------- HK signals


def hk_daily_signals(cache: Path, hk: pd.DataFrame, spy: pd.Series) -> pd.DataFrame:
    days = hk.index
    out = pd.DataFrame(index=days)
    y = latest_vintage(YIELDS)
    cn10 = next_session(y["cn10y"], days)
    us10 = shift_days(fred(cache, "DGS10"), 1)
    vix = fred(cache, "VIXCLS")
    usd = shift_days(fred(cache, "DTWEXBGS"), 7)
    out["vix"] = asof_on(vix, days, 5)
    out["usd_chg6"] = asof_on(change_over(usd, 182, ratio=True), days, 10)
    out["usd_pct_inv"] = pct(-out["usd_chg6"])
    spread = (asof_on(cn10, days, 10) - asof_on(us10, days, 10)).dropna()
    out["spread"] = spread
    out["spread_chg6"] = change_over(spread, 182, ratio=False).reindex(days)
    out["spread_pct"] = pct(out["spread_chg6"])
    out["breadth200"] = hk["breadth200"]
    out["breadth_pct"] = pct(out["breadth200"])
    spy_gap = (
        spy / spy.rolling(210, min_periods=200).mean() - 1
    )  # daily stand-in, labels only
    out["spy_gap"] = asof_on(spy_gap, days, 5)
    gxl = ext(cache, "hsi_gxl.csv")
    if gxl is not None:
        dy = pd.Series(
            gxl["股息率"].astype(float).to_numpy(), index=pd.to_datetime(gxl["日期"])
        )
        dy = dy[dy > 0]
        # Month-end value used only from the end of the following month (one-month lag).
        # Normalise to the month end first: leap-year February rows are dated the 28th, and
        # 28 Feb + MonthEnd(1) is 29 Feb (no lag) rather than 31 Mar.
        dy.index = dy.index + pd.offsets.MonthEnd(0) + pd.offsets.MonthEnd(1)
        full = pd.date_range("2002-01-01", days[-1], freq="B")
        erp = (
            asof_on(dy, full, 40)
            - 0.7 * asof_on(us10, full, 10)
            - 0.3 * asof_on(next_session(y["cn10y"], full), full, 10)
        )
        erp_pct = pct(erp)
        out["hk_dy"] = asof_on(dy, days, 40)
        out["hk_erp"] = asof_on(erp, days, 5)
        out["hk_erp_pct"] = asof_on(erp_pct, days, 5)
    sb = ext(cache, "southbound.csv")
    if sb is not None:
        net = pd.Series(
            sb["当日成交净买额"].astype(float).to_numpy() * 1e8,
            index=pd.to_datetime(sb["日期"]),
        )
        net = net.groupby(level=0).last()
        net20 = net.rolling(20, min_periods=15).sum()
        ratio = net20 / asof_on(hk["mcap_hkd"].dropna(), net20.index, 5)
        out["sb_ratio"] = asof_on(ratio, days, 5)
        out["sb_pct"] = asof_on(pct(ratio), days, 5)
    hb = ext(cache, "hibor_3m.csv")
    if hb is not None:
        hib = shift_days(
            pd.Series(
                hb["利率"].astype(float).to_numpy(), index=pd.to_datetime(hb["报告日"])
            ),
            1,
        )
        out["hibor"] = asof_on(hib, days, 10)
        out["hibor_chg3"] = asof_on(change_over(hib, 91, ratio=False), days, 10)
        out["hibor_pct_inv"] = asof_on(
            pct(-change_over(hib, 91, ratio=False)), days, 10
        )
    return out


# ---------------------------------------------------------------- main


def fmt(df: pd.DataFrame, nd: int = 2) -> str:
    return df.round(nd).to_string(index=False)


def main() -> None:
    cache = Path(sys.argv[1])
    fetch_fred(cache)
    missing = [k for k in AKSHARE_CALLS if not (cache / "ext" / k).exists()]
    if missing:
        print("Missing external files (signals using them are skipped):", missing)

    # ---- calendars and targets
    cn_cal_tushare = pit.sessions("cn")
    h300 = latest_vintage(CSINDEX / "H00300")
    cn_cal = (
        pd.DatetimeIndex(
            h300.index[h300.index < cn_cal_tushare[0]].append(cn_cal_tushare)
        )
        .unique()
        .sort_values()
    )
    cn_cal = cn_cal[cn_cal <= pd.Timestamp.today().normalize()]
    y = latest_vintage(YIELDS)
    cn_cash = y["cn2y"].dropna()
    trs = {
        "H00300": h300["close"],
        "H00922": latest_vintage(CSINDEX / "H00922")["close"],
    }
    for code in ("H00905", "H00852"):
        df = ext(cache, f"csi_{code}.csv")
        if df is not None:
            s = pd.Series(
                df["收盘"].astype(float).to_numpy(), index=pd.to_datetime(df["日期"])
            )
            trs[code] = s[s.index >= "2005-01-04"]
    cn_t = {k: Target(k, v, cn_cal, cn_cash) for k, v in trs.items()}

    # ---- A-share signals
    sig = cn_daily_signals(cache, cn_cal)
    pes = {
        "H00300": (
            latest_vintage(CSINDEX / "000300")["pe"],
            latest_vintage(CSINDEX / "000300")["close"],
        ),
        "H00922": (
            latest_vintage(CSINDEX / "000922")["pe"],
            latest_vintage(CSINDEX / "000922")["close"],
        ),
    }
    for code, price in (("H00905", "000905"), ("H00852", "000852")):
        df = ext(cache, f"csi_{price}.csv")
        if df is not None and code in cn_t:
            ix = pd.to_datetime(df["日期"])
            pes[code] = (
                pd.Series(df["滚动市盈率"].astype(float).to_numpy(), index=ix).dropna(),
                pd.Series(df["收盘"].astype(float).to_numpy(), index=ix),
            )
    vals = {k: index_valuation(k, pe, px, cn_cal, cache) for k, (pe, px) in pes.items()}

    cn_rules: dict[str, dict[str, pd.Series]] = {}
    cn_ic: dict[str, dict[str, pd.Series]] = {}

    def add(
        rule: str, sigcol: str | None, per_target: dict[str, pd.Series], ic: dict
    ) -> None:
        cn_rules[rule] = per_target
        if sigcol:
            cn_ic[sigcol] = ic

    def m(s: pd.Series, t: Target, age: int = 5) -> pd.Series:
        return asof_on(s, t.dec, age)

    # Valuation (each index's own PE)
    for key, col in (
        ("A1 cn_val_ey", "ey_pct"),
        ("A2 cn_val_erp_dom", "erp_dom_pct"),
        ("A3 cn_val_erp_for", "erp_for_pct"),
    ):
        per, ic = {}, {}
        for k, t in cn_t.items():
            if k in vals:
                p = m(vals[k][col], t)
                per[k], ic[k] = tercile(p), p
        add(key, col, per, ic)
    t300 = cn_t["H00300"]
    legu = legu_monthly_erp(cache, t300.dec, cn_cal)
    add(
        "A2L cn_val_erp_dom (legu, long)",
        "erp_dom_pct_legu",
        {"H00300": tercile(legu)},
        {"H00300": legu},
    )
    add(
        "A4 csi300_valuation@2 (existing)",
        None,
        {k: m(vals[k]["v2_weight"], t) for k, t in cn_t.items() if k in vals},
        {},
    )
    # Trend
    add(
        "A5 cn_trend_10m",
        "trend_10m_gap",
        {
            k: (t.trend_10m_gap() > 0).astype(float).where(t.trend_10m_gap().notna())
            for k, t in cn_t.items()
        },
        {k: t.trend_10m_gap() for k, t in cn_t.items()},
    )
    st200 = {k: band_state(v) for k, v in trs.items()}
    add(
        "A6 cn_trend_200d",
        "trend_200d_gap",
        {k: m(st200[k], t) for k, t in cn_t.items()},
        {k: m(trs[k] / trs[k].rolling(200).mean() - 1, t) for k, t in cn_t.items()},
    )
    # Market-wide crowding, breadth, leverage
    for key, col in (
        ("A7 cn_turnover", "turnover_pct_inv"),
        ("A8 cn_limitup", "limitup_pct_inv"),
        ("A9 cn_limitdown", "limitdown_pct"),
        ("A10 cn_breadth200", "breadth_pct"),
        ("A11 cn_below_book", "below_book_pct"),
        ("A12 cn_margin_level", "margin_pct_inv"),
        ("A13 cn_margin_flow", "fin_share_pct_inv"),
    ):
        if col not in sig:
            continue
        p = {k: m(sig[col], t) for k, t in cn_t.items()}
        add(key, col, {k: tercile(v) for k, v in p.items()}, p)
    # Guosheng-style scorecard: odds, trend, crowding, equal weights, fixed rules
    per_sc, per_o, per_t, per_c = {}, {}, {}, {}
    for k, t in cn_t.items():
        if k not in vals:
            continue
        odds = tercile_score(m(vals[k]["erp_dom_pct"], t))
        gap = t.trend_10m_gap()
        trend = pd.Series(np.where(gap > 0, 1.0, -1.0), gap.index).where(gap.notna())
        tp = m(sig["turnover_pct"], t)
        crowd = pd.Series(
            np.where(tp >= 80, -1.0, np.where(tp <= 20, 1.0, 0.0)), tp.index
        )
        crowd = crowd.where(tp.notna())
        score = pd.concat([odds, trend, crowd], axis=1).mean(axis=1, skipna=False)
        per_sc[k] = 0.5 + 0.5 * score
        per_o[k], per_t[k], per_c[k] = (
            0.5 + 0.5 * odds,
            0.5 + 0.5 * trend,
            0.5 + 0.5 * crowd,
        )
    add("A14 cn_scorecard_gs", "scorecard_expo", per_sc, dict(per_sc))
    add("A15 odds alone", None, per_o, {})
    add("A16 trend alone", None, per_t, {})
    add("A17 crowding alone", None, per_c, {})
    add("BH", None, {k: pd.Series(1.0, index=t.dec) for k, t in cn_t.items()}, {})

    ic_cn, bt_cn, sub_cn = evaluate(cn_t, cn_rules, cn_ic)

    # ---- HK
    hk = hk_local(cache)
    us = us_closes(["EWH", "SPY"])
    hk_cal = hk.index
    hib = ext(cache, "hibor_3m.csv")
    hk_cash = (
        pd.Series(
            hib["利率"].astype(float).to_numpy(), index=pd.to_datetime(hib["报告日"])
        )
        if hib is not None
        else pd.Series(0.0, index=hk_cal)
    )
    us_cash = fred(cache, "DGS3MO")
    hk_t = {
        "HKCW100": Target("HKCW100", hk["tr_cw100"], hk_cal, hk_cash),
        "EWH": Target("EWH", us["EWH"], us.index, us_cash),
    }
    hs = hk_daily_signals(cache, hk, us["SPY"])
    spy_m = {k: asof_on(us["SPY"], t.dec, 5) for k, t in hk_t.items()}
    hk_rules: dict[str, dict[str, pd.Series]] = {}
    hk_ic: dict[str, dict[str, pd.Series]] = {}
    hk_trs = {"HKCW100": hk["tr_cw100"], "EWH": us["EWH"]}
    hk_rules["H1 hk_trend_10m"] = {
        k: (t.trend_10m_gap() > 0).astype(float).where(t.trend_10m_gap().notna())
        for k, t in hk_t.items()
    }
    hk_ic["trend_10m_gap"] = {k: t.trend_10m_gap() for k, t in hk_t.items()}
    hk_rules["H2 hk_trend_200d"] = {
        k: asof_on(band_state(hk_trs[k]), t.dec, 5) for k, t in hk_t.items()
    }
    hk_ic["trend_200d_gap"] = {
        k: asof_on(hk_trs[k] / hk_trs[k].rolling(200).mean() - 1, t.dec, 5)
        for k, t in hk_t.items()
    }
    vix_m = {k: asof_on(hs["vix"], t.dec, 7) for k, t in hk_t.items()}
    hk_rules["H3 hk_us_stress"] = {
        k: pd.Series(np.where(v >= 25, 0.5, 1.0), v.index).where(v.notna())
        for k, v in vix_m.items()
    }
    hk_ic["neg_vix"] = {k: -v for k, v in vix_m.items()}
    for key, col in (
        ("H4 hk_usd", "usd_pct_inv"),
        ("H5 hk_cnus_spread", "spread_pct"),
        ("H6 hk_val_erp", "hk_erp_pct"),
        ("H7 hk_southbound", "sb_pct"),
        ("H8 hk_hibor", "hibor_pct_inv"),
        ("H9 hk_breadth200", "breadth_pct"),
    ):
        if col not in hs:
            continue
        p = {k: asof_on(hs[col], t.dec, 7) for k, t in hk_t.items()}
        hk_rules[key] = {k: tercile(v) for k, v in p.items()}
        hk_ic[col] = p
    per_sc, per_cand = {}, {}
    for k, t in hk_t.items():
        gap = t.trend_10m_gap()
        trend = pd.Series(np.where(gap > 0, 1.0, -1.0), gap.index).where(gap.notna())
        stress = pd.Series(np.where(vix_m[k] >= 25, -1.0, 0.0), t.dec).where(
            vix_m[k].notna()
        )
        if "hk_erp_pct" in hs:
            vp = asof_on(hs["hk_erp_pct"], t.dec, 7)
            odds = tercile_score(vp)
            score = pd.concat([odds, trend, stress], axis=1).mean(axis=1, skipna=False)
            per_sc[k] = 0.5 + 0.5 * score
            base = tercile(vp)
            if "sb_pct" in hs:
                sbp = asof_on(hs["sb_pct"], t.dec, 7)
                base = base * pd.Series(np.where(sbp < 20, 0.8, 1.0), t.dec).where(
                    sbp.notna()
                )
            spy_gap = spy_m[k] / spy_m[k].rolling(10).mean() - 1
            capped = (vix_m[k] >= 25) & (spy_gap < 0)
            per_cand[k] = base.where(~capped, np.minimum(base, 0.6))
    if per_sc:
        hk_rules["H10 hk_scorecard"] = per_sc
        hk_ic["hk_scorecard_expo"] = dict(per_sc)
        hk_rules["H11 hk_exposure@1 candidate"] = per_cand
    hk_rules["BH"] = {k: pd.Series(1.0, index=t.dec) for k, t in hk_t.items()}
    ic_hk, bt_hk, sub_hk = evaluate(hk_t, hk_rules, hk_ic)

    n_rules = len([r for r in cn_rules if r != "BH"]) + len(
        [r for r in hk_rules if r != "BH"]
    )
    print(f"Rule variants (excluding buy-and-hold): {n_rules}")
    print(f"Rule x target backtests: {len(bt_cn) + len(bt_hk) - len(cn_t) - len(hk_t)}")
    print(f"IC tests (signal x target x 2 horizons): {2 * (len(ic_cn) + len(ic_hk))}")
    ic_all = pd.concat([ic_cn, ic_hk])
    hits = int((ic_all["t1"].abs() > 2).sum() + (ic_all["t3"].abs() > 2).sum())
    print(
        f"  |t|>2 in {hits} of {2 * len(ic_all)} full-sample IC tests "
        f"(about {0.05 * 2 * len(ic_all):.0f} expected by chance if all were noise; "
        "the 3M tests overlap the 1M tests, so they are not independent)"
    )

    print("\n=== Data coverage (first non-missing daily value) ===")
    cov = {c: sig[c].first_valid_index() for c in sig.columns}
    cov.update({f"hk.{c}": hs[c].first_valid_index() for c in hs.columns})
    cov.update(
        {
            f"val.{k}.erp_dom_pct": v["erp_dom_pct"].first_valid_index()
            for k, v in vals.items()
        }
    )
    print(
        pd.Series(
            {k: (v.date() if v is not None else None) for k, v in cov.items()}
        ).to_string()
    )
    for k, t in {**cn_t, **hk_t}.items():
        print(
            f"target {k}: decisions {t.dec[0].date()} .. {t.dec[-1].date()}, "
            f"last 1M return known for {t.r1.last_valid_index().date()}"
        )

    print("\n=== A-share IC (Spearman, NW t; 1M lag 1, 3M lag 3) ===")
    print(fmt(ic_cn))
    print(
        "\n=== A-share rule backtests (net of 10bp one-way; excess over CGB 2Y cash) ==="
    )
    print(fmt(bt_cn))
    print("\n=== A-share subperiods ===")
    print(fmt(sub_cn))
    print("\n=== HK IC ===")
    print(fmt(ic_hk))
    print(
        "\n=== HK rule backtests (cash: 3M HIBOR for HKCW100, US 3M bill for EWH) ==="
    )
    print(fmt(bt_hk))
    print("\n=== HK subperiods ===")
    print(fmt(sub_hk))

    print("\n=== Sanity checks ===")
    hsi = ext(cache, "hsi_sina.csv")
    mret = pd.DataFrame(
        {
            "HKCW100": hk["tr_cw100"].resample("ME").last(),
            "EWH": us["EWH"].resample("ME").last(),
        }
    )
    if hsi is not None:
        h = pd.Series(
            hsi["close"].astype(float).to_numpy(), index=pd.to_datetime(hsi["date"])
        )
        mret["HSI_price"] = h.resample("ME").last()
    mret = mret.pct_change().loc["2013-09-30":"2026-10-31"].dropna()
    print("monthly return correlation 2013-09..2026-10:")
    print(mret.corr().round(3).to_string())
    print(
        "annualized return %:",
        (100 * ((1 + mret).prod() ** (12 / len(mret)) - 1)).round(2).to_dict(),
    )
    agg = cn_aggregates(cache)
    print("A-share breadth / amount on episode dates:")
    print(
        agg.loc[
            agg.index.isin(pd.to_datetime(EPISODES)),
            ["amount_cny", "breadth200", "n_breadth", "n_traded"],
        ].to_string()
    )
    for name in ("hsahp_sina.csv", "new_accounts.csv"):
        df = ext(cache, name)
        if df is not None:
            col = df.columns[0]
            print(
                f"{name}: {len(df)} rows, {df[col].iloc[0]} .. {df[col].iloc[-1]} (label only)"
            )

    # ---- episodes and current state (daily readings)
    def daily_scorecard_cn(day: pd.Timestamp) -> float:
        v = vals["H00300"].loc[:day].iloc[-1]
        odds = tercile_score(pd.Series([v["erp_dom_pct"]])).iloc[0]
        tr = trs["H00300"].loc[:day]
        me = asof_on(tr, t300.dec[t300.dec < day], 5).iloc[-9:]
        gap = tr.iloc[-1] / np.mean(np.r_[me.to_numpy(), tr.iloc[-1]]) - 1
        tp = sig["turnover_pct"].loc[:day].dropna()
        if tp.empty or np.isnan(odds):
            return np.nan
        tp = tp.iloc[-1]
        crowd = -1.0 if tp >= 80 else (1.0 if tp <= 20 else 0.0)
        return 0.5 + 0.5 * np.mean([odds, 1.0 if gap > 0 else -1.0, crowd])

    cn_cols = [
        "amount_tn",
        "turnover20",
        "turnover_pct",
        "limitup20",
        "limitdown20",
        "breadth200",
        "below_book",
        "margin_ratio",
        "fin_share20",
    ]
    cn_cols = [c for c in cn_cols if c in sig]
    rows = []
    last_cn = sig["turnover"].last_valid_index()
    for day in [pd.Timestamp(d) for d in EPISODES] + [last_cn]:
        s = sig.loc[:day].ffill().iloc[-1]
        v3 = vals["H00300"].loc[:day].ffill().iloc[-1]
        vd = vals["H00922"].loc[:day].ffill().iloc[-1]
        tr = trs["H00300"].loc[:day]
        rows.append(
            {
                "date": day.date(),
                "csi300_erp_pct": v3["erp_dom_pct"],
                "erp_for_pct": v3["erp_for_pct"],
                "ey_pct": v3["ey_pct"],
                "v2_weight": v3["v2_weight"],
                "div_erp_pct": vd["erp_dom_pct"],
                "gap200": tr.iloc[-1] / tr.iloc[-200:].mean() - 1,
                "state200": st200["H00300"].loc[:day].iloc[-1],
                **{c: s[c] for c in cn_cols},
                "scorecard": daily_scorecard_cn(day),
            }
        )
    ep_cn = pd.DataFrame(rows)
    print("\n=== A-share episode readings (daily, as known at the close) ===")
    print(fmt(ep_cn, 3))
    print(
        "breadth / below-book percentiles on those dates:",
        {
            str(pd.Timestamp(d).date()): (
                round(float(sig["breadth_pct"].loc[:d].dropna().iloc[-1]), 1)
                if sig["breadth_pct"].loc[:d].notna().any()
                else None,
                round(float(sig["below_book_pct"].loc[:d].dropna().iloc[-1]), 1)
                if sig["below_book_pct"].loc[:d].notna().any()
                else None,
            )
            for d in EPISODES + [str(last_cn.date())]
        },
    )
    # Alert definitions proposed AFTER seeing the data above: descriptive only, not tested.
    overheat = (sig["turnover_pct"] >= 95) & (
        (sig["limitup20"] >= 0.05) | (sig.get("fin_share20", 0) >= 0.10)
    )
    washout = (sig["breadth200"] <= 0.15) & (sig["below_book_pct"] >= 90)
    for name, flag in (("overheat", overheat), ("washout", washout)):
        months = sorted({d.strftime("%Y-%m") for d in flag[flag].index})
        print(
            f"proposed alert {name}: fired on {int(flag.sum())} days in months {months}"
        )

    hk_cols = [
        c
        for c in (
            "vix",
            "usd_chg6",
            "usd_pct_inv",
            "spread",
            "spread_chg6",
            "hk_dy",
            "hk_erp",
            "hk_erp_pct",
            "sb_ratio",
            "sb_pct",
            "hibor",
            "hibor_chg3",
            "breadth200",
        )
        if c in hs
    ]
    rows = []
    last_hk = hk.index[-1]
    st_hk = band_state(hk["tr_cw100"])
    for day in [pd.Timestamp(d) for d in EPISODES] + [last_hk]:
        s = hs.loc[:day].ffill().iloc[-1]
        tr = hk["tr_cw100"].loc[:day]
        rows.append(
            {
                "date": day.date(),
                "gap200": tr.iloc[-1] / tr.iloc[-200:].mean() - 1,
                "state200": st_hk.loc[:day].iloc[-1],
                **{c: s[c] for c in hk_cols},
            }
        )
    ep_hk = pd.DataFrame(rows)
    print("\n=== HK episode readings ===")
    print(fmt(ep_hk, 3))

    # ---- current state
    print("\n================ CURRENT STATE ================")
    s = sig.loc[:last_cn].ffill().iloc[-1]
    v3 = vals["H00300"].loc[:last_cn].ffill().iloc[-1]
    vd = vals["H00922"].loc[:last_cn].ffill().iloc[-1]
    tr = trs["H00300"]
    t300_gap = (
        tr.iloc[-1]
        / np.mean(np.r_[t300.tr_dec.dropna().iloc[-9:].to_numpy(), tr.iloc[-1]])
        - 1
    )
    print(
        f"A-shares (market tables through {last_cn.date()}, CSI PE through "
        f"{latest_vintage(CSINDEX / '000300')['pe'].last_valid_index().date()})"
    )
    print(
        f"  valuation: CSI 300 ERP (vs CGB 10Y) percentile {v3['erp_dom_pct']:.0f}, "
        f"vs UST 10Y {v3['erp_for_pct']:.0f}, earnings-yield-only {v3['ey_pct']:.0f}; "
        f"CSI Dividend ERP percentile {vd['erp_dom_pct']:.0f}"
    )
    print(f"  existing csi300_valuation@2 weight: {100 * v3['v2_weight']:.0f}%")
    print(
        f"  trend: CSI 300 TR {100 * t300_gap:+.1f}% vs 10-month SMA, "
        f"{100 * (tr.iloc[-1] / tr.iloc[-200:].mean() - 1):+.1f}% vs 200d SMA, "
        f"200d band state {int(st200['H00300'].iloc[-1])}"
    )
    print(
        f"  turnover/crowding: turnover {100 * s['turnover20']:.2f}%/day (20d), percentile "
        f"{s['turnover_pct']:.0f}; daily amount {s['amount_tn']:.2f} tn CNY; "
        f"limit-up {100 * s['limitup20']:.2f}%, limit-down {100 * s['limitdown20']:.2f}%"
    )
    if "margin_ratio" in sig:
        sh_dates = pd.to_datetime(ext(cache, "margin_sh.csv")["日期"])
        sz_dates = pd.to_datetime(ext(cache, "margin_sz.csv")["日期"])
        mr = min(sh_dates.max(), sz_dates.max())
        # First session that uses the last print (later sessions repeat it while stale).
        m_at = sig.index[sig.index > mr][0]
        print(
            f"  leverage (margin data through {mr.date()}, read on {m_at.date()}): "
            f"margin/float cap {100 * sig.loc[m_at, 'margin_ratio']:.2f}%, "
            f"financing-buy share {100 * sig.loc[m_at, 'fin_share20']:.1f}%"
        )
    print(
        f"  breadth: {100 * s['breadth200']:.0f}% of A-shares above their 200d SMA "
        f"(percentile {s['breadth_pct']:.0f}); below book {100 * s['below_book']:.1f}% "
        f"(percentile {s['below_book_pct']:.0f})"
    )
    print(f"  guosheng-style scorecard exposure: {daily_scorecard_cn(last_cn):.2f}")

    def terc(p: float) -> float:
        return 1.0 if p >= 200 / 3 else 0.7 if p >= 100 / 3 else 0.4

    print(
        f"  tercile exposures: domestic ERP (A2) {terc(v3['erp_dom_pct']):.1f}, "
        f"foreign ERP (A3) {terc(v3['erp_for_pct']):.1f}"
    )
    # A3 had the highest full-sample IC and timing-alpha t on both main targets (2014-2026);
    # it is still exploratory and conflicts with the domestic ERP reading.
    print(
        f"  suggested exposure (best-supported simple rule, A3 cn_val_erp_for): "
        f"{terc(v3['erp_for_pct']):.1f}"
    )
    s = hs.ffill().iloc[-1]
    gap_hk = hk["tr_cw100"].iloc[-1] / hk["tr_cw100"].iloc[-200:].mean() - 1
    me_hk = hk_t["HKCW100"].tr_dec.dropna().iloc[-9:].to_numpy()
    gap10 = hk["tr_cw100"].iloc[-1] / np.mean(np.r_[me_hk, hk["tr_cw100"].iloc[-1]]) - 1
    print(f"Hong Kong (local data through {last_hk.date()})")
    if "hk_erp_pct" in hs:
        print(
            f"  valuation: HSI dividend yield {s['hk_dy']:.2f}% (last month), ERP "
            f"{s['hk_erp']:.2f}pp, percentile {s['hk_erp_pct']:.0f}"
        )
    print(
        f"  trend: HKCW100 {100 * gap10:+.1f}% vs 10-month SMA, {100 * gap_hk:+.1f}% vs "
        f"200d SMA, 200d band state {int(st_hk.iloc[-1])}"
    )
    print(
        f"  US stress: VIX {s['vix']:.1f}; broad dollar 6m {100 * s['usd_chg6']:+.1f}%; "
        f"CN-US 10Y spread {s['spread']:.2f}pp ({s['spread_chg6']:+.2f} over 6m)"
    )
    if "sb_pct" in hs:
        print(
            f"  flows: southbound 20d net buy / HK cap {100 * s['sb_ratio']:.2f}%, "
            f"percentile {s['sb_pct']:.0f}"
        )
    if "hibor" in hs:
        print(f"  HIBOR 3M {s['hibor']:.2f}% ({s['hibor_chg3']:+.2f} over 3m)")
    print(
        f"  breadth: {100 * s['breadth200']:.0f}% of the top 200 above their 200d SMA"
    )
    if "hk_erp_pct" in hs:
        p = s["hk_erp_pct"]
        base = 1.0 if p >= 200 / 3 else 0.7 if p >= 100 / 3 else 0.4
        print(
            f"  suggested exposure (best-supported simple rule, H6 hk_val_erp tercile): "
            f"{base:.1f}"
        )


if __name__ == "__main__":
    main()
