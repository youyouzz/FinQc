"""Timestamped mechanical point estimates. Evaluate against first-seen public values."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from finqc.features import pit
from finqc.ingest.china import legacy
from finqc.ingest.china.storage import LOCAL, write_json
from finqc.models.china_macro import BASELINE_VERSION, baselines


def ledger_dir(root: Path) -> Path:
    project = Path(__file__).resolve().parents[2]
    if root.resolve() == (project / "data").resolve():
        return project / "ledger" / "forecasts"
    # Isolated data directories (testing/import verification) must not affect the live ledger.
    return root / "ledger" / "forecasts"


def record(series: dict, when: datetime, root: Path, *, offline: bool = False) -> int:
    """Log a current online or offline estimate under the writer lock. Never backdate it."""
    when = when.astimezone(LOCAL)
    ledger = ledger_dir(root)
    previous = pit.china_forecasts(when, root=root, ledger=ledger)
    new = []
    for metric, basis, target, estimate, method in baselines(series):
        if int(target[:4]) < when.year or target in series[metric]:
            continue
        prior = next(
            (r for r in previous if (r["metric"], r["target"]) == (metric, target)),
            None,
        )
        if prior and (prior["estimate"], prior["method"]) == (estimate, method):
            continue
        new.append(
            {
                "metric": metric,
                "made": when.isoformat(),
                "target": target,
                "basis": basis,
                "estimate": estimate,
                "method": method,
                "model": BASELINE_VERSION,
                "mode": "offline" if offline else "online",
            }
        )
    if new:
        write_json(
            ledger / f"{when:%Y%m%d}-china-macro-{when:%H%M%S%f}.json",
            {"created_at": when.isoformat(), "forecasts": new},
            exclusive=True,
        )
    return len(new)


def backtest(when: datetime, root: Path) -> list[dict]:
    """A first captured value may differ from the original publication. Never use a later revision.

    A metric is scored only against the feed that defined it, including a field or feed since
    retired and the predecessors of a renamed feed. When several unrelated feeds defined the same
    name, the one whose basis period was visible at issue decides; otherwise it is unverifiable.
    Without one of its older editions a feed has no first value to go by. Its forecasts are then
    `unreadable`, and the others are scored all the same.
    """
    forecasts = pit.china_forecasts(when, root=root, ledger=ledger_dir(root))
    if not forecasts:
        return []
    metrics = {f["metric"] for f in forecasts}
    stored = pit.china_fields(when, root=root)
    known = legacy.known_fields()
    owners: dict[str, dict[str, list[str]]] = {}  # metric -> lineage -> feeds
    for feed in sorted(known.keys() | stored.keys()):
        fields = stored.get(feed, set()) | known.get(feed, set())
        for metric in metrics & fields:
            owners.setdefault(metric, {}).setdefault(legacy.lineage(feed), []).append(
                feed
            )
    cache: dict[str, list[dict]] = {}

    def versions(feeds: list[str]) -> Iterator[dict]:
        for feed in feeds:
            if feed not in cache:
                cache[feed] = (
                    list(pit.china_versions(feed, when, root=root))
                    if feed in stored
                    else []
                )
            yield from cache[feed]

    def source(row: dict) -> list[str] | None:
        lines = owners.get(row["metric"], {})
        if len(lines) <= 1:
            return next(iter(lines.values()), [])
        made = datetime.fromisoformat(row["made"])
        day = made.astimezone(LOCAL).date().isoformat()
        seen = [
            feeds
            for feeds in lines.values()
            if any(
                v["period"] == row["basis"]
                and row["metric"] in v["values"]
                and v["published"] <= day
                and datetime.fromisoformat(v["seen"]) <= made
                for v in versions(feeds)
            )
        ]
        return seen[0] if len(seen) == 1 else None

    for row in forecasts:
        metric, target = row["metric"], row["target"]
        try:
            feeds = source(row)
            history = [v for v in versions(feeds or []) if metric in v["values"]]
        except OSError:
            row["status"] = "unreadable"
            continue
        if feeds is None:
            row["status"] = "unverifiable"
            continue
        latest = max((v["period"] for v in history), default="")
        row["status"] = "unverifiable" if latest >= target else "pending"
        outcomes = [v for v in history if v["period"] == target]
        if not outcomes:
            continue
        first = min(outcomes, key=lambda v: datetime.fromisoformat(v["seen"]))
        made = datetime.fromisoformat(row["made"]).astimezone(LOCAL)
        if made.date().isoformat() < first["published"]:
            value = first["values"][metric]
            row.update(
                actual=value,
                error=row["estimate"] - value,
                published=first["published"],
                status="scored",
            )
    return forecasts
