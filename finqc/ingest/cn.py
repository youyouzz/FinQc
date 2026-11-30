"""Daily incremental update of the A-share Tushare store, next to TradeMaster's full download.

TradeMaster's `tm-research-full-a` plan downloaded `data/market/cn/full-a/raw/` (2010-01-01 to
2026-11-25). A new plan for later sessions would re-download every company's statements, so this
module fetches only what changed and never writes into `raw/` or TradeMaster's catalog:

- the six per-session endpoints of the plan (`daily`, `adj_factor`, `daily_basic`, `stk_limit`,
  `suspend_d` with `suspend_type=S`, `stock_st`) for every SSE session after the last stored one;
- the eight benchmark `index_daily` series for the same range;
- `trade_cal` (SSE and SZSE) for the current calendar year, and a fresh `stock_basic` snapshot
  (list statuses D, G, L and P).

Files go to `full-a/updates/<dataset>/<key>@<fetched %Y%m%dT%H%M%SZ>-<sha256[:12]>.parquet`, with
the same fields and Arrow types as the plan's objects. A file is written only when its content
differs from the latest file of the same key, and every run appends one line to
`full-a/updates.jsonl`. Readers (`finqc.ingest.tables.tushare_scan`, `finqc.features.pit`) merge
`raw/` and `updates/`, the latest fetch winning per session (or per key, see `PARTITIONS`).

Cut-off: a session counts as complete from 18:00 Beijing time, after Tushare's evening updates
(daily bars around 15:30-16:00, `daily_basic` by 17:00; `adj_factor` and `stk_limit` are published
before the open). Before 18:00 the update stops at the previous session. A session is written only
when all six endpoints succeed and `daily`, `adj_factor` and `daily_basic` are complete (the latter
two hold at least 98% as many rows as `daily`); the first incomplete session ends the run, so later
sessions are never written ahead of a gap. `stk_limit`, `suspend_d` and `stock_st` may be empty,
as in the plan.

Statements (`income`, `balancesheet`, `cashflow`, `fina_indicator`) and industry membership are not
updated here yet; see docs/data-quality.md.

Usage (TUSHARE_TOKEN in the environment):
    python -m finqc.ingest.cn --update                       # through the last complete session
    python -m finqc.ingest.cn --update --through 2026-11-27  # stop earlier
    python -m finqc.ingest.cn --update --dry-run             # print the sessions, fetch nothing
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

DEFAULT_ROOT = Path("data/market/cn/full-a")
SHANGHAI = ZoneInfo("Asia/Shanghai")
COMPLETE_AFTER = clock(18, 0)  # Beijing time: a session's data is complete from here on
COMPLETE_SHARE = 0.98  # adj_factor and daily_basic rows needed, relative to daily
STAMP = "%Y%m%dT%H%M%SZ"

# Fields as in TradeMaster's full-A plan (trademaster/research/full_a.py), so update files and
# the plan's objects share one schema.
FIELDS: dict[str, tuple[str, ...]] = {
    "daily": (
        "ts_code",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "pre_close",
        "vol",
        "amount",
    ),
    "adj_factor": ("ts_code", "trade_date", "adj_factor"),
    "daily_basic": (
        "ts_code",
        "trade_date",
        "turnover_rate",
        "total_mv",
        "circ_mv",
        "pe_ttm",
        "pb",
        "ps_ttm",
        "dv_ttm",
    ),
    "stk_limit": ("ts_code", "trade_date", "up_limit", "down_limit"),
    "suspend_d": ("ts_code", "trade_date", "suspend_type", "suspend_timing"),
    "stock_st": ("ts_code", "trade_date", "type", "type_name", "name"),
    "index_daily": (
        "ts_code",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "pre_close",
        "vol",
        "amount",
    ),
    "trade_cal": ("exchange", "cal_date", "is_open", "pretrade_date"),
    "stock_basic": (
        "ts_code",
        "symbol",
        "name",
        "market",
        "exchange",
        "curr_type",
        "list_status",
        "list_date",
        "delist_date",
    ),
}
PAGE_LIMITS = {
    "daily": 6000,
    "adj_factor": 6000,
    "daily_basic": 6000,
    "stk_limit": 5800,
    "suspend_d": 5000,
    "stock_st": 1000,
    "index_daily": 8000,
    "trade_cal": 6000,
    "stock_basic": 6000,
}
SESSION_DATASETS = (
    "daily",
    "adj_factor",
    "daily_basic",
    "stk_limit",
    "suspend_d",
    "stock_st",
)
ALLOW_EMPTY = frozenset({"stk_limit", "suspend_d", "stock_st"})
BENCHMARKS = (
    "000001.SH",
    "000016.SH",
    "000300.SH",
    "000688.SH",
    "000985.CSI",
    "399001.SZ",
    "399006.SZ",
    "899050.BJ",
)
LIST_STATUSES = ("D", "G", "L", "P")
CALENDAR_EXCHANGES = ("SSE", "SZSE")
_TEXT = frozenset(
    {
        "ts_code",
        "trade_date",
        "suspend_type",
        "suspend_timing",
        "type",
        "type_name",
        "name",
        "exchange",
        "cal_date",
        "pretrade_date",
        "symbol",
        "market",
        "curr_type",
        "list_status",
        "list_date",
        "delist_date",
    }
)


class Client(Protocol):
    """Tushare query surface (TradeMaster's `RateLimitedTushareClient` or a test double)."""

    def query(
        self, api_name: str, *, fields: str, limit: int, offset: int, **params: object
    ) -> Any: ...


def log(**event: Any) -> None:
    print(json.dumps(event, ensure_ascii=False, default=str), flush=True)


def schema(dataset: str) -> pa.Schema:
    """Arrow schema of a dataset, matching the plan's objects (large strings, doubles)."""
    columns = []
    for field in FIELDS[dataset]:
        if field == "is_open":
            columns.append(pa.field(field, pa.int64()))
        elif field in _TEXT:
            columns.append(pa.field(field, pa.large_string()))
        else:
            columns.append(pa.field(field, pa.float64()))
    return pa.schema(columns)


def fetch(client: Client, dataset: str, **params: object) -> pa.Table:
    """All rows of one endpoint call, paging by offset, cast to the dataset's schema."""
    fields = FIELDS[dataset]
    limit = PAGE_LIMITS[dataset]
    target = schema(dataset)
    records: list[dict[str, Any]] = []
    offset = 0
    while True:
        frame = client.query(
            dataset, fields=",".join(fields), limit=limit, offset=offset, **params
        )
        page = [] if frame is None else frame.to_dict("records")
        records.extend(page)
        if len(page) < limit:
            break
        offset += limit
    columns: dict[str, list[Any]] = {name: [] for name in fields}
    for record in records:
        for name in fields:
            value = record.get(name)
            if isinstance(value, float) and math.isnan(
                value
            ):  # pandas fills gaps with NaN
                value = None
            columns[name].append(value)
    arrays = []
    for field in target:
        values = columns[field.name]
        if field.type == pa.large_string():
            values = [None if v is None else str(v) for v in values]
        elif field.type == pa.int64():
            values = [None if v is None else int(v) for v in values]
        else:
            values = [None if v is None else float(v) for v in values]
        arrays.append(pa.array(values, type=field.type))
    return pa.Table.from_arrays(arrays, schema=target)


def _payload(table: pa.Table) -> bytes:
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink)
    return sink.getvalue().to_pybytes()


