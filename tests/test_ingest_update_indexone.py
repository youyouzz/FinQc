"""Daily IndexOne updates: cutoff, overlap verification, refetches and latest-fetch reads."""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from trademaster.data import IndexOneDataSource

from finqc.ingest import quality, tables, update_indexone
from finqc.ingest.indexone import EOD_FIELDS
from finqc.ingest.update_indexone import (
    CLOCKS,
    last_closed_session,
    update,
    window_start,
)

SESSIONS = [
    date(2026, 11, 2) + timedelta(days=i)
    for i in range(40)
    if (date(2026, 11, 2) + timedelta(days=i)).weekday() < 5
    and date(2026, 11, 2) + timedelta(days=i) != date(2026, 11, 26)  # Thanksgiving
]
BASE_END = date(2026, 11, 20)
LATE = [d for d in SESSIONS if d >= date(2026, 11, 24)]
# Monday 2026-11-30, 15:00 in New York: the session is still open, so the update stops at 11-27.
NOW = datetime(2026, 11, 30, 20, 0, tzinfo=UTC)
TODAY = date(2026, 11, 30)


class Vendor:
    """Fake IndexOne client: securities and daily closes; adjusted closes are `close * factor`
    before each id's ex-date."""

    def __init__(self) -> None:
        self.closes: dict[str, dict[date, float]] = {}
        self.adjust: dict[str, tuple[date, float]] = {}
        self.securities: list[dict[str, Any]] = []
        self.fail_histories: set[str] = set()
        self.calls = 0

    def listed(self, sid: str, days: list[date], price: float) -> None:
        self.closes[sid] = {d: price + i / 100 for i, d in enumerate(days)}
        self.securities.append(
            {
                "id": sid,
                "symbol": f"{sid}.US",
                "security_type": "Common Stock",
                "delisted_at": None,
                "is_active": True,
            }
        )

    def _row(self, sid: str, d: date, close: float) -> dict[str, Any]:
        ex = self.adjust.get(sid)
        adj = close * ex[1] if ex and d < ex[0] else close
        values: dict[str, Any] = dict.fromkeys(EOD_FIELDS, close)
        values |= {
            "id": sid,
            "date": d.isoformat(),
            "volume": 1000.0,
            "splitAdjVolume": 1000.0,
            "adjVolume": 1000.0,
            "marketCap": 1e9,
            "adjOpen": round(adj, 2),
            "adjHigh": round(adj, 2),
            "adjLow": round(adj, 2),
            "adjClose": round(adj, 2),
        }
        return values

    def query(
        self, operation: str, *, params: Mapping[str, object], fields: tuple[str, ...]
    ) -> pa.Table:
        self.calls += 1
        if operation == "core_securities_reference":
            rows = [{f: s.get(f) for f in fields} for s in self.securities]
            return pa.Table.from_pylist(rows, schema=_schema(fields, rows))
        filters = {f["operator"]: f["value"] for f in params["filters"]}  # type: ignore[index, union-attr]
        ids, lo, hi = filters["in"], filters["gte"], filters["lte"]
        if lo == "2010-01-01" and self.fail_histories & set(ids):
            raise RuntimeError("vendor timeout")
        rows = [
            self._row(sid, d, close)
            for sid in ids
            for d, close in sorted(self.closes.get(sid, {}).items())
            if lo <= d.isoformat() <= hi
        ]
        return pa.Table.from_pylist(
            [{f: r[f] for f in fields} for r in rows], schema=_schema(fields, rows)
        )


def _schema(fields: tuple[str, ...], rows: list[dict[str, Any]]) -> pa.Schema:
    types = {"id": pa.string(), "date": pa.string(), "symbol": pa.string()}
    types |= {"security_type": pa.string(), "delisted_at": pa.string()}
    types |= {"is_active": pa.bool_()}
    return pa.schema([(f, types.get(f, pa.float64())) for f in fields])


def ticking(start: datetime) -> Callable[[], datetime]:
    counter = itertools.count()
    return lambda: start + timedelta(seconds=next(counter))


def universe(source: Any) -> list[dict[str, Any]]:
    return source.query(
        "securities",
        params={"filters": []},
        fields=("id", "symbol", "security_type", "delisted_at", "is_active"),
        page_limit=1000,
    ).to_pylist()


