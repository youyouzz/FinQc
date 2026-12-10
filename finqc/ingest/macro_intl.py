"""Euro area, Japan and UK sources for the macro position map (registered into `macro.SOURCES`).

Same contract as `finqc.ingest.macro_cnhk`: `SOURCES` maps a source name to (columns, series
names, fetch function); each fetch function takes a series name and returns (url, DataFrame with
a `date` column of `datetime.date` values followed by the float columns, strictly increasing
dates). `macro.py` validates and stores the frames as vintages. Monthly series are dated on the
first day of their month, daily series on the observation day. Publication lags are declared in
`finqc.features.macro_position_intl`, not here. None of these sources needs a key.

Sources and series:

- ``eurostat`` (dissemination API, SDMX-CSV), column ``value``: ``hicp_ea`` and
  ``hicp_core_ea``, the euro area (changing composition) HICP annual rate of change, all items
  and all items excluding energy, food, alcohol and tobacco (``prc_hicp_minr``, the COICOP 2018
  table that replaced ``prc_hicp_manr`` after 2025-12; it carries the flash estimate for the
  latest month); ``unemp_ea``, the seasonally adjusted unemployment rate of the euro area
  (``une_rt_m``, geo ``EA21``, which Eurostat back-fills with the changing composition).
- ``bundesbank`` (time series API, CSV), columns ``y2`` / ``y10``: ``bund``, yields of German
  federal securities at 2 and 10 years residual maturity from the Bundesbank's daily Svensson
  term structure (1997-08+).
- ``mof`` (Japan Ministry of Finance), columns ``y2`` / ``y10``: ``jgb``, JGB constant-maturity
  yields; the historical file (1974-09+, 10-year from 1986) plus the current month's file.
- ``boj`` (Bank of Japan time-series API), column ``value``: ``call_rate``, the uncollateralised
  overnight call rate, daily average (``FM01/STRDCLUCON``, 1998+).
- ``statjp`` (Statistics Bureau of Japan), columns ``all`` / ``core``: ``cpi``, national CPI
  year-on-year (%), all items and all items less food (less alcoholic beverages) and energy
  (the US-style core, item 0168; Japan's headline "core" excludes fresh food only). Built from the
  2020-base file (2020-01+) and the 2025-base file (2025-01+): each rate is computed within one
  base, the 2025 base taking over where it has a year of history. Earlier history comes from
  FRED's OECD copies (see the factor module).
- ``boe`` (Bank of England database, CSV), columns ``bank_rate`` / ``y5`` / ``y10`` /
  ``real10``: ``rates``, Bank Rate (IUDBEDR, 1975+) and the nominal 5- and 10-year and real
  10-year spot (zero-coupon) gilt yields of the Bank's fitted curves (IUDSNZC / IUDMNZC from
  1982, IUDMRZC from 1985; the real curve is RPI-linked).
- ``ons`` (Office for National Statistics time-series CSV), column ``value``: ``cpi_uk`` (CPI
  12-month rate, D7G7), ``core_uk`` (CPI 12-month rate excluding energy, food, alcohol and
  tobacco, DKO8), ``unemp_uk`` (unemployment rate 16+, seasonally adjusted, three months ending
  in the month, MGSX).

Network: all hosts are abroad; they answer without a proxy from the user's network today.
"""

from __future__ import annotations

import csv
import io
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import urlencode, urlparse

import pandas as pd
import requests

Fetch = Callable[[str], tuple[str, pd.DataFrame]]

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
TIMEOUT = 90
RETRIES = 3

EUROSTAT_URL = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data"
BUNDESBANK_URL = "https://api.statistiken.bundesbank.de/rest/data/BBSIS"
MOF_HISTORY_URL = (
    "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/historical/jgbcme_all.csv"
)
MOF_CURRENT_URL = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv"
BOJ_URL = "https://www.stat-search.boj.or.jp/api/v1/getDataCode"
STATJP_URL = "https://www.stat.go.jp/data/cpi/{base}/csv/zmi{base}aa.csv"
BOE_URL = "https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp"
ONS_URL = "https://www.ons.gov.uk/generator"


class IntlError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------
# HTTP and frames


def _get(url: str, params: dict[str, Any] | None = None) -> requests.Response:
    """GET with a browser User-Agent, a timeout and a few backed-off retries."""
    host = urlparse(url).hostname or url
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            response = requests.get(
                url, params=params, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT
            )
        except requests.RequestException as error:
            last = error
        else:
            if response.status_code < 400:
                return response
            last = IntlError(f"HTTP {response.status_code} from {host}")
            if response.status_code < 500 and response.status_code != 429:
                break
        if attempt < RETRIES - 1:
            time.sleep(5 * (attempt + 1))
    raise IntlError(f"{host}: {last}") from last


