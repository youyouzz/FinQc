"""Continuity of alerts and extremes across packets, on synthetic position reports."""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from finqc.ai.briefs import long_term
from finqc.features import subjects
from finqc.ingest.china import FEEDS
from finqc.research import evidence
from finqc.research import report_index as index

START = datetime(2026, 1, 2, 2, tzinfo=UTC)
CATALOG = subjects.catalog()
GOLD = CATALOG["factor:mp_cmd_gold_spy_corr"]["key"]
HIBOR = CATALOG["factor:mp_hk_fund_hibor_3m"]["key"]
GOLD_ALERT = f"alert:{GOLD}:mp_alert_gold_liquidation"
HIBOR_ALERT = f"alert:{HIBOR}:mp_alert_hk_hibor_jump"
GOLD_EXTREME = f"extreme:{GOLD}:1"
ALL = {GOLD_ALERT, HIBOR_ALERT, GOLD_EXTREME}


def reading(**changes) -> dict:
    row = {"label": "读数", "unit": "%", "value": 1.0, "data_date": "2026-01-01"}
    row |= {"grade": "B", "side": 1, "stale": False, "hindsight": False}
    return row | {"missing": None, "short": False} | changes


def publish(root: Path, when: datetime, scope: str, rows: dict, *, on=True, extreme=True) -> Path:
    """One archived run, with the alerts and extremes its readings support."""
    alerts = [
        {"id": a, "label": a, "factor": key.split("@")[0], "on": on}
        for key, a in (
            (GOLD, "mp_alert_gold_liquidation"),
            (HIBOR, "mp_alert_hk_hibor_jump"),
        )
        if key in rows
    ]
    extremes = [GOLD.split("@")[0]] if extreme else []
    data = {"readings": rows, "alerts": alerts, "extreme_ids": extremes}
    ids, events = evidence.position(data)
    run = f"{when:%Y%m%dT%H%M%S%f}Z-{0:08x}"
    folder = root / "reports/macro_position" / when.date().isoformat() / scope / run
    folder.mkdir(parents=True)
    texts = {"report.md": "synthetic", "report.json": json.dumps(data)}
    record = index.manifest(
        index.POSITION,
        run,
        scope,
        when.date().isoformat(),
        when,
        "demo@1",
        {name: index.digest(text) for name, text in texts.items()},
        ids,
        events,
        coverage=[f"factor:{key.split('@')[0]}" for key in rows],
    )
    for name, text in (texts | {"manifest.json": json.dumps(record)}).items():
        (folder / name).write_text(text)
        os.utime(folder / name, (when.timestamp(), when.timestamp()))
    return folder


def ids(rows: list[dict]) -> set[str]:
    return {row["id"] for row in rows}


@pytest.fixture
def first(tmp_path) -> dict:
    publish(tmp_path, START, "us+cnhk", {GOLD: reading(), HIBOR: reading()})
    packet = evidence.context(tmp_path, START, {})
    assert ids(packet["events"]) == set(packet["active"]) == ALL
    assert not packet["reobserved"] and not packet["closed"]
    return packet


def test_a_week_without_a_report_neither_ends_nor_renews_an_alert(tmp_path, first):
    later = START + timedelta(days=8)
    gap = evidence.context(tmp_path, later, first)
    assert not (gap["reports"] or gap["active"] or gap["events"] or gap["closed"])
    assert ids(gap["unobserved"]) == ALL
    assert all(
        row["seen"] == "2026-01-02" and not row["covered"] for row in gap["unobserved"]
    )
    # Still nothing the week after, then the same state comes back.
    gap = evidence.context(tmp_path, later + timedelta(days=7), gap)
    assert ids(gap["unobserved"]) == ALL
    back = later + timedelta(days=14)
    publish(tmp_path, back, "us+cnhk", {GOLD: reading(), HIBOR: reading()})
    packet = evidence.context(tmp_path, back, gap)
    assert not packet["events"] and not packet["unobserved"]
    assert ids(packet["reobserved"]) == ALL
    assert {row["seen"] for row in packet["reobserved"]} == {"2026-01-02"}
    assert {row["seen"] for row in packet["memory"].values()} == {"2026-01-24"}
    # Seen in the packet before, so there is nothing to say about it any more.
    packet = evidence.context(tmp_path, back + timedelta(days=1), packet)
    assert not packet["events"] and not packet["reobserved"]


