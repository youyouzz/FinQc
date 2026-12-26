"""Synthetic NBS ten-day price releases: periods, specifications, vintages and the reader."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

from finqc.features import pit, tenday_prices
from finqc.ingest import macro, nbs_tenday
from finqc.ingest.macro_common import MacroError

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


def page(title: str, when: str, rows: list[list[str]] = ROWS, head=HEAD) -> str:
    table = "".join(
        "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>"
        for row in [head, *rows]
    )
    body = f"<p>{title}</p><table>{table}</table>"
    return f'<meta name="PubDate" content="{when}">{body}{body}'


def titled(span: str) -> str:
    return f"{span}流通领域重要生产资料市场价格变动情况"


RELEASES = [
    ("2026年12月中旬", "2026-12-24", "202612/t20261223_40.html"),
    ("2026年12月上旬", "2026-12-14", "202612/t20261214_30.html"),
    ("2026年11月下旬", "2026-12-04", "202612/t20261203_20.html"),
    ("2026年11月中旬", "2026-11-24", "202611/t20261123_10.html"),
]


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

    def get(url: str) -> SimpleNamespace:
        requested.append(url)
        return SimpleNamespace(content=pages[url].encode())

    requested: list[str] = []
    monkeypatch.setattr(nbs_tenday, "http_get", get)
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


def test_latest_month_is_one_vintage_with_page_metadata(site) -> None:
    url, frame = nbs_tenday.fetch("prices")
    assert url == nbs_tenday.URL + RELEASES[0][2]
    assert len(site["requested"]) == 1 + nbs_tenday.KEEP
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
    assert last["published"] == 202612240930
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
    ],
)
def test_changed_table_raises(before, after, message) -> None:
    text = page(titled("2026年12月中旬"), "2026/12/24 09:30").replace(before, after)
    with pytest.raises(ValueError, match=message):
        nbs_tenday.parse(text, date(2026, 12, 20))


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
    assert "卓创资讯" in panel["report"]["source"] and not panel["report"]["stale"]
    coal = panel["prices"]["sx5500"]
    assert (coal["value"], coal["change"], coal["pct"]) == (1000.0, 20.0, 2.0)
    assert [row["period"] for row in coal["history"]] == [
        "2026-11 下旬",
        "2026-12 上旬",
    ]
    text = "\n".join(tenday_prices.readings(panel))
    assert "山西优混（5500大卡）1,000.0 元/吨，比上期 +20.0（+2.0%）" in text
    assert "不是出厂价或长协价" in text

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


def test_a_row_is_not_known_before_the_release_lag() -> None:
    assert tenday_prices.RELEASE == pit.Release("D", 4)
