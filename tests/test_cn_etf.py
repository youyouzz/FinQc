from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from finqc.ingest import cn_etf

END = datetime(2026, 12, 23, 20, tzinfo=ZoneInfo("Asia/Shanghai"))
DAYS = [date(2026, 12, d) for d in (17, 18, 21, 22, 23)]
SH, SZ = "510300.SH", "159915.SZ"


def sse(day: date, table: dict[str, str]) -> dict:
    rows = [
        {"STAT_DATE": f"{day}", "SEC_CODE": c, "TOT_VOL": v} for c, v in table.items()
    ]
    return {"result": rows, "pageHelp": {"total": len(rows)}}


class Exchange:
    """Both exchanges, holding shares in units of 10,000 as published."""

    def __init__(self) -> None:
        # 510010 is broken but not requested, so it must not matter.
        self.sse = {d: {"510300": "6706938.77", "510010": "0"} for d in DAYS}
        self.szse = {d: "6,369,945.49" for d in DAYS}
        self.unit = "基金规模<br>(万份)"
        self.calls: list[tuple[str, dict]] = []

    def get(self, url: str, params: dict, referer: str) -> object:
        self.calls.append((url, params))
        if url == cn_etf.CALENDAR_URL:
            start = params["month"].start_time.date()
            days = [start + timedelta(n) for n in range(params["month"].days_in_month)]
            return {
                "data": [
                    {"jyrq": f"{d}", "jybz": str(int(d.weekday() < 5))} for d in days
                ]
            }
        if url == cn_etf.SSE_URL:
            day = date.fromisoformat(params["STAT_DATE"])
            return sse(day, self.sse.get(day, {}))
        window = [
            d for d in sorted(self.szse, reverse=True)
            if params["txtStart"] <= f"{d}" <= params["txtEnd"]
        ]  # fmt: skip
        page = window[(params["PAGENO"] - 1) * 2 :][:2]
        rows = [
            {
                "size_date": f"{d}",
                # As published since 2026-12-24, on the newest row only.
                "fund_code": params["txtDm"] + "  " * (d == window[0]),
                "current_size": self.szse[d],
            }
            for d in page
        ]
        meta = {
            "recordcount": len(window),
            "pagecount": math.ceil(len(window) / 2),
            "cols": {"current_size": self.unit},
        }
        return [{"metadata": meta, "data": rows, "error": None}]


@pytest.fixture
def exchange(monkeypatch: pytest.MonkeyPatch) -> Exchange:
    fake = Exchange()
    monkeypatch.setattr(cn_etf, "_get", fake.get)
    return fake


class Tushare:
    def __init__(self, rows: list[tuple] | Exception) -> None:
        self.rows, self.calls = rows, 0

    def query(
        self, api: str, *, fields: str, limit: int, offset: int, **params: object
    ):
        self.calls += 1
        if isinstance(self.rows, Exception):
            raise self.rows
        rows = [(params["ts_code"], f"{d:%Y%m%d}", *values) for d, *values in self.rows]
        return pd.DataFrame(rows, columns=fields.split(","))


def test_both_exchanges_in_units_with_unknown_nav(exchange: Exchange) -> None:
    out = cn_etf.fetch_cn([SH, SZ], END, sessions=5)
    assert list(out) == [SH, SZ]
    for symbol, units in ((SH, 67_069_387_700.0), (SZ, 63_699_454_900.0)):
        frame = out[symbol]
        assert tuple(frame.columns) == cn_etf.COLUMNS
        assert list(frame["date"]) == [pd.Timestamp(d) for d in DAYS]
        assert frame["date"].dt.tz is None
        assert frame["shares"].tolist() == [units] * 5
        assert frame[["nav", "aum"]].isna().all(axis=None)
        assert math.isnan(frame["split"][0]) and frame["split"][1:].eq(1).all()
        assert "nav_error" not in frame.attrs
    # One calendar month, one SSE table a day, three pages for the SZSE fund.
    urls = [url for url, _ in exchange.calls]
    assert [urls.count(u) for u in (cn_etf.CALENDAR_URL, cn_etf.SSE_URL, cn_etf.SZSE_URL)] == [
        1, 5, 3,
    ]  # fmt: skip


