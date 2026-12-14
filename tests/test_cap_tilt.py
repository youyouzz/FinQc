"""`cap_tilt_qp@1`: the D2 profitability / buyback tilt on market-cap weights.

Plan: `docs/fundamental-loop/directions/D2-盈利回购倾斜.md` (计划, 第 2-3 节).
"""

from __future__ import annotations

import math
import random
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from trademaster.backtest import (
    BacktestDay,
    DailyPrice,
    Feature,
    Instrument,
    Policy,
    Snapshot,
    backtest,
)

from finqc.engine import snapshot as producer
from finqc.engine.adapters import MARKET_CAP, Universe
from finqc.features.fundamentals import ITEMS, FundamentalTable
from finqc.features.registry import FEATURES
from finqc.features.tilt_scores import (
    buyback_score,
    financial_proxy,
    gross_profit_to_assets,
    pct,
    profitability_score,
)
from finqc.research import us_equity
from finqc.research.us_equity import (
    POLICY,
    cost_params,
    cost_policy,
    parse_vintage,
    tilt_params,
    tilt_path,
    tilt_rows,
)
from finqc.strategies.portfolio import (
    cap_weights,
    monthly_rebalance_sessions,
    select_universe,
)
from finqc.strategies.tilt import (
    CEILING,
    FLOOR,
    LOG_COLUMNS,
    TILT,
    TiltParams,
    parse_signals,
    tilt_multipliers,
    tilted_cap_weights,
    tilted_caps,
)

INVESTED = Decimal("0.98")
NAN = float("nan")
INF = float("inf")


def items(rows: dict[str, dict[str, float]]) -> pd.DataFrame:
    """Statement items per stock; unspecified items are an ordinary non-financial company."""
    base = {"revenue": 100.0, "gross_profit": 40.0, "total_assets": 200.0,
            "share_growth": 0.0}  # fmt: skip
    return pd.DataFrame({s: {**base, **r} for s, r in rows.items()}).T.astype(float)


# --- rank mapping -----------------------------------------------------------------------------


def test_pct_maps_ranks_to_minus_one_to_one_with_average_ties() -> None:
    out = pct(pd.Series({"A": 3.0, "B": 1.0, "C": 2.0, "D": 5.0, "E": 4.0}))
    assert out.to_dict() == {"A": 0.0, "B": -1.0, "C": -0.5, "D": 1.0, "E": 0.5}
    tied = pct(pd.Series({"A": 1.0, "B": 2.0, "C": 2.0, "D": 3.0}))
    # Ranks 1, 2.5, 2.5, 4 of n = 4: 2 * (rank - 1) / 3 - 1.
    assert tied.to_dict() == pytest.approx({"A": -1.0, "B": 0.0, "C": 0.0, "D": 1.0})
    assert pct(pd.Series({"A": 7.0})).to_dict() == {"A": 0.0}
    assert pct(pd.Series(dtype=float)).empty


def test_pct_ignores_values_that_are_not_finite() -> None:
    out = pct(pd.Series({"A": 1.0, "B": NAN, "C": INF, "D": -INF, "E": 2.0}))
    assert out.to_dict() == {"A": -1.0, "E": 1.0}
    assert pct(pd.Series({"A": NAN, "B": NAN})).empty


def test_pct_does_not_depend_on_order() -> None:
    values = pd.Series({f"S{i}": float(v) for i, v in enumerate([5, 1, 3, 3, 9, 2])})
    shuffled = values.iloc[::-1]
    assert pct(values).sort_index().equals(pct(shuffled).sort_index())


# --- financials rule --------------------------------------------------------------------------


