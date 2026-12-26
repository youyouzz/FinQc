"""Official Chinese macro sources: NBS, customs (via NBS), PBC, MOF and SAFE.

Migrated from PersonalAgent `sources/macro/` and the feed registry of
`skills/macro-analysis/scripts/macro.py`.

Each source module exposes `FEEDS` (feed id -> spec) and `fetch(feed_id, start, end, get)`.
A spec has `freq` ("D", "M", "Q" or "Y"), `fields` (key -> (label, unit, module)) and,
where relevant, `lag`, `history`, `skip_months`, `optional`, `since` (field -> first period
that has it) and `retain_from`. `fetch` filters by observation period end
(`start <= period end <= end`, both `date`) and yields `dict(period, published, url, values)`;
`get` is a callable such as `web.Client()`.
Storage and scheduling live elsewhere; these modules only download and parse.
"""

from __future__ import annotations

from typing import Any

from . import customs, mof, nbs, nbs_industry, nbs_property, pbc, safe, web

SOURCES = (safe, mof, pbc, nbs, customs, nbs_property, nbs_industry)
FEEDS: dict[str, dict[str, Any]] = {
    k: dict(spec, fetch=source.fetch)
    for source in SOURCES
    for k, spec in source.FEEDS.items()
}
MODULES = sorted(
    {field[2] for spec in FEEDS.values() for field in spec["fields"].values()}
)


def select(names: str | None) -> dict[str, dict[str, Any]]:
    """Feeds that publish any field in the comma-separated modules; all feeds for None."""
    if names is None:
        return FEEDS
    wanted = set(names.split(","))
    if wanted - set(MODULES):
        raise ValueError("未知模块，可选 " + ", ".join(MODULES))
    return {
        k: spec
        for k, spec in FEEDS.items()
        if any(f[2] in wanted for f in spec["fields"].values())
    }


__all__ = [
    "FEEDS",
    "MODULES",
    "SOURCES",
    "customs",
    "mof",
    "nbs",
    "nbs_industry",
    "nbs_property",
    "pbc",
    "safe",
    "select",
    "web",
]