def _url(base: str, params: dict[str, Any]) -> str:
    return f"{base}?{urlencode(params)}"


def _frame(columns: dict[str, pd.Series]) -> pd.DataFrame:
    """`date` (datetime.date, strictly increasing) + float columns on a shared date index.

    Rows without any value are dropped; on a repeated date the last row wins."""
    frame = pd.DataFrame(columns)
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    frame = frame.apply(pd.to_numeric, errors="coerce").astype("float64")
    frame = frame.dropna(how="all")
    out = frame.reset_index(drop=True)
    out.insert(0, "date", [d.date() for d in pd.DatetimeIndex(frame.index)])
    return out


def _value_frame(values: pd.Series) -> pd.DataFrame:
    return _frame({"value": values})


# ---------------------------------------------------------------------------------------------
# Eurostat


EUROSTAT_SERIES: dict[str, tuple[str, str]] = {
    "hicp_ea": ("prc_hicp_minr", "M.RCH_A.TOTAL.EA"),
    "hicp_core_ea": ("prc_hicp_minr", "M.RCH_A.TOT_X_NRG_FOOD.EA"),
    "unemp_ea": ("une_rt_m", "M.SA.TOTAL.PC_ACT.T.EA21"),
}


def parse_eurostat_csv(text: str) -> pd.DataFrame:
    """SDMX-CSV of one monthly series -> (date = first of month, value)."""
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows or "TIME_PERIOD" not in rows[0] or "OBS_VALUE" not in rows[0]:
        raise IntlError(f"unexpected Eurostat payload: {text[:200]!r}")
    keys = {tuple(v for k, v in r.items() if k not in ("TIME_PERIOD", "OBS_VALUE", "OBS_FLAG",
                                                         "CONF_STATUS", "LAST UPDATE")) for r in rows}
    if len(keys) != 1:
        raise IntlError(f"Eurostat payload holds {len(keys)} series, expected one")
    index = pd.to_datetime([r["TIME_PERIOD"] for r in rows], format="%Y-%m")
    values = pd.Series([r["OBS_VALUE"] or None for r in rows], index=index)
    return _value_frame(values)


def fetch_eurostat(series: str) -> tuple[str, pd.DataFrame]:
    if series not in EUROSTAT_SERIES:
        raise IntlError(f"unknown eurostat series: {series}")
    dataset, key = EUROSTAT_SERIES[series]
    url = f"{EUROSTAT_URL}/{dataset}/{key}"
    params = {"format": "SDMX-CSV"}
    return _url(url, params), parse_eurostat_csv(_get(url, params).text)


# ---------------------------------------------------------------------------------------------
# Deutsche Bundesbank


BUNDESBANK_KEYS = {
    "y2": "D.I.ZST.ZI.EUR.S1311.B.A604.R02XX.R.A.A._Z._Z.A",
    "y10": "D.I.ZST.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A",
}


def parse_bundesbank_csv(text: str) -> pd.Series:
    """Bundesbank time-series CSV -> values by day. Metadata rows precede the data; '.' marks a
    day without a value (weekends, holidays)."""
    values: dict[pd.Timestamp, str] = {}
    for row in csv.reader(io.StringIO(text.lstrip("﻿"))):
        if len(row) < 2 or len(row[0]) != 10 or row[0][4] != "-":
            continue
        if row[1].strip() not in ("", "."):
            values[pd.Timestamp(row[0])] = row[1]
    if not values:
        raise IntlError("no observations in the Bundesbank payload")
    return pd.Series(values).sort_index()


def fetch_bundesbank(series: str) -> tuple[str, pd.DataFrame]:
    if series != "bund":
        raise IntlError(f"unknown bundesbank series: {series}")
    params = {"format": "csv", "lang": "en"}
    columns = {
        name: parse_bundesbank_csv(_get(f"{BUNDESBANK_URL}/{key}", params).text)
        for name, key in BUNDESBANK_KEYS.items()
    }
    return _url(f"{BUNDESBANK_URL}/{BUNDESBANK_KEYS['y10']}", params), _frame(columns)


# ---------------------------------------------------------------------------------------------
# Japan Ministry of Finance (JGB yields)


def parse_mof_csv(text: str) -> pd.DataFrame:
    """MOF constant-maturity yield CSV -> (date, y2, y10); '-' marks a tenor not yet issued.

    Only rows dated YYYY/M/D are read: the files carry a title row, a header row and, in the
    current month's file, trailing notes."""
    dates, y2, y10 = [], [], []
    header: list[str] | None = None
    for row in csv.reader(io.StringIO(text.lstrip("﻿"))):
        if row and row[0] == "Date":
            header = row
            continue
        if header is None or not row or row[0].count("/") != 2:
            continue
        try:
            day = datetime.strptime(row[0].strip(), "%Y/%m/%d")
        except ValueError:
            continue
        cells = dict(zip(header, row, strict=False))
        dates.append(day)
        y2.append(cells.get("2Y"))
        y10.append(cells.get("10Y"))
    if header is None or not dates:
        raise IntlError("no observations in the MOF payload")
    index = pd.DatetimeIndex(dates)
    clean = lambda xs: pd.Series([None if x in (None, "", "-") else x for x in xs], index=index)
    return _frame({"y2": clean(y2), "y10": clean(y10)})


