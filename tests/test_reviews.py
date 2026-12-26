"""Public observation triggers and append-only journal integration in scratch directories."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from finqc.ai.briefs import long_term
from finqc.features import commodities, instruments, pit
from finqc.research import archive, reviews, tracking

NOW = datetime(2026, 3, 1, 16, tzinfo=UTC)  # Monday in Shanghai


def packet() -> dict:
    return {
        "as_of": "2026-03-02",
        "instruments": instruments.resolve(
            {
                "instruments": [
                    {
                        "symbol": "SAMPLE.US",
                        "name": "样本",
                        "tags": ["test"],
                        "cadence": "quarterly",
                    }
                ]
            }
        ),
        "monthly": False,
        "quarterly": False,
        "prices": {},
        "macro": {"worldbank/cmo/aluminum": {"day": "2026-01-01", "mom": -0.05}},
        "commodities": {
            "report": {"day": "2026-02-27"},
            "quotes": {"al": {"contract": "al2604", "close": 105, "change": 5}},
            "stocks": {
                "al": {
                    "day": "2026-02-26",
                    "stock": 90,
                    "stock_change": -10,
                    "warrants": 44,
                    "warrants_change": 4,
                },
                "ao": {
                    "day": "2026-02-20",
                    "stock": 990,
                    "stock_change": 900,
                    "stale": True,
                },
                "cu": {"day": "2026-02-26", "stock": 200, "stock_change": 200},
            },
        },
    }


def test_independent_dates_roll_linked_producers_and_rerun() -> None:
    s = packet()
    old = packet()
    old["commodities"]["quotes"]["al"] = {"contract": "al2603", "close": 3}
    old["commodities"]["report"]["day"] = "2026-02-20"
    old["commodities"]["stocks"]["al"]["day"] = "2026-02-19"
    old["macro"] = {}
    agenda = reviews.agenda(s, old, [], NOW)
    alerts = agenda["alerts"]
    assert len(alerts["shfe:al"]) == 3
    assert "+5.0%" in alerts["shfe:al"][0]
    assert "-5.0%" in alerts["wb:aluminum"][0]
    # Both venues of one benchmark reach the company as one line that quotes the moves.
    (reminder,) = alerts["sec:000933.SZ"]
    assert "沪铝同合约收盘价周变化 +5.0%" in reminder and "铝月均价环比 -5.0%" in reminder
    assert "shfe:ao" not in alerts and "shfe:cu" not in alerts
    assert not agenda["routine"]
    assert not reviews.agenda(s, s, [], NOW)["alerts"]
    # Different publication dates must not suppress a later warehouse report.
    old["commodities"]["report"] = s["commodities"]["report"]
    assert len(reviews.agenda(s, old, [], NOW)["alerts"]["shfe:al"]) == 2
    s["macro"]["worldbank/cmo/aluminum"]["stale"] = True
    s["commodities"]["report"]["stale"] = True
    assert "wb:aluminum" not in reviews.agenda(s, {}, [], NOW)["alerts"]
    assert len(reviews.agenda(s, {}, [], NOW)["alerts"]["shfe:al"]) == 2


def test_regular_calendar_and_new_instrument() -> None:
    s = packet()
    old = packet()
    old["as_of"] = "2026-03-01"
    del old["instruments"]["shfe:al"]
    routine = reviews.agenda(s, old, [], NOW)["routine"]
    assert routine["建档"] == ["shfe:al"]
    assert "shfe:cu" in routine["周度"]
    assert "季度" not in routine and "月度" not in routine
    full = reviews.agenda(s, old, [], NOW, full=True)["routine"]
    assert set(full["季度"]) == {"sec:SAMPLE.US", "sec:BRK-B.US"} and "wb:copper" in full["月度"]
    s.update(monthly=True, quarterly=True)
    assert reviews.agenda(s, old, [], NOW)["routine"] == full


def test_price_crossings_staleness_and_filing_without_new_trade() -> None:
    row = {"day": "2026-02-27", "week": -0.05, "rank": 10, "drawdown": -0.3}
    assert len(reviews.price_events(row, {})) == 3
    assert not reviews.price_events(row, row)
    assert not reviews.price_events(dict(row, stale=True), {})
    assert not reviews.price_events({}, row)
    filing = dict(row, statement={"period": "2025-12-31"})
    assert reviews.price_events(filing, row) == ["新增截至 2025-12-31 的可用财报"]
    assert not reviews.price_events(filing, filing)
    assert not reviews.price_events(
        dict(row, statement={"period": "2025-06-30"}), filing
    )


def test_coverage_marks_missing_partial_and_stale_separately() -> None:
    s = packet()
    result = commodities.coverage(s["commodities"], s["macro"])
    assert result["counts"]["shfe"] == {"total": 9, "ready": 0}
    assert result["counts"]["shfe_stock"] == {"total": 3, "ready": 1}
    assert result["counts"]["worldbank"] == {"total": 15, "ready": 0}
    assert "settlement" in result["gaps"]["al"]
    assert "过期" in result["gaps"]["stock/ao"]
    assert result["gaps"]["worldbank/cmo/copper"] == "缺失"


def test_report_carries_questions_across_packets_and_stops_closed_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    Path(".gitignore").write_text("/data/\n")
    Path("data").mkdir()
    folder = archive.private_dir("research")
    path = folder / "universe.private.json"
    path.write_text(
        json.dumps({"as_of": "2020-01-01", "groups": {"test": {"SAMPLE.US": "Demo"}}})
    )
    stamp = datetime.now(archive.LOCAL) + timedelta(seconds=5)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return stamp.astimezone(tz)

    monkeypatch.setattr(long_term, "datetime", Clock)
    monkeypatch.setattr(tracking, "_now", lambda: stamp)
    monkeypatch.setattr(long_term.credit, "archive", lambda *_: {})
    first = long_term.run(False, None)
    original = first.read_bytes()
    stamp += timedelta(seconds=1)
    entry = {
        "snapshot": first.parent.name,
        "instrument_id": "shfe:al",
        "thesis": "原判断",
        "forecast": "原预测",
        "next_review": (stamp + timedelta(days=7)).date().isoformat(),
    }
    initial = tracking.append(folder, entry, write=True)
    event = tracking.append(
        folder,
        dict(entry, thesis="另一问题", next_event="核查政策公告", next_review=None),
        write=True,
    )
    tracking.append(
        folder,
        dict(entry, instrument_id="sec:SAMPLE.US", thesis="移出的问题"),
        write=True,
    )
    path.write_text(json.dumps({"as_of": "2020-01-01", "groups": {}}))
    stamp += timedelta(days=7)
    second = long_term.run(False, None)
    snap = pit.local_record(second.with_name("snapshot.private.json"), stamp)
    assert {reviews.VERSION, tracking.VERSION, instruments.version()} <= set(
        snap["versions"]
    )
    pending = snap["tracking"]["pending"]
    assert sum(n["due"] for n in pending) == 2
    assert sum(not n["active"] for n in pending) == 1
    assert "原预测" in second.read_text() and "人工核对事件" in second.read_text()
    assert "已移出观察范围" in second.read_text()
    stamp += timedelta(seconds=1)
    tracking.append(
        folder,
        {
            "snapshot": second.parent.name,
            "instrument_id": "shfe:al",
            "follows": initial["id"],
            "thesis": "已复核",
            "status": "refuted",
            "actual": "实际结果",
            "deviation": "假设有误",
        },
        write=True,
    )
    stamp += timedelta(seconds=1)
    third = long_term.run(False, None)
    assert initial["id"] not in third.read_text() and "另一问题" in third.read_text()
    assert first.read_bytes() == original
    assert event["id"] in third.read_text()
    assert not Path("ledger").exists()
    assert not (folder.parent / "household").exists()


def test_revisions_preserve_first_thesis_and_flag_reused_equity_symbol() -> None:
    s = packet()
    s["prices"]["SAMPLE.US"] = {"source_id": "different"}
    note = {
        "id": "first",
        "thread": "first",
        "instrument_id": "sec:SAMPLE.US",
        "snapshot": "earlier",
        "source_id": "original",
        "symbol": "SAMPLE.US",
        "status": "open",
        "thesis": "first judgement",
        "forecast": "initial expectation",
        "current": False,
        "next_review": None,
    }
    later = dict(note, current=True, id="second", thesis="revised", forecast=None)
    result = reviews.agenda(s, {}, [later, note], NOW)["pending"]
    assert len(result) == 1 and result[0]["identity_changed"]
    assert result[0]["original"] == {
        "snapshot": "earlier",
        "thesis": "first judgement",
        "forecast": "initial expectation",
    }
    assert result[0]["thesis"] == "revised"


def test_retired_symbol_links_history_without_quotes_or_alerts() -> None:
    registry = instruments.resolve(
        {
            "instruments": [
                {
                    "id": "sec:OLD.US",
                    "name": "Original",
                    "retired": True,
                    "related": ["shfe:al"],
                },
                {
                    "symbol": "NEW.US",
                    "name": "New",
                    "tags": ["group"],
                    "related": ["sec:OLD.US"],
                },
            ]
        }
    )
    assert "sec:NEW.US" in registry["sec:OLD.US"]["related"]
    assert all(
        "OLD.US" not in g for g in instruments.groups_for_prices(registry).values()
    )
    s = dict(packet(), instruments=registry)
    note = {
        "id": "x",
        "thread": "x",
        "current": True,
        "status": "open",
        "instrument_id": "sec:OLD.US",
        "next_review": "2026-03-01",
    }
    agenda = reviews.agenda(s, {}, [note], NOW, full=True)
    assert "sec:OLD.US" not in agenda["alerts"]
    assert "sec:OLD.US" not in agenda["routine"]["建档"]
    assert "sec:NEW.US" in agenda["routine"]["建档"]
    assert agenda["pending"][0]["due"] and not agenda["pending"][0]["active"]


def test_preview_legacy_packet_never_invents_cadence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    when = datetime.now(archive.LOCAL) - timedelta(seconds=5)
    report = archive.publish(tmp_path, "research", when, {}, "legacy")
    monkeypatch.setattr(long_term, "private_dir", lambda name, create: tmp_path)
    before = list(report.parent.iterdir())
    (item,) = long_term.preview()
    assert (
        item["report"] == str(report)
        and item["monthly"] is None
        and item["quarterly"] is None
    )
    assert list(report.parent.iterdir()) == before


def test_a_new_variety_starts_without_a_reminder() -> None:
    s, old = packet(), packet()
    old["macro"] = {}
    old["commodities"]["report"]["day"] = "2026-02-20"
    for row in old["commodities"]["stocks"].values():
        row["day"] = "2026-02-19"
    s["commodities"]["stocks"]["cu"]["stock_change"] = 50
    assert {"shfe:al", "shfe:cu"} <= set(reviews.agenda(s, old, [], NOW)["alerts"])
    # The last packet had no page for copper: its first one is a start, not a change.
    del old["commodities"]["stocks"]["cu"]
    del old["commodities"]["quotes"]["al"]
    old["commodities"]["quotes"]["zn"] = {}
    alerts = reviews.agenda(s, old, [], NOW)["alerts"]
    assert "shfe:cu" not in alerts
    assert [text[:4] for text in alerts["shfe:al"]] == ["交割仓库", "仓单周变"]


def question(sid: str, *watch: str, **changes) -> dict:
    """An open question written before any of the packet's data arrived."""
    note = {"id": sid, "current": True, "status": "open"}
    note |= {"instrument_id": sid, "watch": list(watch), "next_review": None}
    note |= {"thesis": "判断", "created_at": "2026-02-20T00:00:00+00:00"} | changes
    return note | {"thread": note["id"]}


