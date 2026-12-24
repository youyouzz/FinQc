"""Download macro and index-valuation series into versioned local files.

Each fetch of a series is stored as an immutable vintage::

    <root>/<source>/<series>/<fetched_at %Y%m%dT%H%M%SZ>.parquet   # date (date32) + float64 columns
    <root>/<source>/<series>/fetch.jsonl                          # one line per fetch attempt

A new vintage is written only when the content (dates and values) differs from the latest one,
so revisions by the source stay visible while repeated runs add nothing. Vintages are never
modified or deleted. Publication lags are not applied here; `finqc.features.pit` owns them.

Sources and series:

- ``fred``: ``fredgraph.csv`` (no API key), column ``value``; VIXCLS, BAMLH0A0HYM2, T10Y3M.
  FRED serves the ICE BofA spread (BAMLH0A0HYM2) for roughly the last three years only.
- ``csindex``: China Securities Index daily performance, columns ``close`` and ``pe``; 000300,
  000922, dividend low-volatility, and CSI 300/500/1000 total-return benchmarks. Total-return
  indices carry no PE, so ``pe`` stays null for them.
- ``eastmoney``: ``treasury_yields`` with columns ``cn2y``, ``cn10y``, ``us10y`` (percent).
- Macro position map (``finqc.features.macro_position_us``): more FRED series, plus
  ``dkw`` (Fed Board D'Amico–Kim–Wei TIPS decomposition, ``updates``), ``gsw`` (Fed Board
  Gürkaynak–Sack–Wright TIPS curve, ``tips``), ``hlw`` (NY Fed Holston–Laubach–Williams r*,
  ``estimates``), ``lm`` (Richmond Fed Lubik–Matthes r*, ``estimates``), ``shiller`` (Shiller
  ``ie_data``: price, earnings, CPI, CAPE; read with ``xlrd``) and ``worldbank``
  (Pink Sheet monthly averages, ``cmo``: metals, energy and grains). Model outputs (DKW, HLW, LM) are
  re-estimated without official archives, so storing every fetch is the only record of what
  they said at the time. China / Hong Kong sources live in ``finqc.ingest.macro_cnhk``; euro
  area, Japan and UK sources (and the extra FRED series they read) in ``finqc.ingest.macro_intl``.

Network: domestic hosts are reliable only on a direct connection and FRED needs the system
proxy, so run with ``NO_PROXY=eastmoney.com,csindex.com.cn,localhost,127.0.0.1`` (the jobs
scripts set it). A host that keeps failing is skipped for the rest of the run: Eastmoney
temporarily blocks clients that retry too often.

Usage (from the repository root)::

    python -m finqc.ingest.macro                                # every source and series
    python -m finqc.ingest.macro --source fred --series VIXCLS  # a subset
    python -m finqc.ingest.macro --root data/macro

Within one ``FINQC_MACRO_BATCH`` (set by ``jobs/long_term.sh --sync``) a series already fetched
successfully is reused instead of downloaded again; see `finqc.ingest.macro_batch`. Callers
that collect (source, series) pairs should group them with `plan` and fetch with `run_plan`.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import io
import json
import math
import os
import re
import sys
import time
import zipfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from lxml import etree

from finqc.ingest import macro_batch

ROOT = Path("data/macro")
STAMP = "%Y%m%dT%H%M%SZ"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
TIMEOUT = 30
RETRIES = 3

FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
CSINDEX_URL = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
EASTMONEY_URL = "https://datacenter.eastmoney.com/api/data/v1/get"
EASTMONEY_COLUMNS = {
    "EMM00588704": "cn2y",
    "EMM00166466": "cn10y",
    "EMG00001310": "us10y",
}
EASTMONEY_PAGE_SIZE = 500
EASTMONEY_PAUSE = (
    0.5  # seconds between pages: Eastmoney blocks rapid consecutive requests
)
DKW_URL = "https://www.federalreserve.gov/econres/notes/feds-notes/DKW_updates.csv"
GSW_URL = "https://www.federalreserve.gov/data/yield-curve-tables/feds200805.csv"
HLW_URL = (
    "https://www.newyorkfed.org/medialibrary/media/research/economists/williams/data/"
    "Holston_Laubach_Williams_current_estimates.xlsx"
)
LM_URL = (
    "https://www.richmondfed.org/-/media/RichmondFedOrg/research/economists/bios/data/"
    "lubik_matthes_natural_rate_interest.xlsx"
)
SHILLER_PAGE = "https://shillerdata.com/"
WORLDBANK_PAGE = "https://www.worldbank.org/en/research/commodity-markets"
#: DKW columns kept (10-year horizon and the 5y5y forward): file name -> stored name.
DKW_COLUMNS = {
    "exp.real.short.rate.10": "rshort10",
    "real.term.prem.10": "rtp10",
    "tips.liq.prem.10": "liq10",
    "exp.inflation.10": "expinf10",
    "inflation.risk.prem.10": "irp10",
    "nominal.yield.raw.10": "nominal10",
    "ic.raw.10": "ic10",
    "exp.real.short.rate.5f5": "rshort5f5",
    "real.term.prem.5f5": "rtp5f5",
    "tips.liq.prem.5f5": "liq5f5",
}
#: GSW TIPS curve columns: par real yield and par breakeven at 10 years, 5y5y forward real.
GSW_COLUMNS = {"TIPSPY10": "tips10", "BKEVENPY10": "bkeven10", "TIPS5F5": "tips5f5"}
WORLDBANK_LABELS = {
    "gold": "Gold", "brent": "Crude oil, Brent", "copper": "Copper",
    "aluminum": "Aluminum", "nickel": "Nickel", "zinc": "Zinc", "tin": "Tin",
    "iron_ore": "Iron ore, cfr spot", "silver": "Silver", "coal_au": "Coal, Australian",
    "gas_us": "Natural gas, US", "gas_eu": "Natural gas, Europe",
    "maize": "Maize", "wheat": "Wheat, US HRW", "soybeans": "Soybeans",
}
XLSX_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
XLSX_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
EXCEL_EPOCH = pd.Timestamp("1899-12-30")


class MacroError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------
# HTTP


_dead_hosts: set[str] = set()


def http_get(
    url: str, params: dict[str, Any] | None = None, browser: bool = True
) -> requests.Response:
    """GET with a timeout and a few backed-off retries; a host that exhausts them is skipped.

    Domestic sites expect a browser User-Agent; FRED stalls on a browser User-Agent without
    the rest of a browser's headers, so it gets the plain requests default (`browser=False`).
    """
    host = urlparse(url).hostname or url
    if host in _dead_hosts:
        raise MacroError(f"{host} failed earlier in this run; skipped")
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            response = requests.get(
                url,
                params=params,
                headers={"User-Agent": USER_AGENT} if browser else None,
                timeout=TIMEOUT,
            )
        except requests.RequestException as error:
            last = error
        else:
            if response.status_code != 429 and response.status_code < 500:
                response.raise_for_status()
                return response
            last = MacroError(f"HTTP {response.status_code} from {host}")
        if attempt < RETRIES - 1:
            time.sleep(3 * (attempt + 1))
    _dead_hosts.add(host)
    raise MacroError(f"{host}: {last}") from last


# ---------------------------------------------------------------------------------------------
# Parsers: raw payload -> DataFrame(date, float columns...)


def parse_fred(text: str) -> pd.DataFrame:
    """fredgraph.csv: a date column and one value column, "." marking a missing observation."""
    frame = pd.read_csv(io.StringIO(text), na_values=".")
    if frame.shape[1] != 2:
        raise MacroError(f"unexpected FRED columns: {list(frame.columns)}")
    frame.columns = ["date", "value"]
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    frame = frame.dropna(subset=["value"])
    frame["date"] = pd.to_datetime(frame["date"]).dt.date
    return frame.reset_index(drop=True)


def parse_csindex(payload: dict[str, Any]) -> pd.DataFrame:
    """index-perf JSON: rows with tradeDate, close and peg (the PE ratio despite its name)."""
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise MacroError("csindex payload has no data list")
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime([str(row["tradeDate"]) for row in rows]),
            "close": pd.to_numeric([row.get("close") for row in rows], errors="coerce"),
            "pe": pd.to_numeric([row.get("peg") for row in rows], errors="coerce"),
        }
    )
    # The endpoint occasionally repeats a Friday row on the weekend: keep weekdays, last row wins.
    frame = frame[frame["date"].dt.day_of_week < 5]
    frame = frame.drop_duplicates("date", keep="last").sort_values("date")
    frame["date"] = frame["date"].dt.date
    return frame.reset_index(drop=True)


def parse_eastmoney_page(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """One RPTA_WEB_TREASURYYIELD page: (rows, total page count)."""
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("data"), list):
        raise MacroError(f"eastmoney payload has no result: {payload.get('message')}")
    return result["data"], int(result["pages"])


def eastmoney_frame(rows: Sequence[dict[str, Any]]) -> pd.DataFrame:
    frame = pd.DataFrame(
        {"date": pd.to_datetime([str(row["SOLAR_DATE"]) for row in rows]).date}
        | {
            name: pd.to_numeric([row.get(key) for row in rows], errors="coerce")
            for key, name in EASTMONEY_COLUMNS.items()
        }
    )
    # The table carries placeholder dates with no yield at all: drop them.
    frame = frame.dropna(subset=list(EASTMONEY_COLUMNS.values()), how="all")
    frame = frame.drop_duplicates("date", keep="last").sort_values("date")
    return frame.reset_index(drop=True)


# ---------------------------------------------------------------------------------------------
# Fetchers: series name -> (url without secrets, frame)


Fetched = tuple[str, pd.DataFrame]


def fetch_fred(series: str) -> Fetched:
    params = {"id": series}
    response = http_get(FRED_URL, params, browser=False)
    return f"{FRED_URL}?{urlencode(params)}", parse_fred(response.text)


def fetch_csindex(series: str) -> Fetched:
    params = {
        "indexCode": series,
        "startDate": "20050101",
        "endDate": datetime.now(UTC).strftime("%Y%m%d"),
    }
    response = http_get(CSINDEX_URL, params)
    return f"{CSINDEX_URL}?{urlencode(params)}", parse_csindex(response.json())


def fetch_eastmoney(series: str) -> Fetched:
    if series != "treasury_yields":
        raise MacroError(f"unknown eastmoney series: {series}")
    base = {
        "reportName": "RPTA_WEB_TREASURYYIELD",
        "columns": "SOLAR_DATE," + ",".join(EASTMONEY_COLUMNS),
        "sortColumns": "SOLAR_DATE",
        "sortTypes": -1,
        "pageSize": EASTMONEY_PAGE_SIZE,
    }
    rows: list[dict[str, Any]] = []
    page = 1
    while True:
        payload = http_get(EASTMONEY_URL, base | {"pageNumber": page}).json()
        data, pages = parse_eastmoney_page(payload)
        rows.extend(data)
        if page >= pages:
            break
        page += 1
        time.sleep(EASTMONEY_PAUSE)
    return f"{EASTMONEY_URL}?{urlencode(base)}", eastmoney_frame(rows)


def xlsx_grid(content: bytes, sheet: str) -> dict[int, dict[str, str]]:
    """Cell text of one worksheet of an .xlsx file: {row number: {column letters: text}}.

    A small reader on the standard library and lxml, so the project needs no Excel package."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = etree.fromstring(z.read("xl/sharedStrings.xml"))
            shared = ["".join(si.itertext()) for si in root.findall("m:si", XLSX_NS)]
        book = etree.fromstring(z.read("xl/workbook.xml"))
        rels = etree.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        sheets = book.find("m:sheets", XLSX_NS)
        rid = next(
            (s.get(XLSX_REL) for s in (sheets if sheets is not None else []) if s.get("name") == sheet),
            None,
        )
        if rid is None:
            raise MacroError(f"no worksheet named {sheet!r}")
        target = next(r.get("Target") for r in rels if r.get("Id") == rid)
        path = "xl/" + str(target).removeprefix("/xl/").removeprefix("/")
        grid: dict[int, dict[str, str]] = {}
        for row in etree.fromstring(z.read(path)).iter(f"{{{XLSX_NS['m']}}}row"):
            for cell in row.findall("m:c", XLSX_NS):
                value = cell.find("m:v", XLSX_NS)
                if value is None or value.text is None:
                    continue
                ref = str(cell.get("r"))
                letters = ref.rstrip("0123456789")
                text = shared[int(value.text)] if cell.get("t") == "s" else value.text
                grid.setdefault(int(ref[len(letters):]), {})[letters] = text
    return grid


