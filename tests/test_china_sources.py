"""Chinese official-source registry, SAFE and the HTTP boundary. Synthetic, no network.

The SAFE quote and `test_public_source_boundary` cases are migrated from PersonalAgent
`tests/test_macro_analysis.py`; the registry mirrors `skills/macro-analysis/scripts/macro.py`.
"""

from __future__ import annotations

import gzip
from datetime import date
from http.client import RemoteDisconnected
from types import SimpleNamespace
from typing import Self
from unittest.mock import Mock, patch
from urllib.error import URLError

import pytest

from finqc.ingest import china
from finqc.ingest.china import (
    customs,
    mof,
    nbs,
    nbs_industry,
    nbs_property,
    pbc,
    safe,
    web,
)

# ---- registry -------------------------------------------------------------------------


def test_feeds_merge_every_source_with_its_fetch() -> None:
    sources = (safe, mof, pbc, nbs, customs, nbs_property, nbs_industry)
    assert list(china.FEEDS) == [k for s in sources for k in s.FEEDS]
    for source in sources:
        for key, spec in source.FEEDS.items():
            assert china.FEEDS[key] == dict(spec, fetch=source.fetch)
            assert "fetch" not in spec  # the source spec itself is not mutated


def test_modules_are_sorted_field_groups() -> None:
    assert china.MODULES == [
        "debt",
        "economy",
        "employment",
        "fiscal",
        "forex",
        "income",
        "industry",
        "money",
        "population",
        "prices",
        "property",
        "tax",
        "trade",
    ]


def test_select_by_module() -> None:
    assert china.select(None) is china.FEEDS
    assert set(china.select("forex")) == {
        "safe_fx",
        "safe_reserves",
        "safe_flows",
        "safe_gold",
    }
    assert set(china.select("trade,tax")) == {"customs_trade", "mof_fiscal"}
    # a whole bulletin is selected when any of its fields is in the module
    assert set(china.select("debt")) == {"mof_debt", "pbc_money", "pbc_household"}
    with pytest.raises(ValueError, match="未知模块"):
        china.select("forex,bogus")


# ---- SAFE -----------------------------------------------------------------------------


def test_safe_column_order_and_scale() -> None:
    html = """<table id="InfoTable"><tr><th>日期</th><th>港元</th><th>美元</th></tr>
    <tr><td>2026-11-09</td><td>90</td><td>702</td></tr></table>"""
    d = date(2026, 11, 9)
    get = Mock(return_value=html)
    assert safe.fetch("safe_fx", d, d, get)[0]["values"] == {
        "usd_cny": 7.02,
        "hkd_cny": 0.9,
    }
    assert get.call_args.kwargs["data"]["startDate"] == d.isoformat()
    with pytest.raises(ValueError):
        safe.fetch("safe_fx", d, d, Mock(return_value="captcha"))
    assert (
        safe.fetch("safe_fx", d, d, Mock(return_value="没有查询到符合条件的数据")) == []
    )


def _safe_index(*items: tuple[str, str]) -> str:
    return "数据解读" + "".join(
        f'<a href="/safe/2026/{i:04}/{i}.html" title="国家外汇管理局公布{t}">x</a>'
        for i, (t, _) in enumerate(items)
    )


def test_safe_monthly_reserves_and_flows() -> None:
    root = "https://www.safe.gov.cn"
    reserves = _safe_index(
        ("2026年11月末外汇储备规模", ""), ("2026年10月末外汇储备规模", "")
    )
    pages = {
        root + "/safe/sjjd/index.html": reserves,
        root + "/safe/2026/0000/0.html": '<meta name="PubDate" content="2026-12-07">'
        "<p>2026年11月末，我国外汇储备规模为 33000 亿美元</p>",
    }
    (row,) = safe.fetch(
        "safe_reserves", date(2026, 11, 30), date(2026, 11, 30), pages.get
    )
    assert row == {
        "period": "2026-11",
        "published": "2026-12-07",
        "url": root + "/safe/2026/0000/0.html",
        "values": {"reserves": 33000.0},
    }
    flows = _safe_index(("2026年11月银行结售汇", ""))
    pages = {
        root + "/safe/sjjd/index.html": flows,
        root + "/safe/2026/0000/0.html": '<meta name="PubDate" content="2026-12-19">'
        "2026年11月，银行结汇12000亿元人民币，售汇11000亿元人民币",
    }
    (row,) = safe.fetch("safe_flows", date(2026, 11, 30), date(2026, 11, 30), pages.get)
    assert row["values"] == {"settled": 12000.0, "sold": 11000.0}
    pages[root + "/safe/2026/0000/0.html"] = pages[
        root + "/safe/2026/0000/0.html"
    ].replace("亿元人民币", "亿美元")
    with pytest.raises(ValueError, match="外汇局"):
        list(
            safe.fetch("safe_flows", date(2026, 11, 30), date(2026, 11, 30), pages.get)
        )
    with pytest.raises(ValueError, match="数据解读"):
        list(
            safe.fetch(
                "safe_flows", date(2026, 11, 30), date(2026, 11, 30), lambda _: ""
            )
        )


