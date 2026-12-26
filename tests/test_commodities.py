"""Public commodity feeds, as-of observations and producer scenarios. Synthetic data only."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
import requests

from finqc.ai.briefs import long_term
from finqc.features import commodities, monitor, pit
from finqc.ingest import macro, macro_common, shfe
from finqc.research import valuation

DAY = date(2025, 12, 19)
NOW = datetime(2025, 12, 20, 2, tzinfo=UTC)


class Clock(datetime):
    at = NOW

    @classmethod
    def now(cls, tz=None):
        return cls.at.astimezone(tz)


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
            "</tr><tr><td>铝</td><td>单位：吨</td></tr><tr><td>总计</td>",
            "".join(f"<td>{n}</td>" for n in (100, 40, 95, 44, -5, 4, 20, 21, 1)),
            "</tr></table><table><tr><td>厂库</td></tr><tr><td>总计</td><td>999</td></tr></table>",
        )
    )


def week(day: date, total: int, change: int) -> pd.DataFrame:
    return pd.DataFrame([(day, total, 0, change, 0)], columns=["date", *shfe.STOCK_COLUMNS])


def page(day: date, total: int, change: int = 0) -> bytes:
    cells = (total - change, 0, total, 0, change, 0, 9, 9, 0)
    old = "".join(f"<td>{n}</td>" for n in (100, 40, 95, 44, -5, 4, 20, 21, 1))
    new = "".join(f"<td>{n}</td>" for n in cells)
    text = stock().decode().replace(old, new).replace("铝", "锡")
    return text.replace(DAY.isoformat(), day.isoformat()).encode()


def answer(status: int, body: bytes | None = b"") -> requests.Response:
    r = requests.Response()
    r.status_code, r._content = status, body
    return r


def site(monkeypatch: pytest.MonkeyPatch, respond: Callable) -> dict[date, tuple]:
    """Stand in for the exchange below the retry logic. Returns the waits before each day's
    requests, filled in as they are made."""
    waited: list[float] = []
    asked: dict[date, tuple] = {}

    def request(_method: str, url: str, **_: object) -> requests.Response:
        day = datetime.strptime(url.split("weeklystock_")[1][:8], "%Y%m%d").date()
        asked[day] = asked.get(day, ()) + tuple(waited)
        waited.clear()
        return respond(day)

    monkeypatch.setattr(shfe, "datetime", Clock)
    monkeypatch.setattr(macro_common.requests, "request", request)
    monkeypatch.setattr(macro_common.time, "sleep", waited.append)
    return asked


def test_shfe_asof_contract_and_separate_inventory(tmp_path: Path) -> None:
    root = tmp_path / "macro"
    prices = shfe.parse_quotes(quotes(), DAY)
    macro.store(root, "shfe", "weekly", "sample", prices, NOW)
    macro.store(root, "shfe_stock", "al", "sample", shfe.parse_stock(stock(), DAY, "al"), NOW)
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
    assert "|44|+4|历史不足 4 周|" in table and "不等于全国保税库存" in table
    lines = "\n".join(commodities.readings(public["commodities"], public["macro"]))
    assert "沪铝 al2602 收盘 1,015.00 元/吨，-0.7%，al2601 减 al2602 结算价 +30.00" in lines
    assert "沪铝（2025-12-19）库存 95，周 -5；其中仓单 44，周 +4" in lines
    assert "仓单 44，周 +4；库存历史不足 4 周\n" in lines
    assert "沪铜" not in lines and "过期" not in lines
    stale = commodities.readings(later, public["macro"])
    assert sum("过期" in line for line in stale) == 2


def test_bad_dates_stock_totals_and_missing_legs() -> None:
    with pytest.raises(ValueError):
        shfe.parse_stock(stock(), DAY - timedelta(days=1), "al")
    with pytest.raises(ValueError):
        shfe.parse_stock(stock().replace(b"-5", b"-4"), DAY, "al")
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
            raise requests.HTTPError(response=answer(404))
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
        head = stock().decode().split("<tr><td>铝</td>")[0]
        return (head + body + "</table>").encode()

    product = ("铜(BC)", "单位：吨")
    first = ("上海", "甲库", 60, 40, 50, 44, -10, 4, 20, 21, 1)
    second = ("乙库", 40, 0, 45, 0, 5, 0, 0, 0, 0)
    subtotal = ("合计", 100, 40, 95, 44, -5, 4, 20, 21, 1)
    row = shfe.parse_stock(table(product, first, second, subtotal), DAY, "bc").iloc[0]
    assert list(row[1:]) == [95, 44, -5, 4]
    for bad in (
        (product, first, subtotal),  # a warehouse is missing
        (product, first, ("广东", *second), subtotal),  # two regions need 总计
        (product, first, second, subtotal, subtotal),
        (("铜", "单位：吨"), first, second, subtotal),  # copper is not bonded copper
    ):
        with pytest.raises(ValueError):
            shfe.parse_stock(table(*bad), DAY, "bc")


def test_stock_changes_come_from_every_stored_week(tmp_path: Path) -> None:
    root = tmp_path / "macro"

    def add(source: str, frame: pd.DataFrame, seconds: int) -> None:
        when = NOW + timedelta(seconds=seconds)
        columns = shfe.STOCK_COLUMNS
        macro.store(root, source, "sn", "sample", frame, when, columns=columns)

    def read(seconds: int) -> dict:
        panel = commodities.weekly(NOW + timedelta(seconds=seconds), tmp_path)
        return panel["stocks"]["sn"]

    def line(row: dict) -> str:
        spot = {"report": {}, "prices": {}}
        panel = {"report": {}, "quotes": {}, "stocks": {"sn": row}, "tenday": spot}
        return next(x for x in commodities.readings(panel, {}) if x.startswith("- 沪锡"))

    add("shfe_stock", week(DAY, 1000, -100), 0)
    row = read(0)
    assert row["history_weeks"] == 1 and "stock_4w" not in row
    assert line(row).endswith("库存历史不足 4 周")
    # Weeks fetched later never become the current report, and earlier times do not see them.
    twelve, three = DAY - timedelta(weeks=12), DAY - timedelta(weeks=3)
    past = pd.concat([week(twelve, 5200, 1200), week(three, 1500, -500)])
    add(shfe.STOCK_HISTORY, past, 10)
    assert read(9) == row
    row = read(10)
    assert (row["day"], row["stock"], row["stock_change"]) == ("2025-12-19", 1000, -100)
    assert row["vintage"] == "20251220T020000Z.parquet"
    # Weeks 4 and 13 have no report here. The next one prints their level: 2,000 and 4,000.
    assert row["history_weeks"] == 13
    assert row["stock_4w"] == -1000 and row["stock_13w"] == -3000
    assert line(row).endswith("库存近 4 周 -1,000（-50.0%），近 13 周 -3,000（-75.0%）")
    json.dumps(row, allow_nan=False)
    # Backfilled weeks do not make a new product an old one.
    assert row["weeks_stored"] == 1
    # A corrected week replaces the earlier print of the same date.
    add("shfe_stock", week(DAY, 900, -200), 20)
    assert read(20)["stock_4w"] == -1100 and read(10)["stock_4w"] == -1000
    # Two missing weeks in a row are not bridged, and are told apart from a short history.
    add("shfe_stock", week(DAY + timedelta(weeks=2), 800, 0), 14 * 86400)
    row = read(14 * 86400)
    assert "stock_4w" not in row and row["history_weeks"] == 15
    assert "缺 4 周前的周报" in line(row) and "缺 13 周前的周报" in line(row)
    assert row["weeks_stored"] == 2
    # A damaged past file costs its own week only.
    (root / "shfe_stock/sn/20251220T020020Z.parquet").write_bytes(b"broken")
    row = read(14 * 86400)
    assert row["stock"] == 800 and row["stock_change"] == 0
    with pytest.raises(FileNotFoundError):
        pit.released_history("shfe_stock", "zn", pit.Release("W", 0), NOW, root=tmp_path)


def test_a_page_of_another_product_or_unit_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    body = stock()
    monkeypatch.setattr(shfe, "http_get", lambda _: answer(200, body))
    found = shfe._week("al", DAY)
    assert found and found[1].iloc[0]["stock"] == 95
    # Every page has the same layout, so copper would pass for bonded copper.
    for code in set(shfe.STOCKS) - {"al"}:
        with pytest.raises(ValueError, match="铝"):
            shfe._week(code, DAY)
    label = "<td>铝</td><td>单位：吨</td>"
    for wrong in ("<td>铝</td><td>单位：千克</td>", "<td>铝</td>", label + label, "<td>铅</td>"):
        body = stock().decode().replace(label, wrong).encode()
        with pytest.raises(ValueError):
            shfe._week("al", DAY)


def test_backfilled_weeks_never_become_the_current_report(tmp_path: Path) -> None:
    root = tmp_path / "macro"

    def add(source: str, seconds: int, *frames: pd.DataFrame) -> None:
        when = NOW + timedelta(seconds=seconds)
        columns = shfe.STOCK_COLUMNS
        macro.store(root, source, "zn", "sample", pd.concat(frames), when, columns=columns)

    def read(seconds: int) -> dict:
        panel = commodities.weekly(NOW + timedelta(seconds=seconds), tmp_path)
        gap = commodities.coverage(panel, {})["gaps"].get("stock/zn")
        return panel["stocks"]["zn"] | {"gap": gap}

    past, last = week(DAY - timedelta(weeks=1), 900, 0), week(DAY, 700, -200)
    # Without a report of the weekly job there is no current one.
    add(shfe.STOCK_HISTORY, 0, last)
    assert read(0) == {"name": "沪锌", "gap": "缺失"}
    # The job stopped a fortnight ago. A newer backfilled week does not hide that.
    add("shfe_stock", 1, week(DAY - timedelta(weeks=2), 900, -100))
    row = read(1)
    assert row["day"] == "2025-12-05" and row["stale"] and row["gap"] == "过期 2025-12-05"
    assert row["stock"] == 900 and row["history_weeks"] == 1
    # A correction stored by the job outlives a later backfill that copies the older print.
    add("shfe_stock", 2, week(DAY - timedelta(weeks=1), 800, -100))
    later = 21 * 86400
    add("shfe_stock", later, week(DAY + timedelta(weeks=3), 1000, 0))
    assert read(later)["stock_4w"] == 200
    add(shfe.STOCK_HISTORY, later + 1, past, last)
    assert read(later + 1)["stock_4w"] == 200


def test_incomplete_history_leaves_a_change_out(tmp_path: Path) -> None:
    folder = tmp_path / "macro/shfe_stock/sn"
    folder.mkdir(parents=True)

    def write(n: int, frame: pd.DataFrame) -> None:
        # Not `macro.store`: these are files it refuses or never saw.
        macro_common.write_vintage(folder / f"20251220T02000{n}Z.parquet", frame)

    def read(n: int) -> dict:
        panel = commodities.weekly(NOW + timedelta(seconds=n), tmp_path)
        json.dumps(panel, allow_nan=False)
        return panel["stocks"]["sn"]

    base, after = DAY - timedelta(weeks=4), DAY - timedelta(weeks=3)
    write(0, week(after, 75, 0).assign(stock_change=float("nan")))
    write(1, week(DAY, 100, 0))
    row = read(1)
    assert "stock_4w" not in row and row["history_weeks"] == 3
    assert commodities.spans(row) == "历史不足 4 周"
    # The week after prints a valid level, which an empty row of the week itself does not hide.
    write(2, week(after, 75, 15))
    write(3, week(base, 0, 0).assign(stock=float("nan")))
    write(4, week(DAY, 100, 0))
    assert read(4)["stock_4w"] == 40
    # A file without a column keeps what it has.
    write(5, week(DAY, 100, 0).drop(columns="stock_change"))
    row = read(5)
    assert row["stock"] == 100 and row["stock_4w"] == 40 and "stock_change" not in row
    panel = commodities.weekly(NOW + timedelta(seconds=5), tmp_path)
    assert commodities.coverage(panel, {})["gaps"]["stock/sn"] == "缺少 stock_change"
    assert any("库存 100，周 —" in x for x in commodities.readings(panel, {}))
    write(6, week(DAY, 100, 0).assign(stock=float("nan")))
    assert "stock" not in read(6) and "history_weeks" not in read(6)


def test_first_weeks_of_a_product_are_marked(tmp_path: Path) -> None:
    root = tmp_path / "macro"
    first = shfe.parse_quotes(quotes(), DAY)
    macro.store(root, "shfe", "weekly", "sample", first, NOW)
    # The same week fetched again, for instance with a new column, is still one week.
    macro.store(root, "shfe", "weekly", "sample", first.assign(al_close=1), NOW + timedelta(1))
    later = first.assign(date=DAY + timedelta(weeks=1), hc_close=3000.0, hc_contract=2605.0)
    macro.store(root, "shfe", "weekly", "sample", later, NOW + timedelta(weeks=1))
    rows = commodities.weekly(NOW + timedelta(1), tmp_path)["quotes"]
    assert rows["al"]["weeks_stored"] == 1 and "weeks_stored" not in rows["hc"]
    rows = commodities.weekly(NOW + timedelta(weeks=1), tmp_path)["quotes"]
    assert rows["al"]["weeks_stored"] == 2 and rows["hc"]["weeks_stored"] == 1


def test_backfill_asks_only_for_missing_weeks_and_keeps_weekly_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "macro"
    for n, frame in enumerate((week(DAY - timedelta(weeks=1), 95, 0), week(DAY, 90, -5))):
        when = NOW + timedelta(seconds=n)
        macro.store(root, "shfe_stock", "sn", "sample", frame, when)
    kept = {p: p.read_bytes() for p in (root / "shfe_stock").rglob("*.parquet")}
    short = DAY - timedelta(weeks=3, days=2)  # a holiday week that ends on Wednesday
    pages = {
        DAY - timedelta(weeks=2): page(DAY - timedelta(weeks=2), 95),
        short: page(short, 80, 7),
        DAY - timedelta(weeks=5): page(DAY - timedelta(weeks=5), 73),
    }
    pauses = site(monkeypatch, lambda day: answer(200, pages[day]) if day in pages else answer(404))
    monkeypatch.setattr(Clock, "at", NOW + timedelta(milliseconds=1900))
    (result,) = shfe.backfill(root, ("sn",), 12)
    assert DAY not in pauses and DAY - timedelta(weeks=1) not in pauses
    assert set(pauses.values()) == {(shfe.PAUSE,)}
    # Week 4 has no page. Weeks 6 and 7 have none either, so nothing older is requested.
    assert result["added"] == 3 and result["rows"] == 3 and not result["failed"]
    assert result["no_report"] == [
        (DAY - timedelta(weeks=n)).isoformat() for n in (4, 6, 7)
    ]
    assert min(pauses) == DAY - timedelta(weeks=7, days=4)
    assert all(p.read_bytes() == b for p, b in kept.items())
    assert len(list((root / "shfe_stock").rglob("*.parquet"))) == len(kept)
    # Obtained at 1.9 seconds, so not visible at 1.1 and stored under second 2.
    row = commodities.weekly(NOW + timedelta(milliseconds=1100), tmp_path)["stocks"]["sn"]
    assert row["history_weeks"] == 2
    row = commodities.weekly(NOW + timedelta(seconds=2), tmp_path)["stocks"]["sn"]
    assert (row["stock"], row["stock_4w"]) == (90, 17) and "stock_13w" not in row

    # A second run adds to the same series. A refused request ends the run and keeps the rest.
    fourth, refused = DAY - timedelta(weeks=4), DAY - timedelta(weeks=6)
    pages[fourth] = page(fourth, 73)
    monkeypatch.setattr(Clock, "at", NOW + timedelta(minutes=1))
    pauses = site(monkeypatch, lambda day: answer(403 if day == refused else 200, pages.get(day)))
    results = shfe.backfill(root, ("sn", "zn"), 12)
    assert len(results) == 1 and results[0]["added"] == 1 and results[0]["rows"] == 4
    assert list(results[0]["failed"]) == [refused.isoformat()]
    assert list(pauses) == [fourth, refused]


def test_backfill_never_asks_faster_than_its_pause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def timeout(_: date) -> requests.Response:
        raise requests.Timeout("slow")

    friday = DAY - timedelta(weeks=1)
    for respond, waits in (
        (lambda _: answer(429), (5,)),  # a rate limit is not tried again
        (lambda _: answer(503), (5, 5, 10)),
        (timeout, (5, 5, 10)),
    ):
        pauses = site(monkeypatch, respond)
        results = shfe.backfill(tmp_path / "macro", ("sn", "zn"), 3)
        assert [list(r["failed"]) for r in results] == [[friday.isoformat()]]
        assert pauses == {friday: waits}


def test_backfill_names_damaged_files_and_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "macro"
    past = DAY - timedelta(weeks=1)
    macro.store(root, "shfe_stock", "sn", "sample", week(DAY, 90, -5), NOW)
    weekly = root / "shfe_stock/sn/20251213T020000Z.parquet"
    weekly.write_bytes(b"broken")
    history = root / shfe.STOCK_HISTORY / "zn" / weekly.name
    history.parent.mkdir(parents=True)
    history.write_bytes(b"broken")
    site(monkeypatch, lambda day: answer(200, page(day, 95)))
    tin, zinc, nickel = shfe.backfill(root, ("sn", "zn", "ni"), 1)
    # The week of a damaged weekly file is fetched again. The file stays as it is.
    assert list(tin["failed"]) == [f"shfe_stock/sn/{weekly.name}"] and tin["added"] == 1
    assert tin["last"] == past.isoformat() and weekly.read_bytes() == b"broken"
    # A damaged backfill is not replaced by a shorter one.
    assert list(zinc["failed"]) == [f"shfe_stock_history/zn/{history.name}"]
    assert zinc["added"] == 0 and list(history.parent.glob("*.parquet")) == [history]
    # This page is tin, so nickel gets nothing.
    assert nickel["added"] == 0 and "锡" in nickel["failed"][past.isoformat()]
    monkeypatch.setattr(shfe, "backfill", lambda *_: [tin])
    assert shfe.main(["--weeks", "1", "--series", "sn", "--root", str(root)]) == 1


def test_pink_sheet_keeps_missing_months_and_publication_lag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grid = {
        5: {"B": "Gold", "C": "Copper", "D": "Crude oil, Brent", "E": "Aluminum"},
        6: {"A": "2024M11", "B": "20", "E": "100"},
        7: {"A": "2025M09", "B": "21", "E": "101"},
        8: {"A": "2025M10", "B": "22", "E": "..."},
        9: {"A": "2025M11", "B": "23", "C": "9000", "D": "70", "E": "110"},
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
