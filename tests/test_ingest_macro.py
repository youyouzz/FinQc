from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.parquet as pq
import pytest

from finqc.ingest import macro, macro_common

FRED_TEXT = (
    "observation_date,VIXCLS\n2024-01-02,13.20\n2024-01-03,.\n2024-01-04,14.10\n"
)

CSINDEX_PAYLOAD = {
    "data": [
        {"tradeDate": "20240104", "close": 3400.5, "peg": 11.2},
        {"tradeDate": "20240105", "close": 3390.1, "peg": 11.1},
        {"tradeDate": "20240106", "close": 3390.1, "peg": 11.1},  # Saturday repeat
        {
            "tradeDate": "20240105",
            "close": 3391.0,
            "peg": 11.15,
        },  # later duplicate wins
    ]
}


def _em_page(rows: list[dict[str, Any]], pages: int) -> dict[str, Any]:
    return {"result": {"data": rows, "pages": pages}}


def _em_row(day: str, cn10y: float | None) -> dict[str, Any]:
    return {
        "SOLAR_DATE": f"{day} 00:00:00",
        "EMM00588704": 2.0,
        "EMM00166466": cn10y,
        "EMG00001310": None,
    }


def _empty_row(day: str) -> dict[str, Any]:
    return {"SOLAR_DATE": f"{day} 00:00:00", "EMM00588704": None, "EMM00166466": None}


def test_parse_fred_drops_missing_dots() -> None:
    frame = macro.parse_fred(FRED_TEXT)
    assert list(frame.columns) == ["date", "value"]
    assert list(frame["date"]) == [date(2024, 1, 2), date(2024, 1, 4)]
    assert list(frame["value"]) == [13.2, 14.1]


def test_parse_csindex_drops_weekend_and_keeps_last_duplicate() -> None:
    frame = macro.parse_csindex(CSINDEX_PAYLOAD)
    assert list(frame["date"]) == [date(2024, 1, 4), date(2024, 1, 5)]
    assert frame["close"].iloc[-1] == 3391.0
    assert frame["pe"].iloc[-1] == 11.15


def test_parse_csindex_total_return_has_null_pe() -> None:
    frame = macro.parse_csindex({"data": [{"tradeDate": "20240104", "close": 5000.0}]})
    stored = macro.validate(frame, ("close", "pe"))
    assert pd.isna(stored["pe"].iloc[0])


def test_eastmoney_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = {
        1: _em_page([_em_row("2024-01-05", 2.5), _em_row("2024-01-04", 2.6)], 2),
        2: _em_page([_em_row("2024-01-03", 2.7), _empty_row("2024-01-02")], 2),
    }
    requested: list[int] = []

    class Response:
        def __init__(self, payload: dict[str, Any]) -> None:
            self.payload = payload

        def json(self) -> dict[str, Any]:
            return self.payload

    def fake_get(
        url: str, params: dict[str, Any] | None = None, browser: bool = True
    ) -> Response:
        assert params is not None
        requested.append(params["pageNumber"])
        return Response(pages[params["pageNumber"]])

    monkeypatch.setattr(macro, "http_get", fake_get)
    monkeypatch.setattr(macro_common, "EASTMONEY_PAUSE", 0)
    url, frame = macro.fetch_eastmoney("treasury_yields")
    assert requested == [1, 2]
    assert "pageNumber" not in url
    assert list(frame.columns) == ["date", "cn2y", "cn10y", "us10y"]
    assert list(frame["date"]) == [date(2024, 1, 3), date(2024, 1, 4), date(2024, 1, 5)]
    assert list(frame["cn10y"]) == [2.7, 2.6, 2.5]
    assert frame["us10y"].isna().all()


def test_validate_rejects_bad_frames() -> None:
    good = macro.parse_fred(FRED_TEXT)
    with pytest.raises(macro.MacroError, match="no rows"):
        macro.validate(good.iloc[0:0], ("value",))
    with pytest.raises(macro.MacroError, match="increasing"):
        macro.validate(good.iloc[::-1].reset_index(drop=True), ("value",))
    bad = good.copy()
    bad.loc[0, "value"] = float("inf")
    with pytest.raises(macro.MacroError, match="non-finite"):
        macro.validate(bad, ("value",))


