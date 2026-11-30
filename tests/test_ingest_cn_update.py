from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from finqc.features import pit
from finqc.ingest import cn, tables

SH = cn.SHANGHAI
STOCKS = ("000001.SZ", "600000.SH")


def _weekdays(start: date, end: date) -> list[date]:
    days, day = [], start
    while day <= end:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


class FakeTushare:
    """Answers the endpoints `finqc.ingest.cn` calls; weekdays are sessions."""

    def __init__(self, empty: dict[tuple[str, str], bool] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.empty = empty or {}

    def query(
        self, api_name: str, *, fields: str, limit: int, offset: int, **params: object
    ) -> pd.DataFrame:
        self.calls.append((api_name, params))
        if offset:
            return pd.DataFrame(columns=fields.split(","))
        day = str(params.get("trade_date", ""))
        if self.empty.get((api_name, day)):
            return pd.DataFrame(columns=fields.split(","))
        rows: list[dict[str, Any]]
        if api_name == "trade_cal":
            start = datetime.strptime(str(params["start_date"]), "%Y%m%d").date()
            end = datetime.strptime(str(params["end_date"]), "%Y%m%d").date()
            rows = []
            day_ = start
            while day_ <= end:
                rows.append(
                    {
                        "exchange": params["exchange"],
                        "cal_date": day_.strftime("%Y%m%d"),
                        "is_open": int(day_.weekday() < 5),
                        "pretrade_date": None,
                    }
                )
                day_ += timedelta(days=1)
        elif api_name in ("daily", "index_daily"):
            if api_name == "index_daily":
                start = datetime.strptime(str(params["start_date"]), "%Y%m%d").date()
                end = datetime.strptime(str(params["end_date"]), "%Y%m%d").date()
                keys = [(str(params["ts_code"]), d) for d in _weekdays(start, end)]
            else:
                keys = [(s, datetime.strptime(day, "%Y%m%d").date()) for s in STOCKS]
            rows = [
                {
                    "ts_code": code,
                    "trade_date": d.strftime("%Y%m%d"),
                    "open": 10.0,
                    "high": 11.0,
                    "low": 9.0,
                    "close": 10.0 + d.day,
                    "pre_close": 10.0,
                    "vol": 100.0,
                    "amount": 1000.0,
                }
                for code, d in keys
            ]
        elif api_name == "adj_factor":
            rows = [
                {"ts_code": s, "trade_date": day, "adj_factor": 1.5} for s in STOCKS
            ]
        elif api_name == "daily_basic":
            rows = [
                {"ts_code": s, "trade_date": day, "turnover_rate": 1.0, "total_mv": 2.0}
                for s in STOCKS
            ]
        elif api_name == "stk_limit":
            rows = [
                {"ts_code": s, "trade_date": day, "up_limit": 11.0, "down_limit": 9.0}
                for s in STOCKS
            ]
        elif api_name in ("suspend_d", "stock_st"):
            rows = []
        elif api_name == "stock_basic":
            rows = (
                [
                    {"ts_code": s, "symbol": s[:6], "name": s, "list_status": "L"}
                    for s in STOCKS
                ]
                if params["list_status"] == "L"
                else []
            )
        else:
            raise AssertionError(api_name)
        return pd.DataFrame(rows, columns=fields.split(","))


def _write(path: Path, rows: list[dict[str, Any]], dataset: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = {f.name: [r.get(f.name) for r in rows] for f in cn.schema(dataset)}
    pq.write_table(pa.Table.from_pydict(columns, schema=cn.schema(dataset)), path)


@pytest.fixture
def store(tmp_path: Path) -> Path:
    """A plan store holding sessions through Wednesday 2026-11-25."""
    root = tmp_path / "market" / "cn" / "full-a"
    raw = root / "raw"
    cal = [
        {
            "exchange": ex,
            "cal_date": d.strftime("%Y%m%d"),
            "is_open": int(d.weekday() < 5),
        }
        for ex in ("SSE", "SZSE")
        for d in (date(2026, 11, 1) + timedelta(days=i) for i in range(25))
    ]
    _write(raw / "trade_cal" / "cal.parquet", cal, "trade_cal")
    for d in _weekdays(date(2026, 11, 23), date(2026, 11, 25)):
        key = d.strftime("%Y%m%d")
        _write(
            raw / "daily" / f"{key}.parquet",
            [{"ts_code": s, "trade_date": key, "close": 1.0} for s in STOCKS],
            "daily",
        )
    _write(
        raw / "index_daily" / "hs300.parquet",
        [
            {"ts_code": "000300.SH", "trade_date": d.strftime("%Y%m%d"), "close": 100.0}
            for d in _weekdays(date(2026, 11, 2), date(2026, 11, 25))
        ],
        "index_daily",
    )
    _write(
        raw / "stock_basic" / "L.parquet",
        [{"ts_code": "OLD.SZ", "list_status": "L"}],
        "stock_basic",
    )
    return root


def _at(day: date, hour: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=SH)


def test_complete_through_waits_for_evening() -> None:
    sessions = _weekdays(date(2026, 11, 23), date(2026, 12, 4))
    monday = date(2026, 11, 30)
    assert cn.complete_through(sessions, _at(monday, 17)) == date(2026, 11, 27)
    assert cn.complete_through(sessions, _at(monday, 18)) == monday
    assert cn.complete_through(sessions, _at(date(2026, 11, 29), 12)) == date(
        2026, 11, 27
    )


def test_update_fetches_missing_sessions(store: Path) -> None:
    result = cn.update(store, FakeTushare(), now=_at(date(2026, 11, 30), 19))
    assert result.sessions == ["2026-11-26", "2026-11-27", "2026-11-30"]
    assert not result.failures
    daily = sorted(
        p.name.split("@")[0] for p in (store / "updates" / "daily").iterdir()
    )
    assert daily == ["20261126", "20261127", "20261130"]
    assert not (
        store / "updates" / "suspend_d"
    ).exists()  # empty sessions write nothing
    index = list((store / "updates" / "index_daily").iterdir())
    assert len(index) == 1 and index[0].name.startswith("000300.SH-20261126-20261130@")
    record = json.loads((store / "updates.jsonl").read_text().splitlines()[-1])
    assert record["through"] == "2026-11-30" and record["datasets"]["daily"] == 6


def test_update_stops_before_an_incomplete_session(store: Path) -> None:
    fake = FakeTushare(empty={("daily_basic", "20261127"): True})
    result = cn.update(store, fake, now=_at(date(2026, 11, 30), 19))
    assert result.sessions == ["2026-11-26"]
    assert result.failures and "incomplete" in result.failures[0]
    written = {p.name.split("@")[0] for p in (store / "updates" / "daily").iterdir()}
    assert written == {"20261126"}  # neither the gap nor the session after it
    index = next((store / "updates" / "index_daily").iterdir()).name
    assert index.startswith("000300.SH-20261126-20261126@")


def test_update_is_idempotent(store: Path) -> None:
    now = _at(date(2026, 11, 30), 19)
    cn.update(store, FakeTushare(), now=now)
    files = sorted(p for p in (store / "updates").rglob("*.parquet"))
    again = cn.update(store, FakeTushare(), now=now)
    assert again.sessions == [] and again.written == {}
    assert sorted(p for p in (store / "updates").rglob("*.parquet")) == files


def test_dry_run_fetches_nothing(store: Path) -> None:
    fake = FakeTushare()
    result = cn.update(store, fake, now=_at(date(2026, 11, 30), 9), dry_run=True)
    assert fake.calls == []
    assert result.sessions == []  # the stored calendar ends on 2026-11-25


def test_tushare_scan_prefers_the_latest_fetch(store: Path) -> None:
    raw = store / "raw"
    cn.write(
        store,
        "daily",
        "20261125",
        cn.fetch(FakeTushare(), "daily", trade_date="20261125"),
        datetime(2026, 11, 30, 12),
    )
    cn.update(store, FakeTushare(), now=_at(date(2026, 11, 30), 19))
    con = duckdb.connect()
    closes = con.execute(
        f"SELECT trade_date, min(close), count(*) FROM {tables.tushare_scan(raw, 'daily')} "
        "GROUP BY 1 ORDER BY 1"
    ).fetchall()
    assert closes[0] == ("20261123", 1.0, 2)
    assert closes[2] == ("20261125", 35.0, 2)  # the update replaced the plan's session
    assert [row[0] for row in closes][-1] == "20261130"
    basic = con.execute(
        f"SELECT ts_code FROM {tables.tushare_scan(raw, 'stock_basic')} ORDER BY 1"
    ).fetchall()
    assert basic == [(s,) for s in STOCKS]  # the latest snapshot, not the plan's
    days = con.execute(
        f"SELECT count(*), count(DISTINCT (exchange, cal_date)) "
        f"FROM {tables.tushare_scan(raw, 'trade_cal')}"
    ).fetchone()
    assert days is not None and days[0] == days[1] == 2 * 365


def test_pit_reads_updates(store: Path) -> None:
    data = store.parents[2]
    cn.update(store, FakeTushare(), now=_at(date(2026, 11, 30), 19))
    closes = pit.close("cn", "000300.SH", root=data)
    assert closes.index[-1] == pd.Timestamp("2026-11-30")
    assert closes.index.is_unique
    sessions = pit.sessions("cn", root=data)
    assert sessions[-1] == pd.Timestamp("2026-12-31")