def _content_sha(table: pa.Table) -> str:
    """Hash of the rows alone (Parquet bytes vary with writer metadata)."""
    canonical = table.sort_by([(name, "ascending") for name in table.column_names])
    digest = hashlib.sha256()
    for row in canonical.to_pylist():
        digest.update(json.dumps(row, sort_keys=True, default=str).encode())
        digest.update(b"\n")
    return digest.hexdigest()


def write(
    root: Path, dataset: str, key: str, table: pa.Table, fetched: datetime
) -> bool:
    """Write one update file unless the latest file for this key holds the same rows."""
    folder = root / "updates" / dataset
    sha = _content_sha(table)
    existing = sorted(folder.glob(f"{key}@*.parquet"))
    if existing and existing[-1].stem.rsplit("-", 1)[-1] == sha[:12]:
        return False
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{key}@{fetched.strftime(STAMP)}-{sha[:12]}.parquet"
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(_payload(table))
    tmp.replace(path)
    return True


def _scan(root: Path, dataset: str, columns: str, where: str = "true") -> list[tuple]:
    """Rows of a dataset across `raw/` and `updates/` (no de-duplication: callers aggregate)."""
    globs = [
        str(p / "*.parquet")
        for p in (root / "raw" / dataset, root / "updates" / dataset)
        if any(p.glob("*.parquet"))
    ]
    if not globs:
        return []
    con = duckdb.connect()
    try:
        con.execute("SET memory_limit='1GB'")
        return con.execute(
            f"SELECT {columns} FROM read_parquet({globs}, union_by_name=true) WHERE {where}"
        ).fetchall()
    finally:
        con.close()