@pytest.fixture
def market(tmp_path: Path) -> tuple[Path, Vendor]:
    """A US root downloaded through BASE_END for A, B and the suspended D."""
    root = tmp_path / "us"
    vendor = Vendor()
    vendor.listed("A", SESSIONS, 10.0)
    vendor.listed("B", SESSIONS, 20.0)
    vendor.listed("D", SESSIONS[:3] + LATE, 30.0)  # suspended 11-05, resumes 11-24
    calendar = [
        {"cal_date": d.strftime("%Y%m%d"), "is_open": 1, "pretrade_date": None}
        for d in SESSIONS
        if d <= TODAY
    ]
    path = root / "tushare/us_tradecal/cal.parquet"
    path.parent.mkdir(parents=True)
    pq.write_table(pa.Table.from_pylist(calendar), path)
    (root / "run.json").write_text(
        json.dumps({"start": "2010-01-01", "end": BASE_END.isoformat()})
    )
    base_clock = ticking(datetime(2026, 11, 21, tzinfo=UTC))
    status = []
    with IndexOneDataSource(
        root=root / "indexone-0of1", client=vendor, clock=base_clock
    ) as source:
        universe(source)
        for sid in ("A", "B", "D"):
            table = source.query_with_evidence(
                "eod",
                params={
                    "filters": [
                        {"field": "id", "operator": "in", "value": [sid]},
                        {"field": "date", "operator": "gte", "value": "2010-01-01"},
                        {
                            "field": "date",
                            "operator": "lte",
                            "value": BASE_END.isoformat(),
                        },
                    ]
                },
                fields=EOD_FIELDS,
            ).table
            days = table.column("date").to_pylist()
            status.append(
                {
                    "id": sid,
                    "symbol": f"{sid}.US",
                    "status": "ok",
                    "rows": len(days),
                    "first": min(days),
                    "last": max(days),
                    "at": "2026-11-21T00:00:00+00:00",
                }
            )
    (root / "eod_status-0of1.jsonl").write_text(
        "".join(json.dumps(s) + "\n" for s in status)
    )
    return root, vendor


def run(root: Path, vendor: Vendor, tmp_path: Path) -> int:
    # Real fetch times: they must fall inside the run's recorded [started_at, finished_at].
    return update(
        root,
        "us",
        universe,
        None,
        work=tmp_path / "work",
        now=NOW,
        source_factory=lambda p: IndexOneDataSource(
            root=p, client=vendor, refresh=True
        ),
    )


def records(root: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in (root / "updates.jsonl").read_text().splitlines()]


def eod(root: Path, tmp_path: Path) -> dict[str, dict[date, tuple[float, float]]]:
    con = tables.connect(tmp_path / "read.duckdb")
    try:
        tables.load_indexone(con, root)
        rows = con.execute("SELECT id, d, close, ac FROM eod ORDER BY id, d").fetchall()
    finally:
        con.close()
    out: dict[str, dict[date, tuple[float, float]]] = {}
    for sid, d, close, ac in rows:
        assert d not in out.setdefault(sid, {}), f"{sid} repeats {d}"
        out[sid][d] = (close, ac)
    return out


def test_last_closed_session_waits_for_close_plus_buffer() -> None:
    us = CLOCKS["us"]
    assert last_closed_session(SESSIONS, NOW, us) == date(2026, 11, 27)
    after = datetime(2026, 11, 30, 22, 31, tzinfo=UTC)  # 17:31 New York
    assert last_closed_session(SESSIONS, after, us) == TODAY
    hk = CLOCKS["hk"]
    assert last_closed_session(
        SESSIONS, datetime(2026, 11, 30, 9, 59, tzinfo=UTC), hk
    ) == date(2026, 11, 27)
    assert (
        last_closed_session(SESSIONS, datetime(2026, 11, 30, 10, 0, tzinfo=UTC), hk)
        == TODAY
    )


def test_window_start_counts_sessions_back() -> None:
    assert window_start(SESSIONS, BASE_END, 7) == date(2026, 11, 12)
    assert window_start(SESSIONS, date(2026, 11, 22), 1) == BASE_END  # weekend end
    assert window_start(SESSIONS, date(2026, 11, 3), 7) == SESSIONS[0]


def test_update_extends_and_refetches_changed_bases(
    market: tuple[Path, Vendor], tmp_path: Path
) -> None:
    root, vendor = market
    vendor.adjust["B"] = (date(2026, 11, 24), 0.9)  # dividend after the base download
    vendor.listed("C", LATE, 40.0)  # listed 11-24
    vendor.closes["A"][BASE_END] = (
        11.11  # preliminary close corrected: not a basis change
    )
    for closes in vendor.closes.values():
        closes.setdefault(TODAY, 99.0)  # today's bar in progress: never stored

    assert run(root, vendor, tmp_path) == 0
    record = records(root)[-1]
    assert record["through"] == "2026-11-27" and record["window_start"] == "2026-11-12"
    assert record["new_ids"] == ["C"]
    assert record["refetched_ids"] == ["B", "C", "D"]  # changed, new, resumed
    assert tables.indexone_window(root)["end"] == "2026-11-27"

    data = eod(root, tmp_path)
    assert max(data["A"]) == date(2026, 11, 27) and TODAY not in data["A"]
    assert data["A"][BASE_END] == (11.11, 11.11)  # the window replaced the stored bar
    assert len(data["A"]) == len([d for d in SESSIONS if d <= date(2026, 11, 27)])
    # B reads entirely on the new basis: the refetch replaced the base download.
    b = data["B"]
    assert b[date(2026, 11, 2)][1] == round(b[date(2026, 11, 2)][0] * 0.9, 2)
    assert b[date(2026, 11, 27)][1] == b[date(2026, 11, 27)][0]
    assert set(data["C"]) == {d for d in LATE if d <= date(2026, 11, 27)}

    results = {r.name: r for r in quality.run("us", root, tmp_path / "q", reuse=False)}
    assert not any(r.failed for r in results.values()), [
        r for r in results.values() if r.failed
    ]
    assert results["duplicate_keys"].value == 0

    # A second run the same evening finds nothing to refetch.
    assert run(root, vendor, tmp_path) == 0
    assert records(root)[-1]["refetched_ids"] == []


