"""History survives retired fields, renamed or retired feeds, and a one-time SQLite import."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from finqc.features import pit
from finqc.ingest.china import FEEDS, legacy, storage
from finqc.research import china_baselines as forecasts
from finqc.research import china_macro as cli
from finqc.research import import_china_macro
from finqc.research.import_china_macro import migrate

LOCAL = storage.LOCAL
URL = "https://www.mof.gov.cn/data/"
FEED = "mof_fiscal"
ISSUED = datetime(2026, 1, 10, 9, tzinfo=LOCAL)
CAPTURED = datetime(2026, 12, 15, 11, tzinfo=LOCAL)
LATER = datetime(2026, 12, 20, 12, tzinfo=LOCAL)
PUBLISHED = {"2024-11": "2024-12-14", "2025-11": "2025-12-14", "2026-11": "2026-12-14"}


def release(feed, period, rid, seen, **values):
    return {
        "id": rid,
        "feed": feed,
        "period": period,
        "published": PUBLISHED[period],
        "seen": seen.isoformat(),
        "url": URL,
        "values": values,
    }


def put(root, feed, *rows):
    """Append a vintage at the last row's capture time, keeping earlier periods."""
    snapshot = pit.china_releases(
        [feed], datetime.fromisoformat(rows[-1]["seen"]), root=root
    )
    snapshot = snapshot.get(feed, {})
    for row in rows:
        snapshot[row["period"]] = row
    # Written as the source then defined it, whatever it defines today.
    fields = sorted({k for row in snapshot.values() for k in row["values"]})
    spec = {"freq": "M", "fields": dict.fromkeys(fields)}
    storage.write_vintage(
        root, feed, spec, snapshot, datetime.fromisoformat(rows[-1]["seen"])
    )


def issue(root):
    """One mechanical forecast of fiscal_revenue 2026-11 from basis 2025-11."""
    series = {"fiscal_revenue": {"2024-11": 95.0, "2025-11": 100.0}}
    assert forecasts.record(series, ISSUED, root) == 1
    (row,) = pit.china_forecasts(LATER, root=root, ledger=forecasts.ledger_dir(root))
    assert (row["basis"], row["target"]) == ("2025-11", "2026-11")
    return row


def without(feed, *fields):
    spec = FEEDS[feed]
    return dict(
        spec, fields={k: v for k, v in spec["fields"].items() if k not in fields}
    )


@pytest.fixture
def feeds(monkeypatch):
    """The current source registry, editable without touching the shared one."""
    current = dict(FEEDS)
    monkeypatch.setattr(legacy, "FEEDS", current)
    return current


def test_retired_field_scores_with_first_captured_value(tmp_path, monkeypatch, feeds):
    issue(tmp_path)
    put(tmp_path, FEED, release(FEED, "2026-11", 1, CAPTURED, fiscal_revenue=105.0))
    put(
        tmp_path,
        FEED,
        release(
            FEED, "2026-11", 2, CAPTURED + timedelta(hours=1), fiscal_revenue=115.0
        ),
    )
    before = forecasts.backtest(LATER, tmp_path)
    monkeypatch.setitem(feeds, FEED, without(FEED, "fiscal_revenue"))
    assert "fiscal_revenue" not in feeds[FEED]["fields"]
    (row,) = forecasts.backtest(LATER, tmp_path)
    assert row == before[0]
    assert row["status"] == "scored" and row["actual"] == 105.0
    assert row["error"] == pytest.approx(100 * 100 / 95 - 105)
    # Point in time: nothing captured yet, and the later revision is never the outcome.
    assert (
        forecasts.backtest(CAPTURED - timedelta(seconds=1), tmp_path)[0]["status"]
        == "pending"
    )


