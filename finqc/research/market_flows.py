"""Read-only public cross-market panel. Only --fetch / --record-ici write data."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from functools import partial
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
ONE_DAY = 0.8  # share of the 20-day net amount
UNITS = {
    "十亿美元": (10, "亿美元"),
    "百万美元": (0.01, "亿美元"),
    "美元": (1e-8, "亿美元"),
    "百万港元": (0.01, "亿港元"),
    "元": (1e-8, "亿元"),
    "吨": (1, "吨"),
}
# (channels in one row, whether they are flows). Balances show their change instead.
CHANNEL_ROWS = (
    (("南向当日净买入",), True),
    (("沪深融资余额",), False),
    (("美国商业银行存款余额", "其中大额定存"), False),
    (("美国货基月末投资",), False),
    (("外资净买美国长期证券", "其中美国国债", "其中美国股票"), True),
    (("外资持有美国短债的变化",), True),
    (("美国居民净买海外长期证券",), True),
    (("英格兰银行黄金托管量",), False),
)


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


def refresh(root: Path, selection: str) -> dict[str, str]:
    """Why each ``source/series`` was not refreshed."""
    planned, unknown = macro.plan(inputs(selection))
    failed = dict.fromkeys(unknown, "no registered source")
    for r in macro.run_plan(root / "macro", planned):
        if not r["ok"]:
            failed[f"{r['source']}/{r['series']}"] = r["error"]
    if selection in ("all", "cn"):
        failed |= etf.update_cn(root / "macro", instruments.fund_symbols())
    return failed


def _one_day(window: dict) -> bool:
    """The largest day alone makes up most of the net amount."""
    day = window["net"] - window["excluding_largest"]
    return abs(day) >= ONE_DAY * abs(window["net"])


def _change(old: dict, new: dict) -> str | None:
    if "net" not in old or old["end"] > new.get("end", old["end"]):
        return None
    if set(old["members"]) != set(new.get("members", [])):
        return "金额样本变化，暂停方向比较"
    if old["end"] == new["end"]:
        return "同一窗口净额修订" if old["net"] != new["net"] else None
    if old["flips"] or new["flips"]:
        return None
    # The table marks these windows as unfit for a direction, so the reminder says so too.
    note = "，但集中于一日，不作方向判断" if _one_day(old) or _one_day(new) else ""
    if old["net"] * new["net"] < 0 and abs(new["intensity"]) >= MIN_TURN:
        return ("20 日净额转正" if new["net"] > 0 else "20 日净额转负") + note
    delta = new["intensity"] - old["intensity"]
    if abs(delta) >= INTENSITY_MOVE:
        return f"20 日净创设强度变化 {delta * 100:+.2f} 个百分点{note}"
    return None


def build(
    when: datetime,
    root: Path,
    *,
    prices: dict | None = None,
    previous: dict | None = None,
    failed: Collection[str] = (),
) -> dict:
    """`failed` lists ``source/series`` keys, or maps them to the reasons."""
    packet = flows.panel(when, root, prices=prices, failed=tuple(failed))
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
    if isinstance(failed, Mapping):
        packet["failed_reasons"] = dict(failed)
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
    return "—" if v is None else f"{v:+.1%}"


def _money(row: dict, key: str = "net") -> str:
    return f"{row[key] / 1e8:+,.1f}" if key in row else "—"


def _usual(days: list[str]) -> str:
    return max(sorted(set(days)), key=days.count, default="—")


def _dated(day: str | None, usual: str) -> str:
    return "" if day in (None, usual) else f"（{day[5:]}）"


def _failures(packet: dict) -> str:
    """One sentence on the inputs of this panel that kept their older values."""
    reasons = packet.get("failed_reasons", {})
    used = {f"{source}/{series}" for source, series in inputs()}
    nav_days = {
        symbol: item.get("nav_day")
        for row in packet["groups"].values()
        for symbol, item in row.get("sources", {}).items()
    }
    failed: dict[tuple, list[str]] = defaultdict(list)
    for key in packet["failed"]:
        kind, _, name = key.partition("/")
        why = " ".join(reasons.get(key, "").split())[:100]
        if kind in ("etf", "nav"):
            failed[kind, nav_days.get(name) if kind == "nav" else None, why].append(
                name
            )
        elif key in used:
            failed["", None, why].append(key)
    parts = []
    for (kind, day, why), names in failed.items():
        text = "、".join(names) + {"etf": " 份额", "nav": " 净值"}.get(kind, "")
        if day:
            text = f"{len(names)} 只 ETF 净值停在 {day}，之后的份额变化未计入"
        parts.append(text + (f"（{why}）" if why else ""))
    return "未更新：" + "；".join(parts) + "。" if parts else ""


def calendar_notes(packet: dict) -> dict[str, str]:
    """By market, a trading calendar that ended before the cutoff, so later days have no window.

    The mainland one is stored to the end of a year. The others come with the market update and
    can end just before a holiday, so they count only when a product is waiting for them."""
    when = datetime.fromisoformat(packet["as_of"])
    notes = {}
    for market, currency, name, remedy in (
        ("cn", "CNY", "A 股", "需更新日历"),
        ("hk", "HKD", "港股", "随港股行情一起更新"),
        ("us", "USD", "美股", "随美股行情一起更新"),
    ):
        last = packet.get("calendars", {}).get(market, "9999")
        if last and last >= str(pit.closed_day(market, when)):
            continue
        waiting = any(
            item.get("status") == "calendar"
            for row in packet["groups"].values()
            if row["currency"] == currency
            for item in (
                row["quote"],
                *row.get("other_quotes", {}).values(),
                *row.get("sources", {}).values(),
            )
        )
        if market == "cn" or waiting:
            until = f"只到 {last}" if last else "缺失"
            notes[market] = (
                f"{name}交易日历{until}，此后的报价和份额无法核对窗口，{remedy}。"
            )
    return notes


def _state(row: dict, symbol: str) -> str:
    item = row.get("20", {}).get("products", {}).get(symbol, {})
    flag = item.get("status", row["sources"][symbol]["status"])
    return STATUS.get(flag, "可用" if item else "窗口不完整")


def _returns(quote: dict, usual: str) -> tuple[str, str, str]:
    """5 and 20 day returns and the distance from the 252-day high."""
    twenty = _pct(quote["twenty"]) if "twenty" in quote else STATUS[quote["status"]]
    return (
        _pct(quote.get("week")),
        twenty + _dated(quote.get("day"), usual),
        _pct(quote.get("from_high")),
    )


def _group_line(row: dict, products: list[str], price_day: str, cash_day: str) -> str:
    five, full = row.get("5", {}), row.get("20", {})
    net, largest = "、".join(sorted({_state(row, s) for s in products})), "—"
    if "net" in full:
        day = full["net"] - full["excluding_largest"]
        star = "＊" if _one_day(full) else ""
        net = _money(full) + star + _dated(full["end"], cash_day)
        largest = f"{full['largest_day'][5:]} {day / 1e8:+,.1f}"
    counts = [
        f"{len(w.get('members', []))}/{len(row['expected'])}" for w in (five, full)
    ]
    cells = [
        row["name"],
        *_returns(row["quote"], price_day),
        _money(five),
        net,
        _pct(full.get("intensity")),
        largest,
        " · ".join(dict.fromkeys(counts)),
    ]
    return f"|{'|'.join(cells)}|"


def _reading(item: dict, flow: bool) -> str:
    if "value" not in item:
        return STATUS[item["status"]]
    scale = UNITS[item["unit"]][0]
    windows = item.get("windows", {})
    if flow:
        text = f"{item['value'] * scale:+,.1f}"
        more = [f"{n} 日合计 {w['sum'] * scale:+,.1f}" for n, w in windows.items()]
        if not windows and "prior" in item:
            more = [f"前期 {item['prior'] * scale:+,.1f}"]
    else:
        text = f"{item['value'] * scale:,.0f}"
        more = [f"{n} 日 {w['change']:+.1%}" for n, w in windows.items()]
        if not windows and "prior" in item:
            more = [f"较前期 {item['value'] / item['prior'] - 1:+.1%}"]
    return text + (f"（{'，'.join(more)}）" if more else "")


def _position(item: dict) -> str:
    if "value" not in item:
        return STATUS[item["status"]]
    if "oi_share" not in item:
        return f"{item['value']:+,.0f}"
    prior = (
        f"（前期 {item['prior_oi_share']:+.1%}）" if "prior_oi_share" in item else ""
    )
    return f"{item['oi_share']:+.1%}{prior}"


def _channel_lines(channels: dict) -> list[str]:
    lines = ["|渠道|观察期|读数|", "|---|---|---|"]

    def add(title: str, items: dict[str, dict], read: Callable, width: int = 10):
        day = next(iter(items.values())).get("day", "—")
        text = "；".join(
            f"{name} {read(item)}{_dated(item.get('day'), day)}".lstrip()
            for name, item in items.items()
        )
        lines.append(f"|{title}|{day[:width]}|{text}|")

    for labels, flow in CHANNEL_ROWS:
        first = labels[0]
        add(
            f"{first}（{UNITS[channels[first]['unit']][1]}）",
            {"" if label == first else label: channels[label] for label in labels},
            partial(_reading, flow=flow),
            7 if flows.CHANNELS[first].release.period == "M" else 10,
        )
    futures: dict[str, dict[str, dict]] = defaultdict(dict)
    for item in channels.values():
        source, _, code = item["source"].partition("/")
        if source not in flows.CONTRACTS:
            continue
        title = "商品期货管理基金净多仓"
        if source == "cftc_tff":
            title = "股指期货杠杆基金净多仓，季月合约到期前后不可直接比"
            if code.startswith("ust"):
                title = "美债期货杠杆基金净多仓，含期现基差交易，不含 Ultra 合约"
        futures[title][flows.CONTRACTS[source][code]] = item
    for title, items in futures.items():
        # Snapshots before market_flows@2 hold the number of contracts only.
        shares = any("oi_share" in item for item in items.values())
        add(f"{title}（{'占持仓量' if shares else '手'}）", items, _position)
    return lines


def _product_lines(rows: dict) -> list[str]:
    details, others = [], []
    for row in rows.values():
        full = row.get("20", {})
        group = row["name"] + " " + row["currency"]
        for symbol, other in row.get("other_quotes", {}).items():
            others.append(
                f"|{group}|{symbol}|{other.get('day', '—')}|{'|'.join(_returns(other, other.get('day', '')))}|"
            )
        for symbol, source in row.get("sources", {}).items():
            if source["status"] == "quote_only":
                continue
            item = full.get("products", {}).get(symbol, {})
            state = _state(row, symbol)
            if source.get("refresh_failed"):
                state += "，本次更新失败"
            details.append(
                f"|{symbol}|{source.get('day', '—')}|{source.get('nav_day', '—')}|"
                f"{_pct(item.get('share_change'))}|{_money(item)}|{state}|"
            )
    lines = [
        "",
        "|产品|份额日|净值日|20 日份额变化|20 日净额（亿当地货币）|校验|",
        "|---|---|---|---:|---:|---|",
        *details,
    ]
    if others:
        lines += [
            "",
            "|同基准的其他产品|代码|行情日|5 日回报|20 日回报|距高点|",
            "|---|---|---|---:|---:|---:|",
            *others,
        ]
    return lines


def _hk_failure(reason: str) -> str:
    if reason.startswith("http_") and len(reason) == 8 and reason[5:].isdigit():
        return f"供应商返回 HTTP {reason[5:]}"
    return {
        "unmatched": "证券清单未唯一匹配港元基金",
        "empty": "供应商返回空表",
        "missing_session": "供应商未返回最新交易日",
        "permission": "供应商凭据或权限错误",
        "request": "供应商请求失败",
        "response": "供应商响应或数据异常",
    }.get(reason, "行情请求异常")


def render(packet: dict, *, compact: bool = False) -> str:
    """`compact` leaves out the table of single products."""
    rows = packet["groups"]
    lines = [
        "## 跨市场资金与配置复核",
        "",
        (
            f"截至 {datetime.fromisoformat(packet['as_of']):%Y-%m-%d %H:%M %z}。"
            "只代表所列产品。各渠道有重叠，不能相加推断全市场净买入。"
        ),
        "",
    ]
    if failures := _failures(packet):
        lines += [failures, ""]
    if notes := calendar_notes(packet):
        lines += ["".join(notes.values()), ""]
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
    # Products with an issuer or exchange share count, by group.
    funds = {
        key: [
            s for s, x in row.get("sources", {}).items() if x["status"] != "quote_only"
        ]
        for key, row in rows.items()
    }
    price_day = _usual(
        [r["quote"]["day"] for r in rows.values() if "day" in r["quote"]]
    )
    cash_day = _usual(
        [r["20"]["end"] for r in rows.values() if "net" in r.get("20", {})]
    )
    lines += [
        (
            f"行情日 {price_day}，资金日 {cash_day}，不同的另注。中证用全收益指数，其余用复权行情，"
            "高点取最近 252 个交易日的最高收盘。金额为亿当地货币，净额是净创设估计，含实物申赎，"
            "强度为净额占期初规模。＊ 表示最大单日的金额达到净额的八成，不作方向判断。"
            "覆盖为可估金额的产品数，5 日与 20 日不同时分列。"
        ),
        "",
        "|组别|5 日回报|20 日回报|距高点|5 日净额|20 日净额|强度|最大单日|覆盖|",
        "|---|---:|---:|---:|---:|---:|---:|---|---|",
        *(
            _group_line(rows[key], products, price_day, cash_day)
            for key, products in funds.items()
            if products
        ),
        "",
    ]
    for key, products in funds.items():
        if len(products) > 1:
            items = rows[key].get("20", {}).get("products", {})
            amounts = (
                f"{s.partition('.')[0]} "
                + (
                    _money(items[s])
                    if "net" in items.get(s, {})
                    else _state(rows[key], s)
                )
                for s in products
            )
            lines.append(f"- {rows[key]['name']} 20 日净额：{'，'.join(amounts)}。")
    for row in rows.values():
        if "method_change" in row:
            lines.append(
                f"- {row['name']} 的 20 日窗口跨过 {row['method_change']} 编制调整日。"
            )
    for key, reason in packet["changes"].items():
        lines.append(f"- {rows[key]['name']} · {reason}。")
    quotes: dict[str, list[str]] = defaultdict(list)
    missing_hk = []
    for key, row in rows.items():
        if funds[key]:
            continue
        name = row["name"]
        if row["currency"] == "HKD":
            symbol = row["quote"].get("source") or row["expected"][0]
            name += f"（{symbol}）"
            if reason := row["quote"].get("error"):
                lines.append(f"- 港股基金{name}尚未取得行情，{_hk_failure(reason)}。")
                continue
            if "day" not in row["quote"]:
                missing_hk.append(name)
                continue
        shown = " / ".join(_returns(row["quote"], price_day))
        quotes[row["tag"]].append(f"{name} {shown}")
    lines += ["", "只有行情的组别，依次为 5 日回报、20 日回报、距高点。", ""]
    lines += [f"- {tag}：{'；'.join(items)}。" for tag, items in quotes.items()]
    if missing_hk:
        lines.append(f"- 港股基金{'、'.join(missing_hk)}尚未取得行情。")
    gaps = []
    for pair, gap in packet["comparisons"].items():
        if "twenty" in gap:
            a, b = (rows[key]["name"] for key in pair.split("/"))
            gaps.append(
                f"{a} 相对 {b} {gap['twenty']:+.2f}{_dated(gap['day'], price_day)}"
            )
    lines += [
        "",
        "同币种、同起止日的 20 日回报差（百分点）："
        + ("；".join(gaps) or "缺少可比收益")
        + "。",
        "",
        *_channel_lines(packet["channels"]),
    ]
    if not compact:
        lines += _product_lines(rows)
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
        failed = refresh(args.root, args.fetch) if args.fetch else {}
        when = datetime.fromisoformat(args.as_of) if args.as_of else datetime.now(LOCAL)
        if when.utcoffset() is None or when > datetime.now(LOCAL):
            parser.error("use a past or current cutoff with timezone")
        packet = build(when, args.root, failed=failed)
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
