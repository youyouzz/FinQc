"""Download Hong Kong equity daily history into the local data root.

Prices come from IndexOne (raw, split-adjusted and fully adjusted EOD); see `finqc.ingest.indexone`.
Tushare supplies reference data that IndexOne lacks: board-lot sizes (`trade_unit`), the full
delisting list, and the HKEX trading calendar. FINQC_HK_FUNDS=1 admits registered HKD
funds. During updates each fund is optional and can be switched off independently of stocks.

Usage (TUSHARE_TOKEN and INDEXONE_API_KEY in the environment):

    python -m finqc.ingest.hk --root data/market/hk            # full run / resume
    python -m finqc.ingest.hk --root data/market/hk --limit 5  # dry run on five securities
    python -m finqc.ingest.hk --root data/market/hk --summary  # status only, no network
    python -m finqc.ingest.hk --root data/market/hk --update   # daily incremental update
    python -m finqc.ingest.hk --root data/market/hk --shard 0/3 --skip-reference  # one of 3 parallel workers
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from collections import Counter
from datetime import UTC, date, datetime
from importlib import resources
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
from trademaster.data import IndexOneDataSource
from trademaster.data.indexone_client import (
    IndexOneCredentialError,
    IndexOneDataError,
    IndexOneRequestError,
)

from finqc.ingest.indexone import (
    EOD_FIELDS,
    START,
    cli,
    log,
    save_reference,
    securities,
    tushare_calendar,
)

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
        matched = [r for r in funds if counts[r["symbol"]] == 1]
        rows.extend(matched)
        for symbol in sorted(registered - {r["symbol"] for r in matched}):
            log(step="hk_fund_unmatched", symbol=symbol)
    return sorted(rows, key=lambda r: r["id"])


def fund_ids(listed: list[dict], status: dict) -> set[str]:
    """Include pre-isolation status entries, even when the switch is now off."""
    registered = _fund_symbols()
    stocks = {r["id"] for r in listed if r["security_type"] in SECURITY_TYPES}
    return {r["id"] for r in listed if r["security_type"] == "Mutual Fund"} | {
        sid
        for sid, row in status.items()
        if sid not in stocks and (row.get("hk_fund") or row.get("symbol") in registered)
    }


def _fund_error(error: Exception) -> str:
    """Only fixed categories or an explicit HTTP code, never provider text."""
    if isinstance(error, IndexOneCredentialError):
        return "permission"
    if isinstance(error, IndexOneRequestError):
        match = re.fullmatch(
            r"IndexOne request failed with HTTP ([45][0-9]{2})", str(error)
        )
        return f"http_{match[1]}" if match else "request"
    if isinstance(error, IndexOneDataError):
        return "response"
    return "unavailable"


def update_funds(
    source: IndexOneDataSource,
    listed: list[dict],
    root: Path,
    stored: pd.DataFrame,
    start: date,
    through: date,
    previous_end: date,
    previous: dict,
) -> dict[str, dict]:
    """Keep each optional request out of stock windows, retries and failure counts."""
    from finqc.ingest import update_indexone as updates

    if os.environ.get("FINQC_HK_FUNDS") != "1":
        return {}
    results = {s: {"status": "unmatched"} for s in sorted(_fund_symbols())}
    for row in listed:
        if row["security_type"] != "Mutual Fund":
            continue
        sid, symbol = row["id"], row["symbol"]
        outcome = results[symbol] = {"id": sid, "status": "ok"}
        prior = previous.get(symbol, {})
        history = stored[stored.id == sid]
        # Re-enable, retry and ticker changes must cover the entire missing interval.
        since = start if prior == outcome and not history.empty else START
        while True:
            try:
                result = source.query_with_evidence(
                    "eod",
                    params=updates._eod_params([sid], since, through),
                    fields=EOD_FIELDS,
                    page_limit=updates.HISTORY_PAGE_LIMIT,
                )
                frame = updates._frame([result.table])
            except Exception as error:  # noqa: BLE001 - isolate only this optional request
                outcome["status"] = _fund_error(error)
                break
            if frame.empty:
                outcome["status"] = "empty"
            elif (
                not (frame.id == sid).all()
                or frame.close.isna().any()
                or not frame.d.between(since, through).all()
            ):
                outcome["status"] = "response"
            elif frame.d.max() < through:
                outcome["status"] = "missing_session"
            elif since != START and updates.basis_changed(
                history, frame, start, min(previous_end, through)
            ):
                since = START
                continue
            break
        if since == START or outcome["status"] != "ok":
            record = {
                "id": sid,
                "symbol": symbol,
                "hk_fund": True,
                "at": datetime.now(UTC).isoformat(),
                "status": outcome["status"],
            }
            if outcome["status"] == "ok":
                record.update(
                    rows=len(frame), first=str(frame.d.min()), last=str(frame.d.max())
                )
            with (root / updates.UPDATE_STATUS).open("a") as out:
                out.write(json.dumps(record) + "\n")
        if outcome["status"] != "ok":
            log(step="hk_fund_unavailable", symbol=symbol, reason=outcome["status"])
    return results


if __name__ == "__main__":
    cli(__doc__, "data/market/hk", universe, fetch_reference, "hk")
