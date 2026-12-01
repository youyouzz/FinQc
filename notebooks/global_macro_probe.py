"""Exploratory probe: is a small US liquidity core enough, or does a wide macro composite add value?

NOT preregistered. Every number here is exploratory and must not go into ledger/experiments.
Inputs are public (FRED fredgraph.csv, Ken French monthly factors) plus local ETF closes; the
cache directory holds the downloaded CSVs. Current FRED vintages are used, so revised macro
series (INDPRO, CPI, M2, NFCI...) carry some look-ahead; market-price series do not.

Parts
  A  US monthly: recursive out-of-sample forecasts of next-month excess return (Welch-Goyal style)
     for three predictor sets (core / core+ / wide) and four combiners (OLS, mean of univariate
     forecasts, first principal components, sign vote).
  B  US monthly: rule-based exposure (share of bullish signals with fixed theory signs, no fitting).
  C  Weekly cross-asset structure 2010-2026 from local ETFs: principal components and how much of
     each asset's weekly move the US core (SPY, 2Y, 10Y, dollar) explains.
  D  China / HK monthly: information coefficients of US-core and domestic signals for next-month
     CSI 300 total return, EWH, ASHR, FXI.

Usage (repository root):  .venv/bin/python notebooks/global_macro_probe.py <cache_dir>
"""

from __future__ import annotations

import io
import math
import sys
import zipfile
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import requests

FRED_IDS = [
    "DFF",
    "DGS2",
    "DGS10",
    "TB3MS",
    "BAA",
    "VIXCLS",
    "NFCI",
    "DTWEXM",
    "DTWEXBGS",
    "WTISPLC",
    "PCOPPUSDM",
    "PFOODINDEXM",
    "CPIAUCSL",
    "INDPRO",
    "UNRATE",
    "ICSA",
    "M2SL",
    "WALCL",
    "WTREGEN",
    "RRPONTSYD",
    "DEXCHUS",
]
FF_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip"
US_CLEAN = Path("data/market/us/clean/daily.parquet")
CSI300_TR = Path("data/macro/csindex/H00300")
CN_YIELDS = Path("data/macro/eastmoney/treasury_yields")

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 30)


# ---------------------------------------------------------------- data


def fetch(cache: Path) -> None:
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
    ff = cache / "ff" / "F-F_Research_Data_Factors.csv"
    if not ff.exists():
        ff.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get(FF_URL, timeout=60)
        r.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            ff.write_bytes(z.read("F-F_Research_Data_Factors.csv"))


def fred(cache: Path, sid: str) -> pd.Series:
    d = pd.read_csv(cache / "fred" / f"{sid}.csv", na_values=".")
    d.columns = ["date", "v"]
    return pd.Series(
        d["v"].astype(float).to_numpy(), index=pd.to_datetime(d["date"]), name=sid
    ).dropna()


def month_last(s: pd.Series) -> pd.Series:
    return s.resample("ME").last()


def month_mean(s: pd.Series) -> pd.Series:
    return s.resample("ME").mean()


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


def latest_vintage(directory: Path) -> pd.DataFrame:
    path = max(directory.glob("*.parquet"))
    d = pd.read_parquet(path)
    d.index = pd.to_datetime(d["date"])
    return d.drop(columns="date")


def etf_closes(symbols: list[str]) -> pd.DataFrame:
    con = duckdb.connect()
    con.execute("SET memory_limit='2GB'")
    names = ",".join(f"'{s}.US'" for s in symbols)
    df = con.execute(
        f"select symbol, session, adj_close from '{US_CLEAN}' where symbol in ({names}) "
        "and not coalesce(adj_imprecise, false)"
    ).df()
    wide = df.pivot(index="session", columns="symbol", values="adj_close")
    wide.columns = [c.removesuffix(".US") for c in wide.columns]
    wide.index = pd.to_datetime(wide.index)
    return wide.sort_index()


# ---------------------------------------------------------------- US monthly signals


