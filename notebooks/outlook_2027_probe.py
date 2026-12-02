"""Descriptive probe: current state of the A-share / HK / US markets and which styles worked lately.

NOT preregistered. Every number is a descriptive statistic for docs/outlook-2027/; nothing here
is a strategy, no parameter was tuned, and nothing goes into ledger/.

What it computes
  1. Broad-market proxies per market: 1/3/5-year returns, volatility, drawdown from the high,
     200-day and 10-month moving-average state, breadth (share of stocks above their own
     200-day average) and historical percentiles.
       CN  self-built all-A equal-weight and cap-weighted (daily rebalanced, Tushare, BJ excluded,
           clean/exclusions.parquet applied), CSI 300 / CSI All-Share price indices.
       HK  self-built cap-weighted and equal-weight over common stocks with close >= 0.5 HKD
           (IndexOne cleaned data; rows flagged imprecise are dropped). Survivorship-biased:
           stocks delisted before about 2021 are missing from the IndexOne universe.
       US  SPY / RSP / IWM / QQQ adjusted closes (IndexOne cleaned data).
  2. Style long-short returns by calendar year: at each month end, equal-weight quintiles of the
     tradable universe, held one month (good quintile minus bad quintile). Momentum reuses
     `finqc.features.stock.momentum` on month-end closes (12-1); US value / quality reuse
     `finqc.features.fundamentals` (FundamentalTable, as-of available_date). CN value / dividend /
     ROE come from Tushare daily_basic (pe_ttm, pb, dv_ttm as published for that session;
     ROE_ttm = pb / pe_ttm, loss makers ranked at the bottom).
  3. Weekly-return correlations (3-year window) among the three equity markets and TLT / IEF /
     GLD / UUP (US-listed ETFs; there is no gold / dollar series in data/macro).
  4. Valuation: CN cross-sectional median PE_TTM / PB, aggregate dividend yield, CSI 300 PE
     (data/macro/csindex) and its gap to the China 10-year yield; US top-500 aggregate earnings
     yield and P/B from IndexOne TTM statements. HK has no local fundamentals.

Resources: one process, DuckDB memory_limit 3GB with a private temp directory under <cache>.

Usage (repository root):
    PYTHONPATH=. .venv/bin/python notebooks/outlook_2027_probe.py <cache_dir>
Intermediate tables are cached as Parquet in <cache_dir>; delete them to recompute. Markdown
tables are written to <cache_dir>/results.md.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from finqc.features import pit, stock
from finqc.features.fundamentals import FundamentalTable
from finqc.features.fundamentals import factors as fundamental_factors
from finqc.ingest.tables import tushare_scan

CN_ROOT = Path("data/market/cn/full-a")
CN_RAW = CN_ROOT / "raw"
CN_EXCL = CN_ROOT / "clean" / "exclusions.parquet"
HK_DAILY = Path("data/market/hk/clean/daily.parquet")
HK_INST = Path("data/market/hk/clean/instruments.parquet")
US_DAILY = Path("data/market/us/clean/daily.parquet")
US_INST = Path("data/market/us/clean/instruments.parquet")

YEARS = list(range(2018, 2027))
RECENT_FROM = "2024-01"  # holding months from here on form the "2024-2026" column
MICRO_N = 400  # CN micro-cap basket: smallest 400 by total market value (Wind-style)
US_TOP = 3000  # US factor universe: largest 3000 common stocks by market cap
US_BREADTH_TOP = 1000
HK_BREADTH_TOP = 300
CLIP_HI = 3.0  # HK / US monthly stock returns above +300% are treated as data errors (clipped)
CORR_WEEKS = 156

pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 200)

OUT: list[str] = []


def to_markdown(frame: pd.DataFrame, nd: int) -> str:
    def cell(v: object) -> str:
        if isinstance(v, float | np.floating):
            return "" if np.isnan(v) else f"{v:.{nd}f}"
        return str(v)

    head = "| | " + " | ".join(str(c) for c in frame.columns) + " |"
    sep = "|---" * (len(frame.columns) + 1) + "|"
    body = ["| " + str(i) + " | " + " | ".join(cell(v) for v in row) + " |"
            for i, row in zip(frame.index, frame.itertuples(index=False), strict=True)]
    return "\n".join([head, sep, *body])


def emit(title: str, frame: pd.DataFrame | str, nd: int = 3) -> None:
    text = frame if isinstance(frame, str) else to_markdown(frame, nd)
    block = f"\n### {title}\n\n{text}\n"
    print(block)
    OUT.append(block)


# ---------------------------------------------------------------- infrastructure


def connect(cache: Path) -> duckdb.DuckDBPyConnection:
    tmp = cache / "duckdb_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(cache / "probe.duckdb"))
    con.execute("SET memory_limit='3GB'")
    con.execute("SET threads=2")
    con.execute(f"SET temp_directory='{tmp}'")
    con.execute("SET preserve_insertion_order=false")
    return con


def cached(cache: Path, name: str, build: Callable[[], pd.DataFrame]) -> pd.DataFrame:
    path = cache / f"{name}.parquet"
    if path.exists():
        return pd.read_parquet(path)
    frame = build()
    frame.to_parquet(path)
    return frame


def complete_cutoff(counts: pd.Series, ratio: float = 0.97) -> pd.Timestamp:
    """Last session whose row count is at least `ratio` of the trailing 60-session median
    (the last days of an incremental download can be partial)."""
    med = counts.rolling(60, min_periods=20).median().shift(1)
    ok = counts >= ratio * med
    return ok[ok].index.max()


# ---------------------------------------------------------------- base tables


def build_cn(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(f"""
        CREATE OR REPLACE TABLE cn AS
        WITH d AS (
            SELECT ts_code, trade_date, close FROM {tushare_scan(CN_RAW, "daily")}
            WHERE vol > 0 AND close > 0 AND ts_code NOT LIKE '%.BJ'),
        f AS (SELECT ts_code, trade_date, adj_factor FROM {tushare_scan(CN_RAW, "adj_factor")}),
        b AS (SELECT ts_code, trade_date, total_mv, pe_ttm, pb, dv_ttm
              FROM {tushare_scan(CN_RAW, "daily_basic")})
        SELECT d.ts_code AS id, strptime(d.trade_date, '%Y%m%d')::DATE AS dt,
               d.close * f.adj_factor AS px, d.close AS close,
               b.total_mv AS mv, b.pe_ttm, b.pb, b.dv_ttm
        FROM d LEFT JOIN f USING (ts_code, trade_date) LEFT JOIN b USING (ts_code, trade_date)
    """)
    con.execute(f"""
        DELETE FROM cn WHERE EXISTS (
            SELECT 1 FROM '{CN_EXCL}' x WHERE x.action = 'drop'
              AND x.ts_code = cn.id AND cn.dt BETWEEN x.start_date AND x.end_date)
    """)
    con.execute(f"""
        UPDATE cn SET px = NULL WHERE EXISTS (
            SELECT 1 FROM '{CN_EXCL}' x WHERE x.action = 'no_adjusted'
              AND x.ts_code = cn.id AND cn.dt BETWEEN x.start_date AND x.end_date)
    """)
    con.execute("DELETE FROM cn WHERE px IS NULL OR px <= 0")


def build_iox(con: duckdb.DuckDBPyConnection, name: str, daily: Path, inst: Path,
              cutoff: pd.Timestamp, min_close: float) -> None:
    con.execute(f"""
        CREATE OR REPLACE TABLE {name} AS
        SELECT d.instrument_id AS id, d.session AS dt, d.adj_close AS px, d.close,
               d.market_cap AS mv
        FROM read_parquet('{daily}') d
        JOIN (SELECT instrument_id FROM '{inst}' WHERE security_type = 'Common Stock') i
          USING (instrument_id)
        WHERE d.tradable AND NOT coalesce(d.price_imprecise, false)
          AND NOT coalesce(d.adj_imprecise, false) AND d.adj_close > 0
          AND d.close >= {min_close} AND d.session <= DATE '{cutoff.date()}'
    """)


def add_windows(con: duckdb.DuckDBPyConnection, name: str) -> None:
    """Daily return, previous market cap, 200-day average and 252-day volatility per stock."""
    con.execute(f"""
        CREATE OR REPLACE TABLE {name}_w AS
        WITH r AS (
            SELECT *, px / lag(px) OVER w - 1 AS ret, lag(mv) OVER w AS mv0,
                   avg(px) OVER (w ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) AS sma200,
                   count(px) OVER (w ROWS BETWEEN 199 PRECEDING AND CURRENT ROW) AS n200
            FROM {name} WINDOW w AS (PARTITION BY id ORDER BY dt))
        SELECT *, stddev_samp(ret) OVER v * sqrt(252) AS vol252,
               count(ret) OVER v AS nvol
        FROM r WINDOW v AS (PARTITION BY id ORDER BY dt ROWS BETWEEN 251 PRECEDING AND CURRENT ROW)
    """)


def daily_aggregates(con: duckdb.DuckDBPyConnection, name: str, breadth_top: int | None,
                     clip: float | None) -> pd.DataFrame:
    ret = f"least(ret, {clip})" if clip else "ret"
    rank = (
        f"rank() OVER (PARTITION BY dt ORDER BY mv DESC NULLS LAST) <= {breadth_top}"
        if breadth_top else "TRUE"
    )
    frame = con.execute(f"""
        WITH x AS (SELECT *, {rank} AS in_breadth FROM {name}_w)
        SELECT dt,
               avg({ret}) AS ew_ret,
               sum(CASE WHEN mv0 > 0 THEN mv0 * {ret} END)
                   / sum(CASE WHEN mv0 > 0 AND ret IS NOT NULL THEN mv0 END) AS cw_ret,
               avg(CASE WHEN in_breadth AND n200 = 200
                        THEN CASE WHEN px > sma200 THEN 1.0 ELSE 0.0 END END) AS breadth200,
               count(*) FILTER (WHERE in_breadth AND n200 = 200) AS n_breadth,
               count(ret) AS n_ret
        FROM x GROUP BY dt ORDER BY dt
    """).df()
    frame["dt"] = pd.to_datetime(frame["dt"])
    return frame.set_index("dt")


def monthly_panel(con: duckdb.DuckDBPyConnection, name: str, extra: str = "") -> pd.DataFrame:
    """Last row of every stock in every calendar month, flagged when it traded on the month's
    last market session."""
    frame = con.execute(f"""
        WITH me AS (SELECT date_trunc('month', dt) AS m, max(dt) AS me FROM {name}_w GROUP BY 1)
        SELECT w.id, me.me, w.dt, w.px, w.close, w.mv, w.vol252, w.nvol {extra},
               (w.dt = me.me) AS on_me
        FROM {name}_w w JOIN me ON date_trunc('month', w.dt) = me.m
        QUALIFY row_number() OVER (PARTITION BY w.id, me.m ORDER BY w.dt DESC) = 1
    """).df()
    for c in ("me", "dt"):
        frame[c] = pd.to_datetime(frame[c])
    return frame


def forward_and_momentum(panel: pd.DataFrame) -> pd.DataFrame:
    """One-month forward return (0 when the stock has no row next month: suspended or
    delisted, valued at its last close) and 12-1 momentum from month-end closes."""
    months = pd.DatetimeIndex(sorted(panel["me"].unique()))
    wide = panel.pivot(index="me", columns="id", values="px").reindex(months)
    nxt = wide.shift(-1)
    fwd = (nxt / wide - 1).where(nxt.notna(), 0.0).where(wide.notna())
    fwd.iloc[-1] = np.nan  # no month after the last one
    mom = stock.momentum(wide, lookback=12, skip=1)
    out = panel.set_index(["me", "id"])
    out["fwd"] = fwd.stack().reindex(out.index)
    out["mom"] = mom.stack().reindex(out.index)
    return out.reset_index()


# ---------------------------------------------------------------- style returns


def quintile_spread(univ: pd.DataFrame, col: str, high_good: bool, min_n: int = 50
                    ) -> pd.DataFrame:
    """Monthly equal-weight returns of the good and bad quintiles of `col` (columns good, bad,
    ls), indexed by holding month."""
    df = univ.dropna(subset=[col, "fwd"])
    r = df.groupby("me")[col].rank(pct=True, method="first")
    df = df.assign(q=np.ceil(r * 5).clip(1, 5))
    by = df.groupby(["me", "q"])["fwd"].mean().unstack()
    n = df.groupby("me").size()
    by = by[n >= min_n]
    good, bad = (by[5.0], by[1.0]) if high_good else (by[1.0], by[5.0])
    out = pd.DataFrame({"good": good, "bad": bad, "ls": good - bad})
    out.index = out.index.to_period("M") + 1
    return out


def annual_table(monthly: dict[str, pd.Series]) -> pd.DataFrame:
    rows = {}
    for name, s in monthly.items():
        s = s.dropna()
        row = {}
        for y in YEARS:
            x = s[s.index.year == y]
            row[str(y) if y < 2026 else "2026YTD"] = (1 + x).prod() - 1 if len(x) else np.nan
        rec = s[s.index >= pd.Period(RECENT_FROM, "M")]
        row["2024-26累计"] = (1 + rec).prod() - 1
        row["2024-26年化"] = (1 + rec).prod() ** (12 / len(rec)) - 1 if len(rec) else np.nan
        early = s[s.index < pd.Period("2018-01", "M")]
        row["2018前年化"] = (1 + early).prod() ** (12 / len(early)) - 1 if len(early) else np.nan
        full = s
        row["全期月均t"] = full.mean() / full.std() * math.sqrt(len(full))
        win = s[s.index >= pd.Period("2018-01", "M")]
        row["2018起正年数"] = sum(
            (1 + win[win.index.year == y]).prod() > 1 for y in YEARS if (win.index.year == y).any())
        row["起始"] = str(s.index.min())
        rows[name] = row
    return pd.DataFrame(rows).T


# ---------------------------------------------------------------- market state


def level_stats(level: pd.Series, name: str) -> dict:
    level = level.dropna()
    last_day = level.index[-1]
    ret = level.pct_change()

    def back(years: int) -> float:
        start = level[: last_day - pd.DateOffset(years=years)]
        return level.iloc[-1] / start.iloc[-1] if len(start) else np.nan

    r1, r3, r5 = back(1) - 1, back(3) ** (1 / 3) - 1, back(5) ** (1 / 5) - 1
    peak = level.cummax()
    dd = level / peak - 1
    sma200 = level.rolling(200).mean()
    month_end = level.resample("ME").last()
    sma10 = month_end.rolling(10).mean()
    roll1y = level / level.shift(252) - 1
    return {
        "截至": last_day.date(),
        "1年收益": r1,
        "3年年化": r3,
        "5年年化": r5,
        "1年年化波动": ret.iloc[-252:].std() * math.sqrt(252),
        "距高点回撤": dd.iloc[-1],
        "高点日期": level.idxmax().date(),
        "相对200日线": level.iloc[-1] / sma200.iloc[-1] - 1,
        "相对10月线": month_end.iloc[-1] / sma10.iloc[-1] - 1,
        "1年收益历史分位": (roll1y.dropna() < roll1y.iloc[-1]).mean(),
        "回撤历史分位(越低越深)": (dd < dd.iloc[-1]).mean(),
        "样本起点": level.index[0].date(),
        "series": name,
    }


def pct_rank(s: pd.Series) -> float:
    s = s.dropna()
    return float((s < s.iloc[-1]).mean())


# ---------------------------------------------------------------- main


def main() -> None:
    cache = Path(sys.argv[1])
    cache.mkdir(parents=True, exist_ok=True)
    con = connect(cache)
    tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}

    # ---- cutoffs (last fully covered session per market)
    def counts(path: Path) -> pd.Series:
        c = con.execute(f"SELECT session, count(*) n FROM '{path}' GROUP BY 1 ORDER BY 1").df()
        return pd.Series(c["n"].to_numpy(), index=pd.to_datetime(c["session"]))

    hk_cut = complete_cutoff(counts(HK_DAILY))
    us_cut = complete_cutoff(counts(US_DAILY))
    print("HK cutoff", hk_cut.date(), "US cutoff", us_cut.date())

    if "cn_w" not in tables:
        build_cn(con)
        add_windows(con, "cn")
    if "hk_w" not in tables:
        build_iox(con, "hk", HK_DAILY, HK_INST, hk_cut, 0.5)
        add_windows(con, "hk")
    if "us_w" not in tables:
        build_iox(con, "us", US_DAILY, US_INST, us_cut, 0.0)
        add_windows(con, "us")
    cn_cut = pd.Timestamp(con.execute("SELECT max(dt) FROM cn_w").fetchone()[0])
    cutoffs = {"A股": cn_cut, "港股": hk_cut, "美股": us_cut}
    emit("数据截止日", pd.DataFrame({k: [v.date()] for k, v in cutoffs.items()}, index=["截止"]))

    # ---- daily aggregates
    cn_agg = cached(cache, "cn_agg", lambda: daily_aggregates(con, "cn", None, None))
    hk_agg = cached(cache, "hk_agg", lambda: daily_aggregates(con, "hk", HK_BREADTH_TOP, CLIP_HI))
    us_agg = cached(cache, "us_agg", lambda: daily_aggregates(con, "us", US_BREADTH_TOP, CLIP_HI))

    def from_ret(r: pd.Series) -> pd.Series:
        return (1 + r.iloc[1:].fillna(0)).cumprod()

    etfs = {}
    for sym in ("SPY", "RSP", "IWM", "QQQ", "TLT", "IEF", "GLD", "UUP", "EWH", "FXI"):
        s = pit.close("us", f"{sym}.US")
        etfs[sym] = s[s.index <= us_cut]
    idx = {code: pit.close("cn", code) for code in ("000300.SH", "000985.CSI", "399006.SZ")}

    levels = {
        "A股 全A市值加权(自建)": from_ret(cn_agg["cw_ret"]),
        "A股 沪深300(价格指数)": idx["000300.SH"],
        "A股 中证全指(价格指数)": idx["000985.CSI"],
        "A股 创业板指(价格指数)": idx["399006.SZ"],
        "港股 市值加权(自建,>=0.5HKD)": from_ret(hk_agg["cw_ret"]),
        "港股 EWH(美元)": etfs["EWH"],
        "美股 SPY": etfs["SPY"],
        "美股 RSP(等权)": etfs["RSP"],
        "美股 IWM(小盘)": etfs["IWM"],
        "美股 QQQ": etfs["QQQ"],
        "美债 TLT": etfs["TLT"],
        "黄金 GLD": etfs["GLD"],
        "美元 UUP": etfs["UUP"],
    }
    state = pd.DataFrame({k: level_stats(v, k) for k, v in levels.items()}).T.drop(columns="series")
    emit("1. 宽基代理：收益、波动、回撤、均线状态", state)

    breadth = {}
    for label, agg, nmin in (("A股(全A)", cn_agg, 1000), ("港股(市值前300)", hk_agg, 150),
                             ("美股(市值前1000)", us_agg, 500)):
        b = agg["breadth200"].where(agg["n_breadth"] >= nmin).dropna()
        breadth[label] = {
            "当前": b.iloc[-1],
            "1个月前": b.iloc[-22],
            "3个月前": b.iloc[-64],
            "1年均值": b.iloc[-252:].mean(),
            "历史分位": pct_rank(b),
            "历史中位": b.median(),
            "样本起点": b.index[0].date(),
        }
    emit("1b. 市场宽度：站上自身200日均线的股票比例", pd.DataFrame(breadth).T)

    yearly = {}
    for k, v in levels.items():
        ye = v.resample("YE").last()
        yearly[k] = (ye / ye.shift(1) - 1).rename(lambda d: d.year)
    emit("1c. 各代理按年收益（价格指数不含分红；2026 为年初至截止日）",
         pd.DataFrame(yearly).T[[y for y in YEARS]])

    # ---- monthly panels
    cn_m = cached(cache, "cn_monthly", lambda: forward_and_momentum(
        monthly_panel(con, "cn", ", w.pe_ttm, w.pb, w.dv_ttm")))
    hk_m = cached(cache, "hk_monthly", lambda: forward_and_momentum(monthly_panel(con, "hk")))
    us_m = cached(cache, "us_monthly", lambda: forward_and_momentum(monthly_panel(con, "us")))

    # ST flags at month ends
    def st_flags() -> pd.DataFrame:
        f = con.execute(f"""
            SELECT DISTINCT ts_code AS id, strptime(trade_date, '%Y%m%d')::DATE AS dt
            FROM {tushare_scan(CN_RAW, "stock_st")}""").df()
        f["dt"] = pd.to_datetime(f["dt"])
        return f
    st = cached(cache, "cn_st", st_flags)

    # CN universe
    cn = cn_m[cn_m["on_me"] & (cn_m["me"] >= "2010-12-01")].copy()
    cn = cn.merge(st.assign(st=True), left_on=["id", "me"], right_on=["id", "dt"],
                  how="left", suffixes=("", "_st"))
    cn_all = cn[cn["st"].isna() & (cn["mv"] > 0)]
    cn = cn_all[cn_all["mom"].notna()].copy()

    # Equal-weight proxies rebalanced monthly (a daily-rebalanced equal-weight index picks up
    # bid-ask bounce, which in HK small caps with 2-decimal prices is enormous).
    hk_all = hk_m[hk_m["on_me"] & (hk_m["mv"] > 0)].copy()
    hk_all["fwd"] = hk_all["fwd"].clip(upper=CLIP_HI)
    ew_proxy = {"A股 全A等权(非ST,月度再平衡)": cn_all, "港股 等权(>=0.5HKD,月度再平衡)": hk_all}
    ew_rows, ew_years = {}, {}
    for label, pool in ew_proxy.items():
        r = pool.dropna(subset=["fwd"]).groupby("me")["fwd"].mean()
        # r is indexed by formation month end; the level at month end t includes the
        # return held from the previous month end to t.
        months = sorted(pool["me"].unique())
        r = r.reindex(months[:-1]).fillna(0.0)
        lvl = pd.Series(np.r_[1.0, (1 + r).cumprod().to_numpy()], index=pd.DatetimeIndex(months))
        mret = lvl.pct_change().dropna()
        last = lvl.index[-1]

        def back(years: int, lvl: pd.Series = lvl, last: pd.Timestamp = last) -> float:
            start = lvl[: last - pd.DateOffset(years=years) + pd.Timedelta(days=5)]
            return lvl.iloc[-1] / start.iloc[-1]

        dd = lvl / lvl.cummax() - 1
        r12 = lvl / lvl.shift(12) - 1
        ew_rows[label] = {
            "截至": last.date(), "1年收益": back(1) - 1, "3年年化": back(3) ** (1 / 3) - 1,
            "5年年化": back(5) ** (1 / 5) - 1,
            "1年年化波动(月)": mret.iloc[-12:].std() * math.sqrt(12),
            "距高点回撤(月末)": dd.iloc[-1], "高点月": lvl.idxmax().date(),
            "相对10月线": lvl.iloc[-1] / lvl.iloc[-10:].mean() - 1,
            "1年收益历史分位": pct_rank(r12), "回撤历史分位(越低越深)": pct_rank(dd),
            "平均股票数": pool.groupby("me").size().iloc[-12:].mean(),
        }
        ye = lvl.resample("YE").last()
        ew_years[label] = (ye / ye.shift(1) - 1).rename(lambda d: d.year)
    emit("1d. 等权代理（月度再平衡，月末口径）", pd.DataFrame(ew_rows).T)
    emit("1e. 等权代理按年收益", pd.DataFrame(ew_years).T[[y for y in YEARS]])
    has_pb = cn["pb"].notna()
    cn["size"] = cn["mv"]
    cn["lowvol"] = cn["vol252"].where(cn["nvol"] >= 200)
    cn["bp"] = (1 / cn["pb"]).where(cn["pb"] > 0)
    cn["ep"] = np.where(cn["pe_ttm"] > 0, 1 / cn["pe_ttm"], np.where(has_pb, -1.0, np.nan))
    cn["roe"] = np.where((cn["pe_ttm"] > 0) & (cn["pb"] > 0), cn["pb"] / cn["pe_ttm"],
                         np.where(has_pb, -1.0, np.nan))
    cn["dy"] = cn["dv_ttm"].fillna(0).where(has_pb)

    def styles(univ: pd.DataFrame, specs: list[tuple[str, str, bool]]) -> tuple:
        ls, longs = {}, {}
        ew = univ.dropna(subset=["fwd"]).groupby("me")["fwd"].mean()
        ew.index = ew.index.to_period("M") + 1
        for label, col, high_good in specs:
            q = quintile_spread(univ, col, high_good)
            ls[label] = q["ls"]
            longs[label + " 头部-等权"] = q["good"] - ew.reindex(q.index)
        return ls, longs, ew

    common = [("市值:小-大", "size", False), ("动量12-1:高-低", "mom", True),
              ("低波:低-高", "lowvol", False)]
    cn_specs = common + [("价值B/P:高-低", "bp", True), ("价值E/P:高-低(亏损在底)", "ep", True),
                         ("质量ROE_ttm:高-低(亏损在底)", "roe", True),
                         ("股息率:高-低(不分红在底)", "dy", True)]
    cn_ls, cn_long, cn_ew = styles(cn, cn_specs)

    # micro-cap basket
    cn_sorted = cn.dropna(subset=["fwd"]).sort_values(["me", "mv"])
    micro = cn_sorted.groupby("me").head(MICRO_N).groupby("me")["fwd"].mean()
    micro.index = micro.index.to_period("M") + 1
    cn_ls["微盘400等权-全A等权"] = micro - cn_ew
    big = cn_sorted.groupby("me").tail(300).groupby("me")["fwd"].mean()
    big.index = big.index.to_period("M") + 1
    cn_ls["市值前300等权-全A等权"] = big - cn_ew
    emit("2a. A股风格多空（五分位等权、月度调仓、持有一个月；2026YTD 至 11 月末）",
         annual_table(cn_ls))
    emit("2a'. A股 多头头部相对全A等权", annual_table(cn_long))
    emit("2a''. A股 篮子绝对收益", annual_table({"微盘400等权": micro, "全A等权(样本池)": cn_ew,
                                              "市值前300等权": big}))

    # HK
    hk = hk_m[hk_m["on_me"] & (hk_m["me"] >= "2010-12-01") & (hk_m["mv"] > 0)
              & hk_m["mom"].notna()].copy()
    hk["fwd"] = hk["fwd"].clip(upper=CLIP_HI)
    hk["size"] = hk["mv"]
    hk["lowvol"] = hk["vol252"].where(hk["nvol"] >= 200)
    hk_ls, hk_long, hk_ew = styles(hk, common)
    hk_sorted = hk.dropna(subset=["fwd"]).sort_values(["me", "mv"])
    top100 = hk_sorted.groupby("me").tail(100).groupby("me")["fwd"].mean()
    top100.index = top100.index.to_period("M") + 1
    hk_ls["市值前100等权-全港等权"] = top100 - hk_ew
    emit("2b. 港股风格多空（收盘价>=0.5HKD 普通股；有生存者偏差）", annual_table(hk_ls))
    emit("2b'. 港股 多头头部相对等权", annual_table(hk_long))
    emit("2b''. 港股 样本池规模", hk.groupby(hk["me"].dt.year).size().rename("股票-月数").to_frame().T)

    # US
    us = us_m[us_m["on_me"] & (us_m["me"] >= "2010-12-01") & (us_m["mv"] > 0)
              & (us_m["close"] >= 1.0) & us_m["mom"].notna()].copy()
    us["rk"] = us.groupby("me")["mv"].rank(ascending=False, method="first")
    us = us[us["rk"] <= US_TOP].copy()
    us["fwd"] = us["fwd"].clip(upper=CLIP_HI)
    us["size"] = us["mv"]
    us["lowvol"] = us["vol252"].where(us["nvol"] >= 200)

    def us_fund() -> pd.DataFrame:
        table = FundamentalTable(pit.fundamentals("us"))
        parts = []
        for me, g in us.groupby("me"):
            items = table.at(me.date(), g["id"].tolist())
            f = fundamental_factors(items, dict(zip(g["id"], g["mv"], strict=True)))
            f = f[["book_to_price", "earnings_yield", "roe", "gross_profitability"]]
            f["net_income"] = items["net_income"]
            f["book_equity"] = items["book_equity"]
            f["me"] = me
            parts.append(f.rename_axis("id").reset_index())
        return pd.concat(parts, ignore_index=True)
    usf = cached(cache, "us_fund", us_fund)
    us = us.merge(usf, on=["me", "id"], how="left")
    us_specs = common + [("价值B/P:高-低", "book_to_price", True),
                         ("价值E/P:高-低", "earnings_yield", True),
                         ("质量ROE:高-低", "roe", True),
                         ("质量毛利/资产:高-低", "gross_profitability", True)]
    us_ls, us_long, us_ew = styles(us, us_specs)
    emit("2c. 美股风格多空（市值前3000普通股，股价>=1美元）", annual_table(us_ls))
    emit("2c'. 美股 多头头部相对等权", annual_table(us_long))
    cov = us.groupby(us["me"].dt.year)[["book_to_price", "earnings_yield", "roe"]].apply(
        lambda g: g.notna().mean())
    emit("2c''. 美股 财报因子覆盖率（样本池内有值比例）", cov.T)

    # ---- correlations (weekly)
    weekly_src = {
        "A股市值加权": levels["A股 全A市值加权(自建)"],
        "沪深300": levels["A股 沪深300(价格指数)"],
        "港股市值加权": levels["港股 市值加权(自建,>=0.5HKD)"],
        "SPY": etfs["SPY"], "IWM": etfs["IWM"], "TLT": etfs["TLT"], "IEF": etfs["IEF"],
        "GLD": etfs["GLD"], "UUP": etfs["UUP"],
    }
    wk = pd.DataFrame({k: v.resample("W-FRI").last() for k, v in weekly_src.items()})
    common_end = min(cutoffs.values())
    wk = wk[wk.index <= common_end + pd.offsets.Week(weekday=4)]
    wret = wk.pct_change(fill_method=None).iloc[1:]
    last3 = wret.iloc[-CORR_WEEKS:]
    emit(f"3a. 近3年周收益相关矩阵（{last3.index[0].date()} 至 {last3.index[-1].date()}，"
         "本币计价）", last3.corr(), 2)
    pairs = [("A股市值加权", "港股市值加权"), ("A股市值加权", "SPY"), ("港股市值加权", "SPY"),
             ("SPY", "TLT"), ("SPY", "GLD"), ("GLD", "UUP"), ("港股市值加权", "UUP"),
             ("A股市值加权", "GLD"), ("SPY", "UUP")]
    roll = {}
    for a, b in pairs:
        rc = wret[a].rolling(CORR_WEEKS, min_periods=120).corr(wret[b])
        ye = rc.resample("YE").last()
        row = {str(d.year): v for d, v in ye.items() if d.year >= 2015}
        row["当前"] = rc.dropna().iloc[-1]
        row["全期分位"] = pct_rank(rc)
        roll[f"{a}~{b}"] = row
    emit("3b. 3年滚动相关（每年末值；周收益）", pd.DataFrame(roll).T, 2)

    # ---- valuation
    def cn_val() -> pd.DataFrame:
        v = con.execute("""
            SELECT dt, median(pe_ttm) FILTER (WHERE pe_ttm > 0) AS med_pe,
                   median(pb) FILTER (WHERE pb > 0) AS med_pb,
                   avg(CASE WHEN pb > 0 AND pb < 1 THEN 1.0 WHEN pb > 0 THEN 0.0 END) AS below_book,
                   avg(CASE WHEN pb > 0 THEN CASE WHEN pe_ttm > 0 THEN 0.0 ELSE 1.0 END END)
                       AS loss_share,
                   sum(mv * coalesce(dv_ttm, 0)) FILTER (WHERE pb > 0)
                       / sum(mv) FILTER (WHERE pb > 0) AS agg_dy,
                   sum(mv) FILTER (WHERE pb > 0)
                       / sum(mv / pb) FILTER (WHERE pb > 0) AS agg_pb
            FROM cn_w GROUP BY dt ORDER BY dt""").df()
        v["dt"] = pd.to_datetime(v["dt"])
        return v.set_index("dt")
    cv = cached(cache, "cn_val", cn_val)
    pe300 = pit.macro("csindex", "000300", "pe")
    y10 = pit.macro("eastmoney", "treasury_yields", "cn10y")
    erp = (100 / pe300 - y10.reindex(pe300.index, method="ffill")).dropna()
    pe_div = pit.macro("csindex", "000922", "pe")
    vals = {}
    for label, s in (("全A PE_TTM中位数(盈利股)", cv["med_pe"]), ("全A PB中位数", cv["med_pb"]),
                     ("全A 整体PB(市值/净资产)", cv["agg_pb"]),
                     ("全A 破净比例", cv["below_book"]), ("全A 亏损股比例", cv["loss_share"]),
                     ("全A 市值加权股息率%", cv["agg_dy"]), ("沪深300 PE(中证)", pe300),
                     ("沪深300 盈利收益率-10年国债(%)", erp), ("中证红利 PE", pe_div),
                     ("中国10年国债%", y10)):
        s = s.dropna()
        s10 = s[s.index >= "2016-01-01"]
        vals[label] = {"当前": s.iloc[-1], "日期": s.index[-1].date(),
                       "2010起分位": pct_rank(s[s.index >= "2010-01-01"]),
                       "近10年分位": pct_rank(s10), "1年前": s[: s.index[-1]
                                                               - pd.DateOffset(years=1)].iloc[-1],
                       "历史中位": s.median(), "样本起点": s.index[0].date()}
    emit("4a. A股估值", pd.DataFrame(vals).T)

    top500 = us.copy()
    top500 = top500[top500["rk"] <= 500]
    agg = top500.groupby("me").apply(lambda g: pd.Series({
        "E/P(市值前500,合计)": g["net_income"].sum() / g.loc[g["net_income"].notna(), "mv"].sum(),
        "P/B(市值前500,合计)": g.loc[g["book_equity"].notna(), "mv"].sum()
        / g["book_equity"].where(g["book_equity"] > 0).sum(),
        "财报覆盖率": g["net_income"].notna().mean()}), include_groups=False)
    agg["PE(=1/EP)"] = 1 / agg["E/P(市值前500,合计)"]
    us_vals = {}
    for c in ("PE(=1/EP)", "P/B(市值前500,合计)", "财报覆盖率"):
        s = agg[c].dropna()
        us_vals[c] = {"当前": s.iloc[-1], "月末": s.index[-1].date(),
                      "全样本分位": pct_rank(s), "2016起分位": pct_rank(s[s.index >= "2016-01-01"]),
                      "1年前": s.iloc[-13], "5年前": s.iloc[-61], "历史中位": s.median(),
                      "样本起点": s.index[0].date()}
    emit("4b. 美股估值（IndexOne TTM 报表，市值前500合计口径，月末）", pd.DataFrame(us_vals).T)
    us10 = pit.macro("eastmoney", "treasury_yields", "us10y").dropna()
    emit("4c. 美股盈利收益率与10年美债",
         pd.DataFrame({"E/P%": [agg["E/P(市值前500,合计)"].iloc[-1] * 100],
                       "美10年%": [us10.iloc[-1]],
                       "差值": [agg["E/P(市值前500,合计)"].iloc[-1] * 100 - us10.iloc[-1]]}))

    # sample sizes
    sizes = pd.DataFrame({
        "A股": cn.groupby(cn["me"].dt.year).size(),
        "港股": hk.groupby(hk["me"].dt.year).size(),
        "美股": us.groupby(us["me"].dt.year).size(),
    }) / 12
    emit("样本池平均股票数（按年）", sizes.round(0), 0)

    (cache / "results.md").write_text("".join(OUT))
    con.close()


if __name__ == "__main__":
    main()