def test_a_report_on_one_region_says_nothing_about_the_others(tmp_path, first):
    later = START + timedelta(days=8)
    publish(tmp_path, later, "us", {GOLD: reading()})
    packet = evidence.context(tmp_path, later, first)
    assert set(packet["active"]) == {GOLD_ALERT, GOLD_EXTREME}
    assert not packet["events"] and not packet["closed"]
    assert ids(packet["unobserved"]) == {HIBOR_ALERT}


@pytest.mark.parametrize(
    "bad", [{"stale": True}, {"value": None}, {"grade": "C"}, {"hindsight": True}]
)
def test_an_unusable_reading_is_not_an_all_clear(tmp_path, first, bad):
    # Within the week the older report is still valid, but the newer reading has replaced it.
    later = START + timedelta(days=1)
    publish(tmp_path, later, "us", {GOLD: reading(**bad)}, on=None)
    packet = evidence.context(tmp_path, later, first)
    assert packet["active"] == [HIBOR_ALERT]
    assert not packet["events"] and not packet["closed"]
    assert ids(packet["unobserved"]) == {GOLD_ALERT, GOLD_EXTREME}
    assert all(row["covered"] for row in packet["unobserved"])


def test_a_short_history_answers_the_alert_only(tmp_path, first):
    later = START + timedelta(days=1)
    publish(tmp_path, later, "us", {GOLD: reading(short=True)}, on=False)
    packet = evidence.context(tmp_path, later, first)
    assert ids(packet["closed"]) == {GOLD_ALERT}
    assert ids(packet["unobserved"]) == {GOLD_EXTREME}


def test_only_a_confirmed_end_makes_the_next_occurrence_new(tmp_path, first):
    rows = {GOLD: reading(side=0), HIBOR: reading()}
    later = START + timedelta(days=7)
    publish(tmp_path, later, "us+cnhk", rows, on=False, extreme=False)
    over = evidence.context(tmp_path, later, first)
    assert ids(over["closed"]) == ALL
    assert not over["memory"] and not over["unobserved"] and not over["events"]
    again = later + timedelta(days=7)
    publish(tmp_path, again, "us+cnhk", {GOLD: reading(), HIBOR: reading()})
    packet = evidence.context(tmp_path, again, over)
    assert ids(packet["events"]) == ALL and not packet["reobserved"]


def test_the_other_side_of_the_range_is_a_different_extreme(tmp_path, first):
    later = START + timedelta(days=7)
    publish(tmp_path, later, "us+cnhk", {GOLD: reading(side=-1), HIBOR: reading()})
    packet = evidence.context(tmp_path, later, first)
    assert ids(packet["events"]) == {f"extreme:{GOLD}:-1"}
    assert ids(packet["closed"]) == {GOLD_EXTREME}


def test_a_new_rule_version_starts_over(tmp_path):
    fid, version = GOLD.split("@")
    older = f"{fid}@{int(version) - 1}"
    publish(tmp_path, START, "us", {older: reading()})
    packet = evidence.context(tmp_path, START, {})
    assert f"extreme:{older}:1" in packet["memory"]
    later = START + timedelta(days=1)
    publish(tmp_path, later, "us", {GOLD: reading()})
    packet = evidence.context(tmp_path, later, packet)
    # Nothing can confirm or end an event of the old rule, so it is not carried along.
    assert ids(packet["events"]) == set(packet["memory"]) == {GOLD_ALERT, GOLD_EXTREME}
    assert not packet["closed"] and not packet["unobserved"]


