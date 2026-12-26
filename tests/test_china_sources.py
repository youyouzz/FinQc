"""Chinese official-source registry, SAFE and the HTTP boundary. Synthetic, no network.

The SAFE quote and `test_public_source_boundary` cases are migrated from PersonalAgent
`tests/test_macro_analysis.py`; the registry mirrors `skills/macro-analysis/scripts/macro.py`.
"""

from __future__ import annotations

import gzip
from datetime import date
from types import SimpleNamespace
from typing import Self
from unittest.mock import Mock, patch
from urllib.error import URLError

import pytest

from finqc.ingest import china
from finqc.ingest.china import customs, mof, nbs, pbc, safe, web

# ---- registry -------------------------------------------------------------------------


def test_feeds_merge_every_source_with_its_fetch() -> None:
    sources = (safe, mof, pbc, nbs, customs)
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
        "money",
        "population",
        "prices",
        "property",
        "tax",
        "trade",
    ]


def test_select_by_module() -> None:
    assert china.select(None) is china.FEEDS
    assert set(china.select("forex")) == {"safe_fx", "safe_reserves", "safe_flows"}
    assert set(china.select("trade,tax")) == {"customs_trade", "mof_fiscal"}
    # a whole bulletin is selected when any of its fields is in the module
    assert set(china.select("debt")) == {"mof_debt", "pbc_money"}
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
    def __init__(self, raw: bytes, gzipped: bool = False) -> None:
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
