"""Commodity observations for long-term research. No holdings or trading rules."""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path

import pandas as pd

from finqc.features import monitor, pit, tenday_prices
from finqc.ingest import nbs_tenday, shfe

#: @2: the spread uses the two nearest contracts with real open interest (`shfe.ACTIVE_LEG`),
#: not the next two calendar months.
#: @3: hot-rolled coil; zinc, nickel, tin and bonded copper stocks; stock changes over `SPANS`;
#: ten-day spot prices beside the futures.
VERSION = "shfe_weekly@3"
#: Quotes are shown in this order. Stored columns keep the order of `shfe.PRODUCTS`.
ORDER = ("al", "ao", "cu", "zn", "ni", "sn", "rb", "hc", "au", "ag")
SPANS = (4, 13)  # weeks
#: The tables of the panel, and what the fields `coverage` asks of each are called in print.
TABLES = {"shfe": "周行情", "shfe_stock": "库存表", "nbs_tenday": "旬价", "worldbank": "月均价"}
_QUOTE = dict.fromkeys(shfe.FIELDS, "跨月价差") | {
    "contract": "合约", "close": "收盘价", "change": "周涨跌", "settlement": "结算价",
}
_STOCK = {
    "stock": "库存", "warrants": "仓单", "stock_change": "库存周增减", "warrants_change": "仓单周增减",
}
_SPOT = {"value": "价格", "change": "涨跌额", "pct": "涨跌幅"}
_MONTH = {"value": "月均价", "mom": "环比", "yoy": "同比"}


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
    return meta, _finite(frame.iloc[-1]).to_dict()


def _finite(values: pd.Series) -> pd.Series:
    return values.astype(float).replace([math.inf, -math.inf], math.nan).dropna()


def _stored(source: str, series: str, meta: dict, when: datetime, root: Path) -> pd.DataFrame:
    """The stored weeks up to the current report, which alone decides what is current."""
    try:
        frame = pit.released_history(source, series, pit.Release("W", 0), when, root=root)
    except FileNotFoundError:
        return pd.DataFrame(index=pd.DatetimeIndex([]))
    return frame[frame.index <= pd.Timestamp(meta["day"])]


def _by_week(values: pd.Series) -> dict[pd.Period, float]:
    """The valid values by calendar week."""
    valid = _finite(values)
    return dict(zip(pd.PeriodIndex(valid.index, freq="W"), valid))


def _history(weekly: pd.DataFrame, backfill: pd.DataFrame) -> dict[str, float]:
    """How long a warehouse series is, and what its total changed over `SPANS` weeks, in tonnes.

    `weeks_stored` counts the weeks the weekly job itself has stored. One means the product is
    new here, however many past weeks were backfilled. `history_weeks` is how far back the levels
    of either go. A report also prints the total of the report before it: that is the level of a
    week without a stored one, whether the exchange was closed or the page was not fetched.
    Nothing else is bridged, and a span without a valid level at its start is left out. The
    job's own weeks win over backfilled ones."""
    level: dict[pd.Period, float] = {}
    printed: dict[pd.Period, float] = {}
    for frame in (backfill, weekly):
        rows = frame.reindex(columns=["stock", "stock_change"])  # an old file may lack one
        level |= _by_week(rows["stock"])
        before = _by_week(rows["stock"] - rows["stock_change"])
        printed |= {week - 1: x for week, x in before.items()}
    level = printed | level
    last = pd.Period(weekly.index[-1], freq="W")
    out: dict[str, float] = {
        "weeks_stored": len(_by_week(weekly["stock"])),
        "history_weeks": (last - min(level)).n,
    }
    for n in SPANS:
        if last - n in level:
            out[f"stock_{n}w"] = level[last] - level[last - n]
    return out