def test_financial_proxy_each_branch() -> None:
    frame = items(
        {
            "plain": {},
            "no_revenue": {"revenue": NAN},
            "zero_revenue": {"revenue": 0.0},
            "negative_revenue": {"revenue": -5.0},
            "asset_heavy": {"total_assets": 700.0},  # 7 > 6
            "ratio_exactly_6": {"total_assets": 600.0},  # Not > 6.
            "assets_missing": {"total_assets": NAN},
            "gp_equals_revenue": {"gross_profit": 100.0},
            "gp_097": {"gross_profit": 97.0},
            "gp_096": {"gross_profit": 96.0},
            # BRK 2011-like: assets / revenue 2.8, negative gross profit.
            "brk_like": {"gross_profit": -5.0, "total_assets": 280.0},
            "gp_zero": {"gross_profit": 0.0},
            "gp_missing": {"gross_profit": NAN},
        }
    )
    flag = financial_proxy(frame)
    assert flag.dtype == bool
    assert flag.to_dict() == {
        "plain": False,
        "no_revenue": True,
        "zero_revenue": True,
        "negative_revenue": True,
        "asset_heavy": True,
        "ratio_exactly_6": False,
        "assets_missing": False,
        "gp_equals_revenue": True,
        "gp_097": True,
        "gp_096": False,
        "brk_like": True,
        "gp_zero": True,
        "gp_missing": False,
    }


def test_financials_ratio_moves_the_asset_heavy_line() -> None:
    frame = items({"A": {"total_assets": 500.0}, "B": {"total_assets": 390.0}})
    assert financial_proxy(frame).to_dict() == {"A": False, "B": False}
    assert financial_proxy(frame, ratio=4).to_dict() == {"A": True, "B": False}
    for bad in (0.0, -1.0, NAN, INF):
        with pytest.raises(ValueError):
            financial_proxy(frame, ratio=bad)


# --- scores -----------------------------------------------------------------------------------


def test_profitability_ranks_non_financials_only_and_neutralizes_the_rest() -> None:
    frame = items(
        {
            "low": {"gross_profit": 10.0},  # gpa 0.05
            "mid": {"gross_profit": 40.0},  # 0.2
            "high": {"gross_profit": 80.0},  # 0.4
            "bank": {"gross_profit": 90.0, "total_assets": 1000.0},  # Asset heavy.
            "insurer": {"gross_profit": 100.0},  # gp = revenue.
            "brk_like": {"gross_profit": -5.0, "total_assets": 280.0},
            "no_assets": {"total_assets": NAN},
            "zero_assets": {"total_assets": 0.0},
        }
    )
    gpa = gross_profit_to_assets(frame)
    assert gpa[["low", "mid", "high"]].tolist() == pytest.approx([0.05, 0.2, 0.4])
    assert gpa.drop(["low", "mid", "high"]).isna().all()
    q = profitability_score(frame)
    assert q.to_dict() == {"low": -1.0, "mid": 0.0, "high": 1.0, "bank": 0.0,
                           "insurer": 0.0, "brk_like": 0.0, "no_assets": 0.0,
                           "zero_assets": 0.0}  # fmt: skip


def test_buyback_ranks_everyone_with_a_share_growth_including_financials() -> None:
    frame = items(
        {
            "issuer": {"share_growth": 0.10},
            "flat": {"share_growth": 0.0},
            "buyer": {"share_growth": -0.05},
            "bank_buyer": {"share_growth": -0.08, "total_assets": 1000.0},
            "missing": {"share_growth": NAN},
            "broken": {"share_growth": INF},
        }
    )
    b = buyback_score(frame)
    assert b.to_dict() == pytest.approx(
        {
            "issuer": -1.0,
            "flat": -1 / 3,
            "buyer": 1 / 3,
            "bank_buyer": 1.0,
            "missing": 0.0,
            "broken": 0.0,
        }
    )


# --- multiplier and weights -------------------------------------------------------------------


def five_by_profitability() -> pd.DataFrame:
    """q = -1, -0.5, 0, 0.5, 1 and b = 1, 0.5, 0, -0.5, -1 for A..E."""
    return items(
        {
            s: {"gross_profit": gp, "share_growth": g}
            for s, gp, g in zip("ABCDE", [10.0, 20.0, 30.0, 40.0, 50.0],
                                [-0.03, -0.01, 0.01, 0.03, 0.05], strict=True)
        }
    )  # fmt: skip


