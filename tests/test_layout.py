"""Enforce the package layout described in AGENTS.md.

1. Only `finqc.engine` and `finqc.ingest` import `trademaster`.
2. Layers import only from their own layer or a lower one:
   ingest < features < models < strategies < engine < research < ai.
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "finqc"
LAYERS = [
    "ingest",
    "features",
    "models",
    "strategies",
    "engine",
    "research",
    "ai",
]
ENGINE_GATEWAYS = {"engine", "ingest"}


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.append(node.module)
    return names


def _modules() -> list[tuple[str, Path]]:
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        parts = path.relative_to(PACKAGE).parts
        if len(parts) > 1:
            found.append((parts[0], path))
    return found


def test_every_subpackage_is_a_known_layer() -> None:
    unknown = {layer for layer, _ in _modules()} - set(LAYERS)
    assert not unknown, f"add {sorted(unknown)} to LAYERS in AGENTS.md and this test"


def test_project_skills_share_one_source() -> None:
    root = PACKAGE.parent
    for provider in (".agents", ".claude"):
        assert (root / provider / "skills").samefile(root / "skills")
    for name in ("long-term-investment", "macro-position", "china-macro"):
        assert (root / "skills" / name / "SKILL.md").is_file()


def test_only_gateways_import_trademaster() -> None:
    offenders = [
        f"{path.relative_to(PACKAGE.parent)} imports {name}"
        for layer, path in _modules()
        if layer not in ENGINE_GATEWAYS
        for name in _imports(path)
        if name == "trademaster" or name.startswith("trademaster.")
    ]
    assert not offenders, "\n".join(offenders)


def test_layers_import_downward_only() -> None:
    offenders = []
    for layer, path in _modules():
        for name in _imports(path):
            parts = name.split(".")
            if parts[0] != "finqc" or len(parts) < 2 or parts[1] not in LAYERS:
                continue
            target = parts[1]
            if LAYERS.index(target) > LAYERS.index(layer):
                offenders.append(
                    f"{path.relative_to(PACKAGE.parent)} ({layer}) imports {name}"
                )
    assert not offenders, "\n".join(offenders)