def _number(text: str | None) -> float:
    try:
        return float(text) if text not in (None, "", "NA", "ND") else math.nan
    except ValueError:
        return math.nan


def _excel_date(text: str) -> date:
    return (EXCEL_EPOCH + pd.Timedelta(days=float(text))).date()


def _finish(frame: pd.DataFrame) -> pd.DataFrame:
    value_columns = [c for c in frame.columns if c != "date"]
    frame = frame.dropna(subset=value_columns, how="all")
    frame = frame.drop_duplicates("date", keep="last").sort_values("date")
    return frame.reset_index(drop=True)


def parse_fedboard_csv(text: str, columns: dict[str, str]) -> pd.DataFrame:
    """Fed Board staff CSVs (DKW, GSW): preamble lines, then a header row starting with date."""
    lines = text.splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.strip('"').lower().startswith("date,")
         or line.lower().startswith('"date",')),
        None,
    )
    if start is None:
        raise MacroError("no date header in the Fed Board file")
    frame = pd.read_csv(io.StringIO("\n".join(lines[start:])), na_values=["NA", "", "."])
    frame.columns = [str(c).strip().strip('"') for c in frame.columns]
    first = frame.columns[0]
    missing = [c for c in columns if c not in frame.columns]
    if missing:
        raise MacroError(f"Fed Board file lacks columns {missing}")
    out = pd.DataFrame({"date": pd.to_datetime(frame[first], errors="coerce").dt.date})
    for raw, name in columns.items():
        out[name] = pd.to_numeric(frame[raw], errors="coerce")
    out = out.dropna(subset=["date"])
    return _finish(out)