def heard(s: dict, *notes: dict, **options) -> list[list[str]]:
    old = dict(packet(), macro={}, commodities={}, market_flows={"groups": {}})
    pending = reviews.agenda(s, old, list(notes), NOW, **options)["pending"]
    return [[a["subject"] for a in n["alerts"]] for n in pending]


def with_fund() -> dict:
    s = packet()
    fund = {"symbol": "FUND.US", "name": "基金", "tags": ["t"]}
    s["instruments"] = instruments.resolve({"instruments": [fund]})
    s["instruments"]["sec:FUND.US"]["benchmark"] = "demo"
    quote = {"day": "2026-02-27", "week": 0.06, "vintage": "2026-02-28T01:00:00+00:00"}
    s["market_flows"] = {"groups": {"demo": {"expected": ["FUND.US"], "quote": quote}}}
    return s


def test_reminders_reach_the_questions_they_concern() -> None:
    s = with_fund()
    assert heard(s, question("shfe:al")) == [["shfe:al"]]
    # Watching an object, or the company a metal is linked to.
    assert heard(s, question("shfe:cu", "wb:aluminum")) == [["wb:aluminum"]]
    assert heard(s, question("sec:000933.SZ")) == [["sec:000933.SZ"]]
    # A fund has no reminder of its own: its benchmark speaks for it, owned or watched.
    assert heard(s, question("sec:FUND.US")) == [["benchmark:demo"]]
    assert heard(s, question("shfe:cu", "sec:FUND.US")) == [["benchmark:demo"]]
    # Naming a benchmark covers its members. Sharing one does not make a sibling's news yours.
    assert heard(s, question("shfe:cu", "benchmark:aluminum")) == [["shfe:al", "wb:aluminum"]]
    s["macro"] = {}
    assert heard(s, question("wb:aluminum")) == [[]]


