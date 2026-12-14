"""Point-in-time composite weights (F4, `docs/factor-loop/families/F4-组合方法.md` section 6)."""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from trademaster.backtest import (
    DailyPrice,
    Feature,
    Instrument,
    Policy,
    Snapshot,
    backtest,
)

from finqc.engine import snapshot as producer
from finqc.engine.adapters import MARKET_CAP, MultiFactor
from finqc.models import weighting
from finqc.models.combine import MODELS, US_COMBINED, Component, Composite, rank_scores
from finqc.models.weighting import (
    US_COMBINED_CATEGORIES,
    WEIGHTED_MODELS,
    ICHistory,
    WeightingSpec,
    WeightResult,
    weights_at,
)
from finqc.research import factor_ic
from finqc.strategies.multifactor import MultiFactorParams
from finqc.strategies.portfolio import monthly_rebalance_sessions

# --- a small model on four factors in three categories ----------------------------------------

FACTORS = ("a", "b", "c", "d")
BASE = Composite(
    "t_base@1",
    (
        Component("a", 0.5, +1),
        Component("b", 0.5, -1),
        Component("c", 1.0, +1),
        Component("d", 1.0, -1),
        Component("e", 0.0, +1),  # Zero weight, like `reversal` in `us_combined@1`.
    ),
    min_coverage=0.6,
)
CATEGORIES = (("x", ("a", "b")), ("y", ("c",)), ("z", ("d",)))


def spec(
    method: str = "ic_weight",
    level: str = "category",
    stat: str = "mean_ic",
    window: int | None = 6,
    min_rows: int = 3,
    shrink: float | None = 0.5,
    tau: float | None = None,
) -> WeightingSpec:
    return WeightingSpec(
        f"t_{method}_{level}_{stat}_{window}_{shrink}@1",
        BASE,
        CATEGORIES,
        method,
        level,
        stat,
        window=window,
        min_rows=min_rows,
        shrink=shrink,
        tau=tau,
    )


SPECS = {
    "icw": spec(),
    "icw_pure": spec(shrink=0.0),
    "icir": spec(stat="ic_ir"),
    "icw_factor": spec(level="factor"),
    "icw_exp": spec(window=None),
    "cluster": spec("cluster", "cluster", "rank_correlation", shrink=None, tau=0.4),
    "hrp": spec("hrp", "factor", "ic_covariance", shrink=None),
}


def monthly(count: int, start: date = date(2011, 1, 7)) -> list[date]:
    return [start + timedelta(days=28 * i + (i % 3)) for i in range(count + 1)]


def random_rows(
    rows: int,
    factors: tuple[str, ...] = FACTORS,
    seed: int = 7,
    mean: float = 0.03,
    sd: float = 0.08,
    incomplete: int = 4,
) -> tuple[list[date], list[date], np.ndarray, np.ndarray]:
    """Sessions, realized sessions, ICs (first `incomplete` rows lack the last factor) and
    rank correlation matrices of synthetic factor scores."""
    rng = np.random.default_rng(seed)
    days = monthly(rows)
    k = len(factors)
    ic = rng.normal(mean, sd, (rows, k))
    ic[:incomplete, -1] = np.nan
    corr = np.empty((rows, k, k))
    loadings = rng.normal(0, 1, (k, 2))
    for i in range(rows):
        scores = rng.normal(0, 1, (60, 2)) @ loadings.T + rng.normal(0, 1, (60, k))
        corr[i] = np.corrcoef(scores, rowvar=False)
    return days[:-1], days[1:], ic, corr


def history(
    rows: int = 40, factors: tuple[str, ...] = FACTORS, **kwargs: Any
) -> ICHistory:
    sessions, realized, ic, corr = random_rows(rows, factors, **kwargs)
    return ICHistory(sessions, realized, ic, corr, factors)


def same(left: WeightResult, right: WeightResult) -> bool:
    return (
        left.model == right.model
        and left.rows == right.rows
        and left.fallback == right.fallback
        and dict(left.weights) == dict(right.weights)
        and left.clusters == right.clusters
    )


def probe_dates(realized: list[date]) -> list[date]:
    """Every realized session, the day before it, and a day between two realized sessions."""
    out = {realized[0] - timedelta(days=30)}
    for r in realized:
        out |= {r, r - timedelta(days=1), r + timedelta(days=10)}
    return sorted(out)


