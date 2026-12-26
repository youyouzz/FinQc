"""Write ETF histories to the existing macro vintage store. No portfolio inputs."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from requests import RequestException

from finqc.ingest import cn_etf, macro, macro_batch

COLUMNS = cn_etf.COLUMNS[1:]
SOURCE_ERRORS = (
    ValueError,
    KeyError,
    TypeError,
    OSError,
    RequestException,
    RuntimeError,
)


def _reuse_nav(frame: pd.DataFrame, previous: pd.DataFrame) -> None:
    """Recover only matching disclosures, never interpolate or carry NAV across dates."""
    old = previous.set_index("date").reindex(frame.date)
    old.index = frame.index
    same = frame.shares.eq(old.shares) & (
        frame.split.isna() | frame.split.eq(1) | frame.split.eq(old.split)
    )
    frame["nav"] = frame.nav.fillna(old.nav.where(same))
    frame["aum"] = frame.aum.fillna(old.aum.where(same & frame.nav.eq(old.nav)))
    confirmed = frame.split.notna() & frame.split.ne(1)
    frame["split"] = frame.split.where(confirmed, cn_etf.split_flags(frame))


def save(root: Path, symbol: str, frame: pd.DataFrame, url: str) -> dict:
    # A completely invalid row cannot pass macro.validate. The PIT calendar
    # will see the resulting hole, so neither adjacent day contributes a flow.
    frame = frame.dropna(subset=list(COLUMNS), how="all").copy()
    frame["date"] = pd.to_datetime(frame["date"]).dt.date
    if not (frame.shares > 0).any():
        raise macro.MacroError("no valid ETF shares")
    with macro_batch.series_lock(root, "etf", symbol):
        versions = macro.vintages(root / "etf" / symbol)
        if versions and symbol.endswith((".SH", ".SZ")):
            previous = macro.read_vintage(versions[-1])
            if frame.date.iloc[-1] < previous.date.iloc[-1]:
                raise macro.MacroError("older ETF observations")
            _reuse_nav(frame, previous)
        return macro.store(
            root, "etf", symbol, url, frame, datetime.now(UTC), columns=COLUMNS
        )


def update_cn(
    root: Path, symbols: set[str], lost: list[str] | None = None
) -> dict[str, str]:
    """Download the common exchange tables once for the entire group.

    Returns why each ``etf/<symbol>`` or ``nav/<symbol>`` was not refreshed. ``lost`` receives
    the ``etf/<symbol>`` that were stored with a weaker optional column."""
    failed = {}
    codes = sorted(s for s in symbols if s.endswith((".SH", ".SZ")))
    errors: dict[str, str] = {}
    client = None
    try:
        client = cn_etf.nav_client()
        frames = cn_etf.fetch_cn(codes, datetime.now(UTC), client=client, errors=errors)
    except SOURCE_ERRORS as error:
        frames, errors = {}, dict.fromkeys(codes, str(error))
    for symbol in codes:
        if symbol not in frames:
            failed[f"etf/{symbol}"] = errors[symbol]
            continue
        frame = frames[symbol]
        try:
            record = save(root, symbol, frame, frame.attrs["source"])
        except SOURCE_ERRORS as error:
            failed[f"etf/{symbol}"] = str(error)
            continue
        if lost is not None and record.get("lost"):
            lost.append(f"etf/{symbol}")
        if reason := frame.attrs.get("nav_error"):
            failed[f"nav/{symbol}"] = reason
        elif frame.nav.isna().all():
            failed[f"nav/{symbol}"] = (
                "no disclosed NAV" if client else "TUSHARE_TOKEN is not set"
            )
    return failed


def record_ici(
    root: Path, week: str, release: str, mutual: float, issuance: float
) -> dict:
    """Record a verified ICI release in USD billions. Never backdate its local vintage."""

    observed, published = date.fromisoformat(week), date.fromisoformat(release)
    if not observed <= published <= datetime.now(ZoneInfo("America/New_York")).date():
        raise ValueError("invalid ICI reporting or publication date")
    if not all(map(math.isfinite, (mutual, issuance))):
        raise ValueError("both ICI components are required")
    columns = ("published", "mutual", "issuance")
    row = pd.DataFrame(
        [
            {
                "date": observed,
                "published": published.toordinal(),
                "mutual": mutual,
                "issuance": issuance,
            }
        ]
    )
    with macro_batch.series_lock(root, "ici", "combined"):
        existing = macro.vintages(root / "ici" / "combined")
        if existing:
            history = macro.read_vintage(existing[-1])
            same = history[history.date == observed]
            if not same.empty and same.published.iloc[0] > published.toordinal():
                raise ValueError("refusing an older ICI edition")
            row = pd.concat([history[history.date != observed], row]).sort_values(
                "date"
            )
        return macro.store(
            root,
            "ici",
            "combined",
            "https://www.ici.org/research/stats/combined_flows",
            row,
            datetime.now(UTC),
            columns=columns,
        )