def test_renamed_and_retired_feeds_keep_one_history(tmp_path, monkeypatch, feeds):
    issue(tmp_path)
    put(
        tmp_path,
        FEED,
        release(FEED, "2025-11", 1, ISSUED - timedelta(days=20), fiscal_revenue=100.0),
    )
    monkeypatch.setitem(feeds, "mof_budget", FEEDS[FEED])
    monkeypatch.delitem(feeds, FEED)
    monkeypatch.setitem(legacy.RENAMED, FEED, "mof_budget")
    put(
        tmp_path,
        "mof_budget",
        release("mof_budget", "2026-11", 1, CAPTURED, fiscal_revenue=104.0),
    )
    (row,) = forecasts.backtest(LATER, tmp_path)
    assert row["status"] == "scored" and row["actual"] == 104.0
    # The first capture under either name wins.
    put(
        tmp_path,
        FEED,
        release(
            FEED, "2026-11", 2, CAPTURED - timedelta(hours=2), fiscal_revenue=103.0
        ),
    )
    assert forecasts.backtest(LATER, tmp_path)[0]["actual"] == 103.0
    # A retired feed with no registry entry still scores from its own stored history.
    monkeypatch.delitem(legacy.RENAMED, FEED)
    monkeypatch.delitem(feeds, "mof_budget")
    other = tmp_path / "retired"
    issue(other)
    put(other, FEED, release(FEED, "2026-11", 1, CAPTURED, fiscal_revenue=102.0))
    assert FEED not in feeds
    assert forecasts.backtest(LATER, other)[0]["actual"] == 102.0


def test_same_name_in_another_source_is_never_the_outcome(tmp_path, monkeypatch, feeds):
    issue(tmp_path)
    put(
        tmp_path,
        FEED,
        release(FEED, "2025-11", 1, ISSUED - timedelta(days=20), fiscal_revenue=100.0),
    )
    monkeypatch.setitem(feeds, FEED, without(FEED, "fiscal_revenue"))
    monkeypatch.setitem(
        feeds,
        "mof_other",
        dict(FEEDS["mof_debt"], fields={"fiscal_revenue": ("其他", "亿元", "fiscal")}),
    )
    early = CAPTURED - timedelta(hours=3)
    put(
        tmp_path,
        "mof_other",
        release("mof_other", "2026-11", 1, early, fiscal_revenue=999.0),
    )
    (row,) = forecasts.backtest(LATER, tmp_path)
    assert row["status"] == "pending" and "actual" not in row
    put(tmp_path, FEED, release(FEED, "2026-11", 2, CAPTURED, fiscal_revenue=105.0))
    (row,) = forecasts.backtest(LATER, tmp_path)
    assert row["status"] == "scored" and row["actual"] == 105.0
    # Without the basis on record, neither same-named source may claim the forecast.
    bare = tmp_path / "bare"
    issue(bare)
    put(bare, FEED, release(FEED, "2026-11", 1, CAPTURED, fiscal_revenue=105.0))
    put(
        bare,
        "mof_other",
        release("mof_other", "2026-11", 1, early, fiscal_revenue=999.0),
    )
    (row,) = forecasts.backtest(LATER, bare)
    assert row["status"] == "unverifiable" and "actual" not in row


def export(path, releases, forecast_rows=(), cache=None):
    with closing(sqlite3.connect(path)) as con:
        con.executescript("""
        CREATE TABLE releases (id INTEGER,feed TEXT,period TEXT,published TEXT,seen TEXT,url TEXT,payload TEXT);
        CREATE TABLE checks (feed TEXT,period TEXT,checked TEXT,found INTEGER);
        CREATE TABLE failures (feed TEXT,checked TEXT,detail TEXT);
        CREATE TABLE forecasts (metric TEXT,target TEXT,made TEXT,basis TEXT,estimate REAL,method TEXT);
        """)
        for r in releases:
            con.execute(
                "INSERT INTO releases VALUES (?,?,?,?,?,?,?)",
                (
                    r["id"],
                    r["feed"],
                    r["period"],
                    r["published"],
                    r["seen"],
                    r["url"],
                    json.dumps(r["values"]),
                ),
            )
        con.executemany("INSERT INTO forecasts VALUES (?,?,?,?,?,?)", forecast_rows)
        if cache is not None:
            con.execute(
                "CREATE TABLE cache (name TEXT PRIMARY KEY, signature TEXT, body TEXT)"
            )
            con.executemany("INSERT INTO cache(name,body) VALUES (?,?)", cache.items())
        con.commit()


