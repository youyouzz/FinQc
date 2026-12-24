"""Offline household review of current assets, cash needs and verified real returns."""

from __future__ import annotations

import argparse
import math
import os
from datetime import date, datetime
from pathlib import Path

from finqc.features import monitor, pit
from finqc.research.archive import LOCAL, previous, private_dir, publish

VERSION = "household_finance@1"


def _finite(value: float, *, positive: bool = False) -> float:
    if not math.isfinite(value) or value < 0 or (positive and value == 0):
        raise ValueError("invalid amount or rate")
    return value


def actual_return(period: dict, as_of: date) -> dict:
    """Verified flow-free holding period, with costs NOT already included in closing value."""
    if (
        not date.fromisoformat(period["start"])
        < date.fromisoformat(period["end"])
        <= as_of
    ):
        raise ValueError("invalid measurement dates")
    if period["currency"] not in ("CNY", "USD", "HKD") or period["external_flows"] != 0:
        raise ValueError("split periods at every external cash flow")
    opening = _finite(period["opening"], positive=True)
    closing = _finite(period["closing"]) - _finite(period["unbooked_costs"])
    fx0 = _finite(period["start_cny_per_unit"], positive=True)
    fx1 = _finite(period["end_cny_per_unit"], positive=True)
    if period["currency"] == "CNY" and (fx0 != 1 or fx1 != 1):
        raise ValueError("CNY conversion must be at par")
    real = (
        closing
        * fx1
        / (opening * fx0)
        / _finite(1 + period["cpi_change"], positive=True)
    )
    return {
        "start": period["start"],
        "end": period["end"],
        "currency": period["currency"],
        "net_local": closing / opening - 1,
        "real_cny": real - 1,
    }


def review(plan: dict, today: date, quote: tuple[str, float] | None) -> dict:
    """Keep confirmed reserves and long-term funds separate. Never infer authority from balances."""
    if date.fromisoformat(plan["as_of"]) > today:
        raise ValueError("future input")
    funds = {}
    for currency, total in plan["financial_assets"].items():
        if total is None:
            continue
        confirmed = plan.get("confirmed", {}).get(currency, {})
        amounts = {key: confirmed.get(key) for key in ("reserve", "long_term")}
        if sum(_finite(v) for v in amounts.values() if v is not None) > _finite(total):
            raise ValueError("confirmed amounts exceed balance")
        funds[currency] = {"total": total, **amounts}

    annual = plan["annual_cny"]
    budget = _finite(annual["parents"])
    personal = _finite(annual["self"])
    pension = _finite(annual["pension"])
    rent = _finite(annual["net_rent"])
    data = {
        "version": VERSION,
        "input_day": plan["as_of"],
        "source": plan["source"],
        "funds": funds,
        "debt": _finite(plan["debt"]),
        "budget": budget,
        "personal": personal,
        "pension": pension,
        "rent": rent,
        "net": pension + rent - budget,
        "half_rent_net": pension + rent / 2 - budget,
        "periods": [actual_return(p, today) for p in plan["verified_periods"]],
    }
    if quote is not None:
        day, rate = quote
        if date.fromisoformat(day) > today:
            raise ValueError("future quote")
        data.update(
            fx_day=day,
            cny_per_hkd=rate,
            hkd_budget=personal / _finite(rate, positive=True),
        )
    return data


