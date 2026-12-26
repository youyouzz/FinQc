"""Public commodity feeds, as-of observations and producer scenarios. Synthetic data only."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
import requests

from finqc.ai.briefs import long_term
from finqc.features import commodities, monitor
from finqc.ingest import macro, shfe
from finqc.research import valuation

DAY = date(2025, 12, 19)
NOW = datetime(2025, 12, 20, 2, tzinfo=UTC)


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz)


def quotes() -> dict:
    def contract(month: str, oi: int, price: float, volume: int = 1) -> dict:
        return {
            "PRODUCTID": "al_f",
            "INSTRUMENTID": "al" + month,
            "OPENINTEREST": oi,
            "SETTLEMENTPRICE": price,
            "CLOSEPRICE": price - 5,
            "PRICECHG": -7,
            "VOLUME": volume,
        }

    return {
        "report_date": DAY.strftime("%Y%m%d"),
        "o_cursor": [
            contract("2512", 1000, 980),
            contract("2601", 15, 1050),
            contract("2602", 20, 1020),
            contract("2603", 50, 990, 0),
            contract("小计", 3000, 0),
        ],
    }


def stock() -> bytes:
    return b"".join(
        s.encode()
        for s in (
            (
                "<p>2025-12-19</p><table><tr><th>地区</th><th>仓库</th><th>上周库存</th>"
                "<th>本周库存</th><th>库存增减</th><th>可用库容量</th></tr><tr>"
            ),
            "<th>小计</th><th>期货</th>" * 3,
            "</tr><tr><td>总计</td>",
            "".join(f"<td>{n}</td>" for n in (100, 40, 95, 44, -5, 4, 20, 21, 1)),
            "</tr></table><table><tr><td>厂库</td></tr><tr><td>总计</td><td>999</td></tr></table>",
        )
    )


def missing() -> requests.HTTPError:
    r = requests.Response()
    r.status_code = 404
    return requests.HTTPError(response=r)


def test_shfe_asof_contract_and_separate_inventory(tmp_path: Path) -> None:
    root = tmp_path / "macro"
    prices = shfe.parse_quotes(quotes(), DAY)
    macro.store(root, "shfe", "weekly", "sample", prices, NOW)
    macro.store(root, "shfe_stock", "al", "sample", shfe.parse_stock(stock(), DAY), NOW)
    macro.store(
        root,
        "shfe",
        "weekly",
        "revision",
        prices.assign(al_close=1111),
        NOW + timedelta(seconds=1),
    )
    assert not commodities.weekly(NOW - timedelta(seconds=1), tmp_path)["report"]
    data = commodities.weekly(NOW, tmp_path)
    assert not data["report"]["stale"]
    al = data["quotes"]["al"]
    assert al["contract"] == "al2602" and al["close"] == 1015
    assert al["spread"] == 30 and al["change"] == -7
    assert (al["near"], al["far"]) == ("al2601", "al2602")
    assert "close" not in data["quotes"]["cu"]
    assert data["stocks"]["al"]["stock"] == 95
    assert data["stocks"]["al"]["warrants"] == 44
    assert "stock" not in data["stocks"]["ao"]
    later = commodities.weekly(NOW + timedelta(days=8), tmp_path)
    assert later["quotes"]["al"]["close"] == 1111
    assert later["stocks"]["al"]["stale"] and later["report"]["stale"]
    public = {
        "commodities": data,
        "macro": monitor.macro_panel(monitor.PINK_SHEET, NOW, tmp_path),
    }
    json.dumps(public, allow_nan=False)
    old = {"commodities": {"quotes": {"al": {"contract": "al2601", "close": 600}}}}
    table = "\n".join(long_term.commodity_tables(public, old))
    assert "al2601" in table and "al2602" in table and "-7.00" in table
    assert "+415.00" not in table
    lines = "\n".join(commodities.readings(public["commodities"], public["macro"]))
    assert "沪铝 al2602 收盘 1,015.00 元/吨，-0.7%，al2601 减 al2602 结算价 +30.00" in lines
    assert "沪铝（2025-12-19）库存 95，周 -5；其中仓单 44，周 +4" in lines
    assert "沪铜" not in lines and "过期" not in lines
    stale = commodities.readings(later, public["macro"])
    assert sum("过期" in line for line in stale) == 2


def test_bad_dates_stock_totals_and_missing_legs() -> None:
    with pytest.raises(ValueError):
        shfe.parse_stock(stock(), DAY - timedelta(days=1))
    with pytest.raises(ValueError):
        shfe.parse_stock(stock().replace(b"-5", b"-4"), DAY)
    with pytest.raises(ValueError):
        shfe.parse_quotes(quotes(), DAY - timedelta(days=1))
    data = quotes()
    data["o_cursor"].pop(1)
    row = shfe.parse_quotes(data, DAY).iloc[0]
    assert row["al_near"] == 2602 and pd.isna(row["al_far_settlement"])
    data["o_cursor"].append(data["o_cursor"][1])
    with pytest.raises(ValueError):
        shfe.parse_quotes(data, DAY)


def test_spread_skips_months_that_hardly_trade() -> None:
    data = quotes()
    main = data["o_cursor"][2]
    main["OPENINTEREST"] = 200  # al2601 holds 15, below a tenth of it
    data["o_cursor"].append(
        main | {"INSTRUMENTID": "al2604", "OPENINTEREST": 20, "SETTLEMENTPRICE": 1000}
    )
    row = shfe.parse_quotes(data, DAY).iloc[0]
    assert (row["al_near"], row["al_far"]) == (2602, 2604)
    assert row["al_near_settlement"] - row["al_far_settlement"] == 20


def test_short_week_and_no_daily_job_change(monkeypatch: pytest.MonkeyPatch) -> None:
    fetched = []

    def get(url: str) -> requests.Response:
        fetched.append(url)
        if len(fetched) == 1:
            raise missing()
        r = requests.Response()
        r._content = stock().replace(b"2025-12-19", b"2025-12-18")
        return r

    monkeypatch.setattr(shfe, "datetime", Clock)
    monkeypatch.setattr(shfe, "http_get", get)
    assert shfe.fetch("al")[1].iloc[0]["date"] == DAY - timedelta(days=1)
    assert len(fetched) == 2
    assert not {"shfe", "shfe_stock", "worldbank"}.intersection(macro.DAILY)


def test_new_products_leave_stored_columns_alone_and_sit_beside_their_peers() -> None:
    assert shfe.QUOTE_COLUMNS[-8:] == tuple(f"hc_{k}" for k in shfe.FIELDS)
    old = ("al", "ao", "cu", "zn", "ni", "sn", "rb", "au", "ag")
    assert shfe.QUOTE_COLUMNS[:72] == tuple(f"{c}_{k}" for c in old for k in shfe.FIELDS)
    assert set(commodities.ORDER) == set(shfe.PRODUCTS)
    assert commodities.ORDER.index("hc") == commodities.ORDER.index("rb") + 1
    # The spread rule reads coil like any other product.
    data = quotes()
    for row in data["o_cursor"]:
        row["PRODUCTID"] = "hc_f"
        row["INSTRUMENTID"] = row["INSTRUMENTID"].replace("al", "hc")
    row = shfe.parse_quotes(data, DAY).iloc[0]
    assert (row["hc_contract"], row["hc_near"], row["hc_far"]) == (2602, 2601, 2602)
    assert pd.isna(row["al_close"])


def test_bonded_copper_page_and_its_single_region_layout() -> None:
    assert shfe.url("bc", DAY).endswith("/weeklystock_20251219/ZH/ine/bc.html")
    assert shfe.url("zn", DAY).endswith("/weeklystock_20251219/ZH/shfe/zn.html")
    with pytest.raises(ValueError):
        shfe.url("rb", DAY)

    def table(*rows: tuple) -> bytes:
        body = "".join(
            "<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows
        )
        head = stock().decode().split("<tr><td>总计</td>")[0]
        return (head + body + "</table>").encode()

    product = ("铜(BC)", "单位：吨")
    first = ("上海", "甲库", 60, 40, 50, 44, -10, 4, 20, 21, 1)
    second = ("乙库", 40, 0, 45, 0, 5, 0, 0, 0, 0)
    subtotal = ("合计", 100, 40, 95, 44, -5, 4, 20, 21, 1)
    row = shfe.parse_stock(table(product, first, second, subtotal), DAY).iloc[0]
    assert list(row[1:]) == [95, 44, -5, 4]
    for bad in (
        (product, first, subtotal),  # a warehouse is missing
        (product, first, ("广东", *second), subtotal),  # two regions need 总计
        (product, first, second, subtotal, subtotal),
    ):
        with pytest.raises(ValueError):
            shfe.parse_stock(table(*bad), DAY)


def test_pink_sheet_keeps_missing_months_and_publication_lag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grid = {
        5: {"B": "Gold", "C": "Copper", "D": "Crude oil, Brent", "E": "Aluminum"},
        6: {"A": "2024M11", "B": "20", "E": "100"},
        7: {"A": "2025M09", "B": "21", "E": "101"},
        8: {"A": "2025M10", "B": "22", "E": "..."},
        9: {"A": "2025M11", "B": "23", "E": "110"},
        10: {"A": "2025M12", "B": "99", "E": "999"},
    }
    monkeypatch.setattr(macro, "xlsx_grid", lambda *_: grid)
    frame = macro.parse_worldbank(b"")
    assert set(macro.WORLDBANK_LABELS) == {spec.column for spec in monitor.PINK_SHEET}
    macro.store(tmp_path / "macro", "worldbank", "cmo", "sample", frame, NOW)
    panel = monitor.macro_panel(monitor.PINK_SHEET, NOW, tmp_path)
    row = panel["worldbank/cmo/aluminum"]
    assert row["value"] == 110 and row["yoy"] == pytest.approx(0.1)
    assert "mom" not in row
    assert panel["worldbank/cmo/gold"]["mom"] == pytest.approx(23 / 22 - 1)
    assert "value" not in panel["worldbank/cmo/coal_au"]
    json.dumps(panel, allow_nan=False)


def test_commodity_scenario_inversion_and_loss() -> None:
    params = {
        "market_cap": 800,
        "base_profit": 100,
        "base_price": 5000,
        "profit_per_1000": 25,
        "other_profit_delta": -10,
        "normal_pe": 10,
        "payout": 0.4,
    }
    case = valuation.commodity_case(price=4000, free_cash_flow=13, **params)
    assert case["profit"] == 65 and case["dividend_coverage"] == 0.5
    assert case["dividend_yield"] == pytest.approx(26 / 800)
    implied = case["implied_price"]
    assert implied == 4600
    assert valuation.commodity_case(price=implied, **params)["pe"] == 10
    loss = valuation.commodity_case(price=1000, **params)
    assert loss["pe"] is None and loss["dividend_coverage"] is None
    assert loss["dividend"] == 0
    with pytest.raises(ValueError):
        valuation.commodity_case(price=float("nan"), **params)
