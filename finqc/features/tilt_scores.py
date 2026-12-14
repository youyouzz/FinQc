"""Cross-sectional scores for the profitability / buyback tilt (`cap_tilt_qp@1`).

Plan: `docs/fundamental-loop/directions/D2-盈利回购倾斜.md` (计划, 第 2 节). Every function takes
the statement items known at one decision (`FundamentalTable.at(session, universe)`: statements
with `available_date` on or before the session, vendor zeros already read as missing) for the
stocks of one universe, and scores them against each other. Nothing here reads files or looks
past the items it is given.

| id | definition |
|---|---|
| `financial_proxy@1` | True when revenue is missing or <= 0, total assets / revenue > `ratio` (default 6), gross profit >= 0.97 x revenue, or gross profit <= 0. Comparisons with a missing operand are False. |
| `profitability_score@1` | `pct` of gross profit / total assets (total assets > 0) among the stocks that are not `financial_proxy@1`; 0 for the rest and for missing values |
| `buyback_score@1` | `pct` of -`share_growth` among all stocks with a finite value; 0 for missing values |

`pct` maps finite values to [-1, 1] by average rank: 2 * (rank - 1) / (n - 1) - 1, rank 1 being
the smallest; a lone value maps to 0. Gross profitability follows Novy-Marx (2013), net issuance
Pontiff & Woodgate (2008); the financials rule stands in for the SIC 6000-6999 exclusion, which
local data cannot reproduce (no industry codes).
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

FINANCIAL_PROXY = "financial_proxy@1"
PROFITABILITY_SCORE = "profitability_score@1"
BUYBACK_SCORE = "buyback_score@1"
DEFAULT_FINANCIALS_RATIO = 6.0  # Total assets / revenue above this: bank or insurer.
# Gross profit this close to revenue: no cost of sales (vendor fill for banks and insurers).
GROSS_TO_REVENUE = 0.97


def _check_ratio(ratio: float) -> None:
    if not (math.isfinite(ratio) and ratio > 0):
        raise ValueError("ratio must be a positive finite number")


def financial_proxy(
    items: pd.DataFrame, ratio: float = DEFAULT_FINANCIALS_RATIO
) -> pd.Series:
    """`financial_proxy@1`: True for stocks whose gross profitability is not comparable."""
    _check_ratio(ratio)
    revenue = items["revenue"].astype(float)
    gross = items["gross_profit"].astype(float)
    assets = items["total_assets"].astype(float)
    no_revenue = ~(revenue > 0)
    asset_heavy = (assets / revenue.where(revenue > 0)) > ratio
    no_cost_of_sales = gross >= GROSS_TO_REVENUE * revenue
    no_gross_profit = gross <= 0
    flag = no_revenue | asset_heavy | no_cost_of_sales | no_gross_profit
    return flag.astype(bool).rename(FINANCIAL_PROXY)


def pct(values: pd.Series) -> pd.Series:
    """Finite values mapped to [-1, 1] by average rank; other entries are dropped."""
    x = values.astype(float)
    x = x[np.isfinite(x.to_numpy())]
    n = len(x)
    if n == 0:
        return x
    if n == 1:
        return pd.Series(0.0, index=x.index)
    return 2 * (x.rank(method="average") - 1) / (n - 1) - 1


def gross_profit_to_assets(
    items: pd.DataFrame, ratio: float = DEFAULT_FINANCIALS_RATIO
) -> pd.Series:
    """Gross profit / total assets (> 0) of the stocks that are not `financial_proxy@1`."""
    assets = items["total_assets"].astype(float)
    gpa = items["gross_profit"].astype(float) / assets.where(assets > 0)
    return gpa.where(~financial_proxy(items, ratio))


def profitability_score(
    items: pd.DataFrame, ratio: float = DEFAULT_FINANCIALS_RATIO
) -> pd.Series:
    """`profitability_score@1` in [-1, 1]; financials and missing values score 0."""
    scores = pct(gross_profit_to_assets(items, ratio))
    return scores.reindex(items.index).fillna(0.0).rename(PROFITABILITY_SCORE)


def buyback_score(items: pd.DataFrame) -> pd.Series:
    """`buyback_score@1` in [-1, 1]: shrinking share counts score high; missing scores 0."""
    scores = pct(-items["share_growth"].astype(float))
    return scores.reindex(items.index).fillna(0.0).rename(BUYBACK_SCORE)


# --- D7: in-sector profitability + value (`docs/fundamental-loop/directions/D7-行业内盈利价值倾斜.md`)

GP_VALUE_SCORE = "gp_value_score@1"
MIN_SCORED = 3  # Fewer scorable stocks than this in a group: every z is 0.


def gp_value_eligible(
    items: pd.DataFrame,
    caps: pd.Series,
    ratio: float = DEFAULT_FINANCIALS_RATIO,
) -> pd.Series:
    """Stocks `gp_value_score@1` ranks: not `financial_proxy@1`, total assets > 0, book equity
    > 0, finite gross profit and a positive finite market cap."""
    return _gp_value_eligible(items, caps, gross_profit_to_assets(items, ratio))


def _gp_value_eligible(
    items: pd.DataFrame, caps: pd.Series, gpa: pd.Series
) -> pd.Series:
    """`gp_value_eligible` given `gpa = gross_profit_to_assets(items, ratio)`: with a finite
    gross profit, `gpa` is known exactly when the stock is not `financial_proxy@1` and has
    total assets > 0."""
    cap = caps.reindex(items.index).astype(float)
    book = items["book_equity"].astype(float)
    gross = items["gross_profit"].astype(float)
    ok = (
        gpa.notna()
        & (book > 0)
        & np.isfinite(gross.to_numpy())
        & np.isfinite(cap.to_numpy())
        & (cap > 0)
    )
    return ok.astype(bool)


def gp_value_score(
    items: pd.DataFrame,
    caps: pd.Series,
    ratio: float = DEFAULT_FINANCIALS_RATIO,
    min_scored: int = MIN_SCORED,
) -> pd.DataFrame:
    """`gp_value_score@1` of the stocks in `items` (one group at one decision), ranked against
    each other only.

    Among the `gp_value_eligible` stocks S: g = pct(gross profit / total assets), v = pct(book
    equity / market cap), z = pct((g + v) / 2). Stocks outside S get z = 0 (g, v NaN); with
    fewer than `min_scored` stocks in S every z is 0. Columns: eligible, gpa, bp, g, v, z.
    Novy-Marx (2013) pairs gross profitability with value; ranking inside an industry follows
    Asness, Porter & Stevens (2000).
    """
    cap = caps.reindex(items.index).astype(float)
    gpa = gross_profit_to_assets(items, ratio)
    eligible = _gp_value_eligible(items, cap, gpa)
    gpa = gpa.where(eligible)
    bp = (items["book_equity"].astype(float) / cap).where(eligible)
    index = items.index
    nan = pd.Series(np.nan, index=index)
    if int(eligible.sum()) < min_scored:
        g, v, z = nan, nan, pd.Series(0.0, index=index)
    else:
        g = pct(gpa[eligible]).reindex(index)
        v = pct(bp[eligible]).reindex(index)
        z = pct(((g + v) / 2)[eligible]).reindex(index).fillna(0.0)
    return pd.DataFrame(
        {"eligible": eligible, "gpa": gpa, "bp": bp, "g": g, "v": v, "z": z},
        index=index,
    )
