"""Point-in-time weights for a composite from the factors' own history (F4 "weighting" family).

`docs/factor-loop/families/F4-组合方法.md` defines the methods. A weighted model is not a fixed
`Composite`: at every rebalance `d` its weights come from the monthly factor ICs and cross-
sectional rank correlations whose forward returns were fully realized by `d`'s close. Pure
functions on an `ICHistory` (numpy and pandas only); the history itself is built by
`finqc.research.factor_ic.ic_history` from the same snapshot the backtest runs on.

Look-ahead rule: row k of the history is formed at rebalance d_k and realized at d_{k+1}, when
its forward returns end. A decision at `d` may use only rows with `realized <= d`. The only way
`weights_at` reads the history is `ICHistory.as_of(d)`, which applies that rule.

Methods (each `WeightingSpec` field change needs a new version):

- `ic_weight`: R = max(mean IC, 0) (or max(mean / sd, 0) with `stat="ic_ir"`) per category or
  per factor over the last `window` complete rows; weights shrink by `shrink` toward the base
  weights. Negative ICs count as zero; directions never flip.
- `cluster`: average-linkage clusters of the mean rank correlation at threshold `tau`; each
  cluster one vote, split equally inside.
- `hrp`: hierarchical risk parity (Lopez de Prado 2016) on the covariance of the factors' IC
  series.

With fewer than `min_rows` complete rows (or no positive strength) the model is the base
composite's weights exactly.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from finqc.models.combine import US_COMBINED, Composite

Matrix = npt.NDArray[np.float64]


class ICHistory:
    """Monthly IC of each factor and the factors' rank correlation matrix, one row per rebalance.

    Rows are indexed by formation session (strictly increasing); `realized` is the session whose
    close ends the row's forward returns and must be later than the formation session. Treat it
    as immutable: weights read it only through `as_of`.
    """

    __slots__ = ("_corr", "_ic", "_realized", "_sessions", "factors")

    def __init__(
        self,
        sessions: Sequence[date],
        realized: Sequence[date],
        ic: npt.ArrayLike,
        correlations: npt.ArrayLike,
        factors: Sequence[str],
    ) -> None:
        self.factors = tuple(factors)
        self._sessions = tuple(sessions)
        self._realized = tuple(realized)
        n, k = len(self._sessions), len(self.factors)
        self._ic = np.array(ic, dtype=float).reshape(n, k)
        self._corr = np.array(correlations, dtype=float).reshape(n, k, k)
        if len(set(self.factors)) != k:
            raise ValueError("each factor may appear once")
        if len(self._realized) != n:
            raise ValueError("one realized session per row")
        if any(r <= s for s, r in zip(self._sessions, self._realized, strict=True)):
            raise ValueError("a row is realized after the session it is formed at")
        if any(b <= a for a, b in pairwise(self._sessions)):
            raise ValueError("sessions must be strictly increasing")
        self._ic.setflags(write=False)
        self._corr.setflags(write=False)

    def __len__(self) -> int:
        return len(self._sessions)

    def as_of(self, decision: date) -> ICHistory:
        """The rows whose forward returns were realized by `decision`'s close."""
        keep = [i for i, r in enumerate(self._realized) if r <= decision]
        return ICHistory(
            [self._sessions[i] for i in keep],
            [self._realized[i] for i in keep],
            self._ic[keep],
            self._corr[keep],
            self.factors,
        )

    def complete_rows(
        self, factors: Sequence[str] | None = None
    ) -> tuple[pd.DataFrame, Matrix]:
        """Rows where every factor has an IC: the IC table and the correlation matrices.

        Columns (and both matrix axes) follow `factors` when given, else `self.factors`.
        """
        names = list(self.factors if factors is None else factors)
        missing = set(names) - set(self.factors)
        if missing:
            raise ValueError(f"history lacks factors: {sorted(missing)}")
        cols = [self.factors.index(f) for f in names]
        ic = self._ic[:, cols]
        keep = ~np.isnan(ic).any(axis=1)
        table = pd.DataFrame(
            ic[keep],
            index=pd.Index(
                [s for s, k in zip(self._sessions, keep, strict=True) if k],
                name="session",
            ),
            columns=names,
        )
        corr = self._corr[keep][:, cols][:, :, cols]
        return table, corr

    def frame(self) -> pd.DataFrame:
        """Every row as a table (for writing `ic_history.csv`; weights use `as_of`)."""
        out = pd.DataFrame(
            self._ic,
            index=pd.Index(self._sessions, name="session"),
            columns=list(self.factors),
        )
        out.insert(0, "realized", self._realized)
        return out

    def equals(self, other: ICHistory) -> bool:
        """Same rows, factors and values (NaN equal to NaN)."""
        return (
            self.factors == other.factors
            and self._sessions == other._sessions
            and self._realized == other._realized
            and np.array_equal(self._ic, other._ic, equal_nan=True)
            and np.array_equal(self._corr, other._corr, equal_nan=True)
        )