def test_reminders_skip_known_data_retired_and_renamed_subjects() -> None:
    s = with_fund()
    s["commodities"]["report"]["vintage"] = "20260227T080000Z.parquet"
    s["commodities"]["stocks"]["al"]["vintage"] = "20260228T080000Z.parquet"
    before = question("shfe:al", created_at="2026-02-27T15:59:00+08:00")
    agenda = reviews.agenda(s, dict(packet(), macro={}, commodities={}), [before], NOW)
    (item,) = agenda["pending"][0]["alerts"]
    assert [r[:4] for r in item["reasons"]] == ["同合约收", "交割仓库", "仓单周变"]
    # The price table was already here when this one was written, the warehouse one was not.
    between = dict(before, created_at="2026-02-27T16:00:00+08:00")
    agenda = reviews.agenda(s, dict(packet(), macro={}, commodities={}), [between], NOW)
    (item,) = agenda["pending"][0]["alerts"]
    assert [r[:4] for r in item["reasons"]] == ["交割仓库", "仓单周变"]
    assert heard(s, question("shfe:al", created_at="2026-02-28T17:00:00+08:00")) == [[]]

    s["instruments"]["shfe:al"]["retired"] = True
    assert heard(s, question("shfe:al", "wb:aluminum")) == [[]]
    assert heard(s, question("wb:aluminum", "shfe:al")) == [["wb:aluminum"]]
    # The symbol now names another company, so its moves are not evidence on the old one.
    s = packet()
    s["prices"]["SAMPLE.US"] = {"source_id": "new", "day": "2026-02-27", "week": 0.09}
    note = question("sec:SAMPLE.US", "wb:aluminum", symbol="SAMPLE.US")
    assert heard(s, dict(note, source_id="new")) == [["sec:SAMPLE.US", "wb:aluminum"]]
    assert heard(s, dict(note, source_id="old")) == [["wb:aluminum"]]


