"""Statistics for judging backtests: probabilistic and deflated Sharpe ratio, and PBO.

- `probabilistic_sharpe` (Bailey & López de Prado 2012): probability that the true Sharpe ratio
  exceeds a benchmark, given the sample's length, skewness and kurtosis.
- `deflated_sharpe` (Bailey & López de Prado 2014): the same probability against the Sharpe ratio
  the best of `n` unskilled trials would reach by luck, so trying many variants is paid for.
- `pbo` (Bailey, Borwein, López de Prado & Zhu 2017, combinatorially symmetric cross-validation):
  the share of in-sample/out-of-sample splits in which the in-sample winner among the trials ranks
  in the bottom half out of sample.
- `sharpe_difference_interval` (Politis & Romano 1994 stationary bootstrap, or the circular block
  bootstrap of Politis & Romano 1992; paired resampling as in Ledoit & Wolf 2008): a confidence
  interval for the annualized Sharpe difference of two strategies measured on the same days.
- `cagr_difference_interval` (same paired block bootstrap): a confidence interval for the
  difference in annualized return (CAGR) of two series measured on the same days, e.g. a strategy
  and SPY (candidate gate 1 of `docs/fundamental-loop/README.md`).
- `optimal_block_length` (Politis & White 2004, corrected by Patton, Politis & White 2009): the
  automatic block length for the stationary bootstrap.

Sharpe ratios here are per period (not annualized), except where a name or field says annual;
returns are simple per-period returns. CAGR here is per trading period:
`prod(1 + r) ** (periods_per_year / n) - 1` for `n` returns.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations
from statistics import NormalDist
from typing import Literal

import numpy as np

EULER_GAMMA = 0.5772156649015329
_NORMAL = NormalDist()


def sharpe(returns: Sequence[float] | np.ndarray) -> float:
    r = np.asarray(returns, dtype=float)
    sd = r.std(ddof=1)
    return float(r.mean() / sd) if sd > 0 else float("nan")


def probabilistic_sharpe(
    returns: Sequence[float] | np.ndarray, benchmark: float = 0.0
) -> float:
    """P(true per-period Sharpe > `benchmark`)."""
    r = np.asarray(returns, dtype=float)
    n = len(r)
    sr = sharpe(r)
    centered = r - r.mean()
    sd = r.std(ddof=0)
    skew = float((centered**3).mean() / sd**3)
    kurt = float(
        (centered**4).mean() / sd**4
    )  # Raw kurtosis: 3 for a normal distribution.
    denominator = math.sqrt(1 - skew * sr + (kurt - 1) / 4 * sr**2)
    return _NORMAL.cdf((sr - benchmark) * math.sqrt(n - 1) / denominator)


def expected_max_sharpe(n_trials: int, sharpe_variance: float) -> float:
    """Expected largest per-period Sharpe among `n_trials` trials whose true Sharpe is zero."""
    if n_trials < 2:
        return 0.0
    z1 = _NORMAL.inv_cdf(1 - 1 / n_trials)
    z2 = _NORMAL.inv_cdf(1 - 1 / (n_trials * math.e))
    return math.sqrt(sharpe_variance) * ((1 - EULER_GAMMA) * z1 + EULER_GAMMA * z2)


def deflated_sharpe(
    returns: Sequence[float] | np.ndarray, trial_sharpes: Sequence[float]
) -> tuple[float, float]:
    """(DSR, the luck benchmark): PSR against the expected best Sharpe of the trials."""
    variance = float(np.var(trial_sharpes, ddof=1)) if len(trial_sharpes) > 1 else 0.0
    threshold = expected_max_sharpe(len(trial_sharpes), variance)
    return probabilistic_sharpe(returns, threshold), threshold


def pbo(matrix: np.ndarray, blocks: int = 16) -> dict[str, float]:
    """Probability of backtest overfitting for a (periods x trials) return matrix.

    The periods are cut into `blocks` contiguous blocks; every way of choosing half of them as
    the in-sample set is tried. For each, the trial with the best in-sample Sharpe is ranked out
    of sample; PBO is the share of splits where its out-of-sample rank is at or below the median
    (logit <= 0).
    """
    if blocks % 2 or blocks < 2:
        raise ValueError("blocks must be an even number >= 2")
    periods, trials = matrix.shape
    if trials < 2:
        raise ValueError("need at least two trials")
    cuts = np.array_split(np.arange(periods), blocks)
    logits = []
    for chosen in combinations(range(blocks), blocks // 2):
        inside = np.concatenate([cuts[i] for i in chosen])
        outside = np.concatenate([cuts[i] for i in range(blocks) if i not in chosen])
        is_sr = _column_sharpe(matrix[inside])
        oos_sr = _column_sharpe(matrix[outside])
        best = int(np.nanargmax(is_sr))
        rank = (
            (oos_sr < oos_sr[best]).sum()
            + 0.5 * ((oos_sr == oos_sr[best]).sum() - 1)
            + 1
        )
        omega = rank / (trials + 1)
        logits.append(math.log(omega / (1 - omega)))
    values = np.array(logits)
    return {
        "pbo": float((values <= 0).mean()),
        "median_logit": float(np.median(values)),
        "splits": len(values),
    }


def _column_sharpe(block: np.ndarray) -> np.ndarray:
    sd = block.std(axis=0, ddof=1)
    return np.where(sd > 0, block.mean(axis=0) / np.where(sd > 0, sd, 1), np.nan)


@dataclass(frozen=True)
class SharpeDifference:
    """Annualized `SR_a - SR_b` with a block bootstrap percentile interval."""

    difference: float
    lower: float
    upper: float
    confidence: float
    std_error: float  # Standard deviation of the bootstrap differences.
    block_length: float
    replications: int
    method: str
    periods: int


def optimal_block_length(series: Sequence[float] | np.ndarray) -> float:
    """Stationary-bootstrap block length for one series (Politis & White 2004; Patton et al. 2009).

    The bandwidth `m` is the first lag after which `K_N = max(5, ceil(sqrt(log10 n)))` consecutive
    autocorrelations are all within `2 * sqrt(log10(n) / n)`; with `M = 2m` and the flat-top
    (trapezoid) kernel, `b = (2 G^2 / D)^(1/3) n^(1/3)`, where `G = sum lambda(k/M) |k| R(k)` and
    `D = 2 g(0)^2`, `g(0) = sum lambda(k/M) R(k)` (the 2009 correction of D). The result is
    clipped to `[1, min(3 sqrt(n), n / 3)]`, the cap used by the authors' code.
    """
    x = np.asarray(series, dtype=float)
    n = len(x)
    if n < 4:
        return 1.0
    eps = x - x.mean()
    acv0 = float(eps @ eps) / n
    if acv0 <= 0:
        return 1.0
    kn = max(5, math.ceil(math.sqrt(math.log10(n))))
    m_max = min(math.ceil(math.sqrt(n)) + kn, n - 1)
    acv = np.array(
        [acv0] + [float(eps[k:] @ eps[: n - k]) / n for k in range(1, m_max + 1)]
    )
    significant = np.abs(acv[1:] / acv0) >= 2 * math.sqrt(math.log10(n) / n)
    m = None
    for start in range(m_max - kn + 1):  # Lags start+1 .. start+kn all insignificant.
        if not significant[start : start + kn].any():
            m = start
            break
    if m is None:  # No quiet run: fall back to the last significant lag.
        m = int(np.flatnonzero(significant)[-1]) + 1
    big_m = min(2 * m, m_max)
    k = np.arange(1, big_m + 1)
    weights = np.where(k / max(big_m, 1) <= 0.5, 1.0, 2 * (1 - k / max(big_m, 1)))
    g = float(np.sum(2 * weights * k * acv[1 : big_m + 1]))
    long_run = acv0 + float(np.sum(2 * weights * acv[1 : big_m + 1]))
    if g == 0 or long_run <= 0:
        return 1.0
    b = (2 * g**2 / (2 * long_run**2)) ** (1 / 3) * n ** (1 / 3)
    return float(min(max(b, 1.0), math.ceil(min(3 * math.sqrt(n), n / 3))))


def bootstrap_indices(
    n: int,
    replications: int,
    block_length: float,
    rng: np.random.Generator,
    method: Literal["stationary", "circular"] = "stationary",
) -> np.ndarray:
    """(replications x n) resampled positions in `range(n)`, wrapping around the end.

    Stationary: each position starts a new block with probability `1 / block_length` (geometric
    block lengths with that mean), otherwise continues the previous one. Circular: blocks of fixed
    length `round(block_length)`. Every block starts at a uniformly drawn position.
    """
    positions = np.arange(n)
    if method == "stationary":
        new = rng.random((replications, n)) < 1 / block_length
    elif method == "circular":
        new = np.broadcast_to(
            positions % max(round(block_length), 1) == 0, (replications, n)
        )
    else:
        raise ValueError("method must be stationary or circular")
    new = new.copy()
    new[:, 0] = True
    block_start = np.maximum.accumulate(np.where(new, positions, 0), axis=1)
    starts = rng.integers(0, n, size=(replications, n))
    first = np.take_along_axis(starts, block_start, axis=1)
    return (first + positions - block_start) % n


def sharpe_difference_interval(
    a: Sequence[float] | np.ndarray,
    b: Sequence[float] | np.ndarray,
    *,
    block_length: float | None = None,
    replications: int = 2000,
    confidence: float = 0.90,
    periods_per_year: int = 252,
    method: Literal["stationary", "circular"] = "stationary",
    seed: int = 20261214,
    chunk: int = 250,
) -> SharpeDifference:
    """Annualized Sharpe difference `SR_a - SR_b` of two paired return series, with a block
    bootstrap percentile interval.

    Both series are resampled with the same day indices, so their correlation and any serial
    dependence within blocks are kept (Ledoit & Wolf 2008 bootstrap the pair the same way; this
    is their plain percentile interval, not their studentized one). The annual Sharpe ratio is
    the daily one times `sqrt(periods_per_year)`.

    `block_length=None` picks it automatically: the largest Politis-White length among `a`, `b`,
    `a^2` and `b^2`. A Sharpe ratio depends on means and variances, and daily returns are close
    to serially uncorrelated but their squares are not (volatility clustering), so the squares
    usually set the length; taking the largest errs towards wider intervals. `block_length=1`
    with the stationary method is the ordinary i.i.d. bootstrap.

    Replications are done in chunks of `chunk` to bound memory (each chunk holds a few
    `chunk x n` arrays). The fixed `seed` makes the interval reproducible.
    """
    x = np.asarray(a, dtype=float)
    y = np.asarray(b, dtype=float)
    if x.shape != y.shape or x.ndim != 1:
        raise ValueError("a and b must be 1-D series of the same length")
    if not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError("returns must be finite")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be in (0, 1)")
    n = len(x)
    if n < 3:
        raise ValueError("need at least three periods")
    if block_length is None:
        block_length = max(optimal_block_length(s) for s in (x, y, x**2, y**2))
    if block_length < 1:
        raise ValueError("block_length must be >= 1")
    scale = math.sqrt(periods_per_year)
    point = (sharpe(x) - sharpe(y)) * scale
    rng = np.random.default_rng(seed)
    draws = []
    for done in range(0, replications, chunk):
        size = min(chunk, replications - done)
        idx = bootstrap_indices(n, size, block_length, rng, method)
        draws.append((_row_sharpe(x[idx]) - _row_sharpe(y[idx])) * scale)
    values = np.concatenate(draws)
    tail = (1 - confidence) / 2
    lower, upper = np.nanquantile(values, [tail, 1 - tail])
    return SharpeDifference(
        difference=point,
        lower=float(lower),
        upper=float(upper),
        confidence=confidence,
        std_error=float(np.nanstd(values, ddof=1)),
        block_length=float(block_length),
        replications=replications,
        method=method,
        periods=n,
    )


@dataclass(frozen=True)
class CagrDifference:
    """`CAGR_a - CAGR_b` (fractions, e.g. 0.01 = 1 pp) with a block bootstrap percentile
    interval."""

    difference: float
    cagr_a: float
    cagr_b: float
    lower: float
    upper: float
    confidence: float
    std_error: float  # Standard deviation of the bootstrap differences.
    block_length: float
    replications: int
    method: str
    periods: int


def cagr(returns: Sequence[float] | np.ndarray, periods_per_year: int = 252) -> float:
    """Annualized return of simple per-period returns: `prod(1 + r) ** (ppy / n) - 1`."""
    r = np.asarray(returns, dtype=float)
    return math.expm1(float(np.log1p(r).sum()) * periods_per_year / len(r))


def cagr_difference_interval(
    a: Sequence[float] | np.ndarray,
    b: Sequence[float] | np.ndarray,
    *,
    block_length: float | None = None,
    replications: int = 2000,
    confidence: float = 0.90,
    periods_per_year: int = 252,
    method: Literal["stationary", "circular"] = "stationary",
    seed: int = 20261214,
    chunk: int = 250,
) -> CagrDifference:
    """Annualized-return difference `CAGR_a - CAGR_b` of two paired simple-return series, with a
    block bootstrap percentile interval.

    Resampling is the same as `sharpe_difference_interval`: both series with the same day
    indices, in blocks (stationary or circular), in chunks of `chunk` replications, with a fixed
    `seed`. Each replication's CAGR is `expm1(sum(log1p(r)) * periods_per_year / n)`.

    `block_length=None` picks it automatically, the same way as for the Sharpe difference: the
    largest Politis-White length among `a`, `b`, `a^2` and `b^2` (a compounded return depends on
    the mean and, through volatility drag, on the variance, so the squares matter too).
    """
    x = np.asarray(a, dtype=float)
    y = np.asarray(b, dtype=float)
    if x.shape != y.shape or x.ndim != 1:
        raise ValueError("a and b must be 1-D series of the same length")
    if not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError("returns must be finite")
    if (x <= -1).any() or (y <= -1).any():
        raise ValueError("returns must be above -100%")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be in (0, 1)")
    if replications < 2 or chunk < 1:
        raise ValueError("need at least two replications and a positive chunk")
    n = len(x)
    if n < 3:
        raise ValueError("need at least three periods")
    if block_length is None:
        block_length = max(optimal_block_length(s) for s in (x, y, x**2, y**2))
    if block_length < 1:
        raise ValueError("block_length must be >= 1")
    lx, ly = np.log1p(x), np.log1p(y)
    scale = periods_per_year / n
    cagr_a, cagr_b = cagr(x, periods_per_year), cagr(y, periods_per_year)
    rng = np.random.default_rng(seed)
    draws = []
    for done in range(0, replications, chunk):
        size = min(chunk, replications - done)
        idx = bootstrap_indices(n, size, block_length, rng, method)
        draws.append(
            np.expm1(lx[idx].sum(axis=1) * scale)
            - np.expm1(ly[idx].sum(axis=1) * scale)
        )
    values = np.concatenate(draws)
    tail = (1 - confidence) / 2
    lower, upper = np.quantile(values, [tail, 1 - tail])
    return CagrDifference(
        difference=cagr_a - cagr_b,
        cagr_a=cagr_a,
        cagr_b=cagr_b,
        lower=float(lower),
        upper=float(upper),
        confidence=confidence,
        std_error=float(np.std(values, ddof=1)),
        block_length=float(block_length),
        replications=replications,
        method=method,
        periods=n,
    )


def _row_sharpe(rows: np.ndarray) -> np.ndarray:
    sd = rows.std(axis=1, ddof=1)
    return np.where(sd > 0, rows.mean(axis=1) / np.where(sd > 0, sd, 1), np.nan)
