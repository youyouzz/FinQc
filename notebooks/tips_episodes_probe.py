"""Episode tables for docs/tips-gold-2026/episodes.md (exploratory, not preregistered).

Run from the repo root:
    .venv/bin/python notebooks/tips_episodes_probe.py <cache_dir>

<cache_dir> is the shared scratch cache (fred/, wb/, gsw/, ff/ subfolders). Missing
files are downloaded once with the default requests UA.

Inputs
- FRED: DFII10 (10Y TIPS CMT, 2003+), T10YIE (10Y breakeven, 2003+), DGS10,
  FEDFUNDS (monthly effective), CPIAUCSL, MICH (Michigan 1Y expected inflation, 1978+),
  REAINTRATREARAT10Y / EXPINF10YR (Cleveland Fed Haubrich-Pennacchi-Ritchken model:
  nominal yields, swaps and surveys, no TIPS prices), 1982+.
- Fed staff GSW TIPS curve (feds200805.csv): TIPSPY10 par real yield and BKEVENPY10
  par breakeven, 1999+ (Gurkaynak-Sack-Wright 2010). Used for 1999-2002.
- World Bank Pink Sheet: monthly average gold (USD/oz, London PM fix average).
- Ken French: monthly market return (Mkt-RF + RF), for equity paths.

Output: printed tables (episode anchors and +6/+12/+24-month values). No statistical
tests are run; these are descriptive numbers only.
"""

from __future__ import annotations

import io
import re
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from lxml import etree

FRED_IDS = [
    "DFII10",
    "T10YIE",
    "DGS10",
    "FEDFUNDS",
    "CPIAUCSL",
    "MICH",
    "DFEDTARU",
    "REAINTRATREARAT10Y",  # Cleveland Fed model 10Y real rate (no TIPS input), monthly, 1982+
    "EXPINF10YR",  # Cleveland Fed model 10Y expected inflation, monthly, 1982+
]
WB_PAGE = "https://www.worldbank.org/en/research/commodity-markets"
WB_FALLBACK = (
    "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/"
    "related/CMO-Historical-Data-Monthly.xlsx"
)
GSW_URL = "https://www.federalreserve.gov/data/yield-curve-tables/feds200805.csv"
FF_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip"


def _get(url: str, **kw) -> requests.Response:
    r = requests.get(url, timeout=120, **kw)
    r.raise_for_status()
    return r


def fetch(cache: Path) -> None:
    for sub in ("fred", "wb", "gsw", "ff"):
        (cache / sub).mkdir(parents=True, exist_ok=True)
    for sid in FRED_IDS:
        p = cache / "fred" / f"{sid}.csv"
        if not p.exists():
            p.write_text(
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
    g = cache / "gsw" / "feds200805.csv"
    if not g.exists():
        g.write_bytes(_get(GSW_URL).content)
    ff = cache / "ff" / "F-F_Research_Data_Factors.csv"
    if not ff.exists():
        with zipfile.ZipFile(io.BytesIO(_get(FF_URL).content)) as z:
            ff.write_bytes(z.read("F-F_Research_Data_Factors.csv"))


def fred(cache: Path, sid: str) -> pd.Series:
    d = pd.read_csv(cache / "fred" / f"{sid}.csv", na_values=".")
    d.columns = ["date", "v"]
    return pd.Series(
        d["v"].astype(float).to_numpy(), index=pd.to_datetime(d["date"]), name=sid
    ).dropna()


def world_bank_gold(cache: Path) -> pd.Series:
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
    head = next(r for r, cells in grid.items() if "Gold" in cells.values())
    gcol = next(k for k, v in grid[head].items() if v == "Gold")
    assert grid[head + 1].get(gcol) == "($/troy oz)"
    rec = {}
    for cells in grid.values():
        key = cells.get("A", "")
        if re.fullmatch(r"\d{4}M\d{2}", key):
            rec[pd.Timestamp(f"{key[:4]}-{key[5:]}-01")] = pd.to_numeric(
                cells.get(gcol), errors="coerce"
            )
    return pd.Series(rec, name="gold").sort_index().dropna()


def gsw(cache: Path) -> pd.DataFrame:
    p = cache / "gsw" / "feds200805.csv"
    lines = p.read_text().splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("Date,BETA0"))
    d = pd.read_csv(io.StringIO("\n".join(lines[start:])), na_values="NA")
    d["Date"] = pd.to_datetime(d["Date"])
    return d.set_index("Date")[["TIPSPY10", "BKEVENPY10"]].dropna()


