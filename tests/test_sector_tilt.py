"""`cap_tilt_gpv_sn50@1`: the D7 in-sector profitability + value tilt, top 50 frozen.

Plan: `docs/fundamental-loop/directions/D7-行业内盈利价值倾斜.md` (计划, 第 2-3 节). Synthetic data only.
"""

from __future__ import annotations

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
from finqc.features import pit
from finqc.features.fundamentals import ITEMS, FundamentalTable
from finqc.features.registry import FEATURES
from finqc.features.tilt_scores import gp_value_eligible, gp_value_score, pct
from finqc.research import us_equity
from finqc.strategies import sector_tilt as st
from finqc.strategies.portfolio import (
    WEIGHT_STEP,
    cap_weights,
    monthly_rebalance_sessions,
    select_universe,
)
from finqc.strategies.sector_tilt import (
    SectorTiltParams,
    allocate,
    sector_tilt_table,
    sector_tilted_weights,
    unaffordable,
)

INVESTED = Decimal("0.98")
NAN = float("nan")
SECTORS = [
    "Technology",
    "Industrials",
    "Healthcare",
    "Financial Services",
    "Real Estate",
]


def items(rows: dict[str, dict[str, float]]) -> pd.DataFrame:
    """Statement items per stock; unspecified items are an ordinary non-financial company."""
    base = {"revenue": 100.0, "gross_profit": 40.0, "total_assets": 200.0,
            "book_equity": 80.0, "share_growth": 0.0}  # fmt: skip
    return pd.DataFrame({s: {**base, **r} for s, r in rows.items()}).T.astype(float)


def universe(
    n: int = 80, seed: int = 3
) -> tuple[dict[str, float], pd.DataFrame, dict[str, Any]]:
    """`n` stocks with distinct caps, random statements and sectors (some unlabeled)."""
    rng = np.random.default_rng(seed)
    names = [f"X{i:03d}" for i in range(n)]
    caps = {s: float(1e9 * (n - i) ** 1.5 + i) for i, s in enumerate(names)}
    revenue = rng.uniform(50, 500, n)
    frame = pd.DataFrame(
        {
            "revenue": revenue,
            "gross_profit": revenue * rng.uniform(0.1, 0.9, n),
            "total_assets": revenue * rng.uniform(0.5, 4, n),
            "book_equity": revenue * rng.uniform(0.1, 2, n),
            "share_growth": rng.normal(0, 0.05, n),
        },
        index=names,
    )
    labels: dict[str, Any] = {s: SECTORS[i % len(SECTORS)] for i, s in enumerate(names)}
    for s in names[55:80:9]:
        labels[s] = None
    labels[names[60]] = ""  # Blank counts as unlabeled.
    return caps, frame, labels


# --- the score --------------------------------------------------------------------------------


def test_gp_value_eligibility() -> None:
    frame = items({
        "OK": {},
        "BANK": {"total_assets": 1000.0},  # financial_proxy@1 (assets / revenue > 6).
        "NOASSETS": {"total_assets": 0.0},
        "NEGBOOK": {"book_equity": -1.0},
        "ZEROBOOK": {"book_equity": 0.0},
        "NOGP": {"gross_profit": NAN},
        "NOCAP": {},
    })  # fmt: skip
    caps = pd.Series({s: 10.0 for s in frame.index})
    caps["NOCAP"] = NAN
    ok = gp_value_eligible(frame, caps)
    assert ok.to_dict() == {"OK": True, "BANK": False, "NOASSETS": False, "NEGBOOK": False,
                            "ZEROBOOK": False, "NOGP": False, "NOCAP": False}  # fmt: skip