def parse_hlw(content: bytes) -> pd.DataFrame:
    """HLW workbook, sheet 'HLW Estimates': quarter start (Excel serial) and US r* (column K)."""
    grid = xlsx_grid(content, "HLW Estimates")
    rows = [
        (_excel_date(cells["A"]), _number(cells.get("K")))
        for cells in grid.values()
        if re.fullmatch(r"\d+(\.0+)?", cells.get("A", ""))
    ]
    return _finish(pd.DataFrame(rows, columns=["date", "rstar"]))


def parse_lm(content: bytes) -> pd.DataFrame:
    """Lubik–Matthes workbook: quarter END date (Excel serial), lower bound, median, upper bound.

    Dates are moved to the quarter's first day to match FRED and HLW quarterly dating."""
    grid = xlsx_grid(content, "LM_RealRate")
    rows = []
    for cells in grid.values():
        if not re.fullmatch(r"\d+(\.0+)?", cells.get("A", "")):
            continue
        end = pd.Timestamp(_excel_date(cells["A"]))
        start = (end - pd.offsets.QuarterBegin(startingMonth=1)).date() if end.day != 1 else end.date()
        rows.append((start, _number(cells.get("C")), _number(cells.get("B")), _number(cells.get("D"))))
    return _finish(pd.DataFrame(rows, columns=["date", "rstar", "lower", "upper"]))