def ff_market(cache: Path) -> pd.Series:
    txt = (cache / "ff" / "F-F_Research_Data_Factors.csv").read_text()
    rows = []
    for ln in txt.splitlines():
        parts = [x.strip() for x in ln.split(",")]
        if len(parts) >= 5 and re.fullmatch(r"\d{6}", parts[0]):
            rows.append((parts[0], float(parts[1]) + float(parts[4])))
    s = pd.Series(
        {pd.Timestamp(f"{k[:4]}-{k[4:]}-01"): v / 100 for k, v in rows}, name="mkt"
    )
    return (1 + s.sort_index()).cumprod()


def monthly(s: pd.Series, how: str = "mean") -> pd.Series:
    r = s.resample("MS")
    return r.mean() if how == "mean" else r.last()


def path_table(
    panel: pd.DataFrame, anchor: str, horizons=(0, 6, 12, 24)
) -> pd.DataFrame:
    a = pd.Timestamp(anchor)
    out = {}
    for h in horizons:
        t = a + pd.DateOffset(months=h)
        out[f"+{h}m ({t:%Y-%m})"] = panel.loc[t] if t in panel.index else np.nan
    df = pd.DataFrame(out).T
    for c in ("gold", "mkt"):
        if c in df:
            df[c + "_chg%"] = (df[c] / df[c].iloc[0] - 1) * 100
    return df.drop(columns=[c for c in ("mkt",) if c in df]).round(2)


