"""Daily incremental update of an IndexOne market root (US or HK).

The full download (`finqc.ingest.indexone.download`) pins its window in `run.json`. An update
extends the data to the latest closed session without re-downloading history:

1. Refresh the Tushare reference data (trade calendar through today, security list) and the
   IndexOne security list, so new listings are seen.
2. `through` = the latest calendar session whose close plus `MarketClock.buffer` has passed.
   IndexOne already serves bars for a session in progress, so later rows are never requested.
   The buffer (1.5 h after the US close, 2 h after the HK close) only keeps the session in
   progress out. IndexOne keeps revising the latest bars for hours after the close (the full
   download, run in the US evening, stored preliminary 2026-11-25 closes for ~3,900 US lines),
   so the latest stored session may be preliminary; the next update's window replaces it.
3. Query every known security for the window from `OVERLAP_SESSIONS` sessions before the
   current end through `through`, `ID_BATCH` ids per request. These rows replace the stored
   ones on the same sessions (step 5), which absorbs bar corrections and late rows.
4. Verify that the stored history before the window is on the fresh basis. Fully adjusted
   prices are rewritten over the whole history after each dividend or split, and
   split-adjusted prices after each split, while raw closes stay put. So on an overlap session
   where the raw close is unchanged but splitAdjClose or adjClose moved by more than
   `TOLERANCE` (prices are rounded to cents: identical values compare equal and any real change
   moves them by at least 0.01), the basis changed and the security's whole history is fetched
   again. A changed raw close is a corrected bar, not a basis change. A stored overlap row that
   the vendor no longer returns also triggers a refetch (otherwise it would linger), as do a
   security whose fresh rows cannot be verified (no stored row in the overlap although it has
   history) and every new security.
5. Readers take the latest fetch per (id, date) (`finqc.ingest.tables.latest_eod_sql`), so the
   window replaces recent rows, a refetched history replaces the old basis, and unchanged
   securities read consistently.

All responses are cached as immutable evidence under `<root>/indexone-updates/`. Refetched and
new securities get a status line in `eod_status-updates.jsonl`; every run appends one record
to `updates.jsonl`. A run that finished without failures extends the data window
(`finqc.ingest.tables.indexone_window`); after a failure the next run repeats the same window
and retries the refetches that failed.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from time import monotonic
from typing import Any
from zoneinfo import ZoneInfo

import duckdb
import pandas as pd
import pyarrow as pa
from trademaster.data import IndexOneDataSource
from trademaster.data.indexone_client import IndexOneCredentialError

from finqc.ingest import tables
from finqc.ingest.indexone import EOD_FIELDS, START, Universe, _last_status, log

OVERLAP_SESSIONS = 7
ID_BATCH = 1_000
WINDOW_PAGE_LIMIT = 100_000
HISTORY_BATCH = 25  # ~17 years x 252 sessions x 25 ids stays under HISTORY_PAGE_LIMIT
HISTORY_PAGE_LIMIT = 200_000
TOLERANCE = 0.005

UPDATE_CACHE = "indexone-updates"
UPDATE_STATUS = "eod_status-updates.jsonl"


@dataclass(frozen=True)
class MarketClock:
    timezone: str
    close: time
    buffer: timedelta

    def closed(self, session: date, now: datetime) -> bool:
        closing = datetime.combine(session, self.close, ZoneInfo(self.timezone))
        return closing + self.buffer <= now


CLOCKS = {
    "us": MarketClock("America/New_York", time(16), timedelta(hours=1, minutes=30)),
    "hk": MarketClock("Asia/Hong_Kong", time(16), timedelta(hours=2)),
}

Source = Any  # IndexOneDataSource, or a test double with the same query methods
SourceFactory = Callable[[Path], Any]


def _default_source(path: Path) -> Any:
    return IndexOneDataSource(root=path, refresh=True)


def open_sessions(root: Path) -> list[date]:
    """Open sessions of the market's Tushare calendar (every stored snapshot, merged)."""
    files = tables._files(root, "tushare/*_tradecal/*.parquet")
    with duckdb.connect() as con:
        rows = con.execute(
            "SELECT DISTINCT strptime(cal_date, '%Y%m%d')::DATE "
            f"FROM read_parquet({files}) WHERE is_open = 1 ORDER BY 1"
        ).fetchall()
    return [r[0] for r in rows]