# --- 1. truncation invariance -----------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(SPECS))
def test_weights_depend_only_on_rows_realized_by_the_decision(name: str) -> None:
    sessions, realized, ic, corr = random_rows(40)
    full = ICHistory(sessions, realized, ic, corr, FACTORS)
    for d in probe_dates(realized):
        keep = [i for i, r in enumerate(realized) if r <= d]
        cut = ICHistory(
            [sessions[i] for i in keep],
            [realized[i] for i in keep],
            ic[keep],
            corr[keep],
            FACTORS,
        )
        assert same(weights_at(SPECS[name], full, d), weights_at(SPECS[name], cut, d))


# --- 2. perturbing the future -----------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(SPECS))
def test_rows_realized_after_the_decision_do_not_matter(name: str) -> None:
    sessions, realized, ic, corr = random_rows(40)
    full = ICHistory(sessions, realized, ic, corr, FACTORS)
    rng = np.random.default_rng(99)
    for d in probe_dates(realized):
        # Includes the row formed at `d` itself: it is realized a month later.
        later = np.array([r > d for r in realized])
        noisy_ic, noisy_corr = ic.copy(), corr.copy()
        noisy_ic[later] = rng.normal(0, 0.5, noisy_ic[later].shape)
        noisy_corr[later] = rng.uniform(-1, 1, noisy_corr[later].shape)
        noisy = ICHistory(sessions, realized, noisy_ic, noisy_corr, FACTORS)
        assert same(weights_at(SPECS[name], full, d), weights_at(SPECS[name], noisy, d))


@pytest.mark.parametrize("name", ["icw_pure", "icw_factor"])
def test_the_row_realized_on_the_decision_is_used(name: str) -> None:
    """The rule is realized <= d, not <: changing only that row moves the weights."""
    model = (
        SPECS[name]
        if name == "icw_pure"
        else dataclasses.replace(SPECS[name], shrink=0.0)
    )
    sessions, realized, ic, corr = random_rows(40, mean=0.06, sd=0.03)
    full = ICHistory(sessions, realized, ic, corr, FACTORS)
    checked = 0
    for j, d in enumerate(realized):
        before = weights_at(model, full, d)
        if before.fallback is not None:
            continue
        bumped = ic.copy()
        bumped[j, 0] += 0.5
        after = weights_at(
            model, ICHistory(sessions, realized, bumped, corr, FACTORS), d
        )
        assert after.weights != before.weights, d
        checked += 1
    assert checked >= 30


# --- 4. fallback ------------------------------------------------------------------------------


def combined_history(rows: int, **kwargs: Any) -> ICHistory:
    return history(rows, US_COMBINED.factors, incomplete=0, **kwargs)


def base_weights(model: Composite) -> list[tuple[str, float, int]]:
    return [(c.factor, c.weight, c.direction) for c in model.components]


@pytest.mark.parametrize("key", sorted(WEIGHTED_MODELS))
def test_too_few_rows_give_the_base_weights_exactly(key: str) -> None:
    spec_ = WEIGHTED_MODELS[key]
    h = combined_history(30)
    rng = np.random.default_rng(1)
    values = pd.DataFrame(
        rng.normal(size=(80, 15)), columns=[c.factor for c in US_COMBINED.components]
    )
    values.iloc[rng.choice(80, 30), 3] = np.nan
    realized = h.frame()["realized"].tolist()
    for d in realized[:23]:  # At most 23 complete rows realized.
        result = weights_at(spec_, h, d)
        assert result.fallback == "too_few_rows"
        assert base_weights(result.model) == base_weights(US_COMBINED)
        assert rank_scores(values, result.model).equals(
            rank_scores(values, US_COMBINED).rename(spec_.version)
        )
    assert weights_at(spec_, h, realized[23]).fallback is None


def test_no_positive_strength_and_full_shrinkage_give_the_base_weights() -> None:
    negative = combined_history(30, mean=-0.2, sd=0.01)
    for key in (
        "combined_icw",
        "combined_icw_pure",
        "combined_icir",
        "combined_icw_factor",
    ):
        result = weights_at(WEIGHTED_MODELS[key], negative, date(2014, 1, 1))
        assert result.fallback == "no_positive_strength"
        assert base_weights(result.model) == base_weights(US_COMBINED)
    h = combined_history(40)
    for key in ("combined_icw", "combined_icw_exp", "combined_icw_factor"):
        keep_all = dataclasses.replace(WEIGHTED_MODELS[key], shrink=1.0)
        for d in probe_dates(h.frame()["realized"].tolist()):
            result = weights_at(keep_all, h, d)
            assert base_weights(result.model) == base_weights(US_COMBINED)


