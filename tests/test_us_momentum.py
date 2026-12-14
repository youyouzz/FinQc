"""Momentum core, its TradeMaster adapter, and the US snapshot producer on synthetic data."""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from trademaster.backtest import (
    DailyPrice,
    Feature,
    Instrument,
    Policy,
    Snapshot,
    backtest,
)

from finqc.engine import snapshot as producer
from finqc.engine.adapters import MARKET_CAP, Momentum
from finqc.strategies.momentum import (
    MomentumParams,
    drop_untraded,
    is_rebalance,
    momentum_score,
    momentum_weights,
    select_universe,
)

SMALL = MomentumParams(
    universe_size=3, holdings=2, lookback=4, skip=1, invested=Decimal(1)
)


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    d = start
    while len(days) < count:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


# --- core -----------------------------------------------------------------------------------


def test_rebalances_on_the_first_decision_of_each_month() -> None:
    assert is_rebalance(date(2024, 1, 5), None)
    assert not is_rebalance(date(2024, 1, 26), date(2024, 1, 5))
    assert is_rebalance(date(2024, 2, 2), date(2024, 1, 26))
    assert is_rebalance(date(2025, 1, 3), date(2024, 1, 5))


def test_universe_ranks_known_market_caps_and_breaks_ties_by_id() -> None:
    caps = {"A": 1.0, "B": 3.0, "C": None, "D": 3.0, "E": float("nan"), "F": 0.0}
    assert select_universe(caps, 2) == ["B", "D"]
    assert select_universe(caps, 10) == ["B", "D", "A"]


def test_score_skips_the_recent_month_and_needs_today() -> None:
    # Window of 5 closes: start, ..., formation end (index -2), today (index -1).
    assert momentum_score([10, 11, 12, 15, 1], SMALL) == pytest.approx(0.5)
    assert momentum_score([10, 11, 12, 15, None], SMALL) is None
    assert momentum_score([None, 11, 12, 15, 16], SMALL) is None
    assert momentum_score([10, 11, 12, None, 16], SMALL) is None
    assert momentum_score([10, 11, 12, 15], SMALL) is None


def test_weights_hold_the_top_scores_equally() -> None:
    closes: dict[str, list[float | None]] = {
        "A": [10, 0, 0, 12, 1],  # +20%
        "B": [10, 0, 0, 15, 1],  # +50%
        "C": [10, 0, 0, 11, 1],  # +10%
        "D": [10, 0, 0, 30, None],  # no close today
    }
    assert momentum_weights(closes, SMALL) == {"B": Decimal("0.5"), "A": Decimal("0.5")}
    third = MomentumParams(holdings=3, invested=Decimal(1))
    assert momentum_weights({}, third) == {}
    assert (Decimal(1) / 3).quantize(Decimal("1e-8")) * 3 <= 1


def test_untraded_targets_are_dropped_between_rebalances() -> None:
    targets = {"A": Decimal("0.5"), "B": Decimal("0.5")}
    assert drop_untraded(targets, {"A": 1.0, "B": 2.0}) is None
    assert drop_untraded(targets, {"A": 1.0, "B": None}) == {"A": Decimal("0.5")}


# --- adapter on the engine -------------------------------------------------------------------


