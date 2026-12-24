"""Parsers of `finqc.ingest.flow_sources` on short extracts, and its contract with `macro`."""

from __future__ import annotations

import subprocess
import sys
from datetime import date

import pandas as pd
import pytest

from finqc.ingest import flow_sources as flow
from finqc.ingest import macro


def test_sources_register_into_macro(monkeypatch: pytest.MonkeyPatch) -> None:
    base = {k: v for k, v in macro.SOURCES.items() if k not in flow.SOURCES}
    monkeypatch.setattr(macro, "SOURCES", base)
    macro._register("flow_sources", "flow and position")
    for name, source in flow.SOURCES.items():
        assert macro.SOURCES[name] == macro.Source(*source)
        assert len(set(source.columns)) == len(source.columns)
    assert set(flow.FRED_SERIES) <= set(macro.SOURCES["fred"].series)
    assert not set(flow.SOURCES) & set(macro.DAILY)


def test_import_does_not_load_macro() -> None:
    """`python -m finqc.ingest.macro` registers this module while `macro` is still loading."""
    code = (
        "import sys, finqc.ingest.flow_sources; "
        "sys.exit('finqc.ingest.macro' in sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def _cot(day: str, long: str = "129294") -> dict[str, str]:
    return {
        "report_date_as_yyyy_mm_dd": f"{day}T00:00:00.000",
        "open_interest_all": "370718",
        "m_money_positions_long_all": long,
        "m_money_positions_short_all": "23643",
    }


def test_parse_cot_keeps_semiweekly_rows() -> None:
    rows = [_cot("2026-12-08"), _cot("2026-12-14"), _cot("2026-12-16"), _cot("2026-12-21")]
    frame = macro.validate(
        flow.parse_cot(rows, flow.DISAGG_FIELDS), flow.SOURCES["cftc_disagg"].columns
    )
    assert list(frame["date"]) == [
        date(2026, 12, 8), date(2026, 12, 14), date(2026, 12, 16), date(2026, 12, 21)
    ]
    assert frame.iloc[-1][["oi", "mm_long", "mm_short"]].tolist() == [370718, 129294, 23643]


def test_parse_cot_rejects_missing_fields_and_repeated_days() -> None:
    with pytest.raises(KeyError):
        flow.parse_cot([_cot("2026-12-21")], flow.TFF_FIELDS)
    with pytest.raises(ValueError, match="repeated"):
        flow.parse_cot([_cot("2026-12-21"), _cot("2026-12-21", "1")], flow.DISAGG_FIELDS)
    with pytest.raises(ValueError, match="no observations"):
        flow.parse_cot([], flow.DISAGG_FIELDS)


def test_fetch_cot_asks_for_one_contract_and_refuses_truncation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    class Response:
        def json(self) -> list[dict[str, str]]:
            return [_cot("2026-12-16"), _cot("2026-12-21")]

    def http_get(url: str, params: dict[str, object], browser: bool) -> Response:
        seen.update(params, url=url)
        return Response()

    monkeypatch.setattr(macro, "http_get", http_get)
    url, frame = flow.SOURCES["cftc_disagg"].fetch("gold")
    assert "72hh-3qpy" in url and len(frame) == 2
    assert seen["$where"] == "cftc_contract_market_code='088691'"
    monkeypatch.setattr(flow, "CFTC_LIMIT", 2)
    with pytest.raises(ValueError, match="truncated"):
        flow.SOURCES["cftc_disagg"].fetch("gold")


TIC_BILLS = (
    "Table 3: U.S. Treasury Securities Held by Foreign Residents 1/\t\t\t\t\n"
    "Millions of dollars\t\t\t\t\n"
    "Country\tCountry Code\tDate\tHoldings\tNet U.S. Sales\n"
    "country\tcountry_code\tdate\tfor_st_treas_pos\tfor_st_treas_net\n"
    "Japan\t42609\t2026-10\t1\t2\n"
    "Grand Total\t99996\t2026-10\t1430268\t9448\n"
    "Grand Total\t99996\t2020-01\t600000\tn.a.\n"
    "Of Which: Foreign Official\t99990\t2026-10\t277748\t-10767\n"
    "Of Which: Foreign Official\t99990\t2020-01\tn.a.\tn.a.\n"
    "\t\t\t\t\n"
    "Notes:\t\t\t\t\n"
    "for_st_treas_net: current minus prior month\t\t\t\t\n"
)


def test_parse_tic_selects_holders_and_keeps_gaps() -> None:
    frame = macro.validate(
        flow.parse_tic(TIC_BILLS, flow.TIC_BILLS), flow.SOURCES["tic_bills"].columns
    )
    assert list(frame["date"]) == [date(2020, 1, 1), date(2026, 10, 1)]
    assert frame.iloc[-1].tolist()[1:] == [9448, -10767, 1430268, 277748]
    assert pd.isna(frame["total_net"].iloc[0]) and frame["total_pos"].iloc[0] == 600000


def test_parse_tic_fails_loudly_on_a_changed_file() -> None:
    with pytest.raises(ValueError, match="header"):
        flow.parse_tic("<html>moved</html>", flow.TIC_BILLS)
    with pytest.raises(ValueError, match="99990"):
        flow.parse_tic(TIC_BILLS.replace("99990", "99000"), flow.TIC_BILLS)
    with pytest.raises(ValueError):
        flow.parse_tic(TIC_BILLS.replace("9448", "9,448 r"), flow.TIC_BILLS)


def test_parse_ofr_aligns_months_and_leaves_missing_repo_empty() -> None:
    values = {"total": 8.6e12, "treasury": 3.7e12, "repo": 2.8e12, "repo_fed": 1.1e7}
    payload = {
        flow.OFR_MNEMONICS[name]: {
            "timeseries": {
                "aggregation": ([] if name == "repo_fed" else [["2026-10-31", value]])
                + [["2026-11-30", value]]
            }
        }
        for name, value in values.items()
    }
    frame = macro.validate(flow.parse_ofr(payload), flow.SOURCES["ofr_mmf"].columns)
    assert list(frame["date"]) == [date(2026, 10, 1), date(2026, 11, 1)]
    assert pd.isna(frame["repo_fed"].iloc[0]) and frame["total"].iloc[-1] == 8.6e12


def test_parse_boe_gold_reads_both_date_columns_in_tonnes() -> None:
    grid = {
        6: {"B": "Date", "C": "Holdings (‘000s)", "D": "% change"},
        7: {"A": "."},
        8: {"B": "40574", "C": "178344", "D": "-"},
        198: {"A": "46356", "C": "186495", "D": "-0.0036"},
    }
    frame = macro.validate(flow.parse_boe_gold(grid), ("tonnes",))
    assert list(frame["date"]) == [date(2011, 1, 1), date(2026, 11, 1)]
    assert frame["tonnes"].iloc[-1] == pytest.approx(5800.64, abs=0.01)
    with pytest.raises(ValueError, match="thousand ounces"):
        flow.parse_boe_gold({8: {"B": "40574", "C": "178344"}})