def test_multiplier_formula_and_clipping() -> None:
    frame = five_by_profitability()
    table = tilt_multipliers(frame, TiltParams(k=1.5, signals=("gp",)))
    assert table["q"].tolist() == [-1.0, -0.5, 0.0, 0.5, 1.0]
    assert table["z"].tolist() == table["q"].tolist()
    # 1 + 1.5 z = -0.5, 0.25, 1, 1.75, 2.5; the floor binds for A.
    assert table["m"].tolist() == [FLOOR, 0.25, 1.0, 1.75, 2.5]
    steep = tilt_multipliers(frame, TiltParams(k=3.0, signals=("gp",)))
    assert steep["m"].tolist() == [FLOOR, FLOOR, 1.0, CEILING, CEILING]
    flat = tilt_multipliers(frame, TiltParams(k=0.0))
    assert (flat["m"] == 1.0).all()
    assert list(table.columns) == ["financial", "gpa", "share_growth", "q", "b",
                                   "z", "m"]  # fmt: skip


def test_signals_average_into_z_and_subsets_use_one_score() -> None:
    frame = five_by_profitability()
    both = tilt_multipliers(frame, TiltParams(k=1.5))
    assert both["b"].tolist() == [-1.0, -0.5, 0.0, 0.5, 1.0][::-1]
    assert (both["z"] == (both["q"] + both["b"]) / 2).all()
    assert (both["z"] == 0).all() and (both["m"] == 1).all()  # Opposite ranks cancel.
    only_b = tilt_multipliers(frame, TiltParams(k=1.5, signals=("buyback",)))
    assert only_b["z"].tolist() == only_b["b"].tolist()
    assert only_b["m"].tolist() == [2.5, 1.75, 1.0, 0.25, FLOOR]
    reordered = TiltParams(signals=("buyback", "gp"))
    assert reordered.signals == ("gp", "buyback")
    assert parse_signals("gp, buyback") == ("gp", "buyback")
    assert parse_signals("buyback") == ("buyback",)


def test_missing_data_is_neutral() -> None:
    frame = items(
        {
            "A": {"gross_profit": 10.0, "share_growth": 0.05},
            "B": {"gross_profit": 50.0, "share_growth": -0.05},
            "none": {
                "gross_profit": NAN,
                "total_assets": NAN,
                "revenue": NAN,
                "share_growth": NAN,
            },
        }
    )
    table = tilt_multipliers(frame, TiltParams(k=1.5))
    assert [table.at["none", c] for c in ("q", "b", "z")] == [0.0, 0.0, 0.0]
    assert table.loc["none", "m"] == 1.0
    # A stock absent from the statement table is neutral too.
    caps = {"A": 5.0, "B": 3.0, "ghost": 2.0}
    weights = tilted_cap_weights(caps, frame, TiltParams(k=1.5), INVESTED)
    m = {"A": 1 + 1.5 * -1.0, "B": 1 + 1.5 * 1.0, "ghost": 1.0}
    expected = cap_weights({s: c * max(FLOOR, m[s]) for s, c in caps.items()}, INVESTED)
    assert weights == expected


def test_weights_are_cap_weights_on_tilted_caps() -> None:
    rng = random.Random(3)
    for _ in range(100):
        n = rng.randint(1, 40)
        names = [f"S{i:02d}" for i in range(n)]
        frame = random_items(rng, names)
        caps: dict[str, float | None] = {s: rng.lognormvariate(0, 2) for s in names}
        params = TiltParams(k=rng.choice([0.5, 1.5, 3.0]),
                            signals=rng.choice([("gp",), ("buyback",), ("gp", "buyback")]))  # fmt: skip
        table = tilt_multipliers(frame, params)
        assert table["m"].between(FLOOR, CEILING).all()
        weights = tilted_cap_weights(caps, frame, params, INVESTED)
        assert weights == cap_weights(tilted_caps(caps, table["m"]), INVESTED)
        assert sum(weights.values(), Decimal(0)) <= INVESTED