# --- 5. definitions ---------------------------------------------------------------------------

#       a     b     c     d
EXAMPLE = np.array(
    [
        [0.02, 0.04, -0.01, 0.05],
        [0.04, 0.02, -0.03, 0.01],
        [0.00, 0.06, 0.01, 0.03],
        [0.08, 0.00, -0.01, 0.01],
    ]
)


def example() -> ICHistory:
    days = monthly(4)
    return ICHistory(
        days[:-1], days[1:], EXAMPLE, np.tile(np.eye(4), (4, 1, 1)), FACTORS
    )


def test_category_ic_weight_by_hand() -> None:
    result = weights_at(spec(min_rows=4), example(), date(2012, 1, 1))
    # x: rows .03 .03 .03 .04; y is negative and cut to 0.
    r = {"x": 0.0325, "y": 0.0, "z": 0.025}
    q = {k: 3 * v / 0.0575 for k, v in r.items()}
    w = {k: 0.5 + 0.5 * v for k, v in q.items()}
    assert result.fallback is None and result.rows == 4
    assert result.strength == pytest.approx(r)
    assert result.groups == pytest.approx(w)
    assert result.groups is not None
    assert result.groups["y"] == 0.5  # The floor: lambda times 1.
    assert result.weights == pytest.approx(
        {"a": w["x"] / 2, "b": w["x"] / 2, "c": w["y"], "d": w["z"]}
    )
    assert sum(result.weights.values()) == pytest.approx(3)
    # Directions never flip; the zero-weight factor stays at zero.
    assert [(c.factor, c.direction) for c in result.model.components] == [
        (c.factor, c.direction) for c in BASE.components
    ]
    assert result.model.components[-1].weight == 0


def test_icir_uses_the_sample_standard_deviation() -> None:
    result = weights_at(spec(stat="ic_ir", min_rows=4), example(), date(2012, 1, 1))
    x = EXAMPLE[:, :2].mean(axis=1)
    z = EXAMPLE[:, 3]
    expected = {
        "x": x.mean() / np.std(x, ddof=1),
        "y": 0.0,
        "z": z.mean() / np.std(z, ddof=1),
    }
    assert result.strength == pytest.approx(expected)


def test_factor_level_shrinks_toward_the_base_weights() -> None:
    result = weights_at(spec(level="factor", min_rows=4), example(), date(2012, 1, 1))
    r = np.clip(EXAMPLE.mean(axis=0), 0, None)
    q = 3 * r / r.sum()
    b = np.array([0.5, 0.5, 1.0, 1.0])
    assert list(result.weights.values()) == pytest.approx(list(0.5 * b + 0.5 * q))
    assert result.weights["c"] == 0.5 * 1.0  # Negative IC: half the base weight.


@pytest.mark.parametrize("key", sorted(WEIGHTED_MODELS))
def test_weights_are_nonnegative_and_sum_to_the_base_total(key: str) -> None:
    h = combined_history(60, mean=0.01, sd=0.1)
    for d in h.frame()["realized"].tolist()[24:]:
        result = weights_at(WEIGHTED_MODELS[key], h, d)
        assert result.fallback is None
        weights = np.array(list(result.weights.values()))
        assert (weights >= 0).all()
        total = len(result.clusters) if result.clusters else 5
        assert weights.sum() == pytest.approx(total)
        weight = {c.factor: c.weight for c in result.model.components}
        assert weight["reversal"] == 0


# --- 6. clustering and HRP --------------------------------------------------------------------


def similarity(n: int, pairs: dict[tuple[int, int], float]) -> np.ndarray:
    rho = np.eye(n)
    for (i, j), v in pairs.items():
        rho[i, j] = rho[j, i] = v
    return rho


def test_average_linkage_threshold_and_ties() -> None:
    link = weighting._average_linkage
    apart = [[0, 1], [2], [3], [4]]
    assert link(similarity(5, {(0, 1): 0.5, (2, 3): 0.49}), 0.5) == apart
    # Tie between (0, 1) and (1, 2): the smaller first index goes first; then {0, 1} and 2
    # average 0.3 and stay apart.
    assert link(similarity(5, {(0, 1): 0.6, (1, 2): 0.6}), 0.5) == apart
    # Average linkage: {0, 1} joins 2 only if the mean of rho(0, 2) and rho(1, 2) is >= tau.
    rho = similarity(5, {(0, 1): 0.9, (0, 2): 0.5, (1, 2): 0.3, (3, 4): 0.2})
    assert link(rho, 0.4) == [[0, 1, 2], [3], [4]]
    assert link(rho, 0.41) == [[0, 1], [2], [3], [4]]