def last_closed_session(
    sessions: Sequence[date], now: datetime, clock: MarketClock
) -> date | None:
    closed = [s for s in sessions if clock.closed(s, now)]
    return closed[-1] if closed else None


def window_start(sessions: Sequence[date], end: date, overlap: int) -> date:
    """The session `overlap - 1` sessions before the last session at or before `end`."""
    known = [s for s in sessions if s <= end]
    if not known:
        raise ValueError(f"no calendar session at or before {end}")
    return known[max(0, len(known) - overlap)]


def _recorded_runs(root: Path) -> list[tuple[str, str]]:
    """(started_at, finished_at + 1 s) of every update recorded in `updates.jsonl`."""
    path = root / "updates.jsonl"
    runs = []
    if path.exists():
        for line in path.read_text().splitlines():
            record = json.loads(line)
            end = datetime.fromisoformat(record["finished_at"]) + timedelta(seconds=1)
            runs.append((record["started_at"], end.isoformat()))
    return runs


def existing_rows(root: Path, since: date, work: Path) -> pd.DataFrame:
    """Stored EOD rows on or after `since`, the latest fetch winning (id, d, close, sac, ac).

    Evidence that an interrupted update left in the update cache is ignored: its window rows
    may already be on a new basis that the run never verified, and comparing against them
    would hide the change. The next update's window replaces those rows anyway.
    """
    files = tables._files(root, "indexone*/raw/indexone/i1_core_eod/*.parquet")
    recorded = " OR ".join(
        f"f.fetched_at BETWEEN TIMESTAMPTZ '{a}' AND TIMESTAMPTZ '{b}'"
        for a, b in _recorded_runs(root)
    )
    where = (
        f"r.date >= '{since}'"  # ISO date strings: Parquet statistics prune the scan
        f" AND (position('/{UPDATE_CACHE}/' IN r.filename) = 0 OR {recorded or 'FALSE'})"
    )
    con = tables.connect(work)
    try:
        tables.register_fetched(con, root)
        sql = tables.latest_eod_sql(files, where)
        return con.execute(f"SELECT id, d, close, sac, ac FROM ({sql})").df()
    finally:
        con.close()


def _eod_params(ids: Sequence[str], start: date, end: date) -> dict[str, Any]:
    return {
        "filters": [
            {"field": "id", "operator": "in", "value": list(ids)},
            {"field": "date", "operator": "gte", "value": start.isoformat()},
            {"field": "date", "operator": "lte", "value": end.isoformat()},
        ]
    }


def _query(
    source: Source,
    ids: Sequence[str],
    start: date,
    end: date,
    page_limit: int,
    failed: list[str],
) -> list[pa.Table]:
    """Query a batch of ids; on any error other than credentials, halve the batch (the row
    ceiling is the usual cause) down to single ids, recording the ids that still fail."""
    try:
        result = source.query_with_evidence(
            "eod",
            params=_eod_params(ids, start, end),
            fields=EOD_FIELDS,
            page_limit=page_limit,
        )
    except IndexOneCredentialError:
        raise
    except Exception as exc:  # noqa: BLE001 - transient network, row ceiling or schema errors
        if len(ids) == 1:
            log(
                step="update_failed",
                id=ids[0],
                error=f"{type(exc).__name__}: {exc}"[:300],
            )
            failed.extend(ids)
            return []
        half = len(ids) // 2
        return _query(source, ids[:half], start, end, page_limit, failed) + _query(
            source, ids[half:], start, end, page_limit, failed
        )
    return [result.table]