def fetch_mof(series: str) -> tuple[str, pd.DataFrame]:
    if series != "jgb":
        raise IntlError(f"unknown mof series: {series}")
    history = parse_mof_csv(_get(MOF_HISTORY_URL).text)
    current = parse_mof_csv(_get(MOF_CURRENT_URL).text)
    both = pd.concat([history, current]).set_index("date")
    both.index = pd.to_datetime(both.index)
    return MOF_HISTORY_URL, _frame({c: both[c] for c in ("y2", "y10")})


# ---------------------------------------------------------------------------------------------
# Bank of Japan


BOJ_SERIES = {"call_rate": ("FM01", "STRDCLUCON", "199801")}


def parse_boj_json(payload: dict[str, Any]) -> pd.Series:
    """One getDataCode result -> values by survey date (YYYYMMDD); null values dropped."""
    if payload.get("STATUS") != 200:
        raise IntlError(f"BoJ API: {payload.get('MESSAGE')}")
    result = payload.get("RESULTSET") or []
    if len(result) != 1:
        raise IntlError(f"BoJ API returned {len(result)} series, expected one")
    block = result[0].get("VALUES") or {}
    pairs = [
        (pd.Timestamp(str(d)), v)
        for d, v in zip(block.get("SURVEY_DATES", []), block.get("VALUES", []), strict=True)
        if v is not None
    ]
    return pd.Series(dict(pairs), dtype=float).sort_index()


def fetch_boj(series: str) -> tuple[str, pd.DataFrame]:
    if series not in BOJ_SERIES:
        raise IntlError(f"unknown boj series: {series}")
    db, code, start = BOJ_SERIES[series]
    params: dict[str, Any] = {"format": "json", "lang": "en", "db": db, "code": code,
                              "startDate": start}
    parts: list[pd.Series] = []
    for _ in range(50):  # paging guard; one request has covered the whole history so far
        payload = _get(BOJ_URL, params).json()
        parts.append(parse_boj_json(payload))
        nxt = payload.get("NEXTPOSITION")
        if not nxt:
            break
        params["startPosition"] = nxt
    else:
        raise IntlError("BoJ API kept paging")
    values = pd.concat(parts)
    return _url(BOJ_URL, {k: v for k, v in params.items() if k != "startPosition"}), _value_frame(values)


# ---------------------------------------------------------------------------------------------
# Statistics Bureau of Japan (CPI)


STATJP_BASES = ("2020", "2025")
STATJP_ITEMS = {"all": "0001", "core": "0168"}  # item codes in the files' third header row


def parse_statjp_csv(raw: bytes) -> pd.DataFrame:
    """One base year's national CPI file (Shift-JIS) -> index levels by month (all, core)."""
    rows = list(csv.reader(io.StringIO(raw.decode("shift_jis", errors="replace"))))
    codes_row = next((r for r in rows if r and "符号" in r[0]), None)
    if codes_row is None:
        raise IntlError("no item-code row in the Statistics Bureau CPI file")
    position = {}
    for name, code in STATJP_ITEMS.items():
        if code not in codes_row:
            raise IntlError(f"item {code} missing from the Statistics Bureau CPI file")
        position[name] = codes_row.index(code)  # first occurrence (the national series)
    data = [r for r in rows if r and len(r[0]) == 6 and r[0].isdigit()]
    if not data:
        raise IntlError("no monthly rows in the Statistics Bureau CPI file")
    index = pd.to_datetime([r[0] for r in data], format="%Y%m")
    return pd.DataFrame(
        {name: pd.to_numeric(pd.Series([r[i] if i < len(r) else None for r in data]),
                             errors="coerce").to_numpy() for name, i in position.items()},
        index=index,
    )


