"""Availability rule `conservative@1`: estimated filing dates pushed to period end + 120 days.

Covers the rule itself, the unchanged default (`vendor`), priors that follow the moved dates, a
newer period known before an older one, and truncated-history invariance.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from finqc.features import pit
from finqc.features.fundamentals import FundamentalTable, with_changes, with_growth

ITEM_DEFAULTS = {
    "book_equity": 100.0,
    "net_income": 10.0,
    "revenue": 200.0,
    "gross_profit": 80.0,
    "ebit": 15.0,
    "operating_cash_flow": 12.0,
    "total_assets": 400.0,
    "total_debt": 50.0,
    "cash": 20.0,
    "shares": 10.0,
}
DAY = pd.Timedelta(days=1)


def vendor_rows(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Statements dated the vendor's way: filing + 1 when filed after the period end, else +91."""
    frame = pd.DataFrame([{**ITEM_DEFAULTS, "currency": "USD", **r} for r in rows])
    frame["period_end"] = pd.to_datetime(frame["period_end"])
    frame["filing_date"] = pd.to_datetime(frame["filing_date"])
    real = frame["filing_date"] > frame["period_end"]
    estimate = frame["period_end"] + pd.Timedelta(days=91)
    frame["available_date"] = (frame["filing_date"] + DAY).where(real, estimate)
    if "vendor_date" in frame:  # A researched vendor date overrides the +91 estimate.
        override = pd.to_datetime(frame.pop("vendor_date"))
        frame["available_date"] = override.where(
            override.notna(), frame["available_date"]
        )
    return frame


def conservative(frame: pd.DataFrame) -> pd.DataFrame:
    out = pit.apply_availability(frame, pit.CONSERVATIVE)
    out.attrs["availability"] = pit.CONSERVATIVE
    return out


# --- the rule ----------------------------------------------------------------------------------


def test_estimated_dates_move_to_period_end_plus_120_and_real_ones_stay() -> None:
    frame = vendor_rows(
        [
            {"instrument_id": "A", "period_end": "2015-03-31", "filing_date": None},
            {"instrument_id": "A", "period_end": "2015-06-30", "filing_date": "2015-06-30"},
            {"instrument_id": "A", "period_end": "2015-09-30", "filing_date": "2015-09-01"},
            {"instrument_id": "A", "period_end": "2015-12-31", "filing_date": "2016-02-20"},
            {"instrument_id": "A", "period_end": "2016-03-31", "filing_date": "2016-09-15"},
            {"instrument_id": "B", "period_end": "2015-12-31", "filing_date": None,
             "vendor_date": "2016-06-01"},
        ]
    )  # fmt: skip
    out = conservative(frame)
    keys = out["period_end"].astype(str) + out["instrument_id"]
    got = dict(zip(keys, out["available_date"].astype(str)))
    assert got["2015-03-31A"] == "2015-07-29"  # Missing: 2015-03-31 + 120.
    assert got["2015-06-30A"] == "2015-10-28"  # Filed "on" the period end.
    assert got["2015-09-30A"] == "2016-01-28"  # Filed before it: impossible.
    assert got["2015-12-31A"] == "2016-02-21"  # Real filing: unchanged.
    assert got["2016-03-31A"] == "2016-09-16"  # Real late filing: unchanged.
    assert got["2015-12-31B"] == "2016-06-01"  # Vendor later than +120: kept.
    assert (out["available_date"] >= out["vendor_available_date"]).all()  # Only delays.
    pd.testing.assert_series_equal(
        out["vendor_available_date"], frame["available_date"], check_names=False
    )
    estimated = list(pit.estimated_availability(frame))
    assert estimated == [True, True, True, False, False, True]


def test_vendor_rule_returns_the_frame_untouched_and_unknown_rules_fail() -> None:
    frame = vendor_rows(
        [{"instrument_id": "A", "period_end": "2015-03-31", "filing_date": None}]
    )
    assert pit.apply_availability(frame, pit.VENDOR) is frame
    with pytest.raises(ValueError):
        pit.apply_availability(frame, "conservative@2")


# --- reader: default unchanged, rule recorded ----------------------------------------------------