def test_k_zero_reproduces_plain_cap_weights_exactly() -> None:
    """D2-X00 on synthetic data: no tilt, whatever the statements say."""
    rng = random.Random(11)
    for _ in range(200):
        n = rng.randint(1, 60)
        names = [f"S{i:02d}" for i in range(n)]
        caps: dict[str, float | None] = {s: rng.lognormvariate(20, 2) for s in names}
        frame = random_items(rng, names)
        for signals in (("gp",), ("buyback",), ("gp", "buyback")):
            params = TiltParams(k=0.0, signals=signals)
            weights = tilted_cap_weights(caps, frame, params, INVESTED)
            assert weights == cap_weights(caps, INVESTED)
            assert list(weights) == list(cap_weights(caps, INVESTED))


def random_items(rng: random.Random, names: list[str]) -> pd.DataFrame:
    rows: dict[str, dict[str, float]] = {}
    for s in names:
        revenue = rng.choice([NAN, 0.0, rng.uniform(10, 1000)])
        rows[s] = {
            "revenue": revenue,
            "gross_profit": rng.choice(
                [NAN, -5.0, rng.uniform(1, 500), revenue if revenue else 1.0]
            ),
            "total_assets": rng.choice([NAN, rng.uniform(10, 8000)]),
            "share_growth": rng.choice([NAN, rng.uniform(-0.2, 0.5)]),
        }
    return items(rows)


def test_tilt_params_validation_and_record() -> None:
    for bad in (
        {"k": -0.1},
        {"k": NAN},
        {"k": INF},
        {"signals": ()},
        {"signals": ("gp", "gp")},
        {"signals": ("roe",)},
        {"financials_ratio": 0.0},
        {"financials_ratio": NAN},
    ):
        with pytest.raises(ValueError):
            TiltParams(**bad)  # type: ignore[arg-type]
    assert TiltParams().describe() == {
        "tilt": TILT,
        "tilt_k": "1.5",
        "tilt_signals": "gp,buyback",
        "tilt_floor": "0.25",
        "tilt_ceiling": "2.5",
        "financial_proxy": "financial_proxy@1",
        "financials_ratio": "6",
        "profitability_score": "profitability_score@1",
        "buyback_score": "buyback_score@1",
    }
    described = TiltParams(k=0, signals=("buyback",), financials_ratio=4).describe()
    assert described["tilt_k"] == "0"
    assert described["tilt_signals"] == "buyback"
    assert described["financials_ratio"] == "4"


def test_registered_ids() -> None:
    for key in ("financial_proxy@1", "profitability_score@1", "buyback_score@1"):
        assert key in FEATURES
    assert FEATURES["profitability_score@1"].fn is profitability_score
    assert FEATURES["buyback_score@1"].fn is buyback_score
    assert FEATURES["financial_proxy@1"].fn is financial_proxy
    assert {s.key for s in FEATURES.values() if s.scope == "fundamental_score"} == {
        "financial_proxy@1",
        "profitability_score@1",
        "buyback_score@1",
        "gp_value_score@1",  # D7, tests/test_sector_tilt.py.
    }


# --- truncated history ------------------------------------------------------------------------

STATEMENT_STOCKS = [f"S{i:02d}" for i in range(10)]