def _frame(parts: Iterable[pa.Table]) -> pd.DataFrame:
    columns = ["id", "d", "close", "sac", "ac"]
    frames = [
        t.select(["id", "date", "close", "splitAdjClose", "adjClose"])
        .rename_columns(columns)
        .to_pandas()
        for t in parts
        if t.num_rows
    ]
    if not frames:
        return pd.DataFrame(columns=columns)
    frame = pd.concat(frames, ignore_index=True)
    frame["d"] = pd.to_datetime(frame["d"]).dt.date
    return frame


def basis_changed(
    stored: pd.DataFrame, fresh: pd.DataFrame, start: date, verify_end: date
) -> set[str]:
    """Ids whose stored history may not be on the fresh basis, judged on the stored rows of
    sessions in [start, verify_end]: the raw close is unchanged but the split-adjusted or
    adjusted close moved, or the vendor no longer returns the row. Rows only in the fresh
    window and corrected raw closes are not basis changes: the window replaces those rows."""

    def overlap(frame: pd.DataFrame) -> pd.DataFrame:
        days = pd.to_datetime(frame["d"]).dt.date
        return frame[(days >= start) & (days <= verify_end)].assign(d=days)

    merged = overlap(stored).merge(
        overlap(fresh),
        on=["id", "d"],
        how="left",
        suffixes=("_old", "_new"),
        indicator=True,
    )

    def differs(column: str) -> pd.Series:
        old = pd.to_numeric(merged[f"{column}_old"], errors="coerce")
        new = pd.to_numeric(merged[f"{column}_new"], errors="coerce")
        return (old.isna() != new.isna()) | ((old - new).abs() > TOLERANCE)

    gone = merged["_merge"] == "left_only"
    same_bar = ~gone & ~differs("close")
    moved = same_bar & (differs("sac") | differs("ac"))
    return set(merged.loc[gone | moved, "id"])


def unverifiable(
    stored: pd.DataFrame, fresh: pd.DataFrame, has_history: set[str], start: date
) -> set[str]:
    """Ids with fresh rows but no stored row since `start`, although they have history: a
    resumed suspension, whose basis may have changed meanwhile."""
    stored_ids = set(stored.loc[pd.to_datetime(stored["d"]).dt.date >= start, "id"])
    return (set(fresh["id"]) & has_history) - stored_ids


def fetch_histories(
    source: Source,
    ids: Sequence[str],
    through: date,
    symbols: dict[str, str],
    status_path: Path,
) -> list[str]:
    """Fetch whole histories in batches and write one status line per id; return failed ids."""
    failed: list[str] = []
    started = monotonic()
    with status_path.open("a") as status:
        for i in range(0, len(ids), HISTORY_BATCH):
            batch = list(ids[i : i + HISTORY_BATCH])
            batch_failed: list[str] = []
            parts = _query(
                source, batch, START, through, HISTORY_PAGE_LIMIT, batch_failed
            )
            failed.extend(batch_failed)
            frame = _frame(parts)
            at = datetime.now(UTC).isoformat(timespec="seconds")
            for sid in batch:
                if sid in batch_failed:
                    record: dict[str, Any] = {
                        "status": "failed",
                        "error": "update refetch",
                    }
                else:
                    days = sorted(str(d) for d in frame.loc[frame["id"] == sid, "d"])
                    record = {
                        "status": "ok" if days else "empty",
                        "rows": len(days),
                        "first": days[0] if days else None,
                        "last": days[-1] if days else None,
                    }
                line = {"id": sid, "symbol": symbols.get(sid), **record, "at": at}
                status.write(json.dumps(line, ensure_ascii=False) + "\n")
            status.flush()
            log(
                step="refetch",
                done=min(i + HISTORY_BATCH, len(ids)),
                of=len(ids),
                elapsed_s=round(monotonic() - started),
            )
    return failed


