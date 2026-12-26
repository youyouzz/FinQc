"""Point-in-time macro watch. All observations live in disposable roots."""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest

from finqc.ai.briefs import long_term
from finqc.features import macro_inputs as mi
from finqc.features import macro_watch as watch
from finqc.features import monitor, subjects
from finqc.ingest.china import FEEDS, storage
from finqc.research import macro_watch as review

NOW = datetime.fromisoformat("2026-12-24T15:00:00+08:00")
EARLIER = NOW - timedelta(hours=1)
VAT = "cn:mof_fiscal.vat"


def market(root, raw, dates, values, when=EARLIER, **columns):
    folder = root / "macro" / raw.source / raw.series
    folder.mkdir(parents=True, exist_ok=True)
    file = when.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ.parquet")
    pd.DataFrame({"date": dates, raw.column: values, **columns}).to_parquet(
        folder / file, index=False
    )


def bulletin(root, feed, records, when=EARLIER):
    rows = {
        period: {
            "period": period,
            "feed": feed,
            "url": "https://www.mof.gov.cn/example",
            "published": when.date().isoformat(),
            "seen": when.isoformat(),
            "id": i,
            "values": values,
        }
        for i, (period, values) in enumerate(records.items(), start=1)
    }
    storage.write_vintage(root, feed, FEEDS[feed], rows, when)


def test_cross_quotes_calendar_cutoffs_and_pit(tmp_path):
    dates = ["2026-09-18", "2026-11-17", "2026-12-09", "2026-12-17", "2026-12-18"]
    market(tmp_path, mi.USDCNY, dates, [5, 5, 5, 6, 999])
    market(tmp_path, mi.EURUSD, dates, [1, 1, 1, 1.2, 999])
    market(tmp_path, mi.USDJPY, dates, [125, 125, 125, 150, 999])
    market(tmp_path, mi.GBPUSD, dates[:-2] + ["2026-12-16"], [1, 1, 1, 2])
    market(tmp_path, mi.USDCNY, dates, [100] * 5, NOW + timedelta(seconds=1))
    rows = watch.panel(NOW, tmp_path)["rows"]
    assert rows["eur_cny"]["value"] == pytest.approx(7.2)
    assert rows["eur_cny"]["period"] == "2026-12-17"
    assert rows["jpy_cny"]["value"] == 4
    assert rows["gbp_cny"]["period"] == "2026-12-09"
    assert rows["gbp_cny"]["value"] == 5
    assert rows["eur_cny"]["windows"]["7"]["period"] == "2026-12-09"
    assert set(rows["eur_cny"]["windows"]) == {"7", "30", "90"}
    assert rows["eur_cny"]["windows"]["90"]["change"] == pytest.approx(44)
    assert not watch.panel(EARLIER - timedelta(seconds=1), tmp_path)["rows"][
        "eur_cny"
    ].get("value")
    with pytest.raises(ValueError, match="aware"):
        watch.panel(NOW.replace(tzinfo=None), tmp_path)


def test_rates_same_day_basis_points_and_quarterly_levels(tmp_path):
    market(
        tmp_path,
        mi.CGB10,
        ["2026-12-15", "2026-12-22", "2026-12-23"],
        [2, 2.25, 2.2],
        cn2y=[1, 1.2, 1.1],
        us10y=[4, 4, None],
    )
    market(
        tmp_path,
        mi.US_NET_LENDING,
        ["2026-04-01", "2026-07-01", "2026-10-01"],
        [-100, -250, -500],
    )
    market(
        tmp_path, mi.US_M2, ["2025-09-01", "2026-09-01", "2026-10-01"], [100, 101, 103]
    )
    rows = watch.panel(NOW, tmp_path)["rows"]
    assert rows["cn_curve"]["value"] == pytest.approx(1.1)
    assert rows["cn_us"]["value"] == -1.75
    assert rows["cn_us"]["period"] == "2026-12-22"
    assert rows["cn_us"]["windows"]["7"]["change"] == 25
    assert "30" not in rows["cn_us"]["windows"]
    assert rows["us_net_lending"]["period"] == "2026-Q3"
    assert rows["us_net_lending"]["change"] == -150
    assert rows["us_net_lending"]["unit"] == "十亿美元/年"
    assert rows["us_m2"]["period"] == "2026-10"
    assert rows["us_m2"]["status"] == "missing"


def test_new_mof_fields_do_not_expand_watch_rows_or_alerts(tmp_path):
    from finqc.ingest.china.sqlite_v1 import SCHEMA

    earlier = NOW - timedelta(days=28)
    expected = []
    for feed in ("mof_fiscal", "mof_debt"):
        values = dict.fromkeys(FEEDS[feed]["fields"], 100.0)
        # The original watch covered exactly the legacy fiscal and debt fields.
        expected.extend(f"cn:{feed}.{key}" for key in values if key in SCHEMA[feed][1])
        bulletin(tmp_path, feed, {"2026-10": values}, earlier)
        bulletin(tmp_path, feed, {"2026-10": values, "2026-11": values}, NOW)
    prior = review.build(earlier, tmp_path)
    current = review.build(NOW, tmp_path, prior)
    assert len(expected) == 36 + 8
    assert [k for k in current["rows"] if k.startswith("cn:mof_")] == expected
    assert [k for k in current["alerts"] if k.startswith("cn:mof_")] == expected


