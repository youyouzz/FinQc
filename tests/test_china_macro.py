"""Offline integration and regression checks for public bulletins, migration and forecasts."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
import zlib
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from finqc.ai.briefs import long_term
from finqc.ai.briefs.long_term import china_tables
from finqc.features import china_macro as panel
from finqc.features import pit
from finqc.ingest.china import FEEDS, comparison, safe, storage, web
from finqc.models.cohort_factors import VINTAGE
from finqc.research import china_baselines as forecasts
from finqc.research import china_macro as cli
from finqc.research import china_report
from finqc.research.import_china_macro import migrate

NOW = datetime(2026, 12, 23, 12, tzinfo=storage.LOCAL)
FEED = "mof_fiscal"
URL = "https://www.mof.gov.cn/data/"
SPEC = {
    "freq": "M",
    "history": 2,
    "fields": {"fiscal_revenue": ("收入", "亿元", "fiscal")},
}


def release(period, value):
    published = {
        "2026-10": "2026-11-12",
        "2026-11": "2026-12-14",
        "2027-11": "2027-12-14",
    }[period]
    return {
        "period": period,
        "published": published,
        "url": URL,
        "values": {"fiscal_revenue": value},
    }


def put(root, rec, when=NOW, feed=FEED):
    rows = pit.china_releases([feed], when, root=root).get(feed, {})
    new_id = 1 + max((r["id"] for r in rows.values()), default=0)
    rows[rec["period"]] = dict(rec, feed=feed, id=new_id, seen=when.isoformat())
    return storage.write_vintage(root, feed, FEEDS[feed], rows, when)


def run(root, *args, now=NOW):
    return cli.execute(cli.parse([*args, "--data-dir", str(root)]), now)


def fetch(root, reader, now=NOW, **kw):
    with storage.lock(root):
        return cli.refresh(root, {FEED: dict(SPEC, fetch=reader)}, now, **kw)


def tree(root):
    return {
        str(p.relative_to(root)): (
            p.stat().st_mtime_ns,
            hashlib.sha256(p.read_bytes()).digest(),
        )
        for p in root.rglob("*")
        if p.is_file()
    }


def test_gap_repair_revision_and_exact_time(tmp_path):
    reader = Mock(return_value=[release("2026-11", 6), release("2026-10", 1)])
    done = NOW + timedelta(microseconds=55)
    assert fetch(tmp_path, reader, clock=lambda: done)["new"] == 2
    assert not pit.china_releases([FEED], NOW, root=tmp_path)
    assert fetch(tmp_path, reader, done)["checked"] == []
    reader.assert_called_once()
    later = done + timedelta(microseconds=1)
    reader.return_value = [release("2026-11", 7), release("2026-10", 1)]
    assert fetch(tmp_path, reader, later, force=True)["revised"] == 1
    assert fetch(tmp_path, reader, later, force=True)["revised"] == 0
    before = pit.china_releases([FEED], done.astimezone(UTC), root=tmp_path)[FEED]
    after = pit.china_releases([FEED], later, root=tmp_path)[FEED]
    assert before["2026-11"]["values"]["fiscal_revenue"] == 6
    assert after["2026-11"]["values"]["fiscal_revenue"] == 7
    assert before["2026-10"] == after["2026-10"]
    assert len(list(pit.china_versions(FEED, later, root=tmp_path))) == 3
    with pytest.raises(ValueError):
        pit.china_releases([FEED], NOW.replace(tzinfo=None), root=tmp_path)
    state = storage.check_state(tmp_path)["checks"][FEED]
    del after["2026-10"]
    assert list(storage.due_ranges(state, SPEC, after, later)[0]) == ["2026-10"]


def test_new_field_at_a_known_period_is_filled_not_revised(tmp_path):
    first = [release("2026-11", 6), release("2026-10", 1)]
    assert fetch(tmp_path, Mock(return_value=first))["new"] == 2
    assert run(tmp_path, "analysis", "--no-forecast")["report"]["recalculated"]
    full = dict(SPEC, fields={**SPEC["fields"], "interest": ("利息", "亿元", "fiscal")})
    later = NOW + timedelta(hours=1)

    def update(revenue, when):
        second = [release("2026-11", revenue), release("2026-10", 1)]
        for rec in second:
            rec["values"]["interest"] = 2
        spec = dict(full, fetch=Mock(return_value=second))
        with storage.lock(tmp_path):
            return cli.refresh(tmp_path, {FEED: spec}, when, force=True)

    result = update(6, later)
    assert (result["new"], result["filled"], result["revised"]) == (0, 2, 0)
    assert result["revisions"] == []
    # The figure is only visible from the moment it was read, and the old edition is kept.
    before = pit.china_releases([FEED], NOW, root=tmp_path)[FEED]["2026-11"]
    after = pit.china_releases([FEED], later, root=tmp_path)[FEED]["2026-11"]
    assert before["values"] == {"fiscal_revenue": 6}
    assert after["values"] == {"fiscal_revenue": 6, "interest": 2}
    assert before["seen"] < after["seen"] and before["id"] < after["id"]
    report = run(tmp_path, "analysis", "--preview", now=later)["report"]["markdown"]
    assert (
        "旧期补读新字段，旧值未变：财政与税收 2 期。" in report
        and "历史补录或修订" not in report
    )
    # A changed old figure is still a revision, now that both columns are known.
    latest = later + timedelta(hours=1)
    result = update(7, latest)
    assert (result["new"], result["filled"], result["revised"]) == (0, 0, 1)
    assert result["revisions"] == [f"{FEED} 2026-11 fiscal_revenue 6.0 → 7"]
    report = run(tmp_path, "analysis", "--preview", now=latest)["report"]["markdown"]
    assert (
        "历史补录或修订：财政与税收 1 期。旧期补读新字段，旧值未变：财政与税收 1 期。"
        in report
    )


@pytest.mark.parametrize(
    ("editions", "revised", "filled"),
    [
        # Changed and changed back: the figure is the reported one, but it was revised twice.
        ([{"cpi_yoy": 0.5}, {"cpi_yoy": 0.6}], 1, 0),
        # First read, then corrected.
        (
            [
                {"cpi_yoy": 0.6, "ppi_mining_yoy": 0.8},
                {"cpi_yoy": 0.6, "ppi_mining_yoy": 0.9},
            ],
            1,
            0,
        ),
        # One edition that both gains a field and changes an old figure.
        ([{"cpi_yoy": 0.5, "ppi_mining_yoy": 0.8}], 1, 0),
        # Two rounds of new fields.
        (
            [
                {"cpi_yoy": 0.6, "ppi_mining_yoy": 0.8},
                {"cpi_yoy": 0.6, "ppi_mining_yoy": 0.8, "ppirm_yoy": 8.4},
            ],
            0,
            1,
        ),
    ],
)
def test_report_counts_every_edition_since_the_last_one(
    tmp_path, editions, revised, filled
):
    def store(values, when):
        rec = {"period": "2026-11", "published": "2026-12-15", "values": values}
        rec["url"] = "https://www.stats.gov.cn/x.html"
        spec = dict(FEEDS["nbs_month"], fetch=Mock(return_value=[rec]))
        with storage.lock(tmp_path):
            assert not cli.refresh(tmp_path, {"nbs_month": spec}, when, force=True)[
                "errors"
            ]

    store({"cpi_yoy": 0.6}, NOW)
    run(tmp_path, "analysis", "--no-forecast")
    for i, values in enumerate(editions, 1):
        store(values, NOW + timedelta(hours=i))
    later = NOW + timedelta(hours=9)
    text = run(tmp_path, "analysis", "--preview", now=later)["report"]["markdown"]
    name = china_report.TITLES["nbs_month"]
    assert (f"历史补录或修订：{name} 1 期。" in text) == bool(revised)
    assert (f"旧期补读新字段，旧值未变：{name} 1 期。" in text) == bool(filled)


#: A column, and what stands in it instead: of another type, empty, or no date.
WRONG = {
    f"{column} {value}": (column, value)
    for column, values in {
        "date": (None, 20261130, "2026-11-30"),
        "id": (None, "1", 1.0),
        "period": (None, 202611),
        "url": (None, 7),
        "published": (None, 20261215, date(2026, 12, 15), "2026-15-40"),
        "seen": (None, 1.0, NOW, "no date"),
        "unread": (7,),
        "printed": ("cpi_yoy", "cpi_yoy=x"),
    }.items()
    for value in values
}


def _damage(path, how):
    """An older vintage cut short, without a column, or with a cell that cannot be used."""
    if how == "cut":
        path.write_bytes(b"cut")
        return
    table = pq.read_table(path)
    if how in WRONG:
        column, value = WRONG[how]
        table = table.drop([column]) if column in table.column_names else table
        table = table.append_column(column, pa.array([value] * len(table)))
    else:
        table = table.drop([how])
    pq.write_table(table, path)


@pytest.mark.parametrize(
    "how", ["cut", "id", "date", "period", "seen", "published", "url", *WRONG]
)
@pytest.mark.parametrize("scope", [(), ("--module", "prices")])
def test_an_unreadable_older_version_does_not_stop_the_report(tmp_path, capsys, scope, how):
    spec, seen = FEEDS["nbs_month"], NOW - timedelta(hours=2)
    row = {"period": "2026-11", "published": "2026-12-15", "url": "https://www.stats.gov.cn/x"}

    def store(i, values):
        when = seen + timedelta(minutes=i)
        full = row | {"id": i, "feed": "nbs_month", "seen": when.isoformat(), "values": values}
        return storage.write_vintage(tmp_path, "nbs_month", spec, {"2026-11": full}, when)

    older = store(1, {"cpi_yoy": 0.6})
    run(tmp_path, "analysis", "--no-forecast", *scope)
    # A forecast on record reads the older versions as well, for the first figure stored.
    made = {"metric": "cpi_yoy", "made": NOW.isoformat(), "target": "2027-11", "basis": "2026-11"}
    storage.write_json(
        tmp_path / "macro/cn_official/imported_forecasts.json",
        {"forecasts": [made | {"estimate": 0.6, "method": "m", "model": "v"}]},
    )
    store(2, {"cpi_yoy": 0.6, "ppirm_yoy": 8.4})
    _damage(older, how)
    preview = run(tmp_path, "analysis", "--preview", *scope)["report"]["markdown"]
    result = run(tmp_path, "analysis", "--no-forecast", *scope)
    text = Path(result["report"]["path"]).read_text(encoding="utf-8")
    name = china_report.TITLES["nbs_month"]
    for shown in (preview, text):
        assert "居民消费价格当月同比有历史版本读不出，这次没有复核。" in shown
        assert (f"{name}有历史版本读不出，这次分不清补录和修订" in shown) == (not scope)
        assert (f"历史补录或修订：{name} 1 期" in shown) == (not scope)
    assert ("不再区分 nbs_month 的补录和修订" in capsys.readouterr().err) == (not scope)
    assert run(tmp_path, "backtest")["forecasts"][0]["status"] == "unreadable"
    manifests = tmp_path.glob("reports/china_macro/*/*.json")
    events = [json.loads(p.read_text(encoding="utf-8"))["events"] for p in manifests]
    assert sorted(e["edition"] for (e,) in events) == [1, 2]


@pytest.mark.parametrize("how", ["cut", "seen", *WRONG])
def test_an_unreadable_current_version_is_an_error(tmp_path, how):
    seen = NOW - timedelta(hours=2)
    row = {"period": "2026-11", "published": "2026-12-15", "url": "https://www.stats.gov.cn/x"}
    full = row | {"id": 1, "feed": "nbs_month", "seen": seen.isoformat(), "values": {"cpi_yoy": 1.0}}
    path = storage.write_vintage(tmp_path, "nbs_month", FEEDS["nbs_month"], {"2026-11": full}, seen)
    _damage(path, how)
    with pytest.raises(FileNotFoundError, match="unreadable"):
        pit.china_releases(["nbs_month"], NOW, root=tmp_path)


def test_back_to_extends_a_forced_window_once(tmp_path, monkeypatch):
    january = datetime(2027, 1, 1, 12, tzinfo=storage.LOCAL)
    month, quarter = FEEDS["nbs_month"], FEEDS["nbs_quarter"]

    def window(spec, *back_to):
        spec = dict(spec, back_to=date(*back_to, 1)) if back_to else spec
        return [label for label, _ in storage.periods(spec, january)]

    usual = window(month)
    assert usual[0] == "2025-10"
    assert window(month, 2025, 9) == ["2025-09", *usual]
    assert window(month, 2026, 11) == usual  # never shorter
    assert window(quarter)[0] == "2024-Q4" and window(quarter, 2024, 8)[0] == "2024-Q3"

    seen = Mock(return_value={"errors": {}})
    monkeypatch.setattr(cli, "refresh", seen)
    args = ("update", "--module", "employment,forex", "--force")
    run(tmp_path, *args, "--back-to", "2025-09", now=january)
    feeds = seen.call_args.args[1]
    assert feeds["nbs_month"]["back_to"] == feeds["nbs_quarter"]["back_to"]
    assert "back_to" not in feeds["safe_fx"] and "back_to" not in month
    run(tmp_path, *args, now=january)
    assert seen.call_args.args[1]["nbs_month"] is month
    for bad in ("2023-12", "2027-02"):
        with pytest.raises(ValueError, match="back-to"):
            run(tmp_path, *args, "--back-to", bad, now=january)
    with pytest.raises(SystemExit):
        cli.parse(["update", "--back-to", "2025-09"])


def test_partial_failure_cooldown_and_retry_only_missing(tmp_path):
    def fail(*_args):
        yield release("2026-11", 3)
        raise ValueError("bad older page")

    result = fetch(tmp_path, fail)
    assert result["new"] == 1 and FEED in result["errors"]
    reader = Mock(return_value=[release("2026-10", 4)])
    assert fetch(tmp_path, reader)["checked"] == []
    assert not fetch(tmp_path, reader, NOW + timedelta(seconds=1), retry=True)["errors"]
    assert reader.call_args.args[1:3] == (date(2026, 10, 31),) * 2
    assert len(pit.china_releases([FEED], NOW, root=tmp_path)[FEED]) == 1
    assert not storage.check_state(tmp_path)["failures"]


def test_a_period_marked_unread_later_is_not_a_revision(tmp_path):
    both = [release("2026-11", 6), release("2026-10", 1)]
    full = dict(SPEC, fields={**SPEC["fields"], "interest": ("利息", "亿元", "fiscal")})

    def update(records, when):
        spec = dict(full, fetch=Mock(return_value=records))
        with storage.lock(tmp_path):
            return cli.refresh(tmp_path, {FEED: spec}, when, force=True)

    update(both, NOW)
    run(tmp_path, "analysis", "--no-forecast")
    later = NOW + timedelta(hours=1)
    result = update([dict(both[0], unread=["interest"]), both[1]], later)
    assert (result["new"], result["filled"], result["revised"]) == (0, 0, 0)
    after = pit.china_releases([FEED], later, root=tmp_path)[FEED]
    assert after["2026-11"]["unread"] == ["interest"] and "unread" not in after["2026-10"]
    report = run(tmp_path, "analysis", "--preview", now=later)["report"]["markdown"]
    assert "旧值未变：财政与税收 1 期。" in report and "修订：" not in report
    # Its field retired since: the note is told by the id, and the group is still updated.
    assert storage.untaken(SPEC, after) == [f"interest 2026-11：{comparison.UNREAD_ITEM}"]
    known = pit.china_releases([FEED], later, root=tmp_path)
    spec, state = dict(SPEC, fetch=Mock(return_value=[release("2026-10", 2)])), {}
    last = later + timedelta(hours=1)
    result = storage.update(tmp_path, {FEED: spec}, known, state, last, Mock(requests=0), force=True)
    assert result["revised"] == 1
    assert pit.china_releases([FEED], last, root=tmp_path)[FEED]["2026-11"]["unread"] == ["interest"]


def test_retry_says_that_it_does_not_resume_a_forced_check(tmp_path):
    both = [release("2026-11", 3), release("2026-10", 1)]
    assert not fetch(tmp_path, Mock(return_value=both))["errors"]

    def fail(*_args):
        yield release("2026-11", 3)
        raise ValueError("bad older page")

    later = NOW + timedelta(minutes=5)
    assert fetch(tmp_path, fail, later, force=True)["errors"]
    reader = Mock(return_value=both)
    result = fetch(tmp_path, reader, later, retry=True)
    reader.assert_not_called()
    message = result["errors"][FEED]
    assert "bad older page" in message and "这次没有发请求" in message
    assert "重跑原来带 --force 的命令" in message and result["skipped"] == [FEED]
    # The stored cause stays as it was, and the forced check clears it.
    assert storage.check_state(tmp_path)["failures"][FEED]["detail"] == "ValueError bad older page"
    assert not fetch(tmp_path, reader, later, force=True)["errors"]
    assert not storage.check_state(tmp_path)["failures"]


def test_the_command_line_says_what_a_retry_did(tmp_path, monkeypatch, capsys):
    both = [release("2026-11", 3), release("2026-10", 1)]
    spec = dict(SPEC, fetch=Mock(return_value=both))
    clock = [NOW]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0].astimezone(tz)

    monkeypatch.setattr(cli, "datetime", Clock)
    monkeypatch.setattr(cli, "select", lambda module: {FEED: spec})

    def main(*flags):
        clock[0] += timedelta(minutes=5)
        code = cli.main(["update", "--module", "fiscal", "--data-dir", str(tmp_path), *flags])
        result = json.loads(capsys.readouterr().out)
        return code, result["errors"], result["coverage"][FEED]["error"]

    assert main() == (0, {}, None)
    spec["fetch"] = Mock(side_effect=ValueError("bad older page"))
    cause = "ValueError bad older page"
    assert main("--force") == (1, {FEED: cause}, cause)
    # Nothing is due, so the retry asks for nothing, and says so. The cause stays on record.
    spec["fetch"] = Mock(return_value=both)
    code, errors, recorded = main("--retry")
    spec["fetch"].assert_not_called()
    assert code == 1 and errors.keys() == {FEED} and recorded == cause
    assert errors[FEED].startswith(cause) and "这次没有发请求" in errors[FEED]
    assert "重跑原来带 --force 的命令" in errors[FEED]
    # Without --retry the pause of an hour holds, with the plain cause.
    assert main() == (1, {FEED: cause}, cause)
    assert main("--force") == (0, {}, None)


@pytest.mark.parametrize("cut", [EOFError, zlib.error])
def test_a_page_cut_in_transit_costs_only_its_own_group(tmp_path, cut):
    def broken(*_args):
        raise cut("compressed page ended early")

    def healthy(*_args):
        yield release("2026-11", 7)

    feeds = {
        "nbs_month": dict(FEEDS["nbs_month"], history=1, fetch=broken),
        FEED: dict(SPEC, history=1, fetch=healthy),
    }
    result = storage.update(tmp_path, feeds, {}, {}, NOW, Mock())
    assert result["checked"] == ["nbs_month", FEED] and result["new"] == 1
    assert "compressed page ended early" in result["errors"].pop("nbs_month")
    assert not result["errors"]
    assert list(pit.china_releases([FEED], NOW, root=tmp_path)[FEED]) == ["2026-11"]


@pytest.mark.parametrize("bad", [float("inf"), float("nan"), True, None, "133"])
def test_invalid_response_never_overwrites_a_release(tmp_path, bad):
    put(tmp_path, release("2026-11", 6))
    result = fetch(
        tmp_path,
        Mock(return_value=[release("2026-10", 1), release("2026-11", bad)]),
        NOW + timedelta(hours=1),
        force=True,
    )
    assert FEED in result["errors"]
    assert result["new"] == result["revised"] == 0
    assert list(
        pit.china_releases([FEED], NOW + timedelta(days=1), root=tmp_path)[FEED]
    ) == ["2026-11"]


def test_gaps_are_calendar_aware_and_survey_year_retained():
    spec = safe.FEEDS["safe_fx"]
    candidates = dict(storage.periods(spec, NOW))
    assert "2026-12-19" not in candidates
    assert "2026-12-23" not in dict(storage.periods(spec, NOW.replace(hour=8)))
    gap = "2026-12-16"
    known = {
        p: {"values": {"usd_cny": 7, "hkd_cny": 0.9}} for p in candidates if p != gap
    }
    checks = {p: {"checked": NOW.isoformat(), "found": p in known} for p in candidates}
    assert not storage.due_ranges(checks, spec, known, NOW)
    due = storage.due_ranges(checks, spec, known, NOW + timedelta(days=15))
    assert gap in {p for g in due for p in g}
    assert "2026-12-15" not in {p for g in due for p in g}
    annual = dict(storage.periods(FEEDS["nbs_year"], datetime(2033, 12, 1)))
    assert list(annual) == [str(y) for y in range(2025, 2033)]
    spec = dict(SPEC, history=12)
    known = {
        p: {"values": {"fiscal_revenue": 1}} for p, _ in storage.periods(spec, NOW)
    }
    checks = {
        p: {"checked": (NOW - timedelta(days=45)).isoformat(), "found": True}
        for p in known
    }
    assert list(storage.due_ranges(checks, spec, known, NOW)[0]) == [
        "2026-09",
        "2026-10",
        "2026-11",
    ]


def test_baselines_are_append_only_use_first_value_and_never_retrofit(tmp_path):
    for hour, value in [(10, 100), (12, 103)]:
        series = {"fiscal_revenue": {"2025-11": 100, "2026-11": value}}
        made = NOW.replace(hour=hour)
        assert forecasts.record(series, made, tmp_path) == 1
        assert forecasts.record(series, made, tmp_path) == 0
    assert not forecasts.backtest(NOW - timedelta(days=1), tmp_path)
    assert len(forecasts.backtest(NOW.replace(hour=11), tmp_path)) == 1
    assert len(forecasts.backtest(NOW, tmp_path)) == 2
    later = NOW.replace(year=2027)
    put(tmp_path, release("2027-11", 105), later)
    put(tmp_path, release("2027-11", 115), later + timedelta(seconds=1))
    assert all(
        r["status"] == "pending"
        for r in forecasts.backtest(later - timedelta(seconds=1), tmp_path)
    )
    score = forecasts.backtest(later + timedelta(hours=1), tmp_path)[0]
    assert score["actual"] == 105 and score["estimate"] == pytest.approx(106.09)
    assert score["error"] == pytest.approx(1.09)
    assert len(list((tmp_path / "ledger/forecasts").glob("*.json"))) == 2


def test_read_only_offline_and_report_paths(tmp_path, monkeypatch):
    def denied(*_args, **_kwargs):
        pytest.fail("unexpected network")

    monkeypatch.setattr(web, "Client", denied)
    root = tmp_path / "absent"
    for action in (
        ["status"],
        ["analysis", "--preview"],
        ["backtest"],
        ["fx", "--entry", "7", "--exit", "6.9"],
    ):
        run(root, *action)
    assert not root.exists()
    with pytest.raises(ValueError, match="未来"):
        run(root, "run", "--as-of", "2026-12-24")
    assert not root.exists()
    put(root, release("2026-11", 7))
    report = run(root, "run", "--offline")["report"]
    assert not report["reused"]
    original = Path(report["path"]).read_bytes()
    assert run(root, "analysis")["report"]["reused"]
    before = tree(root)
    assert run(root, "analysis", "--preview")["report"]["markdown"]
    assert tree(root) == before
    assert run(root, "run", "--as-of", "2026-12-22")["observations"] == 0
    assert run(root, "analysis", "--module", "tax")["report"]["path"] != report["path"]
    assert Path(report["path"]).read_bytes() == original
    assert len(list((Path(report["path"]).parent / "reports").glob("*.md"))) == 1
    assert not (root / "ledger").exists()
    with storage.lock(root), pytest.raises(BlockingIOError):
        run(root, "analysis")


def test_population_cache_never_leaks_future_parameters(tmp_path):
    day = datetime.fromisoformat(VINTAGE).replace(tzinfo=storage.LOCAL)
    values = {
        "births": 792,
        "birth_rate": 5.63,
        "population": 140489,
        "population_16_59": 85136,
        "population_60_plus": 32338,
        "population_65_plus": 22365,
    }
    rec = {"period": "2025", "published": "2026-01-19", "url": URL, "values": values}
    put(tmp_path, rec, day - timedelta(days=1), "nbs_year")
    args = ("analysis", "--module", "population")
    report = run(tmp_path, *args, now=day)["report"]
    assert report["recalculated"] == ["nbs_year"]
    assert "5.12" in Path(report["path"]).read_text()
    assert run(tmp_path, *args, now=day)["report"]["reused"]
    past = run(
        tmp_path, *args, "--as-of", str((day - timedelta(days=1)).date()), now=day
    )["report"]
    assert "5.12" not in Path(past["path"]).read_text()
    values["births"] = 720
    put(tmp_path, rec, day, "nbs_year")
    revised = run(tmp_path, *args, now=day)["report"]
    assert not revised["reused"] and "**642**" in Path(revised["path"]).read_text()


def test_live_run_preserves_unchanged_releases_and_deduplicates(tmp_path, monkeypatch):
    rec = {
        "period": "2026-11",
        "published": "2026-12-15",
        "url": URL,
        "values": {"cpi_yoy": 0.6},
    }
    reader = Mock(return_value=[rec])
    monkeypatch.setitem(
        FEEDS, "nbs_month", dict(FEEDS["nbs_month"], history=1, fetch=reader)
    )
    nothing = dict(FEEDS["nbs_cpi"], fetch=Mock(return_value=[]))
    monkeypatch.setitem(FEEDS, "nbs_cpi", nothing)
    first = run(tmp_path, "run", "--module", "prices")
    assert first["forecasts_added"] == 1 and first["new"] == 1
    again = run(tmp_path, "run", "--module", "prices")
    assert again["forecasts_added"] == 0 and again["report"]["reused"]
    reader.assert_called_once()
    assert run(tmp_path, "backtest")["forecasts"][0]["status"] == "pending"


def test_fx_cli_uses_only_visible_quotes(tmp_path):
    put(
        tmp_path,
        {
            "period": "2026-12-23",
            "published": "2026-12-23",
            "url": URL,
            "values": {"hkd_cny": 0.88, "usd_cny": 7},
        },
        NOW,
        "safe_fx",
    )
    quote = run(
        tmp_path, "fx", "--currency", "HKD", "--entry", "0.87", "--entry", "0.85"
    )
    assert quote["reference_date"] == "2026-12-23" and quote["exit"] == 0.88
    with pytest.raises(ValueError, match="无中间价"):
        run(tmp_path, "fx", "--as-of", "2026-12-22")
    with pytest.raises(SystemExit):
        cli.parse(["run", "--retry", "--offline"])
    root = tmp_path / "missing"
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "finqc.research.china_macro",
            "status",
            "--data-dir",
            str(root),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(proc.stdout)["observations"] == 0 and not root.exists()


def test_monthly_panel_and_vendor_comparison(tmp_path):
    import pandas as pd

    from finqc.ingest import macro

    rec = {
        "period": "2026-Q3",
        "published": "2026-10-19",
        "url": URL,
        "values": {"gdp": 1234, "income": 9},
    }
    put(tmp_path, rec, NOW, "nbs_quarter")
    frame = pd.DataFrame({"date": [date(2026, 7, 1)], "value": [1235.1]})
    macro.store(
        tmp_path / "macro",
        "tushare",
        "gdp_cum",
        "tushare://cn_gdp",
        frame,
        NOW + timedelta(seconds=1),
    )
    before = panel.monthly(NOW, tmp_path)
    assert before["checks"]["gdp"]["matched"] == 0
    assert before["releases"]["nbs_quarter"]["values"]["income_median"] is None
    after = panel.monthly(NOW + timedelta(seconds=1), tmp_path)
    assert after["checks"]["gdp"]["differences"][0]["vendor"] == 1235.1
    assert any(URL in line for line in china_tables(after))
    assert not panel.monthly(NOW - timedelta(seconds=1), tmp_path)["releases"]


def test_panel_stored_before_a_field_was_added_still_renders():
    added = {
        "new_starts_yoy",
        "construction_area_yoy",
        "completions_yoy",
        "unsold_area_yoy",
        "income_yoy",
        "consumption_yoy",
    }
    releases = {
        feed: {
            "period": "2026-11",
            "published": "2026-12-15",
            "url": URL,
            "stale": False,
            "values": {
                k: None if k == "gdp_yoy" else 7 for k in fields if k not in added
            },
        }
        for feed, fields in panel.MONTHLY.items()
    }
    assert sum(len(r["values"]) for r in releases.values()) == 27
    old = {"version": "china_official_panel@1", "releases": releases, "checks": {}}
    rows = [line for line in china_tables(old) if URL in line]
    # One row per stored figure, empty or not. A field unknown at the time gets no row.
    assert len(rows) == 27
    assert not any(FEEDS["nbs_month"]["fields"]["new_starts_yoy"][0] in r for r in rows)


def test_long_term_refresh_fills_all_china_feeds_but_shows_monthly_panel(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(long_term, "private_dir", lambda name: tmp_path)
    monkeypatch.setattr(
        pit, "local_record", lambda *args: {"groups": {}, "manual": [], "cautions": ""}
    )
    monkeypatch.setattr(long_term, "refresh", lambda specs: [])
    monkeypatch.setattr(long_term.credit, "archive", lambda *args: {})
    monkeypatch.setattr(
        long_term, "publish", lambda folder, kind, now, s, text: (s, text)
    )
    old = {}
    monkeypatch.setattr(long_term, "previous", lambda *args: old)
    reader = Mock(return_value={"errors": {"mof_debt": "unavailable"}})
    monkeypatch.setattr(cli, "refresh", reader)
    # The report keeps the 8 monthly groups and 33 indicators; refresh covers every feed.
    assert len(panel.MONTHLY) == 8
    assert sum(map(len, panel.MONTHLY.values())) == 33
    assert set(FEEDS) - set(panel.MONTHLY) == {
        "safe_fx", "safe_gold", "pbc_household", "nbs_year",
        "nbs_property", "nbs_home_prices",
        "nbs_output", "nbs_profit", "nbs_capacity", "nbs_pmi", "nbs_cpi",
    }

    # The month's first packet is offline: no request, but the panel is shown.
    offline, _ = long_term.run(False, None)
    assert "china_macro" in offline and offline["fetch_failed"] == []
    reader.assert_not_called()
    old.update(offline)

    # A later weekly refresh still fills due gaps in every feed, without the monthly panel.
    weekly, text = long_term.run(True, None)
    assert "china_macro" not in weekly and "中国官方公报" not in text
    reader.assert_called_once()
    root, feeds, _ = reader.call_args.args
    assert root.resolve() == tmp_path / "data" and set(feeds) == set(FEEDS)
    assert weekly["fetch_failed"] == ["cn_official/mof_debt"]

    full, text = long_term.run(True, None, full=True)
    assert reader.call_count == 2 and set(reader.call_args.args[1]) == set(FEEDS)
    assert full["fetch_failed"] == ["cn_official/mof_debt"]
    assert "中国官方公报" in text and "cn_official/mof_debt" in text
    rows = [line for line in text.splitlines() if line.endswith(" 未取得")]
    assert sorted(rows) == sorted(f"- {feed} 未取得" for feed in panel.MONTHLY)

    # Another writer holds the bulletin lock: report the source, keep the packet.
    with storage.lock(Path("data")):
        busy, _ = long_term.run(True, None)
    assert reader.call_count == 2 and busy["fetch_failed"] == ["cn_official"]
    assert not (tmp_path / "ledger").exists()
    assert not (tmp_path / "data" / "ledger").exists()


def test_migration_round_trips_revisions_and_rejects_existing_destination(
    tmp_path, monkeypatch
):
    from finqc.research import import_china_macro

    class AfterCapture(datetime):
        @classmethod
        def now(cls, tz=None):
            return (NOW + timedelta(days=1)).astimezone(tz)

    monkeypatch.setattr(import_china_macro, "datetime", AfterCapture)
    db = tmp_path / "export.sqlite3"
    with closing(sqlite3.connect(db)) as con:
        con.executescript("""
        CREATE TABLE releases (id INTEGER,feed TEXT,period TEXT,published TEXT,seen TEXT,url TEXT,payload TEXT);
        CREATE TABLE checks (feed TEXT,period TEXT,checked TEXT,found INTEGER);
        CREATE TABLE failures (feed TEXT,checked TEXT,detail TEXT);
        CREATE TABLE forecasts (metric TEXT,target TEXT,made TEXT,basis TEXT,estimate REAL,method TEXT);
        """)
        for i in (1, 2):
            con.execute(
                "INSERT INTO releases VALUES (?,?,?,?,?,?,?)",
                (
                    i,
                    FEED,
                    "2026-11",
                    "2026-12-14",
                    (NOW + timedelta(seconds=i)).isoformat(),
                    URL,
                    json.dumps({"fiscal_revenue": 100 + i}),
                ),
            )
        con.execute(
            "INSERT INTO checks VALUES (?,?,?,?)", (FEED, "2026-11", NOW.isoformat(), 1)
        )
        con.execute(
            "INSERT INTO forecasts VALUES (?,?,?,?,?,?)",
            (
                "fiscal_revenue",
                "2026-11",
                NOW.replace(year=2025).isoformat(),
                "2025-11",
                105,
                "test",
            ),
        )
        con.commit()
    digest = hashlib.sha256(db.read_bytes()).digest()
    root = tmp_path / "target"
    result = migrate(db, root)
    assert result["vintages"] == 2 and result["checks"] == result["forecasts"] == 1
    assert (
        result["releases"] == 2
        and len(list(pit.china_versions(FEED, NOW, root=root))) == 0
    )
    assert forecasts.backtest(NOW + timedelta(days=1), root)[0]["actual"] == 101
    with pytest.raises(FileExistsError):
        migrate(db, root)
    assert hashlib.sha256(db.read_bytes()).digest() == digest


def test_incomplete_recheck_does_not_block_new_period(tmp_path):
    full = dict(SPEC, fields={**SPEC["fields"], "interest": ("利息", "亿元", "fiscal")})
    old = release("2026-10", 1)
    old["values"]["interest"] = 2
    put(tmp_path, old, NOW - timedelta(days=31))
    for offset, spec in enumerate((full, SPEC)):
        # Repeat after removing "interest" from the parser. Existing observations must survive.
        reader = Mock(
            return_value=[release("2026-10", 1), release("2026-11", 2 + offset)]
        )
        result = cli.refresh(
            tmp_path,
            {FEED: dict(spec, fetch=reader)},
            NOW + timedelta(hours=offset),
            force=True,
        )
        assert FEED in result["errors"]
        assert result["new"] + result["revised"] == 1
        rows = pit.china_releases([FEED], NOW + timedelta(hours=offset), root=tmp_path)[
            FEED
        ]
        assert rows["2026-10"]["values"] == old["values"]
        assert rows["2026-11"]["values"] == {"fiscal_revenue": 2 + offset}
        assert "2026-10" not in storage.check_state(tmp_path)["checks"][FEED]


def test_ledger_is_independent_of_working_directory(tmp_path, monkeypatch):
    project = Path(forecasts.__file__).resolve().parents[2]
    monkeypatch.chdir(tmp_path)
    assert forecasts.ledger_dir(project / "data") == project / "ledger/forecasts"
    assert forecasts.ledger_dir(tmp_path / "data") == tmp_path / "data/ledger/forecasts"
    assert not list(tmp_path.iterdir())


def test_pre_capture_is_explicit_without_creating_history(tmp_path):
    put(tmp_path, release("2026-11", 1))
    before = tree(tmp_path)
    historical = run(tmp_path, "analysis", "--preview", "--as-of", "2026-12-22")
    assert historical["no_snapshot"] == sorted(FEEDS)
    assert "无可见的本地快照" in historical["report"]["markdown"]
    with pytest.raises(ValueError, match="指定日期本地无中间价快照"):
        run(tmp_path, "fx", "--as-of", "2026-12-22")
    assert tree(tmp_path) == before