def test_gp_value_score_ranks_within_the_given_stocks() -> None:
    frame = items({
        "A": {"gross_profit": 10.0, "book_equity": 50.0},
        "B": {"gross_profit": 30.0, "book_equity": 10.0},
        "C": {"gross_profit": 50.0, "book_equity": 40.0},
        "D": {"gross_profit": 20.0, "book_equity": 30.0},
        "F": {"total_assets": 2000.0},  # Financial proxy: z = 0, not ranked.
    })  # fmt: skip
    caps = pd.Series({"A": 100.0, "B": 100.0, "C": 100.0, "D": 100.0, "F": 100.0})
    out = gp_value_score(frame, caps)
    s = ["A", "B", "C", "D"]
    g = pct(frame.loc[s, "gross_profit"] / frame.loc[s, "total_assets"])
    v = pct(frame.loc[s, "book_equity"] / caps[s])
    z = pct((g + v) / 2)
    pd.testing.assert_series_equal(out.loc[s, "z"], z, check_names=False)
    zs = out["z"].astype(float).to_dict()
    assert zs["F"] == 0.0 and out["g"].isna().to_dict()["F"]
    assert max(zs.values()) == 1.0 and zs["B"] == zs["D"] < 0  # Tie.
    # Value uses the decision's market cap: a lower cap is cheaper.
    cheaper = caps.copy()
    cheaper["A"] = 1.0
    assert gp_value_score(frame, cheaper).loc["A", "v"] == 1.0


def test_gp_value_score_needs_three_scorable_stocks() -> None:
    two = items({"A": {"gross_profit": 10.0}, "B": {"gross_profit": 30.0},
                 "F": {"revenue": NAN}})  # fmt: skip
    caps = pd.Series(10.0, index=two.index)
    assert (gp_value_score(two, caps)["z"] == 0).all()
    three = items({"A": {"gross_profit": 10.0}, "B": {"gross_profit": 30.0},
                   "C": {"gross_profit": 20.0}})  # fmt: skip
    assert set(gp_value_score(three, pd.Series(10.0, index=three.index))["z"]) == {
        -1.0,
        0.0,
        1.0,
    }


# --- groups, multipliers ----------------------------------------------------------------------


def test_groups_freeze_top_50_unlabeled_and_neutral_sectors() -> None:
    caps, frame, labels = universe()
    table = sector_tilt_table(caps, frame, labels, SectorTiltParams())
    assert list(table.index) == sorted(caps, key=lambda s: -caps[s])
    assert table["rank"].tolist() == list(range(1, 81))
    top = table["rank"] <= 50
    assert (table.loc[top, "group"] == st.TOP).all()
    rest = table[~top]
    for s, row in rest.iterrows():
        label = labels[str(s)] or None
        if label is None:
            assert row["group"] == st.UNLABELED
        elif label in ("Financial Services", "Real Estate"):
            assert row["group"] == st.NEUTRAL
        else:
            assert row["group"] == st.SCORED + label
    frozen = table["group"].isin(st.FROZEN_GROUPS)
    assert (table.loc[frozen, "m"] == 1.0).all() and (table.loc[frozen, "z"] == 0).all()
    # Financial Services / Real Estate stocks score nothing even with good statements.
    assert not table.loc[table["group"] == st.NEUTRAL, "eligible"].any()
    assert (table["group"] == st.NEUTRAL).sum() >= 8


def test_multiplier_boundaries() -> None:
    # Seven stocks below the top 50 in one sector: z runs over 7 equally spaced ranks.
    caps = {f"T{i:02d}": float(1e12 - i) for i in range(50)}
    frame = items({s: {} for s in caps})
    labels: dict[str, Any] = {s: "Utilities" for s in caps}
    for j in range(7):
        s = f"S{j}"
        caps[s] = float(1e6 - j)
        labels[s] = "Industrials"
        frame.loc[s] = [100.0, 10.0 + 10 * j, 200.0, 80.0, 0.0]
    table = sector_tilt_table(caps, frame, labels, SectorTiltParams())
    scored = table[table["group"] == st.SCORED + "Industrials"]
    # Same book and cap: v ties, z follows gross profitability; z = -1, -2/3, ..., 1.
    assert np.allclose(sorted(scored["z"]), np.linspace(-1, 1, 7))
    m = dict(zip(scored["z"].round(9), scored["m"], strict=True))
    assert m[-1.0] == 0.0 and m[round(-2 / 3, 9)] == 0.0
    assert m[round(-1 / 3, 9)] == pytest.approx(
        0.0, abs=1e-12
    )  # z = -1/3: cut to zero.
    assert m[0.0] == 1.0 and m[round(1 / 3, 9)] == pytest.approx(2.0)
    assert m[round(2 / 3, 9)] == pytest.approx(3.0) and m[1.0] == 4.0
    assert (table["m"] >= 0).all() and (table["m"] <= 4).all()


