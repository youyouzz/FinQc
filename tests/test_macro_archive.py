"""Macro position archive: every run is a new MD + JSON pair, published atomically, never overwriting.

Offline: toy factor sets stand in for the real regions (no network, no `data/`)."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from finqc.features import macro_position as mp
from finqc.research import macro_position as report

ASOF = "2015-06-17"


def _loader(series: pd.Series):
    def load(asof: pd.Timestamp) -> mp.Obs:
        part = series[series.index <= asof]
        return mp.Obs(part, pd.Series(part.index, index=part.index), "D")

    return load


def _toy(name: str, seed: int) -> mp.FactorSet:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2000-01-03", periods=4500)
    series = pd.Series(np.cumsum(rng.normal(0, 0.05, len(idx))), index=idx)
    key = f"{name}_x"
    factor = mp.Factor(f"{name}_level", "1", f"{name}_p", f"{name} level", "", (key,),
                       lambda c: c.known(key))
    return mp.FactorSet(
        inputs=(), factors=(factor,),
        pillars={f"{name}_p": mp.Pillar(f"{name}_p", f"{name} toy", "pillar", "high", "low",
                                        region=name)},
        loaders={key: _loader(series)},
    )


@pytest.fixture(autouse=True)
def toy_regions(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real region names resolve to toy sets, so the default CLI runs offline."""
    for i, name in enumerate(report.DEFAULT_REGIONS):
        monkeypatch.setitem(report.REGIONS, name, _toy(name, i))


def _files(path: Path) -> dict[str, bytes]:
    return {str(p.relative_to(path)): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}


def _check_pair(run: report.ArchivedReport, scope: str) -> None:
    assert run.path.name == run.run_id and run.path.parent.name == scope
    assert run.path.parent.parent.name == ASOF
    manifest = json.loads(run.manifest.read_text(encoding="utf-8"))
    assert manifest["scope"] == scope and manifest["run_id"] == run.run_id
    assert manifest["asof"] == ASOF and manifest["version"] == report.VERSION
    for name, digest in manifest["files"].items():
        assert hashlib.sha256((run.path / name).read_bytes()).hexdigest() == digest
    data = json.loads(run.json.read_text(encoding="utf-8"))
    assert data["asof"] == ASOF and "+".join(data["regions"]) == scope
    assert f"宏观位置 as-of {ASOF}" in run.md.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------------------------
# region scope


def test_regions_are_normalised_to_one_scope() -> None:
    assert report.normalize_regions(" INTL, us,us,,cnhk ") == ("us", "cnhk", "intl")
    assert report.scope_name(["intl", "us"]) == report.scope_name("us,intl") == "us+intl"
    for bad in ("", ",", "us,../x", "mars"):
        with pytest.raises(ValueError):
            report.normalize_regions(bad)


# ---------------------------------------------------------------------------------------------
# CLI: default, region, rerun


def test_default_run_writes_one_pair_and_keeps_legacy_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "reports" / "macro_position"
    out.mkdir(parents=True)
    legacy = {out / f"{ASOF}.md": b"old md", out / f"{ASOF}.json": b"{}"}
    for p, b in legacy.items():
        p.write_bytes(b)

    assert report.main(["--asof", ASOF, "--root", str(tmp_path)]) == 0
    (run,) = report.archived(out)
    _check_pair(run, "us+cnhk+intl")
    assert f"wrote {run.md} and {run.json}" in capsys.readouterr().out
    assert all(p.read_bytes() == b for p, b in legacy.items())  # earlier flat files untouched
    assert report.latest(out, ASOF, "intl,cnhk,us") == run


def test_same_day_other_regions_and_reruns_do_not_overwrite(tmp_path: Path) -> None:
    out = tmp_path / "mp"
    base = ["--asof", ASOF, "--root", str(tmp_path), "--out", str(out)]
    assert report.main(base) == 0
    first = _files(out)
    assert report.main([*base, "--regions", "us"]) == 0
    assert report.main([*base, "--regions", "intl,us"]) == 0
    assert report.main([*base, "--regions", "us,intl"]) == 0  # rerun of the same scope

    after = _files(out)
    assert {k: after[k] for k in first} == first  # nothing published earlier changed
    runs = report.archived(out, ASOF)
    assert [r.scope for r in runs].count("us+intl") == 2
    assert sorted({r.scope for r in runs}) == ["us", "us+cnhk+intl", "us+intl"]
    assert len({r.path for r in runs}) == 4
    for r in runs:
        _check_pair(r, r.scope)
    assert [r.run_id for r in report.archived(out, ASOF, "us,intl")] == sorted(
        r.run_id for r in runs if r.scope == "us+intl"
    )
    assert report.latest(out, "2015-06-18") is None


