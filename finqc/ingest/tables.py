"""Load downloaded raw data into DuckDB work tables shared by the quality checks and cleaning rules.

Raw files are never modified. Work tables live in a scratch DuckDB file (by default under
`data/runs/qc/`), which can be deleted and rebuilt at any time.
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
from pathlib import Path

import duckdb

# Mac mini M6, 12 cores, 32GB, with daily apps using about 17-19GB. Measured on the full US clean
# rebuild (2026-12-14): 4GB/4 threads 108 s, peak RSS 5.5GB; 8GB/10 threads 59 s, peak 10.0GB;
# 12GB/10 threads 57 s, peak 13.7GB. Peak RSS runs about 2GB above the limit. Raise these through
# the environment when the daily apps are closed (night jobs), not in code.
MEMORY_LIMIT = os.environ.get("FINQC_DUCKDB_MEMORY", "8GB")
THREADS = int(os.environ.get("FINQC_DUCKDB_THREADS", "10"))


def connect(path: Path) -> duckdb.DuckDBPyConnection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute(f"SET memory_limit='{MEMORY_LIMIT}'")
    con.execute(f"SET threads={THREADS}")
    # A private spill directory per process: concurrent DuckDB processes sharing one temp directory
    # overwrite each other's spill files, which crashes them or silently corrupts query results.
    spill = path.parent / "tmp" / f"{path.stem}-{os.getpid()}"
    spill.mkdir(parents=True, exist_ok=True)
    atexit.register(shutil.rmtree, spill, ignore_errors=True)
    con.execute(f"SET temp_directory='{spill}'")
    con.execute("SET preserve_insertion_order=false")
    return con


def _files(root: Path, pattern: str) -> list[str]:
    files = sorted(str(p) for p in root.glob(pattern))
    if not files:
        raise FileNotFoundError(f"no files match {root / pattern}")
    return files


def last_indexone_update(root: Path) -> dict:
    path = root / "updates.jsonl"
    lines = path.read_text().splitlines() if path.exists() else []
    return json.loads(lines[-1]) if lines else {}


def indexone_window(root: Path) -> dict[str, str]:
    """The IndexOne market root's data window: `run.json` pins the full download, and every
    daily update that finished without failures (`updates.jsonl`) extends `end` to its `through`.
    `base_end` keeps the full download's end."""
    config: dict[str, str] = json.loads((root / "run.json").read_text())
    end = config["end"]
    updates = root / "updates.jsonl"
    if updates.exists():
        for line in updates.read_text().splitlines():
            record = json.loads(line)
            if not record.get("failures") and record.get("through", "") > end:
                end = record["through"]
    return {"start": config["start"], "end": end, "base_end": config["end"]}


def register_fetched(con: duckdb.DuckDBPyConnection, root: Path) -> None:
    """Create temp table `fetched(file, fetched_at)`: when each IndexOne evidence file under
    `root` was fetched, from every cache's `indexone.duckdb` catalog. Paths are spelled as
    `root.glob` spells them, matching `read_parquet(..., filename=true)` over `_files`."""
    files: list[str] = []
    stamps: list[str] = []
    for catalog in sorted(root.glob("indexone*/indexone.duckdb")):
        with duckdb.connect(str(catalog), read_only=True) as cat:
            rows = cat.execute(
                "SELECT relative_path, max(CAST(fetched_at AS VARCHAR)) "
                "FROM indexone_requests GROUP BY relative_path"
            ).fetchall()
        files.extend(str(catalog.parent / rel) for rel, _ in rows)
        stamps.extend(str(at) for _, at in rows)
    con.execute(
        "CREATE OR REPLACE TEMP TABLE fetched (file VARCHAR, fetched_at TIMESTAMPTZ)"
    )
    if files:
        con.execute(
            "INSERT INTO fetched SELECT unnest(?), CAST(unnest(?) AS TIMESTAMPTZ)",
            [files, stamps],
        )


