"""Official Chinese bulletins. Keep checks separate from immutable data vintages."""

from __future__ import annotations

import fcntl
import json
import math
import os
import tempfile
import zlib
from calendar import monthrange
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq

from finqc.ingest.china import comparison
from finqc.ingest.china.web import Stopped, official

LOCAL = ZoneInfo("Asia/Shanghai")
DEFAULT_ROOT = Path(__file__).resolve().parents[3] / "data"
SOURCE = "cn_official"
VERSION = "china_releases@1"
#: Fields a release prints that were not taken: in words the parser does not know, or at odds
#: with last year's stored amount or without a change to check them by, then with the figure.
GAPS = ("unread", "mismatch")
#: And what one step in the last digit of a figure is worth, for that comparison with last year's.
#: Text columns, there only when a row needs them.
NOTES = (*GAPS, "printed")


def folder(root: Path) -> Path:
    return root / "macro" / SOURCE


def data_root(value: Path) -> Path:
    """Resolve an explicit data root without nesting a second store in a legacy directory."""
    root = value.expanduser().absolute()
    if (
        (root / "macro.sqlite3").is_file()
        or root.resolve() == (DEFAULT_ROOT / "macro").resolve()
        or (
            root.name == "macro"
            and (root.parent.name == "data" or (root / SOURCE).is_dir())
        )
        or (root.name == SOURCE and root.parent.name == "macro")
    ):
        raise ValueError(
            "--data-dir 请指定数据根目录。旧库请先用 import_china_macro 转入空目录"
        )
    return root


@contextmanager
def lock(root: Path) -> Iterator[None]:
    # Taking the lock for a report on an empty root must not pre-create the import target.
    home = folder(root).parent
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (home / ".cn_official.lock").open("a") as fp:
        fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def write_json(path: Path, value: dict, *, exclusive: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, encoding="utf-8", delete=False
    ) as fp:
        tmp = Path(fp.name)
        try:
            json.dump(value, fp, ensure_ascii=False, allow_nan=False, indent=2)
            fp.write("\n")
            fp.flush()
            if exclusive:
                os.link(tmp, path)
            else:
                tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def check_state(root: Path) -> dict:
    """Refresh scheduling metadata only. Never used for historical observations."""
    path = folder(root) / "checks.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def month_end(year, month):
    return date(year, month, monthrange(year, month)[1])


