"""Exploratory probe: what does a US equity market-state module add on top of a simple trend rule?

NOT preregistered. Every number here is exploratory and must not go into ledger/experiments.
The pre-written test list and the results are in
docs/macro-modules/equity_us_empirical.md (30 rule variants in total).

Inputs
  - Ken French daily factors (Mkt-RF + RF = US total market return), spliced with local SPY
    adjusted closes after the last French date.
  - FRED fredgraph.csv: VIXCLS, VXVCLS (VIX3M), BAA10Y, DGS3MO (cash after the French data end).
  - Local constituents: data/market/us/clean/daily.parquet + instruments.parquet, for breadth on
    a point-in-time top-500 common-stock universe (re-ranked by market cap every month-end).

Point-in-time rules
  - Nothing dated before 1985-01-01 is used (that window is a reserved holdout).
  - A decision at close t uses prices up to t; FRED daily values dated t are usable from t+1.
  - The decision is traded at the next session's close, so it earns returns from t+2.
  - Thresholds are fixed; vol targets are fixed (12%) or expanding-window; no full-sample stats.
  - No LLM calls; deterministic code only.

Usage (repository root):  .venv/bin/python notebooks/equity_us_module_probe.py <cache_dir>
"""

from __future__ import annotations

import io
import itertools
import math
import sys
import zipfile
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import requests

HOLDOUT_END = pd.Timestamp("1985-01-01")  # data before this date is never used
FRED_IDS = ["VIXCLS", "VXVCLS", "BAA10Y", "DGS3MO"]
FF_DAILY_URL = (
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
    "F-F_Research_Data_Factors_daily_CSV.zip"
)
US_DAILY = Path("data/market/us/clean/daily.parquet")
US_INSTR = Path("data/market/us/clean/instruments.parquet")
COST = 0.001  # 10 bp one-way per unit of weight traded
VOL_BAND = (
    0.10  # rebalance a continuous weight only when the target moves by more than this
)
TOP_N = 500
WHIPSAW_DAYS = 21
BOOT_REPS, BOOT_BLOCK = 2000, 63
LONG_START, VIX3M_START, BREADTH_START = "1993-01-01", "2008-01-01", "2011-01-01"
SUBPERIODS = [
    ("1993-2004", "1993-01-01", "2004-12-31"),
    ("2005-2015", "2005-01-01", "2015-12-31"),
    ("2016-2026", "2016-01-01", "2026-12-31"),
]
EPISODES = [
    ("Mar 2020", "2020-02-19", "2020-06-30"),
    ("2022", "2022-01-03", "2022-12-30"),
    ("Aug 2024", "2024-07-16", "2024-09-30"),
    ("Apr 2025", "2025-02-19", "2025-06-30"),
    ("Nov 2026", "2026-10-06", "2026-12-31"),
]
# The rule printed as "suggested exposure" in the current-state block (chosen after the run:
# the simplest rule with long-sample support), plus candidates shown for information only.
BEST_RULE = "L02"
CANDIDATES = ("L06", "L11", "V02", "C01")

pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 40)


# ---------------------------------------------------------------- downloads and loaders


def fetch(cache: Path) -> None:
    (cache / "fred").mkdir(parents=True, exist_ok=True)
    (cache / "ff").mkdir(parents=True, exist_ok=True)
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
    ffd = cache / "ff" / "F-F_Research_Data_Factors_daily.csv"
    if not ffd.exists():
        r = requests.get(FF_DAILY_URL, timeout=60)
        r.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            ffd.write_bytes(z.read("F-F_Research_Data_Factors_daily.csv"))


def fred(cache: Path, sid: str) -> pd.Series:
    d = pd.read_csv(cache / "fred" / f"{sid}.csv", na_values=".")
    d.columns = ["date", "v"]
    s = pd.Series(
        d["v"].astype(float).to_numpy(), index=pd.to_datetime(d["date"]), name=sid
    ).dropna()
    return s[s.index >= HOLDOUT_END]


def ff_daily(cache: Path) -> pd.DataFrame:
    rows = []
    text = (cache / "ff" / "F-F_Research_Data_Factors_daily.csv").read_text()
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if (
            len(parts) == 5
            and len(parts[0]) == 8
            and parts[0].isdigit()
            and parts[0] >= HOLDOUT_END.strftime("%Y%m%d")
        ):
            rows.append((parts[0], float(parts[1]), float(parts[4])))
    df = pd.DataFrame(rows, columns=["d", "mkt_rf", "rf"])
    df.index = pd.to_datetime(df["d"], format="%Y%m%d")
    out = pd.DataFrame({"r": (df["mkt_rf"] + df["rf"]) / 100, "rf": df["rf"] / 100})
    return out


def duck() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET memory_limit='1500MB'")
    con.execute("SET threads=2")
    return con


def spy_returns(con: duckdb.DuckDBPyConnection) -> pd.Series:
    df = con.execute(
        f"select session, adj_close from '{US_DAILY}' where symbol = 'SPY.US' "
        "and not coalesce(adj_imprecise, false) and not coalesce(price_imprecise, false) "
        "order by session"
    ).df()
    s = pd.Series(df["adj_close"].to_numpy(), index=pd.to_datetime(df["session"]))
    return s.pct_change().dropna()


