"""Hong Kong fund quotes must not change stock observations or eligibility."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import pandas as pd
import pytest

from finqc.features import macro_position as mp
from finqc.features import macro_position_cnhk as cnhk
from finqc.features import pit
from finqc.ingest import fundamentals
from finqc.research import market_flows

DAYS = pd.bdate_range(end="2026-12-23", periods=260)
NOW = datetime(2026, 12, 24, 6, tzinfo=UTC)


def quotes(iid, symbol, cap, price):
    return pd.DataFrame(
        {
            "instrument_id": iid,
            "source_id": iid,
            "symbol": symbol,
            "session": DAYS,
            "market_cap": float(cap),
            "volume": 10.0,
            "close": price,
            "adj_close": price,
            "tradable": True,
            "price_imprecise": False,
            "adj_imprecise": False,
        }
    )


def store(root, daily, types):
    clean = root / "market/hk/clean"
    clean.mkdir(parents=True, exist_ok=True)
    daily.to_parquet(clean / "daily.parquet", index=False)
    names = pd.DataFrame(types, columns=["instrument_id", "security_type"])
    names["source_id"] = names.instrument_id
    names.to_parquet(clean / "instruments.parquet", index=False)
    outputs = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in clean.glob("*.parquet")
    }
    (clean / "clean.json").write_text(
        json.dumps({"created_at": "2026-12-23T12:00:00+00:00", "outputs": outputs})
    )
    return clean


def pillar(root):
    def constant(asof):
        days = DAYS[DAYS <= asof]
        return mp.Obs(pd.Series(1.0, index=days), pd.Series(days, index=days), "D")

    loaders = cnhk.LOADERS | {"hk_southbound": constant, "cn_circ_mv": constant}
    ctx = mp.Context((), DAYS[-1], root=root, loaders=loaders, start="2026-01-01")
    return pd.DataFrame(
        {f.id: f.compute(ctx).v for f in cnhk.FACTORS if f.pillar == "hk_mkt"}
    )


def test_fund_does_not_set_month_end_rank_or_totals_and_remains_quotable(tmp_path):
    stocks = pd.concat(
        [
            quotes("a", "1000.HK", 5000, range(1, 261)),
            quotes("b", "1001.HK", 4000, 20),
            quotes("c", "1002.HK", 3000, 10),
        ]
    )
    stocks = stocks[stocks.session != "2026-11-30"]  # a fund-only month end
    names = [("a", "Common Stock"), ("b", "REIT"), ("c", "Equity")]
    store(tmp_path, stocks, names)
    before = pit.hk_market_daily(root=tmp_path, top=2)
    factors = pillar(tmp_path)
    assert factors.iloc[-1].notna().sum() == 3
    assert before.iloc[-1].to_dict() == {
        "breadth200": 0.5,
        "market_cap": 12000,
        "turnover": 2900 / 12000,
    }
    fund = quotes("f", "2800.HK", 1000000, 50)
    for i, flag in enumerate(("tradable", "price_imprecise", "adj_imprecise")):
        fund.loc[i, flag] = flag != "tradable"
    store(tmp_path, pd.concat([stocks, fund]), [*names, ("f", "Mutual Fund")])
    after = pit.hk_market_daily(root=tmp_path, top=2)
    pd.testing.assert_frame_equal(before, after, check_exact=True)
    pd.testing.assert_frame_equal(factors, pillar(tmp_path), check_exact=True)
    assert fundamentals.security_ids("hk", tmp_path) == ["a"]
    frame = pit.watch_prices("hk", ["2800.HK"], NOW, root=tmp_path)
    assert frame.session.tolist() == DAYS[3:].tolist()


@pytest.mark.parametrize(
    "extra",
    [
        [],
        [("f", "Mutual Fund"), ("f", "Common Stock")],
        [("f", "Mutual Fund"), (None, "Common Stock")],
        [("f", None)],
        [("f", "")],
    ],
)
def test_unclassified_or_conflicting_ids_make_the_aggregate_unavailable(
    tmp_path, extra
):
    daily = pd.concat(
        [quotes("a", "1000.HK", 1000, 30), quotes("f", "2800.HK", 5000, 50)]
    )
    store(tmp_path, daily, [("a", "Common Stock"), *extra])
    with pytest.raises(FileNotFoundError, match="metadata"):
        pit.hk_market_daily(root=tmp_path)


@pytest.mark.parametrize("name", ["daily.parquet", "instruments.parquet"])
def test_clean_pair_must_match_one_manifest(tmp_path, name):
    clean = store(tmp_path, quotes("a", "1000.HK", 1000, 30), [("a", "Common Stock")])
    path = clean / name
    path.write_bytes(b"wrong clean version")
    with pytest.raises(FileNotFoundError, match="mismatched"):
        pit.hk_market_daily(root=tmp_path)
    path.unlink()
    with pytest.raises(FileNotFoundError, match=name):
        pit.hk_market_daily(root=tmp_path)


def test_clean_replaced_during_aggregation_is_unavailable(tmp_path, monkeypatch):
    clean = store(tmp_path, quotes("a", "1000.HK", 1000, 30), [("a", "Common Stock")])
    original = pit._hk_stock_source

    def replace_after_validation(*args):
        source = original(*args)
        (clean / "clean.json").write_text("{}")
        return source

    monkeypatch.setattr(pit, "_hk_stock_source", replace_after_validation)
    with pytest.raises(FileNotFoundError, match="changed"):
        pit.hk_market_daily(root=tmp_path)


def write_calendar(root, dates):
    folder = root / "market/hk/tushare/hk_tradecal"
    folder.mkdir(parents=True, exist_ok=True)
    rows = pd.DataFrame({"cal_date": dates.strftime("%Y%m%d"), "is_open": 1})
    rows.to_parquet(folder / "calendar.parquet")
    rows.iloc[:2].to_parquet(folder / "earlier.parquet")
    pd.DataFrame({"cal_date": ["20261220"], "is_open": [0]}).to_parquet(
        folder / "closed.parquet"
    )


def test_hk_quotes_use_exact_sessions_and_only_valid_closes_for_the_high(tmp_path):
    write_calendar(tmp_path, DAYS)
    assert pit.sessions("hk", root=tmp_path).tolist() == DAYS.tolist()
    daily = quotes("f", "2800.HK", 0, 100)
    daily["market_cap"] = float("nan")  # no shares or NAV can be inferred
    daily.loc[3, "adj_close"] = 400  # outside the last 252 sessions
    daily.loc[100, "adj_close"] = 200
    names = [("f", "Mutual Fund")]
    store(tmp_path, daily, names)
    packet = market_flows.build(NOW, tmp_path)
    group = packet["groups"]["hsi"]
    quote = group["quote"]
    assert quote["status"] == "ok" and quote["from_high"] == -0.5
    assert quote["week_start"] == str(DAYS[-6].date())
    assert quote["twenty_start"] == str(DAYS[-21].date())
    assert group["sources"] == {"2800.HK": {"status": "quote_only"}}
    assert "5" not in group and "20" not in group
    assert market_flows.covered_benchmarks(packet) == ["benchmark:hsi"]
    text = market_flows.render(packet, compact=True)
    assert "恒生指数（2800.HK） +0.0% / +0.0% / -50.0%" in text
    missing = next(line for line in text.splitlines() if "尚未取得行情" in line)
    assert "2800.HK" not in missing and "3033.HK" in missing and "3110.HK" in missing

    daily.loc[100, "adj_imprecise"] = True
    store(tmp_path, daily, names)
    quote = market_flows.build(NOW, tmp_path)["groups"]["hsi"]["quote"]
    assert quote["status"] == "ok" and quote["from_high"] is None

    daily.loc[daily.index[-10], "tradable"] = False
    store(tmp_path, daily, names)
    quote = market_flows.build(NOW, tmp_path)["groups"]["hsi"]["quote"]
    assert quote["status"] == "gap" and "week" in quote
    assert "twenty" not in quote and "twenty_start" not in quote

    daily.loc[daily.index[-3], "price_imprecise"] = True
    store(tmp_path, daily, names)
    quote = market_flows.build(NOW, tmp_path)["groups"]["hsi"]["quote"]
    assert "week" not in quote and "week_start" not in quote


def test_missing_calendar_or_non_session_never_accepts_unchecked_hk_windows(tmp_path):
    q = {
        "day": str(DAYS[-1].date()),
        "week_start": str(DAYS[-6].date()),
        "twenty_start": str(DAYS[-21].date()),
        "week": 0.01,
        "twenty": 0.02,
    }
    for dates in (None, DAYS[:-1], DAYS[:-1].append(pd.DatetimeIndex(["2026-12-24"]))):
        if dates is not None:
            write_calendar(tmp_path, dates)
        packet = market_flows.build(NOW, tmp_path, prices={"2800.HK": q})
        quote = packet["groups"]["hsi"]["quote"]
        assert quote["status"] == "calendar"
        assert not ({"week", "twenty", "from_high"} & quote.keys())
        assert "恒生指数（2800.HK） — / 缺交易日历" in market_flows.render(packet)
        assert not market_flows.covered_benchmarks(packet)


def test_hk_fund_issues_follow_update_completion_and_clear_without_reusing_a_quote(
    tmp_path,
):
    path = tmp_path / "market/hk/updates.jsonl"
    path.parent.mkdir(parents=True)
    entries = [
        {
            "finished_at": "2026-12-24T05:00:00+00:00",
            "hk_funds": {
                "2800.HK": {"status": "permission"},
                "3033.HK": {"status": "empty"},
                "3110.HK": {"status": "unmatched"},
            },
        },
        {"finished_at": "2026-12-24T07:00:00+00:00", "hk_funds": {}},
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in entries))
    prices = {"2800.HK": {"day": "2026-12-23", "week": 0.1}}
    assert pit.hk_fund_errors(NOW.replace(hour=4), root=tmp_path) == {}
    packet = market_flows.build(NOW, tmp_path, prices=prices)
    quote = packet["groups"]["hsi"]["quote"]
    assert quote["refresh_failed"] and "day" not in quote and "week" not in quote
    for compact in (False, True):
        lines = market_flows.render(packet, compact=compact).splitlines()
        for code, message in [
            ("2800.HK", "凭据或权限错误"),
            ("3033.HK", "返回空表"),
            ("3110.HK", "未唯一匹配"),
        ]:
            assert any(code in row and message in row for row in lines)
    assert pit.hk_fund_errors(NOW.replace(hour=7), root=tmp_path) == {}
