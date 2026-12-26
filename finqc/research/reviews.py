"""Build a research agenda from two point-in-time packets and visible journal entries."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime

from finqc.research import macro_watch, tracking
from finqc.research.archive import LOCAL

#: @5: a company reminder quotes the commodity move, one line per benchmark.
#: @6: undated questions come due when idle, and reminders reach the questions they concern.
VERSION = "instrument-reviews@6"
CADENCES = {"weekly": "周度", "monthly": "月度", "quarterly": "季度"}


def price_events(row: dict, prior: dict) -> list[str]:
    """A fresh filing can arrive without a change to the last trading day."""
    if not row.get("day") or row.get("stale"):
        return []
    if prior.get("source_id") != row.get("source_id"):
        prior = {}
    notes = []
    if row["day"] > prior.get("day", "") and abs(row.get("week") or 0) >= 0.05:
        notes.append(f"近五个有效交易日 {row['week']:+.1%}")
    if row.get("drawdown", 0) <= -0.30 < prior.get("drawdown", 0):
        notes.append(f"样本回撤 {row['drawdown']:.1%}，核查盈利、债务及流动性")
    if (
        row.get("rank") is not None
        and row["rank"] <= 10
        and (prior.get("rank") is None or prior["rank"] > 10)
    ):
        notes.append("PE 位于自身历史最低一成，复核周期峰值盈利")
    period = row.get("statement", {}).get("period")
    if prior and period and period > prior.get("statement", {}).get("period", ""):
        notes.append(f"新增截至 {period} 的可用财报")
    return notes


def _fresh(row: dict, prior: dict) -> bool:
    return not row.get("stale") and row.get("day", "") > prior.get("day", "")


def _change(row: dict, key: str, delta: str, label: str, limit: float) -> list[str]:
    # SHFE reports the difference against the same contract or warehouse total.
    if key not in row or delta not in row:
        return []
    base = row[key] - row[delta]
    if base <= 0 or abs(row[delta]) < limit * base:
        return []
    return [f"{label}周变化 {row[delta] / base:+.1%}"]


def _obtained(row: dict) -> datetime | None:
    """When a row reached this machine: a vintage's file name or the time of the cleaning."""
    stamp = row.get("vintage") or row.get("clean")
    return datetime.fromisoformat(stamp.removesuffix(".parquet")) if stamp else None


# A reminder and when its data arrived.
News = tuple[str, datetime | None]


def _events(item: dict, s: dict, old: dict) -> list[News]:
    if symbol := item.get("symbol"):
        row = s["prices"].get(symbol, {})
        reasons = price_events(row, old.get("prices", {}).get(symbol, {}))
        return [(text, _obtained(row)) for text in reasons]
    series = item.get("series") or ""
    if series.startswith("worldbank/cmo/"):
        row = s["macro"].get(series, {})
        previous = old.get("last_macro", old.get("macro", {})).get(series, {})
        if _fresh(row, previous) and abs(row.get("mom") or 0) >= 0.05:
            return [(f"月均价环比 {row['mom']:+.1%}", _obtained(row))]
    if not series.startswith("shfe/weekly/"):
        return []
    code = series.rsplit("/", 1)[-1]
    panel, prior = s["commodities"], old.get("commodities", {})

    def followed(table: str) -> bool:
        """A variety added since the last packet starts with a reading, not with a reminder."""
        return not prior.get(table) or code in prior[table]

    events: list[News] = []
    if followed("quotes") and _fresh(panel["report"], prior.get("report", {})):
        quote = panel["quotes"].get(code, {})
        texts = _change(quote, "close", "change", "同合约收盘价", 0.05)
        events.extend((text, _obtained(panel["report"])) for text in texts)
    stock = panel["stocks"].get(code, {})
    if followed("stocks") and _fresh(stock, prior.get("stocks", {}).get(code, {})):
        texts = _change(stock, "stock", "stock_change", "交割仓库库存", 0.10)
        texts += _change(stock, "warrants", "warrants_change", "仓单", 0.10)
        events.extend((text, _obtained(stock)) for text in texts)
    return events


