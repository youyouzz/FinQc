"""NBS ten-day wholesale prices as readings, for the commodity panel and the coal and steel pages.

Changes are the published ones. Two levels are never subtracted: a specification or sample change
makes them incomparable, and the bureau's own change allows for it.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from finqc.features import pit
from finqc.ingest import nbs_tenday

VERSION = "nbs_tenday@1"
#: Published four days after the ten-day period, later around holidays. A row also needs its
#: fetch to have happened, so a late release never shows early.
RELEASE = pit.Release("D", 4)
#: Ten days to the next period end, four to its release, and a week for holidays.
MAX_AGE = 21
#: What the prices are, and why no futures price is subtracted from them.
SCOPE = (
    "全国经销商批发和销售价，含运费、利润和税，不是出厂价或长协价。"
    "规格、地点和采价时点与期货不同，只比较方向，不相减"
)


def _period(day: pd.Timestamp) -> str:
    return f"{day:%Y-%m} {'上中下'[min((day.day - 1) // 10, 2)]}旬"


def prices(when: datetime, root: Path = pit.DATA) -> dict:
    """The latest ten-day period known at `when`, and the periods before it in that vintage.

    `prices[key]` has `name`, `spec` and `unit`; `value`, `change` and `pct` are absent when the
    release did not print that specification. `history` lists earlier rows, oldest first.

    When the file lacks a column, or the page data of the latest period are unusable, there are no
    prices and the report has only `gap`, the reason. An earlier period is never passed off as the latest one.
    """
    try:
        frame = pit.released_frame("nbs_tenday", "prices", RELEASE, when, root=root)
    except FileNotFoundError:
        return {"report": {}, "prices": {}}
    if absent := [c for c in nbs_tenday.COLUMNS if c not in frame]:
        gap = f"旬价文件缺 {len(absent)} 列：{'、'.join(absent)}"
        return {"report": {"gap": gap}, "prices": {}}
    # The lag counts days. A page can be up, and fetched, before its printed release time.
    now = when.astimezone(pit.SHANGHAI).replace(tzinfo=None)
    stamps = {day: nbs_tenday.released(row) for day, row in frame.iterrows()}
    frame = frame[[stamp is None or stamp <= now for stamp in stamps.values()]]
    if frame.empty:
        return {"report": {}, "prices": {}}
    faults = {day: nbs_tenday.fault(row) for day, row in frame.iterrows()}
    day, last, stamp = frame.index[-1], frame.iloc[-1], stamps[frame.index[-1]]
    if why := faults[day]:
        return {"report": {"gap": f"{_period(day)}，{why}"}, "prices": {}}
    frame = frame[[why is None for why in faults.values()]]
    report = {
        "day": day.date().isoformat(),
        "period": _period(day),
        "published": f"{stamp:%Y-%m-%d %H:%M}",
        "vintage": frame.attrs["vintage"],
        "fetched_at": frame.attrs["fetched_at"],
        "url": nbs_tenday.url(last["page_day"], last["page_id"]),
        "source": nbs_tenday.SIGNERS[int(last["signed"])][1],
        "stale": pit.stale_on(
            day.date(), when.astimezone(pit.SHANGHAI).date(), MAX_AGE
        ),
    }
    result = {}
    for key, (name, spec) in nbs_tenday.PRODUCTS.items():
        columns = {
            key + field: field.removeprefix("_") or "value"
            for field in nbs_tenday.FIELDS
        }
        rows = [
            {"period": _period(at)} | row.dropna().to_dict()
            for at, row in frame[list(columns)].rename(columns=columns).iterrows()
        ]
        result[key] = {
            "name": name,
            "spec": spec,
            "unit": nbs_tenday.UNIT,
            **rows[-1],
            "history": rows[:-1],
        }
    return {"report": report, "prices": result}


def earlier(row: dict) -> str:
    """The levels printed for the periods before, oldest first."""
    return "、".join(
        f"{old['period']} {old['value']:,.1f}" for old in row["history"] if "value" in old
    )


def missing(report: dict) -> str:
    """Why there are no prices at all."""
    return "统计局旬价缺失" + (f"（{report['gap']}）" if "gap" in report else "")


def readings(panel: dict) -> list[str]:
    """One line per product, with the period, the publication time and the source."""
    report = panel["report"]
    if "day" not in report:
        return [missing(report)]
    late = "，过期" if report["stale"] else ""
    head = (
        f"统计局流通领域旬价（{report['period']}{late}，{report['published']} 发布），"
        f"{SCOPE}。"
        f"来源 {report['source']}，原页 {report['url']}"
    )
    lines = [head]
    for row in panel["prices"].values():
        name = f"- {row['name']}（{row['spec']}）"
        if "value" not in row:
            lines.append(f"{name}本期没有这一规格的读数，见原页")
            continue
        before = earlier(row)
        change = f"{row['change']:+,.1f}" if "change" in row else "涨跌额缺"
        pct = f"{row['pct']:+.1f}%" if "pct" in row else "涨跌幅缺"
        lines.append(
            f"{name}{row['value']:,.1f} {row['unit']}，比上期 {change}（{pct}）"
            + (f"；此前 {before}" if before else "")
        )
    return lines
