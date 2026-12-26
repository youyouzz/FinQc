"""Same-batch reuse of macro fetches. Synthetic sources in temporary folders: no network."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from finqc.ingest import macro, macro_batch, macro_common
from finqc.research import macro_position

REPO = Path(__file__).resolve().parents[1]
TEXT = "DATE,X\n2024-01-02,1.0\n2024-01-03,2.0\n"


def batch_id(when: datetime | None = None, tail: str = "0123456789ab") -> str:
    return f"{(when or datetime.now(UTC)):%Y%m%dT%H%M%SZ}-{tail}"


class Calls(list[str]):
    """Series fetched, in order; `fail` holds series whose fetch raises."""

    def __init__(self) -> None:
        super().__init__()
        self.fail: set[str] = set()


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    seen = Calls()

    def fetch(series: str) -> macro.Fetched:
        seen.append(series)
        if series in seen.fail:
            raise macro.MacroError("down")
        return f"fake:{series}", macro.parse_fred(TEXT)

    monkeypatch.setitem(macro.SOURCES, "fred", macro.Source(("value",), ("A", "B"), fetch))
    monkeypatch.delenv(macro_batch.ENV, raising=False)
    return seen


def log(root: Path, series: str) -> list[dict]:
    path = root / "fred" / series / "fetch.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_without_batch_every_call_fetches(tmp_path, calls):
    macro.run(tmp_path, ["fred"])
    macro.run(tmp_path, ["fred"])
    assert calls == ["A", "B", "A", "B"]
    assert all("batch" not in r for r in log(tmp_path, "A"))


def test_same_batch_reuses_logged_success(tmp_path, calls, monkeypatch):
    monkeypatch.setenv(macro_batch.ENV, batch_id())
    first = macro.run(tmp_path, ["fred"])
    second = macro.run(tmp_path, ["fred"], ["A"])
    assert calls == ["A", "B"]
    assert first[0]["written"] and not first[0].get("reused")
    assert second == [{**first[0], "reused": True, "written": False}]
    assert [r["batch"] for r in log(tmp_path, "A")] == [os.environ[macro_batch.ENV]]


def test_failures_other_batches_roots_and_outside_fetches_fetch_again(
    tmp_path, calls, monkeypatch
):
    calls.fail.add("B")
    monkeypatch.setenv(macro_batch.ENV, batch_id())
    assert [r["ok"] for r in macro.run(tmp_path, ["fred"])] == [True, False]
    calls.fail.clear()
    assert [r.get("reused", False) for r in macro.run(tmp_path, ["fred"])] == [True, False]
    assert calls == ["A", "B", "B"]  # the failure was retried, the success was not

    macro.run(tmp_path / "other", ["fred"], ["A"])  # another data root
    monkeypatch.setenv(macro_batch.ENV, batch_id(tail="ba9876543210"))
    macro.run(tmp_path, ["fred"], ["A"])  # another batch
    assert calls[3:] == ["A", "A"]

    monkeypatch.delenv(macro_batch.ENV)
    macro.run(tmp_path, ["fred"], ["A"])  # a manual fetch after the batch's one
    monkeypatch.setenv(macro_batch.ENV, batch_id(tail="ba9876543210"))
    macro.run(tmp_path, ["fred"], ["A"])
    assert calls[5:] == ["A", "A"]


def test_missing_or_altered_vintage_is_not_reused(tmp_path, calls, monkeypatch):
    monkeypatch.setenv(macro_batch.ENV, batch_id())
    macro.run(tmp_path, ["fred"], ["A"])
    (vintage,) = macro.vintages(tmp_path / "fred" / "A")
    vintage.unlink()
    macro.run(tmp_path, ["fred"], ["A"])
    assert calls == ["A", "A"]
    (vintage,) = macro.vintages(tmp_path / "fred" / "A")
    macro.write_vintage(vintage, macro.parse_fred(TEXT.replace("2.0", "3.0")))
    assert not macro.run(tmp_path, ["fred"], ["A"])[0].get("reused")
    assert calls == ["A", "A", "A"]


@pytest.mark.parametrize(
    "value",
    [
        batch_id(datetime.now(UTC) - timedelta(hours=7)),  # expired
        batch_id(datetime.now(UTC) + timedelta(hours=1)),  # in the future
        "../../escape",
        batch_id(tail="0123456789AB"),
        batch_id() + "\n",
    ],
)
def test_stale_or_malformed_ids_are_ignored(tmp_path, calls, monkeypatch, value):
    monkeypatch.setenv(macro_batch.ENV, value)
    macro.run(tmp_path, ["fred"], ["A"])
    macro.run(tmp_path, ["fred"], ["A"])
    assert calls == ["A", "A"]
    assert all("batch" not in r for r in log(tmp_path, "A"))
    assert sorted(p.name for p in tmp_path.iterdir()) == [".locks", "fred"]


def test_concurrent_processes_of_one_batch_fetch_once(tmp_path):
    counter = tmp_path / "fetches"
    code = f"""