def test_single_linkage_order_puts_the_smaller_id_left() -> None:
    distance = np.full((4, 4), 0.3)
    np.fill_diagonal(distance, 0)
    for (i, j), v in {(1, 2): 0.1, (1, 3): 0.2, (2, 3): 0.25}.items():
        distance[i, j] = distance[j, i] = v
    # {1, 2} -> node 4; 3 joins node 4 -> node 5 = (3, 4); 0 joins last -> (0, 5).
    assert weighting._single_linkage_order(distance) == [0, 3, 1, 2]


def test_hrp_two_factors_is_inverse_variance() -> None:
    cov = np.array([[1.0, 0.6], [0.6, 4.0]])
    assert list(weighting._hrp(cov, [0, 1])) == pytest.approx([0.8, 0.2])


def test_hrp_block_diagonal_by_hand() -> None:
    cov = np.zeros((4, 4))
    cov[:2, :2] = [[1.0, 1.0], [1.0, 4.0]]
    cov[2:, 2:] = [[1.0, 0.5], [0.5, 1.0]]
    sd = np.sqrt(np.diag(cov))
    distance = np.sqrt(0.5 * (1 - cov / np.outer(sd, sd)))
    order = weighting._single_linkage_order(distance)
    # Both blocks are at distance 0.5: (0, 1) merges first by the tie rule.
    assert order == [0, 1, 2, 3]
    # Inverse-variance mix of block 1 (0.8, 0.2): variance 1.12.
    v1 = 0.8**2 * 1 + 2 * 0.8 * 0.2 * 1 + 0.2**2 * 4
    v2 = 0.75
    alpha = 1 - v1 / (v1 + v2)
    expected = [alpha * 0.8, alpha * 0.2, (1 - alpha) * 0.5, (1 - alpha) * 0.5]
    assert list(weighting._hrp(cov, order)) == pytest.approx(expected)


@pytest.mark.parametrize("name", sorted(SPECS))
def test_factor_order_of_the_history_does_not_matter(name: str) -> None:
    sessions, realized, ic, corr = random_rows(40)
    h = ICHistory(sessions, realized, ic, corr, FACTORS)
    order = [2, 0, 3, 1]
    shuffled = ICHistory(
        sessions,
        realized,
        ic[:, order],
        corr[:, order][:, :, order],
        [FACTORS[i] for i in order],
    )
    for d in probe_dates(realized):
        assert same(weights_at(SPECS[name], h, d), weights_at(SPECS[name], shuffled, d))


# --- 8. nothing old changes; specs ------------------------------------------------------------


def test_us_combined_and_model_keys_are_unchanged() -> None:
    assert US_COMBINED.version == "us_combined@1"
    assert US_COMBINED.min_coverage == 0.6
    assert base_weights(US_COMBINED) == [
        ("book_to_price", 0.2, 1),
        ("earnings_yield", 0.2, 1),
        ("sales_to_price", 0.2, 1),
        ("cash_flow_yield", 0.2, 1),
        ("ebit_to_ev", 0.2, 1),
        ("gross_profitability", 1 / 3, 1),
        ("roe", 1 / 3, 1),
        ("accruals", 1 / 3, -1),
        ("asset_growth", 0.5, -1),
        ("share_growth", 0.5, -1),
        ("momentum", 0.5, 1),
        ("high_proximity", 0.5, 1),
        ("volatility", 0.5, -1),
        ("max_return", 0.5, -1),
        ("reversal", 0.0, -1),
    ]
    existing = {
        "price", "combined", "f1_ic", "combined_f1", "f1_only", "f2_ic", "combined_f2_rm",
        "combined_f2_rm_add", "combined_f2_iv", "combined_f2_iv1y", "combined_f2", "f3_ic",
        "combined_f3", "f3_only",
    }  # fmt: skip
    assert not set(WEIGHTED_MODELS) & set(MODELS)
    assert not set(WEIGHTED_MODELS) & existing
    assert len({s.version for s in WEIGHTED_MODELS.values()}) == len(WEIGHTED_MODELS)


