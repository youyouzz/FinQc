"""Read-only macro review, also embedded in each long-term research packet."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from collections.abc import Collection
from datetime import datetime
from pathlib import Path

from finqc.features import macro_watch as indicators
from finqc.features import pit
from finqc.features.basic_stats import percent_change
from finqc.research.archive import LOCAL

VERSION = "macro-review@2"
FX_MOVE = 1.0
RATE_MOVE = 25.0
STATE = {
    "missing": "缺数",
    "stale": "过期",
    "failed": "刷新失败",
    "older": "期次倒退",
    "baseline": "首次",
    "same": "未更新",
    "new": "新一期",
    "revision": "同一期修订",
    "restored": "恢复",
}
# Names in the summary; all series remain available in the packet and the detail table.
HEADLINES = {
    indicators.FX: ("cn:safe_fx.usd_cny", "cn:safe_fx.hkd_cny", "broad_usd"),
    indicators.MONEY: (
        "cn:pbc_money.m2_yoy",
        "m1_m2",
        "cn:pbc_money.tsf_yoy",
        "cn:pbc_money.household_loans_ytd",
    ),
    indicators.RATES: ("cn_10y", "cn_us", "us_curve", "hk_hibor"),
    indicators.FISCAL: ("gap", "interest_share", "cn:mof_fiscal.land_revenue"),
    indicators.TAX: (
        "cn:mof_fiscal.tax_revenue",
        "cn:mof_fiscal.vat",
        "cn:mof_fiscal.corporate_tax",
        "cn:mof_fiscal.personal_tax",
    ),
    indicators.DEBT: ("cn:mof_debt.local_debt", "refinancing_share"),
    indicators.US_FISCAL: ("us_debt_gdp", "us_net_lending", "us_interest"),
    "topic:cn_prices": ("cn:nbs_month.cpi_yoy", "cn:nbs_month.ppi_yoy"),
    "topic:cn_economy": (
        "cn:nbs_month.industrial_yoy",
        "cn:nbs_month.retail_yoy",
        "cn:nbs_month.investment_yoy",
    ),
    "topic:cn_employment": ("cn:nbs_month.unemployment",),
    "topic:cn_income": ("cn:nbs_quarter.income_median", "cn:nbs_quarter.consumption"),
    "topic:cn_property": (
        "cn:nbs_month.home_sales_yoy",
        "cn:nbs_month.home_sales_area_yoy",
    ),
    "topic:cn_trade": (
        "cn:customs_trade.exports_yoy",
        "cn:customs_trade.imports_yoy",
        "cn:customs_trade.trade_balance",
    ),
}


def _state(row: dict, prior: dict) -> str:
    if row["status"] != "ok":
        return row["status"]
    if not prior:
        return "baseline"
    if row["period"] < prior.get("period", ""):
        return "older"
    if prior.get("status") != "ok" or "value" not in prior:
        return "restored"
    if row["period"] > prior["period"]:
        return "new"
    if any(row.get(k) != prior.get(k) for k in ("value", "change")):
        return "revision"
    # A new file or edition with unchanged quotes is not a revision.
    for days in ("7", "30", "90"):
        window = row.get("windows", {}).get(days, {})
        old_window = prior.get("windows", {}).get(days, {})
        if any(window.get(k) != old_window.get(k) for k in ("period", "change")):
            return "revision"
    return "same"


def _qualifies(key: str, row: dict, prior: dict) -> bool:
    if row["state"] not in ("new", "revision") or row.get("waiting"):
        return False
    if row["state"] == "revision" or "windows" not in row:
        return True
    if row["topic"] == indicators.FX:
        return abs(percent_change(row["value"], prior["value"]) or 0) >= FX_MOVE - 1e-9
    bp = 100 * abs(row["value"] - prior["value"])
    if key in ("fed", "ecb", "uk"):
        return bp > 1e-9
    if key in ("cn_curve", "us_curve", "cn_us") and (row["value"] < 0) != (
        prior["value"] < 0
    ):
        return True
    # The BoJ target shows up in a market average, so a 25 bp hike can read as 24.9.
    return bp >= (20.0 if key == "jp" else RATE_MOVE) - 1e-9


def build(
    when: datetime,
    root: Path = pit.DATA,
    previous: dict | None = None,
    failed: Collection[str] = (),
) -> dict:
    """Separate new releases from a new packet that still sees the same observation."""
    result = indicators.panel(when, root)
    old = (previous or {}).get("rows", {})
    alerts = []
    for key, row in result["rows"].items():
        sources = {
            s.split(".", 1)[0].replace("cn:", "cn_official/")
            for s in row["subjects"]
            if s.startswith("cn:")
        }
        if sources:
            sources.add("cn_official")
        if market := indicators.MARKETS.get(key):
            sources.update(f"{raw.source}/{raw.series}" for raw in market.inputs)
        if sources.intersection(failed):
            row["status"] = "failed"
        prior = old.get(key, {})
        row["state"] = _state(row, prior)
        if row["state"] in ("new", "revision"):
            row["prior_period"] = prior["period"]
            row["prior_value"] = prior["value"]
        if _qualifies(key, row, prior):
            alerts.append(key)
    result.update(review_version=VERSION, alerts=alerts)
    return result


def matching(
    panel: dict, watched: set[str], triggered: list[dict], created: str | None
) -> list[str]:
    """Return local changes for a note, suppressing releases already cited by a public event."""
    result = []
    for key in panel.get("alerts", []):
        row = panel["rows"][key]
        if not watched.intersection([row["topic"], *row["subjects"]]):
            continue
        versions = [row, row.get("base", {}), *row.get("windows", {}).values()]
        seen = [
            datetime.fromisoformat(r.get("available_at") or r["seen"])
            for r in versions
            if r.get("seen")
        ]
        if created and seen and max(seen) <= datetime.fromisoformat(created):
            continue
        if any(
            t.get("edition") in {r["id"] for r in versions if "id" in r}
            and set(t["subjects"]).intersection(row["subjects"])
            for t in triggered
        ):
            continue
        result.append(key)
    return result


def already_seen(event: dict, previous: dict, links: set[str]) -> bool:
    """A later public report may cite a release already present in the previous packet."""
    if "edition" not in event:
        return False
    fields = links.intersection(event["subjects"])
    rows = previous.get("rows", {})
    return bool(fields) and all(
        (row := rows.get(field, {})).get("status") == "ok"
        and not row.get("waiting")
        and row.get("id") == event["edition"]
        and row.get("period") == event["period"]
        for field in fields
    )


def number(row: dict) -> str:
    if row.get("value") is None:
        return "—"
    digits = (
        5
        if row["unit"] == "元" and row["topic"] == indicators.FX
        else 4
        if row["unit"] in ("%", "个百分点")
        else 2
    )
    return f"{row['value']:,.{digits}f}".rstrip("0").rstrip(".") + row["unit"]


def _single_month(row: dict) -> str:
    single = row.get("single")
    if not single:
        return ""
    month, unit = int(row["period"][5:]), single["unit"]

    def reading(name: str) -> str:
        text = f"{single[name]:+.2f} {unit}" if unit != "%" else f"{single[name]:+.1f}%"
        year = single.get(name + "_year")
        return text if year is None else f"{text}（上年 {year:+.2f}）"

    text = f"；{month} 月单月{'估算' * single['estimated']} {reading('value')}"
    return text + (f"，{month - 1} 月 {reading('prior')}" if "prior" in single else "")


def comparison(row: dict, brief: bool = False) -> str:
    if "windows" in row:
        unit = "%" if row["topic"] == indicators.FX else " bp"
        parts = []
        for days in ("30",) if brief else ("7", "30", "90"):
            v = row["windows"].get(days, {}).get("change")
            if v is not None:
                parts.append(f"{days}日 {v:+.2f}{unit}")
        return "，".join(parts) or "无可比报价"
    value = row.get("change")
    if value is None:
        text = "缺可比基期"
    elif row["comparison"] == "原值同比（%）":
        text = f"同比 {value:+.2f}%"
    else:
        label, _, unit = row["comparison"].partition("（")
        text = f"{label} {value:+,.2f} {unit.removesuffix('）')}"
    return text + _single_month(row)


def _status(row: dict) -> str:
    state = STATE[row["state"]]
    if row.get("waiting"):
        pending = "待 " + row["waiting"]
        return state + "，" + pending if row["status"] != "ok" else pending
    return state


def render(panel: dict, *, compact: bool = False, preview: bool = False) -> str:
    rows = panel["rows"]
    lines = [
        "## 专题摘要" if preview else "## 宏观跟踪",
        "",
        "金额同比按上年同期原值重算，累计数只与同期累计数比较。利差为前者减后者，1 个百分点等于 100 bp。",
        "单月为相邻两期累计之差，1 至 2 月合并公布，不拆。投资和销售额的单月同比由公布的可比增速反推，标为估算，误差约 1 个百分点。",
        "国内利率覆盖国债收益率、同业拆借和质押式回购月均值。LPR、DR007 与存款挂牌利率尚未接入。",
        "",
    ]
    grouped: dict[str, list[str]] = defaultdict(list)
    for key, row in rows.items():
        grouped[row["topic"]].append(key)
    indicators_by_topic = []
    for topic, keys in grouped.items():
        problems = sorted(
            {
                _status(rows[k])
                for k in keys
                if rows[k]["state"] in ("stale", "failed", "missing", "older")
                or rows[k].get("waiting")
            }
        )
        if problems:
            indicators_by_topic.append(
                f"{indicators.TOPICS[topic]}（{'、'.join(problems)}）"
            )
    if indicators_by_topic:
        lines.extend(["待发布或缺数：" + "、".join(indicators_by_topic) + "。", ""])
    lines.extend(
        [
            "|专题|本期重点与对照|跟踪项数|"
            if preview
            else "|专题|本期重点与对照|较上期需复核|",
            "|---|---|---|",
        ]
    )
    for topic, title in indicators.TOPICS.items():
        summary = []
        for key in HEADLINES[topic]:
            row = rows[key]
            if row.get("value") is None:
                continue
            context = comparison(row, True)
            if row["status"] != "ok" or row.get("waiting"):
                context = _status(row)
            summary.append(
                f"{row['label']} {number(row)}（{row['period']}，{context}）"
            )
        changes = [rows[k]["label"] for k in grouped[topic] if k in panel["alerts"]]
        status = "、".join(changes[:3]) + (
            f"等 {len(changes)} 项" if len(changes) > 3 else ""
        )
        if not status:
            status = (
                "首次建档"
                if any(
                    rows[k]["state"] == "baseline" and not rows[k].get("waiting")
                    for k in grouped[topic]
                )
                else "—"
            )
        if preview:
            status = f"{sum('value' in rows[k] for k in grouped[topic])}/{len(grouped[topic])}"
        lines.append(f"|{title}|{'<br>'.join(summary) or '缺数据'}|{status}|")
    lines.append("")
    if compact:
        lines.extend(
            ["", "<details><summary>查看完整指标、各期变化与来源</summary>", ""]
        )
    lines.extend(
        [
            "美元、港元为人民币中间价。欧元、英镑和百日元按 H.10 同日交叉换算。正变化表示外币相对人民币升值。广义美元指数单列。一般公共预算收支差额未计调入及结转，不能等同法定赤字。",
            "",
        ]
    )
    for topic, title in indicators.TOPICS.items():
        lines.extend(
            [
                "### " + title,
                "",
                "|指标|观察期|本期|同口径对照|数据状态|来源或发布日期|",
                "|---|---|---:|---|---|---|",
            ]
        )
        for key in grouped[topic]:
            row = rows[key]
            source = (
                f"[{row['published']}]({row['url']})"
                if row.get("url")
                else "、".join(row.get("vintages", {})) or "—"
            )
            state = _status(row)
            if preview and row["state"] == "baseline" and not row.get("waiting"):
                state = "可用"
            if key in panel["alerts"]:
                state = "复核 · " + state
            if "prior_value" in row:
                state += f"（前值 {number(dict(row, value=row['prior_value']))}）"
            lines.append(
                f"|{row['label']}|{row.get('period', '—')}|{number(row)}|{comparison(row) if 'value' in row else '—'}|{state}|{source}|"
            )
        lines.append("")
    if compact:
        lines.append("</details>")
    return "\n".join(lines)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=pit.DATA)
    cli.add_argument("--as-of", help="ISO datetime with timezone")
    cli.add_argument("--json", action="store_true")
    args = cli.parse_args()
    try:
        when = datetime.fromisoformat(args.as_of) if args.as_of else datetime.now(LOCAL)
        if when.utcoffset() is None or when > datetime.now(LOCAL):
            cli.error("use a past or current cutoff with timezone")
        packet = build(when, args.root)
    except ValueError as exc:
        cli.error(str(exc))
    if args.json:
        print(json.dumps(packet, ensure_ascii=False, allow_nan=False, indent=2))
    else:
        print(
            f"# 宏观跟踪 · {when.astimezone(LOCAL).isoformat(timespec='seconds')}\n\n只读预览，未与本机研究快照比较。\n"
        )
        print(render(packet, preview=True))


if __name__ == "__main__":
    main()