def statjp_yoy(levels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Year-on-year rates (%) computed within each base; a later base wins where it has one."""
    out: pd.DataFrame | None = None
    for base in sorted(levels):
        frame = levels[base]
        full = frame.reindex(pd.date_range(frame.index.min(), frame.index.max(), freq="MS"))
        yoy = ((full / full.shift(12) - 1.0) * 100.0).round(4).dropna(how="all")
        out = yoy if out is None else yoy.combine_first(out)
    if out is None or out.empty:
        raise IntlError("no year-on-year rates in the Statistics Bureau CPI files")
    return _frame({c: out[c] for c in STATJP_ITEMS})


def fetch_statjp(series: str) -> tuple[str, pd.DataFrame]:
    if series != "cpi":
        raise IntlError(f"unknown statjp series: {series}")
    levels = {b: parse_statjp_csv(_get(STATJP_URL.format(base=b)).content) for b in STATJP_BASES}
    return STATJP_URL.format(base=STATJP_BASES[-1]), statjp_yoy(levels)


# ---------------------------------------------------------------------------------------------
# Bank of England


BOE_CODES = {"bank_rate": "IUDBEDR", "y5": "IUDSNZC", "y10": "IUDMNZC", "real10": "IUDMRZC"}


def parse_boe_csv(text: str) -> pd.DataFrame:
    """IADB CSV (DATE, one column per series code, dates like '02 Jan 1975')."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if not rows or rows[0][0].upper() != "DATE":
        raise IntlError(f"unexpected Bank of England payload: {text[:200]!r}")
    header = rows[0]
    missing = [c for c in BOE_CODES.values() if c not in header]
    if missing:
        raise IntlError(f"Bank of England payload lacks {missing}")
    body = [r for r in rows[1:] if r and r[0].strip()]
    index = pd.to_datetime([r[0] for r in body], format="%d %b %Y")
    columns = {
        name: pd.Series([r[header.index(code)] if header.index(code) < len(r) else None
                         for r in body], index=index).replace("", None)
        for name, code in BOE_CODES.items()
    }
    return _frame(columns)


def fetch_boe(series: str) -> tuple[str, pd.DataFrame]:
    if series != "rates":
        raise IntlError(f"unknown boe series: {series}")
    params = {
        "csv.x": "yes", "Datefrom": "01/Jan/1975", "Dateto": "now",
        "SeriesCodes": ",".join(BOE_CODES.values()), "CSVF": "TN", "UsingCodes": "Y",
        "VPD": "Y", "VFD": "N",
    }
    return _url(BOE_URL, params), parse_boe_csv(_get(BOE_URL, params).text)


# ---------------------------------------------------------------------------------------------
# Office for National Statistics


ONS_SERIES = {
    "cpi_uk": "/economy/inflationandpriceindices/timeseries/d7g7/mm23",
    "core_uk": "/economy/inflationandpriceindices/timeseries/dko8/mm23",
    "unemp_uk": "/employmentandlabourmarket/peoplenotinwork/unemployment/timeseries/mgsx/lms",
}


def parse_ons_csv(text: str) -> pd.DataFrame:
    """ONS time-series CSV -> monthly rows only ('2026 OCT'); annual and quarterly rows and the
    metadata block are skipped."""
    dates, values = [], []
    for row in csv.reader(io.StringIO(text.lstrip("﻿"))):
        if len(row) < 2:
            continue
        parts = row[0].split()
        if len(parts) == 2 and parts[0].isdigit() and len(parts[1]) == 3 and parts[1].isalpha():
            dates.append(datetime.strptime(f"{parts[0]} {parts[1].title()}", "%Y %b"))
            values.append(row[1])
    if not dates:
        raise IntlError("no monthly rows in the ONS payload")
    return _value_frame(pd.Series(values, index=pd.DatetimeIndex(dates)))


def fetch_ons(series: str) -> tuple[str, pd.DataFrame]:
    if series not in ONS_SERIES:
        raise IntlError(f"unknown ons series: {series}")
    params = {"format": "csv", "uri": ONS_SERIES[series]}
    return _url(ONS_URL, params), parse_ons_csv(_get(ONS_URL, params).text)


# ---------------------------------------------------------------------------------------------


SOURCES: dict[str, tuple[tuple[str, ...], tuple[str, ...], Fetch]] = {
    "eurostat": (("value",), tuple(EUROSTAT_SERIES), fetch_eurostat),
    "bundesbank": (tuple(BUNDESBANK_KEYS), ("bund",), fetch_bundesbank),
    "mof": (("y2", "y10"), ("jgb",), fetch_mof),
    "boj": (("value",), tuple(BOJ_SERIES), fetch_boj),
    "statjp": (tuple(STATJP_ITEMS), ("cpi",), fetch_statjp),
    "boe": (tuple(BOE_CODES), ("rates",), fetch_boe),
    "ons": (("value",), tuple(ONS_SERIES), fetch_ons),
}

#: FRED series the international factors read (fetched by `macro.py`'s FRED source).
FRED_SERIES = (
    "ECBDFR", "ECBASSETSW", "IRLTLT01DEM156N", "IRLTLT01ITM156N", "DEXUSEU",  # euro area
    "JPNASSETS", "IRSTCI01JPM156N", "CPALTT01JPM659N", "JPNCPICORMINMEI",  # Japan
    "LRHUTTTTJPM156S",
    "DEXUSUK",  # UK
)