def parse_worldbank(content: bytes) -> pd.DataFrame:
    """World Bank Pink Sheet 'Monthly Prices': rows '1960M01' etc.; nominal US$ averages."""
    grid = xlsx_grid(content, "Monthly Prices")
    header = next(
        (r for r, cells in sorted(grid.items())
         if any(v.strip() == WORLDBANK_LABELS["gold"] for v in cells.values())),
        None,
    )
    if header is None:
        raise MacroError("no Gold column in the Pink Sheet")
    fields = {v.strip(): k for k, v in grid[header].items()}
    # Keep the original macro-position inputs usable if a new benchmark is retired.
    for required in ("gold", "brent", "copper"):
        if WORLDBANK_LABELS[required] not in fields:
            raise MacroError(f"missing Pink Sheet column: {required}")
    where = {name: fields.get(label) for name, label in WORLDBANK_LABELS.items()}
    rows = []
    for cells in grid.values():
        key = cells.get("A", "")
        if re.fullmatch(r"\d{4}M\d{2}", key):
            day = date(int(key[:4]), int(key[5:]), 1)
            rows.append([day] + [_number(cells.get(col)) if col else math.nan for col in where.values()])
    return _finish(pd.DataFrame(rows, columns=["date", *where]))


def parse_shiller_rows(rows: Sequence[Sequence[object]]) -> pd.DataFrame:
    """Rows of Shiller's 'Data' sheet: fractional date (1871.01), price, dividend, earnings,
    CPI, ..., CAPE in column M (index 12)."""
    out = []
    for row in rows:
        try:
            stamp = float(row[0])  # type: ignore[arg-type]
        except (TypeError, ValueError, IndexError):
            continue
        if math.isnan(stamp):
            continue
        year = int(stamp)
        month = round((stamp - year) * 100)
        if not 1 <= month <= 12:
            continue
        values = [_number(str(row[i])) if i < len(row) else math.nan for i in (1, 3, 4, 12)]
        out.append([date(year, month, 1), *values])
    return _finish(pd.DataFrame(out, columns=["date", "price", "earnings", "cpi", "cape"]))


