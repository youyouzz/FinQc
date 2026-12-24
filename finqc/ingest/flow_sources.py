"""Flow and position sources without an equivalent in the repo: US cash, TIC, gold, CFTC.

`SOURCES` maps a source name to (columns, series, fetch), the contract `macro._register` reads;
`FRED_SERIES` lists the extra series for the existing ``fred`` source. All are public official
endpoints without a key. Register with ``_register("flow_sources", "flow and position")``; none
belongs in `macro.DAILY` by default. This module must not import `macro` at import time: under
``python -m finqc.ingest.macro`` that would load a second copy of `macro` half way through.

Values keep the source's unit, except gold (converted to tonnes). Monthly rows are dated on the
first day of the month and COT rows on the position day. Lags below are suggested
`pit.Release(period, days)` rules, counted from the period end to the first full day on which the
data is public in Shanghai. Vintages start with the first fetch, so older rows are the source's
current history, not what was known then. Treat every column as revised. A US government shutdown
delays the CFTC, TIC and other US releases beyond these lags.

``cftc_disagg`` (futures only, contracts; CFTC dataset 72hh-3qpy, 2006-06+): ``gold`` (100 oz),
``silver`` (5,000 oz), ``copper`` (25,000 lb), ``wti`` (NYMEX physical, 1,000 bbl)
    oi                  open interest
    mm_long, mm_short   managed money, outright long / short (spreading excluded)
``cftc_tff`` (futures only, contracts; CFTC dataset gpe5-46if, 2006-06+): ``sp500`` (E-mini, $50 x
index), ``nasdaq100`` (E-mini, $20), ``russell2000`` (E-mini, $50; no rows 2008-09 to 2017-08),
``ust2`` ($200k face), ``ust5``, ``ust10``, ``ust30`` ($100k face)
    oi                  open interest
    am_long, am_short   asset managers / institutions
    lev_long, lev_short leveraged funds (Treasury shorts include cash-futures basis trades)
    Release: 15:30 ET. Tuesday positions on Friday until 2026-12-08; from 2026-12-14 Monday
    positions on Wednesday and Wednesday positions on Friday, a federal holiday adding one or two
    days. Suggested ("W", 4) for current reads; ("W", 7) when replaying history, and the
    2025-09-30 to 2025-12 positions came out up to seven weeks late (government shutdown).
    Rows are no longer seven days apart: use calendar windows, never row counts, for changes.

``tic_inflow`` / ``us_securities`` (USD million; TIC Table 1, long-term US securities held by
foreigners; + means foreigners bought)
    total_net, treas_net, agcy_net, corp_net, eqty_net   net sales to all foreigners
    official_net, official_treas_net, official_eqty_net  of which foreign official holders
    total_pos, total_valchg                              holdings; valuation change
``tic_outflow`` / ``foreign_securities`` (USD million; TIC Table 2, long-term foreign securities
held by US residents; + means US residents bought, i.e. money left the US)
    total_net, govt_net, corp_net, eqty_net, total_pos, total_valchg
``tic_bills`` / ``us_bills`` (USD million; TIC Table 3, short-term Treasuries held by foreigners)
    total_net, official_net, total_pos, official_pos     net is the change in holdings
    Release: about the 15th to 19th of the second month after, 16:00 ET (October 2026 on
    2026-12-15, November 2026 due 2027-01-19). Suggested ("M", 52). Holdings start 2020-01, net
    long-term transactions 2023-02 (another survey before that, not spliced). Holders are
    located by custodian, so country detail is not stored.

``ofr_mmf`` / ``holdings`` (USD, not millions; Office of Financial Research from SEC Form N-MFP,
month-end investments of US money market funds, 2010-11+)
    total, treasury, repo      all investments; Treasury securities; repo with any counterparty
    repo_fed                   of which repo with the Federal Reserve (2011-03+, some gaps)
    Release: mid-month (November 2026 on 2026-12-15). Suggested ("M", 20). A stock: its change
    includes reinvested income, so it is not net subscriptions.

``boe_gold`` / ``custody`` (tonnes; Bank of England, month-end gold held in custody, 2011-01+)
    tonnes                     fine troy ounces ('000s) x 31.1034768 / 1000
    Release: five business days after month end. Suggested ("M", 10). Central banks' and
    commercial firms' bars in one vault: neither ETF holdings nor investment demand. The Bank's
    terms allow internal non-commercial use; do not republish the series.

``fred`` additions, column ``value``
    DPSACBW027SBOG     deposits, all US commercial banks (H.8), USD billion, SA, week ending
                       Wednesday; published Friday of the next week. Suggested ("W", 10)
    LTDACBW027SBOG     of which large time deposits, same unit and release
    RMFNS              retail money market funds (H.6), USD billion, NSA, monthly average;
                       fourth Tuesday of the next month. Suggested ("M", 30)
    BOGZ1FL663067003Q  broker-dealers' receivables from customers, i.e. margin loans and other
                       (Z.1), USD million, quarter end; about ten weeks later. Suggested ("Q", 80)

Not automated because the terms or access rules do not allow it: FINRA margin statistics (bans
scraping and building a database), World Gold Council and SPDR Gold Shares tonnage (personal
use / prior authorisation), ICI weekly flows (permission), SEC filings (needs a declared
contact). LBMA vault and IMF reserve data are copyrighted, reuse terms unconfirmed.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import Any, NamedTuple
from urllib.parse import urlencode

import pandas as pd
import requests

Fetched = tuple[str, pd.DataFrame]


class Source(NamedTuple):
    """Same fields as `macro.Source`, and unpackable as `macro._register` expects."""

    columns: tuple[str, ...]
    series: tuple[str, ...]
    fetch: Callable[[str], Fetched]


FRED_SERIES = ("DPSACBW027SBOG", "LTDACBW027SBOG", "RMFNS", "BOGZ1FL663067003Q")

CFTC_URL = "https://publicreporting.cftc.gov/resource/{}.json"
CFTC_LIMIT = 10_000  # one contract has about 1,100 rows and gains 104 a year
CFTC_DATE = "report_date_as_yyyy_mm_dd"
DISAGG_FIELDS = {
    "open_interest_all": "oi",
    "m_money_positions_long_all": "mm_long",
    "m_money_positions_short_all": "mm_short",
}
TFF_FIELDS = {
    "open_interest_all": "oi",
    "asset_mgr_positions_long": "am_long",
    "asset_mgr_positions_short": "am_short",
    "lev_money_positions_long": "lev_long",
    "lev_money_positions_short": "lev_short",
}
#: Contract market codes; names change over time, codes do not.
DISAGG_CONTRACTS = {"gold": "088691", "silver": "084691", "copper": "085692", "wti": "067651"}
TFF_CONTRACTS = {
    "sp500": "13874A", "nasdaq100": "209742", "russell2000": "239742",
    "ust2": "042601", "ust5": "044601", "ust10": "043602", "ust30": "020601",
}

TIC_URL = "https://ticdata.treasury.gov/resource-center/data-chart-center/tic/Documents/{}.txt"
ALL, OFFICIAL = "99996", "99990"  # Grand Total; of which: foreign official
#: Stored column -> (holder code, column of the Treasury file).
TIC_INFLOW = {
    "total_net": (ALL, "for_lt_total_net"),
    "treas_net": (ALL, "for_lt_treas_net"),
    "agcy_net": (ALL, "for_lt_agcy_net"),
    "corp_net": (ALL, "for_lt_corp_net"),
    "eqty_net": (ALL, "for_lt_eqty_net"),
    "official_net": (OFFICIAL, "for_lt_total_net"),
    "official_treas_net": (OFFICIAL, "for_lt_treas_net"),
    "official_eqty_net": (OFFICIAL, "for_lt_eqty_net"),
    "total_pos": (ALL, "for_lt_total_pos"),
    "total_valchg": (ALL, "for_lt_total_valchg"),
}
TIC_OUTFLOW = {
    "total_net": (ALL, "us_lt_total_net"),
    "govt_net": (ALL, "us_lt_govt_bond_net"),
    "corp_net": (ALL, "us_lt_corp_bond_net"),
    "eqty_net": (ALL, "us_lt_eqty_net"),
    "total_pos": (ALL, "us_lt_total_pos"),
    "total_valchg": (ALL, "us_lt_total_valchg"),
}
TIC_BILLS = {
    "total_net": (ALL, "for_st_treas_net"),
    "official_net": (OFFICIAL, "for_st_treas_net"),
    "total_pos": (ALL, "for_st_treas_pos"),
    "official_pos": (OFFICIAL, "for_st_treas_pos"),
}

OFR_URL = "https://data.financialresearch.gov/v1/series/multifull"
OFR_MNEMONICS = {
    "total": "MMF-MMF_TOT-M",
    "treasury": "MMF-MMF_T_TOT-M",
    "repo": "MMF-MMF_RP_TOT-M",
    "repo_fed": "MMF-MMF_RP_wFR-M",
}

BOE_GOLD_URL = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/gold/gold-data.xlsx"
BOE_GOLD_SHEET = "Bank of England gold holdings"
GRAMS_PER_TROY_OUNCE = 31.1034768


def _get(
    url: str, params: dict[str, Any] | None = None, browser: bool = False
) -> requests.Response:
    from finqc.ingest import macro  # not at import time, see the module docstring

    return macro.http_get(url, params, browser=browser)


def _frame(columns: Mapping[str, pd.Series]) -> pd.DataFrame:
    """`date` (datetime.date, increasing) + float columns; rows without any value are dropped."""
    frame = pd.DataFrame(dict(columns)).astype("float64").dropna(how="all").sort_index()
    if frame.empty:
        raise ValueError("no observations")
    if frame.index.has_duplicates:
        raise ValueError("repeated observation date")
    out = frame.reset_index(drop=True)
    out.insert(0, "date", [d.date() for d in pd.DatetimeIndex(frame.index)])
    return out


def _month_start(days: Any) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(days)).to_period("M").to_timestamp()


def parse_cot(rows: Sequence[Mapping[str, str]], fields: Mapping[str, str]) -> pd.DataFrame:
    """Socrata rows of one contract; a missing field raises instead of becoming a gap."""
    index = pd.DatetimeIndex([row[CFTC_DATE] for row in rows])
    return _frame(
        {name: pd.Series([float(row[raw]) for row in rows], index) for raw, name in fields.items()}
    )


def fetch_cot(
    dataset: str, fields: Mapping[str, str], contracts: Mapping[str, str], series: str
) -> Fetched:
    params = {
        "$select": ",".join([CFTC_DATE, *fields]),
        "$where": f"cftc_contract_market_code='{contracts[series]}'",
        "$order": CFTC_DATE,
        "$limit": CFTC_LIMIT,
    }
    url = CFTC_URL.format(dataset)
    rows = _get(url, params).json()
    if len(rows) >= CFTC_LIMIT:
        raise ValueError("CFTC result truncated; raise CFTC_LIMIT")
    return f"{url}?{urlencode(params)}", parse_cot(rows, fields)


def parse_tic(text: str, columns: Mapping[str, tuple[str, str]]) -> pd.DataFrame:
    """TIC SLT table: preamble, a row of machine names, one row per holder and month, notes."""
    start = re.search(r"^country\tcountry_code\tdate\t", text, re.MULTILINE)
    if start is None:
        raise ValueError("no header row in the TIC table")
    raw = pd.read_csv(
        io.StringIO(text[start.start():]), sep="\t", dtype=str, na_values=["n.a."]
    )
    raw = raw[raw["date"].str.fullmatch(r"\d{4}-\d{2}", na=False)]
    holders = {
        code: raw[raw["country_code"] == code].set_index("date") for code, _ in columns.values()
    }
    if missing := [code for code, rows in holders.items() if rows.empty]:
        raise ValueError(f"TIC table lacks holder codes {missing}")
    values = {
        name: pd.to_numeric(holders[code][raw_name]) for name, (code, raw_name) in columns.items()
    }
    return _frame({name: v.set_axis(_month_start(v.index)) for name, v in values.items()})


def fetch_tic(table: str, columns: Mapping[str, tuple[str, str]], series: str) -> Fetched:
    url = TIC_URL.format(table)
    return url, parse_tic(_get(url).text, columns)


def parse_ofr(payload: Mapping[str, Any]) -> pd.DataFrame:
    columns = {}
    for name, mnemonic in OFR_MNEMONICS.items():
        days, values = zip(*payload[mnemonic]["timeseries"]["aggregation"], strict=True)
        columns[name] = pd.Series(values, _month_start(list(days)))
    return _frame(columns)


def fetch_ofr(series: str) -> Fetched:
    params = {"mnemonics": ",".join(OFR_MNEMONICS.values())}
    return f"{OFR_URL}?{urlencode(params)}", parse_ofr(_get(OFR_URL, params).json())


def parse_boe_gold(grid: Mapping[int, Mapping[str, str]]) -> pd.DataFrame:
    """Rows with an Excel serial date (column B, or A in recent rows) and thousand ounces in C."""
    if not any("000s" in cells.get("C", "") for cells in grid.values()):
        raise ValueError("the Bank of England gold file is no longer in thousand ounces")
    days, ounces = [], []
    for cells in grid.values():
        serial = cells.get("B") or cells.get("A", "")
        if re.fullmatch(r"\d{5}(\.0+)?", serial) and cells.get("C"):
            days.append(pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(serial)))
            ounces.append(float(cells["C"]))
    tonnes = pd.Series(ounces, _month_start(days), dtype="float64") * GRAMS_PER_TROY_OUNCE / 1000
    return _frame({"tonnes": tonnes})


def fetch_boe_gold(series: str) -> Fetched:
    from finqc.ingest import macro

    content = _get(BOE_GOLD_URL, browser=True).content
    return BOE_GOLD_URL, parse_boe_gold(macro.xlsx_grid(content, BOE_GOLD_SHEET))


SOURCES: dict[str, Source] = {
    "cftc_disagg": Source(
        tuple(DISAGG_FIELDS.values()), tuple(DISAGG_CONTRACTS),
        partial(fetch_cot, "72hh-3qpy", DISAGG_FIELDS, DISAGG_CONTRACTS),
    ),
    "cftc_tff": Source(
        tuple(TFF_FIELDS.values()), tuple(TFF_CONTRACTS),
        partial(fetch_cot, "gpe5-46if", TFF_FIELDS, TFF_CONTRACTS),
    ),
    "tic_inflow": Source(
        tuple(TIC_INFLOW), ("us_securities",), partial(fetch_tic, "slt_table1", TIC_INFLOW)
    ),
    "tic_outflow": Source(
        tuple(TIC_OUTFLOW), ("foreign_securities",), partial(fetch_tic, "slt_table2", TIC_OUTFLOW)
    ),
    "tic_bills": Source(
        tuple(TIC_BILLS), ("us_bills",), partial(fetch_tic, "slt_table3", TIC_BILLS)
    ),
    "ofr_mmf": Source(tuple(OFR_MNEMONICS), ("holdings",), fetch_ofr),
    "boe_gold": Source(("tonnes",), ("custody",), fetch_boe_gold),
}