def test_tax_money_and_debt_comparators(tmp_path):
    bulletin(
        tmp_path,
        "mof_fiscal",
        {
            "2025-11": {
                "vat": 100,
                "interest": 5,
                "fiscal_revenue": 100,
                "personal_tax": 0,
            },
            "2026-10": {"vat": 110, "corporate_tax": 50},
            "2026-11": {
                "vat": 121,
                "fiscal_spending": 240,
                "fiscal_revenue": 200,
                "tax_revenue": 170,
                "interest": 8,
                "personal_tax": 5,
            },
        },
    )
    bulletin(
        tmp_path,
        "pbc_money",
        {
            "2025-11": {"household_loans_ytd": -2},
            "2026-10": {"m1_yoy": 8, "m2_yoy": 8},
            "2026-11": {
                "m1_yoy": 4,
                "m2_yoy": 6,
                "gov_bonds": 5,
                "tsf": 20,
                "household_loans_ytd": -1,
            },
        },
    )
    bulletin(
        tmp_path,
        "mof_debt",
        {
            "2026-10": {
                "local_issuance": 0,
                "local_refinancing": 10,
                "local_debt": 100,
            },
        },
    )
    result = review.build(NOW, tmp_path)
    rows = result["rows"]
    assert rows[VAT]["change"] == pytest.approx(21)
    assert rows[VAT]["base"]["period"] == "2025-11"
    assert rows["cn:mof_fiscal.corporate_tax"]["status"] == "missing"
    assert rows["cn:mof_fiscal.personal_tax"]["change"] is None
    assert rows["tax_share"]["value"] == 85
    assert rows["gap"]["value"] == 40
    assert rows["interest_share"]["change"] == -1
    assert rows["m1_m2"]["change"] == -2
    assert rows["bond_share"]["value"] == 25
    assert rows["cn:pbc_money.household_loans_ytd"]["change"] == 1
    assert rows["refinancing_share"]["status"] == "missing"
    assert rows["cn:mof_debt.local_debt"]["waiting"] == "2026-11"
    assert "待 2026-11" in review.render(result, compact=True)
    assert not result["alerts"]


def test_latest_month_is_split_from_consecutive_totals_only(tmp_path):
    land, loans = "cn:mof_fiscal.land_revenue", "cn:pbc_money.household_loans_ytd"
    records = {
        "2025-02": {"land_revenue": 50},
        "2025-09": {"land_revenue": 100, "vat": 100},
        "2025-10": {"land_revenue": 200, "vat": 200},
        "2025-11": {"land_revenue": 300, "vat": 300},
        "2026-09": {"land_revenue": 80, "vat": 80},
        "2026-10": {"land_revenue": 160, "vat": 160},
        "2026-11": {"land_revenue": 270, "vat": 270},
    }
    bulletin(tmp_path, "mof_fiscal", records)
    totals = {"2025-10": -1, "2025-11": -1.2, "2026-10": -1.5, "2026-11": -1.8}
    bulletin(
        tmp_path,
        "pbc_money",
        {p: {"household_loans_ytd": v} for p, v in totals.items()},
    )
    rows = review.build(NOW, tmp_path)["rows"]
    assert rows[land]["change"] == pytest.approx(-10)
    assert rows[land]["single"]["value"] == pytest.approx(10)
    assert rows[land]["single"]["prior"] == pytest.approx(-20)
    assert (
        review.comparison(rows[land]) == "同比 -10.00%；11 月单月 +10.0%，10 月 -20.0%"
    )
    assert "single" not in rows[VAT]
    assert review.comparison(rows[loans]) == (
        "较上年同期 -0.60 万亿元；11 月单月 -0.30 万亿元（上年 -0.20）"
    )

    def single(periods, period="2026-11"):
        kept = {p: {"values": records[p]} for p in periods}
        return watch._latest_month(kept, period, land, "亿元")

    # A gap is never bridged, and the combined January and February total is not a month.
    assert not single(records.keys() - {"2026-10"})
    assert not single(records.keys() - {"2025-10"})
    assert "prior" not in single(records.keys() - {"2026-09"})
    records["2026-02"], records["2026-03"] = {"land_revenue": 40}, {"land_revenue": 70}
    records["2025-03"] = {"land_revenue": 70}
    assert not single(records, "2026-02")
    march = single(records, "2026-03")
    assert march["value"] == pytest.approx(50) and "prior" not in march


def test_latest_month_of_nbs_totals_follows_the_published_growth(tmp_path):
    key = "cn:nbs_month.investment_yoy"
    values = {
        "2025-11": {"investment": 999},  # not comparable with this year's total
        "2026-10": {"investment": 100, "investment_yoy": 0},
        "2026-11": {"investment": 108, "investment_yoy": -10},
    }
    bulletin(tmp_path, "nbs_month", values)
    panel = review.build(NOW, tmp_path)
    assert panel["rows"][key]["single"] == {
        "value": pytest.approx(-60),
        "unit": "%",
        "estimated": True,
    }
    assert "；11 月单月估算 -60.0%" in review.render(panel)
    # The month is context. It does not turn an unchanged release into a revision.
    older = json.loads(json.dumps(panel))
    del older["rows"][key]["single"]
    assert review.build(NOW, tmp_path, older)["rows"][key]["state"] == "same"


