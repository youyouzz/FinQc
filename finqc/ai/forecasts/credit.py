"""Live 28-day credit-risk forecasts. Only public market observations enter the ledger."""

from __future__ import annotations

import json
import math
import os
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from finqc.features import pit
from finqc.features.monitor import CREDIT
from finqc.research.archive import LOCAL

MODEL = "hy_widen_28d@1"
LEDGER = Path("ledger/forecasts")
THRESHOLD = 0.50  # percentage points


def baseline(series: pd.Series) -> tuple[int, float]:
    """Laplace-smoothed frequency of 50bp increases over non-overlapping four-week windows."""
    weekly = series.resample("W-FRI").last().dropna()
    weekly = weekly[weekly.index <= series.index[-1]]
    ends = weekly.index[::-4]
    deltas = (
        weekly.loc[ends] - weekly.reindex(ends - pd.Timedelta(days=28)).to_numpy()
    ).dropna()
    if len(deltas) < 12:
        raise ValueError("insufficient credit history")
    return len(deltas), (int((deltas >= THRESHOLD - 1e-10).sum()) + 1) / (
        len(deltas) + 2
    )


def resolve(record: dict, series: pd.Series) -> dict | None:
    due = date.fromisoformat(record["due"])
    window = series.loc[str(due) : str(due + timedelta(days=6))]
    if window.empty:
        return None
    outcome = int(
        float(window.iloc[0]) - record["anchor"] >= record["threshold_pp"] - 1e-10
    )
    return {
        "observation": str(window.index[0].date()),
        "spread": float(window.iloc[0]),
        "actual": outcome,
        "brier": (record["probability"] - outcome) ** 2,
        "base_brier": (record["baseline"] - outcome) ** 2,
    }


def _append(path: Path, record: dict) -> None:
    # A reader sees either the entire record or no record, even after interruption.
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, encoding="utf-8"
    ) as temp:
        json.dump(record, temp, ensure_ascii=False, allow_nan=False, indent=2)
        temp.write("\n")
        temp.flush()
        os.link(temp.name, path)


def archive(
    when: datetime,
    probability: float | None = None,
    *,
    root: Path = pit.DATA,
    ledger: Path = LEDGER,
) -> dict:
    """Called with the live clock only. A repeated run never changes a published estimate."""
    if probability is not None and not 0 <= probability <= 1:
        raise ValueError("probability outside [0,1]")
    today = when.astimezone(LOCAL).date()
    series = CREDIT.read(when, root)
    ledger.mkdir(parents=True, exist_ok=True)
    tag = {
        "as_of": str(today),
        "created_at": when.isoformat(),
        "model": MODEL,
        "source": CREDIT.key,
        "vintage": series.attrs["vintage"],
    }
    due_count = 0
    scores = []
    current = None
    for path in sorted(ledger.glob("????????-hy28.json")):
        if path.stem[:8] > today.strftime("%Y%m%d"):
            continue
        record = pit.local_record(path, when)
        if (
            date.fromisoformat(record["as_of"]).isocalendar()[:2]
            == today.isocalendar()[:2]
        ):
            current = record
        if record["due"] > str(today):
            continue
        score_path = ledger / f"{path.stem}-score.json"
        if score_path.exists():
            scores.append(pit.local_record(score_path, when))
        elif (scored := resolve(record, series)) is not None:
            score = tag | scored | {"forecast": path.name}
            _append(score_path, score)
            scores.append(score)
        else:
            due_count += 1
    if (
        current is None
        and not series.empty
        and (today - series.index[-1].date()).days <= 7
    ):
        try:
            n, frequency = baseline(series)
        except ValueError:
            pass
        else:
            current = tag | {
                "anchor_day": str(series.index[-1].date()),
                "anchor": float(series.iloc[-1]),
                "due": str(today + timedelta(days=28)),
                "threshold_pp": THRESHOLD,
                "event": "first observation in [due,due+6d] minus anchor >= threshold_pp",
                "windows": n,
                "baseline": frequency,
                "method": "base_rate" if probability is None else "ai",
                "probability": frequency if probability is None else probability,
            }
            _append(ledger / f"{today:%Y%m%d}-hy28.json", current)
    return {
        "current": current,
        "unresolved": due_count,
        "scored": len(scores),
        **{
            key: math.fsum(r[key] for r in scores) / len(scores) if scores else None
            for key in ("brier", "base_brier")
        },
    }
