"""Exploratory probe: what is inside the US 10Y real yield (~2.95%, 2026-12-03).

NOT preregistered; nothing here goes into ledger/. Descriptive statistics only (levels,
percentiles, simple differences); no return-predictability tests are run.
Written for docs/tips-gold-2026/real_yield_drivers.md.

Inputs (cached under <cache_dir>, downloaded if missing):
  fred/<ID>.csv              FRED fredgraph.csv
  nyfed/acm_daily.csv        NY Fed ACM term premia, daily sheet of ACMTermPremium.xls
                             (converted to CSV with xlrd in a throwaway venv; the .venv has no
                             xls reader). Source:
                             https://www.newyorkfed.org/medialibrary/media/research/data_indicators/ACMTermPremium.xls
  fedboard/feds200805.csv    Fed Board TIPS curve (Gurkaynak-Sack-Wright 2008)
  fedboard/feds200628.csv    Fed Board nominal curve (Gurkaynak-Sack-Wright 2006)

Usage (repository root):  .venv/bin/python notebooks/tips_drivers_probe.py <cache_dir>
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

FRED = [
    "DFII5", "DFII7", "DFII10", "DFII30", "DGS2", "DGS5", "DGS10", "DGS30", "DGS3MO",
    "T5YIE", "T10YIE", "T5YIFR", "THREEFYTP10", "THREEFY10", "EXPINF1YR", "EXPINF5YR",
    "EXPINF10YR", "REAINTRATREARAT10Y", "MICH", "DFF", "CPIAUCSL", "CPILFESL", "PCEPILFE",
    "BAMLC0A0CM", "BAMLH0A0HYM2", "DTWEXBGS", "SP500",
]


def fred(cache: Path, sid: str) -> pd.Series:
    p = cache / "fred" / f"{sid}.csv"
    if not p.exists() or p.stat().st_size == 0:
        p.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}", timeout=60)
        r.raise_for_status()
        p.write_bytes(r.content)
        time.sleep(0.5)
    df = pd.read_csv(p)
    df.columns = ["date", sid]
    df["date"] = pd.to_datetime(df["date"])
    return pd.to_numeric(df.set_index("date")[sid], errors="coerce").dropna()


def fedboard(cache: Path, name: str, cols: list[str]) -> pd.DataFrame:
    p = cache / "fedboard" / f"{name}.csv"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        r = requests.get(f"https://www.federalreserve.gov/data/yield-curve-tables/{name}.csv", timeout=120)
        r.raise_for_status()
        p.write_bytes(r.content)
    lines = p.read_text().splitlines()
    hdr = next(i for i, ln in enumerate(lines) if ln.startswith("Date,"))
    df = pd.read_csv(p, skiprows=hdr, usecols=["Date", *cols], na_values=["NA"])
    df["Date"] = pd.to_datetime(df["Date"])
    return df.set_index("Date").dropna(how="all")


def pct(s: pd.Series, v: float | None = None) -> float:
    s = s.dropna()
    v = s.iloc[-1] if v is None else v
    return float((s <= v).mean())


def last(s: pd.Series) -> str:
    s = s.dropna()
    return f"{s.iloc[-1]:.2f} ({s.index[-1].date()})"


def main(cache: Path) -> None:
    S = {k: fred(cache, k) for k in FRED}

    print("== 1. Levels, latest ==")
    for k in ["DGS10", "DFII10", "T10YIE", "DGS5", "DFII5", "T5YIE", "T5YIFR", "DFII30", "DGS30", "DGS3MO", "DFF"]:
        print(f"{k:8s} {last(S[k])}  pct since start {pct(S[k]):.3f}  start {S[k].index[0].date()}")

    # 5y5y forward real from par yields (approximation: treats par yields as zero rates)
    j = pd.concat([S["DFII5"], S["DFII10"], S["DGS5"], S["DGS10"]], axis=1).dropna()
    fwd_real = (10 * j["DFII10"] - 5 * j["DFII5"]) / 5
    fwd_nom = (10 * j["DGS10"] - 5 * j["DGS5"]) / 5
    print(f"\n5y5y fwd real (par approx) {last(fwd_real)} pct {pct(fwd_real):.3f}; max {fwd_real.max():.2f} on {fwd_real.idxmax().date()}")
    print(f"5y5y fwd nominal (par approx) {last(fwd_nom)}; implied 5y5y BE {fwd_nom.iloc[-1]-fwd_real.iloc[-1]:.2f}")
    print(f"T5YIFR pct {pct(S['T5YIFR']):.3f}; 2008 min {S['T5YIFR']['2008'].min():.2f}")

    tb = fedboard(cache, "feds200805", ["TIPSY10", "TIPS5F5", "BKEVEN10", "BKEVEN5F05", "TIPSY05"])
    nb = fedboard(cache, "feds200628", ["SVENY10", "SVEN1F09"])
    print("\nFed Board GSW TIPS curve, last 3 rows:")
    print(tb.dropna().tail(3).round(3).to_string())
    print(f"TIPS5F5 pct since {tb['TIPS5F5'].dropna().index[0].date()}: {pct(tb['TIPS5F5']):.3f}; max {tb['TIPS5F5'].max():.2f} on {tb['TIPS5F5'].idxmax().date()}")
    print(f"BKEVEN5F05 pct: {pct(tb['BKEVEN5F05']):.3f}")

    print("\n== 2. Term premium models ==")
    acm = pd.read_csv(cache / "nyfed" / "acm_daily.csv")
    acm["DATE"] = pd.to_datetime(acm["DATE"], format="%d-%b-%Y")
    acm = acm.set_index("DATE")[["ACMY10", "ACMTP10", "ACMRNY10", "ACMTP05", "ACMRNY05"]].astype(float)
    print(acm.tail(3).round(3).to_string())
    print(f"ACMTP10 pct since 1961 {pct(acm['ACMTP10']):.3f}; since 2010 {pct(acm['ACMTP10']['2010':]):.3f}")
    for d in ["2026-01-02", "2026-10-05", "2026-11-28"]:
        r = acm.loc[:d].iloc[-1]
        print(f"  ACM at/before {d}: Y10 {r.ACMY10:.2f} TP10 {r.ACMTP10:.2f} RNY10 {r.ACMRNY10:.2f}")
    kw_exp = (S["THREEFY10"] - S["THREEFYTP10"]).dropna()
    print(f"KW: fitted10 {last(S['THREEFY10'])} TP10 {last(S['THREEFYTP10'])} expected avg short rate {last(kw_exp)}")
    print(f"KW TP10 pct since 1990 {pct(S['THREEFYTP10']):.3f}; since 2010 {pct(S['THREEFYTP10']['2010':]):.3f}")
    for d in ["2026-01-02", "2026-10-05"]:
        print(f"  KW at/before {d}: TP {S['THREEFYTP10'][:d].iloc[-1]:.2f} exp {kw_exp[:d].iloc[-1]:.2f}")

    # crude real decomposition: expected real short rate = RNY10 - expected inflation (Cleveland 10y)
    infl = S["EXPINF10YR"].iloc[-1]
    r = acm.iloc[-1]
    print(f"\nCrude real split (ACM, Cleveland EXPINF10YR {infl:.2f} as of {S['EXPINF10YR'].index[-1].date()}):")
    print(f"  expected avg nominal short rate 10y {r.ACMRNY10:.2f} -> expected avg real short {r.ACMRNY10-infl:.2f}")
    print(f"  nominal TP {r.ACMTP10:.2f}; breakeven {S['T10YIE'].iloc[-1]:.2f}; BE - exp infl (= IRP - liquidity) {S['T10YIE'].iloc[-1]-infl:.2f}")
    print(f"  Cleveland 10y real rate {last(S['REAINTRATREARAT10Y'])}; TIPS10 - Cleveland real = {S['DFII10'].iloc[-1]-S['REAINTRATREARAT10Y'].iloc[-1]:.2f}")

    print("\n== 3. 2008 vs now: breakeven gap to model inflation expectations ==")
    be_m = S["T10YIE"].resample("MS").mean()
    gap = (be_m - S["EXPINF10YR"]).dropna()
    real_gap = (S["DFII10"].resample("MS").mean() - S["REAINTRATREARAT10Y"]).dropna()
    for d in ["2008-06-01", "2008-10-01", "2008-11-01", "2008-12-01", "2013-06-01", "2020-03-01", "2022-06-01"]:
        print(f"  {d[:7]}: T10YIE {be_m.get(pd.Timestamp(d), np.nan):.2f}  EXPINF10 {S['EXPINF10YR'].get(pd.Timestamp(d), np.nan):.2f}  gap {gap.get(pd.Timestamp(d), np.nan):+.2f}  TIPS-ClevReal {real_gap.get(pd.Timestamp(d), np.nan):+.2f}")
    print(f"  latest gap {gap.index[-1].date()} {gap.iloc[-1]:+.2f}; TIPS-ClevReal {real_gap.iloc[-1]:+.2f}; min gap {gap.min():+.2f} on {gap.idxmin().date()}")
    d08 = pd.concat([S["DGS10"], S["DFII10"], S["T10YIE"]], axis=1).loc["2008-11-21"]
    print(f"  2008-11-21: DGS10 {d08.DGS10:.2f} DFII10 {d08.DFII10:.2f} T10YIE {d08.T10YIE:.2f}")

    print("\n== 4. Real fed funds ==")
    # monthly calendar index: Oct-2025 CPI was never published (shutdown), so do not shift rows
    def yoy(s: pd.Series) -> pd.Series:
        s = s.asfreq("MS")
        return ((s / s.shift(12) - 1) * 100).dropna()

    cpi = yoy(S["CPIAUCSL"])  # last available: Sep-2026 (Oct-2026 has no Oct-2025 base)
    core = yoy(S["CPILFESL"])
    pce = yoy(S["PCEPILFE"])
    ff = S["DFF"].resample("MS").mean()
    print(f"  CPI yoy {last(cpi)} core CPI yoy {last(core)} core PCE yoy {last(pce)}")
    print(f"  DFF {S['DFF'].iloc[-1]:.2f} minus core PCE {S['DFF'].iloc[-1]-pce.iloc[-1]:.2f}, minus CPI {S['DFF'].iloc[-1]-cpi.iloc[-1]:.2f}, minus Cleveland 1y exp {S['DFF'].iloc[-1]-S['EXPINF1YR'].iloc[-1]:.2f}, minus MICH {S['DFF'].iloc[-1]-S['MICH'].iloc[-1]:.2f}")
    rff = (ff - pce).dropna()
    print(f"  real FF (core PCE) pct since 1960: {pct(rff, S['DFF'].iloc[-1]-pce.iloc[-1]):.3f}")
    print(f"  DFII10 - (DFF - core PCE) = {S['DFII10'].iloc[-1]-(S['DFF'].iloc[-1]-pce.iloc[-1]):.2f}")

    print("\n== 5. 2026 YTD decomposition ==")
    y = pd.concat([S["DGS10"], S["DFII10"], S["T10YIE"], S["DFII5"], S["T5YIFR"]], axis=1).dropna()
    a, b = y.loc[:"2025-12-31"].iloc[-1], y.iloc[-1]
    print((b - a).round(2).to_string())
    print(f"  ACM TP10 change {acm['ACMTP10'].iloc[-1]-acm.loc[:'2025-12-31','ACMTP10'].iloc[-1]:+.2f}, RNY10 {acm['ACMRNY10'].iloc[-1]-acm.loc[:'2025-12-31','ACMRNY10'].iloc[-1]:+.2f}")
    print(f"  KW TP10 change {S['THREEFYTP10'].iloc[-1]-S['THREEFYTP10'][:'2025-12-31'].iloc[-1]:+.2f}, exp {kw_exp.iloc[-1]-kw_exp[:'2025-12-31'].iloc[-1]:+.2f}")

    print("\n== 5b. DKW (D'Amico-Kim-Wei, Fed staff, monthly update) ==")
    p = cache / "fedboard" / "DKW_updates.csv"
    if not p.exists():
        r = requests.get("https://www.federalreserve.gov/econres/notes/feds-notes/DKW_updates.csv", timeout=120)
        r.raise_for_status()
        p.write_bytes(r.content)
    lines = p.read_text().splitlines()
    hdr = next(i for i, ln in enumerate(lines) if ln.startswith('"date"'))
    dkw = pd.read_csv(p, skiprows=hdr, na_values=["NA"])
    dkw["date"] = pd.to_datetime(dkw["date"])
    dkw = dkw.set_index("date")
    for h in ["10", "5f5"]:
        c = {k: f"{k}.{h}" for k in ["exp.real.short.rate", "real.term.prem", "tips.liq.prem", "exp.inflation", "inflation.risk.prem", "ic.raw", "nominal.yield.raw"]}
        d = dkw[list(c.values())].dropna()
        d.columns = list(c.keys())
        d["tips.implied"] = d["nominal.yield.raw"] - d["ic.raw"]
        print(f"-- horizon {h}")
        for dt in ["2008-06-30", "2008-11-21", "2008-12-31", "2012-12-31", "2013-12-31", "2021-08-03", "2022-10-21", "2023-10-19", "2025-12-31", "2026-02-27", "2026-10-05", "2026-10-30"]:
            rr = d.loc[:dt].iloc[-1]
            print(f"  {d.loc[:dt].index[-1].date()}: " + " ".join(f"{k}={v:.2f}" for k, v in rr.items()))
        for k in ["exp.real.short.rate", "real.term.prem", "tips.liq.prem", "inflation.risk.prem", "exp.inflation"]:
            s = d[k]
            print(f"  {k}: last {s.iloc[-1]:.2f} pct(since {s.index[0].date()}) {pct(s):.3f} max {s.max():.2f} ({s.idxmax().date()}) min {s.min():.2f} ({s.idxmin().date()})")
        a = d.loc[:"2025-12-31"].iloc[-1]
        print("  change since 2025-12-31: " + " ".join(f"{k}={v:+.2f}" for k, v in (d.iloc[-1] - a).items()))

    print("\n== 6. Cross-asset ==")
    print(f"  IG OAS {last(S['BAMLC0A0CM'])} pct (FRED window from {S['BAMLC0A0CM'].index[0].date()}) {pct(S['BAMLC0A0CM']):.3f}")
    print(f"  HY OAS {last(S['BAMLH0A0HYM2'])} pct {pct(S['BAMLH0A0HYM2']):.3f}")
    print(f"  Broad USD {last(S['DTWEXBGS'])} pct since 2006 {pct(S['DTWEXBGS']):.3f}")
    print(f"  SP500 {last(S['SP500'])}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