def test_store_writes_vintage_only_when_content_changes(tmp_path: Path) -> None:
    frame = macro.parse_fred(FRED_TEXT)
    first = datetime(2024, 1, 5, 1, 2, 3, tzinfo=UTC)
    second = datetime(2024, 1, 6, 1, 2, 3, tzinfo=UTC)
    third = datetime(2024, 1, 7, 1, 2, 3, tzinfo=UTC)

    r1 = macro.store(tmp_path, "fred", "VIXCLS", "u", frame, first)
    r2 = macro.store(tmp_path, "fred", "VIXCLS", "u", frame.copy(), second)
    revised = frame.copy()
    revised.loc[1, "value"] = 14.0
    r3 = macro.store(tmp_path, "fred", "VIXCLS", "u", revised, third)

    directory = tmp_path / "fred" / "VIXCLS"
    assert [r1["written"], r2["written"], r3["written"]] == [True, False, True]
    assert [p.name for p in macro.vintages(directory)] == [
        "20240105T010203Z.parquet",
        "20240107T010203Z.parquet",
    ]
    table = pq.read_table(directory / "20240105T010203Z.parquet")
    assert str(table.schema.field("date").type) == "date32[day]"
    assert not table.schema.field("date").nullable
    assert table.column("date").to_pylist() == [date(2024, 1, 2), date(2024, 1, 4)]
    log = [
        json.loads(line)
        for line in (directory / "fetch.jsonl").read_text().splitlines()
    ]
    assert [entry["written"] for entry in log] == [True, False, True]
    assert log[0]["first"] == "2024-01-02" and log[0]["last"] == "2024-01-04"
    assert log[0]["sha256"] == log[1]["sha256"] != log[2]["sha256"]


def test_store_refuses_a_truncated_history(tmp_path: Path) -> None:
    days = pd.date_range("2024-01-01", periods=100).date
    frame = pd.DataFrame({"date": days, "value": 1.0})
    macro.store(tmp_path, "fred", "X", "u", frame, datetime(2024, 5, 1, tzinfo=UTC))
    moved = frame.iloc[1:]  # a rolling window drops its oldest day
    macro.store(tmp_path, "fred", "X", "u", moved, datetime(2024, 5, 2, tzinfo=UTC))
    with pytest.raises(macro.MacroError, match="only 50 rows where the last vintage has 99"):
        macro.store(tmp_path, "fred", "X", "u", frame.iloc[50:], datetime(2024, 5, 3, tzinfo=UTC))
    assert len(macro.vintages(tmp_path / "fred" / "X")) == 2


def _days(first: str, periods: int, **columns: Any) -> pd.DataFrame:
    return pd.DataFrame({"date": pd.date_range(first, periods=periods).date} | columns)


def _stamp(day: int) -> datetime:
    return datetime(2024, 5, day, tzinfo=UTC)


def _keep(root: Path, source: str, frame: pd.DataFrame, day: int, *columns: str) -> Any:
    return macro.store(root, source, "x", "u", frame, _stamp(day), columns=columns or None)


def test_store_refuses_a_history_that_ends_earlier(tmp_path: Path) -> None:
    frame = _days("2024-01-01", 100, value=1.0)
    _keep(tmp_path, "fred", frame, 1)
    with pytest.raises(macro.MacroError, match="ends 2024-04-08 where the last vintage ends"):
        _keep(tmp_path, "fred", frame.iloc[:-1], 2)
    # The refused download leaves no trace: the old vintage is still the one everything reads.
    directory = tmp_path / "fred" / "x"
    (only,) = macro.vintages(directory)
    assert macro.read_vintage(only).date.iloc[-1] == date(2024, 4, 9)
    assert len((directory / "fetch.jsonl").read_text().splitlines()) == 1
    # An ordinary revision with the same last day still goes in.
    assert _keep(tmp_path, "fred", frame.assign(value=2.0), 3)["written"]


