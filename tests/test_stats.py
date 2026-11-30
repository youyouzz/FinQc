"""Probabilistic and deflated Sharpe ratio, and the probability of backtest overfitting."""

from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np
import pytest

from finqc.research.stats import (
    deflated_sharpe,
    expected_max_sharpe,
    pbo,
    probabilistic_sharpe,
    sharpe,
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
