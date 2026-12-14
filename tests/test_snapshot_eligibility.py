"""Opt-in rules of the US snapshot producer.

`us_eligible@1`: non-US ISINs, market caps that disagree with the statement share count, and
duplicate share classes do not enter the market-cap ranking. `halt_exit@1`: a span that ends in a
halt gets sell-only sessions. Without either rule the output is unchanged."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_snapshot_end import (
    FULL_SNAPSHOT_ID,
    RULES,
    load,
    make_market,
    weekdays,
    write,
)

from finqc.engine import snapshot as producer

DAYS = weekdays(date(2024, 1, 1), 30)  # Week-ends at 4, 9, 14, 19, 24, 29.
WEEK_ENDS = [DAYS[i] for i in (4, 9, 14, 19, 24, 29)]
END = DAYS[19]
SPLIT_AT = 10  # SPLIT trades 10:1 from DAYS[10] on.
LATE_STATEMENT = 22  # LATESTMT's statement becomes available at DAYS[22], after END.
VINTAGE = "20240301T000000Z.parquet"


def isin(issuer: int, issue: str = "10") -> str:
    """A US ISIN with CUSIP issuer number `issuer` (characters 3-8)."""
    return f"US{issuer:06d}{issue}00"


# instrument: (ISIN, shares on today's split basis, vendor market-cap factor, statement)
# The vendor's market cap is factor * shares * split-adjusted close; a factor of 10 is a scale
# error like StanCorp's. Statements: "ok" known from the start, None no statement, "stale" a
# period ended more than 456 days before the sample, "late" available only at LATE_STATEMENT.
STOCKS: dict[str, tuple[str | None, float, float, str | None]] = {
    "BIG": (isin(1), 100, 1, "ok"),
    "FOREIGN": ("CA0000000002", 90, 1, "ok"),
    "NOISIN": (None, 80, 1, "ok"),
    "NOISINB": (isin(2), 80, 1, "ok"),  # NOISIN's exact cap, listed later.
    "BADCAP": (isin(3), 7, 10, "ok"),
    "NOSTMT": (isin(4), 6, 10, None),
    "STALE": (isin(5), 5, 10, "stale"),
    "LATESTMT": (isin(6), 4, 10, "late"),
    "SPLIT": (isin(7), 30, 1, "ok"),
    "CLA": (isin(8, "20"), 20.2, 1, "ok"),  # CLB's issuer, cap 1% higher, listed later.
    "CLB": (isin(8, "10"), 20, 1, "ok"),
    "TIA": (isin(9, "10"), 15, 1, "ok"),  # TIB's issuer, cap and first session.
    "TIB": (isin(9, "20"), 15, 1, "ok"),
    "TRA": (isin(10, "10"), 12, 1, "ok"),  # Tracking stocks: one issuer, caps 9% apart.
    "TRB": (isin(10, "20"), 11, 1, "ok"),
    "NEARA": (isin(11), 9, 1, "ok"),  # Caps 0.6% apart, different issuers.
    "NEARB": (isin(12), 9.05, 1, "ok"),
}
# First session in the cleaned instrument list, where it is not 2020-01-02.
FIRST_SESSION = {
    "NOISINB": date(2023, 6, 1),
    "CLA": date(2023, 6, 1),
    "CLB": date(2015, 1, 2),
}
RANKED = {
    "BIG", "NOISIN", "NOSTMT", "STALE", "LATESTMT", "SPLIT", "CLB", "TIA", "TRA", "TRB",
    "NEARA", "NEARB",
}  # fmt: skip
WIDE = producer.UniverseRules(buffer=20, warmup=3, tail=6, cashout=4)
ELIGIBLE = producer.UniverseRules(
    buffer=20, warmup=3, tail=6, cashout=4, eligibility=producer.US_ELIGIBLE
)


def make_eligibility_market(root: Path) -> Path:
    market = root / "us"
    write(
        market / "clean" / "instruments.parquet",
        [
            {"instrument_id": sid, "source_id": sid, "symbol": f"{sid}.US",
             "security_type": "Common Stock", "mic": "XNYS", "isin": code,
             "first_session": FIRST_SESSION.get(sid, date(2020, 1, 2))}
            for sid, (code, *_) in STOCKS.items()
        ],
    )  # fmt: skip
    rows = []
    for i, d in enumerate(DAYS):
        for sid, (_, shares, factor, _) in STOCKS.items():
            adjusted = 10.0 + i  # Split-adjusted close on today's basis.
            close = adjusted * 10 if sid == "SPLIT" and i < SPLIT_AT else adjusted
            volume = 1000.0 if sid == "CLA" else 10.0  # Liquidity plays no part.
            rows.append({
                "instrument_id": sid, "source_id": sid, "symbol": f"{sid}.US", "session": d,
                "open": close, "high": close, "low": close, "close": close, "volume": volume,
                "split_adj_close": adjusted, "adj_open": adjusted - 0.5, "adj_close": adjusted,
                "market_cap": factor * shares * adjusted, "tradable": True,
                "price_imprecise": False, "adj_imprecise": False, "adj_stuck": False,
            })  # fmt: skip
    write(market / "clean" / "daily.parquet", rows)
    (market / "clean" / "clean.json").write_text(json.dumps({
        "ruleset_version": "1",
        "outputs": {"daily.parquet": "c" * 64, "instruments.parquet": "d" * 64},
    }))  # fmt: skip
    statements: list[dict[str, Any]] = []
    for sid, (_, shares, _, kind) in STOCKS.items():
        if kind is None:
            continue
        available = {
            "ok": DAYS[0] - timedelta(days=30),
            "stale": DAYS[0] - timedelta(days=400),
            "late": DAYS[LATE_STATEMENT],
        }[kind]
        period_end = available - timedelta(days=100 if kind == "stale" else 30)
        statements.append({
            "source_id": sid, "symbol": f"{sid}.US", "period_end": period_end,
            "currency": "USD", "filing_date": available - timedelta(days=1),
            "available_date": available, "shares": float(shares),
            "total_assets": float(shares),  # Read by @2 and @3 only.
        })  # fmt: skip
    write(market / "fundamentals" / "ttm" / VINTAGE, statements)
    # An older vintage in which every stock's shares are 100x off: only the latest is read.
    older = [{**s, "shares": s["shares"] / 100} for s in statements]
    write(market / "fundamentals" / "ttm" / "20240101T000000Z.parquet", older)
    cal = [{"cal_date": d.strftime("%Y%m%d"), "is_open": 1} for d in DAYS]
    cal.append(
        {"cal_date": (DAYS[-1] + timedelta(days=3)).strftime("%Y%m%d"), "is_open": 1}
    )
    write(market / "tushare" / "us_tradecal" / "x.parquet", cal)
    return market


def ranked_at(snap: dict[str, Any]) -> dict[str, set[str]]:
    """Week-end date -> instruments with a market-cap observation (ranked in the buffer)."""
    out: dict[str, set[str]] = {}
    for f in snap["features"]:
        if f["name"] == "market_cap" and f["value"] is not None:
            day = f["available_at"].date().isoformat()
            out.setdefault(day, set()).add(f["instrument_id"])
    return out


def ever_ranked(snap: dict[str, Any]) -> set[str]:
    return set().union(*ranked_at(snap).values())


@pytest.fixture
def market(tmp_path: Path) -> Path:
    return make_eligibility_market(tmp_path)


def build(
    market: Path, tmp_path: Path, rules: producer.UniverseRules, **kwargs: Any
) -> dict[str, Any]:
    name = f"{len(list(tmp_path.glob('work/*.duckdb')))}.duckdb"
    return load(
        producer.build(
            market, tmp_path / "snaps", tmp_path / "work" / name, rules, **kwargs
        )
    )


def test_rule_removes_foreign_bad_caps_and_duplicate_classes(
    market: Path, tmp_path: Path
) -> None:
    snap = build(market, tmp_path, ELIGIBLE, name_prefix="us-elig")
    weeks = ranked_at(snap)

    # Non-US ISIN out, missing ISIN in; cap 10x the statement shares out, but kept with no
    # statement or only a stale one. Classes of one company: the earliest listed is kept
    # (CLB over the more traded CLA with a cap 1% off, NOISIN over NOISINB with no ISIN and the
    # same cap), the lower id on a tie (TIA). Tracking stocks (TRA, TRB) and different issuers
    # with near caps (NEARA, NEARB) stay apart.
    assert ever_ranked(snap) == RANKED
    assert set(snap["snap"].instruments) == RANKED
    # SPLIT's raw close is 10x its split-adjusted close before the split; the statement's
    # shares are on today's basis, so it is consistent at every week-end.
    assert all("SPLIT" in weeks[d.isoformat()] for d in WEEK_ENDS)
    # LATESTMT is eligible until its statement is known, then dropped as a bad cap.
    assert [("LATESTMT" in weeks.get(d.isoformat(), set())) for d in WEEK_ENDS] == [
        True, True, True, True, False, False
    ]  # fmt: skip

    evidence = snap["manifest"]["source_evidence"]
    assert json.loads(evidence["universe_rules"])["eligibility"] == "us_eligible@1"
    assert evidence["eligibility_statements"] == f"fundamentals/ttm/{VINTAGE}"
    assert "end" not in evidence


def test_without_the_rule_everything_is_ranked(market: Path, tmp_path: Path) -> None:
    snap = build(market, tmp_path, WIDE)
    assert ever_ranked(snap) == set(STOCKS)
    assert "eligibility" not in json.loads(
        snap["manifest"]["source_evidence"]["universe_rules"]
    )
    assert "eligibility_statements" not in snap["manifest"]["source_evidence"]


def test_buffer_is_ranked_among_eligible_names(market: Path, tmp_path: Path) -> None:
    two = producer.UniverseRules(buffer=2, warmup=3, tail=6, cashout=4)
    plain = build(market, tmp_path, two)
    assert all(v == {"BIG", "FOREIGN"} for v in ranked_at(plain).values())
    # FOREIGN is out and NOISINB is NOISIN's second class, so NOISIN is second.
    rule = producer.UniverseRules(
        buffer=2, warmup=3, tail=6, cashout=4, eligibility=producer.US_ELIGIBLE
    )
    elig = build(market, tmp_path, rule, name_prefix="us-elig2")
    weeks = ranked_at(elig)
    assert sorted(weeks) == [d.isoformat() for d in WEEK_ENDS]
    assert all(v == {"BIG", "NOISIN"} for v in weeks.values())


def test_default_output_is_unchanged(tmp_path: Path) -> None:
    market = make_market(tmp_path / "plain")
    rules = producer.UniverseRules(
        buffer=RULES.buffer, warmup=RULES.warmup, tail=RULES.tail,
        cashout=RULES.cashout, eligibility=None,
    )  # fmt: skip
    assert rules == RULES
    assert rules == producer.UniverseRules(
        buffer=RULES.buffer, warmup=RULES.warmup, tail=RULES.tail,
        cashout=RULES.cashout, halt_exit=None,
    )  # fmt: skip
    assert "eligibility" not in rules.evidence()
    assert "halt_exit" not in rules.evidence()
    snap = build(market, tmp_path, rules)
    assert snap["manifest"]["snapshot_id"] == FULL_SNAPSHOT_ID


def test_unknown_rules_are_refused(market: Path, tmp_path: Path) -> None:
    rules = producer.UniverseRules(buffer=20, eligibility="us_eligible@0")
    with pytest.raises(ValueError, match="unknown eligibility rule"):
        build(market, tmp_path, rules)
    rules = producer.UniverseRules(buffer=20, halt_exit="halt_exit@0")
    with pytest.raises(ValueError, match="unknown halt-exit rule"):
        build(market, tmp_path, rules)


def test_end_with_the_rule_sees_nothing_later(market: Path, tmp_path: Path) -> None:
    cut = build(market, tmp_path, ELIGIBLE, end=END, name_prefix="us-elig-disc")
    full = build(market, tmp_path, ELIGIBLE, name_prefix="us-elig")
    manifest, daily = cut["manifest"], cut["daily"]

    evidence = manifest["source_evidence"]
    assert evidence["end"] == END.isoformat()
    assert json.loads(evidence["universe_rules"])["eligibility"] == "us_eligible@1"
    assert max(manifest["close_times"]) == max(cut["sessions"]) == END.isoformat()
    assert max(s for s, _ in daily) == END.isoformat()
    end_close = producer._close_time(END)
    assert all(f["available_at"] <= end_close for f in cut["features"])
    # LATESTMT's statement arrives after END, so the cut snapshot ranks it at every week-end.
    weeks = ranked_at(cut)
    assert all("LATESTMT" in weeks[d.isoformat()] for d in WEEK_ENDS[:4])
    assert ever_ranked(cut) == RANKED
    # Everything up to END is what the full eligible snapshot holds up to END.
    assert daily == {k: v for k, v in full["daily"].items() if k[0] <= END.isoformat()}
    key = ("instrument_id", "available_at", "value")
    assert sorted(tuple(f[k] for k in key) for f in cut["features"]) == sorted(
        tuple(f[k] for k in key)
        for f in full["features"]
        if f["available_at"] <= end_close
    )


# halt_exit@1 ---------------------------------------------------------------------------------

HALT_RULES = producer.UniverseRules(buffer=3, warmup=3, tail=3, cashout=4)
HALT_EXIT = producer.UniverseRules(
    buffer=3, warmup=3, tail=3, cashout=4, halt_exit=producer.HALT_EXIT
)
HALT_FROM = 10  # HALTED's rows are imprecise (frozen adjusted close) from DAYS[10] on.


def make_halt_market(root: Path) -> Path:
    """ALWAYS ranks throughout. HALTED and CHEAP rank until DAYS[9]; then HALTED's rows are all
    halts while its vendor history goes on, and CHEAP trades below the $5 minimum."""
    market = root / "us"
    ids = ["ALWAYS", "HALTED", "CHEAP"]
    write(
        market / "clean" / "instruments.parquet",
        [
            {"instrument_id": sid, "source_id": sid, "symbol": f"{sid}.US",
             "security_type": "Common Stock", "mic": "XNYS"}
            for sid in ids
        ],
    )  # fmt: skip
    rows = []
    for i, d in enumerate(DAYS):
        for sid in ids:
            close = 10.0 + i
            if sid == "CHEAP" and i >= HALT_FROM:
                close = 4.0
            halted = sid == "HALTED" and i >= HALT_FROM
            rows.append({
                "instrument_id": sid, "source_id": sid, "symbol": f"{sid}.US", "session": d,
                "open": close, "high": close, "low": close, "close": close, "volume": 100.0,
                "split_adj_close": close, "adj_open": close - 0.5, "adj_close": close,
                "market_cap": {"ALWAYS": 300.0, "HALTED": 200.0, "CHEAP": 100.0}[sid],
                "tradable": True, "price_imprecise": False, "adj_imprecise": halted,
                "adj_stuck": halted,
            })  # fmt: skip
    write(market / "clean" / "daily.parquet", rows)
    (market / "clean" / "clean.json").write_text(json.dumps({
        "ruleset_version": "2",
        "outputs": {"daily.parquet": "e" * 64, "instruments.parquet": "f" * 64},
    }))  # fmt: skip
    cal = [{"cal_date": d.strftime("%Y%m%d"), "is_open": 1} for d in DAYS]
    cal.append(
        {"cal_date": (DAYS[-1] + timedelta(days=3)).strftime("%Y%m%d"), "is_open": 1}
    )
    write(market / "tushare" / "us_tradecal" / "x.parquet", cal)
    return market


def rows_of(snap: dict[str, Any], sid: str) -> list[dict[str, Any]]:
    return [r for (_, i), r in sorted(snap["daily"].items()) if i == sid]


def test_halt_exit_cashes_out_a_span_ending_in_a_halt(tmp_path: Path) -> None:
    market = make_halt_market(tmp_path)
    old = build(market, tmp_path, HALT_RULES)
    new = build(market, tmp_path, HALT_EXIT, name_prefix="us-halt")
    last_top = DAYS[9]  # HALTED's last top-3 week-end; its span ends 3 sessions later.
    hi = DAYS.index(last_top) + HALT_RULES.tail

    # Without the rule HALTED's span ends on a halt: every session after its last top week is
    # suspended and nothing ever lets a held position be sold.
    stuck = rows_of(old, "HALTED")
    assert stuck[-1]["session"] == DAYS[hi].isoformat()
    after = [r for r in stuck if r["session"] >= DAYS[HALT_FROM].isoformat()]
    assert after and all(r["suspended"] and r["sell_at_open"] == "no" for r in after)
    assert old["manifest"]["listing"]["HALTED"][1] == DAYS[hi + 1].isoformat()

    # With the rule it gets `cashout` sell-only sessions at its last precise close (DAYS[9]).
    exits = rows_of(new, "HALTED")
    cashout = [r for r in exits if r["buy_reason"] == "delisted"]
    assert [r["session"] for r in cashout] == [
        d.isoformat() for d in DAYS[hi + 1 : hi + 1 + HALT_EXIT.cashout]
    ]
    precise = old["daily"][(DAYS[HALT_FROM - 1].isoformat(), "HALTED")]["close"]
    assert all(
        r["sell_at_open"] == "yes" and r["close"] == r["open"] == precise
        and "halt_exit@1" in r["evidence"]
        for r in cashout
    )  # fmt: skip
    assert new["manifest"]["listing"]["HALTED"][1] == (
        DAYS[hi + 1 + HALT_EXIT.cashout].isoformat()
    )
    # Everything else is unchanged: CHEAP's span ends on a tradable session, ALWAYS never ends.
    for sid in ("ALWAYS", "CHEAP"):
        assert rows_of(new, sid) == rows_of(old, sid)
    assert [r for r in exits if r["buy_reason"] != "delisted"] == stuck
    assert json.loads(new["manifest"]["source_evidence"]["universe_rules"])[
        "halt_exit"
    ] == "halt_exit@1"  # fmt: skip


def test_halt_exit_changes_nothing_without_halts(tmp_path: Path) -> None:
    market = make_market(tmp_path / "plain")
    rules = producer.UniverseRules(
        buffer=RULES.buffer, warmup=RULES.warmup, tail=RULES.tail,
        cashout=RULES.cashout, halt_exit=producer.HALT_EXIT,
    )  # fmt: skip
    plain = build(market, tmp_path, RULES)
    with_rule = build(market, tmp_path, rules, name_prefix="us-halt")
    assert with_rule["daily"] == plain["daily"]
    assert with_rule["manifest"]["listing"] == plain["manifest"]["listing"]
    assert plain["manifest"]["snapshot_id"] == FULL_SNAPSHOT_ID


# Snapshot ids of the opt-in rules on these synthetic data, built by FinQc 83a394e, before
# `us_eligible@2` existed. A different id means the output of `us_eligible@1` or `halt_exit@1`
# changed; snapshots built with them must stay reproducible byte for byte.
ELIGIBLE_ID = "2f34656a21db40135aea12cf3350e5034cac28800c29b96612cf25812b1e6c33"
ELIGIBLE_CUT_ID = "f881d170305527645a3012906bed3c6ee17c7e6cc86881a4dd8345c0de0b11c3"
HALT_EXIT_ID = "4e93a07be6f5aa3bf0eb9e62ebbdbecf0392a324f805892f70bb6fe4fdd7a3ff"


def test_opt_in_outputs_are_pinned(market: Path, tmp_path: Path) -> None:
    full = build(market, tmp_path, ELIGIBLE, name_prefix="us-elig")
    cut = build(market, tmp_path, ELIGIBLE, end=END, name_prefix="us-elig-disc")
    halt = build(
        make_halt_market(tmp_path / "halt"), tmp_path, HALT_EXIT, name_prefix="h"
    )
    assert full["manifest"]["snapshot_id"] == ELIGIBLE_ID
    assert cut["manifest"]["snapshot_id"] == ELIGIBLE_CUT_ID
    assert halt["manifest"]["snapshot_id"] == HALT_EXIT_ID