# --- weights ----------------------------------------------------------------------------------


def check_f8(result: st.SectorTilt, caps: dict[str, float]) -> None:
    """Frozen stocks and every group's total equal the plain cap weights, exactly."""
    w0 = cap_weights(caps, INVESTED)
    assert result.reference == w0
    table = result.table
    frozen = table["group"].isin(st.FROZEN_GROUPS) | table["pinned"]
    for s in table.index[frozen]:
        assert result.weights.get(s, Decimal(0)) == w0.get(s, Decimal(0))
    for members in table.groupby("group").groups.values():
        got = sum((result.weights.get(s, Decimal(0)) for s in members), Decimal(0))
        want = sum((w0.get(s, Decimal(0)) for s in members), Decimal(0))
        assert got == want
    for sector in {v for v in table["sector"] if v}:
        members = table.index[table["sector"] == sector]
        got = sum((result.weights.get(s, Decimal(0)) for s in members), Decimal(0))
        assert got == sum((w0.get(s, Decimal(0)) for s in members), Decimal(0))
    assert sum(result.weights.values()) == sum(w0.values())
    assert result.max_frozen_diff == 0 and result.max_group_sum_diff == 0


def test_weights_keep_top_50_sector_totals_and_neutral_names_exactly() -> None:
    caps, frame, labels = universe()
    result = sector_tilted_weights(caps, frame, labels, SectorTiltParams(), INVESTED)
    check_f8(result, caps)
    table = result.table
    assert (table["weight"] != table["cap_weight"]).any()
    # Cut stocks get nothing; inside a scored group weights follow cap * m.
    cut = table.index[table["m"] == 0]
    assert len(cut) > 0 and all(s not in result.weights for s in cut)
    for group, members in table.groupby("group").groups.items():
        if not str(group).startswith(st.SCORED):
            continue
        share = sum(float(result.weights.get(s, 0)) for s in members)
        size = table.loc[members, "market_cap"] * table.loc[members, "m"]
        expected = share * size / size.sum()
        got = pd.Series(
            [float(result.weights.get(s, 0)) for s in members], index=members
        )
        assert np.allclose(got, expected, atol=2e-8)
    for w in result.weights.values():
        assert w == w.quantize(WEIGHT_STEP) and w > 0


def test_k_zero_reproduces_plain_cap_weights_exactly() -> None:
    caps, frame, labels = universe()
    result = sector_tilted_weights(caps, frame, labels, SectorTiltParams(k=0), INVESTED)
    plain = cap_weights(caps, INVESTED)
    assert result.weights == plain and list(result.weights) == list(plain)
    assert (result.table["m"] == 1).all()


def test_small_scored_group_keeps_cap_weights() -> None:
    caps, frame, labels = universe()
    # Leave two scorable Technology stocks below the top 50: the group is not tilted.
    tech = [s for s in caps if labels[s] == "Technology"]
    below = [s for s in sorted(caps, key=lambda s: -caps[s])[50:] if s in tech]
    for s in below[2:]:
        frame.loc[s, "book_equity"] = -1.0
    result = sector_tilted_weights(caps, frame, labels, SectorTiltParams(), INVESTED)
    w0 = cap_weights(caps, INVESTED)
    for s in below:
        assert result.weights[s] == w0[s]
    check_f8(result, caps)


