"""Exploratory probe: a monthly US-centric macro "position" map (state vector, pillar scores,
unusualness, historical analogs) and an honest expanding-window check of the analog method.

NOT preregistered. Nothing printed here may go into ledger/. The design and the test list were
written in docs/macro-position/prototype_probe.md (section 0) before the first run.
The pre-1993 US sample was already used once as a holdout (ledger/experiments/
20261202-macro-modules-pre1993-holdout*); here it is ordinary in-sample exploration.

Parts (numbering follows the note):
  1  state vector: 32 factors in 7 pillars; level, expanding and fixed-window percentiles,
     anchored gaps
  2  pillar scores (mean signed expanding percentile) and Mahalanobis unusualness
     (expanding covariance, Ledoit-Wolf shrinkage)
  3  nearest-neighbour analogs of the latest month and what followed (6/12/24m),
     vs the unconditional distribution and vs random date sets
  4  expanding-window predictive check of the analog method (3 specs x 4 targets), a
     growth x inflation regime table, and two unusualness tests
  5  robustness of the current readings (drop a pillar, window, normalisation, weights)

Inputs (public; downloaded once into <cache_dir>, later runs read the cache):
  fred/<ID>.csv                         FRED fredgraph.csv (default client UA)
  wb/CMO-Historical-Data-Monthly.xlsx   World Bank Pink Sheet (monthly average prices / indices)
  nyfed/HLW.xlsx                        NY Fed Holston-Laubach-Williams r* (one-sided)
  ff/F-F_Research_Data_Factors.csv, ff/F-F_Research_Data_Factors_daily.csv   Ken French
  shiller/ie_data.csv                   Shiller ie_data.xls 'Data' sheet converted to csv
      (no xls reader in .venv: if only the xls is present the script prints the one-off
       conversion command for a throwaway venv with xlrd)

Usage (repository root):  .venv/bin/python notebooks/macro_position_probe.py <cache_dir>
"""

from __future__ import annotations

import io
import math
import re
import sys
import warnings
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from lxml import etree

warnings.filterwarnings("ignore", category=RuntimeWarning)
pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 200)

FRED_IDS = [
    "FEDFUNDS", "GS1", "GS10", "DGS10", "TB3MS", "BAA",
    "CPIAUCNS", "CPILFENS", "CPILFESL", "UNRATE", "PAYEMS", "INDPRO", "ICSA", "HOUST",
    "M2SL", "MICH", "WTISPLC", "TWEXMMTH", "DTWEXBGS", "IRLTLT01DEM156N", "USREC",
    "DFII10", "T10YIE", "SP500",
]
WB_PAGE = "https://www.worldbank.org/en/research/commodity-markets"
WB_FALLBACK = (
    "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/"
    "related/CMO-Historical-Data-Monthly.xlsx"
)
HLW_URL = (
    "https://www.newyorkfed.org/medialibrary/media/research/economists/williams/data/"
    "Holston_Laubach_Williams_current_estimates.xlsx"
)
FF_BASE = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
SHILLER_PAGE = "https://shillerdata.com/"
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
FAILED: list[str] = []

NOW = pd.Timestamp("2026-11-30")  # latest decision month (month end)
START = pd.Timestamp("1973-01-31")
EXCL = 36  # months excluded before the target month in analog searches
GAP = 12  # minimum spacing between chosen analogs (months)
RNG = np.random.default_rng(20261206)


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
    _once(cache / "nyfed" / "HLW.xlsx", lambda p: p.write_bytes(_get(HLW_URL).content))
    for name in ("F-F_Research_Data_Factors", "F-F_Research_Data_Factors_daily"):
        def ff(p: Path, name=name) -> None:
            with zipfile.ZipFile(io.BytesIO(_get(FF_BASE + name + "_CSV.zip").content)) as z:
                inner = next(n for n in z.namelist() if n.lower().endswith(".csv"))
                p.write_bytes(z.read(inner))
        _once(cache / "ff" / f"{name}.csv", ff)

    def shiller_xls(p: Path) -> None:
        page = _get(SHILLER_PAGE).text
        m = re.search(r"//img1\.wsimg\.com/[^\"' >]*ie_data\.xls[^\"' >]*", page)
        p.write_bytes(_get("https:" + m.group(0)).content)

    csv = cache / "shiller" / "ie_data.csv"
    if not csv.exists():
        _once(cache / "shiller" / "ie_data.xls", shiller_xls)
        try:
            import xlrd  # type: ignore

            sh = xlrd.open_workbook(str(cache / "shiller" / "ie_data.xls")).sheet_by_name("Data")
            rows = [",".join(str(v) for v in sh.row_values(r)) for r in range(7, sh.nrows)]
            csv.write_text("\n".join(rows))
        except ImportError:
            print(
                "No xls reader in this venv. Convert once with a throwaway venv, e.g.\n"
                "  python3 -m venv <scratch>/xlvenv && <scratch>/xlvenv/bin/pip install xlrd\n"
                "  <scratch>/xlvenv/bin/python -I -c \"import xlrd,csv,sys; s=xlrd.open_workbook("
                "sys.argv[1]).sheet_by_name('Data'); w=csv.writer(open(sys.argv[2],'w'));"
                " [w.writerow(s.row_values(r)) for r in range(7,s.nrows)]\" "
                f"{cache / 'shiller' / 'ie_data.xls'} {csv}"
            )
            sys.exit(1)


# ---------------------------------------------------------------- loaders


def fred(cache: Path, sid: str) -> pd.Series:
    d = pd.read_csv(cache / "fred" / f"{sid}.csv", na_values=".")
    d.columns = ["date", "v"]
    s = pd.Series(d["v"].astype(float).to_numpy(), index=pd.to_datetime(d["date"]))
    return s.dropna().rename(sid)


def mfirst_to_end(s: pd.Series) -> pd.Series:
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
            grid.setdefault(int(ref[len(col):]), {})[col] = (
                shared[int(v.text)] if c.get("t") == "s" else v.text
            )
    return grid


def wb_series(cache: Path, sheet: str, label: str) -> pd.Series:
    z = zipfile.ZipFile(cache / "wb" / "CMO-Historical-Data-Monthly.xlsx")
    grid = sheet_grid(z, sheet)
    head = next(r for r, cells in grid.items() if label in [v.strip() for v in cells.values()])
    col = next(k for k, v in grid[head].items() if v.strip() == label)
    rec = {}
    for cells in grid.values():
        key = cells.get("A", "")
        if re.fullmatch(r"\d{4}M\d{2}", key):
            rec[pd.Timestamp(f"{key[:4]}-{key[5:]}-01") + pd.offsets.MonthEnd(0)] = pd.to_numeric(
                cells.get(col), errors="coerce"
            )
    return pd.Series(rec).sort_index().dropna().astype(float).rename(label)


def hlw_rstar(cache: Path) -> pd.Series:
    """US r* (one-sided, but the whole history is re-estimated each release: [rev]).
    Quarter q usable from (quarter end + 4 months)."""
    z = zipfile.ZipFile(cache / "nyfed" / "HLW.xlsx")
    grid = sheet_grid(z, "HLW Estimates")
    rec = {}
    for r, c in grid.items():
        try:
            d = pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(c["A"]))
        except (KeyError, ValueError):
            continue
        v = pd.to_numeric(c.get("K"), errors="coerce")
        if pd.notna(v):
            avail = d + pd.offsets.MonthEnd(3) + pd.offsets.MonthEnd(4)
            rec[avail] = float(v)
    return pd.Series(rec).sort_index().rename("rstar")


