"""Instrument registry: stable ids, tags, industries and links for long-term research.

The public defaults live in `instruments.toml` next to this module. A local universe
(`{"groups": {group: {symbol: name}}, "manual": [...], "cautions": ...}`) is merged on top,
optionally with `"instruments": [{...}, ...]` entries in the same shape as the TOML ones.

Precedence, earliest wins for scalars and names: local groups, then universe `instruments`,
then public defaults. Tags and related ids are unioned. A different name from a later layer
is kept in `aliases`. Identity fields (`kind`, `symbol`, `market`, `series`) must agree, and
an id may appear only once per layer; anything else raises `ValueError` (`TypeError` for
a malformed universe shape).

This module reads no market data. Observations stay behind `finqc.features.pit`.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterable, Mapping
from functools import cache
from importlib import resources
from typing import Any

SCHEMA = 1
KINDS = ("security", "future", "commodity", "index", "cash", "bond", "real_estate")
CADENCES = ("weekly", "monthly", "quarterly")
FIELDS = (
    "id",
    "name",
    "kind",
    "symbol",
    "market",
    "series",
    "unit",
    "benchmark",
    "industry",
    "tags",
    "related",
    "cadence",
    "retired",
)
IDENTITY = ("kind", "symbol", "market", "series")
SCALARS = ("unit", "benchmark", "industry", "cadence", "retired")
SUFFIXES = {".US": "us", ".HK": "hk", ".SH": "cn", ".SZ": "cn", ".BJ": "cn"}
DEFAULT_CADENCE = {"security": "weekly", "future": "weekly", "index": "weekly"}
_ID = re.compile(r"^[a-z][a-z0-9_]*:[^\s:]+$")


def security_id(symbol: str) -> str:
    return f"sec:{symbol}"


def security_market(symbol: str) -> str | None:
    """Price market from the symbol suffix, the same rule as `monitor.prices_panel`."""
    return next((m for end, m in SUFFIXES.items() if symbol.endswith(end)), None)


def _texts(value: Any, field: str, where: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(
        isinstance(v, str) and v.strip() for v in value
    ):
        raise ValueError(f"{where}: {field} must be a list of non-empty strings")
    return list(dict.fromkeys(value))


def _optional(value: Any, field: str, where: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: {field} must be a non-empty string")
    return value


def _entry(raw: Any, where: str) -> dict[str, Any]:
    """Validate one TOML or universe entry. Unset fields stay None for later layers."""
    if not isinstance(raw, Mapping):
        raise TypeError(f"{where}: entry must be a table")
    unknown = set(raw) - set(FIELDS)
    if unknown:
        raise ValueError(f"{where}: unknown fields {sorted(unknown)}")
    out: dict[str, Any] = {
        f: _optional(raw.get(f), f, where)
        for f in FIELDS
        if f not in ("tags", "related", "retired")
    }
    if "retired" in raw and not isinstance(raw["retired"], bool):
        raise ValueError(f"{where}: retired must be a boolean")
    out["retired"] = raw.get("retired")
    out["tags"] = _texts(raw.get("tags"), "tags", where)
    out["related"] = _texts(raw.get("related"), "related", where)
    if out["symbol"] is None and (out["id"] or "").startswith("sec:"):
        out["symbol"] = out["id"].removeprefix("sec:")
    symbol = out["symbol"]
    kind = out["kind"] or ("security" if symbol else None)
    if kind not in (None, *KINDS):
        raise ValueError(f"{where}: kind must be one of {KINDS}")
    out["kind"] = kind
    if kind == "security":
        if symbol is None:
            raise ValueError(f"{where}: a security needs a symbol")
        if out["id"] not in (None, security_id(symbol)):
            raise ValueError(f"{where}: a security id must be {security_id(symbol)}")
        out["id"] = security_id(symbol)
        derived = security_market(symbol)
        if out["market"] not in (None, derived) and derived is not None:
            raise ValueError(f"{where}: market disagrees with the symbol suffix")
        out["market"] = out["market"] or derived
    elif symbol is not None:
        raise ValueError(f"{where}: only securities carry a symbol")
    iid = out["id"]
    if (
        iid is None
        or not _ID.fullmatch(iid)
        or "/" in iid
        or "\\" in iid
        or (kind != "security" and iid.startswith("sec:"))
    ):
        raise ValueError(f"{where}: invalid id {iid!r}")
    if out["cadence"] not in (None, *CADENCES):
        raise ValueError(f"{where}: cadence must be one of {CADENCES}")
    if iid in out["related"]:
        raise ValueError(f"{where}: an instrument cannot relate to itself")
    return out


def _layer(entries: Iterable[Any], name: str) -> dict[str, dict[str, Any]]:
    layer: dict[str, dict[str, Any]] = {}
    for n, raw in enumerate(entries):
        entry = _entry(raw, f"{name}[{n}]")
        if entry["id"] in layer:
            raise ValueError(f"{name}: duplicate id {entry['id']}")
        layer[entry["id"]] = entry
    return layer


@cache
def _config() -> tuple[str, dict[str, str], dict[str, dict[str, Any]], dict[str, dict]]:
    text = resources.files(__package__).joinpath("instruments.toml").read_text("utf-8")
    data = tomllib.loads(text)
    if data.get("schema") != SCHEMA:
        raise ValueError("unsupported instruments schema")
    version = data.get("version")
    if not isinstance(version, str) or not re.fullmatch(r"[a-z_]+@\d+", version):
        raise ValueError("instruments version must look like name@N")
    benchmarks = data.get("benchmarks", {})
    if not all(isinstance(v, str) for v in benchmarks.values()):
        raise ValueError("benchmark names must be strings")
    entries = data.get("instruments", [])
    funds = data.get("funds", {})
    for key, group in funds.items():
        symbols = group["symbols"]
        markets = {security_market(s) for s in symbols}
        if key in benchmarks or len(markets) != 1 or None in markets:
            raise ValueError(f"{key}: each fund benchmark needs its own market")
        benchmarks[key] = group["name"]
        for symbol in symbols:
            entries.append(
                {
                    "symbol": symbol,
                    "name": group["name"] + " " + symbol.split(".")[0],
                    "tags": [group["tag"]],
                    "benchmark": key,
                }
            )
        if code := group.get("tr"):
            if markets != {"cn"} or not re.fullmatch(r"H[0-9]{5}", code):
                raise ValueError(f"{key}: invalid CSI total-return code")
            entries.append(
                {
                    "id": f"index:{code}",
                    "name": group["name"] + "全收益",
                    "kind": "index",
                    "market": "cn",
                    "benchmark": key,
                    "series": f"csindex/{code}/close",
                }
            )
    layer = _layer(entries, "instruments.toml")
    unknown = {e["benchmark"] for e in layer.values()} - set(benchmarks) - {None}
    if unknown:
        raise ValueError(f"unknown benchmarks {sorted(unknown)}")
    for entry in layer.values():
        if entry["kind"] == "security" and not entry["tags"] and not entry["retired"]:
            raise ValueError(f"{entry['id']}: a public security needs a tag")
    return version, dict(benchmarks), layer, funds


def fund_groups() -> dict[str, dict]:
    """Public product coverage only. Never pass local additions to data providers."""
    return {k: dict(g, symbols=tuple(g["symbols"])) for k, g in _config()[3].items()}


def fund_symbols() -> set[str]:
    return {s for g in fund_groups().values() for s in g["symbols"]}


def version() -> str:
    """Data version of the public registry, `instruments@N`. Record it with each report."""
    return _config()[0]


def _merge(row: dict[str, Any], entry: dict[str, Any]) -> None:
    for field in IDENTITY:
        new, old = entry[field], row[field]
        if new is not None and old is not None and new != old:
            raise ValueError(f"{row['id']}: conflicting {field} {old!r} != {new!r}")
        row[field] = old if old is not None else new
    for field in SCALARS:
        if row[field] is None:
            row[field] = entry[field]
    name = entry["name"]
    if name is not None and name != row["name"] and name not in row["aliases"]:
        row["aliases"].append(name)
    if row["name"] is None:
        row["name"] = name
    for field in ("tags", "related"):
        row[field].extend(v for v in entry[field] if v not in row[field])


def _new(entry: dict[str, Any], origin: str) -> dict[str, Any]:
    row = {f: entry[f] for f in FIELDS}
    row.update(tags=list(entry["tags"]), related=list(entry["related"]), aliases=[])
    row["origin"] = [origin]
    return row


def resolve(universe: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Merge a local universe onto the public defaults. Values are JSON-compatible dicts.

    Each value has id, name, kind, symbol, market, series, unit, benchmark, industry, tags,
    related, cadence, retired, aliases and origin (`local`, `universe` or `public`, in merge order).
    Local group names win; every group a symbol appears in becomes one of its tags.
    """
    registry: dict[str, dict[str, Any]] = {}
    groups = universe.get("groups", {})
    if not isinstance(groups, Mapping):
        raise TypeError("universe groups must map group -> {symbol: name}")
    for group, members in groups.items():
        if not isinstance(members, Mapping):
            raise TypeError(f"universe group {group!r} must map symbol -> name")
        for symbol, name in members.items():
            entry = _entry(
                {"symbol": symbol, "name": name, "tags": [group]}, f"groups[{group}]"
            )
            if entry["id"] in registry:
                _merge(registry[entry["id"]], entry)
            else:
                registry[entry["id"]] = _new(entry, "local")
    extra = universe.get("instruments", [])
    if not isinstance(extra, list):
        raise TypeError("universe instruments must be a list")
    _, _, public, _ = _config()
    for origin, layer in (
        ("universe", _layer(extra, "universe.instruments")),
        ("public", public),
    ):
        for iid, entry in layer.items():
            if iid in registry:
                _merge(registry[iid], entry)
                if origin not in registry[iid]["origin"]:
                    registry[iid]["origin"].append(origin)
            else:
                registry[iid] = _new(entry, origin)
    series_ids: dict[str, str] = {}
    for iid, row in registry.items():
        if series := row["series"]:
            if series in series_ids:
                raise ValueError(
                    f"{iid}: series already assigned to {series_ids[series]}"
                )
            series_ids[series] = iid
        if row["name"] is None or row["kind"] is None:
            raise ValueError(f"{iid}: missing name or kind")
        row["retired"] = bool(row["retired"])
        if row["retired"] and row["kind"] != "security":
            raise ValueError(f"{iid}: only a security can be retired")
        if row["kind"] == "security" and not row["tags"] and not row["retired"]:
            raise ValueError(f"{iid}: a security needs at least one tag or group")
        row["cadence"] = row["cadence"] or DEFAULT_CADENCE.get(row["kind"], "monthly")
        missing = [r for r in row["related"] if r not in registry]
        if missing:
            raise ValueError(f"{iid}: unknown related ids {missing}")
    for iid, row in registry.items():
        for other in row["related"]:
            if iid not in registry[other]["related"]:
                registry[other]["related"].append(iid)
    return registry