def test_same_period_revision_uses_base_and_no_duplicate_public_event(tmp_path):
    bulletin(tmp_path, "mof_fiscal", {"2025-11": {"vat": 100}, "2026-11": {"vat": 110}})
    first = review.build(EARLIER, tmp_path)
    bulletin(
        tmp_path, "mof_fiscal", {"2025-11": {"vat": 105}, "2026-11": {"vat": 110}}, NOW
    )
    updated = review.build(NOW, tmp_path, first)
    assert updated["alerts"] == [VAT]
    assert updated["rows"][VAT]["state"] == "revision"
    assert review.matching(updated, {watch.TAX}, [], EARLIER.isoformat()) == [VAT]
    assert not review.matching(updated, {watch.FISCAL}, [], None)
    assert not review.matching(updated, {VAT}, [], NOW.isoformat())
    assert not review.matching(
        updated, {VAT}, [{"subjects": [VAT], "edition": 1}], None
    )
    assert not review.build(NOW, tmp_path, updated)["alerts"]
    failed = review.build(NOW, tmp_path, first, ("cn_official/mof_fiscal",))
    assert failed["rows"][VAT]["state"] == "failed" and not failed["alerts"]
    stale = review.build(NOW + timedelta(days=120), tmp_path, first)
    assert stale["rows"][VAT]["state"] == "stale" and not stale["alerts"]


def test_market_alerts_recovery_and_repeated_snapshots(tmp_path):
    for raw, before, now in (
        (mi.USD_BROAD, 100, 101),
        (mi.UST2, 4.1, 4.1),
        (mi.UST10, 4, 4.11),
        (mi.ECB_DFR, 2, 2.1),
        (mi.HY_OAS, 3.2, 3.45),
    ):
        market(tmp_path, raw, ["2026-12-14"], [before])
        market(tmp_path, raw, ["2026-12-14", "2026-12-15"], [before, now], NOW)
    initial = review.build(EARLIER, tmp_path)
    changed = review.build(NOW, tmp_path, initial)
    assert set(changed["alerts"]) == {"broad_usd", "us_curve", "ecb", "hy"}
    assert not review.matching(changed, {watch.RATES}, [], NOW.isoformat())
    assert not review.build(NOW, tmp_path, changed)["alerts"]
    error = review.build(NOW, tmp_path, initial, ("fred/DGS10",))
    assert "us_curve" not in error["alerts"]
    assert review.build(NOW, tmp_path, error)["rows"]["us_curve"]["state"] == "restored"
    assert (
        review.build(EARLIER, tmp_path, changed)["rows"]["us_curve"]["state"] == "older"
    )


def test_sources_in_refresh_and_catalog(tmp_path, monkeypatch):
    failed = review.build(NOW, tmp_path, failed=("fred/DEXCHUS",))
    assert failed["rows"]["jpy_cny"]["state"] == "failed"
    assert failed["rows"]["hk_hibor"]["state"] == "missing"
    plans = []
    monkeypatch.setattr(
        long_term.macro, "run_plan", lambda root, planned: plans.append(planned) or []
    )
    monkeypatch.setattr(long_term.etf, "update_cn", lambda *args, **kwargs: [])
    assert not long_term.refresh(monitor.WEEKLY)
    (plan,) = plans
    for raw in watch.INPUTS:
        assert plan[raw.source].count(raw.series) == 1
    # Adding local observations to the report must not turn monthly reads into weekly fetches.
    for raw in (
        mi.US_CPI, mi.US_CORE_CPI, mi.US_PAYROLLS, mi.US_UNEMP, mi.EA_HICP, mi.EA_UNEMP,
        mi.JP_CPI, mi.JP_UNEMP, mi.UK_CPI, mi.UK_UNEMP, mi.DE_BUND10, mi.JP_JGB10,
    ):
        assert raw.series not in plan.get(raw.source, ())
    assert mi.UK_GILT10 not in watch.INPUTS  # Bank Rate already uses this file
    assert {mi.HK_CPI, mi.HK_COMPOSITE, mi.HK_DEPOSIT_1M, mi.HK_DEPOSIT_3M,
            mi.HK_BILL_364D, mi.US_BILL_52W} <= set(watch.INPUTS)
    cat = subjects.catalog()
    rows = watch.panel(NOW, tmp_path)["rows"]
    assert (
        set(watch.TOPICS)
        == set(review.HEADLINES)
        == {r["topic"] for r in rows.values()}
    )
    for row in rows.values():
        assert set(row["subjects"]) <= set(cat[row["topic"]]["related"])
    assert all(
        rows[k]["topic"] == t for t, ids in review.HEADLINES.items() for k in ids
    )


def test_preview_empty_root_writes_nothing(tmp_path, monkeypatch, capsys):
    missing = tmp_path / "empty"
    args = ["watch", "--root", str(missing), "--json", "--as-of"]
    monkeypatch.setattr(sys, "argv", [*args, "2022-12-31T12:00:00+08:00"])
    review.main()
    result = json.loads(capsys.readouterr().out)
    assert not result["alerts"] and all(
        r["state"] == "missing" for r in result["rows"].values()
    )
    for bad in ("2022-12-31", "2999-01-01T00:00:00+00:00"):
        monkeypatch.setattr(sys, "argv", [*args, bad])
        with pytest.raises(SystemExit) as exc:
            review.main()
        assert exc.value.code == 2
    assert not missing.exists()


def test_lag_release_after_a_note_is_new_even_for_an_older_file(tmp_path):
    prior = NOW - timedelta(days=1)
    market(tmp_path, mi.USD_BROAD, ["2026-12-16", "2026-12-17"], [100, 102], prior)
    initial = review.build(prior, tmp_path)
    updated = review.build(NOW, tmp_path, initial)
    assert review.matching(updated, {watch.FX}, [], prior.isoformat()) == ["broad_usd"]
    assert not review.matching(updated, {watch.FX}, [], NOW.isoformat())


def test_a_market_average_just_short_of_a_hike_still_counts(tmp_path):
    market(tmp_path, mi.JP_CALL, ["2026-12-18"], [1.228])
    first = review.build(EARLIER, tmp_path)
    market(tmp_path, mi.JP_CALL, ["2026-12-18", "2026-12-21"], [1.228, 1.477], NOW)
    assert review.build(NOW, tmp_path, first)["alerts"] == ["jp"]


