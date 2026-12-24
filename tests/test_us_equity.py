"""The US backtest runner: run records keep their configuration hash.

The hash in a run directory's name covers the recorded params, overlay and risk settings. The
ledger and `docs/*/trials.csv` cite it, so code changes must leave the hashes below alone.
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from finqc.research import us_equity

VINTAGE = "20261130T144616Z"
SESSIONS = [
    d
    for d in (date(2015, 1, 1) + timedelta(days=i) for i in range(90))
    if d.weekday() < 5
]


class Saved(Exception):
    """Raised by the fake result with the run directory the runner chose."""


class FakeResult:
    def save(self, run_dir: Path) -> None:
        raise Saved(run_dir.name)


def config_hash(monkeypatch: pytest.MonkeyPatch, *options: str) -> str:
    """The configuration hash the command line gives, without running a backtest."""
    snapshot = SimpleNamespace(
        sessions=SESSIONS,
        next_session=SESSIONS[-1] + timedelta(days=3),
        snapshot_id="0" * 64,
    )

    def table(statements: Any) -> SimpleNamespace:
        return SimpleNamespace(vintage=f"{VINTAGE}.parquet", availability=statements)

    monkeypatch.setattr(us_equity.Snapshot, "open", lambda path: snapshot)
    monkeypatch.setattr(us_equity, "backtest", lambda *a, **k: FakeResult())
    monkeypatch.setattr(
        us_equity.pit, "fundamentals", lambda *a, **k: k["availability"]
    )
    monkeypatch.setattr(us_equity.fundamental_data, "FundamentalTable", table)
    monkeypatch.setattr(us_equity.factor_ic, "ic_history", lambda *a, **k: None)
    monkeypatch.setattr(us_equity.weighting, "schedule", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["us_equity", "snapshot", *options])
    with pytest.raises(Saved) as saved:
        us_equity.main()
    return str(saved.value).split("-")[2]


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ("", "a94416"),
        ("--strategy momentum", "050bc3"),
        ("--model combined", "d4fabd"),
        # The paper portfolio.
        ("--model combined --vol-target 0.15 --schedule daily_close", "7579eb"),
        ("--model combined_cluster", "c84a49"),
        ("--model combined_icw", "e9d961"),
        # R0e4, the replica of the S&P 500 the fundamental loop measured against.
        ("--strategy universe --universe 500 --weighting cap", "7c1afd"),
        (
            "--model combined --universe-skip 500 --weights reversal=0 --slippage-bp 20",
            "4e4035",
        ),
        (
            "--model combined --weighting cap --max-weight 0.1 --availability conservative@1 "
            + f"--fundamentals-vintage {VINTAGE}",
            "33f253",
        ),
    ],
)
def test_configuration_hashes_match_the_recorded_runs(
    options: str, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert config_hash(monkeypatch, *options.split()) == expected
