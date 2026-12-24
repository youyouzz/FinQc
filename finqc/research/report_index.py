"""Shared, read-only index over immutable research artifacts. No central database or private export."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from finqc.features import pit
from finqc.research.archive import LOCAL, private_dir

VERSION = "report-index@1"
CHINA = "china-macro"
POSITION = "macro-position"
LONG_TERM = "long-term-investment"
_FIELDS = (
    "schema",
    "skill",
    "ref",
    "run_id",
    "scope",
    "as_of",
    "created_at",
    "version",
    "files",
    "subjects",
    "coverage",
    "events",
    "historical",
)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _checksum(record: dict) -> str:
    """Catch damage to event and coverage metadata, in addition to the file checks in PIT."""
    return digest(json.dumps({k: record[k] for k in _FIELDS}, sort_keys=True))


def manifest(
    skill: str,
    run_id: str,
    scope: str,
    as_of: str,
    created: datetime,
    version: str,
    files: dict[str, str],
    subjects: list[str],
    events: list[dict],
    *,
    historical: bool | None = None,
    coverage: list[str] | None = None,
) -> dict[str, Any]:
    """Use the same citation fields for all skills. Private metadata stays in its packet."""
    if created.utcoffset() is None:
        raise ValueError("report creation time needs a timezone")
    if historical is None:
        historical = as_of != created.astimezone(LOCAL).date().isoformat()
    record = {
        "schema": VERSION,
        "skill": skill,
        "ref": f"{skill}:{run_id}",
        "run_id": run_id,
        "scope": scope,
        "as_of": as_of,
        "created_at": created.isoformat(),
        "version": version,
        "files": files,
        "subjects": sorted(set(subjects)),
        "coverage": sorted(set(coverage if coverage is not None else subjects)),
        "events": events,
        "historical": historical,
    }
    return {**record, "record_sha256": _checksum(record)}


def _candidates(root: Path, include_research: bool):
    """Only known layouts. Never follow a symlink during discovery, including intermediate dirs."""

    def matching(folder: Path, pattern: str):
        if not folder.is_symlink() and folder.is_dir():
            for p in folder.glob(pattern):
                if not p.is_symlink():
                    yield p

    reports = root / "reports"
    if not root.is_symlink() and not reports.is_symlink():
        for cn in matching(reports, "china_macro"):
            for sub in ("reports", "modules"):
                for path in matching(cn / sub, "*.json"):
                    yield CHINA, path.stem, path, (path.with_suffix(".md").name,)
        for folder in matching(reports, "macro_position"):
            for day in matching(folder, "????-??-??"):
                for scope in matching(day, "*"):
                    for run in matching(scope, "????????T*Z-????????"):
                        yield (
                            POSITION,
                            run.name,
                            run / "manifest.json",
                            ("report.md", "report.json"),
                        )
    if include_research:
        if root.resolve() != pit.DATA.resolve() or root.is_symlink():
            raise PermissionError(
                "private research is available only in this local project"
            )
        private_dir("research", create=False)
        folder = root / "private" / "research"
        for run in matching(folder, "????????T??????-research"):
            yield (
                LONG_TERM,
                run.name,
                run / "snapshot.private.json",
                ("report.private.md",),
            )


def query(
    root: Path,
    when: datetime,
    *,
    include_research: bool = False,
    subject: str | None = None,
    skill: str | None = None,
) -> list[dict]:
    """Latest first. Corrupt/unpublished reports cannot supply evidence to another report."""
    if when.utcoffset() is None:
        raise ValueError("index cutoff needs a timezone")
    result = []
    for kind, run, path, files in _candidates(root, include_research):
        if skill and kind != skill:
            continue
        try:
            meta = pit.report_record(path, when, root=root, files=files)
            if not meta or meta.get("schema") != VERSION or meta.get("skill") != kind:
                continue
            if meta.get("ref") != f"{kind}:{run}" or meta.get("run_id") != run:
                continue
            if meta.get("record_sha256") != _checksum(meta):
                continue
            if kind == POSITION and (
                path.parents[2].name != meta["as_of"]
                or path.parents[1].name != meta["scope"]
            ):
                continue
            if subject and subject not in meta["subjects"]:
                continue
            if not isinstance(meta.get("subjects"), list) or not isinstance(
                meta.get("events"), list
            ):
                continue
            result.append(
                {**meta, "path": str(path.with_name(files[0]).relative_to(root))}
            )
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            continue
    return sorted(
        result,
        key=lambda r: (datetime.fromisoformat(r["created_at"]), r["ref"]),
        reverse=True,
    )


def citation(record: dict) -> dict:
    """Freeze source identity and hashes, without copying report contents."""
    return {
        k: record[k]
        for k in (
            "ref",
            "skill",
            "scope",
            "as_of",
            "created_at",
            "version",
            "historical",
            "record_sha256",
            "path",
            "files",
        )
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=pit.DATA)
    parser.add_argument("--skill", choices=(CHINA, POSITION, LONG_TERM))
    parser.add_argument("--subject")
    parser.add_argument("--as-of", help="ISO cutoff including timezone")
    parser.add_argument(
        "--include-research",
        action="store_true",
        help="explicitly include local research packets",
    )
    parser.add_argument("--ref", help="show one verified report and its events")
    args = parser.parse_args()
    try:
        when = datetime.fromisoformat(args.as_of) if args.as_of else datetime.now(LOCAL)
        rows = query(
            args.root,
            when,
            include_research=args.include_research,
            subject=args.subject,
            skill=args.skill,
        )
    except (ValueError, PermissionError) as exc:
        parser.error(str(exc))
    output = (
        [r for r in rows if r["ref"] == args.ref]
        if args.ref
        else [citation(r) for r in rows]
    )
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