def test_categories_partition_us_combined_with_its_weights() -> None:
    members = [f for _, factors in US_COMBINED_CATEGORIES for f in factors]
    assert members == list(US_COMBINED.factors)
    weights = {c.factor: c.weight for c in US_COMBINED.components}
    for _, factors in US_COMBINED_CATEGORIES:
        assert all(weights[f] == 1 / len(factors) for f in factors)
    for s in WEIGHTED_MODELS.values():
        assert s.base is US_COMBINED and s.categories == US_COMBINED_CATEGORIES
        assert s.min_rows == 24 and s.window in (36, None)


def test_spec_and_history_validation() -> None:
    with pytest.raises(ValueError):
        spec(level="cluster")
    with pytest.raises(ValueError):
        WeightingSpec(
            "x@1", BASE, (("x", ("a", "b")),), "ic_weight", "category", "mean_ic"
        )
    with pytest.raises(ValueError):
        spec("cluster", "cluster", "rank_correlation", shrink=None, tau=None)
    days = monthly(2)
    with pytest.raises(ValueError):  # Realized on the formation session.
        ICHistory(days[:2], days[:2], np.zeros((2, 4)), np.zeros((2, 4, 4)), FACTORS)
    with pytest.raises(KeyError):
        weighting.ModelSchedule([]).at(days[0])


# --- 3 and 7. end to end on a synthetic snapshot ----------------------------------------------

PRICE = Composite(
    "t_price@1",
    (
        Component("momentum", 0.5, +1),
        Component("high_proximity", 0.5, +1),
        Component("volatility", 0.5, -1),
        Component("max_return", 0.5, -1),
        Component("reversal", 1.0, -1),
    ),
    min_coverage=0.6,
)
PRICE_SPEC = WeightingSpec(
    "t_price_icw@1",
    PRICE,
    (
        ("trend", ("momentum", "high_proximity")),
        ("risk", ("volatility", "max_return")),
        ("reversal", ("reversal",)),
    ),
    "ic_weight",
    "category",
    "mean_ic",
    window=6,
    min_rows=3,
    shrink=0.0,
)
STOCKS = 60
UNIVERSE = 40
GONE = "S07"  # Delisted in the middle of a month.


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    d = start
    while len(days) < count:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


DAYS = weekdays(date(2015, 1, 1), 500)  # About 23 months.
LAST_GONE = 349  # GONE's last row; listed until the next session.


def market() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(2024)
    drift = rng.normal(0.0003, 0.0006, STOCKS)
    vol = rng.uniform(0.01, 0.04, STOCKS)
    steps = rng.normal(drift, vol, (len(DAYS), STOCKS))
    return {f"S{i:02d}": 50 * np.exp(np.cumsum(steps[:, i])) for i in range(STOCKS)}


def make_snapshot(directory: Path, cut: int) -> Snapshot:
    """The synthetic market through session `cut` (an index into DAYS)."""
    days = DAYS[: cut + 1]
    paths = market()
    rows, features = [], []
    for i, d in enumerate(days):
        for symbol, px in paths.items():
            if symbol == GONE and i > LAST_GONE:
                continue
            price = Decimal(str(round(px[i], 4)))
            rows.append(
                DailyPrice(d, symbol, price, price, evidence="synthetic",
                           adjusted_close=float(px[i]))
            )  # fmt: skip
            size = (10 if symbol == GONE else 1) * (1 + int(symbol[1:]))
            cap = 1e9 * size * px[i] / px[0]
            features.append(Feature(symbol, MARKET_CAP, cap, producer._close_time(d)))
    following = DAYS[cut + 1] if cut + 1 < len(DAYS) else days[-1] + timedelta(days=3)
    gone_on = DAYS[LAST_GONE + 1]
    instruments = [
        Instrument(s, venue="nyse", buy_lot_size=1, settlement="t0", currency="USD",
                   delisted_on=gone_on if s == GONE else None)
        for s in paths
    ]  # fmt: skip
    return Snapshot.create(
        directory,
        sessions=days,
        next_session=following,
        instruments=instruments,
        daily=rows,
        features=features,
        close_times={d: producer._close_time(d) for d in days},
    )


ZERO = Policy(commission_ppm=0, minimum_commission=0, sell_stamp_duty_ppm=0,
              sse_transfer_fee_ppm=0, buy_cap_ppm=100_000, enforce_price_limits=False)  # fmt: skip


