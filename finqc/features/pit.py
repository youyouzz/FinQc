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
  `finqc.features.fundamentals.FundamentalTable` applies this rule.

`data/macro/<source>/<series>/<fetched_at %Y%m%dT%H%M%SZ>.parquet` files are vintages: each
holds the full history as fetched at that time, with a non-null `date` column and float value
columns. `macro()` reads the latest vintage, or the latest fetched on or before `vintage`.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import duckdb
import pandas as pd
import pyarrow.parquet as pq

Market = Literal["us", "cn"]

DATA = Path("data")
LAGS: dict[str, int] = {"fred": 1, "csindex": 1, "eastmoney": 1}
VINTAGE_FORMAT = "%Y%m%dT%H%M%SZ"
MEMORY_LIMIT = (
    "2GB"  # Reads here touch one or two columns of one symbol; keep DuckDB small.
)

_US_CLEAN = ("market", "us", "clean", "daily.parquet")
_FUNDAMENTAL_MARKETS = ("us", "hk")
_US_CALENDAR = ("market", "us", "tushare", "us_tradecal")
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
    finally:
        con.close()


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


def sessions(market: Market, *, root: Path = DATA) -> pd.DatetimeIndex:
    """Open sessions of the market's exchange calendar (Tushare SSE / US calendar)."""
    if market == "us":
        glob = _parquet_glob(root.joinpath(*_US_CALENDAR))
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
            fetched = datetime.strptime(path.stem, VINTAGE_FORMAT).replace(tzinfo=UTC)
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
    table = pq.read_table(vintages[-1][1])
    if column not in table.column_names:
        raise KeyError(
            f"{source}/{series} has no column {column!r}: {table.column_names}"
        )
    frame = table.select(["date", column]).to_pandas()
    index = pd.DatetimeIndex(pd.to_datetime(frame["date"]), name="date")
    values = pd.Series(
        frame[column].to_numpy(dtype=float), index=index, name=f"{series}.{column}"
    )
    if values.index.duplicated().any():
        raise ValueError(f"{source}/{series} repeats an observation date")
    return values.sort_index().dropna()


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


def asof(series: pd.Series, when: object) -> pd.Series:
    """The part of a date-indexed series at or before `when`."""
    return series[series.index <= pd.Timestamp(when)]  # type: ignore[arg-type]


def fundamentals(
    market: str,
    *,
    view: str = "ttm",
    vintage: datetime | None = None,
    root: Path = DATA,
) -> pd.DataFrame:
    """Company statements from one vintage of `finqc.ingest.fundamentals`.

    One row per (instrument_id, period_end) with `available_date` and the value columns, sorted
    by instrument and availability. `instrument_id` comes from the market's cleaned instrument
    list; statements of securities outside it are dropped. Publication timing is applied by
    `finqc.features.fundamentals.FundamentalTable`, not here.
    """
    if market not in _FUNDAMENTAL_MARKETS:
        raise ValueError(f"no fundamentals for market {market!r}")
    folder = root / "market" / market / "fundamentals" / view
    vintages = _vintages(folder) if folder.is_dir() else []
    if vintage is not None:
        cutoff = vintage if vintage.tzinfo else vintage.replace(tzinfo=UTC)
        vintages = [v for v in vintages if v[0] <= cutoff]
    if not vintages:
        raise FileNotFoundError(f"no fundamentals vintage under {folder}")
    statements = pd.read_parquet(vintages[-1][1])
    instruments = root / "market" / market / "clean" / "instruments.parquet"
    ids = pd.read_parquet(instruments, columns=["instrument_id", "source_id"])
    out = statements.merge(ids.dropna().drop_duplicates("source_id"), on="source_id")
    for column in ("period_end", "available_date"):
        out[column] = pd.to_datetime(out[column])
    out.attrs["vintage"] = vintages[-1][1].name
    return out.sort_values(
        ["instrument_id", "available_date", "period_end"]
    ).reset_index(drop=True)