def update(
    root: Path,
    market: str,
    universe: Universe,
    fetch_reference: Callable[[Path, dict[str, str]], None] | None,
    *,
    work: Path = Path("data/runs/qc"),
    now: datetime | None = None,
    source_factory: SourceFactory = _default_source,
) -> int:
    """Run one incremental update; return the number of failed ids."""
    clock = CLOCKS[market]
    now = now or datetime.now(UTC)
    started = datetime.now(UTC).isoformat(timespec="seconds")
    window = tables.indexone_window(root)
    previous_end = date.fromisoformat(window["end"])
    if fetch_reference is not None:
        today = now.astimezone(ZoneInfo(clock.timezone)).date()
        # Through today only: future sessions in the calendar would read as missing data.
        fetch_reference(root, {"start": START.isoformat(), "end": today.isoformat()})
    sessions = open_sessions(root)
    through = last_closed_session(sessions, now, clock)
    if through is None:
        raise SystemExit("no closed session in the trade calendar")
    start = window_start(sessions, previous_end, OVERLAP_SESSIONS)
    log(
        step="update",
        market=market,
        previous_end=previous_end,
        start=start,
        through=through,
    )

    stored = existing_rows(root, start, work / f"update-{market}.duckdb")
    status = _last_status(root)
    has_history = {
        k for k, v in status.items() if v["status"] == "ok" and v.get("rows")
    }
    previous = tables.last_indexone_update(root)
    # Failed stock refetches may already have window rows on a new basis.
    pending = set(previous.get("refetch_failed", []))
    fund_ids: set[str] = set()
    optional: dict[str, Any] = {}

    with source_factory(root / UPDATE_CACHE) as source:
        listed = universe(source)
        if market == "hk":
            from finqc.ingest import hk

            fund_ids = hk.fund_ids(listed, status)
            pending -= fund_ids
        symbols = {r["id"]: r["symbol"] for r in listed} | {
            k: v.get("symbol") for k, v in status.items()
        }
        new_ids = sorted({r["id"] for r in listed} - set(status) - fund_ids)
        known = sorted(set(status) - fund_ids)
        window_failed: list[str] = []
        parts: list[pa.Table] = []
        for i in range(0, len(known), ID_BATCH):
            parts += _query(
                source,
                known[i : i + ID_BATCH],
                start,
                through,
                WINDOW_PAGE_LIMIT,
                window_failed,
            )
            log(step="window", done=min(i + ID_BATCH, len(known)), of=len(known))
        fresh = _frame(parts)
        verify_end = min(previous_end, through)
        changed = basis_changed(stored, fresh, start, verify_end) - fund_ids
        resumed = unverifiable(stored, fresh, has_history, start)
        emerging = (
            set(fresh["id"]) - has_history
        )  # first rows of a line stored as empty
        refetch = sorted(
            ((changed | resumed | emerging | pending) - set(window_failed))
            | set(new_ids)
        )
        log(
            step="verify",
            window_rows=len(fresh),
            changed=len(changed),
            resumed=len(resumed),
            emerging=len(emerging),
            pending=len(pending),
            new=len(new_ids),
        )
        refetch_failed = fetch_histories(
            source, refetch, through, symbols, root / UPDATE_STATUS
        )
        if market == "hk":
            funds = hk.update_funds(
                source,
                listed,
                root,
                stored,
                start,
                through,
                previous_end,
                previous.get("hk_funds", {}),
            )
            admitted = {r["id"] for r in funds.values() if r["status"] == "ok"}
            optional = {
                "hk_funds": funds,
                "hk_fund_excluded_ids": sorted(fund_ids - admitted),
            }

    failures = len(window_failed) + len(refetch_failed)
    record = {
        "started_at": started,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "previous_end": previous_end.isoformat(),
        "window_start": start.isoformat(),
        "through": through.isoformat(),
        "ids_queried": len(known),
        "rows": len(fresh),
        "refetched": len(refetch),
        "refetched_ids": refetch,
        "new_ids": new_ids,
        "window_failed": sorted(window_failed),
        "refetch_failed": sorted(refetch_failed),
        "failures": failures,
        **optional,
    }
    with (root / "updates.jsonl").open("a") as out:
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
    log(
        step="update_done",
        **{k: v for k, v in record.items() if not k.endswith("_ids")},
    )
    return failures
