"""World trade, loan officer survey and national accounts: parsers and links, on made-up files."""

from __future__ import annotations

import io
import math
import zipfile
from datetime import date
from types import SimpleNamespace

import pytest

from finqc.ingest import macro
from finqc.ingest import macro_agencies as agencies
from finqc.ingest.macro_common import MacroError


def _workbook(sheets: dict[str, list[dict[str, object]]]) -> bytes:
    """A minimal .xlsx: rows are {column letters: value}, strings kept as shared strings."""
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    shared: list[str] = []
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n, rows in enumerate(sheets.values(), 1):
            xml = ""
            for r, cells in enumerate(rows, 1):
                xml += f'<row r="{r}">'
                for column, value in cells.items():
                    if isinstance(value, str):
                        shared.append(value)
                        xml += f'<c r="{column}{r}" t="s"><v>{len(shared) - 1}</v></c>'
                    else:
                        xml += f'<c r="{column}{r}"><v>{value}</v></c>'
                xml += "</row>"
            z.writestr(f"xl/worksheets/sheet{n}.xml", f"<worksheet {ns}><sheetData>{xml}</sheetData></worksheet>")
        names = "".join(f'<sheet name="{name}" sheetId="{n}" r:id="rId{n}"/>' for n, name in enumerate(sheets, 1))
        z.writestr("xl/workbook.xml", f"<workbook {ns} {rel}><sheets>{names}</sheets></workbook>")
        targets = "".join(f'<Relationship Id="rId{n}" Target="worksheets/sheet{n}.xml"/>'
                          for n in range(1, len(sheets) + 1))
        z.writestr("xl/_rels/workbook.xml.rels", f"<Relationships>{targets}</Relationships>")
        z.writestr("xl/sharedStrings.xml",
                   f"<sst {ns}>" + "".join(f"<si><t>{s}</t></si>" for s in shared) + "</sst>")
    return out.getvalue()


def _wtm(production_code: str = "ipz_w1_qnmi_sp") -> bytes:
    months = {"B": "21 December 2026", "F": "2000m01", "G": "2000m02"}
    return _workbook({
        "trade_out": [
            months,
            {"B": "World trade", "C": "tgz_w1_qnmi_sn", "D": 21251.7, "F": 52.7, "G": 53.1},
            {"B": "World trade", "C": "tgz_w1_pdmi_sn", "F": 54.0, "G": 53.7},
        ],
        "inpro_out": [
            months,
            {"B": "World", "C": "ipz_w1_qnmi_sm", "F": 71.0, "G": 71.9},  # import weighted
            {"B": "World", "C": production_code, "F": 59.6, "G": 60.2},
        ],
    })


def test_world_trade_monitor_takes_the_production_weighted_total() -> None:
    frame = macro.validate(agencies.parse_cpb(_wtm()), macro.SOURCES["cpb"].columns)
    assert list(frame["date"]) == [date(2000, 1, 1), date(2000, 2, 1)]
    assert frame["trade"].tolist() == [52.7, 53.1]  # the weight in column D is not a month
    assert frame["production"].tolist() == [59.6, 60.2]
    assert frame["price"].tolist() == [54.0, 53.7]
    with pytest.raises(MacroError, match="ipz_w1_qnmi_sp"):
        agencies.parse_cpb(_wtm("renamed"))


def _sloos(sizes: str = "<th>Large and medium</th><th>Small</th>") -> str:
    return f"""<html><body>
<table title="Figure 2: Measures of Supply and Demand for Commercial Real Estate Loans">
  <tr><th>Period</th></tr></table>
<table title="Figure 1: Measures of Supply and Demand for C&amp;I Loans">
  <tr><th rowspan="2">Period</th>
    <th colspan="2">Panel 1:<br/> Net Percentage Tightening Standards for C&amp;I Loans</th>
    <th colspan="2">Panel 2:<br/> Net Percentage Increasing Spreads of Loan Rates</th>
    <th colspan="2">Panel 3:<br/> Net Percentage Reporting Stronger Demand for C&amp;I Loans</th></tr>
  <tr>{sizes * 3}</tr>
  <tr><th>1990:2</th><td>54.4&nbsp;</td><td>52.7</td><td>10.7</td><td>7.4</td><td>n.a.</td><td>n.a.</td></tr>
  <tr><th>2026:4</th><td>1.7</td><td>5.1</td><td>-15.0</td><td>-6.8</td><td>-11.7</td><td>-11.9</td></tr>
</table></body></html>"""