def test_adapter_exits_a_delisted_holding_before_its_listing_ends(
    tmp_path: Path,
) -> None:
    """B rises most and is bought; its history ends mid-month, then it is sell-only."""
    days = weekdays(date(2024, 1, 1), 40)
    end_b = 25  # B's last real session index; sessions 26..30 are synthetic cash-out.
    delisted_on = days[31]
    paths = {
        "A": [100 + i for i in range(40)],
        "B": [100 + 3 * i for i in range(40)],
        "C": [100 - i for i in range(40)],
    }
    rows = []
    for i, d in enumerate(days):
        for s, closes in paths.items():
            if s == "B" and i > end_b:
                if d < delisted_on:
                    px = Decimal(closes[end_b])
                    rows.append(DailyPrice(d, s, px, px, buy_at_open="no", buy_reason="delisted",
                                           evidence="cash-out"))  # fmt: skip
                continue
            rows.append(DailyPrice(d, s, closes[i], closes[i], evidence="synthetic",
                                   adjusted_close=float(closes[i])))  # fmt: skip
    features = [
        Feature(s, MARKET_CAP, 1e9, producer._close_time(d))
        for d in days[:end_b + 1] for s in paths
    ]  # fmt: skip
    snap = Snapshot.create(
        tmp_path / "snap",
        sessions=days,
        next_session=days[-1] + timedelta(days=3),
        instruments=[
            Instrument(
                s,
                venue="nyse",
                buy_lot_size=1,
                settlement="t0",
                currency="USD",
                delisted_on=delisted_on if s == "B" else None,
            )
            for s in paths
        ],
        daily=rows,
        features=features,
        close_times={d: producer._close_time(d) for d in days},
    )
    strategy = Momentum(SMALL)
    zero = Policy(commission_ppm=0, minimum_commission=0, sell_stamp_duty_ppm=0,
                  sse_transfer_fee_ppm=0, buy_cap_ppm=100_000, enforce_price_limits=False)  # fmt: skip
    result = backtest(snap, strategy, schedule="week_end", initial_cash=100_000, policy=zero,
                      detail=True)  # fmt: skip

    assert result.summary["status"] == "completed"
    sells_b = [
        f for f in result.fills if f["instrument_id"] == "B" and f["side"] == "sell"
    ]
    assert sells_b and all(
        date.fromisoformat(f["session"]) < delisted_on for f in sells_b
    )
    assert int(sells_b[-1]["price"]) == closes_at(paths["B"], end_b)
    assert "B" not in strategy.targets


def closes_at(closes: list[int], index: int) -> int:
    return closes[index] * 100_000_000


# --- snapshot producer -----------------------------------------------------------------------


def write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), path)


def test_producer_marks_gaps_cashouts_and_universe_exits(tmp_path: Path) -> None:
    days = weekdays(date(2024, 1, 1), 30)
    market = tmp_path / "us"
    instruments = [
        {"instrument_id": "BIG", "symbol": "BIG.US", "security_type": "Common Stock",
         "mic": "XNYS"},
        {"instrument_id": "GONE", "symbol": "GONE.US", "security_type": "Common Stock",
         "mic": "XNAS"},
        {"instrument_id": "SMALL", "symbol": "SMALL.US", "security_type": "Common Stock",
         "mic": "XNAS"},
        {"instrument_id": "FUND", "symbol": "FUND.US", "security_type": "Mutual Fund",
         "mic": "XNYS"},
    ]  # fmt: skip
    rows = []
    for i, d in enumerate(days):
        for sid, cap in (
            ("BIG", 300.0),
            ("GONE", 200.0),
            ("SMALL", 100.0),
            ("FUND", 900.0),
        ):
            if sid == "GONE" and i > 12:
                continue  # Vendor history ends: delisted.
            if sid == "BIG" and i == 7:
                continue  # One missing session: a halt.
            close = (
                4.0 if (sid == "SMALL" and i >= 20) else 10.0
            )  # Below $5: ineligible.
            rows.append({
                "instrument_id": sid, "source_id": sid, "symbol": f"{sid}.US", "session": d,
                "open": close, "high": close, "low": close, "close": close,
                "volume": 0.0 if (sid == "BIG" and i == 8) else 100.0,
                "split_adj_close": 10.0, "adj_open": 9.5, "adj_close": 9.87654,
                "market_cap": cap, "tradable": not (sid == "BIG" and i == 8),
                "price_imprecise": False,
                "adj_imprecise": sid == "BIG" and i == 11,  # e.g. a frozen adjusted close
            })  # fmt: skip
    write(market / "clean" / "daily.parquet", rows)
    write(market / "clean" / "instruments.parquet", instruments)
    (market / "clean" / "clean.json").write_text(json.dumps({
        "ruleset_version": "1",
        "outputs": {"daily.parquet": "a" * 64, "instruments.parquet": "b" * 64},
    }))  # fmt: skip
    cal = [{"cal_date": d.strftime("%Y%m%d"), "is_open": 1} for d in days]
    cal.append(
        {"cal_date": (days[-1] + timedelta(days=3)).strftime("%Y%m%d"), "is_open": 1}
    )
    write(market / "tushare" / "us_tradecal" / "x.parquet", cal)

    rules = producer.UniverseRules(buffer=2, warmup=3, tail=6, cashout=4)
    out = producer.build(
        market, tmp_path / "snaps", tmp_path / "work" / "w.duckdb", rules
    )
    snap = Snapshot.open(out)
    data = json.loads(snap.market_path.read_bytes())
    manifest = json.loads((out / "manifest.json").read_text())
    daily = {(r["session"], r["instrument_id"]): r for r in data["rows"]}

    assert set(snap.instruments) == {"BIG", "GONE", "SMALL"}  # The fund is excluded.
    # BIG: the missing session is a halt; the zero-volume session blocks both sides.
    halt = daily[(days[7].isoformat(), "BIG")]
    assert halt["suspended"] and halt["close"] is None
    blocked = daily[(days[8].isoformat(), "BIG")]
    assert (blocked["buy_at_open"], blocked["sell_at_open"]) == ("no", "no")
    imprecise = daily[(days[11].isoformat(), "BIG")]
    assert imprecise["suspended"] and imprecise["close"] is None
    assert "imprecise" in imprecise["evidence"]
    normal = daily[(days[9].isoformat(), "BIG")]
    assert (normal["open"], normal["close"]) == (
        950_000_000,
        987_650_000,
    )  # Adjusted, 4 dp.
    # GONE: four sell-only sessions at the last close, then out of the listing.
    cashout = [daily[(d.isoformat(), "GONE")] for d in days[13:17]]
    assert all(r["buy_at_open"] == "no" and r["sell_at_open"] == "yes" for r in cashout)
    assert all(r["close"] == 987_650_000 for r in cashout)
    assert (days[17].isoformat(), "GONE") not in daily
    assert manifest["listing"]["GONE"][1] == days[17].isoformat()
    # SMALL: its market cap goes to None the week it drops out of the buffer.
    week_ends = [d for d in days if d.weekday() == 4]
    in_buffer = snap.day(week_ends[2]).scores(MARKET_CAP)
    assert in_buffer["SMALL"] == 100.0 and in_buffer["BIG"] == 300.0
    dropped = snap.day(week_ends[4]).scores(MARKET_CAP)
    assert "SMALL" in dropped and dropped["SMALL"] is None