def test_store_refuses_a_lost_required_column(tmp_path: Path) -> None:
    full = _days("2024-01-01", 100, y2=1.0, y10=2.0)

    def without(rows: slice) -> pd.DataFrame:
        bad = full.copy()
        bad.loc[rows, "y2"] = float("nan")
        return bad

    keep = ("y2", "y10")
    with pytest.raises(macro.MacroError, match="no values in y2"):
        _keep(tmp_path, "mof", without(slice(None)), 1, *keep)  # not even as a first vintage
    _keep(tmp_path, "mof", full, 2, *keep)
    for rows, reason in (
        (slice(None), "no values in y2"),
        (slice(99, None), "y2 ends 2024-04-08 where the last vintage ends 2024-04-09"),
        (slice(10, 20), "y2 has 89 of the 100 values"),
    ):
        with pytest.raises(macro.MacroError, match=reason):
            _keep(tmp_path, "mof", without(rows), 3, *keep)
    record = _keep(tmp_path, "mof", without(slice(10, 19)), 4, *keep)  # exactly nine tenths
    assert record["written"] and "lost" not in record
    # A column this vintage introduces has nothing to be compared with.
    wider = without(slice(10, 19)).assign(real10=[None] * 99 + [0.5])
    assert _keep(tmp_path, "mof", wider, 5, *keep, "real10")["written"]


def test_store_records_a_lost_optional_column(tmp_path: Path) -> None:
    columns = ("shares", "nav", "aum", "split")
    fund = _days("2024-01-01", 25, shares=5.0, nav=1.0, aum=5.0, split=1.0)
    _keep(tmp_path, "etf", fund, 1, *columns)
    # Fund tables hold about 25 days. Five days on, the new ones have no net asset value yet.
    rolled = _days("2024-01-06", 25, shares=6.0, nav=1.0, aum=6.0, split=1.0)
    rolled.loc[20:, ["nav", "aum"]] = float("nan")
    record = _keep(tmp_path, "etf", rolled, 2, *columns)
    assert record["written"] and "lost" not in record
    empty = rolled.assign(nav=float("nan"))
    record = _keep(tmp_path, "etf", empty, 3, *columns)
    assert record["written"] and record["lost"] == ["nav"]
    log = (tmp_path / "etf" / "x" / "fetch.jsonl").read_text().splitlines()
    assert json.loads(log[-1])["lost"] == ["nav"]
    with pytest.raises(macro.MacroError, match="shares"):
        _keep(tmp_path, "etf", empty.assign(shares=[6.0] * 24 + [None]), 4, *columns)


def test_new_days_do_not_make_up_for_lost_ones(tmp_path: Path) -> None:
    def window(first: int, lost: int, **columns: float) -> pd.DataFrame:
        """25 of 30 days, the readings of `lost` days inside the shared 20 gone."""
        frame = _days(f"2024-01-0{first}", 25, **{"shares": 5.0, "nav": 1.0} | columns)
        frame.loc[5 : 4 + lost, "shares"] = float("nan")
        return frame

    keep = ("shares", "nav")
    _keep(tmp_path, "etf", window(1, 0), 1, *keep)
    with pytest.raises(macro.MacroError, match="shares has 15 of the 20 values"):
        _keep(tmp_path, "etf", window(6, 5), 2, *keep)
    with pytest.raises(macro.MacroError, match="shares has 17 of the 20 values"):
        _keep(tmp_path, "etf", window(6, 3), 2, *keep)
    # Nine tenths is the limit, here as for whole rows.
    assert _keep(tmp_path, "etf", window(6, 2), 3, *keep)["written"]
    # Gaps the source fills late do not make up for them either.
    filled = window(6, 0)
    filled.loc[10:13, "shares"] = float("nan")
    with pytest.raises(macro.MacroError, match="shares has 19 of the 23 values"):
        _keep(tmp_path, "etf", filled, 4, *keep)