def last_session(root: Path) -> date:
    """Latest `daily` trade date stored in `raw/` or `updates/`."""
    rows = _scan(root, "daily", "max(trade_date)")
    if not rows or rows[0][0] is None:
        raise FileNotFoundError(f"no daily bars under {root}")
    return datetime.strptime(rows[0][0], "%Y%m%d").date()


def last_index_dates(root: Path) -> dict[str, date]:
    rows = _scan(
        root, "index_daily", "ts_code, max(trade_date)", "true GROUP BY ts_code"
    )
    return {code: datetime.strptime(day, "%Y%m%d").date() for code, day in rows}


def open_sessions(root: Path) -> list[date]:
    """SSE open sessions, the latest fetch of each calendar day winning."""
    latest: dict[date, tuple[str, int]] = {}
    for folder, updates in (
        (root / "raw" / "trade_cal", False),
        (root / "updates" / "trade_cal", True),
    ):
        for path in sorted(folder.glob("*.parquet")) if folder.is_dir() else []:
            stamp = path.stem.split("@", 1)[1] if updates and "@" in path.stem else ""
            table = pq.read_table(path, columns=["exchange", "cal_date", "is_open"])
            for row in table.to_pylist():
                if row["exchange"] != "SSE":
                    continue
                day = datetime.strptime(row["cal_date"], "%Y%m%d").date()
                if day not in latest or stamp >= latest[day][0]:
                    latest[day] = (stamp, int(row["is_open"]))
    return sorted(day for day, (_, is_open) in latest.items() if is_open == 1)


def complete_through(sessions: Sequence[date], now: datetime) -> date | None:
    """Last session whose data is complete at `now` (see the module docstring)."""
    local = now.astimezone(SHANGHAI)
    today = local.date()
    done = [
        s
        for s in sessions
        if s < today or (s == today and local.time() >= COMPLETE_AFTER)
    ]
    return done[-1] if done else None


@dataclass
class Result:
    sessions: list[str]
    rows: dict[str, int]
    written: dict[str, int]
    failures: list[str]


def _compact(day: date) -> str:
    return day.strftime("%Y%m%d")


def _fetch_session(client: Client, day: date) -> dict[str, pa.Table]:
    tables = {}
    for dataset in SESSION_DATASETS:
        params: dict[str, object] = {"trade_date": _compact(day)}
        if dataset == "suspend_d":
            params["suspend_type"] = "S"
        tables[dataset] = fetch(client, dataset, **params)
    return tables


def _incomplete(tables: dict[str, pa.Table]) -> str | None:
    daily = tables["daily"].num_rows
    if daily == 0:
        return "daily is empty"
    for dataset in ("adj_factor", "daily_basic"):
        if tables[dataset].num_rows < COMPLETE_SHARE * daily:
            return (
                f"{dataset} has {tables[dataset].num_rows} rows for {daily} daily bars"
            )
    return None