def statements(seed: int = 5) -> pd.DataFrame:
    """Quarterly TTM statements 2013-2015 for the synthetic stocks, with a bank, a gp = revenue
    insurer, a BRK-like negative gross profit, a company without revenue and one without
    shares; filings 40-70 days after each quarter end, one of them late."""
    rng = np.random.default_rng(seed)
    rows: list[dict[str, Any]] = []
    ends = pd.date_range("2013-03-31", "2015-12-31", freq="QE")
    for k, symbol in enumerate(STATEMENT_STOCKS):
        shares = 100.0 * (1 + k)
        for j, end in enumerate(ends):
            shares *= float(np.exp(rng.normal(0, 0.02)))
            revenue = float(rng.uniform(50, 500))
            row = {
                **{item: float(rng.uniform(1, 100)) for item in ITEMS},
                "instrument_id": symbol,
                "currency": "USD",
                "period_end": end,
                "available_date": end + pd.Timedelta(days=int(rng.integers(40, 70))),
                "revenue": revenue,
                "gross_profit": revenue * float(rng.uniform(0.1, 0.9)),
                "total_assets": revenue * float(rng.uniform(0.5, 4)),
                "shares": shares,
            }
            if symbol == "S01":
                row["total_assets"] = revenue * 10  # Bank.
            if symbol == "S02":
                row["gross_profit"] = revenue  # Insurer, vendor fill.
            if symbol == "S03" and j % 3 == 0:
                row["gross_profit"] = -0.02 * revenue  # BRK-like.
            if symbol == "S04":
                row["revenue"] = 0.0  # Read as missing.
            if symbol == "S05":
                row["shares"] = NAN
            if symbol == "S06" and j == 8:
                row["available_date"] = end + pd.Timedelta(days=200)  # Late filing.
            rows.append(row)
    return pd.DataFrame(rows)


def perturbed(frame: pd.DataFrame, after: date, seed: int = 99) -> pd.DataFrame:
    """Statements available after `after` replaced by random values (dates kept)."""
    out = frame.copy()
    later = out["available_date"] > pd.Timestamp(after)
    rng = np.random.default_rng(seed)
    for item in ITEMS:
        out.loc[later, item] = rng.uniform(-100, 1000, int(later.sum()))
    return out


SESSIONS = [date(2014, 1, 3) + timedelta(days=7 * w) for w in range(100)]


def test_scores_at_a_session_ignore_later_statements() -> None:
    full = statements()
    table = FundamentalTable(full)
    params = TiltParams(k=1.5)
    checked = 0
    for session in SESSIONS:
        known = full[full["available_date"] <= pd.Timestamp(session)]
        if known.empty:
            continue
        expected = tilt_multipliers(table.at(session, STATEMENT_STOCKS), params)
        truncated = FundamentalTable(known).at(session, STATEMENT_STOCKS)
        noisy = FundamentalTable(perturbed(full, session)).at(session, STATEMENT_STOCKS)
        for other in (truncated, noisy):
            pd.testing.assert_frame_equal(tilt_multipliers(other, params), expected)
        checked += 1
    assert checked > 80
    # The synthetic statements exercise every branch somewhere.
    last = tilt_multipliers(table.at(SESSIONS[-1], STATEMENT_STOCKS), params)
    assert last.loc[["S01", "S02", "S04"], "financial"].all()
    assert last.loc["S05", "b"] == 0.0
    assert last["m"].nunique() > 5


# --- the adapter on the engine ----------------------------------------------------------------

DAYS = [d for d in (date(2014, 9, 1) + timedelta(days=i) for i in range(420))
        if d.weekday() < 5][:260]  # fmt: skip
NEXT = DAYS[-1] + timedelta(days=3)
REBALANCES = monthly_rebalance_sessions(DAYS, NEXT)
HALT = "S07"
HALTED = set(range(DAYS.index(REBALANCES[4]) + 3, DAYS.index(REBALANCES[4]) + 8))


def paths() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(17)
    steps = rng.normal(0.0004, 0.02, (len(DAYS), len(STATEMENT_STOCKS)))
    return {
        s: 50 * np.exp(np.cumsum(steps[:, i])) for i, s in enumerate(STATEMENT_STOCKS)
    }