@pytest.fixture
def after(monkeypatch):
    class After(datetime):
        @classmethod
        def now(cls, tz=None):
            return LATER.astimezone(tz)

    monkeypatch.setattr(import_china_macro, "datetime", After)


def legacy_rows():
    return [
        release(
            FEED,
            "2025-11",
            1,
            ISSUED - timedelta(days=20),
            fiscal_revenue=100.0,
            interest=1.0,
        ),
        release("mof_debt", "2025-11", 2, ISSUED - timedelta(days=19), local_debt=50.0),
        release(FEED, "2026-11", 3, CAPTURED, fiscal_revenue=105.0, interest=2.0),
        release(
            FEED,
            "2026-11",
            4,
            CAPTURED + timedelta(hours=1),
            fiscal_revenue=115.0,
            interest=2.0,
        ),
    ]


@pytest.mark.parametrize("remove_feed", [False, True])
def test_original_sqlite_schema_survives_parser_removal(
    tmp_path, monkeypatch, feeds, after, remove_feed
):
    made = ISSUED.isoformat()
    rows = [
        ("fiscal_revenue", "2026-11", made, "2025-11", 106.0, "m"),
        ("local_debt", "2026-11", made, "2025-11", 51.0, "m"),
        ("cpi_yoy", "2026-11", made, "2025-11", 0.5, "m"),
    ]
    db = tmp_path / "export.sqlite3"
    export(db, legacy_rows(), rows)
    digest = hashlib.sha256(db.read_bytes()).digest()
    if remove_feed:
        monkeypatch.delitem(feeds, FEED)
    else:
        monkeypatch.setitem(feeds, FEED, without(FEED, "fiscal_revenue"))
    root = tmp_path / "target"
    result = migrate(db, root)
    assert (
        result["releases"] == 4 and result["forecasts"] == 3 and not result["reported"]
    )
    assert not (storage.folder(root) / "reported.json").exists()
    scores = forecasts.backtest(LATER, root)
    # Original listing: newest issue first, one issue's metrics in ascending order.
    assert [r["metric"] for r in scores] == ["cpi_yoy", "fiscal_revenue", "local_debt"]
    fiscal = scores[1]
    assert fiscal["status"] == "scored" and fiscal["actual"] == 105.0
    assert scores[2]["status"] == "pending"
    with pytest.raises(FileExistsError):
        migrate(db, root)
    assert hashlib.sha256(db.read_bytes()).digest() == digest


@pytest.mark.parametrize(
    "bad",
    [
        {"feed": "mof_unknown"},
        {"values": {"fiscal_revenue": 1.0, "invented": 2.0}},
        {"values": {"local_debt": 1.0}},
    ],
)
def test_import_still_rejects_unknown_sources_and_fields(
    tmp_path, monkeypatch, after, bad
):
    # Adding a field to a modern parser must not loosen the original SQLite contract.
    monkeypatch.setitem(FEEDS[FEED]["fields"], "invented", ("新字段", "亿元", "fiscal"))
    rows = legacy_rows()
    rows[0] = dict(rows[0], **bad)
    db = tmp_path / "export.sqlite3"
    export(db, rows)
    with pytest.raises(ValueError):
        migrate(db, tmp_path / "target")
    assert not storage.folder(tmp_path / "target").exists()


