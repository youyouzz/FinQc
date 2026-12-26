"""Public cash reference rates and Hong Kong CPI. No live requests."""

from datetime import date
from unittest.mock import Mock

import pytest

from finqc.ingest import macro
from finqc.ingest import macro_cnhk as sources


def test_hong_kong_cpi_selects_the_published_monthly_composite_change(monkeypatch):
    row = {
        "freq": "M",
        "period": "202611",
        "sv": "CC_CM_1920",
        "svDesc": "Year-on-year % change",
        "figure": 2.2,
    }
    payload = {
        "header": {"status": {"code": 0}},
        "dataSet": [
            row,
            dict(row, freq="A", figure=99),
            dict(row, svDesc="Index", figure=123),
            dict(row, sv="A_CM_1920", figure=98),
            dict(row, period="202610", figure=-0.1),
            dict(row, period="202609", figure="", sd_value="N.A."),
        ],
    }
    monkeypatch.setattr(
        sources, "_request", Mock(return_value=Mock(json=lambda: payload))
    )
    url, frame = macro.SOURCES["censtatd"].fetch("composite_cpi_yoy")
    assert "id=510-60001" in url
    assert frame.date.tolist() == [date(2026, 10, 1), date(2026, 11, 1)]
    assert frame.value.tolist() == [-0.1, 2.2]
    for rows in ([], [dict(row, sv="CC_NEW")], [row, row]):
        with pytest.raises(macro.MacroError, match="Composite CPI"):
            sources.parse_hk_cpi(dict(payload, dataSet=rows))
    payload["header"]["status"]["code"] = 1
    with pytest.raises(macro.MacroError, match="failed"):
        sources.parse_hk_cpi(payload)


@pytest.fixture
def hkma(monkeypatch):
    def get(url):
        if "composite-ir" in url:
            records = [{"end_of_month": "2026-11", "interest_rate": 1.65}]
        elif "hkd-ir-periodaverage" in url:
            records = [{"end_of_month": "2026-11", "dr_1m": 0.07, "dr_3m": 0.08}]
        else:
            records = [{"end_of_day": "2026-11-27", "efb_364d": 3.34, "efb_91d": 2.95}]
        return Mock(
            json=lambda: {"header": {"success": True}, "result": {"records": records}}
        )

    sources._hkma_bulletin.cache_clear()
    request = Mock(side_effect=get)
    monkeypatch.setattr(sources, "_request", request)
    yield request
    sources._hkma_bulletin.cache_clear()


def test_hkma_monthly_tables_share_deposit_request_and_keep_bill_date(hkma):
    fetch = macro.SOURCES["hkma"].fetch
    url, rate = fetch("composite_rate")
    assert "segment=new" in url and rate.value.tolist() == [1.65]
    assert rate.date.tolist() == [date(2026, 11, 1)]
    assert fetch("deposit_1m")[1].value.tolist() == [0.07]
    assert fetch("deposit_3m")[1].value.tolist() == [0.08]
    _, bill = fetch("efb_364d")
    assert bill.date.tolist() == [date(2026, 11, 27)] and bill.value.tolist() == [3.34]
    assert hkma.call_count == 3


def test_hkma_rejects_error_and_old_segment(hkma):
    hkma.side_effect = None
    hkma.return_value.json.return_value = {
        "header": {"success": False, "err_msg": "bad"}
    }
    with pytest.raises(macro.MacroError, match="bad"):
        sources.fetch_hkma("composite_rate")
    hkma.return_value.json.return_value = {
        "header": {"success": True},
        "result": {"records": [{"end_of_month": "2019-05", "interest_rate": 1.2}]},
    }
    with pytest.raises(macro.MacroError, match="old HKMA"):
        sources.fetch_hkma("composite_rate")


def test_treasury_only_uses_investment_rates_of_completed_52_week_auctions(monkeypatch):
    row = {
        "security_desc": "52-Week Bill",
        "comp_auction_close_date": "2026-12-22",
        "record_date": "2026-12-24",
        "investment_rate": "4.741",
        "high_rate": "4.515",
        "pdf_filenm_comp_results": "result.pdf",
    }
    data = [
        row,
        dict(row, comp_auction_close_date="2027-01-19", pdf_filenm_comp_results="null"),
        dict(row, security_desc="13-Week Bill", investment_rate="1.2"),
        dict(row, comp_auction_close_date="2026-11-24", investment_rate="null"),
    ]
    monkeypatch.setattr(
        sources, "_request", Mock(return_value=Mock(json=lambda: {"data": data}))
    )
    url, frame = macro.SOURCES["fiscaldata"].fetch("bill_52w")
    assert "auctions_v2" in url
    assert frame.date.tolist() == [date(2026, 12, 22)]
    assert frame.value.tolist() == [4.741]
