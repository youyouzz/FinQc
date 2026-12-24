"""Value, quality and investment factors from company statements, as known at each decision.

Two steps:

1. `FundamentalTable` holds each company's statements (`finqc.features.pit.fundamentals`, TTM
   view) with their `available_date`, adds the year-over-year growth items, and answers "what was
   the latest statement known at this session?". A statement is usable at the close of the first
   session on or after its available date; one whose period ended more than `max_age` days
   before the session is treated as missing (the company stopped filing). The availability rule
   (`pit.fundamentals(..., availability=...)`, default `vendor`) is applied before any of this,
   so growth items pick their priors by the same dates.
2. `factors` combines those statement items with the market cap at the decision (price-based
   ratios use today's price, not the price at the period end).

Factor definitions (values are raw; the combination model decides direction):

| factor | definition | family |
|---|---|---|
| book_to_price | book equity / market cap (NaN when book equity <= 0) | value |
| earnings_yield | TTM net income / market cap | value |
| sales_to_price | TTM revenue / market cap | value |
| cash_flow_yield | TTM operating cash flow / market cap | value |
| ebit_to_ev | TTM EBIT / (market cap + total debt - cash) (NaN when EV <= 0) | value |
| gross_profitability | TTM gross profit / total assets (Novy-Marx 2013) | quality |
| roe | TTM net income / book equity (NaN when book equity <= 0) | quality |
| accruals | (TTM net income - TTM operating cash flow) / total assets (Sloan 1996) | quality |
| asset_growth | total assets / total assets a year earlier - 1 (Cooper et al. 2008) | investment |
| share_growth | shares / shares a year earlier - 1 (Pontiff & Woodgate 2008) | investment |

Vendor conventions handled here:

- Statements in another currency are ignored, so ratios never mix currencies. A missing currency
  counts as `currency`: in the US data these are mostly delisted domestic filers, and dropping
  them would bias the sample toward survivors.
- IndexOne writes 0 for flow items a company does not report (gross profit and EBIT of banks,
  for example), so an exact 0 in `ZERO_IS_MISSING` is read as missing.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping
from datetime import date

import numpy as np
import pandas as pd

ITEMS = (
    "book_equity",
    "net_income",
    "revenue",
    "gross_profit",
    "ebit",
    "operating_cash_flow",
    "total_assets",
    "total_debt",
    "cash",
    "shares",
)
ZERO_IS_MISSING = (
    "net_income",
    "revenue",
    "gross_profit",
    "ebit",
    "operating_cash_flow",
)
GROWTH = {"asset_growth": "total_assets", "share_growth": "shares"}
FACTORS = (
    "book_to_price",
    "earnings_yield",
    "sales_to_price",
    "cash_flow_yield",
    "ebit_to_ev",
    "gross_profitability",
    "roe",
    "accruals",
    "asset_growth",
    "share_growth",
)
YEAR_TOLERANCE = (
    45  # Days around one year before the period end to find the prior period.
)


def _positive(values: pd.Series) -> pd.Series:
    return values.where(values > 0)


def with_growth(statements: pd.DataFrame) -> pd.DataFrame:
    """Add year-over-year growth items, using only the prior period known at each filing.

    The prior period is the same company's statement whose period ended nearest to one year
    before, within `YEAR_TOLERANCE` days, and which was available no later than the current one.
    """
    out = statements.reset_index(drop=True)
    for column in ("period_end", "available_date"):  # One resolution for merge_asof.
        out[column] = out[column].astype("datetime64[ns]")
    left = pd.DataFrame(
        {
            "row": out.index,
            "instrument_id": out["instrument_id"],
            "target": out["period_end"] - pd.Timedelta(days=365),
            "available": out["available_date"],
        }
    ).sort_values("target")
    right = out[["instrument_id", "period_end", "available_date", *GROWTH.values()]]
    right = right.rename(
        columns={
            "available_date": "prior_available",
            **{v: f"prior_{v}" for v in GROWTH.values()},
        }
    ).sort_values("period_end")
    matched = (
        pd.merge_asof(
            left,
            right,
            left_on="target",
            right_on="period_end",
            by="instrument_id",
            direction="nearest",
            tolerance=pd.Timedelta(days=YEAR_TOLERANCE),
        )
        .set_index("row")
        .sort_index()
    )
    known = matched["prior_available"] <= matched["available"]
    for name, item in GROWTH.items():
        prior = _positive(matched[f"prior_{item}"]).where(known)
        out[name] = out[item] / prior - 1
    return out


def _newest_known(ends: np.ndarray) -> np.ndarray:
    """For rows in availability order, the position of the newest period known by each row.

    Position k maps to the row among 0..k with the latest period end (ties: the later row).
    """
    newest = np.zeros(len(ends), dtype=np.int64)
    best = 0
    for k in range(len(ends)):
        if ends[k] >= ends[best]:
            best = k
        newest[k] = best
    return newest


class FundamentalTable:
    """Latest known statement per instrument at a session.

    `statements` usually comes from `finqc.features.pit.fundamentals`, whose availability rule
    (`attrs["availability"]`, default `vendor`) has already set `available_date`; it is kept in
    `self.availability` for run records.

    "Latest" has two readings when an older period becomes available after a newer one (a late
    filing, or an estimated date moved by an availability rule):

    - `newest_period=False`: the statement with the latest `available_date` on or before the
      session, which can step back to the older period until the next filing;
    - `newest_period=True`: among statements available by the session, the one with the latest
      `period_end`, so a session never regresses to an older period.

    `None` (default) picks False under the `vendor` rule, keeping existing results unchanged,
    and True under any other rule (`conservative@1`). Each statement's growth items are computed
    once, from priors available no later than that statement, so either reading is causal.
    """

    def __init__(
        self,
        statements: pd.DataFrame,
        *,
        currency: str = "USD",
        max_age: int = 456,
        newest_period: bool | None = None,
    ) -> None:
        kept = statements[statements["currency"].fillna(currency) == currency].copy()
        for item in ZERO_IS_MISSING:
            kept[item] = kept[item].where(kept[item] != 0)
        kept = with_growth(kept.reset_index(drop=True))
        kept = kept.sort_values(["instrument_id", "available_date", "period_end"])
        self.max_age = max_age
        self.vintage = statements.attrs.get("vintage")
        self.availability = str(statements.attrs.get("availability", "vendor"))
        if newest_period is None:
            newest_period = self.availability != "vendor"
        self.newest_period = newest_period
        columns = [*ITEMS, *GROWTH]
        self._rows: dict[str, tuple[list[date], list[date], np.ndarray]] = {}
        for instrument, group in kept.groupby("instrument_id", sort=False):
            ends = group["period_end"]
            values = group[columns].to_numpy(dtype=float)
            if newest_period:
                # Position k (the k-th statement by availability) shows the newest period
                # among the first k + 1, so `at` keeps its single bisect.
                newest = _newest_known(ends.to_numpy())
                ends, values = ends.iloc[newest], values[newest]
            self._rows[str(instrument)] = (
                [d.date() for d in group["available_date"]],
                [d.date() for d in ends],
                values,
            )
        self._columns = columns

    def at(self, session: date, instruments: Iterable[str]) -> pd.DataFrame:
        """Statement items known at `session`'s close, one row per instrument (NaN if none)."""
        index = list(instruments)
        values = np.full((len(index), len(self._columns)), np.nan)
        for i, instrument in enumerate(index):
            found = self._rows.get(instrument)
            if found is None:
                continue
            available, ends, rows = found
            k = bisect_right(available, session) - 1
            if k >= 0 and (session - ends[k]).days <= self.max_age:
                values[i] = rows[k]
        return pd.DataFrame(values, index=index, columns=self._columns)


def factors(
    items: pd.DataFrame, market_cap: Mapping[str, float | None]
) -> pd.DataFrame:
    """Factor values per instrument from statement items and today's market caps."""
    cap = _positive(pd.Series({s: market_cap.get(s) for s in items.index}, dtype=float))
    book = _positive(items["book_equity"])
    assets = _positive(items["total_assets"])
    ev = _positive(cap + items["total_debt"].fillna(0) - items["cash"].fillna(0))
    return pd.DataFrame(
        {
            "book_to_price": book / cap,
            "earnings_yield": items["net_income"] / cap,
            "sales_to_price": items["revenue"] / cap,
            "cash_flow_yield": items["operating_cash_flow"] / cap,
            "ebit_to_ev": items["ebit"] / ev,
            "gross_profitability": items["gross_profit"] / assets,
            "roe": items["net_income"] / book,
            "accruals": (items["net_income"] - items["operating_cash_flow"]) / assets,
            "asset_growth": items["asset_growth"],
            "share_growth": items["share_growth"],
        },
        index=items.index,
    )