def weekly(when: datetime, root: Path) -> dict:
    """A weekly report and its inventory tables may be published on different dates."""
    meta, raw = _report("shfe", "weekly", when, root)
    weeks = _stored("shfe", "weekly", meta, when, root) if meta else pd.DataFrame()
    quotes = {}
    for code in ORDER:
        name, unit = shfe.PRODUCTS[code]
        row = {k: raw[f"{code}_{k}"] for k in shfe.FIELDS if f"{code}_{k}" in raw}
        for key in ("contract", "near", "far"):
            if key in row:
                row[key] = f"{code}{int(row[key]):04d}"
        if "near" in row and "far" in row:
            row["spread"] = row["near_settlement"] - row["far_settlement"]
        if "close" in row:
            row["weeks_stored"] = len(_by_week(weeks[f"{code}_close"]))
        quotes[code] = {"name": name, "unit": unit, **row}
    stocks = {}
    for code, (name, *_) in shfe.STOCKS.items():
        stamp, values = _report("shfe_stock", code, when, root)
        if "stock" in values:
            past = (_stored(s, code, stamp, when, root) for s in ("shfe_stock", shfe.STOCK_HISTORY))
            values |= _history(*past)
        stocks[code] = {"name": name, **stamp, **values}
    tenday = tenday_prices.prices(when, root)
    return {"report": meta, "quotes": quotes, "stocks": stocks, "tenday": tenday}


def coverage(panel: dict, macro_rows: dict) -> dict:
    """Summarize complete, timely rows. Never count a stale or partial print as current."""
    counts: dict[str, dict[str, int]] = {}
    gaps: dict[str, str] = {}

    def check(
        feed: str, key: str, meta: dict, row: dict, fields: dict[str, str]
    ) -> None:
        group = counts.setdefault(feed, {"ready": 0, "total": 0})
        group["total"] += 1
        missing = [k for k in fields if row.get(k) is None]
        if not meta.get("day") or len(missing) == len(fields):
            gaps[key] = "缺失" + (f"（{meta['gap']}）" if "gap" in meta else "")
        elif meta.get("stale"):
            gaps[key] = f"过期 {meta['day']}"
        elif missing:
            gaps[key] = "缺" + "、".join(dict.fromkeys(fields[k] for k in missing))
        else:
            group["ready"] += 1

    for code in shfe.PRODUCTS:
        check("shfe", code, panel["report"], panel["quotes"].get(code, {}), _QUOTE)
    for code in shfe.STOCKS:
        row = panel["stocks"].get(code, {})
        check("shfe_stock", f"stock/{code}", row, row, _STOCK)
    spot = panel["tenday"]
    for key in nbs_tenday.PRODUCTS:
        row = spot["prices"].get(key, {})
        check("nbs_tenday", f"nbs_tenday/{key}", spot["report"], row, _SPOT)
    for spec in monitor.PINK_SHEET:
        row = macro_rows.get(spec.key, {})
        check("worldbank", spec.key, row, row, _MONTH)
    return {"counts": counts, "gaps": gaps}


def gap_text(gaps: dict[str, str]) -> str:
    """The gaps of `coverage` in words, products with the same one together."""
    names = {code: ("shfe", name) for code, (name, _) in shfe.PRODUCTS.items()}
    names |= {f"stock/{code}": ("shfe_stock", name) for code, (name, *_) in shfe.STOCKS.items()}
    names |= {
        f"nbs_tenday/{key}": ("nbs_tenday", name) for key, (name, _) in nbs_tenday.PRODUCTS.items()
    }
    names |= {spec.key: ("worldbank", spec.label) for spec in monitor.PINK_SHEET}
    groups: dict[tuple[str, str], list[str]] = {}
    for key, why in gaps.items():
        table, name = names[key]
        groups.setdefault((table, why), []).append(name)
    return "；".join(
        f"{TABLES[table]}的{'、'.join(products)}{why}" for (table, why), products in groups.items()
    )


def _show(value: float | None, fmt: str = ",.2f") -> str:
    return "—" if value is None else format(value, fmt)


def spans(row: dict) -> str:
    """The stock change over each span, or why there is none. Older packets recorded neither."""
    if "history_weeks" not in row:
        return "—"
    parts = []
    for weeks in SPANS:
        change = row.get(f"stock_{weeks}w")
        if change is not None:
            base = row["stock"] - change
            share = f"（{change / base:+.1%}）" if base > 0 else ""
            parts.append(f"近 {weeks} 周 {change:+,.0f}{share}")
        elif row["history_weeks"] < weeks:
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
    lines += tenday_prices.readings(panel["tenday"])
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
    print("缺口：" + (gap_text(gaps) or "无"))
    raise SystemExit(int(bool(gaps)))
