from __future__ import annotations

import json
import shutil
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from finqc.monitor import freshness, report, state, telegram
from finqc.monitor.__main__ import run
from finqc.strategies import regime

DAYS = pd.bdate_range("2023-01-02", periods=720)
STAMP = "20260101T000000Z"


def _write(path: Path, columns: dict[str, list[object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table(columns), path)


def _spy_path(n: int) -> list[float]:
    """Flat at 100, then three probe sessions: 98 (gap ~-2%), 99.5 (~-0.5%), 102 (~+2%)."""
    return [100.0] * (n - 3) + [98.0, 99.5, 102.0]


def _make_data(root: Path) -> None:
    n = len(DAYS)
    ymd = [d.strftime("%Y%m%d") for d in DAYS]
    rng = np.random.default_rng(7)
    spy = _spy_path(n)
    qqq = list(100 * np.cumprod(1 + rng.normal(0.0005, 0.01, n)))
    rsp = [s * 0.5 for s in spy]
    rows: dict[str, list[object]] = {
        "symbol": [], "session": [], "adj_close": [], "adj_imprecise": [],
        "close": [], "price_imprecise": [],
    }  # fmt: skip
    for symbol, values in (("SPY.US", spy), ("QQQ.US", qqq), ("RSP.US", rsp)):
        for day, value in zip(DAYS, values, strict=True):
            rows["symbol"].append(symbol)
            rows["session"].append(day.date())
            rows["adj_close"].append(float(value))
            rows["adj_imprecise"].append(False)
            rows["close"].append(float(value))
            rows["price_imprecise"].append(False)
    _write(root / "market/us/clean/daily.parquet", rows)
    _write(
        root / "market/us/tushare/us_tradecal/cal.parquet",
        {"cal_date": ymd, "is_open": [1] * n},
    )
    _write(
        root / "market/cn/full-a/raw/trade_cal/cal.parquet",
        {"cal_date": ymd, "is_open": [1] * n, "exchange": ["SSE"] * n},
    )
    csi = list(4000 * np.cumprod(1 + rng.normal(0, 0.01, n)))
    _write(
        root / "market/cn/full-a/raw/index_daily/idx.parquet",
        {"ts_code": ["000300.SH"] * n, "trade_date": ymd, "close": csi},
    )
    dates = [d.date() for d in DAYS]
    macro = root / "macro"
    _write(macro / f"fred/VIXCLS/{STAMP}.parquet", {"date": dates, "value": [18.0] * n})
    _write(
        macro / f"fred/BAMLH0A0HYM2/{STAMP}.parquet",
        {"date": dates, "value": [3.0] * n},
    )
    _write(macro / f"fred/T10Y3M/{STAMP}.parquet", {"date": dates, "value": [0.5] * n})
    pe = list(12 + np.cumsum(rng.normal(0, 0.05, n)))
    for code in ("000300", "000922"):
        _write(
            macro / f"csindex/{code}/{STAMP}.parquet",
            {"date": dates, "close": csi, "pe": pe},
        )
    _write(
        macro / f"eastmoney/treasury_yields/{STAMP}.parquet",
        {"date": dates, "cn2y": [1.5] * n, "cn10y": [2.0] * n, "us10y": [4.0] * n},
    )


def _at(day: pd.Timestamp) -> datetime:
    """End of the New York day: both markets' sessions on `day` have closed."""
    return datetime.combine(day.date(), time(23, 59), ZoneInfo("America/New_York"))


@pytest.fixture
def root(tmp_path: Path) -> Path:
    _make_data(tmp_path)
    return tmp_path


def _spy(market: state.MarketState) -> state.IndexState:
    return next(i for i in market.us.indices if i.symbol == "SPY.US")


def test_build_computes_us_and_cn_state(root: Path) -> None:
    market = state.build(root=root, now=_at(DAYS[-3]))
    spy = _spy(market)
    assert market.us.session == DAYS[-3].date()
    assert spy.close.value == pytest.approx(98.0)
    assert spy.ma200_gap.value == pytest.approx(98.0 / 99.99 - 1, abs=1e-3)
    assert regime.BELOW_MA200 in spy.alerts
    assert spy.advice == "wait"
    assert market.us.vix.value == pytest.approx(18.0)
    assert market.us.vix_label == "normal"
    # FRED is cut at the US session, so its latest date is that session.
    assert market.us.vix.date == DAYS[-3].date()
    csi300, dividend = market.cn.valuations
    assert csi300.version == "csi300_valuation@2" and dividend.eps_ratio is None
    assert csi300.target is not None and csi300.signal_date is not None
    assert market.versions["us_regime"] == "us_regime@1"
    assert "ma_gap@1" in market.features
    assert not market.missing


def test_alert_hysteresis_across_runs_and_same_day_rerun(root: Path) -> None:
    log = root / "runs/monitor/alerts.jsonl"
    run(root, _at(DAYS[-3]), DAYS[-3].date(), push=False)  # 98: enters below the band
    run(
        root, _at(DAYS[-3]), DAYS[-3].date(), push=False
    )  # same session again: no new lines
    entries = [json.loads(line) for line in log.read_text().splitlines()]
    assert [
        (e["symbol"], e["entered"]) for e in entries if e["symbol"] == "SPY.US"
    ] == [("SPY.US", [regime.BELOW_MA200])]
    count = len(entries)

    run(
        root, _at(DAYS[-2]), DAYS[-2].date(), push=False
    )  # 99.5: inside the band, stays on
    assert len(log.read_text().splitlines()) == count
    saved = json.loads((root / "runs/monitor/alerts.json").read_text())
    assert regime.BELOW_MA200 in saved["active"]["SPY.US"]

    path = run(
        root, _at(DAYS[-1]), DAYS[-1].date(), push=False
    )  # 102: above +band, cleared
    last = json.loads(log.read_text().splitlines()[-1])
    assert last["symbol"] == "SPY.US" and last["cleared"] == [regime.BELOW_MA200]
    assert "🟢 解除：SPY 跌破 200 日均线" in path.read_text()


def test_historical_rerun_leaves_state_alone(root: Path) -> None:
    run(root, _at(DAYS[-1]), DAYS[-1].date(), push=False)
    saved = (root / "runs/monitor/alerts.json").read_text()
    run(root, _at(DAYS[-3]), DAYS[-3].date(), push=False)
    assert (root / "runs/monitor/alerts.json").read_text() == saved


def test_missing_macro_degrades(root: Path) -> None:
    shutil.rmtree(root / "macro")
    market = state.build(root=root, now=_at(DAYS[-3]))
    assert market.us.vix.value is None and market.us.vix_label is None
    assert all(v.target is None for v in market.cn.valuations)
    assert any("VIXCLS" in m for m in market.missing)
    assert regime.BELOW_MA200 in _spy(market).alerts  # Price-based alerts still work.
    text = report.render(market, DAYS[-3].date(), [], report.warnings_for(market))
    assert "数据缺失" in text
    assert "⚠️ 数据未更新：VIX（FRED VIXCLS） 最新 无数据" in text


def test_stale_data_is_flagged(root: Path) -> None:
    later = DAYS[-1] + pd.offsets.BDay(5)
    market = state.build(root=root, now=_at(later))
    warnings = report.warnings_for(market)
    assert any("美股行情 SPY.US" in w for w in warnings)
    assert any("按工作日估算" in w for w in warnings)  # Past the calendar's last date.
    fresh = report.warnings_for(state.build(root=root, now=_at(DAYS[-1])))
    assert not [w for w in fresh if w.startswith("⚠️")]


def test_publication_lag_allows_one_session(root: Path) -> None:
    check = freshness.check("x", "us", DAYS[-2].date(), _at(DAYS[-1]), lag=1, root=root)
    assert not check.stale
    assert freshness.check("x", "us", DAYS[-2].date(), _at(DAYS[-1]), root=root).stale


def test_report_sections(root: Path) -> None:
    market = state.build(root=root, now=_at(DAYS[-3]))
    text = report.render(market, date(2026, 1, 1), [], report.warnings_for(market))
    for heading in (
        "# FinQc 市场日报 · 2026-01-01",
        "## 美股 · 指数状态",
        "## 美股 · 市场环境",
        "## 综合风险：需留意",
        "## 美股建议",
        "### 沪深300 估值分档",
        "### 中证红利 估值分档（候选，尚未采用）",
        "us_regime@1",
    ):
        assert heading in text
    assert "SPY 跌破 200 日均线" in text


def test_telegram_skips_without_config(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("FINQC_TELEGRAM_TOKEN", raising=False)
    monkeypatch.delenv("FINQC_TELEGRAM_CHAT_ID", raising=False)

    def fail(*args: object, **kwargs: object) -> None:
        raise AssertionError("no network without configuration")

    monkeypatch.setattr(telegram.requests, "post", fail)
    assert telegram.send("hello") is False
    assert "跳过" in capsys.readouterr().out


def test_telegram_splits_long_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    text = "".join(f"第 {i} 行：" + "x" * 90 + "\n" for i in range(200))
    chunks = telegram.split(text)
    assert len(chunks) > 1 and all(len(c) <= telegram.LIMIT for c in chunks)
    assert "".join(chunks) == text
    assert all(len(c) <= 10 for c in telegram.split("a" * 25, limit=10))

    sent: list[str] = []

    class Ok:
        ok = True
        status_code = 200

    def post(url: str, data: dict[str, str], timeout: float) -> Ok:
        sent.append(data["text"])
        return Ok()

    monkeypatch.setenv("FINQC_TELEGRAM_TOKEN", "test-token")
    monkeypatch.setenv("FINQC_TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(telegram.requests, "post", post)
    assert telegram.send(text) is True
    assert sent == chunks


def test_first_run_inside_band_keeps_alert_from_history(root: Path) -> None:
    # No saved state: the hysteresis is replayed from the data, so a close inside the band
    # (99.5) after a break below it (98) keeps the alert instead of reporting it cleared.
    path = run(root, _at(DAYS[-2]), DAYS[-2].date(), push=False)
    saved = json.loads((root / "runs/monitor/alerts.json").read_text())
    assert regime.BELOW_MA200 in saved["active"]["SPY.US"]
    assert "解除：SPY 跌破 200 日均线" not in path.read_text()