def write_vintage(root: Path, frame: pd.DataFrame) -> None:
    clean = root / "market" / "us" / "clean"
    clean.mkdir(parents=True)
    pq.write_table(
        pa.table({"instrument_id": ["A", "B"], "source_id": ["SA", "SB"]}),
        clean / "instruments.parquet",
    )
    folder = root / "market" / "us" / "fundamentals" / "ttm"
    folder.mkdir(parents=True)
    stored = frame.rename(columns={"instrument_id": "source_id"})
    stored["source_id"] = "S" + stored["source_id"]
    for column in (
        "period_end",
        "filing_date",
        "available_date",
    ):  # date32, as ingest writes.
        stored[column] = stored[column].dt.date
    stored.to_parquet(folder / "20260101T000000Z.parquet")


READER_ROWS = [
    {"instrument_id": "A", "period_end": "2015-03-31", "filing_date": None},
    {"instrument_id": "A", "period_end": "2015-06-30", "filing_date": "2015-07-20"},
    {"instrument_id": "B", "period_end": "2015-06-30", "filing_date": "2015-06-30"},
    {"instrument_id": "B", "period_end": "2015-09-30", "filing_date": "2015-11-01"},
]


def test_reader_default_is_the_vendor_dates_and_the_rule_is_recorded(
    tmp_path: Path,
) -> None:
    write_vintage(tmp_path, vendor_rows(READER_ROWS))
    default = pit.fundamentals("us", root=tmp_path)
    explicit = pit.fundamentals("us", root=tmp_path, availability="vendor")
    pd.testing.assert_frame_equal(default, explicit)
    assert default.attrs == {
        "vintage": "20260101T000000Z.parquet",
        "availability": "vendor",
    }
    assert "vendor_available_date" not in default
    moved = pit.fundamentals("us", root=tmp_path, availability="conservative@1")
    assert moved.attrs["availability"] == "conservative@1"
    assert list(moved.columns) == [*default.columns, "vendor_available_date"]
    # Same statements; only the estimated ones are later, and the order follows the new dates.
    key = ["instrument_id", "period_end"]
    a = default.set_index(key).sort_index()
    b = moved.set_index(key).sort_index()
    assert (b["vendor_available_date"] == a["available_date"]).all()
    shift = (b["available_date"] - a["available_date"]).dt.days
    assert shift.to_dict() == {
        ("A", pd.Timestamp("2015-03-31")): 29,
        ("A", pd.Timestamp("2015-06-30")): 0,
        ("B", pd.Timestamp("2015-06-30")): 29,
        ("B", pd.Timestamp("2015-09-30")): 0,
    }
    # A's Q2 (real filing, 2015-07-21) is now available before its Q1 (2015-07-29).
    assert list(moved.loc[moved["instrument_id"] == "A", "period_end"].astype(str)) == [
        "2015-06-30",
        "2015-03-31",
    ]
    with pytest.raises(ValueError):
        pit.fundamentals("us", root=tmp_path, availability="late")
    assert FundamentalTable(default).availability == "vendor"
    table = FundamentalTable(moved)
    assert table.availability == "conservative@1" and table.newest_period


# --- a newer period known before an older one ----------------------------------------------------


ORDERING = [
    {"instrument_id": "A", "period_end": "2014-12-31", "filing_date": "2015-02-20",
     "total_assets": 300.0},
    # Q1 has no filing date: vendor 2015-06-30, conservative 2015-07-29.
    {"instrument_id": "A", "period_end": "2015-03-31", "filing_date": None,
     "total_assets": 310.0},
    # Q2 filed quickly: available 2015-07-21, before Q1 under the conservative rule.
    {"instrument_id": "A", "period_end": "2015-06-30", "filing_date": "2015-07-20",
     "total_assets": 320.0},
    {"instrument_id": "A", "period_end": "2015-09-30", "filing_date": "2015-10-25",
     "total_assets": 330.0},
]  # fmt: skip


def test_a_session_never_steps_back_to_an_older_period() -> None:
    frame = conservative(vendor_rows(ORDERING))
    table = FundamentalTable(frame)
    assets = {
        when: table.at(when, ["A"]).loc["A", "total_assets"]
        for when in (
            date(2015, 6, 30),  # Vendor shows Q1 here; conservative still Q4.
            date(2015, 7, 21),  # Q2 known.
            date(2015, 7, 29),  # Q1 becomes known, but Q2 is newer: stay on Q2.
            date(2015, 8, 15),
            date(2015, 10, 26),
        )
    }
    assert list(assets.values()) == [300.0, 320.0, 320.0, 320.0, 330.0]
    # The old reading (latest available date) would step back to Q1 from 2015-07-29.
    old = FundamentalTable(frame, newest_period=False)
    assert old.at(date(2015, 7, 29), ["A"]).loc["A", "total_assets"] == 310.0