METHODS = {
    "ic_weight": ({"category", "factor"}, {"mean_ic", "ic_ir"}),
    "cluster": ({"cluster"}, {"rank_correlation"}),
    "hrp": ({"factor"}, {"ic_covariance"}),
}


@dataclass(frozen=True)
class WeightingSpec:
    version: str
    base: Composite
    categories: tuple[tuple[str, tuple[str, ...]], ...]  # Category -> its factors.
    method: str  # One of `METHODS`.
    level: str  # "category", "factor" or "cluster".
    stat: str  # "mean_ic", "ic_ir", "rank_correlation" or "ic_covariance".
    window: int | None = 36  # Last complete rows used; None: all (expanding).
    min_rows: int = 24  # Fewer complete rows: the base weights.
    shrink: float | None = 0.5  # ic_weight: share of the base weights kept.
    tau: float | None = (
        None  # cluster: merge while the mean correlation is at least this.
    )

    def __post_init__(self) -> None:
        if self.method not in METHODS:
            raise ValueError(f"unknown method: {self.method}")
        levels, stats = METHODS[self.method]
        if self.level not in levels or self.stat not in stats:
            raise ValueError(f"{self.method} takes level {levels} and stat {stats}")
        members = [f for _, factors in self.categories for f in factors]
        if sorted(members) != sorted(self.base.factors):
            raise ValueError("categories must partition the base model's factors")
        weights = self.base_weights
        for _, factors in self.categories:
            if any(weights[f] != 1.0 / len(factors) for f in factors):
                raise ValueError("base weights must split 1 equally within a category")
        if self.min_rows < 2 or (
            self.window is not None and self.window < self.min_rows
        ):
            raise ValueError("need 2 <= min_rows <= window")
        if (self.method == "ic_weight") != (self.shrink is not None):
            raise ValueError("shrink is for ic_weight only")
        if self.shrink is not None and not 0 <= self.shrink <= 1:
            raise ValueError("shrink must be in [0, 1]")
        if (self.method == "cluster") != (self.tau is not None):
            raise ValueError("tau is for cluster only")

    @property
    def factors(self) -> tuple[str, ...]:
        return self.base.factors

    @property
    def base_weights(self) -> dict[str, float]:
        return {c.factor: c.weight for c in self.base.components if c.weight > 0}

    def describe(self) -> dict[str, Any]:
        """The spec as plain data (the base model by its version), for run summaries."""
        return {
            "version": self.version,
            "base": self.base.version,
            "categories": {name: list(factors) for name, factors in self.categories},
            "method": self.method,
            "level": self.level,
            "stat": self.stat,
            "window": self.window,
            "min_rows": self.min_rows,
            "shrink": self.shrink,
            "tau": self.tau,
        }