def test_small_batches_split_and_cover_every_id(
    market: tuple[Path, Vendor], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, vendor = market
    vendor.adjust["A"] = (date(2026, 11, 24), 0.9)
    vendor.adjust["B"] = (date(2026, 11, 24), 0.9)
    monkeypatch.setattr(update_indexone, "ID_BATCH", 2)
    monkeypatch.setattr(update_indexone, "WINDOW_PAGE_LIMIT", 15)  # forces halving
    monkeypatch.setattr(
        update_indexone, "HISTORY_PAGE_LIMIT", 30
    )  # one history per request
    assert run(root, vendor, tmp_path) == 0
    assert records(root)[-1]["refetched_ids"] == ["A", "B", "D"]
    data = eod(root, tmp_path)
    for sid in ("A", "B"):
        first = data[sid][date(2026, 11, 2)]
        assert first[1] == round(first[0] * 0.9, 2)


def test_failed_refetch_holds_the_window_and_is_retried(
    market: tuple[Path, Vendor], tmp_path: Path
) -> None:
    root, vendor = market
    vendor.adjust["B"] = (date(2026, 11, 24), 0.9)
    vendor.fail_histories = {"B"}
    assert run(root, vendor, tmp_path) == 1
    assert records(root)[-1]["refetch_failed"] == ["B"]
    assert tables.indexone_window(root)["end"] == BASE_END.isoformat()

    vendor.fail_histories = set()
    assert run(root, vendor, tmp_path) == 0
    assert "B" in records(root)[-1]["refetched_ids"]
    assert tables.indexone_window(root)["end"] == "2026-11-27"
    first = eod(root, tmp_path)["B"][date(2026, 11, 2)]
    assert first[1] == round(first[0] * 0.9, 2)


def test_interrupted_run_does_not_mask_a_basis_change(
    market: tuple[Path, Vendor], tmp_path: Path
) -> None:
    root, vendor = market
    vendor.adjust["B"] = (date(2026, 11, 24), 0.9)
    # An update killed after its window query: new-basis rows, no updates.jsonl record.
    with IndexOneDataSource(
        root=root / update_indexone.UPDATE_CACHE, client=vendor, refresh=True
    ) as source:
        source.query_with_evidence(
            "eod",
            params={
                "filters": [
                    {"field": "id", "operator": "in", "value": ["A", "B", "D"]},
                    {"field": "date", "operator": "gte", "value": "2026-11-12"},
                    {"field": "date", "operator": "lte", "value": "2026-11-27"},
                ]
            },
            fields=EOD_FIELDS,
        )
    assert run(root, vendor, tmp_path) == 0
    assert "B" in records(root)[-1]["refetched_ids"]
    first = eod(root, tmp_path)["B"][date(2026, 11, 2)]
    assert first[1] == round(first[0] * 0.9, 2)


def test_optional_hk_rejection_does_not_stop_stocks_or_survive_switch_off(
    market, tmp_path, monkeypatch
):
    from trademaster.data.indexone_client import (
        IndexOneCredentialError,
        IndexOneRequestError,
    )

    from finqc.ingest import hk
    from finqc.research import market_flows

    root, vendor = market
    (tmp_path / "market").mkdir()
    root = root.rename(tmp_path / "market/hk")
    (root / "tushare/us_tradecal").rename(root / "tushare/hk_tradecal")
    funds = {"F1": "2800.HK", "F2": "3033.HK", "F3": "3110.HK"}
    for sid, symbol in funds.items():
        vendor.listed(sid, SESSIONS, 20)
        vendor.securities[-1].update(
            symbol=symbol, security_type="Mutual Fund", currency="HKD", mic="XHKG"
        )
    original = vendor.query
    rejected = {"F3"}
    forbidden = set()
    requests = []

    def query(operation, *, params, fields):
        if operation == "core_securities_reference":
            return pa.Table.from_pylist(
                [{k: r.get(k) for k in fields} for r in vendor.securities]
            )
        ids = params["filters"][0]["value"]
        requests.append(ids)
        if forbidden.intersection(ids):
            raise IndexOneCredentialError("sensitive details")
        if rejected.intersection(ids):
            raise IndexOneRequestError("IndexOne request failed with HTTP 400")
        return original(operation, params=params, fields=fields)

    monkeypatch.setattr(vendor, "query", query)

    def attempt(day):
        requests.clear()
        result = update(
            root,
            "hk",
            hk.universe,
            None,
            work=tmp_path / "work",
            now=NOW.replace(day=day),
            source_factory=lambda p: IndexOneDataSource(
                root=p, client=vendor, refresh=True
            ),
        )
        checks = quality.run("hk", root, tmp_path / "qc", reuse=False)
        return result, [r.name for r in checks if r.failed]

    monkeypatch.setenv("FINQC_HK_FUNDS", "1")
    for day in (24, 25):
        assert attempt(day) == (0, [])
        assert tables.indexone_window(root)["end"] == f"2026-11-{day}"
        assert all(
            set(batch) <= set(funds) or not set(batch) & set(funds)
            for batch in requests
        )
        assert set().union(*requests) == {"A", "B", "D", *funds}
        assert set(eod(root, tmp_path)) == {"A", "B", "D", "F1", "F2"}
        packet = market_flows.build(datetime.now(UTC), tmp_path, prices={})
        for compact in (False, True):
            report = market_flows.render(packet, compact=compact)
            assert any(
                "3110.HK" in line and "HTTP 400" in line for line in report.splitlines()
            )
    monkeypatch.delenv("FINQC_HK_FUNDS")
    assert attempt(27) == (0, [])
    assert requests == [["A", "B", "D"]]
    assert set(eod(root, tmp_path)) == {"A", "B", "D"}
    assert tables.indexone_window(root)["end"] == "2026-11-27"
    recovered = market_flows.build(datetime.now(UTC), tmp_path, prices={})
    assert "HTTP 400" not in market_flows.render(recovered)
    rejected.clear()
    monkeypatch.setenv("FINQC_HK_FUNDS", "1")
    assert attempt(30) == (0, [])
    assert set(eod(root, tmp_path)) == {"A", "B", "D", *funds}
    # A later failure in the overlap must not poison whole-history retries.
    rejected.add("F1")
    vendor.closes["F2"].clear()
    assert attempt(30) == (0, [])
    assert records(root)[-1]["hk_funds"]["3033.HK"]["status"] == "empty"
    assert set(eod(root, tmp_path)) == {"A", "B", "D", "F3"}
    forbidden.add("F1")
    del vendor.closes["F3"][TODAY]
    assert attempt(30) == (0, [])
    assert set(eod(root, tmp_path)) == {"A", "B", "D"}
    latest = records(root)[-1]["hk_funds"]
    assert latest["2800.HK"]["status"] == "permission"
    assert latest["3110.HK"]["status"] == "missing_session"
    for path in (root / "updates.jsonl", root / update_indexone.UPDATE_STATUS):
        assert "sensitive details" not in path.read_text()
    rejected.add("A")
    assert attempt(30)[0] > 0


def test_switch_off_removes_legacy_failed_fund_from_retry_and_quality(
    market, tmp_path, monkeypatch
):
    from finqc.ingest import hk

    root, vendor = market
    monkeypatch.delenv("FINQC_HK_FUNDS", raising=False)
    (root / update_indexone.UPDATE_STATUS).write_text(
        json.dumps(
            {
                "id": "F3",
                "symbol": "3110.HK",
                "status": "failed",
                "at": "2026-11-22T00:00:00+00:00",
            }
        )
        + "\n"
    )
    (root / "updates.jsonl").write_text(
        json.dumps(
            {
                "started_at": "2026-11-22T00:00:00+00:00",
                "finished_at": "2026-11-22T00:01:00+00:00",
                "failures": 1,
                "refetch_failed": ["F3"],
            }
        )
        + "\n"
    )
    vendor.fail_histories.add("F3")
    result = update(
        root,
        "hk",
        hk.universe,
        None,
        now=NOW,
        work=tmp_path / "work",
        source_factory=lambda p: IndexOneDataSource(
            root=p, client=vendor, refresh=True
        ),
    )
    assert result == 0
    last = records(root)[-1]
    assert last["ids_queried"] == 3 and "F3" not in last["refetched_ids"]
    assert last["hk_fund_excluded_ids"] == ["F3"]
    assert not [r for r in quality.run("hk", root, tmp_path / "qc", False) if r.failed]