def test_safe_flows_only_use_same_month_rmb_client_settlements() -> None:
    day = date(2026, 11, 30)
    index = _safe_index(("2026年11月银行结售汇", ""))
    article = (
        '<meta name="PubDate" content="2026-12-14">'
        "2026年11月，银行结汇50亿元人民币，售汇40亿元人民币。"
        "2026年1-11月，银行代客累计涉外收入900亿元人民币，累计对外付款800亿元人民币。"
        "2026年11月，银行代客涉外收入10亿美元，对外付款20亿美元。"
        "2026年10月，银行代客涉外收入30亿元人民币，对外付款50亿元人民币。"
        "2026年11月，银行代客涉外收入70亿元人民币，对外付款80亿元人民币。"
    )
    (row,) = safe.fetch("safe_flows", day, day, Mock(side_effect=[index, article]))
    assert row["values"] == {"settled": 50, "sold": 40, "receipts": 70, "payments": 80}
    (partial,) = safe.fetch(
        "safe_flows",
        day,
        day,
        Mock(side_effect=[index, article.replace("70亿元", "70万元")]),
    )
    assert set(partial["values"]) == {"settled", "sold"}


def _gold_grid():
    months = {chr(64 + m * 2): f"2026.{m:02}" for m in range(1, 13)}
    return {
        1: {"A": " 官方储备资产"},
        4: {"A": "项目  Item", **months},
        5: {**dict.fromkeys(months, "亿美元"), "U": "亿SDR"},
        14: {"A": "4.  黄金", "B": "200", "T": "234.56 ", "U": "123"},
        16: {"B": "50万盎司", "T": "55万盎司", "U": "55万盎司"},
    }


def test_gold_uses_annual_attachment_date_and_usd_column() -> None:
    index = '<a href="/safe/2026/0201/1.html" title="官方储备资产（2026年）">'
    page = (
        '<meta name="ArticleTitle" content="官方储备资产（2026年）">'
        '<meta name="PubDate" content="2026-11-07">'
        '<a href="/safe/file/file/20261107/sheet.xlsx">xlsx</a>'
    )
    get = Mock(side_effect=[index, page, b"workbook"])
    with patch.object(safe, "xlsx_grid", return_value=_gold_grid()) as grid:
        (row,) = safe.fetch("safe_gold", date(2026, 10, 31), date(2026, 11, 30), get)
    grid.assert_called_once_with(b"workbook", "Sheet1")
    get.assert_called_with(
        "https://www.safe.gov.cn/safe/file/file/20261107/sheet.xlsx", encoding="bytes"
    )
    assert row["period"] == "2026-10" and row["published"] == "2026-11-07"
    assert row["values"] == {"gold_ounces": 55, "gold_usd": 234.56}
    with pytest.raises(ValueError, match="工作簿"):
        list(
            safe.fetch(
                "safe_gold",
                date(2026, 1, 1),
                date(2026, 11, 30),
                Mock(side_effect=[index, page, b"blocked"]),
            )
        )


@pytest.mark.parametrize(
    ("row", "column", "value"),
    [
        (4, "T", "2026.1"),
        (5, "T", "亿SDR"),
        (14, "A", "5.其他储备"),
        (16, "T", "55吨"),
        (14, "T", ""),
        (14, "T", "NaN"),
    ],
)
def test_gold_rejects_bad_labels_and_incomplete_pairs(row, column, value) -> None:
    grid = _gold_grid()
    grid[row][column] = value
    with pytest.raises(ValueError):
        safe._gold_table(grid, 2026)


# ---- HTTP boundary --------------------------------------------------------------------


def test_public_source_boundary() -> None:
    for url in (
        "file:///tmp",
        "https://x.gov.cn.example.org/data",
        "https://example.org",
    ):
        with pytest.raises(ValueError):
            web.official(url)
    assert (
        web.official("https://www.stats.gov.cn/sj/") == "https://www.stats.gov.cn/sj/"
    )