@dataclass(frozen=True)
class WeightResult:
    decision: date
    model: Composite
    rows: int  # Complete rows used (n).
    fallback: str | None  # Why the base weights were used, else None.
    weights: Mapping[str, float]  # w_f.
    groups: Mapping[str, float] | None = None  # W_c (category level).
    strength: Mapping[str, float] | None = None  # R per category or factor.
    clusters: tuple[tuple[str, ...], ...] | None = None


def weights_at(spec: WeightingSpec, history: ICHistory, decision: date) -> WeightResult:
    """The model at `decision`, from the rows realized by its close."""
    visible = history.as_of(decision)
    ic, corr = visible.complete_rows(spec.factors)
    if spec.window is not None:
        ic, corr = ic.iloc[-spec.window :], corr[-spec.window :]
    n = len(ic)
    if n < spec.min_rows:
        return _result(spec, decision, n, spec.base_weights, fallback="too_few_rows")
    if spec.method == "ic_weight":
        return _ic_weight(spec, decision, ic)
    if spec.method == "cluster":
        assert spec.tau is not None
        with np.errstate(invalid="ignore"):
            rho = np.nanmean(corr, axis=0)
        clusters = _average_linkage(rho, spec.tau)
        names = tuple(tuple(spec.factors[i] for i in c) for c in clusters)
        weights = {f: 1.0 / len(c) for c in names for f in c}
        return _result(spec, decision, n, weights, clusters=names)
    covariance = np.cov(ic.to_numpy(), rowvar=False, ddof=1)
    variance = np.diag(covariance)
    if not (np.isfinite(covariance).all() and (variance > 0).all()):
        return _result(spec, decision, n, spec.base_weights, fallback="degenerate")
    sd = np.sqrt(variance)
    rho = covariance / np.outer(sd, sd)
    distance = np.sqrt(np.clip(0.5 * (1 - rho), 0, None))
    raw = _hrp(covariance, _single_linkage_order(distance))
    total = sum(spec.base_weights.values())
    weights = dict(zip(spec.factors, raw * total / raw.sum(), strict=True))
    return _result(spec, decision, n, {f: float(w) for f, w in weights.items()})


def _ic_weight(spec: WeightingSpec, decision: date, ic: pd.DataFrame) -> WeightResult:
    assert spec.shrink is not None
    n = len(ic)
    base = pd.Series(spec.base_weights)
    if spec.level == "category":
        series = _category_ic(ic, spec.categories)
        target = pd.Series(1.0, index=series.columns)
    else:
        series, target = ic, base[ic.columns]
    strength = _strength(series, spec.stat)
    shrunk = _shrink(strength, target, spec.shrink)
    if shrunk is None:
        return _result(
            spec, decision, n, spec.base_weights, "no_positive_strength", None, strength
        )
    if spec.level == "factor":
        return _result(spec, decision, n, _floats(shrunk), strength=strength)
    weights = {
        f: float(shrunk[name]) / len(factors)
        for name, factors in spec.categories
        for f in factors
    }
    return _result(spec, decision, n, weights, None, _floats(shrunk), strength)


def _floats(series: pd.Series) -> dict[str, float]:
    return {str(k): float(v) for k, v in series.items()}


def _category_ic(
    ic: pd.DataFrame, categories: Sequence[tuple[str, Sequence[str]]]
) -> pd.DataFrame:
    """Each row's category IC: the plain mean of its members' ICs."""
    return pd.DataFrame(
        {name: ic[list(factors)].mean(axis=1) for name, factors in categories}
    )


def _strength(series: pd.DataFrame, stat: str) -> pd.Series:
    """R: mean (or mean / sd, ddof 1; 0 when sd is 0) over the rows, negatives cut to 0."""
    mean = series.mean()
    if stat == "ic_ir":
        sd = series.std(ddof=1)
        mean = (mean / sd).where(sd > 0, 0.0)
    return mean.clip(lower=0.0)


