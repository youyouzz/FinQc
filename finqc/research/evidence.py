"""Citable changes from public reports. Nothing here writes findings back into a public source."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from finqc.features import pit, subjects
from finqc.research import report_index as index
from finqc.research.archive import LOCAL

#: @3: a gap in the reports is neither the end of an alert nor, afterwards, a new one. A release
#: stored again with more fields is news about those fields alone.
VERSION = "research-events@3"
# Expiry of a saved interpretation, separate from freshness checks on its underlying inputs.
MAX_DAYS = {index.POSITION: 7, index.CHINA: 35}
_STARTED = re.compile(r"(alert:[^:]+:[^:]+):\d{4}-\d\d-\d\d")


def current(row: dict, when: datetime) -> bool:
    """Shared admission rule for automated reviews and new citations."""
    age = (when.astimezone(LOCAL).date() - date.fromisoformat(row["as_of"])).days
    return not row["historical"] and 0 <= age <= MAX_DAYS[row["skill"]]


def _usable(row: dict) -> bool:
    """The reading can support an event, and so can its silence."""
    return not (
        row["missing"]
        or row["value"] is None
        or row["hindsight"]
        or row["grade"] == "C"
        or row["stale"]
    )


def event_id(raw: str) -> str:
    """Position reports up to @4 ended an alert id with the day it began. One alert, one id."""
    match = _STARTED.fullmatch(raw)
    return match[1] if match else raw


def position(data: dict) -> tuple[list[str], list[dict]]:
    """Keep the source's actual judgements. Never promote hindsight or stale data to events."""
    ids, events = [], []
    active: dict[str, list[dict]] = {}
    for alert in data["alerts"]:
        if alert.get("on"):
            active.setdefault(alert["factor"], []).append(alert)
    for key, row in data["readings"].items():
        fid = key.rsplit("@", 1)[0]
        if not _usable(row):
            continue
        subject = subjects.factor_id(fid)
        ids.append(subject)
        details = {
            "subjects": [subject],
            "period": row["data_date"],
            "value": row["value"],
            "unit": row["unit"],
            "factor": key,
        }
        if fid in data["extreme_ids"] and not row["short"]:
            events.append(
                dict(
                    details,
                    id=f"extreme:{key}:{row['side']}",
                    label=f"{row['label']}处于历史极端区间",
                )
            )
        for alert in active.get(fid, []):
            events.append(
                dict(
                    details,
                    id=f"alert:{key}:{alert['id']}",
                    label=alert["label"],
                )
            )
    return ids, events


def _same(versions: Iterable[dict], update: dict) -> dict[str, list[int]]:
    """The other editions of a period that had the same figure, by field.

    A period is stored again as a whole when the parser learns a field or one figure changes."""
    same: dict[str, list[int]] = {}
    for row in versions:
        if row["id"] == update["id"]:
            continue
        for k, v in update["values"].items():
            if row["values"].get(k) == v:
                same.setdefault(k, []).append(row["id"])
    return same


def china(
    feeds: dict,
    data: dict,
    coverage: dict,
    titles: dict,
    versions: Callable[[str, str], Iterable[dict]] | None = None,
) -> tuple[list[str], list[dict]]:
    """The period and edition distinguish restatements from a new reporting period.

    `versions(feed, period)` gives the stored editions of one period. `same` then lists the other
    editions of the period that had a subject's figure, for readers who know one of them. An
    edition that is lost is simply not listed."""
    ids, events = [], []
    for feed in feeds:
        rows = data.get(feed, {})
        if not rows:
            continue
        period = max(rows)
        row = rows[period]
        fields = [
            subjects.china_id(feed, k)
            for k in row["values"]
            if k in feeds[feed]["fields"]
        ]
        ids.extend(fields)
        quality = coverage[feed]
        if (
            not fields
            or quality.get("error")
            or any(p > period for p in quality.get("missing", []))
        ):
            continue
        # Backfills can revise an earlier period without changing the latest release.
        changed, update = max(rows.items(), key=lambda pair: pair[1]["id"])
        edition = update["id"]
        affected = [
            subjects.china_id(feed, k)
            for k in update["values"]
            if k in feeds[feed]["fields"]
        ]
        if not affected:
            continue
        ids.extend(affected)
        event = {
            "id": f"release:{feed}:{edition}",
            "subjects": affected,
            "label": titles.get(feed, feed),
            "period": changed,
            "latest_period": period,
            "edition": edition,
            "published": update["published"],
            "url": update["url"],
        }
        older = _same(versions(feed, changed), update) if versions else {}
        same = {subjects.china_id(feed, k): ids for k, ids in older.items()}
        if same := {k: same[k] for k in affected if k in same}:
            event["same"] = same
        events.append(event)
    return ids, events


def told(event: dict, subject: str, edition: int) -> bool:
    """Whether a reader whose latest edition of the release is this one had the figure from it.

    Only on proof: the edition of the event itself, or one of the same period with the same
    figure. An edition of another period, or one that is lost, proves nothing, and the figure is
    told once more rather than kept back."""
    own = int(_parts(event["id"])[2])
    return edition == own or edition in event.get("same", {}).get(subject, ())


def news(event: dict, editions: dict[str, int]) -> list[str]:
    """Subjects of an event that are new to a reader who knows these editions of each release."""
    kind, feed, edition = _parts(event["id"])
    if kind != "release":
        return event["subjects"]
    known = editions.get(feed, 0)
    if known > int(edition):  # an older report that surfaces again
        return []
    return [s for s in event["subjects"] if not told(event, s, known)]


