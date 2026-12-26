"""Sort a download error into a kind, and leave it in the step log of a job.

The text of an exception can hold a URL with a key, so only the kind leaves this module."""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping

#: A file named by jobs/long_term.sh. jobs/daily.sh adds a line per step, `note` one per series.
LOG = "FINQC_STEP_LOG"
CREDENTIALS = ("TUSHARE_TOKEN", "INDEXONE_API_KEY")
_PATTERNS = {
    "source": r"^no registered source$",
    "rejected": (
        r"last vintage|^no values in |vintage \S+ is older|older ETF observations"
        r"|no valid ETF shares|返回旧稿或字段缺失"
    ),
    "refused": r"HTTP (?:Error )?4(?!29)\d\d|\b4(?!29)\d\d Client Error",
    "retry": (
        r"HTTP (?:Error )?(?:429|5\d\d)|\b(?:429 Client|5\d\d Server) Error"
        r"|failed earlier in this run|time[d ]*-?out|after \d+ attempts|Max retries"
        r"|Connection|RemoteDisconnected|IncompleteRead|URLError|SSLError"
    ),
}


def fault(detail: str) -> str:
    """The kind of a fetch error, from the text the downloader left."""
    if any(name in detail and not os.environ.get(name) for name in CREDENTIALS):
        return "credential"
    for kind, pattern in _PATTERNS.items():
        if re.search(pattern, detail, re.IGNORECASE):
            return kind
    return "other"


def kinds(results: list[dict]) -> dict[str, str]:
    """``source/series`` -> kind for the failures in `macro.run` results. ``lost`` marks a
    series that was stored with a weaker optional column."""
    found = {}
    for row in results:
        key = f"{row['source']}/{row['series']}"
        if not row["ok"]:
            found[key] = fault(row["error"])
        elif row.get("lost"):
            found[key] = "lost"
    return found


def note(step: str, found: Mapping[str, str]) -> None:
    """Add ``<step> <source>/<series>=<kind>`` lines. Without a log, or if it fails, do nothing."""
    if not (path := os.environ.get(LOG)):
        return
    try:
        with open(path, "a", encoding="utf-8") as log:
            log.writelines(f"{step} {key}={kind}\n" for key, kind in found.items())
    except OSError as error:
        print(f"step log not written: {type(error).__name__}", file=sys.stderr)