def fetch_dkw(series: str) -> Fetched:
    if series != "updates":
        raise MacroError(f"unknown dkw series: {series}")
    response = http_get(DKW_URL, browser=False)
    return DKW_URL, parse_fedboard_csv(response.text, DKW_COLUMNS)


def fetch_gsw(series: str) -> Fetched:
    if series != "tips":
        raise MacroError(f"unknown gsw series: {series}")
    response = http_get(GSW_URL, browser=False)
    return GSW_URL, parse_fedboard_csv(response.text, GSW_COLUMNS)


def fetch_hlw(series: str) -> Fetched:
    if series != "estimates":
        raise MacroError(f"unknown hlw series: {series}")
    return HLW_URL, parse_hlw(http_get(HLW_URL).content)


def fetch_lm(series: str) -> Fetched:
    if series != "estimates":
        raise MacroError(f"unknown lm series: {series}")
    return LM_URL, parse_lm(http_get(LM_URL).content)


def fetch_worldbank(series: str) -> Fetched:
    if series != "cmo":
        raise MacroError(f"unknown worldbank series: {series}")
    page = http_get(WORLDBANK_PAGE).text
    match = re.search(r"https://[^\"']*CMO-Historical-Data-Monthly\.xlsx", page)
    if match is None:
        raise MacroError("no Pink Sheet link on the World Bank page")
    return match.group(0), parse_worldbank(http_get(match.group(0)).content)


def fetch_shiller(series: str) -> Fetched:
    """Shiller's ie_data.xls; its URL changes with every update, so read it from the home page."""
    if series != "ie_data":
        raise MacroError(f"unknown shiller series: {series}")
    try:
        import xlrd  # type: ignore[import-untyped]  # optional: legacy .xls reader
    except ImportError as error:
        raise MacroError(
            "Shiller's file is legacy .xls; install the optional xlrd package (uv add xlrd)"
        ) from error
    page = http_get(SHILLER_PAGE).text
    match = re.search(r"//img1\.wsimg\.com/[^\"' >]*ie_data\.xls[^\"' >]*", page)
    if match is None:
        raise MacroError("no ie_data.xls link on shillerdata.com")
    url = "https:" + match.group(0)
    book = xlrd.open_workbook(file_contents=http_get(url).content)
    sheet = book.sheet_by_name("Data")
    rows = [sheet.row_values(r) for r in range(sheet.nrows)]
    return url, parse_shiller_rows(rows)


