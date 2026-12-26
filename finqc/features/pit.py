"""Point-in-time reader: the only way FinQc code reads data under `data/`.

Every series comes back indexed by date (tz-naive `DatetimeIndex`, ascending). The decision time
of a market session is that market's close (US 16:00 New York, CN 15:00 Shanghai), and a value
indexed by session `d` must already have been published by that close.

Publication rules:

- Local market data (cleaned IndexOne closes, Tushare index closes) is known at the session's
  close: lag 0.
- Macro and valuation series from `data/macro/` are published after the close, so `LAGS` delays
  them by whole sessions of the market they are aligned to:
  - `fred`: FRED posts a day's observation (VIX close, high-yield spread, term spread) the next
    morning;
  - `csindex`: China Securities Index publishes index PE in the evening;
  - `eastmoney`: treasury yields appear after the close.
  A session `d` therefore sees observations dated on or before the session `LAGS[source]`
  sessions earlier.

- Company fundamentals (`data/market/<market>/fundamentals/<view>/`) carry IndexOne's
  `available_date`, the first day a statement can be used (the day after filing). A statement
  counts as known at the close of the first session on or after that date;
  `finqc.features.fundamentals.FundamentalTable` applies this rule. When the vendor has no real
  filing date it estimates `available_date` as the period end plus 91 days; the opt-in
  availability rule `conservative@1` (`AVAILABILITY_RULES`, `apply_availability`) pushes those
  estimates to the period end plus 120 days. The default, `vendor`, keeps IndexOne's dates.

`data/macro/<source>/<series>/<fetched_at %Y%m%dT%H%M%SZ>.parquet` files are vintages: each
holds the full history as fetched at that time, with a non-null `date` column and float value
columns. `macro()` reads the latest vintage, or the latest fetched on or before `vintage`.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

Market = Literal["us", "cn"]
CalendarMarket = Market | Literal["hk"]

DATA = Path("data")
LAGS: dict[str, int] = {"fred": 1, "csindex": 1, "eastmoney": 1}
VINTAGE_FORMAT = "%Y%m%dT%H%M%SZ"
SHANGHAI = ZoneInfo("Asia/Shanghai")  # as-of days and publication days are Shanghai days
MEMORY_LIMIT = (
    "2GB"  # Reads here touch one or two columns of one symbol; keep DuckDB small.
)

_US_CLEAN = ("market", "us", "clean", "daily.parquet")
_FUNDAMENTAL_MARKETS = ("us", "hk")
_CN_ROOT = ("market", "cn", "full-a")
# Same merge rule as `finqc.ingest.tables.tushare_scan`: TradeMaster's `raw/` objects plus the
# `updates/` files of `finqc.ingest.cn`, the latest fetch (`@<stamp>` in the name) winning.
_CN_PARTITIONS = {
    "trade_cal": "exchange, cal_date",
    "index_daily": "ts_code, trade_date",
}


@contextmanager
def _duckdb() -> Iterator[duckdb.DuckDBPyConnection]:
    con = duckdb.connect()
    try:
        con.execute(f"SET memory_limit='{MEMORY_LIMIT}'")
        con.execute("SET threads=2")
        yield con
    except duckdb.InvalidInputException as error:  # a damaged file, see `_readable`
        raise FileNotFoundError(str(error)) from error
    finally:
        con.close()


@contextmanager
def _readable(path: Path) -> Iterator[None]:
    """A damaged file counts as a missing one, so it costs its own readings and not the report."""
    try:
        yield
    except (OSError, ValueError, KeyError, TypeError, AttributeError, pa.ArrowException) as error:
        raise FileNotFoundError(f"unreadable {'/'.join(path.parts[-3:])}") from error


def _dated(path: Path) -> pd.DataFrame:
    """One macro vintage, indexed by observation date (stored vintages never repeat one)."""
    with _readable(path):
        frame = pq.read_table(path).to_pandas()
        frame.index = pd.DatetimeIndex(pd.to_datetime(frame.pop("date")), name="date")
        if frame.index.has_duplicates:
            raise ValueError("repeats an observation date")
    return frame


def _column(frame: pd.DataFrame, source: str, series: str, column: str) -> pd.Series:
    if column not in frame:
        raise KeyError(f"{source}/{series} has no column {column!r}: {list(frame)}")
    return frame[column].astype(float).rename(f"{series}.{column}").sort_index().dropna()


def _parquet_glob(folder: Path) -> str:
    if not any(folder.rglob("*.parquet")):
        raise FileNotFoundError(f"no Parquet files under {folder}")
    return str(folder / "**" / "*.parquet")


def _cn_table(root: Path, dataset: str) -> str:
    """SQL table expression of one A-share Tushare dataset, raw objects merged with updates."""
    base = root.joinpath(*_CN_ROOT)
    files = [_parquet_glob(base / "raw" / dataset)]
    updates = base / "updates" / dataset
    if updates.is_dir() and any(updates.glob("*.parquet")):
        files.append(str(updates / "*.parquet"))
    return f"""(
        SELECT * EXCLUDE (filename, _fetched) FROM (
            SELECT *, coalesce(regexp_extract(filename, '@([0-9]{{8}}T[0-9]{{6}}Z)-', 1), '')
                AS _fetched
            FROM read_parquet({files}, union_by_name=true, filename=true)
        )
        QUALIFY _fetched = max(_fetched) OVER (PARTITION BY {_CN_PARTITIONS[dataset]})
    )"""


def _dates(values: pd.Series | list[str]) -> pd.DatetimeIndex:
    return pd.DatetimeIndex(pd.to_datetime(pd.Series(values), format="%Y%m%d"))


def sessions(market: CalendarMarket, *, root: Path = DATA) -> pd.DatetimeIndex:
    """Open sessions of the market's Tushare exchange calendar."""
    if market in ("us", "hk"):
        folder = root / "market" / market / "tushare" / f"{market}_tradecal"
        glob = _parquet_glob(folder)
        source, where = f"read_parquet('{glob}', union_by_name=true)", "is_open = 1"
    elif market == "cn":
        source = _cn_table(root, "trade_cal")
        where = "is_open = 1 AND exchange = 'SSE'"
    else:
        raise ValueError(f"unknown market: {market}")
    with _duckdb() as con:
        rows = con.execute(
            f"SELECT DISTINCT cal_date FROM {source} WHERE {where} ORDER BY cal_date"
        ).fetchall()
    return pd.DatetimeIndex(_dates([r[0] for r in rows]), name="session")