def _concerns(note: dict, objects: dict, identity_changed: bool) -> list[str]:
    """Whose reminders belong under a question: its subject, what it watches, the benchmark of
    either, and the members of a benchmark it names. Siblings under a benchmark do not count."""
    own = [] if identity_changed else [note["instrument_id"]]
    found = dict.fromkeys([*own, *note.get("watch", [])])
    for sid in list(found):
        if key := objects.get(sid, {}).get("benchmark"):
            found[f"benchmark:{key}"] = None
        if sid.startswith("benchmark:"):
            members = (
                iid
                for iid, item in objects.items()
                if f"benchmark:{item.get('benchmark')}" == sid
            )
            found.update(dict.fromkeys(members))
    return list(found)


def _unseen(news: list[News], note: dict) -> list[str]:
    """Drop what was already on this machine when the note was written."""
    made = note.get("created_at")
    return [
        text
        for text, at in news
        if not (at and made) or at > datetime.fromisoformat(made)
    ]


def agenda(
    s: dict,
    old: dict,
    notes: list[dict],
    when: datetime,
    *,
    full: bool = False,
    catalog: dict | None = None,
    idle_limit: int = tracking.IDLE_DAYS,
) -> dict:
    """Keep independent questions separate. A reminder never changes a thesis or its status."""
    day = when.astimezone(LOCAL).date()
    registry = s["instruments"]
    active = {iid: item for iid, item in registry.items() if not item.get("retired")}
    previous_day = date.fromisoformat(old["as_of"]) if old.get("as_of") else None
    run = {
        "weekly": not previous_day
        or day.isocalendar()[:2] != previous_day.isocalendar()[:2],
        "monthly": s["monthly"],
        "quarterly": s["quarterly"],
    }
    routine: dict[str, list[str]] = defaultdict(list)
    alerts: dict[str, list[News]] = defaultdict(list)
    groups = s.get("market_flows", {}).get("groups", {})
    prior_groups = old.get("market_flows", {}).get("groups", {})
    # Benchmarks carry the weekly review once, irrespective of the number of wrappers.
    for key, group in groups.items():
        if "expected" not in group:
            continue
        bid = f"benchmark:{key}"
        if full or run["weekly"] or key not in prior_groups:
            routine["基金基准"].append(bid)
        quote = group["quote"]
        prior = prior_groups.get(key, {}).get("quote", {})
        if (
            quote.get("day", "") > prior.get("day", "")
            and abs(quote.get("week", 0)) >= 0.05
            and not quote.get("refresh_failed")
        ):
            text = f"基准近五日 {quote['week']:+.1%}，核对成分、跟踪偏差与申赎"
            alerts[bid].append((text, _obtained(quote)))
    # company -> benchmark -> moves. SHFE and World Bank aluminium are one piece of news.
    moves: dict[str, dict[str, list[News]]] = defaultdict(lambda: defaultdict(list))
    for iid, item in active.items():
        if item.get("benchmark") in groups:
            continue
        cadence = item["cadence"]
        prior = old.get("instruments", {}).get(iid)
        if not prior or prior.get("retired"):
            routine["建档"].append(iid)
        elif full or run[cadence]:
            routine[CADENCES[cadence]].append(iid)
        changes = _events(item, s, old)
        if changes:
            alerts[iid].extend(changes)
            if not item.get("symbol"):
                for peer in item["related"]:
                    if peer in active and active[peer].get("symbol"):
                        text = item["name"] + "、".join(t for t, _ in changes)
                        latest = max((at for _, at in changes if at), default=None)
                        moves[peer][item.get("benchmark") or iid].append((text, latest))
    for peer, by_benchmark in moves.items():
        for news in by_benchmark.values():
            text = "；".join(t for t, _ in news) + "，核对成本与售价敞口"
            latest = max((at for _, at in news if at), default=None)
            alerts[peer].append((text, latest))

    watch = s.get("macro_watch", {})
    if watch and (full or run["weekly"] or not old.get("macro_watch")):
        routine["宏观专题"].extend(
            dict.fromkeys(r["topic"] for r in watch["rows"].values())
        )
    objects = catalog if catalog is not None else registry
    research = s.get("research", {})
    issued = {
        r["ref"]: datetime.fromisoformat(r["created_at"])
        for r in research.get("reports", [])
    }
    originals = {n["id"]: n for n in notes if n["id"] == n["thread"]}
    pending = []
    for note in notes:
        if not note["current"] or note["status"] != "open":
            continue
        first = originals[note["thread"]]
        previous = note.get("source_id")
        current = s["prices"].get(note.get("symbol"), {}).get("source_id")
        identity_changed = bool(previous and current and previous != current)

        sid = note["instrument_id"]
        obj = objects.get(sid)
        links = {sid, *note.get("watch", []), *(obj or {}).get("related", [])}
        cited = set(note.get("cited_events", []))
        if (
            old.get("created_at")
            and note.get("created_at")
            and (
                datetime.fromisoformat(old["created_at"])
                >= datetime.fromisoformat(note["created_at"])
            )
        ):
            # After the first review, the memory of confirmed events handles re-entry.
            cited.clear()
        triggers = [
            e
            for e in research.get("events", [])
            if obj
            and not obj.get("retired")
            and e["id"] not in cited
            and links.intersection(e["subjects"])
            and not macro_watch.already_seen(e, old.get("macro_watch", {}), links)
            and (
                not note.get("created_at")
                or issued[e["ref"]] > datetime.fromisoformat(note["created_at"])
            )
        ]
        # Watching a field does not subscribe the question to every sibling in its topic.
        monitored = {sid, *note.get("watch", [])}
        if not sid.startswith("topic:"):
            monitored.update(link for link in links if not link.startswith("topic:"))
        updates = (
            macro_watch.matching(watch, monitored, triggers, note.get("created_at"))
            if obj and not obj.get("retired")
            else []
        )
        for target in note.get("watch", []):
            if benchmark := objects.get(target, {}).get("benchmark"):
                monitored.add(f"benchmark:{benchmark}")
        flows = s.get("market_flows", {})
        flow_updates = [
            key
            for key in flows.get("changes", {})
            if obj and not obj.get("retired") and f"benchmark:{key}" in monitored
        ]
        heard = [
            {"subject": target, "reasons": reasons}
            for target in _concerns(note, objects, identity_changed)
            if obj
            and not obj.get("retired")
            and (reasons := _unseen(alerts.get(target, []), note))
        ]
        pending.append(
            {
                **{
                    key: note.get(key)
                    for key in (
                        "id",
                        "thread",
                        "instrument_id",
                        "name",
                        "created_at",
                        "question",
                        "thesis",
                        "forecast",
                        "next_review",
                        "next_event",
                    )
                },
                **tracking.standing(note, notes, day, idle_limit),
                "active": bool(obj and not obj.get("retired")),
                "triggers": triggers,
                "macro_updates": updates,
                "flow_updates": flow_updates,
                "alerts": heard,
                "watch": note.get("watch", []),
                "citations": note.get("citations", []),
                "identity_changed": identity_changed,
                "original": {
                    k: first.get(k) for k in ("snapshot", "thesis", "forecast")
                },
            }
        )
    pending.sort(
        key=lambda n: (
            not n["due"],
            not (n["triggers"] or n["macro_updates"] or n["flow_updates"]),
            not n["alerts"],
            n["next_review"] or "9999-12-31",
            n["id"],
        )
    )
    return {
        "routine": dict(routine),
        "alerts": {k: [text for text, _ in news] for k, news in alerts.items()},
        "pending": pending,
        "idle_limit": idle_limit,
    }