#: FRED series of the macro position map (finqc.features.macro_position_us); see that module
#: for what each is used for and its publication rule.
POSITION_FRED = (
    # rates, policy, curve
    "DGS10", "DGS2", "DGS3MO", "DGS1MO", "DFII10", "T5YIFR",
    "DFF", "DFEDTARU", "DFEDTARL", "DFEDTAR", "FEDFUNDS", "GS10", "THREEFYTP10",
    "FEDTARMDLR", "EXPINF1YR", "EXPINF10YR", "REAINTRATREARAT10Y",
    # inflation
    "CPIAUCSL", "CPILFESL", "PCEPILFE", "MICH",
    # growth and labour
    "PAYEMS", "SAHMREALTIME", "ICSA", "CFNAIMA3", "INDPRO",
    # credit, stress, volatility
    "BAA10Y", "BAA", "VXVCLS", "GVZCLS", "NFCI",
    # dollar, liquidity, funding
    "DTWEXBGS", "DEXJPUS", "SOFR", "IORB", "WALCL", "WTREGEN", "RRPONTSYD",
    # commodities
    "DCOILBRENTEU",
    # Long-horizon research (opt-in, not part of DAILY).
    "PCEC96", "DSPIC96", "PRS85006173", "LES1252881600Q", "OPHNFB",
    "GDP", "GDPC1", "M2V", "TDSP", "GFDEGDQ188S", "A091RC1Q027SBEA",
    "DRCCLACBS", "AD01RC1Q027SBEA", "UNRATE", "M2SL", "DEXCHUS", "DEXHKUS",
)


@dataclass(frozen=True)
class Source:
    columns: tuple[str, ...]
    series: tuple[str, ...]
    fetch: Callable[[str], Fetched]


SOURCES: dict[str, Source] = {
    "fred": Source(
        ("value",),
        ("VIXCLS", "BAMLH0A0HYM2", "T10Y3M")
        + tuple(s for s in POSITION_FRED if s not in ("VIXCLS", "BAMLH0A0HYM2", "T10Y3M")),
        fetch_fred,
    ),
    "dkw": Source(tuple(DKW_COLUMNS.values()), ("updates",), fetch_dkw),
    "gsw": Source(tuple(GSW_COLUMNS.values()), ("tips",), fetch_gsw),
    "hlw": Source(("rstar",), ("estimates",), fetch_hlw),
    "lm": Source(("rstar", "lower", "upper"), ("estimates",), fetch_lm),
    "shiller": Source(("price", "earnings", "cpi", "cape"), ("ie_data",), fetch_shiller),
    "worldbank": Source(tuple(WORLDBANK_LABELS), ("cmo",), fetch_worldbank),
    "csindex": Source(
        ("close", "pe"), ("000300", "H00300", "000922", "H00922",
                          "H20269", "H20955", "H00905", "H00852"), fetch_csindex
    ),
    "eastmoney": Source(
        ("cn2y", "cn10y", "us10y"), ("treasury_yields",), fetch_eastmoney
    ),
}



#: What a plain `python -m finqc.ingest.macro` (the daily job) fetches: the original sources and
#: series only. The macro position map's inputs are fetched on demand by
#: `python -m finqc.research.macro_position --fetch`, or here with explicit `--source`.
DAILY: dict[str, tuple[str, ...] | None] = {
    "fred": ("VIXCLS", "BAMLH0A0HYM2", "T10Y3M"),
    "csindex": None,
    "eastmoney": None,
}


def _register(module: str, label: str) -> None:
    """Add the sources of one optional region module of the macro position map
    (`finqc.ingest.macro_cnhk`, `..._intl`), and the FRED series it reads.

    A broken optional module must not take the daily download down with it."""
    try:
        mod = importlib.import_module(f"finqc.ingest.{module}")
    except Exception as error:  # noqa: BLE001
        print(f"macro: {label} sources unavailable: {error}", file=sys.stderr)
        return
    for name, (columns, series, fetch) in mod.SOURCES.items():
        if name in SOURCES:
            raise MacroError(f"duplicate macro source {name!r}")
        SOURCES[name] = Source(columns, series, fetch)
    extra = tuple(s for s in getattr(mod, "FRED_SERIES", ()) if s not in SOURCES["fred"].series)
    if extra:
        fred = SOURCES["fred"]
        SOURCES["fred"] = Source(fred.columns, fred.series + extra, fred.fetch)


