"""Synthetic NBS ten-day price releases: periods, specifications, vintages and the reader."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from http.client import RemoteDisconnected
from types import SimpleNamespace
from typing import Self
from urllib.error import HTTPError, URLError

import pandas as pd
import pytest

from finqc.ai.briefs import long_term
from finqc.features import commodities, monitor, tenday_prices
from finqc.ingest import macro, macro_common, nbs_tenday
from finqc.ingest.china import nbs_property, storage, web
from finqc.ingest.macro_common import MacroError, Source
from finqc.research import reviews

HEAD = ["产品名称", "单位", "本期价格（元）", "比上期价格涨跌（元）", "涨跌幅（%）"]
ROWS = [
    ["一、黑色金属", "", "", "", ""],
    ["螺纹钢（Φ20mm，HRB400E）", "吨", "3000.5", "-10.5", "-0.3"],
    ["热轧普通板卷（4.75—11.5mm，Q235）", "吨", "3100.0", "0.0", "0.0"],
    ["五、煤炭", "", "", "", ""],
    ["无烟煤（洗中块）", "吨", "1500.0", "5.0", "0.3"],
    ["山西优混（5500大卡）", "吨", "1000.0", "20.0", "2.0"],
    ["焦煤（主焦煤）", "吨", "2100.0", "-50.0", "-2.3"],
    ["焦炭（准一级冶金焦）", "吨", "1800.0", "8.0", "0.4"],
    ["多晶硅（致密料）", "千克", "39.1", "-1.9", "-4.6"],
    ["注：上期为2026年12月上旬。"],
]


FRAME = pd.DataFrame({"date": [date(2026, 12, 24)], "value": [1.0]})
DOWNLOAD = web.Client._download  # the real one: the `site` below stands in for it


def page(title: str, when: str, rows: list[list[str]] = ROWS, head=HEAD) -> str:
    table = "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>"
        for row in [head, *rows]
    )
    byline = "<p>中国统计信息服务中心</p><p>卓创资讯</p>"
    text = f"{byline}<p>{title}</p><table>{table}</table>"
    body = f'<div class="txt-content">{text}</div>'
    head = f'<title>{title} - 国家统计局</title><meta name="PubDate" content="{when}">'
    return head + body + body


def titled(span: str) -> str:
    return f"{span}流通领域重要生产资料市场价格变动情况"


RELEASES = [
    ("2026年12月中旬", "2026-12-24", "202612/t20261223_40.html"),
    ("2026年12月上旬", "2026-12-14", "202612/t20261214_30.html"),
    ("2026年11月下旬", "2026-12-04", "202612/t20261203_20.html"),
    ("2026年11月中旬", "2026-11-24", "202611/t20261123_10.html"),
]


@pytest.fixture(autouse=True)
def pauses(monkeypatch) -> list[float]:
    """A run of its own: no earlier refusal, and no real waiting."""
    waits: list[float] = []
    monkeypatch.setattr(nbs_property, "_refused", [])
    monkeypatch.setattr(nbs_property.time, "sleep", waits.append)
    return waits


@pytest.fixture
def site(monkeypatch) -> dict[str, str]:
    pages = {
        nbs_tenday.URL: "".join(
            f'<li><a href="./{link}" title="{titled(span)}">x</a><span>{day}</span></li>'
            for span, day, link in RELEASES
        )
    }
    for span, day, link in RELEASES:
        pages[nbs_tenday.URL + link] = page(
            titled(span), day.replace("-", "/") + " 09:30"
        )

    def get(client, url: str, *args) -> str:
        client.requests += 1
        requested.append(url)
        return pages[url]

    requested: list[str] = []
    monkeypatch.setattr(web.Client, "_download", get)
    monkeypatch.setattr(
        nbs_tenday, "datetime", SimpleNamespace(now=lambda zone: datetime(2026, 12, 26))
    )
    pages["requested"] = requested  # type: ignore[assignment]
    return pages


def test_period_is_the_last_day_of_the_ten_days() -> None:
    assert nbs_tenday.period(titled("2026年12月上旬")) == date(2026, 12, 10)
    assert nbs_tenday.period(titled("2026年12月中旬")) == date(2026, 12, 20)
    assert nbs_tenday.period(titled("2028年2月下旬")) == date(2028, 2, 29)
    assert nbs_tenday.period("2026年11月份70个大中城市商品住宅销售价格变动情况") is None


def test_latest_month_is_one_vintage_with_page_metadata(site, pauses) -> None:
    url, frame = nbs_tenday.fetch("prices")
    assert url == nbs_tenday.URL + RELEASES[0][2]
    assert len(site["requested"]) == 1 + nbs_tenday.KEEP
    assert pauses == [nbs_property.PAUSE] * (1 + nbs_tenday.KEEP)
    assert list(frame.columns) == ["date", *nbs_tenday.COLUMNS]
    assert list(frame["date"]) == [
        date(2026, 11, 30),
        date(2026, 12, 10),
        date(2026, 12, 20),
    ]
    last = frame.iloc[-1]
    assert (
        last["coking_coal"],
        last["coking_coal_change"],
        last["coking_coal_pct"],
    ) == (
        2100.0,
        -50.0,
        -2.3,
    )
    assert last["published"] == 202612240930 and last["signed"] == 1
    assert nbs_tenday.url(last["page_day"], last["page_id"]) == url


def test_changed_specification_stops_the_column(capsys) -> None:
    rows = [list(row) for row in ROWS]
    rows[1][0] = "螺纹钢（Φ16-25mm，HRB400E）"
    # Half-width brackets and footnote marks of older pages are the same product.
    rows[7][0] = "焦炭(准一级冶金焦）注2"
    head = [*HEAD[:3], "比上期注1 价格涨跌(元)", "涨跌幅(%)"]
    values = nbs_tenday.parse(
        page(titled("2026年12月中旬"), "2026/12/24 09:30", rows, head),
        date(2026, 12, 20),
    )
    assert not any(key.startswith("rebar") for key in values)
    assert values["coke"] == 1800.0 and values["hot_coil_change"] == 0.0
    warning = capsys.readouterr().err
    assert warning.count("Φ16-25mm") == 1 and "螺纹钢" in warning


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        ("<td>吨</td>", "<td>千克</td>", "单位"),
        ("2100.0", "…", "数值"),
        ("本期价格（元）", "上期价格（元）", "列顺序"),
        ("12月中旬", "12月上旬", "期次"),
        ("产品名称", "品名", "未找到"),
        ("2100.0", "-2100.0", "数值异常：焦煤"),
        ("卓创资讯", "某某资讯", "署名"),
    ],
)
def test_changed_table_raises(before, after, message) -> None:
    text = page(titled("2026年12月中旬"), "2026/12/24 09:30").replace(before, after)
    with pytest.raises(ValueError, match=message):
        nbs_tenday.parse(text, date(2026, 12, 20))


@pytest.mark.parametrize(
    ("printed", "same"),
    [
        ("螺纹钢（Φ２０ｍｍ，ＨＲＢ４００Ｅ）", True),
        ("螺纹钢 (Φ20 mm, HRB400E) 注3", True),
        ("螺纹钢（Φ22mm，HRB400E）", False),
        ("螺纹钢（Φ20mm，HRB500E）", False),
        ("山西优混（５５００大卡）", True),
        ("山西优混（5000大卡）", False),
    ],
)
def test_only_the_typography_of_a_specification_may_change(printed, same) -> None:
    key = "rebar" if printed.startswith("螺纹钢") else "sx5500"
    rows = [[printed, *r[1:]] if r[0][:3] == printed[:3] else r for r in ROWS]
    text = page(titled("2026年12月中旬"), "2026/12/24 09:30", rows)
    assert (key in nbs_tenday.parse(text, date(2026, 12, 20))) is same


def test_rows_are_told_apart_by_product_and_specification() -> None:
    def coal(*extra: list[str]) -> float:
        text = page(titled("2026年12月中旬"), "2026/12/24 09:30", [*ROWS, *extra])
        return nbs_tenday.parse(text, date(2026, 12, 20))["coking_coal"]

    # Another specification beside the wanted one neither replaces nor empties it.
    assert coal(["焦煤（瘦焦煤）", "吨", "1700.0", "0.0", "0.0"]) == 2100
    assert coal(["焦煤(主焦煤)", "吨", "2100.0", "-50.0", "-2.3"]) == 2100
    with pytest.raises(ValueError, match="两个读数：焦煤"):
        coal(["焦煤（主焦煤）", "吨", "3050.0", "1.0", "0.1"])


def test_a_late_old_period_does_not_become_the_latest(site) -> None:
    late = "202612/t20261225_50.html"
    old = titled("2026年10月下旬")
    entry = f'<li><a href="./{late}" title="{old}">x</a><span>2026-12-25</span></li>'
    site[nbs_tenday.URL] = entry + site[nbs_tenday.URL]
    site[nbs_tenday.URL + late] = page(old, "2026/12/25 09:30")
    url, frame = nbs_tenday.fetch("prices")
    assert url == nbs_tenday.URL + RELEASES[0][2]
    assert list(frame["date"]) == [
        date(2026, 10, 31),
        date(2026, 12, 10),
        date(2026, 12, 20),
    ]


class Endless(BaseException):
    """Not an Exception, so `macro.run` cannot turn a missing page limit into a failure."""


def test_a_repeating_list_fails_alone(site, tmp_path, monkeypatch) -> None:
    entry = '<li><a href="./202612/t20261224_1.html" title="其他稿件">x</a><span>2026-12-24</span></li>'
    asked = []

    def get(client, url: str, *args) -> str:
        asked.append(url)
        if len(asked) > 100:
            raise Endless
        return entry

    monkeypatch.setattr(web.Client, "_download", get)
    healthy = Source(("value",), ("x",), lambda name: ("https://x", FRAME.copy()))
    monkeypatch.setitem(macro.SOURCES, "healthy", healthy)
    fetched = datetime(2026, 12, 26, 4, tzinfo=UTC)
    failed, other = macro.run(tmp_path, ["nbs_tenday", "healthy"], now=lambda: fetched)
    assert not failed["ok"] and "第 2 页与前面重复" in failed["error"]
    assert other["ok"] and len(asked) == 2


@pytest.mark.parametrize("status", [404, 429, 500, 503])
def test_an_error_is_not_retried_and_stops_the_bulletins_too(status, monkeypatch) -> None:
    calls = []

    def answer(request, timeout) -> None:
        calls.append(request.full_url)
        raise HTTPError(request.full_url, status, "", None, None)

    monkeypatch.setattr(web, "build_opener", lambda handler: SimpleNamespace(open=answer))
    with pytest.raises(HTTPError):
        nbs_tenday.fetch("prices")
    assert calls == [nbs_tenday.URL]
    span = date(2026, 11, 30), date(2026, 11, 30)
    with pytest.raises(ValueError, match=f"HTTP {status}"):
        list(nbs_property.fetch("nbs_property", *span, calls.append))
    assert calls == [nbs_tenday.URL]


class Answer:
    """What the opener hands back: HTTP 200 and a page, or HTTP 200 and a text that never comes."""

    status, headers = 200, {}

    def __init__(self, text: str | None) -> None:
        self.text = text

    def read(self, limit: int) -> bytes:
        if self.text is None:
            raise TimeoutError
        return self.text.encode()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


@pytest.fixture(
    params=[
        TimeoutError(),
        RemoteDisconnected(""),
        URLError(TimeoutError()),
        URLError(ConnectionResetError()),
        Answer(None),
    ],
    ids=["timeout", "dropped", "wrapped timeout", "wrapped reset", "text never comes"],
)
def dropped(request, site, monkeypatch) -> list[str]:
    """The real client over a connection that fails once. Asked again, the site would answer."""
    opened: list[str] = []

    def answer(req, timeout) -> Answer:
        opened.append(req.full_url)
        if len(opened) > 1:
            return Answer(site[req.full_url])
        if isinstance(request.param, BaseException):
            raise request.param
        return request.param

    monkeypatch.setattr(web.Client, "_download", DOWNLOAD)
    monkeypatch.setattr(web, "build_opener", lambda handler: SimpleNamespace(open=answer))
    return opened


def test_a_dropped_connection_is_not_asked_again_and_stops_the_bulletins_too(dropped) -> None:
    with pytest.raises(OSError):
        nbs_tenday.fetch("prices")
    assert dropped == [nbs_tenday.URL]
    span = date(2026, 11, 30), date(2026, 11, 30)
    with pytest.raises(web.Stopped, match="不再请求"):
        list(nbs_property.fetch("nbs_property", *span, web.Client()))
    assert dropped == [nbs_tenday.URL]


def test_a_connection_the_bulletins_lost_stops_the_prices_too(dropped, pauses) -> None:
    span = date(2026, 11, 30), date(2026, 11, 30)
    with pytest.raises(OSError):
        list(nbs_property.fetch("nbs_property", *span, web.Client()))
    assert dropped == [nbs_property.URL]
    with pytest.raises(web.Stopped, match="不再请求"):
        nbs_tenday.fetch("prices")
    assert dropped == [nbs_property.URL] and pauses == [nbs_property.PAUSE]


def test_a_check_under_the_bureaus_name_stops_the_bulletins_too(monkeypatch) -> None:
    page = "<title>访问受限 - 国家统计局</title>请拖动滑块完成人机校验"
    calls = []

    def answer(client, url: str, *args) -> str:
        calls.append(url)
        return page

    monkeypatch.setattr(web.Client, "_download", answer)
    with pytest.raises(ValueError, match="可能要求验证"):
        nbs_tenday.fetch("prices")
    span = date(2026, 11, 30), date(2026, 11, 30)
    with pytest.raises(ValueError, match="不再请求"):
        list(nbs_property.fetch("nbs_property", *span, calls.append))
    assert calls == [nbs_tenday.URL]


def test_short_list_is_an_error(site) -> None:
    short = site[nbs_tenday.URL].split("</li>")
    old = '<li><a href="./202608/t20260801_1.html" title="旧稿">x</a><span>2026-08-01</span></li>'
    site[nbs_tenday.URL] = "</li>".join(short[:2]) + "</li>" + old
    with pytest.raises(MacroError, match="only 2"):
        nbs_tenday.fetch("prices")


def test_reader_waits_for_the_fetch_and_shows_the_published_change(
    site, tmp_path
) -> None:
    fetched = datetime(2026, 12, 26, 4, tzinfo=UTC)
    (result,) = macro.run(tmp_path / "macro", ["nbs_tenday"], now=lambda: fetched)
    assert result["ok"] and result["rows"] == 3
    before = tenday_prices.prices(datetime(2026, 12, 26, 3, tzinfo=UTC), tmp_path)
    assert before == {"report": {}, "prices": {}}
    assert tenday_prices.readings(before) == ["统计局旬价缺失"]

    panel = tenday_prices.prices(fetched, tmp_path)
    assert panel["report"]["period"] == "2026-12 中旬"
    assert panel["report"]["published"] == "2026-12-24 09:30"
    assert panel["report"]["url"].endswith(RELEASES[0][2])
    assert panel["report"]["source"].endswith("中国统计信息服务中心、卓创资讯")
    assert not panel["report"]["stale"]
    coal = panel["prices"]["sx5500"]
    assert (coal["value"], coal["change"], coal["pct"]) == (1000.0, 20.0, 2.0)
    assert [row["period"] for row in coal["history"]] == [
        "2026-11 下旬",
        "2026-12 上旬",
    ]
    text = "\n".join(tenday_prices.readings(panel))
    assert "山西优混（5500大卡）1,000.0 元/吨，比上期 +20.0（+2.0%）" in text
    assert "不是出厂价或长协价" in text and panel["report"]["url"] in text

    late = tenday_prices.prices(datetime(2027, 1, 15, tzinfo=UTC), tmp_path)
    assert late["report"]["stale"] and "过期" in tenday_prices.readings(late)[0]


def test_reader_names_a_product_without_a_reading(site, tmp_path) -> None:
    newest = nbs_tenday.URL + RELEASES[0][2]
    site[newest] = site[newest].replace("主焦煤", "瘦焦煤")
    fetched = datetime(2026, 12, 26, 4, tzinfo=UTC)
    macro.run(tmp_path / "macro", ["nbs_tenday"], now=lambda: fetched)
    row = tenday_prices.prices(fetched, tmp_path)["prices"]["coking_coal"]
    assert "value" not in row and row["history"][-1]["value"] == 2100.0
    text = "\n".join(
        tenday_prices.readings({**tenday_prices.prices(fetched, tmp_path)})
    )
    assert "焦煤（主焦煤）本期没有这一规格的读数" in text


def test_a_stored_row_keeps_the_byline_it_was_stored_with(
    site, tmp_path, monkeypatch
) -> None:
    fetched = datetime(2026, 12, 26, 4, tzinfo=UTC)
    macro.run(tmp_path / "macro", ["nbs_tenday"], now=lambda: fetched)
    later = nbs_tenday.SIGNERS | {2: ("中国统计信息服务中心某某资讯", "新的署名")}
    monkeypatch.setattr(nbs_tenday, "SIGNERS", later)
    report = tenday_prices.prices(fetched, tmp_path)["report"]
    assert report["source"].endswith("卓创资讯")


@pytest.mark.parametrize(
    ("day", "clock", "period"),
    [
        # Fetched at 09:00 on the 24th, before the time printed on the page.
        (24, (8, 59), None),
        (24, (9, 0), "2026-12 上旬"),
        (24, (9, 29), "2026-12 上旬"),
        (24, (9, 30), "2026-12 中旬"),
        # Put off by a holiday: the four days have passed, the release time has not.
        (26, (9, 29), "2026-12 上旬"),
        (26, (9, 30), "2026-12 中旬"),
    ],
)
def test_a_row_waits_for_its_printed_release_time(
    day, clock, period, site, tmp_path
) -> None:
    newest = nbs_tenday.URL + RELEASES[0][2]
    if day != 24:
        site[newest] = site[newest].replace("2026/12/24", f"2026/12/{day}")
        site[nbs_tenday.URL] = site[nbs_tenday.URL].replace(
            "2026-12-24", f"2026-12-{day}"
        )
    fetched = datetime(2026, 12, day, 9, tzinfo=storage.LOCAL)
    macro.run(tmp_path / "macro", ["nbs_tenday"], now=lambda: fetched)
    when = datetime(2026, 12, day, *clock, tzinfo=storage.LOCAL)
    panel = tenday_prices.prices(when, tmp_path)
    assert panel["report"].get("period") == period
    if period == "2026-12 上旬":
        assert panel["prices"]["coke"]["history"][-1]["period"] == "2026-11 下旬"


def test_commodity_panel_and_weekly_table_show_spot_beside_futures(site, tmp_path) -> None:
    site[nbs_tenday.URL + RELEASES[0][2]] = page(
        titled("2026年12月中旬"),
        "2026/12/24 09:30",
        [row for row in ROWS if not row[0].startswith("焦煤")],
    )
    fetched = datetime(2026, 12, 26, 4, tzinfo=UTC)
    macro.run(tmp_path / "macro", ["nbs_tenday"], now=lambda: fetched)
    panel = commodities.weekly(fetched, tmp_path)
    assert panel["tenday"] == tenday_prices.prices(fetched, tmp_path)
    json.dumps(panel, allow_nan=False)
    result = commodities.coverage(panel, {})
    assert result["counts"]["nbs_tenday"] == {"ready": 5, "total": 6}
    assert result["gaps"]["nbs_tenday/coking_coal"] == "缺失"
    # One list, in the command's output, by name. The weekly points at the rows themselves.
    words = commodities.gap_text(result["gaps"])
    assert "；旬价的焦煤缺失；" in words and "周行情的沪铝、氧化铝、" in words
    assert not re.search("[a-z]", words)
    text = "\n".join(commodities.readings(panel, {}))
    assert "只比较方向，不相减" in text and "螺纹钢（Φ20mm，HRB400E）3,000.5" in text

    rows = {spec.key: {} for spec in monitor.PINK_SHEET}
    snapshot = {"commodities": panel, "commodity_coverage": result, "macro": rows}
    table = "\n".join(long_term.commodity_tables(snapshot, {}))
    assert "旬价 5/6" in table and words not in table and "缺的见各表标" in table
    assert "规格、地点和采价时点与期货不同" in table
    history = "2026-11 下旬 1,000.0、2026-12 上旬 1,000.0"
    assert f"|山西优混|5500大卡|1,000.0|+20.0|+2.0%|{history}|" in table
    assert "|焦煤|主焦煤|—|—|—|" in table and "与上期报告为同一旬" not in table
    assert "与上期报告为同一旬" in "\n".join(long_term.commodity_tables(snapshot, snapshot))
    empty = {**snapshot, "commodities": commodities.weekly(fetched, tmp_path / "none")}
    assert "统计局旬价缺失。" in long_term.commodity_tables(empty, {})


BAD = [("published", None), ("page_day", None), ("page_id", None), ("signed", None),
       ("signed", 9.0), ("published", 202613240930.0), ("page_day", 2026122.0),
       # Nothing is rounded into a page that may not exist.
       ("page_id", 123.5), ("page_day", 20261224.4), ("published", 202612240930.4),
       ("page_id", 0.0), ("signed", 1.5)]
#: Storing refuses these before it looks at the page, so only a damaged file has them.
INFINITE = [(column, float("inf")) for column in ("published", "page_day", "page_id", "signed")]
NAMES = {"published": "发布时间", "page_day": "原页日期", "page_id": "原页编号", "signed": "署名"}


def two_periods(site) -> pd.DataFrame:
    frame = nbs_tenday.fetch("prices")[1]
    return frame.tail(2).reset_index(drop=True)


@pytest.mark.parametrize("line", [0, 1])
@pytest.mark.parametrize(("column", "value"), BAD)
def test_a_row_without_its_page_is_not_stored(site, tmp_path, column, value, line) -> None:
    frame = two_periods(site)
    frame.loc[line, column] = value
    fetched = datetime(2026, 12, 26, 4, tzinfo=UTC)
    with pytest.raises(MacroError, match=f"{frame['date'][line]}: 原页信息不可用：{NAMES[column]}$"):
        macro.store(tmp_path, "nbs_tenday", "prices", "sample", frame, fetched)
    assert not list(tmp_path.rglob("*.parquet"))


@pytest.mark.parametrize(("column", "value"), BAD + INFINITE)
def test_a_stored_bad_page_costs_the_ten_day_prices_only(site, tmp_path, column, value) -> None:
    fetched = datetime(2026, 12, 26, 4, tzinfo=UTC)
    folder = tmp_path / "macro/nbs_tenday/prices"
    folder.mkdir(parents=True)
    rows = {spec.key: {} for spec in monitor.PINK_SHEET}

    def read(line: int) -> tuple[dict, str, str]:
        frame = two_periods(site)
        frame.loc[line, column] = value
        # Not `macro.store`, which refuses it.
        macro_common.write_vintage(folder / "20261225T000000Z.parquet", frame)
        panel = commodities.weekly(fetched, tmp_path)
        json.dumps(panel, allow_nan=False)
        cover = commodities.coverage(panel, {})
        snapshot = {"commodities": panel, "commodity_coverage": cover, "macro": rows}
        text = "\n".join([*commodities.readings(panel, {}), commodities.gap_text(cover["gaps"])])
        return panel["tenday"], text, "\n".join(long_term.commodity_tables(snapshot, snapshot))

    spot, text, table = read(1)
    why = f"2026-12 中旬，原页信息不可用：{NAMES[column]}"
    assert spot == {"report": {"gap": why}, "prices": {}}
    # The reason is told, and the period before does not take the place of the latest.
    assert f"统计局旬价缺失（{why}）" in text and f"统计局旬价缺失（{why}）。" in table
    assert "旬价 0/6" in table and "-12 上旬" not in text + table
    (folder / "20261225T000000Z.parquet").unlink()
    spot, text, table = read(0)
    assert spot["report"]["period"] == "2026-12 中旬" and "-12 上旬" not in text + table
    assert "旬价 6/6" in table


@pytest.mark.parametrize("lost", [["page_id"], ["published", "coke_change"], ["rebar"]])
def test_a_file_without_a_column_costs_the_ten_day_prices_only(site, tmp_path, lost) -> None:
    fetched = datetime(2026, 12, 26, 4, tzinfo=UTC)
    folder = tmp_path / "macro/nbs_tenday/prices"
    folder.mkdir(parents=True)
    frame = two_periods(site).drop(columns=lost)
    macro_common.write_vintage(folder / "20261225T000000Z.parquet", frame)
    panel = commodities.weekly(fetched, tmp_path)
    names = "、".join(c for c in nbs_tenday.COLUMNS if c in lost)
    why = f"旬价文件缺 {len(lost)} 列：{names}"
    assert panel["tenday"] == {"report": {"gap": why}, "prices": {}}
    assert f"统计局旬价缺失（{why}）" in "\n".join(commodities.readings(panel, {}))
    json.dumps(panel, allow_nan=False)


@pytest.mark.parametrize(
    ("lost", "line", "cells", "gap"),
    [
        (["change"], "比上期 涨跌额缺（+0.4%）", "1,800.0|—|+0.4%", "缺涨跌额"),
        (["pct"], "比上期 +8.0（涨跌幅缺）", "1,800.0|+8.0|—", "缺涨跌幅"),
        (["change", "pct"], "比上期 涨跌额缺（涨跌幅缺）", "1,800.0|—|—", "缺涨跌额、涨跌幅"),
    ],
)
def test_a_price_stands_without_its_comparison(site, tmp_path, lost, line, cells, gap) -> None:
    frame = two_periods(site)
    frame.loc[1, [f"coke_{x}" for x in lost]] = None
    fetched = datetime(2026, 12, 26, 4, tzinfo=UTC)
    macro.store(tmp_path / "macro", "nbs_tenday", "prices", "sample", frame, fetched)
    panel = commodities.weekly(fetched, tmp_path)
    cover = commodities.coverage(panel, {})
    assert cover["gaps"]["nbs_tenday/coke"] == gap
    assert cover["counts"]["nbs_tenday"] == {"ready": 5, "total": 6}
    text = "\n".join(commodities.readings(panel, {}))
    assert f"焦炭（准一级冶金焦）1,800.0 元/吨，{line}；此前" in text and "焦煤（主焦煤）2,100.0" in text
    snapshot = {"commodities": panel, "macro": {spec.key: {} for spec in monitor.PINK_SHEET}}
    assert f"|焦炭|准一级冶金焦|{cells}|" in "\n".join(long_term.commodity_tables(snapshot, {}))


def test_weekly_refresh_asks_for_the_ten_day_prices_and_they_raise_no_reminder() -> None:
    assert ("nbs_tenday", "prices") in long_term.requests(())
    item = {"series": "nbs_tenday/prices/coke"}
    assert not reviews._events(item, {"macro": {}, "commodities": {}}, {})
