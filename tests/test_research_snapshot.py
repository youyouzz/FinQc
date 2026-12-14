"""The fundamental loop's research snapshot holds nothing after 2019-12-31.

`docs/fundamental-loop/README.md` gives the loop free use of 2011-01-07..2019-12-31 only, through
`data/snapshots/us-disc2019-b23b91a92c33`, built with

    python -m finqc.engine.snapshot --end 2019-12-31 --name-prefix us-disc2019

and otherwise the same parameters as the full snapshot `us-top1000-b23b91a92c33`. These checks read
the built files (not in git) and are skipped where they are absent.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

SNAPSHOT = (
    Path(__file__).resolve().parents[1] / "data/snapshots/us-disc2019-b23b91a92c33"
)
END = date(2019, 12, 31)
NEXT_SESSION = date(2020, 1, 2)
# Source evidence of the full snapshot us-top1000-b23b91a92c33, apart from `end`.
FULL_EVIDENCE = {
    "clean_daily_sha256": "b23b91a92c336cec6bcc091a7777dcba6ba3c9dc65262911d76313d1883bf3f5",
    "clean_instruments_sha256": "78cf92b1bcfb1088843a741cf9d40c2e9b24b51c99c36602ab98199a8b7f5423",
    "clean_ruleset": "2",
    "finqc_snapshot": "us_large_cap:v2",
    "prices": "IndexOne split- and dividend-adjusted open/close; shares in adjusted units",
    "universe_rules": '{"buffer": 1000, "cashout": 21, "min_price": 5.0, "tail": 63, "warmup": 300}',
}
DATE = re.compile(rb'"(\d{4}-\d{2}-\d{2})')

pytestmark = pytest.mark.skipif(
    not (SNAPSHOT / "manifest.json").exists(), reason="research snapshot not built here"
)


def manifest() -> dict:
    return json.loads((SNAPSHOT / "manifest.json").read_text())


def test_same_parameters_as_full_snapshot_except_end() -> None:
    evidence = dict(manifest()["source_evidence"])
    assert evidence.pop("end") == END.isoformat()
    assert evidence == FULL_EVIDENCE


def test_manifest_has_no_session_after_end() -> None:
    m = manifest()
    sessions = [date.fromisoformat(d) for d in m["close_times"]]
    assert max(sessions) == END
    assert sorted(m["cutoffs"]) == sorted(m["close_times"])
    for first, last in m["listing"].values():
        assert date.fromisoformat(first) <= END
        assert last is None or date.fromisoformat(last) <= END


def test_features_are_all_known_by_the_last_close() -> None:
    m = manifest()
    cutoff = datetime.fromisoformat(m["cutoffs"][END.isoformat()]).astimezone(UTC)
    table = pq.read_table(SNAPSHOT / m["features"]["file"], columns=["available_at"])
    assert table.num_rows > 0
    latest = pc.max(table["available_at"]).as_py()
    assert latest <= cutoff


def test_market_rows_and_calendar_stop_at_end() -> None:
    """Every date in the market file is on or before END, except the one `next_session`."""
    m = manifest()
    late: dict[bytes, int] = {}
    tail = b""
    with (SNAPSHOT / m["market"]["file"]).open("rb") as fh:
        while chunk := fh.read(1 << 24):
            text = tail + chunk
            cut = max(0, len(text) - 16)  # Keep a partial date for the next chunk.
            for found in DATE.finditer(text, 0, cut + 11):
                if found.start() >= cut:
                    break
                day = found.group(1)
                if day > END.isoformat().encode():
                    late[day] = late.get(day, 0) + 1
            tail = text[cut:]
    for found in DATE.finditer(tail):
        day = found.group(1)
        if day > END.isoformat().encode():
            late[day] = late.get(day, 0) + 1
    assert late == {NEXT_SESSION.isoformat().encode(): 1}