_register("macro_cnhk", "China/HK")
_register("macro_intl", "euro area / Japan / UK")
_register("shfe", "SHFE weekly futures and warehouse reports")
_register("us_etf", "State Street ETF histories")
_register("flow_sources", "cash, cross-border securities, custody and futures")


# ---------------------------------------------------------------------------------------------
# Validation, hashing and storage


def validate(frame: pd.DataFrame, columns: Sequence[str]) -> pd.DataFrame:
    """Return the frame with exactly `date` + `columns`, or raise if it is unusable."""
    if list(frame.columns) != ["date", *columns]:
        raise MacroError(f"columns {list(frame.columns)} != {['date', *columns]}")
    if frame.empty:
        raise MacroError("no rows")
    if frame["date"].isna().any():
        raise MacroError("null date")
    dates = list(frame["date"])
    if any(not isinstance(d, date) for d in dates):
        raise MacroError("dates must be datetime.date values")
    if any(b <= a for a, b in pairwise(dates)):
        raise MacroError("dates must be strictly increasing")
    values = frame[list(columns)].astype("float64")
    if values.isna().all(axis=1).any():
        raise MacroError("a row has no value")
    if (values.abs() == math.inf).any().any():
        raise MacroError("non-finite value")
    out = values.copy()
    out.insert(0, "date", dates)
    return out.reset_index(drop=True)


def content_hash(frame: pd.DataFrame) -> str:
    """SHA-256 of a canonical text form of dates and values (independent of file encoding)."""
    digest = hashlib.sha256()
    columns = [c for c in frame.columns if c != "date"]
    digest.update(("date," + ",".join(columns) + "\n").encode())
    for row in frame.itertuples(index=False):
        cells = [row[0].isoformat()]
        cells += ["" if pd.isna(v) else repr(float(v)) for v in row[1:]]
        digest.update((",".join(cells) + "\n").encode())
    return digest.hexdigest()


def vintages(directory: Path) -> list[Path]:
    return sorted(p for p in directory.glob("*.parquet") if not p.name.startswith("."))


def read_vintage(path: Path) -> pd.DataFrame:
    table = pq.read_table(path)
    frame = table.to_pandas()
    frame["date"] = [d for d in table.column("date").to_pylist()]
    return frame


def write_vintage(path: Path, frame: pd.DataFrame) -> None:
    fields: list[pa.Field[Any]] = [pa.field("date", pa.date32(), nullable=False)]
    fields += [pa.field(c, pa.float64()) for c in frame.columns if c != "date"]
    schema = pa.schema(fields)
    arrays: list[pa.Array[Any]] = [pa.array(list(frame["date"]), pa.date32())]
    arrays += [
        pa.array(frame[c].astype("float64"), pa.float64()) for c in frame.columns[1:]
    ]
    table = pa.Table.from_arrays(arrays, schema=schema)
    temporary = path.with_name(f".{path.name}.tmp")
    pq.write_table(table, temporary)
    temporary.rename(path)


