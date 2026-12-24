"""Commodity observations for long-term research. No holdings or trading rules."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from finqc.features import instruments, monitor, pit
from finqc.ingest import shfe

VERSION = "shfe_weekly@1"


def public_groups() -> dict[str, dict[str, str]]:
    """Only comparators linked to a commodity or future belong here."""
    registry = instruments.resolve({})
    return instruments.groups_for_prices({
        k: v for k, v in registry.items()
        if any(registry[r]["kind"] in ("commodity", "future") for r in v["related"])
    })


def _producers(benchmark: str) -> dict[str, str]:
    registry = instruments.resolve({})
    members = set(instruments.benchmarks(registry)[benchmark]["members"])
    return {
        row["symbol"]: row["name"]
        for row in registry.values()
        if row["kind"] == "security" and members & set(row["related"])
    }


ALUMINUM_PEERS = _producers("aluminum")


def with_peers(groups: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """Include public industry comparators, preserving local classifications and labels.

    A comparator already in a local group stays only there. For one row per symbol with every
    group listed, use `instruments.groups_for_prices(instruments.resolve(universe))`.
    """
    known = {symbol for members in groups.values() for symbol in members}
    out = dict(groups)
    for group, members in public_groups().items():
        extra = {k: v for k, v in members.items() if k not in known}
        out[group] = groups.get(group, {}) | extra
    return out


def _report(source: str, series: str, when: datetime, root: Path) -> tuple[dict, dict]:
    try:
        frame = pit.released_frame(source, series, pit.Release("W", 0), when, root=root)
    except FileNotFoundError:
        return {}, {}
    if frame.empty:
        return {}, {}
    day = frame.index[-1].date()
    meta = {
        "day": day.isoformat(),
        "vintage": frame.attrs["vintage"],
        "url": shfe.url(series, day),
        "stale": pit.stale_on(day, when.date(), 7),
    }
    return meta, frame.iloc[-1].dropna().to_dict()


def weekly(when: datetime, root: Path) -> dict:
    """A weekly report and its inventory tables may be published on different dates."""
    meta, raw = _report("shfe", "weekly", when, root)
    quotes = {}
    for code, (name, unit) in shfe.PRODUCTS.items():
        row = {k: raw[f"{code}_{k}"] for k in shfe.FIELDS if f"{code}_{k}" in raw}
        if "contract" in row:
            row["contract"] = f"{code}{int(row['contract']):04d}"
        if "m1" in row and "m2" in row:
            row["spread"] = row["m1"] - row["m2"]
        quotes[code] = {"name": name, "unit": unit, **row}
    stocks = {}
    for code in shfe.STOCKS:
        stamp, values = _report("shfe_stock", code, when, root)
        stocks[code] = {"name": shfe.PRODUCTS[code][0], **stamp, **values}
    return {"report": meta, "quotes": quotes, "stocks": stocks}


def coverage(panel: dict, macro_rows: dict) -> dict:
    """Summarize complete, timely rows. Never count a stale or partial print as current."""
    counts: dict[str, dict[str, int]] = {}
    gaps: dict[str, str] = {}

    def check(
        feed: str, key: str, meta: dict, row: dict, fields: tuple[str, ...]
    ) -> None:
        group = counts.setdefault(feed, {"ready": 0, "total": 0})
        group["total"] += 1
        missing = [k for k in fields if row.get(k) is None]
        if not meta.get("day"):
            gaps[key] = "缺失"
        elif meta.get("stale"):
            gaps[key] = f"过期 {meta['day']}"
        elif missing:
            gaps[key] = "缺少 " + ", ".join(missing)
        else:
            group["ready"] += 1

    for code in shfe.PRODUCTS:
        check("shfe", code, panel["report"], panel["quotes"].get(code, {}), shfe.FIELDS)
    for code in shfe.STOCKS:
        row = panel["stocks"].get(code, {})
        check("shfe_stock", f"stock/{code}", row, row, shfe.STOCK_COLUMNS)
    for spec in monitor.PINK_SHEET:
        row = macro_rows.get(spec.key, {})
        check("worldbank", spec.key, row, row, ("value", "mom", "yoy"))
    return {"counts": counts, "gaps": gaps}


if __name__ == "__main__":
    import argparse
    import json
    from zoneinfo import ZoneInfo

    parser = argparse.ArgumentParser(
        description="Check available public commodity data offline."
    )
    parser.add_argument("--root", type=Path, default=pit.DATA)
    args = parser.parse_args()

    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    result = coverage(
        weekly(now, args.root), monitor.macro_panel(monitor.PINK_SHEET, now, args.root)
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(int(bool(result["gaps"])))
