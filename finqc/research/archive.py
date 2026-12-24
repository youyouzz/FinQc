"""Local-only archives. Keep user input, account data and generated files out of Git."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from finqc.features import pit

LOCAL = ZoneInfo("Asia/Shanghai")


def private_dir(name: str, *, create: bool = True) -> Path:
    if name not in {"household", "research"}:
        raise ValueError("unknown archive")
    base = pit.DATA / "private"
    folder = base / name
    if any(p.is_symlink() for p in (pit.DATA, base, folder)):
        raise PermissionError("refusing linked data directory")
    subprocess.run(["git", "check-ignore", "-q", str(folder / "probe")], check=True)
    if subprocess.check_output(["git", "ls-files", "--", str(base)]):
        raise PermissionError("private files in index")
    for path in (base, folder):
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        elif not path.exists():
            break
        if path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
            raise PermissionError("private directory requires owner-only permissions")
    return folder


def records(
    folder: Path, kind: str, when: datetime
) -> Iterator[tuple[Path, dict[str, Any]]]:
    """Yield available packets newest first without descending into linked directories."""
    for packet in sorted(folder.glob(f"????????T??????-{kind}"), reverse=True):
        if packet.is_symlink() or not packet.is_dir():
            continue
        path = packet / "snapshot.private.json"
        if path.is_symlink():
            raise PermissionError("refusing linked snapshot")
        if path.is_file() and path.stat().st_mtime <= when.timestamp():
            yield path, pit.local_record(path, when)


def previous(folder: Path, kind: str, when: datetime) -> dict[str, Any] | None:
    return next((record for _, record in records(folder, kind, when)), None)


def publish(
    folder: Path, kind: str, when: datetime, snapshot: dict, report: str
) -> Path:
    """Make the matched pair visible in one rename. A same-second collision fails closed."""
    target = folder / f"{when.astimezone(LOCAL):%Y%m%dT%H%M%S}-{kind}"
    stage = Path(tempfile.mkdtemp(dir=folder))
    try:
        payload = dict(
            snapshot,
            as_of=when.astimezone(LOCAL).date().isoformat(),
            created_at=when.isoformat(),
        )
        if kind == "research" and "subjects" in snapshot.get("research", {}):
            from finqc.research import report_index

            payload["manifest"] = report_index.manifest(
                report_index.LONG_TERM,
                target.name,
                "research",
                payload["as_of"],
                when,
                "long-term-packet@2",
                {"report.private.md": report_index.digest(report + "\n")},
                snapshot["research"]["subjects"],
                snapshot["research"]["events"],
            )
        for name, text in (
            (
                "snapshot.private.json",
                json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False),
            ),
            ("report.private.md", report),
        ):
            path = stage / name
            with path.open("x", encoding="utf-8") as handle:
                path.chmod(0o600)
                handle.write(text + "\n")
        stage.rename(target)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return target / "report.private.md"
