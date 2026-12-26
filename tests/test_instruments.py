"""Instrument registry and multi-group price panel. Synthetic universes and quotes only."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from finqc.features import instruments, monitor, pit
from finqc.ingest import nbs_tenday, shfe

NOW = datetime(2025, 5, 5, 14, 0, tzinfo=UTC)
UNIVERSE: dict[str, Any] = {
    "as_of": "2025-05-01",
    "groups": {
        "sample_a": {"AAA.US": "Sample A", "000933.SZ": "local name"},
        "sample_b": {"AAA.US": "other label", "BBB.HK": "Sample B"},
    },
    "manual": ["synthetic"],
    "cautions": "synthetic",
}


def test_public_defaults_cover_existing_feeds() -> None:
    registry = instruments.resolve({})
    json.dumps(registry, allow_nan=False)
    assert instruments.version() == "instruments@4"
    futures = {k: v for k, v in registry.items() if v["kind"] == "future"}
    assert {v["series"] for v in futures.values()} == {
        f"shfe/weekly/{code}" for code in shfe.PRODUCTS
    }
    for row in futures.values():
        code = row["series"].rsplit("/", 1)[1]
        assert row["id"] == f"shfe:{code}" and row["symbol"] is None
        assert (row["name"], row["unit"]) == shfe.PRODUCTS[code]
        assert row["cadence"] == "weekly"
    pink = {spec.key: spec for spec in monitor.PINK_SHEET}
    goods = {v["series"]: v for v in registry.values() if v["kind"] == "commodity"}
    spot = {k: goods.pop(k) for k in list(goods) if k.startswith("nbs_tenday/prices/")}
    assert {k.rsplit("/", 1)[1] for k in spot} == {"coking_coal", "coke", "sx5500"}
    for key, row in spot.items():
        assert key.rsplit("/", 1)[1] in nbs_tenday.PRODUCTS
        assert row["market"] == "cn" and row["unit"] == nbs_tenday.UNIT
        # Another good than the seaborne coal and the futures, so never one benchmark with them.
        assert instruments.benchmarks(registry)[row["benchmark"]]["members"] == [row["id"]]
    assert registry["nbs:coke"]["related"] == ["shfe:rb", "shfe:hc", "nbs:coking_coal"]
    assert set(goods) == set(pink)
    for key, row in goods.items():
        assert (row["name"], row["unit"]) == (pink[key].label, pink[key].unit)
        assert row["symbol"] is None and row["cadence"] == "monthly"
    peers = {v["symbol"]: v for v in registry.values() if v["industry"] == "电解铝"}
    assert set(peers) == {"002532.SZ", "000933.SZ", "000807.SZ"}
    assert all(
        v["market"] == "cn" and v["industry"] == "电解铝" for v in peers.values()
    )
    assert all(row["benchmark"] for row in [*futures.values(), *goods.values()])
    assert instruments.by_series(registry)["worldbank/cmo/aluminum"] == "wb:aluminum"


def test_benchmarks_aggregate_venues_and_links_are_symmetric() -> None:
    registry = instruments.resolve({})
    groups = instruments.benchmarks(registry)
    aluminum = groups["aluminum"]
    assert aluminum["name"] == "铝"
    assert aluminum["members"] == ["shfe:al", "wb:aluminum"]
    assert {"shfe:ao", "sec:000933.SZ"} <= set(aluminum["linked"])
    assert groups["natural_gas"]["members"] == ["wb:gas_us"]
    assert groups["natural_gas_eu"]["members"] == ["wb:gas_eu"]
    for iid, row in registry.items():
        assert len(row["related"]) == len(set(row["related"]))
        for other in row["related"]:
            assert iid in registry[other]["related"]
    assert "sec:002532.SZ" in registry["wb:aluminum"]["related"]


def test_local_universe_keeps_names_order_and_adds_every_group() -> None:
    registry = instruments.resolve(UNIVERSE)
    assert list(registry)[:3] == ["sec:AAA.US", "sec:000933.SZ", "sec:BBB.HK"]
    aaa = registry["sec:AAA.US"]
    assert aaa["name"] == "Sample A" and aaa["aliases"] == ["other label"]
    assert aaa["tags"] == ["sample_a", "sample_b"] and aaa["origin"] == ["local"]
    assert aaa["market"] == "us" and aaa["cadence"] == "weekly"
    peer = registry["sec:000933.SZ"]
    assert peer["name"] == "local name" and peer["aliases"] == ["神火股份"]
    assert peer["tags"] == ["sample_a", "电解铝行业对照"]
    assert peer["industry"] == "电解铝" and peer["origin"] == ["local", "public"]
    groups = instruments.groups_for_prices(registry)
    assert list(groups)[:3] == ["sample_a", "sample_b", "电解铝行业对照"]
    assert groups["美股宽基"]["SPY.US"].startswith("标普500")
    assert groups["sample_b"] == {"AAA.US": "Sample A", "BBB.HK": "Sample B"}
    assert groups["电解铝行业对照"]["000933.SZ"] == "local name"
    assert len(groups["电解铝行业对照"]) == 3
    assert UNIVERSE["groups"]["sample_a"] == {
        "AAA.US": "Sample A",
        "000933.SZ": "local name",
    }


def test_results_are_fresh_copies() -> None:
    first = instruments.resolve({})
    first["shfe:al"]["tags"].append("mutated")
    first["shfe:al"]["related"].clear()
    second = instruments.resolve({})
    assert "mutated" not in second["shfe:al"]["tags"]
    assert second["shfe:al"]["related"]


def test_optional_instruments_extend_and_override_scalars() -> None:
    universe = {
        **UNIVERSE,
        "instruments": [
            {"id": "wb:aluminum", "tags": ["watch"], "cadence": "quarterly"},
            {
                "symbol": "CCC.US",
                "name": "Sample C",
                "tags": ["sample_c"],
                "industry": "synthetic industry",
                "related": ["wb:copper"],
            },
            {
                "id": "custom:index_x",
                "name": "Sample index",
                "kind": "index",
                "benchmark": "sample_bench",
            },
            {"symbol": "AAA.US", "industry": "synthetic"},
        ],
    }
    registry = instruments.resolve(universe)
    al = registry["wb:aluminum"]
    assert al["tags"] == ["watch", "有色金属"] and al["cadence"] == "quarterly"
    assert al["origin"] == ["universe", "public"]
    assert registry["sec:CCC.US"]["related"] == ["wb:copper"]
    assert "sec:CCC.US" in registry["wb:copper"]["related"]
    assert registry["sec:AAA.US"]["industry"] == "synthetic"
    assert registry["custom:index_x"]["symbol"] is None
    assert instruments.benchmarks(registry)["sample_bench"] == {
        "name": "sample_bench",
        "members": ["custom:index_x"],
        "linked": [],
    }
    assert instruments.groups_for_prices(registry)["sample_c"] == {"CCC.US": "Sample C"}


@pytest.mark.parametrize(
    "extra",
    [
        [{"symbol": "X.US", "tags": ["a"]}, {"id": "sec:X.US", "tags": ["b"]}],
        [{"id": "shfe:al", "kind": "commodity"}],
        [{"id": "wb:copper", "series": "worldbank/cmo/zinc"}],
        [{"symbol": "X.US", "market": "hk", "tags": ["a"]}],
        [{"id": "sec:Y.US", "symbol": "X.US", "tags": ["a"]}],
        [{"id": "shfe:x", "name": "x", "kind": "future", "symbol": "X1"}],
        [{"symbol": "X.US", "name": "x"}],
        [{"symbol": "X.US", "tags": ["a"], "related": ["wb:unknown"]}],
        [{"symbol": "X.US", "tags": ["a"], "cadence": "daily"}],
        [{"symbol": "X.US", "tags": ["a"], "note": "typo"}],
        [{"symbol": "X.US", "tags": "a"}],
        [{"id": "custom:no_kind", "name": "x"}],
        [{"id": "sec:X.US", "kind": "commodity", "name": "x"}],
        [{"id": "Bad Id", "name": "x", "kind": "index"}],
    ],
)
def test_conflicts_and_invalid_entries_raise(extra: list[dict]) -> None:
    with pytest.raises(ValueError):
        instruments.resolve({"groups": {}, "instruments": extra})


def test_invalid_universe_shapes_raise() -> None:
    with pytest.raises(TypeError):
        instruments.resolve({"groups": {"g": ["X.US"]}})
    with pytest.raises(TypeError):
        instruments.resolve({"groups": {}, "instruments": {"id": "x"}})
    with pytest.raises(TypeError):
        instruments.resolve({"groups": {}, "instruments": ["sec:X.US"]})


def test_prices_panel_queries_each_symbol_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clean = tmp_path / "market/us/clean"
    clean.mkdir(parents=True)
    (clean / "clean.json").write_text(json.dumps({"created_at": NOW.isoformat()}))
    pd.DataFrame(
        {
            "symbol": ["AAA.US"] * 7,
            "source_id": ["A"] * 7,
            "session": pd.date_range("2025-04-25", periods=7).date,
            "close": [10.0, 11, 12, 13, 14, 15, 16],
            "adj_close": [10.0, 11, 12, 13, 14, 15, 16],
            "tradable": [True] * 7,
            "price_imprecise": [False] * 7,
            "adj_imprecise": [False] * 7,
            "market_cap": [100.0] * 7,
        }
    ).to_parquet(clean / "daily.parquet")
    calls: list[tuple[str, list[str]]] = []
    original = pit.watch_prices

    def spy(market: str, symbols: list[str], when: datetime, **kw: Any) -> pd.DataFrame:
        calls.append((market, list(symbols)))
        return original(market, symbols, when, **kw)

    monkeypatch.setattr(pit, "watch_prices", spy)
    groups = instruments.groups_for_prices(instruments.resolve(UNIVERSE))
    rows = monitor.prices_panel(groups, NOW, tmp_path)
    for _, symbols in calls:
        assert len(symbols) == len(set(symbols))
    assert sorted(s for _, symbols in calls for s in symbols) == sorted(rows)
    assert [market for market, _ in calls].count("us") == 1
    assert {"AAA.US", "SPY.US", "BRK-B.US"} <= set(dict(calls)["us"])
    aaa = rows["AAA.US"]
    assert aaa["group"] == "sample_a" and aaa["groups"] == ["sample_a", "sample_b"]
    assert aaa["name"] == "Sample A" and aaa["price"] == 16.0
    assert rows["000933.SZ"]["groups"] == ["sample_a", "电解铝行业对照"]
    assert rows["000807.SZ"]["group"] == "电解铝行业对照"
    assert "day" not in rows["BBB.HK"]
    json.dumps(rows, allow_nan=False)
    legacy = monitor.prices_panel({"only": {"AAA.US": "x"}}, NOW, tmp_path)
    assert legacy["AAA.US"]["group"] == "only" and legacy["AAA.US"]["groups"] == [
        "only"
    ]


def test_nontraded_topics_use_calendar_without_requesting_market_quotes() -> None:
    topics = [
        {"kind": k, "id": f"{k}:sample", "name": k}
        for k in ("cash", "bond", "real_estate")
    ]
    registry = instruments.resolve({"instruments": topics})
    assert all(registry[t["id"]]["cadence"] == "monthly" for t in topics)
    assert instruments.groups_for_prices(registry) == instruments.groups_for_prices(
        instruments.resolve({})
    )
    with pytest.raises(ValueError, match="already assigned"):
        instruments.resolve(
            {"instruments": [dict(topics[0], series="worldbank/cmo/aluminum")]}
        )
    with pytest.raises(TypeError):
        instruments.resolve({"groups": []})
    with pytest.raises(TypeError):
        instruments.resolve({"instruments": {}})
