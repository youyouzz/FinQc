"""Cross-period notes on research subjects, anchored to a packet or a verified public report.

Rules:

- A note is one ``track-<id>.private.json`` file (0600) inside the newest research packet
  or its private research root for public-report anchors. Never edit a prior note.
- A note without ``follows`` opens an independent question (a thread) on its instrument; one
  instrument may carry several open threads. ``follows`` continues ("followup") or corrects
  ("correction") the latest note of a thread. Threads never fork and never change instrument.
- The current judgement of a thread is its latest note at the cutoff. An "open" one is due when its
  ``next_review`` has come or, without a date, after ``IDLE_DAYS`` without a new record. The local
  universe file may set another number as ``idle_days``. The weekly brief and ``due`` share this rule.
  ``due --as-of`` takes the number that was known then, from that file or from the packet of the time.
  ``due`` also lists what waits for a ``next_event`` without a date, marked as not due yet.
- ``created_at`` is the real clock at writing time and cannot be supplied. Reads keep only packets
  and notes made by the cutoff, through ``archive.records`` and ``pit.local_record``.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import secrets
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

from finqc.features import pit, subjects
from finqc.research import archive, evidence, report_index
from finqc.research.archive import LOCAL

VERSION = "research-tracking@2"  # the stored record; the due rule belongs to reviews.VERSION
READABLE = {VERSION, "research-tracking@1"}
KIND = "research"
STATUSES = ("open", "confirmed", "refuted", "closed")
TEXTS = ("question", "thesis", "next_event", "forecast", "actual", "deviation")
LISTS = ("sources", "evidence", "assumptions", "counter_evidence")
FIELDS = {
    "snapshot",
    "report_ref",
    "references",
    "subject_id",
    "watch",
    "instrument_id",
    "symbol",
    "follows",
    "kind",
    "status",
    "next_review",
}
FIELDS |= {*TEXTS, *LISTS}
PACKET = re.compile(r"\d{8}T\d{6}-research")
IDENT = re.compile(r"[A-Za-z0-9][^\s/\\]*")
LIMIT, ITEMS = 4000, 50
IDLE_DAYS = 28
UNIVERSE = "universe.private.json"


def _now() -> datetime:
    return datetime.now(LOCAL)


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _notes(folder: Path, when: datetime) -> list[dict[str, Any]]:
    """All notes made by ``when``, newest first, each checked against its own packet."""
    notes = []

    def packets():
        yield folder, None
        for path, snapshot in archive.records(folder, KIND, when):
            yield path.parent, snapshot

    for packet, snapshot in packets():
        for file in sorted(packet.glob("track-*.private.json")):
            if file.is_symlink():
                raise PermissionError("refusing linked tracking record")
            if not file.is_file() or file.stat().st_mtime > when.timestamp():
                continue
            note = pit.local_record(file, when)
            if (
                note.get("version") not in READABLE
                or file.name != f"track-{note.get('id')}.private.json"
            ):
                raise ValueError("misfiled tracking record")
            if snapshot is None:
                ref = note.get("report_ref")
                if (
                    not ref
                    or note.get("snapshot") != ref
                    or not any(c.get("ref") == ref for c in note.get("citations", []))
                ):
                    raise ValueError("misfiled tracking record")
            elif (
                note.get("snapshot") != packet.name
                or note.get("report_ref")
                or (
                    not note.get("follows")
                    and note["instrument_id"] not in (snapshot.get("instruments") or {})
                    and note["instrument_id"] not in snapshot.get("subject_ids", [])
                )
            ):
                raise ValueError("misfiled tracking record")
            note["subject_id"] = note["instrument_id"]
            notes.append(note)
    return sorted(notes, key=lambda n: (_time(n["created_at"]), n["id"]), reverse=True)


def history(
    folder: Path, when: datetime, instrument_id: str | None = None
) -> list[dict[str, Any]]:
    """Notes visible at ``when``, newest first; ``current`` marks the latest note of each thread.

    With ``instrument_id``, whole threads on that subject or watching it in any of their notes."""
    seen: set[str] = set()
    result = []
    for note in _notes(folder, when):
        result.append(dict(note, current=note["thread"] not in seen))
        seen.add(note["thread"])
    if instrument_id is None:
        return result
    threads = {
        n["thread"]
        for n in result
        if instrument_id in (n["instrument_id"], *n.get("watch", []))
    }
    return [n for n in result if n["thread"] in threads]


def idle_limit(universe: dict[str, Any]) -> int:
    """Days without a record after which an undated question comes due."""
    value = universe.get("idle_days", IDLE_DAYS)
    if type(value) is not int or value < 1:
        raise ValueError("idle_days must be a positive whole number")
    return value


def limit_at(folder: Path, when: datetime) -> tuple[int, str | None]:
    """The idle limit as known at the cutoff, and a note where nothing recorded it.

    The local file counts if it already stood then. Later, only the packets can tell."""
    local = folder / UNIVERSE
    if not local.exists():
        return IDLE_DAYS, None
    if local.stat().st_mtime <= when.timestamp():
        return idle_limit(pit.local_record(local, when)), None
    packet = archive.previous(folder, KIND, when) or {}
    if limit := packet.get("tracking", {}).get("idle_limit"):
        return limit, None
    return IDLE_DAYS, (
        f"no idle limit on record at the cutoff, using the default of {IDLE_DAYS} days"
    )


def standing(
    note: dict[str, Any], notes: list[dict[str, Any]], day: date, limit: int
) -> dict[str, Any]:
    """Whether a current note is due, how long it has been idle, and whether nothing in its
    thread ever said what would prove it wrong."""
    made, review = note.get("created_at"), note.get("next_review")
    idle = (day - _time(made).astimezone(LOCAL).date()).days if made else 0
    return {
        "due": date.fromisoformat(review) <= day if review else idle >= limit,
        "idle_days": idle,
        "untestable": not any(
            n.get("counter_evidence") for n in notes if n["thread"] == note["thread"]
        ),
    }


def due(
    folder: Path, when: datetime, day: date | None = None, limit: int = IDLE_DAYS
) -> list[dict[str, Any]]:
    """Open current notes to check by ``day``: dated reviews first, then the undated ones."""
    day = day or when.astimezone(LOCAL).date()
    notes = history(folder, when)
    items = []
    for note in notes:
        if not note["current"] or note["status"] != "open":
            continue
        state = standing(note, notes, day, limit)
        if state["due"] or (note["next_event"] and not note["next_review"]):
            items.append(note | state)
    return sorted(
        items,
        key=lambda n: (
            n["next_review"] is None,
            n["next_review"] or "",
            not n["due"],
            n["created_at"],
        ),
    )


def _text(entry: dict[str, Any], key: str) -> str | None:
    value = entry.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > LIMIT:
        raise ValueError(f"{key} must be non-empty text up to {LIMIT} characters")
    return value


def _list(entry: dict[str, Any], key: str) -> list[str]:
    value = entry.get(key, [])
    if not isinstance(value, list) or len(value) > ITEMS:
        raise ValueError(f"{key} must be a list of up to {ITEMS} items")
    for item in value:
        if not isinstance(item, str) or not item.strip() or len(item) > LIMIT:
            raise ValueError(f"{key} items must be non-empty text")
    return value


def _build(folder: Path, entry: Any, now: datetime) -> tuple[Path, dict[str, Any]]:
    if not isinstance(entry, dict) or not set(entry) <= FIELDS:
        raise ValueError("unsupported fields; created_at and ids are assigned on write")
    instrument = entry.get("subject_id", entry.get("instrument_id"))
    if not isinstance(instrument, str) or not IDENT.fullmatch(instrument):
        raise ValueError("invalid instrument_id")
    if entry.get("instrument_id", instrument) != instrument:
        raise ValueError("conflicting subject_id and instrument_id")
    public = entry.get("report_ref")
    references = list(_list(entry, "references"))
    snapshot: dict = {}
    if public is not None:
        if "snapshot" in entry or not isinstance(public, str) or not public:
            raise ValueError("provide either snapshot or report_ref")
        packet, name, cutoff = folder, public, now
        references.insert(0, public)
    else:
        latest = next(archive.records(folder, KIND, now), None)
        if not latest:
            raise ValueError("no research packet")
        path, snapshot = latest
        packet = path.parent
        name = entry.get("snapshot", "")
        if not isinstance(name, str) or not PACKET.fullmatch(name):
            raise ValueError("snapshot must name a research packet")
        if name != packet.name:
            raise ValueError("snapshot is not the current research packet")
        cutoff = _time(snapshot["created_at"]) if snapshot.get("created_at") else now

    citations = []
    available = report_index.query(pit.DATA, cutoff) if references else []
    valid = {r["ref"]: r for r in available if evidence.current(r, cutoff)}
    for ref in dict.fromkeys(references):
        if ref not in valid:
            raise ValueError(
                "unknown, historical, expired or unavailable report reference"
            )
        citations.append(report_index.citation(valid[ref]))
    if public:
        source = valid[public]
        if (
            next(
                r
                for r in valid.values()
                if (r["skill"], r["scope"]) == (source["skill"], source["scope"])
            )
            is not source
        ):
            raise ValueError("report_ref must name the latest report of its scope")
        if instrument not in source["subjects"]:
            raise ValueError("subject absent from the cited report")
        catalog = subjects.catalog()
    else:
        catalog = dict(snapshot.get("instruments") or {})
        catalog.update(snapshot.get("local_subjects", {}))
        # Use the packet's identities even if the live catalog was extended or renamed.
        for sid in snapshot.get("subject_ids", []):
            catalog.setdefault(
                sid,
                {"id": sid, "name": snapshot.get("subject_names", {}).get(sid, sid)},
            )
    meta = catalog.get(instrument)
    if meta is not None and (
        not isinstance(meta, dict) or meta.get("id") != instrument
    ):
        raise ValueError("malformed instruments in snapshot")
    parent = None
    if entry.get("follows") is None:
        kind = entry.get("kind", "new")
        if kind != "new" or meta is None or meta.get("retired"):
            raise ValueError("a new question needs an instrument of this snapshot")
    else:
        notes = _notes(folder, now)
        parent = next((n for n in notes if n["id"] == entry["follows"]), None)
        if parent is None or parent["instrument_id"] != instrument:
            raise ValueError("follows must name an earlier record of this instrument")
        if next(n for n in notes if n["thread"] == parent["thread"]) is not parent:
            raise ValueError("follows must name the latest record of its thread")
        if now <= _time(parent["created_at"]):
            raise ValueError("clock is behind the followed record")
        kind = entry.get("kind", "followup")
        if kind not in ("followup", "correction"):
            raise ValueError("kind must be followup or correction")
    watch = (
        _list(entry, "watch") if "watch" in entry else (parent or {}).get("watch", [])
    )
    if "watch" in entry and any(i not in catalog for i in watch):
        raise ValueError("unknown watched subject")
    symbol = (meta or parent or {}).get("symbol")
    if meta is not None and parent is not None and parent["symbol"] != symbol:
        raise ValueError("instrument identity changed since the followed record")
    source_id = snapshot.get("prices", {}).get(symbol, {}).get("source_id")
    previous_source = (parent or {}).get("source_id")
    if previous_source and source_id and previous_source != source_id:
        raise ValueError("security identity changed since the followed record")
    if "symbol" in entry and entry["symbol"] != symbol:
        raise ValueError("symbol does not match instrument_id")
    status = entry.get("status", "open")
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    review = entry.get("next_review")
    if review is not None:
        try:
            if date.fromisoformat(review) < now.date():
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("next_review must be an ISO date from today on") from None
    texts = {key: _text(entry, key) for key in TEXTS}
    if texts["thesis"] is None:
        raise ValueError("thesis is required")
    ident = f"{now:%Y%m%dT%H%M%S}-{secrets.token_hex(4)}"
    note = {
        "id": ident,
        "version": VERSION,
        "snapshot": name,
        "subject_id": instrument,
        "report_ref": public,
        "citations": citations,
        "cited_events": sorted(
            {e["id"] for ref in references for e in valid[ref]["events"]}
        ),
        "watch": list(dict.fromkeys(watch)),
        "instrument_id": instrument,
        "symbol": symbol,
        "source_id": source_id or previous_source,
        "name": (meta or parent or {}).get("name"),
        "thread": parent["thread"] if parent else ident,
        "follows": parent["id"] if parent else None,
        "kind": kind,
        "status": status,
        "as_of": now.date().isoformat(),
        "created_at": now.isoformat(),
        "next_review": review,
        **texts,
        **{key: _list(entry, key) for key in LISTS},
    }
    return packet, note


def _store(packet: Path, note: dict[str, Any]) -> Path:
    """Write once: stage under an unused name, then hard-link so an existing file is never replaced."""
    target = packet / f"track-{note['id']}.private.json"
    stage = packet / f".track-{note['id']}.private.tmp"
    text = json.dumps(note, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    fd = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(stage, target, follow_symlinks=False)
    finally:
        stage.unlink(missing_ok=True)
    return target


def append(folder: Path, entry: Any, *, write: bool = False) -> dict[str, Any]:
    """Validate a note against the current research packet; only ``write=True`` stores it."""
    if (
        folder.is_symlink()
        or folder.resolve() != archive.private_dir(KIND, create=False).resolve()
    ):
        raise PermissionError("tracking records belong to the research archive")
    if not write:
        return _build(folder, entry, _now().astimezone(LOCAL))[1]
    lock = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        packet, note = _build(folder, entry, _now().astimezone(LOCAL))
        _store(packet, note)
    finally:
        os.close(lock)
    return note


def _cutoff(text: str | None) -> datetime:
    if text is None:
        return _now()
    when = datetime.fromisoformat(text)
    return when if when.tzinfo else when.replace(tzinfo=LOCAL)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m finqc.research.tracking",
        description="Read or append research notes. Nothing is written without append --write.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("history", "due"):
        command = commands.add_parser(name)
        command.add_argument("--as-of", help="cutoff time, ISO; default now")
    commands.choices["history"].add_argument(
        "--instrument", "--subject", help="threads on this subject or watching it"
    )
    commands.choices["due"].add_argument(
        "--on", help="review date, ISO; default cutoff date"
    )
    commands.add_parser("append", help="JSON note on stdin").add_argument(
        "--write", action="store_true", help="store the note; default only validates"
    )
    args = parser.parse_args(argv)
    try:
        folder = archive.private_dir(
            KIND, create=args.command == "append" and args.write
        )
        if args.command == "append":
            result: Any = append(folder, json.loads(sys.stdin.read()), write=args.write)
        elif args.command == "history":
            result = history(folder, _cutoff(args.as_of), args.instrument)
        else:
            day = date.fromisoformat(args.on) if args.on else None
            when = _cutoff(args.as_of)
            limit, note = limit_at(folder, when)
            if note:
                print(f"note: {note}", file=sys.stderr)
            result = due(folder, when, day, limit)
    except json.JSONDecodeError:
        return _fail("invalid JSON")
    except PermissionError as exc:
        return _fail(str(exc) if exc.errno is None else "permission denied")
    except ValueError as exc:
        return _fail(str(exc))
    except (OSError, subprocess.CalledProcessError):
        return _fail("research archive unavailable")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
