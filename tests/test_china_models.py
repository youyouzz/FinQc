"""Offline, synthetic tests for the China macro pure models. No storage or real data."""

import math
import re
from datetime import date, datetime, timedelta

import pytest

from finqc.models import china_macro, cohort_factors, demography
from finqc.models.china_macro import (
    baselines,
    forward,
    fx_return,
    fx_stats,
    growth,
    year_ago,
)
from finqc.models.cohort_factors import FACTORS, SAMPLE, VINTAGE
from finqc.models.demography import analysis, project


def annual(**changes):
    values = {
        "population": 140489,
        "population_16_59": 85136,
        "population_60_plus": 32338,
        "population_65_plus": 22365,
        "births": 792,
        "birth_rate": 5.63,
    }
    return {"values": {**values, **changes}}


def test_versions_are_id_at_version() -> None:
    for name in (
        cohort_factors.VERSION,
        demography.VERSION,
        demography.FACTORS_VERSION,
        china_macro.VERSION,
        china_macro.BASELINE_VERSION,
        china_macro.FX_VERSION,
    ):
        assert re.fullmatch(r"[a-z0-9_]+@\d+", name), name
    assert demography.FACTORS_VERSION == cohort_factors.VERSION


def test_parameter_shapes() -> None:
    assert [len(row) for row in SAMPLE] == [20, 20]
    for end, rows in FACTORS.items():
        assert end % 5 == 0
        assert [len(row) for row in rows] == [19, 19]
    assert list(FACTORS) == sorted(FACTORS)


# --- Cohort projection ---------------------------------------------------------------


def test_age_totals_and_dependency_denominator() -> None:
    pop, (_, middle, _) = project({"2025": annual()})
    both = [m + f for m, f in zip(*pop)]
    assert sum(both) == pytest.approx(140489)
    assert sum(both[12:]) == pytest.approx(32338)
    assert sum(both[13:]) == pytest.approx(22365)
    assert sum(both[3:13]) == pytest.approx(96848)
    assert middle[0]["dependency"] == pytest.approx(100 * 22365 / 96848)
    assert middle[0]["support"] == pytest.approx(96848 / 22365)
    assert middle[0]["women"] == pytest.approx(sum(pop[1][5:7]))


def test_reference_path_and_fertility_sensitivity() -> None:
    _, (low, middle, high) = project({"2025": annual()})
    assert [p["year"] for p in middle] == list(range(2025, 2051, 5))
    assert [round(p["births"]) for p in middle] == [792, 706, 718, 745, 692, 539]
    assert round(middle[1]["rate"], 2) == 5.12
    assert round(middle[-1]["share"], 1) == 32.3
    assert round(middle[-1]["age80"]) == 13538
    for path, factor in ((low, 0.8), (high, 1.2)):
        assert path[0] == middle[0]
        assert path[1]["births"] == pytest.approx(middle[1]["births"] * factor)
        assert path[-1]["age65"] == pytest.approx(middle[-1]["age65"])
    assert low[-1]["total"] < high[-1]["total"]
    assert low[-1]["share"] > high[-1]["share"]


def test_new_release_and_revision_reanchor_the_same_grid() -> None:
    rows = {
        "2025": annual(),
        "2026": annual(
            population=140000,
            population_16_59=84500,
            population_60_plus=33300,
            population_65_plus=22900,
            births=750,
            birth_rate=5.35,
        ),
    }
    pop, (_, path, _) = project(rows)
    assert [p["year"] for p in path] == [2026, 2030, 2035, 2040, 2045, 2050]
    assert sum(sum(r[3:12]) - r[3] / 5 for r in pop) == pytest.approx(84500)
    assert path[0]["total"] == pytest.approx(140000)
    assert (path[0]["births"], path[0]["rate"]) == (750, 5.35)
    rows["2026"]["values"]["births"] = 735
    _, (_, revised, _) = project(rows)
    assert revised[1]["births"] < path[1]["births"]


def test_full_batch_reanchors_on_grid_year() -> None:
    rows = {str(y): annual() for y in range(2025, 2031)}
    pop, (_, path, _) = project(rows)
    assert [p["year"] for p in path] == [2030, 2035, 2040, 2045, 2050]
    assert path[0]["total"] == pytest.approx(140489)
    assert sum(sum(r[13:]) for r in pop) == pytest.approx(22365)