def test_brief_and_order_of_idle_and_reminded_questions() -> None:
    s = packet()
    notes = [
        question("shfe:cu", id="quiet"),
        question("shfe:al", id="moved"),
        question("shfe:zn", id="idle", created_at="2026-02-01T16:00:00+00:00"),
        question(
            "shfe:ni",
            id="planned",
            created_at="2026-01-10T00:00:00+00:00",
            next_review="2026-04-01",
            counter_evidence=["库存连续下降"],
        ),
    ]
    old = dict(packet(), macro={}, commodities={})
    agenda = reviews.agenda(s, old, notes, NOW)
    # 28 days on the Shanghai calendar. Due first, then what has a reminder.
    assert [n["id"] for n in agenda["pending"]] == ["idle", "moved", "planned", "quiet"]
    assert [n["due"] for n in agenda["pending"]] == [True, False, False, False]
    s |= {"tracking": agenda, "subject_names": {}, "research": {"reports": [], "events": []}}
    for note in s["tracking"]["pending"]:
        note["next_event"] = None
    text = "\n".join(long_term.reminders(s))
    assert "- 到期复核，已 28 天没有新记录，且未约定日期，未写反证条件 · shfe:zn" in text
    assert "- 待跟踪，未写反证条件 · shfe:al" in text
    assert "  - 沪铝，同合约收盘价周变化 +5.0%。交割仓库库存周变化 -10.0%" in text
    assert "- 待跟踪，已 51 天没有新记录 2026-04-01 · shfe:ni" in text
    assert "有新证据" not in text  # a reminder is a price move, not evidence
    tight = reviews.agenda(s, old, notes, NOW, idle_limit=7)["pending"]
    assert [n["id"] for n in tight if n["due"]] == ["moved", "idle", "quiet"]
