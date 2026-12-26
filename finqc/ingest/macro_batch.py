"""Share successful macro fetches between the processes of one short-lived batch.

`jobs/long_term.sh --sync` runs `jobs/daily.sh` and then the research brief's refresh, and both
download some of the same series. The script exports ``FINQC_MACRO_BATCH=<id>`` for the whole
sync; `finqc.ingest.macro.run` then tags each fetch log line with the id and, before
downloading a series, reuses the latest fetch of that series when all of these hold:

- it is the last line of ``<root>/<source>/<series>/fetch.jsonl`` (same data root, source and
  series) and carries the same batch id, so a later fetch outside the batch forces a new one;
- the batch is fresh: started at most `MAX_AGE` ago and not in the future;
- the latest vintage exists, still passes `validate` for the source's columns and its content
  hash equals the logged one.

Only successes are logged, so a failed series is fetched again by the next call. Without the
variable (manual runs) nothing changes, except that `macro_position --fetch` keeps a very large
file it read a few days ago (`recent`). The variable carries only an id checked against `ID_RE`, never a path. Each series is fetched under an exclusive `flock` on
``<root>/.locks/<source>.<series>.lock``, so two processes of a batch do not download it twice
and concurrent writers never race on a vintage name. Lock files are empty and never deleted.

Create an id in a shell with::

    FINQC_MACRO_BATCH="$(date -u +%Y%m%dT%H%M%SZ)-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \\n')"
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from finqc.ingest.macro_common import content_hash, read_vintage, validate, vintages

ENV = "FINQC_MACRO_BATCH"
STAMP = "%Y%m%dT%H%M%SZ"
ID_RE = re.compile(r"(\d{8}T\d{6}Z)-[0-9a-f]{12}")
MAX_AGE = timedelta(hours=6)
SKEW = timedelta(minutes=5)
_NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


@dataclass(frozen=True)
class Batch:
    id: str
    started: datetime


def current(now: datetime, environ: Mapping[str, str] = os.environ) -> Batch | None:
    """The active batch, or None if the variable is unset, malformed or not fresh."""
    value = environ.get(ENV, "")
    if not value:
        return None
    match = ID_RE.fullmatch(value)
    if match is None:
        print(f"macro: ignoring malformed {ENV}", file=sys.stderr)
        return None
    try:
        started = datetime.strptime(match.group(1), STAMP).replace(tzinfo=UTC)
    except ValueError:
        return None
    if not started - SKEW <= now <= started + MAX_AGE:
        print(f"macro: ignoring expired {ENV}", file=sys.stderr)
        return None
    return Batch(value, started)


def last_record(directory: Path, *, past_damage: bool = False) -> dict[str, Any] | None:
    """The last fetch log line of a series, or None if missing or unreadable.

    A damaged line, in its text or its encoding, only means that the series is fetched again.
    With `past_damage` the last readable line counts instead, for files too large for that."""
    try:
        lines = (directory / "fetch.jsonl").read_bytes().splitlines()
    except OSError:
        return None
    name = f"{directory.parent.name}/{directory.name}"
    for back, line in enumerate(reversed(lines)):
        try:
            record = json.loads(line.decode())  # UnicodeDecodeError is a ValueError too
        except ValueError as error:
            if not back:
                print(
                    f"macro: unreadable last line in the fetch log of {name}: {error}",
                    file=sys.stderr,
                )
            if past_damage:
                continue
            return None
        if isinstance(record, dict) and ("sha256" in record or not past_damage):
            return record
        if not past_damage:
            return None
    return None


def reusable(
    root: Path, source: str, series: str, columns: tuple[str, ...], batch: Batch
) -> dict[str, Any] | None:
    """The logged fetch of this series in this batch if its vintage is still valid, else None."""
    record = recent(root, source, series, columns, batch.started - SKEW, batch.started + MAX_AGE)
    return record if record and record.get("batch") == batch.id else None


def recent(
    root: Path,
    source: str,
    series: str,
    columns: tuple[str, ...],
    since: datetime,
    until: datetime,
    *,
    past_damage: bool = False,
) -> dict[str, Any] | None:
    """The last logged fetch of this series if made between two instants and still valid.

    With `past_damage` damaged lines at the end of the log are passed over. A fetch they hid
    is noticed when it changed the content: the latest vintage no longer matches the record."""
    directory = root / source / series
    record = last_record(directory, past_damage=past_damage)
    if not record:
        return None
    if (record.get("source"), record.get("series")) != (source, series):
        return None
    try:
        fetched = datetime.strptime(str(record["fetched_at"]), STAMP).replace(
            tzinfo=UTC
        )
        if not since <= fetched <= until:
            return None
        existing = vintages(directory)
        if not existing:
            return None
        frame = validate(read_vintage(existing[-1]), columns)
        if content_hash(frame) != record["sha256"]:
            return None
    except Exception:  # noqa: BLE001 -- any doubt means fetch again
        return None
    return record


@contextmanager
def series_lock(root: Path, source: str, series: str) -> Iterator[None]:
    """Hold an exclusive kernel lock for one series under `root` (released on crash)."""
    for name in (source, series):
        if not _NAME_RE.fullmatch(name):
            raise ValueError(f"unsafe macro name: {name!r}")
    folder = root / ".locks"
    if any(
        p.is_symlink() for p in (root, folder, root / source, root / source / series)
    ):
        raise PermissionError("refusing linked macro path")
    folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(
        folder / f"{source}.{series}.lock",
        os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW,
        0o600,
    )
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)