def test_first_interval_includes_only_new_births_after_latest_release() -> None:
    rows = {str(y): annual() for y in range(2025, 2030)}
    _, (low, _, high) = project(rows)
    # 2029 到 2030 只剩一届新生儿。已知四届不得随情景变化或再次计入。
    assert high[1]["total"] - low[1]["total"] == pytest.approx(
        (high[1]["births"] - low[1]["births"]) * 0.995
    )
    assert high[1]["women"] == pytest.approx(low[1]["women"])


def _incomplete(key):
    row = annual()
    del row["values"][key]
    return row


@pytest.mark.parametrize(
    "rows",
    [
        {},
        {"2024": annual()},
        {"2026": annual()},
        {"2025": annual(), "2027": annual()},
        {"2025": _incomplete("population_65_plus")},
        {"2025": annual(births=0)},
        {"2025": annual(births=math.nan)},
        {"2025": annual(births=True)},
        {"2025": annual(births="792")},
        {"2025": annual(population_65_plus=34000)},
        {"2025": annual(population_16_59=110000)},
        {"2050": annual()},
        {str(y): annual() for y in range(2025, 2051)},
    ],
)
def test_no_backfilling_incomplete_or_out_of_range_inputs(rows) -> None:
    with pytest.raises(ValueError):
        project(rows)


# --- Report text -----------------------------------------------------------------------


def test_analysis_waits_for_parameter_vintage() -> None:
    before = (date.fromisoformat(VINTAGE) - timedelta(days=1)).isoformat()
    rows = {"2025": annual()}
    for day in (before, date.fromisoformat(before), f"{before}T23:59:59+08:00"):
        text = analysis(rows, day)
        assert "不回填长期情景" in text
        assert "5.12" not in text
    for day in (VINTAGE, date.fromisoformat(VINTAGE), datetime(2026, 12, 23, 12)):
        assert "5.12" in analysis(rows, day)


def test_analysis_text_and_revision() -> None:
    text = analysis({"2025": annual()}, VINTAGE)
    assert text.startswith("### 2025 年末人口年龄结构（估算）")
    for part in (
        "**706**",
        "5.12",
        "|0—4|",
        "|95+|",
        "### 老龄化速度与照护压力（基准情景）",
    ):
        assert part in text
    assert "14.9%" in text and "30.9%" in text  # UN reference column.
    assert analysis({"2025": annual()}, VINTAGE) == text
    revised = analysis({"2025": annual(births=720)}, VINTAGE)
    assert "**642**" in revised
    assert revised != text


def test_analysis_pauses_on_inconsistent_rows() -> None:
    text = analysis({"2025": annual(), "2027": annual()}, VINTAGE)
    assert text.startswith("**分龄推算暂停**")
    assert "2026 年人口年报缺失" in text


# --- FX -------------------------------------------------------------------------------


def test_fx_gains_and_breakeven() -> None:
    result = fx_return([7, 8], 7, 3, 1, 0.5, 10000)
    assert result["entry"] == pytest.approx(2 / (1 / 7 + 1 / 8))
    assert result["pnl_cny"] == pytest.approx(
        (5000 / 7 + 5000 / 8) * 7 * 1.03 * 0.995 - 10000
    )
    assert result["cny_return"] == pytest.approx(100 * result["pnl_cny"] / 10000)
    zero = fx_return([7, 8], result["break_even"], 3, 1, 0.5, 10000)
    assert zero["vs_domestic_cny"] == pytest.approx(0)
    assert zero["required_foreign"] == pytest.approx(3)


@pytest.mark.parametrize(
    "args",
    [
        ([0], 7, 3, 1, 0.5, 10000),
        ([-5], 7, 3, 1, 0.5, 10000),
        ([math.inf], 7, 3, 1, 0.5, 10000),
        ([], 7, 3, 1, 0.5, 10000),
        ([7], 0, 3, 1, 0.5, 10000),
        ([7], 7, -100, 1, 0.5, 10000),
        ([7], 7, 3, -100, 0.5, 10000),
        ([7], 7, 3, 1, 100, 10000),
        ([7], 7, 3, 1, -0.1, 10000),
        ([7], 7, 3, 1, 0.5, 0),
        ([7], 7, math.nan, 1, 0.5, 10000),
    ],
)
def test_fx_return_rejects_bad_inputs(args) -> None:
    with pytest.raises(ValueError):
        fx_return(*args)