import json, sys, time
from pathlib import Path
from finqc.ingest import macro
def fetch(series):
    with open({str(counter)!r}, "a") as f:
        f.write(series + "\\n")
    time.sleep(0.5)
    return "fake", macro.parse_fred({TEXT!r})
macro.SOURCES["fred"] = macro.Source(("value",), ("A",), fetch)
print(json.dumps(macro.run(Path({str(tmp_path / "macro")!r}), ["fred"])))
"""
    env = {k: v for k, v in os.environ.items() if k not in ("TUSHARE_TOKEN", "INDEXONE_API_KEY")}
    env[macro_batch.ENV] = batch_id()
    procs = [
        subprocess.Popen([sys.executable, "-B", "-c", code], cwd=REPO, env=env,
                         stdout=subprocess.PIPE, text=True)
        for _ in range(3)
    ]
    results = [json.loads(p.communicate(timeout=60)[0])[0] for p in procs]
    assert all(p.returncode == 0 for p in procs)
    assert counter.read_text().splitlines() == ["A"]
    assert sorted(bool(r.get("reused")) for r in results) == [False, True, True]
    assert len({r["sha256"] for r in results}) == 1


def test_plan_groups_by_source_and_reports_unknown(calls, tmp_path):
    planned, unknown = macro.plan(
        [("fred", "B"), ("nope", "x"), ("fred", "A"), ("fred", "Z"), ("fred", "B")]
    )
    assert planned == {"fred": ("A", "B")}
    assert unknown == ["fred/Z", "nope/x"]
    assert macro.run_plan(tmp_path, {"fred": ()}) == []
    assert [r["series"] for r in macro.run_plan(tmp_path, {"fred": None})] == ["A", "B"]
    assert [r["series"] for r in macro.run_plan(tmp_path, planned)] == ["A", "B"]


FAKE_PYTHON = """#!/bin/bash
if [ "$1" = -c ]; then exec {python} "$@"; fi
echo "$* batch=${{FINQC_MACRO_BATCH:-}}" >> "$CALLS"
exit 0
"""


def test_sync_shares_one_fresh_batch_between_daily_and_brief(tmp_path):
    (tmp_path / "jobs").mkdir()
    for name in ("daily.sh", "long_term.sh"):
        shutil.copy(REPO / "jobs" / name, tmp_path / "jobs" / name)
    fake = tmp_path / ".venv" / "bin" / "python"
    fake.parent.mkdir(parents=True)
    fake.write_text(FAKE_PYTHON.format(python=sys.executable))
    fake.chmod(0o755)
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "pgrep").write_text("#!/bin/sh\nexit 1\n")
    (tools / "pgrep").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k != macro_batch.ENV}
    env.update(CALLS=str(tmp_path / "calls.log"), PATH=f"{tools}:{os.environ['PATH']}",
               TUSHARE_TOKEN="fake", INDEXONE_API_KEY="fake")

    def calls(*args: str) -> dict[str, str]:
        result = subprocess.run([str(tmp_path / "jobs" / "long_term.sh"), *args], cwd=tmp_path,
                                env=env, capture_output=True, text=True, check=False)
        assert result.returncode == 0, result.stderr
        lines = (tmp_path / "calls.log").read_text().splitlines()
        (tmp_path / "calls.log").unlink()
        return {line.split(" batch=")[0]: line.split(" batch=")[1] for line in lines}

    seen = calls("--sync")
    ids = {seen["-m finqc.ingest.macro"], seen["-m finqc.ai.briefs.long_term --refresh"]}
    (value,) = ids
    assert macro_batch.current(datetime.now(UTC), {macro_batch.ENV: value})
    assert calls("--sync")["-m finqc.ingest.macro"] != value  # a new batch per sync
    assert set(calls("--refresh").values()) == {""}  # manual refresh: no batch


def test_position_refresh_keeps_a_large_file_for_days(tmp_path, monkeypatch):
    reads = []

    def fetch(series: str) -> macro.Fetched:
        reads.append(series)
        row = {"date": [datetime(2026, 7, 1).date()], **{c: [1.0] for c in columns}}
        return "fake:bea", pd.DataFrame(row)

    columns = macro.SOURCES["bea"].columns
    source = macro.Source(columns, ("fixed_investment",), fetch)
    monkeypatch.setattr(macro, "SOURCES", {"bea": source})
    monkeypatch.delenv(macro_batch.ENV, raising=False)

    def refresh() -> dict:
        (result,) = [r for r in macro_position.fetch(["us"], tmp_path) if r["ok"]]
        return result

    assert refresh()["written"] and refresh()["reused"] and len(reads) == 1
    macro.run(tmp_path / "macro", ["bea"])  # asked for by name
    assert len(reads) == 2
    path = tmp_path / "macro/bea/fixed_investment/fetch.jsonl"
    old = datetime.now(UTC) - timedelta(days=6, minutes=1)
    record = json.loads(path.read_text().splitlines()[-1])
    path.write_text(json.dumps(record | {"fetched_at": old.strftime(macro_batch.STAMP)}) + "\n")
    assert not refresh().get("reused") and len(reads) == 3
    next((tmp_path / "macro/bea/fixed_investment").glob("*.parquet")).unlink()
    assert not refresh().get("reused") and len(reads) == 4


@pytest.mark.parametrize("tail", [b"\xff", b'{"source": "bea", "ser', b"{}"])
def test_a_damaged_log_does_not_download_the_large_file_every_time(
    tmp_path, monkeypatch, capsys, tail
):
    """The large file is looked up before anything is fetched: nothing there may stop the rest."""
    reads = []

    def source(name: str, series: str) -> macro.Source:
        columns = macro.SOURCES[name].columns

        def fetch(_: str) -> macro.Fetched:
            reads.append(name)
            row = {"date": [datetime(2026, 7, 1).date()], **{c: [1.0] for c in columns}}
            return f"fake:{name}", pd.DataFrame(row)

        return macro.Source(columns, (series,), fetch)

    fake = {"bea": source("bea", "fixed_investment"), "fred": source("fred", "DGS10")}
    monkeypatch.setattr(macro, "SOURCES", fake)
    monkeypatch.delenv(macro_batch.ENV, raising=False)

    def refresh() -> list[str]:
        reads.clear()
        assert [r for r in macro_position.fetch(["us"], tmp_path) if r["ok"]]
        return sorted(reads)

    assert refresh() == ["bea", "fred"] and refresh() == ["fred"]
    log_path = tmp_path / "macro/bea/fixed_investment/fetch.jsonl"
    said = "unreadable last line in the fetch log of bea/fixed_investment"
    # The line before still says when the stored file was read, however often the end is damaged.
    for _ in range(3):
        log_path.write_bytes(log_path.read_bytes() + tail + b"\n")
        capsys.readouterr()
        assert refresh() == ["fred"]
        assert (said in capsys.readouterr().err) == (tail != b"{}")
    # With no readable line left the file is read once, and its new line stands by itself.
    log_path.write_bytes(tail)
    assert refresh() == ["bea", "fred"]
    assert refresh() == ["fred"]
    assert json.loads(log_path.read_bytes().splitlines()[-1])["series"] == "fixed_investment"
    # A fetch hidden by the damage is noticed when it changed the content.
    log_path.write_bytes(log_path.read_bytes() + tail)
    now = datetime.now(UTC)

    def kept() -> dict | None:
        columns = fake["bea"].columns
        since = now - timedelta(days=6)
        return macro_batch.recent(
            tmp_path / "macro", "bea", "fixed_investment", columns, since, now, past_damage=True
        )

    assert kept()
    newest = max(log_path.parent.glob("*.parquet"))
    frame = macro_common.read_vintage(newest)
    macro_common.write_vintage(newest.with_name("29990101T000000Z.parquet"), frame.assign(gdp=2.0))
    assert not kept()