def _shrink(strength: pd.Series, target: pd.Series, shrink: float) -> pd.Series | None:
    """shrink * target + (1 - shrink) * Q with Q = sum(target) * R / sum(R); None if sum R = 0."""
    total = float(strength.sum())
    if not total > 0:
        return None
    q = float(target.sum()) * strength / total
    return shrink * target + (1 - shrink) * q


def _average_linkage(rho: Matrix, tau: float) -> list[list[int]]:
    """Agglomerative clusters of indices 0..n-1 on similarity `rho`, average linkage.

    Merge the two clusters whose mean cross-pair `rho` is largest while it is at least `tau`.
    Ties go to the smallest (first index of A, first index of B). Clusters come ordered by their
    first index, members ascending.
    """
    clusters = [[i] for i in range(len(rho))]
    while len(clusters) > 1:
        best: tuple[float, int, int] | None = None
        for a in range(len(clusters)):
            for b in range(a + 1, len(clusters)):
                sim = float(rho[np.ix_(clusters[a], clusters[b])].mean())
                if not np.isnan(sim) and (best is None or sim > best[0]):
                    best = (sim, a, b)
        if best is None or best[0] < tau:
            break
        _, a, b = best
        merged = sorted(clusters[a] + clusters[b])
        clusters = sorted(
            [c for i, c in enumerate(clusters) if i not in (a, b)] + [merged]
        )
    return clusters


def _single_linkage_order(distance: Matrix) -> list[int]:
    """Leaf order of the single-linkage tree on `distance` (quasi-diagonalization).

    Leaves are 0..n-1 and new clusters n, n+1, ...; each step merges the closest pair (ties: the
    smallest id pair), the smaller id becoming the left child. The order expands the tree from
    the root, left before right.
    """
    n = len(distance)
    members: dict[int, list[int]] = {i: [i] for i in range(n)}
    children: dict[int, tuple[int, int]] = {}
    active = list(range(n))
    while len(active) > 1:
        best: tuple[float, int, int] | None = None
        for i, a in enumerate(active):
            for b in active[i + 1 :]:
                d = float(distance[np.ix_(members[a], members[b])].min())
                if best is None or d < best[0]:
                    best = (d, a, b)
        assert best is not None
        _, a, b = best
        node = n + len(children)
        children[node] = (a, b)
        members[node] = members[a] + members[b]
        active = [x for x in active if x not in (a, b)] + [node]

    def leaves(node: int) -> list[int]:
        if node < n:
            return [node]
        left, right = children[node]
        return leaves(left) + leaves(right)

    return leaves(active[0]) if active else []


def _cluster_variance(covariance: Matrix, items: Sequence[int]) -> float:
    """Variance of the inverse-variance portfolio of `items`."""
    sub = covariance[np.ix_(items, items)]
    ivp = 1 / np.diag(sub)
    ivp /= ivp.sum()
    return float(ivp @ sub @ ivp)


