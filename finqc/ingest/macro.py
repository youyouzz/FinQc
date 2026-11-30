"""Download macro and index-valuation series into versioned local files.

Each fetch of a series is stored as an immutable vintage::

    <root>/<source>/<series>/<fetched_at %Y%m%dT%H%M%SZ>.parquet   # date (date32) + float64 columns
    <root>/<source>/<series>/fetch.jsonl                          # one line per fetch attempt

A new vintage is written only when the content (dates and values) differs from the latest one,
so revisions by the source stay visible while repeated runs add nothing. Vintages are never
modified or deleted. Publication lags are not applied here; `finqc.features.pit` owns them.

Sources and series:

- ``fred``: ``fredgraph.csv`` (no API key), column ``value``; VIXCLS, BAMLH0A0HYM2, T10Y3M.
  FRED serves the ICE BofA spread (BAMLH0A0HYM2) for roughly the last three years only.
- ``csindex``: China Securities Index daily performance, columns ``close`` and ``pe``; 000300,
  H00300 (CSI 300 total return), 000922, H00922 (CSI Dividend total return). Total-return
  indices carry no PE, so ``pe`` stays null for them.
- ``eastmoney``: ``treasury_yields`` with columns ``cn2y``, ``cn10y``, ``us10y`` (percent).

Network: domestic hosts are reliable only on a direct connection and FRED needs the system
proxy, so run with ``NO_PROXY=eastmoney.com,csindex.com.cn,localhost,127.0.0.1`` (the jobs
scripts set it). A host that keeps failing is skipped for the rest of the run: Eastmoney
temporarily blocks clients that retry too often.

Usage (from the repository root)::

    python -m finqc.ingest.macro                                # every source and series
    python -m finqc.ingest.macro --source fred --series VIXCLS  # a subset
    python -m finqc.ingest.macro --root data/macro
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests

ROOT = Path("data/macro")
STAMP = "%Y%m%dT%H%M%SZ"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
TIMEOUT = 30
RETRIES = 3

FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
CSINDEX_URL = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
EASTMONEY_URL = "https://datacenter.eastmoney.com/api/data/v1/get"
EASTMONEY_COLUMNS = {
    "EMM00588704": "cn2y",
    "EMM00166466": "cn10y",
    "EMG00001310": "us10y",
}
EASTMONEY_PAGE_SIZE = 500
EASTMONEY_PAUSE = (
    0.5  # seconds between pages: Eastmoney blocks rapid consecutive requests
)


class MacroError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------
# HTTP


_dead_hosts: set[str] = set()


def http_get(
    url: str, params: dict[str, Any] | None = None, browser: bool = True
) -> requests.Response:
    """GET with a timeout and a few backed-off retries; a host that exhausts them is skipped.

    Domestic sites expect a browser User-Agent; FRED stalls on a browser User-Agent without
    the rest of a browser's headers, so it gets the plain requests default (`browser=False`).
    """
    host = urlparse(url).hostname or url
    if host in _dead_hosts:
        raise MacroError(f"{host} failed earlier in this run; skipped")
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            response = requests.get(
                url,
                params=params,
                headers={"User-Agent": USER_AGENT} if browser else None,
                timeout=TIMEOUT,
            )
        except requests.RequestException as error:
            last = error
        else:
            if response.status_code != 429 and response.status_code < 500:
                response.raise_for_status()
                return response
            last = MacroError(f"HTTP {response.status_code} from {host}")
        if attempt < RETRIES - 1:
            time.sleep(3 * (attempt + 1))
    _dead_hosts.add(host)
    raise MacroError(f"{host}: {last}") from last


# ---------------------------------------------------------------------------------------------
# Parsers: raw payload -> DataFrame(date, float columns...)


def parse_fred(text: str) -> pd.DataFrame:
    """fredgraph.csv: a date column and one value column, "." marking a missing observation."""
    frame = pd.read_csv(io.StringIO(text), na_values=".")
    if frame.shape[1] != 2:
        raise MacroError(f"unexpected FRED columns: {list(frame.columns)}")
    frame.columns = ["date", "value"]
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    frame = frame.dropna(subset=["value"])
    frame["date"] = pd.to_datetime(frame["date"]).dt.date
    return frame.reset_index(drop=True)


def parse_csindex(payload: dict[str, Any]) -> pd.DataFrame:
    """index-perf JSON: rows with tradeDate, close and peg (the PE ratio despite its name)."""
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise MacroError("csindex payload has no data list")
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime([str(row["tradeDate"]) for row in rows]),
            "close": pd.to_numeric([row.get("close") for row in rows], errors="coerce"),
            "pe": pd.to_numeric([row.get("peg") for row in rows], errors="coerce"),
        }
    )
    # The endpoint occasionally repeats a Friday row on the weekend: keep weekdays, last row wins.
    frame = frame[frame["date"].dt.day_of_week < 5]
    frame = frame.drop_duplicates("date", keep="last").sort_values("date")
    frame["date"] = frame["date"].dt.date
    return frame.reset_index(drop=True)


def parse_eastmoney_page(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """One RPTA_WEB_TREASURYYIELD page: (rows, total page count)."""
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("data"), list):
        raise MacroError(f"eastmoney payload has no result: {payload.get('message')}")
    return result["data"], int(result["pages"])


def eastmoney_frame(rows: Sequence[dict[str, Any]]) -> pd.DataFrame:
    frame = pd.DataFrame(
        {"date": pd.to_datetime([str(row["SOLAR_DATE"]) for row in rows]).date}
        | {
            name: pd.to_numeric([row.get(key) for row in rows], errors="coerce")
            for key, name in EASTMONEY_COLUMNS.items()
        }
    )
    # The table carries placeholder dates with no yield at all: drop them.
    frame = frame.dropna(subset=list(EASTMONEY_COLUMNS.values()), how="all")
    frame = frame.drop_duplicates("date", keep="last").sort_values("date")
    return frame.reset_index(drop=True)


# ---------------------------------------------------------------------------------------------
# Fetchers: series name -> (url without secrets, frame)


Fetched = tuple[str, pd.DataFrame]


def fetch_fred(series: str) -> Fetched:
    params = {"id": series}
    response = http_get(FRED_URL, params, browser=False)
    return f"{FRED_URL}?{urlencode(params)}", parse_fred(response.text)


def fetch_csindex(series: str) -> Fetched:
    params = {
        "indexCode": series,
        "startDate": "20050101",
        "endDate": datetime.now(UTC).strftime("%Y%m%d"),
    }
    response = http_get(CSINDEX_URL, params)
    return f"{CSINDEX_URL}?{urlencode(params)}", parse_csindex(response.json())


def fetch_eastmoney(series: str) -> Fetched:
    if series != "treasury_yields":
        raise MacroError(f"unknown eastmoney series: {series}")
    base = {
        "reportName": "RPTA_WEB_TREASURYYIELD",
        "columns": "SOLAR_DATE," + ",".join(EASTMONEY_COLUMNS),
        "sortColumns": "SOLAR_DATE",
        "sortTypes": -1,
        "pageSize": EASTMONEY_PAGE_SIZE,
    }
    rows: list[dict[str, Any]] = []
    page = 1
    while True:
        payload = http_get(EASTMONEY_URL, base | {"pageNumber": page}).json()
        data, pages = parse_eastmoney_page(payload)
        rows.extend(data)
        if page >= pages:
            break
        page += 1
        time.sleep(EASTMONEY_PAUSE)
    return f"{EASTMONEY_URL}?{urlencode(base)}", eastmoney_frame(rows)


@dataclass(frozen=True)
class Source:
    columns: tuple[str, ...]
    series: tuple[str, ...]
    fetch: Callable[[str], Fetched]


SOURCES: dict[str, Source] = {
    "fred": Source(("value",), ("VIXCLS", "BAMLH0A0HYM2", "T10Y3M"), fetch_fred),
    "csindex": Source(
        ("close", "pe"), ("000300", "H00300", "000922", "H00922"), fetch_csindex
    ),
    "eastmoney": Source(
        ("cn2y", "cn10y", "us10y"), ("treasury_yields",), fetch_eastmoney
    ),
}


# ---------------------------------------------------------------------------------------------
# Validation, hashing and storage


def validate(frame: pd.DataFrame, columns: Sequence[str]) -> pd.DataFrame:
    """Return the frame with exactly `date` + `columns`, or raise if it is unusable."""
    if list(frame.columns) != ["date", *columns]:
        raise MacroError(f"columns {list(frame.columns)} != {['date', *columns]}")
    if frame.empty:
        raise MacroError("no rows")
    if frame["date"].isna().any():
        raise MacroError("null date")
    dates = list(frame["date"])
    if any(not isinstance(d, date) for d in dates):
        raise MacroError("dates must be datetime.date values")
    if any(b <= a for a, b in pairwise(dates)):
        raise MacroError("dates must be strictly increasing")
    values = frame[list(columns)].astype("float64")
    if values.isna().all(axis=1).any():
        raise MacroError("a row has no value")
    if (values.abs() == math.inf).any().any():
        raise MacroError("non-finite value")
    out = values.copy()
    out.insert(0, "date", dates)
    return out.reset_index(drop=True)


def content_hash(frame: pd.DataFrame) -> str:
    """SHA-256 of a canonical text form of dates and values (independent of file encoding)."""
    digest = hashlib.sha256()
    columns = [c for c in frame.columns if c != "date"]
    digest.update(("date," + ",".join(columns) + "\n").encode())
    for row in frame.itertuples(index=False):
        cells = [row[0].isoformat()]
        cells += ["" if pd.isna(v) else repr(float(v)) for v in row[1:]]
        digest.update((",".join(cells) + "\n").encode())
    return digest.hexdigest()


def vintages(directory: Path) -> list[Path]:
    return sorted(p for p in directory.glob("*.parquet") if not p.name.startswith("."))


def read_vintage(path: Path) -> pd.DataFrame:
    table = pq.read_table(path)
    frame = table.to_pandas()
    frame["date"] = [d for d in table.column("date").to_pylist()]
    return frame


def write_vintage(path: Path, frame: pd.DataFrame) -> None:
    fields: list[pa.Field[Any]] = [pa.field("date", pa.date32(), nullable=False)]
    fields += [pa.field(c, pa.float64()) for c in frame.columns if c != "date"]
    schema = pa.schema(fields)
    arrays: list[pa.Array[Any]] = [pa.array(list(frame["date"]), pa.date32())]
    arrays += [
        pa.array(frame[c].astype("float64"), pa.float64()) for c in frame.columns[1:]
    ]
    table = pa.Table.from_arrays(arrays, schema=schema)
    temporary = path.with_name(f".{path.name}.tmp")
    pq.write_table(table, temporary)
    temporary.rename(path)


def store(
    root: Path,
    source: str,
    series: str,
    url: str,
    frame: pd.DataFrame,
    fetched_at: datetime,
) -> dict[str, Any]:
    """Validate and store one fetch; write a new vintage only if its content changed."""
    frame = validate(frame, SOURCES[source].columns)
    directory = root / source / series
    directory.mkdir(parents=True, exist_ok=True)
    sha = content_hash(frame)
    existing = vintages(directory)
    written = not existing or content_hash(read_vintage(existing[-1])) != sha
    stamp = fetched_at.astimezone(UTC).strftime(STAMP)
    if written:
        path = directory / f"{stamp}.parquet"
        if path.exists():
            raise MacroError(f"vintage already exists: {path}")
        if existing and existing[-1].name > path.name:
            raise MacroError(f"vintage {path.name} is older than {existing[-1].name}")
        write_vintage(path, frame)
    record = {
        "fetched_at": stamp,
        "source": source,
        "series": series,
        "url": url,
        "rows": len(frame),
        "first": frame["date"].iloc[0].isoformat(),
        "last": frame["date"].iloc[-1].isoformat(),
        "sha256": sha,
        "written": written,
    }
    with (directory / "fetch.jsonl").open("a") as log:
        log.write(json.dumps(record) + "\n")
    return record


def run(
    root: Path,
    sources: Sequence[str],
    series: Sequence[str] | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> list[dict[str, Any]]:
    """Fetch every selected series; a failure is recorded and the rest continue."""
    results: list[dict[str, Any]] = []
    for source in sources:
        spec = SOURCES[source]
        for name in spec.series:
            if series and name not in series:
                continue
            try:
                url, frame = spec.fetch(name)
                record = store(root, source, name, url, frame, now())
                results.append({"ok": True} | record)
            except Exception as error:  # noqa: BLE001 -- one series failing must not stop the rest
                results.append(
                    {"ok": False, "source": source, "series": name, "error": str(error)}
                )
    return results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--source", nargs="+", choices=sorted(SOURCES), default=list(SOURCES)
    )
    parser.add_argument("--series", nargs="+", help="only these series names")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    if args.series:
        known = {name for s in args.source for name in SOURCES[s].series}
        unknown = sorted(set(args.series) - known)
        if unknown:
            parser.error(f"unknown series for the selected sources: {unknown}")
    results = run(args.root, args.source, args.series)
    for result in results:
        print(json.dumps(result, ensure_ascii=False))
    failed = [r for r in results if not r["ok"]]
    print(
        f"{len(results) - len(failed)} ok, {len(failed)} failed, "
        f"{sum(1 for r in results if r.get('written'))} new vintages",
        file=sys.stderr,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