def periods(spec, now):
    """Calendar of candidate observation periods, excluding not-yet-completed periods."""
    freq = spec["freq"]
    today = now.date()
    if freq == "D":
        end = today if (now.hour, now.minute) >= (9, 30) else today - timedelta(days=1)
        start = today.replace(year=today.year - 10, day=min(today.day, 28)) - timedelta(
            days=8
        )
        for i in range((end - start).days + 1):
            d = start + timedelta(days=i)
            if d.weekday() < 5:
                yield d.isoformat(), d
        return
    months = {"Y": 12, "Q": 3, "M": 1}[freq]
    count = spec.get("history", {"Y": 6, "Q": 9, "M": 15}[freq])
    if freq == "Y" and "retain_from" in spec:
        count = max(count, today.year - spec["retain_from"])
    idx = ((today.year * 12 + today.month - 1) // months) * months
    if first := spec.get("back_to"):  # one-off, never shorter than the usual window
        count = max(
            count, idx // months - (first.year * 12 + first.month - 1) // months
        )
    for i in range(count - 1, -1, -1):
        y, mo = divmod(idx - months * i - 1, 12)
        m = mo + 1
        if m in spec.get("skip_months", ()):
            continue
        d = month_end(y, m)
        label = {"Y": str(y), "Q": f"{y}-Q{m // 3}", "M": f"{y}-{m:02}"}[freq]
        yield label, d


def missing_fields(spec, label, values):
    """Fields the release of this period should have had. `optional` drops those a calendar month
    or quarter never prints, `since` those first printed for a later period."""
    expected = set(spec["fields"])
    if label:
        expected.difference_update(spec.get("optional", {}).get(label[-2:], ()))
        expected -= {k for k, first in spec.get("since", {}).items() if label < first}
    return sorted(expected - values.keys())


def due_ranges(checks, spec, known, now, force=False):
    """Group adjacent holes. A market holiday is not proof of a missing quotation."""
    freq = spec["freq"]
    candidates = list(periods(spec, now))
    groups = []
    group = {}
    # Revisit a small correction window, plus at most one unconfirmed old quote
    # gap per day. A second run on the same day must not work down the queue.
    prior_checks = [r["checked"] for r in checks.values()]
    audit_day = not prior_checks or max(prior_checks)[:10] < now.date().isoformat()
    recent_known = set(sorted(known)[-({"D": 5, "M": 3, "Q": 2, "Y": 2}[freq]) :])
    retry_day = None
    if freq == "D" and audit_day and not force:
        gaps = [
            (checks[p]["checked"], p)
            for p, _ in candidates
            if p in checks
            and not checks[p]["found"]
            and (now.date() - date.fromisoformat(checks[p]["checked"][:10])).days >= 14
        ]
        if gaps:
            oldest = min(gaps)[0]
            retry_day = max(p for stamp, p in gaps if stamp == oldest)
    for label, day in candidates:
        rec = checks.get(label)
        age = (now.date() - day).days
        due = force or rec is None
        if not force and not rec and age < spec.get("lag", 0):
            due = False
        if rec and not force:
            last = datetime.fromisoformat(rec["checked"])
            elapsed = (now.date() - last.date()).days
            if rec["found"]:
                # Recheck a recent release occasionally, never re-download the whole series.
                # What it prints in words the parser does not know reads the same next week.
                due = (
                    label not in known
                    or (label in recent_known and elapsed >= 30)
                    or (
                        elapsed >= 7
                        and label in recent_known
                        and not {*known[label].get("unread", ())}.issuperset(
                            missing_fields(spec, label, known[label]["values"])
                        )
                    )
                )
            elif freq == "D":
                due = label == retry_day or (
                    age <= 3 and now - last >= timedelta(hours=4)
                )
            else:
                recent = age < {"Y": 130, "Q": 60, "M": 45}[freq]
                due = elapsed >= (1 if recent else 30)
        if due:
            group[label] = day
        elif group:
            groups.append(group)
            group = {}
    if group:
        groups.append(group)
    return groups[::-1]


def coverage(feeds, data, now, errors):
    report = {}
    for name, spec in feeds.items():
        rows = data.get(name, {})
        expected = dict(periods(spec, now))
        latest = max(rows, default=None)
        missing = sorted(expected.keys() - rows.keys())
        absent = missing_fields(spec, latest, rows[latest]["values"] if latest else {})
        noted = {k for column in GAPS for k in rows[latest].get(column, ())} if latest else set()
        item = {
            "first": min(rows, default=None),
            "latest": latest,
            "periods": len(rows),
            "observations": sum(len(r["values"]) for r in rows.values()),
            "missing_fields": [k for k in absent if k not in noted],
            "untaken": untaken(spec, rows),
            "error": errors.get(name),
        }
        if spec["freq"] == "D":
            item["unquoted_weekdays"] = len(missing)
            item["unconfirmed_dates"] = missing
            item["missing"] = [p for p in missing if not latest or p > latest][-8:]
        else:
            item["missing"] = missing
        report[name] = item
    return report


def period_start(label: str, freq: str) -> date:
    if freq == "D":
        return date.fromisoformat(label)
    if freq == "M":
        return date.fromisoformat(label + "-01")
    if freq == "Q" and label[4:6] == "-Q" and len(label) == 7:
        return date(int(label[:4]), 3 * int(label[-1]) - 2, 1)
    if freq == "Y" and len(label) == 4:
        return date(int(label), 1, 1)
    raise ValueError(f"unexpected {freq} period {label}")


def validate(feed: str, spec: dict, rec: dict, when: datetime) -> None:
    label = rec["period"]
    start = period_start(label, spec["freq"])
    month = {"M": start.month, "Q": start.month + 2, "Y": 12}
    end = start if spec["freq"] == "D" else month_end(start.year, month[spec["freq"]])
    if not end <= date.fromisoformat(rec["published"]) <= when.astimezone(LOCAL).date():
        raise ValueError(f"{feed} 发布日期与期别不符 {label}")
    official(rec["url"])
    values = rec["values"]
    if not values or values.keys() - spec["fields"].keys():
        raise ValueError(f"{feed} 指标定义不匹配")
    if any(
        type(v) not in (int, float) or not math.isfinite(v) for v in values.values()
    ):
        raise ValueError(f"{feed} 指标非有限数值")
    for column in GAPS:
        if set(rec.get(column, ())) - (spec["fields"].keys() - values.keys()):
            raise ValueError(f"{feed} 未采用的指标与读数或定义冲突")
    if rec.get("printed", {}).keys() - values.keys():
        raise ValueError(f"{feed} 印刷精度没有对应的读数")


def revised_fields(before: dict, after: dict) -> list[str]:
    """Fields whose stored figure changed. One stored for the first time is not a revision:
    the source printed it all along and the parser has only now learned to read it."""
    return [k for k, v in after.items() if k in before and before[k] != v]


def _note(value: list | dict | None) -> str | None:
    """A note as text: field,field or field=figure,field=figure."""
    items = value.items() if isinstance(value, dict) else ((k, None) for k in value or ())
    return ",".join(k if v is None else f"{k}={v:.15g}" for k, v in items) or None


def write_vintage(
    root: Path, feed: str, spec: dict, rows: dict, when: datetime
) -> Path:
    """Full period-indexed snapshot. Preserve first-seen stamps on unchanged rows."""
    if when.utcoffset() is None or not rows:
        raise ValueError("expected nonempty, timestamped vintage")
    directory = folder(root) / feed
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / when.astimezone(UTC).strftime("%Y%m%dT%H%M%S.%fZ.parquet")
    if any(p.name >= path.name for p in directory.glob("*.parquet")):
        raise ValueError(f"refusing non-increasing vintage for {feed}")
    columns = [
        ("date", pa.date32()),
        ("id", pa.int64()),
        ("period", pa.string()),
        ("published", pa.string()),
        ("seen", pa.string()),
        ("url", pa.string()),
        *((key, pa.float64()) for key in spec["fields"]),
    ]
    notes = [k for k in NOTES if any(row.get(k) for row in rows.values())]
    columns += [(k, pa.string()) for k in notes]
    entries = []
    for label, row in sorted(rows.items()):
        seen = datetime.fromisoformat(row["seen"])
        if (
            seen.utcoffset() is None
            or seen > when
            or label != row["period"]
            or feed != row["feed"]
        ):
            raise ValueError("invalid release metadata")
        validate(feed, spec, row, seen)
        entries.append(
            dict(
                date=period_start(label, spec["freq"]),
                **{k: row[k] for k in ("id", "period", "published", "seen", "url")},
                **row["values"],
                **{k: _note(row.get(k)) for k in notes},
            )
        )
    table = pa.Table.from_pylist(
        entries, schema=pa.schema(columns, metadata={"format": VERSION})
    )
    with tempfile.NamedTemporaryFile(dir=directory) as tmp:
        pq.write_table(table, tmp)
        tmp.flush()
        os.link(tmp.name, path)
    return path


def _content(rec: dict) -> tuple:
    return rec["values"], sorted(rec.get("unread", ())), rec.get("mismatch", {})


def _changed(feed, spec, group, records, known, now):
    """Reject invalid batches, but quarantine a stale re-check by period."""
    changes = {}
    stale = set()
    for rec in records:
        period = rec["period"]
        if period not in group:
            raise ValueError(f"{feed} 期别超出查询范围 {period}")
        validate(feed, spec, rec, now)
        if period in changes and changes[period] != rec:
            raise ValueError(f"{feed} {period} 同期来源冲突")
        old = known.get(period)
        if old and (
            old["values"].keys() - rec["values"].keys()
            or rec["published"] < old["published"]
        ):
            stale.add(period)
        changes[period] = rec
    updates = {
        p: r
        for p, r in changes.items()
        if p not in stale and (p not in known or _content(known[p]) != _content(r))
    }
    return updates, stale


def _refuse_mismatches(spec, existing, updates) -> None:
    """Drop the figures of a period that do not lead back to the amount stored a year before,
    and the amounts printed without the change that would tell.

    Over all periods, oldest first: a year that has just come in is the first check of the year
    after it, and a figure given up is no measure for the next."""
    if not spec.get("announced"):
        return
    rows = existing | updates
    digits = comparison.coarsest(spec, rows.values())
    for period in sorted(rows):
        rec = rows[period]
        bad = comparison.mismatched(spec, rec, rows.get(_year_before(period), {}), digits)
        if not bad:
            continue
        rest = {k: rec[k] for k in ("period", "published", "url", "unread") if k in rec}
        for key in ("values", "printed"):
            rest[key] = {k: v for k, v in rec.get(key, {}).items() if k not in bad}
        rows[period] = updates[period] = rest | {"mismatch": rec.get("mismatch", {}) | bad}


def _year_before(period: str) -> str:
    return f"{int(period[:4]) - 1}{period[4:]}"


def untaken(spec, rows, periods=None) -> list[str]:
    """The printed figures that were left out, with their periods and the reason, for the reader
    to look up. Those that last year's amount did not confirm follow one by one, with both sides.

    `rows` are all stored releases of a feed, `periods` the ones asked about."""
    found: dict[tuple[str, str], list[str]] = {}
    odd = []
    pairs = spec.get("announced", {})
    for period in sorted(rows if periods is None else periods):
        row = rows[period]
        for field in row.get("unread", ()):
            level = pairs.get(field)
            if level and comparison.gap(row, level):
                continue  # named with its amount
            changes = [change for change, amount in pairs.items() if amount == field]
            why = comparison.gap(row, field, *changes)
            name = spec["fields"].get(field, (field,))[0]  # a retired field has only its id
            found.setdefault((name, why), []).append(period)
        for change, level in pairs.items():
            if level in row.get("mismatch", ()):
                why = comparison.gap(row, change, level)
                both = comparison.sides(spec, change, row, rows.get(_year_before(period), {}))
                odd.append(f"{spec['fields'][level][0]} {period}：{why}（{both}）")
    return [f"{name} {'、'.join(seen)}：{why}" for (name, why), seen in found.items()] + odd


def update(
    root, feeds, known, state, now, get, *, force=False, retry=False, clock=None
):
    """Caller holds the lock and supplies a PIT snapshot. Save good pages even on partial failure.

    `new` counts figures of new periods, `filled` first figures of a field at a known period and
    `revised` changed figures. A filled row still gets a new id and its true acquisition time.
    `gaps` tells which printed figures of the checked periods were left out. They are errors of
    this run only: the rest is stored, each row keeps its own list and `coverage` names them all."""
    result = {
        "new": 0,
        "filled": 0,
        "revised": 0,
        "revisions": [],
        "checked": [],
        "skipped": [],
        "errors": {},
        "gaps": {},
    }
    problems = (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        ArithmeticError,
        RuntimeError,
        HTTPException,
        # A compressed page cut off in transit. Neither is an OSError or a ValueError.
        EOFError,
        zlib.error,
    )
    failures = state.setdefault("failures", {})
    # A group whose own request failed is asked last. If its page has changed for good, it ends
    # the requests to the site every time, and the others would never get theirs. Several such
    # groups take turns: the one asked longest ago comes first.
    for feed in sorted(feeds, key=lambda feed: failures.get(feed, {}).get("asked", "")):
        spec = feeds[feed]
        failure = failures.get(feed)
        if (
            failure
            and not (force or retry)
            and now - datetime.fromisoformat(failure["checked"]) < timedelta(hours=1)
        ):
            result["errors"][feed] = failure["detail"]
            result["skipped"].append(feed)
            continue
        existing = known.get(feed, {}).copy()
        checks = state.setdefault("checks", {}).setdefault(feed, {})
        groups = due_ranges(checks, spec, existing, now, force)
        if not groups:
            if failure:
                result["errors"][feed] = failure["detail"]
                if retry:
                    # A forced check that broke off leaves stored periods, and those are not due.
                    result["errors"][feed] += (
                        "。这是上次的记录，这次没有发请求。--retry 只跳过冷却，这一组没有到期的期次。"
                        "上次若是用 --force 重查旧期时中断，请用包含这一组的 --module 重跑原来带 --force 的命令"
                    )
            result["skipped"].append(feed)
            continue
        result["checked"].append(feed)
        updates = {}
        fetched = set()
        error = None
        for group in groups:
            records = []
            try:
                try:
                    records.extend(
                        spec["fetch"](
                            feed, min(group.values()), max(group.values()), get
                        )
                    )
                except problems as exc:
                    # An older page failed. Keep only the complete releases already returned.
                    error = exc
                    group = {r["period"]: group[r["period"]] for r in records}
                changed, stale = _changed(feed, spec, group, records, existing, now)
                updates.update(changed)
                fetched |= {r["period"] for r in records} - stale
                if stale and error is None:
                    error = ValueError(
                        f"{feed} {','.join(sorted(stale))} 返回旧稿或字段缺失，保留原版本"
                    )
                for p in group.keys() - stale:
                    checks[p] = {
                        "checked": now.isoformat(),
                        "found": p in existing or p in updates,
                    }
            except problems as exc:
                error = exc
            if error is not None:
                break
        if error is not None:
            detail = f"{type(error).__name__} {str(error)[:180]}"
            result["errors"][feed] = detail
            # Stopped along with another group, it was not asked and keeps its place.
            asked = (failure or {}).get("asked") if isinstance(error, Stopped) else now.isoformat()
            failures[feed] = {"checked": now.isoformat(), "detail": detail}
            if asked:
                failures[feed]["asked"] = asked
        else:
            failures.pop(feed, None)
        _refuse_mismatches(spec, existing, updates)
        same = [
            p for p, r in updates.items() if p in existing and _content(existing[p]) == _content(r)
        ]
        latest = existing | updates
        for period in same:
            del updates[period]
        if left := untaken(spec, latest, {*fetched, *updates}):
            result["gaps"][feed] = "；".join(left)
            told = (result["errors"].get(feed), result["gaps"][feed])
            result["errors"][feed] = "；".join(filter(None, told))
        if updates:
            # Stamp after the fetch; no observation can be used at the start of the request.
            when = clock() if clock else now
            last_id = max((row["id"] for row in existing.values()), default=0)
            for i, (period, rec) in enumerate(sorted(updates.items()), 1):
                if period in existing:
                    before, after = existing[period]["values"], rec["values"]
                    result["filled"] += len(after.keys() - before.keys())
                    altered = revised_fields(before, after)
                    result["revised"] += len(altered)
                    result["revisions"] += [
                        f"{feed} {period} {k} {before[k]} → {after[k]}" for k in altered
                    ]
                else:
                    result["new"] += len(rec["values"])
                existing[period] = dict(
                    rec, feed=feed, id=last_id + i, seen=when.isoformat()
                )
            # Preserve retired fields on older rows. Every newly fetched row has already
            # been checked against the current schema in _changed.
            previous_fields = {
                key
                for row in known.get(feed, {}).values()
                for keys in (row["values"], *(row.get(k, ()) for k in GAPS))
                for key in keys
            }
            fields = dict.fromkeys(sorted(previous_fields)) | spec["fields"]
            write_vintage(root, feed, dict(spec, fields=fields), existing, when)
        write_json(folder(root) / "checks.json", state)
    result["requests"] = get.requests
    return result