def test_quote_anniversary_never_uses_future_or_stale_base() -> None:
    result = fx_stats(
        {"2025-01-01": 5, "2026-11-30": 7, "2026-12-02": 8, "2026-12-08": 7.7}
    )
    assert result["period"] == "2026-12-08"
    assert result["rate"] == 7.7
    assert result["changes"]["7日"] == pytest.approx(10)
    assert "30日" not in result["changes"]
    assert "1年" not in result["changes"]
    assert not result["ranks"]


def test_fx_ranks_need_full_window_and_dense_sample() -> None:
    end = date(2026, 12, 8)
    days = [end - timedelta(days=i) for i in range(3 * 365 + 3)]
    series = {d.isoformat(): 7 + i / 10000 for i, d in enumerate(days)}
    result = fx_stats(series)
    # The latest quote is the lowest: rank counts quotes at or below it.
    sample = [d for d in days if d >= year_ago(end, 3)]
    assert result["ranks"] == {3: pytest.approx(100 / len(sample))}
    one_year = series[year_ago(end).isoformat()]
    assert result["changes"]["1年"] == pytest.approx(100 * (7 / one_year - 1))
    sparse = {k: v for i, (k, v) in enumerate(sorted(series.items())) if i % 2}
    sparse[end.isoformat()] = 7
    assert not fx_stats(sparse)["ranks"]


def test_year_ago_leap_day() -> None:
    assert year_ago(date(2024, 2, 29)) == date(2023, 2, 28)
    assert year_ago(date(2024, 2, 29), 4) == date(2020, 2, 29)
    assert year_ago(date(2026, 12, 8), 3) == date(2023, 12, 8)


# --- Baselines ------------------------------------------------------------------------


def test_growth_and_forward() -> None:
    assert growth(103, 100) == pytest.approx(3)
    assert growth(1, 0) is None
    assert growth(1, -1) is None
    assert forward("2026-11") == "2027-11"
    assert forward("2026", -2) == "2024"
    assert forward("2026-Q3", 1) == "2027-Q3"


def test_baseline_matches_period_growth() -> None:
    series = {"fiscal_revenue": {"2025-11": 100, "2026-11": 103}}
    [(key, period, target, estimate, method)] = baselines(series)
    assert (key, period, target) == ("fiscal_revenue", "2026-11", "2027-11")
    assert estimate == pytest.approx(106.09)
    assert method == "近1次同期间增幅中位数"


def test_baseline_median_of_three_and_breaks() -> None:
    history = {"2022": 100, "2023": 110, "2024": 121, "2025": 120, "2026": 132}
    [(_, _, target, estimate, method)] = baselines({"income": history})
    assert target == "2027"
    assert estimate == pytest.approx(132 * 1.1)
    assert method == "近3次同期间增幅中位数"
    # A gap or a nonpositive base stops the lookback instead of skipping over it.
    gap = {"2023": 100, "2025": 105, "2026": 110}
    [(_, _, _, estimate, method)] = baselines({"income": gap})
    assert estimate == pytest.approx(110 * 110 / 105)
    assert method == "近1次同期间增幅中位数"
    assert list(baselines({"income": {"2025": 0, "2026": 5}})) == []
    # Partial-year periods never borrow from December totals.
    assert list(baselines({"income": {"2025-12": 100, "2026-06": 60}})) == []


def test_baseline_rates_hold_and_order() -> None:
    series = {
        "gdp_yoy": {"2026-09": 4.8, "2026-06": 5.2},
        "cpi_yoy": {"2026-11": 0.7},
        "births": {"2024": 954, "2025": 792},
        "unknown": {"2025": 1},
        "local_debt": {},
    }
    result = list(baselines(series))
    assert [r[0] for r in result] == ["births", "cpi_yoy", "gdp_yoy"]
    assert result[1] == ("cpi_yoy", "2026-11", "2027-11", 0.7, "同比增速不变")
    assert result[2] == ("gdp_yoy", "2026-09", "2027-09", 4.8, "同比增速不变")
    assert result[0][3] == pytest.approx(792 * 792 / 954)
