"""Render the daily market state as a Chinese Markdown report.

The report shows states and rule-based suggestions only: no amounts, no personal holdings.
Alert changes and data warnings come first.
"""

from __future__ import annotations

from datetime import date

from finqc.monitor import freshness
from finqc.monitor.alert_log import Change
from finqc.monitor.state import (
    SHARED_ALERTS,
    IndexState,
    MarketState,
    ValuationState,
    Value,
)
from finqc.strategies import regime
from finqc.strategies.valuation_bands import CSI300_V2

ADVICE = {"buy_opportunity": "买入（机会）", "wait": "观望", "buy": "买入"}
VIX_LABEL = {"panic": "恐慌", "complacent": "过于乐观", "normal": "正常"}
MISSING = "数据缺失"


def _pct(value: Value | float | None, digits: int = 1, sign: bool = True) -> str:
    x = value.value if isinstance(value, Value) else value
    if x is None:
        return MISSING
    return f"{x * 100:{'+' if sign else ''}.{digits}f}%"


def _num(value: Value, fmt: str = ".2f", suffix: str = "") -> str:
    return MISSING if value.value is None else f"{value.value:{fmt}}{suffix}"


def _pp(value: Value, sign: bool = True) -> str:
    return (
        MISSING if value.value is None else f"{value.value:{'+' if sign else ''}.2f}pp"
    )


def _when(value: Value) -> str:
    return f"（{value.date.isoformat()}）" if value.date else ""


def _trend(index: IndexState) -> str:
    if index.ma200_gap.value is None:
        return MISSING
    side = "上方" if index.ma200_gap.value > 0 else "**下方**"
    days = (
        ""
        if index.ma200_streak.value is None
        else f" {abs(int(index.ma200_streak.value))} 天"
    )
    return f"{_pct(index.ma200_gap)}（{side}{days}）"


def alert_text(alert: str, state: MarketState, symbol: str) -> str:
    us = state.us
    index = next((i for i in us.indices if i.symbol == symbol), None)
    name = index.name if index else symbol
    if alert == regime.BELOW_MA200:
        gap = _pct(index.ma200_gap) if index else MISSING
        band = regime.DEFAULT_THRESHOLDS.ma200_band_pct
        return f"{name} 跌破 200 日均线（{gap}；回到均线上方 {band:g}% 才解除）"
    if alert == regime.VIX_PANIC:
        th = regime.DEFAULT_THRESHOLDS
        stay = th.vix_panic - th.vix_stay_margin
        return f"VIX 恐慌预警（{_num(us.vix, '.1f')}；≥{th.vix_panic:g} 触发，降到 {stay:g} 以下才解除）"
    if alert == regime.HY_STRESS:
        return f"高收益债利差预警（{_num(us.hy_spread, '.2f', '%')}，3个月 {_pp(us.hy_3m_change)}）"
    if alert == regime.CURVE_INVERTED:
        return f"10年-3个月期限利差倒挂（{_pp(us.term_spread)}）"
    if alert == regime.NARROW_BREADTH:
        return f"市场宽度收窄：RSP 3个月相对 SPY {_pct(us.breadth_3m)}，上涨集中在少数权重股"
    return f"{name} {alert}"


