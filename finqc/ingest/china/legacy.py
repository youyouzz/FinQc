"""Read an offline export of public Chinese releases without modifying it.

SQLite input is checked against the cutover schema, independently of the live parsers.
Historical scoring also uses the field names stored in each dated Parquet edition.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from finqc.ingest.china import FEEDS, sqlite_v1

# former feed id -> successor id. The same source, so their histories are one lineage.
RENAMED: dict[str, str] = {}


def lineage(feed: str) -> str:
    """Current id of a renamed feed; any other feed is its own lineage."""
    seen = {feed}
    while feed in RENAMED:
        feed = RENAMED[feed]
        if feed in seen:
            raise ValueError("cyclic feed rename")
        seen.add(feed)
    return feed


def export_definitions() -> dict[str, dict]:
    """Original frequencies and fields only. Parser changes cannot alter what is importable."""
    return {
        name: {"freq": frequency, "fields": dict.fromkeys(fields)}
        for name, (frequency, fields) in sqlite_v1.SCHEMA.items()
    }


def known_fields() -> dict[str, set[str]]:
    """Include dormant metrics when resolving ambiguous names on historical forecasts."""
    result = {feed: set(spec["fields"]) for feed, spec in FEEDS.items()}
    for name, (_, fields) in sqlite_v1.SCHEMA.items():
        result.setdefault(name, set()).update(fields)
    return result


@contextmanager
def _open(path: Path) -> Iterator[sqlite3.Connection]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected an exported database file")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("source integrity check failed")
        db.row_factory = sqlite3.Row
        yield db


def read_export(path: Path, when: datetime) -> tuple[list[dict], dict, list[dict]]:
    """Input is an external SQLite export, never used for normal FinQc reads."""
    specs = export_definitions()
    with _open(path) as db:
        versions = []
        state: dict = {"checks": {}, "failures": {}}
        for record in db.execute(
            "SELECT id,feed,period,published,seen,url,payload FROM releases ORDER BY feed,seen,id"
        ):
            row = dict(record)
            row["values"] = json.loads(row.pop("payload"))
            if row["feed"] not in specs or datetime.fromisoformat(row["seen"]) > when:
                raise ValueError("unknown feed or future release")
            if not isinstance(row["values"], dict) or (
                row["values"].keys() - specs[row["feed"]]["fields"].keys()
            ):
                raise ValueError(f"{row['feed']} 指标定义不匹配")
            versions.append(row)
        for r in db.execute("SELECT feed,period,checked,found FROM checks"):
            if r["feed"] not in specs or datetime.fromisoformat(r["checked"]) > when:
                raise ValueError("invalid check metadata")
            state["checks"].setdefault(r["feed"], {})[r["period"]] = {
                "checked": r["checked"],
                "found": bool(r["found"]),
            }
        for r in db.execute("SELECT feed,checked,detail FROM failures"):
            if r["feed"] not in specs or datetime.fromisoformat(r["checked"]) > when:
                raise ValueError("invalid failure metadata")
            state["failures"][r["feed"]] = {
                "checked": r["checked"],
                "detail": r["detail"],
            }
        # The original listing: newest issue first, metrics of one issue in ascending order.
        forecasts = [
            dict(row)
            for row in db.execute(
                "SELECT metric,target,made,basis,estimate,method FROM forecasts ORDER BY made DESC,metric"
            )
        ]
        if not versions or any(
            datetime.fromisoformat(r["made"]) > when for r in forecasts
        ):
            raise ValueError("empty export or future forecast")
    return versions, state, forecasts


def read_reported(path: Path, versions: list[dict]) -> dict | None:
    """Baseline of the last combined report: ``{"keys": {feed: id}, "latest": {feed: period}}``.

    ``keys`` is the largest release id per feed at that report; ``latest`` its largest period,
    recovered from ``versions`` (rows as from :func:`read_export` or ``pit.china_versions``) with
    an id up to that baseline. None without a ``cache`` table or ``reported`` entry. Never reads
    the cached signature or report text.
    """
    specs = export_definitions()
    with _open(path) as db:
        found = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='cache'"
        ).fetchone()
        if not found:
            return None
        columns = {r["name"] for r in db.execute("PRAGMA table_info(cache)")}
        if not {"name", "body"} <= columns:
            raise ValueError("unexpected cache layout")
        rows = db.execute("SELECT body FROM cache WHERE name='reported'").fetchall()
    if not rows:
        return None
    keys = json.loads(rows[-1]["body"])
    if len(rows) > 1 or not isinstance(keys, dict):
        raise ValueError("invalid report baseline")
    known: dict[str, list[dict]] = {}
    for row in versions:
        known.setdefault(row["feed"], []).append(row)
    latest = {}
    for feed, key in keys.items():
        if feed not in specs or type(key) is not int or key < 0:
            raise ValueError("invalid report baseline")
        history = known.get(feed, [])
        if key > max((r["id"] for r in history), default=0):
            raise ValueError(f"{feed} report baseline is after its last release")
        periods = [r["period"] for r in history if r["id"] <= key]
        if periods:
            latest[feed] = max(periods)
    return {"keys": dict(sorted(keys.items())), "latest": dict(sorted(latest.items()))}