def test_whole_share_rule_pins_unaffordable_stocks_at_cap_weight() -> None:
    caps, frame, labels = universe()
    w0 = cap_weights(caps, INVESTED)
    equity = Decimal(1_000_000)
    table = sector_tilt_table(caps, frame, labels, SectorTiltParams())
    scored = table.index[table["group"].str.startswith(st.SCORED)]
    target = str(
        table.loc[scored].sort_values("m").index[-1]
    )  # Largest m: would be bought.
    prices: dict[str, float | None] = {s: 10.0 for s in caps}
    prices[target] = float(w0[target] * equity / Decimal("1.05")) * 1.01
    assert unaffordable(w0, equity, prices) == {target}
    # Just affordable (1.05 shares cost a bit less than the target): not pinned.
    affordable = float(w0[target] * equity / Decimal("1.05")) * 0.99
    assert unaffordable(w0, equity, {target: affordable}) == frozenset()
    result = sector_tilted_weights(caps, frame, labels, SectorTiltParams(), INVESTED,
                                   equity, prices)  # fmt: skip
    assert result.weights[target] == w0[target]
    assert bool(result.table.loc[target, "pinned"])
    check_f8(result, caps)
    free = sector_tilted_weights(caps, frame, labels, SectorTiltParams(), INVESTED)
    assert free.weights[target] > w0[target]
    # Without equity or prices the rule is off.
    assert unaffordable(w0, None, prices) == frozenset()


def test_every_free_stock_pinned_leaves_the_group_at_cap_weights() -> None:
    caps, frame, labels = universe()
    w0 = cap_weights(caps, INVESTED)
    result = sector_tilted_weights(caps, frame, labels, SectorTiltParams(), INVESTED,
                                   Decimal(1), {s: 1e9 for s in caps})  # fmt: skip
    assert result.weights == w0
    assert result.table["pinned"].all()


def test_allocate_sums_exactly_and_skips_zero_sizes() -> None:
    sizes = {"a": Decimal(1), "b": Decimal(1), "c": Decimal(1), "d": Decimal(0)}
    out = allocate(Decimal("0.10000000"), sizes, ["a", "b", "c", "d"])
    assert sum(out.values()) == Decimal("0.1")
    assert out["d"] == 0
    # 0.1 / 3 leaves one step; it goes to the first in order among equal remainders.
    assert out == {"a": Decimal("0.03333334"), "b": Decimal("0.03333333"),
                   "c": Decimal("0.03333333"), "d": Decimal(0)}  # fmt: skip
    with pytest.raises(ValueError):
        allocate(Decimal("0.1"), {"a": Decimal(0)}, ["a"])


def test_params_validation_and_record() -> None:
    for bad in (-1.0, NAN, float("inf")):
        with pytest.raises(ValueError):
            SectorTiltParams(k=bad)
    record = SectorTiltParams().describe()
    assert record["tilt"] == st.TILT == "cap_tilt_gpv_sn50@1"
    assert record["tilt_k"] == "3" and record["tilt_floor"] == "0"
    assert record["tilt_ceiling"] == "4" and record["tilt_frozen_top"] == "50"
    assert record["tilt_neutral_sectors"] == ["Financial Services", "Real Estate"]


def test_registered_ids() -> None:
    assert FEATURES["gp_value_score@1"].fn is gp_value_score
    assert FEATURES["sector_label@1"].fn is pit.us_sector_labels
    assert FEATURES["gp_value_score@1"].scope == "fundamental_score"


# --- today's sector labels --------------------------------------------------------------------


def test_us_sector_labels_latest_file_wins_and_blanks_are_missing(
    tmp_path: Path,
) -> None:
    us = tmp_path / "market" / "us"
    old = us / "indexone" / "raw" / "indexone" / "core_securities_reference"
    new = old
    old.mkdir(parents=True)
    pd.DataFrame({"id": ["F1", "F2", "F3"], "sector": ["Energy", " ", "Technology"],
                  "industry": ["Oil", None, "Software"]}).to_parquet(old / "a.parquet")  # fmt: skip
    # No fetch catalog (hand-made files): the later file name wins, as in `load_indexone`.
    pd.DataFrame(
        {"id": ["F1"], "sector": ["Utilities"], "industry": ["Power"]}
    ).to_parquet(new / "b.parquet")
    (us / "clean").mkdir()
    pd.DataFrame({"instrument_id": ["F1", "F2", "F3", "F3@2010-01-04", "F4"],
                  "source_id": ["F1", "F2", "F3", "F3", "F4"]}).to_parquet(
        us / "clean" / "instruments.parquet")  # fmt: skip
    labels = pit.us_sector_labels(root=tmp_path)
    assert labels.loc["F1", "sector"] == "Utilities"
    assert labels.loc["F2", "sector"] is None and labels.loc["F2", "industry"] is None
    assert labels.loc["F3@2010-01-04", "sector"] == "Technology"
    assert labels.loc["F4", "sector"] is None  # No reference row.
    assert labels.attrs["labels"] == "today, not point-in-time"
    assert len(labels.attrs["sha256"]) == 64
    assert pit.us_sector_labels(root=tmp_path).attrs["sha256"] == labels.attrs["sha256"]


