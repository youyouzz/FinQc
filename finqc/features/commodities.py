"""Commodity observations for long-term research. No holdings or trading rules."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from finqc.features import monitor, pit
from finqc.ingest import shfe

#: @2: the spread uses the two nearest contracts with real open interest (`shfe.ACTIVE_LEG`),
#: not the next two calendar months.
#: @3: hot-rolled coil; zinc, nickel, tin and bonded copper stocks; stock changes over `SPANS`.
VERSION = "shfe_weekly@3"
#: Quotes are shown in this order. Stored columns keep the order of `shfe.PRODUCTS`.
ORDER = ("al", "ao", "cu", "zn", "ni", "sn", "rb", "hc", "au", "ag")
SPANS = (4, 13)  # weeks


def _report(
    sources: tuple[str, ...], series: str, when: datetime, root: Path
) -> tuple[dict, dict, pd.DataFrame]:
    """The current report, its values, and every stored week of the series."""
    try:
        frame = pit.released_history(sources, series, pit.Release("W", 0), when, root=root)
    except FileNotFoundError:
        return {}, {}, pd.DataFrame()
    if frame.empty:
        return {}, {}, frame
    day = frame.index[-1].date()
    values = frame.iloc[-1].dropna().to_dict()
    meta = {
        "day": day.isoformat(),
        "vintage": values.pop("vintage"),
        "url": shfe.url(series, day),
        "stale": pit.stale_on(day, when.date(), 7),
    }
    return meta, values, frame


def _trend(frame: pd.DataFrame) -> dict[str, float]:
    """Tonnes the warehouse total changed over the last `SPANS` calendar weeks.

    A report also prints the total of the report before it. That is the level of a week without
    a stored report, whether the exchange was closed or the page was not fetched. Nothing else
    is bridged: a span without a level at its start is left out. `history_weeks` is how far back
    the levels go."""
    if frame.empty:
        return {}
    week = pd.PeriodIndex(frame.index, freq="W")
    before = frame["stock"] - frame["stock_change"]
    level = dict(zip(week - 1, before)) | dict(zip(week, frame["stock"]))
    last = week[-1]
    out: dict[str, float] = {"history_weeks": (last - min(level)).n}
    for n in SPANS:
        if last - n in level:
            out[f"stock_{n}w"] = level[last] - level[last - n]
    return out


def weekly(when: datetime, root: Path) -> dict:
    """A weekly report and its inventory tables may be published on different dates."""
    meta, raw, _ = _report(("shfe",), "weekly", when, root)
    quotes = {}
    for code in ORDER:
        name, unit = shfe.PRODUCTS[code]
        row = {k: raw[f"{code}_{k}"] for k in shfe.FIELDS if f"{code}_{k}" in raw}
        for key in ("contract", "near", "far"):
            if key in row:
                row[key] = f"{code}{int(row[key]):04d}"
        if "near" in row and "far" in row:
            row["spread"] = row["near_settlement"] - row["far_settlement"]
        quotes[code] = {"name": name, "unit": unit, **row}
    stocks = {}
    for code, (name, *_) in shfe.STOCKS.items():
        stamp, values, frame = _report(("shfe_stock", shfe.STOCK_HISTORY), code, when, root)
        stocks[code] = {"name": name, **stamp, **values, **_trend(frame)}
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


def _show(value: float | None, fmt: str = ",.2f") -> str:
    return "—" if value is None else format(value, fmt)


def spans(row: dict) -> str:
    """The stock change over each span, or why there is none."""
    parts = []
    for weeks in SPANS:
        change = row.get(f"stock_{weeks}w")
        if change is not None:
            base = row["stock"] - change
            share = f"（{change / base:+.1%}）" if base > 0 else ""
            parts.append(f"近 {weeks} 周 {change:+,.0f}{share}")
        elif row.get("history_weeks", 0) < weeks:
            parts.append(f"历史不足 {weeks} 周")
            break
        else:
            parts.append(f"缺 {weeks} 周前的周报")
    return "，".join(parts)


def readings(panel: dict, macro_rows: dict) -> list[str]:
    """Current prices, changes, inventories and dates, one line per series."""
    meta = panel["report"]
    late = "，过期" if meta.get("stale") else ""
    lines = [f"上期所周行情（{meta.get('day', '缺失')}{late}），涨跌为同合约一周"]
    for row in panel["quotes"].values():
        if "close" not in row:
            continue
        week = row["change"] / (row["close"] - row["change"]) if "change" in row else None
        spread = (
            f"，{row['near']} 减 {row['far']} 结算价 {row['spread']:+,.2f}"
            if "spread" in row else ""
        )
        lines.append(
            f"- {row['name']} {row['contract']} 收盘 {_show(row['close'])} {row['unit']}，"
            f"{_show(week, '+.1%')}{spread}"
        )
    lines.append(
        "上期所交割仓库（吨），不含厂库和社会库存。库存下降也可能是出口或转到库外，不等于短缺。"
        "国际铜只是上期能源指定的保税仓库，不等于全国保税库存"
    )
    for row in panel["stocks"].values():
        if "stock" not in row:
            continue
        late = "，过期" if row["stale"] else ""
        lines.append(
            f"- {row['name']}（{row['day']}{late}）库存 {_show(row['stock'], ',.0f')}，"
            f"周 {_show(row.get('stock_change'), '+,.0f')}；其中仓单 "
            f"{_show(row.get('warrants'), ',.0f')}，周 {_show(row.get('warrants_change'), '+,.0f')}；"
            f"库存{spans(row)}"
        )
    lines.append("世界银行月均价")
    for spec in monitor.PINK_SHEET:
        row = macro_rows.get(spec.key, {})
        if "value" not in row:
            continue
        late = "，过期" if row["stale"] else ""
        lines.append(
            f"- {spec.label}（{row['day'][:7]}{late}）{_show(row['value'])} {spec.unit}，"
            f"环比 {_show(row.get('mom'), '+.1%')}，同比 {_show(row.get('yoy'), '+.1%')}"
        )
    return lines


if __name__ == "__main__":
    import argparse
    from zoneinfo import ZoneInfo

    parser = argparse.ArgumentParser(
        description="Print the stored public commodity readings and their gaps, offline."
    )
    parser.add_argument("--root", type=Path, default=pit.DATA)
    args = parser.parse_args()

    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    panel = weekly(now, args.root)
    macro_rows = monitor.macro_panel(monitor.PINK_SHEET, now, args.root)
    gaps = coverage(panel, macro_rows)["gaps"]
    print("\n".join(readings(panel, macro_rows)))
    print("缺口：" + ("；".join(f"{k} {v}" for k, v in gaps.items()) or "无"))
    raise SystemExit(int(bool(gaps)))