def market(cache: Path, con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Daily total return and cash return; French data, then SPY after its last date."""
    ff = ff_daily(cache)
    spy = spy_returns(con)
    overlap = pd.concat([ff["r"], spy], axis=1, join="inner").dropna()
    print(
        f"French daily ends {ff.index[-1].date()}; corr(French mkt, SPY) "
        f"{overlap.corr().iloc[0, 1]:.4f} over {len(overlap)} common sessions"
    )
    tail = spy[spy.index > ff.index[-1]]
    dgs3mo = fred(cache, "DGS3MO")
    rf_tail = (
        dgs3mo.reindex(dgs3mo.index.union(tail.index)).ffill().reindex(tail.index)
        / 100
        / 252
    )
    out = pd.concat([ff, pd.DataFrame({"r": tail, "rf": rf_tail})]).sort_index()
    out["tr"] = (1 + out["r"]).cumprod()
    return out


def known_next_session(s: pd.Series, sessions: pd.DatetimeIndex) -> pd.Series:
    """A FRED daily value dated d is usable at the close of the first session after d, i.e. at
    session t the latest value dated strictly before t is known."""
    pos = s.index.searchsorted(sessions, side="left") - 1
    vals = np.where(pos >= 0, s.to_numpy()[np.maximum(pos, 0)], np.nan)
    return pd.Series(vals, index=sessions, name=s.name)


# ---------------------------------------------------------------- breadth from constituents


def breadth(con: duckdb.DuckDBPyConnection, n_top: int = TOP_N) -> pd.DataFrame:
    """% of a point-in-time top-N universe above its own 200-day SMA, and advancers/decliners.

    Universe: common stocks ranked by market cap at each month-end session (tradable rows with
    no price/adjustment flags), effective from the next session to the next month-end. Keyed by
    instrument_id: a ticker can map to several instruments (reused tickers, stitched histories),
    so keying by symbol would duplicate members and mix different companies' prices.
    """
    members = con.execute(
        f"""
        with me as (
            select max(session) as s from (select distinct session from '{US_DAILY}')
            group by year(session), month(session)
        ), cs as (
            select distinct instrument_id from '{US_INSTR}'
            where security_type = 'Common Stock'
        )
        select d.instrument_id, d.session
        from '{US_DAILY}' d join me on d.session = me.s join cs using (instrument_id)
        where d.tradable and d.market_cap > 0 and d.adj_close > 0
          and not coalesce(d.price_imprecise, false) and not coalesce(d.adj_imprecise, false)
        qualify row_number() over (partition by d.session order by d.market_cap desc) <= {n_top}
        """
    ).df()
    members["session"] = pd.to_datetime(members["session"])
    symbols = pd.DataFrame({"instrument_id": sorted(members["instrument_id"].unique())})
    symbols["sid"] = np.arange(len(symbols), dtype=np.int32)
    con.register("syms", symbols)
    px = con.execute(
        f"""
        select s.sid, d.session,
               case when coalesce(d.price_imprecise, false) or coalesce(d.adj_imprecise, false)
                    then null else d.adj_close end as px
        from '{US_DAILY}' d join syms s using (instrument_id)
        """
    ).df()
    con.unregister("syms")
    sessions = pd.DatetimeIndex(sorted(pd.to_datetime(px["session"]).unique()))
    rows = sessions.get_indexer(pd.to_datetime(px["session"]))
    p = np.full((len(sessions), len(symbols)), np.nan)
    p[rows, px["sid"].to_numpy()] = px["px"].to_numpy(dtype=float)
    del px
    pw = pd.DataFrame(p, index=sessions)
    sma = pw.rolling(200, min_periods=190).mean().to_numpy()
    ret = (pw / pw.shift(1) - 1).to_numpy()
    # Membership matrix: ranking at month-end m applies to sessions in (m, next m].
    mem = np.zeros_like(p, dtype=bool)
    sid_of = dict(zip(symbols["instrument_id"], symbols["sid"]))
    rank_dates = sorted(members["session"].unique())
    for i, m in enumerate(rank_dates):
        lo = sessions.searchsorted(m, side="right")
        hi = (
            sessions.searchsorted(rank_dates[i + 1], side="right")
            if i + 1 < len(rank_dates)
            else len(sessions)
        )
        cols = [
            sid_of[s] for s in members.loc[members["session"] == m, "instrument_id"]
        ]
        mem[lo:hi, cols] = True
    np.seterr(invalid="ignore", divide="ignore")
    valid = mem & ~np.isnan(p) & ~np.isnan(sma)
    above = valid & (p > np.where(np.isnan(sma), np.inf, sma))
    with np.errstate(invalid="ignore"):
        adv = (mem & (ret > 0)).sum(1)
        dec = (mem & (ret < 0)).sum(1)
    out = pd.DataFrame(
        {
            "n_universe": mem.sum(1),
            "n_valid": valid.sum(1),
            "pct200": np.where(valid.sum(1) > 0, above.sum(1) / valid.sum(1), np.nan),
            "adv": adv,
            "dec": dec,
        },
        index=sessions,
    )
    out.loc[out["n_valid"] < 0.8 * n_top, "pct200"] = np.nan
    return out


# ---------------------------------------------------------------- signal building blocks


def period_end_mask(idx: pd.DatetimeIndex, freq: str) -> np.ndarray:
    """True on the last session of each month ('M') or week ('W')."""
    key = idx.to_period("M" if freq == "M" else "W-FRI")
    s = pd.Series(idx, index=idx)
    return (s.groupby(key).transform("max") == s).to_numpy()


def next_month_end_index(me: np.ndarray) -> np.ndarray:
    """For each position, the index of the first month-end session strictly after it."""
    out = np.full(len(me), len(me), dtype=np.int64)
    nxt = len(me)
    for i in range(len(me) - 1, -1, -1):
        out[i] = nxt
        if me[i]:
            nxt = i
    return out


def hold_between_checks(values: pd.Series, check: np.ndarray) -> pd.Series:
    """Evaluate a decision only on check days and hold it in between."""
    return values.where(check).ffill()


def band_state(gap: pd.Series, band: float, check: np.ndarray) -> pd.Series:
    """Trend state with hysteresis: off below -band, back on above +band, only on check days."""
    g = gap.to_numpy()
    out = np.ones(len(g))
    state = 1.0
    for i in range(len(g)):
        if check[i] and not math.isnan(g[i]):
            if state == 1.0 and g[i] < -band:
                state = 0.0
            elif state == 0.0 and g[i] > band:
                state = 1.0
        out[i] = state
    return pd.Series(out, index=gap.index)


def hysteresis_alert(x: pd.Series, enter: float, stay: float) -> pd.Series:
    """Alert on when x >= enter, stays on while x >= stay; a missing value keeps the state."""
    v = x.to_numpy()
    out = np.zeros(len(v), dtype=bool)
    on = False
    for i in range(len(v)):
        if not math.isnan(v[i]):
            on = v[i] >= enter or (on and v[i] >= stay)
        out[i] = on
    return pd.Series(out, index=x.index)


def apply_band(w: pd.Series, band: float = VOL_BAND) -> pd.Series:
    """Trade a continuous target only when it moves more than `band` from the held weight."""
    v = w.to_numpy()
    out = np.empty(len(v))
    cur = np.nan
    for i in range(len(v)):
        if math.isnan(cur) or (not math.isnan(v[i]) and abs(v[i] - cur) > band):
            cur = v[i]
        out[i] = cur
    return pd.Series(out, index=w.index)


def reentry(
    base: pd.Series, arm: np.ndarray, fire: np.ndarray, me: np.ndarray
) -> pd.Series:
    """Re-entry override: once the base rule is out, an armed trigger sets exposure to 1 until
    the next month-end evaluation. `arm` must be seen (since the exit) before `fire` counts."""
    b = base.to_numpy()
    nxt = next_month_end_index(me)
    out = b.copy()
    armed, until = False, -1
    for i in range(len(b)):
        if b[i] >= 1.0:
            armed, until = False, -1
            continue
        armed = armed or bool(arm[i])
        if until < i and armed and fire[i]:
            until, armed = nxt[i], False
        if i < until:
            out[i] = 1.0
    return pd.Series(out, index=base.index)


def zweig_thrust(adv: pd.Series, dec: pd.Series) -> pd.Series:
    """Zweig breadth thrust: 10-day EMA of adv/(adv+dec) rises from < 0.40 to > 0.615 within
    10 sessions; True only on the first day of the crossing."""
    ratio = adv / (adv + dec).replace(0, np.nan)
    ema = ratio.ewm(span=10, adjust=False).mean()
    low_recent = ema.rolling(11, min_periods=11).min() < 0.40
    cross = (ema > 0.615) & (ema.shift(1) <= 0.615)
    return (cross & low_recent).fillna(False)


# ---------------------------------------------------------------- all rule variants


def build_rules(mkt: pd.DataFrame, cache: Path, br: pd.DataFrame) -> dict:
    idx = mkt.index
    tr = mkt["tr"]
    me = period_end_mask(idx, "M")
    wk = period_end_mask(idx, "W")
    daily = np.ones(len(idx), dtype=bool)

    # Trend
    me_tr = tr[me]
    sma10 = me_tr.rolling(10).mean()
    sma10m = (me_tr > sma10).astype(float).reindex(idx).ffill().fillna(1.0)
    gap200 = tr / tr.rolling(200).mean() - 1
    ma200_d0 = band_state(gap200, 0.0, daily)
    ma200_d = band_state(gap200, 0.01, daily)
    ma200_w = band_state(gap200, 0.01, wk)
    ma200_m = band_state(gap200, 0.01, me)

    # Volatility targeting (realized vol of daily log returns, known at close t)
    lr = np.log1p(mkt["r"])
    vol60 = lr.rolling(60).std() * math.sqrt(252)
    vol20 = lr.rolling(20).std() * math.sqrt(252)
    tgt_exp = vol60.expanding(min_periods=252).median()
    v12_60 = np.minimum(1.0, 0.12 / vol60)
    v12_20 = np.minimum(1.0, 0.12 / vol20)
    vexp_60 = np.minimum(1.0, tgt_exp / vol60)

    # VIX, VIX3M and credit, usable the session after their date
    vix = known_next_session(fred(cache, "VIXCLS"), idx)
    vxv = known_next_session(fred(cache, "VXVCLS"), idx)
    ts_ratio = vix / vxv
    vix_panic = hysteresis_alert(vix, 30.0, 25.0)
    baa = known_next_session(fred(cache, "BAA10Y"), idx)
    credit63 = baa - baa.shift(63)
    dd_run = tr / tr.cummax() - 1
    opp = ((dd_run <= -0.20) | (vix >= 30)).to_numpy()

    # Breadth (local constituents), known at close t
    b = br.reindex(idx)
    b[["pct200"]] = b[["pct200"]].ffill(limit=3)
    pct200 = b["pct200"]
    near_high = tr >= 0.95 * tr.rolling(252).max()
    divergence = near_high & (pct200 < 0.50)
    thrust = zweig_thrust(b["adv"], b["dec"])

    half = 0.5 + 0.5 * sma10m  # risk-off weight 0.5
    credit_up = (credit63 <= 0).astype(float).where(credit63.notna())
    credit_confirm = hold_between_checks(
        1.0 - ((sma10m == 0) & (credit63 > 0)).astype(float), me
    )
    credit_vote = hold_between_checks((sma10m + credit_up.fillna(1.0)) / 2, me)
    ts_arm = (ts_ratio > 1).to_numpy()
    ts_fire = (ts_ratio < 0.9).to_numpy()
    always = np.ones(len(idx), dtype=bool)
    sma10m_tsre = reentry(sma10m, ts_arm, ts_fire, me)

    rules = {
        "L01": ("buy & hold", pd.Series(1.0, index=idx), LONG_START, None),
        "L02": ("sma10m (10-month SMA, monthly)", sma10m, LONG_START, "L01"),
        "L03": ("200d no band, daily", ma200_d0, LONG_START, "L01"),
        "L04": ("200d ±1%, daily (ma200_d)", ma200_d, LONG_START, "L01"),
        "L05": ("200d ±1%, weekly", ma200_w, LONG_START, "L01"),
        "L06": ("200d ±1%, monthly", ma200_m, LONG_START, "L01"),
        "L07": ("sma10m, risk-off 0.5", half, LONG_START, "L02"),
        "L08": ("vol target 12% (60d) alone", apply_band(v12_60), LONG_START, "L01"),
        "L09": ("vol target 12% (20d) alone", apply_band(v12_20), LONG_START, "L01"),
        "L10": (
            "vol target expanding (60d) alone",
            apply_band(vexp_60),
            LONG_START,
            "L01",
        ),
        "L11": ("sma10m x vol12", apply_band(sma10m * v12_60), LONG_START, "L02"),
        "L12": (
            "sma10m x vol-expanding",
            apply_band(sma10m * vexp_60),
            LONG_START,
            "L02",
        ),
        "L13": ("sma10m(0.5) x vol12", apply_band(half * v12_60), LONG_START, "L02"),
        "L14": ("ma200_d x vol12", apply_band(ma200_d * v12_60), LONG_START, "L04"),
        "L15": (
            "sma10m x 0.5 if VIX panic",
            sma10m * np.where(vix_panic, 0.5, 1.0),
            LONG_START,
            "L02",
        ),
        "L16": ("sma10m, credit confirms exit", credit_confirm, LONG_START, "L02"),
        "L17": ("sma10m + credit vote", credit_vote, LONG_START, "L02"),
        "L18": (
            "sma10m + override dd>=20% or VIX>=30",
            sma10m.where(~opp, 1.0),
            LONG_START,
            "L02",
        ),
        "L19": (
            "ma200_d + override (us_exposure@1 w/o HY)",
            ma200_d.where(~opp, 1.0),
            LONG_START,
            "L04",
        ),
        "V01": (
            "sma10m x 0.5 if VIX/VIX3M>1",
            sma10m * np.where(ts_ratio > 1, 0.5, 1.0),
            VIX3M_START,
            "L02",
        ),
        "V02": ("sma10m + VIX-TS re-entry", sma10m_tsre, VIX3M_START, "L02"),
        "V03": (
            "ma200_d + VIX-TS re-entry",
            reentry(ma200_d, ts_arm, ts_fire, me),
            VIX3M_START,
            "L04",
        ),
        "B01": (
            "breadth >= 50% alone, weekly",
            hold_between_checks((pct200 >= 0.5).astype(float).where(pct200.notna()), wk)
            .ffill()
            .fillna(1.0),
            BREADTH_START,
            "L01",
        ),
        "B02": (
            "sma10m x 0.5 if breadth < 50% (weekly)",
            sma10m
            * hold_between_checks(
                pd.Series(np.where(pct200 < 0.5, 0.5, 1.0), index=idx).where(
                    pct200.notna()
                ),
                wk,
            ).fillna(1.0),
            BREADTH_START,
            "L02",
        ),
        "B03": (
            "sma10m x 0.5 if divergence",
            sma10m * np.where(divergence, 0.5, 1.0),
            BREADTH_START,
            "L02",
        ),
        "B04": (
            "buy&hold x 0.5 if divergence",
            pd.Series(np.where(divergence, 0.5, 1.0), index=idx),
            BREADTH_START,
            "L01",
        ),
        "B05": (
            "sma10m + Zweig thrust re-entry",
            reentry(sma10m, always, thrust.to_numpy(), me),
            BREADTH_START,
            "L02",
        ),
        "B06": (
            "ma200_d + Zweig thrust re-entry",
            reentry(ma200_d, always, thrust.to_numpy(), me),
            BREADTH_START,
            "L04",
        ),
        "C01": (
            "sma10m x vol12 + VIX-TS re-entry",
            apply_band(sma10m_tsre * v12_60),
            VIX3M_START,
            "L02",
        ),
        "C02": (
            "sma10m x vol12 x 0.5 if divergence",
            apply_band(sma10m * v12_60 * np.where(divergence, 0.5, 1.0)),
            BREADTH_START,
            "L02",
        ),
    }
    state = pd.DataFrame(
        {
            "tr": tr,
            "sma10m": sma10m,
            "me_gap10": (me_tr / sma10 - 1).reindex(idx).ffill(),
            "gap200": gap200,
            "ma200_d": ma200_d,
            "dd_run": dd_run,
            "dd_252": tr / tr.rolling(252).max() - 1,
            "vol20": vol20,
            "vol60": vol60,
            "v12_60": v12_60,
            "vix": vix,
            "vix_raw": fred(cache, "VIXCLS").reindex(idx),
            "vxv_raw": fred(cache, "VXVCLS").reindex(idx),
            "ts_ratio": ts_ratio,
            "vix_panic": vix_panic,
            "baa": baa,
            "credit63": credit63,
            "pct200": pct200,
            "divergence": divergence,
            "thrust": thrust,
            "n_valid": b["n_valid"],
        }
    )
    return rules, state


# ---------------------------------------------------------------- backtest and statistics


def sharpe(x: np.ndarray) -> float:
    return float(x.mean() / x.std(ddof=1) * math.sqrt(252))


def monthly_sharpe(ex: pd.Series) -> float:
    """Sharpe of monthly compounded excess returns (comparable with the earlier monthly probe)."""
    m = np.log1p(ex).resample("ME").sum()
    m = np.expm1(m)
    return float(m.mean() / m.std(ddof=1) * math.sqrt(12))


def maxdd(total: np.ndarray) -> float:
    w = np.cumprod(1 + total)
    return float((w / np.maximum.accumulate(w) - 1).min())


def simulate(
    w_dec: pd.Series, mkt: pd.DataFrame, start: str, lag: int = 2
) -> pd.DataFrame:
    """Held weight = decision two sessions earlier (decide at t, trade at t+1 close)."""
    held = w_dec.shift(lag).loc[start:]
    m = mkt.loc[held.index]
    trade = held.diff().abs().fillna(0.0)
    ret = held * m["r"] + (1 - held) * m["rf"] - COST * trade
    return pd.DataFrame(
        {"held": held, "ret": ret, "ex": ret - m["rf"], "trade": held.diff().fillna(0)}
    )


def whipsaws(dw: np.ndarray) -> tuple[int, int]:
    pos = np.flatnonzero(np.abs(dw) > 1e-12)
    n = 0
    for a, b in itertools.pairwise(pos):
        if b - a <= WHIPSAW_DAYS and np.sign(dw[a]) != np.sign(dw[b]):
            n += 1
    return len(pos), n


def stats(sim: pd.DataFrame) -> dict:
    years = len(sim) / 252
    turnover = sim["trade"].abs().sum() / years
    n_trades, n_whip = whipsaws(sim["trade"].to_numpy())
    return {
        "ann_ret_%": 100 * ((1 + sim["ret"]).prod() ** (1 / years) - 1),
        "vol_%": 100 * sim["ret"].std() * math.sqrt(252),
        "sharpe": sharpe(sim["ex"].to_numpy()),
        "sharpe_m": monthly_sharpe(sim["ex"]),
        "maxdd_%": 100 * maxdd(sim["ret"].to_numpy()),
        "avg_expo": sim["held"].mean(),
        "turnover/yr": turnover,
        "trades": n_trades,
        "whipsaws": n_whip,
        "cost_%/yr": 100 * COST * turnover,
    }


def boot_sharpe_diff(a: np.ndarray, b: np.ndarray, seed: int = 7) -> tuple:
    """Circular block bootstrap of Sharpe(a) - Sharpe(b) on paired daily excess returns."""
    n = len(a)
    rng = np.random.default_rng(seed)
    nblocks = math.ceil(n / BOOT_BLOCK)
    diffs = []
    for chunk in range(0, BOOT_REPS, 250):
        reps = min(250, BOOT_REPS - chunk)
        starts = rng.integers(0, n, size=(reps, nblocks))
        ix = (starts[:, :, None] + np.arange(BOOT_BLOCK)).reshape(reps, -1)[:, :n] % n
        xa, xb = a[ix], b[ix]
        sa = xa.mean(1) / xa.std(1, ddof=1)
        sb = xb.mean(1) / xb.std(1, ddof=1)
        diffs.append((sa - sb) * math.sqrt(252))
    d = np.concatenate(diffs)
    point = sharpe(a) - sharpe(b)
    lo, hi = np.percentile(d, [2.5, 97.5])
    return point, lo, hi, float((d <= 0).mean())


def md(df: pd.DataFrame, digits: int = 2) -> str:
    """Markdown table without extra dependencies."""
    cols = [df.index.name or ""] + list(df.columns)
    lines = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    for i, row in df.iterrows():
        cells = []
        for v in row:
            if isinstance(v, float):
                cells.append("" if math.isnan(v) else f"{v:.{digits}f}")
            else:
                cells.append(str(v))
        lines.append("| " + " | ".join([str(i)] + cells) + " |")
    return "\n".join(lines)


def evaluate(rules: dict, mkt: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    sims = {}
    rows, sub_rows = [], []
    for rid, (name, w, start, comp) in rules.items():
        sim = simulate(w, mkt, start)
        sims[rid] = sim
        row = {"id": rid, "rule": name, "from": sim.index[0].strftime("%Y-%m")}
        row.update(stats(sim))
        if comp is not None:
            base = simulate(rules[comp][1], mkt, start)
            point, lo, hi, p0 = boot_sharpe_diff(
                sim["ex"].to_numpy(), base["ex"].to_numpy()
            )
            row.update(
                {
                    "vs": comp,
                    "comp_sharpe": sharpe(base["ex"].to_numpy()),
                    "comp_maxdd_%": 100 * maxdd(base["ret"].to_numpy()),
                    "dSharpe": point,
                    "ci_lo": lo,
                    "ci_hi": hi,
                    "P(d<=0)": p0,
                }
            )
            for label, a, z in SUBPERIODS:
                s_sub, b_sub = sim.loc[a:z], base.loc[a:z]
                if len(s_sub) < 252:
                    continue
                pt, lo2, hi2, _ = boot_sharpe_diff(
                    s_sub["ex"].to_numpy(), b_sub["ex"].to_numpy()
                )
                sub_rows.append(
                    {
                        "id": rid,
                        "period": label,
                        "span": f"{s_sub.index[0]:%Y-%m}..{s_sub.index[-1]:%Y-%m}",
                        "sharpe": sharpe(s_sub["ex"].to_numpy()),
                        "comp": sharpe(b_sub["ex"].to_numpy()),
                        "d": pt,
                        "lo": lo2,
                        "hi": hi2,
                        "maxdd_%": 100 * maxdd(s_sub["ret"].to_numpy()),
                        "comp_maxdd_%": 100 * maxdd(b_sub["ret"].to_numpy()),
                    }
                )
        rows.append(row)
    return pd.DataFrame(rows).set_index("id"), pd.DataFrame(sub_rows), sims


def episodes(sims: dict, ids: list[str]) -> pd.DataFrame:
    rows = []
    for label, a, z in EPISODES:
        bh = sims["L01"].loc[a:z]
        for rid in ids:
            s = sims[rid].loc[a:z]
            if s.empty:
                continue
            h = s["held"]
            start = h.iloc[0]
            below = h[h < start - 1e-9]
            cut = below.index[0] if len(below) else None
            back = None
            if cut is not None:
                after = h.loc[cut:]
                rec = after[after >= start - 1e-9]
                back = rec.index[0] if len(rec) else None
            rows.append(
                {
                    "episode": label,
                    "id": rid,
                    "ret_%": 100 * ((1 + s["ret"]).prod() - 1),
                    "bh_%": 100 * ((1 + bh["ret"]).prod() - 1),
                    "start_w": start,
                    "min_w": h.min(),
                    "first_cut": cut.strftime("%Y-%m-%d") if cut is not None else "-",
                    "back_to_start": back.strftime("%Y-%m-%d")
                    if back is not None
                    else "-",
                    "end_w": h.iloc[-1],
                }
            )
    return pd.DataFrame(rows)


def label_table(state: pd.DataFrame, mkt: pd.DataFrame) -> pd.DataFrame:
    """Forward 21-session excess return (annualized) and realized vol by state label."""
    ex = np.log1p(mkt["r"]) - np.log1p(mkt["rf"])
    cum = ex.cumsum()
    fwd = (cum.shift(-21) - cum) * 252 / 21
    fvol = mkt["r"].rolling(21).std().shift(-21) * math.sqrt(252)
    defs = {
        "trend (sma10m)": (
            state["sma10m"].map({1.0: "up", 0.0: "down"}),
            LONG_START,
        ),
        "VIX level": (
            pd.cut(
                state["vix"],
                [0, 15, 20, 30, 999],
                labels=["<15", "15-20", "20-30", ">=30"],
            ),
            LONG_START,
        ),
        "VIX/VIX3M": (
            pd.cut(state["ts_ratio"], [0, 0.9, 1.0, 9], labels=["<0.9", "0.9-1", ">1"]),
            VIX3M_START,
        ),
        "BAA10Y 63d chg": (
            pd.cut(state["credit63"], [-9, 0, 0.5, 9], labels=["<0", "0-0.5", ">0.5"]),
            LONG_START,
        ),
        "breadth %>200d": (
            pd.cut(
                state["pct200"],
                [-0.01, 0.2, 0.5, 0.7, 1.01],
                labels=["<20", "20-50", "50-70", ">70"],
            ),
            BREADTH_START,
        ),
        "divergence alert": (
            state["divergence"]
            .map({True: "on", False: "off"})
            .where(state["pct200"].notna()),
            BREADTH_START,
        ),
    }
    rows = []
    for name, (lab, start) in defs.items():
        d = pd.DataFrame({"lab": lab, "fwd": fwd, "fvol": fvol}).loc[start:].dropna()
        for k, g in d.groupby("lab", observed=True):
            rows.append(
                {
                    "label": name,
                    "state": str(k),
                    "days": len(g),
                    "share_%": 100 * len(g) / len(d),
                    "fwd21_ex_ann_%": 100 * g["fwd"].mean(),
                    "fwd21_vol_%": 100 * g["fvol"].mean(),
                    "P(fwd21<0)": (g["fwd"] < 0).mean(),
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- main


def current_state(state: pd.DataFrame, rules: dict, mkt: pd.DataFrame) -> None:
    last = state.dropna(subset=["tr"]).index[-1]
    s = state.loc[last]
    thr = state["thrust"][state["thrust"]]
    last_thrust = thr.index[-1].date() if len(thr) else None
    last_ts_stress = state.index[state["ts_ratio"] > 1]
    print(f"\n=== CURRENT STATE (latest session {last.date()}) ===")
    print(
        f"trend: month-end TR vs 10-month SMA {100 * s['me_gap10']:+.1f}% -> sma10m "
        f"{'UP' if s['sma10m'] == 1 else 'DOWN'}; live 200d gap {100 * s['gap200']:+.1f}% "
        f"-> ma200_d {'ON' if s['ma200_d'] == 1 else 'OFF'}; drawdown from 252d high "
        f"{100 * s['dd_252']:.1f}%"
    )
    print(
        f"breadth: {100 * s['pct200']:.0f}% of top-{TOP_N} above 200d "
        f"({int(s['n_valid'])} valid); divergence alert "
        f"{'ON' if s['divergence'] else 'off'}; last Zweig thrust {last_thrust}"
    )
    print(
        f"volatility: VIX {s['vix']:.1f} (known value, dated previous session); VIX/VIX3M "
        f"{s['ts_ratio']:.2f}; panic alert {'ON' if s['vix_panic'] else 'off'}; last "
        f"backwardation {last_ts_stress[-1].date() if len(last_ts_stress) else None}; "
        f"realized vol 20d {100 * s['vol20']:.1f}% / 60d {100 * s['vol60']:.1f}%"
    )
    print(
        f"same-day FRED values for {last.date()} (usable from the next session): VIX "
        f"{s['vix_raw']:.2f}, VIX/VIX3M {s['vix_raw'] / s['vxv_raw']:.2f}"
    )
    print(
        f"credit: BAA-10Y {s['baa']:.2f} pp, 63-session change {s['credit63']:+.2f} pp "
        f"({'widening' if s['credit63'] > 0 else 'tightening/flat'})"
    )
    if last != last + pd.offsets.MonthEnd(0):
        print(
            f"note: {last.date()} is the last session in the data, not the calendar month-end "
            f"({(last + pd.offsets.MonthEnd(0)).date()}); monthly rules treat it as month-end, "
            "so the monthly decision below is provisional until the real month-end close."
        )
    for rid in (BEST_RULE, *CANDIDATES):
        name, w, _, _ = rules[rid]
        tag = "suggested exposure" if rid == BEST_RULE else "candidate (not adopted)"
        print(
            f"{tag} under {rid} ({name}): decision at close {last.date()} = {w.loc[last]:.2f}"
        )
    if s["sma10m"] == 0:
        up_days = state.index[state["sma10m"] == 1]
        since = state.loc[up_days[-1] :].iloc[1:] if len(up_days) else state
        armed = bool((since["ts_ratio"] > 1).any())
        print(
            f"VIX-TS re-entry (V02/C01): trend out since {since.index[0].date()}; "
            f"{'ARMED (VIX/VIX3M was > 1 since the exit)' if armed else 'not armed'}; "
            "fires when VIX/VIX3M < 0.9, exposure 1 until the next month-end"
        )


def main() -> None:
    cache = Path(sys.argv[1])
    fetch(cache)
    con = duck()
    mkt = market(cache, con)
    print(f"Market series {mkt.index[0].date()} .. {mkt.index[-1].date()}")
    br = breadth(con)
    con.close()
    cover = br.loc[BREADTH_START:]
    print(
        f"Breadth universe: top-{TOP_N}; valid members per day min {cover['n_valid'].min()}, "
        f"median {cover['n_valid'].median():.0f}; pct200 from "
        f"{br['pct200'].first_valid_index().date()}"
    )
    rules, state = build_rules(mkt, cache, br)
    print(f"Rule variants: {len(rules)}")

    table, sub, sims = evaluate(rules, mkt)
    main_cols = [
        "rule",
        "from",
        "ann_ret_%",
        "vol_%",
        "sharpe",
        "sharpe_m",
        "maxdd_%",
        "avg_expo",
        "turnover/yr",
        "trades",
        "whipsaws",
        "cost_%/yr",
    ]
    print("\n=== Performance (net of 10 bp one-way) ===")
    print(md(table[main_cols]))
    comp_cols = [
        "vs",
        "comp_sharpe",
        "dSharpe",
        "ci_lo",
        "ci_hi",
        "P(d<=0)",
        "comp_maxdd_%",
    ]
    print("\n=== Sharpe difference vs comparator (95% block-bootstrap CI) ===")
    print(md(table.dropna(subset=["vs"])[["rule", "from"] + comp_cols]))
    print("\n=== Subperiods (Sharpe, comparator, difference with 95% CI) ===")
    print(md(sub.set_index("id")))

    ids = ["L01", "L02", "L04", "L06", "L08", "L11", "L13", "L18", "L19"]
    ids += ["V02", "V03", "B03", "B05", "B06", "C01", "C02"]
    print("\n=== Episodes (held exposure; dates are when the position changed) ===")
    print(md(episodes(sims, ids).set_index("episode")))

    print(
        "\n=== State labels: forward 21-session outcomes (descriptive, overlapping) ==="
    )
    print(md(label_table(state, mkt).set_index("label")))

    print("\n=== Extra comparisons (same sample, not new rules) ===")
    extra = [("L06", "L02"), ("L06", "L04"), ("L05", "L04"), ("L11", "L01")]
    extra += [("V02", "L01"), ("V03", "L01"), ("C01", "L01")]
    for a, b in extra:
        start = max(sims[a].index[0], sims[b].index[0])
        xa, xb = sims[a].loc[start:], sims[b].loc[start:]
        pt, lo, hi, p0 = boot_sharpe_diff(xa["ex"].to_numpy(), xb["ex"].to_numpy())
        print(
            f"{a} vs {b} from {start:%Y-%m}: dSharpe {pt:+.2f} [{lo:+.2f}, {hi:+.2f}] "
            f"P(d<=0) {p0:.3f}"
        )

    print(
        "\nReconciliation with the earlier monthly probe (trade at the decision close):"
    )
    for rid in ("L01", "L02"):
        st = stats(simulate(rules[rid][1], mkt, LONG_START, lag=1))
        print(
            f"{rid} lag 1: Sharpe daily {st['sharpe']:.2f}, monthly {st['sharpe_m']:.2f}, "
            f"maxdd {st['maxdd_%']:.1f}%"
        )

    print(
        "\n=== Where the VIX-TS re-entry gain comes from (excess return diff, % per year) ==="
    )
    rows = {}
    for a, b in (("V02", "L02"), ("V03", "L04"), ("B05", "L02"), ("L18", "L02")):
        start = sims[a].index[0]
        d = sims[a]["ex"] - sims[b]["ex"].loc[start:]
        rows[f"{a}-{b}"] = 100 * d.groupby(d.index.year).sum()
    yearly = pd.DataFrame(rows)
    yearly.index.name = "year"
    print(md(yearly.loc[2008:]))

    thr = state["thrust"].loc[BREADTH_START:]
    print("\nZweig thrust dates:", [d.date().isoformat() for d in thr[thr].index])
    br_ix = br.reindex(state.index)
    ema = (
        (br_ix["adv"] / (br_ix["adv"] + br_ix["dec"])).ewm(span=10, adjust=False).mean()
    )
    for a, z in (("2020-03-01", "2020-06-30"), ("2025-04-01", "2025-05-31")):
        e = ema.loc[a:z]
        print(
            f"Zweig EMA {a}..{z}: min {e.min():.3f} on {e.idxmin().date()}, "
            f"max {e.max():.3f} on {e.idxmax().date()}"
        )
    div = state["divergence"].loc[BREADTH_START:].astype(int)
    starts = div[(div.diff() == 1)].index
    print("Divergence alert start dates:", [d.date().isoformat() for d in starts])
    on26 = state.loc["2026-01-01":]
    print(
        "Divergence alert days in 2026:",
        [d.date().isoformat() for d in on26.index[on26["divergence"]]],
    )
    ts = (state["ts_ratio"] > 1).loc[VIX3M_START:]
    print(
        "Days with VIX/VIX3M > 1 per year:", ts.groupby(ts.index.year).sum().to_dict()
    )
    print(
        "pct200 at selected dates:",
        {
            d: round(float(state["pct200"].asof(pd.Timestamp(d))), 3)
            for d in (
                "2026-08-14",
                "2026-09-30",
                "2026-10-06",
                "2026-11-17",
                "2026-11-25",
            )
        },
    )
    current_state(state, rules, mkt)


if __name__ == "__main__":
    main()
