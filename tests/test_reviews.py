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
    assert result["counts"]["shfe"] == {"total": 10, "ready": 0}
    assert result["counts"]["shfe_stock"] == {"total": 7, "ready": 1}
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