def test_unknown_region_is_a_usage_error(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        report.main(["--asof", ASOF, "--root", str(tmp_path), "--regions", "us,mars"])
    assert not (tmp_path / "reports").exists()


# ---------------------------------------------------------------------------------------------
# failures


def test_failed_build_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("build failed")

    monkeypatch.setattr(report, "build", boom)
    with pytest.raises(RuntimeError):
        report.main(["--asof", ASOF, "--root", str(tmp_path)])
    assert not (tmp_path / "reports").exists()


def test_failed_write_leaves_no_partial_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rep = report.build(ASOF, ["us"], root=tmp_path)
    ok = report.archive(rep, tmp_path)
    real = report._write_new
    calls = {"n": 0}

    def flaky(path: Path, text: str) -> str:
        calls["n"] += 1
        if calls["n"] == 2:  # the JSON, after the MD is already on disk
            raise OSError("disk full")
        return real(path, text)

    monkeypatch.setattr(report, "_write_new", flaky)
    with pytest.raises(OSError, match="disk full"):
        report.archive(rep, tmp_path)
    assert [p.name for p in (tmp_path / ASOF / "us").iterdir()] == [ok.run_id]
    assert report.archived(tmp_path) == [ok]


def test_run_id_collision_never_replaces_a_published_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rep = report.build(ASOF, ["us"], root=tmp_path)
    now = datetime(2026, 12, 24, 1, 2, 3, 456789, tzinfo=UTC)
    monkeypatch.setattr(report.secrets, "token_hex", lambda n: "deadbeef")
    first = report.archive(rep, tmp_path, now=now)
    assert first.run_id == "20261224T010203456789Z-deadbeef"
    before = _files(first.path)
    with pytest.raises(FileExistsError):
        report.archive(rep, tmp_path, now=now)
    assert _files(first.path) == before
    assert [p.name for p in first.path.parent.iterdir()] == [first.run_id]


def test_incomplete_and_temporary_runs_are_not_listed(tmp_path: Path) -> None:
    rep = report.build(ASOF, ["us"], root=tmp_path)
    ok = report.archive(rep, tmp_path)
    (ok.path.parent / ".tmp-20261224T000000000000Z-00000000").mkdir()
    half = ok.path.parent / "20261224T000000000000Z-11111111"
    half.mkdir()
    (half / report.REPORT_MD).write_text("x", encoding="utf-8")
    assert report.archived(tmp_path) == [ok]


# ---------------------------------------------------------------------------------------------
# symlinks


def test_symlinked_archive_dirs_are_refused(tmp_path: Path) -> None:
    rep = report.build(ASOF, ["us"], root=tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    os.symlink(elsewhere, out / ASOF)
    with pytest.raises(OSError, match="symlink"):
        report.archive(rep, out)
    assert list(elsewhere.iterdir()) == []

    out2 = tmp_path / "out2"
    (out2 / ASOF).mkdir(parents=True)
    os.symlink(elsewhere, out2 / ASOF / "us")
    with pytest.raises(OSError, match="symlink"):
        report.archive(rep, out2)
    assert list(elsewhere.iterdir()) == []
    assert report.archived(out) == [] and report.archived(out2) == []


def test_write_new_does_not_follow_a_planted_symlink(tmp_path: Path) -> None:
    target = tmp_path / "target.md"
    target.write_text("keep", encoding="utf-8")
    link = tmp_path / "report.md"
    os.symlink(target, link)
    with pytest.raises(FileExistsError):
        report._write_new(link, "overwrite")
    assert target.read_text(encoding="utf-8") == "keep"


def test_symlinked_base_out_is_allowed(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    os.symlink(real, tmp_path / "link")
    run = report.archive(report.build(ASOF, ["us"], root=tmp_path), tmp_path / "link")
    assert (real / ASOF / "us" / run.run_id / report.REPORT_JSON).is_file()


# ---------------------------------------------------------------------------------------------
# concurrency


def test_concurrent_runs_of_one_scope_all_publish(tmp_path: Path) -> None:
    rep = report.build(ASOF, ["us", "intl"], root=tmp_path)
    fixed = datetime(2026, 12, 24, tzinfo=UTC)  # same timestamp: only the token separates them
    start = threading.Barrier(8)

    def work() -> report.ArchivedReport:
        start.wait()
        return report.archive(rep, tmp_path, now=fixed)

    with ThreadPoolExecutor(8) as pool:
        runs = [f.result() for f in [pool.submit(work) for _ in range(8)]]
    assert len({r.path for r in runs}) == 8
    assert sorted(report.archived(tmp_path, ASOF, "intl,us"), key=lambda r: r.run_id) == sorted(
        runs, key=lambda r: r.run_id
    )
    for r in runs:
        _check_pair(r, "us+intl")
    leftovers = [p.name for p in (tmp_path / ASOF / "us+intl").iterdir() if p.name.startswith(".")]
    assert leftovers == []