# Several evidence files can hold the same (id, date): shard caches overlap a dry run, and daily
# updates re-fetch recent windows or whole histories after an adjustment change. The latest fetch
# wins; rows repeated inside one file stay for the `dedupe` rule. Files without a catalog entry
# (hand-made fixtures) rank last and tie among themselves by name.
LATEST_FETCH = (
    "rank() OVER (PARTITION BY {key} "
    "ORDER BY f.fetched_at DESC NULLS LAST, r.filename DESC) = 1"
)


def latest_eod_sql(files: list[str], where: str = "TRUE") -> str:
    """SQL reading IndexOne EOD rows with the latest fetch winning per (id, date)."""
    return f"""
        SELECT r.id, CAST(r.date AS DATE) AS d, r.open, r.high, r.low, r.close, r.volume,
               r.splitAdjClose AS sac, r.adjOpen AS ao, r.adjHigh AS ah, r.adjLow AS al,
               r.adjClose AS ac, r.marketCap AS mcap
        FROM read_parquet({files}, filename=true) r
        LEFT JOIN fetched f ON f.file = r.filename
        WHERE {where}
        QUALIFY {LATEST_FETCH.format(key="r.id, CAST(r.date AS DATE)")}
    """


def load_indexone(con: duckdb.DuckDBPyConnection, root: Path) -> dict[str, str]:
    """Create `eod`, `ref`, `cal` and `status` for an IndexOne market root (HK or US).

    Reads every cache under `indexone*/`: shard caches, the unsharded one a dry run writes and
    the daily-update cache, the latest fetch winning per (id, date) and per reference id.
    Returns the data window (`indexone_window`).
    """
    config = indexone_window(root)
    eod = _files(root, "indexone*/raw/indexone/i1_core_eod/*.parquet")
    ref = _files(root, "indexone*/raw/indexone/core_securities_reference/*.parquet")
    cal = _files(root, "tushare/*_tradecal/*.parquet")
    status = _files(root, "eod_status*.jsonl")
    start, end = config["start"], config["end"]
    register_fetched(con, root)
    con.execute(f"CREATE OR REPLACE TABLE eod AS {latest_eod_sql(eod)} ORDER BY id, d")
    con.execute(f"""
        CREATE OR REPLACE TABLE ref AS
        SELECT r.* EXCLUDE (filename)
        FROM read_parquet({ref}, filename=true, union_by_name=true) r
        LEFT JOIN fetched f ON f.file = r.filename
        QUALIFY row_number() OVER (
            PARTITION BY r.id ORDER BY f.fetched_at DESC NULLS LAST, r.filename DESC) = 1
    """)
    con.execute(f"""
        CREATE OR REPLACE TABLE cal AS
        SELECT DISTINCT strptime(cal_date, '%Y%m%d')::DATE AS d FROM read_parquet({cal})
        WHERE is_open = 1
          AND strptime(cal_date, '%Y%m%d')::DATE BETWEEN DATE '{start}' AND DATE '{end}'
        ORDER BY d
    """)
    con.execute(f"""
        CREATE OR REPLACE TABLE status AS
        SELECT * EXCLUDE (rn) FROM (
            SELECT *, row_number() OVER (PARTITION BY id ORDER BY "at" DESC) AS rn
            FROM read_json({status}, format='newline_delimited', columns={{
                id: 'VARCHAR', symbol: 'VARCHAR', status: 'VARCHAR', rows: 'BIGINT',
                "first": 'VARCHAR', "last": 'VARCHAR', "at": 'VARCHAR'}})
        ) WHERE rn = 1
    """)
    # Both QC and cleaning use the same admitted fund set. Keep raw evidence intact.
    excluded = last_indexone_update(root).get("hk_fund_excluded_ids", [])
    if excluded:
        for table in ("status", "eod"):
            con.execute(
                f"DELETE FROM {table} WHERE id IN (SELECT unnest(?))", [excluded]
            )
    return config


