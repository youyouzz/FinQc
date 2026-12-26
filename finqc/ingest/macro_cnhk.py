"""China and Hong Kong sources for the macro position map (registered into `macro.SOURCES`).

`SOURCES` maps a source name to its `macro_common.Source`; each fetch function takes
a series name and returns (url without secrets, DataFrame with a `date` column of
`datetime.date` values followed by the float columns, strictly increasing dates). `macro.py`
validates and stores the frames as vintages exactly like its own sources.

Every series here has one column, ``value``. Monthly and quarterly series are dated on the first
day of their period (as FRED dates them), daily series on the observation day. Publication lags
are applied by readers. The cash comparison keeps the auction or quote day even for data
published in monthly batches.

Sources and series:

- ``tushare`` (Tushare Pro; token from ``TUSHARE_TOKEN`` only, never logged): ``cpi_yoy``
  (``cn_cpi.nt_yoy``, %), ``ppi_yoy`` (``cn_ppi.ppi_yoy``, %), ``pmi_mfg`` (official
  manufacturing PMI ``cn_pmi.pmi010000``), ``m1_yoy`` / ``m2_yoy`` (``cn_m``, %), ``tsf_stock``
  (``sf_month.stk_endval``, CNY trillion; monthly only from 2015, December values before) and
  ``tsf_flow`` (``sf_month.inc_month``, CNY 100 million), ``gdp_cum`` (``cn_gdp.gdp``: nominal
  GDP accumulated over the year to date, CNY 100 million, quarterly), ``csi300_pe_ttm``
  (``index_dailybasic`` 000300.SH ``pe_ttm``) and ``margin_rzye`` (``margin``: financing balance
  of SSE + SZSE in CNY, only days on which both exchanges report).
- ``hkma`` (HKMA open API): ``hibor_1m`` (1-month HIBOR fixing, %), ``aggregate_balance``
  (closing aggregate balance, HKD million), both from the daily interbank-liquidity figures;
  ``usdhkd`` (HKD per USD, end of day, from the daily exchange-rate table). The monthly bulletin
  supplies the composite rate (new segment), deposit quotes and 364-day Exchange Fund bills.
- ``censtatd``: Hong Kong Composite CPI, published year-on-year change (%).
- ``fiscaldata``: US Treasury 52-week bill auction investment rate (%) for the yuan comparison.
- ``safe`` (State Administration of Foreign Exchange): ``cny_fixing``, the USD/CNY central parity
  (CNY per USD; SAFE quotes CNY per 100 USD).
- ``eastmoney_hsgt`` (Eastmoney datacenter ``RPT_MUTUAL_DEAL_HISTORY``, type 006 = Shanghai +
  Shenzhen Connect southbound): ``southbound_net``, daily net buying in HKD million over the
  whole history (2014-11-17+), as HKEX publishes it; never convert it. The unit change of
  2024-08 is in SSE's own statistics (CNY before, HKD after), not here: checks in
  docs/macro-modules.md. Tushare's ``moneyflow_hsgt`` changed its definitions in 2024 and is
  not used.

Network: Eastmoney and SAFE need a direct connection (``NO_PROXY=eastmoney.com,...`` as for
`macro.py`; SAFE answers 404 to rapid consecutive requests, so its chunks are spaced out).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from functools import cache, partial
from typing import Any, Protocol
from urllib.parse import urlencode

import pandas as pd
from lxml import html as lxml_html

from finqc.ingest.macro_common import (
    Fetched,
    MacroError,
    Source,
    eastmoney_rows,
    http_request,
)

HKMA_LIQUIDITY_URL = (
    "https://api.hkma.gov.hk/public/market-data-and-statistics/"
    "daily-monetary-statistics/daily-figures-interbank-liquidity"
)
HKMA_FX_URL = (
    "https://api.hkma.gov.hk/public/market-data-and-statistics/"
    "monthly-statistical-bulletin/er-ir/er-eeri-daily"
)
HKMA_PAGE = 1000
# HKMA API terms §§12–13: attribute the unmodified readings separately from calculations.
# https://www.hkma.gov.hk/eng/other-information/terms-and-conditions-of-use/
HKMA_BULLETIN = "https://api.hkma.gov.hk/public/market-data-and-statistics/monthly-statistical-bulletin/"
# Hong Kong SAR Government, Census and Statistics Department. Select the published series only.
# https://www.censtatd.gov.hk/en/page_31.html
HK_CPI_URL = "https://www.censtatd.gov.hk/api/get.php?id=510-60001&lang=en&full_series=1"
# https://fiscaldata.treasury.gov/about-us/
BILLS_URL = (
    "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/"
    "treasury_securities_auctions_v2"
)
SAFE_URL = "https://www.safe.gov.cn/AppStructured/hlw/RMBQuery.do"
SAFE_CHUNKS = (("1994-01-01", "2005-12-31"), ("2006-01-01", "2015-12-31"), ("2016-01-01", None))
SAFE_PAUSE = 6.0  # seconds between SAFE requests
EASTMONEY_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
EASTMONEY_PAGE = 500


#: SAFE answers 404 to rapid consecutive requests, so a 404 is retried here.
_request = partial(http_request, timeout=60, backoff=5, retry=(404, 429))


def _frame(dates: Sequence[object], values: Sequence[object]) -> pd.DataFrame:
    """`date` (datetime.date, strictly increasing) + `value` (float), nulls dropped, the last
    row winning on a repeated date."""
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(pd.Series(list(dates), dtype=object)),
            "value": pd.to_numeric(pd.Series(list(values), dtype=object), errors="coerce"),
        }
    )
    frame = frame.dropna().drop_duplicates("date", keep="last").sort_values("date")
    frame["date"] = frame["date"].dt.date
    return frame.reset_index(drop=True)


def _first_of_month(months: pd.Series) -> list[date]:
    return [d.date() for d in pd.to_datetime(months.astype(str), format="%Y%m")]


def _first_of_quarter(quarters: pd.Series) -> list[date]:
    text = quarters.astype(str)
    periods = pd.PeriodIndex(text.str[:4] + "Q" + text.str[-1], freq="Q")
    return [p.start_time.date() for p in periods]


# ---------------------------------------------------------------------------------------------
# Tushare


class TushareClient(Protocol):
    """Tushare query surface (TradeMaster's `RateLimitedTushareClient` or a test double)."""

    def query(
        self, api_name: str, *, fields: str, limit: int, offset: int, **params: object
    ) -> Any: ...


TUSHARE_PAGE = 5000


def tushare_rows(client: TushareClient, api: str, fields: str, **params: object) -> pd.DataFrame:
    """All rows of one Tushare call, paging by offset."""
    pages: list[pd.DataFrame] = []
    offset = 0
    while True:
        frame = client.query(api, fields=fields, limit=TUSHARE_PAGE, offset=offset, **params)
        if frame is None or len(frame) == 0:
            break
        pages.append(pd.DataFrame(frame))
        if len(frame) < TUSHARE_PAGE:
            break
        offset += TUSHARE_PAGE
    return pd.concat(pages, ignore_index=True) if pages else pd.DataFrame(columns=fields.split(","))


def parse_tushare_monthly(frame: pd.DataFrame, field: str) -> pd.DataFrame:
    """Rows keyed by `month` (YYYYMM) -> first-of-month dates."""
    return _frame(_first_of_month(frame["month"]), frame[field].tolist())


def parse_tushare_quarterly(frame: pd.DataFrame, field: str) -> pd.DataFrame:
    """Rows keyed by `quarter` (e.g. 2026Q3) -> first-of-quarter dates."""
    return _frame(_first_of_quarter(frame["quarter"]), frame[field].tolist())


def parse_tushare_daily(frame: pd.DataFrame, field: str) -> pd.DataFrame:
    """Rows keyed by `trade_date` (YYYYMMDD)."""
    dates = pd.to_datetime(frame["trade_date"].astype(str), format="%Y%m%d")
    return _frame(list(dates), frame[field].tolist())


def parse_margin(frame: pd.DataFrame) -> pd.DataFrame:
    """Financing balance (`rzye`) summed over SSE and SZSE, on days both exchanges report."""
    rows = frame[frame["exchange_id"].isin(["SSE", "SZSE"])].copy()
    rows["rzye"] = pd.to_numeric(rows["rzye"], errors="coerce")
    rows = rows.dropna(subset=["rzye"]).drop_duplicates(["trade_date", "exchange_id"], keep="last")
    grouped = rows.groupby(rows["trade_date"].astype(str))
    total = grouped["rzye"].sum()[grouped["exchange_id"].nunique() == 2]
    dates = pd.to_datetime(pd.Series(total.index), format="%Y%m%d")
    return _frame(list(dates), total.tolist())


def _year_ranges(start: int, step: int) -> list[tuple[str, str]]:
    end = datetime.now(UTC).year
    return [(f"{y}0101", f"{min(y + step - 1, end)}1231") for y in range(start, end + 1, step)]


def _this_month() -> str:
    return datetime.now(UTC).strftime("%Y%m")


def _this_quarter() -> str:
    now = datetime.now(UTC)
    return f"{now.year}Q{(now.month - 1) // 3 + 1}"


@cache
def _tushare_client() -> TushareClient:
    from trademaster.research.tushare import RateLimitedTushareClient

    return RateLimitedTushareClient.from_environment(minimum_interval_seconds=0.4)


@cache
def _tushare_call(api: str, fields: str, params: tuple[tuple[str, str], ...]) -> pd.DataFrame:
    """One logical Tushare request, cached for the run (several series share an endpoint)."""
    return tushare_rows(_tushare_client(), api, fields, **dict(params))


def _tushare_chunks(api: str, fields: str, chunks: Sequence[dict[str, str]]) -> pd.DataFrame:
    parts = [_tushare_call(api, fields, tuple(sorted(c.items()))) for c in chunks]
    parts = [p for p in parts if len(p)]
    if not parts:
        raise MacroError(f"tushare {api}: no rows")
    return pd.concat(parts, ignore_index=True)


def _monthly(api: str, field: str) -> Callable[[], pd.DataFrame]:
    def run() -> pd.DataFrame:
        rows = _tushare_chunks(
            api, f"month,{field}", [{"start_m": "199001", "end_m": _this_month()}]
        )
        return parse_tushare_monthly(rows, field)

    return run


def _gdp() -> pd.DataFrame:
    rows = _tushare_chunks(
        "cn_gdp", "quarter,gdp", [{"start_q": "1990Q1", "end_q": _this_quarter()}]
    )
    return parse_tushare_quarterly(rows, "gdp")


def _csi300_pe() -> pd.DataFrame:
    chunks = [
        {"ts_code": "000300.SH", "start_date": a, "end_date": b} for a, b in _year_ranges(2004, 3)
    ]
    return parse_tushare_daily(_tushare_chunks("index_dailybasic", "trade_date,pe_ttm", chunks), "pe_ttm")


def _margin() -> pd.DataFrame:
    chunks = [{"start_date": a, "end_date": b} for a, b in _year_ranges(2010, 1)]
    return parse_margin(_tushare_chunks("margin", "trade_date,exchange_id,rzye", chunks))


TUSHARE_SERIES: dict[str, tuple[str, Callable[[], pd.DataFrame]]] = {
    "cpi_yoy": ("cn_cpi", _monthly("cn_cpi", "nt_yoy")),
    "ppi_yoy": ("cn_ppi", _monthly("cn_ppi", "ppi_yoy")),
    "pmi_mfg": ("cn_pmi", _monthly("cn_pmi", "pmi010000")),
    "m1_yoy": ("cn_m", _monthly("cn_m", "m1_yoy")),
    "m2_yoy": ("cn_m", _monthly("cn_m", "m2_yoy")),
    "tsf_stock": ("sf_month", _monthly("sf_month", "stk_endval")),
    "tsf_flow": ("sf_month", _monthly("sf_month", "inc_month")),
    "gdp_cum": ("cn_gdp", _gdp),
    "csi300_pe_ttm": ("index_dailybasic", _csi300_pe),
    "margin_rzye": ("margin", _margin),
}


def fetch_tushare(series: str) -> Fetched:
    api, run = TUSHARE_SERIES[series]
    return f"tushare://{api}", run()


# ---------------------------------------------------------------------------------------------
# HKMA


def parse_hkma_records(records: Sequence[dict[str, Any]], date_key: str, field: str) -> pd.DataFrame:
    """HKMA API records -> (date, value); missing or non-numeric values dropped."""
    return _frame([r.get(date_key) for r in records], [r.get(field) for r in records])


@cache
def _hkma_records(url: str, date_key: str, fields: str) -> tuple[dict[str, Any], ...]:
    records: list[dict[str, Any]] = []
    offset = 0
    while True:
        params = {
            "pagesize": HKMA_PAGE,
            "offset": offset,
            "fields": fields,
            "sortby": date_key,
            "sortorder": "asc",
        }
        payload = _request(url, params=params).json()
        header = payload.get("header", {})
        if not header.get("success", False):
            raise MacroError(f"HKMA error: {header.get('err_msg')}")
        batch = payload["result"]["records"]
        records.extend(batch)
        if len(batch) < HKMA_PAGE:
            break
        offset += HKMA_PAGE
        time.sleep(0.3)
    return tuple(records)


HKMA_SERIES: dict[str, tuple[str, str, str]] = {
    # series: (url, date key, field)
    "hibor_1m": (HKMA_LIQUIDITY_URL, "end_of_date", "hibor_fixing_1m"),
    "aggregate_balance": (HKMA_LIQUIDITY_URL, "end_of_date", "closing_balance"),
    "usdhkd": (HKMA_FX_URL, "end_of_day", "usd"),
}

# One page per table. Keep the latest daily quotes in the monthly bulletin, not a full crawl.
HKMA_MONTHLY = {
    "composite_rate": ("er-ir/composite-ir?segment=new&pagesize=1000", "end_of_month", "interest_rate"),
    "deposit_1m": ("er-ir/hkd-ir-periodaverage?pagesize=1000", "end_of_month", "dr_1m"),
    "deposit_3m": ("er-ir/hkd-ir-periodaverage?pagesize=1000", "end_of_month", "dr_3m"),
    "efb_364d": ("efbn/efbn-yield-daily?pagesize=250&sortby=end_of_day&sortorder=desc",
                 "end_of_day", "efb_364d"),
}


@cache
def _hkma_bulletin(url: str) -> list[dict[str, Any]]:
    payload = _request(url).json()
    if not payload["header"]["success"]:
        raise MacroError(f"HKMA error: {payload['header'].get('err_msg')}")
    return payload["result"]["records"]


def fetch_hkma(series: str) -> Fetched:
    if series in HKMA_MONTHLY:
        path, date_key, field = HKMA_MONTHLY[series]
        url = HKMA_BULLETIN + path
        frame = parse_hkma_records(_hkma_bulletin(url), date_key, field)
        if series == "composite_rate" and (frame["date"] < date(2019, 6, 1)).any():
            raise MacroError("unexpected old HKMA composite rate segment")
        return url, frame
    url, date_key, field = HKMA_SERIES[series]
    fields = ",".join(
        [date_key] + sorted({f for u, k, f in HKMA_SERIES.values() if u == url})
    )
    frame = parse_hkma_records(_hkma_records(url, date_key, fields), date_key, field)
    if series == "aggregate_balance":
        frame = frame[frame["value"] > 0].reset_index(drop=True)
    return f"{url}?{urlencode({'fields': fields})}", frame


def parse_hk_cpi(payload: dict[str, Any]) -> pd.DataFrame:
    """Table 510-60001 includes other household groups, frequencies and the index level."""
    if payload["header"]["status"]["code"] != 0:
        raise MacroError("C&SD query failed")
    rows = [
        r for r in payload["dataSet"]
        if r["freq"] == "M" and r["sv"] == "CC_CM_1920"
        and r["svDesc"] == "Year-on-year % change"
    ]
    if not rows or len({r["period"] for r in rows}) != len(rows):
        raise MacroError("missing or ambiguous Composite CPI series; check the base")
    return _frame(_first_of_month(pd.Series([r["period"] for r in rows])),
                  [r["figure"] for r in rows])


def fetch_hk_cpi(series: str) -> Fetched:
    return HK_CPI_URL, parse_hk_cpi(_request(HK_CPI_URL).json())


def fetch_us_bill(series: str) -> Fetched:
    """Only auctions with results. record_date is the issue date, not the auction date."""
    params = {
        "filter": "security_desc:eq:52-Week Bill",
        "fields": "security_desc,comp_auction_close_date,investment_rate,pdf_filenm_comp_results",
        "sort": "-comp_auction_close_date",
        "page[size]": 100,
    }
    rows = [
        r for r in _request(BILLS_URL, params=params).json()["data"]
        if r["security_desc"] == "52-Week Bill"
        and r["pdf_filenm_comp_results"] not in (None, "", "null")
    ]
    return f"{BILLS_URL}?{urlencode(params)}", _frame(
        [r["comp_auction_close_date"] for r in rows], [r["investment_rate"] for r in rows]
    )


# ---------------------------------------------------------------------------------------------
# SAFE central parity


def parse_safe_html(text: str) -> pd.DataFrame:
    """SAFE's central-parity result page -> (date, CNY per USD)."""
    tree = lxml_html.fromstring(text)
    for table in tree.iter("table"):
        rows = table.xpath("./tr|./tbody/tr")
        if not rows:
            continue
        header = [c.text_content().strip() for c in rows[0].xpath("./th|./td")]
        if not header or header[0] != "日期" or "美元" not in header:
            continue
        column = header.index("美元")
        dates, values = [], []
        for row in rows[1:]:
            cells = [c.text_content().strip() for c in row.xpath("./th|./td")]
            if len(cells) <= column:
                continue
            dates.append(cells[0])
            values.append(cells[column])
        frame = _frame(dates, values)
        frame["value"] = frame["value"] / 100.0
        return frame
    raise MacroError("SAFE page has no central-parity table")


def fetch_safe(series: str) -> Fetched:
    parts = []
    for i, (start, end) in enumerate(SAFE_CHUNKS):
        if i:
            time.sleep(SAFE_PAUSE)
        stop = end or datetime.now(UTC).date().isoformat()
        data = {"startDate": start, "endDate": stop, "queryYN": "true"}
        parts.append(parse_safe_html(_request(SAFE_URL, data=data).text))
    frame = pd.concat(parts, ignore_index=True)
    frame = frame.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)
    return SAFE_URL, frame