def test_fixing_compares_quote_values_not_vintage_names(tmp_path):
    quotes = {"2026-12-17": {"usd_cny": 7.0}, "2026-12-24": {"usd_cny": 7.07}}
    bulletin(tmp_path, "safe_fx", quotes)
    first = review.build(EARLIER, tmp_path)
    bulletin(tmp_path, "safe_fx", quotes, NOW)
    second = review.build(NOW, tmp_path, first)
    row = second["rows"]["cn:safe_fx.usd_cny"]
    assert row["state"] == "same" and row["windows"]["7"]["change"] == pytest.approx(1)
    assert not second["alerts"]


def yuan_inputs(root):
    """The dollar goes from 7.2 to 6.8 between the two anniversaries. The other quotes and rates
    are decoys that a month-end grid or a look ahead would pick up."""
    quotes = {"2025-12-23": 7.2, "2025-12-31": 9.0, "2026-11-30": 9.0, "2026-12-24": 6.8}
    bulletin(
        root, "safe_fx", {d: {"usd_cny": v, "hkd_cny": v / 8} for d, v in quotes.items()}
    )
    days = pd.date_range("2025-12-01", "2026-12-23")
    bills = [4.0 if d < pd.Timestamp("2026-06-24") else 8.0 for d in days]
    market(root, mi.UST3M, days, bills)
    market(root, mi.HIBOR_1M, days, [2.0] * len(days))
    file = root / "macro" / "cn_official" / "pbc_money"
    months = pd.period_range("2025-10", "2026-11", freq="M")
    bulletin(root, "pbc_money", {str(m): {"interbank_rate": 1.5} for m in months})
    for path in file.glob("*.parquet"):  # each month is out on the 14th of the next one
        frame = pd.read_parquet(path)
        frame["published"] = [f"{pd.Period(p, 'M') + 1}-14" for p in frame["period"]]
        frame.to_parquet(path, index=False)


def test_yuan_account_runs_between_anniversaries_on_rates_already_out(tmp_path):
    yuan_inputs(tmp_path)
    market(tmp_path, mi.US_BILL_52W, ["2026-12-22", "2026-12-24"], [4.741, 99])
    market(tmp_path, mi.HK_BILL_364D, ["2026-11-30", "2026-12-22"], [3.36, 99])
    account = review.build(NOW, tmp_path)["yuan"]
    dollar, hong_kong = account["rows"]
    assert (account["start"], account["end"]) == ("2025-12-24", "2026-12-24")
    assert dollar["start_rate"] == pytest.approx(7.2)
    # Four deposits. The one of 24 June still gets the bill rate of the 23rd.
    grown = 1.0
    ends = [date(2025, 12, 24), *(date(2026, m, 24) for m in (3, 6, 9, 12))]
    for rate, first, last in zip((4, 4, 4, 8), ends, ends[1:], strict=False):
        grown *= 1 + rate / 100 * (last - first).days / 365
    assert dollar["interest"] == pytest.approx(100 * (grown - 1))
    assert dollar["total"] == pytest.approx(100 * (grown * 6.8 / 7.2 - 1))
    assert dollar["excess"] == pytest.approx(dollar["total"] - account["home"])
    assert dollar["gap"] == 6.5
    assert dollar["break_even"] == pytest.approx(6.8 * 1.015 / 1.04741)
    assert hong_kong["break_even"] == pytest.approx(6.8 / 8 * 1.015 / 1.0336)
    assert hong_kong["interest"] == pytest.approx(2.02, abs=0.01)
    text = review.render(review.build(NOW, tmp_path), compact=True)
    assert "|2025-12-24 → 2026-12-24|美元|港元|" in text.split("<details>")[0]
    assert "|7.2000 → 6.8000，-5.56%|" in text
    assert "4.741%（2026-12-22）|3.360%（2026-11-30）" in text
    assert "银行间利率不是个人能拿到的利率" in text


def test_yuan_account_leaves_gaps_instead_of_guessing(tmp_path):
    assert "缺近期中间价" in review.render(review.build(NOW, tmp_path))
    yuan_inputs(tmp_path)
    for path in (tmp_path / "macro" / mi.HIBOR_1M.source / mi.HIBOR_1M.series).iterdir():
        path.unlink()
    market(tmp_path, mi.HIBOR_1M, ["2025-12-24", "2026-12-23"], [2, 3])
    dollar, hong_kong = (panel := review.build(NOW, tmp_path))["yuan"]["rows"]
    assert hong_kong["interest"] is None and "total" not in hong_kong
    assert hong_kong["now"] == 3 and "break_even" not in hong_kong
    assert "break_even" not in dollar
    assert "|一年盈亏平衡汇率|—|—|" in review.render(panel)
    assert dollar["total"] is not None
    line = next(x for x in review.render(panel).splitlines() if x.startswith("|外币利息|"))
    assert line.endswith("%|—|")
    later = review.build(NOW + timedelta(days=30), tmp_path)
    assert later["yuan"] == {}