def test_exposure_overlay_moves_the_book_to_cash_and_back(tmp_path: Path) -> None:
    """Exposure 0 from day 15 sells everything at the next decision; 1 from day 30 rebuys."""
    from finqc.strategies.overlay import ExposureSchedule

    days = weekdays(date(2024, 1, 1), 45)
    paths = {"A": [100 + i for i in range(45)], "B": [100 + 2 * i for i in range(45)]}
    rows = [
        DailyPrice(
            d,
            s,
            closes[i],
            closes[i],
            evidence="synthetic",
            adjusted_close=float(closes[i]),
        )
        for i, d in enumerate(days)
        for s, closes in paths.items()
    ]
    features = [
        Feature(s, MARKET_CAP, 1e9, producer._close_time(d))
        for d in days
        for s in paths
    ]
    snap = Snapshot.create(
        tmp_path / "snap",
        sessions=days,
        next_session=days[-1] + timedelta(days=3),
        instruments=[
            Instrument(s, venue="nyse", buy_lot_size=1, settlement="t0", currency="USD")
            for s in paths
        ],
        daily=rows,
        features=features,
        close_times={d: producer._close_time(d) for d in days},
    )
    schedule = ExposureSchedule({days[0]: 1.0, days[15]: 0.0, days[30]: 1.0})
    zero = Policy(commission_ppm=0, minimum_commission=0, sell_stamp_duty_ppm=0,
                  sse_transfer_fee_ppm=0, buy_cap_ppm=100_000, enforce_price_limits=False)  # fmt: skip
    result = backtest(snap, Momentum(SMALL, exposure=schedule), schedule="week_end",
                      initial_cash=100_000, policy=zero, detail=True)  # fmt: skip

    assert result.summary["status"] == "completed"
    fills = [(date.fromisoformat(f["session"]), f["side"]) for f in result.fills]
    sells = [d for d, side in fills if side == "sell"]
    buys = [d for d, side in fills if side == "buy"]
    assert sells and all(days[15] < d <= days[21] for d in sells)
    assert any(d < days[15] for d in buys) and any(d > days[30] for d in buys)
    assert not [d for d in buys if days[15] < d <= days[30]]