def test_sse_requests_do_not_grow_with_symbols(exchange: Exchange) -> None:
    for table in exchange.sse.values():
        table["512890"] = "2354311.08"
    cn_etf.fetch_cn([SH, "512890.SH"], END, sessions=5)
    assert sum(url == cn_etf.SSE_URL for url, _ in exchange.calls) == 5


@pytest.mark.parametrize(
    ("end", "last"),
    [
        (datetime(2026, 12, 23, 14, 59, tzinfo=ZoneInfo("Asia/Shanghai")), 22),
        (datetime(2026, 12, 23, 6, 59, tzinfo=ZoneInfo("UTC")), 22),
        (datetime(2026, 12, 23, 7, 0, tzinfo=ZoneInfo("UTC")), 23),
        (datetime(2026, 12, 20, 12, tzinfo=ZoneInfo("Asia/Shanghai")), 18),
    ],
)
def test_end_is_read_in_shanghai_after_the_close(
    exchange: Exchange, end: datetime, last: int
) -> None:
    frame = cn_etf.fetch_cn([SH], end, sessions=2)[SH]
    assert frame["date"].iloc[-1] == pd.Timestamp(2026, 12, last)


def test_window_crosses_months(exchange: Exchange) -> None:
    days = cn_etf.trading_days(date(2026, 12, 2), 4)
    assert days == [
        date(2026, 11, 27),
        date(2026, 11, 30),
        date(2026, 12, 1),
        date(2026, 12, 2),
    ]


def test_only_the_newest_session_may_be_unpublished(exchange: Exchange) -> None:
    del exchange.sse[DAYS[-1]], exchange.szse[DAYS[-1]]
    out = cn_etf.fetch_cn([SH, SZ], END, sessions=5)
    assert all(f["date"].iloc[-1] == pd.Timestamp(DAYS[-2]) for f in out.values())

    del exchange.sse[DAYS[-2]], exchange.szse[DAYS[1]]
    with pytest.raises(cn_etf.EtfError) as error:
        cn_etf.fetch_cn([SH, SZ], END, sessions=5)
    assert str(error.value) == (
        "510300.SH: no shares on 2026-12-22, 2026-12-23; "
        "159915.SZ: no shares on 2026-12-18, 2026-12-23"
    )


def test_a_new_listing_is_short_and_an_unknown_fund_fails(exchange: Exchange) -> None:
    exchange.sse[DAYS[3]]["562630"] = exchange.sse[DAYS[4]]["562630"] = "15229.35"
    assert len(cn_etf.fetch_cn(["562630.SH"], END, sessions=5)["562630.SH"]) == 2
    with pytest.raises(
        cn_etf.EtfError, match="511880.SH: not in the exchange's ETF table"
    ):
        cn_etf.fetch_cn([SH, "511880.SH"], END, sessions=5)


def test_sse_rejects_other_dates_partial_tables_and_error_pages() -> None:
    day, table = DAYS[-1], {"510300": "1", "510050": "2"}
    assert cn_etf.parse_sse(sse(day, {}), day, ["510300"]) == {}
    with pytest.raises(cn_etf.EtfError, match="response is for"):
        cn_etf.parse_sse(sse(DAYS[-2], table), day, ["510300"])
    with pytest.raises(cn_etf.EtfError, match="3 expected"):
        cn_etf.parse_sse(sse(day, table) | {"pageHelp": {"total": 3}}, day, ["510300"])
    twice = sse(day, table)
    twice["result"][1]["SEC_CODE"] = "510300"
    with pytest.raises(cn_etf.EtfError, match="1 distinct"):
        cn_etf.parse_sse(twice, day, ["510300"])
    # What the server sends, with status 200, when the Referer is missing.
    with pytest.raises(cn_etf.EtfError, match="unexpected response"):
        cn_etf.parse_sse({"success": "false", "error": "System Error"}, day, ["510300"])


@pytest.mark.parametrize("raw", ["", "-", None, "0", "-1", "nan", "Infinity"])
def test_share_counts_must_be_positive_numbers(raw: object) -> None:
    with pytest.raises(cn_etf.EtfError, match="invalid ETF share count"):
        cn_etf._units(raw)