class Recording(MultiFactor):
    """Records the composite each rebalance actually used."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.used: dict[date, Composite] = {}

    def weights(self, session: date, closes: Any, caps: Any) -> dict[str, Decimal]:
        assert self.models is not None
        self.used[session] = self.models.at(session)
        return super().weights(session, closes, caps)


def run(snap: Snapshot) -> tuple[Any, weighting.ModelSchedule, Recording, ICHistory]:
    history = factor_ic.ic_history(snap, PRICE, UNIVERSE, min_stocks=10)
    rebalances = monthly_rebalance_sessions(snap.sessions, snap.next_session)
    models = weighting.schedule(PRICE_SPEC, history, rebalances)
    strategy = Recording(
        MultiFactorParams(universe_size=UNIVERSE, holdings=5, model=PRICE),
        rebalance_on=frozenset(rebalances),
        models=models,
    )
    result = backtest(snap, strategy, schedule="week_end", initial_cash=1_000_000,
                      policy=ZERO, detail=True)  # fmt: skip
    assert result.summary["status"] == "completed"
    return result, models, strategy, history


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    root = tmp_path_factory.mktemp("weighting")
    full = make_snapshot(root / "full", len(DAYS) - 1)
    rebalances = monthly_rebalance_sessions(full.sessions, full.next_session)
    cut_at = rebalances[20]
    cut = make_snapshot(root / "cut", DAYS.index(cut_at))
    return {"full": (full, *run(full)), "cut": (cut, *run(cut)), "c": cut_at}


def test_truncated_snapshot_gives_the_same_history_schedule_and_backtest(
    runs: dict[str, Any],
) -> None:
    c = runs["c"]
    _, full_result, full_models, _, full_history = runs["full"]
    _, cut_result, cut_models, _, cut_history = runs["cut"]
    assert DAYS[LAST_GONE] < c
    # History: the truncated snapshot has exactly the full one's rows realized by c.
    assert len(cut_history) >= 15
    assert cut_history.equals(full_history.as_of(c))
    assert len(full_history) > len(cut_history)
    # Schedule: identical at every rebalance through c, and weighted for several of them.
    cut_results = cut_models.results
    full_by_day = {r.decision: r for r in full_models.results}
    assert all(r.decision <= c for r in cut_results)
    assert all(same(r, full_by_day[r.decision]) for r in cut_results)
    assert sum(r.fallback is None for r in cut_results) >= 3
    assert len({tuple(r.weights.values()) for r in cut_results}) >= 2

    # Backtest: the same fills and equity through c's close.
    def through(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # `batch_id` hashes the snapshot id, which differs by construction.
        return [
            {k: v for k, v in r.items() if k != "batch_id"}
            for r in rows
            if date.fromisoformat(str(r["session"])) <= c
        ]

    assert through(cut_result.equity) == through(full_result.equity)
    assert through(cut_result.fills) == through(full_result.fills)
    assert len(through(full_result.fills)) > 20


def test_delisted_stock_counts_at_its_last_close(runs: dict[str, Any]) -> None:
    full = runs["full"][0]
    rebalances = monthly_rebalance_sessions(full.sessions, full.next_session)
    session, following = next(
        (a, b) for a, b in pairwise(rebalances) if a <= DAYS[LAST_GONE] < b
    )
    xs = factor_ic.cross_section(full, session, following, UNIVERSE, PRICE)
    px = market()[GONE]
    assert GONE in xs.index
    assert xs.loc[GONE, "forward"] == pytest.approx(
        px[LAST_GONE] / px[DAYS.index(session)] - 1
    )


def test_ic_run_and_backtest_use_the_same_weights(
    runs: dict[str, Any], tmp_path: Path
) -> None:
    snap, _, models, strategy, history = runs["full"]
    rows, _, ic_history, results = factor_ic.weighted_months(
        snap, PRICE_SPEC, UNIVERSE, min_stocks=10
    )
    assert ic_history.equals(history)
    path = tmp_path / "weights.csv"
    weighting.weights_frame(PRICE_SPEC, results).to_csv(path)
    written = pd.read_csv(path, keep_default_na=False)
    assert len(written) == len(rows) >= 18
    weighted = 0
    for row in written.to_dict("records"):
        day = date.fromisoformat(row["session"])
        used = {c.factor: c.weight for c in strategy.used[day].components}
        assert {f: row[f"w_{f}"] for f in PRICE_SPEC.factors} == {
            f: used[f] for f in PRICE_SPEC.factors
        }
        assert strategy.used[day] == models.at(day)
        weighted += row["fallback"] == ""
    assert weighted >= 5
    # The composite the IC run scores is the one the backtest ranks by.
    month = next(r for r in results if r.fallback is None)
    assert month.model == models.at(month.decision)