# --- truncated history ------------------------------------------------------------------------

STOCKS = [f"S{i:02d}" for i in range(90)]
SIZE = 85  # Universe: ranks 51-85 are tilted.
LABELS: dict[str, Any] = {
    s: None if i % 13 == 0 else "Financial Services" if i % 7 == 0 else SECTORS[i % 3]
    for i, s in enumerate(STOCKS)
}


def statements(seed: int = 5) -> pd.DataFrame:
    """Quarterly TTM statements 2013-2015, filings 40-70 days after each quarter end, one late,
    with a few banks and negative-book companies."""
    rng = np.random.default_rng(seed)
    rows: list[dict[str, Any]] = []
    for k, symbol in enumerate(STOCKS):
        for j, end in enumerate(pd.date_range("2013-03-31", "2015-12-31", freq="QE")):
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
                "book_equity": revenue * float(rng.uniform(-0.2, 2)),
                "shares": 100.0 * (1 + k),
            }
            if k % 11 == 1:
                row["total_assets"] = revenue * 10  # Bank.
            if k == 7 and j == 8:
                row["available_date"] = end + pd.Timedelta(days=200)  # Late filing.
            rows.append(row)
    return pd.DataFrame(rows)


def perturbed(frame: pd.DataFrame, after: date, seed: int = 99) -> pd.DataFrame:
    out = frame.copy()
    later = out["available_date"] > pd.Timestamp(after)
    rng = np.random.default_rng(seed)
    for item in ITEMS:
        out.loc[later, item] = rng.uniform(-100, 1000, int(later.sum()))
    return out


def cap_at(k: int, i: int, px: np.ndarray) -> float:
    return float(1e9 * (len(STOCKS) - k) ** 1.5 * px[i] / px[0])


def test_scores_at_a_session_ignore_later_statements() -> None:
    full = statements()
    table = FundamentalTable(full)
    caps = {s: float(1e9 * (len(STOCKS) - k) ** 1.5) for k, s in enumerate(STOCKS)}
    checked = 0
    for w in range(100):
        session = date(2014, 1, 3) + timedelta(days=7 * w)
        known = full[full["available_date"] <= pd.Timestamp(session)]
        if known.empty:
            continue
        expected = sector_tilted_weights(caps, table.at(session, STOCKS), LABELS,
                                         SectorTiltParams(), INVESTED)  # fmt: skip
        for other in (
            FundamentalTable(known),
            FundamentalTable(perturbed(full, session)),
        ):
            got = sector_tilted_weights(caps, other.at(session, STOCKS), LABELS,
                                        SectorTiltParams(), INVESTED)  # fmt: skip
            assert got.weights == expected.weights
            pd.testing.assert_frame_equal(got.table, expected.table)
        checked += 1
    assert checked > 80
    assert (expected.table["m"] == 0).any() and (expected.table["m"] > 3).any()


# --- the adapter on the engine ----------------------------------------------------------------

DAYS = [d for d in (date(2014, 9, 1) + timedelta(days=i) for i in range(420))
        if d.weekday() < 5][:260]  # fmt: skip


def paths() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(17)
    steps = rng.normal(0.0004, 0.02, (len(DAYS), len(STOCKS)))
    return {s: 50 * np.exp(np.cumsum(steps[:, i])) for i, s in enumerate(STOCKS)}


