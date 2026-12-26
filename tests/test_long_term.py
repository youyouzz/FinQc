"""Synthetic observations only. Never load the user's plan or research list."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from finqc.ai.briefs import long_term
from finqc.ai.forecasts import credit
from finqc.features import monitor, pit
from finqc.ingest import macro
from finqc.research import archive, household, valuation

NOW = datetime(2025, 5, 5, 14, 0, tzinfo=UTC)


def series(
    root: Path, name: str, values: dict[str, float], stamp: datetime = NOW
) -> None:
    data = pd.DataFrame(
        {"date": pd.to_datetime(list(values)).date, "value": list(values.values())}
    )
    macro.store(root / "macro", "fred", name, "synthetic", data, stamp)


def test_release_exact_vintage_and_publication(tmp_path: Path) -> None:
    x = monitor.Series("x", "x", pit.Release("M", 15))
    series(tmp_path, "x", {"2025-03-01": 100, "2025-04-01": 200})
    series(tmp_path, "x", {"2025-03-01": 999, "2025-04-01": 200}, NOW + timedelta(seconds=1))
    assert x.read(NOW, tmp_path).tolist() == [100]
    with pytest.raises(FileNotFoundError):
        x.read(NOW - timedelta(seconds=1), tmp_path)
    with pytest.raises(ValueError):
        x.read(NOW.replace(tzinfo=None), tmp_path)


def test_fx_matches_dates_and_rejects_stale(tmp_path: Path) -> None:
    series(tmp_path, "DEXCHUS", {"2025-04-25": 6, "2025-04-28": 12})
    series(tmp_path, "DEXHKUS", {"2025-04-25": 8, "2025-04-29": 16})
    assert monitor.fx(NOW, tmp_path) == ("2025-04-25", 0.75)
    with pytest.raises(ValueError):
        monitor.fx(NOW + timedelta(days=20), tmp_path)


def test_macro_exact_year_not_row_count(tmp_path: Path) -> None:
    spec = monitor.Series("x", "x", pit.Release("M", 15), yoy=True)
    series(tmp_path, "x", {"2024-03-01": 80.0, "2025-03-01": 100.0})
    assert monitor.macro_panel([spec], NOW, tmp_path)[spec.key]["value"] == 25.0
    assert monitor.percentile(pd.Series([20, -1, 30, 20]), 2) == 25
    assert monitor.percentile(pd.Series([20, -1, 30, 20]), 3) is None


def test_prices_exclude_unclosed_imprecise_and_old_identifiers(tmp_path: Path) -> None:
    clean = tmp_path / "market/us/clean"
    clean.mkdir(parents=True)
    (clean / "clean.json").write_text(json.dumps({"created_at": NOW.isoformat()}))
    pd.DataFrame(
        {
            "symbol": ["X.US"] * 6,
            "source_id": ["old"] + ["X"] * 5,
            "session": pd.date_range("2025-04-30", periods=6).date,
            "close": [1, 2, 3, 4, 5, 6],
            "adj_close": [10, 20, 30, 40, 50, 60],
            "tradable": [True, True, False, True, True, True],
            "price_imprecise": [False] * 3 + [True, False, False],
            "adj_imprecise": [False] * 4 + [True, False],
            "market_cap": [10] * 6,
        }
    ).to_parquet(clean / "daily.parquet")
    assert pit.closed_day("us", NOW) == date(2025, 5, 4)
    prices = pit.watch_prices("us", ["X.US"], NOW, root=tmp_path)
    assert prices.close.tolist() == [2]
    with pytest.raises(FileNotFoundError):
        pit.watch_prices("us", ["X.US"], NOW - timedelta(hours=1), root=tmp_path)


def test_mainland_exclusions_and_adjustment(tmp_path: Path) -> None:
    base = tmp_path / "market/cn/full-a"
    (base / "clean").mkdir(parents=True)
    (base / "clean/clean.json").write_text(json.dumps({"created_at": NOW.isoformat()}))
    pd.DataFrame(
        {
            "ts_code": ["X.SH"],
            "start_date": [date(2025, 4, 2)],
            "end_date": [date(2025, 4, 2)],
        }
    ).to_parquet(base / "clean/exclusions.parquet")
    for ds, fields in (
        ("daily", {"close": [12, 50], "vol": [10, 10]}),
        ("adj_factor", {"adj_factor": [2, 1]}),
        ("daily_basic", {"pe_ttm": [9, 15]}),
    ):
        (base / "raw" / ds).mkdir(parents=True)
        pd.DataFrame(
            {"ts_code": ["X.SH"] * 2, "trade_date": ["20250401", "20250402"], **fields}
        ).to_parquet(base / "raw" / ds / "base.parquet")
    assert pit.watch_prices("cn", ["X.SH"], NOW, root=tmp_path).adjusted.tolist() == [
        24
    ]
    (base / "updates/daily").mkdir(parents=True)
    (base / "updates/daily/incomplete.parquet").touch()
    with pytest.raises(FileNotFoundError):
        pit.watch_prices("cn", ["X.SH"], NOW, root=tmp_path)


def test_only_known_filings_matching_quote_currency() -> None:
    q = pd.Series(
        {"session": pd.Timestamp("2024-03-04"), "source_id": "id", "market_cap": 120}
    )
    history = pd.DataFrame(
        {
            "source_id": ["id"] * 2,
            "currency": ["USD"] * 2,
            "period_end": pd.to_datetime(["2023-09-30", "2023-12-31"]),
            "available_date": pd.to_datetime(["2023-11-01", "2024-03-05"]),
            **{
                k: [6.0, 999.0]
                for k in (
                    "revenue",
                    "net_income",
                    "total_debt",
                    "cash",
                    "shares",
                    "gross_profit",
                    "book_equity",
                    "operating_cash_flow",
                    "free_cash_flow",
                )
            },
        }
    )
    history.attrs["vintage"] = "synthetic"
    assert monitor.company(history, q, "USD")["pe"] == 20
    assert "pe" not in monitor.company(history, q, "HKD")


def test_sensitivity_hurdle_matches_entry() -> None:
    result = valuation.sensitivity(20, 0.05, 0.01, 5)
    mid = result["scenarios"]["中性"]
    assert mid["entry"] * 1.05**5 == pytest.approx(20 * (1 + mid["cagr"]) ** 5)
    assert (1 + result["implied_growth"]) ** 5 * 18 == pytest.approx(20 * 1.05**5)
    with pytest.raises(ValueError):
        valuation.sensitivity(20, -0.1, 0.01, 5)


def test_archive_scores_once_and_never_replaces(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger"
    dates = pd.date_range(end="2025-05-02", periods=70, freq="W-FRI")
    history = {str(d.date()): 3.0 for d in dates}
    series(tmp_path, monitor.CREDIT.code, history)
    initial = credit.archive(NOW, 0.4, ledger=ledger, root=tmp_path)
    path = next(ledger.glob("*.json"))
    original = path.read_bytes()
    os.utime(path, (NOW.timestamp(), NOW.timestamp()))
    assert credit.archive(NOW, 0.2, ledger=ledger, root=tmp_path) == initial
    assert initial["current"]["due"] == "2025-06-02"
    later = NOW + timedelta(days=35)
    series(
        tmp_path,
        monitor.CREDIT.code,
        history | {"2025-06-03": 3.5, "2025-06-04": 2},
        later,
    )
    result = credit.archive(later, ledger=ledger, root=tmp_path)
    assert result["scored"] == 1
    assert result["brier"] == pytest.approx(0.36)
    assert path.read_bytes() == original
    for p in ledger.glob("*.json"):
        os.utime(p, (later.timestamp(), later.timestamp()))
    assert credit.archive(later, ledger=ledger, root=tmp_path) == result
    assert len(list(ledger.glob("*-score.json"))) == 1


def test_unobserved_event_is_not_a_negative() -> None:
    values = pd.Series([1.0], index=pd.to_datetime(["2025-06-11"]))
    assert credit.resolve({"due": "2025-06-02"}, values) is None


def plan() -> dict:
    return {
        "as_of": "2020-12-31",
        "source": "synthetic",
        "financial_assets": {"CNY": 200, "HKD": 12, "USD": None},
        "debt": 0,
        "annual_cny": {"parents": 3, "self": 4, "pension": 1, "net_rent": 2},
        "verified_periods": [],
    }


def test_review_never_assumes_all_assets_are_available() -> None:
    data = plan()
    data["confirmed"] = {"CNY": {"reserve": 25, "long_term": 50}}
    s = household.review(data, NOW.date(), ("2025-05-02", 0.5))
    assert s["funds"]["CNY"] == {"total": 200, "reserve": 25, "long_term": 50}
    assert s["funds"]["HKD"]["long_term"] is None
    assert "USD" not in s["funds"]
    assert s["net"] == 0 and s["half_rent_net"] == -1
    assert s["hkd_budget"] == 8
    data["confirmed"]["CNY"]["long_term"] = 180
    with pytest.raises(ValueError):
        household.review(data, NOW.date(), None)


def test_review_without_fx_and_missing_balance_update() -> None:
    data = plan()
    s = household.review(data, NOW.date(), None)
    assert "hkd_budget" not in s
    report = household.render(s, s, NOW)
    assert "没有新的余额记录" in report and "待核实" in report
    assert "退休" not in report
    with pytest.raises(ValueError):
        household.review(data, NOW.date(), ("2030-01-01", 0.5))


def test_real_returns_and_external_flow_guard() -> None:
    period = {
        "start": "2025-01-01",
        "end": "2025-04-01",
        "currency": "USD",
        "external_flows": 0,
        "opening": 10,
        "closing": 12,
        "unbooked_costs": 1,
        "start_cny_per_unit": 6,
        "end_cny_per_unit": 5,
        "cpi_change": 0.1,
    }
    result = household.actual_return(period, NOW.date())
    assert result["real_cny"] == pytest.approx(5 / 6 - 1)
    with pytest.raises(ValueError):
        household.actual_return(period | {"external_flows": 1}, NOW.date())
    with pytest.raises(ValueError):
        household.actual_return(period, date(2025, 3, 31))


def test_git_privacy_and_append_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ignore = Path(".gitignore").read_text()
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    Path(".gitignore").write_text(ignore)
    Path("data").mkdir()
    folder = archive.private_dir("household")
    stamp = datetime.now(UTC)
    path = archive.publish(folder, "household", stamp, {"x": 1}, "sample")
    assert path.stat().st_mode & 0o077 == 0
    assert path.parent.stat().st_mode & 0o077 == 0
    assert "data/private" not in subprocess.check_output(
        ["git", "status", "--porcelain", "-uall"], text=True
    )
    assert subprocess.check_output(
        ["git", "check-ignore", str(path), "copy.private.md"], text=True
    ).splitlines() == [str(path), "copy.private.md"]
    with pytest.raises(OSError):
        archive.publish(folder, "household", stamp, {"x": 2}, "overwrite")
    assert path.read_text().strip() == "sample"
    # Simulate a checkout where private files were already tracked before ignore rules.
    Path(".gitignore").write_text("")
    subprocess.run(["git", "add", str(path)], check=True)
    Path(".gitignore").write_text(ignore)
    with pytest.raises(PermissionError):
        archive.private_dir("household")


def test_boundary_is_shanghai_calendar() -> None:
    assert long_term.periods(datetime(2025, 6, 30, 16, tzinfo=UTC)) == {
        "month": "2025-07",
        "quarter": "2025Q3",
        "half": "2025H2",
    }


def test_forward_pe_ranks_ignore_same_week_and_ticker_reuse() -> None:
    rows = {"X.US": {"day": "2026-01-06", "source_id": "A", "pe": 30, "stale": False}}
    previous = {
        "A": {
            d.strftime("%G-W%V"): 20
            for d in pd.date_range(end="2025-12-30", periods=52, freq="W-TUE")
        }
    }
    history = monitor.weekly_valuations(rows, previous)
    assert rows["X.US"]["rank"] == 100
    rows["X.US"].update(day="2026-01-07", pe=15)
    assert len(monitor.weekly_valuations(rows, history)["A"]) == 53
    assert rows["X.US"]["rank"] == 0
    rows["X.US"].update(source_id="B")
    monitor.weekly_valuations(rows, history)
    assert rows["X.US"]["rank"] is None


def test_dividend_case_irr_and_growth_roundtrip() -> None:
    # Stable earnings and terminal PE at the entry multiple imply IRR = dividend yield.
    case = valuation.dividend_case(50, 5, 0, 0.6, 10, 10, 0.06)
    assert case["entry"] == pytest.approx(50)
    assert case["irr"] == pytest.approx(0.06)
    assert case["implied_growth"] == pytest.approx(0)
    with pytest.raises(ValueError):
        valuation.dividend_case(50, 5, 0, 1.5, 10, 10, 0.06)


def test_preview_cli_never_starts_a_job(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    shutil.copy(".gitignore", tmp_path)
    (tmp_path / "jobs").mkdir()
    script = shutil.copy("jobs/long_term.sh", tmp_path / "jobs")
    (tmp_path / ".venv").symlink_to(sys.prefix, target_is_directory=True)
    env = dict(os.environ, PYTHONPATH=str(Path.cwd()))
    for var in ("INDEXONE_API_KEY", "TUSHARE_TOKEN"):
        env.pop(var, None)
    for args in (["--preview"], ["--preview", "--sync"], ["--full", "--preview"]):
        result = subprocess.run(
            [script, *args],
            check=False,
            cwd=tmp_path,
            capture_output=True,
            text=True,
            env=env,
        )
        if len(args) == 1:
            assert result.returncode == 0, result.stderr
            assert json.loads(result.stdout) == []
        else:
            assert result.returncode == 2
        assert not (tmp_path / "data").exists()
        assert not (tmp_path / "ledger").exists()


def test_offline_job_keeps_household_out_of_research_and_skips_duplicate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = Path.cwd()
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    (tmp_path / ".gitignore").write_text((root / ".gitignore").read_text())
    (tmp_path / "data").mkdir()
    folder = archive.private_dir("household")
    public = archive.private_dir("research")
    local = plan() | {"source": "TEST_SECRET", "ownership": "synthetic"}
    (folder / "plan.private.json").write_text(json.dumps(local))
    (public / "universe.private.json").write_text(
        json.dumps(
            {
                "as_of": "2020-01-01",
                "groups": {"sample": {"NOTFOUND.US": "sample"}},
                "manual": [],
                "cautions": "synthetic",
            }
        )
    )
    day = datetime.now(UTC) - timedelta(days=9)
    for name, rate in (("DEXCHUS", 6), ("DEXHKUS", 8)):
        series(pit.DATA, name, {str(day.date()): rate}, day)
    # An unrelated archived analysis must not suppress this period's first finance review.
    archive.publish(
        folder, "household", datetime.now(UTC), {"legacy": True}, "previous"
    )
    generated = household.run(due_only=True)
    assert generated and "TEST_SECRET" in generated.read_text()
    assert generated.parent.name.endswith("-finance")
    assert "退休" not in generated.read_text()
    assert household.run(due_only=True) is None
    report = long_term.run(False, None)
    assert "无有效行情" in report.read_text()
    missing = next(
        line for line in report.read_text().splitlines() if "尚未取得行情" in line
    )
    assert all(s in missing for s in ("2800.HK", "3033.HK", "3110.HK"))
    assert "TEST_SECRET" not in report.read_text()
    snapshot = pit.local_record(
        report.parent / "snapshot.private.json", datetime.now(UTC)
    )
    assert snapshot["quarterly"] and snapshot["monthly"]
    assert "TEST_SECRET" not in json.dumps(snapshot)

    # Next run in the same month, new immutable snapshot; no new monthly or quarterly packet.
    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(seconds=2)

    monkeypatch.setattr(long_term, "datetime", Later)
    again = long_term.run(False, None)
    next_snapshot = pit.local_record(
        again.parent / "snapshot.private.json", Later.now(UTC)
    )
    assert not next_snapshot["monthly"] and not next_snapshot["quarterly"]
    assert again != report and report.exists()

    analysis = report.with_name("analysis.private.md")
    analysis.write_text("synthetic")
    packets = long_term.preview()
    assert [item["report"] for item in packets] == [str(again), str(report)]
    assert [item["analysis"] for item in packets] == [None, str(analysis)]
    assert [item["monthly"] for item in packets] == [False, True]
    assert "TEST_SECRET" not in json.dumps(packets)
    again.with_name("analysis.private.md").symlink_to(generated.resolve())
    with pytest.raises(PermissionError):
        long_term.preview()
