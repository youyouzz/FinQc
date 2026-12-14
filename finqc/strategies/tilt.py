"""`cap_tilt_qp@1`: market-cap weights tilted by gross profitability and net buybacks.

Plan: `docs/fundamental-loop/directions/D2-盈利回购倾斜.md` (计划, 第 2 节). Pure functions with no
engine dependency. At a rebalance, each stock of the universe gets

    z = mean of the chosen scores (`profitability_score@1` for "gp", `buyback_score@1` for
        "buyback"; each in [-1, 1], 0 when missing or, for "gp", a `financial_proxy@1` stock)
    m = min(max(1 + k * z, 0.25), 2.5)

and the weights are `cap_weight@1` on cap * m (`portfolio.cap_weights`, no per-name cap), summing
to `invested`. With k = 0 every m is exactly 1 and the weights are the plain cap weights.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pandas as pd

from finqc.features.tilt_scores import (
    BUYBACK_SCORE,
    DEFAULT_FINANCIALS_RATIO,
    FINANCIAL_PROXY,
    PROFITABILITY_SCORE,
    buyback_score,
    financial_proxy,
    gross_profit_to_assets,
    profitability_score,
)
from finqc.strategies.portfolio import cap_weights

TILT = "cap_tilt_qp@1"
TILTS = (TILT,)
SIGNALS = ("gp", "buyback")  # Canonical order of the scores that can make up z.
FLOOR = 0.25
CEILING = 2.5
DEFAULT_K = 1.5
LOG_COLUMNS = ("financial", "gpa", "share_growth", "q", "b", "z", "m")


@dataclass(frozen=True)
class TiltParams:
    """k (>= 0), the scores averaged into z (a nonempty subset of `SIGNALS`, kept in canonical
    order) and the `financial_proxy@1` assets / revenue ratio."""

    k: float = DEFAULT_K
    signals: tuple[str, ...] = SIGNALS
    financials_ratio: float = DEFAULT_FINANCIALS_RATIO

    def __post_init__(self) -> None:
        if not (math.isfinite(self.k) and self.k >= 0):
            raise ValueError("k must be a finite number >= 0")
        if not self.signals or len(set(self.signals)) != len(self.signals):
            raise ValueError(f"signals must be a nonempty subset of {SIGNALS}")
        if not set(self.signals) <= set(SIGNALS):
            raise ValueError(f"signals must be a nonempty subset of {SIGNALS}")
        object.__setattr__(
            self, "signals", tuple(s for s in SIGNALS if s in self.signals)
        )
        if not (math.isfinite(self.financials_ratio) and self.financials_ratio > 0):
            raise ValueError("financials_ratio must be a positive finite number")

    def describe(self) -> dict[str, Any]:
        """Run-record fields (`summary.json` params)."""
        return {
            "tilt": TILT,
            "tilt_k": f"{self.k:g}",
            "tilt_signals": ",".join(self.signals),
            "tilt_floor": f"{FLOOR:g}",
            "tilt_ceiling": f"{CEILING:g}",
            "financial_proxy": FINANCIAL_PROXY,
            "financials_ratio": f"{self.financials_ratio:g}",
            "profitability_score": PROFITABILITY_SCORE,
            "buyback_score": BUYBACK_SCORE,
        }


def parse_signals(text: str) -> tuple[str, ...]:
    """`gp,buyback` -> ("gp", "buyback")."""
    return tuple(part.strip() for part in text.split(",") if part.strip())


def tilt_multipliers(items: pd.DataFrame, params: TiltParams) -> pd.DataFrame:
    """Per stock of `items` (one universe at one decision): the financials flag, gross
    profitability, share growth, both scores, z and the multiplier m."""
    ratio = params.financials_ratio
    q = profitability_score(items, ratio)
    b = buyback_score(items)
    chosen: Sequence[pd.Series] = [q if s == "gp" else b for s in params.signals]
    z = sum(chosen[1:], chosen[0]) / len(chosen)
    m = (1 + params.k * z).clip(lower=FLOOR, upper=CEILING)
    return pd.DataFrame(
        {
            "financial": financial_proxy(items, ratio),
            "gpa": gross_profit_to_assets(items, ratio),
            "share_growth": items["share_growth"].astype(float),
            "q": q,
            "b": b,
            "z": z,
            "m": m,
        },
        index=items.index,
    )


def tilted_caps(
    caps: Mapping[str, float | None], multipliers: pd.Series
) -> dict[str, float | None]:
    """Market cap times multiplier (None stays None)."""
    return {
        s: None if cap is None else cap * float(multipliers[s])
        for s, cap in caps.items()
    }


def tilted_cap_weights(
    caps: Mapping[str, float | None],
    items: pd.DataFrame,
    params: TiltParams,
    invested: Decimal,
) -> dict[str, Decimal]:
    """`cap_tilt_qp@1` weights of the stocks in `caps`, scored on their rows of `items`."""
    table = tilt_multipliers(items.reindex(list(caps)), params)
    return cap_weights(tilted_caps(caps, table["m"]), invested)