def close(
    market: Market, symbol: str, *, adjusted: bool = True, root: Path = DATA
) -> pd.Series:
    """Daily closes of one symbol indexed by session.

    US: cleaned IndexOne data by symbol (e.g. `SPY.US`); `adjusted` picks the split- and
    dividend-adjusted close, and rows flagged imprecise for that price are skipped. CN: Tushare
    index closes by `ts_code` (e.g. `000300.SH`); indices are unadjusted, so `adjusted` is ignored.
    """
    if market == "us":
        column, flag = (
            ("adj_close", "adj_imprecise") if adjusted else ("close", "price_imprecise")
        )
        path = root.joinpath(*_US_CLEAN)
        if not path.exists():
            raise FileNotFoundError(path)
        sql = (
            f"SELECT session AS day, {column} AS value FROM read_parquet('{path}') "
            f"WHERE symbol = ? AND {column} IS NOT NULL AND NOT coalesce({flag}, false)"
        )
    elif market == "cn":
        sql = (
            "SELECT DISTINCT strptime(trade_date, '%Y%m%d')::DATE AS day, close AS value "
            f"FROM {_cn_table(root, 'index_daily')} "
            "WHERE ts_code = ? AND close IS NOT NULL"
        )
    else:
        raise ValueError(f"unknown market: {market}")
    with _duckdb() as con:
        frame = con.execute(f"{sql} ORDER BY day", [symbol]).df()
    if frame.empty:
        raise KeyError(f"no {market} closes for {symbol}")
    if frame["day"].duplicated().any():
        raise ValueError(
            f"conflicting {market} closes for {symbol} on the same session"
        )
    index = pd.DatetimeIndex(pd.to_datetime(frame["day"]), name="session")
    return pd.Series(frame["value"].to_numpy(dtype=float), index=index, name=symbol)


