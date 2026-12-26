"""World trade, bank lending standards and investment, read from the agencies that issue them.

Same contract as `finqc.ingest.macro_intl`: `SOURCES` maps a source name to (columns, series
names, fetch function), and `macro.py` stores what the functions return as vintages. All three
publications can revise earlier figures, so the vintages are the only record of what they said at
the time. The two American ones are on FRED too, but its terms on keeping copies are an open
question: the CPB allows free use of its figures and asks for attribution, and the Federal
Reserve's and the BEA's are in the public domain.

- ``cpb`` (CPB Netherlands Bureau for Economic Policy Analysis, World Trade Monitor), series
  ``wtm``: ``trade``, the volume of world merchandise trade; ``production``, world industrial
  production excluding construction, weighted by production (the workbook also has an
  import-weighted world total under a similar code); ``price``, the unit value of world trade in
  dollars. Monthly, seasonally adjusted, 2021 = 100, from 2000-01, dated on the month's first day.
- ``sloos`` (Federal Reserve, Senior Loan Officer Opinion Survey), series ``ci_loans``: domestic
  banks' net percentage tightening standards on commercial and industrial loans
  (``tighter_large`` / ``tighter_small``) and reporting stronger demand for them
  (``demand_large`` / ``demand_small``); large and middle-market firms sell $50 million a year or
  more. Dated on the first day of the survey month (January, April, July or October), which asks
  about the three months before it. From 1990-04, demand from 1991-10.
- ``bea`` (Bureau of Economic Analysis, national accounts, all series in one file of some 35 MB),
  series ``fixed_investment``: private nonresidential fixed investment (``nonres``), information
  processing equipment (``info_equip``), software (``software``), the BEA's own sum of these two
  (``info``) and ``gdp``. Quarterly, current dollars, millions at a seasonally adjusted annual
  rate, from 1947, dated on the quarter's first day.
"""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import urljoin

import pandas as pd
from lxml import html

from finqc.ingest.macro_common import Fetched, MacroError, Source, http_get, xlsx_grid

CPB_PAGE = "https://www.cpb.nl/en/worldtrademonitor/latest"  # redirects to the newest edition
#: Stored column -> (worksheet, series code in its column C).
CPB_SERIES = {
    "trade": ("trade_out", "tgz_w1_qnmi_sn"),
    "production": ("inpro_out", "ipz_w1_qnmi_sp"),
    "price": ("trade_out", "tgz_w1_pdmi_sn"),
}
SLOOS_PAGE = "https://www.federalreserve.gov/data/sloos.htm"
SLOOS_TABLE = "Measures of Supply and Demand for C&I Loans"
SLOOS_SIZES = ["Large and medium", "Small"]
#: Stored column -> (words in the panel's heading, position of the firm size within the panel).
SLOOS_COLUMNS = {
    "tighter_large": ("Tightening Standards", 0),
    "tighter_small": ("Tightening Standards", 1),
    "demand_large": ("Reporting Stronger Demand", 0),
    "demand_small": ("Reporting Stronger Demand", 1),
}
BEA_URL = "https://apps.bea.gov/national/Release/TXT/NipaDataQ.txt"
#: Stored column -> NIPA series code (table 5.3.5 lines 2, 10, 17 and 31; table 1.1.5 line 1).
BEA_SERIES = {
    "nonres": "A008RC", "info_equip": "Y034RC", "software": "B985RC", "info": "A679RC",
    "gdp": "A191RC",
}
SOFTWARE_START = date(1959, 1, 1)  # not measured before; every other line starts in 1947


def parse_cpb(content: bytes) -> pd.DataFrame:
    """World Trade Monitor workbook: one row per series, months ("2000m01") across the columns."""
    out: dict[str, pd.Series] = {}
    for name, (sheet, code) in CPB_SERIES.items():
        rows = xlsx_grid(content, sheet).values()
        months = next((r for r in rows if "2000m01" in r.values()), {})
        cells = [r for r in rows if r.get("C") == code]
        if not months or len(cells) != 1:
            raise MacroError(f"World Trade Monitor: no single {code} row on sheet {sheet}")
        out[name] = pd.Series({
            date(int(m[:4]), int(m[5:]), 1): float(cells[0][column])
            for column, m in months.items()
            if re.fullmatch(r"\d{4}m\d{2}", m) and column in cells[0]
        })
    return pd.DataFrame(out).rename_axis("date").reset_index()