def test_required_columns_belong_to_registered_sources() -> None:
    for source, required in macro.REQUIRED.items():
        assert set(required) <= set(macro.SOURCES[source].columns)
    # Read from one table or file each, so a column without values is a broken page.
    for source in ("censtatd", "hkma", "fiscaldata", "cpb", "sloos", "bea"):
        assert source not in macro.REQUIRED and macro.SOURCES[source].columns


def test_a_new_specification_empties_one_product_and_keeps_the_rest(tmp_path: Path) -> None:
    source = "nbs_tenday"
    columns = macro.SOURCES[source].columns
    printed = {"published": 202612040930.0, "page_day": 20261203.0, "page_id": 7.0, "signed": 1.0}
    frame = _days("2026-12-01", 3, **dict.fromkeys(columns, 1.0) | printed)
    _keep(tmp_path, source, frame, 1, *columns)
    rolled = _days("2026-12-02", 3, **dict.fromkeys(columns, 2.0) | printed)
    rolled.loc[1:, ["rebar", "rebar_change", "rebar_pct"]] = float("nan")
    record = _keep(tmp_path, source, rolled, 2, *columns)
    assert record["written"] and record["lost"] == ["rebar", "rebar_change", "rebar_pct"]
    with pytest.raises(macro.MacroError, match="no values in published"):
        _keep(tmp_path, source, rolled.assign(published=float("nan")), 3, *columns)


def test_rolling_quotes_move_on_and_a_late_column_is_not_a_loss(tmp_path: Path) -> None:
    # The 364-day bill keeps its newest 250 quotes, so a week drops five days and adds five.
    _keep(tmp_path, "hkma", _days("2026-01-01", 250, value=3.3), 1, "value")
    record = _keep(tmp_path, "hkma", _days("2026-01-06", 250, value=3.4), 2, "value")
    assert record["written"] and "lost" not in record
    # World production can come out a month after trade.
    columns = macro.SOURCES["cpb"].columns
    old = _days("2026-01-01", 30, **dict.fromkeys(columns, 100.0))
    new = _days("2026-01-01", 31, **dict.fromkeys(columns, 100.0))
    new.loc[30, "production"] = float("nan")
    _keep(tmp_path, "cpb", old, 1, *columns)
    assert "lost" not in _keep(tmp_path, "cpb", new, 2, *columns)
    with pytest.raises(macro.MacroError, match="production ends"):
        _keep(tmp_path, "cpb", new.assign(production=[100.0] * 29 + [None] * 2), 3, *columns)


def test_run_continues_after_a_failing_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(series: str) -> macro.Fetched:
        raise macro.MacroError("proxy down")

    def fred(series: str) -> macro.Fetched:
        return f"fred:{series}", macro.parse_fred(FRED_TEXT)

    monkeypatch.setitem(
        macro.SOURCES,
        "csindex",
        macro.Source(("close", "pe"), ("000300", "H00300"), broken),
    )
    monkeypatch.setitem(
        macro.SOURCES, "fred", macro.Source(("value",), ("VIXCLS",), fred)
    )
    clock = iter(datetime(2024, 1, 5, 0, 0, s, tzinfo=UTC) for s in range(10))
    results = macro.run(tmp_path, ["csindex", "fred"], now=lambda: next(clock))
    assert [(r["series"], r["ok"]) for r in results] == [
        ("000300", False),
        ("H00300", False),
        ("VIXCLS", True),
    ]
    assert macro.vintages(tmp_path / "fred" / "VIXCLS")
    assert not (tmp_path / "csindex").exists()


def test_main_exit_code_reflects_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(series: str) -> macro.Fetched:
        raise macro.MacroError("down")

    monkeypatch.setitem(
        macro.SOURCES, "fred", macro.Source(("value",), ("VIXCLS",), broken)
    )
    assert macro.main(["--source", "fred", "--root", str(tmp_path)]) == 1
