"""Hong Kong fund quotes must not change stock observations or eligibility."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import pandas as pd
import pytest

from finqc.features import pit
from finqc.ingest import fundamentals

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
