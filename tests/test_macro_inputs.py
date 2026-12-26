"""Shared raw macro definitions: one place per stored column, no silent drift between panels."""

from __future__ import annotations

from collections import defaultdict

import pandas as pd
import pytest

from finqc.features import china_macro, macro_watch, market_flows, monitor, pit
from finqc.features import macro_inputs as mi
from finqc.features import macro_position_cnhk as cnhk
from finqc.features import macro_position_intl as intl
from finqc.features import macro_position_us as us
from finqc.features.macro_position import Input

CATALOG = {name: raw for name, raw in vars(mi).items() if isinstance(raw, mi.Raw)}
MONITOR = tuple(dict.fromkeys((*monitor.WEEKLY, *monitor.MONTHLY, *monitor.PINK_SHEET)))
INPUTS = (*us.INPUTS, *cnhk.INPUTS, *intl.INPUTS)


def _uses() -> dict[str, list[tuple[str, pit.Release]]]:
    """Every definition of a stored column: column key -> [(who, release)]."""
    uses: dict[str, list[tuple[str, pit.Release]]] = defaultdict(list)
    for s in MONITOR:
        uses[s.key].append((f"monitor:{s.label}", s.release))
    for key, spec in macro_watch.MARKETS.items():
        for raw in spec.inputs:
            uses[raw.key].append((f"weekly:{key}", raw.release))
    for label, raw in market_flows.CHANNELS.items():
        uses[raw.key].append((f"flows:{label}", raw.release))
    for i in INPUTS:
        uses[f"{i.source}/{i.series}/{i.column}"].append((f"map:{i.key}", i.release))
    for feed, field, raw, _ in china_macro.PAIRS:
        uses[raw.key].append((f"china:{feed}.{field}", raw.release))
    return uses


def test_columns_defined_twice_come_from_the_catalog_with_one_release() -> None:
    by_key = {raw.key: raw for raw in CATALOG.values()}
    assert len(by_key) == len(CATALOG), "two catalog names for one stored column"
    for key, users in _uses().items():
        if len(users) < 2:
            continue
        assert key in by_key, f"{key} defined by {users} outside macro_inputs"
        assert {r for _, r in users} == {by_key[key].release}, (key, users)


def test_every_catalog_entry_is_shared() -> None:
    uses = _uses()
    for name, raw in CATALOG.items():
        users = [who for who, _ in uses[raw.key]]
        # Weekly rows and China checks carry the entry's `raw:` subject id.
        linked = any(who.startswith(("weekly:", "china:")) for who in users)
        assert linked or len(users) >= 2, f"{name} has one user; keep it with that user"


def test_monitor_and_map_share_the_expected_columns() -> None:
    map_keys = {f"{i.source}/{i.series}/{i.column}" for i in INPUTS}
    shared = {s.key for s in MONITOR} & map_keys
    assert len(shared) == 22
    assert {
        mi.UST10.key,
        mi.WB_GOLD.key,
        mi.CN_TSF_STOCK.key,
        mi.UK_UNEMP.key,
    } <= shared


def test_map_inputs_take_the_revision_rule_from_the_catalog() -> None:
    by_key = {raw.key: raw for raw in CATALOG.values()}
    for i in INPUTS:
        raw = by_key.get(f"{i.source}/{i.series}/{i.column}")
        if raw is not None:
            assert i.revised == raw.revised, i.key
    fixed = {name for name, raw in CATALOG.items() if not raw.revised}
    assert fixed == {
        "USDHKD", "FED_TARGET_UPPER", "FED_TARGET_LOWER", "FED_TARGET", "FED_FUNDS_M", "SOFR",
        "UST3M", "UST2", "UST10", "TIPS10", "USDJPY", "BRENT", "WB_GOLD", "CNY_FIXING",
        "USDCNY", "EURUSD", "GBPUSD", "CGB2", "CGB10", "UST10_MATCHED",
        "SOUTHBOUND", "CN_MARGIN", "HIBOR_1M", "ECB_DFR", "JP_CALL", "UK_BANK_RATE",
        "HK_COMPOSITE", "DE_BUND10", "JP_JGB10", "UK_GILT10",
    }
    assert mi.USD_BROAD.revised and mi.VERSION == "macro_inputs@7"


def test_pmi_is_not_visible_before_the_delayed_february_release() -> None:
    rule = mi.CN_PMI.release
    periods = pd.DatetimeIndex(["2026-01-01", "2026-02-01"])
    days = pd.date_range("2026-03-01", "2026-03-04")
    values = pd.Series([49.3, 49.0], index=periods)
    assert pit.known_at(values, pit.published(periods, rule), days).tolist() == [
        49.3, 49.3, 49.3, 49.0
    ]
    assert mi.max_age(rule) == 49


def test_pink_sheet_columns_share_one_release() -> None:
    # macro_panel reads the whole table once, with the first column's release.
    releases = {s.release for s in monitor.PINK_SHEET} | {mi.WB_GOLD.release}
    releases |= {
        i.release for i in INPUTS if (i.source, i.series) == ("worldbank", "cmo")
    }
    assert releases == {mi.pink_sheet("x", "").release}


def test_constructors_copy_the_raw_fields_and_keep_consumer_choices() -> None:
    raw = mi.Raw("src", "ser", pit.Release("M", 9), "col", "点")
    i = Input.of("k", raw, "C", "n", max_age=33, history_only=True)
    assert i == Input("k", "src", "ser", pit.Release("M", 9), "C", "col", "n", 33, True)
    assert i.revised and raw.revised

    # Version selection follows the source; the grade stays the consumer's analysis choice.
    fixed = mi.Raw("src", "ser", pit.Release("D", 1), revised=False)
    assert not Input.of("k", fixed, "B").revised
    assert not Input("k", "s", "x", pit.Release("D", 1), "A").revised
    assert Input("k", "s", "x", pit.Release("D", 1), "B").revised
    with pytest.raises(ValueError, match="grade A"):
        Input.of("k", raw, "A")

    level = monitor.Series.of(raw, "L")
    assert level == monitor.Series("L", "ser", pit.Release("M", 9), "点", "src", "col")
    assert level.key == raw.key
    assert monitor.Series.of(raw, "Y", yoy=True).unit == "%"
    assert monitor.Series.of(raw, "O", unit="x").unit == "x"


def test_display_units_that_switch_monitor_logic_are_unchanged() -> None:
    # "倍" turns on the valuation percentile in macro_panel.
    assert {s.code for s in MONITOR if s.unit == "倍"} == {"csi300_pe_ttm", "ie_data"}
    assert {s.unit for s in monitor.MONTHLY if s.yoy} == {"%"}
    assert monitor.VERSION == "monitor@5"


def test_a_reading_is_not_stale_before_the_next_one_is_due() -> None:
    longest = {"D": 1, "W": 7, "M": 31, "Q": 92}
    for raw in CATALOG.values():
        period = raw.release.period
        assert mi.max_age(raw.release) >= raw.release.lag_days + longest[period]
    assert all(age > longest[period] for period, age in mi.BULLETIN_MAX_AGE.items())
