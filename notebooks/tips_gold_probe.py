"""Exploratory probe: 10Y TIPS real yield, Fed funds, breakeven and gold (2026-12 chart check).

NOT preregistered. Nothing printed here may go into ledger/. The test list is written in
docs/tips-gold-2026/empirical_probe.md (section 3) before the first run.

Parts (numbering follows the note):
  A  reproduce the five-panel chart (levels, percentiles, N, extremes, event dates)
  B  window artefact? real 10Y (DFII10, Fed GSW TIPS curve, DGS10-EXPINF10YR, GS10-SPF CPI10,
     UK index-linked), Fed funds since 1954, gold real/nominal since 1833
  C  real policy stance: target mid - core PCE yoy; real 10Y minus real policy rate; KW split
  D  gold level vs TIPS level (2003-2021 fit, 2022-2026 out of sample), changes, 2026 split,
     rolling 52/104-week correlation of weekly dln GLD vs dDFII10
  E  forward behaviour after real-yield extremes (expanding top decile, +100bp in 12m)
  F  joint state: real 10Y and real gold both in their top quintile
  G  breakeven minus realised CPI yoy

Inputs (public; downloaded once into <cache_dir>, later runs read the cache):
  fred/<ID>.csv            FRED fredgraph.csv
  wb/CMO-Historical-Data-Monthly.xlsx   World Bank Pink Sheet (monthly AVERAGE gold, $/troy oz)
  gsw/feds200805.csv       Fed Board Gurkaynak-Sack-Wright TIPS curve (daily, 1999+)
  spf/medianLevel.xlsx     Philadelphia Fed SPF median forecasts (sheet CPI10)
  boe/glcrealmonthedata.zip  Bank of England UK real spot curve, month end
  mpls/cpi1800.html        Minneapolis Fed CPI 1800- (annual), only for pre-1913 deflation
  ff/F-F_Research_Data_Factors.csv  Ken French monthly market factor
Local: data/market/us/clean/daily.parquet (GLD adjusted close, 2010+), for weekly correlations.

Usage (repository root):  .venv/bin/python notebooks/tips_gold_probe.py <cache_dir>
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
pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 400)

FRED_IDS = [
    "DFII10",  # 10Y TIPS constant maturity, %, daily 2003+
    "DGS10",  # 10Y nominal CMT, %, daily 1962+
    "GS10",  # 10Y nominal CMT, %, monthly average 1953+
    "T10YIE",  # 10Y breakeven = DGS10 - DFII10, daily 2003+
    "DFEDTAR",  # Fed funds target, 1982-09-27 .. 2008-12-15
    "DFEDTARU",  # target range upper, 2008-12-16+
    "DFEDTARL",  # target range lower
    "FEDFUNDS",  # effective fed funds, monthly average, 1954-07+
    "CPIAUCSL",  # CPI-U SA, 1947+
    "CPIAUCNS",  # CPI-U NSA, 1913+
    "CPILFESL",  # core CPI SA, 1957+
    "PCEPILFE",  # core PCE price index, 1959+
    "EXPINF10YR",  # Cleveland Fed model 10Y expected inflation, monthly 1982+
    "THREEFY10",  # Kim-Wright fitted 10Y yield
    "THREEFYTP10",  # Kim-Wright 10Y term premium
]
WB_PAGE = "https://www.worldbank.org/en/research/commodity-markets"
WB_FALLBACK = (
    "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/"
    "related/CMO-Historical-Data-Monthly.xlsx"
)
GSW_URL = "https://www.federalreserve.gov/data/yield-curve-tables/feds200805.csv"
SPF_URL = (
    "https://www.philadelphiafed.org/-/media/FRBP/Assets/Surveys-And-Data/"
    "survey-of-professional-forecasters/historical-data/medianLevel.xlsx"
)
BOE_URL = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/glcrealmonthedata.zip"
MPLS_URL = (
    "https://www.minneapolisfed.org/about-us/monetary-policy/inflation-calculator/"
    "consumer-price-index-1800-"
)
FF_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip"
US_CLEAN = Path("data/market/us/clean/daily.parquet")
NOW_TIPS = 2.95  # DFII10 on 2026-12-03 (chart value)
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
FAILED: list[str] = []


# ---------------------------------------------------------------- downloads


def _get(url: str, **kw) -> requests.Response:
    r = requests.get(url, timeout=180, **kw)  # default client UA; FRED rejects custom ones
    r.raise_for_status()
    return r


def _once(path: Path, fn) -> None:
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fn(path)
    except Exception as e:  # keep going with the other sources
        FAILED.append(f"{path.name}: {type(e).__name__} {e}")


def fetch(cache: Path) -> None:
    for sid in FRED_IDS:
        _once(
            cache / "fred" / f"{sid}.csv",
            lambda p, sid=sid: p.write_text(
                _get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": sid}).text
            ),
        )

    def wb(p: Path) -> None:
        page = _get(WB_PAGE).text
        m = re.search(r"https://[^\"']*CMO-Historical-Data-Monthly\.xlsx", page)
        p.write_bytes(_get(m.group(0) if m else WB_FALLBACK).content)

    _once(cache / "wb" / "CMO-Historical-Data-Monthly.xlsx", wb)
    _once(cache / "gsw" / "feds200805.csv", lambda p: p.write_bytes(_get(GSW_URL).content))
    _once(cache / "spf" / "medianLevel.xlsx", lambda p: p.write_bytes(_get(SPF_URL).content))
    _once(cache / "boe" / "glcrealmonthedata.zip", lambda p: p.write_bytes(_get(BOE_URL).content))
    if not (cache / "boe" / "glcrealmonthedata.zip").exists():
        print(f"BoE refuses python-requests (HTTP 403); fetch it once with: curl -L -o "
              f"{cache / 'boe' / 'glcrealmonthedata.zip'} {BOE_URL}")
    _once(cache / "mpls" / "cpi1800.html", lambda p: p.write_text(_get(MPLS_URL).text))

    def ff(p: Path) -> None:
        with zipfile.ZipFile(io.BytesIO(_get(FF_URL).content)) as z:
            p.write_bytes(z.read("F-F_Research_Data_Factors.csv"))

    _once(cache / "ff" / "F-F_Research_Data_Factors.csv", ff)


# ---------------------------------------------------------------- loaders


def fred(cache: Path, sid: str) -> pd.Series:
    d = pd.read_csv(cache / "fred" / f"{sid}.csv", na_values=".")
    d.columns = ["date", "v"]
    s = pd.Series(d["v"].astype(float).to_numpy(), index=pd.to_datetime(d["date"]))
    return s.dropna().rename(sid)


def mfirst_to_end(s: pd.Series) -> pd.Series:
    """FRED monthly series are dated on the 1st; re-index at month end."""
    out = s.copy()
    out.index = out.index + pd.offsets.MonthEnd(0)
    return out


def sheet_grid(z: zipfile.ZipFile, name: str) -> dict[int, dict[str, str]]:
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = [
            "".join(si.itertext())
            for si in etree.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS)
        ]
    book = etree.fromstring(z.read("xl/workbook.xml"))
    rels = etree.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    rid = next(s.get(REL) for s in book.find("m:sheets", NS) if s.get("name") == name)
    target = next(r.get("Target") for r in rels if r.get("Id") == rid)
    sheet = etree.fromstring(z.read("xl/" + target.removeprefix("/xl/").removeprefix("/")))
    grid: dict[int, dict[str, str]] = {}
    for row in sheet.iter(f"{{{NS['m']}}}row"):
        for c in row.findall("m:c", NS):
            v = c.find("m:v", NS)
            if v is None:
                continue
            ref = c.get("r")
            col = ref.rstrip("0123456789")
            grid.setdefault(int(ref[len(col) :]), {})[col] = (
                shared[int(v.text)] if c.get("t") == "s" else v.text
            )
    return grid


def world_bank_gold(cache: Path) -> pd.Series:
    """Monthly average gold, USD/troy oz, month-end index (London PM fix; from 2025-06 a spot
    average of daily rates)."""
    z = zipfile.ZipFile(cache / "wb" / "CMO-Historical-Data-Monthly.xlsx")
    grid = sheet_grid(z, "Monthly Prices")
    head = next(r for r, cells in grid.items() if "Gold" in cells.values())
    col = next(k for k, v in grid[head].items() if v == "Gold")
    assert grid[head + 1].get(col) == "($/troy oz)", grid[head + 1].get(col)
    rec = {}
    for cells in grid.values():
        key = cells.get("A", "")
        if re.fullmatch(r"\d{4}M\d{2}", key):
            rec[pd.Timestamp(f"{key[:4]}-{key[5:]}-01") + pd.offsets.MonthEnd(0)] = pd.to_numeric(
                cells.get(col), errors="coerce"
            )
    return pd.Series(rec).sort_index().dropna().rename("gold")


def gsw(cache: Path) -> pd.DataFrame:
    path = cache / "gsw" / "feds200805.csv"
    lines = path.read_text().splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("Date,"))
    d = pd.read_csv(io.StringIO("\n".join(lines[start:])), na_values=["NA"])
    d.index = pd.to_datetime(d["Date"])
    return d[["TIPSY10", "TIPSPY10", "BKEVEN10", "BKEVENPY10"]].dropna(how="all").sort_index()


def spf_cpi10(cache: Path) -> pd.Series:
    """SPF median 10-year CPI inflation expectation, usable from the end of the second month
    of the survey quarter (survey results are released in mid-Feb/May/Aug/Nov)."""
    z = zipfile.ZipFile(cache / "spf" / "medianLevel.xlsx")
    grid = sheet_grid(z, "CPI10")
    rec = {}
    for r, cells in grid.items():
        if r == 1:
            continue
        v = pd.to_numeric(cells.get("C"), errors="coerce")
        if pd.notna(v):
            y, q = int(float(cells["A"])), int(float(cells["B"]))
            rec[pd.Timestamp(year=y, month=3 * q - 1, day=1) + pd.offsets.MonthEnd(0)] = v
    s = pd.Series(rec).sort_index()
    idx = pd.date_range(s.index[0], pd.Timestamp("2026-12-31"), freq="ME")
    return s.reindex(idx).ffill().rename("spf_cpi10")


def boe_real10(cache: Path) -> pd.Series:
    """UK implied real spot curve, 10-year point, month end (BoE GLC real)."""
    out = {}
    with zipfile.ZipFile(cache / "boe" / "glcrealmonthedata.zip") as outer:
        for name in sorted(outer.namelist()):
            if not name.endswith(".xlsx"):
                continue
            z = zipfile.ZipFile(io.BytesIO(outer.read(name)))
            grid = sheet_grid(z, "4. spot curve")
            hdr = next(r for r, c in grid.items() if c.get("A") == "years:")
            col = next(k for k, v in grid[hdr].items() if v in ("10", "10.0"))
            for r, c in grid.items():
                if r <= hdr or col not in c or "A" not in c:
                    continue
                try:
                    d = pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(c["A"]))
                except ValueError:
                    continue
                out[d + pd.offsets.MonthEnd(0)] = float(c[col])
    return pd.Series(out).sort_index().rename("uk_real10")


def mpls_cpi(cache: Path) -> pd.Series:
    t = pd.read_html(io.StringIO((cache / "mpls" / "cpi1800.html").read_text()))[0]
    t.columns = ["year", "cpi", "chg"]
    t["year"] = t["year"].astype(str).str.extract(r"(\d{4})")[0].astype(int)
    return pd.Series(t["cpi"].astype(float).to_numpy(), index=t["year"]).rename("mpls_cpi")


def ff_monthly(cache: Path) -> pd.DataFrame:
    rows = []
    for line in (cache / "ff" / "F-F_Research_Data_Factors.csv").read_text().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if "Annual" in line:
            break
        if len(parts) == 5 and len(parts[0]) == 6 and parts[0].isdigit():
            rows.append((parts[0], float(parts[1]), float(parts[4])))
    df = pd.DataFrame(rows, columns=["ym", "mkt_rf", "rf"])
    df.index = pd.to_datetime(df["ym"], format="%Y%m") + pd.offsets.MonthEnd(0)
    return df[["mkt_rf", "rf"]] / 100


def gld_daily() -> pd.Series:
    con = duckdb.connect()
    con.execute("SET memory_limit='1500MB'")
    df = con.execute(
        f"select session, adj_close from '{US_CLEAN}' where symbol = 'GLD.US' "
        "and not coalesce(adj_imprecise, false) order by session"
    ).df()
    con.close()
    return pd.Series(df["adj_close"].to_numpy(), index=pd.to_datetime(df["session"])).rename("GLD")


# ---------------------------------------------------------------- helpers


def pct_le(s: pd.Series, v: float) -> float:
    s = s.dropna()
    return float((s <= v + 1e-12).mean())


def ols(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    a = np.column_stack([np.ones(len(y)), x])
    b = np.linalg.lstsq(a, y, rcond=None)[0]
    return b, y - a @ b


def nw_coef(x: np.ndarray, y: np.ndarray, lags: int) -> tuple[np.ndarray, np.ndarray, float]:
    x, y = np.asarray(x, float), np.asarray(y, float)
    a = np.column_stack([np.ones(len(y)), x])
    b, u = ols(x, y)
    xu = a * u[:, None]
    s = xu.T @ xu
    for lag in range(1, lags + 1):
        g = xu[lag:].T @ xu[:-lag]
        s += (1 - lag / (lags + 1)) * (g + g.T)
    inv = np.linalg.inv(a.T @ a)
    r2 = 1 - u.var() / y.var()
    return b, b / np.sqrt(np.diag(inv @ s @ inv)), float(r2)


def adf_t(e: np.ndarray, p: int = 3) -> float:
    """ADF t on residuals (no constant): de_t = rho e_{t-1} + sum g_k de_{t-k}."""
    de = np.diff(e)
    rows = []
    for t in range(p, len(de)):
        rows.append([e[t]] + [de[t - k] for k in range(1, p + 1)] + [de[t]])
    m = np.array(rows)
    xm, ym = m[:, :-1], m[:, -1]
    b = np.linalg.lstsq(xm, ym, rcond=None)[0]
    u = ym - xm @ b
    s2 = u @ u / (len(ym) - xm.shape[1])
    v = s2 * np.linalg.inv(xm.T @ xm)
    return float(b[0] / math.sqrt(v[0, 0]))


def runs(mask: pd.Series) -> list[tuple[str, str, int]]:
    """Contiguous True runs in a monthly boolean series -> (start, end, months)."""
    out, start, prev, n = [], None, None, 0
    for d, v in mask.items():
        if v and start is None:
            start, n = d, 0
        if v:
            n += 1
            prev = d
        if not v and start is not None:
            out.append((start.strftime("%Y-%m"), prev.strftime("%Y-%m"), n))
            start = None
    if start is not None:
        out.append((start.strftime("%Y-%m"), prev.strftime("%Y-%m"), n))
    return out


def yoy(s: pd.Series, name: str) -> pd.Series:
    """Year-on-year % change aligned by calendar month (not by position). Internal gaps in the
    index level (e.g. CPI 2025-10, never collected because of the 2025 shutdown) are filled by
    log-linear interpolation so that the 12-month comparison stays aligned; filled months are
    reported."""
    full = s.reindex(pd.date_range(s.index[0], s.index[-1], freq="ME"))
    gaps = full[full.isna()].index
    if len(gaps):
        print(f"  [{name}] interpolated index level for: " + ", ".join(f"{d:%Y-%m}" for d in gaps))
        full = np.exp(np.log(full).interpolate())
    return (full / full.shift(12) - 1) * 100


def hdr(t: str) -> None:
    print("\n" + "=" * 100 + f"\n{t}\n" + "=" * 100)


def target_mid_daily(cache: Path) -> pd.Series:
    old = fred(cache, "DFEDTAR")
    mid = (fred(cache, "DFEDTARU") + fred(cache, "DFEDTARL")) / 2
    s = pd.concat([old, mid]).sort_index()
    idx = pd.date_range(s.index[0], s.index[-1], freq="D")
    return s.reindex(idx).ffill().rename("target_mid")


def target_spliced_monthly(cache: Path) -> pd.Series:
    """FEDFUNDS monthly average before 1982-10; target (mid) calendar-day average after."""
    ff = mfirst_to_end(fred(cache, "FEDFUNDS"))
    tm = target_mid_daily(cache).resample("ME").mean()
    tm = tm.loc["1982-10-31":]
    return pd.concat([ff.loc[:"1982-09-30"], tm]).rename("policy")


def cpi_long(cache: Path) -> pd.Series:
    """Monthly CPI level back to 1800: CPIAUCSL 1947+, CPIAUCNS 1913-1946 (ratio-spliced),
    Minneapolis Fed annual index before 1913 (constant within the year, ratio-spliced)."""
    sa = mfirst_to_end(fred(cache, "CPIAUCSL"))
    out = sa
    try:
        ns = mfirst_to_end(fred(cache, "CPIAUCNS"))
        ns = ns * sa.iloc[0] / ns.loc[sa.index[0]]
        out = pd.concat([ns.loc[: sa.index[0] - pd.Timedelta(days=1)], sa])
    except Exception as e:
        FAILED.append(f"CPIAUCNS splice: {e}")
    try:
        mp = mpls_cpi(cache)
        idx = pd.date_range("1800-01-31", "1912-12-31", freq="ME")
        ann = pd.Series([mp.loc[d.year] for d in idx], index=idx)
        base = out.loc["1913"].mean() / mp.loc[1913]
        out = pd.concat([ann * base, out.loc["1913-01-31":]])
    except Exception as e:
        FAILED.append(f"Minneapolis CPI splice: {e}")
    idx = pd.date_range(out.index[0], "2026-12-31", freq="ME")
    return out.reindex(idx).ffill().rename("cpi")  # last CPI carried into unpublished months


def gold_long(wb: pd.Series) -> pd.Series:
    """Nominal gold, monthly from 1833. Official US mint price before 1960 (an approximation:
    1862-78 greenback premium and the 1933-34 Roosevelt purchase period are not modelled)."""
    idx = pd.date_range("1833-01-31", "1959-12-31", freq="ME")
    v = np.where(idx < pd.Timestamp("1834-08-01"), 19.39, np.where(idx < pd.Timestamp("1934-02-01"), 20.67, 35.0))
    return pd.concat([pd.Series(v, index=idx), wb]).rename("gold_long")


# ---------------------------------------------------------------- main


def main() -> None:
    cache = Path(sys.argv[1])
    fetch(cache)

    S = {}
    for sid in FRED_IDS:
        try:
            S[sid] = fred(cache, sid)
        except Exception as e:
            FAILED.append(f"load {sid}: {e}")
    wb = world_bank_gold(cache)
    tips_d = S["DFII10"]
    tips_m = tips_d.resample("ME").mean()
    cpi = cpi_long(cache)
    core_pce = mfirst_to_end(S["PCEPILFE"])
    cpi_sa = mfirst_to_end(S["CPIAUCSL"])
    core_cpi = mfirst_to_end(S["CPILFESL"])
    gs10 = mfirst_to_end(S["GS10"])
    exp10 = mfirst_to_end(S["EXPINF10YR"])
    try:
        G = gsw(cache)
    except Exception as e:
        FAILED.append(f"GSW load: {e}")
        G = None
    try:
        spf = spf_cpi10(cache)
    except Exception as e:
        FAILED.append(f"SPF load: {e}")
        spf = None
    try:
        uk = boe_real10(cache)
    except Exception as e:
        FAILED.append(f"BoE load: {e}")
        uk = None
    ff = ff_monthly(cache)

    # =============================================================== A
    hdr("A. Reproduce the chart")
    print("A1 DFII10 daily")
    last_d = tips_d.index[-1]
    print(f"  latest {tips_d.iloc[-1]:.2f} on {last_d.date()}; first {tips_d.index[0].date()}; N={len(tips_d)}")
    print(f"  N to 2026-12-03 = {len(tips_d.loc[:'2026-12-03'])}")
    print(f"  pct(<= latest) = {pct_le(tips_d, tips_d.iloc[-1]):.4f}; pct(<= 2.95) = {pct_le(tips_d, 2.95):.4f}")
    print(f"  max {tips_d.max():.2f} on {tips_d.idxmax().date()}; min {tips_d.min():.2f} on {tips_d.idxmin().date()}")
    print(f"  days >= 2.95: {int((tips_d >= 2.95).sum())}; dates > 2.95 by year: "
          f"{tips_d[tips_d > 2.95].groupby(tips_d[tips_d > 2.95].index.year).size().to_dict()}")
    print(f"  monthly avg min {tips_m.min():.2f} in {tips_m.idxmin():%Y-%m}; 2021-11 avg {tips_m.loc['2021-11'].iloc[0]:.2f}; "
          f"2021-11 month-end {tips_d.loc['2021-11'].iloc[-1]:.2f}; 2021-11 daily min {tips_d.loc['2021-11'].min():.2f}")
    print(f"  2008 monthly avg max {tips_m.loc['2008'].max():.2f} ({tips_m.loc['2008'].idxmax():%Y-%m}); "
          f"2026 daily max {tips_d.loc['2026'].max():.2f} on {tips_d.loc['2026'].idxmax().date()}")

    print("\nA2 Fed funds target midpoint")
    tm = target_mid_daily(cache)
    print(f"  latest {tm.iloc[-1]:.3f} on {tm.index[-1].date()}")
    cur_mid = float(tm.iloc[-1])
    variants = {}
    for lab, ser in {"month-end": tm.resample("ME").last(), "month-mean": tm.resample("ME").mean()}.items():
        for start in ("1999-11", "2000-01"):
            for end in ("2026-11", "2026-12"):
                x = ser.loc[start:end]
                variants[(lab, start, end)] = (len(x), pct_le(x, cur_mid), pct_le(ser.loc["2009-01":end], cur_mid), x.max())
    # the effective rate DFF (monthly mean) as a further candidate for "Fed funds"
    ffm = mfirst_to_end(S["FEDFUNDS"])
    for start in ("1999-11", "2000-01"):
        x = ffm.loc[start:]
        variants[("FEDFUNDS eff.", start, x.index[-1].strftime("%Y-%m"))] = (
            len(x), pct_le(x, cur_mid), pct_le(ffm.loc["2009-01":], cur_mid), x.max())
    print(pd.DataFrame(variants, index=["N", "pct since start", "pct since 2009", "max"]).T.round(4).to_string())
    print("  target changes 2025-2026:")
    ch = tm.loc["2024-06":][tm.loc["2024-06":].diff() != 0].iloc[1:]
    print("   " + ", ".join(f"{d.date()} -> {v:.3f}" for d, v in ch.items()))

    print("\nA3 T10YIE daily")
    be = S["T10YIE"]
    for d in ("2026-12-03", be.index[-1].strftime("%Y-%m-%d")):
        v = float(be.loc[d])
        print(f"  {d}: {v:.2f}  pct(full, N={len(be.loc[:d])}) = {pct_le(be.loc[:d], v):.4f}")
    print(f"  min {be.min():.2f} on {be.idxmin().date()}; max {be.max():.2f} on {be.idxmax().date()}")

    print("\nA4 Gold, World Bank monthly average")
    print(f"  latest month {wb.index[-1]:%Y-%m} = {wb.iloc[-1]:.1f}")
    g_now = float(wb.iloc[-1])
    g00 = wb.loc["2000-01":]
    print(f"  since 2000: N={len(g00)}, pct={pct_le(g00, g_now):.4f}")
    print(f"  2011-09 = {wb.loc['2011-09'].iloc[0]:.1f}; 2011 max {wb.loc['2011'].max():.1f} ({wb.loc['2011'].idxmax():%Y-%m}); "
          f"2026-02 = {wb.loc['2026-02'].iloc[0]:.1f}; all-time max {wb.max():.1f} ({wb.idxmax():%Y-%m})")
    print("  2025-06..latest: " + ", ".join(f"{d:%y-%m} {v:.0f}" for d, v in wb.loc["2025-06":].items()))
    gl = gold_long(wb)
    print(f"  since 1833 (constructed monthly): N={len(gl)}, months > now: {int((gl > g_now).sum())}, pct={pct_le(gl, g_now):.4f}")
    ann = gl.groupby(gl.index.year).mean()
    print(f"  since 1833 annual-average pre-1960 + monthly 1960+: N={len(ann.loc[:1959]) + len(wb)}, "
          f"pct={(int((ann.loc[:1959] <= g_now).sum()) + int((wb <= g_now).sum())) / (len(ann.loc[:1959]) + len(wb)):.4f}")

    print("\nA5 Events")
    zero = tm[tm <= 0.13]
    print(f"  first day at the 0-0.25 range: {zero.index[0].date()}")
    lift = tm.loc["2015"][tm.loc["2015"].diff() > 0]
    print(f"  2015 lift-off: {lift.index[0].date() if len(lift) else 'n/a'}")
    print(f"  2020 first cut: {tm.loc['2020'][tm.loc['2020'].diff() < 0].index[0].date()}; back to zero range: {tm.loc['2020'][tm.loc['2020'] <= 0.13].index[0].date()}")
    print(f"  2022 first hike: {tm.loc['2022'][tm.loc['2022'].diff() > 0].index[0].date()}")
    print(f"  DFII10 2013-04 avg {tips_m.loc['2013-04'].iloc[0]:.2f} -> 2013-09 avg {tips_m.loc['2013-09'].iloc[0]:.2f}; "
          f"2013 min {tips_d.loc['2013'].min():.2f}, 2012 min {tips_d.loc['2012'].min():.2f} on {tips_d.loc['2012'].idxmin().date()}")
    print(f"  2007-09..2008-12: target mid {tm.loc['2007-09-01']:.2f} -> {tm.loc['2008-12-31']:.2f}; DFII10 2008-07..12 daily range "
          f"{tips_d.loc['2008-07':'2008-12'].min():.2f}..{tips_d.loc['2008-07':'2008-12'].max():.2f}")

    # =============================================================== B
    hdr("B. Window artefact? Current percentile by window and series")
    real = {"DFII10 (monthly avg)": tips_m}
    if G is not None:
        real["GSW TIPSY10 zero"] = G["TIPSY10"].dropna().resample("ME").mean()
        real["GSW TIPSPY10 par"] = G["TIPSPY10"].dropna().resample("ME").mean()
    real["GS10 - EXPINF10YR"] = (gs10 - exp10).dropna()
    if spf is not None:
        real["GS10 - SPF CPI10"] = (gs10 - spf).dropna()
    if uk is not None:
        real["UK real 10Y (BoE, month end)"] = uk
    rows = []
    for name, s in real.items():
        s = s.dropna()
        cur = float(s.iloc[-1])
        r = {"series": name, "start": f"{s.index[0]:%Y-%m}", "latest": f"{s.index[-1]:%Y-%m}", "cur": cur,
             "max": f"{s.max():.2f} ({s.idxmax():%Y-%m})"}
        for w in ("1982", "1985", "1999", "2003", "2010"):
            x = s.loc[f"{w}-01":]
            r[f"pct {w}+"] = pct_le(x, cur) if s.index[0] <= pd.Timestamp(f"{w}-01-31") + pd.Timedelta(days=62) else np.nan
        r["pct full"] = pct_le(s, cur)
        rows.append(r)
    print(pd.DataFrame(rows).set_index("series").round(3).to_string())
    print("\n  Same windows but scoring the chart's 2.95% against each US series (are they comparable?):")
    rows = []
    for name, s in real.items():
        if name.startswith("UK"):
            continue
        s = s.dropna()
        r = {"series": name}
        for w in ("1982", "1999", "2003", "2010"):
            r[f"pct(2.95) {w}+"] = pct_le(s.loc[f"{w}-01":], NOW_TIPS) if s.index[0] <= pd.Timestamp(f"{w}-03-31") else np.nan
        rows.append(r)
    print(pd.DataFrame(rows).set_index("series").round(3).to_string())
    # level differences between series where they overlap
    j = pd.concat(real, axis=1).loc["2003":"2026"]
    print("\n  Mean level difference vs DFII10 (2003+ overlap), pp:")
    for c in j.columns[1:]:
        dd = (j[c] - j.iloc[:, 0]).dropna()
        if len(dd):
            print(f"   {c:32s} mean {dd.mean():+.2f}  corr(levels) {j[[j.columns[0], c]].dropna().corr().iloc[0, 1]:.3f}  n={len(dd)}")
    print("\n  [post-run] Gap between survey/model real yield and TIPS (proxy - DFII10, monthly), current vs history:")
    for c in ("GS10 - EXPINF10YR", "GS10 - SPF CPI10"):
        if c in real:
            gp = (real[c] - tips_m).dropna()
            print(f"   {c:20s} - DFII10: latest {gp.iloc[-1]:+.2f} ({gp.index[-1]:%Y-%m}), mean {gp.mean():+.2f}, pct {pct_le(gp, gp.iloc[-1]):.3f}, "
                  f"min {gp.min():+.2f} ({gp.idxmin():%Y-%m})")
    gp = (mfirst_to_end(S["EXPINF10YR"]) - S["T10YIE"].resample("ME").mean()).dropna()
    print(f"   EXPINF10YR - T10YIE: latest {gp.iloc[-1]:+.2f} ({gp.index[-1]:%Y-%m}), mean {gp.mean():+.2f}, pct {pct_le(gp, gp.iloc[-1]):.3f}")
    print("\n  Proxy (GS10 - EXPINF10YR) yearly maxima before 2003 (where the long series puts the 1980s-90s):")
    px = real["GS10 - EXPINF10YR"]
    yr = px.groupby(px.index.year).agg(["max", "mean"])
    print("   " + "  ".join(f"{y}:{m:.1f}/{a:.1f}" for y, (m, a) in yr.loc[1982:2002].iterrows()))

    print("\nB2 Fed funds: current target mid", cur_mid)
    pol = target_spliced_monthly(cache)
    rows = []
    for name, s in {"FEDFUNDS effective (monthly)": ffm, "spliced target (FEDFUNDS<1982-10, target/mid after)": pol}.items():
        r = {"series": name}
        for w in ("1954", "1971", "1982", "2000", "2009"):
            x = s.loc[f"{w}-01":]
            r[f"pct {w}+"] = pct_le(x, cur_mid)
            r[f"N {w}+"] = len(x)
        rows.append(r)
    print(pd.DataFrame(rows).set_index("series").round(3).to_string())

    print("\nB3 Gold, nominal and real (deflated by CPI to the latest CPI month; pre-1960 official price)")
    rg = (gl * float(cpi.iloc[-1]) / cpi.reindex(gl.index)).dropna()
    rg_now = float(rg.iloc[-1])
    print(f"  real gold now ({rg.index[-1]:%Y-%m}, in {cpi_sa.index[-1]:%Y-%m} dollars) = {rg_now:.0f}; "
          f"max before 2024 {rg.loc[:'2023'].max():.0f} ({rg.loc[:'2023'].idxmax():%Y-%m}); "
          f"1980-01 {rg.loc['1980-01'].iloc[0]:.0f}; 2011-09 {rg.loc['2011-09'].iloc[0]:.0f}; 2026-02 {rg.loc['2026-02'].iloc[0]:.0f}")
    rows = []
    for w in ("1833", "1913", "1960", "1971-08", "2000"):
        rows.append({"window": w + "+", "N": len(gl.loc[w:]), "pct nominal": pct_le(gl.loc[w:], g_now),
                     "pct real": pct_le(rg.loc[w:], rg_now), "months real > now": int((rg.loc[w:] > rg_now).sum())})
    print(pd.DataFrame(rows).set_index("window").round(4).to_string())
    gb = rg.loc["1862":"1878"] * 3
    print(f"  greenback upper bound (official x3, 1862-78): max real {gb.max():.0f} -> still below now: {gb.max() < rg_now}")
    print(f"  real months above now: " + ", ".join(f"{d:%Y-%m}" for d in rg[rg > rg_now].index))

    # =============================================================== C
    hdr("C. Real policy stance")
    pce_yoy = yoy(core_pce, "PCEPILFE")
    pce_avail = pce_yoy.shift(1, freq="ME")  # at month-end t, core PCE of t-1
    pce_avail = pce_avail.reindex(pd.date_range(pce_avail.index[0], "2026-12-31", freq="ME")).ffill()
    rff = (pol - pce_avail).dropna()
    print(f"  core PCE yoy latest: {pce_yoy.iloc[-1]:.2f} ({pce_yoy.index[-1]:%Y-%m}); policy {pol.index[-1]:%Y-%m} {pol.iloc[-1]:.3f}")
    print(f"  real FF latest ({rff.index[-1]:%Y-%m}) = {rff.iloc[-1]:.2f}; pct 1960+ {pct_le(rff, rff.iloc[-1]):.3f}, "
          f"1982+ {pct_le(rff.loc['1982':], rff.iloc[-1]):.3f}, 2000+ {pct_le(rff.loc['2000':], rff.iloc[-1]):.3f}, "
          f"2009+ {pct_le(rff.loc['2009':], rff.iloc[-1]):.3f}")
    sp_rows = []
    cur_vals = {}
    for name, r10 in {"DFII10 - realFF": tips_m, "(GS10-EXPINF10YR) - realFF": real["GS10 - EXPINF10YR"]}.items():
        sp = (r10 - rff).dropna()
        # current: real 10Y latest available in the latest policy month
        cur = float(sp.iloc[-1])
        if name.startswith("DFII10"):
            cur = NOW_TIPS - float(rff.iloc[-1])
        cur_vals[name] = (sp, cur)
        sp_rows.append({"spread": name, "start": f"{sp.index[0]:%Y-%m}", "cur": cur, "pct full": pct_le(sp, cur),
                        "pct 2003+": pct_le(sp.loc["2003":], cur), "pct 2010+": pct_le(sp.loc["2010":], cur),
                        "min": f"{sp.min():.2f} ({sp.idxmin():%Y-%m})", "max": f"{sp.max():.2f} ({sp.idxmax():%Y-%m})"})
    print(pd.DataFrame(sp_rows).set_index("spread").round(3).to_string())
    sp, cur = cur_vals["(GS10-EXPINF10YR) - realFF"]
    near = (sp - cur).abs() <= 0.25
    print(f"  months with proxy spread within +-0.25pp of current {cur:.2f}: {int(near.sum())}; runs:")
    print("   " + "; ".join(f"{a}..{b}({n})" for a, b, n in runs(near) if n >= 2))
    sp2, cur2 = cur_vals["DFII10 - realFF"]
    near2 = (sp2 - cur2).abs() <= 0.25
    print(f"  months with DFII10 spread within +-0.25pp of current {cur2:.2f}: " + "; ".join(f"{a}..{b}({n})" for a, b, n in runs(near2)))
    # nominal decomposition: KW expected path vs term premium
    kw_y = S["THREEFY10"].resample("ME").mean()
    kw_tp = S["THREEFYTP10"].resample("ME").mean()
    exp_path = (kw_y - kw_tp).dropna()
    dgs10_m = S["DGS10"].resample("ME").mean()
    nom_sp = (dgs10_m - pol).dropna()
    print(f"  nominal DGS10 - policy latest {nom_sp.iloc[-1]:.2f} ({nom_sp.index[-1]:%Y-%m}), pct 1982+ {pct_le(nom_sp.loc['1982':], nom_sp.iloc[-1]):.3f}")
    print(f"  Kim-Wright latest ({kw_tp.index[-1]:%Y-%m}): fitted 10Y {kw_y.iloc[-1]:.2f} = expected avg short rate {exp_path.iloc[-1]:.2f} + TP {kw_tp.iloc[-1]:.2f}; "
          f"TP pct 1990+ {pct_le(kw_tp, kw_tp.iloc[-1]):.3f}, 2003+ {pct_le(kw_tp.loc['2003':], kw_tp.iloc[-1]):.3f}; "
          f"expected path minus current policy {exp_path.iloc[-1] - cur_mid:+.2f}")
    print("  year-end snapshot (Dec avg): policy, realFF, DFII10, DFII10-realFF, KW TP, KW exp.path - policy")
    snap = pd.concat({"policy": pol, "realFF": rff, "DFII10": tips_m, "spread": tips_m - rff, "KW_TP": kw_tp,
                      "exp-policy": exp_path - pol}, axis=1)
    sel = snap[(snap.index.month == 12) & (snap.index.year >= 2003)]
    print(sel.round(2).to_string())

    # =============================================================== D
    hdr("D. Gold level vs TIPS level")
    rgold = (wb * float(cpi.iloc[-1]) / cpi.reindex(wb.index)).rename("rgold")
    dm = pd.concat({"lg": np.log(wb), "lrg": np.log(rgold), "tips": tips_m}, axis=1).dropna()
    ins = dm.loc["2003-01":"2021-12"]
    oos = dm.loc["2022-01":]
    fits = {}
    for yv in ("lg", "lrg"):
        b, t, r2 = nw_coef(ins["tips"].to_numpy(), ins[yv].to_numpy(), 12)
        res_all = dm[yv] - (b[0] + b[1] * dm["tips"])
        fits[yv] = (b, res_all)
        fair = math.exp(b[0] + b[1] * NOW_TIPS)
        e_in = res_all.loc[ins.index].to_numpy()
        print(f"  D{1 if yv == 'lg' else 2} ln({'nominal' if yv == 'lg' else 'real'} gold) = {b[0]:.3f} + {b[1]:.3f} x DFII10  "
              f"(NW t {t[1]:.1f}, R2 {r2:.2f}, n {len(ins)}); semi-elasticity {100 * (math.exp(b[1]) - 1):.1f}% per +1pp")
        print(f"     implied value at DFII10 = 2.95%: {fair:.0f} ($/oz{' , ' + cpi_sa.index[-1].strftime('%Y-%m') + ' dollars' if yv == 'lrg' else ''}); "
              f"actual {wb.index[-1]:%Y-%m} {float(np.exp(dm[yv].iloc[-1])):.0f} -> premium {100 * res_all.iloc[-1]:.0f} log-pts "
              f"(x{math.exp(res_all.iloc[-1]):.2f})")
        print(f"     D3 Engle-Granger ADF t on in-sample residuals (p=3): {adf_t(e_in, 3):.2f}  (5% crit about -3.34, 10% about -3.04); "
              f"residual AR(1) {np.corrcoef(e_in[1:], e_in[:-1])[0, 1]:.3f}; in-sample resid range {e_in.min():+.2f}..{e_in.max():+.2f}")
        ye = res_all[(res_all.index.month == 12) | (res_all.index == res_all.index[-1])].loc["2011":]
        print("     residual (log-pts) at year end: " + ", ".join(f"{d:%Y-%m} {100 * v:+.0f}" for d, v in ye.items()))
        print("     2026 monthly residual: " + ", ".join(f"{d:%m} {100 * v:+.0f}" for d, v in res_all.loc["2025-12":].items()))
    # sub-period level fits (stability)
    for a, z in (("2003-01", "2012-12"), ("2013-01", "2021-12"), ("2022-01", "2026-12")):
        x = dm.loc[a:z]
        b, t, r2 = nw_coef(x["tips"].to_numpy(), x["lg"].to_numpy(), 12)
        print(f"     level fit {a}..{x.index[-1]:%Y-%m}: slope {b[1]:+.3f} (NW t {t[1]:.1f}), R2 {r2:.2f}")

    print("\n  D4 Monthly changes: dln gold (WB avg) on dDFII10 (monthly avg)")
    ch_ = dm.diff().dropna()
    for a, z in (("2003-02", "2021-12"), ("2022-01", "2026-12"), ("2025-01", "2026-12"), ("2026-01", "2026-12")):
        x = ch_.loc[a:z]
        b, t, r2 = nw_coef(x["tips"].to_numpy(), x["lg"].to_numpy(), 3)
        print(f"     {a}..{x.index[-1]:%Y-%m}: beta {b[1]:+.3f} per +1pp (NW t {t[1]:.1f}), R2 {r2:.2f}, n {len(x)}, corr {x['lg'].corr(x['tips']):+.2f}")
    b_ch = nw_coef(ch_.loc["2003-02":"2021-12", "tips"].to_numpy(), ch_.loc["2003-02":"2021-12", "lg"].to_numpy(), 3)[0][1]

    print("\n  D5 2026 split (log-pts)")
    b_lvl = fits["lg"][0][1]
    for a in ("2025-12", "2026-01", "2026-02"):
        z = dm.index[-1]
        dlg = dm["lg"].iloc[-1] - dm.loc[a, "lg"].iloc[0]
        dt = dm["tips"].iloc[-1] - dm.loc[a, "tips"].iloc[0]
        print(f"     {a} -> {z:%Y-%m}: dln gold {100 * dlg:+.1f}; dDFII10 {dt:+.2f}pp; level-model part {100 * b_lvl * dt:+.1f}, "
              f"residual {100 * (dlg - b_lvl * dt):+.1f}; change-model (beta {b_ch:+.3f}) part {100 * b_ch * dt:+.1f}, residual {100 * (dlg - b_ch * dt):+.1f}")
    r = fits["lg"][1]
    print(f"     premium: peak {100 * r.max():+.0f} ({r.idxmax():%Y-%m}); now {100 * r.iloc[-1]:+.0f}; 2025-12 {100 * r.loc['2025-12'].iloc[0]:+.0f}; "
          f"share of peak premium unwound {(r.max() - r.iloc[-1]) / r.max():.0%}")

    print("\n  D6 Weekly (Friday) dln GLD vs dDFII10, rolling correlation")
    try:
        gld = gld_daily()
        wk = pd.concat({"g": np.log(gld).resample("W-FRI").last(), "t": tips_d.resample("W-FRI").last()}, axis=1).dropna()
        wk = wk.loc[:"2026-11-27"].diff().dropna()
        c52 = wk["g"].rolling(52).corr(wk["t"])
        c104 = wk["g"].rolling(104).corr(wk["t"])
        b52 = wk["g"].rolling(52).cov(wk["t"]) / wk["t"].rolling(52).var()
        tab = pd.concat({"corr52": c52, "corr104": c104, "beta52 (per 1pp)": b52}, axis=1)
        ye = tab[tab.index.isin(tab.groupby(tab.index.year).tail(1).index)].loc["2011":]
        print(ye.round(2).to_string())
        print("     2026 month-ends:")
        print(tab.loc["2025-12":].groupby(tab.loc["2025-12":].index.to_period("M")).tail(1).round(2).to_string())
        y26 = wk.loc["2026-01-01":]
        b, t, r2 = nw_coef(y26["t"].to_numpy(), y26["g"].to_numpy(), 4)
        print(f"     calendar 2026 weekly: corr {y26['g'].corr(y26['t']):+.2f}, beta {b[1]:+.3f} (NW t {t[1]:.1f}), n {len(y26)}; "
              f"2016-21 corr {wk.loc['2016':'2021', 'g'].corr(wk.loc['2016':'2021', 't']):+.2f}; "
              f"2022-24 {wk.loc['2022':'2024', 'g'].corr(wk.loc['2022':'2024', 't']):+.2f}; 2025 {wk.loc['2025', 'g'].corr(wk.loc['2025', 't']):+.2f}")
        h1, h2 = wk.loc["2026-01":"2026-06"], wk.loc["2026-07":"2026-11"]
        print(f"     2026H1 corr {h1['g'].corr(h1['t']):+.2f} (n {len(h1)}); 2026-07..11 corr {h2['g'].corr(h2['t']):+.2f} (n {len(h2)})")
    except Exception as e:
        print("     GLD unavailable:", e)
        FAILED.append(f"GLD local: {e}")

    # =============================================================== E
    hdr("E. Forward behaviour after real-yield extremes (expanding thresholds, no look-ahead)")
    sigs = {"(i) GS10-EXPINF10YR": real["GS10 - EXPINF10YR"], "(iii) DFII10": tips_m}
    if spf is not None:
        sigs["(ii) GS10-SPF CPI10"] = real["GS10 - SPF CPI10"]
    be_m = G["BKEVEN10"].resample("ME").mean() if G is not None else S["T10YIE"].resample("ME").mean()
    gold_m = wb
    rgold_m = rgold
    eq_lr = np.log1p(ff["mkt_rf"] + ff["rf"]) - np.log1p(ff["rf"])
    H = (3, 6, 12, 24)

    def outcomes(x: pd.Series) -> pd.DataFrame:
        o = {}
        for h in H:
            o[f"dR {h}m"] = x.shift(-h) - x
            o[f"gold {h}m"] = (np.log(gold_m.shift(-1 - h) / gold_m.shift(-1))).reindex(x.index)
            o[f"rgold {h}m"] = (np.log(rgold_m.shift(-1 - h) / rgold_m.shift(-1))).reindex(x.index)
            o[f"eq {h}m"] = eq_lr.rolling(h).sum().shift(-h).reindex(x.index)
            o[f"dBE {h}m"] = (be_m.shift(-h) - be_m).reindex(x.index)
        return pd.DataFrame(o)

    for sname, x in sigs.items():
        x = x.dropna()
        out = outcomes(x)
        thr = x.expanding(min_periods=60).quantile(0.9)
        trig = {"E1 top decile (expanding)": x > thr, "E2 +100bp in 12m": (x - x.shift(12)) >= 1.0}
        if not sname.startswith("(iii)"):  # added after the first run (E1 never fires on the 1982+ proxy)
            trig["E1' top decile (trailing 240m, min 120) [post-run]"] = x > x.rolling(240, min_periods=120).quantile(0.9)
        for tname, m in trig.items():
            m = m.fillna(False)
            months = m[m].index
            eps, last = [], None
            for d in months:
                if last is None or (d.to_period("M") - last.to_period("M")).n > 12:
                    eps.append(d)
                last = d
            print(f"\n  {sname} | {tname}: sample {x.index[0]:%Y-%m}..{x.index[-1]:%Y-%m}, trigger months {len(months)}, "
                  f"independent episodes {len(eps)}; currently triggered: {bool(m.iloc[-1])}")
            if not eps:
                continue
            ep_tab = out.loc[eps, [f"dR 12m", "gold 12m", "rgold 12m", "eq 12m", "dBE 12m", "dR 24m", "gold 24m", "eq 24m"]].copy()
            ep_tab.insert(0, "x", x.loc[eps])
            ep_tab.index = [d.strftime("%Y-%m") for d in eps]
            print(ep_tab.round(2).to_string())
            rows = []
            for h in H:
                for v in ("dR", "gold", "rgold", "eq", "dBE"):
                    col = f"{v} {h}m"
                    e = out.loc[eps, col].dropna()
                    allm = out.loc[m[m].index, col].dropna()
                    base = out[col].dropna()
                    if len(base) == 0:
                        continue
                    te = e.mean() / (e.std(ddof=1) / math.sqrt(len(e))) if len(e) >= 3 and e.std(ddof=1) > 0 else np.nan
                    rows.append({"h": h, "var": v, "n_ep": len(e), "ep mean": e.mean(), "ep share>0": (e > 0).mean() if len(e) else np.nan,
                                 "t(ep)": te, "trig-months mean": allm.mean(), "n months": len(allm), "uncond mean": base.mean(),
                                 "uncond share>0": (base > 0).mean()})
            print(pd.DataFrame(rows).set_index(["h", "var"]).round(3).to_string())

    # =============================================================== F
    hdr("F. Joint state: real 10Y and real gold both in top quintile")
    for sname, x in {"GS10-EXPINF10YR (1982+)": real["GS10 - EXPINF10YR"], "DFII10 (2003+)": tips_m}.items():
        j = pd.concat({"r": x, "g": rgold}, axis=1).dropna()
        full = (j["r"] >= j["r"].quantile(0.8)) & (j["g"] >= j["g"].quantile(0.8))
        er = j["r"] >= j["r"].expanding(60).quantile(0.8)
        eg = j["g"] >= j["g"].expanding(60).quantile(0.8)
        exp_ = (er & eg) & j["r"].expanding(60).count().ge(60)
        print(f"\n  {sname}: n={len(j)} ({j.index[0]:%Y-%m}..{j.index[-1]:%Y-%m}); full-sample quintile cut r>={j['r'].quantile(0.8):.2f}, "
              f"real gold>={j['g'].quantile(0.8):.0f}")
        print(f"   full-sample: joint months {int(full.sum())} ({full.mean():.1%}); runs: " + "; ".join(f"{a}..{b}({n})" for a, b, n in runs(full)))
        print(f"   expanding  : joint months {int(exp_.sum())} ({exp_.loc[exp_.index[59]:].mean():.1%} of eligible); runs: "
              + "; ".join(f"{a}..{b}({n})" for a, b, n in runs(exp_)))
        print(f"   independence benchmark 4%; share of months r top-quintile {(j['r'] >= j['r'].quantile(0.8)).mean():.1%}; "
              f"corr(r, ln real gold) levels {j['r'].corr(np.log(j['g'])):+.2f}")
        # how far into the joint tail: percentile pair now
        print(f"   latest ({j.index[-1]:%Y-%m}) full-sample pct: real yield {pct_le(j['r'], j['r'].iloc[-1]):.3f}, real gold {pct_le(j['g'], j['g'].iloc[-1]):.3f}; "
              f"months with both >= those pcts: {int(((j['r'] >= j['r'].iloc[-1]) & (j['g'] >= j['g'].iloc[-1])).sum())}")
        both90 = (j["r"] >= j["r"].quantile(0.9)) & (j["g"] >= j["g"].quantile(0.9))
        print(f"   both in top decile (full sample): {int(both90.sum())} months: " + "; ".join(f"{a}..{b}({n})" for a, b, n in runs(both90)))

    # =============================================================== G
    hdr("G. Breakeven minus realised CPI yoy (CPI of t-1 at month-end t)")
    cpi_yoy = yoy(cpi_sa, "CPIAUCSL")
    core_yoy = yoy(core_cpi, "CPILFESL")
    print(f"  latest CPI yoy {cpi_yoy.iloc[-1]:.2f} ({cpi_yoy.index[-1]:%Y-%m}); core {core_yoy.iloc[-1]:.2f}; "
          f"recent: " + ", ".join(f"{d:%y-%m} {v:.2f}" for d, v in cpi_yoy.loc["2026-01":].items()))
    idx = pd.date_range("1999-01-31", "2026-12-31", freq="ME")
    av = cpi_yoy.shift(1, freq="ME").reindex(idx).ffill()
    avc = core_yoy.shift(1, freq="ME").reindex(idx).ffill()
    rows = []
    bes = {"T10YIE (2003+)": S["T10YIE"].resample("ME").mean()}
    if G is not None:
        bes["GSW BKEVEN10 zero (1999+)"] = G["BKEVEN10"].resample("ME").mean()
    for name, b_ in bes.items():
        for lab, infl in (("headline", av), ("core", avc)):
            gap = (b_ - infl).dropna()
            cur = float(gap.iloc[-1])
            rows.append({"breakeven": name, "vs": lab, "latest month": f"{gap.index[-1]:%Y-%m}", "BE": float(b_.dropna().iloc[-1]),
                         "infl used": float(infl.loc[gap.index[-1]]), "gap": cur, "pct": pct_le(gap, cur),
                         "min": f"{gap.min():.2f} ({gap.idxmin():%Y-%m})", "n": len(gap)})
    print(pd.DataFrame(rows).set_index(["breakeven", "vs"]).round(3).to_string())
    gap = (bes["T10YIE (2003+)"] - av).dropna()
    spot = float(S["T10YIE"].loc["2026-12-03"]) - float(cpi_yoy.iloc[-1])
    print(f"  spot check: T10YIE 2026-12-03 minus latest CPI yoy = {spot:.2f}, pct vs monthly 2003+ {pct_le(gap, spot):.3f}; "
          f"with Sep CPI 3.7: {float(S['T10YIE'].loc['2026-12-03']) - 3.7:.2f}, pct {pct_le(gap, float(S['T10YIE'].loc['2026-12-03']) - 3.7):.3f}")
    print("  months with gap <= -1.5: " + "; ".join(f"{a}..{b}({n})" for a, b, n in runs(gap <= -1.5)))

    hdr("Source failures")
    print("\n".join(FAILED) if FAILED else "none")


if __name__ == "__main__":
    main()
