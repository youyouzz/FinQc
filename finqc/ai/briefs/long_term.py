"""Generate a local research packet. No household input or trading interfaces."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from itertools import islice
from pathlib import Path

from finqc.ai.briefs import updates
from finqc.ai.forecasts import credit
from finqc.features import china_macro as official
from finqc.features import (
    commodities,
    instruments,
    macro_inputs,
    monitor,
    pit,
    subjects,
    tenday_prices,
)
from finqc.features import macro_watch as watch_inputs
from finqc.features import (
    market_flows as flow_inputs,
)
from finqc.ingest import etf, faults, macro, nbs_tenday
from finqc.ingest.china import FEEDS
from finqc.ingest.shfe import STOCKS
from finqc.research import (
    china_macro,
    evidence,
    macro_watch,
    market_flows,
    report_index,
    reviews,
    tracking,
    valuation,
)
from finqc.research.archive import LOCAL, previous, private_dir, publish, records


def periods(when: datetime) -> dict[str, str]:
    day = when.astimezone(LOCAL).date()
    return {
        "month": f"{day:%Y-%m}",
        "quarter": f"{day.year}Q{(day.month - 1) // 3 + 1}",
        "half": f"{day.year}H{1 + (day.month - 1) // 6}",
    }


def requests(specs: tuple[monitor.Series, ...]) -> list[tuple[str, str]]:
    """The (source, series) pairs `refresh` asks for, beside the mainland funds."""
    pairs = [(spec.source, spec.code) for spec in specs]
    pairs.extend((raw.source, raw.series) for raw in watch_inputs.INPUTS)
    pairs.extend(market_flows.inputs())
    pairs.append(("shfe", "weekly"))
    pairs.extend(("shfe_stock", code) for code in STOCKS)
    pairs.append(("nbs_tenday", "prices"))
    return pairs


def refresh(specs: tuple[monitor.Series, ...]) -> dict[str, str]:
    """Why each ``source/series`` kept its old version, as a kind of `updates.FAULTS`.

    ``lost`` marks a series that was stored with a weaker optional column. Uses the existing
    validation and immutable vintages, and keeps credentials and exception texts out."""
    planned, missing = macro.plan(requests(specs))
    errors = dict.fromkeys(missing, "no registered source")
    lost: list[str] = []
    errors |= etf.update_cn(macro.ROOT, instruments.fund_symbols(), lost)
    kinds = {key: faults.fault(detail) for key, detail in errors.items()}
    kinds |= dict.fromkeys(lost, "lost")
    kinds |= faults.kinds(macro.run_plan(macro.ROOT, planned))
    faults.note("refresh", kinds)
    return kinds


def number(x: float | None, fmt: str = ",.2f") -> str:
    return "—" if x is None else format(x, fmt)


def change(row: dict, before: dict) -> str:
    if "value" not in row or "value" not in before:
        return "—"
    if before["day"] == row["day"] and row["value"] == before["value"]:
        return "未更新"
    return number(row["value"] - before["value"], "+.4f")


def _name(snapshot: dict, iid: str) -> str:
    known = snapshot["instruments"].get(iid, {}).get("name")
    return known or snapshot["subject_names"][iid]


def review(snapshot: dict, old: dict) -> list[str]:
    notes = []
    if not old:
        notes.append("首次建档，尚无上期。")
    for iid, reasons in snapshot["tracking"]["alerts"].items():
        notes.append(f"{_name(snapshot, iid)} ({iid}) " + "。".join(reasons) + "。")
    watch = snapshot.get("macro_watch", {})
    if changes := watch.get("alerts"):
        topics = {watch["rows"][k]["topic"] for k in changes}
        notes.append(
            f"宏观跟踪有 {len(topics)} 个专题、{len(changes)} 项变化待复核，详见下表。"
        )
    return notes or ["已有数据未触发复核阈值。事件与定性风险另查原始公告。"]


def _states(rows: list[dict]) -> str:
    """Alerts by name, extremes by number: a report can hold more than a dozen."""
    alerts = [r["label"] for r in rows if r["id"].startswith("alert:")]
    parts = [f"{len(alerts)} 条警报（{'、'.join(alerts)}）"] if alerts else []
    if extremes := len(rows) - len(alerts):
        parts.append(f"{extremes} 个极端读数")
    return "和 ".join(parts)


def _confirmed(rows: list[dict]) -> str:
    """The rows can come from several reports, so one day may not hold for all of them."""
    days = sorted({r["seen"] for r in rows if r["seen"]})
    if not days:
        return "日期不详"
    text = f"为 {days[0]}" if len(days) == 1 else f"在 {days[0]} 至 {days[-1]} 之间"
    return text + ("" if all(r["seen"] for r in rows) else "，部分日期不详")


def continuity(public: dict) -> list[str]:
    """Alerts and extremes confirmed earlier. An absent report never reads as an all-clear."""
    lines = []
    if rows := public.get("reobserved"):
        lines.append(f"- 观察中断后再次看到 {_states(rows)}，不算新变化。")
    if rows := public.get("closed"):
        lines.append(f"- 已确认不再成立的有 {_states(rows)}。")
    for covered, reason in (
        (False, "没有有效期内的位置报告"),
        (True, "报告中的读数缺失、过期或历史不足"),
    ):
        rows = [r for r in public.get("unobserved", []) if r["covered"] is covered]
        if rows:
            lines.append(
                f"- 本期未观察到 {_states(rows)}，原因是{reason}。"
                f"最近一次确认{_confirmed(rows)}，不能当作已经解除。"
            )
    return lines


def reminders(s: dict) -> list[str]:
    agenda = s["tracking"]
    lines = ["", "## 跨期研究", ""]
    if notice := agenda.get("notice"):
        lines.append(f"- {notice}。")
    for note in agenda["pending"]:
        label = "到期复核" if note["due"] else "待跟踪"
        if note["idle_days"] >= agenda["idle_limit"]:
            label += f"，已 {note['idle_days']} 天没有新记录"
            if note["due"] and not note["next_review"]:
                label += "，且未约定日期"
        if note["untestable"]:
            label += "，未写反证条件"
        if note["triggers"] or note.get("macro_updates") or note.get("flow_updates"):
            label += "，有新证据待核对"
        if note["identity_changed"]:
            label += "，行情标识已变，先核验是否仍为同一证券"
        if not note["active"]:
            label += "，已移出观察范围"
        event = f"。人工核对事件「{note['next_event']}」" if note["next_event"] else ""
        date = f" {note['next_review']}" if note["next_review"] else ""
        first = note["original"]
        previous = f"。原预测为{first['forecast']}" if first["forecast"] else ""
        if note["id"] != note["thread"]:
            previous = (
                f"。最初判断（{first['snapshot']}）为{first['thesis']}" + previous
            )
        lines.append(
            f"- {label}{date} · {note['instrument_id']} · {note['id']} "
            f"上次判断为{note['thesis']}{previous}{event}。"
        )
        for item in note["alerts"]:
            lines.append(
                f"  - {_name(s, item['subject'])}，{'。'.join(item['reasons'])}。"
            )
        for item in note["triggers"]:
            lines.append(
                f"  - {item['label']}（{item['period']}），依据 {item['ref']}。"
            )
        for key in note.get("flow_updates", []):
            flows = s["market_flows"]
            lines.append(
                f"  - {flows['groups'][key]['name']}，{flows['changes'][key]}。"
            )
        updates = note.get("macro_updates", [])
        for key in updates[:4]:
            row = s["macro_watch"]["rows"][key]
            lines.append(
                f"  - {row['label']}（{row['period']}）{macro_watch.number(row)}，"
                f"{macro_watch.STATE[row['state']]}，见宏观跟踪。"
            )
        if len(updates) > 4:
            lines.append(f"  - 另有 {len(updates) - 4} 项，见宏观跟踪明细。")
    if not agenda["pending"]:
        lines.append("- 暂无待跟踪的问题。")
    for label, ids in agenda["routine"].items():
        if label == "基金基准":
            lines.append(f"- 复核 {len(ids)} 组基金基准，成员和覆盖见资金表。")
        else:
            lines.append(f"- {label}检查（{len(ids)} 项） " + "、".join(ids))
    public = s["research"]
    lines += ["", "## 跨专题证据", ""]
    if not public["reports"]:
        lines.append("没有在有效期内且可核验的专题报告。")
    for ref in public["reports"]:
        lines.append(f"- {ref['as_of']} · {ref['ref']} · {ref['path']}")
    for event_row in public["events"]:
        lines.append(
            f"- {event_row['label']}（{event_row['period']}） · {event_row['ref']}"
        )
    return lines + continuity(public)


def companies(snapshot: dict) -> list[str]:
    vintages = sorted(
        {
            f["vintage"]
            for row in snapshot["prices"].values()
            if (f := row.get("statement"))
        }
    )
    lines = [
        "## 企业财务与估值敏感性",
        "",
        f"本地报表版本（UTC）为{'、'.join(vintages) or '缺失'}。抓取后新发布的财报须另查公司公告。",
        "",
        "IndexOne TTM，金额为报表币种百万。ROE 用期末权益。投资代理为经营现金流减自由现金流，不能区分 AI 和维持性支出。同比基数非正时留空。",
        "",
        "|公司|期末 / 可用|收入 / 同比|净利 / 同比|FCF / 同比|FCF 收益率|毛利率 / ROE|投资代理|债务 / 现金|股数同比|",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    scenarios = []
    bill = snapshot["macro"][monitor.BILL.key]
    for name, row in snapshot["prices"].items():
        f = row.get("statement", {})
        if not f or f.get("warning"):
            continue

        def money(key: str, f: dict = f) -> str:
            return number(f[key] / 1e6, ",.0f") if key in f else "—"

        def growth(key: str, f: dict = f) -> str:
            return money(key) + " / " + number(f.get(key + "_growth"), "+.1%")

        # Float and deposits pass through the cash flow of insurers and banks.
        industry = snapshot.get("instruments", {}).get(f"sec:{name}", {}).get("industry") or ""
        financial = name == flow_inputs.BRK or "保险" in industry or "银行" in industry
        fcf_yield = "不适用" if financial else number(f.get("fcf_yield"), ".2%")
        lines.append(
            f"|{name} {f['currency']}|{f['period']} / {f['available']}|{growth('revenue')}|"
            f"{growth('net_income')}|{growth('free_cash_flow')}|{fcf_yield}|"
            f"{number(f.get('gross_margin'), '.1%')} / {number(f.get('roe'), '.1%')}|"
            f"{money('investment_proxy')}|{money('total_debt')} / {money('cash')}|"
            f"{number(f.get('shares_growth'), '+.1%')}|"
        )
        if (
            financial
            or row["currency"] != "USD"
            or row["stale"]
            or (f.get("fcf_yield") or 0) <= 0
            or "value" not in bill
            or bill["stale"]
        ):
            continue
        for years in (5, 10):
            result = valuation.sensitivity(
                row["price"], f["fcf_yield"], bill["value"] / 100, years
            )
            values = list(result["scenarios"].values())
            returns = " / ".join(number(v["cagr"], ".1%") for v in values)
            entry = " / ".join(number(v["entry"]) for v in values)
            scenarios.append(
                f"|{name}|{years}|{returns}|{entry}|{result['implied_growth']:.1%}|"
            )
    lines += [
        "",
        "仅对币种一致、价格有效且 FCF 为正的美元样本试算。低基数或资本支出高峰会严重扭曲结果。",
        "假设每股 FCF 年增速和退出倍数分别为 −3%×12、4%×18、9%×24。门槛为当前三个月美债年化收益率加 4 个百分点，固定持有期内不变，仅作情景参数。只算价格回报，未计分红、税费和汇兑。隐含增长按 18 倍退出反推。",
        "",
        "|公司|年|悲 / 中 / 乐年化|达到门槛的起始价（美元，悲 / 中 / 乐）|隐含年增速|",
        "|---|---:|---:|---:|---:|",
        *scenarios,
    ]
    if flow_inputs.BRK in snapshot["prices"]:
        lines.append("\n伯克希尔按保险、经营业务、投资和净现金分部复核，跳过通用 FCF 倍数试算。")
    if not scenarios:
        lines.append("\n本期没有满足试算条件的样本。")
    lines += [
        "",
        (
            "需查原始报告补足 ROIC、利息覆盖、回购与稀释、资本开支拆分。"
            "若单位定价下降、净债务恶化或每股现金流长期落后于收入，需重估退出倍数。"
        ),
    ]
    return lines


def commodity_tables(s: dict, old: dict) -> list[str]:
    panel = s["commodities"]
    previous_panel = old.get("commodities", {})

    def source(row: dict) -> str:
        if "day" not in row:
            return "缺失"
        return f"[{row['day']}]({row['url']})" + (" 过期" if row["stale"] else "")

    meta = panel["report"]
    lines = [
        "## 大宗商品",
        "",
        (
            f"上期所周行情 · {source(meta)}。在随后 12 个交割月中选有成交且持仓量最大的合约。"
            "周涨跌为交易所公布的同合约收盘价差。跨月价差取持仓不低于主合约一成的最近两个合约，近月减远月结算价。均按表中原单位。"
        ),
        "",
        "|品种|合约|收盘|周涨跌|结算|跨月价差|单位|",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    if quality := s.get("commodity_coverage"):
        summary = "、".join(
            f"{commodities.TABLES[k]} {v['ready']}/{v['total']}"
            for k, v in quality["counts"].items()
        )
        lines[2:2] = [
            f"有效且字段完整的品种数为{summary}。"
            + ("缺的见各表标“—”“缺失”或“过期”的行。" if quality["gaps"] else ""),
            "",
        ]
    if meta and meta.get("day") == previous_panel.get("report", {}).get("day"):
        lines.insert(3, "与上期为同一观察周，请核对有无修订。")
    for code, row in panel["quotes"].items():
        prior = previous_panel.get("quotes", {}).get(code, {}).get("contract")
        contract = row.get("contract")
        roll = f"（上期 {prior}）" if prior and contract and prior != contract else ""
        legs = f"（{row['near']}−{row['far']}）" if "spread" in row else ""
        lines.append(
            f"|{row['name']}|{contract or '—'}{roll}|{number(row.get('close'))}|"
            f"{number(row.get('change'), '+,.2f')}|{number(row.get('settlement'))}|"
            f"{number(row.get('spread'), '+,.2f')}{legs}|{row['unit']}|"
        )
    lines += [
        "",
        (
            "上期所交割仓库周报，单位为吨。仓单已含在库存中。另列的厂库仓单和社会库存不计入。"
            "国际铜只是上期能源指定的保税仓库，不等于全国保税库存。"
        ),
        "",
        "|品种|报告日|库存|周增减|其中仓单|仓单周增减|库存近几周|",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for row in panel["stocks"].values():
        lines.append(
            f"|{row['name']}|{source(row)}|{number(row.get('stock'), ',.0f')}|"
            f"{number(row.get('stock_change'), '+,.0f')}|{number(row.get('warrants'), ',.0f')}|"
            f"{number(row.get('warrants_change'), '+,.0f')}|{commodities.spans(row)}|"
        )
    spot = panel["tenday"]
    if "day" in (meta := spot["report"]):
        late = "，过期" if meta["stale"] else ""
        before = previous_panel.get("tenday", {}).get("report", {}).get("day")
        same = "与上期报告为同一旬。" if before == meta["day"] else ""
        lines += [
            "",
            (
                f"[统计局旬价]({meta['url']})（{meta['period']}{late}，{meta['published']} 发布），"
                f"单位为{nbs_tenday.UNIT}。{tenday_prices.SCOPE}。涨跌为公布值。{same}"
                f"来源：{meta['source']}。"
            ),
            "",
            "|品种|规格|本旬|比上旬|涨跌幅|此前|",
            "|---|---|---:|---:|---:|---|",
        ]
        for row in spot["prices"].values():
            pct = f"{row['pct']:+.1f}%" if "pct" in row else "—"
            lines.append(
                f"|{row['name']}|{row['spec']}|{number(row.get('value'), ',.1f')}|"
                f"{number(row.get('change'), '+,.1f')}|{pct}|{tenday_prices.earlier(row) or '—'}|"
            )
    else:
        lines += ["", tenday_prices.missing(meta) + "。"]
    lines += [
        "",
        (
            "[世界银行 Pink Sheet](https://www.worldbank.org/en/research/commodity-markets) 名义月均价。"
            "环比和同比按同一版本的自然月计算。存档变化为较上期的原单位差。"
        ),
        "",
        "|品种|观察月|月均价|环比|同比|存档变化|字段|",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for spec in monitor.PINK_SHEET:
        row = s["macro"][spec.key]
        prior = old.get("last_macro", {}).get(spec.key, {})
        lines.append(
            f"|{spec.label}|{row.get('day', '—')[:7]}{' 过期' if row.get('stale') else ''}|"
            f"{number(row.get('value'))} {spec.unit}|{number(row.get('mom'), '+.1%')}|"
            f"{number(row.get('yoy'), '+.1%')}|{change(row, prior)}|{spec.column}|"
        )
    return lines


def china_tables(panel: dict, *, checks_only: bool = False) -> list[str]:
    lines = [
        "## 中国官方公报",
        "",
        "观察期按原公报标注。金额与同比、当月与累计分列。缺项留空，存款余额不能替代存款利率。",
        "",
        "|统计期|发布日期|指标|读数|单位|",
        "|---|---|---|---:|---|",
    ]
    if checks_only:
        lines = ["## 中国官方公报核对", "", "多数读数见宏观跟踪，其余在快照 `china_macro` 和中国公报报告。下列为缺失公报及与其他来源的差异。"]
    for feed, fields in official.MONTHLY.items():
        row = panel["releases"].get(feed)
        if not row:
            lines.append(f"- {feed} 未取得" if checks_only else f"|—|—|{feed} 未取得|—|—|")
            continue
        if checks_only:
            continue
        for field in fields:
            if field not in row["values"]:  # a panel stored before the field was added
                continue
            label, unit, _ = FEEDS[feed]["fields"][field]
            lines.append(
                f"|{row['period']}{' 过期' if row['stale'] else ''}|[{row['published']}]({row['url']})|{label}|{number(row['values'][field])}|{unit}|"
            )
    for name, check in panel["checks"].items():
        if not check["matched"]:
            lines.append(f"\n{name} 暂无同期间对照。")
        elif check["differences"]:
            lines.append(
                f"\n{name} 与 {check['vendor']} 有 {len(check['differences'])} 期差异，最近为 {check['differences'][-1]['period']}，须核对修订和口径。"
            )
    return lines


def untaken_lines(untaken: dict[str, list[str]]) -> list[str]:
    """Printed figures of the bulletins that were left out. They are no failure of the run."""
    return [
        "",
        "下列读数原文里有，但没有采用，库内留缺，要用时打开原文核对。",
        "",
        *(f"- {title}：{line}。" for title, lines in untaken.items() for line in lines),
    ]


def render(s: dict, old: dict, when: datetime) -> str:
    lines = [
        f"# 长期研究 · {when:%Y-%m-%d}",
        "",
        (
            f"截止 {when.isoformat(timespec='seconds')}，上次存档 {old.get('as_of', '无')}。"
            "行情、宏观、估值均为研究输入。市场一致预期未接入。"
        ),
        "",
    ]
    if states := s.get("market_update"):
        lines.extend(updates.market_lines(states))
        lines.extend(updates.job_lines(s["job_failed"]))
    # The US calendar arrives with the quotes, so the lines above already cover it.
    if (flows := s.get("market_flows")) and (
        note := market_flows.calendar_notes(flows).get("cn")
    ):
        lines.append("- " + note)
    if weeks := updates.skipped_weeks(old, when.astimezone(LOCAL).date()):
        lines.append(
            f"- 上次存档后有 {weeks} 周没有出报告。五日涨跌和同合约周变化只覆盖最近一周，中间几周须另查。"
        )
    lines += [
        "",
        "## 变化与复核",
        "",
    ]
    lines.extend("- " + line for line in review(s, old))
    funds, quiet = set(), set()
    if flows := s.get("market_flows"):
        funds, quiet = instruments.fund_symbols(), updates.unquoted(s["prices"], flows)
    missing = [
        r["name"]
        for name, r in s["prices"].items()
        if "day" not in r and name not in quiet
    ]
    stale = [r["name"] for r in s["prices"].values() if r.get("stale")]
    if stale:
        lines.append(
            "- 超过七天的行情不触发提示和估值试算。过期样本包括"
            + "、".join(stale)
            + "。"
        )
    if missing:
        lines.append("- 无有效行情的标的包括" + "、".join(missing) + "。")
    lines.extend(updates.fault_lines(s["fetch_errors"], s["fetch_lost"], old))
    lines += reminders(s)
    if s.get("market_flows"):
        lines.extend(["", market_flows.render(s["market_flows"], compact=True)])
    if s.get("macro_watch"):
        lines.extend(["", macro_watch.render(s["macro_watch"], compact=True)])
    lines += [
        "",
        "## 市场观察",
        "",
        (
            "收盘为当地货币原价。五日变化和距样本最高点的回撤使用复权收盘。ETF 是跟踪工具。"
            "A 股 PE 分位使用当日之前至少 488 个有效正值，港美股须积累至少 52 周实录正 PE 后才显示分位。"
        ),
        "",
        "|标的|行情日|收盘|五日|距高点|样本始于|PE TTM|PE 分位|",
        "|---|---|---:|---:|---:|---|---:|---:|",
    ]
    for name, r in s["prices"].items():
        if "day" not in r or name in funds:
            continue
        lines.append(
            f"|{r['name']} {name}|{r['day']}{' 过期' if r['stale'] else ''}|{r['price']:,.2f} {r['currency']}|"
            f"{number(r.get('week'), '+.1%')}|{r['drawdown']:.1%}|{r['start']}|{number(r.get('pe'))}|{number(r.get('rank'), '.1f')}|"
        )
    lines += ["", *commodity_tables(s, old)]
    lines += [
        "",
        "## 宏观观测",
        "",
        "月、季数据以期初标识。变化为相对上一次同项存档的原单位差，百分率的差为百分点。分位为此前有效历史中的百分位。",
        "",
        "|指标|观察日|读数|变化|分位|来源 / 序列 / 字段|",
        "|---|---|---:|---:|---:|---|",
    ]
    shown = {
        spec.first.key for code, spec in watch_inputs.MARKETS.items()
        if spec.op == "level" and s.get("macro_watch", {}).get("rows", {}).get(code, {}).get("status") == "ok"
    }
    for key, r in s["macro"].items():
        if key.startswith("worldbank/cmo/") or (key in shown and r.get("rank") is None):
            continue
        prior = old.get("last_macro", {}).get(key, {})
        lines.append(
            f"|{r['label']}|{r.get('day', '—')}{' 过期' if r.get('stale') else ''}|"
            f"{number(r.get('value'), ',.4f')} {r['unit']}|{change(r, prior)}|{number(r.get('rank'), '.1f')}|{key}|"
        )
    if s.get("china_macro"):
        lines += ["", *china_tables(s["china_macro"], checks_only=bool(s.get("macro_watch")))]
    elif s.get("china_untaken"):
        lines += ["", "## 中国官方公报核对"]
    if untaken := s.get("china_untaken"):
        lines += untaken_lines(untaken)
    if s["quarterly"]:
        lines += ["", *companies(s)]
    forecast = s["forecast"]
    lines += ["", "## 前瞻验证", ""]
    if forecast.get("current"):
        f = forecast["current"]
        lines.append(
            f"在 {f['due']} 起七日内首个可用观测，美国高收益债利差较 {f['anchor_day']} 的 {f['anchor']:.2f}% "
            f"扩大至少 50 bp 的概率为 {f['probability']:.1%}（{f['method']}）。历史基准 {f['baseline']:.1%}，"
            f"有效四周窗口 {f['windows']} 个。到期才评分。"
        )
    else:
        lines.append("信用利差缺失、过期或历史不足，本周不发新预测。")
    lines.append(
        f"已结算 {forecast.get('scored', 0)} 次，平均 Brier {number(forecast.get('brier'), '.4f')}，"
        f"同期基准 {number(forecast.get('base_brier'), '.4f')}。到期缺数 {forecast.get('unresolved', 0)} 次。"
    )
    lines += [
        "",
        "## 研究边界",
        "",
        "须人工补查的范围包括" + "、".join(s["manual"]) + "。" if s["manual"] else "",
        s["cautions"],
        "各指标的抓取版本、清洗时间和报表可用日见同目录快照。没有自动交易动作。",
    ]
    return "\n".join(lines)


def preview() -> list[dict[str, object]]:
    """List the two most recent research packets without running any data jobs."""
    folder = private_dir("research", create=False)
    now = datetime.now(LOCAL)
    packets = []
    for path, snapshot in islice(records(folder, "research", now), 2):
        packet = {
            k: snapshot.get(k) for k in ("as_of", "created_at", "monthly", "quarterly")
        }
        packet["snapshot"] = str(path)
        for key in ("report", "analysis"):
            doc = path.with_name(f"{key}.private.md")
            if doc.is_symlink():
                raise PermissionError("refusing linked research document")
            packet[key] = (
                str(doc)
                if doc.is_file() and doc.stat().st_mtime <= now.timestamp()
                else None
            )
        packets.append(packet)
    return packets


def run(fetch: bool, probability: float | None, full: bool = False) -> Path:
    folder = private_dir("research")
    now = datetime.now(LOCAL)
    universe = pit.local_record(folder / tracking.UNIVERSE, now)
    registry = instruments.resolve(universe)
    catalog = subjects.catalog(registry, local=universe.get("research"))
    old = previous(folder, "research", now) or {}
    keys = periods(now)
    monthly = full or old.get("periods", {}).get("month") != keys["month"]
    quarterly = full or old.get("periods", {}).get("quarter") != keys["quarter"]
    specs = monitor.WEEKLY + (monitor.MONTHLY if monthly else ())
    report = os.environ.get(updates.ENV, "")
    kinds: dict[str, str] = {}
    if fetch:
        kinds = updates.unretried(report, requests(specs))
        kinds.update(refresh(specs))
        kinds |= updates.bulletin_faults(china_macro.refresh_due(pit.DATA), pit.DATA)
    lost = [key for key, kind in kinds.items() if kind == "lost"]
    failed = {key: kind for key, kind in kinds.items() if kind != "lost"}
    when = datetime.now(LOCAL)
    panel = monitor.macro_panel(specs, when, pit.DATA)
    prices = monitor.prices_panel(
        instruments.groups_for_prices(registry), when, pit.DATA
    )
    history = monitor.weekly_valuations(prices, old.get("pe_history", {}))
    flows = market_flows.build(
        when,
        pit.DATA,
        prices=prices,
        previous=old.get("market_flows"),
        failed={key: updates.FAULTS[kind] for key, kind in failed.items()},
    )
    states = updates.markets(prices, when, pit.DATA, report, flows)
    jobs = updates.failed_jobs(report)
    s: dict = {
        "versions": [
            monitor.VERSION,
            macro_inputs.VERSION,
            watch_inputs.VERSION,
            macro_watch.VERSION,
            flow_inputs.VERSION,
            instruments.version(),
            subjects.VERSION,
            report_index.VERSION,
            evidence.VERSION,
            reviews.VERSION,
            tracking.VERSION,
            commodities.VERSION,
            valuation.VERSION,
            credit.MODEL,
        ],
        "periods": keys,
        "monthly": monthly,
        "quarterly": quarterly,
        "market_update": states,
        "job_failed": jobs,
        "fetch_failed": [
            *updates.unfinished(states),
            *(f"job/{name}" for name in jobs),
            *failed,
        ],
        "fetch_errors": failed,
        "fetch_lost": lost,
        "prices": prices,
        "commodities": commodities.weekly(when, pit.DATA),
        "pe_history": history,
        "macro": panel,
        "macro_watch": macro_watch.build(
            when, pit.DATA, old.get("macro_watch"), tuple(failed)
        ),
        "market_flows": flows,
        "last_macro": old.get("last_macro", {}) | panel,
        "instruments": registry,
        "subject_ids": sorted(catalog),
        "subject_names": {
            k: v["name"] for k, v in catalog.items() if k not in registry
        },
        "local_subjects": {
            k: v for k, v in catalog.items() if v.get("origin") == "local"
        },
        "research": evidence.context(pit.DATA, when, old.get("research", {})),
        "benchmarks": instruments.benchmarks(registry),
        "manual": universe.get("manual", []),
        "cautions": universe.get("cautions", ""),
    }
    if untaken := china_macro.untaken(pit.DATA, when):
        s["china_untaken"] = untaken
    if monthly:
        s["versions"].append(official.VERSION)
        s["china_macro"] = official.monthly(when, pit.DATA)
    s["commodity_coverage"] = commodities.coverage(s["commodities"], panel)
    limit, notice = tracking.IDLE_DAYS, None
    try:
        limit = tracking.idle_limit(universe)
    except ValueError:  # a slip in the local file must not cost the whole brief
        notice = f"观察范围文件里的 idle_days 不是正整数，本期按 {limit} 天判断到期"
    s["tracking"] = reviews.agenda(
        s,
        old,
        tracking.history(folder, when),
        when,
        full=full,
        catalog=catalog,
        idle_limit=limit,
    ) | {"notice": notice}
    try:
        s["forecast"] = credit.archive(when, probability)
    except FileNotFoundError:
        s["forecast"] = {}
    # The catalog is the set of possible questions. Only index what this packet covers.
    covered = {sid for sid, row in registry.items() if not row.get("retired")}
    covered.update(sid for sid in market_flows.covered_benchmarks(s["market_flows"]) if sid in catalog)
    covered.update(n["instrument_id"] for n in s["tracking"]["pending"])
    covered.update(sid for e in s["research"]["events"] for sid in e["subjects"])
    for row in s["macro_watch"]["rows"].values():
        if row["status"] == "ok":
            covered.update([row["topic"], *row["subjects"]])
    covered.update(
        sid
        for sid, row in catalog.items()
        if row["kind"] == "raw_series"
        and panel.get(row["series"], {}).get("value") is not None
    )
    covered.update(
        subjects.china_id(feed, field)
        for feed, row in s.get("china_macro", {}).get("releases", {}).items()
        for field, value in row["values"].items()
        if value is not None
    )
    s["research"]["subjects"] = sorted(covered)
    return publish(folder, "research", when, s, render(s, old, when))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preview", action="store_true", help="list recent packets only"
    )
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument(
        "--full", action="store_true", help="include monthly and quarterly panels"
    )
    parser.add_argument(
        "--probability", type=float, help="AI estimate for the public credit event"
    )
    args = parser.parse_args()
    if args.preview:
        if args.refresh or args.full or args.probability is not None:
            parser.error("--preview must be used alone")
        print(json.dumps(preview(), ensure_ascii=False, indent=2))
    else:
        print(run(args.refresh, args.probability, args.full))