def render(s: dict, old: dict, when: datetime) -> str:
    def amount(x: float | None) -> str:
        return "待核实" if x is None else f"{x:,.0f}"

    lines = [
        f"# 家庭长期理财复盘 · {when:%Y-%m-%d}",
        "",
        f"余额与预算截至 {s['input_day']}。{s['source']}。",
        "",
        "## 本期变化",
        "",
    ]
    if not old:
        lines.append("首次按此口径建档。")
    elif s["funds"] == old["funds"] and s["input_day"] == old["input_day"]:
        lines.append("没有新的余额记录，无法判断实际盈亏。")
    else:
        for c, account in s["funds"].items():
            if c in old["funds"]:
                delta = account["total"] - old["funds"][c]["total"]
                lines.append(f"- {c} 总额较上期变化 {delta:+,.0f}，含出入金影响。")
                for k, label in (("reserve", "流动储备"), ("long_term", "长期闲置")):
                    if account[k] != old["funds"][c][k]:
                        lines.append(
                            f"- {c} {label}由 {amount(old['funds'][c][k])} 变为 {amount(account[k])}。"
                        )
    if old and old["net"] != s["net"]:
        lines.append(
            f"境内非工资年度收支差额较上期变化 {s['net'] - old['net']:+,.0f} 元。"
        )
    if (when.date() - date.fromisoformat(s["input_day"])).days > 180:
        lines.append("资料已超过半年，需更新余额和账单。")
    lines += [
        "",
        "## 各币种可用资金",
        "",
        "|币种|金融资产总额|已确认流动储备|已确认长期闲置资金|",
        "|---|---:|---:|---:|",
    ]
    for c, account in s["funds"].items():
        lines.append(
            f"|{c}|{amount(account['total'])}|{amount(account['reserve'])}|{amount(account['long_term'])}|"
        )
    lines += [
        "",
        "金额按原币列示。流动储备优先满足生活、医疗和已知支出。长期闲置资金须另行确认权属和期限，未确认部分不计入可投资额度。境内外不互相抵扣。",
        "",
        "## 日常现金流",
        "",
        f"- 境内年度预算 {s['budget']:,.0f} 元，现有养老金 {s['pension']:,.0f} 元，净租金 {s['rent']:,.0f} 元。",
        f"- 不含工资与投资收益，按当前预算年结余 {s['net']:+,.0f} 元。净租金减半时为 {s['half_rent_net']:+,.0f} 元。",
        f"- 个人年度预算 {s['personal']:,.0f} 元人民币。",
    ]
    if "hkd_budget" in s:
        lines.append(
            f"- 按 {s['fx_day']} 美联储 H.10 同日交叉汇率（DEXCHUS ÷ DEXHKUS）约合 {s['hkd_budget']:,.0f} 港元，仅作支出对照，未计换汇费用。"
        )
    else:
        lines.append("- 缺少近期同日汇率，本期不做预算折算。")
    if s["debt"]:
        lines.append("有负债记录，以上差额尚未扣除还本付息。")
    lines += ["", "## 实际购买力", ""]
    if not s["periods"]:
        lines.append("暂无核实过的区间净值、出入金、汇率和成本数据，暂不计算实际回报。")
    for p in s["periods"]:
        lines.append(
            f"- {p['currency']} {p['start']} 至 {p['end']}，本币净收益 {p['net_local']:.2%}，人民币实际收益 {p['real_cny']:.2%}。"
        )
    return "\n".join(lines)


def run(*, due_only: bool) -> Path | None:
    folder = private_dir("household")
    now = datetime.now(LOCAL)
    old = previous(folder, "finance", now) or {}
    if due_only and old:
        prior = date.fromisoformat(old["as_of"])
        if (prior.year, prior.month <= 6) == (now.year, now.month <= 6):
            return None
    plan = pit.local_record(folder / "plan.private.json", now)
    try:
        quote = monitor.fx(now, pit.DATA)
    except (FileNotFoundError, ValueError):
        quote = None
    snapshot = review(plan, now.date(), quote)
    return publish(folder, "finance", now, snapshot, render(snapshot, old, now))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--due-only", action="store_true")
    args = parser.parse_args()
    try:
        result = run(due_only=args.due_only)
    except Exception as exc:  # noqa: BLE001 -- never echo private values
        # A scheduler must never receive account data, even as part of a parse error.
        raise SystemExit(f"local review failed ({type(exc).__name__})") from None
    print(result or "local review not due")