def store(
    root: Path,
    source: str,
    series: str,
    url: str,
    frame: pd.DataFrame,
    fetched_at: datetime,
    batch: str | None = None,
    *,
    columns: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Also accept an explicit schema for sources fetched in a batch outside run()."""
    frame = validate(frame, SOURCES[source].columns if columns is None else columns)
    directory = root / source / series
    directory.mkdir(parents=True, exist_ok=True)
    sha = content_hash(frame)
    existing = vintages(directory)
    written = not existing or content_hash(read_vintage(existing[-1])) != sha
    stamp = fetched_at.astimezone(UTC).strftime(STAMP)
    if written:
        path = directory / f"{stamp}.parquet"
        if path.exists():
            raise MacroError(f"vintage already exists: {path}")
        if existing and existing[-1].name > path.name:
            raise MacroError(f"vintage {path.name} is older than {existing[-1].name}")
        write_vintage(path, frame)
    record = {
        "fetched_at": stamp,
        "source": source,
        "series": series,
        "url": url,
        "rows": len(frame),
        "first": frame["date"].iloc[0].isoformat(),
        "last": frame["date"].iloc[-1].isoformat(),
        "sha256": sha,
        "written": written,
    }
    if batch:
        record["batch"] = batch
    with (directory / "fetch.jsonl").open("a") as log:
        log.write(json.dumps(record) + "\n")
    return record


def run(
    root: Path,
    sources: Sequence[str],
    series: Sequence[str] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> list[dict[str, Any]]:
    """Fetch every selected series; a failure is recorded and the rest continue.

    Inside an active batch a series fetched successfully earlier in the batch is returned with
    ``reused: True`` (and ``written: False``) instead of being downloaded again."""
    results: list[dict[str, Any]] = []
    # Read the clock only when a batch may apply: callers pass finite test clocks.
    batch = macro_batch.current(now()) if os.environ.get(macro_batch.ENV) else None
    for source in sources:
        spec = SOURCES[source]
        for name in spec.series:
            if series and name not in series:
                continue
            try:
                with macro_batch.series_lock(root, source, name):
                    old = (
                        macro_batch.reusable(root, source, name, spec.columns, batch)
                        if batch else None
                    )
                    if old:
                        results.append({"ok": True, "reused": True} | old | {"written": False})
                        continue
                    url, frame = spec.fetch(name)
                    record = store(
                        root, source, name, url, frame, now(), batch.id if batch else None
                    )
                results.append({"ok": True} | record)
            except Exception as error:  # noqa: BLE001 -- one series failing must not stop the rest
                results.append(
                    {"ok": False, "source": source, "series": name, "error": str(error)}
                )
    return results


def plan(
    pairs: Iterable[tuple[str, str]],
) -> tuple[dict[str, tuple[str, ...]], list[str]]:
    """Group requested (source, series) pairs by source for `run_plan`.

    Returns ``({source: series in SOURCES order}, unknown)``, where `unknown` lists the
    ``source/series`` requests no registered source serves, so callers report them as missing
    instead of `run` skipping them silently."""
    wanted: dict[str, set[str]] = {}
    for source, name in pairs:
        wanted.setdefault(source, set()).add(name)
    planned: dict[str, tuple[str, ...]] = {}
    unknown: list[str] = []
    for source in [s for s in SOURCES if s in wanted] + sorted(set(wanted) - set(SOURCES)):
        names = wanted[source]
        known = SOURCES[source].series if source in SOURCES else ()
        unknown += [f"{source}/{n}" for n in sorted(names - set(known))]
        if chosen := tuple(n for n in known if n in names):
            planned[source] = chosen
    return planned, unknown


def run_plan(
    root: Path,
    planned: Mapping[str, Sequence[str] | None],
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> list[dict[str, Any]]:
    """`run` each source on exactly its own series (None: all of them; empty: none)."""
    return [
        result
        for source, names in planned.items()
        if names is None or names
        for result in run(root, [source], names, now=now)
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--source", nargs="+", choices=sorted(SOURCES),
        help="default: the daily set " + ", ".join(DAILY),
    )
    parser.add_argument("--series", nargs="+", help="only these series names")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    if not args.source:
        results = [
            r for source, names in DAILY.items()
            for r in run(args.root, [source], names)
        ]
        return _report(results)
    if args.series:
        known = {name for s in args.source for name in SOURCES[s].series}
        unknown = sorted(set(args.series) - known)
        if unknown:
            parser.error(f"unknown series for the selected sources: {unknown}")
    return _report(run(args.root, args.source, args.series))


def _report(results: list[dict[str, Any]]) -> int:
    for result in results:
        print(json.dumps(result, ensure_ascii=False))
    failed = [r for r in results if not r["ok"]]
    print(
        f"{len(results) - len(failed)} ok, {len(failed)} failed, "
        f"{sum(1 for r in results if r.get('written'))} new vintages",
        file=sys.stderr,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