def make_snapshot(directory: Path) -> Snapshot:
    rows, features = [], []
    for i, d in enumerate(DAYS):
        for k, (symbol, px) in enumerate(paths().items()):
            if symbol == HALT and i in HALTED:
                rows.append(
                    DailyPrice(d, symbol, None, None, buy_at_open="no", sell_at_open="no",
                               buy_reason="no_price", sell_reason="no_price",
                               evidence="synthetic halt", suspended=True)
                )  # fmt: skip
                continue
            price = Decimal(str(round(px[i], 4)))
            rows.append(
                DailyPrice(d, symbol, price, price, evidence="synthetic",
                           adjusted_close=float(px[i]))
            )  # fmt: skip
            cap = 1e9 * (1 + k) ** 2 * px[i] / px[0]
            features.append(Feature(symbol, MARKET_CAP, cap, producer._close_time(d)))
    instruments = [
        Instrument(s, venue="nyse", buy_lot_size=1, settlement="t0", currency="USD")
        for s in STATEMENT_STOCKS
    ]
    return Snapshot.create(
        directory,
        sessions=DAYS,
        next_session=NEXT,
        instruments=instruments,
        daily=rows,
        features=features,
        close_times={d: producer._close_time(d) for d in DAYS},
    )


ZERO = Policy(commission_ppm=0, minimum_commission=0, sell_stamp_duty_ppm=0,
              sse_transfer_fee_ppm=0, buy_cap_ppm=100_000, enforce_price_limits=False)  # fmt: skip


class RecordingUniverse(Universe):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.caps: dict[date, dict[str, float | None]] = {}
        self.returned: dict[date, dict[str, Decimal] | None] = {}

    def on_close(self, day: BacktestDay) -> dict[str, Decimal] | None:
        self.caps[day.session] = dict(day.scores(MARKET_CAP))
        out = super().on_close(day)
        self.returned[day.session] = out
        return out


def run(snap: Snapshot, strategy: Universe, policy: Policy = ZERO) -> Any:
    result = backtest(snap, strategy, schedule="week_end", initial_cash=1_000_000,
                      policy=policy, detail=True)  # fmt: skip
    assert result.summary["status"] == "completed"
    return result


@pytest.fixture(scope="module")
def snap(tmp_path_factory: pytest.TempPathFactory) -> Snapshot:
    return make_snapshot(tmp_path_factory.mktemp("cap_tilt") / "snap")


@pytest.fixture(scope="module")
def on(snap: Snapshot) -> frozenset[date]:
    return frozenset(monthly_rebalance_sessions(snap.sessions, snap.next_session))


@pytest.fixture(scope="module")
def table() -> FundamentalTable:
    return FundamentalTable(statements())


def tilted(
    on: frozenset[date], table: FundamentalTable, **kw: Any
) -> RecordingUniverse:
    return RecordingUniverse(universe_size=8, weighting="cap", rebalance_on=on,
                             tilt=TiltParams(**kw), fundamentals=table)  # fmt: skip


def test_adapter_k_zero_is_the_plain_cap_weighted_universe(
    snap: Snapshot, on: frozenset[date], table: FundamentalTable
) -> None:
    plain = run(snap, Universe(universe_size=8, weighting="cap", rebalance_on=on))
    zero = tilted(on, table, k=0.0)
    result = run(snap, zero)
    assert len(result.fills) > 20
    assert result.fills == plain.fills and result.equity == plain.equity
    assert len(zero.tilt_log) == len(REBALANCES)
    for _, frame in zero.tilt_log:
        assert (frame["weight"] == frame["cap_weight"]).all()


