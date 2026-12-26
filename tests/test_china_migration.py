"""Compatibility checks for the former public-bulletin workflow. All inputs are local fixtures."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest

from finqc.features import pit
from finqc.ingest.china import FEEDS, storage, web
from finqc.research import china_macro as cli
from finqc.research import china_report as report

NOW = datetime(2026, 12, 23, 12, tzinfo=storage.LOCAL)
FEED = "nbs_month"


def bulletin(period="2026-11", value=0.6):
    return {
        "period": period,
        "published": {"2026-10": "2026-11-12", "2026-11": "2026-12-15"}[period],
        "url": "https://www.stats.gov.cn/sj/",
        "values": {"cpi_yoy": value},
    }


def seed(root, period="2026-11", when=NOW):
    data = pit.china_releases([FEED], when, root=root).get(FEED, {})
    data[period] = dict(
        bulletin(period), feed=FEED, seen=when.isoformat(), id=len(data) + 1
    )
    storage.write_vintage(root, FEED, FEEDS[FEED], data, when)


def run(root, *argv, now=NOW):
    return cli.execute(cli.parse([*argv, "--data-dir", str(root)]), now)


def fetch(root, reader, now):
    spec = dict(FEEDS[FEED], fetch=reader, history=2)
    with storage.lock(root):
        return cli.refresh(root, {FEED: spec}, now)


def test_default_root_follows_the_package_and_explicit_root_follows_caller(
    tmp_path, monkeypatch
):
    project = Path(cli.__file__).resolve().parents[2]
    outside = tmp_path / "other"
    outside.mkdir()
    monkeypatch.chdir(outside)
    assert cli.parse(["status"]).data_dir == project / "data"
    fixture = tmp_path / "fixture"
    seed(fixture)
    monkeypatch.setattr(storage, "DEFAULT_ROOT", fixture)
    result = cli.execute(cli.parse(["status"]), NOW)
    assert result["observations"] == 1 and not list(outside.iterdir())
    report_path = cli.execute(cli.parse(["analysis", "--no-forecast"]), NOW)["report"][
        "path"
    ]
    assert Path(report_path).is_relative_to(fixture) and not list(outside.iterdir())
    explicit = run("separate", "analysis", "--no-forecast")
    assert Path(explicit["report"]["path"]).is_relative_to(outside / "separate")
    assert not (outside / "data").exists()
    env = dict(os.environ, PYTHONPATH=str(project))
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "finqc.research.china_macro",
            "status",
            "--data-dir",
            "missing",
        ],
        cwd=outside,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    assert (
        json.loads(result.stdout)["observations"] == 0
        and not (outside / "missing").exists()
    )


def test_legacy_or_nested_directory_cannot_silently_start_another_store(tmp_path):
    legacy = tmp_path / "old"
    legacy.mkdir()
    (legacy / "macro.sqlite3").write_bytes(b"fixture")
    root = tmp_path / "data"
    seed(root)
    for path in (
        legacy,
        root / "macro",
        storage.folder(root),
        tmp_path / "new/data/macro",
    ):
        with pytest.raises(ValueError, match="--data-dir"):
            run(path, "analysis")
        assert not (path / "macro").exists()
    assert (legacy / "macro.sqlite3").read_bytes() == b"fixture"


def test_offline_report_on_an_empty_root_leaves_import_destination_free(tmp_path):
    result = run(tmp_path, "analysis")
    assert result["observations"] == 0 and not storage.folder(tmp_path).exists()
    assert Path(result["report"]["path"]).is_file()


@pytest.mark.parametrize(
    "action", [("analysis",), ("analysis", "--offline"), ("run", "--offline")]
)
def test_update_then_offline_report_records_once_without_network(
    tmp_path, monkeypatch, action
):
    reader = Mock(return_value=[bulletin()])
    monkeypatch.setitem(FEEDS, FEED, dict(FEEDS[FEED], history=1, fetch=reader))
    nothing = dict(FEEDS["nbs_cpi"], fetch=Mock(return_value=[]))
    monkeypatch.setitem(FEEDS, "nbs_cpi", nothing)
    update = run(tmp_path, "update", "--module", "prices")
    assert update["new"] == 1 and not (tmp_path / "ledger").exists()

    def offline_only():
        pytest.fail("offline operations must never create an HTTP client")

    monkeypatch.setattr(web, "Client", offline_only)
    args = ["--module", "prices"]
    run(tmp_path, "analysis", "--preview", *args)
    run(tmp_path, *action, "--as-of", "2026-12-23", *args)
    run(tmp_path, *action, "--no-forecast", *args)
    assert not (tmp_path / "ledger").exists()
    first = run(tmp_path, *action, *args, now=NOW + timedelta(minutes=1))
    assert first["forecasts_added"] == 1 and first["requests"] == 0
    assert run(tmp_path, "backtest")["forecasts"] == []
    made = NOW + timedelta(minutes=2)
    repeat = run(tmp_path, *action, *args, now=made)
    assert repeat["forecasts_added"] == 0 and repeat["report"]["reused"]
    (prediction,) = run(tmp_path, "backtest", now=made)["forecasts"]
    assert prediction["mode"] == "offline"
    assert prediction["made"] == (NOW + timedelta(minutes=1)).isoformat()
    assert prediction["metric"] == "cpi_yoy" and prediction["target"] == "2027-11"
    reader.assert_called_once()


def test_report_cursors_survive_import_and_preview_does_not_consume_changes(tmp_path):
    seed(tmp_path, "2026-10", NOW - timedelta(days=10))
    storage.write_json(
        storage.folder(tmp_path) / "reported.json",
        {
            "keys": {FEED: 1},
            "latest": {FEED: "2026-10"},
        },
    )
    seed(tmp_path)
    preview = run(tmp_path, "analysis", "--preview")["report"]["markdown"]
    assert "新增 1 期，最新到 " in preview and "历史补录或修订" not in preview
    assert not (tmp_path / "reports").exists()
    historical = run(tmp_path, "analysis", "--preview", "--as-of", "2026-12-23")
    assert "相对上份综合报告" not in historical["report"]["markdown"]
    written = run(tmp_path, "analysis", "--no-forecast")["report"]
    assert Path(written["path"]).read_text() == preview
    assert (
        report.NO_NEWS in run(tmp_path, "analysis", "--preview")["report"]["markdown"]
    )


def test_source_and_template_edits_invalidate_reports_without_version_bump(
    tmp_path, monkeypatch
):
    seed(tmp_path)
    args = ("analysis", "--no-forecast")
    first = run(tmp_path, *args)["report"]
    assert not first["reused"]
    assert run(tmp_path, *args)["report"]["reused"]
    monkeypatch.setattr(report, "HEADER", "# 新版标题")
    second = run(tmp_path, *args, now=NOW + timedelta(seconds=1))["report"]
    assert not second["reused"] and Path(second["path"]).read_text().startswith(
        "# 新版标题"
    )
    # Simulate source edits without modifying installed files or manually bumping versions.
    source = tmp_path / "changed.py"
    source.write_text("updated population assumptions")
    monkeypatch.setattr(cli.cohort_factors, "__file__", str(source))
    revised = run(tmp_path, *args, now=NOW + timedelta(seconds=2))["report"]
    assert revised["recalculated"] == ["nbs_year"]
    monkeypatch.setattr(report, "__file__", str(source))
    changed = run(tmp_path, *args, now=NOW + timedelta(seconds=3))["report"]
    assert set(changed["recalculated"]) == set(FEEDS)
    assert len(list((tmp_path / "reports/china_macro/reports").glob("*.md"))) == 4


def test_automatic_cooldown_expiry_only_rechecks_the_failed_range(tmp_path):
    def broken(*args):
        yield bulletin()
        raise ValueError("older bulletin unavailable")

    assert FEED in fetch(tmp_path, broken, NOW)["errors"]
    reader = Mock(return_value=[bulletin("2026-10")])
    assert fetch(tmp_path, reader, NOW + timedelta(minutes=59))["skipped"] == [FEED]
    reader.assert_not_called()
    later = NOW + timedelta(hours=2)
    assert not fetch(tmp_path, reader, later)["errors"]
    reader.assert_called_once()
    assert reader.call_args.args[1:3] == (date(2026, 10, 31),) * 2
    assert len(pit.china_releases([FEED], later, root=tmp_path)[FEED]) == 2
    assert not storage.check_state(tmp_path)["failures"]


def test_check_claiming_a_missing_period_triggers_a_targeted_repair(tmp_path):
    assert fetch(tmp_path, Mock(return_value=[bulletin()]), NOW)["new"] == 1
    state = storage.check_state(tmp_path)
    state["checks"][FEED]["2026-10"]["found"] = True
    storage.write_json(storage.folder(tmp_path) / "checks.json", state)
    reader = Mock(return_value=[bulletin("2026-10")])
    later = NOW + timedelta(hours=1)
    assert fetch(tmp_path, reader, later)["new"] == 1
    assert reader.call_args.args[1:3] == (date(2026, 10, 31),) * 2
    assert len(pit.china_releases([FEED], later, root=tmp_path)[FEED]) == 2
    assert len(pit.china_releases([FEED], NOW, root=tmp_path)[FEED]) == 1
