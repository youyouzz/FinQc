"""Only public, unambiguous HKD fund lines are eligible for new EOD requests."""

import json
from unittest.mock import Mock

import pyarrow as pa

from finqc.features import instruments, pit
from finqc.ingest import hk


def line(sid, symbol, kind="Mutual Fund", currency="HKD", mic="XHKG"):
    return {
        "id": sid,
        "symbol": symbol,
        "security_type": kind,
        "mic": mic,
        "currency": currency,
    }


def test_funds_require_explicit_opt_in_and_the_public_hkd_counter(monkeypatch):
    expected = {s for s in instruments.fund_symbols() if s.endswith(".HK")}
    assert expected == {"2800.HK", "3033.HK", "3110.HK"}
    assert hk._fund_symbols() == expected
    stocks = [
        line("S", "1000.HK", "Common Stock"),
        line("R", "1001.HK", "REIT"),
        line("E", "1002.HK", "Equity"),
    ]
    funds = [line(s[:4], s) for s in sorted(expected)]
    others = [
        line("C", "2800.HK", currency="CNY"),
        line("D", "3033.HK", currency="USD"),
        line("X", "3110.HK", mic="XNYS"),
        line("U", "3110.HK", "Unit"),
        line("F", "3053.HK"),
    ]
    source = Mock()
    source.query.return_value = pa.Table.from_pylist(stocks + funds + others)
    monkeypatch.delenv("FINQC_HK_FUNDS", raising=False)
    assert [r["id"] for r in hk.universe(source)] == ["E", "R", "S"]
    monkeypatch.setenv("FINQC_HK_FUNDS", "1")
    assert hk.universe(source) == sorted(stocks + funds, key=lambda r: r["id"])
    assert source.query.call_args.kwargs["params"]["filters"] == [
        {"field": "mic", "operator": "eq", "value": "XHKG"}
    ]


def test_registry_controls_new_ids_and_reused_tickers_are_skipped(
    tmp_path, monkeypatch, capsys
):
    folder = tmp_path / "features"
    folder.mkdir()
    (folder / "instruments.toml").write_text(
        '[funds]\nexample = {symbols=["2000.HK", "2001.HK", "2002.HK", "TEST.US"]}\n'
    )
    monkeypatch.setattr(hk.resources, "files", lambda package: tmp_path)
    monkeypatch.setenv("FINQC_HK_FUNDS", "1")
    source = Mock()
    source.query.return_value = pa.Table.from_pylist(
        [
            line("A", "2000.HK"),
            line("B", "2001.HK"),
            line("C", "2001.HK"),
            line("D", "2002.HK"),
            line("E", "2002.HK", "Common Stock"),
            line("F", "2800.HK"),
            line("G", "TEST.US"),
        ]
    )
    assert [r["id"] for r in hk.universe(source)] == ["A", "E"]
    messages = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert messages == [
        {"step": "hk_fund_unmatched", "symbol": symbol}
        for symbol in ("2001.HK", "2002.HK")
    ]


def test_market_aggregate_keeps_the_downloaders_stock_types():
    assert pit._HK_STOCK_TYPES == hk.SECURITY_TYPES