def load_tushare_cn(con: duckdb.DuckDBPyConnection, raw: Path) -> None:
    """Create `cal`, `basic`, `d` (daily joined with adj_factor, stk_limit, daily_basic), `adj`
    and `susp` for the A-share Tushare raw store. Financial tables are read in place."""

    def scan(dataset: str) -> str:
        return tushare_scan(raw, dataset)

    con.execute(f"""
        CREATE OR REPLACE TABLE cal AS
        SELECT DISTINCT strptime(cal_date, '%Y%m%d')::DATE AS dt FROM {scan("trade_cal")}
        WHERE is_open = 1 AND exchange = 'SSE'
          AND strptime(cal_date, '%Y%m%d')::DATE <= (
              SELECT max(strptime(trade_date, '%Y%m%d')::DATE) FROM {scan("daily")})
          AND strptime(cal_date, '%Y%m%d')::DATE >= (
              SELECT min(strptime(trade_date, '%Y%m%d')::DATE) FROM {scan("daily")})
        ORDER BY dt
    """)
    con.execute(f"CREATE OR REPLACE TABLE basic AS SELECT * FROM {scan('stock_basic')}")
    con.execute(f"""
        CREATE OR REPLACE TABLE d AS
        SELECT a.ts_code, strptime(a.trade_date, '%Y%m%d')::DATE AS dt,
               a.open, a.high, a.low, a.close, a.pre_close, a.vol, a.amount,
               f.adj_factor, l.up_limit, l.down_limit, b.total_mv, b.turnover_rate
        FROM {scan("daily")} a
        LEFT JOIN {scan("adj_factor")} f USING (ts_code, trade_date)
        LEFT JOIN {scan("stk_limit")} l USING (ts_code, trade_date)
        LEFT JOIN {scan("daily_basic")} b USING (ts_code, trade_date)
        ORDER BY ts_code, dt
    """)
    con.execute(f"""
        CREATE OR REPLACE TABLE adj AS
        SELECT ts_code, strptime(trade_date, '%Y%m%d')::DATE AS dt, adj_factor
        FROM {scan("adj_factor")}
    """)
    con.execute(f"""
        CREATE OR REPLACE TABLE susp AS
        SELECT ts_code, strptime(trade_date, '%Y%m%d')::DATE AS dt, suspend_type, suspend_timing
        FROM {scan("suspend_d")}
    """)


# How `finqc.ingest.cn` update files replace the plan's objects: per partition, rows of the latest
# fetch win (update files carry `@<fetched>` in their name; plan objects rank below any update).
TUSHARE_PARTITIONS: dict[str, tuple[str, ...]] = {
    "daily": ("trade_date",),
    "adj_factor": ("trade_date",),
    "daily_basic": ("trade_date",),
    "stk_limit": ("trade_date",),
    "suspend_d": ("trade_date",),
    "stock_st": ("trade_date",),
    "index_daily": ("ts_code", "trade_date"),
    "trade_cal": ("exchange", "cal_date"),
    "stock_basic": (),  # the latest snapshot replaces the whole table
}


def tushare_scan(raw: Path, dataset: str) -> str:
    """SQL table expression reading one Tushare dataset: TradeMaster's `raw/` objects merged with
    the `updates/` files that `finqc.ingest.cn` writes next to it (see TUSHARE_PARTITIONS)."""
    _files(raw, f"{dataset}/*.parquet")  # fail clearly when the dataset is missing
    updates = raw.parent / "updates" / dataset
    if dataset not in TUSHARE_PARTITIONS or not any(updates.glob("*.parquet")):
        return f"read_parquet('{raw / dataset}/*.parquet', union_by_name=true)"
    files = [str(raw / dataset / "*.parquet"), str(updates / "*.parquet")]
    partition = ", ".join(TUSHARE_PARTITIONS[dataset]) or "NULL"
    return f"""(
        SELECT * EXCLUDE (filename, _fetched) FROM (
            SELECT *, coalesce(regexp_extract(filename, '@([0-9]{{8}}T[0-9]{{6}}Z)-', 1), '')
                AS _fetched
            FROM read_parquet({files}, union_by_name=true, filename=true)
        )
        QUALIFY _fetched = max(_fetched) OVER (PARTITION BY {partition})
    )"""