def _unique(state: MarketState, pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Index alerts in index order, then each market-wide alert once (every index shares it)."""
    order = {i.symbol: k for k, i in enumerate(state.us.indices)}
    own = sorted(
        ((s, a) for s, a in pairs if a not in SHARED_ALERTS),
        key=lambda p: (order.get(p[0], len(order)), p[1]),
    )
    shared = sorted({a for _, a in pairs if a in SHARED_ALERTS})
    first = {a: next(s for s, b in pairs if b == a) for a in shared}
    return own + [(first[a], a) for a in shared]


def _reason(index: IndexState) -> str:
    if index.advice == "buy_opportunity":
        return "距高点回撤 ≥20% 或 VIX ≥30，历史上往往是长期买点"
    if index.advice == "wait":
        if index.ma200_gap.value is not None and index.ma200_gap.value < 0:
            return "处于 200 日均线下方，等重回均线上方再买"
        return "高收益债利差触发预警，信用市场偏紧"
    if index.advice == "buy":
        return "趋势向上，信用市场正常"
    return MISSING


def _valuation(v: ValuationState, lines: list[str]) -> None:
    candidate = "" if v.version.startswith("csi300") else "（候选，尚未采用）"
    lines += [f"### {v.name} 估值分档{candidate}", "", "| 项目 | 数值 |", "|---|---|"]
    pct = MISSING if v.pctile.value is None else f"{v.pctile.value:.0f}"
    lines.append(
        f"| 最新股债利差{_when(v.erp)} | {_num(v.erp, '.2f', '%')}（历史分位 {pct}） |"
    )
    if v.signal_date is not None and v.signal_target is not None:
        p = "" if v.signal_pctile is None else f"分位 {v.signal_pctile:.0f} → "
        lines.append(
            f"| 最近月末信号（{v.signal_date.isoformat()}） | {p}股票仓位 {v.signal_target:.0f}% |"
        )
    else:
        lines.append(f"| 最近月末信号 | {MISSING} |")
    if v.eps_ratio is not None:
        if v.eps_ratio.value is None:
            check = MISSING
        else:
            below = v.eps_ratio.value < (
                CSI300_V2.eps_cut.threshold if CSI300_V2.eps_cut else 0
            )
            check = f"盈利为 3 年高点的 {v.eps_ratio.value * 100:.1f}%" + (
                "，降一档" if below else ""
            )
        lines.append(f"| 盈利检查 | {check} |")
    if v.target is None:
        lines.append(f"| 若本月末按最新数据 | {MISSING} |")
    else:
        lines.append(
            f"| 若本月末按最新数据 | 档位 {v.label} → **股票仓位 {v.target:.0f}%** |"
        )
    lines.append("")
    if v.changed is True:
        lines.append(
            f"> 最新数据对应的目标仓位（{v.target:.0f}%）与上个月末信号"
            f"（{v.signal_target:.0f}%）不同；如果月末仍是这样，下月目标将调整。"
        )
    elif v.changed is False:
        lines.append("> 最新数据对应的目标仓位与上个月末信号相同，不用调仓。")
    lines.append("")


def render(
    state: MarketState, report_date: date, changes: list[Change], warnings: list[str]
) -> str:
    us, cn = state.us, state.cn
    lines = [f"# FinQc 市场日报 · {report_date.isoformat()}", ""]
    if warnings:
        lines += [*warnings, ""]

    if changes:
        lines += ["## 告警变化", ""]
        entered = _unique(
            state, [(c.symbol, a) for c in changes for a in sorted(c.entered)]
        )
        cleared = _unique(
            state, [(c.symbol, a) for c in changes for a in sorted(c.cleared)]
        )
        lines += [f"- 🔴 新增：{alert_text(a, state, s)}" for s, a in entered]
        lines += [f"- 🟢 解除：{alert_text(a, state, s)}" for s, a in cleared]
        lines.append("")

    lines += [f"## 美股 · 指数状态（{us.session.isoformat()}）", ""]
    header = " | ".join(i.name for i in us.indices)
    lines += [f"| 指标 | {header} |", "|---|" + "---|" * len(us.indices)]
    lines.append(
        "| 最新收盘 | "
        + " | ".join(f"{_num(i.close)}{_when(i.close)}" for i in us.indices)
        + " |"
    )
    lines.append(
        "| 相对200日均线 | " + " | ".join(_trend(i) for i in us.indices) + " |"
    )
    lines.append(
        "| 距历史高点 | " + " | ".join(_pct(i.drawdown) for i in us.indices) + " |"
    )
    lines.append("")

    vix_p = (
        ""
        if us.vix_pctile.value is None
        else f"，近10年 {us.vix_pctile.value:.0f} 分位"
    )
    vix_label = VIX_LABEL.get(us.vix_label or "", MISSING)
    lines += ["## 美股 · 市场环境", "", "| 指标 | 数值 | 状态 |", "|---|---|---|"]
    lines.append(
        f"| VIX 波动率 | {_num(us.vix, '.1f')}{vix_p}{_when(us.vix)} | {vix_label} |"
    )
    lines.append(
        f"| 高收益债利差 | {_num(us.hy_spread, '.2f', '%')}（3个月 {_pp(us.hy_3m_change)}）"
        f"{_when(us.hy_spread)} | — |"
    )
    lines.append(
        f"| 10年-3个月利差 | {_pp(us.term_spread)}{_when(us.term_spread)} | — |"
    )
    lines.append(
        f"| 市场宽度（RSP/SPY 3个月） | {_pct(us.breadth_3m)}{_when(us.breadth_3m)} | — |"
    )
    lines.append("")

    active = _unique(
        state, [(i.symbol, a) for i in us.indices for a in sorted(i.alerts)]
    )
    title = f"需留意（{len(active)} 项预警）" if active else "无预警"
    lines += [f"## 综合风险：{title}", ""]
    lines += [f"- {alert_text(a, state, s)}" for s, a in active]
    lines += ["", "> 预警用于风险管理，不预测涨跌。", ""]

    lines += ["## 美股建议", "", "| 指数 | 建议 | 理由 |", "|---|---|---|"]
    for i in us.indices:
        advice = ADVICE.get(i.advice or "", MISSING)
        lines.append(f"| {i.name} | **{advice}** | {_reason(i)} |")
    lines += ["", "> 建议只反映当天的市场状态；“观望”不是卖出信号。", ""]

    csi = cn.csi300
    spread = Value()
    if cn.cn10y.value is not None and cn.us10y.value is not None:
        spread = Value(cn.cn10y.value - cn.us10y.value, cn.cn10y.date)
    lines += [f"## 境内 · {cn.session.isoformat()}", "", "| 指标 | 数值 |", "|---|---|"]
    lines.append(f"| 沪深300 收盘 | {_num(csi.close)}{_when(csi.close)} |")
    lines.append(f"| 沪深300 相对200日均线 | {_trend(csi)} |")
    lines.append(f"| 沪深300 距历史高点 | {_pct(csi.drawdown)} |")
    lines.append(f"| 中国10年国债 | {_num(cn.cn10y, '.2f', '%')}{_when(cn.cn10y)} |")
    lines.append(f"| 中美10年利差 | {_pp(spread)} |")
    lines.append("")
    for v in cn.valuations:
        _valuation(v, lines)
    bands = "｜".join(
        (
            f"≥{lo:g}"
            if k == 0
            else f"{lo:g}–{CSI300_V2.bands[k - 1][0]:g}"
            if lo
            else f"<{CSI300_V2.bands[k - 1][0]:g}"
        )
        + f" → {w:g}%"
        for k, (lo, w) in enumerate(CSI300_V2.bands)
    )
    lines += [
        f"档位：{bands}",
        "",
        (
            "> 每月最后一个交易日按股债利差分位定仓位，其余放国债；沪深300 盈利低于过去 3 年"
            "最高值的 95% 时再降一档。分位只用当时之前的历史。"
        ),
        "",
    ]

    lines += ["## 说明", ""]
    lines.append("- 规则版本：" + "、".join(sorted(state.versions.values())))
    lines.append("- 特征版本：" + "、".join(state.features))
    if state.missing:
        lines.append("- 数据缺失：" + "；".join(state.missing))
    lines += [f"- {n}" for n in state.notes]
    lines += ["", "*仅供参考，不构成投资建议。*", ""]
    return "\n".join(lines)


def warnings_for(state: MarketState) -> list[str]:
    return freshness.warnings(state.checks)