def us_signals(cache: Path, ff: pd.DataFrame) -> pd.DataFrame:
    """Signals at month end t, all known by then. Columns are oriented so that larger = more
    bullish under the textbook sign; Part A's regressions ignore the orientation."""

    def f(sid: str) -> pd.Series:
        return fred(cache, sid)

    last_month = pd.Timestamp.today().normalize() - pd.offsets.MonthEnd(1)
    out = pd.DataFrame(index=pd.date_range(ff.index[0], last_month, freq="ME"))
    tr = (1 + ff["mkt_rf"] + ff["rf"]).cumprod().reindex(out.index)
    # core: equity trend, long yield, policy rate
    out["eq_trend"] = tr / tr.rolling(10).mean() - 1
    y10 = month_last(f("DGS10"))
    out["y10_6m"] = -(y10 - y10.shift(6))
    fedfunds = month_last(f("DFF"))
    out["ff_12m"] = -(fedfunds - fedfunds.shift(12))
    # core+: credit, volatility, curve
    credit = month_mean(f("BAA")) - month_mean(f("DGS10"))
    out["credit_3m"] = -(credit - credit.shift(3))
    vix = month_last(f("VIXCLS"))
    out["vix_dev"] = -(vix / vix.rolling(12).mean() - 1)
    out["term"] = y10 - month_mean(f("TB3MS"))
    # wide: dollar, commodities, financial conditions, real economy, money, Fed balance sheet
    # Major-currency index to 2006
    old, new = month_last(f("DTWEXM")), month_last(f("DTWEXBGS"))
    idx = old.index.union(new.index)
    chg = (
        np.log(old)
        .diff()
        .reindex(idx)
        .where(idx < "2006-02-01", np.log(new).diff().reindex(idx))
    )
    dollar = np.exp(chg.fillna(0).cumsum())
    out["dollar_6m"] = -(dollar / dollar.shift(6) - 1)
    # Monthly average, published after month end
    oil = month_mean(f("WTISPLC")).shift(1)
    out["oil_6m"] = -(oil / oil.shift(6) - 1)
    copper = month_mean(f("PCOPPUSDM")).shift(1)
    out["copper_6m"] = copper / copper.shift(6) - 1
    food = month_mean(f("PFOODINDEXM")).shift(1)
    out["food_6m"] = -(food / food.shift(6) - 1)
    nfci = f("NFCI")
    # Week ending Friday, released next Wednesday
    nfci.index = nfci.index + pd.Timedelta(days=5)
    nfci = month_last(nfci)
    out["nfci_3m"] = -(nfci - nfci.shift(3))
    cpi = month_mean(f("CPIAUCSL")).shift(1)
    infl = cpi / cpi.shift(12) - 1
    out["infl_6m"] = -(infl - infl.shift(6))
    ip = month_mean(f("INDPRO")).shift(1)
    out["ip_yoy"] = ip / ip.shift(12) - 1
    un = month_mean(f("UNRATE")).shift(1)
    un3 = un.rolling(3).mean()
    out["sahm"] = -(un3 - un3.rolling(12).min())
    claims = f("ICSA")
    claims.index = claims.index + pd.Timedelta(days=5)
    claims = month_mean(claims)
    out["claims_yoy"] = -(claims / claims.shift(12) - 1)
    m2 = month_mean(f("M2SL")).shift(2)
    out["m2_real"] = (m2 / m2.shift(12) - 1) - infl
    walcl, tga = f("WALCL"), f("WTREGEN")  # millions of dollars
    # Billions -> millions
    rrp = 1000 * f("RRPONTSYD").resample("W-WED").last().reindex(
        walcl.index, method="ffill"
    ).fillna(0)
    netliq = month_last(walcl - tga.reindex(walcl.index) - rrp)
    out["netliq_6m"] = netliq / netliq.shift(6) - 1
    return out


CORE = ["eq_trend", "y10_6m", "ff_12m"]
CORE_PLUS = CORE + ["credit_3m", "vix_dev", "term"]
WIDE = CORE_PLUS + [
    "dollar_6m",
    "oil_6m",
    "copper_6m",
    "food_6m",
    "nfci_3m",
    "infl_6m",
    "ip_yoy",
    "sahm",
    "claims_yoy",
    "m2_real",
]


# ---------------------------------------------------------------- Part A: OOS forecasting