def shiller_cape(cache: Path) -> pd.Series:
    d = pd.read_csv(cache / "shiller" / "ie_data.csv", header=None, dtype=str)
    rec = {}
    for _, row in d.iterrows():
        try:
            x = float(row[0])
        except (TypeError, ValueError):
            continue
        if math.isnan(x):
            continue
        y = int(x)
        m = int(round((x - y) * 100))
        if not 1 <= m <= 12:
            continue
        v = pd.to_numeric(row[12], errors="coerce")
        if pd.notna(v):
            rec[pd.Timestamp(year=y, month=m, day=1) + pd.offsets.MonthEnd(0)] = float(v)
    return pd.Series(rec).sort_index().rename("cape")


def ff_file(cache: Path, name: str, daily: bool) -> pd.DataFrame:
    rows = []
    n = 8 if daily else 6
    for line in (cache / "ff" / f"{name}.csv").read_text().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if not daily and "Annual" in line:
            break
        if len(parts) == 5 and len(parts[0]) == n and parts[0].isdigit():
            rows.append((parts[0], float(parts[1]), float(parts[4])))
    df = pd.DataFrame(rows, columns=["d", "mkt_rf", "rf"])
    fmt = "%Y%m%d" if daily else "%Y%m"
    df.index = pd.to_datetime(df["d"], format=fmt)
    if not daily:
        df.index = df.index + pd.offsets.MonthEnd(0)
    return df[["mkt_rf", "rf"]] / 100


# ---------------------------------------------------------------- helpers


def hdr(t: str) -> None:
    print("\n" + "=" * 110 + f"\n{t}\n" + "=" * 110)


def yoy(s: pd.Series, name: str, quiet: bool = False) -> pd.Series:
    """YoY % aligned by calendar month; interior gaps (CPI 2025-10) log-interpolated."""
    full = s.reindex(pd.date_range(s.index[0], s.index[-1], freq="ME"))
    gaps = full[full.isna()].index
    if len(gaps):
        if not quiet:
            print(f"  [{name}] interpolated index level for: " + ", ".join(f"{d:%Y-%m}" for d in gaps))
        full = np.exp(np.log(full).interpolate())
    return (full / full.shift(12) - 1) * 100


def fill_gaps(s: pd.Series) -> pd.Series:
    full = s.reindex(pd.date_range(s.index[0], s.index[-1], freq="ME"))
    return np.exp(np.log(full).interpolate())


