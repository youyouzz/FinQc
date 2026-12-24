"""Citable changes from public reports. Nothing here writes findings back into a public source."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from finqc.features import subjects
from finqc.research import report_index as index
from finqc.research.archive import LOCAL

VERSION = "research-events@1"
# Expiry of a saved interpretation, separate from freshness checks on its underlying inputs.
MAX_DAYS = {index.POSITION: 7, index.CHINA: 35}


def current(row: dict, when: datetime) -> bool:
    """Shared admission rule for automated reviews and new citations."""
    age = (when.astimezone(LOCAL).date() - date.fromisoformat(row["as_of"])).days
    return not row["historical"] and 0 <= age <= MAX_DAYS[row["skill"]]


def position(data: dict) -> tuple[list[str], list[dict]]:
    """Keep the source's actual judgements. Never promote hindsight or stale data to events."""
    ids, events = [], []
    active: dict[str, list[dict]] = {}
    for alert in data["alerts"]:
        if alert.get("on"):
            active.setdefault(alert["factor"], []).append(alert)
    for key, row in data["readings"].items():
        fid = key.rsplit("@", 1)[0]
        if (
            row["missing"]
            or row["value"] is None
            or row["hindsight"]
            or row["grade"] == "C"
            or row["stale"]
        ):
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
                    id=f"alert:{key}:{alert['id']}:{alert.get('since')}",
                    label=alert["label"],
                )
            )
    return ids, events


def china(
    feeds: dict, data: dict, coverage: dict, titles: dict
) -> tuple[list[str], list[dict]]:
    """The period and edition distinguish restatements from a new reporting period."""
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
        events.append(
            {
                "id": f"release:{feed}:{edition}",
                "subjects": affected,
                "label": titles.get(feed, feed),
                "period": changed,
                "latest_period": period,
                "edition": edition,
                "published": update["published"],
                "url": update["url"],
            }
        )
    return ids, events


def context(root: Path, when: datetime, previous: dict) -> dict[str, Any]:
    """Newest report per scope, most recent coverage per object. Suppress reruns across scopes."""
    seen = set()
    covered: set[str] = set()
    refs = []
    active: dict[str, dict] = {}
    for row in index.query(root, when):
        kind = row["skill"]
        if not current(row, when):
            continue
        scope = kind, row["scope"]
        if scope in seen:
            continue
        seen.add(scope)
        refs.append(index.citation(row))
        for event in row["events"]:
            available = [s for s in event["subjects"] if s not in covered]
            if available:
                active.setdefault(
                    event["id"], dict(event, subjects=available, ref=row["ref"])
                )
        # A newer reading that is missing or stale must also suppress the older scope.
        covered.update(row["coverage"])
    earlier = set(previous.get("active", []))
    return {
        "version": VERSION,
        "reports": refs,
        "active": sorted(active),
        "events": [e for k, e in active.items() if k not in earlier],
    }