def test_a_packet_from_before_the_memory_still_counts(tmp_path, first):
    old = {"version": "research-events@2"}
    old |= {k: first[k] for k in ("reports", "active", "events")}
    # Its events list held only the new ones of that week.
    old["events"] = [e for e in old["events"] if e["id"] == GOLD_ALERT]
    gone = f"alert:mp_no_such_factor@1:{GOLD_ALERT}"
    old["active"] = [*old["active"], gone]
    later = START + timedelta(days=8)
    gap = evidence.context(tmp_path, later, old)
    assert ids(gap["unobserved"]) == set(gap["memory"]) == ALL
    assert gap["memory"][GOLD_ALERT] == {
        "label": "mp_alert_gold_liquidation",
        "seen": "2026-01-02",
    }
    assert gap["memory"][HIBOR_ALERT]["label"] == HIBOR_ALERT  # no label was kept
    publish(tmp_path, later, "us+cnhk", {GOLD: reading(), HIBOR: reading()})
    packet = evidence.context(tmp_path, later, gap)
    assert not packet["events"] and ids(packet["reobserved"]) == ALL
    assert packet["memory"][HIBOR_ALERT]["label"] == "mp_alert_hk_hibor_jump"


def dated(event: str, day: str = "2025-12-31") -> str:
    """The form of an alert id before report @5, with the day the alert began."""
    return f"{event}:{day}" if event.startswith("alert:") else event


def test_alert_ids_with_a_start_date_are_the_same_alerts(tmp_path, first):
    old = {"version": "research-events@2", "reports": first["reports"]}
    old |= {"active": [dated(k) for k in first["active"]]}
    old["events"] = [dict(e, id=dated(e["id"])) for e in first["events"]]
    later = START + timedelta(days=1)
    packet = evidence.context(tmp_path, later, old)
    assert not (packet["events"] or packet["unobserved"] or packet["reobserved"])
    assert set(packet["memory"]) == ALL
    assert packet["memory"][GOLD_ALERT]["label"] == "mp_alert_gold_liquidation"
    # A packet that already holds both forms gets rid of the old one, and keeps the later day.
    mixed = packet | {
        "memory": packet["memory"]
        | {dated(HIBOR_ALERT): {"label": "旧", "seen": "2025-12-31"}}
    }
    gap = evidence.context(tmp_path, START + timedelta(days=8), mixed)
    assert set(gap["memory"]) == ids(gap["unobserved"]) == ALL
    assert gap["memory"][HIBOR_ALERT]["seen"] == "2026-01-02"
    # A confirmed end holds for the old form too.
    later = START + timedelta(days=9)
    rows = {GOLD: reading(side=0), HIBOR: reading()}
    publish(tmp_path, later, "us+cnhk", rows, on=False, extreme=False)
    over = evidence.context(tmp_path, later, old)
    assert ids(over["closed"]) == ALL and not over["memory"]


def test_a_report_in_the_old_form_is_read_the_same_way(tmp_path, first, monkeypatch):
    query = index.query

    def older(*args):
        return [
            dict(row, events=[dict(e, id=dated(e["id"])) for e in row["events"]])
            for row in query(*args)
        ]

    monkeypatch.setattr(index, "query", older)
    packet = evidence.context(tmp_path, START, {})
    assert set(packet["active"]) == set(packet["memory"]) == ALL
    assert not evidence.context(tmp_path, START, first)["events"]