def test_cash_failures_name_the_affected_cached_rates_and_fixings(tmp_path):
    yuan_inputs(tmp_path)
    market(tmp_path, mi.HIBOR_1M, ["2026-12-17"], [3.7], NOW)
    market(tmp_path, mi.HK_BILL_364D, ["2026-11-30"], [3.36])
    failed = ("cn_official", "hkma/hibor_1m", "hkma/efb_364d", "fred/DGS3MO")
    result = review.build(NOW, tmp_path, failed=failed)
    assert result["rows"]["hk_hibor"]["state"] == "failed"
    assert result["yuan"]["rows"][1]["gap"] == pytest.approx(2.2)
    assert result["yuan"]["kept"] == {
        "人民币中间价": "2026-12-24", "人民币拆借": "2026-11",
        "美元短端利率": "2026-12-23", "港元短端利率": "2026-12-17",
        "港元一年期利率": "2026-11-30",
    }
    table = review.render(result).split("### 美元、港元现金折成人民币")[1].split("###")[0]
    assert "本次刷新失败" in table and "港元短端利率（截至 2026-12-17）" in table
    assert review.yuan_account(NOW, tmp_path, ["cn_official/safe_fx"])["kept"] == {
        "人民币中间价": "2026-12-24"
    }
    assert review.yuan_account(NOW, tmp_path, ["cn_official/pbc_money"])["kept"] == {
        "人民币拆借": "2026-11"
    }


def test_bill_availability_is_independent_of_short_rates(tmp_path):
    yuan_inputs(tmp_path)
    market(tmp_path, mi.HIBOR_1M, ["2026-12-13"], [3.7], NOW)
    market(tmp_path, mi.HK_BILL_364D, ["2026-11-27"], [3.4])
    market(tmp_path, mi.US_BILL_52W, ["2026-10-31"], [4.6])
    result = review.build(NOW, tmp_path, failed=("hkma/hibor_1m",))
    usd, hkd = result["yuan"]["rows"]
    assert hkd["now"] is None and "gap" not in hkd
    assert hkd["annual_period"] == "2026-11-27" and "break_even" in hkd
    assert result["rows"]["us_bill_52w"]["state"] == "stale"
    assert "break_even" not in usd and not result["yuan"]["kept"]
    market(tmp_path, mi.US_BILL_52W, ["2026-11-24"], [4.6], NOW)
    assert review.build(EARLIER, tmp_path)["rows"]["us_bill_52w"]["status"] == "stale"
    assert review.build(NOW, tmp_path)["rows"]["us_bill_52w"]["status"] == "ok"


def test_hk_context_requires_the_release_and_vintage_and_never_alerts(tmp_path):
    for raw, value in (
        (mi.HK_CPI, 2.2), (mi.HK_COMPOSITE, 1.65),
        (mi.HK_DEPOSIT_1M, 0.07), (mi.HK_DEPOSIT_3M, 0.08),
    ):
        market(tmp_path, raw, ["2026-10-01"], [1.5])
        market(tmp_path, raw, ["2026-10-01", "2026-11-01"], [1.5, value], NOW)
    first = review.build(EARLIER, tmp_path)
    second = review.build(NOW, tmp_path, first)
    assert second["rows"]["hk_composite"]["period"] == "2026-10"
    assert second["rows"]["hk_cpi"]["state"] == "new" and not second["alerts"]
    cutoff = datetime.fromisoformat("2026-12-25T00:01:00+08:00")
    third = review.build(cutoff, tmp_path, second)
    row = third["rows"]["hk_composite"]
    assert row["available_at"].startswith("2026-12-25") and row["state"] == "new"
    assert datetime.fromisoformat(row["available_at"]) <= cutoff
    assert row["change"] == pytest.approx(0.15) and not third["alerts"]
    text = review.render(third, compact=True).split("<details>")[0]
    for value in ("1.65%", "0.07%", "0.08%", "2.2%"):
        assert value + "（2026-11）" in text
    assert "同业资金" in text and "不足 10 万港元" in text
    assert "总体口径，未剔除政府一次性措施" in text


def test_monthly_overseas_readings_keep_exact_bases_units_and_release_dates(tmp_path):
    market(tmp_path, mi.US_CPI, ["2025-11-01", "2026-10-01", "2026-11-01"], [100, 103, 104])
    market(tmp_path, mi.US_CORE_CPI, ["2025-10-01", "2026-11-01"], [100, 103])
    market(tmp_path, mi.US_PAYROLLS, ["2026-10-01", "2026-11-01"], [150000, 149994])
    market(tmp_path, mi.US_UNEMP, ["2026-10-01", "2026-11-01"], [4.1, 4])
    for raw in (mi.EA_HICP, mi.EA_UNEMP, mi.JP_CPI, mi.JP_UNEMP, mi.UK_CPI, mi.UK_UNEMP):
        market(tmp_path, raw, ["2026-09-01", "2026-10-01", "2026-11-01"], [2.5, 2.6, 2.7])
    result = review.build(NOW, tmp_path)
    rows = result["rows"]
    assert rows["us_cpi"]["value"] == pytest.approx(4) and "change" not in rows["us_cpi"]
    assert rows["us_core_cpi"]["status"] == "missing"
    assert "fred/CPILFESL/value，缺可比的上年同月基期，最近观察期 2026-11" in review.render(result)
    assert rows["us_payrolls"]["unit"] == "千人" and rows["us_payrolls"]["value"] == 149994
    assert review.comparison(rows["us_payrolls"]) == "较上月 -6.00 千人"
    assert review.comparison(rows["us_unemp"]) == "较上月 -0.10 百分点"
    for key, month in (("ea_hicp", "11"), ("jp_cpi", "10"), ("uk_cpi", "11"),
                       ("ea_unemp", "10"), ("jp_unemp", "09"), ("uk_unemp", "09")):
        assert rows[key]["period"] == "2026-" + month and "windows" not in rows[key]
    market(tmp_path, mi.US_PAYROLLS, ["2026-11-01"], [150010], NOW)
    changed = review.build(NOW, tmp_path, result)
    assert changed["rows"]["us_payrolls"]["state"] == "revision"
    assert not changed["alerts"]
    failed = review.build(NOW, tmp_path, result, ["fred/PAYEMS"])
    assert failed["rows"]["us_payrolls"]["state"] == "failed"
    restored = review.build(NOW, tmp_path, failed)
    assert restored["rows"]["us_payrolls"]["state"] == "restored" and not restored["alerts"]
    assert "2026-11-02" in review.render(result) and "不能连线" in review.render(result)
    assert "2026-11-02" not in review.render(review.build(NOW.replace(month=9), tmp_path))