def update(
    root: Path,
    client: Client,
    *,
    now: datetime | None = None,
    through: date | None = None,
    dry_run: bool = False,
    clock_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Result:
    """Fetch every missing session through the last complete one; see the module docstring."""
    now = now or clock_fn()
    started = now
    result = Result(sessions=[], rows={}, written={}, failures=[])

    def add(dataset: str, table: pa.Table, key: str) -> None:
        result.rows[dataset] = result.rows.get(dataset, 0) + table.num_rows
        if table.num_rows == 0:
            return
        if write(root, dataset, key, table, clock_fn()):
            result.written[dataset] = result.written.get(dataset, 0) + 1

    # Calendar first: the session list must cover today.
    year = now.astimezone(SHANGHAI).year
    if not dry_run:
        for exchange in CALENDAR_EXCHANGES:
            try:
                table = fetch(
                    client,
                    "trade_cal",
                    exchange=exchange,
                    start_date=f"{year}0101",
                    end_date=f"{year}1231",
                )
            except Exception as exc:  # noqa: BLE001 - recorded; the stored calendar still works
                result.failures.append(f"trade_cal {exchange}: {type(exc).__name__}")
                continue
            add("trade_cal", table, f"{exchange}-{year}")

    sessions = open_sessions(root)
    end = complete_through(sessions, now)
    if through is not None and (end is None or through < end):
        end = through
    last = last_session(root)
    pending = [s for s in sessions if end is not None and last < s <= end]
    log(step="plan", last=last, through=end, sessions=[s.isoformat() for s in pending])
    if dry_run:
        result.sessions = [s.isoformat() for s in pending]
        return result

    for day in pending:
        try:
            tables = _fetch_session(client, day)
        except Exception as exc:  # noqa: BLE001 - stop at the first failed session
            result.failures.append(f"{day}: {type(exc).__name__}: {exc}"[:200])
            break
        problem = _incomplete(tables)
        if problem:
            result.failures.append(f"{day}: incomplete ({problem})")
            break
        for dataset, table in tables.items():
            add(dataset, table, _compact(day))
        result.sessions.append(day.isoformat())
        log(step="session", day=day, rows={k: v.num_rows for k, v in tables.items()})

    done = date.fromisoformat(result.sessions[-1]) if result.sessions else last
    stored = last_index_dates(root)
    for code in BENCHMARKS:
        latest = stored.get(code)
        if latest is None or latest >= done:
            continue  # a benchmark absent from the store needs the full plan, not an update
        start = latest + timedelta(days=1)
        try:
            table = fetch(
                client,
                "index_daily",
                ts_code=code,
                start_date=_compact(start),
                end_date=_compact(done),
            )
        except Exception as exc:  # noqa: BLE001
            result.failures.append(f"index_daily {code}: {type(exc).__name__}")
            continue
        add("index_daily", table, f"{code}-{_compact(start)}-{_compact(done)}")

    try:
        parts = [
            fetch(client, "stock_basic", exchange="", list_status=status)
            for status in LIST_STATUSES
        ]
        add("stock_basic", pa.concat_tables(parts), "snapshot")
    except Exception as exc:  # noqa: BLE001
        result.failures.append(f"stock_basic: {type(exc).__name__}")

    record = {
        "started_at": started.astimezone(UTC).isoformat(timespec="seconds"),
        "finished_at": clock_fn().astimezone(UTC).isoformat(timespec="seconds"),
        "through": result.sessions[-1] if result.sessions else None,
        "sessions": result.sessions,
        "datasets": result.rows,
        "written": result.written,
        "failures": result.failures,
    }
    with (root / "updates.jsonl").open("a") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    return result


def _client() -> Client:
    from trademaster.research.tushare import RateLimitedTushareClient

    return RateLimitedTushareClient.from_environment()


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0] if __doc__ else None,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--update", action="store_true", required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    started = time.monotonic()
    result = update(
        args.root.resolve(),
        _client(),
        through=args.through,
        dry_run=args.dry_run,
    )
    log(
        step="done",
        sessions=result.sessions,
        rows=result.rows,
        written=result.written,
        failures=result.failures,
        seconds=round(time.monotonic() - started, 1),
    )
    sys.exit(1 if result.failures else 0)


if __name__ == "__main__":
    main()