def make_snapshot(directory: Path, days: list[date], next_session: date) -> Snapshot:
    rows, features = [], []
    full = paths()
    for i, d in enumerate(days):
        for k, (symbol, px) in enumerate(full.items()):
            price = Decimal(str(round(px[i], 4)))
            rows.append(DailyPrice(d, symbol, price, price, evidence="synthetic",
                                   adjusted_close=float(px[i])))  # fmt: skip
            features.append(
                Feature(symbol, MARKET_CAP, cap_at(k, i, px), producer._close_time(d))
            )
    instruments = [
        Instrument(s, venue="nyse", buy_lot_size=1, settlement="t0", currency="USD")
        for s in STOCKS
    ]
    return Snapshot.create(directory, sessions=days, next_session=next_session,
                           instruments=instruments, daily=rows, features=features,
                           close_times={d: producer._close_time(d) for d in days})  # fmt: skip


ZERO = Policy(commission_ppm=0, minimum_commission=0, sell_stamp_duty_ppm=0,
              sse_transfer_fee_ppm=0, buy_cap_ppm=100_000, enforce_price_limits=False)  # fmt: skip


class Recording(Universe):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.returned: dict[date, dict[str, Decimal] | None] = {}
        self.caps: dict[date, dict[str, float | None]] = {}

    def on_close(self, day: BacktestDay) -> dict[str, Decimal] | None:
        self.caps[day.session] = dict(day.scores(MARKET_CAP))
        out = super().on_close(day)
        self.returned[day.session] = out
        return out


def run(snap: Snapshot, strategy: Universe) -> Any:
    result = backtest(snap, strategy, schedule="week_end", initial_cash=1_000_000,
                      policy=ZERO, detail=True)  # fmt: skip
    assert result.summary["status"] == "completed"
    return result


@pytest.fixture(scope="module")
def snap(tmp_path_factory: pytest.TempPathFactory) -> Snapshot:
    return make_snapshot(tmp_path_factory.mktemp("sector_tilt") / "snap", DAYS,
                         DAYS[-1] + timedelta(days=3))  # fmt: skip


def on_of(s: Snapshot) -> frozenset[date]:
    return frozenset(monthly_rebalance_sessions(s.sessions, s.next_session))


def sector(snap: Snapshot, table: FundamentalTable, k: float = 3.0) -> Recording:
    return Recording(universe_size=SIZE, weighting="cap", rebalance_on=on_of(snap),
                     fundamentals=table, sector_tilt=SectorTiltParams(k=k),
                     sectors=LABELS)  # fmt: skip


def test_adapter_k_zero_is_the_plain_cap_weighted_universe(snap: Snapshot) -> None:
    plain = run(
        snap, Universe(universe_size=SIZE, weighting="cap", rebalance_on=on_of(snap))
    )
    zero = sector(snap, FundamentalTable(statements()), k=0.0)
    result = run(snap, zero)
    assert len(result.fills) > 100
    assert result.fills == plain.fills and result.equity == plain.equity
    assert len(zero.sector_tilt_log) == len(on_of(snap))


def test_adapter_weights_follow_the_rule_and_keep_frozen_weights(
    snap: Snapshot,
) -> None:
    table = FundamentalTable(statements())
    strategy = sector(snap, table)
    plain = run(
        snap, Universe(universe_size=SIZE, weighting="cap", rebalance_on=on_of(snap))
    )
    result = run(snap, strategy)
    assert result.equity != plain.equity
    for session, tilt in strategy.sector_tilt_log:
        held = list(tilt.table.index)
        caps = {s: strategy.caps[session][s] for s in held}
        assert set(held) == set(select_universe(strategy.caps[session], SIZE))
        expected = sector_tilted_weights(caps, table.at(session, held), LABELS,  # type: ignore[arg-type]
                                         SectorTiltParams(), INVESTED)  # fmt: skip
        # At $1M and ~$50 prices nothing is pinned, so the account does not matter here.
        assert not tilt.table["pinned"].any()
        assert strategy.returned[session] == expected.weights == tilt.weights
        check_f8(tilt, caps)  # type: ignore[arg-type]
    path = us_equity.sector_tilt_path(strategy.sector_tilt_log)
    assert path["f8"]["ok"] and path["rebalances"] == len(on_of(snap))
    assert path["mean_zeroed_count"] > 0 and 0 < path["mean_active_share"] < 1