def test_adapter_weights_cap_times_multiplier_on_known_statements(
    snap: Snapshot, on: frozenset[date], table: FundamentalTable
) -> None:
    strategy = tilted(on, table, k=1.5)
    plain = run(snap, Universe(universe_size=8, weighting="cap", rebalance_on=on))
    result = run(snap, strategy)
    assert result.equity != plain.equity
    assert [s for s, _ in strategy.tilt_log] == REBALANCES
    for session, frame in strategy.tilt_log:
        out = strategy.returned[session]
        assert out is not None
        held = list(frame.index)
        caps = {s: strategy.caps[session][s] for s in held}
        # The universe: the top 8 by as-of cap (every name trades on rebalance days here).
        assert held == select_universe(strategy.caps[session], 8)
        expected = tilt_multipliers(table.at(session, held), TiltParams(k=1.5))
        pd.testing.assert_frame_equal(frame[expected.columns], expected)
        assert out == cap_weights(tilted_caps(caps, expected["m"]), INVESTED)
        assert frame["weight"].tolist() == [float(out.get(s, 0)) for s in held]
        assert frame["cap_weight"].tolist() == [
            float(cap_weights(caps, INVESTED).get(s, 0)) for s in held
        ]
    assert any((frame["m"] != 1).any() for _, frame in strategy.tilt_log)


def test_adapter_targets_ignore_statements_filed_later(
    snap: Snapshot, on: frozenset[date]
) -> None:
    cut = REBALANCES[5]
    full = statements()
    base = tilted(on, FundamentalTable(full), k=1.5)
    noisy = tilted(on, FundamentalTable(perturbed(full, cut)), k=1.5)
    left, right = run(snap, base), run(snap, noisy)
    before = [s for s in REBALANCES if s <= cut]
    for (s1, f1), (s2, f2) in zip(base.tilt_log[: len(before)],
                                  noisy.tilt_log[: len(before)], strict=True):  # fmt: skip
        assert s1 == s2
        pd.testing.assert_frame_equal(f1, f2)
    decided = [d for d in base.returned if d <= cut]
    assert len(decided) > 20
    for session in decided:
        assert base.returned[session] == noisy.returned[session]
    upto = [r for r in left.equity if date.fromisoformat(str(r["session"])) <= cut]
    assert upto == right.equity[: len(upto)]
    # The perturbation reaches later rebalances, so the check has teeth.
    assert any(
        not f1.equals(f2)
        for (_, f1), (_, f2) in zip(base.tilt_log, noisy.tilt_log, strict=True)
    )


def test_adapter_validation(table: FundamentalTable) -> None:
    with pytest.raises(ValueError):
        Universe(weighting="equal", tilt=TiltParams(), fundamentals=table)
    with pytest.raises(ValueError):
        Universe(weighting="cap", max_weight=Decimal("0.1"), tilt=TiltParams(),
                 fundamentals=table)  # fmt: skip
    with pytest.raises(ValueError):
        Universe(weighting="cap", tilt=TiltParams())


# --- costs and run records --------------------------------------------------------------------


def test_slippage_option_changes_only_the_slippage() -> None:
    assert cost_policy(Decimal(10)) == POLICY
    doubled = cost_policy(Decimal(20))
    assert doubled.slippage_ppm == 2 * POLICY.slippage_ppm == 2000
    assert {k: v for k, v in doubled.__dict__.items() if k != "slippage_ppm"} == {
        k: v for k, v in POLICY.__dict__.items() if k != "slippage_ppm"
    }
    assert cost_policy(Decimal("12.5")).slippage_ppm == 1250
    for bad in ("-1", "0.001"):
        with pytest.raises(ValueError):
            cost_policy(Decimal(bad))
    assert cost_params(Decimal(10)) == {}
    assert cost_params(Decimal("10.0")) == {}
    assert cost_params(Decimal(20)) == {"slippage_bp": "20"}
    assert cost_params(Decimal("12.50")) == {"slippage_bp": "12.5"}