def _vintages(folder: Path) -> list[tuple[datetime, Path]]:
    found = []
    for path in folder.glob("*.parquet"):
        try:
            fmt = "%Y%m%dT%H%M%S.%fZ" if "." in path.stem else VINTAGE_FORMAT
            fetched = datetime.strptime(path.stem, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
        found.append((fetched, path))
    return sorted(found)


def macro(
    source: str,
    series: str,
    column: str = "value",
    *,
    vintage: datetime | None = None,
    root: Path = DATA,
) -> pd.Series:
    """One column of a macro series, indexed by observation date, from one vintage.

    `vintage` (naive datetimes are read as UTC) selects the latest fetch at or before it;
    None selects the latest fetch. Missing values are dropped.
    """
    folder = root / "macro" / source / series
    vintages = _vintages(folder) if folder.is_dir() else []
    if not vintages:
        raise FileNotFoundError(f"no vintages under {folder}")
    if vintage is not None:
        cutoff = vintage if vintage.tzinfo else vintage.replace(tzinfo=UTC)
        vintages = [v for v in vintages if v[0] <= cutoff]
        if not vintages:
            raise FileNotFoundError(
                f"no vintage of {source}/{series} fetched by {cutoff}"
            )
    return _column(_dated(vintages[-1][1]), source, series, column)


def align(
    obs: pd.Series, market: Market, *, lag_sessions: int, root: Path = DATA
) -> pd.Series:
    """Place observations on the market's sessions as they were known at each close.

    Session `d` takes the latest observation dated on or before the session `lag_sessions`
    sessions earlier (before the first such session, NaN). Missing observations are skipped,
    so the last published value carries forward.
    """
    if lag_sessions < 0:
        raise ValueError("lag_sessions must be non-negative")
    days = sessions(market, root=root)
    known = obs.dropna().sort_index()
    cutoffs = pd.Series(days, index=days).shift(lag_sessions)
    valid = cutoffs.notna()
    result = pd.Series(float("nan"), index=days, name=obs.name)
    if valid.any() and not known.empty:
        positions = (
            known.index.searchsorted(pd.DatetimeIndex(cutoffs[valid]), side="right") - 1
        )
        values = known.to_numpy()[positions]
        values[positions < 0] = float("nan")
        result[valid.to_numpy()] = values
    return result


def macro_aligned(
    source: str,
    series: str,
    column: str = "value",
    *,
    market: Market,
    root: Path = DATA,
) -> pd.Series:
    """`macro()` placed on the market's sessions with the source's publication lag."""
    return align(
        macro(source, series, column, root=root),
        market,
        lag_sessions=LAGS[source],
        root=root,
    )


@dataclass(frozen=True)
class Release:
    """When an observation of a macro series becomes known.

    `period` is the span an observation covers (its date is read as the period's first day for
    monthly and quarterly data, as FRED dates them, and as the observation day otherwise);
    `lag_days` is the number of calendar days from the period's last day to publication. An
    observation is known on `period_end + lag_days` (inclusive). Daily market series posted the
    next morning use `Release("D", 1)`; a monthly CPI print about two weeks after the month ends
    uses `Release("M", 15)`.
    """

    period: Literal["D", "W", "M", "Q"]
    lag_days: int

    def __post_init__(self) -> None:
        if self.lag_days < 0:
            raise ValueError("lag_days must be non-negative")


def period_end(index: pd.DatetimeIndex, period: str) -> pd.DatetimeIndex:
    """Last day of the period each observation date stands for."""
    if period in ("D", "W"):
        return index
    if period == "M":
        return index + pd.offsets.MonthEnd(0)
    if period == "Q":
        return index + pd.offsets.QuarterEnd(0)
    raise ValueError(f"unknown period: {period}")


def stale_on(observed: date, as_of: date, max_age_days: int, period: str = "D") -> bool:
    """Age from period end. Publication and acquisition eligibility are checked separately."""
    if max_age_days < 0:
        raise ValueError("max_age_days must be non-negative")
    end = (
        observed
        if period in ("D", "W")
        else period_end(pd.DatetimeIndex([observed]), period)[0].date()
    )
    return (as_of - end).days > max_age_days


def published(index: pd.DatetimeIndex, release: Release) -> pd.DatetimeIndex:
    """Publication day of each observation date under `release`."""
    return period_end(index, release.period) + pd.Timedelta(days=release.lag_days)


def macro_known(
    source: str,
    series: str,
    column: str = "value",
    *,
    release: Release,
    asof: object = None,
    root: Path = DATA,
    revised: bool = True,
) -> pd.Series:
    """A macro series as it could be known on `asof`, with its publication days attached.

    `revised=False` declares a series whose published values never change (market prices):
    the latest vintage is then read whatever its fetch time, still cut at `asof` by publication
    day, because a later fetch only adds observations.

    Reads the latest vintage fetched on or before `asof` (end of that day, Shanghai). When no vintage
    is that old, the earliest vintage is used and `attrs["hindsight"]` is True: the values are
    then today's revised history, not what was published at the time. Observations published
    after `asof` are dropped. The result is indexed by observation date; `attrs["published"]`
    holds the matching publication days and `attrs["vintage"]` the file used.
    """
    folder = root / "macro" / source / series
    vintages = _vintages(folder) if folder.is_dir() else []
    if not vintages:
        raise FileNotFoundError(f"no vintages under {folder}")
    hindsight = False
    if asof is not None and revised:
        cutoff = (pd.Timestamp(asof) + pd.Timedelta(days=1)).tz_localize(SHANGHAI)  # type: ignore[arg-type]
        eligible = [v for v in vintages if v[0] < cutoff]
        if eligible:
            vintages = eligible
        else:
            vintages, hindsight = vintages[:1], True
    values = _column(_dated(vintages[-1][1]), source, series, column)
    days = published(pd.DatetimeIndex(values.index), release)
    if asof is not None:
        keep = days <= pd.Timestamp(asof)  # type: ignore[arg-type]
        values, days = values[keep], days[keep]
    values.attrs = {
        "published": days,
        "vintage": vintages[-1][1].name,
        "hindsight": hindsight,
    }
    return values


def known_at(
    values: pd.Series, published_days: pd.DatetimeIndex, times: pd.DatetimeIndex
) -> pd.Series:
    """For each time, the latest observation already published by then (NaN before the first).

    "Latest" means the most recent observation date among those published, so a late revision
    of an old observation never replaces a newer one.
    """
    order = pd.Series(range(len(values)), index=published_days).sort_index()
    out = pd.Series(float("nan"), index=times, name=values.name)
    if values.empty:
        return out
    # Running maximum of the observation position over publication order: the newest observation
    # known at each publication day.
    newest = order.cummax()
    positions = newest.index.searchsorted(times, side="right") - 1
    valid = positions >= 0
    picked = newest.to_numpy()[positions[valid]]
    out[valid] = values.to_numpy()[picked]
    return out


def asof(series: pd.Series, when: object) -> pd.Series:
    """The part of a date-indexed series at or before `when`."""
    return series[series.index <= pd.Timestamp(when)]  # type: ignore[arg-type]


VENDOR = "vendor"
CONSERVATIVE = "conservative@1"
AVAILABILITY_RULES = (VENDOR, CONSERVATIVE)
CONSERVATIVE_LAG_DAYS = 120


def estimated_availability(statements: pd.DataFrame) -> pd.Series:
    """True where `available_date` is the vendor's estimate, not the day after a real filing.

    A filing date is real only if it falls after the period end. Missing filing dates, filing
    dates equal to the period end and the few before it (impossible for a filing of that period)
    all get IndexOne's estimate, the period end plus 91 days.
    """
    filed = pd.to_datetime(statements["filing_date"])
    ends = pd.to_datetime(statements["period_end"])
    return pd.Series(~(filed > ends).to_numpy(), index=statements.index)


def apply_availability(statements: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Statements with `available_date` set by availability `rule` (see `AVAILABILITY_RULES`).

    - `vendor`: IndexOne's `available_date` unchanged; the frame is returned as is.
    - `conservative@1`: where the date is the vendor's estimate (`estimated_availability`), it
      becomes the later of the vendor's date and the period end plus `CONSERVATIVE_LAG_DAYS`
      (120) calendar days; statements with a real filing date keep the day after it. The vendor
      date is kept in `vendor_available_date`.

    Why 120 days: SEC deadlines are 40-45 days after the quarter for a 10-Q and 60-90 days
    after the fiscal year for a 10-K, and a Form 12b-25 notice extends them by 5 and 15 days
    (non-accelerated 10-K: 105 days). The vendor's 91 days misses the slowest legal annual
    filings; in the 2026-11-30 US TTM vintage, of statements with a real filing date 3.3% came
    more than 90 days after the period end, 1.4% more than 120 (period ends up to 2019: 3.3%
    and 1.4%; see also `docs/factor-loop/families/F1-审计-前视.md`).
    Why the later of the two: the rule exists to delay use of uncertain dates, so it must never
    make a statement usable earlier than the vendor says (today every estimate is +91, so the
    result is always +120, but a later vintage may carry a later researched date). Hence every
    statement known at a session under this rule is also known under `vendor`.

    Moving dates can make a newer period known before an older one;
    `finqc.features.fundamentals.FundamentalTable` then keeps showing the newer period
    (`newest_period`), which it does by default for any rule other than `vendor`.
    """
    if rule not in AVAILABILITY_RULES:
        raise ValueError(
            f"unknown availability rule {rule!r}; use {AVAILABILITY_RULES}"
        )
    if rule == VENDOR:
        return statements
    out = statements.copy()
    vendor = pd.to_datetime(out["available_date"])
    floor = pd.to_datetime(out["period_end"]) + pd.Timedelta(days=CONSERVATIVE_LAG_DAYS)
    estimated = estimated_availability(out)
    out["vendor_available_date"] = vendor
    out["available_date"] = vendor.where(
        ~estimated, vendor.where(vendor >= floor, floor)
    )
    return out


def fundamentals(
    market: str,
    *,
    view: str = "ttm",
    vintage: datetime | None = None,
    availability: str = VENDOR,
    source_ids: list[str] | None = None,
    root: Path = DATA,
) -> pd.DataFrame:
    """Company statements from one vintage of `finqc.ingest.fundamentals`.

    One row per (instrument_id, period_end) with `available_date` and the value columns, sorted
    by instrument and availability. `instrument_id` comes from the market's cleaned instrument
    list; statements of securities outside it are dropped. `availability` names the rule that
    sets `available_date` (`apply_availability`; default `vendor`, IndexOne's dates); it is
    recorded in `attrs["availability"]` next to `attrs["vintage"]`. Optional `source_ids`
    limits the Parquet read to a watchlist without changing availability. Publication timing at a
    session is applied by `finqc.features.fundamentals.FundamentalTable`, not here.
    """
    if market not in _FUNDAMENTAL_MARKETS:
        raise ValueError(f"no fundamentals for market {market!r}")
    if availability not in AVAILABILITY_RULES:
        raise ValueError(
            f"unknown availability rule {availability!r}; use {AVAILABILITY_RULES}"
        )
    folder = root / "market" / market / "fundamentals" / view
    vintages = _vintages(folder) if folder.is_dir() else []
    if vintage is not None:
        cutoff = vintage if vintage.tzinfo else vintage.replace(tzinfo=UTC)
        vintages = [v for v in vintages if v[0] <= cutoff]
    if not vintages:
        raise FileNotFoundError(f"no fundamentals vintage under {folder}")
    filters = None if source_ids is None else [("source_id", "in", source_ids)]
    with _readable(vintages[-1][1]):
        statements = pd.read_parquet(vintages[-1][1], filters=filters)
    instruments = root / "market" / market / "clean" / "instruments.parquet"
    with _readable(instruments):
        ids = pd.read_parquet(instruments, columns=["instrument_id", "source_id"])
    out = statements.merge(ids.dropna().drop_duplicates("source_id"), on="source_id")
    for column in ("period_end", "available_date"):
        out[column] = pd.to_datetime(out[column])
    out = apply_availability(out, availability)
    out = out.sort_values(
        ["instrument_id", "available_date", "period_end"]
    ).reset_index(drop=True)
    out.attrs["vintage"] = vintages[-1][1].name
    out.attrs["availability"] = availability
    return out


# ---------------------------------------------------------------------------------------------
# Market-wide daily aggregates (macro position map, China / Hong Kong pillars)
#
# Each aggregate of session `d` uses closes up to `d` only and is known at that session's close
# (lag 0), like `close()`. The full history is computed inside DuckDB, so pandas only ever sees
# one row per session; callers cut it at their as-of day.

_CN_PARTITIONS.update(
    {
        "daily": "ts_code, trade_date",
        "adj_factor": "ts_code, trade_date",
        "daily_basic": "ts_code, trade_date",
    }
)
_CN_EXCLUSIONS = (*_CN_ROOT, "clean", "exclusions.parquet")
_HK_CLEAN = ("market", "hk", "clean", "daily.parquet")
_HK_STOCK_TYPES = ("Common Stock", "REIT", "Equity")
_CN_DROP_RULES = (
    "not_in_stock_basic",
    "bj_pre_bse",
)  # rows excluded from every aggregate


@contextmanager
def _duckdb_spill(root: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    """A small DuckDB connection with a private spill directory under `<root>/runs/tmp/`."""
    import os
    import shutil

    spill = root / "runs" / "tmp" / f"pit-{os.getpid()}"
    spill.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    try:
        con.execute(f"SET memory_limit='{MEMORY_LIMIT}'")
        con.execute("SET threads=2")
        con.execute("SET preserve_insertion_order=false")
        con.execute(f"SET temp_directory='{spill}'")
        yield con
    except duckdb.InvalidInputException as error:  # a damaged file, see `_readable`
        raise FileNotFoundError(str(error)) from error
    finally:
        con.close()
        shutil.rmtree(spill, ignore_errors=True)


def cn_market_daily(*, root: Path = DATA) -> pd.DataFrame:
    """Daily A-share aggregates indexed by session (Tushare full-A store, raw merged with updates).

    Columns: `breadth200` (share of traded stocks whose adjusted close is above its own 200-day
    simple average, stocks with fewer than 200 trading days left out), `turnover` (traded value
    over free-float market value, both summed over the stocks traded that day; a fraction per
    day), `circ_mv` (free-float market value of the traded stocks, CNY) and `n_traded`.
    `clean/exclusions.parquet` is applied: rows under the drop rules leave every aggregate, and
    rows under any exclusion (adjustment problems) also leave the breadth.
    """
    exclusions = root.joinpath(*_CN_EXCLUSIONS)
    if not exclusions.exists():
        raise FileNotFoundError(exclusions)
    drop_rules = ", ".join(f"'{r}'" for r in _CN_DROP_RULES)
    with _duckdb_spill(root) as con:
        con.execute(
            f"""CREATE TEMP TABLE x AS
            SELECT ts_code, start_date, end_date, rule IN ({drop_rules}) AS drop_all
            FROM read_parquet('{exclusions}')"""
        )
        con.execute(
            f"""CREATE TEMP TABLE d AS
            SELECT ts_code, trade_date, strptime(trade_date, '%Y%m%d')::DATE AS dt, close, amount
            FROM {_cn_table(root, "daily")} WHERE vol > 0 AND close > 0"""
        )
        con.execute(
            """DELETE FROM d WHERE EXISTS (SELECT 1 FROM x WHERE x.drop_all
               AND x.ts_code = d.ts_code AND d.dt BETWEEN x.start_date AND x.end_date)"""
        )
        flows = con.execute(
            f"""SELECT d.dt,
                   sum(CASE WHEN b.circ_mv > 0 THEN d.amount END) * 1e3
                       / (sum(CASE WHEN b.circ_mv > 0 THEN b.circ_mv END) * 1e4) AS turnover,
                   sum(CASE WHEN b.circ_mv > 0 THEN b.circ_mv END) * 1e4 AS circ_mv,
                   count(*) AS n_traded
            FROM d LEFT JOIN (SELECT ts_code, trade_date, circ_mv
                              FROM {_cn_table(root, "daily_basic")}) b
              USING (ts_code, trade_date)
            GROUP BY d.dt"""
        ).df()
        breadth = con.execute(
            f"""WITH p AS (
                SELECT d.ts_code, d.dt, d.close * f.adj_factor AS px
                FROM d JOIN (SELECT ts_code, trade_date, adj_factor
                             FROM {_cn_table(root, "adj_factor")}) f
                  USING (ts_code, trade_date)
                WHERE f.adj_factor > 0 AND NOT EXISTS (SELECT 1 FROM x
                    WHERE x.ts_code = d.ts_code AND d.dt BETWEEN x.start_date AND x.end_date)
            ), w AS (
                SELECT dt, px, avg(px) OVER win AS sma, count(*) OVER win AS n
                FROM p WINDOW win AS (PARTITION BY ts_code ORDER BY dt
                                      ROWS BETWEEN 199 PRECEDING AND CURRENT ROW)
            )
            SELECT dt, avg(CASE WHEN px > sma THEN 1.0 ELSE 0.0 END) AS breadth200
            FROM w WHERE n = 200 GROUP BY dt"""
        ).df()
    out = flows.merge(breadth, on="dt", how="left")
    out.index = pd.DatetimeIndex(pd.to_datetime(out.pop("dt")), name="session")
    return out.sort_index()[["breadth200", "turnover", "circ_mv", "n_traded"]]


def hk_fund_errors(when: datetime, *, root: Path = DATA) -> dict[str, str]:
    """Latest completed HK update as of the report, including an empty switch-off."""
    cutoff = _utc(when)
    path = root / "market/hk/updates.jsonl"
    if not path.exists():
        return {}
    for line in reversed(path.read_text().splitlines()):
        try:
            run = json.loads(line)
            if _utc(datetime.fromisoformat(run["finished_at"])) <= cutoff:
                return {
                    symbol: item["status"]
                    for symbol, item in run.get("hk_funds", {}).items()
                    if item["status"] != "ok"
                }
        except (KeyError, TypeError, ValueError):  # incomplete append
            continue
    return {}


def _hk_stock_source(con: duckdb.DuckDBPyConnection, daily: Path, manifest: bytes) -> str:
    """Validate the clean pair before selecting the historical stock universe."""
    names = daily.with_name("instruments.parquet")
    with _readable(daily.with_name("clean.json")):
        record = json.loads(manifest)
    if not isinstance(record, dict) or not isinstance(record.get("outputs"), dict):
        raise FileNotFoundError("missing HK clean file hashes")
    outputs = record["outputs"]
    for path in (daily, names):
        with path.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != outputs.get(path.name):
                raise FileNotFoundError(f"mismatched HK clean file: {path.name}")

    con.read_parquet(str(daily)).create_view("hk_daily")
    try:
        con.execute(
            """CREATE TEMP TABLE hk_types AS
               SELECT instrument_id, nullif(trim(security_type), '') = ANY(?) AS is_stock
               FROM read_parquet(?)""",
            [list(_HK_STOCK_TYPES), str(names)],
        )
    except duckdb.BinderException as error:
        raise FileNotFoundError("invalid HK instrument metadata") from error
    if con.execute(
        """WITH ids AS (SELECT DISTINCT instrument_id FROM hk_daily)
           SELECT 1 FROM ids FULL JOIN hk_types t USING (instrument_id)
           GROUP BY ids.instrument_id
           HAVING nullif(trim(ids.instrument_id), '') IS NULL OR count(*) <> 1
               OR count(t.is_stock) <> 1 LIMIT 1"""
    ).fetchone():
        raise FileNotFoundError("incomplete or ambiguous HK instrument metadata")
    # Keep the original scan (and summation order) for stock-only clean versions.
    if not con.execute("SELECT 1 FROM hk_types WHERE NOT is_stock LIMIT 1").fetchone():
        return "hk_daily"
    # Exclude funds even from the session grid and previous month-end ranking.
    return """(SELECT * FROM hk_daily SEMI JOIN
               (SELECT instrument_id FROM hk_types WHERE is_stock) USING (instrument_id))"""


def hk_market_daily(*, root: Path = DATA, top: int = 200) -> pd.DataFrame:
    """Daily Hong Kong aggregates indexed by session (cleaned IndexOne data).

    Columns: `breadth200` (share of the `top` largest stocks by market value at the previous
    month end whose adjusted close is above its own 200-day simple average), `market_cap` (total
    market value of tradable securities, HKD) and `turnover` (traded value, volume times close,
    over market value of the same securities; a fraction per day). Rows flagged imprecise are
    left out of the breadth. All three aggregates retain only Common Stock, REIT and Equity.
    """
    path = root.joinpath(*_HK_CLEAN)
    marker = path.with_name("clean.json")
    manifest = marker.read_bytes()
    with _duckdb_spill(root) as con:
        src = _hk_stock_source(con, path, manifest)
        con.execute(
            f"""CREATE TEMP TABLE b AS
            SELECT instrument_id AS iid, session, adj_close, market_cap FROM {src}
            WHERE tradable AND NOT coalesce(price_imprecise, false)
              AND NOT coalesce(adj_imprecise, false) AND adj_close > 0"""
        )
        con.execute(
            f"""CREATE TEMP TABLE me AS SELECT max(session) AS me
            FROM (SELECT DISTINCT session FROM {src}) GROUP BY year(session), month(session)"""
        )
        con.execute(
            """CREATE TEMP TABLE rk AS
            SELECT b.session AS me, iid,
                   rank() OVER (PARTITION BY b.session ORDER BY market_cap DESC) AS rk
            FROM b JOIN me ON b.session = me.me WHERE market_cap > 0"""
        )
        con.execute(
            f"""CREATE TEMP TABLE s AS
            SELECT s.session, m.me AS prev_me
            FROM (SELECT DISTINCT session FROM {src}) s ASOF LEFT JOIN me m ON s.session > m.me"""
        )
        breadth = con.execute(
            f"""WITH u AS (SELECT DISTINCT iid FROM rk WHERE rk <= {top}),
            w AS (
                SELECT b.iid, b.session, b.adj_close,
                       avg(adj_close) OVER win AS sma, count(*) OVER win AS n
                FROM b JOIN u USING (iid)
                WINDOW win AS (PARTITION BY b.iid ORDER BY b.session
                               ROWS BETWEEN 199 PRECEDING AND CURRENT ROW)
            )
            SELECT w.session, avg(CASE WHEN adj_close > sma THEN 1.0 ELSE 0.0 END) AS breadth200
            FROM w JOIN s USING (session)
            JOIN rk ON rk.iid = w.iid AND rk.me = s.prev_me AND rk.rk <= {top}
            WHERE n = 200 GROUP BY w.session"""
        ).df()
        totals = con.execute(
            f"""SELECT session, sum(market_cap) AS market_cap,
                   sum(CASE WHEN volume >= 0 AND close > 0 THEN volume * close END)
                       / sum(CASE WHEN volume >= 0 AND close > 0 THEN market_cap END)
                       AS turnover
            FROM {src} WHERE tradable AND market_cap > 0 GROUP BY session"""
        ).df()
    if marker.read_bytes() != manifest:
        raise FileNotFoundError("HK clean changed during read")
    out = totals.merge(breadth, on="session", how="left")
    out.index = pd.DatetimeIndex(pd.to_datetime(out.pop("session")), name="session")
    return out.sort_index()[["breadth200", "market_cap", "turnover"]]


# Forward monitoring. An exact timestamp is required even for a same-day revision.
def _utc(when: datetime) -> datetime:
    if when.utcoffset() is None:
        raise ValueError("an aware cutoff is required")
    return when.astimezone(UTC)


def released_frame(
    source: str,
    series: str,
    release: Release,
    when: datetime,
    *,
    root: Path = DATA,
) -> pd.DataFrame:
    """Keep related fields on the same available row and vintage, including missing cells."""
    cutoff = _utc(when)
    folder = root / "macro" / source / series
    versions = [v for v in _vintages(folder) if v[0] <= cutoff]
    if not versions:
        raise FileNotFoundError(folder)
    frame = _dated(versions[-1][1])
    days = published(pd.DatetimeIndex(frame.index), release)
    today = pd.Timestamp(cutoff.astimezone(SHANGHAI).date())
    result = frame[days <= today].sort_index()
    result.attrs["vintage"] = versions[-1][1].name
    result.attrs["fetched_at"] = versions[-1][0].isoformat()
    return result


def released_history(
    source: str,
    series: str,
    release: Release,
    when: datetime,
    *,
    root: Path = DATA,
) -> pd.DataFrame:
    """All stored observations of a bulletin whose vintages may hold one report each.

    `released_frame` reads one vintage, which for such a source is a single week. Here each date
    takes its row from the last vintage fetched by `when` that has it. An unreadable vintage
    costs only its own dates."""
    cutoff = _utc(when)
    frames = []
    for fetched, path in _vintages(root / "macro" / source / series):
        if fetched <= cutoff:
            with suppress(FileNotFoundError):
                frames.append(_dated(path))
    if not frames:
        raise FileNotFoundError(f"no readable vintage of {source}/{series}")
    frame = pd.concat(frames)
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    today = pd.Timestamp(cutoff.astimezone(SHANGHAI).date())
    return frame[published(pd.DatetimeIndex(frame.index), release) <= today]


def released(
    source: str,
    series: str,
    release: Release,
    when: datetime,
    column: str = "value",
    *,
    root: Path = DATA,
) -> pd.Series:
    """No hindsight fallback. Both the fetch and the publication lag must have elapsed."""
    frame = released_frame(source, series, release, when, root=root)
    return frame[column].astype(float).dropna().rename(f"{series}.{column}")


def _china_rows(path: Path, feed: str) -> list[dict[str, Any]]:
    with _readable(path):
        rows = []
        for record in pq.read_table(path).to_pylist():
            day = record.pop("date")
            row = {k: record.pop(k) for k in ("id", "period", "published", "seen", "url")}
            if unread := record.pop("unread", None):
                row["unread"] = unread.split(",")
            for column in ("mismatch", "printed"):
                if pairs := record.pop(column, None):
                    figures = (pair.split("=") for pair in pairs.split(","))
                    row[column] = {k: float(v) for k, v in figures}
            # Neither date may be anything else, or the row could not be placed in time.
            date.fromisoformat(row["published"])
            _utc(datetime.fromisoformat(row["seen"]))
            named = all(isinstance(row[k], str) and row[k] for k in ("period", "url"))
            if not (named and isinstance(day, date) and type(row["id"]) is int):
                raise ValueError("a row without its date, id, period or address")
            values = {k: x for k, x in record.items() if x is not None}
            rows.append(row | {"feed": feed, "values": values})
        return rows


def china_versions(
    feed: str, when: datetime, *, root: Path = DATA, latest_only: bool = False
) -> Iterator[dict[str, Any]]:
    """Official bulletin versions available by an exact instant, in acquisition order.

    Each Parquet vintage has the full history, including its publication and observation
    metadata. A row copied unchanged into a later vintage is not another release. `unread` and
    `mismatch` are there when the release prints figures that were not taken: the fields, and for
    the latter the figure refused. `printed` is the worth of the last digit of some figures.
    A file that cannot be read, or whose rows lack a date or an id, raises FileNotFoundError.
    """
    cutoff = _utc(when)
    today = cutoff.astimezone(ZoneInfo("Asia/Shanghai")).date()
    if not feed.replace("_", "").isalnum():
        raise ValueError("invalid release group")
    paths = [
        p
        for stamp, p in _vintages(root / "macro" / "cn_official" / feed)
        if stamp <= cutoff
    ]
    previous: dict[str, int] = {}
    for path in paths[-1:] if latest_only else paths:
        for row in _china_rows(path, feed):
            label = row["period"]
            if previous.get(label) == row["id"]:
                continue
            if (
                date.fromisoformat(row["published"]) > today
                or _utc(datetime.fromisoformat(row["seen"])) > cutoff
            ):
                continue
            previous[label] = row["id"]
            yield row


def china_releases(
    feeds: Iterable[str], when: datetime, *, root: Path = DATA
) -> dict[str, dict[str, dict]]:
    """Latest actually acquired edition of each period. No fallback to revised history."""
    result = {}
    for feed in feeds:
        versions = china_versions(feed, when, root=root, latest_only=True)
        rows = {row["period"]: row for row in versions}
        if rows:
            result[feed] = rows
    return result


_CHINA_METADATA = frozenset(
    {"date", "id", "period", "published", "seen", "url", "unread", "mismatch", "printed"}
)


def china_fields(when: datetime, *, root: Path = DATA) -> dict[str, set[str]]:
    """Fields each stored bulletin feed defined in any vintage by an exact instant.

    Includes fields or feeds a source no longer publishes, so history keeps its own meaning. A
    vintage that cannot be read adds none. Whoever needs its rows learns so from `china_versions`.
    """
    cutoff = _utc(when)
    home = root / "macro" / "cn_official"
    result: dict[str, set[str]] = {}
    for folder in sorted(home.iterdir()) if home.is_dir() else ():
        if (
            folder.is_symlink()
            or not folder.is_dir()
            or not folder.name.replace("_", "").isalnum()
        ):
            continue
        for stamp, path in _vintages(folder):
            if stamp <= cutoff:
                with suppress(FileNotFoundError), _readable(path):
                    names = set(pq.read_schema(path).names) - _CHINA_METADATA
                    result.setdefault(folder.name, set()).update(names)
    return result


def china_forecasts(when: datetime, *, root: Path, ledger: Path) -> list[dict]:
    """Original issue times survive a local migration, regardless of file copy times."""
    cutoff = _utc(when)
    paths = [root / "macro" / "cn_official" / "imported_forecasts.json"]
    last = cutoff.astimezone(ZoneInfo("Asia/Shanghai")).strftime(
        "%Y%m%d-china-macro-%H%M%S%f"
    )
    paths.extend(
        p for p in ledger.glob("????????-china-macro-*.json") if p.stem <= last
    )
    result = []
    for path in paths:
        if not path.is_file():
            continue
        if path.is_symlink():
            raise PermissionError("refusing linked forecast")
        packet = json.loads(path.read_text(encoding="utf-8"))
        for row in packet["forecasts"]:
            if _utc(datetime.fromisoformat(row["made"])) <= cutoff:
                result.append(row)
    # Newest issue first; the metrics of one issue in ascending order, as originally listed.
    result.sort(key=lambda r: r["metric"])
    return sorted(result, key=lambda r: r["made"], reverse=True)


def local_record(path: Path, when: datetime) -> dict[str, Any]:
    """A dated local input or archived report. Never use a later report for comparison."""
    cutoff = _utc(when)
    if path.is_symlink() or path.stat().st_mtime > cutoff.timestamp():
        raise ValueError("unavailable local record")
    record = json.loads(path.read_text(encoding="utf-8"))
    if (
        date.fromisoformat(record["as_of"])
        > cutoff.astimezone(ZoneInfo("Asia/Shanghai")).date()
    ):
        raise ValueError("future record")
    if (
        "created_at" in record
        and _utc(datetime.fromisoformat(record["created_at"])) > cutoff
    ):
        raise ValueError("future record")
    return record


def closed_day(market: str, when: datetime) -> date:
    zone, hour = {
        "us": ("America/New_York", 16),
        "hk": ("Asia/Hong_Kong", 16),
        "cn": ("Asia/Shanghai", 15),
    }[market]
    local = _utc(when).astimezone(ZoneInfo(zone))
    return local.date() - timedelta(days=int(local.hour < hour))


def watch_prices(
    market: str,
    symbols: list[str],
    when: datetime,
    *,
    root: Path = DATA,
) -> pd.DataFrame:
    """Clean tradeable quotes, with their actual, unadjusted currency price and adjusted history.

    Clean stores are rolling, not historical vintages. Refuse to replay an older report on a
    newer clean, or use A-share updates which have not passed cleaning yet.
    """
    end = closed_day(market, when)
    base = root / "market" / market
    if market == "cn":
        base /= "full-a"
    clean = base / "clean"
    meta = clean / "clean.json"
    manifest = json.loads(meta.read_text())
    created = _utc(datetime.fromisoformat(manifest["created_at"]))
    if created > _utc(when):
        raise FileNotFoundError("no eligible clean")
    if not symbols:
        raise ValueError("empty watchlist")
    marks = ",".join("?" for _ in symbols)
    with _duckdb_spill(root) as con:
        if market == "cn":
            for dataset, fields in (
                ("daily", "close, vol"),
                ("adj_factor", "adj_factor"),
                ("daily_basic", "pe_ttm"),
            ):
                if any(
                    p.stat().st_mtime > created.timestamp()
                    for p in (base / "updates" / dataset).glob("*.parquet")
                ):
                    raise FileNotFoundError("A-share updates await cleaning")
                con.execute(
                    f"""CREATE TEMP TABLE w_{dataset} AS
                    SELECT ts_code, trade_date, {fields} FROM {_cn_table(root, dataset)}
                    WHERE ts_code IN ({marks}) AND trade_date <= ?""",
                    [*symbols, end.strftime("%Y%m%d")],
                )
            frame = con.execute(
                """
                SELECT d.ts_code AS symbol, strptime(d.trade_date, '%Y%m%d')::DATE AS session,
                       d.close, d.close * f.adj_factor AS adjusted, b.pe_ttm AS pe
                FROM w_daily d JOIN w_adj_factor f USING (ts_code, trade_date)
                LEFT JOIN w_daily_basic b USING (ts_code, trade_date)
                WHERE d.vol > 0 AND d.close > 0 AND f.adj_factor > 0
                  AND NOT EXISTS (SELECT 1 FROM read_parquet(?) x WHERE x.ts_code = d.ts_code
                      AND strptime(d.trade_date, '%Y%m%d')::DATE BETWEEN x.start_date AND x.end_date)
                ORDER BY symbol, session""",
                [str(clean / "exclusions.parquet")],
            ).df()
        else:
            frame = con.execute(
                f"""
                SELECT symbol, source_id, session, close, adj_close AS adjusted, market_cap
                FROM read_parquet(?) WHERE symbol IN ({marks}) AND session <= ?
                  AND tradable AND close > 0 AND adj_close > 0
                  AND NOT coalesce(price_imprecise, false) AND NOT coalesce(adj_imprecise, false)
                ORDER BY symbol, session""",
                [str(clean / "daily.parquet"), *symbols, end],
            ).df()
            # A re-used ticker must not inherit the predecessor's price history.
            frame = frame[
                frame.source_id == frame.groupby("symbol").source_id.transform("last")
            ]
    if json.loads(meta.read_text()) != manifest:
        raise RuntimeError("clean changed during read")
    if frame.duplicated(["symbol", "session"]).any():
        raise ValueError("ambiguous quote")
    frame.attrs["clean"] = manifest["created_at"]
    return frame


def report_file(path: Path, when: datetime, *, root: Path, sha256: str) -> bytes | None:
    """One file of a published report, read once: what is returned is what was checked.

    None for an alias, a file written after the cutoff or content the manifest does not name.
    """
    if root.is_symlink() or any(
        (root / part).is_symlink()
        for part in (path.relative_to(root), *path.relative_to(root).parents)
    ):
        return None
    if not path.is_file() or path.stat().st_mtime > _utc(when).timestamp():
        return None
    content = path.read_bytes()
    return content if hashlib.sha256(content).hexdigest() == sha256 else None


def report_record(
    path: Path, when: datetime, *, root: Path, files: tuple[str, ...]
) -> dict[str, Any] | None:
    """Read a published report manifest and verify only its caller-selected siblings.

    The manifest is a commit marker. Do not let a file name inside it select a path.
    Reject aliases, future records, unpublished files and mismatched content.
    """
    cutoff = _utc(when)
    if root.is_symlink() or any(
        (root / part).is_symlink() for part in path.relative_to(root).parents
    ):
        return None
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_mtime > cutoff.timestamp()
    ):
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return None
    meta = payload.get("manifest", payload)
    if not isinstance(meta, dict):
        return None
    if meta is not payload and any(
        payload.get(key) != meta.get(key) for key in ("as_of", "created_at")
    ):
        return None
    if "as_of" not in meta or "created_at" not in meta:
        return None
    as_of = date.fromisoformat(meta["as_of"])
    created = _utc(datetime.fromisoformat(meta["created_at"]))
    if created > cutoff or as_of > cutoff.astimezone(ZoneInfo("Asia/Shanghai")).date():
        return None
    expected = meta["files"]
    if not isinstance(expected, dict) or set(expected) != set(files):
        return None
    for name in files:
        item = path.with_name(name)
        if report_file(item, when, root=root, sha256=expected[name]) is None:
            return None
    return meta
