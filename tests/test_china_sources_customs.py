"""Customs trade from the NBS release table. Synthetic pages only, no network.

Migrated from PersonalAgent `tests/test_macro_customs.py`.
"""

from __future__ import annotations

from datetime import date
from unittest.mock import Mock, call

import pytest

from finqc.ingest.china import customs, nbs_property


@pytest.fixture(autouse=True)
def pauses(monkeypatch) -> list[float]:
    """A run of its own: no earlier refusal by the site, and no real waiting."""
    waits: list[float] = []
    monkeypatch.setattr(nbs_property, "_refused", [])
    monkeypatch.setattr(nbs_property.time, "sleep", waits.append)
    return waits


INDEX = """
<li><a href="./202603/t20260316_2.html">1—2月份国民经济</a><span>2026-03-16</span></li>
<li><a href="./202601/t20260119_1.html">全年经济运行</a>
    <a href="./202601/t20260119_1.html">全年经济运行</a><span>2026-01-19</span></li>
"""


def bulletin(month: int, missing: bool = False) -> str:
    def row(*cells: object) -> str:
        return "<tr>" + "".join(f"<td><span>{c}</span></td>" for c in cells) + "</tr>"

    monthly = ["…", "…"] if missing else None
    stamp, year = ("2026/01/19", 2025) if month == 12 else ("2026/03/16", 2026)
    prefix = (
        f'<title>国民经济</title><meta name="PubDate" content="{stamp} 10:00">'
        f'<div class="txt-content"><p>附表 {year}年1—{month}月份主要指标</p>'
    )
    return (
        prefix
        + "<table>"
        + "".join(
            [
                row("指&ensp;标", f"{month}月", f"1—{month}月"),
                row("绝对量", "同比增长（%）", "绝对量", "同比增长（%）"),
                row("八、进出口总额（亿元）", *(monthly or [101, 0]), 500, 5),
                row("　出口额", *(monthly or [40, -1.2]), 300, 3),
                row("　进口额", *(monthly or [60, 0.8]), 200, 8),
            ]
        )
        + "</table></div>"
    )


def test_month_end_source_and_rounding() -> None:
    get = Mock(side_effect=[INDEX, bulletin(12)])
    day = date(2025, 12, 31)
    (report,) = customs.fetch("customs_trade", day, day, get)
    url = customs.URL + "202601/t20260119_1.html"
    assert get.call_args_list == [call(customs.URL), call(url)]
    assert (report["period"], report["published"], report["url"]) == (
        "2025-12",
        "2026-01-19",
        url,
    )
    values = report["values"]
    assert values.keys() == customs.FEEDS["customs_trade"]["fields"].keys()
    assert values["exports_yoy"] == -1.2
    assert values["trade_balance"] == -20
    assert values["trade_balance_ytd"] == 100


def test_combined_release_does_not_fill_monthly_series() -> None:
    get = Mock(side_effect=[INDEX, bulletin(2, missing=True)])
    (report,) = customs.fetch("customs_trade", date(2026, 1, 1), date(2026, 3, 31), get)
    assert report["period"] == "2026-02"
    assert report["values"]["imports_yoy_ytd"] == 8
    assert all(k.endswith("_ytd") for k in report["values"])


@pytest.mark.parametrize(
    "pages",
    [
        ["Please enable JavaScript and refresh the page."],
        [INDEX, bulletin(3)],
        [INDEX, bulletin(12).replace("亿元", "亿美元")],
        [INDEX, bulletin(12).replace("101", "105")],
    ],
)
def test_blocked_or_changed_pages_raise(pages: list[str]) -> None:
    with pytest.raises(ValueError):
        list(
            customs.fetch(
                "customs_trade",
                date(2025, 12, 31),
                date(2026, 1, 31),
                Mock(side_effect=pages),
            )
        )


def test_no_release_is_empty_not_an_error() -> None:
    day = date(2026, 1, 31)
    assert (
        list(customs.fetch("customs_trade", day, day, Mock(return_value=INDEX))) == []
    )