def test_current_spreads_separate_missing_inverted_and_failed_quotes(tmp_path):
    market(tmp_path, mi.UST10, ["2026-12-21"], [5.02])
    market(tmp_path, mi.UST3M, ["2026-12-22"], [4.45])
    market(tmp_path, mi.DE_BUND10, ["2026-12-21"], [2.0])
    market(tmp_path, mi.ECB_DFR, ["2026-12-22"], [2.5])
    market(tmp_path, mi.JP_JGB10, ["2026-11-01"], [2.7])
    market(tmp_path, mi.JP_CALL, ["2026-12-21"], [1.5])
    result = review.build(NOW, tmp_path)
    spreads = {s["currency"]: s for s in result["spreads"]}
    assert spreads["美元"]["spread_bp"] == pytest.approx(57)
    assert spreads["美元"]["duration"] == pytest.approx(7.17, abs=0.01)
    assert spreads["美元"]["rise_bp"] == pytest.approx(7.95, abs=0.01)
    assert spreads["欧元"]["spread_bp"] == -50 and "rise_bp" not in spreads["欧元"]
    for currency in ("人民币", "港元", "日元", "英镑"):
        assert "spread_bp" not in spreads[currency]
    table = review.render(result, compact=True).split("### 同币种现时利差")[1].split("<details>")[0]
    assert "本库未接港元长债收益率" in table and "无正利差" in table and "半年付息" in table
    assert "2026-12-21" in table and "2026-12-22" in table
    failed = review.build(NOW, tmp_path, failed=["fred/DGS10"])
    assert "spread_bp" not in next(s for s in failed["spreads"] if s["currency"] == "美元")


def test_unscheduled_inputs_name_the_gap_and_last_visible_period_in_compact_view(tmp_path):
    def summary():
        return review.render(review.build(NOW, tmp_path), compact=True).split("<details>")[0]

    missing = summary()
    for raw in (mi.DE_BUND10, mi.JP_JGB10, mi.US_CORE_CPI):
        assert f"{raw.key}，尚未取得，无可见记录" in missing
    market(tmp_path, mi.DE_BUND10, ["2026-12-01"], [2.1])
    market(tmp_path, mi.JP_JGB10, ["2026-12-02"], [1.1])
    market(tmp_path, mi.US_CORE_CPI, ["2025-09-01", "2026-09-01"], [100, 103])
    # A future vintage must not change the reported last observation.
    market(tmp_path, mi.DE_BUND10, ["2026-12-23"], [2.5], NOW + timedelta(seconds=1))
    stale = summary()
    assert "bundesbank/bund/y10，过期，最近观察期 2026-12-01" in stale
    assert "mof/jgb/y10，过期，最近观察期 2026-12-02" in stale
    assert "fred/CPILFESL/value，过期，最近观察期 2026-09" in stale
    assert "没有定期抓取" in stale and "官网可能已有新一期" in stale


def test_pending_yuan_rate_explains_why_only_the_cash_table_reuses_it(tmp_path):
    cutoff = datetime.fromisoformat("2027-01-09T10:00:00+08:00")
    bulletin(tmp_path, "pbc_money", {"2026-11": {"interbank_rate": 1.32}})
    bulletin(tmp_path, "safe_fx", {"2027-01-08": {"usd_cny": 6.7, "hkd_cny": 0.85}}, cutoff)
    market(tmp_path, mi.CGB10, ["2027-01-08"], [1.6], cutoff)
    market(tmp_path, mi.US_BILL_52W, ["2026-12-22"], [4.741])
    panel = review.build(cutoff, tmp_path)
    assert panel["rows"]["cn:pbc_money.interbank_rate"]["waiting"] == "2026-12"
    assert panel["yuan"]["home_period"] == "2026-11"
    assert "break_even" in panel["yuan"]["rows"][0]
    assert "spread_bp" not in next(s for s in panel["spreads"] if s["currency"] == "人民币")
    assert "现金表沿用未过期值，利差表暂停计算人民币利差" in review.render(panel)


def _fiscal(spending, growth):
    """Year-to-date totals of both budgets, with the announced growth of each."""
    values = {"fiscal_spending": spending, "fund_spending": spending / 10}
    return values if growth is None else values | {f"{k}_yoy": growth for k in values}


def test_spending_months_stand_side_by_side_and_skip_unusable_bases(tmp_path):
    records = {
        "2025-09": _fiscal(1000, None),
        "2025-10": _fiscal(1100, None),
        "2025-11": _fiscal(1200, None),
        "2026-09": _fiscal(1000, 0.0),
        "2026-10": _fiscal(1120, 1.8),
        "2026-11": _fiscal(1212, 1.0),
    }
    bulletin(tmp_path, "mof_fiscal", records)
    packet = review.build(NOW, tmp_path)
    for key in ("budget_spending_month", "fund_spending_month"):
        row = packet["rows"][key]
        assert row["value"] == pytest.approx(-8) and row["change"] == pytest.approx(6)
        assert review.comparison(row) == "近两月合计同比 +6.0%"
    text = review.render(packet, preview=True)
    first, second = "一般公共预算支出单月同比 -8%", "政府性基金支出单月同比 -8%"
    assert text.index(first) < text.index(second)

    # The ministry restated last year's base: no growth of its own is made up.
    records["2026-10"] = _fiscal(1120, 3.0)
    bulletin(tmp_path, "mof_fiscal", records, NOW)
    row = review.build(NOW, tmp_path)["rows"]["fund_spending_month"]
    assert "value" not in row and row["note"] == "2026-10 基数与公报同比对不上"
    assert row["change"] == pytest.approx(6)  # the two months never touch October's base


