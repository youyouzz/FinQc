"""Statistics for judging backtests: probabilistic and deflated Sharpe ratio, and PBO.

- `probabilistic_sharpe` (Bailey & López de Prado 2012): probability that the true Sharpe ratio
  exceeds a benchmark, given the sample's length, skewness and kurtosis.
- `deflated_sharpe` (Bailey & López de Prado 2014): the same probability against the Sharpe ratio
  the best of `n` unskilled trials would reach by luck, so trying many variants is paid for.
- `pbo` (Bailey, Borwein, López de Prado & Zhu 2017, combinatorially symmetric cross-validation):
  the share of in-sample/out-of-sample splits in which the in-sample winner among the trials ranks
  in the bottom half out of sample.

Sharpe ratios here are per period (not annualized); returns are simple per-period returns.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from itertools import combinations
from statistics import NormalDist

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
