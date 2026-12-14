"""Value, quality and investment factors from company statements, as known at each decision.

Two steps:

1. `FundamentalTable` holds each company's statements (`finqc.features.pit.fundamentals`, TTM
   view) with their `available_date`, adds the year-over-year growth items, and answers "what was
   the latest statement known at this session?". A statement is usable at the close of the first
   session on or after its available date; one whose period ended more than `max_age` days
   before the session is treated as missing (the company stopped filing). The availability rule
   (`pit.fundamentals(..., availability=...)`, default `vendor`) is applied before any of this,
   so growth and change items pick their priors by the same dates.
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
| roa_change | ROA - ROA a year earlier; ROA = TTM net income / total assets | change |
| gm_change | gross margin - gross margin a year earlier; margin = TTM gross profit / revenue | change |
| gp_change | gross profit / assets - the same a year earlier | change |
| sue | this quarter's seasonal earnings difference / std of the 8 before it (FOS 1984) | change |
| roa_accel | (ROA - ROA a year earlier) - (ROA a year earlier - ROA two years earlier) | change |
| earnings_accel | (this quarter's seasonal difference - last quarter's) / total assets | change |

The change family (`with_changes`, plan in `docs/factor-loop/families/F1-基本面变化.md`) compares
a statement only with earlier statements of the same company that were available no later than
it, so a value is known as soon as its own statement is.

Vendor conventions handled here:

- Statements in another currency are ignored, so ratios never mix currencies. A missing currency
  counts as `currency`: in the US data these are mostly delisted domestic filers, and dropping
  them would bias the sample toward survivors.
- IndexOne writes 0 for flow items a company does not report (gross profit and EBIT of banks,
  for example), so an exact 0 in `ZERO_IS_MISSING` is read as missing.
- For companies without a cost of sales (banks, insurers) IndexOne sets gross profit equal to
  revenue; the change family reads such a gross profit as missing.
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
# Change family (F1, `docs/factor-loop/families/F1-基本面变化.md`), appended to `FACTORS` below so
# the ten factors before it keep their definitions and order.
CHANGE_FACTORS = (
    "roa_change",
    "gm_change",
    "gp_change",
    "sue",
    "roa_accel",
    "earnings_accel",
)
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
    *CHANGE_FACTORS,
)
CHANGE_DESCRIPTIONS = {
    "roa_change": "TTM ROA minus TTM ROA a year earlier (both statements known)",
    "gm_change": "TTM gross margin minus TTM gross margin a year earlier",
    "gp_change": "TTM gross profit / assets minus the same a year earlier",
    "sue": "quarterly seasonal net income difference / std of the previous eight",
    "roa_accel": "change in ROA over a year minus the change over the year before",
    "earnings_accel": "change in the quarterly seasonal net income difference / assets",
}
YEAR_TOLERANCE = (
    45  # Days around one year before the period end to find the prior period.
)
QUARTER_DAYS = 91.3125  # Average quarter length; quarter j before ends round(j * this) days earlier.
QUARTER_TOLERANCE = 20  # Days around that date to find quarter j before.
SUE_HISTORY = 8  # Earlier seasonal differences whose standard deviation scales `sue`.
SUE_MIN_HISTORY = 6  # Of those, how many must exist.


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


def _prior_positions(
    statements: pd.DataFrame, offsets: Iterable[tuple[int, int]]
) -> dict[tuple[int, int], np.ndarray]:
    """Row position of each row's prior statement per `(days, tolerance)` offset (-1: none).

    The prior statement is chosen among the same instrument's statements that were available no
    later than the row's statement: the one whose period ended nearest to `days` before the row's
    period end, within `tolerance` days (ties: the earlier period). Statements filed later are
    never candidates, so they cannot displace a known prior either. `statements` must have a
    default index.
    """
    ends = statements["period_end"].to_numpy().astype("datetime64[D]").astype(np.int64)
    available = (
        statements["available_date"].to_numpy().astype("datetime64[D]").astype(np.int64)
    )
    offsets = list(offsets)
    found = {o: np.full(len(statements), -1, dtype=np.int64) for o in offsets}
    groups = statements.groupby("instrument_id", sort=False).indices
    for members in groups.values():
        rows = np.asarray(members, dtype=np.int64)
        rows = rows[np.argsort(ends[rows], kind="stable")]
        end, known = ends[rows], available[rows]
        candidate = known[None, :] <= known[:, None]  # [row, candidate]
        for days, tolerance in offsets:
            distance = np.abs(end[None, :] - (end[:, None] - days))
            usable = candidate & (distance <= tolerance)
            best = np.where(usable, distance, np.iinfo(np.int64).max).argmin(axis=1)
            hit = usable[np.arange(len(rows)), best]
            found[(days, tolerance)][rows[hit]] = rows[best[hit]]
    return found


def _take(values: pd.Series, positions: np.ndarray) -> pd.Series:
    """`values` at `positions` (NaN where the position is -1), on `values`' index."""
    array = values.to_numpy(dtype=float)
    taken = np.where(positions >= 0, array[np.maximum(positions, 0)], np.nan)
    return pd.Series(taken, index=values.index)