def test_doubled_slippage_keeps_the_targets_and_only_raises_costs(
    snap: Snapshot, on: frozenset[date], table: FundamentalTable
) -> None:
    def costs(policy: Policy) -> tuple[Any, RecordingUniverse]:
        # The synthetic policy, with the slippage `cost_policy` sets.
        zero_but_slippage = Policy(
            **{**ZERO.__dict__, "slippage_ppm": policy.slippage_ppm}
        )
        strategy = tilted(on, table, k=1.5)
        return run(snap, strategy, zero_but_slippage), strategy

    (single, s1), (double, s2) = (
        costs(cost_policy(Decimal(10))),
        costs(cost_policy(Decimal(20))),
    )
    # Decisions never read the account: identical targets and tilt logs.
    assert s1.returned == s2.returned
    for (d1, f1), (d2, f2) in zip(s1.tilt_log, s2.tilt_log, strict=True):
        assert d1 == d2
        pd.testing.assert_frame_equal(f1, f2)
    slip = [sum(Decimal(str(f["slippage"])) for f in r.fills) for r in (single, double)]
    assert slip[0] > 0 and slip[1] > slip[0] * Decimal("1.9")
    assert float(double.equity[-1]["equity"]) < float(single.equity[-1]["equity"])


def test_run_records(table: FundamentalTable) -> None:
    assert tilt_params(None, None) == {}
    record = tilt_params(TiltParams(), table)
    assert record["tilt"] == TILT and "fundamentals_vintage" in record
    assert "fundamentals_availability" not in record
    assert parse_vintage("20261130T144616Z").isoformat() == "2026-11-30T14:46:16+00:00"
    with pytest.raises(ValueError):
        parse_vintage("2026-11-30")
    frame = pd.DataFrame(
        {"financial": [True, False, False], "gpa": [NAN, 0.3, 0.1],
         "share_growth": [0.0, -0.1, 0.2], "q": [0.0, 1.0, -1.0], "b": [0.0, 1.0, -1.0],
         "z": [0.0, 1.0, -1.0], "m": [1.0, 2.5, 0.25], "market_cap": [2.0, 1.0, 1.0],
         "cap_weight": [0.49, 0.245, 0.245], "weight": [0.392, 0.49, 0.098]},
        index=["A", "B", "C"],
    )  # fmt: skip
    path = tilt_path([(date(2015, 1, 2), frame)])
    assert path["rebalances"] == 1
    assert path["mean_active_share"] == pytest.approx(0.25)
    assert path["mean_cap_weight_at_floor"] == pytest.approx(0.25)
    assert path["mean_cap_weight_financial_proxy"] == pytest.approx(0.5)
    rows = tilt_rows([(date(2015, 1, 2), frame)], LOG_COLUMNS)
    assert [r["instrument_id"] for r in rows] == ["A", "B", "C"]
    assert list(rows[0]) == us_equity.TILT_ROW_COLUMNS


@pytest.mark.parametrize(
    "extra",
    [
        ["--tilt-k", "1.5"],
        ["--financials-ratio", "4"],
        ["--tilt", TILT],  # Multi-factor strategy.
        ["--tilt", TILT, "--strategy", "universe"],  # Equal weights.
        ["--tilt", TILT, "--strategy", "universe", "--weighting", "cap",
         "--max-weight", "0.1"],
        ["--tilt", TILT, "--strategy", "universe", "--weighting", "cap", "--tilt-k", "-1"],
        ["--tilt", TILT, "--strategy", "universe", "--weighting", "cap",
         "--tilt-signals", "roe"],
        ["--slippage-bp", "0.001"],
        ["--fundamentals-vintage", "yesterday"],
    ],
)  # fmt: skip
def test_command_line_refuses_bad_combinations(
    extra: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    argv = ["us_equity", str(tmp_path / "no-snapshot"), *extra]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as stop:
        us_equity.main()
    assert stop.value.code == 2


def test_float_formatting_of_k_is_stable() -> None:
    assert TiltParams(k=1.5).describe()["tilt_k"] == "1.5"
    assert math.isclose(float(TiltParams(k=0.75).describe()["tilt_k"]), 0.75)