def test_adapter_targets_ignore_later_statements_and_prices(
    snap: Snapshot, tmp_path: Path
) -> None:
    rebalances = sorted(on_of(snap))
    cut = rebalances[5]
    n = DAYS.index(cut) + 1
    short = make_snapshot(tmp_path / "short", DAYS[:n], DAYS[n])
    full = statements()
    base = sector(snap, FundamentalTable(full))
    noisy = sector(short, FundamentalTable(perturbed(full, cut)))
    left, right = run(snap, base), run(short, noisy)
    decided = [d for d in base.returned if d <= cut]
    assert len(decided) > 20
    for session in decided:
        assert base.returned[session] == noisy.returned[session]
    for (s1, t1), (s2, t2) in zip(
        base.sector_tilt_log, noisy.sector_tilt_log, strict=False
    ):
        assert s1 == s2
        pd.testing.assert_frame_equal(t1.table, t2.table)
    assert len(noisy.sector_tilt_log) == 6
    upto = [r for r in left.equity if date.fromisoformat(str(r["session"])) <= cut]
    assert upto == right.equity[: len(upto)]
    # Perturbed statements change later rebalances, so the check has teeth.
    later = sector(snap, FundamentalTable(perturbed(full, cut)))
    run(snap, later)
    assert any(not t1.table.equals(t2.table) for (_, t1), (_, t2)
               in zip(base.sector_tilt_log, later.sector_tilt_log, strict=True))  # fmt: skip


def test_adapter_validation() -> None:
    table = FundamentalTable(statements())
    with pytest.raises(ValueError):
        Universe(weighting="cap", fundamentals=table, sector_tilt=SectorTiltParams())
    with pytest.raises(ValueError):
        Universe(weighting="equal", fundamentals=table, sector_tilt=SectorTiltParams(),
                 sectors=LABELS)  # fmt: skip
    with pytest.raises(ValueError):
        Universe(weighting="cap", sector_tilt=SectorTiltParams(), sectors=LABELS)


# --- run records and command line -------------------------------------------------------------


def test_run_records() -> None:
    table = FundamentalTable(statements())
    labels = pd.DataFrame({"sector": ["Energy"]}, index=["S00"])
    labels.attrs.update({"labels": "today, not point-in-time", "sha256": "ab" * 32})
    assert us_equity.sector_tilt_params(None, None, None) == {}
    record = us_equity.sector_tilt_params(SectorTiltParams(), table, labels)
    assert record["tilt"] == st.TILT and record["sector_labels_sha256"] == "ab" * 32
    assert record["sector_labels"] == "today, not point-in-time"
    caps, frame, sectors = universe()
    result = sector_tilted_weights(caps, frame, sectors, SectorTiltParams(), INVESTED)
    rows = us_equity.sector_tilt_rows([(date(2015, 1, 2), result.table)])
    assert len(rows) == len(caps) and list(rows[0]) == us_equity.SECTOR_TILT_ROW_COLUMNS
    assert "financial" in rows[0] and "weight" in rows[0] and "cap_weight" in rows[0]


@pytest.mark.parametrize(
    "extra",
    [
        ["--tilt", st.TILT],  # Multi-factor strategy.
        ["--tilt", st.TILT, "--strategy", "universe"],  # Equal weights.
        ["--tilt", st.TILT, "--strategy", "universe", "--weighting", "cap",
         "--max-weight", "0.1"],
        ["--tilt", st.TILT, "--strategy", "universe", "--weighting", "cap", "--tilt-k", "-1"],
        ["--tilt", st.TILT, "--strategy", "universe", "--weighting", "cap",
         "--tilt-signals", "gp"],
        ["--tilt", st.TILT, "--strategy", "universe", "--weighting", "cap",
         "--financials-ratio", "4"],
    ],
)  # fmt: skip
def test_command_line_refuses_bad_combinations(
    extra: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "argv", ["us_equity", str(tmp_path / "none"), *extra])
    with pytest.raises(SystemExit) as stop:
        us_equity.main()
    assert stop.value.code == 2