def test_report_baseline_migrates_without_signature_or_text(tmp_path, after):
    db = tmp_path / "export.sqlite3"
    cache = {
        "reported": json.dumps({FEED: 3, "mof_debt": 2, "nbs_month": 0}),
        "signature": "abc",
        "report": "# 正文",
    }
    export(db, legacy_rows(), cache=cache)
    root = tmp_path / "target"
    assert migrate(db, root)["reported"]
    expected = {
        "keys": {FEED: 3, "mof_debt": 2, "nbs_month": 0},
        "latest": {FEED: "2026-11", "mof_debt": "2025-11"},
    }
    saved = json.loads(
        (storage.folder(root) / "reported.json").read_text(encoding="utf-8")
    )
    assert saved == expected
    assert "abc" not in json.dumps(saved) and "正文" not in json.dumps(saved)
    # The baseline id bounds `latest`: the 2026-11 edition (id 3) is not yet in a baseline of 1.
    versions = [
        r
        for feed in (FEED, "mof_debt")
        for r in pit.china_versions(feed, LATER, root=root)
    ]
    export(tmp_path / "early.sqlite3", [], cache={"reported": json.dumps({FEED: 1})})
    assert legacy.read_reported(tmp_path / "early.sqlite3", versions) == {
        "keys": {FEED: 1},
        "latest": {FEED: "2025-11"},
    }
    export(tmp_path / "plain.sqlite3", [])
    assert legacy.read_reported(tmp_path / "plain.sqlite3", versions) is None
    export(tmp_path / "other.sqlite3", [], cache={"signature": "abc"})
    assert legacy.read_reported(tmp_path / "other.sqlite3", versions) is None
    for i, value in enumerate(
        [{FEED: 9}, {"mof_unknown": 1}, {FEED: "3"}, {FEED: True}, [3], {FEED: -1}]
    ):
        path = tmp_path / f"bad{i}.sqlite3"
        export(path, [], cache={"reported": json.dumps(value)})
        with pytest.raises(ValueError):
            legacy.read_reported(path, versions)


def test_invalid_report_baseline_blocks_the_import(tmp_path, after):
    db = tmp_path / "export.sqlite3"
    export(db, legacy_rows(), cache={"reported": json.dumps({FEED: 99})})
    with pytest.raises(ValueError):
        migrate(db, tmp_path / "target")
    assert not storage.folder(tmp_path / "target").exists()


def test_forecasts_of_one_issue_list_in_ascending_metric_order(tmp_path):
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    made = [ISSUED.isoformat(), (ISSUED + timedelta(hours=1)).isoformat()]
    packet = {
        "forecasts": [
            {"metric": m, "made": t, "target": "2026-11"}
            for t in made
            for m in ("local_debt", "fiscal_revenue", "cpi_yoy")
        ]
    }
    (ledger / "20260110-china-macro-090000000000.json").write_text(json.dumps(packet))
    rows = pit.china_forecasts(LATER, root=tmp_path, ledger=ledger)
    assert [(r["made"], r["metric"]) for r in rows] == [
        (t, m) for t in made[::-1] for m in ("cpi_yoy", "fiscal_revenue", "local_debt")
    ]


def test_import_after_empty_report_uses_old_cursor_and_shares_writer_lock(
    tmp_path, after
):
    db = tmp_path / "export.sqlite3"
    export(db, legacy_rows(), cache={"reported": json.dumps({FEED: 1, "mof_debt": 2})})
    root = tmp_path / "data"
    args = cli.parse(["analysis", "--no-forecast", "--data-dir", str(root)])
    assert cli.execute(args, LATER)["observations"] == 0
    with storage.lock(root), pytest.raises(BlockingIOError):
        migrate(db, root)
    assert not storage.folder(root).exists()
    assert migrate(db, root)["reported"]
    preview = cli.parse(["analysis", "--preview", "--data-dir", str(root)])
    body = cli.execute(preview, LATER)["report"]["markdown"]
    assert "新增 1 期，最新到 " in body and "历史补录或修订" not in body
    assert "初次建立" not in body
    assert not (root / "ledger").exists()


def test_source_change_blocks_publication(tmp_path, after, monkeypatch):
    db = tmp_path / "export.sqlite3"
    export(db, legacy_rows())
    root = tmp_path / "target"
    original = import_china_macro.read_reported

    def concurrent_change(path, versions):
        cursor = original(path, versions)
        with closing(sqlite3.connect(path)) as con:
            con.execute("UPDATE releases SET id=10 WHERE id=4")
            con.commit()
        return cursor

    monkeypatch.setattr(import_china_macro, "read_reported", concurrent_change)
    with pytest.raises(ValueError, match="导入过程中发生变化"):
        migrate(db, root)
    assert not storage.folder(root).exists()