@pytest.mark.parametrize(
    "text",
    [
        "{}",
        "[]",
        "{",
        '{"alerts": [{"id": "x"}], "readings": {}}',
        json.dumps({"alerts": [], "readings": {GOLD: {"value": 1.0}}}),
        json.dumps({"alerts": [], "readings": [GOLD]}),
    ],
)
def test_a_report_that_cannot_be_judged_ends_nothing(tmp_path, first, text):
    later = START + timedelta(days=1)
    folder = publish(tmp_path, later, "us+cnhk", {GOLD: reading()}, on=False, extreme=False)
    # Published like this: the hash fits, the structure does not.
    record = json.loads((folder / "manifest.json").read_text())
    record["files"]["report.json"] = index.digest(text)
    record["record_sha256"] = index._checksum(record)
    for name, content in (("report.json", text), ("manifest.json", json.dumps(record))):
        (folder / name).write_text(content)
        os.utime(folder / name, (later.timestamp(), later.timestamp()))
    packet = evidence.context(tmp_path, later, first)
    assert packet["reports"][0]["as_of"] == "2026-01-03"
    assert not packet["closed"] and {GOLD_ALERT, GOLD_EXTREME} <= ids(packet["unobserved"])


def test_only_the_verified_content_of_a_report_is_judged(tmp_path, first, monkeypatch):
    later = START + timedelta(days=1)
    rows = {GOLD: reading(side=0), HIBOR: reading()}
    folder = publish(tmp_path, later, "us+cnhk", rows, on=False, extreme=False)
    assert ids(evidence.context(tmp_path, later, first)["closed"]) == ALL
    query = index.query

    def replaced(*args):
        found = query(*args)
        path = folder / "report.json"
        path.write_text(path.read_text() + " ")  # after the index has checked it
        os.utime(path, (later.timestamp(), later.timestamp()))
        return found

    monkeypatch.setattr(index, "query", replaced)
    packet = evidence.context(tmp_path, later, first)
    assert not packet["closed"] and ids(packet["unobserved"]) == ALL


def test_an_old_packet_dates_only_what_it_can(tmp_path, first):
    report = first["reports"][0]
    reports = [
        dict(report, ref="cnhk", scope="cnhk", as_of="2026-01-05"),
        dict(report, ref="us", scope="us", as_of="2026-01-02"),
    ]
    old = {"version": "research-events@2", "reports": reports, "active": sorted(ALL)}
    old["events"] = [
        dict(e, ref="us" if e["id"] == GOLD_ALERT else "cnhk")
        for e in first["events"]
        if e["id"] != GOLD_EXTREME
    ]
    gap = evidence.context(tmp_path, START + timedelta(days=30), old)
    assert {k: v["seen"] for k, v in gap["memory"].items()} == {
        GOLD_ALERT: "2026-01-02",
        HIBOR_ALERT: "2026-01-05",
        GOLD_EXTREME: None,  # either report could have shown it
    }
    (line,) = long_term.continuity(gap)
    assert "最近一次确认在 2026-01-02 至 2026-01-05 之间，部分日期不详" in line


def test_china_releases_expire_on_their_own_schedule(monkeypatch, tmp_path):
    def row(edition: int, day: date) -> dict:
        event = {"id": f"release:mof_fiscal:{edition}", "label": "财政"}
        record = {
            "skill": index.CHINA,
            "scope": "all",
            "as_of": day.isoformat(),
            "historical": False,
            "ref": f"r{edition}-{day}",
            "coverage": ["cn:mof_fiscal.fiscal_revenue"],
            "events": [event | {"subjects": ["cn:mof_fiscal.fiscal_revenue"]}],
        }
        return dict.fromkeys(("created_at", "version", "record_sha256", "path", "files"), "") | record

    reports: list[dict] = []
    monkeypatch.setattr(index, "query", lambda *_: reports)

    def look(days: int, previous: dict) -> dict:
        return evidence.context(tmp_path, START + timedelta(days=days), previous)

    reports[:] = [row(3, START.date())]
    packet = look(0, {})
    assert ids(packet["events"]) == {"release:mof_fiscal:3"}
    assert not look(35, packet)["events"]
    packet = look(36, packet)
    # A publication does not end. It is only no longer cited.
    assert not (packet["active"] or packet["unobserved"] or packet["closed"])
    assert list(packet["memory"]) == ["release:mof_fiscal:3"]
    reports[:] = [row(3, START.date() + timedelta(days=40))]
    packet = look(40, packet)
    assert packet["active"] and not packet["events"] and not packet["reobserved"]
    reports[:] = [row(4, START.date() + timedelta(days=41))]
    packet = look(41, packet)
    assert ids(packet["events"]) == {"release:mof_fiscal:4"}
    assert list(packet["memory"]) == ["release:mof_fiscal:4"]
    # An older report that surfaces again carries nothing new.
    reports[:] = [row(3, START.date() + timedelta(days=42))]
    packet = look(42, packet)
    assert not packet["events"] and list(packet["memory"]) == ["release:mof_fiscal:4"]


