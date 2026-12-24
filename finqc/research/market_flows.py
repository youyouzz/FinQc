"""Read-only public cross-market panel. Only --fetch / --record-ici write data."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from finqc.features import instruments, pit
from finqc.features import market_flows as flows
from finqc.ingest import etf, macro, us_etf
from finqc.research.archive import LOCAL

STATUS = {
    "missing": "缺数据",
    "stale": "过期",
    "failed": "更新失败",
    "calendar": "缺交易日历",
    "shares": "仅份额",
    "gap": "窗口不完整",
    "event": "待查拆并",
    "mismatch": "规模不符",
}


# Research reminders only, expressed in fractions of opening AUM.
MIN_TURN = 0.005
INTENSITY_MOVE = 0.02
ISSUER_FUNDS = frozenset(us_etf.SYMBOLS)


def inputs(selection: str = "all") -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if selection in ("all", "cn"):
        pairs.extend(
            ("csindex", g["tr"])
            for g in instruments.fund_groups().values()
            if g.get("tr")
        )
    if selection in ("all", "us"):
        pairs.extend(
            ("etf", s) for s in sorted(ISSUER_FUNDS & instruments.fund_symbols())
        )
    if selection in ("all", "channels"):
        pairs.extend(flows.channel_inputs())
    return pairs


def refresh(root: Path, selection: str) -> list[str]:
    planned, failed = macro.plan(inputs(selection))
    failed.extend(
        f"{r['source']}/{r['series']}"
        for r in macro.run_plan(root / "macro", planned)
        if not r["ok"]
    )
    if selection in ("all", "cn"):
        failed.extend(etf.update_cn(root / "macro", instruments.fund_symbols()))
    return failed


def _change(old: dict, new: dict) -> str | None:
    if "net" not in old or old["end"] > new.get("end", old["end"]):
        return None
    if set(old["members"]) != set(new.get("members", [])):
        return "金额样本变化，暂停方向比较"
    if old["end"] == new["end"]:
        return "同一窗口净额修订" if old["net"] != new["net"] else None
    if old["flips"] or new["flips"]:
        return None
    if old["net"] * new["net"] < 0 and abs(new["intensity"]) >= MIN_TURN:
        return "20 日净额转正" if new["net"] > 0 else "20 日净额转负"
    delta = new["intensity"] - old["intensity"]
    if abs(delta) >= INTENSITY_MOVE:
        return f"20 日净创设强度变化 {delta * 100:+.2f} 个百分点"
    return None


def build(
    when: datetime,
    root: Path,
    *,
    prices: dict | None = None,
    previous: dict | None = None,
    failed: tuple[str, ...] = (),
) -> dict:
    packet = flows.panel(when, root, prices=prices, failed=failed)
    changes = {}
    prior = (previous or {}).get("groups", {})
    for key, row in packet["groups"].items():
        if "expected" not in row:
            continue
        sources = row.setdefault("sources", {})
        for symbol in row["expected"]:
            if symbol.endswith((".SH", ".SZ")) or symbol in ISSUER_FUNDS:
                continue
            if sources.get(symbol, {}).get("status", "missing") == "missing":
                sources[symbol] = {"status": "quote_only"}
        if any(
            item.get("refresh_failed") or item["status"] == "failed"
            for item in sources.values()
        ):
            continue
        if reason := _change(prior.get(key, {}).get("20", {}), row.get("20", {})):
            changes[key] = reason
    packet.update(changes=changes, failed=list(failed))
    return packet


def covered_benchmarks(packet: dict) -> list[str]:
    """Benchmarks with a valid return or creation estimate. Empty groups stay out of the index."""
    return [
        f"benchmark:{key}"
        for key, row in packet["groups"].items()
        if "expected" in row
        and (row["quote"].get("status") == "ok" or "net" in row.get("20", {}))
    ]


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v:+.2%}"


def _money(row: dict, key: str = "net") -> str:
    return f"{row[key] / 1e8:+,.2f}" if key in row else "—"


def render(packet: dict, *, compact: bool = False) -> str:
    rows = packet["groups"]
    eligible = sum(len(r.get("20", {}).get("members", [])) for r in rows.values())
    expected = sum(len(r.get("expected", [])) for r in rows.values())
    quote_only = [
        s
        for row in rows.values()
        for s, item in row.get("sources", {}).items()
        if item["status"] == "quote_only"
    ]
    lines = [
        "## 跨市场资金与配置复核",
        "",
        (
            f"截至 {packet['as_of']}。登记 {expected} 只 ETF，其中 {expected - len(quote_only)} 只已接入份额来源，"
            f"{eligible} 只可估算 20 日净创设。"
            "仅代表所列产品。各渠道有重叠，不能相加推断全市场净买入。"
        ),
        "",
    ]
    if packet["failed"]:
        lines += ["未能刷新 " + "、".join(packet["failed"]), ""]
    ici = packet["ici"]
    if ici["status"] == "ok":
        lines += [
            (
                f"[ICI](https://www.ici.org/research/stats/combined_flows) 截至 {ici['day']} 当周"
                f"（{ici['published']} 发布，亿美元），美国长期共同基金 {10 * ici['mutual']:+.1f}，"
                f"ETF 净发行 {10 * ici['issuance']:+.1f}，合计 {10 * ici['combined']:+.1f}。"
            ),
            "",
        ]
    else:
        lines += ["ICI 长期基金周估计" + STATUS[ici["status"]] + "，需查当期公告。", ""]
    sectors = [r for r in rows.values() if r["tag"] == "美股行业"]
    covered = [r["20"] for r in sectors if "net" in r.get("20", {})]
    if covered and len({(r["start"], r["end"]) for r in covered}) == 1:
        lines += [
            (
                f"美股行业截至 {covered[0]['end']} 的 20 日样本覆盖 {len(covered)}/{len(sectors)} 组，"
                f"{sum(r['net'] > 0 for r in covered)} 组净创设，"
                f"{sum(r['flips'] for r in covered)} 组剔除最大单日后方向反转。"
            ),
            "",
        ]
    for row in rows.values():
        if "method_change" in row:
            lines.append(
                f"- {row['name']} 的 20 日窗口跨过 {row['method_change']} 编制调整日。"
            )
    for key, reason in packet["changes"].items():
        lines.append(f"- {rows[key]['name']} · {reason}。")
    lines += ["", "同币种、同起止日的 20 日回报差（百分点）", ""]
    for pair, gap in packet["comparisons"].items():
        if "twenty" in gap:
            a, b = pair.split("/")
            lines.append(
                f"- {rows[a]['name']} 相对 {rows[b]['name']} {gap['twenty']:+.2f}（{gap['day']}）。"
            )
    if not any("twenty" in gap for gap in packet["comparisons"].values()):
        lines.append("缺少可比收益。")
    if compact:
        lines += ["", "<details><summary>跨境、存款、货基、黄金托管与杠杆</summary>"]
    lines += [
        "",
        "单列交易、余额和期货净仓，仓位用两期实报日。英格兰银行托管量仅覆盖该行金库。",
        "",
        "|渠道|观察日|读数|前一期|来源|",
        "|---|---|---:|---:|---|",
    ]
    for label, item in packet["channels"].items():
        unit = item["unit"]
        value = (
            f"{item['value']:,.2f} {unit}"
            if "value" in item
            else STATUS[item["status"]]
        )
        prior = (
            f"{item['prior']:,.2f}（{item['prior_day']}）" if "prior" in item else "—"
        )
        lines.append(
            f"|{label}|{item.get('day', '—')}|{value}|{prior}|{item['source']}|"
        )
    if compact:
        lines += ["", "</details>"]
        lines += ["", "<details><summary>各组收益、净创设及产品覆盖</summary>"]
    lines += [
        "",
        (
            "金额为亿当地货币。组内只加总同基准、同币种、同窗口的金额。强度为净额占期初规模比例。"
            "剔除额为去掉组内绝对净额最大的一天后重算，＊表示方向反转。"
        ),
        "",
        "|组别与行情来源|行情日|5 日回报|20 日回报|资金日|5 日净额|20 日净额|强度|剔除额|5 日 / 20 日覆盖|",
        "|---|---|---:|---:|---|---:|---:|---:|---:|---|",
    ]
    details = []
    other_quotes = []
    for row in rows.values():
        q = row["quote"]
        five, full = row.get("5", {}), row.get("20", {})
        status = STATUS.get(q["status"], "")
        group = row["name"] + " " + row["currency"]
        cover = (
            " · ".join(
                f"{len(w.get('members', []))}/{len(row['expected'])}"
                for w in (five, full)
            )
            if "expected" in row
            else "企业"
        )
        lines.append(
            f"|{group} · {q.get('source', '')}|{q.get('day', '')} {status}|{_pct(q.get('week'))}|"
            f"{_pct(q.get('twenty'))}|{full.get('end', five.get('end', '—'))}|{_money(five)}|"
            f"{_money(full)}|{_pct(full.get('intensity'))}|{_money(full, 'excluding_largest')}"
            f"{'＊' if full.get('flips') else ''}|{cover}|"
        )
        for symbol, other in row.get("other_quotes", {}).items():
            other_quotes.append(
                f"|{group}|{symbol}|{other.get('day', '—')} {STATUS.get(other['status'], '')}|"
                f"{_pct(other.get('week'))}|{_pct(other.get('twenty'))}|"
            )
        for symbol, source in row.get("sources", {}).items():
            if source["status"] == "quote_only":
                continue
            item = full.get("products", {}).get(symbol, {})
            flag = item.get("status", source["status"])
            state = STATUS.get(flag, "可用" if item else "窗口不完整")
            if source.get("refresh_failed"):
                state += "，本次更新失败"
            details.append(
                f"|{symbol}|{source.get('day', '—')}|{full['end'] if 'net' in item else '—'}|{_pct(item.get('share_change'))}|"
                f"{_money(item)}|{state}|"
            )
    lines += [
        "",
        (
            "中证使用全收益指数，证券使用复权行情。净创设估计含实物申赎。企业股票不计算基金申赎。"
            "价格、借款和持仓的变化各有含义，不能代替申赎。"
        ),
        "",
        "暂未接入份额，仅跟踪可用报价的产品有 " + "、".join(quote_only) + "。"
        if quote_only
        else "",
        "",
        "|产品|份额日|资金日|20 日份额变化|净额（亿本币）|校验|",
        "|---|---|---|---:|---:|---|",
        *details,
    ]
    if other_quotes:
        lines += [
            "",
            "|同基准的其他产品|代码|行情日|5 日回报|20 日回报|",
            "|---|---|---|---:|---:|",
            *other_quotes,
        ]
    if compact:
        lines += ["", "</details>"]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=pit.DATA)
    parser.add_argument("--json", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--as-of", help="ISO timestamp with timezone")
    mode.add_argument("--fetch", choices=["cn", "us", "channels", "all"])
    mode.add_argument(
        "--record-ici", nargs=4, metavar=("WEEK", "PUBLISHED", "MUTUAL_BN", "ETF_BN")
    )
    args = parser.parse_args()
    try:
        if args.record_ici:
            week, published, mutual, issuance = args.record_ici
            etf.record_ici(
                args.root / "macro", week, published, float(mutual), float(issuance)
            )
        failed = refresh(args.root, args.fetch) if args.fetch else []
        when = datetime.fromisoformat(args.as_of) if args.as_of else datetime.now(LOCAL)
        if when.utcoffset() is None or when > datetime.now(LOCAL):
            parser.error("use a past or current cutoff with timezone")
        packet = build(when, args.root, failed=tuple(failed))
    except ValueError as error:
        parser.error(str(error))
    print(
        json.dumps(packet, ensure_ascii=False, allow_nan=False, indent=2)
        if args.json
        else render(packet)
    )
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