def _ratio(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    return numerator / _positive(denominator)


def _gross_profit(frame: pd.DataFrame) -> pd.Series:
    """Gross profit, missing where it is 0 or equals revenue (vendor fill without cost of sales)."""
    gross = frame["gross_profit"]
    return gross.where((gross != 0) & (gross != frame["revenue"]))


def with_changes(statements: pd.DataFrame) -> pd.DataFrame:
    """Add the change family (`CHANGE_FACTORS`), using only prior statements known at each filing.

    Year-over-year items compare with the statement a year (365 days, within `YEAR_TOLERANCE`)
    and two years (730 days) earlier; the quarterly items with the statements j quarters earlier
    (`round(j * QUARTER_DAYS)` days, within `QUARTER_TOLERANCE`). A prior statement counts only
    if it was available no later than the current one (`_prior_positions`). Net income, revenue
    and gross profit of exactly 0 are missing, as is a gross profit equal to revenue; assets and
    revenue must be positive where they divide.
    """
    out = statements.reset_index(drop=True)
    for column in ("period_end", "available_date"):
        out[column] = out[column].astype("datetime64[ns]")
    income = out["net_income"].where(out["net_income"] != 0)
    revenue = out["revenue"].where(out["revenue"] != 0)
    gross = _gross_profit(out)
    assets = out["total_assets"]

    year, two_years = (365, YEAR_TOLERANCE), (730, YEAR_TOLERANCE)
    quarters = [
        (round(j * QUARTER_DAYS), QUARTER_TOLERANCE) for j in range(1, SUE_HISTORY + 2)
    ]
    prior = _prior_positions(out, [year, two_years, *quarters])

    def roa(at: np.ndarray | None = None) -> pd.Series:
        if at is None:
            return _ratio(income, assets)
        return _ratio(_take(income, at), _take(assets, at))

    def margin(at: np.ndarray | None = None) -> pd.Series:
        if at is None:
            return _ratio(gross, revenue)
        return _ratio(_take(gross, at), _take(revenue, at))

    def gp_assets(at: np.ndarray | None = None) -> pd.Series:
        if at is None:
            return _ratio(gross, assets)
        return _ratio(_take(gross, at), _take(assets, at))

    out["roa_change"] = roa() - roa(prior[year])
    out["gm_change"] = margin() - margin(prior[year])
    out["gp_change"] = gp_assets() - gp_assets(prior[year])
    out["roa_accel"] = (roa() - roa(prior[year])) - (
        roa(prior[year]) - roa(prior[two_years])
    )

    ttm = [income, *(_take(income, prior[q]) for q in quarters)]
    # Seasonal differences: TTM(k) - TTM(k-1) = quarter k's income - the same quarter a year before.
    diffs = np.column_stack(
        [(ttm[j] - ttm[j + 1]).to_numpy(dtype=float) for j in range(SUE_HISTORY + 1)]
    )
    history = pd.DataFrame(diffs[:, 1:])
    spread = history.std(axis=1, ddof=1).to_numpy()
    enough = history.notna().sum(axis=1).to_numpy() >= SUE_MIN_HISTORY
    with np.errstate(divide="ignore", invalid="ignore"):
        sue = diffs[:, 0] / np.where(spread > 0, spread, np.nan)
    out["sue"] = np.where(enough, sue, np.nan)
    out["earnings_accel"] = _ratio(
        pd.Series(diffs[:, 0] - diffs[:, 1], index=out.index), assets
    )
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
    and True under any other rule (`conservative@1`). Each statement's growth and change items
    are computed once, from priors available no later than that statement, so either reading is
    causal.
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
        kept = with_changes(with_growth(kept.reset_index(drop=True)))
        kept = kept.sort_values(["instrument_id", "available_date", "period_end"])
        self.max_age = max_age
        self.vintage = statements.attrs.get("vintage")
        self.availability = str(statements.attrs.get("availability", "vendor"))
        if newest_period is None:
            newest_period = self.availability != "vendor"
        self.newest_period = newest_period
        columns = [*ITEMS, *GROWTH, *CHANGE_FACTORS]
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
    change = items.reindex(columns=list(CHANGE_FACTORS))  # NaN columns when absent.
    out = pd.DataFrame(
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
    return pd.concat([out, change], axis=1)