def test_a_missing_month_stops_only_the_single_month(tmp_path):
    records = {
        "2025-09": _fiscal(1000, None),
        "2025-10": _fiscal(1100, None),
        "2025-11": _fiscal(1200, None),
        "2026-09": _fiscal(1000, 0.0),
        "2026-11": _fiscal(1212, 1.0),
    }
    bulletin(tmp_path, "mof_fiscal", records)
    packet = review.build(NOW, tmp_path)
    for key in ("budget_spending_month", "fund_spending_month"):
        row = packet["rows"][key]
        assert (row["status"], row["note"]) == ("missing", "2026-10 尚未取得")
        assert "value" not in row and row["change"] == pytest.approx(6)
        # The later step of 212 against 200 stands on its own two totals.
        assert f"{row['label']} —（2026-11，2026-10 尚未取得；近两月合计同比 +6.0%）" in (
            review.render(packet)
        )
    # Without the start of the two months, only the single month is left.
    del records["2026-09"]
    records["2026-10"] = _fiscal(1120, 1.8)
    folder = tmp_path / "macro" / "cn_official" / "mof_fiscal"
    for path in folder.iterdir():
        path.unlink()
    bulletin(tmp_path, "mof_fiscal", records)
    row = review.build(NOW, tmp_path)["rows"]["fund_spending_month"]
    assert row["value"] == pytest.approx(-8) and "change" not in row
    assert review.comparison(row) == "2026-09 尚未取得"


@pytest.mark.parametrize(
    ("drop", "change", "note"),
    [
        ([("2025-10", "")], 6, "2025-10 金额尚未取得"),
        ([("2026-10", "_yoy")], 6, "2026-10 缺公布的同比"),
        ([("2026-10", "_yoy"), ("2025-10", "")], 6, "2026-10 缺公布的同比、2025-10 金额尚未取得"),
        ([("2026-10", None)], 6, "2026-10 尚未取得"),
        ([("2025-11", "")], None, "2025-11 金额尚未取得"),
        (
            [("2025-10", ""), ("2026-09", "_yoy")],
            None,
            "单月 2025-10 金额尚未取得，近两月 2026-09 缺公布的同比",
        ),
    ],
)
def test_a_missing_spending_month_names_the_year_and_the_figure(tmp_path, drop, change, note):
    records = {
        "2025-09": _fiscal(1000, None),
        "2025-10": _fiscal(1100, None),
        "2025-11": _fiscal(1200, None),
        "2026-09": _fiscal(1000, 0.0),
        "2026-10": _fiscal(1120, 1.8),
        "2026-11": _fiscal(1212, 1.0),
    }
    for period, field in drop:
        if field is None:
            del records[period]
            continue
        for key in ("fiscal_spending", "fund_spending"):
            del records[period][key + field]
        records[period]["interest"] = 1.0  # the release itself is there
    bulletin(tmp_path, "mof_fiscal", records)
    rows = review.build(NOW, tmp_path)["rows"]
    for key in ("budget_spending_month", "fund_spending_month"):
        assert "value" not in rows[key] and rows[key]["note"] == note
        assert rows[key].get("change") == (change and pytest.approx(change))


@pytest.mark.parametrize(
    ("last", "value", "note"),
    [("2026-02", None, "1 至 2 月合并公布，不拆"), ("2026-03", 20.0, "2 月未单独公布")],
)
def test_combined_months_are_never_split(tmp_path, last, value, note):
    records = {
        "2025-02": _fiscal(200, None),
        "2025-03": _fiscal(300, None),
        "2026-02": _fiscal(200, 0.0),
        "2026-03": _fiscal(320, 6.7),
    }
    bulletin(tmp_path, "mof_fiscal", {p: v for p, v in records.items() if p <= last})
    row = review.build(NOW, tmp_path)["rows"]["budget_spending_month"]
    assert row.get("value") == (value and pytest.approx(value))
    assert row["note"] == note and "change" not in row


def test_reference_rows_inform_without_reminders(tmp_path):
    added = watch._REFERENCE
    assert len(added) == 10
    empty = review.build(NOW, tmp_path)
    assert {empty["rows"][k]["status"] for k in added} == {"missing"}
    # One word for a reading that is not here, whichever row it belongs to.
    text = review.render(empty)
    assert "|工业企业|尚未取得|—|" in text and "房地产（尚未取得）" in text and "缺数" not in text

    year = {"gov_bond_net_ytd": 12.0, "real_rmb_loans_ytd": 15.0}
    feeds = {
        "pbc_money": ({"gov_bond_net_ytd": 11.6, "gov_bond_net_yoy_diff": -3692.0,
                       "real_rmb_loans_ytd": 14.2, "real_rmb_loans_yoy_diff": -8100.0}, year),
        "pbc_household": ({"hh_ml_consumer": 98.0}, {"hh_ml_consumer": 100.0}),
        "nbs_month": ({"new_starts_yoy": -24.8, "unsold_area_yoy": -1.0}, {}),
        "nbs_property": ({"property_deposits_yoy": -17.0}, {}),
        "nbs_profit": ({"profit_ytd_yoy": 3.0, "finished_inventory_yoy": 4.0}, {}),
    }
    for feed, (latest, before) in feeds.items():
        records = {"2025-10": before, "2026-10": latest}
        bulletin(tmp_path, feed, {p: v for p, v in records.items() if v}, EARLIER)
    prior = review.build(EARLIER, tmp_path)
    rows = prior["rows"]
    assert rows["cn:pbc_money.gov_bond_net_ytd"]["change"] == -3692
    # The announced figure, not 14.2 less 15.0.
    loans = rows["cn:pbc_money.real_rmb_loans_ytd"]
    assert loans["change"] == -8100 and review.comparison(loans) == "公报同比增减 -8,100 亿元"
    household = rows["cn:pbc_household.hh_ml_consumer"]
    assert household["change"] == pytest.approx(-2) and household["topic"] == watch.MONEY
    for feed, (latest, _) in feeds.items():
        bulletin(tmp_path, feed, {"2026-10": {k: v + 1 for k, v in latest.items()}}, NOW)
    current = review.build(NOW, tmp_path, prior)
    changed = {k for k, row in current["rows"].items() if row["state"] == "revision"}
    assert changed and changed <= added and not current["alerts"]


