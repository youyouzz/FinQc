"""Three skill entry points, entirely offline, with generated data under a disposable root."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from finqc.ai.briefs import long_term
from finqc.features import macro_position as mp
from finqc.features import pit
from finqc.ingest.china import FEEDS, comparison, storage
from finqc.research import (
    archive,
    china_macro,
    evidence,
    macro_position,
    macro_watch,
    tracking,
)
from finqc.research import report_index as index

ROOT = Path("data")
SUBJECT = "cn:mof_fiscal.fiscal_revenue"
FACTOR = "factor:mp_pol_real_ff"


@pytest.fixture
def clock(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    Path(".gitignore").write_text("/data/\n")
    ROOT.mkdir()
    base = datetime.now(archive.LOCAL) + timedelta(minutes=2)

    class Clock(datetime):
        stamp = base

        @classmethod
        def now(cls, tz=None):
            return cls.stamp.astimezone(tz)

    monkeypatch.setattr(long_term, "datetime", Clock)
    monkeypatch.setattr(tracking, "_now", lambda: Clock.stamp)
    monkeypatch.setattr(long_term.credit, "archive", lambda *args: {})
    return Clock


def release(now, edition=1, key="mof_fiscal", field="fiscal_revenue"):
    period = (now.date().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    row = {
        "id": edition,
        "period": period,
        "feed": key,
        "published": now.date().isoformat(),
        "seen": now.isoformat(),
        "url": "https://www.mof.gov.cn/example",
        "values": {field: 100 + edition},
    }
    storage.write_vintage(ROOT, key, FEEDS[key], {period: row}, now)


def china(now, *args):
    opts = china_macro.parse(
        ["analysis", "--data-dir", str(ROOT), "--no-forecast", *args]
    )
    return china_macro.execute(opts, now)["report"]


def position(now, monkeypatch, *, historical=False):
    day = now.date() - timedelta(days=int(historical))

    def close(asof):
        idx = pd.date_range(end=asof, periods=310, freq="ME")
        values = pd.Series(range(1, len(idx) + 1), index=idx, dtype=float)
        values.loc[asof] = 1_000_000
        return mp.Obs(values, pd.Series(values.index, index=values.index), "D")

    factor = mp.Factor(
        "mp_pol_real_ff",
        "1",
        "test",
        "合成因子",
        "pp",
        ("x",),
        lambda ctx: ctx.known("x"),
    )
    fs = mp.FactorSet(
        inputs=(),
        factors=(factor,),
        pillars={"test": mp.Pillar("test", "test", "pillar", "high", "low")},
        loaders={"x": close},
    )
    monkeypatch.setitem(macro_position.REGIONS, "us", fs)
    report = macro_position.build(str(day), ["us"], root=ROOT)
    return macro_position.archive(report, ROOT / "reports/macro_position", now=now)


def test_cross_skill_reference_event_and_close(clock, monkeypatch):
    folder = archive.private_dir("research")
    release(clock.stamp)
    first = china(clock.stamp)
    assert first["ref"] and first["ref"] == china(clock.stamp)["ref"]
    assert not index.query(ROOT, clock.stamp - timedelta(seconds=1))
    note = {
        "subject_id": SUBJECT,
        "report_ref": first["ref"],
        "thesis": "测试原判",
        "watch": [FACTOR],
    }
    clock.stamp += timedelta(seconds=1)
    original = tracking.append(folder, note, write=True)
    assert original["citations"][0]["files"]
    assert not list(folder.glob("*-research"))
    clock.stamp += timedelta(seconds=1)
    run = position(clock.stamp, monkeypatch)
    ref = f"macro-position:{run.run_id}"
    assert [m["ref"] for m in index.query(ROOT, clock.stamp, subject=FACTOR)] == [ref]
    clock.stamp += timedelta(seconds=1)
    (folder / "universe.private.json").write_text(
        json.dumps(
            {
                "as_of": "2020-01-01",
                "research": {
                    "subjects": [
                        {"id": "industry:demo", "name": "Demo", "related": [SUBJECT]}
                    ]
                },
            }
        )
    )
    report = long_term.run(False, None)
    snap = pit.local_record(report.with_name("snapshot.private.json"), clock.stamp)
    (item,) = snap["tracking"]["pending"]
    assert item["active"] and [x["ref"] for x in item["triggers"]] == [ref]
    assert "有新证据" in report.read_text() and "测试原判" in report.read_text()
    assert len(index.query(ROOT, clock.stamp)) == 2
    assert {
        m["skill"]
        for m in index.query(ROOT.resolve(), clock.stamp, include_research=True)
    } == {index.POSITION, index.CHINA, index.LONG_TERM}
    assert {
        m["skill"]
        for m in index.query(ROOT, clock.stamp, include_research=True, subject=FACTOR)
    } == {index.POSITION, index.LONG_TERM}
    assert not index.query(
        ROOT, clock.stamp, include_research=True, subject="industry:demo"
    )  # registered, but not yet covered by this week's report
    assert not (folder.parent / "household").exists()
    assert not Path("ledger").exists()
    clock.stamp += timedelta(seconds=1)
    completed = tracking.append(
        folder,
        {
            "subject_id": SUBJECT,
            "snapshot": report.parent.name,
            "references": [first["ref"], ref],
            "follows": original["id"],
            "status": "refuted",
            "actual": "新结果",
            "thesis": "已复核",
        },
        write=True,
    )
    assert len(completed["citations"]) == 2 and completed["thread"] == original["id"]
    local = tracking.append(
        folder,
        {
            "subject_id": "industry:demo",
            "snapshot": report.parent.name,
            "thesis": "行业问题",
        },
        write=True,
    )
    assert local["name"] == "Demo"
    clock.stamp += timedelta(seconds=1)
    second = long_term.run(False, None)
    again = pit.local_record(second.with_name("snapshot.private.json"), clock.stamp)
    assert again["research"]["events"] == []
    assert [n["id"] for n in again["tracking"]["pending"]] == [local["id"]]
    assert len(tracking.history(folder, clock.stamp, SUBJECT)) == 2
    assert (
        "测试原判" not in run.md.read_text()
        and "测试原判" not in Path(first["path"]).read_text()
    )


def test_snapshot_cutoff_revision_and_immutable_citation(clock):
    folder = archive.private_dir("research")
    release(clock.stamp)
    assert "markdown" in china(clock.stamp, "--preview")
    assert not (ROOT / "reports").exists()
    a = china(clock.stamp)
    earlier = evidence.context(ROOT, clock.stamp, {})
    assert len(earlier["events"]) == 1
    first_md = (ROOT / earlier["reports"][0]["path"]).read_bytes()
    packet = archive.publish(
        folder,
        "research",
        clock.stamp,
        {"instruments": {}, "subject_ids": [SUBJECT]},
        "synthetic",
    )
    clock.stamp += timedelta(seconds=10)
    release(clock.stamp, 2)
    b = china(clock.stamp)
    assert a["ref"] != b["ref"]
    assert (ROOT / earlier["reports"][0]["path"]).read_bytes() == first_md
    next_context = evidence.context(ROOT, clock.stamp, earlier)
    (event,) = next_context["events"]
    assert event["edition"] == 2 and event["ref"] == b["ref"]
    with pytest.raises(ValueError, match="reference"):
        tracking.append(
            folder,
            {
                "subject_id": SUBJECT,
                "snapshot": packet.parent.name,
                "thesis": "late",
                "references": [b["ref"]],
            },
        )
    with pytest.raises(ValueError, match="latest report"):
        tracking.append(
            folder,
            {"subject_id": SUBJECT, "report_ref": a["ref"], "thesis": "superseded"},
        )
    with pytest.raises(ValueError, match="absent"):
        tracking.append(
            folder,
            {"subject_id": FACTOR, "report_ref": b["ref"], "thesis": "wrong source"},
        )
    clock.stamp += timedelta(seconds=1)
    china(clock.stamp, "--module", "fiscal")
    assert not evidence.context(ROOT, clock.stamp, next_context)["events"]
    assert not evidence.context(ROOT, clock.stamp + timedelta(days=36), {})["events"]


def test_corruption_symlinks_and_historical_reports_never_trigger(clock, monkeypatch):
    old = position(clock.stamp, monkeypatch, historical=True)
    assert index.query(ROOT, clock.stamp)[0]["historical"]
    assert not evidence.context(ROOT, clock.stamp, {})["events"]
    clock.stamp += timedelta(seconds=1)
    run = position(clock.stamp, monkeypatch)
    assert evidence.context(ROOT, clock.stamp, {})["events"]
    run.md.write_text("tampered")
    assert not evidence.context(ROOT, clock.stamp, {})["events"]
    old.json.unlink()
    old.json.symlink_to(run.json.resolve())
    assert not index.query(ROOT, clock.stamp)
    assert not (ROOT / "private").exists()


def test_stale_boundary_and_missing_revisions():
    day = datetime(2025, 2, 1).date()
    assert not pit.stale_on(day, datetime(2025, 3, 10).date(), 10, "M")
    assert pit.stale_on(day, datetime(2025, 3, 11).date(), 10, "M")
    for bad in (
        {"stale": True},
        {"hindsight": True},
        {"grade": "C"},
        {"missing": "unavailable"},
    ):
        row = {
            "value": 1,
            "grade": "B",
            "missing": None,
            "hindsight": False,
            "stale": False,
            **bad,
        }
        assert evidence.position({"alerts": [], "readings": {"x@1": row}}) == ([], [])


def test_expired_reference_and_broken_cache(clock):
    folder = archive.private_dir("research")
    release(clock.stamp)
    first = china(clock.stamp)
    (record,) = index.query(ROOT, clock.stamp)
    manifest = (ROOT / record["path"]).with_suffix(".json")
    modified = json.loads(manifest.read_text())
    modified["events"][0]["period"] = "bad"
    manifest.write_text(json.dumps(modified))
    assert not index.query(ROOT, clock.stamp)
    fresh = china(clock.stamp)
    assert not fresh["reused"] and first["ref"] != fresh["ref"]
    assert json.loads(manifest.read_text()) == modified
    note = {"report_ref": fresh["ref"], "subject_id": SUBJECT, "thesis": "demo"}
    clock.stamp += timedelta(days=35)
    assert tracking.append(folder, note)["citations"][0]["ref"] == fresh["ref"]
    clock.stamp += timedelta(days=1)
    assert index.query(ROOT, clock.stamp)
    with pytest.raises(ValueError, match="expired"):
        tracking.append(folder, note)


def test_shanghai_midnight_during_position_job(clock, monkeypatch):
    start = clock.stamp.replace(hour=23, minute=59)
    end = start + timedelta(minutes=2)
    position(start, monkeypatch)

    class Midnight(datetime):
        @classmethod
        def now(cls, tz=None):
            return (start if tz == archive.LOCAL else end).astimezone(tz)

    monkeypatch.setattr(macro_position, "datetime", Midnight)
    assert macro_position.main(["--root", str(ROOT), "--regions", "us"]) == 0
    newest = index.query(ROOT, end)[0]
    assert newest["as_of"] == str(start.date())
    assert not newest["historical"]
    assert datetime.fromisoformat(newest["created_at"]) == end
    assert evidence.context(ROOT, end, {})["reports"][0]["ref"] == newest["ref"]


def test_scope_with_missing_data_suppresses_older_event(monkeypatch, clock):
    old = {
        "scope": "us",
        "subjects": [FACTOR],
        "coverage": [FACTOR],
        "events": [{"id": "old", "subjects": [FACTOR]}],
        "as_of": str(clock.stamp.date()),
        "historical": False,
        "skill": index.POSITION,
        "ref": "older",
        "created_at": clock.stamp.isoformat(),
        "path": "",
        "version": "demo@1",
        "files": {},
        "record_sha256": "",
    }
    new = dict(old, scope="us+intl", ref="newest", subjects=[], events=[])
    monkeypatch.setattr(index, "query", lambda *_: [new, old])
    assert evidence.context(ROOT, clock.stamp, {})["events"] == []


def test_first_review_ignores_reprinted_edition_and_labels_backfills(clock):
    folder = archive.private_dir("research")
    (folder / "universe.private.json").write_text('{"as_of":"2020-01-01"}')
    release(clock.stamp)
    first = china(clock.stamp)
    clock.stamp += timedelta(seconds=1)
    tracking.append(
        folder,
        {"subject_id": SUBJECT, "report_ref": first["ref"], "thesis": "demo"},
        write=True,
    )
    clock.stamp += timedelta(seconds=1)
    china(clock.stamp, "--module", "fiscal")
    clock.stamp += timedelta(seconds=1)
    report = long_term.run(False, None)
    snap = pit.local_record(report.with_name("snapshot.private.json"), clock.stamp)
    assert not snap["tracking"]["pending"][0]["triggers"]
    data = {
        "mof_fiscal": {
            p: {"id": i, "url": p, "published": p, "values": {"fiscal_revenue": i}}
            for p, i in (("2025-01", 3), ("2025-02", 2))
        }
    }
    _, (event,) = evidence.china(
        {"mof_fiscal": FEEDS["mof_fiscal"]}, data, {"mof_fiscal": {}}, {}
    )
    assert event["url"] == event["period"] == "2025-01"
    assert event["latest_period"] == "2025-02"


@pytest.mark.parametrize("with_report", [False, True])
def test_weekly_release_updates_without_running_another_skill(clock, with_report):
    folder = archive.private_dir("research")
    (folder / "universe.private.json").write_text('{"as_of":"2020-01-01"}')
    release(clock.stamp)
    first = long_term.run(False, None)
    clock.stamp += timedelta(seconds=1)
    tracking.append(
        folder,
        {"subject_id": SUBJECT, "snapshot": first.parent.name, "thesis": "复核收入"},
        write=True,
    )
    clock.stamp += timedelta(seconds=1)
    release(clock.stamp, 2)
    if with_report:
        china(clock.stamp)
    second = long_term.run(False, None)
    snap = pit.local_record(second.with_name("snapshot.private.json"), clock.stamp)
    assert "china_macro" not in snap and not snap["monthly"]
    assert snap["macro_watch"]["alerts"] == [SUBJECT]
    assert "宏观跟踪" in second.read_text() and "有新证据" in second.read_text()
    (item,) = snap["tracking"]["pending"]
    assert item["macro_updates"] == ([] if with_report else [SUBJECT])
    assert len(item["triggers"]) == int(with_report)
    for subject in (SUBJECT, "topic:cn_fiscal"):
        entries = index.query(ROOT, clock.stamp, subject=subject, include_research=True)
        assert any(e["skill"] == index.LONG_TERM for e in entries)
    if not with_report:
        assert not (ROOT / "reports").exists()
        # Delayed publication of a report on that exact edition is not a second change.
        china(clock.stamp)
    clock.stamp += timedelta(seconds=1)
    third = long_term.run(False, None)
    again = pit.local_record(third.with_name("snapshot.private.json"), clock.stamp)
    assert again["macro_watch"]["alerts"] == []
    assert not again["tracking"]["pending"][0]["macro_updates"]
    assert not again["tracking"]["pending"][0]["triggers"]
    assert not Path("ledger").exists()


@pytest.mark.parametrize(
    ("key", "field"),
    [("pbc_money", "gov_bond_net_ytd"), ("nbs_month", "new_starts_yoy")],
)
def test_a_reference_row_is_silent_and_leaves_the_release_to_the_report(clock, key, field):
    """Shown for reading, the row reminds nobody. The report on that release then does, once."""
    subject = f"cn:{key}.{field}"
    folder = archive.private_dir("research")
    (folder / "universe.private.json").write_text('{"as_of":"2020-01-01"}')

    def weekly():
        clock.stamp += timedelta(seconds=1)
        path = long_term.run(False, None)
        snap = pit.local_record(path.with_name("snapshot.private.json"), clock.stamp)
        assert not snap["macro_watch"]["alerts"]
        (item,) = snap["tracking"]["pending"] or [None]
        assert not item or not item["macro_updates"]
        return path.parent.name, snap, item

    first, *_ = weekly()
    clock.stamp += timedelta(seconds=1)
    tracking.append(
        folder,
        {"subject_id": subject, "snapshot": first, "thesis": "复核"},
        write=True,
    )
    clock.stamp += timedelta(seconds=1)
    release(clock.stamp, 2, key, field)
    _, shown, item = weekly()
    assert shown["macro_watch"]["rows"][subject]["value"] == 102
    assert item["triggers"] == []
    clock.stamp += timedelta(seconds=1)
    china(clock.stamp)
    *_, item = weekly()
    assert [(t["edition"], t["subjects"]) for t in item["triggers"]] == [(2, [subject])]
    *_, item = weekly()
    assert item["triggers"] == []


REVENUE, SPENDING = SUBJECT, "cn:mof_fiscal.fiscal_spending"
EDUCATION, INTEREST = "cn:mof_fiscal.education", "cn:mof_fiscal.interest"
TOPIC = "topic:cn_fiscal"


@pytest.mark.parametrize("steps", ["report weekly", "weekly", "report"])
@pytest.mark.parametrize("changes", [{}, {"fiscal_spending": 51.0}])
def test_a_release_stored_again_is_told_once_more(clock, steps, changes):
    """Also with nothing new but a field the parser has learned to read. Which figures a reader
    has been told is not worked out: that has kept back real corrections."""
    folder = archive.private_dir("research")
    (folder / "universe.private.json").write_text('{"as_of":"2020-01-01"}')
    month = (clock.stamp.date().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    values = {"fiscal_revenue": 100.0, "fiscal_spending": 50.0}

    def store(edition, values):
        clock.stamp += timedelta(seconds=1)
        row = {
            "id": edition,
            "period": month,
            "feed": "mof_fiscal",
            "published": clock.stamp.date().isoformat(),
            "seen": clock.stamp.isoformat(),
            "url": "https://www.mof.gov.cn/example",
            "values": values,
        }
        storage.write_vintage(ROOT, "mof_fiscal", FEEDS["mof_fiscal"], {month: row}, clock.stamp)

    def weekly():
        clock.stamp += timedelta(seconds=1)
        path = long_term.run(False, None)
        snap = pit.local_record(path.with_name("snapshot.private.json"), clock.stamp)
        triggers = {
            item["instrument_id"]: [(t["edition"], set(t["subjects"])) for t in item["triggers"]]
            for item in snap["tracking"]["pending"]
        }
        return path.parent.name, {k: v for k, v in triggers.items() if v}

    first, _ = weekly()
    for subject in (REVENUE, SPENDING, EDUCATION, TOPIC):
        clock.stamp += timedelta(seconds=1)
        note = {"subject_id": subject, "snapshot": first, "thesis": "复核"}
        tracking.append(folder, note, write=True)
    store(1, values)
    for step in steps.split():
        clock.stamp += timedelta(seconds=1)
        if step == "report":
            china(clock.stamp)
        else:
            weekly()

    store(2, values | {"education": 9.0} | changes)
    clock.stamp += timedelta(seconds=1)
    china(clock.stamp)
    _, triggers = weekly()
    whole = (2, {REVENUE, SPENDING, EDUCATION})
    assert triggers == {s: [whole] for s in (REVENUE, SPENDING, EDUCATION, TOPIC)}
    _, triggers = weekly()
    assert triggers == {}


@pytest.mark.parametrize("lost", [(), (0,), (1,)])
@pytest.mark.parametrize(
    "editions",
    [
        # Corrected and back again, with a new field.
        [
            {0: {"fiscal_revenue": 100.0}},
            {0: {"fiscal_revenue": 101.0}},
            {0: {"fiscal_revenue": 100.0, "education": 7.0}},
        ],
        # Two periods corrected together. The report tells of the later one, and the earlier one
        # comes up with its next edition.
        [
            {-1: {"fiscal_revenue": 100.0, "interest": 8.0}, 0: {"fiscal_revenue": 120.0}},
            {-1: {"fiscal_revenue": 100.0, "interest": 9.0}, 0: {"fiscal_revenue": 121.0}},
            {-1: {"fiscal_revenue": 100.0, "interest": 9.0, "education": 15.0}},
        ],
    ],
)
@pytest.mark.parametrize("reader", ["packet", "table", "question"])
def test_a_correction_is_told_whatever_the_history_lacks(clock, editions, lost, reader):
    now = clock.stamp
    rows, files, number = {}, [], 0
    last = now.date().replace(day=1) - timedelta(days=1)
    months = {0: f"{last:%Y-%m}", -1: f"{last.replace(day=1) - timedelta(days=1):%Y-%m}"}
    old: dict = {}
    for edition in editions:
        for back, values in sorted(edition.items()):
            now, number = now + timedelta(seconds=1), number + 1
            rows[months[back]] = {
                "id": number, "period": months[back], "feed": "mof_fiscal",
                "published": now.date().isoformat(), "seen": now.isoformat(),
                "url": "https://www.mof.gov.cn/example", "values": values,
            }
        files.append(storage.write_vintage(ROOT, "mof_fiscal", FEEDS["mof_fiscal"], rows, now))
        if len(files) == len(editions):
            for i in lost:
                files[i].rename(files[i].with_suffix(".lost"))
        now += timedelta(seconds=1)
        clock.stamp = now
        china(now)
        packet = {
            "created_at": now.isoformat(),
            "research": evidence.context(ROOT, now, old.get("research", {})),
            "macro_watch": macro_watch.build(now, ROOT),
        }
        (event,) = index.query(ROOT, now, skill=index.CHINA)[0]["events"]
        if reader == "packet":
            news = [s for e in packet["research"]["events"] for s in e["subjects"]]
        elif reader == "table":
            table = old.get("macro_watch", {})
            news = [s for s in event["subjects"] if not macro_watch.already_seen(event, table, {s})]
        else:
            news = event["subjects"] if event["id"] != old.get("event") else []
        # Every figure of the edition the report is about, whatever is left of the files.
        assert set(news) == {f"cn:mof_fiscal.{k}" for k in edition[max(edition)]}
        old = packet | {"event": event["id"]}
    assert not evidence.context(ROOT, now + timedelta(seconds=1), old["research"])["events"]


def test_figures_left_out_are_told_wherever_the_exit_code_is_not_seen(clock, capsys):
    """Group, period, item and reason in `status`, in the report and in every weekly brief."""
    folder = archive.private_dir("research")
    (folder / "universe.private.json").write_text('{"as_of":"2020-01-01"}')
    first = clock.stamp.date().replace(day=1)
    periods = [(first - timedelta(days=n)).strftime("%Y-%m") for n in (1, 40, 70)]

    def store(feed, notes, field):
        rows = {
            p: {
                "id": i, "period": p, "feed": feed, "published": clock.stamp.date().isoformat(),
                "seen": clock.stamp.isoformat(), "url": "https://www.mof.gov.cn/x",
                "values": {field: 100.0},
            } | notes.get(p, {})
            for i, p in enumerate(periods, 1)
        }
        return storage.write_vintage(ROOT, feed, FEEDS[feed], rows, clock.stamp)

    latest, middle, oldest = periods
    unread = {"unread": ["education", "education_yoy"]}
    refused = {"mismatch": {"health": 10.0, "health_yoy": 1.5}}
    store("mof_fiscal", {middle: unread, oldest: unread | refused}, "fiscal_revenue")
    store("pbc_money", {latest: {"unread": ["tsf_flow_ytd"]}}, "m2")
    names = {k: v[0] for k, v in (FEEDS["mof_fiscal"]["fields"] | FEEDS["pbc_money"]["fields"]).items()}
    told = {
        "mof_fiscal": [
            f"{names['education']} {oldest}、{middle}：{comparison.UNREAD}",
            f"{names['health']} {oldest}：{comparison.MISMATCH}（公布 +1.5%，本期 10亿元，库内现无上年同期值）",
        ],
        "pbc_money": [f"{names['tsf_flow_ytd']} {latest}：{comparison.UNREAD_ITEM}"],
    }

    args = ["status", "--data-dir", str(ROOT)]
    status = china_macro.execute(china_macro.parse(args), clock.stamp)
    assert status["untaken"] == told and not status["errors"]
    report = Path(china(clock.stamp)["path"]).read_text()
    gaps = report.split("## 覆盖与缺口")[1].split("\n## ")[0]
    assert all(line in gaps for lines in told.values() for line in lines)

    # The first brief of the month has the monthly panel, the one after has not.
    for monthly in (True, False):
        clock.stamp += timedelta(seconds=1)
        brief = long_term.run(False, None)
        snap = pit.local_record(brief.with_name("snapshot.private.json"), clock.stamp)
        assert snap["monthly"] == monthly and snap["fetch_failed"] == []
        part = brief.read_text().split("## 中国官方公报核对")[1].split("\n## ")[0]
        assert f"- 财政与税收：{told['mof_fiscal'][0]}。" in part
        assert f"- 财政与税收：{told['mof_fiscal'][1]}。" in part
        assert f"- 货币与信用：{told['pbc_money'][0]}。" in part

    # A store that cannot be read is told as such, and does not cost the brief.
    clock.stamp += timedelta(seconds=1)
    store("safe_gold", {}, "gold_ounces").write_bytes(b"not a table")
    assert "- 黄金储备：库内版本读不出" in long_term.run(False, None).read_text()