def test_redirect_off_official_sites_is_refused() -> None:
    with pytest.raises(ValueError):
        web._Redirect().redirect_request(
            None, None, 302, "Found", {}, "https://example.org/x"
        )


class _Response:
    def __init__(self, raw: bytes, gzipped: bool = False, status: int = 200) -> None:
        self.status = status
        self.raw = gzip.compress(raw) if gzipped else raw
        self.headers = {"Content-Encoding": "gzip"} if gzipped else {}

    def read(self, limit: int) -> bytes:
        return self.raw[:limit]

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _opener(*outcomes: object) -> tuple[Mock, list]:
    seen: list = []
    queue = list(outcomes)

    def open_(req: object, timeout: float) -> object:
        seen.append(req)
        outcome = queue.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    return Mock(return_value=SimpleNamespace(open=open_)), seen


def test_client_decodes_caches_and_posts_forms() -> None:
    build, seen = _opener(
        _Response("统计".encode(), gzipped=True), _Response("外汇".encode("gb18030"))
    )
    client = web.Client()
    with patch.object(web, "build_opener", build):
        assert client("https://www.stats.gov.cn/a") == "统计"
        assert client("https://www.stats.gov.cn/a") == "统计"  # cached in the run
        assert client("https://www.safe.gov.cn/q", data={"queryYN": "true"}) == "外汇"
    assert client.requests == 2
    assert seen[1].data == b"queryYN=true"
    assert seen[0].get_header("Accept-encoding") == "gzip"


def test_client_sends_a_generic_user_agent() -> None:
    build, seen = _opener(_Response(b"ok"))
    with patch.object(web, "build_opener", build):
        web.Client()("https://www.stats.gov.cn/a")
    assert seen[0].get_header("User-agent") == "Mozilla/5.0 (compatible)"


def test_client_takes_nothing_but_a_page() -> None:
    """An answer without a page is no page of no bytes, which would only stop one group."""
    build, _ = _opener(_Response(b"", status=204), _Response(b"\xef\xbb\xbf"), _Response(b""))
    client = web.Client()
    with patch.object(web, "build_opener", build):
        with pytest.raises(ValueError, match="HTTP 204"):
            client("https://www.stats.gov.cn/a")
        assert client("https://www.stats.gov.cn/b")
        assert client("https://www.stats.gov.cn/c") == ""


def test_client_rejects_before_any_request() -> None:
    client = web.Client()
    with pytest.raises(ValueError):
        client("https://example.org/")
    assert client.requests == 0


def test_client_retries_a_dropped_connection_once() -> None:
    build, _ = _opener(TimeoutError(), _Response(b"ok"))
    client = web.Client()
    with patch.object(web, "build_opener", build):
        assert client("https://www.pbc.gov.cn/x", encoding="bytes") == b"ok"
    assert client.requests == 2
    build, _ = _opener(URLError("refused"), _Response(b"never"))
    with patch.object(web, "build_opener", build), pytest.raises(URLError):
        web.Client()("https://www.pbc.gov.cn/y")
    build, _ = _opener(TimeoutError(), TimeoutError())
    with patch.object(web, "build_opener", build), pytest.raises(TimeoutError):
        web.Client()("https://www.pbc.gov.cn/z")


class _Stalled(_Response):
    """HTTP 200, then nothing: the text never arrives."""

    def read(self, limit: int) -> bytes:
        raise TimeoutError


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError(),
        RemoteDisconnected(""),
        URLError(TimeoutError()),
        URLError(ConnectionResetError()),
        _Stalled(b""),
    ],
)
@pytest.mark.parametrize("host", ["www.stats.gov.cn", "data.stats.gov.cn", "stats.gov.cn"])
def test_client_never_asks_the_statistics_bureau_twice(failure, host) -> None:
    build, seen = _opener(failure, _Response(b"never"))
    client = web.Client()
    with patch.object(web, "build_opener", build), pytest.raises(OSError):
        client(f"https://{host}/a")
    assert client.requests == len(seen) == 1


def test_client_retries_a_site_whose_name_only_ends_alike() -> None:
    build, _ = _opener(TimeoutError(), _Response(b"ok"))
    client = web.Client()
    with patch.object(web, "build_opener", build):
        assert client("https://www.nbstats.gov.cn/a", encoding="bytes") == b"ok"
    assert client.requests == 2
