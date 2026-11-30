"""Download IndexOne company fundamentals into versioned local files.

Each run fetches the full statement history of every common stock in the market's cleaned
instrument list and stores it as one immutable vintage::

    data/market/<market>/fundamentals/<view>/<fetched_at %Y%m%dT%H%M%SZ>.parquet
    data/market/<market>/fundamentals/<view>/fetch.jsonl   # one line per run

A new vintage is written only when the content differs from the latest one, so restatements
and late filings stay visible while repeated runs add nothing. Vintages are never modified.

The default view is ``ttm``: income-statement and cash-flow items summed over the trailing four
quarters, balance-sheet items at the period end. Each row carries ``available_date``, IndexOne's
first day the statement can be used (the day after the filing date when known, else a researched
date, else the period end plus the market's usual lag). `finqc.features.pit.fundamentals` reads
these files and applies that date. Values are IndexOne's current figures for each period, so a
later restatement is not separated from the original filing (see docs/stock-factors.md).

Usage (from the repository root, with ``INDEXONE_API_KEY`` in the environment)::

    python -m finqc.ingest.fundamentals                    # US, ttm
    python -m finqc.ingest.fundamentals --market hk --view quarterly
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from trademaster.data.indexone_client import IndexOneClient

DATA = Path("data")
STAMP = "%Y%m%dT%H%M%SZ"
VIEWS = ("ttm", "quarterly", "annual")
BATCH = 500  # Securities per request; a full history is ~100 rows each.

KEYS = {  # IndexOne field -> local column
    "id": "source_id",
    "symbol": "symbol",
    "date": "period_end",
    "fiscalYear": "fiscal_year",
    "period": "period",
    "reportedCurrency": "currency",
    "filingDate": "filing_date",
    "availableDate": "available_date",
}
VALUES = {
    "revenue": "revenue",
    "grossProfit": "gross_profit",
    "operatingIncome": "operating_income",
    "ebit": "ebit",
    "netIncome": "net_income",
    "operatingCashFlow": "operating_cash_flow",
    "freeCashFlow": "free_cash_flow",
    "totalAssets": "total_assets",
    "totalLiabilities": "total_liabilities",
    "totalStockholdersEquity": "book_equity",
    "totalDebt": "total_debt",
    "cashAndShortTermInvestments": "cash",
    "weightedAverageShsOut": "shares",
}
DATES = ("period_end", "filing_date", "available_date")


def security_ids(market: str, root: Path = DATA) -> list[str]:
    """IndexOne ids of every common stock in the market's cleaned instrument list."""
    path = root / "market" / market / "clean" / "instruments.parquet"
    relation = duckdb.sql(
        f"SELECT DISTINCT source_id FROM read_parquet('{path}') "
        "WHERE security_type = 'Common Stock' AND source_id IS NOT NULL ORDER BY 1"
    )
    assert relation is not None
    rows = relation.fetchall()
    return [r[0] for r in rows]


def normalize(table: pa.Table) -> pd.DataFrame:
    """IndexOne columns -> local names and types; one row per (source_id, period_end)."""
    frame = table.to_pandas().rename(columns={**KEYS, **VALUES})
    for column in DATES:
        frame[column] = pd.to_datetime(frame[column], errors="coerce").dt.date
    for column in VALUES.values():
        frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("float64")
    frame = frame.dropna(subset=["source_id", "period_end", "available_date"])
    frame = frame.sort_values(["source_id", "period_end", "available_date"])
    frame = frame.drop_duplicates(["source_id", "period_end"], keep="first")
    return frame[[*KEYS.values(), *VALUES.values()]].reset_index(drop=True)


def fetch(
    client: Any, ids: Sequence[str], view: str, batch: int = BATCH
) -> pd.DataFrame:
    parts: list[pd.DataFrame] = []
    fields = (*KEYS, *VALUES)
    for start in range(0, len(ids), batch):
        chunk = list(ids[start : start + batch])
        table = client.query(
            "fundamentals",
            params={
                "storage_type": view,
                "filters": [{"field": "id", "operator": "in", "value": chunk}],
            },
            fields=fields,
        )
        parts.append(normalize(table))
        print(
            f"  {start + len(chunk)}/{len(ids)} securities, {table.num_rows} rows",
            flush=True,
        )
    if not parts:
        return normalize(pa.table({f: pa.array([], pa.string()) for f in fields}))
    return pd.concat(parts, ignore_index=True)


def content_hash(frame: pd.DataFrame) -> str:
    return hashlib.sha256(
        pd.util.hash_pandas_object(frame, index=False).to_numpy().tobytes()
    ).hexdigest()


def vintages(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.parquet"))


def store(folder: Path, frame: pd.DataFrame, fetched: datetime) -> Path | None:
    """Write `frame` as a new vintage unless it equals the latest one."""
    folder.mkdir(parents=True, exist_ok=True)
    digest = content_hash(frame)
    existing = vintages(folder)
    latest = content_hash(pd.read_parquet(existing[-1])) if existing else None
    path = None
    if digest != latest:
        path = folder / f"{fetched.strftime(STAMP)}.parquet"
        temporary = path.with_suffix(".tmp")
        pq.write_table(pa.Table.from_pandas(frame, preserve_index=False), temporary)
        temporary.rename(path)
    return path


def run(market: str, view: str, root: Path = DATA, client: Any = None) -> Path | None:
    ids = security_ids(market, root)
    client = client or IndexOneClient.from_environment(timeout=120)
    fetched = datetime.now(UTC)
    started = time.monotonic()
    print(f"{market} {view}: {len(ids)} securities")
    frame = fetch(client, ids, view)
    folder = root / "market" / market / "fundamentals" / view
    path = store(folder, frame, fetched)
    record = {
        "fetched_at": fetched.strftime(STAMP),
        "view": view,
        "securities_requested": len(ids),
        "securities_returned": int(frame["source_id"].nunique()),
        "rows": len(frame),
        "sha256": content_hash(frame),
        "vintage": path.name if path else None,
        "seconds": round(time.monotonic() - started, 1),
    }
    with (folder / "fetch.jsonl").open("a") as log:
        log.write(json.dumps(record) + "\n")
    print(json.dumps(record))
    return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--market", choices=("us", "hk"), default="us")
    parser.add_argument("--view", choices=VIEWS, default="ttm")
    parser.add_argument("--root", type=Path, default=DATA)
    args = parser.parse_args(argv)
    run(args.market, args.view, args.root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
