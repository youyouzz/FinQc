"""One-time, offline import of an exported public bulletin database. Never edits the source."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory

from finqc.features import pit
from finqc.ingest.china import sqlite_v1, storage
from finqc.ingest.china.legacy import export_definitions, read_export, read_reported
from finqc.ingest.china.storage import LOCAL


def migrate(path: Path, root: Path) -> dict:
    """Check every edition, check time and point forecast through the new readers before publishing."""
    root = storage.data_root(root)
    with storage.lock(root):
        return _migrate(path, root)


def _migrate(path: Path, root: Path) -> dict:
    destination = storage.folder(root)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"目标已存在，拒绝覆盖 {destination}")
    when = datetime.now(LOCAL)
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected an exported database file")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    versions, state, forecasts = read_export(path, when)
    reported = read_reported(path, versions)
    # Formerly valid feeds and fields keep their stored meaning; nothing else is accepted.
    specs = export_definitions()
    with TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp)
        store = storage.folder(stage)
        count = 0
        for feed, rows in groupby(versions, key=lambda r: r["feed"]):
            snapshot: dict = {}
            for stamp, batch in groupby(rows, key=lambda r: r["seen"]):
                for row in batch:
                    snapshot[row["period"]] = row
                storage.write_vintage(
                    stage, feed, specs[feed], snapshot, datetime.fromisoformat(stamp)
                )
                count += 1
        storage.write_json(store / "checks.json", state)
        storage.write_json(
            store / "imported_forecasts.json", {"forecasts": forecasts}, exclusive=True
        )
        if reported is not None:
            storage.write_json(store / "reported.json", reported, exclusive=True)
        restored = [
            r
            for feed in sorted({r["feed"] for r in versions})
            for r in pit.china_versions(feed, when, root=stage)
        ]
        if sorted(restored, key=lambda r: (r["feed"], r["id"])) != sorted(
            versions, key=lambda r: (r["feed"], r["id"])
        ):
            raise ValueError("公报版本核对失败")
        if (
            storage.check_state(stage) != state
            or pit.china_forecasts(when, root=stage, ledger=stage / "ledger")
            != forecasts
            or (
                reported is not None
                and json.loads((store / "reported.json").read_text(encoding="utf-8"))
                != reported
            )
        ):
            raise ValueError("检查记录或历史预测核对失败")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("旧库在导入过程中发生变化，请使用停止写入后的备份")
        result = {
            "format": storage.VERSION,
            "source_format": sqlite_v1.VERSION,
            "source_sha256": digest,
            "imported_at": when.isoformat(),
            "releases": len(versions),
            "vintages": count,
            "observations": sum(len(r["values"]) for r in versions),
            "checks": sum(len(v) for v in state["checks"].values()),
            "forecasts": len(forecasts),
            "reported": reported is not None,
        }
        storage.write_json(store / "import.json", result, exclusive=True)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        store.rename(destination)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--data-dir", type=Path, default=storage.DEFAULT_ROOT)
    args = parser.parse_args()
    print(json.dumps(migrate(args.database, args.data_dir), ensure_ascii=False))
