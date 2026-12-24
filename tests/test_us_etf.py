import io
import zipfile
from datetime import UTC, datetime
from types import SimpleNamespace
from xml.sax.saxutils import escape

import numpy as np
import pandas as pd
import pytest

from finqc.ingest import us_etf
from finqc.ingest.macro import MacroError

END = datetime(2026, 12, 24, 12, tzinfo=UTC)
HEADER = ("Date", "NAV", "Shares Outstanding", "Total Net Assets")


def workbook(rows, ticker="SPY", header=HEADER) -> bytes:
    """A navhist workbook: newest day first, a blank row 3 and a disclaimer in column A."""
    lines = {1: ("Fund Name:", "Fund"), 2: ("Ticker Symbol:", ticker), 4: header}
    lines |= dict(enumerate(rows, start=5)) | {
        len(rows) + 7: ("Past performance is no guide.",)
    }
    cells = "".join(
        f'<row r="{n}">'
        + "".join(
            f'<c r="{column}{n}" t="{"str" if isinstance(value, str) else "n"}">'
            f"<v>{escape(str(value))}</v></c>"
            for column, value in zip("ABCD", line, strict=False)
            if value is not None
        )
        + "</row>"
        for n, line in lines.items()
    )
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{main}" xmlns:r="{office}"><sheets>'
            '<sheet name="navhist" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{main}"><sheetData>{cells}</sheetData></worksheet>',
        )
    return out.getvalue()


def days(*values, start="2026-12-01"):
    """Consistent (date, nav, shares, aum) rows from (nav, shares) pairs, newest first."""
    dates = pd.bdate_range(start, periods=len(values))
    return [
        (f"{day:%d-%b-%Y}", nav, shares, None if shares is None else nav * shares)
        for day, (nav, shares) in zip(dates, values, strict=True)
    ][::-1]


def splits(*values):
    return us_etf.parse_us(workbook(days(*values)), "SPY.US", END)["split"].tolist()[1:]


def test_table_is_read_in_date_order():
    table = us_etf.parse_us(workbook(days((100, 1e6), (101, 1.1e6))), "SPY.US", END)
    assert list(table.columns) == ["date", "shares", "nav", "aum", "split"]
    assert table["date"].tolist() == [
        pd.Timestamp("2026-12-01"),
        pd.Timestamp("2026-12-02"),
    ]
    assert table["shares"].tolist() == [1e6, 1.1e6]
    assert table["aum"].tolist() == [1e8, 101 * 1.1e6]
    assert np.isnan(table["split"][0]) and table["split"][1] == 1


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ((291.0, 325e6), (146.6, 650e6), 2),  # XLK 2025-12-05
        ((45.74, 39.2e6), (91.49, 19.6e6), 0.5),  # BIL 2017-11-30
        ((2.298, 21.6e6), (22.13, 2.165e6), 0.1),  # XES 2020-03-30
        ((23.64, 601e6), (19.29, 583e6), 1),  # XLF pays out XLRE: not a split
        ((42.5, 197e6), (33.92, 207e6), 1),  # XLE 2020-03-09: a crash
        ((100, 1e6), (100, 1.4e6), 1),  # a large creation
    ],
)
def test_split_needs_nav_and_shares_to_agree(before, after, expected):
    assert splits(before, after) == [pytest.approx(expected)]


@pytest.mark.parametrize(
    "after",
    [
        (50, 1e6),  # NAV halves alone: shares restated or late
        (100, 2e6),  # shares double alone: NAV restated, or a huge creation
        (80, 1.25e6),  # 5-for-4
        (50, 3e6),  # a split plus something else
    ],
)
def test_unexplained_jump_has_no_split(after):
    assert np.isnan(splits((100, 1e6), after)).all()


def test_restated_history_keeps_ratio_one():
    assert splits((50, 2e6), (50.5, 2.01e6), (51, 2.02e6)) == [1, 1]


def test_inconsistent_row_preserved_for_window_validation():
    rows = days((100, 1e6), (100, 1e6), (100, 1e6), (100, 1e6))
    rows[2] = (
        *rows[2][:2],
        0.7e6,
        rows[2][3],
    )  # 2014-10-07: a share count from another day
    table = us_etf.parse_us(workbook(rows), "SPY.US", END)
    assert table.loc[1, "shares"] == 0.7e6
    assert table.loc[1, "aum"] == 1e8


def test_missing_or_zero_shares_keep_nav_only():
    table = us_etf.parse_us(
        workbook(days((100, None), (100, 0), (100, 1e6))), "SPY.US", END
    )
    assert table["nav"].tolist() == [100, 100, 100]
    assert table["shares"].isna().tolist() == [True, True, False]
    assert table["split"].isna().all()


def test_end_keeps_closed_days_only():
    content = workbook(days((100, 1e6), (101, 1e6)))
    for hour, kept in ((20, 1), (21, 2)):  # 16:00 in New York is 21:00 UTC in December
        end = datetime(2026, 12, 2, hour, 0, tzinfo=UTC)
        assert len(us_etf.parse_us(content, "SPY.US", end)) == kept
    with pytest.raises(ValueError, match="timezone"):
        us_etf.parse_us(content, "SPY.US", datetime(2026, 12, 2))


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"<html>Access denied</html>", "not an xlsx"),
        (workbook(days((1, 1)), ticker="XLK"), "is for 'XLK'"),
        (
            workbook(days((1, 1)), header=("Date", "NAV", "Shares", "Assets")),
            "columns changed",
        ),
        (workbook([]), "empty"),
        (workbook(days((1, 1)) * 2), "repeated"),
        (workbook([(None, 1, 1, 1)]), "missing"),
    ],
)
def test_unexpected_file_is_refused(content, message):
    with pytest.raises(MacroError, match=message):
        us_etf.parse_us(content, "SPY.US", END)


def test_fetch_uses_the_issuer_file_without_a_browser_disguise(monkeypatch):
    calls = []

    def get(url, browser):
        calls.append((url, browser))
        return SimpleNamespace(content=workbook(days((100, 1e6)), ticker="GLD®"))

    monkeypatch.setattr("finqc.ingest.macro.http_get", get)
    assert len(us_etf.fetch_us("GLD.US", END)) == 1
    assert calls == [(f"{us_etf.BASE}/navhist-us-en-gld.xlsx", False)]
    for symbol in ("SPY", "spy.US", "../x.US"):
        with pytest.raises(ValueError, match="SPY.US"):
            us_etf.url(symbol)
