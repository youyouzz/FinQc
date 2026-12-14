"""Probabilistic and deflated Sharpe ratio, the probability of backtest overfitting, and the block
bootstrap interval for a Sharpe difference."""

from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np
import pytest

from finqc.research.stats import (
    bootstrap_indices,
    deflated_sharpe,
    expected_max_sharpe,
    optimal_block_length,
    pbo,
    probabilistic_sharpe,
    sharpe,
    sharpe_difference_interval,
)

rng = np.random.default_rng(42)


def test_psr_matches_the_normal_formula() -> None:
    r = rng.normal(0.001, 0.01, 2000)
    sr = sharpe(r)
    centered = r - r.mean()
    skew = (centered**3).mean() / r.std() ** 3
    kurt = (centered**4).mean() / r.std() ** 4
    expected = NormalDist().cdf(
        sr * math.sqrt(1999) / math.sqrt(1 - skew * sr + (kurt - 1) / 4 * sr**2)
    )
    assert probabilistic_sharpe(r) == pytest.approx(expected)
    assert probabilistic_sharpe(r, benchmark=sr) == pytest.approx(0.5)


def test_expected_max_sharpe_matches_simulation() -> None:
    trials, periods = 20, 500
    maxima = [
        max(sharpe(rng.normal(0, 1, periods)) for _ in range(trials))
        for _ in range(300)
    ]
    assert expected_max_sharpe(trials, 1 / periods) == pytest.approx(
        np.mean(maxima), rel=0.1
    )
    assert expected_max_sharpe(1, 1.0) == 0.0


def test_deflation_costs_more_with_more_trials() -> None:
    r = rng.normal(0.0008, 0.01, 2500)
    few, _ = deflated_sharpe(r, [0.05, 0.06, 0.07])
    many, threshold = deflated_sharpe(r, list(rng.normal(0.05, 0.02, 50)))
    assert many < few <= probabilistic_sharpe(r)
    assert threshold > 0


def test_pbo_is_high_for_noise_and_low_for_a_real_edge() -> None:
    noise = rng.normal(0, 0.01, (960, 10))
    assert 0.3 < pbo(noise, blocks=8)["pbo"] < 0.7
    edge = noise.copy()
    edge[:, 0] += 0.004
    result = pbo(edge, blocks=8)
    assert result["pbo"] < 0.05 and result["splits"] == 70
    with pytest.raises(ValueError):
        pbo(noise, blocks=5)


def _paired(
    n: int = 2500, edge: float = 0.0, seed: int = 7
) -> tuple[np.ndarray, np.ndarray]:
    """A baseline and a correlated candidate whose daily mean is `edge` higher."""
    local = np.random.default_rng(seed)
    base = local.normal(0.0004, 0.01, n)
    cand = 0.8 * base + local.normal(0.0001 + edge, 0.006, n)
    return cand, base


def test_sharpe_difference_of_a_series_with_itself_is_zero() -> None:
    a, _ = _paired()
    result = sharpe_difference_interval(a, a, block_length=21)
    assert result.difference == 0
    assert result.lower <= 0 <= result.upper
    auto = sharpe_difference_interval(a, a)
    assert auto.lower <= 0 <= auto.upper and auto.block_length >= 1


def test_a_clearly_better_series_has_an_interval_above_zero() -> None:
    cand, base = _paired(edge=0.0015)
    result = sharpe_difference_interval(cand, base)
    assert result.difference == pytest.approx(
        (sharpe(cand) - sharpe(base)) * math.sqrt(252)
    )
    assert 0 < result.lower < result.difference < result.upper
    assert result.replications == 2000 and result.confidence == 0.90
    worse = sharpe_difference_interval(base, cand)
    assert worse.upper < 0


def test_the_interval_is_reproducible_with_a_fixed_seed() -> None:
    cand, base = _paired(edge=0.0002)
    first = sharpe_difference_interval(cand, base, block_length=10)
    assert sharpe_difference_interval(cand, base, block_length=10) == first
    other = sharpe_difference_interval(cand, base, block_length=10, seed=1)
    assert other.lower != first.lower
    # Chunking changes memory use, not the draws' distribution: same width within noise.
    chunked = sharpe_difference_interval(cand, base, block_length=10, chunk=97)
    assert chunked.std_error == pytest.approx(first.std_error, rel=0.1)


def test_block_length_one_is_the_iid_bootstrap() -> None:
    idx = bootstrap_indices(1000, 200, 1.0, np.random.default_rng(0))
    # Every position starts a new block: consecutive picks are independent, so a pick follows
    # its predecessor about 1/n of the time, not (1 - 1/b) of the time.
    follows = (np.diff(idx, axis=1) % 1000 == 1).mean()
    assert follows < 0.005
    long_blocks = bootstrap_indices(1000, 200, 20.0, np.random.default_rng(0))
    assert (np.diff(long_blocks, axis=1) % 1000 == 1).mean() == pytest.approx(
        0.95, abs=0.01
    )
    circular = bootstrap_indices(100, 5, 10.0, np.random.default_rng(0), "circular")
    assert ((np.diff(circular, axis=1) % 100 == 1).sum(axis=1) == 90).all()
    # With i.i.d. data the b = 1 standard error matches the asymptotic one (Memmel 2003).
    cand, base = _paired(n=3000)
    result = sharpe_difference_interval(cand, base, block_length=1)
    sa, sb = sharpe(cand), sharpe(base)
    rho = np.corrcoef(cand, base)[0, 1]
    variance = (2 - 2 * rho + 0.5 * (sa**2 + sb**2 - 2 * sa * sb * rho**2)) / 3000
    assert result.std_error == pytest.approx(math.sqrt(variance * 252), rel=0.1)


def test_optimal_block_length_follows_dependence() -> None:
    local = np.random.default_rng(5)
    assert optimal_block_length(local.normal(size=3000)) < 3
    n, phi = 5000, 0.5
    shocks = local.normal(size=n)
    ar = np.zeros(n)
    for t in range(1, n):
        ar[t] = phi * ar[t - 1] + shocks[t]
    # AR(1) theory for the stationary bootstrap: (2 phi / (1 - phi^2))^(2/3) n^(1/3).
    expected = (2 * phi / (1 - phi**2)) ** (2 / 3) * n ** (1 / 3)
    assert optimal_block_length(ar) == pytest.approx(expected, rel=0.25)
    assert optimal_block_length(np.ones(100)) == 1.0


def test_sharpe_difference_rejects_bad_input() -> None:
    a, b = _paired(n=100)
    with pytest.raises(ValueError):
        sharpe_difference_interval(a, b[:-1])
    with pytest.raises(ValueError):
        sharpe_difference_interval(a, b, block_length=0.5)
    with pytest.raises(ValueError):
        sharpe_difference_interval(a, b, confidence=1.0)