def groups_for_prices(
    registry: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, str]]:
    """`{tag: {symbol: name}}` for securities. A symbol with several tags appears in each.

    Group order follows first appearance, so a local universe keeps its own order and
    public comparator groups come after it. `monitor.prices_panel` queries each symbol once.
    """
    out: dict[str, dict[str, str]] = {}
    for row in registry.values():
        if row["kind"] != "security" or row["symbol"] is None or row.get("retired"):
            continue
        for tag in row["tags"]:
            out.setdefault(tag, {})[row["symbol"]] = row["name"]
    return out


def benchmarks(registry: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Aggregate by benchmark: `{key: {"name", "members", "linked"}}`.

    `members` share the benchmark (e.g. SHFE aluminium and the Pink Sheet aluminium price);
    `linked` are other ids related to any member, such as producers or input commodities.
    """
    names = _config()[1]
    out: dict[str, dict[str, Any]] = {}
    for iid, row in registry.items():
        key = row["benchmark"]
        if key is None:
            continue
        group = out.setdefault(
            key, {"name": names.get(key, key), "members": [], "linked": []}
        )
        group["members"].append(iid)
    for group in out.values():
        linked = {r for m in group["members"] for r in registry[m]["related"]}
        group["linked"] = sorted(linked - set(group["members"]))
    return out


def by_series(registry: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """Stored series key (e.g. `worldbank/cmo/aluminum`) to instrument id."""
    return {row["series"]: iid for iid, row in registry.items() if row["series"]}
