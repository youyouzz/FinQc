"""jobs/backup.sh on a throwaway repository and destination. Never touches the real data."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not (shutil.which("rsync") and shutil.which("shasum")),
    reason="needs rsync and shasum",
)
KEPT = {
    "data/macro/fred/A/20260101T000000Z.parquet": "one",
    "data/macro/fred/A/fetch.jsonl": "{}\n",
    "data/macro/cn_official/checks.json": "{}",
    "data/snapshots/s1/with space.parquet": "snapshot",
    "data/market/cn/full-a/raw/daily/base.parquet": "raw",
    "data/market/cn/full-a/updates/daily/x.parquet": "update",
    "data/market/cn/full-a/updates.jsonl": "{}\n",
    "data/market/us/indexone-0of3/raw/x.json": "eod",
    "data/market/us/tushare/us_tradecal/x.parquet": "calendar",
    "data/market/us/eod_status-updates.jsonl": "{}\n",
    "data/market/us/updates.jsonl": "{}\n",
    "data/market/us/fundamentals/x.parquet": "filing",
}
LEFT = {
    "data/market/us/clean/daily.parquet": "rebuilt",
    "data/runs/daily/logs/x.log": "log",
    "data/features/x.parquet": "rebuilt",
    "data/macro/.DS_Store": "finder",
}
SECRET = "data/private/household/secret-name.private.json"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "jobs").mkdir(parents=True)
    shutil.copy(REPO / "jobs/backup.sh", root / "jobs")
    for name, text in (KEPT | LEFT | {SECRET: "secret-text"}).items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (root / SECRET).chmod(0o600)
    tools = tmp_path / "tools"
    tools.mkdir()
    pgrep = tools / "pgrep"
    pgrep.write_text("#!/bin/sh\n[ -n \"$FAKE_BUSY\" ]\n")
    pgrep.chmod(0o755)
    (tmp_path / "disk").mkdir()
    return root


def run(repo: Path, *args: object, **env: str) -> subprocess.CompletedProcess[str]:
    base = {k: v for k, v in os.environ.items() if k != "FINQC_BACKUP_DIR"}
    base["PATH"] = f"{repo.parent / 'tools'}:{base['PATH']}"
    return subprocess.run(
        [str(repo / "jobs/backup.sh"), *map(str, args)],
        cwd=repo.parent,
        env=base | env,
        capture_output=True,
        text=True,
        check=False,
    )


def files(folder: Path) -> dict[str, str]:
    paths = (p for p in folder.rglob("*") if p.is_file())
    return {str(p.relative_to(folder)): p.read_text() for p in paths}


def test_copies_what_cannot_be_rebuilt_and_leaves_the_rest(repo):
    disk = repo.parent / "disk"
    result = run(repo, disk)
    assert result.returncode == 0, result.stderr
    out = disk / "finqc-backup"
    copied = {k: v for k, v in files(out).items() if k.startswith("data/")}
    assert copied == KEPT
    assert "same disk" in result.stderr and "not found: data/text" in result.stderr
    assert "data/snapshots" in result.stdout and "total" in result.stdout
    assert f"verified {len(KEPT)} files" in result.stdout  # each listed once
    (manifest,) = (out / "manifests").iterdir()
    # The manifest restores against the repository root as well.
    check = ["shasum", "-a", "256", "-c", str(manifest)]
    assert subprocess.run(check, cwd=repo, capture_output=True, check=False).returncode == 0
    assert not (out / "replaced").exists()
    assert out.stat().st_mode & 0o077 == 0


def test_second_run_keeps_replaced_and_removed_files(repo):
    disk = repo.parent / "disk"
    assert run(repo, disk).returncode == 0
    log = "data/market/us/updates.jsonl"
    (repo / log).write_text("{}\n{}\n")
    gone = "data/macro/fred/A/20260101T000000Z.parquet"
    (repo / gone).unlink()
    result = run(repo, FINQC_BACKUP_DIR=str(disk))
    assert result.returncode == 0, result.stderr
    out = files(disk / "finqc-backup")
    assert out[log] == "{}\n{}\n" and out[gone] == "one"
    (replaced,) = (k for k in out if k.startswith("replaced/"))
    assert replaced.endswith(log) and out[replaced] == "{}\n"


def test_silent_damage_is_reported_and_not_copied_over(repo):
    disk = repo.parent / "disk"
    assert run(repo, disk).returncode == 0
    name = "data/market/cn/full-a/raw/daily/base.parquet"
    source, stat = repo / name, (repo / name).stat()
    source.write_text("rot")  # same size and time as before
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    result = run(repo, disk)
    assert result.returncode == 1 and name in result.stderr
    out = disk / "finqc-backup"
    assert (out / name).read_text() == "raw"
    assert len(list((out / "manifests").iterdir())) == 1  # only the first, verified run


def test_private_files_need_a_flag_and_are_never_named(repo):
    disk = repo.parent / "disk"
    assert "private" not in run(repo, "--list").stdout
    result = run(repo, "--private", disk)
    assert result.returncode == 0, result.stderr
    assert "data/private" in result.stdout
    assert "secret" not in result.stdout + result.stderr
    out = disk / "finqc-backup"
    assert (out / SECRET).read_text() == "secret-text"
    assert (out / SECRET).stat().st_mode & 0o077 == 0
    assert len(list((out / "manifests").iterdir())) == 2
    (repo / SECRET).chmod(0)
    result = run(repo, "--private", disk)
    assert result.returncode == 1 and "private backup incomplete" in result.stderr
    assert "secret" not in result.stdout + result.stderr


def test_refuses_an_unsafe_or_missing_destination(repo):
    disk = repo.parent / "disk"
    before = files(repo)
    for args, reason in (
        ((), "no destination"),
        ((repo.parent / "unplugged",), "no such directory"),
        ((repo / "data",), "inside this repository"),
        ((disk, disk), "only one destination"),
        (("--delete", disk), "unknown option"),
    ):
        result = run(repo, *args)
        assert result.returncode == 2 and reason in result.stderr
    subprocess.run(["git", "init", "-q", str(disk)], check=True)
    assert "Git repository" in run(repo, disk).stderr
    shutil.rmtree(disk / ".git")
    assert "data job is running" in run(repo, disk, FAKE_BUSY="1").stderr
    shutil.move(repo / "data/macro", repo / "elsewhere")
    (repo / "data/macro").symlink_to(repo / "elsewhere")
    assert "linked path" in run(repo, disk).stderr
    (repo / "data/macro").unlink()
    shutil.move(repo / "elsewhere", repo / "data/macro")
    assert files(repo) == before and not list(disk.iterdir())


def test_list_writes_nothing_and_needs_no_destination(repo):
    result = run(repo, "--list")
    assert result.returncode == 0 and "data/macro" in result.stdout
    assert "clean" not in result.stdout and not list((repo.parent / "disk").iterdir())