def parse_sloos(text: str) -> pd.DataFrame:
    """The survey's chart data: a row per survey ("2026:4"), panels of two firm sizes each."""
    table = next((t for t in html.fromstring(text).iter("table")
                  if (t.get("title") or "").endswith(SLOOS_TABLE)), None)
    if table is None:
        raise MacroError(f"loan officer survey: no table {SLOOS_TABLE!r}")
    panels, sizes, *body = (
        [" ".join(c.text_content().split()) for c in row.xpath("./th|./td")]
        for row in table.iter("tr")
    )
    panels = panels[1:]  # the first heading is the survey period
    if sizes != SLOOS_SIZES * len(panels):
        raise MacroError(f"loan officer survey: unexpected columns {sizes}")
    where = {}
    for name, (words, size) in SLOOS_COLUMNS.items():
        found = [i for i, panel in enumerate(panels) if words in panel]
        if len(found) != 1:
            raise MacroError(f"loan officer survey: no single panel {words!r}")
        where[name] = 1 + 2 * found[0] + size
    rows = []
    for cells in body:
        if when := re.fullmatch(r"(\d{4}):([1-4])", cells[0]):
            values = [float("nan") if cells[i] == "n.a." else float(cells[i]) for i in where.values()]
            rows.append([date(int(when[1]), 3 * int(when[2]) - 2, 1), *values])
    return pd.DataFrame(rows, columns=["date", *where])


def parse_bea(content: bytes) -> pd.DataFrame:
    """The BEA's file of every quarterly NIPA series: lines such as ``A008RC,2026Q3,"4,961,357"``."""
    names = {code.encode(): name for name, code in BEA_SERIES.items()}
    line = rb'^(%s),(\d{4})Q([1-4]),"([-\d.,]+)"' % b"|".join(names)
    out: dict[str, dict[date, float]] = {name: {} for name in BEA_SERIES}
    for code, year, quarter, value in re.findall(line, content, re.MULTILINE):
        out[names[code]][date(int(year), 3 * int(quarter) - 2, 1)] = float(value.replace(b",", b""))
    if missing := [BEA_SERIES[name] for name, values in out.items() if not values]:
        raise MacroError(f"no rows for NIPA series {missing}")
    frame = pd.DataFrame(out).sort_index()
    # A quarter without one of the lines would show the quarter before under its own name.
    since = frame["software"].where(frame.index >= SOFTWARE_START, 0.0)
    if (empty := frame.assign(software=since).isna().any(axis=1)).any():
        raise MacroError(f"NIPA lines missing for quarters from {empty.idxmax()}")
    # The combined series already holds the software; a redefinition would double count it.
    gap = (frame["info_equip"] + frame["software"].fillna(0.0) - frame["info"]).abs()
    if gap.max() > 5:  # $ million: each figure is rounded on its own
        raise MacroError("information equipment and software no longer add up to A679RC")
    return frame.rename_axis("date").reset_index()


def fetch_cpb(series: str) -> Fetched:
    page = http_get(CPB_PAGE)
    link = re.search(r'href="([^"]*world-trade-monitor[^"]*\.xlsx)"', page.text)
    if link is None:
        raise MacroError("no workbook link on the World Trade Monitor page")
    url = urljoin(page.url, link[1])
    return url, parse_cpb(http_get(url).content)


def fetch_sloos(series: str) -> Fetched:
    """The regular quarterly surveys only: a special one has no chart data."""
    surveys = re.findall(r"/data/sloos/sloos-\d{4}(?:01|04|07|10)\.htm", http_get(SLOOS_PAGE).text)
    if not surveys:
        raise MacroError("no survey links on the loan officer survey page")
    url = urljoin(SLOOS_PAGE, max(surveys).replace(".htm", "-chart-data.htm"))
    return url, parse_sloos(http_get(url).text)


def fetch_bea(series: str) -> Fetched:
    return BEA_URL, parse_bea(http_get(BEA_URL).content)


SOURCES: dict[str, Source] = {
    "cpb": Source(tuple(CPB_SERIES), ("wtm",), fetch_cpb),
    "sloos": Source(tuple(SLOOS_COLUMNS), ("ci_loans",), fetch_sloos),
    "bea": Source(tuple(BEA_SERIES), ("fixed_investment",), fetch_bea),
}