def ols_fit(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    a = np.column_stack([np.ones(len(x)), x])
    return np.linalg.lstsq(a, y, rcond=None)[0]


def ols_pred(beta: np.ndarray, x: np.ndarray) -> float:
    return float(beta[0] + x @ beta[1:])


def forecast(
    method: str, xt: np.ndarray, yt: np.ndarray, xnow: np.ndarray, k: int = 2
) -> float:
    if method == "ols":
        return ols_pred(ols_fit(xt, yt), xnow)
    if method == "combo":  # Rapach-Strauss-Zhou mean of univariate forecasts
        return float(
            np.mean(
                [
                    ols_pred(ols_fit(xt[:, [j]], yt), xnow[[j]])
                    for j in range(xt.shape[1])
                ]
            )
        )
    if method == "pca":
        mu, sd = xt.mean(0), xt.std(0)
        sd[sd == 0] = 1
        z = (xt - mu) / sd
        _, _, vt = np.linalg.svd(z, full_matrices=False)
        load = vt[: min(k, z.shape[1])].T
        return ols_pred(ols_fit(z @ load, yt), ((xnow - mu) / sd) @ load)
    raise ValueError(method)


def clark_west_p(y: np.ndarray, f_bench: np.ndarray, f_model: np.ndarray) -> float:
    adj = (y - f_bench) ** 2 - ((y - f_model) ** 2 - (f_bench - f_model) ** 2)
    t = adj.mean() / (adj.std(ddof=1) / math.sqrt(len(adj)))
    return 0.5 * math.erfc(t / math.sqrt(2))


SETS = (("trend", ["eq_trend"]), ("core", CORE), ("core+", CORE_PLUS), ("wide", WIDE))


def part_a(
    sig: pd.DataFrame,
    ff: pd.DataFrame,
    oos_start: str,
    train_start: str,
    sets: tuple = SETS,
) -> pd.DataFrame:
    target = ff["mkt_rf"].shift(-1)  # return of month t+1 aligned to t
    rows = []
    for set_name, cols in sets:
        data = pd.concat([sig[cols], target.rename("y")], axis=1).loc[train_start:]
        data = data.dropna(subset=cols + ["y"])
        dates = data.loc[oos_start:].index
        for method in ("ols",) if len(cols) == 1 else ("ols", "combo", "pca"):
            ys, fb, fm = [], [], []
            for t in dates:
                train = data.loc[:t].iloc[:-1].dropna()
                xt, yt = train[cols].to_numpy(), train["y"].to_numpy()
                fm.append(
                    forecast(method, xt, yt, data.loc[t, cols].to_numpy(dtype=float))
                )
                fb.append(yt.mean())
                ys.append(data.loc[t, "y"])
            ys, fb, fm = map(np.asarray, (ys, fb, fm))
            r2 = 1 - ((ys - fm) ** 2).sum() / ((ys - fb) ** 2).sum()
            rf = ff["rf"].shift(-1).reindex(dates).to_numpy()
            # Sign timing: hold the market when the forecast is positive
            w = (fm > 0).astype(float)
            strat, bh = w * ys + rf, ys + rf
            rows.append(
                {
                    "set": set_name,
                    "n_signals": len(cols),
                    "method": method,
                    "train_from": data.index[0].strftime("%Y-%m"),
                    "oos_months": len(ys),
                    "oos_r2_%": 100 * r2,
                    "cw_p": clark_west_p(ys, fb, fm),
                    "time_in_mkt": w.mean(),
                    "sharpe": sharpe(strat - rf),
                    "sharpe_bh": sharpe(bh - rf),
                    "maxdd": maxdd(strat),
                    "maxdd_bh": maxdd(bh),
                }
            )
    return pd.DataFrame(rows)


def sharpe(x: np.ndarray | pd.Series) -> float:
    x = np.asarray(x, dtype=float)
    return float(x.mean() / x.std(ddof=1) * math.sqrt(12))


def maxdd(total: np.ndarray | pd.Series) -> float:
    w = np.cumprod(1 + np.asarray(total, dtype=float))
    return float((w / np.maximum.accumulate(w) - 1).min())


# ---------------------------------------------------------------- Part B: rule-based exposure


def part_b(sig: pd.DataFrame, ff: pd.DataFrame, start: str) -> pd.DataFrame:
    """Exposure = share of signals on the bullish side of zero (term: curve not inverted;
    sahm: rise < 0.5pp). No parameters are estimated."""
    bull = (sig > 0).astype(float).where(sig.notna())
    bull["sahm"] = (sig["sahm"] > -0.5).astype(float).where(sig["sahm"].notna())
    nxt_ex, nxt_rf = ff["mkt_rf"].shift(-1), ff["rf"].shift(-1)
    rows = []
    variants = {
        "buy&hold": None,
        "trend only": ["eq_trend"],
        "core vote": CORE,
        "core+ vote": CORE_PLUS,
        "wide vote": WIDE,
    }
    for name, cols in variants.items():
        for mode in ("share", "binary"):
            if cols is None and mode == "binary":
                continue
            frame = pd.concat(
                [sig[WIDE], nxt_ex.rename("ex"), nxt_rf.rename("rf")], axis=1
            )
            frame = frame.loc[start:].dropna(subset=WIDE + ["ex"])
            if cols is None:
                expo = pd.Series(1.0, index=frame.index)
            else:
                expo = bull.loc[frame.index, cols].mean(axis=1)
                if mode == "binary":
                    expo = (expo >= 0.5).astype(float)
            excess = expo * frame["ex"]
            rows.append(
                {
                    "rule": name,
                    "mode": mode if cols else "",
                    "from": frame.index[0].strftime("%Y-%m"),
                    "months": len(frame),
                    "ann_excess_%": 100 * 12 * excess.mean(),
                    "vol_%": 100 * math.sqrt(12) * excess.std(),
                    "sharpe": sharpe(excess),
                    "maxdd": maxdd(excess + frame["rf"]),
                    "avg_expo": expo.mean(),
                    "turnover/yr": 12 * expo.diff().abs().mean(),
                }
            )
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- Part C: cross-asset structure


ASSETS = [
    "SPY",
    "IEF",
    "TLT",
    "TIP",
    "HYG",
    "LQD",
    "GLD",
    "UUP",
    "DBC",
    "USO",
    "DBA",
    "CPER",
    "EFA",
    "EEM",
    "FXI",
    "EWH",
    "ASHR",
]


def part_c(cache: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    px = etf_closes(ASSETS)
    wk = np.log(px.resample("W-FRI").last()).diff()
    for sid, name in (("DGS2", "d_us2y"), ("DGS10", "d_us10y"), ("VIXCLS", "d_vix")):
        s = fred(cache, sid).resample("W-FRI").last()
        wk[name] = s.diff()
    wk = wk.loc["2014-01-01":].dropna()  # ASHR starts late 2013
    z = (wk - wk.mean()) / wk.std()
    _, s_vals, vt = np.linalg.svd(z.to_numpy(), full_matrices=False)
    share = s_vals**2 / (s_vals**2).sum()
    load = pd.DataFrame(vt[:3].T, index=wk.columns, columns=["PC1", "PC2", "PC3"])
    load = load * np.sign(load.loc["SPY"])  # orient: SPY loads positively
    var = pd.DataFrame(
        {"share_%": 100 * share[:6], "cum_%": 100 * np.cumsum(share[:6])},
        index=[f"PC{i}" for i in range(1, 7)],
    )
    core = ["SPY", "d_us2y", "d_us10y", "UUP"]
    rows = []
    for a in wk.columns:
        if a in core:
            continue
        x = wk[core].to_numpy()
        y = wk[a].to_numpy()
        beta = ols_fit(x, y)
        resid = y - (beta[0] + x @ beta[1:])
        r2_core = 1 - resid.var() / y.var()
        r2_spy = np.corrcoef(wk["SPY"], wk[a])[0, 1] ** 2
        rows.append(
            {
                "asset": a,
                "R2_SPY_only_%": 100 * r2_spy,
                "R2_core4_%": 100 * r2_core,
                **{f"b_{c}": b for c, b in zip(core, beta[1:])},
            }
        )
    return var, load, pd.DataFrame(rows).set_index("asset")


# ---------------------------------------------------------------- Part D: China / HK


def part_d(cache: Path, sig: pd.DataFrame) -> pd.DataFrame:
    csi = latest_vintage(CSI300_TR)["close"]
    px = etf_closes(["SPY", "EWH", "ASHR", "FXI"])
    cn = latest_vintage(CN_YIELDS)
    usdcny = fred(cache, "DEXCHUS")
    y10 = fred(cache, "DGS10")
    m = pd.DataFrame(
        {
            "CSI300TR": month_last(csi),
            "EWH": month_last(px["EWH"]),
            "ASHR": month_last(px["ASHR"]),
            "FXI": month_last(px["FXI"]),
            "SPY": month_last(px["SPY"]),
        }
    )
    rets = m.pct_change().shift(-1)  # next-month return aligned to t
    s = pd.DataFrame(index=m.index)
    s["us_eq_trend"] = m["SPY"] / m["SPY"].rolling(10).mean() - 1
    for c in (
        "y10_6m",
        "ff_12m",
        "credit_3m",
        "vix_dev",
        "dollar_6m",
        "netliq_6m",
        "copper_6m",
    ):
        s[c] = sig[c].reindex(s.index)
    cn10 = month_last(cn["cn10y"].dropna())
    s["cn10y_6m"] = -(cn10 - cn10.shift(6))
    spread = cn10 - month_last(y10)
    s["cn_us_spread_6m"] = spread - spread.shift(6)
    fx = month_last(usdcny)
    s["cny_6m"] = -(fx / fx.shift(6) - 1)  # CNY appreciation = positive
    s["own_trend_csi"] = m["CSI300TR"] / m["CSI300TR"].rolling(10).mean() - 1
    s["own_trend_ewh"] = m["EWH"] / m["EWH"].rolling(10).mean() - 1
    rows = []
    for target in ("CSI300TR", "EWH", "ASHR", "FXI"):
        for c in s.columns:
            d = pd.concat([s[c], rets[target]], axis=1).loc["2011-01-01":].dropna()
            if len(d) < 60:
                continue
            ic = d.corr(method="spearman").iloc[0, 1]
            rows.append(
                {
                    "target": target,
                    "signal": c,
                    "months": len(d),
                    "IC": ic,
                    "t": ic * math.sqrt(len(d) - 2) / math.sqrt(max(1e-12, 1 - ic**2)),
                }
            )
    return pd.DataFrame(rows).pivot(
        index="signal", columns="target", values="IC"
    ).round(3), pd.DataFrame(rows)


# ---------------------------------------------------------------- main


def main() -> None:
    cache = Path(sys.argv[1])
    fetch(cache)
    ff = ff_monthly(cache)
    sig = us_signals(cache, ff)
    print("FF data ends", ff.index[-1].date(), "| signal coverage:")
    print(sig.apply(lambda c: c.first_valid_index().strftime("%Y-%m")).to_string())

    print(
        "\n=== Part A: OOS next-month US excess return, common window (train 1992+, OOS 2005+) ==="
    )
    print(part_a(sig, ff, "2005-01-31", "1992-01-31").round(3).to_string(index=False))
    print("\n=== Part A': core only, long history (train 1963+, OOS 1985+) ===")
    long_sets = (
        ("trend", ["eq_trend"]),
        ("core", CORE),
        ("core+credit+term", CORE + ["credit_3m", "term"]),
    )
    print(
        part_a(sig, ff, "1985-01-31", "1963-01-31", long_sets)
        .round(3)
        .to_string(index=False)
    )

    print("\n=== Part B: rule-based exposure (fixed textbook signs, no fitting) ===")
    for start in ("1993-01-31", "2005-01-31"):
        print(part_b(sig, ff, start).round(3).to_string(index=False))
        print()

    print("=== Part C: weekly cross-asset structure 2014-2026 ===")
    var, load, r2 = part_c(cache)
    print(var.round(1).to_string())
    print(load.round(2).to_string())
    print(r2.round(2).sort_values("R2_core4_%", ascending=False).to_string())

    print("\n=== Part D: next-month Spearman IC, 2011-2026 (|t|>2 ~ |IC|>0.15) ===")
    table, _ = part_d(cache, sig)
    print(table.to_string())


if __name__ == "__main__":
    main()
