"""Synthetic research packets in a throwaway Git checkout. Never read the real archive."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from finqc.research import archive, tracking
from finqc.research.archive import LOCAL

BASE = datetime.now(LOCAL).replace(microsecond=0) - timedelta(days=60)
AAPL = {
    "id": "us-aapl",
    "name": "Apple",
    "kind": "stock",
    "tags": ["tech"],
    "cadence": "quarterly",
    "symbol": "AAPL",
    "industry": "hardware",
    "related": [],
}
XOM = dict(AAPL, id="us-xom", name="Exxon", symbol="XOM", industry="energy")


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    ignore = Path(".gitignore").read_text()
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    Path(".gitignore").write_text(ignore)
    Path("data").mkdir()
    yield archive.private_dir("research")


def packet(folder: Path, day: int, instruments: dict[str, Any] | None) -> str:
    stamp = BASE + timedelta(days=day)
    snapshot = {} if instruments is None else {"instruments": instruments}
    report = archive.publish(folder, "research", stamp, snapshot, "synthetic")
    os.utime(report.with_name("snapshot.private.json"), (stamp.timestamp(),) * 2)
    return report.parent.name


def write(
    folder: Path, monkeypatch: pytest.MonkeyPatch, day: float, **entry: Any
) -> dict[str, Any]:
    stamp = BASE + timedelta(days=day)
    monkeypatch.setattr(tracking, "_now", lambda: stamp)
    note = tracking.append(folder, entry, write=True)
    path = folder / note["snapshot"] / f"track-{note['id']}.private.json"
    os.utime(path, (stamp.timestamp(),) * 2)
    return note


def at(day: float) -> datetime:
    return BASE + timedelta(days=day)


def test_threads_across_periods_and_cutoffs(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = packet(folder, 0, {"us-aapl": AAPL, "us-xom": XOM})
    review = (at(1).date() + timedelta(days=30)).isoformat()
    a = write(
        folder,
        monkeypatch,
        1,
        snapshot=first,
        instrument_id="us-aapl",
        thesis="Services margin keeps rising",
        forecast="Gross margin above 46% next quarter",
        sources=["10-Q"],
        evidence=["services mix"],
        assumptions=["no tariff shock"],
        counter_evidence=["hardware cycle"],
        next_review=review,
    )
    second = packet(folder, 10, {"us-aapl": AAPL})
    b = write(
        folder,
        monkeypatch,
        11,
        snapshot=second,
        instrument_id="us-aapl",
        follows=a["id"],
        thesis="Margin view confirmed",
        actual="46.5%",
        deviation="mix effect larger than assumed",
        status="confirmed",
    )
    c = write(
        folder,
        monkeypatch,
        12,
        snapshot=second,
        instrument_id="us-aapl",
        thesis="Buyback pace slows",
        next_event="annual meeting",
    )
    # A follow-up may close a thread even when the instrument left the newer universe.
    x = write(
        folder,
        monkeypatch,
        1.5,
        snapshot=first,
        instrument_id="us-xom",
        thesis="Upstream capex peaks",
        next_review=(at(1.5).date() + timedelta(days=5)).isoformat(),
    )
    d = write(
        folder,
        monkeypatch,
        13,
        snapshot=second,
        instrument_id="us-xom",
        follows=x["id"],
        kind="correction",
        thesis="Capex guidance was misread",
    )

    rows = tracking.history(folder, at(20), "us-aapl")
    assert [r["id"] for r in rows] == [c["id"], b["id"], a["id"]]
    assert [r["current"] for r in rows] == [True, True, False]
    assert {r["thread"] for r in rows} == {a["id"], c["id"]}
    assert rows[1]["follows"] == a["id"] and rows[1]["snapshot"] == second
    assert rows[2]["forecast"].startswith("Gross") and rows[2]["counter_evidence"]
    for row in rows:
        assert {
            "instrument_id",
            "created_at",
            "thesis",
            "next_review",
            "next_event",
            "status",
        } <= set(row)
    assert d["symbol"] == "XOM" and d["kind"] == "correction"

    # Real creation time, not the packet date, decides visibility.
    assert [
        r["id"] for r in tracking.history(folder, at(11) - timedelta(seconds=1))
    ] == [x["id"], a["id"]]
    assert tracking.history(folder, at(1) - timedelta(seconds=1)) == []
    assert all(r["current"] for r in tracking.history(folder, at(5), "us-aapl"))

    later = date.fromisoformat(review)
    assert [r["id"] for r in tracking.due(folder, at(5), later)] == [x["id"], a["id"]]
    assert tracking.due(folder, at(5), at(5).date()) == []
    # b closed a's thread; d has neither date nor event; c waits for an event.
    assert [r["id"] for r in tracking.due(folder, at(20), later)] == [c["id"]]


def test_files_are_private_and_never_named_after_instrument(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = packet(folder, 0, {"us-aapl": AAPL})
    monkeypatch.setattr(tracking, "_now", lambda: at(1))
    entry = {
        "snapshot": name,
        "instrument_id": "us-aapl",
        "thesis": "t",
        "symbol": "AAPL",
    }
    preview = tracking.append(folder, entry)
    assert preview["created_at"] == at(1).isoformat()
    assert sorted(p.name for p in (folder / name).iterdir()) == [
        "report.private.md",
        "snapshot.private.json",
    ]
    note = tracking.append(folder, entry, write=True)
    files = [p for p in (folder / name).iterdir() if p.name.startswith("track-")]
    assert [p.name for p in files] == [f"track-{note['id']}.private.json"]
    assert "aapl" not in files[0].name.lower()
    assert files[0].stat().st_mode & 0o777 == 0o600
    assert not list((folder / name).glob(".*"))
    assert "data/private" not in subprocess.check_output(
        ["git", "status", "--porcelain", "-uall"], text=True
    )


@pytest.mark.parametrize(
    "change, message",
    [
        ({"created_at": "2020-01-01T00:00:00+08:00"}, "unsupported"),
        ({"id": "x"}, "unsupported"),
        ({"snapshot": "../household"}, "research packet"),
        ({"instrument_id": "us-msft"}, "instrument of this snapshot"),
        ({"instrument_id": "../x"}, "invalid instrument_id"),
        ({"symbol": "MSFT"}, "symbol does not match"),
        ({"status": "maybe"}, "status"),
        ({"next_review": "2000-01-01"}, "next_review"),
        ({"thesis": None}, "thesis"),
        ({"evidence": "not a list"}, "evidence"),
        ({"kind": "correction"}, "new question"),
        ({"follows": "19990101T000000-deadbeef"}, "follows"),
    ],
)
def test_append_rejects_bad_input(
    folder: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any], message: str
) -> None:
    name = packet(folder, 0, {"us-aapl": AAPL})
    monkeypatch.setattr(tracking, "_now", lambda: at(1))
    entry = {"snapshot": name, "instrument_id": "us-aapl", "thesis": "t", **change}
    with pytest.raises(ValueError, match=message):
        tracking.append(folder, entry, write=True)
    assert not list((folder / name).glob("*track-*"))


def test_cross_period_and_thread_guards(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = packet(folder, 0, {"us-aapl": AAPL, "us-xom": XOM})
    a = write(folder, monkeypatch, 1, snapshot=old, instrument_id="us-aapl", thesis="a")
    x = write(
        folder, monkeypatch, 1.1, snapshot=old, instrument_id="us-xom", thesis="x"
    )
    new = packet(folder, 5, {"us-aapl": dict(AAPL, symbol="AAPL.NEW"), "us-xom": XOM})
    monkeypatch.setattr(tracking, "_now", lambda: at(6))
    with pytest.raises(ValueError, match="current research packet"):
        tracking.append(
            folder, {"snapshot": old, "instrument_id": "us-xom", "thesis": "late"}
        )
    with pytest.raises(ValueError, match="this instrument"):
        tracking.append(
            folder,
            {
                "snapshot": new,
                "instrument_id": "us-aapl",
                "follows": x["id"],
                "thesis": "t",
            },
        )
    with pytest.raises(ValueError, match="identity changed"):
        tracking.append(
            folder,
            {
                "snapshot": new,
                "instrument_id": "us-aapl",
                "follows": a["id"],
                "thesis": "t",
            },
        )
    b = write(
        folder,
        monkeypatch,
        6,
        snapshot=new,
        instrument_id="us-xom",
        follows=x["id"],
        thesis="b",
    )
    monkeypatch.setattr(tracking, "_now", lambda: at(7))
    with pytest.raises(ValueError, match="latest record"):
        tracking.append(
            folder,
            {
                "snapshot": new,
                "instrument_id": "us-xom",
                "follows": x["id"],
                "thesis": "fork",
            },
        )
    assert b["thread"] == x["id"]
    # A packet without instruments still reads, but takes no new questions.
    bare = packet(folder, 8, None)
    monkeypatch.setattr(tracking, "_now", lambda: at(9))
    assert len(tracking.history(folder, at(9))) == 3
    with pytest.raises(ValueError, match="instrument of this snapshot"):
        tracking.append(
            folder, {"snapshot": bare, "instrument_id": "us-xom", "thesis": "t"}
        )


def test_links_misfiled_records_and_foreign_folders(
    folder: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    first = packet(folder, 0, {"us-aapl": AAPL})
    note = write(
        folder, monkeypatch, 1, snapshot=first, instrument_id="us-aapl", thesis="a"
    )
    second = packet(folder, 2, {"us-aapl": AAPL})
    source = folder / first / f"track-{note['id']}.private.json"
    copy = folder / second / source.name
    shutil.copy2(source, copy)
    with pytest.raises(ValueError, match="misfiled"):
        tracking.history(folder, at(3))
    copy.unlink()
    copy.symlink_to(source)
    with pytest.raises(PermissionError):
        tracking.history(folder, at(3))
    copy.unlink()
    assert len(tracking.history(folder, at(3))) == 1
    other = archive.private_dir("household")
    with pytest.raises(PermissionError):
        tracking.append(
            other, {"snapshot": second, "instrument_id": "us-aapl", "thesis": "t"}
        )
    link = tmp_path / "linked"
    link.symlink_to(folder)
    with pytest.raises(PermissionError):
        tracking.append(
            link, {"snapshot": second, "instrument_id": "us-aapl", "thesis": "t"}
        )


def test_cli_reads_by_default_and_hides_input_in_errors(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    name = packet(folder, 0, {"us-aapl": AAPL})
    monkeypatch.setattr(tracking, "_now", lambda: at(1))
    entry = {
        "snapshot": name,
        "instrument_id": "us-aapl",
        "thesis": "t",
        "next_event": "earnings",
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(entry)))
    assert tracking.main(["append"]) == 0
    assert json.loads(capsys.readouterr().out)["thesis"] == "t"
    assert not list((folder / name).glob("track-*"))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(entry)))
    assert tracking.main(["append", "--write"]) == 0
    capsys.readouterr()
    real = (folder / name).glob("track-*")
    for path in real:
        os.utime(path, (at(1).timestamp(),) * 2)
    assert (
        tracking.main(
            ["history", "--instrument", "us-aapl", "--as-of", at(2).isoformat()]
        )
        == 0
    )
    assert len(json.loads(capsys.readouterr().out)) == 1
    assert tracking.main(["due", "--as-of", at(2).isoformat()]) == 0
    assert json.loads(capsys.readouterr().out)[0]["next_event"] == "earnings"
    secret = dict(entry, instrument_id="acct-123456", symbol="SECRET")
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(secret)))
    assert tracking.main(["append"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error:") and "123456" not in err and "SECRET" not in err
    monkeypatch.setattr("sys.stdin", io.StringIO("{not json SECRET"))
    assert tracking.main(["append"]) == 2
    assert capsys.readouterr().err == "error: invalid JSON\n"


def test_reject_reused_ticker_even_when_symbol_matches(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def issue(offset: int, source: str) -> str:
        data = {
            "instruments": {"us-aapl": AAPL},
            "prices": {"AAPL": {"source_id": source}},
        }
        report = archive.publish(folder, "research", at(offset), data, "synthetic")
        os.utime(
            report.with_name("snapshot.private.json"), (at(offset).timestamp(),) * 2
        )
        return report.parent.name

    first = issue(0, "vendor-1")
    note = write(
        folder, monkeypatch, 1, snapshot=first, instrument_id="us-aapl", thesis="one"
    )
    second = issue(2, "vendor-2")
    monkeypatch.setattr(tracking, "_now", lambda: at(3))
    with pytest.raises(ValueError, match="security identity changed"):
        tracking.append(
            folder,
            {
                "snapshot": second,
                "instrument_id": "us-aapl",
                "thesis": "two",
                "follows": note["id"],
            },
            write=True,
        )


def test_retired_security_can_only_continue_earlier_questions(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = packet(folder, 0, {"us-aapl": AAPL})
    issued = write(
        folder,
        monkeypatch,
        1,
        snapshot=original,
        instrument_id="us-aapl",
        thesis="test",
    )
    retired = packet(folder, 2, {"us-aapl": dict(AAPL, retired=True)})
    entry = {"instrument_id": "us-aapl", "snapshot": retired, "thesis": "delisted"}
    monkeypatch.setattr(tracking, "_now", lambda: at(3))
    with pytest.raises(ValueError, match="new question"):
        tracking.append(folder, entry, write=True)
    closed = tracking.append(
        folder, dict(entry, follows=issued["id"], status="closed"), write=True
    )
    assert closed["thread"] == issued["thread"]


def test_undated_questions_come_due_when_idle(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = packet(folder, 0, {"us-aapl": AAPL, "us-xom": XOM})
    entry = {"snapshot": name, "instrument_id": "us-aapl"}
    a = write(folder, monkeypatch, 1, thesis="undated", **entry)
    event = write(folder, monkeypatch, 2, thesis="x", next_event="meeting", **entry)
    dated = write(
        folder,
        monkeypatch,
        3,
        thesis="dated",
        next_review=(at(3).date() + timedelta(days=50)).isoformat(),
        counter_evidence=["margin below 40%"],
        **entry,
    )

    def due(day: float, **kw: Any) -> list[tuple[str, bool, int]]:
        rows = tracking.due(folder, at(day), **kw)
        return [(r["id"], r["due"], r["idle_days"]) for r in rows]

    assert due(28) == [(event["id"], False, 26)]  # 27 days for the first question
    assert due(29) == [(a["id"], True, 28), (event["id"], False, 27)]
    assert due(30) == [(a["id"], True, 29), (event["id"], True, 28)]
    # A date the author set stands, however long the question has been left alone.
    assert dated["id"] not in {row[0] for row in due(52)}
    assert due(53)[0] == (dated["id"], True, 50)
    assert due(8, limit=7) == [(a["id"], True, 7), (event["id"], False, 6)]
    # A follow-up starts the count again.
    write(folder, monkeypatch, 29.5, follows=a["id"], thesis="checked", **entry)
    assert due(30) == [(event["id"], True, 28)]


def test_due_uses_the_idle_limit_known_at_the_cutoff(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    name = packet(folder, 0, {"us-aapl": AAPL})
    note = write(folder, monkeypatch, 1, thesis="x", snapshot=name, instrument_id="us-aapl")
    universe = folder / tracking.UNIVERSE

    def configure(days: Any, written: datetime | None = None) -> None:
        config = {"as_of": "2020-01-01"} | ({"idle_days": days} if days is not None else {})
        universe.write_text(json.dumps(config))
        if written:
            os.utime(universe, (written.timestamp(),) * 2)

    def due(*args: str) -> tuple[bool, str]:
        assert tracking.main(["due", *args]) == 0
        out, err = capsys.readouterr()
        return [r["id"] for r in json.loads(out)] == [note["id"]], err

    monkeypatch.setattr(tracking, "_now", lambda: datetime.now(LOCAL))
    past = ["--as-of", at(20).isoformat()]  # idle for 19 days
    assert due(*past) == (False, "")  # no local file, so the rule itself
    # Written after the cutoff, a setting says nothing about that day.
    for days in (28, 7):
        configure(days)
        listed, note_on_limit = due(*past)
        assert not listed and "28 days" in note_on_limit
    # Without a cutoff it counts, like in the weekly brief.
    assert due() == (True, "")
    configure(90)
    assert due() == (False, "")
    # The packet of the time recorded its limit.
    stamp = at(15)
    snapshot = {"instruments": {"us-aapl": AAPL}, "tracking": {"idle_limit": 14}}
    report = archive.publish(folder, "research", stamp, snapshot, "synthetic")
    os.utime(report.with_name("snapshot.private.json"), (stamp.timestamp(),) * 2)
    assert due(*past) == (True, "")
    # The file itself is better evidence, if it already stood then.
    configure(10, at(18))
    assert due(*past) == (True, "")
    configure(25, at(18))
    assert due(*past) == (False, "")
    # `--on` moves the planned day only.
    assert due(*past, "--on", at(27).date().isoformat()) == (True, "")
    for bad in (0, -1, 2.5, "28", True):
        configure(bad, at(18))
        for command in (["due"], ["due", *past]):
            assert tracking.main(command) == 2
            assert "idle_days" in capsys.readouterr().err


def test_a_thread_needs_one_way_to_be_wrong(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = packet(folder, 0, {"us-aapl": AAPL})
    entry = {"snapshot": name, "instrument_id": "us-aapl", "next_event": "report"}
    a = write(folder, monkeypatch, 1, thesis="a", counter_evidence=["x falls"], **entry)
    b = write(folder, monkeypatch, 1.1, thesis="b", **entry)
    # Stated once, it holds for the later records of the thread.
    a2 = write(folder, monkeypatch, 2, thesis="a2", follows=a["id"], **entry)
    rows = {r["id"]: r["untestable"] for r in tracking.due(folder, at(3))}
    assert rows == {a2["id"]: False, b["id"]: True}


def test_history_finds_threads_watching_a_subject(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = packet(folder, 0, {"us-aapl": AAPL, "us-xom": XOM})
    entry = {"snapshot": name, "instrument_id": "us-aapl"}
    a = write(folder, monkeypatch, 1, thesis="oil", watch=["us-xom"], **entry)
    write(folder, monkeypatch, 1.1, thesis="other", **entry)
    own = write(folder, monkeypatch, 1.2, snapshot=name, instrument_id="us-xom", thesis="x")
    # The later record watches something else, yet the search still shows where it went.
    b = write(folder, monkeypatch, 2, thesis="b", follows=a["id"], watch=[], **entry)
    rows = tracking.history(folder, at(3), "us-xom")
    assert [r["id"] for r in rows] == [b["id"], own["id"], a["id"]]
    assert [r["current"] for r in rows] == [True, True, False]
    assert len(tracking.history(folder, at(3), "us-aapl")) == 3
    assert not tracking.history(folder, at(3), "us-msft")
