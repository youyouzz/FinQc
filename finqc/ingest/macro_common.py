"""Pieces the macro source modules share: the `Source` contract, HTTP, .xlsx and vintage files.

Nothing is registered here, so a source module or `macro_batch` can import it without loading
`finqc.ingest.macro`, which imports all of them and may itself be running as ``__main__``.
"""

from __future__ import annotations

import hashlib
import io
import math
import time
import zipfile
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests
from lxml import etree

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
RETRIES = 3
EASTMONEY_PAUSE = (
    0.5  # seconds between pages: Eastmoney blocks rapid consecutive requests
)
XLSX_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
XLSX_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

Fetched = tuple[str, pd.DataFrame]  # URL without secrets, and the frame


class MacroError(RuntimeError):
    pass


@dataclass(frozen=True)
class Source:
    columns: tuple[str, ...]
    series: tuple[str, ...]
    fetch: Callable[[str], Fetched]
    #: What is wrong with a row, for a source whose rows carry more than readings.
    fault: Callable[[pd.Series], str | None] | None = None


# ---------------------------------------------------------------------------------------------
# HTTP


_dead_hosts: set[str] = set()


def http_request(
    url: str,
    params: dict[str, Any] | None = None,
    *,
    data: dict[str, Any] | None = None,
    browser: bool = True,
    timeout: float = 30,
    backoff: float = 3,
    retry: Collection[int] = (429,),
    remember: bool = False,
) -> requests.Response:
    """GET (POST with `data`) with a timeout and `RETRIES` attempts, `backoff` seconds apart
    and growing.

    Network errors, 5xx and the statuses in `retry` are tried again; any other 4xx raises
    `requests.HTTPError` at once. With `remember`, a host that used up its attempts is skipped
    for the rest of the run.

    Domestic sites expect a browser User-Agent; FRED stalls on a browser User-Agent without
    the rest of a browser's headers, so it gets the plain requests default (`browser=False`).
    """
    host = urlparse(url).hostname or url
    if remember and host in _dead_hosts:
        raise MacroError(f"{host} failed earlier in this run; skipped")
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            response = requests.request(
                "GET" if data is None else "POST",
                url,
                params=params,
                data=data,
                headers={"User-Agent": USER_AGENT} if browser else None,
                timeout=timeout,
            )
        except requests.RequestException as error:
            last = error
        else:
            if response.status_code < 500 and response.status_code not in retry:
                response.raise_for_status()
                return response
            last = MacroError(f"HTTP {response.status_code} from {host}")
        if attempt < RETRIES - 1:
            time.sleep(backoff * (attempt + 1))
    if remember:
        _dead_hosts.add(host)
    raise MacroError(f"{host}: {last}") from last


def http_get(
    url: str, params: dict[str, Any] | None = None, browser: bool = True
) -> requests.Response:
    """`http_request` for the daily hosts: one that keeps failing is skipped afterwards."""
    return http_request(url, params, browser=browser, remember=True)


def eastmoney_rows(
    get: Callable[[dict[str, Any]], requests.Response], params: dict[str, Any]
) -> list[dict[str, Any]]:
    """All rows of one Eastmoney report; `get` sends one page's query parameters."""
    rows: list[dict[str, Any]] = []
    page = 1
    while True:
        payload = get(params | {"pageNumber": page}).json()
        result = payload.get("result")
        if not isinstance(result, dict) or not isinstance(result.get("data"), list):
            raise MacroError(f"eastmoney payload has no result: {payload.get('message')}")
        rows.extend(result["data"])
        if page >= int(result["pages"]):
            return rows
        page += 1
        time.sleep(EASTMONEY_PAUSE)


def xlsx_grid(content: bytes, sheet: str) -> dict[int, dict[str, str]]:
    """Cell text of one worksheet of an .xlsx file: {row number: {column letters: text}}.

    A small reader on the standard library and lxml, so the project needs no Excel package."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = etree.fromstring(z.read("xl/sharedStrings.xml"))
            shared = ["".join(si.itertext()) for si in root.findall("m:si", XLSX_NS)]
        book = etree.fromstring(z.read("xl/workbook.xml"))
        rels = etree.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        sheets = book.find("m:sheets", XLSX_NS)
        rid = next(
            (s.get(XLSX_REL) for s in (sheets if sheets is not None else []) if s.get("name") == sheet),
            None,
        )
        if rid is None:
            raise MacroError(f"no worksheet named {sheet!r}")
        target = next(r.get("Target") for r in rels if r.get("Id") == rid)
        path = "xl/" + str(target).removeprefix("/xl/").removeprefix("/")
        grid: dict[int, dict[str, str]] = {}
        for row in etree.fromstring(z.read(path)).iter(f"{{{XLSX_NS['m']}}}row"):
            for cell in row.findall("m:c", XLSX_NS):
                value = cell.find("m:v", XLSX_NS)
                if value is None or value.text is None:
                    continue
                ref = str(cell.get("r"))
                letters = ref.rstrip("0123456789")
                text = shared[int(value.text)] if cell.get("t") == "s" else value.text
                grid.setdefault(int(ref[len(letters):]), {})[letters] = text
    return grid


# ---------------------------------------------------------------------------------------------
# Validation, hashing and vintage files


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
