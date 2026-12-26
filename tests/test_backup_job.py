"""jobs/backup.sh on a throwaway repository and destination. Never touches the real data."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(
    not all(map(shutil.which, ("rsync", "shasum", "lockf"))),
    reason="needs rsync, shasum and lockf",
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


@pytest.fixture
def outside(tmp_path: Path) -> None:
    """The script rightly refuses a destination inside a repository, so no backup can be made."""
    if any((folder / ".git").exists() for folder in tmp_path.resolve().parents):
        pytest.skip("the temporary folder is inside a Git repository: set TMPDIR outside it")


#: Tests that need a finished backup.
writes = pytest.mark.usefixtures("outside")


def run(
    repo: Path, *args: object, cwd: Path | None = None, **env: str
) -> subprocess.CompletedProcess[str]:
    base = {k: v for k, v in os.environ.items() if k != "FINQC_BACKUP_DIR"}
    base["PATH"] = f"{repo.parent / 'tools'}:{base['PATH']}"
    return subprocess.run(
        [str(repo / "jobs/backup.sh"), *map(str, args)],
        cwd=cwd or repo.parent,
        env=base | env,
        capture_output=True,
        text=True,
        check=False,
    )


def files(folder: Path) -> dict[str, str]:
    paths = (p for p in folder.rglob("*") if p.is_file())
    return {str(p.relative_to(folder)): p.read_text() for p in paths}


@writes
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


@writes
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


@writes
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


@writes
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


@writes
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
    assert files(repo) == before and not list(disk.iterdir())


def test_list_writes_nothing_and_needs_no_destination(repo):
    result = run(repo, "--list")
    assert result.returncode == 0 and "data/macro" in result.stdout
    assert "clean" not in result.stdout and not list((repo.parent / "disk").iterdir())
    shutil.rmtree(repo / "data/market/cn")  # a market that is not kept here
    result = run(repo, "--list")
    assert result.returncode == 0 and "not found: data/market/cn/full-a/raw" in result.stderr


@pytest.mark.parametrize("private", [False, True], ids=["default", "with --private"])
@pytest.mark.parametrize(
    ("place", "target"),
    [
        ("data/macro", "data/private/vault"),
        ("data/market", "data/private/vault"),
        ("data/market/us", "data/private/vault"),
        ("data/market/us", "../outside"),
        ("data/market/cn/full-a", "data/private/vault"),
        ("data/market/us/indexone-0of3", "data/private/vault"),
        ("data/macro/fred", "data/private/vault"),
        ("data/macro/fred/A/fetch.jsonl", "data/private/vault/raw/secret-raw.json"),
    ],
)
def test_no_link_in_the_source_leads_to_private_files(repo, place, target, private):
    disk, target = repo.parent / "disk", (repo / target).resolve()
    for name in ("raw/secret-raw.json", "indexone/secret-eod.json", "us/tushare/secret"):
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        (target / name).write_text("secret-text")
    if (repo / place).is_dir():
        shutil.rmtree(repo / place)
    else:
        (repo / place).unlink()
    (repo / place).symlink_to(target)
    for args in (("--list",), (disk,)):
        result = run(repo, *args, *(["--private"] if private else []))
        assert result.returncode == 1 and f"link: {place}" in result.stderr
        assert "secret" not in result.stdout + result.stderr
    assert not list(disk.iterdir())


def test_other_names_of_private_files_are_refused(repo):
    disk = repo.parent / "disk"
    second = repo / "data/macro/second-name.json"
    os.link(repo / SECRET, second)
    result = run(repo, disk)
    assert result.returncode == 1 and "second-name.json" in result.stderr
    second.unlink()
    # The private folder itself can be a link into a folder that is copied.
    shutil.move(repo / "data/private", repo / "data/text")
    (repo / "data/private").symlink_to(repo / "data/text")
    result = run(repo, disk)
    assert result.returncode == 1 and "link: data/private" in result.stderr
    assert not list(disk.iterdir())


def test_destination_stays_out_of_the_source_and_of_git(repo):
    base = repo.parent
    disk, project = base / "disk", base / "project"
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    (project / "sub").mkdir()
    before = files(repo), files(project)
    out = disk / "finqc-backup"
    for name, target in (
        ("", project / "sub"),
        ("", repo / "data/text"),
        ("data", project / "sub"),
        ("data/macro/fred", project / "sub"),
        ("manifests", repo / "data"),
        ("replaced", project / "sub"),
    ):
        link = out / name if name else out
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)
        result = run(repo, disk)
        assert result.returncode == 2 and "contains a link" in result.stderr, name
        link.unlink()
        shutil.rmtree(out, ignore_errors=True)
    # A repository without a usable git, or one started inside an earlier backup.
    for place in (disk, out, out / "data"):
        (place / ".git").mkdir(parents=True)
        result = run(repo, disk)
        assert result.returncode == 2 and "Git repository" in result.stderr
        shutil.rmtree(place / ".git")
        shutil.rmtree(out, ignore_errors=True)
    (disk / "alias").symlink_to(repo / "data")
    (base / "finqc-backup").symlink_to(repo)
    for target, reason in (
        (disk / "alias", "inside this repository"),
        (repo / "data/../data/macro", "inside this repository"),
        (base, "contains a link"),
    ):
        result = run(repo, target)
        assert result.returncode == 2 and reason in result.stderr
    if (base / "REPO").exists():  # one folder, two spellings
        assert "inside this repository" in run(repo, base / "REPO/DATA").stderr
    assert (files(repo), files(project)) == before


@writes
def test_relative_destination_ignores_cdpath(repo):
    base = repo.parent
    (base / "other/disk").mkdir(parents=True)
    (base / "other/jobs").mkdir()
    (base / "other/data/macro").mkdir(parents=True)
    result = subprocess.run(
        ["/bin/bash", "jobs/backup.sh", "../disk"],
        cwd=repo,
        env=os.environ
        | {"PATH": f"{base / 'tools'}:{os.environ['PATH']}", "CDPATH": str(base / "other")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    copied = files(base / "disk/finqc-backup")
    assert {k: v for k, v in copied.items() if k.startswith("data/")} == KEPT
    assert "inside this repository" in run(repo, ".", cwd=repo / "data").stderr


def test_unreadable_private_folders_are_not_named(repo):
    disk = repo.parent / "disk"
    folder = repo / "data/private/secret-folder"
    folder.mkdir()
    folder.chmod(0)
    try:
        for args in (("--private", "--list"), ("--private", disk)):
            result = run(repo, *args)
            assert result.returncode == 1 and "private directory" in result.stderr
            assert "secret" not in result.stdout + result.stderr
    finally:
        folder.chmod(0o700)
    (repo / "data/private/secret-link").symlink_to(repo)
    result = run(repo, "--private", disk)
    assert result.returncode == 1 and "private directory" in result.stderr
    assert "secret" not in result.stdout + result.stderr
    assert not list(disk.iterdir())


@writes
def test_runs_in_the_same_second_keep_every_version(repo):
    disk = repo.parent / "disk"
    clock = repo.parent / "tools/date"
    clock.write_text("#!/bin/sh\necho 20260101T000000Z\n")
    clock.chmod(0o755)
    log = "data/market/us/updates.jsonl"
    for text in ("a", "bb", "ccc"):
        (repo / log).write_text(text)
        result = run(repo, disk)
        assert result.returncode == 0, result.stderr
    out = files(disk / "finqc-backup")
    assert out[log] == "ccc"
    assert sorted(v for k, v in out.items() if k.startswith("replaced/")) == ["a", "bb"]
    assert len([k for k in out if k.startswith("manifests/")]) == 3


@writes
def test_two_backups_do_not_share_a_destination(repo):
    disk = repo.parent / "disk"
    assert run(repo, disk).returncode == 0
    before = files(disk)
    holder = subprocess.Popen(
        ["lockf", "-k", str(disk / "finqc-backup/.lock"), "sh", "-c", "echo held; read _"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    try:
        assert holder.stdout.readline() == b"held\n"
        result = run(repo, disk)
        assert result.returncode == 1 and "another backup" in result.stderr
    finally:
        holder.communicate(b"\n")
    assert files(disk) == before
    assert run(repo, disk).returncode == 0