# ---------------------------------------------------------------------------------------------
# Eastmoney southbound flows


def southbound_frame(rows: Sequence[dict[str, Any]]) -> pd.DataFrame:
    return _frame([str(r["TRADE_DATE"])[:10] for r in rows], [r.get("NET_DEAL_AMT") for r in rows])


def fetch_southbound(series: str) -> Fetched:
    base = {
        "reportName": "RPT_MUTUAL_DEAL_HISTORY",
        "columns": "TRADE_DATE,NET_DEAL_AMT",
        "filter": '(MUTUAL_TYPE="006")',
        "sortColumns": "TRADE_DATE",
        "sortTypes": 1,
        "pageSize": EASTMONEY_PAGE,
    }
    rows = eastmoney_rows(lambda params: _request(EASTMONEY_URL, params), base)
    return f"{EASTMONEY_URL}?{urlencode(base)}", southbound_frame(rows)


SOURCES = {
    "tushare": Source(("value",), tuple(TUSHARE_SERIES), fetch_tushare),
    "hkma": Source(("value",), (*HKMA_SERIES, *HKMA_MONTHLY), fetch_hkma),
    "censtatd": Source(("value",), ("composite_cpi_yoy",), fetch_hk_cpi),
    "fiscaldata": Source(("value",), ("bill_52w",), fetch_us_bill),
    "safe": Source(("value",), ("cny_fixing",), fetch_safe),
    "eastmoney_hsgt": Source(("value",), ("southbound_net",), fetch_southbound),
}
