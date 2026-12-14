"""The US snapshot producer cut at `end`: nothing after `end` leaks in, and stocks still trading
after `end` are not treated as delisted."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from trademaster.backtest import Snapshot

from finqc.engine import snapshot as producer

RULES = producer.UniverseRules(buffer=3, warmup=3, tail=6, cashout=4)
# Built from these synthetic data by the producer as it was before `end` existed (FinQc 3701950),
# re-pinned for SNAPSHOT_VERSION 2 (the fixture has no imprecise rows, so only the version moved
# the id: version 1 still reproduces the old id). A different id means the default output changed.
FULL_SNAPSHOT_ID = "5c88a8089b490f24756e592094224729b20ed09b56afe14267326cb376c8164a"


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    d = start
    while len(days) < count:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


DAYS = weekdays(date(2024, 1, 1), 30)  # Mondays to Fridays; week-ends at 4, 9, ..., 29.
END = DAYS[19]  # A Friday.


def write(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), path)


def make_market(root: Path) -> Path:
    """LIVE and SMALL trade throughout; GONE's history ends before `END`, LATE's after it;
    RISER is tiny until after `END`, then the largest stock."""
    market = root / "us"
    ids = ["LIVE", "GONE", "LATE", "SMALL", "RISER"]
    write(
        market / "clean" / "instruments.parquet",
        [
            {"instrument_id": sid, "symbol": f"{sid}.US", "security_type": "Common Stock",
             "mic": "XNYS"}
            for sid in ids
        ],
    )  # fmt: skip
    caps = {"LIVE": 300.0, "GONE": 200.0, "LATE": 250.0, "SMALL": 50.0}
    rows = []
    for i, d in enumerate(DAYS):
        for sid in ids:
            if (sid == "GONE" and i > 12) or (sid == "LATE" and i > 24):
                continue  # Vendor history ends.
            cap = caps.get(sid, 1000.0 if i >= 22 else 10.0)
            close = 10.0 + i + len(sid)
            rows.append({
                "instrument_id": sid, "source_id": sid, "symbol": f"{sid}.US", "session": d,
                "open": close, "high": close, "low": close, "close": close, "volume": 100.0,
                "split_adj_close": close, "adj_open": close - 0.5, "adj_close": close,
                "market_cap": cap, "tradable": True,
                "price_imprecise": False, "adj_imprecise": False,
            })  # fmt: skip
    write(market / "clean" / "daily.parquet", rows)
    (market / "clean" / "clean.json").write_text(json.dumps({
        "ruleset_version": "1",
        "outputs": {"daily.parquet": "a" * 64, "instruments.parquet": "b" * 64},
    }))  # fmt: skip
    cal = [{"cal_date": d.strftime("%Y%m%d"), "is_open": 1} for d in DAYS]
    cal.append(
        {"cal_date": (DAYS[-1] + timedelta(days=3)).strftime("%Y%m%d"), "is_open": 1}
    )
    write(market / "tushare" / "us_tradecal" / "x.parquet", cal)
    return market


def load(out: Path) -> dict[str, Any]:
    snap = Snapshot.open(out)
    manifest = json.loads((out / "manifest.json").read_text())
    market = json.loads(snap.market_path.read_bytes())
    features = pq.read_table(out / manifest["features"]["file"]).to_pylist()
    return {
        "snap": snap,
        "manifest": manifest,
        "sessions": market["sessions"],
        "next_session": market["next_session"],
        "daily": {(r["session"], r["instrument_id"]): r for r in market["rows"]},
        "features": features,
    }


def cashouts(daily: dict[tuple[str, str], dict[str, Any]], sid: str) -> list[str]:
    return sorted(
        s for (s, i), r in daily.items() if i == sid and r["buy_reason"] == "delisted"
    )


@pytest.fixture
def market(tmp_path: Path) -> Path:
    return make_market(tmp_path)


def test_snapshot_cut_at_end_sees_nothing_later(market: Path, tmp_path: Path) -> None:
    out = producer.build(
        market, tmp_path / "snaps", tmp_path / "work" / "cut.duckdb", RULES,
        end=END, name_prefix="us-disc",
    )  # fmt: skip
    cut = load(out)
    manifest, daily = cut["manifest"], cut["daily"]

    assert out.name == "us-disc-" + "a" * 12
    assert manifest["source_evidence"]["end"] == END.isoformat()
    assert max(manifest["close_times"]) == max(cut["sessions"]) == END.isoformat()
    assert max(s for s, _ in daily) == END.isoformat()
    end_close = producer._close_time(END)
    assert cut["features"] and all(
        f["available_at"] <= end_close for f in cut["features"]
    )
    # RISER ranks in the buffer only after END, so the cut snapshot does not know it.
    assert set(cut["snap"].instruments) == {"LIVE", "GONE", "LATE", "SMALL"}
    # LATE trades past END: no sell-only sessions, still listed at the end.
    assert cashouts(daily, "LATE") == []
    assert manifest["listing"]["LATE"][1] is None
    assert daily[(END.isoformat(), "LATE")]["close"] is not None
    # GONE's history ends before END: it is still cashed out.
    assert cashouts(daily, "GONE") == [d.isoformat() for d in DAYS[13:17]]
    assert manifest["listing"]["GONE"][1] == DAYS[17].isoformat()
    # The next session is the calendar's day after END, a label only.
    assert cut["next_session"] == DAYS[20].isoformat()

    # Rows up to END are the same as in the full snapshot.
    full = load(
        producer.build(
            market, tmp_path / "snaps", tmp_path / "work" / "full.duckdb", RULES
        )
    )
    kept = {
        k: v
        for k, v in full["daily"].items()
        if k[0] <= END.isoformat() and k[1] != "RISER"
    }
    assert daily == kept


def test_snapshot_without_end_is_unchanged(market: Path, tmp_path: Path) -> None:
    out = producer.build(
        market, tmp_path / "snaps", tmp_path / "work" / "w.duckdb", RULES
    )
    full = load(out)

    assert out.name == "us-top3-" + "a" * 12
    assert "end" not in full["manifest"]["source_evidence"]
    assert max(full["manifest"]["close_times"]) == DAYS[-1].isoformat()
    assert "RISER" in full["snap"].instruments
    # Uncut, LATE's history ends before the sample end, so it is cashed out.
    assert cashouts(full["daily"], "LATE") == [d.isoformat() for d in DAYS[25:29]]
    assert full["manifest"]["snapshot_id"] == FULL_SNAPSHOT_ID


def test_end_needs_its_own_name(market: Path, tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        producer.build(
            market, tmp_path / "snaps", tmp_path / "w.duckdb", RULES, end=END
        )