def _hrp(covariance: Matrix, order: Sequence[int]) -> Matrix:
    """Recursive bisection (Lopez de Prado 2016) along `order`; weights by index, summing to 1."""
    weights = np.ones(len(covariance))
    segments = [list(order)]
    while segments:
        segments = [
            seg[lo:hi]
            for seg in segments
            for lo, hi in ((0, len(seg) // 2), (len(seg) // 2, len(seg)))
            if len(seg) > 1
        ]
        for i in range(0, len(segments), 2):
            first, second = segments[i], segments[i + 1]
            v1 = _cluster_variance(covariance, first)
            v2 = _cluster_variance(covariance, second)
            alpha = 1 - v1 / (v1 + v2)
            weights[first] *= alpha
            weights[second] *= 1 - alpha
    return weights


def _result(
    spec: WeightingSpec,
    decision: date,
    rows: int,
    weights: Mapping[str, float],
    fallback: str | None = None,
    groups: Mapping[str, float] | None = None,
    strength: pd.Series | None = None,
    clusters: tuple[tuple[str, ...], ...] | None = None,
) -> WeightResult:
    weights = {f: float(weights[f]) for f in spec.factors}
    return WeightResult(
        decision=decision,
        model=spec.base.reweighted(weights, spec.version),
        rows=rows,
        fallback=fallback,
        weights=weights,
        groups=None if groups is None else {k: float(v) for k, v in groups.items()},
        strength=None
        if strength is None
        else {str(k): float(v) for k, v in strength.items()},
        clusters=clusters,
    )


class ModelSchedule:
    """The weighted model per rebalance session, computed before the backtest runs."""

    def __init__(self, results: Iterable[WeightResult]) -> None:
        self._results = {r.decision: r for r in results}

    def at(self, session: date) -> Composite:
        """The model to use at `session`; a session not in the schedule is an error."""
        if session not in self._results:
            raise KeyError(f"no weighted model scheduled for {session}")
        return self._results[session].model

    @property
    def results(self) -> list[WeightResult]:
        return [self._results[d] for d in sorted(self._results)]

    @property
    def factors(self) -> set[str]:
        """Every factor any scheduled model gives a positive weight."""
        return {f for r in self._results.values() for f in r.model.factors}


def schedule(
    spec: WeightingSpec, history: ICHistory, decisions: Iterable[date]
) -> ModelSchedule:
    """`weights_at` at each decision."""
    return ModelSchedule(weights_at(spec, history, d) for d in decisions)


def weights_frame(spec: WeightingSpec, results: Iterable[WeightResult]) -> pd.DataFrame:
    """One row per decision: rows used, fallback, w_f, and W_c, R or cluster numbers."""
    names = [name for name, _ in spec.categories]
    records = []
    for r in results:
        row: dict[str, Any] = {
            "session": r.decision,
            "rows": r.rows,
            "fallback": r.fallback or "",
        }
        row.update({f"w_{f}": w for f, w in r.weights.items()})
        if spec.level == "category":
            row.update({f"W_{c}": (r.groups or {}).get(c, np.nan) for c in names})
        if spec.method == "ic_weight":
            keys = names if spec.level == "category" else list(spec.factors)
            row.update({f"R_{k}": (r.strength or {}).get(k, np.nan) for k in keys})
        if spec.method == "cluster":
            number = {f: i for i, c in enumerate(r.clusters or ()) for f in c}
            row["clusters"] = len(r.clusters) if r.clusters else np.nan
            row.update({f"cluster_{f}": number.get(f, np.nan) for f in spec.factors})
        records.append(row)
    return pd.DataFrame(records).set_index("session")


def _range(values: pd.Series) -> dict[str, float]:
    return {
        "min": float(values.min()),
        "max": float(values.max()),
        "mean": float(values.mean()),
    }


def weighting_path(
    spec: WeightingSpec, results: Sequence[WeightResult]
) -> dict[str, Any]:
    """Summary of the weights over the decisions (section 9 of the F4 plan).

    Ranges, floors, changes and partitions are over the decisions not on the base fallback;
    `first_change` is the move from the base weights to the first weighted decision.
    """
    ordered = sorted(results, key=lambda r: r.decision)
    weighted = [r for r in ordered if r.fallback is None]
    out: dict[str, Any] = {
        "decisions": len(ordered),
        "first_weighted": str(weighted[0].decision) if weighted else None,
        "last_weighted": str(weighted[-1].decision) if weighted else None,
        "fallbacks": dict(Counter(r.fallback for r in ordered if r.fallback)),
    }
    if not weighted:
        return out
    frame = pd.DataFrame(
        [r.weights for r in ordered], index=[r.decision for r in ordered]
    )
    share = frame.div(frame.sum(axis=1), axis=0)
    change = 0.5 * share.diff().abs().sum(axis=1)
    is_weighted = pd.Series([r.fallback is None for r in ordered], index=frame.index)
    both = is_weighted & is_weighted.shift(1, fill_value=False)
    first = weighted[0].decision
    out["first_change"] = (
        float(change[first]) if ordered[0] is not weighted[0] else None
    )
    out["weight_change"] = _range(change[both]) if both.any() else None
    used = frame[is_weighted]
    total = used.sum(axis=1)
    out["effective_factors"] = _range(total**2 / (used**2).sum(axis=1))
    out["factor_weights"] = {f: _range(used[f]) for f in used.columns}
    if spec.level == "category":
        groups = pd.DataFrame([r.groups for r in weighted])
        out["category_weights"] = {c: _range(groups[c]) for c in groups.columns}
    if spec.method == "ic_weight":
        strength = pd.DataFrame([r.strength for r in weighted])
        floor = (strength == 0).sum()
        out["at_floor"] = {
            "floor": "shrink * base weight (R = 0)",
            "months": {k: int(v) for k, v in floor.items()},
            "share": {k: float(v) / len(weighted) for k, v in floor.items()},
            "months_from_2013": {
                k: int(((strength[k] == 0) & _from_2013(weighted)).sum())
                for k in strength.columns
            },
            "weighted_from_2013": int(_from_2013(weighted).sum()),
        }
    if spec.method == "cluster":
        partitions = [r.clusters for r in weighted]
        counts = pd.Series([len(p or ()) for p in partitions])
        common, times = Counter(partitions).most_common(1)[0]
        out["clusters"] = {
            "count": _range(counts),
            "partition_changes": sum(a != b for a, b in pairwise(partitions)),
            "most_common": [list(c) for c in common or ()],
            "most_common_months": times,
        }
    return out


def _from_2013(results: Sequence[WeightResult]) -> pd.Series:
    """Whether each decision is on or after 2013-01-01."""
    return pd.Series([r.decision >= date(2013, 1, 1) for r in results])


# `us_combined@1`'s five families, in its factor order.
US_COMBINED_CATEGORIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "value",
        (
            "book_to_price",
            "earnings_yield",
            "sales_to_price",
            "cash_flow_yield",
            "ebit_to_ev",
        ),
    ),
    ("quality", ("gross_profitability", "roe", "accruals")),
    ("investment", ("asset_growth", "share_growth")),
    ("momentum", ("momentum", "high_proximity")),
    ("low_risk", ("volatility", "max_return")),
)


