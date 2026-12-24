"""Research subject catalog. Synthetic universes and local topics only; no data is read."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from finqc.features import china_macro, instruments, subjects
from finqc.features import macro_inputs as mi
from finqc.ingest.china import FEEDS

UNIVERSE: dict[str, Any] = {
    "groups": {
        "sample_us": {"SPY.US": "Sample index fund", "GLD.US": "Sample gold fund"},
        "sample_cn": {"000933.SZ": "local name"},
    },
    "instruments": [
        {"symbol": "OLD.US", "name": "Former listing", "retired": True},
        {
            "symbol": "NEW.US",
            "name": "Renamed listing",
            "tags": ["sample_us"],
            "related": ["sec:OLD.US"],
        },
    ],
}


def linked(cat: dict[str, dict[str, Any]], sid: str, kind: str) -> list[str]:
    """Related ids of `sid` of one kind."""
    return [r for r in cat[sid]["related"] if cat[r]["kind"] == kind]


def _factor_sets() -> list[Any]:
    return [module.FACTOR_SET for _, module in subjects.FACTOR_SETS]


def test_public_catalog_derives_every_subject_and_keeps_the_registry() -> None:
    registry = instruments.resolve({})
    before = copy.deepcopy(registry)
    cat = subjects.catalog(registry)
    assert registry == before
    json.dumps(cat, allow_nan=False)
    assert subjects.catalog() == cat == subjects.catalog(copy.deepcopy(before))
    subjects.validate(cat)
    for row in cat.values():
        assert {"id", "name", "kind", "symbol", "related"} <= set(row)
    for iid, row in registry.items():
        assert cat[iid]["kind"] == row["kind"] and cat[iid]["symbol"] == row["symbol"]
        assert set(row["related"]) <= set(cat[iid]["related"])
        assert "origin" not in cat[iid]
    for feed, spec in FEEDS.items():
        for field, (label, unit, module) in spec["fields"].items():
            row = cat[subjects.china_id(feed, field)]
            assert row["id"] == f"cn:{feed}.{field}" and row["name"] == label
            assert (row["unit"], row["freq"], row["module"]) == (
                unit,
                spec["freq"],
                module,
            )
            assert f"topic:cn_{module}" in row["related"]
    factors = [f for fs in _factor_sets() for f in fs.factors]
    assert {k for k, r in cat.items() if r["kind"] == "macro_factor"} == {
        subjects.factor_id(f.id) for f in factors
    }
    for f in factors:
        row = cat[f"factor:{f.id}"]
        assert (
            "@" not in row["id"] and row["version"] == f.version and row["key"] == f.key
        )
        assert row["inputs"] and row["name"] == f.label
    benchmark = cat["benchmark:aluminum"]
    assert benchmark["name"] == "铝" and benchmark["related"] == [
        "shfe:al",
        "wb:aluminum",
    ]
    assert "benchmark:aluminum" in cat["wb:aluminum"]["related"]


def test_shared_columns_link_official_releases_vendor_series_and_factors() -> None:
    cat = subjects.catalog()
    raws = {r["series"]: k for k, r in cat.items() if r["kind"] == "raw_series"}
    shared = {v.key for v in vars(mi).values() if isinstance(v, mi.Raw)}
    stored = instruments.by_series(instruments.resolve({}))
    assert set(raws) == shared - set(stored)
    # The Pink Sheet gold price is both a shared column and an instrument: one subject.
    assert mi.WB_GOLD.key not in raws and "WB_GOLD" in cat["wb:gold"]["aliases"]
    gold_factors = linked(cat, "wb:gold", "macro_factor")
    assert gold_factors and all(
        mi.WB_GOLD.key in cat[f]["inputs"] for f in gold_factors
    )
    for feed, field, spec, _ in china_macro.PAIRS:
        sid = subjects.china_id(feed, field)
        rid = subjects.raw_id(spec.source, spec.series, spec.column)
        assert cat[sid]["compare"] == rid and rid in cat[sid]["related"]
        readers = linked(cat, rid, "macro_factor")
        assert set(readers) <= set(cat[sid]["related"])
    cpi = cat["cn:nbs_month.cpi_yoy"]
    cpi_factors = linked(cat, cpi["id"], "macro_factor")
    assert cpi_factors and all(mi.CN_CPI.key in cat[f]["inputs"] for f in cpi_factors)
    for sid, row in cat.items():
        if row["kind"] == "macro_factor":
            for other in row["related"]:
                target = cat[other]
                if target["kind"] == "china_release":
                    assert cat[target["compare"]]["series"] in row["inputs"]
                elif target["kind"] == "security":
                    assert f"market/{target['market']}/{target['symbol']}" in row["inputs"]
                else:
                    assert target["series"] in row["inputs"]


def test_local_registry_keeps_aliases_retired_ids_and_links_market_inputs() -> None:
    registry = instruments.resolve(UNIVERSE)
    cat = subjects.catalog(registry)
    old, new = cat["sec:OLD.US"], cat["sec:NEW.US"]
    assert old["retired"] is True and "sec:NEW.US" in old["related"]
    assert new["symbol"] == "NEW.US" and "sec:OLD.US" in new["related"]
    peer = cat["sec:000933.SZ"]
    assert peer["name"] == "local name" and peer["aliases"] == ["神火股份"]
    spy_readers = linked(cat, "sec:SPY.US", "macro_factor")
    assert spy_readers and all(
        "market/us/SPY.US" in cat[f]["inputs"] for f in spy_readers
    )
    assert subjects.lookup(cat, "OLD.US") == "sec:OLD.US"
    assert subjects.lookup(cat, "神火股份") == "sec:000933.SZ"
    assert subjects.lookup(cat, "nbs_month.cpi_yoy") == "cn:nbs_month.cpi_yoy"
    assert subjects.lookup(cat, "mp_pol_ff_mid@1") == "factor:mp_pol_ff_mid"
    assert subjects.lookup(cat, "factor:mp_pol_ff_mid@1") == "factor:mp_pol_ff_mid"
    assert subjects.lookup(cat, mi.CN_CPI.key) == "raw:tushare.cpi_yoy.value"
    assert subjects.lookup(cat, "CN_CPI") == "raw:tushare.cpi_yoy.value"
    assert subjects.lookup(cat, mi.WB_GOLD.key) == "wb:gold"
    assert subjects.lookup(cat, "nothing.here") is None
    # The public catalog does not quote local symbols.
    assert "sec:NEW.US" not in subjects.catalog()
    assert "sec:SPY.US" in subjects.catalog()["benchmark:sp500"]["related"]


def test_local_topics_industries_parents_and_links() -> None:
    local = {
        "subjects": [
            {
                "id": "topic:sample_theme",
                "name": "合成专题",
                "aliases": ["theme a"],
                "related": ["cn:nbs_month.home_sales_yoy", "topic:cn_property"],
            },
            {
                "id": "industry:sample_metal",
                "name": "合成行业",
                "parent": "topic:sample_theme",
                "related": ["benchmark:aluminum", "shfe:al"],
                "note": "synthetic",
            },
        ],
        "links": [["cn:nbs_month.property_investment_yoy", "sec:000807.SZ"]],
    }
    snapshot = copy.deepcopy(local)
    cat = subjects.catalog(None, local=local)
    assert local == snapshot
    json.dumps(cat, allow_nan=False)
    theme, metal = cat["topic:sample_theme"], cat["industry:sample_metal"]
    assert theme["kind"] == "topic" and metal["kind"] == "industry"
    assert metal["parent"] == "topic:sample_theme" and metal["id"] in theme["related"]
    assert "topic:sample_theme" in cat["cn:nbs_month.home_sales_yoy"]["related"]
    assert "sec:000807.SZ" in cat["cn:nbs_month.property_investment_yoy"]["related"]
    assert subjects.lookup(cat, "theme a") == "topic:sample_theme"
    # Nothing leaks into the cached generated part.
    assert "topic:sample_theme" not in subjects.catalog()


def _topic(sid: str, **extra: Any) -> dict[str, Any]:
    return {"id": sid, "name": "x", **extra}


@pytest.mark.parametrize(
    ("local", "message"),
    [
        ({"subjects": [_topic("cn:nbs_month.x")]}, "local ids"),
        ({"subjects": [_topic("factor:mp_x")]}, "local ids"),
        ({"subjects": [_topic("topic:Bad")]}, "local ids"),
        ({"subjects": [_topic("topic:a", kind="industry")]}, "local ids"),
        ({"subjects": [_topic("topic:a b")]}, "invalid subject id"),
        ({"subjects": [_topic("topic:a"), _topic("topic:a")]}, "already exists"),
        ({"subjects": [_topic("topic:cn_property")]}, "already exists"),
        ({"subjects": [_topic("topic:a", related=["sec:NOPE.US"])]}, "unknown related"),
        ({"subjects": [_topic("topic:a", related=["topic:a"])]}, "itself"),
        ({"subjects": [_topic("topic:a", parent="shfe:al")]}, "parent"),
        ({"subjects": [_topic("topic:a", parent="topic:missing")]}, "parent"),
        (
            {
                "subjects": [
                    _topic("topic:a", parent="topic:b"),
                    _topic("topic:b", parent="topic:a"),
                ]
            },
            "circular",
        ),
        ({"subjects": [_topic("topic:a", parent="topic:a")]}, "itself"),
        ({"subjects": [_topic("topic:a", owner="me")]}, "unknown fields"),
        ({"topics": []}, "unknown keys"),
        ({"links": [["shfe:al"]]}, "pair"),
        ({"links": [["shfe:al", "sec:NOPE.US"]]}, "unknown ids"),
        ({"links": [["shfe:al", "shfe:al"]]}, "itself"),
    ],
)
def test_local_additions_reject_conflicts_bad_names_and_cycles(
    local: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        subjects.catalog(None, local=local)


def test_ambiguous_alias_and_bad_registry_rows_fail() -> None:
    local = {
        "subjects": [
            _topic("topic:a", aliases=["same"]),
            _topic("topic:b", aliases=["same"]),
        ]
    }
    cat = subjects.catalog(None, local=local)
    with pytest.raises(ValueError, match="ambiguous"):
        subjects.lookup(cat, "same")
    registry = instruments.resolve({})
    clash = {**registry, "cn:x": {**registry["shfe:al"], "id": "cn:x"}}
    with pytest.raises(ValueError, match="outside"):
        subjects.catalog(clash)
    with pytest.raises(ValueError, match="outside"):
        subjects.catalog({"shfe:zz": registry["shfe:al"]})
    dangling = copy.deepcopy(registry)
    dangling["shfe:al"]["related"].append("shfe:zz")
    with pytest.raises(ValueError, match="unknown related"):
        subjects.catalog(dangling)


def test_id_helpers() -> None:
    assert subjects.china_id("nbs_month", "cpi_yoy") == "cn:nbs_month.cpi_yoy"
    assert subjects.factor_id("mp_pol_ff_mid") == "factor:mp_pol_ff_mid"
    assert subjects.raw_id("fred", "DGS10") == "raw:fred.DGS10.value"
    assert subjects.VERSION == "subjects@2"
    with pytest.raises(KeyError):
        subjects.china_id("nbs_month", "nope")
    for bad in ("mp_pol_ff_mid@1", "factor:mp_x", "Bad"):
        with pytest.raises(ValueError):
            subjects.factor_id(bad)
    with pytest.raises(ValueError):
        subjects.raw_id("fred", "a.b")