def test_default_table_keeps_the_latest_available_reading() -> None:
    """Vendor data with a late old filing: the default table is unchanged (steps back)."""
    rows = [
        {"instrument_id": "A", "period_end": "2015-03-31", "filing_date": "2015-09-01",
         "total_assets": 310.0},
        {"instrument_id": "A", "period_end": "2015-06-30", "filing_date": "2015-08-01",
         "total_assets": 320.0},
    ]  # fmt: skip
    frame = vendor_rows(rows)
    frame.attrs["availability"] = "vendor"
    default = FundamentalTable(frame)
    assert not default.newest_period
    assert default.at(date(2015, 9, 2), ["A"]).loc["A", "total_assets"] == 310.0
    newest = FundamentalTable(frame, newest_period=True)
    assert newest.at(date(2015, 9, 2), ["A"]).loc["A", "total_assets"] == 320.0
    # Without attrs (frames built by hand) the default is the old reading too.
    assert not FundamentalTable(vendor_rows(rows)).newest_period


def test_max_age_is_checked_on_the_period_shown() -> None:
    frame = conservative(vendor_rows(ORDERING))
    table = FundamentalTable(frame, max_age=100)
    # 2015-11-30: Q3 (2015-09-30) shown, 61 days old.
    assert table.at(date(2015, 11, 30), ["A"]).loc["A", "total_assets"] == 330.0
    assert table.at(date(2016, 1, 15), ["A"]).isna().all().all()  # Q3 now 107 days old.


# --- priors follow the moved dates --------------------------------------------------------------


def quarters(filings: dict[str, str | None]) -> list[dict[str, Any]]:
    """Twelve quarters of company A, filed 30 days after each period end unless overridden."""
    ends = pd.date_range("2013-03-31", periods=12, freq="QE")
    income = [10.0, 11.0, 12.0, 14.0, 13.0, 15.0, 18.0, 17.0, 20.0, 22.0, 21.0, 25.0]
    rows = []
    for k, end in enumerate(ends):
        key = end.strftime("%Y-%m-%d")
        filed = filings.get(key, (end + pd.Timedelta(days=30)).strftime("%Y-%m-%d"))
        rows.append(
            {"instrument_id": "A", "period_end": key, "filing_date": filed,
             "net_income": income[k], "total_assets": 400.0 + 10 * k, "shares": 10.0 + k}
        )  # fmt: skip
    return rows


def test_a_prior_quarter_pushed_past_the_current_filing_is_not_used() -> None:
    # 2015-03-31 has no filing date: vendor 2015-06-30, conservative 2015-07-29. The next
    # quarter (2015-06-30) is filed on 2015-07-15, so its prior quarter is unknown at filing.
    rows = quarters({"2015-03-31": None, "2015-06-30": "2015-07-15"})
    vendor = with_changes(with_growth(vendor_rows(rows))).set_index("period_end")
    moved = with_changes(with_growth(conservative(vendor_rows(rows)))).set_index(
        "period_end"
    )
    june = pd.Timestamp("2015-06-30")
    assert np.isfinite(vendor.loc[june, "earnings_accel"])
    assert np.isnan(moved.loc[june, "earnings_accel"])  # Needs the quarter before.
    # A year-earlier prior (2014-06-30, filed on time) is unaffected.
    assert moved.loc[june, "roa_change"] == pytest.approx(
        vendor.loc[june, "roa_change"]
    )
    assert moved.loc[june, "asset_growth"] == pytest.approx(490 / 450 - 1)


def test_conservative_table_is_causal_under_truncated_statements() -> None:
    rows = quarters(
        {"2013-12-31": None, "2014-06-30": "2014-06-30", "2015-03-31": None,
         "2015-06-30": "2015-07-15", "2015-09-30": "2016-03-01"}
    )  # fmt: skip
    rows += [
        {**r, "instrument_id": "B"} for r in ORDERING
    ]  # A second company with the ordering case.
    full = conservative(vendor_rows(rows))
    table = FundamentalTable(full)
    days = {d.date() for d in full["available_date"]}
    days |= {d - timedelta(days=1) for d in days} | {date(2015, 8, 1), date(2016, 6, 1)}
    for when in sorted(days):
        known = full[full["available_date"] <= pd.Timestamp(when)]
        if known.empty:
            continue
        part = FundamentalTable(known, newest_period=True)
        pd.testing.assert_frame_equal(
            table.at(when, ["A", "B"]), part.at(when, ["A", "B"])
        )