def test_loan_officer_survey_keeps_standards_and_demand() -> None:
    frame = macro.validate(agencies.parse_sloos(_sloos()), macro.SOURCES["sloos"].columns)
    assert list(frame["date"]) == [date(1990, 4, 1), date(2026, 10, 1)]
    assert frame.iloc[1, 1:].tolist() == [1.7, 5.1, -11.7, -11.9]  # the spreads panel is left out
    assert math.isnan(frame["demand_large"].iloc[0]) and frame["tighter_large"].iloc[0] == 54.4
    with pytest.raises(MacroError, match="unexpected columns"):
        agencies.parse_sloos(_sloos("<th>Small</th><th>Large and medium</th>"))
    with pytest.raises(ValueError):  # an unknown mark is not a missing value
        agencies.parse_sloos(_sloos().replace("<td>1.7</td>", "<td>(1)</td>"))


NIPA = """%SeriesCode,Period,Value
A008RC,1947Q1,"24,818"
A008RC,2026Q3,"4,961,357"
A008RL,2026Q3,"9.9"
A191RC,1947Q1,"243,164"
A191RC,2026Q3,"33,067,806"
A679RC,1947Q1,"1,709"
A679RC,2026Q3,"1,779,695"
B985RC,2026Q3,"839,294"
Y034RC,1947Q1,"1,709"
Y034RC,2026Q3,"940,401"
"""


def test_national_accounts_file() -> None:
    frame = macro.validate(agencies.parse_bea(NIPA.encode()), macro.SOURCES["bea"].columns)
    assert list(frame["date"]) == [date(1947, 1, 1), date(2026, 7, 1)]
    assert frame["nonres"].tolist() == [24818.0, 4961357.0]
    assert math.isnan(frame["software"].iloc[0])
    # The combined line must stay the sum of the two: the rest of investment is measured from it.
    with pytest.raises(MacroError, match="A679RC"):
        agencies.parse_bea(NIPA.replace("1,779,695", "940,401").encode())
    with pytest.raises(MacroError, match="B985RC"):
        agencies.parse_bea(NIPA.replace("B985RC", "B986RC").encode())
    # One line missing for a quarter must not pass as a difference that cannot be checked.
    for lost in ('A679RC,2026Q3,"1,779,695"', 'Y034RC,2026Q3,"940,401"', 'A191RC,2026Q3,"33,067,806"',
                 'B985RC,2026Q3,"839,294"'):
        text = NIPA.replace(lost + "\n", 'B985RC,2026Q2,"1"\n' if lost.startswith("B985") else "")
        with pytest.raises(MacroError, match="missing for quarters"):
            agencies.parse_bea(text.encode())


def test_links_lead_to_the_newest_edition(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = {
        agencies.CPB_PAGE: SimpleNamespace(
            url="https://www.cpb.nl/en/world-trade-monitor/october-2026",
            text='<a href="/files/cpb-data-world-trade-monitor.csv"> <a href="/files/cpb-world-trade-monitor-october-2026.xlsx">'),
        "https://www.cpb.nl/files/cpb-world-trade-monitor-october-2026.xlsx": SimpleNamespace(content=_wtm()),
        agencies.SLOOS_PAGE: SimpleNamespace(
            text='<a href="/data/sloos/sloos-202610.htm"> <a href="/data/sloos/sloos-202611.htm"> <a href="/data/sloos/sloos-202607.htm">'),
        "https://www.federalreserve.gov/data/sloos/sloos-202610-chart-data.htm": SimpleNamespace(text=_sloos()),
        agencies.BEA_URL: SimpleNamespace(content=NIPA.encode()),
    }
    monkeypatch.setattr(agencies, "http_get", lambda url: pages.pop(url))
    for source in agencies.SOURCES:
        (series,) = macro.SOURCES[source].series
        url, frame = macro.SOURCES[source].fetch(series)
        assert url.startswith("https://") and len(frame) == 2
        assert source not in macro.DAILY
    assert not pages