def _combined(
    version: str,
    method: str,
    level: str,
    stat: str,
    window: int | None = 36,
    shrink: float | None = 0.5,
    tau: float | None = None,
) -> WeightingSpec:
    return WeightingSpec(
        version,
        US_COMBINED,
        US_COMBINED_CATEGORIES,
        method,
        level,
        stat,
        window=window,
        min_rows=24,
        shrink=shrink,
        tau=tau,
    )


WEIGHTED_MODELS = {
    "combined_icw": _combined("us_combined_icw@1", "ic_weight", "category", "mean_ic"),
    "combined_icw_pure": _combined(
        "us_combined_icw_pure@1", "ic_weight", "category", "mean_ic", shrink=0.0
    ),
    "combined_icir": _combined("us_combined_icir@1", "ic_weight", "category", "ic_ir"),
    "combined_icw_factor": _combined(
        "us_combined_icw_factor@1", "ic_weight", "factor", "mean_ic"
    ),
    "combined_icw_exp": _combined(
        "us_combined_icw_exp@1", "ic_weight", "category", "mean_ic", window=None
    ),
    "combined_cluster": _combined(
        "us_combined_cluster@1",
        "cluster",
        "cluster",
        "rank_correlation",
        shrink=None,
        tau=0.40,
    ),
    "combined_hrp": _combined(
        "us_combined_hrp@1", "hrp", "factor", "ic_covariance", shrink=None
    ),
}