def test_a_release_names_the_editions_with_the_same_figure():
    feed, day = "mof_fiscal", "2025-02"

    def edition(number, **values):
        return {"id": number, "url": "u", "published": "p", "values": values}

    stored = [
        edition(3, fiscal_revenue=1.0, interest=5.0, vat=7.0),
        edition(6, fiscal_revenue=2.0, interest=5.0, vat=8.0),
        # Revenue goes back to its first figure, which is news to whoever read the second.
        edition(9, fiscal_revenue=1.0, interest=5.0, vat=8.0, tariff=4.0),
    ]
    feeds = {feed: FEEDS[feed]}
    args = feeds, {feed: {day: stored[-1]}}, {feed: {}}, {}
    _, (event,) = evidence.china(*args, lambda *key: stored if key == (feed, day) else [])
    revenue, interest, vat, tariff = (
        f"cn:mof_fiscal.{k}" for k in ("fiscal_revenue", "interest", "vat", "tariff")
    )
    assert event["same"] == {revenue: [3], interest: [3, 6], vat: [6]}
    assert evidence.news(event, {}) == [revenue, interest, vat, tariff]
    assert evidence.news(event, {feed: 3}) == [vat, tariff]
    assert evidence.news(event, {feed: 6, "nbs_month": 9}) == [revenue, tariff]
    assert evidence.news(event, {feed: 9}) == evidence.news(event, {feed: 10}) == []
    # Edition 5 was about another period, or its file is gone. It proves nothing.
    assert evidence.news(event, {feed: 5}) == [revenue, interest, vat, tariff]
    # A report from before, and one on a new period, count as a whole.
    _, (plain,) = evidence.china(*args)
    _, (new,) = evidence.china(*args, lambda *_: stored[-1:])
    assert plain == new and "same" not in new
    assert evidence.news(new, {feed: 6}) == new["subjects"]


def test_brief_separates_unknown_from_over(tmp_path, first):
    assert long_term.continuity(first) == long_term.continuity({"events": []}) == []
    later = START + timedelta(days=8)
    gap = evidence.context(tmp_path, later, first)
    (line,) = long_term.continuity(gap)
    assert "未观察到 2 条警报（mp_alert_gold_liquidation、mp_alert_hk_hibor_jump）" in line
    assert "和 1 个极端读数" in line and "2026-01-02，不能当作已经解除" in line
    publish(tmp_path, later, "us+cnhk", {GOLD: reading(), HIBOR: reading(stale=True)})
    again, unknown = long_term.continuity(evidence.context(tmp_path, later, gap))
    assert "再次看到 1 条警报" in again and "不算新变化" in again
    assert "报告中的读数缺失" in unknown and "mp_alert_hk_hibor_jump" in unknown
    later += timedelta(days=1)
    rows = {GOLD: reading(), HIBOR: reading()}
    publish(tmp_path, later, "us+cnhk", rows, on=False, extreme=False)
    (line,) = long_term.continuity(evidence.context(tmp_path, later, gap))
    assert line.startswith("- 已确认不再成立的有 2 条警报")
