"""Every regional loader uses the selected root, even on repeated in-process reports."""

from pathlib import Path

import pandas as pd
import pytest

from finqc.features import macro_position as mp
from finqc.features import macro_position_cnhk as cnhk
from finqc.features import macro_position_intl as intl
from finqc.features import macro_position_us as us
from finqc.features import pit


def test_switch_roots_without_reusing_aggregates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = tmp_path / "one", tmp_path / "two"
    dates = pd.to_datetime(["2026-01-01", "2026-01-02"])
    roots: list[Path] = []
    values = {a: 1.0, b: 2.0}

    def close(market, symbol, *, root):
        assert market == "us" and symbol.endswith(".US")
        return pd.Series([values[root], 999], index=dates)

    def aggregate(*, root):
        roots.append(root)
        return pd.DataFrame(
            {
                k: [values[root], 999]
                for k in ("breadth200", "turnover", "circ_mv", "market_cap")
            },
            index=dates,
        )

    monkeypatch.setattr(pit, "close", close)
    monkeypatch.setattr(pit, "cn_market_daily", aggregate)
    monkeypatch.setattr(pit, "hk_market_daily", aggregate)
    loaders = us.LOADERS | intl.LOADERS | cnhk.LOADERS
    for root in (a, b, a):
        ctx = mp.Context((), "2026-01-01", root=root, loaders=loaders)
        for key in loaders:
            assert list(ctx.obs(key).values) == [values[root]]
    assert roots == [a, a, b, b, a, a]


def test_missing_local_input_never_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def close(market, symbol, *, root=pit.DATA):
        assert root == tmp_path
        raise FileNotFoundError("no market data")

    monkeypatch.setattr(pit, "close", close)
    ctx = mp.Context((), "2026-01-01", root=tmp_path, loaders=us.LOADERS)
    with pytest.raises(mp.MissingInput):
        ctx.obs("spy")