def _judged(root: Path, row: dict, when: datetime) -> dict[str, set[str]]:
    """The events a position report could answer, raised or not, by factor.

    A file that is not the one the index has checked, or that has another structure, answers
    nothing: every event stays unknown, and the packet goes on."""
    name = "report.json"
    try:
        path = (root / row["path"]).with_name(name)
        content = pit.report_file(path, when, root=root, sha256=row["files"][name])
        return _answers(json.loads(content)) if content else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _answers(data: dict) -> dict[str, set[str]]:
    """An alert needs a usable reading and an extreme also needs enough history. The rest of
    `coverage` was looked at without an answer."""
    alerts: dict[str, list[str]] = {}
    for alert in data["alerts"]:
        if alert.get("on") is not None:
            alerts.setdefault(alert["factor"], []).append(alert["id"])
    result = {}
    for key, reading in data["readings"].items():
        if not _usable(reading):
            continue
        fid = key.rsplit("@", 1)[0]
        ids = {f"alert:{key}:{a}" for a in alerts.get(fid, [])}
        if not reading["short"]:
            ids |= {f"extreme:{key}:{side}" for side in (-1, 0, 1)}
        result[subjects.factor_id(fid)] = ids
    return result


def _remembered(previous: dict) -> dict[str, dict]:
    """Events confirmed in earlier packets. Up to @2 a packet kept only the active ids."""
    result: dict[str, dict] = {}
    if "memory" in previous:
        for raw, row in previous["memory"].items():
            k = event_id(raw)
            if k not in result or (row["seen"] or "") > (result[k]["seen"] or ""):
                result[k] = row
        return result
    events = {e["id"]: e for e in previous.get("events", [])}
    reports = previous.get("reports", [])
    for raw in previous.get("active", []):
        skill = index.CHINA if raw.startswith("release:") else index.POSITION
        event = events.get(raw, {})
        # Without its reference an event could come from any of several reports.
        days = {
            r["as_of"]
            for r in reports
            if r["skill"] == skill and event.get("ref") in (None, r["ref"])
        }
        k = event_id(raw)
        seen = days.pop() if len(days) == 1 else None
        result[k] = {"label": event.get("label", k), "seen": seen}
    return result


def _parts(event: str) -> tuple[str, str, str]:
    """`alert` / `extreme`, factor key, rule or side; or `release`, feed, edition."""
    kind, key, rest = event.split(":", 2)
    return kind, key, rest


def editions(memory: Iterable[str]) -> dict[str, int]:
    """Latest edition of each China release among event ids. Editions only grow within a feed."""
    latest: dict[str, int] = {}
    for kind, feed, edition in map(_parts, memory):
        if kind == "release":
            latest[feed] = max(int(edition), latest.get(feed, 0))
    return latest


def context(root: Path, when: datetime, previous: dict) -> dict[str, Any]:
    """What the current reports show, and what changed since the previous packet.

    The newest report per scope counts, with the most recent coverage per object. `active` and
    `events` rest on current reports alone. `memory` remembers what was confirmed before, so an
    event is new only if it was never seen or a report has since found it over (`closed`). One
    that no current report could judge is `unobserved`; when it shows up again it is
    `reobserved`, not new."""
    seen = set()
    covered: set[str] = set()
    refs = []
    active: dict[str, dict] = {}
    answered: set[str] = set()
    confirmed: dict[str, dict] = {}
    for row in index.query(root, when):
        kind = row["skill"]
        if not current(row, when):
            continue
        scope = kind, row["scope"]
        if scope in seen:
            continue
        seen.add(scope)
        refs.append(index.citation(row))
        for raw in row["events"]:
            event = dict(raw, id=event_id(raw["id"]))
            available = [s for s in event["subjects"] if s not in covered]
            if available and event["id"] not in active:
                active[event["id"]] = dict(event, subjects=available, ref=row["ref"])
                confirmed[event["id"]] = {"label": event["label"], "seen": row["as_of"]}
        if kind == index.POSITION:
            for subject, ids in _judged(root, row, when).items():
                if subject not in covered:
                    answered |= ids
        # A newer reading that is missing or stale must also suppress the older scope.
        covered.update(row["coverage"])

    memory = _remembered(previous)
    known = editions(memory)
    before = {event_id(k) for k in previous.get("active", [])}
    catalog = subjects.catalog()
    events, again, closed, unobserved, kept = [], [], [], [], {}
    for k, event in active.items():
        kind, _, _ = _parts(k)
        if kind == "release":
            if fresh := news(event, known):
                events.append(dict(event, subjects=fresh))
        elif k not in memory:
            events.append(event)
        elif k not in before:
            again.append(dict(event, seen=memory[k]["seen"]))
    for k, old in memory.items():
        kind, key, _ = _parts(k)
        if k in active:
            continue
        if kind == "release":
            kept[k] = old
            continue
        subject = subjects.factor_id(key.rsplit("@", 1)[0])
        entry = {"id": k, "subjects": [subject], **old}
        if k in answered:
            closed.append(entry)
        elif catalog.get(subject, {}).get("key") == key:
            kept[k] = old
            unobserved.append(dict(entry, covered=subject in covered))
        # Otherwise the factor or this version of it is gone and nothing can answer any more.
    kept |= confirmed
    latest = editions(kept)
    return {
        "version": VERSION,
        "reports": refs,
        "active": sorted(active),
        "events": events,
        "reobserved": again,
        "closed": closed,
        "unobserved": unobserved,
        "memory": {
            k: v
            for k, v in sorted(kept.items())
            if not k.startswith("release:") or int(_parts(k)[2]) == latest[_parts(k)[1]]
        },
    }
