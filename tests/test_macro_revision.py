"""Panels sharing a stored column replay a past day from the same vintage (macro_inputs@7)."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import pandas as pd
import pytest

from finqc.features import macro_inputs as mi
from finqc.features import macro_position_cnhk as cnhk
from finqc.features import macro_position_intl as intl
from finqc.features import macro_position_us as us
from finqc.features.macro_position import Context, Input

FIRST, REVISED = "20260215T120000Z", "20260415T120000Z"
CATALOG = {raw.key: raw for raw in vars(mi).values() if isinstance(raw, mi.Raw)}
PANELS = {"us": us.INPUTS, "cnhk": cnhk.INPUTS, "intl": intl.INPUTS}


def _store(root: Path, raw: mi.Raw) -> None:
    """A first print of 100 and a later vintage revising it to 105."""
    folder = root / "macro" / raw.source / raw.series
    folder.mkdir(parents=True, exist_ok=True)
    for stamp, value in ((FIRST, 100.0), (REVISED, 105.0)):
        frame = pd.DataFrame({"date": [pd.Timestamp("2025-01-01").date()], raw.column: [value]})
        frame.to_parquet(folder / f"{stamp}.parquet", index=False)


def _read(spec: Input, root: Path, asof: str) -> tuple[float, object, object]:
    ctx = Context((spec,), asof, root=root, loaders={})
    value = float(ctx.obs(spec.key).values.iloc[-1])
    return value, ctx.meta[spec.key]["vintage"], ctx.meta[spec.key]["hindsight"]


def _shared() -> dict[str, list[tuple[str, Input]]]:
    users: dict[str, list[tuple[str, Input]]] = defaultdict(list)
    for panel, inputs in PANELS.items():
        for spec in inputs:
            key = f"{spec.source}/{spec.series}/{spec.column}"
            if key in CATALOG:
                users[key].append((panel, spec))
    return users


def test_broad_dollar_reads_the_first_print_in_both_panels(tmp_path: Path) -> None:
    _store(tmp_path, mi.USD_BROAD)
    specs = {i.key: i for i in (*us.INPUTS, *cnhk.INPUTS)}
    for key in ("usd", "cnhk_usd_broad"):
        assert _read(specs[key], tmp_path, "2026-03-01") == (100.0, f"{FIRST}.parquet", False)
        # No vintage fetched by then: the earliest file, flagged in both panels.
        assert _read(specs[key], tmp_path, "2026-02-10") == (100.0, f"{FIRST}.parquet", True)


@pytest.mark.parametrize("key", sorted(_shared()))
def test_every_shared_column_replays_one_vintage(tmp_path: Path, key: str) -> None:
    raw = CATALOG[key]
    _store(tmp_path, raw)
    expected = (100.0, f"{FIRST}.parquet") if raw.revised else (105.0, f"{REVISED}.parquet")
    for panel, spec in _shared()[key]:
        value, vintage, hindsight = _read(spec, tmp_path, "2026-03-01")
        assert (value, vintage) == expected, (panel, spec.key)
        assert not hindsight