def inv_norm(p: np.ndarray) -> np.ndarray:
    """Acklam's inverse normal CDF approximation (|err| < 1.2e-9)."""
    a = [-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00]
    b = [-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00,
         3.754408661907416e00]
    p = np.asarray(p, float)
    out = np.full(p.shape, np.nan)
    lo, hi = 0.02425, 1 - 0.02425
    m = (p > 0) & (p < lo)
    q = np.sqrt(-2 * np.log(p[m]))
    out[m] = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
        (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    m = (p >= lo) & (p <= hi)
    q = p[m] - 0.5
    r = q * q
    out[m] = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (
        ((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    m = (p > hi) & (p < 1)
    q = np.sqrt(-2 * np.log(1 - p[m]))
    out[m] = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
        (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    return out


def pct_of(hist: np.ndarray, v: float) -> float:
    hist = hist[~np.isnan(hist)]
    if len(hist) == 0 or np.isnan(v):
        return np.nan
    return float((hist <= v + 1e-12).mean())


def expanding_pct(x: pd.Series, min_n: int = 36) -> pd.Series:
    a = x.to_numpy(float)
    out = np.full(len(a), np.nan)
    for t in range(len(a)):
        if np.isnan(a[t]):
            continue
        h = a[: t + 1]
        h = h[~np.isnan(h)]
        if len(h) >= min_n:
            out[t] = (h <= a[t] + 1e-12).mean()
    return pd.Series(out, index=x.index)


def lw_cov(z: np.ndarray, shrink: float | None = None) -> tuple[np.ndarray, float]:
    """Ledoit-Wolf shrinkage of the sample covariance toward mu*I (z already ~standardised)."""
    x = z - z.mean(0)
    n, p = x.shape
    s = x.T @ x / n
    mu = np.trace(s) / p
    f = mu * np.eye(p)
    if shrink is None:
        d2 = ((s - f) ** 2).sum() / p
        # sum_k ||x_k x_k' - S||_F^2 = sum_k ||x_k||^4 - n ||S||_F^2
        b2 = (((x**2).sum(1) ** 2).sum() - n * (s**2).sum()) / n**2 / p
        shrink = min(b2, d2) / d2 if d2 > 0 else 1.0
    return shrink * f + (1 - shrink) * s, float(shrink)


def mnum(d: pd.Timestamp) -> int:
    return d.year * 12 + d.month


def thin_select(dist: np.ndarray, months: np.ndarray, k: int, gap: int) -> list[int]:
    order = np.argsort(np.where(np.isnan(dist), np.inf, dist))
    chosen: list[int] = []
    for i in order:
        if np.isnan(dist[i]) or not np.isfinite(dist[i]):
            break
        if gap == 0 or all(abs(months[i] - months[j]) >= gap for j in chosen):
            chosen.append(i)
            if len(chosen) == k:
                break
    return chosen


def pillar_dist(zc: np.ndarray, z0: np.ndarray, groups: list[np.ndarray], mode: str) -> np.ndarray:
    d2 = (zc - z0[None, :]) ** 2
    if mode == "factor":
        return np.sqrt(np.nanmean(d2, axis=1))
    parts = np.column_stack([np.nanmean(d2[:, g], axis=1) for g in groups])
    return np.sqrt(np.nanmean(parts, axis=1))


def eff_t(d: np.ndarray, h: int) -> float:
    d = d[~np.isnan(d)]
    if len(d) < 3 or d.std(ddof=1) == 0:
        return np.nan
    return float(d.mean() / (d.std(ddof=1) / math.sqrt(len(d) / h)))


# ---------------------------------------------------------------- build data


def build(cache: Path):
    idx = pd.date_range("1947-01-31", NOW, freq="ME")

    def M(sid: str) -> pd.Series:
        return mfirst_to_end(fred(cache, sid)).reindex(idx)

    def L(s: pd.Series, k: int) -> pd.Series:
        return s.reindex(idx).shift(k)

    # raw monthly inputs
    ff = M("FEDFUNDS")
    gs1, gs10, tb3, baa = M("GS1"), M("GS10"), M("TB3MS"), M("BAA")
    cpi_nsa = mfirst_to_end(fred(cache, "CPIAUCNS"))
    core_nsa = mfirst_to_end(fred(cache, "CPILFENS"))
    core_sa = mfirst_to_end(fred(cache, "CPILFESL"))
    cpi_y = yoy(cpi_nsa, "CPIAUCNS").reindex(idx)
    core_y = yoy(core_nsa, "CPILFENS").reindex(idx)
    csa = fill_gaps(core_sa)
    core3 = (((csa / csa.shift(3)) ** 4 - 1) * 100).reindex(idx)
    cpi_lvl = fill_gaps(cpi_nsa).reindex(idx)
    # UNRATE 2025-10 was never published (2025 shutdown): linear interpolation of the interior gap
    # (post-run bug fix; it also leaks the 2025-11 value into the 2025-11 decision month by one month)
    unrate = M("UNRATE")
    unrate = unrate.where(unrate.index > unrate.last_valid_index(), unrate.interpolate(limit_area="inside"))
    payems, indpro, houst, m2 = M("PAYEMS"), M("INDPRO"), M("HOUST"), M("M2SL")
    mich = M("MICH")
    wti = M("WTISPLC")
    de10 = M("IRLTLT01DEM156N")
    usrec = M("USREC")
    rstar = hlw_rstar(cache)
    rstar_m = rstar.reindex(rstar.index.union(idx)).ffill().reindex(idx)
    cape = shiller_cape(cache).reindex(idx)
    gold = wb_series(cache, "Monthly Prices", "Gold").reindex(idx)
    copper = wb_series(cache, "Monthly Prices", "Copper").reindex(idx)
    nonen = wb_series(cache, "Monthly Indices", "Non-energy **").reindex(idx)

    # dollar: major-currency index to 2005-12, broad index from 2006-01 (ratio splice)
    twm = M("TWEXMMTH")
    broad = fred(cache, "DTWEXBGS").resample("ME").mean().reindex(idx)
    ratio = broad.loc["2006-01-31"] / twm.loc["2006-01-31"]
    dollar = pd.concat([twm.loc[:"2005-12-31"] * ratio, broad.loc["2006-01-31":]]).reindex(idx)

    # initial claims: week ending Saturday s is published on s+5; month-end mean of last 4 weeks
    icsa = fred(cache, "ICSA")
    c4 = icsa.rolling(4).mean()
    c4.index = c4.index + pd.Timedelta(days=5)
    claims = c4.reindex(c4.index.union(idx)).ffill().reindex(idx)

    # equities: French monthly/daily, extended with FRED SP500 (price + 1.1%/yr dividend)
    ffm = ff_file(cache, "F-F_Research_Data_Factors", daily=False)
    ffd = ff_file(cache, "F-F_Research_Data_Factors_daily", daily=True)
    sp = fred(cache, "SP500")
    tb3_m = tb3 / 1200
    eq_m = (ffm["mkt_rf"] + ffm["rf"]).reindex(idx)
    rf_m = ffm["rf"].reindex(idx)
    sp_me = sp.resample("ME").last()
    sp_ret = (sp_me / sp_me.shift(1) - 1 + 0.011 / 12).reindex(idx)
    ext = idx[idx > ffm.index[-1]]
    eq_m.loc[ext] = sp_ret.loc[ext]
    rf_m.loc[ext] = tb3_m.shift(1).loc[ext]
    d_ret = ffd["mkt_rf"] + ffd["rf"]
    sp_d = sp.pct_change().dropna() + 0.011 / 252
    d_ret = pd.concat([d_ret, sp_d[sp_d.index > d_ret.index[-1]]])
    rv = (d_ret.rolling(63).std() * math.sqrt(252) * 100).resample("ME").last().reindex(idx)
    eq_lx = np.log1p(eq_m) - np.log1p(rf_m)  # monthly log excess

    # 10Y constant-maturity bond monthly return from DGS10 month-end yields
    y10 = fred(cache, "DGS10").resample("ME").last().reindex(idx)
    y0, y1 = y10.shift(1) / 100, y10 / 100
    n = 20 - 1 / 6  # semiannual periods left after one month
    price = (y0 / 2) * (1 - (1 + y1 / 2) ** (-n)) / (y1 / 2) + (1 + y1 / 2) ** (-n)
    bond_r = price - 1 + y0 / 12
    bond_lx = np.log1p(bond_r) - np.log1p(rf_m)
    gold_lx = np.log(gold / gold.shift(1)) - np.log1p(rf_m)

    # ---------------- factors (point in time at month end; L = publication lag)
    core_y_l1 = L(core_y, 1)
    core_avg36 = L(core_y.rolling(36).mean(), 1)
    real10 = gs10 - core_avg36
    ur_l1 = L(unrate, 1)
    ur3 = unrate.rolling(3).mean()
    sahm = L(ur3 - ur3.rolling(13).min(), 1)
    spread = baa - gs10
    cpi_l1 = L(cpi_lvl, 1)

    F = pd.DataFrame(index=idx)
    F["ff"] = ff
    F["real_ff"] = ff - core_y_l1
    F["real10"] = real10
    F["real10_gap"] = real10 - rstar_m
    F["path_1y_ff"] = gs1 - ff
    F["slope_10y3m"] = gs10 - tb3
    F["cpi_yoy"] = L(cpi_y, 1)
    F["core_yoy"] = core_y_l1
    F["core_accel"] = L(core3 - core_y, 1)
    F["mich1y"] = L(mich, 1)
    F["unrate"] = ur_l1
    F["sahm_gap"] = sahm
    F["payrolls_yoy"] = L(100 * np.log(payems / payems.shift(12)), 1)
    F["indpro_yoy"] = L(100 * np.log(indpro / indpro.shift(12)), 1)
    F["claims_yoy"] = 100 * np.log(claims / claims.shift(12))
    F["houst_yoy"] = L(100 * np.log(houst / houst.shift(12)), 1)
    F["copper_gold"] = 100 * np.log(copper / gold)
    F["baa_spread"] = spread
    F["baa_d6"] = spread - spread.shift(6)
    F["eq_rvol63"] = rv
    F["dollar_12m"] = 100 * np.log(dollar / dollar.shift(12))
    F["dollar_dev60"] = 100 * (np.log(dollar) - np.log(dollar).rolling(60).mean())
    F["real_m2_yoy"] = L(100 * np.log(m2 / m2.shift(12)) - cpi_y, 1)
    F["us_de_10y"] = gs10 - L(de10, 2)
    F["cape"] = cape
    F["ecy"] = 100 / cape - real10
    F["eq_mom12"] = 100 * eq_lx.rolling(12).sum()
    F["real_gold"] = 100 * np.log(gold / cpi_l1)
    F["gold_12m"] = 100 * np.log(gold / gold.shift(12))
    F["real_oil"] = 100 * np.log(wti / cpi_l1)
    F["oil_12m"] = 100 * np.log(wti / wti.shift(12))
    F["nonenergy_12m"] = 100 * np.log(nonen / nonen.shift(12))

    pillars = {
        "P1 policy/real rates (tight)": {"ff": 1, "real_ff": 1, "real10": 1, "real10_gap": 1,
                                         "path_1y_ff": 1, "slope_10y3m": -1},
        "P2 inflation (hot)": {"cpi_yoy": 1, "core_yoy": 1, "core_accel": 1, "mich1y": 1},
        "P3 growth/labour (strong)": {"unrate": -1, "sahm_gap": -1, "payrolls_yoy": 1,
                                      "indpro_yoy": 1, "claims_yoy": -1, "houst_yoy": 1,
                                      "copper_gold": 1},
        "P4 credit/fin. conditions (stress)": {"baa_spread": 1, "baa_d6": 1, "eq_rvol63": 1},
        "P5 dollar/liquidity (tight)": {"dollar_12m": 1, "dollar_dev60": 1, "real_m2_yoy": -1,
                                        "us_de_10y": 1},
        "P6 valuation/risk appetite (rich)": {"cape": 1, "ecy": -1, "eq_mom12": 1},
        "P7 commodities/gold (hot)": {"real_gold": 1, "gold_12m": 1, "real_oil": 1,
                                      "oil_12m": 1, "nonenergy_12m": 1},
    }
    revised = {"real10_gap", "payrolls_yoy", "indpro_yoy", "houst_yoy", "real_m2_yoy",
               "unrate", "sahm_gap", "core_accel", "cape", "ecy"}

    # ---------------- outcomes (from month end t)
    def fwd(x: pd.Series, h: int) -> pd.Series:
        return x.rolling(h).sum().shift(-h)

    O = pd.DataFrame(index=idx)
    for h in (6, 12, 24):
        O[f"eq_ex{h}"] = 100 * fwd(eq_lx, h)
        O[f"bond_ex{h}"] = 100 * fwd(bond_lx, h)
        O[f"gold_ex{h}"] = 100 * fwd(gold_lx, h)
        O[f"dy10_{h}"] = y10.shift(-h) - y10
        O[f"dreal_{h}"] = real10.shift(-h) - real10
    rec = usrec.copy()
    O["rec12"] = pd.concat([rec.shift(-k) for k in range(1, 13)], axis=1).max(axis=1, skipna=False)
    O["rv_fwd3"] = rv.shift(-3)

    extras = pd.DataFrame(index=idx)
    extras["dfii10"] = fred(cache, "DFII10").resample("ME").mean().reindex(idx)
    extras["t10yie"] = fred(cache, "T10YIE").resample("ME").mean().reindex(idx)
    extras["rstar"] = rstar_m
    extras["gold"] = gold
    extras["gs10"] = gs10
    extras["core_y_l1"] = core_y_l1
    extras["usrec"] = usrec

    lastobs = {
        "French monthly end": ffm.index[-1], "French daily end": ffd.index[-1],
        "Shiller CAPE last": shiller_cape(cache).index[-1], "WB gold last": gold.dropna().index[-1],
        "HLW last usable": rstar.index[-1], "CPI last": cpi_nsa.index[-1],
        "UNRATE last": mfirst_to_end(fred(cache, "UNRATE")).index[-1],
        "USREC last": usrec.dropna().index[-1], "DE10 last": mfirst_to_end(fred(cache, "IRLTLT01DEM156N")).index[-1],
    }
    return F, O, pillars, revised, extras, lastobs


# ---------------------------------------------------------------- analysis pieces


def signed_pct_frame(F: pd.DataFrame, pillars: dict) -> pd.DataFrame:
    P = pd.DataFrame(index=F.index)
    for col in F.columns:
        P[col] = expanding_pct(F[col])
    return P


def pillar_scores(P: pd.DataFrame, pillars: dict) -> pd.DataFrame:
    out = pd.DataFrame(index=P.index)
    for name, fs in pillars.items():
        cols = [(P[f] if s > 0 else 1 - P[f]) for f, s in fs.items()]
        out[name] = 100 * pd.concat(cols, axis=1).mean(axis=1)
    return out


def normalise(X: pd.DataFrame, method: str) -> pd.DataFrame:
    """Window-sample normalisation of all rows of X (descriptive lens)."""
    if method == "z":
        z = (X - X.mean()) / X.std()
    elif method == "robust":
        med = X.median()
        mad = (X - med).abs().median() * 1.4826
        z = (X - med) / mad
    elif method == "rank":
        r = X.rank(pct=False)
        n = X.notna().sum()
        z = pd.DataFrame(inv_norm(((r - 0.5) / n).to_numpy()), index=X.index, columns=X.columns)
    else:
        raise ValueError(method)
    return z.clip(-3, 3)


def groups_of(cols: list[str], pillars: dict) -> list[np.ndarray]:
    return [np.array([cols.index(f) for f in fs if f in cols]) for fs in pillars.values()
            if any(f in cols for f in fs)]


def analogs_now(Z: pd.DataFrame, pillars: dict, k: int = 10, mode: str = "pillar",
                now: pd.Timestamp = NOW) -> tuple[list[pd.Timestamp], list[float], np.ndarray]:
    cols = list(Z.columns)
    g = groups_of(cols, pillars)
    z0 = Z.loc[now].to_numpy(float)
    cand = Z.loc[: now - pd.offsets.MonthEnd(EXCL)]
    dist = pillar_dist(cand.to_numpy(float), z0, g, mode)
    months = np.array([mnum(d) for d in cand.index])
    sel = thin_select(dist, months, k, GAP)
    return [cand.index[i] for i in sel], [float(dist[i]) for i in sel], dist


def overlap(a: list[pd.Timestamp], b: list[pd.Timestamp], tol: int = 12) -> int:
    return sum(any(abs(mnum(x) - mnum(y)) <= tol for y in b) for x in a)


def mahal_full(Z: pd.DataFrame, shrink: float | None = None) -> pd.Series:
    x = Z.fillna(0).to_numpy(float)
    c, _ = lw_cov(x, shrink)
    ci = np.linalg.inv(c)
    d2 = np.einsum("ij,jk,ik->i", x, ci, x)
    return pd.Series(d2, index=Z.index)


# ---------------------------------------------------------------- main


def main() -> None:
    cache = Path(sys.argv[1])
    fetch(cache)
    if FAILED:
        print("DOWNLOAD FAILURES:", *FAILED, sep="\n  ")
    F, O, pillars, revised, extras, lastobs = build(cache)
    cols = [f for fs in pillars.values() for f in fs]
    F = F[cols]
    sign = {f: s for fs in pillars.values() for f, s in fs.items()}
    pil_of = {f: p for p, fs in pillars.items() for f in fs}
    tests: list[tuple[str, str, float, float]] = []  # (part, label, stat, t)

    hdr("DATA: last observations and point-in-time notes")
    for k, v in lastobs.items():
        print(f"  {k:22s} {v:%Y-%m-%d}")
    print(f"  decision month NOW = {NOW:%Y-%m}; state vector from {START:%Y-%m}; [rev] = revised series, final vintage used")

    # ============================================================ 1. state vector
    hdr("1. STATE VECTOR: current level, expanding and fixed-window percentiles (signed: + raises pillar)")
    P = signed_pct_frame(F, pillars)
    rows = []
    for f in cols:
        s = F[f]
        first = s.first_valid_index()
        now_v = s.loc[NOW]
        rows.append({
            "pillar": pil_of[f][:2], "factor": f + (" [rev]" if f in revised else ""),
            "sign": "+" if sign[f] > 0 else "-", "start": f"{first:%Y-%m}" if first is not None else "",
            "now": now_v, "pct_exp": 100 * P[f].loc[NOW],
            "pct_1973": 100 * pct_of(s.loc[START:NOW].to_numpy(float), now_v),
            "pct_1982": 100 * pct_of(s.loc["1982-01-31":NOW].to_numpy(float), now_v),
            "pct_2003": 100 * pct_of(s.loc["2003-01-31":NOW].to_numpy(float), now_v),
            "min_1973": s.loc[START:NOW].min(), "med_1973": s.loc[START:NOW].median(),
            "max_1973": s.loc[START:NOW].max(),
        })
    T1 = pd.DataFrame(rows)
    print(T1.round(2).to_string(index=False))
    print("\n  window effect: factors where |pct_1973 - pct_2003| >= 30 points:")
    w = T1[(T1["pct_1973"] - T1["pct_2003"]).abs() >= 30]
    print(w[["factor", "now", "pct_1973", "pct_1982", "pct_2003"]].round(1).to_string(index=False) if len(w) else "  none")

    hdr("1b. ANCHORED GAPS (descriptive)")
    e = extras.loc[NOW]
    gaps = {
        "real10 proxy - HLW r*": (F["real10_gap"], F["real10_gap"].loc[NOW]),
        "real FF - HLW r*": (F["real_ff"] - extras["rstar"], F["real_ff"].loc[NOW] - e["rstar"]),
        "DFII10 (Nov avg) - HLW r* [2003+]": (extras["dfii10"] - extras["rstar"], e["dfii10"] - e["rstar"]),
        "Sahm gap (UR 3mma - 12m low)": (F["sahm_gap"], F["sahm_gap"].loc[NOW]),
        "core CPI yoy - 2": (F["core_yoy"] - 2, F["core_yoy"].loc[NOW] - 2),
        "10Y breakeven (Nov avg) [2003+]": (extras["t10yie"], e["t10yie"]),
        "CAPE / median CAPE since 1881": (None, F["cape"].loc[NOW] / shiller_cape(cache).median()),
        "real gold vs Jan-1980 real gold (log pts)": (None, F["real_gold"].loc[NOW] - F["real_gold"].loc["1980-01-31"]),
    }
    for k, (hist, v) in gaps.items():
        if hist is None:
            print(f"  {k:42s} {v:8.2f}")
        else:
            h82 = hist.loc["1982-01-31":NOW].to_numpy(float)
            h03 = hist.loc["2003-01-31":NOW].to_numpy(float)
            h73 = hist.loc[START:NOW].to_numpy(float)
            print(f"  {k:42s} {v:8.2f}   pct since 1973 {100 * pct_of(h73, v):5.1f}  1982 {100 * pct_of(h82, v):5.1f}  2003 {100 * pct_of(h03, v):5.1f}")
    print(f"  (HLW r* used at NOW = {e['rstar']:.2f}; DFII10 Nov avg {e['dfii10']:.2f}; core CPI yoy (Oct, L1) {e['core_y_l1']:.2f})")

    # ============================================================ 2. pillar scores + unusualness
    hdr("2. PILLAR SCORES (mean signed expanding percentile, 0-100; 50 = historical median). NOT summed.")
    PS = pillar_scores(P, pillars)
    marks = ["1974-09", "1979-12", "1981-06", "1987-09", "1990-09", "1994-12", "1998-09", "2000-03",
             "2004-06", "2006-06", "2008-10", "2011-09", "2013-06", "2015-12", "2018-12",
             "2020-04", "2021-12", "2022-10", "2023-10", "2024-12", "2025-06", "2026-06", "2026-11"]
    tab = PS.loc[[pd.Timestamp(m) + pd.offsets.MonthEnd(0) for m in marks]].copy()
    tab.index = marks
    tab.columns = [c[:2] for c in tab.columns]
    print("  columns:", "; ".join(PS.columns))
    print(tab.round(0).to_string())
    print("\n  current pillar score percentiles vs each pillar score's own history since 1973:")
    for c in PS.columns:
        h = PS[c].loc[START:NOW].to_numpy(float)
        print(f"   {c:38s} score {PS[c].loc[NOW]:5.1f}   own-history pct {100 * pct_of(h, PS[c].loc[NOW]):5.1f}")

    print("\n  Mahalanobis unusualness (expanding z from 1973, NaN->0, expanding LW-shrunk covariance, >=60m)")
    X = F.loc[START:NOW]
    mu = X.expanding(min_periods=36).mean()
    sd = X.expanding(min_periods=36).std()
    d2_exp = pd.Series(np.nan, index=X.index)
    shr_now = np.nan
    for i, t in enumerate(X.index):
        if i < 60:
            continue
        Zt = ((X.iloc[: i + 1] - mu.loc[t]) / sd.loc[t]).clip(-3, 3).fillna(0).to_numpy(float)
        c, shr = lw_cov(Zt)
        zt = Zt[-1]
        d2_exp.loc[t] = float(zt @ np.linalg.solve(c, zt))
        if t == NOW:
            shr_now = shr
            ci_now = np.linalg.inv(c)
            z_now = zt
    d2_pct = expanding_pct(d2_exp, min_n=60)
    p = len(cols)
    print(f"  p = {p}; LW shrinkage at NOW = {shr_now:.2f}; d^2 NOW = {d2_exp.loc[NOW]:.1f} (chi2 mean would be {p})")
    print(f"  NOW percentile vs own history (expanding): {100 * d2_pct.loc[NOW]:.1f}; vs all months 1978+: "
          f"{100 * pct_of(d2_exp.dropna().to_numpy(), d2_exp.loc[NOW]):.1f}")
    contrib = z_now * (ci_now @ z_now)
    print("  d^2 decomposition by pillar (z_i * (S^-1 z)_i summed; can be negative):")
    for name, fs in pillars.items():
        ii = [cols.index(f) for f in fs]
        print(f"   {name:38s} {contrib[ii].sum():6.1f}   largest: " + ", ".join(
            f"{cols[j]} {contrib[j]:+.1f} (z {z_now[j]:+.1f})" for j in sorted(ii, key=lambda j: -abs(contrib[j]))[:2]))
    print("  most unusual months 1978+ (top d^2, one per 12-month episode):")
    s = d2_exp.dropna()
    top = thin_select(-s.to_numpy(), np.array([mnum(d) for d in s.index]), 12, 12)
    print("   " + ", ".join(f"{s.index[i]:%Y-%m} ({s.iloc[i]:.0f})" for i in top))
    print("  last 12 months d^2 / expanding pct: " + ", ".join(
        f"{d:%y-%m} {d2_exp.loc[d]:.0f}/{100 * d2_pct.loc[d]:.0f}" for d in d2_exp.index[-12:]))

    # ============================================================ 3. analogs
    hdr("3. HISTORICAL ANALOGS of NOW (full-sample z since 1973, pillar-balanced Euclidean, exclude last 36m, >=12m apart)")
    Zd = normalise(F.loc[START:NOW], "z")
    an, ad, dist_all = analogs_now(Zd, pillars, k=10)
    cand_idx = Zd.loc[: NOW - pd.offsets.MonthEnd(EXCL)].index
    med_d = np.nanmedian(dist_all)
    print(f"  median distance to all candidates {med_d:.2f}; nearest {ad[0]:.2f} ({ad[0] / med_d:.2f} of median)")
    g = groups_of(cols, pillars)
    z0 = Zd.loc[NOW].to_numpy(float)
    rows = []
    for d, dd in zip(an, ad):
        zc = Zd.loc[d].to_numpy(float)
        pdist = [float(np.sqrt(np.nanmean((zc[gg] - z0[gg]) ** 2))) for gg in g]
        r = {"analog": f"{d:%Y-%m}", "dist": dd}
        for name, v in zip(pillars, pdist):
            r["d" + name[:2]] = v
        for name in pillars:
            r["s" + name[:2]] = PS[name].loc[d]
        rows.append(r)
    A = pd.DataFrame(rows)
    print(A.round(2).to_string(index=False))
    print("  (dPx = per-pillar distance; sPx = that month's pillar score; NOW scores: " +
          ", ".join(f"{c[:2]} {PS[c].loc[NOW]:.0f}" for c in PS.columns) + ")")

    # analog quality: historical nearest-analog distance for each month 1980+
    Zarr = Zd.to_numpy(float)
    months_all = np.array([mnum(d) for d in Zd.index])
    nn = []
    for i, t in enumerate(Zd.index):
        if t < pd.Timestamp("1980-01-31"):
            continue
        cand = Zarr[: max(0, i - EXCL + 1)]
        if len(cand) < 24:
            continue
        nn.append(np.nanmin(pillar_dist(cand, Zarr[i], g, "pillar")))
    nn = np.array(nn)
    print(f"  nearest-analog distance NOW {ad[0]:.2f}: percentile among each month's nearest-analog distance (1980+) = "
          f"{100 * pct_of(nn, ad[0]):.1f}  (high = today has unusually poor analogs)")

    hdr("3b. WHAT FOLLOWED the analogs (ex post). rec12 = NBER recession within 12m (ex post, not knowable in real time)")
    outs = [("eq_ex", "eq excess %"), ("bond_ex", "10Y bond excess %"), ("gold_ex", "gold excess %"),
            ("dy10_", "d10Y pp"), ("dreal_", "d real10 proxy pp")]
    cols_o = [f"{o}{h}" for o, _ in outs for h in (6, 12, 24)] + ["rec12"]
    Aout = O.loc[an, cols_o].copy()
    Aout.index = [f"{d:%Y-%m}" for d in an]
    print(Aout.round(1).to_string())
    unc = O.loc[START: NOW, cols_o]
    summ = pd.DataFrame({
        "analog_mean": Aout.mean(), "analog_median": Aout.median(),
        "unc_mean": unc.mean(), "unc_p25": unc.quantile(0.25), "unc_median": unc.median(),
        "unc_p75": unc.quantile(0.75),
    })
    # random date sets: 10 dates >= 12m apart from the same candidate pool
    pool = O.loc[START: NOW - pd.offsets.MonthEnd(EXCL), cols_o]
    pm = np.array([mnum(d) for d in pool.index])
    pa = pool.to_numpy(float)
    draws = []
    for _ in range(2000):
        order = RNG.permutation(len(pool))
        chosen: list[int] = []
        for i in order:
            if all(abs(pm[i] - pm[j]) >= GAP for j in chosen):
                chosen.append(i)
                if len(chosen) == 10:
                    break
        draws.append(np.nanmean(pa[chosen], axis=0))
    draws = np.array(draws)
    am = Aout.mean().to_numpy(float)
    summ["pct_in_random"] = [100 * float((draws[:, j] <= am[j]).mean()) for j in range(len(cols_o))]
    print(summ.round(2).to_string())
    for j, c in enumerate(cols_o):
        if c.startswith(("eq_ex", "bond_ex", "gold_ex", "dy10_")) or c == "rec12":
            pr = summ["pct_in_random"].iloc[j] / 100
            two = 2 * min(pr, 1 - pr)
            tests.append(("3 analog vs random", c, float(summ["analog_mean"].iloc[j]), two))
    print("  (the analog-vs-random comparison counts 13 tests: eq/bond/gold/d10Y x 6/12/24 + rec12; "
          "the 'two-sided p' is 2*min(pct,1-pct))")
    print("  NOTE: d real10 proxy is reported but not counted (it was not in the pre-written list).")

    # ============================================================ 4. predictive check
    hdr("4. EXPANDING-WINDOW PREDICTIVE CHECK of the analog method (eval 1990-01..2025-11, h = 12)")
    X = F.loc[START:NOW]
    C12 = X - X.shift(12)
    mu = X.expanding(min_periods=36).mean()
    sd = X.expanding(min_periods=36).std()
    sdc = C12.expanding(min_periods=36).std()
    targets = ["eq_ex12", "bond_ex12", "gold_ex12", "rec12"]
    Ot = O.loc[START:NOW, targets]
    evals = X.loc["1990-01-31":"2025-11-30"].index
    months = np.array([mnum(d) for d in X.index])
    specs = {"S1 level k5 thin": ("level", 5, GAP), "S2 level k20 plain": ("level", 20, 0),
             "S3 change k5 thin": ("change", 5, GAP)}
    res = {s: {tg: [] for tg in targets} for s in specs}
    bench = {tg: [] for tg in targets}
    actual = {tg: [] for tg in targets}
    Oarr = Ot.to_numpy(float)
    analog_hist = []
    for t in evals:
        i = X.index.get_loc(t)
        pool_end = i - EXCL  # inclusive index of last candidate
        known_end = i - 12
        for tj, tg in enumerate(targets):
            b = np.nanmean(Oarr[: known_end + 1, tj])
            bench[tg].append(b)
            actual[tg].append(Oarr[i, tj])
        Zl = ((X.iloc[: i + 1] - mu.loc[t]) / sd.loc[t]).clip(-3, 3).to_numpy(float)
        Zc = (C12.iloc[: i + 1] / sdc.loc[t]).clip(-3, 3).to_numpy(float)
        for s, (kind, k, gap) in specs.items():
            Z = Zl if kind == "level" else Zc
            cand = Z[: pool_end + 1]
            dist = pillar_dist(cand, Z[i], g, "pillar")
            sel = thin_select(dist, months[: pool_end + 1], k, gap)
            if s.startswith("S1"):
                analog_hist.append((t, [X.index[j] for j in sel]))
            for tj, tg in enumerate(targets):
                ys = Oarr[sel, tj]
                ys = ys[~np.isnan(ys)]
                if tg == "rec12":
                    base = bench[tg][-1]
                    res[s][tg].append((ys.sum() + 2 * base) / (len(ys) + 2) if len(ys) else np.nan)
                else:
                    res[s][tg].append(ys.mean() if len(ys) else np.nan)
    rows = []
    for s in specs:
        for tg in targets:
            y = np.array(actual[tg]); yb = np.array(bench[tg]); yh = np.array(res[s][tg])
            m = ~np.isnan(y) & ~np.isnan(yb) & ~np.isnan(yh)
            y, yb, yh = y[m], yb[m], yh[m]
            d = (y - yb) ** 2 - (y - yh) ** 2
            r2 = 1 - ((y - yh) ** 2).sum() / ((y - yb) ** 2).sum()
            t_r2 = eff_t(d, 12)
            hit = float((np.sign(yh - yb) == np.sign(y - yb)).mean())
            t_hit = (hit - 0.5) / (0.5 / math.sqrt(len(y) / 12))
            corr = float(np.corrcoef(yh - yb, y - yb)[0, 1])
            row = {"spec": s, "target": tg, "n": int(m.sum()), "OOS_R2_%": 100 * r2, "t_eff": t_r2,
                   "hit": hit, "t_hit": t_hit, "corr(pred-b, y-b)": corr}
            if tg == "rec12":
                bs_m, bs_b = ((yh - y) ** 2).mean(), ((yb - y) ** 2).mean()
                row.update({"Brier_model": bs_m, "Brier_base": bs_b, "BSS_%": 100 * (1 - bs_m / bs_b)})
            rows.append(row)
            tests.append(("4 analog predictive", f"{s} {tg}", 100 * r2, t_r2))
    R = pd.DataFrame(rows)
    print(R.round(3).to_string(index=False))
    print("  Rule written before the run: 'some evidence' = R2 > 0 and t_eff >= 2; 'robust' = t_eff >= 2.9 (Bonferroni over 12).")

    # POST-RUN ADDITION (not in the pre-written list): is the analog recession signal more than
    # the yield curve? Expanding logistic of rec12 on slope_10y3m, fitted on months with known
    # outcome (<= t-12), same evaluation months. One extra test (S1 vs curve).
    sl = F["slope_10y3m"].loc[START:NOW].to_numpy(float)
    yrec = Oarr[:, targets.index("rec12")]
    p_curve = []
    for t in evals:
        i = X.index.get_loc(t)
        xs, ys_ = sl[: i - 12 + 1], yrec[: i - 12 + 1]
        m_ = ~np.isnan(xs) & ~np.isnan(ys_)
        A_ = np.column_stack([np.ones(m_.sum()), xs[m_]])
        b_ = np.zeros(2)
        for _ in range(50):
            pr = 1 / (1 + np.exp(-A_ @ b_))
            W_ = pr * (1 - pr)
            H_ = A_.T @ (A_ * W_[:, None]) + 1e-6 * np.eye(2)
            step = np.linalg.solve(H_, A_.T @ (ys_[m_] - pr))
            b_ += step
            if np.abs(step).max() < 1e-8:
                break
        p_curve.append(float(1 / (1 + np.exp(-(b_[0] + b_[1] * sl[i])))))
    y = np.array(actual["rec12"]); yb = np.array(bench["rec12"]); pc = np.array(p_curve)
    ya = np.array(res["S1 level k5 thin"]["rec12"])
    m_ = ~np.isnan(y)
    bs_c, bs_a, bs_b = [((q[m_] - y[m_]) ** 2).mean() for q in (pc, ya, yb)]
    t_ac = eff_t(((pc - y) ** 2 - (ya - y) ** 2)[m_], 12)
    t_cb = eff_t(((yb - y) ** 2 - (pc - y) ** 2)[m_], 12)
    print(f"\n  [post-run] rec12 Brier: base {bs_b:.3f}, curve-only logistic {bs_c:.3f} (BSS {100 * (1 - bs_c / bs_b):+.1f}%, "
          f"t vs base {t_cb:+.2f}), S1 analog {bs_a:.3f}; S1 better than curve: t_eff {t_ac:+.2f}")
    pavg = (pc + ya) / 2
    print(f"  [post-run] average of curve and S1 analog: Brier {((pavg[m_] - y[m_]) ** 2).mean():.3f} (descriptive, not counted)")
    tests.append(("4 post-run", "S1 rec12 vs curve-only logistic", 100 * (1 - bs_a / bs_c), t_ac))
    # POST-RUN, descriptive: how much of the rec12 skill is recessions already in progress?
    inrec = extras["usrec"].reindex(evals).to_numpy(float)
    for lab, mm in (("months NOT in recession at t (ex post)", (inrec == 0) & m_),
                    ("months in recession at t", (inrec == 1) & m_)):
        b1, b2, b3 = [((q[mm] - y[mm]) ** 2).mean() for q in (yb, ya, pc)]
        print(f"  [post-run] {lab}: n={mm.sum()}, Brier base {b1:.3f}, S1 analog {b2:.3f} (BSS {100 * (1 - b2 / b1):+.1f}%), curve {b3:.3f}")

    # sub-periods for S1 (descriptive split, not extra tests)
    print("\n  S1 OOS R2 by sub-period (descriptive):")
    for a, b in (("1990-01-31", "2004-12-31"), ("2005-01-31", "2025-11-30")):
        mm = (evals >= a) & (evals <= b)
        line = []
        for tg in targets:
            y = np.array(actual[tg])[mm]; yb = np.array(bench[tg])[mm]; yh = np.array(res["S1 level k5 thin"][tg])[mm]
            k_ = ~np.isnan(y) & ~np.isnan(yh)
            line.append(f"{tg} {100 * (1 - ((y[k_] - yh[k_]) ** 2).sum() / ((y[k_] - yb[k_]) ** 2).sum()):+.1f}%")
        print(f"   {a[:7]}..{b[:7]}: " + ", ".join(line))

    # ---------------- regime table
    hdr("4b. GROWTH x INFLATION REGIME (real-time inputs, L1) and forward 12m excess returns, 1973+")
    ip = F["indpro_yoy"]; ur3l = F["unrate"].rolling(3).mean(); cy = F["core_yoy"]
    g1 = ip - ip.shift(6); g2 = -(ur3l - ur3l.shift(6))
    gsig = (g1 / g1.expanding(36).std() + g2 / g2.expanding(36).std()) / 2
    isig = cy - cy.shift(6)
    reg = pd.Series(np.where(gsig > 0, np.where(isig > 0, "G+ I+ (overheat)", "G+ I- (goldilocks)"),
                             np.where(isig > 0, "G- I+ (stagflation)", "G- I- (slowdown)")), index=F.index)
    reg[gsig.isna() | isig.isna()] = np.nan
    W = pd.DataFrame({"reg": reg, "eq": O["eq_ex12"], "bond": O["bond_ex12"], "gold": O["gold_ex12"],
                      "rec12": O["rec12"]}).loc[START:"2025-11-30"]
    unc = W[["eq", "bond", "gold"]].mean()
    rows = []
    for r_, grp in W.groupby("reg"):
        row = {"regime": r_, "months": len(grp), "rec12_freq": grp["rec12"].mean()}
        for a in ("eq", "bond", "gold"):
            x = grp[a].dropna()
            diff = x.mean() - unc[a]
            tt = diff / (x.std(ddof=1) / math.sqrt(len(x) / 12))
            row[f"{a}_mean"] = x.mean(); row[f"{a}_diff"] = diff; row[f"{a}_t"] = tt
            tests.append(("4b regime", f"{r_} {a}", diff, tt))
        rows.append(row)
    print(f"  unconditional 12m excess means: eq {unc['eq']:.1f}%, bond {unc['bond']:.1f}%, gold {unc['gold']:.1f}%")
    print(pd.DataFrame(rows).round(2).to_string(index=False))
    print(f"  current regime ({NOW:%Y-%m}): {reg.loc[NOW]}  (growth signal {gsig.loc[NOW]:+.2f}, core CPI 6m change {isig.loc[NOW]:+.2f}pp)")
    print("  last 12 months: " + ", ".join(f"{d:%y-%m} {str(reg.loc[d])[:5]}" for d in reg.index[-12:]))
    rl = reg.loc[START:NOW].dropna()
    stay = (rl == rl.shift(1)).iloc[1:].mean()
    print(f"  regime persistence: P(same label next month) = {stay:.2f}; median spell length = "
          f"{pd.Series([len(list(gp)) for _, gp in __import__('itertools').groupby(rl)]).median():.0f} months")

    # ---------------- unusualness tests
    hdr("4c. DOES UNUSUALNESS PREDICT? (expanding d^2 pct >= 0.9 vs rest)")
    U = pd.DataFrame({"pct": d2_pct, "eq": O["eq_ex12"], "rv3": O["rv_fwd3"], "rv_now": F["eq_rvol63"]}).loc[:"2025-11-30"].dropna(subset=["pct"])
    flag = U["pct"] >= 0.9
    for lab, col, h in (("U1 eq_ex12", "eq", 12), ("U2 rv_fwd3", "rv3", 3)):
        a = U.loc[flag, col].dropna(); b = U.loc[~flag, col].dropna()
        diff = a.mean() - b.mean()
        se = math.sqrt(a.var(ddof=1) / (len(a) / h) + b.var(ddof=1) / (len(b) / h))
        tests.append(("4c unusualness", lab, diff, diff / se))
        print(f"  {lab}: flagged n={len(a)} mean {a.mean():.2f} vs rest n={len(b)} mean {b.mean():.2f}; diff {diff:+.2f}, t_eff {diff / se:+.2f}")
    a = U.loc[flag, "rv_now"].mean(); b = U.loc[~flag, "rv_now"].mean()
    print(f"  (context: current realised vol when flagged {a:.1f} vs rest {b:.1f} -> U2 is largely vol persistence)")

    # ============================================================ 5. robustness
    hdr("5. ROBUSTNESS of the current readings (full-sample lens as of NOW)")
    base_an = an
    Zb = Zd
    d2b = mahal_full(Zb)
    print(f"  baseline (z, 1973+, pillar-balanced): Mahalanobis full-sample pct {100 * pct_of(d2b.to_numpy(), d2b.loc[NOW]):.1f}; "
          f"analogs {', '.join(f'{d:%Y-%m}' for d in base_an)}")
    rows = []
    for name in pillars:
        keep = {p: fs for p, fs in pillars.items() if p != name}
        kc = [f for fs in keep.values() for f in fs]
        Zk = Zb[kc]
        a2, _, _ = analogs_now(Zk, keep, k=10)
        d2k = mahal_full(Zk)
        rows.append({"variant": f"drop {name[:2]}", "mahal_pct": 100 * pct_of(d2k.to_numpy(), d2k.loc[NOW]),
                     "overlap_top10": overlap(a2, base_an), "analogs": " ".join(f"{d:%y-%m}" for d in a2[:6])})
    for wstart in ("1982-01-31", "2003-01-31"):
        Zw = normalise(F.loc[wstart:NOW], "z")
        a2, _, _ = analogs_now(Zw, pillars, k=10)
        d2w = mahal_full(Zw)
        rows.append({"variant": f"window {wstart[:4]}+", "mahal_pct": 100 * pct_of(d2w.to_numpy(), d2w.loc[NOW]),
                     "overlap_top10": overlap(a2, base_an), "analogs": " ".join(f"{d:%y-%m}" for d in a2[:6])})
    for meth in ("rank", "robust"):
        Zm = normalise(F.loc[START:NOW], meth)
        a2, _, _ = analogs_now(Zm, pillars, k=10)
        d2m = mahal_full(Zm)
        rows.append({"variant": f"norm {meth}", "mahal_pct": 100 * pct_of(d2m.to_numpy(), d2m.loc[NOW]),
                     "overlap_top10": overlap(a2, base_an), "analogs": " ".join(f"{d:%y-%m}" for d in a2[:6])})
    a2, _, _ = analogs_now(Zb, pillars, k=10, mode="factor")
    rows.append({"variant": "factor-equal weights", "mahal_pct": np.nan,
                 "overlap_top10": overlap(a2, base_an), "analogs": " ".join(f"{d:%y-%m}" for d in a2[:6])})
    for shr in (0.5, 1.0):
        d2s = mahal_full(Zb, shrink=shr)
        rows.append({"variant": f"shrink {shr}", "mahal_pct": 100 * pct_of(d2s.to_numpy(), d2s.loc[NOW]),
                     "overlap_top10": np.nan, "analogs": ""})
    print(pd.DataFrame(rows).round(1).to_string(index=False))

    print("\n  pillar scores at NOW under different percentile windows / normalisations:")
    rows = []
    for lab, start in (("expanding (series start)", None), ("since 1973", START), ("since 1982", "1982-01-31"),
                       ("since 2003", "2003-01-31")):
        r = {"lens": lab}
        for name, fs in pillars.items():
            vals = []
            for f, s_ in fs.items():
                if start is None:
                    pc = P[f].loc[NOW]
                else:
                    pc = pct_of(F[f].loc[start:NOW].to_numpy(float), F[f].loc[NOW])
                vals.append(pc if s_ > 0 else 1 - pc)
            r[name[:2]] = 100 * np.nanmean(vals)
        rows.append(r)
    for meth in ("z", "robust"):
        Zm = normalise(F.loc[START:NOW], meth)
        r = {"lens": f"mean signed {meth} (1973+), as 100*Phi"}
        for name, fs in pillars.items():
            v = np.nanmean([Zm[f].loc[NOW] * s_ for f, s_ in fs.items()])
            r[name[:2]] = 100 * 0.5 * (1 + math.erf(v / math.sqrt(2)))
        rows.append(r)
    print(pd.DataFrame(rows).round(0).to_string(index=False))

    # ============================================================ tests
    hdr("TEST COUNT (pre-written list: 13 + 12 + 12 + 2 = 39; plus post-run additions)")
    TT = pd.DataFrame(tests, columns=["part", "label", "stat", "t_or_p"])
    print(TT.groupby("part").size().to_string())
    print(f"  total {len(TT)}")
    sig = TT[(TT["part"] != "3 analog vs random") & (TT["t_or_p"].abs() >= 2)]
    print("  |t| >= 2 (parts 4, 4b, 4c):")
    print(sig.round(2).to_string(index=False) if len(sig) else "  none")
    sigp = TT[(TT["part"] == "3 analog vs random") & (TT["t_or_p"] <= 0.05)]
    print("  analog-vs-random two-sided p <= 0.05:")
    print(sigp.round(3).to_string(index=False) if len(sigp) else "  none")

    # ============================================================ current position
    hdr(f"CURRENT POSITION as of {NOW:%Y-%m} (month-end information; descriptive, not a forecast)")
    for name in pillars:
        fs = pillars[name]
        detail = ", ".join(f"{f} {F[f].loc[NOW]:.2f} (P{100 * P[f].loc[NOW]:.0f})" for f in fs)
        print(f"  {name:38s} {PS[name].loc[NOW]:5.1f}   | {detail}")
    print(f"  Unusualness: d^2 {d2_exp.loc[NOW]:.1f}, expanding pct {100 * d2_pct.loc[NOW]:.0f}")
    print(f"  Regime label: {reg.loc[NOW]}")
    print("  Top analogs (descriptive): " + ", ".join(f"{d:%Y-%m} ({x:.2f})" for d, x in zip(an, ad)))
    print(f"  Analog-mean 12m outcomes (ex post, descriptive): eq {Aout['eq_ex12'].mean():+.1f}% (unc {unc['eq']:+.1f}), "
          f"bond {Aout['bond_ex12'].mean():+.1f}% (unc {unc['bond']:+.1f}), gold {Aout['gold_ex12'].mean():+.1f}% "
          f"(unc {unc['gold']:+.1f}), recession-within-12m {Aout['rec12'].mean():.0%} "
          f"(unc {O.loc[START:NOW, 'rec12'].mean():.0%})")
    print("  Predictive value of the analog method: see part 4 (decide by OOS R2 / t_eff, not by the analog table).")


if __name__ == "__main__":
    main()