def main() -> None:
    cache = Path(sys.argv[1])
    fetch(cache)
    gold = world_bank_gold(cache)
    g = gsw(cache)
    p = pd.DataFrame(
        {
            "tips10": monthly(fred(cache, "DFII10")),
            "be10": monthly(fred(cache, "T10YIE")),
            "gsw_real10": monthly(g["TIPSPY10"]),
            "gsw_be10": monthly(g["BKEVENPY10"]),
            "ust10": monthly(fred(cache, "DGS10")),
            "ff": fred(cache, "FEDFUNDS"),
            "cpi_yoy": fred(cache, "CPIAUCSL").pct_change(12) * 100,
            "mich1y": fred(cache, "MICH"),
            "gold": gold,
            "mkt": ff_market(cache),
            "clev_real10": fred(cache, "REAINTRATREARAT10Y"),
            "clev_exp10": fred(cache, "EXPINF10YR"),
        }
    )
    # crude ex-ante real-rate proxy for pre-TIPS years: 10Y minus Michigan 1Y expectation
    p["real_proxy_mich"] = p["ust10"] - p["mich1y"]
    p["real_expost_cpi"] = p["ust10"] - p["cpi_yoy"]
    pd.set_option("display.width", 220, "display.max_columns", 30)

    print("Data ends:", {c: str(p[c].dropna().index[-1].date()) for c in p})

    # daily extremes for the record
    d_t = fred(cache, "DFII10")
    d_b = fred(cache, "T10YIE")
    d_n = fred(cache, "DGS10")
    for lo, hi, lab in [
        ("2008-07-01", "2008-12-31", "2008H2"),
        ("2013-04-01", "2013-12-31", "2013 taper"),
        ("2020-01-01", "2022-12-31", "2020-22"),
        ("2026-01-01", "2026-12-31", "2026"),
    ]:
        sl = d_t[lo:hi]
        print(
            f"{lab}: TIPS min {sl.min():.2f} ({sl.idxmin().date()}), max {sl.max():.2f} ({sl.idxmax().date()});"
            f" BE min {d_b[lo:hi].min():.2f} ({d_b[lo:hi].idxmin().date()}), max {d_b[lo:hi].max():.2f};"
            f" UST10 min {d_n[lo:hi].min():.2f} ({d_n[lo:hi].idxmin().date()}), max {d_n[lo:hi].max():.2f} ({d_n[lo:hi].idxmax().date()})"
        )
    # specific daily points
    for dt in [
        "2008-07-01",
        "2008-09-12",
        "2008-11-20",
        "2008-11-21",
        "2008-12-31",
        "2009-03-18",
        "2009-06-30",
        "2011-09-06",
        "2012-07-24",
        "2012-12-31",
        "2013-05-01",
        "2013-05-02",
        "2013-09-05",
        "2013-12-31",
        "2020-03-09",
        "2020-03-19",
        "2020-08-06",
        "2021-08-03",
        "2022-03-01",
        "2022-10-21",
        "2022-12-30",
        "2026-02-27",
        "2026-10-05",
        "2026-12-03",
    ]:
        t = pd.Timestamp(dt)
        v = [s.asof(t) for s in (d_t, d_b, d_n)]
        print(f"  {dt}: TIPS {v[0]:.2f}  BE {v[1]:.2f}  UST10 {v[2]:.2f}")

    # episode tables: monthly averages
    cols_tips = ["tips10", "be10", "ust10", "ff", "gold", "mkt"]
    cols_old = ["ust10", "ff", "cpi_yoy", "mich1y", "real_proxy_mich", "gold", "mkt"]
    cols_gsw = ["gsw_real10", "gsw_be10", "ust10", "ff", "gold", "mkt"]
    episodes = [
        ("2008 liquidity spike, anchor 2008-11", "2008-11-01", cols_tips),
        ("Pre-crisis anchor 2008-07", "2008-07-01", cols_tips),
        ("Gold peak 2011-09", "2011-09-01", cols_tips),
        ("Real-yield trough 2012-12", "2012-12-01", cols_tips),
        ("Taper tantrum start 2013-05", "2013-05-01", cols_tips),
        ("Gold record 2020-08", "2020-08-01", cols_tips),
        ("Hiking start 2022-03", "2022-03-01", cols_tips),
        ("Volcker 1980-01 gold peak", "1980-01-01", cols_old),
        ("Volcker 1981-09 peak real rates", "1981-09-01", cols_old),
        ("1994-02 first hike", "1994-02-01", cols_old),
        ("1999-01 GSW start (TIPS ~3.8-4%)", "1999-01-01", cols_gsw),
        ("1999-09 Washington Agreement", "1999-09-01", cols_gsw),
        ("2000-01 TIPS peak region", "2000-01-01", cols_gsw),
        ("2026-02 real-yield low", "2026-02-01", cols_tips),
    ]
    for name, anchor, cols in episodes:
        print(f"\n== {name}")
        print(path_table(p[cols], anchor).to_string())

    # 1997-2002 GSW / gold annual snapshot
    print("\n== GSW 10Y par real yield & breakeven, monthly avg, 1999-2002 (Jan/Jul)")
    sub = p.loc["1999":"2002", ["gsw_real10", "gsw_be10", "ust10", "ff", "gold"]]
    print(sub[sub.index.month.isin([1, 7])].round(2).to_string())
    gs = g["TIPSPY10"]
    print(
        f"GSW TIPSPY10 1999-2002 max {gs[:'2002'].max():.2f} ({gs[:'2002'].idxmax().date()}), min {gs[:'2002'].min():.2f}"
    )
    print(
        "Gold monthly-avg min 1997-2001:",
        round(gold["1997":"2001"].min(), 1),
        gold["1997":"2001"].idxmin().date(),
    )
    print(
        "Gold 1980-01, 1982-06, 1985-02:",
        [round(gold.loc[pd.Timestamp(x)], 1) for x in ("1980-01-01", "1982-06-01", "1985-02-01")],
    )
    print("Gold 2008 path:", gold["2008-02":"2009-02"].round(0).to_dict())
    print("Gold 2011-2013 path (quarterly):", gold["2011-06":"2013-12"].iloc[::3].round(0).to_dict())
    print("Gold 2020-2023 path (quarterly):", gold["2020-01":"2023-12"].iloc[::3].round(0).to_dict())
    print("Gold 2025-2026:", gold["2025-06":].round(0).to_dict())

    # extras quoted in the episodes note
    print("\n== Extras")
    for lo, hi, lab in [("1993-09", "1995-03", "1994"), ("1979-06", "1985-12", "Volcker"), ("2021-12", "2023-03", "2022")]:
        u = d_n[lo:hi]
        print(f"{lab}: UST10 daily min {u.min():.2f} ({u.idxmin().date()}), max {u.max():.2f} ({u.idxmax().date()});"
              f" FEDFUNDS min {p['ff'][lo:hi].min():.2f}, max {p['ff'][lo:hi].max():.2f} ({p['ff'][lo:hi].idxmax().date()});"
              f" gold avg min {gold[lo:hi].min():.0f} ({gold[lo:hi].idxmin().date()}), max {gold[lo:hi].max():.0f} ({gold[lo:hi].idxmax().date()})")
    print("Cleveland real10 1993-10/1994-11/1995-12:", p["clev_real10"].loc[["1993-10-01", "1994-11-01", "1995-12-01"]].round(2).tolist())
    print("Gold Dec-to-Dec avg change 2021-12 -> 2022-12: %.1f%%" % ((gold["2022-12-01"] / gold["2021-12-01"] - 1) * 100))
    print("Gold 2026 avg: Feb %.0f -> Nov %.0f (%.1f%%)" % (gold["2026-02-01"], gold["2026-11-01"], (gold["2026-11-01"] / gold["2026-02-01"] - 1) * 100))
    print("Gold 1980-01 -> 1982-06 avg change %.1f%%; 1980-01 -> 1985-02 %.1f%%" % ((gold["1982-06-01"] / gold["1980-01-01"] - 1) * 100, (gold["1985-02-01"] / gold["1980-01-01"] - 1) * 100))
    print("DFII10 change 2026-02-27 -> 2026-10-05: %+.0f bp; T10YIE %+.0f bp; DGS10 %+.0f bp" % (
        (d_t.asof(pd.Timestamp("2026-10-05")) - d_t.asof(pd.Timestamp("2026-02-27"))) * 100,
        (d_b.asof(pd.Timestamp("2026-10-05")) - d_b.asof(pd.Timestamp("2026-02-27"))) * 100,
        (d_n.asof(pd.Timestamp("2026-10-05")) - d_n.asof(pd.Timestamp("2026-02-27"))) * 100))
    print("DFII10 change 2022-03-01 -> 2022-11-03: %+.0f bp; 2013-05-02 -> 2013-09-05: %+.0f bp; 2008-09-12 -> 2008-11-21: %+.0f bp (T10YIE %+.0f bp, DGS10 %+.0f bp)" % (
        (d_t.asof(pd.Timestamp("2022-11-03")) - d_t.asof(pd.Timestamp("2022-03-01"))) * 100,
        (d_t.asof(pd.Timestamp("2013-09-05")) - d_t.asof(pd.Timestamp("2013-05-02"))) * 100,
        (d_t.asof(pd.Timestamp("2008-11-21")) - d_t.asof(pd.Timestamp("2008-09-12"))) * 100,
        (d_b.asof(pd.Timestamp("2008-11-21")) - d_b.asof(pd.Timestamp("2008-09-12"))) * 100,
        (d_n.asof(pd.Timestamp("2008-11-21")) - d_n.asof(pd.Timestamp("2008-09-12"))) * 100))
    # days DFII10 >= 2.75 by period
    hi_ = d_t[d_t >= 2.75]
    print("DFII10 >= 2.75 days by year:", hi_.groupby(hi_.index.year).size().to_dict())

    # "true" real rate vs TIPS: Cleveland model real rate (no TIPS input)
    print("\n== TIPS vs Cleveland-model real 10Y (monthly averages / monthly values)")
    cmp_ = p[["tips10", "gsw_real10", "clev_real10", "clev_exp10", "be10", "ust10"]].copy()
    cmp_["tips_minus_clev"] = cmp_["tips10"] - cmp_["clev_real10"]
    cmp_["clevexp_minus_be"] = cmp_["clev_exp10"] - cmp_["be10"]
    keym = [
        "1980-01", "1981-09", "1982-01", "1984-06", "1994-11", "1999-01", "2000-01",
        "2007-06", "2008-07", "2008-09", "2008-10", "2008-11", "2008-12", "2009-03",
        "2009-06", "2011-09", "2012-12", "2013-09", "2020-08", "2021-08", "2022-10",
        "2023-10", "2026-02", "2026-10", "2026-11",
    ]
    print(cmp_.loc[[pd.Timestamp(k + "-01") for k in keym if pd.Timestamp(k + "-01") in cmp_.index]].round(2).to_string())
    d = cmp_["tips_minus_clev"].dropna()
    print("tips_minus_clev 2003+: mean", round(d.mean(), 2), "sd", round(d.std(), 2), "max", round(d.max(), 2), d.idxmax().date())
    print("Cleveland real10 max since 1982:", round(p["clev_real10"].max(), 2), p["clev_real10"].idxmax().date(),
          "| percentile of 2026-11 value since 1982:",
          round((p["clev_real10"].dropna() <= p["clev_real10"].dropna().iloc[-1]).mean(), 3),
          "| since 2003:", round((p["clev_real10"]["2003":].dropna() <= p["clev_real10"].dropna().iloc[-1]).mean(), 3))

    # GSW vs DFII10 overlap check
    ov = pd.concat([monthly(g["TIPSPY10"]), monthly(d_t)], axis=1).dropna()
    print(
        "\nGSW TIPSPY10 vs DFII10 monthly overlap: mean diff",
        round((ov.iloc[:, 0] - ov.iloc[:, 1]).mean(), 3),
        "corr",
        round(ov.corr().iloc[0, 1], 4),
        "2008-11:",
        ov.loc["2008-11"].round(2).values.tolist(),
    )


if __name__ == "__main__":
    main()
