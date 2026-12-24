"""Southbound net buying: HKD throughout, trading-day gaps, publication and versions."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from finqc.features import macro_position_cnhk as cnhk
from finqc.features import pit
from finqc.features.macro_position import Context, Obs, Reading, read_factor
from finqc.ingest import macro

FACTOR = next(f for f in cnhk.FACTOR_SET.factors if f.id == "mp_hk_mkt_southbound")
DAYS = pd.bdate_range("2022-01-03", "2024-12-31")
MCAP = 3e13


def _store(root: Path, flow: pd.Series, stamp: str = "20250101T000000Z") -> None:
    folder = root / "macro" / "eastmoney_hsgt" / "southbound_net"
    folder.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame({"date": flow.index.date, "value": flow.to_numpy(dtype=float)})
    macro.write_vintage(folder / f"{stamp}.parquet", frame)


def _read(root: Path, asof: str) -> Reading:
    def market(value: float):  # both markets open on every business day
        def load(when: pd.Timestamp) -> Obs:
            days = DAYS[DAYS <= when]
            return Obs(pd.Series(value, index=days), pd.Series(days, index=days), "D")

        return load

    loaders = {"hk_mcap": market(MCAP), "cn_circ_mv": market(5e13)}
    return read_factor(FACTOR, Context(cnhk.FACTOR_SET.inputs, asof, root=root, loaders=loaders))


def test_ratio_is_hkd_over_hkd_across_the_2024_disclosure_change(tmp_path: Path) -> None:
    _store(tmp_path, pd.Series(3000.0, index=DAYS))
    reading = _read(tmp_path, "2024-12-31")
    expected = 20 * 3000.0 * 1e6 / MCAP * 100  # no exchange rate anywhere
    assert reading.value == pytest.approx(expected)
    assert reading.history["2024-01-31":].to_numpy() == pytest.approx(expected)


def test_a_missing_trading_day_is_not_bridged(tmp_path: Path) -> None:
    flow = pd.Series(np.arange(len(DAYS), dtype=float), index=DAYS)
    _store(tmp_path, flow.drop(pd.Timestamp("2024-06-12")))
    # The last sum without the hole stays, under its own date, and turns stale.
    early, late = _read(tmp_path, "2024-06-14"), _read(tmp_path, "2024-06-28")
    assert early.data_date == late.data_date == "2024-06-11"
    assert not early.stale and late.stale
    assert np.isnan(late.history.get(pd.Timestamp("2024-06-28"), np.nan))
    after = _read(tmp_path, "2024-07-10")  # 20 complete days since the hole
    assert after.data_date == "2024-07-10"
    assert after.value == pytest.approx(flow["2024-06-13":"2024-07-10"].sum() * 1e8 / MCAP)


def test_closures_ahead_of_holidays_before_2023_are_not_gaps(tmp_path: Path) -> None:
    flow = pd.Series(1.0, index=DAYS).drop(pd.to_datetime(["2022-09-08", "2022-09-09"]))
    _store(tmp_path, flow)
    assert _read(tmp_path, "2022-09-15").data_date == "2022-09-15"


def test_history_does_not_change_when_later_data_arrives(tmp_path: Path) -> None:
    flow = pd.Series(np.random.default_rng(3).normal(1000, 3000, len(DAYS)), index=DAYS)
    flow = flow.drop(pd.Timestamp("2024-03-28"))
    _store(tmp_path / "full", flow)
    _store(tmp_path / "cut", flow[:"2024-04-30"])
    full, cut = _read(tmp_path / "full", "2024-12-31"), _read(tmp_path / "cut", "2024-04-30")
    pd.testing.assert_series_equal(full.history[:"2024-03-31"], cut.history)


def test_released_uses_only_the_version_already_fetched(tmp_path: Path) -> None:
    flow = pd.Series(1.0, index=DAYS[-5:])
    _store(tmp_path, flow[:-1], "20241231T040000Z")  # noon in Hong Kong: today not posted yet
    _store(tmp_path, flow * 2, "20241231T120000Z")

    def read(hour: int) -> pd.Series:
        when = datetime(2024, 12, 31, hour, tzinfo=UTC)
        return pit.released("eastmoney_hsgt", "southbound_net", pit.Release("D", 0), when,
                            root=tmp_path)

    assert read(8).to_dict() == flow[:-1].to_dict()
    assert read(13).to_dict() == (flow * 2).to_dict()
    with pytest.raises(FileNotFoundError):
        read(3)
