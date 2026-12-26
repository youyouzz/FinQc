"""Download Hong Kong equity daily history into the local data root.

Prices come from IndexOne (raw, split-adjusted and fully adjusted EOD); see `finqc.ingest.indexone`.
Tushare supplies reference data that IndexOne lacks: board-lot sizes (`trade_unit`), the full
delisting list, and the HKEX trading calendar. FINQC_HK_FUNDS=1 admits registered HKD
funds. Verify coverage in an isolated root first: recorded ids stay in daily updates.

Usage (TUSHARE_TOKEN and INDEXONE_API_KEY in the environment):

    python -m finqc.ingest.hk --root data/market/hk            # full run / resume
    python -m finqc.ingest.hk --root data/market/hk --limit 5  # dry run on five securities
    python -m finqc.ingest.hk --root data/market/hk --summary  # status only, no network
    python -m finqc.ingest.hk --root data/market/hk --update   # daily incremental update
    python -m finqc.ingest.hk --root data/market/hk --shard 0/3 --skip-reference  # one of 3 parallel workers
"""

from __future__ import annotations

import os
import tomllib
from collections import Counter
from importlib import resources
from pathlib import Path
from typing import Any

import pyarrow as pa
from trademaster.data import IndexOneDataSource

from finqc.ingest.indexone import cli, log, save_reference, securities, tushare_calendar

SECURITY_TYPES = ("Common Stock", "REIT", "Equity")


def fetch_reference(root: Path, config: dict[str, str]) -> None:
    import tushare as ts  # imported lazily: only the reference step needs it

    pro = ts.pro_api(os.environ["TUSHARE_TOKEN"])
    frames = [pro.query("hk_basic", list_status=s) for s in ("L", "D", "P")]
    basic = pa.concat_tables(
        [pa.Table.from_pandas(f, preserve_index=False) for f in frames if len(f)],
        promote_options="default",
    )
    calendar = tushare_calendar(pro, "hk_tradecal", config)
    for name, table in (("hk_basic", basic), ("hk_tradecal", calendar)):
        log(
            step="reference",
            dataset=name,
            rows=table.num_rows,
            path=str(save_reference(root, name, table)),
        )


def _fund_symbols() -> set[str]:
    # Read only the public configuration. Ingest must not import the features layer.
    path = resources.files("finqc").joinpath("features", "instruments.toml")
    groups = tomllib.loads(path.read_text("utf-8"))["funds"]
    return {s for g in groups.values() for s in g["symbols"] if s.endswith(".HK")}


def universe(source: IndexOneDataSource) -> list[dict[str, Any]]:
    listed = securities(source, ["XHKG"])
    rows = [r for r in listed if r["security_type"] in SECURITY_TYPES]
    if os.environ.get("FINQC_HK_FUNDS") == "1":
        registered = _fund_symbols()
        funds = [
            r
            for r in listed
            if r["security_type"] == "Mutual Fund"
            and r["currency"] == "HKD"
            and r["mic"] == "XHKG"
            and r["symbol"] in registered
        ]
        # Do not add another id under a reused or ambiguous ticker.
        counts = Counter(r["symbol"] for r in rows + funds)
        rows.extend(r for r in funds if counts[r["symbol"]] == 1)
    return sorted(rows, key=lambda r: r["id"])


if __name__ == "__main__":
    cli(__doc__, "data/market/hk", universe, fetch_reference, "hk")
