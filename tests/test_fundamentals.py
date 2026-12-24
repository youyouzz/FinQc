"""Fundamentals: download storage, point-in-time reader, as-of table, factors, combination."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from finqc.features import pit
from finqc.features.fundamentals import FundamentalTable, factors, with_growth
from finqc.ingest import fundamentals as ingest
from finqc.models.combine import Component, Composite, rank_scores
from finqc.strategies.multifactor import (
    MultiFactorParams,
    factor_values,
    multifactor_weights,
)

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


def statements(rows: list[dict[str, Any]]) -> pd.DataFrame:
    frame = pd.DataFrame([{**ITEM_DEFAULTS, "currency": "USD", **r} for r in rows])
    for column in ("period_end", "available_date"):
        frame[column] = pd.to_datetime(frame[column])
    return frame


QUARTERS = statements(
    [
        {"instrument_id": "A", "period_end": "2023-03-31", "available_date": "2023-05-02",
         "total_assets": 300.0, "shares": 10.0},
        {"instrument_id": "A", "period_end": "2023-06-30", "available_date": "2023-08-02",
         "total_assets": 320.0},
        {"instrument_id": "A", "period_end": "2023-09-30", "available_date": "2023-11-02"},
        {"instrument_id": "A", "period_end": "2023-12-31", "available_date": "2024-02-15"},
        {"instrument_id": "A", "period_end": "2024-03-31", "available_date": "2024-05-02",
         "total_assets": 360.0, "shares": 9.5},
        {"instrument_id": "B", "period_end": "2023-12-31", "available_date": "2024-03-01",
         "currency": "EUR"},
        {"instrument_id": "C", "period_end": "2023-12-31", "available_date": "2024-03-01",
         "currency": None, "gross_profit": 0.0, "total_debt": 0.0},
    ]
)  # fmt: skip


# --- as-of table -------------------------------------------------------------------------------


def test_growth_compares_with_the_period_a_year_earlier() -> None:
    grown = with_growth(QUARTERS).set_index("period_end")
    assert grown.loc["2024-03-31", "asset_growth"] == pytest.approx(360 / 300 - 1)
    assert grown.loc["2024-03-31", "share_growth"] == pytest.approx(9.5 / 10 - 1)
    assert np.isnan(grown.loc["2023-12-31", "asset_growth"].iloc[0])  # No 2022 period.


def test_growth_ignores_a_prior_period_filed_later() -> None:
    late = QUARTERS.copy()
    late.loc[0, "available_date"] = pd.Timestamp(
        "2024-06-01"
    )  # Filed after the 2024 Q1 one.
    grown = with_growth(late).set_index("period_end")
    assert np.isnan(grown.loc["2024-03-31", "asset_growth"])


def test_table_shows_a_statement_from_its_available_date() -> None:
    table = FundamentalTable(QUARTERS)
    before = table.at(date(2024, 2, 14), ["A", "B", "Z"])
    after = table.at(date(2024, 2, 15), ["A"])
    assert before.loc["A", "total_assets"] == 400.0  # The 2023 Q3 statement.
    assert after.loc["A", "total_assets"] == 400.0 and np.isnan(
        after.loc["A", "asset_growth"]
    )
    assert table.at(date(2024, 5, 2), ["A"]).loc["A", "total_assets"] == 360.0
    assert before.loc[["B", "Z"]].isna().all().all()  # B reports in EUR; Z is unknown.
    bank = table.at(date(2024, 3, 1), ["C"]).loc["C"]  # No currency: read as USD.
    assert np.isnan(bank["gross_profit"]) and bank["total_debt"] == 0.0
    stale = table.at(date(2025, 8, 1), ["A"])  # 488 days after the last period end.
    assert stale.isna().all().all()


def test_table_is_causal_under_truncated_statements() -> None:
    full = FundamentalTable(QUARTERS)
    for when in (date(2023, 8, 2), date(2024, 2, 20), date(2024, 5, 10)):
        known = QUARTERS[QUARTERS["available_date"] <= pd.Timestamp(when)]
        part = FundamentalTable(known)
        pd.testing.assert_frame_equal(full.at(when, ["A"]), part.at(when, ["A"]))


def test_a_late_old_statement_does_not_change_earlier_values() -> None:
    late = statements(
        [{"instrument_id": "A", "period_end": "2023-04-15", "available_date": "2024-06-03",
          "total_assets": 1.0, "shares": 1.0}]
    )  # fmt: skip
    plain = FundamentalTable(QUARTERS)
    extra = FundamentalTable(pd.concat([QUARTERS, late], ignore_index=True))
    for when in (date(2023, 5, 2), date(2024, 5, 2), date(2024, 6, 2)):
        pd.testing.assert_frame_equal(plain.at(when, ["A"]), extra.at(when, ["A"]))
    assert extra.at(date(2024, 6, 3), ["A"]).loc["A", "total_assets"] == 1.0


def test_foreign_currency_statements_are_never_priors() -> None:
    known = FundamentalTable(QUARTERS).at(date(2024, 5, 2), ["A"]).loc["A"]
    assert known["asset_growth"] == pytest.approx(360 / 300 - 1)
    foreign = QUARTERS.copy()
    foreign.loc[0, "currency"] = "EUR"  # The statement a year before 2024 Q1.
    row = FundamentalTable(foreign).at(date(2024, 5, 2), ["A"]).loc["A"]
    assert row["total_assets"] == 360.0 and np.isnan(row["asset_growth"])


# --- factors -----------------------------------------------------------------------------------


def test_factor_examples() -> None:
    items = pd.DataFrame(
        [ITEM_DEFAULTS, {**ITEM_DEFAULTS, "book_equity": -5.0, "cash": 2000.0}],
        index=["A", "B"],
    ).assign(asset_growth=[0.1, np.nan], share_growth=[-0.02, 0.0])
    out = factors(items, {"A": 1000.0, "B": 1000.0})
    a = out.loc["A"]
    assert a["book_to_price"] == pytest.approx(0.1)
    assert a["earnings_yield"] == pytest.approx(0.01)
    assert a["sales_to_price"] == pytest.approx(0.2)
    assert a["cash_flow_yield"] == pytest.approx(0.012)
    assert a["ebit_to_ev"] == pytest.approx(15 / (1000 + 50 - 20))
    assert a["gross_profitability"] == pytest.approx(0.2)
    assert a["roe"] == pytest.approx(0.1)
    assert a["accruals"] == pytest.approx((10 - 12) / 400)
    assert a["asset_growth"] == pytest.approx(0.1)
    b = out.loc["B"]  # Negative book equity and enterprise value: no ratio.
    assert (
        np.isnan(b["book_to_price"])
        and np.isnan(b["roe"])
        and np.isnan(b["ebit_to_ev"])
    )
    assert factors(items, {"A": None, "B": 1000.0}).loc["A"].iloc[:5].isna().all()


# --- combination ---------------------------------------------------------------------------------


def test_partial_coverage_averages_over_available_factors() -> None:
    model = Composite(
        "t@1",
        (Component("book_to_price", 1), Component("roe", 1), Component("momentum", 2)),
        min_coverage=0.5,
    )
    values = pd.DataFrame(
        {
            "book_to_price": [0.1, 0.2, np.nan, np.nan],
            "roe": [0.3, 0.1, 0.2, np.nan],
            "momentum": [0.1, 0.2, 0.3, np.nan],
        },
        index=list("ABCD"),
    )
    scores = rank_scores(values, model)
    assert list(scores.index) == [
        "A",
        "B",
        "C",
    ]  # D has nothing; C has 3/4 of the weight.
    # C: roe ranks 2/3, momentum ranks 1 -> (1 * (2/3 - .5) + 2 * .5) / 3.
    assert scores["C"] == pytest.approx((2 / 3 - 0.5 + 1) / 3)


def test_fundamental_scores_need_a_close_today() -> None:
    model = Composite("t@1", (Component("book_to_price"), Component("momentum")), 0.5)
    params = MultiFactorParams(
        universe_size=3, holdings=2, model=model, invested=Decimal(1)
    )
    window: list[float | None] = [100.0] * 253
    closes: dict[str, list[float | None]] = {
        "A": window,
        "B": [*window[:-1], None],
        "C": window,
    }
    fundamental = pd.DataFrame({"book_to_price": [0.1, 0.9, 0.5]}, index=list("ABC"))
    assert set(multifactor_weights(closes, params, fundamental)) == {"A", "C"}
    with pytest.raises(ValueError):
        multifactor_weights(closes, params)


def test_a_model_without_price_factors_gets_values() -> None:
    window: list[float | None] = [100.0] * 253
    closes = {"A": window, "B": window, "C": [*window[:-1], None]}
    fundamental = pd.DataFrame(
        {"roe": [0.1, 0.2, 0.3], "accruals": [1.0, 2.0, 3.0]}, index=list("ABC")
    )
    values = factor_values(closes, ("roe", "accruals"), fundamental)
    # C has no close today.
    pd.testing.assert_frame_equal(values, fundamental.loc[["A", "B"]])
    mixed = factor_values(closes, ("momentum", "accruals"), fundamental)
    assert list(mixed.index) == ["A", "B"] and mixed["accruals"].tolist() == [1.0, 2.0]


# --- download and reader -----------------------------------------------------------------------


class FakeClient:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls: list[list[str]] = []

    def query(
        self, operation: str, *, params: dict, fields: tuple[str, ...]
    ) -> pa.Table:
        ids = params["filters"][0]["value"]
        self.calls.append(ids)
        rows = [r for r in self.rows if r["id"] in ids]
        return pa.table({f: [r.get(f) for r in rows] for f in fields})


def raw(sid: str, end: str, available: str, assets: float) -> dict[str, Any]:
    return {"id": sid, "symbol": sid, "date": end, "fiscalYear": end[:4], "period": "TTM",
            "reportedCurrency": "USD", "filingDate": available, "availableDate": available,
            "totalAssets": assets, "totalStockholdersEquity": 50.0}  # fmt: skip


def setup_market(root: Path) -> None:
    clean = root / "market" / "us" / "clean"
    clean.mkdir(parents=True)
    pq.write_table(
        pa.table({
            "instrument_id": ["S1", "S2", "F1"],
            "source_id": ["S1", "SRC2", "F1"],
            "security_type": ["Common Stock", "Common Stock", "ETF"],
        }),
        clean / "instruments.parquet",
    )  # fmt: skip


def test_download_stores_a_vintage_only_when_content_changes(tmp_path: Path) -> None:
    setup_market(tmp_path)
    rows = [
        raw("S1", "2024-03-31", "2024-05-02", 10.0),
        raw("SRC2", "2024-03-31", "", 20.0),
    ]
    client = FakeClient(rows)
    first = ingest.run("us", "ttm", tmp_path, client)
    assert first is not None and client.calls == [
        ["S1", "SRC2"]
    ]  # ETFs are not requested.
    stored = pd.read_parquet(first)
    assert list(stored["source_id"]) == [
        "S1"
    ]  # A row without an available date is dropped.
    assert (
        ingest.run("us", "ttm", tmp_path, client) is None
    )  # Unchanged: no new vintage.
    client.rows = [*rows, raw("S1", "2024-06-30", "2024-08-01", 11.0)]
    assert ingest.run("us", "ttm", tmp_path, client) is not None
    log = (first.parent / "fetch.jsonl").read_text().splitlines()
    assert len(log) == 3


def test_reader_maps_ids_and_picks_the_vintage(tmp_path: Path) -> None:
    setup_market(tmp_path)
    folder = tmp_path / "market" / "us" / "fundamentals" / "ttm"
    client = FakeClient([raw("SRC2", "2024-03-31", "2024-05-02", 20.0)])
    old = ingest.run("us", "ttm", tmp_path, client)
    assert old is not None
    new = folder / "29990101T000000Z.parquet"
    frame = pd.read_parquet(old).assign(total_assets=21.0)
    frame.to_parquet(new)
    latest = pit.fundamentals("us", root=tmp_path)
    assert (
        list(latest["instrument_id"]) == ["S2"]
        and latest["total_assets"].iloc[0] == 21.0
    )
    assert latest.attrs["vintage"] == new.name
    earlier = pit.fundamentals("us", root=tmp_path, vintage=datetime.now(UTC))
    assert earlier["total_assets"].iloc[0] == 20.0
    with pytest.raises(FileNotFoundError):
        pit.fundamentals("us", root=tmp_path, view="annual")
