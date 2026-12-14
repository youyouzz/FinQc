"""F1 change family: definitions, point-in-time use, truncated-history invariance, old factors kept.

Plan: `docs/factor-loop/families/F1-基本面变化.md`.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
import pytest

from finqc.features.fundamentals import (
    CHANGE_FACTORS,
    FACTORS,
    ITEMS,
    FundamentalTable,
    factors,
    with_changes,
    with_growth,
)
from finqc.features.registry import FEATURES
from finqc.models.combine import (
    F1_ONLY,
    MODELS,
    US_COMBINED,
    US_COMBINED_F1,
    US_PRICE,
    rank_scores,
)
from finqc.research.overfit import deflated
from finqc.research.stats import deflated_sharpe
from finqc.strategies.multifactor import factor_values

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
# Twelve consecutive quarters; the last ends on a 52/53-week date (5 days before quarter end).
ENDS = [
    *pd.date_range("2019-03-31", periods=11, freq="QE").strftime("%Y-%m-%d"),
    "2021-12-25",
]
LAG = timedelta(days=40)
NI = [10.0, 11.0, 12.0, 14.0, 13.0, 15.0, 18.0, 17.0, 20.0, 22.0, 21.0, 25.0]
TA = [
    400.0,
    410.0,
    420.0,
    430.0,
    440.0,
    450.0,
    460.0,
    470.0,
    480.0,
    490.0,
    500.0,
    520.0,
]
REV = [
    200.0,
    205.0,
    210.0,
    220.0,
    230.0,
    235.0,
    240.0,
    250.0,
    260.0,
    270.0,
    280.0,
    300.0,
]
GP = [80.0, 81.0, 85.0, 90.0, 92.0, 95.0, 97.0, 100.0, 105.0, 110.0, 115.0, 126.0]


def statements(rows: list[dict[str, Any]]) -> pd.DataFrame:
    frame = pd.DataFrame([{**ITEM_DEFAULTS, "currency": "USD", **r} for r in rows])
    for column in ("period_end", "available_date"):
        frame[column] = pd.to_datetime(frame[column])
    return frame


def company(instrument: str = "A", **overrides: dict[int, Any]) -> list[dict[str, Any]]:
    """Twelve quarterly statements; `overrides` maps a column to {quarter index: value}."""
    rows = []
    for k, end in enumerate(ENDS):
        row: dict[str, Any] = {
            "instrument_id": instrument,
            "period_end": end,
            "available_date": str((pd.Timestamp(end) + LAG).date()),
            "net_income": NI[k],
            "total_assets": TA[k],
            "revenue": REV[k],
            "gross_profit": GP[k],
        }
        for column, values in overrides.items():
            if k in values:
                row[column] = values[k]
        rows.append(row)
    return rows


def changes_of(frame: pd.DataFrame, instrument: str = "A") -> pd.DataFrame:
    out = with_changes(frame)
    return out[out["instrument_id"] == instrument].set_index("period_end")


def last(frame: pd.DataFrame, instrument: str = "A") -> pd.Series:
    row = changes_of(frame, instrument).loc[pd.Timestamp(ENDS[-1])]
    assert isinstance(row, pd.Series)
    return row


def expected_sue(ni: list[float], k: int, missing: tuple[int, ...] = ()) -> float:
    def value(i: int) -> float:
        return np.nan if i < 0 or i in missing else ni[i]

    diffs = [value(k - j) - value(k - j - 1) for j in range(9)]
    history = pd.Series(diffs[1:]).dropna()
    if len(history) < 6 or np.isnan(diffs[0]) or history.std() == 0:
        return np.nan
    return float(diffs[0] / history.std(ddof=1))


# --- definitions ---------------------------------------------------------------------------------


def test_change_examples() -> None:
    row = last(statements(company()))
    roa = [n / a for n, a in zip(NI, TA, strict=True)]
    assert row["roa_change"] == pytest.approx(roa[11] - roa[7])
    assert row["gm_change"] == pytest.approx(GP[11] / REV[11] - GP[7] / REV[7])
    assert row["gp_change"] == pytest.approx(GP[11] / TA[11] - GP[7] / TA[7])
    assert row["roa_accel"] == pytest.approx((roa[11] - roa[7]) - (roa[7] - roa[3]))
    assert row["earnings_accel"] == pytest.approx(
        (NI[11] - 2 * NI[10] + NI[9]) / TA[11]
    )
    assert row["sue"] == pytest.approx(expected_sue(NI, 11))


def test_sue_needs_six_earlier_differences() -> None:
    changes = changes_of(statements(company()))
    sue = changes["sue"].to_numpy()
    for k in range(12):
        # Quarter k has k - 1 earlier seasonal differences (quarter 0 has no predecessor).
        assert sue[k] == pytest.approx(expected_sue(NI, k), nan_ok=True), k
    assert np.isfinite(sue[7]) and np.isnan(sue[6])  # Six differences vs five.
    roa = changes["roa_change"].to_numpy()
    assert np.isnan(roa[3]) and np.isfinite(
        roa[4]
    )  # No statement a year before quarter 3.
    accel = changes["roa_accel"].to_numpy()
    assert np.isnan(accel[7])  # No statement two years before quarter 7.
    assert accel[8] == pytest.approx(
        (NI[8] / TA[8] - NI[4] / TA[4]) - (NI[4] / TA[4] - NI[0] / TA[0])
    )


def test_missing_and_invalid_denominators() -> None:
    cases: dict[str, dict[str, dict[int, Any]]] = {
        "assets": {"total_assets": {11: -5.0}},
        "revenue": {"revenue": {7: -1.0}},
        "zero_income": {"net_income": {7: 0.0}},
        "gp_equals_revenue": {"gross_profit": {7: REV[7]}},
        "zero_gross": {"gross_profit": {11: 0.0}},
    }
    rows = [r for name, o in cases.items() for r in company(name, **o)]
    frame = statements(rows)
    assets = last(frame, "assets")
    assert np.isnan(assets["roa_change"]) and np.isnan(assets["gp_change"])
    assert np.isnan(assets["earnings_accel"]) and np.isfinite(assets["gm_change"])
    revenue = last(frame, "revenue")
    assert np.isnan(revenue["gm_change"]) and np.isfinite(revenue["gp_change"])
    zero = last(frame, "zero_income")
    assert np.isnan(zero["roa_change"]) and np.isnan(zero["roa_accel"])
    assert row_sue_matches(zero, missing=(7,))
    same = last(frame, "gp_equals_revenue")
    assert np.isnan(same["gm_change"]) and np.isnan(same["gp_change"])
    assert np.isfinite(same["roa_change"])
    gross = last(frame, "zero_gross")
    assert np.isnan(gross["gm_change"]) and np.isnan(gross["gp_change"])


def row_sue_matches(row: pd.Series, missing: tuple[int, ...]) -> bool:
    return bool(row["sue"] == pytest.approx(expected_sue(NI, 11, missing)))


def test_sue_is_missing_without_spread() -> None:
    flat = [10.0 + 2 * k for k in range(12)]  # Every seasonal difference is the same.
    row = last(statements(company(net_income=dict(enumerate(flat)))))
    assert np.isnan(row["sue"])


# --- point in time -------------------------------------------------------------------------------


def test_prior_statements_filed_later_are_not_used() -> None:
    late = pd.Timestamp("2022-06-01")  # After the last statement's available date.
    year = last(statements(company(available_date={7: late})))
    for name in ("roa_change", "gm_change", "gp_change", "roa_accel"):
        assert np.isnan(year[name]), name
    # Quarter 7 enters two seasonal differences; six of eight remain.
    assert year["sue"] == pytest.approx(expected_sue(NI, 11, missing=(7,)))
    assert year["earnings_accel"] == pytest.approx(
        (NI[11] - 2 * NI[10] + NI[9]) / TA[11]
    )

    two_years = last(statements(company(available_date={3: late})))
    assert np.isnan(two_years["roa_accel"])
    assert np.isfinite(two_years["roa_change"]) and np.isfinite(two_years["sue"])

    quarters = last(statements(company(available_date={5: late, 6: late, 7: late})))
    assert np.isnan(quarters["sue"])  # Four of eight differences left.


def test_a_nearer_prior_filed_later_does_not_displace_a_known_one() -> None:
    # A statement ending 2020-12-27 is nearer to a year before 2021-12-25 than 2020-12-31 is,
    # but it is filed after the current statement, so the known 2020-12-31 one is used.
    extra = {"instrument_id": "A", "period_end": "2020-12-27", "available_date": "2022-06-01",
             "net_income": 99.0, "total_assets": 1.0}  # fmt: skip
    row = last(statements([*company(), extra]))
    assert row["roa_change"] == pytest.approx(NI[11] / TA[11] - NI[7] / TA[7])


def test_table_switches_on_the_available_date() -> None:
    table = FundamentalTable(statements(company()))
    available = pd.Timestamp(ENDS[-1]) + LAG
    before = table.at((available - timedelta(days=1)).date(), ["A"]).loc["A"]
    on = table.at(available.date(), ["A"]).loc["A"]
    previous = changes_of(statements(company())).loc[pd.Timestamp(ENDS[10])]
    for name in CHANGE_FACTORS:
        assert before[name] == pytest.approx(previous[name], nan_ok=True), name
    assert on["roa_change"] == pytest.approx(NI[11] / TA[11] - NI[7] / TA[7])
    stale = table.at((pd.Timestamp(ENDS[-1]) + timedelta(days=457)).date(), ["A"])
    assert stale.isna().all().all()


def test_foreign_currency_statements_are_never_priors() -> None:
    frame = statements(company(currency={7: "EUR"}))
    row = FundamentalTable(frame).at(date(2022, 3, 1), ["A"]).loc["A"]
    assert np.isnan(row["roa_change"]) and np.isnan(row["gm_change"])
    assert np.isfinite(row["earnings_accel"])


def truncation_fixture() -> pd.DataFrame:
    rows = [
        *company("A"),
        *company("B", available_date={7: pd.Timestamp("2022-01-20")}, net_income={4: 0.0}),
        *company("C", total_assets={9: -1.0}, gross_profit={5: REV[5]}),
        # A statement for an old period filed late, after newer ones.
        {"instrument_id": "A", "period_end": "2018-12-31", "available_date": "2021-03-15",
         "net_income": 9.0},
    ]  # fmt: skip
    return statements(rows)


def test_statement_changes_are_invariant_to_truncated_history() -> None:
    full = truncation_fixture()
    computed = (
        with_changes(full).set_index(["instrument_id", "period_end"]).sort_index()
    )
    for cutoff in sorted(full["available_date"].unique()):
        known = full[full["available_date"] <= cutoff]
        part = (
            with_changes(known).set_index(["instrument_id", "period_end"]).sort_index()
        )
        pd.testing.assert_frame_equal(
            computed.loc[part.index, list(CHANGE_FACTORS)], part[list(CHANGE_FACTORS)]
        )


def test_table_is_causal_under_truncated_statements() -> None:
    full = truncation_fixture()
    table = FundamentalTable(full)
    days = {d.date() for d in full["available_date"]}
    days |= {d - timedelta(days=1) for d in days} | {
        date(2020, 8, 15),
        date(2021, 6, 1),
    }
    for when in sorted(days):
        known = full[full["available_date"] <= pd.Timestamp(when)]
        if known.empty:
            continue
        part = FundamentalTable(known)
        pd.testing.assert_frame_equal(
            table.at(when, ["A", "B", "C"]), part.at(when, ["A", "B", "C"])
        )


def test_a_late_old_statement_does_not_change_earlier_values() -> None:
    base = statements(company())
    extra = statements(
        [{"instrument_id": "A", "period_end": "2020-11-15", "available_date": "2022-05-01",
          "net_income": 99.0, "total_assets": 1.0}]
    )  # fmt: skip
    with_extra = FundamentalTable(pd.concat([base, extra], ignore_index=True))
    plain = FundamentalTable(base)
    for when in (
        date(2020, 12, 1),
        date(2021, 11, 15),
        date(2022, 2, 3),
        date(2022, 4, 30),
    ):
        pd.testing.assert_frame_equal(plain.at(when, ["A"]), with_extra.at(when, ["A"]))


# --- old factors and models unchanged --------------------------------------------------------------


def test_change_columns_leave_existing_columns_alone() -> None:
    frame = with_growth(truncation_fixture())
    out = with_changes(frame)
    expected = frame.reset_index(drop=True)
    for column in ("period_end", "available_date"):
        expected[column] = expected[column].astype("datetime64[ns]")
    pd.testing.assert_frame_equal(out[list(frame.columns)], expected)


def test_old_factor_values_do_not_depend_on_change_columns() -> None:
    items = pd.DataFrame(
        [ITEM_DEFAULTS, {**ITEM_DEFAULTS, "book_equity": -5.0}], index=["A", "B"]
    )
    items = items.assign(asset_growth=[0.1, np.nan], share_growth=[-0.02, 0.0])
    caps = {"A": 1000.0, "B": 1000.0}
    plain = factors(items, caps)
    rich = factors(items.assign(**{name: 0.5 for name in CHANGE_FACTORS}), caps)
    old = [f for f in FACTORS if f not in CHANGE_FACTORS]
    pd.testing.assert_frame_equal(plain[old], rich[old])
    assert plain[list(CHANGE_FACTORS)].isna().all().all()
    assert (rich[list(CHANGE_FACTORS)] == 0.5).all().all()
    assert list(plain.columns) == list(FACTORS) and set(ITEMS) <= set(ITEM_DEFAULTS)


def test_change_factors_are_registered() -> None:
    for name in CHANGE_FACTORS:
        spec = FEATURES[f"{name}@1"]
        assert spec.scope == "fundamental" and "session" not in spec.description
    assert (
        FEATURES["roe@1"].description == "roe from TTM statements known at the session"
    )


def test_existing_models_are_unchanged() -> None:
    assert MODELS["price"] is US_PRICE and MODELS["combined"] is US_COMBINED
    assert US_COMBINED.version == "us_combined@1" and US_COMBINED.min_coverage == 0.6
    weights = {c.factor: (c.weight, c.direction) for c in US_COMBINED.components}
    assert len(weights) == 15 and sum(w for w, _ in weights.values()) == pytest.approx(
        5.0
    )
    assert weights["reversal"] == (0.0, -1) and weights["roe"] == (
        pytest.approx(1 / 3),
        1,
    )
    # The F1 model keeps every us_combined@1 component as is and adds one family of weight 1.
    assert (
        US_COMBINED_F1.components[: len(US_COMBINED.components)]
        == US_COMBINED.components
    )
    added = {c.factor: c.weight for c in US_COMBINED_F1.components[15:]}
    assert added == pytest.approx(
        {
            "roa_change": 1 / 3,
            "gm_change": 1 / 3,
            "sue": 1 / 3,
            "roa_accel": 0,
            "earnings_accel": 0,
        }
    )
    assert US_COMBINED_F1.min_coverage == 0.6
    assert {"f1_ic", "combined_f1", "f1_only"} <= set(MODELS)


def test_f1_only_needs_two_of_three_factors() -> None:
    values = pd.DataFrame(
        {
            "roa_change": [0.1, 0.2, np.nan],
            "gm_change": [0.0, np.nan, np.nan],
            "sue": [1.0, 2.0, 3.0],
        },
        index=list("ABC"),
    )
    assert list(rank_scores(values, F1_ONLY).index) == ["A", "B"]


def test_a_model_without_price_factors_gets_values() -> None:
    window: list[float | None] = [100.0] * 253
    closes = {"A": window, "B": window, "C": [*window[:-1], None]}
    fundamental = pd.DataFrame(
        {
            "roa_change": [0.1, 0.2, 0.3],
            "gm_change": [0.0, 0.1, 0.2],
            "sue": [1.0, 2.0, 3.0],
        },
        index=list("ABC"),
    )
    values = factor_values(closes, F1_ONLY.factors, fundamental)
    pd.testing.assert_frame_equal(
        values, fundamental.loc[["A", "B"]]
    )  # C has no close today.
    mixed = factor_values(closes, ("momentum", "sue"), fundamental)
    assert list(mixed.index) == ["A", "B"] and mixed["sue"].tolist() == [1.0, 2.0]


# --- overfit --n-trials ------------------------------------------------------------------------


def test_deflated_sharpe_pays_for_more_trials() -> None:
    rng = np.random.default_rng(7)
    returns = rng.normal(0.0006, 0.01, 2500)
    sharpes = [0.03, 0.05, 0.04, 0.06]
    same = deflated(returns, sharpes, len(sharpes))
    assert same == pytest.approx(deflated_sharpe(returns, sharpes))
    more, threshold = deflated(returns, sharpes, 22)
    assert more < same[0] and threshold > same[1]
