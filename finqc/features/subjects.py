"""Research subject catalog shared by the china-macro, macro-position and long-term skills.

One flat `{id: subject}` map over everything a report or a tracked thesis may refer to.
Nothing here is hand-copied: every subject below is derived from the module that owns it.

| id | kind | owner |
|---|---|---|
| `sec:<symbol>`, `shfe:<code>`, `wb:<code>`, ... | instrument kinds | `instruments.resolve` (unchanged) |
| `cn:<feed>.<field>` | `china_release` | `finqc.ingest.china.FEEDS` |
| `factor:<factor id>` | `macro_factor` | the three `macro_position_*.FACTOR_SET`s; `version` kept apart |
| `raw:<source>.<series>.<column>` | `raw_series` | shared stored columns of `macro_inputs` |
| `benchmark:<key>` | `benchmark` | `instruments.benchmarks` |
| `topic:cn_<module>`, `topic:global_rates`, `topic:us_fiscal` | `topic` | China releases and `macro_watch.TOPICS` |
| `topic:<name>`, `industry:<name>` | `topic`, `industry` | local additions (`local=`), never in Git |

Links follow the stored column, `<source>/<series>/<column>`: a factor relates to the raw
series it reads (or to the instrument storing that series), an official release to the vendor
series it is checked against (`china_macro.PAIRS`), and through it directly to the factors
reading that vendor series. Instruments keep their own links and gain their benchmark.
Every link is symmetric. A raw column used by one consumer only stays a string in the
consumer's `inputs`.

The catalog reads no observations and schedules nothing: it is metadata for reports and
tracking ids. Prices stay with `instruments.groups_for_prices`, data behind `pit`.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Mapping
from functools import cache
from types import ModuleType
from typing import Any

from finqc.features import (
    china_macro,
    instruments,
    macro_position_cnhk,
    macro_position_intl,
    macro_position_us,
    macro_watch,
)
from finqc.features import macro_inputs as mi
from finqc.features.macro_position import MarketColumn
from finqc.ingest.china import FEEDS

VERSION = "subjects@2"
GENERATED_KINDS = ("china_release", "macro_factor", "raw_series", "benchmark", "topic")
LOCAL_KINDS = ("topic", "industry")
KINDS = (*instruments.KINDS, *GENERATED_KINDS, "industry")
#: Namespaces this module owns. A registry row or a local entry may not use them.
RESERVED = ("cn", "factor", "raw", "benchmark")
FACTOR_SETS: tuple[tuple[str, ModuleType], ...] = (
    ("us", macro_position_us),
    ("cnhk", macro_position_cnhk),
    ("intl", macro_position_intl),
)
CHINA_SOURCE = "cn_official"
MODULE_NAMES = {
    "debt": "中国地方债",
    "economy": "中国经济增长",
    "employment": "中国就业",
    "fiscal": "中国财政",
    "forex": "中国外汇",
    "income": "中国居民收入与消费",
    "money": "中国货币信用",
    "population": "中国人口结构",
    "prices": "中国物价",
    "property": "中国房地产",
    "tax": "中国税收",
    "trade": "中国对外贸易",
}
_ID = re.compile(r"^[a-z][a-z0-9_]*:[^\s:/\\]+$")
_LOCAL_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_LOCAL_FIELDS = {"id", "name", "kind", "parent", "related", "tags", "aliases", "note"}


def china_id(feed: str, field: str) -> str:
    """`cn:<feed>.<field>` for a field of `finqc.ingest.china.FEEDS`."""
    if feed not in FEEDS or field not in FEEDS[feed]["fields"]:
        raise KeyError(f"unknown China release field {feed}.{field}")
    return f"cn:{feed}.{field}"


def factor_id(fid: str) -> str:
    """`factor:<fid>`. The id carries no version: pass `Factor.id`, not `Factor.key`."""
    if (
        not isinstance(fid, str)
        or "@" in fid
        or not re.fullmatch(r"[a-z][a-z0-9_]*", fid)
    ):
        raise ValueError(
            f"factor id must be a bare Factor.id without @version: {fid!r}"
        )
    return f"factor:{fid}"


def raw_id(source: str, series: str, column: str = "value") -> str:
    """`raw:<source>.<series>.<column>` for a stored macro column."""
    parts = (source, series, column)
    if not all(
        isinstance(p, str) and p and not re.search(r"[\s:./\\]", p) for p in parts
    ):
        raise ValueError(f"invalid stored column {parts!r}")
    return "raw:" + ".".join(parts)


def benchmark_id(key: str) -> str:
    return f"benchmark:{key}"


def _check_id(sid: Any, where: str) -> str:
    if not isinstance(sid, str) or not _ID.fullmatch(sid):
        raise ValueError(f"{where}: invalid subject id {sid!r}")
    return sid


def _link(cat: dict[str, dict[str, Any]], a: str, b: str) -> None:
    if a == b:
        raise ValueError(f"{a}: a subject cannot relate to itself")
    for x, y in ((a, b), (b, a)):
        if y not in cat[x]["related"]:
            cat[x]["related"].append(y)


def _add(cat: dict[str, dict[str, Any]], row: dict[str, Any]) -> None:
    sid = _check_id(row["id"], "catalog")
    if sid in cat:
        raise ValueError(f"duplicate subject id {sid}")
    row.setdefault("symbol", None)
    row.setdefault("related", [])
    cat[sid] = row


def _raw_specs() -> dict[str, mi.Raw]:
    """Shared stored columns by key. Two constants on one column must agree on the unit."""
    out: dict[str, mi.Raw] = {}
    for value in vars(mi).values():
        if isinstance(value, mi.Raw):
            old = out.setdefault(value.key, value)
            if old.unit != value.unit:
                raise ValueError(f"{value.key}: conflicting units in macro_inputs")
    return out


def _raw_names() -> dict[str, list[str]]:
    names: dict[str, list[str]] = {}
    for name, value in vars(mi).items():
        if isinstance(value, mi.Raw):
            names.setdefault(value.key, []).append(name)
    return names


@cache
def _generated() -> dict[str, dict[str, Any]]:
    """Subjects that do not depend on the instrument registry, cached; callers copy."""
    cat: dict[str, dict[str, Any]] = {}
    names = _raw_names()
    for key, raw in _raw_specs().items():
        _add(
            cat,
            {
                "id": raw_id(raw.source, raw.series, raw.column),
                "name": key,
                "kind": "raw_series",
                "series": key,
                "source": raw.source,
                "unit": raw.unit or None,
                "aliases": names[key],
            },
        )
    for module in sorted(
        {f[2] for spec in FEEDS.values() for f in spec["fields"].values()}
    ):
        _add(
            cat,
            {
                "id": f"topic:cn_{module}",
                "name": MODULE_NAMES.get(module, module),
                "kind": "topic",
                "module": module,
            },
        )
    for feed, spec in FEEDS.items():
        for field, (label, unit, module) in spec["fields"].items():
            sid = china_id(feed, field)
            _add(
                cat,
                {
                    "id": sid,
                    "name": label,
                    "kind": "china_release",
                    "unit": unit or None,
                    "source": CHINA_SOURCE,
                    "series": f"{CHINA_SOURCE}/{feed}/{field}",
                    "feed": feed,
                    "field": field,
                    "freq": spec["freq"],
                    "module": module,
                },
            )
            _link(cat, sid, f"topic:cn_{module}")
    for topic, title in macro_watch.TOPICS.items():
        if topic not in cat:
            _add(cat, {"id": topic, "name": title, "kind": "topic"})
    for market in macro_watch.MARKETS.values():
        for raw in market.inputs:
            _link(cat, market.topic, raw_id(raw.source, raw.series, raw.column))
    for field in macro_watch.FIELDS["pbc_money"]:
        _link(
            cat,
            macro_watch.official_topic("pbc_money", field),
            china_id("pbc_money", field),
        )
    for feed, definitions in macro_watch.CALCULATIONS.items():
        for _, _, topic, left, right, _ in definitions:
            for field in (left, right):
                _link(cat, topic, china_id(feed, field))
    for feed, field, vendor, _ in china_macro.PAIRS:
        sid = china_id(feed, field)
        rid = raw_id(vendor.source, vendor.series, vendor.column)
        cat[sid]["compare"] = rid
        _link(cat, sid, rid)
    for region, module in FACTOR_SETS:
        fs = module.FACTOR_SET
        inputs = {i.key: i for i in fs.inputs}
        for factor in fs.factors:
            stored: list[str] = []
            for key in factor.inputs:
                src = inputs.get(key)
                if src is not None:
                    stored.append(f"{src.source}/{src.series}/{src.column}")
                    continue
                loader = fs.loaders.get(key)
                if isinstance(loader, MarketColumn):
                    stored.append(f"market/{loader.market}/{loader.column}")
                elif loader is None:
                    raise ValueError(f"{factor.key}: unknown input {key}")
            pillar = fs.pillars.get(factor.pillar)
            _add(
                cat,
                {
                    "id": factor_id(factor.id),
                    "name": factor.label,
                    "kind": "macro_factor",
                    "unit": factor.unit or None,
                    "version": factor.version,
                    "key": factor.key,
                    "factor_set": region,
                    "pillar": factor.pillar,
                    "region": pillar.region if pillar else None,
                    "direction": factor.direction,
                    "inputs": list(dict.fromkeys(stored)),
                },
            )
    return cat


def _instrument_rows(
    registry: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for key, row in registry.items():
        if not isinstance(row, Mapping):
            raise TypeError(f"registry[{key!r}] must be a resolved instrument row")
        sid = _check_id(row.get("id"), f"registry[{key!r}]")
        if sid != key or sid.split(":", 1)[0] in RESERVED or sid.startswith("topic:"):
            raise ValueError(
                f"registry[{key!r}]: id must equal the key, outside {RESERVED}"
            )
        if not row.get("name") or row.get("kind") not in instruments.KINDS:
            raise ValueError(
                f"{sid}: a resolved instrument needs a name and a known kind"
            )
        item = copy.deepcopy(dict(row))
        item.setdefault("symbol", None)
        item["related"] = list(dict.fromkeys(item.get("related") or []))
        item.pop("origin", None)  # merge provenance, not a subject property
        out[sid] = item
    for sid, item in out.items():
        missing = [r for r in item["related"] if r not in out]
        if missing:
            raise ValueError(f"{sid}: unknown related ids {missing}")
    return out


def _texts(value: Any, field: str, where: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(
        isinstance(v, str) and v.strip() for v in value
    ):
        raise ValueError(f"{where}: {field} must be a list of non-empty strings")
    return list(dict.fromkeys(value))


def _apply_local(cat: dict[str, dict[str, Any]], local: Mapping[str, Any]) -> None:
    """Local topics, industries and extra links. Shape: `{"subjects": [...], "links": [[a, b]]}`."""
    if not isinstance(local, Mapping):
        raise TypeError("local subjects must be a mapping")
    unknown = set(local) - {"subjects", "links"}
    if unknown:
        raise ValueError(f"local: unknown keys {sorted(unknown)}")
    entries = local.get("subjects", [])
    links = local.get("links", [])
    if not isinstance(entries, list) or not isinstance(links, list):
        raise TypeError("local subjects and links must be lists")
    pending: list[tuple[str, list[str], str | None]] = []
    for n, raw in enumerate(entries):
        where = f"local.subjects[{n}]"
        if not isinstance(raw, Mapping):
            raise TypeError(f"{where}: entry must be a table")
        extra = set(raw) - _LOCAL_FIELDS
        if extra:
            raise ValueError(f"{where}: unknown fields {sorted(extra)}")
        sid = _check_id(raw.get("id"), where)
        namespace, name = sid.split(":", 1)
        kind = raw.get("kind", namespace)
        if (
            kind not in LOCAL_KINDS
            or namespace != kind
            or not _LOCAL_NAME.fullmatch(name)
        ):
            raise ValueError(
                f"{where}: local ids are topic:<name> or industry:<name> in [a-z0-9_]"
            )
        if sid in cat:
            raise ValueError(f"{where}: {sid} already exists (duplicate or reserved)")
        title = raw.get("name")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"{where}: name must be a non-empty string")
        parent = raw.get("parent")
        if parent is not None:
            _check_id(parent, where)
        note = raw.get("note")
        if note is not None and not isinstance(note, str):
            raise ValueError(f"{where}: note must be a string")
        cat[sid] = {
            "id": sid,
            "name": title,
            "kind": kind,
            "symbol": None,
            "related": [],
            "tags": _texts(raw.get("tags"), "tags", where),
            "aliases": _texts(raw.get("aliases"), "aliases", where),
            "parent": parent,
            "note": note,
            "origin": "local",
        }
        pending.append((sid, _texts(raw.get("related"), "related", where), parent))
    for sid, related, parent in pending:
        if parent is not None and (
            parent not in cat or cat[parent]["kind"] not in LOCAL_KINDS
        ):
            raise ValueError(
                f"{sid}: parent {parent} must be an existing topic or industry"
            )
        missing = [r for r in related if r not in cat]
        if missing:
            raise ValueError(f"{sid}: unknown related ids {missing}")
        for other in related:
            _link(cat, sid, other)
        if parent is not None:
            _link(cat, sid, parent)
    for sid, _, _ in pending:
        seen = [sid]
        node = cat[sid].get("parent")
        while node is not None:
            if node in seen:
                raise ValueError(f"circular parent chain: {' -> '.join([*seen, node])}")
            seen.append(node)
            node = cat[node].get("parent")
    for n, pair in enumerate(links):
        if (
            not isinstance(pair, list | tuple)
            or len(pair) != 2
            or not all(isinstance(p, str) for p in pair)
        ):
            raise ValueError(f"local.links[{n}]: a link is a pair of subject ids")
        a, b = pair
        missing = [p for p in (a, b) if p not in cat]
        if missing:
            raise ValueError(f"local.links[{n}]: unknown ids {missing}")
        _link(cat, a, b)


def catalog(
    registry: dict[str, dict[str, Any]] | None = None,
    *,
    local: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """All research subjects by id. JSON-compatible; the inputs are not modified.

    `registry` is an `instruments.resolve` result (None: public defaults only). Every value
    has `id`, `name`, `kind`, `symbol` (None except securities) and `related` (ids, symmetric);
    instrument rows keep their registry fields except `origin`, generated rows add `unit`,
    `version`, `series`, `source` and the fields listed in the module docstring. `local` adds
    topics and industries and links between existing ids (see `_apply_local`).
    """
    rows = _instrument_rows(instruments.resolve({}) if registry is None else registry)
    cat: dict[str, dict[str, Any]] = {}
    for sid, row in rows.items():
        _add(cat, row)
    for sid, row in copy.deepcopy(_generated()).items():
        _add(cat, row)
    groups = instruments.benchmarks(rows)
    for key, group in groups.items():
        bid = benchmark_id(key)
        _add(
            cat,
            {"id": bid, "name": group["name"], "kind": "benchmark", "benchmark": key},
        )
        for member in group["members"]:
            _link(cat, bid, member)
    series = instruments.by_series(rows)
    for sid in [s for s, r in cat.items() if r["kind"] == "raw_series"]:
        owner = series.get(cat[sid]["series"])
        if owner is None:
            continue
        # The stored column already belongs to an instrument (e.g. the Pink Sheet gold
        # price): keep one subject and move the raw series' links and names onto it.
        for other in cat[sid]["related"]:
            cat[other]["related"].remove(sid)
            if other != owner:
                _link(cat, owner, other)
        aliases = cat[owner].setdefault("aliases", [])
        aliases.extend(a for a in cat[sid]["aliases"] if a not in aliases)
        for row in cat.values():
            if row.get("compare") == sid:
                row["compare"] = owner
        del cat[sid]
    raw_by_key = {r["series"]: s for s, r in cat.items() if r["kind"] == "raw_series"}
    for sid, row in list(cat.items()):
        if row["kind"] != "macro_factor":
            continue
        for key in row["inputs"]:
            target = raw_by_key.get(key) or series.get(key)
            if target is None and key.startswith("market/") and key.count("/") == 2:
                market, column = key.split("/")[1:]
                sec = instruments.security_id(column)
                if sec in cat and cat[sec].get("market") == market:
                    target = sec
            if target is not None:
                _link(cat, sid, target)
    # An official release links directly to the factors reading its vendor series.
    for sid, row in list(cat.items()):
        compare = row.get("compare") if row["kind"] == "china_release" else None
        if compare is None:
            continue
        for other in list(cat[compare]["related"]):
            if cat[other]["kind"] == "macro_factor":
                _link(cat, sid, other)
    if local is not None:
        _apply_local(cat, local)
    validate(cat)
    return cat


def validate(cat: Mapping[str, Mapping[str, Any]]) -> None:
    """Ids, required fields and symmetric links. Raises `ValueError`."""
    for sid, row in cat.items():
        _check_id(sid, "catalog")
        if row.get("id") != sid or not row.get("name") or row.get("kind") not in KINDS:
            raise ValueError(f"{sid}: needs matching id, a name and a known kind")
        if "symbol" not in row or "related" not in row:
            raise ValueError(f"{sid}: needs symbol and related")
        related = row["related"]
        if len(related) != len(set(related)) or sid in related:
            raise ValueError(f"{sid}: related must be unique and exclude itself")
        for other in related:
            if other not in cat or sid not in cat[other]["related"]:
                raise ValueError(f"{sid}: broken link to {other}")


def lookup(cat: Mapping[str, Mapping[str, Any]], ref: str) -> str | None:
    """Canonical id for an id, a bare symbol, `Factor.key`, `feed.field`, a stored column
    `source/series/column`, or a unique name or alias. None if unknown; `ValueError` if an
    alias is ambiguous. Retired securities resolve like active ones.
    """
    if ref in cat:
        return ref
    candidates = [instruments.security_id(ref)]
    base = ref.removeprefix("factor:")
    if re.fullmatch(r"[a-z][a-z0-9_]*@\w+", base):
        candidates.append(f"factor:{base.split('@', 1)[0]}")
    if re.fullmatch(r"[a-z][a-z0-9_]*\.[A-Za-z0-9_]+", ref):
        candidates.append(f"cn:{ref}")
    for sid in candidates:
        if sid in cat:
            return sid
    by_series = [s for s, r in cat.items() if r.get("series") == ref]
    if len(by_series) == 1:
        return by_series[0]
    named = sorted(
        s
        for s, r in cat.items()
        if r.get("name") == ref or ref in (r.get("aliases") or [])
    )
    if len(named) > 1:
        raise ValueError(f"ambiguous subject reference {ref!r}: {named}")
    return named[0] if named else None


def linked(
    cat: Mapping[str, Mapping[str, Any]], sid: str, kinds: Iterable[str] | None = None
) -> list[str]:
    """Related ids of `sid`, optionally only of the given kinds, in link order."""
    wanted = None if kinds is None else set(kinds)
    return [
        r for r in cat[sid]["related"] if wanted is None or cat[r]["kind"] in wanted
    ]


def main() -> None:
    """Explore public subjects without loading a private watchlist or reading any series."""
    import argparse
    import json

    cli = argparse.ArgumentParser(description=main.__doc__)
    cli.add_argument("ref", nargs="?", help="id, symbol, unambiguous alias or series")
    cli.add_argument("--kind", choices=KINDS)
    args = cli.parse_args()
    cat = catalog()
    if args.ref:
        try:
            key = lookup(cat, args.ref)
        except ValueError as exc:
            cli.error(str(exc))
        if not key or (args.kind and cat[key]["kind"] != args.kind):
            cli.error("no matching public subject")
        print(json.dumps(cat[key], ensure_ascii=False, indent=2))
    else:
        for key, item in sorted(cat.items()):
            if not args.kind or item["kind"] == args.kind:
                print(key, item["kind"], item["name"], sep="\t")


if __name__ == "__main__":
    main()