def test_szse_rejects_changed_units_errors_and_shifted_pages(
    exchange: Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    def altered(change):
        def get(url: str, params: dict, referer: str) -> object:
            payload = exchange.get(url, params, referer)
            change(payload[0], params["PAGENO"])
            return payload

        return get

    def shifted(block: dict, page: int) -> None:
        if page == 2:  # a row was added between the two requests
            block["data"][0]["size_date"] = f"{DAYS[3]}"

    def unit(block: dict, page: int) -> None:
        block["metadata"]["cols"]["current_size"] = "基金规模<br>(亿份)"

    cases = {
        "4 distinct of 5": shifted,
        "亿份": unit,
        "六月": lambda b, p: b.update(error="最多只能查询六月的数据"),
        "another fund": lambda b, p: b["data"][0].update(fund_code="159916"),
        "another fund or day": lambda b, p: b["data"][0].update(size_date="2026-12-19"),
        "unexpected response": lambda b, p: b.pop("metadata"),
    }
    for message, change in cases.items():
        monkeypatch.setattr(cn_etf, "_get", altered(change))
        with pytest.raises(cn_etf.EtfError, match=message):
            cn_etf.fetch_szse("159915", DAYS)


def test_nav_requires_matching_date_and_an_available_disclosure(
    exchange: Exchange,
) -> None:
    rows = [
        (DAYS[0], "20261218", 4.8, 321e9),
        (DAYS[1], "20261224", 4.7, 322e9),  # future announcement
        (DAYS[2], "20261222", 4.6, None),
        (DAYS[3], "20261223", None, None),
    ]
    frame = cn_etf.fetch_cn([SH], END, sessions=5, client=Tushare(rows))[SH]
    assert frame["nav"].notna().tolist() == [True, False, True, False, False]
    assert frame["aum"].notna().tolist() == [True, False, False, False, False]
    assert frame["nav"][0] == 4.8
    assert frame["aum"][0] == 321e9


def test_partial_batch_keeps_other_funds(exchange: Exchange) -> None:
    errors: dict[str, str] = {}
    wanted = [SH, "511880.SH", SZ]
    assert set(cn_etf.fetch_cn(wanted, END, sessions=5, errors=errors)) == {SH, SZ}
    assert errors == {"511880.SH": "not in the exchange's ETF table"}


def test_partial_batch_keeps_the_reason_an_exchange_failed(
    exchange: Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fetch() -> tuple[set[str], dict[str, str]]:
        errors: dict[str, str] = {}
        return set(cn_etf.fetch_cn([SH, SZ], END, sessions=5, errors=errors)), errors

    exchange.unit = "基金规模<br>(亿份)"
    found, errors = fetch()
    assert found == {SH} and "亿份" in errors[SZ]
    exchange.unit = "基金规模<br>(万份)"
    monkeypatch.setattr(
        cn_etf, "parse_sse", Mock(side_effect=cn_etf.EtfError("SSE down"))
    )
    assert fetch() == ({SZ}, {SH: "SSE down"})


def test_a_refused_nav_request_keeps_shares_and_stops_asking(
    exchange: Exchange,
) -> None:
    client = Tushare(RuntimeError("Tushare permission blocked endpoint: fund_nav"))
    out = cn_etf.fetch_cn([SH, SZ], END, sessions=5, client=client)
    assert client.calls == 1
    for frame in out.values():
        assert frame["shares"].notna().all() and frame["nav"].isna().all()
        assert "permission blocked" in frame.attrs["nav_error"]


def test_nav_client_needs_a_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TUSHARE_TOKEN", raising=False)
    assert cn_etf.nav_client() is None


def test_a_possible_split_is_unknown_until_announced(exchange: Exchange) -> None:
    for day in DAYS[2:]:
        exchange.sse[day]["510300"] = "13413877.54"
    day = DAYS[2]
    split = cn_etf.fetch_cn([SH], END, sessions=5)[SH]["split"]
    assert split.isna().tolist() == [True, False, True, False, False]

    told = cn_etf.fetch_cn([SH], END, sessions=5, splits={SH: {day: 2.0}})[SH]["split"]
    assert told[1:].tolist() == [1.0, 2.0, 1.0, 1.0]
    with pytest.raises(ValueError, match="invalid split"):
        cn_etf.fetch_cn([SH], END, sessions=5, splits={SH: {day: 0}})


def test_nav_tells_a_split_from_a_large_creation(exchange: Exchange) -> None:
    for day in DAYS[2:]:
        exchange.sse[day]["510300"] = "13413877.54"

    def split(after: float) -> list[bool]:
        rows = [
            (d, d.strftime("%Y%m%d"), n, s * n * 1e4)
            for d in DAYS
            for s, n in [(13413877.54, after) if d >= DAYS[2] else (6706938.77, 4.8)]
        ]
        frame = cn_etf.fetch_cn([SH], END, sessions=5, client=Tushare(rows))[SH]
        assert frame["nav"].notna().all()
        return frame["split"].isna().tolist()

    assert split(4.7) == [True, False, False, False, False]
    assert split(2.4) == [True, False, True, False, False]


@pytest.mark.parametrize(
    ("symbols", "end", "sessions"),
    [
        ([SH], END.replace(tzinfo=None), 22),
        ([], END, 22),
        ([SH, SH], END, 22),
        (["510300"], END, 22),
        (["510300.HK"], END, 22),
        ([SH], END, 1),
        ([SH], END, 250),
    ],
)
def test_bad_arguments_make_no_request(
    exchange: Exchange, symbols: list[str], end: datetime, sessions: int
) -> None:
    with pytest.raises(ValueError):
        cn_etf.fetch_cn(symbols, end, sessions=sessions)
    assert not exchange.calls


def test_http_retries_are_bounded_and_client_errors_are_final(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Response:
        def __init__(self, status: int) -> None:
            self.status_code = status

        def json(self) -> dict:
            return {"ok": True}

    codes: list[int] = []
    seen: list[dict] = []

    def get(url: str, **kwargs: object) -> Response:
        seen.append(kwargs)
        return Response(codes.pop(0))

    monkeypatch.setattr(cn_etf.time, "sleep", lambda _: None)
    monkeypatch.setattr(cn_etf._session, "get", get)
    codes[:] = [503, 200]
    assert cn_etf._get(cn_etf.SSE_URL, {}, cn_etf.SSE_PAGE) == {"ok": True}
    assert seen[0]["headers"]["Referer"] == cn_etf.SSE_PAGE
    codes[:] = [429] * 3
    with pytest.raises(cn_etf.EtfError, match="HTTP 429 after 3 attempts"):
        cn_etf._get(cn_etf.SSE_URL, {}, cn_etf.SSE_PAGE)
    codes[:] = [403, 200]
    with pytest.raises(cn_etf.EtfError, match="HTTP 403"):
        cn_etf._get(cn_etf.SSE_URL, {}, cn_etf.SSE_PAGE)
    assert codes == [200]


def test_broken_sse_cell_affects_only_its_fund(exchange: Exchange) -> None:
    for table in exchange.sse.values():
        table["512890"] = "500.00"
    exchange.sse[DAYS[1]]["512890"] = "-"
    errors: dict[str, str] = {}
    out = cn_etf.fetch_cn([SH, "512890.SH", SZ], END, sessions=5, errors=errors)
    assert set(out) == {SH, SZ}
    assert errors == {"512890.SH": "no shares on 2026-12-18"}


def test_bad_nav_dates_do_not_stop_the_next_fund(exchange: Exchange) -> None:
    class DuplicateFirst(Tushare):
        def query(self, *args, **kwargs):
            rows = super().query(*args, **kwargs)
            return pd.concat([rows, rows]) if self.calls == 1 else rows

    client = DuplicateFirst([(d, f"{d:%Y%m%d}", 4.8, None) for d in DAYS])
    result = cn_etf.fetch_cn([SH, SZ], END, sessions=5, client=client)
    assert result[SH].attrs["nav_error"] == "invalid fund_nav: ambiguous NAV date"
    assert result[SZ].nav.notna().all() and client.calls == 2