@pytest.mark.parametrize("base", [{"real_rmb_loans_ytd": 15.0, "gov_bond_net_ytd": 12.0}, {}])
def test_credit_growth_is_never_taken_from_rounded_totals(tmp_path, base):
    totals = {"real_rmb_loans_ytd": 14.2, "gov_bond_net_ytd": 11.6}
    bulletin(tmp_path, "pbc_money", {"2025-10": base, "2026-10": totals} if base else {"2026-10": totals})
    rows = review.build(NOW, tmp_path)["rows"]
    for field in totals:
        row = rows[f"cn:pbc_money.{field}"]
        assert "change" not in row and review.comparison(row) == "缺公布的同比增减"
    # Published after a year without a record: the announced difference needs no base.
    announced = {"real_rmb_loans_yoy_diff": -39500.0, "gov_bond_net_yoy_diff": -3692.0}
    bulletin(tmp_path, "pbc_money", {"2026-10": totals | announced}, NOW)
    rows = review.build(NOW, tmp_path)["rows"]
    texts = [review.comparison(rows[f"cn:pbc_money.{field}"]) for field in totals]
    assert texts == ["公报同比增减 -3.95 万亿元", "公报同比增减 -3,692 亿元"]


def test_a_missing_base_names_what_is_missing(tmp_path):
    bulletin(tmp_path, "nbs_month", {"2026-11": {"cpi_yoy": 0.7}})
    quarters = {"2025-Q3": {"income": 32000.0}, "2026-Q3": {"income": 33000.0}}
    bulletin(tmp_path, "nbs_quarter", quarters)
    bulletin(tmp_path, "mof_fiscal", {"2026-11": {"fiscal_revenue": 200.0}})
    rows = review.build(NOW, tmp_path)["rows"]
    texts = {k: review.comparison(row) for k, row in rows.items() if "value" in row}
    assert texts["cn:nbs_month.cpi_yoy"] == "缺上月读数，不列变化"
    assert texts["cn:mof_fiscal.fiscal_revenue"] == "缺上年同期，不列同比"
    assert not [t for t in texts.values() if "基期" in t]
    assert texts["cn:nbs_quarter.income"] == "名义同比 +3.12%"


def test_break_even_dates_its_quote_and_says_how_far_the_short_end_moved(tmp_path):
    yuan_inputs(tmp_path)
    market(tmp_path, mi.US_BILL_52W, ["2026-12-22"], [4.741])
    market(tmp_path, mi.HK_BILL_364D, ["2026-11-30"], [3.36])
    market(tmp_path, mi.HIBOR_1M, ["2026-11-30", "2026-12-23"], [2.94, 3.9])
    panel = review.build(NOW, tmp_path)
    text = review.render(panel)
    line = next(x for x in text.splitlines() if x.startswith("|一年盈亏平衡汇率|"))
    assert "一年期报价截至 2026-11-30，未反映其后短端上行 96 bp" in line
    assert "一年期报价截至 2026-12-22）" in line  # the dollar quote is as fresh as its short end
    assert "补法是" not in text
    empty = review.render(review.build(NOW, tmp_path / "none"))
    assert "补法是" not in empty  # no account at all, so no line about its cells
    for path in (tmp_path / "macro/hkma/efb_364d").iterdir():
        path.unlink()
    text = review.render(review.build(NOW, tmp_path))
    assert "港元还没有可用的一年期报价" in text and "--series efb_364d bill_52w" in text


def test_a_question_written_overnight_already_had_the_quote(tmp_path):
    """A daily quote can be used from midnight in Shanghai, not from midnight UTC."""
    market(tmp_path, mi.USD_BROAD, ["2026-12-04", "2026-12-11"], [120, 120])
    first = review.build(NOW, tmp_path)
    market(tmp_path, mi.USD_BROAD, ["2026-12-18"], [123], NOW)
    second = review.build(NOW + timedelta(days=1), tmp_path, first)
    (subject,) = second["rows"]["broad_usd"]["subjects"]
    midnight = datetime.fromisoformat("2026-12-25T00:00:00+08:00")
    assert datetime.fromisoformat(second["rows"]["broad_usd"]["available_at"]) == midnight
    # Questions of 23:00, 00:00, 04:00 and 08:00. Only the first was written without it.
    heard = [
        review.matching(second, {subject}, [], (midnight + timedelta(hours=h)).isoformat())
        for h in (-1, 0, 4, 8)
    ]
    assert heard == [["broad_usd"], [], [], []]
