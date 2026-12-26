"""Continuity of alerts and extremes across packets, on synthetic position reports."""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from finqc.ai.briefs import long_term
from finqc.features import subjects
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


def publish(root: Path, when: datetime, scope: str, rows: dict, *, on=True, extreme=True):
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
