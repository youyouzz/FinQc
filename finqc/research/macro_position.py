"""Macro position report: where each part of the macro picture stands, on demand.

    python -m finqc.research.macro_position                          # as of today, all regions
    python -m finqc.research.macro_position --asof 2026-12-05 --fetch
    python -m finqc.research.macro_position --regions us --out /tmp/mp   # -> /tmp/mp/<asof>/us/<run>/

Reads the factor sets in `finqc.features.macro_position_us`, `..._cnhk` and `..._intl`, ranks
every factor against its own month-end history in three windows (full / since 1990 / last 10
years), and archives each run as an MD + JSON pair (default `data/reports/macro_position/`):

    <out>/<asof>/<scope>/<run_id>/report.md, report.json, manifest.json

`scope` is the normalised region list in canonical order (`us+cnhk+intl` by default) and `run_id`
is `YYYYMMDDTHHMMSSffffffZ-<8 hex>` (UTC creation time + random token), so runs on the same day
for other regions, or reruns of the same scope, never overwrite each other. A run is written in a
temporary sibling directory and published with one rename; readers see a complete pair or nothing.
Flat `<out>/<asof>.md` / `.json` files written by earlier versions are left untouched.

The report is descriptive. It has no total score and no cross-pillar number, by design: the
research behind it (docs/macro-position.md) found that composites and analogs do not predict.
Rules (docs/macro-position/audit_design.md §A.2):

- pillar label: per window, the median of members' signed scores (percentile − 50) × direction;
  all windows ≥ +20 → high word, all ≤ −20 → low word; extreme members (E ≥ 40) on both sides →
  "分歧"; otherwise "中性". Grade-C (model, no vintages) and stale members never vote; the label
  names the votes it lost to stale or missing data. For the weak pillars (`Pillar.weak`) a
  decomposition table lists the members by side, by the same ±20 line.
- checklist panels only count extreme members (headline factors, as in the extremes list);
  nothing is summed across them.
- the credit spreads do not vote; the first screen shows them, and core inflation against 2%, in
  lines of their own. "近 30 天变化" replays the labels day by day on today's data.
- the extremes list holds A/B readings extreme in every window (E ≥ 40), with "since" and the
  number of earlier episodes at least as extreme.
- `--fetch` downloads the inputs first (`finqc.ingest.macro`), archiving a new vintage only when
  the content changed. Without it the report uses whatever is stored.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from finqc.features import instruments, macro_inputs, pit, subjects
from finqc.features import macro_watch as watch_inputs
from finqc.features.macro_position import (
    NOT_YET,
    WINDOWS,
    Context,
    Decomposition,
    Factor,
    FactorSet,
    MissingInput,
    Pillar,
    Reading,
    alert_state,
    check_state,
    daily_path,
    read_factor,
)
from finqc.research import (
    china_macro,
    evidence,
    macro_watch,
    market_flows,
    report_index,
)
from finqc.research.archive import LOCAL

#: @2 (2026-12-10): the US `pol` block is a checklist panel, no longer a pillar; panels leave out
#: non-headline factors as the extremes list does; intl region.
#: @3: optional separately versioned flow appendix. It has no vote.
#: @4 (2026-12-24): a stale reading gives no verdict in the checks and alerts.
#: @5: alerts follow the days, not the month ends; stale and unrefreshed data show on the first
#: screen, with the credit spreads (no longer voting), core inflation and the last 30 days' changes.
#: @6: 13 factors that no label, check or alert used are gone; a label names its lost votes.
#: @7: the dollar's real effective rate and the French spread over Bunds.
#: @8: members of the weak pillars by side; tables on world trade, bank lending and investment,
#: outside every vote, list and alert; net liquidity compares Wednesday with Wednesday.
VERSION = "macro_position_report@8"
REGIONS: dict[str, FactorSet] = {name: module.FACTOR_SET for name, module in subjects.FACTOR_SETS}
DEFAULT_REGIONS = tuple(REGIONS)


def region(name: str) -> FactorSet:
    if name not in REGIONS:
        raise KeyError(f"unknown region {name!r}; choose from {sorted(REGIONS)}")
    return REGIONS[name]


REGION_NAMES = {
    "us": "美国", "cn": "中国", "hk": "香港", "cnhk": "中国 / 香港",
    "intl": "欧元区 / 日本 / 英国", "ea": "欧元区", "jp": "日本", "uk": "英国", "xc": "跨国",
}

LABEL_THRESHOLD = 20.0  # median signed score for a pillar label
EXTREME = 40.0  # conservative extremity E for "extreme" (top / bottom 10% in every window)
CHANGE_Z = 2.0  # one-month change, in standard deviations of monthly changes
RECENT_DAYS = 30
CREDIT_SPREADS = {"mp_cred_baa30y": "投资级（BAA − 30Y）", "mp_cred_hy_oas": "高收益（OAS）"}
CORE_INFLATION = {"mp_inf_core_pce_yoy": "美国 PCE", "mp_ea_inf_core": "欧元区 HICP",
                  "mp_jp_inf_core": "日本 CPI", "mp_uk_inf_core": "英国 CPI"}
WINDOW_NAMES = {"full": "全样本", "since1990": "1990 起", "last10y": "近 10 年"}


def merge(sets: Sequence[FactorSet]) -> FactorSet:
    """One factor set from several regions (keys must not collide)."""
    inputs, factors, checks, alerts, decomps = [], [], [], [], []
    pillars: dict[str, Pillar] = {}
    loaders: dict[str, Any] = {}
    for s in sets:
        inputs += s.inputs
        factors += s.factors
        checks += s.checks
        alerts += s.alerts
        decomps += s.decompositions
        pillars |= dict(s.pillars)
        loaders |= dict(s.loaders)
    for name, items in (("input", [i.key for i in inputs]), ("factor", [f.id for f in factors])):
        dupes = {k for k in items if items.count(k) > 1}
        if dupes:
            raise ValueError(f"duplicate {name} keys across regions: {sorted(dupes)}")
    return FactorSet(
        tuple(inputs), tuple(factors), tuple(checks), tuple(alerts), tuple(decomps), pillars,
        loaders,
    )


# ---------------------------------------------------------------------------------------------
# Report pieces


@dataclass
class PillarState:
    code: str
    name: str
    region: str
    label: str
    medians: list[float]  # per window, NaN where no voting member has that window
    members: list[str]  # voting factor ids
    extreme_high: list[str]  # extreme members on the "high word" side
    extreme_low: list[str]
    note: str = ""


@dataclass
class Panel:
    code: str
    name: str
    region: str
    total: int
    extreme: list[str]  # "label（最高 10%）"


@dataclass
class Report:
    asof: str
    regions: list[str]
    readings: dict[str, Reading]
    factors: dict[str, Factor]
    pillars: list[PillarState]
    panels: list[Panel]
    checks: list[dict[str, Any]]
    alerts: list[dict[str, Any]]
    extremes: list[str]
    extreme_ids: list[str]
    sensitive: list[str]
    changes: list[str]
    evidence: list[str]
    hindsight_values: list[str]
    decompositions: list[Decomposition]
    freshness: dict[str, Any]
    sentence: list[str]
    recent: list[str]  # what changed over RECENT_DAYS
    hindsight: set[str] = field(default_factory=set)
    flows: dict | None = None
    watch: dict | None = None


def pillar_name(p: Pillar) -> str:
    """The pillar with its region, unless the name already starts with it."""
    region = REGION_NAMES.get(p.region, p.region)
    return p.name if p.name.startswith(region) else region + p.name


def pct5(p: float) -> int | None:
    """A percentile rounded to 5 points (finer digits are noise: effective samples are tiny)."""
    return None if math.isnan(p) else int(5 * round(p / 5))


def tier(r: Reading) -> str:
    """Three-tier wording used on the first screen (none for short histories)."""
    if r.short:
        return ""
    if r.extremity < EXTREME:
        return ""
    share = "5%" if r.extremity >= 45 else "10%"
    return ("最高 " if r.side > 0 else "最低 ") + share + ("，陈旧" if r.stale else "")


def fmt(r: Reading) -> str:
    if math.isnan(r.value):
        return "—"
    return f"{r.value:.{r.factor.decimals}f}{r.factor.unit if r.factor.unit in ('%', 'pp') else ''}"


def votes(r: Reading, hindsight: frozenset[str] | set[str] = frozenset()) -> bool:
    """Members that vote: fresh, A/B grade, scored, long enough history, and not a revised
    series read without a vintage of the time (that is grade C in effect)."""
    return (not r.missing and not r.stale and r.grade != "C" and r.factor.direction != 0
            and not r.short and r.factor.id not in hindsight)


def pillar_state(
    p: Pillar, members: list[Reading], hindsight: frozenset[str] | set[str] = frozenset()
) -> PillarState:
    voting = [r for r in members if votes(r, hindsight)]
    n_windows = max((len(r.windows) for r in voting), default=0)
    medians = []
    for i in range(n_windows):
        scores = [r.signed[i] for r in voting if i < len(r.signed) and not math.isnan(r.signed[i])]
        medians.append(statistics.median(scores) if scores else float("nan"))
    # extreme members split by what they mean for the pillar (direction-adjusted side)
    hi = [r.factor.id for r in voting if r.extremity >= EXTREME and r.side * r.factor.direction > 0]
    lo = [r.factor.id for r in voting if r.extremity >= EXTREME and r.side * r.factor.direction < 0]
    known = [m for m in medians if not math.isnan(m)]
    note = ""
    if not voting or not known:
        label = "无数据"
        if any(not r.missing for r in members):
            note = "有读数但不投票：过期、事后或历史太短"
    elif hi and lo:
        label = "分歧"
    elif all(m >= LABEL_THRESHOLD for m in known):
        label = p.high
    elif all(m <= -LABEL_THRESHOLD for m in known):
        label = p.low
    else:
        label = "中性"
        note = "、".join(
            f"{WINDOW_NAMES[name]}{p.high if m > 0 else p.low}"
            for (name, *_), m in zip(WINDOWS, medians) if abs(m) >= LABEL_THRESHOLD)
    # A lost vote can turn the label, so the label says so.
    lost = sum(unusable(r) not in ("", NOT_YET) for r in members
               if r.factor.direction and (r.missing or r.grade != "C"))
    if voting and lost:
        note = "、".join(x for x in (note, f"缺 {lost} 票") if x)
    return PillarState(p.code, p.name, p.region, label, medians, [r.factor.id for r in voting],
                       hi, lo, note)


def member_sides(
    fs: FactorSet, states: Sequence[PillarState], readings: dict[str, Reading], ctx: Context
) -> Decomposition:
    """Members of the weak pillars by side. "Neutral" can mean that every member is near its
    middle or that they pull apart; the label rule, votes and thresholds stay as they are."""
    rows: list[list[object]] = []
    for state in states:
        p = fs.pillars[state.code]
        if not p.weak:
            continue
        mixed, silent = "各窗口不一", "没有投票"
        sides: dict[str, list[str]] = {p.high: [], p.low: [], mixed: [], silent: []}
        for r in readings.values():
            if r.factor.pillar != state.code or not r.factor.direction:
                continue
            if r.factor.id not in state.members:
                sides[silent].append(f"{r.factor.label}（{unusable(r) or '事后值、C 级或历史太短'}）")
                continue
            scores = [x for x in r.signed if not math.isnan(x)]
            side = p.high if min(scores) > 0 else p.low if max(scores) < 0 else mixed
            line = "，过线" if side != mixed and min(map(abs, scores)) >= LABEL_THRESHOLD else ""
            pcts = " / ".join("—" if math.isnan(w.pct) else f"P{pct5(w.pct)}" for w in r.windows)
            unit = "" if r.factor.unit in ("%", "pp") else r.factor.unit  # `fmt` prints these two
            value = f"{fmt(r)}{' ' if len(unit) > 1 else ''}{unit}"
            sides[side].append(f"{r.factor.label} {value}（{r.data_date}，{pcts}{line}）")
        try:
            extra = p.beside(ctx) if p.beside else ""
        except MissingInput:
            extra = ""
        if extra:
            sides["只列读数"] = [extra]
        name = f"{pillar_name(p)} {state.label}" + (f"（{state.note}）" if state.note else "")
        rows += [[name, side, "；".join(items)] for side, items in sides.items() if items]
    windows = " / ".join(WINDOW_NAMES[name] for name, *_ in WINDOWS)
    return Decomposition(
        "weak_pillar_members", "偏弱支柱的成员各在哪一边", ["支柱和签", "偏向", f"成员（数据日，{windows}分位）"],
        rows,
        note="这几个支柱的成员历史上联动较松（和经济强弱无关），所以把成员分开列。两边都有成员过线，是方向相抵；"
             "成员大多在一边但没有过线，是同向而不够极端。"
             f"偏向按含义算，例如初请低算偏强；“过线”指各窗口分位离 50 都不少于 {LABEL_THRESHOLD:.0f}，和签用同一条线。",
    )


def unusable(r: Reading | None) -> str:
    """Why a check or alert cannot be judged on this reading; empty when it can."""
    if r is None:
        return "unknown factor"
    return r.missing or (f"数据停在 {r.data_date}，已过期" if r.stale else "")


def freshness(ctx: Context) -> dict[str, Any]:
    used = sorted(set(ctx.meta) | set(ctx.errors))
    stale = [k for k in ctx.meta if ctx.input_stale(k)]
    not_yet = sorted(k for k, e in ctx.errors.items() if e == NOT_YET)
    missing = {k: e for k, e in sorted(ctx.errors.items()) if e != NOT_YET}
    return {
        "inputs": len(used) - len(not_yet),
        "fresh": len(ctx.meta) - len(stale),
        "stale": {k: ctx.meta[k].get("last") for k in sorted(stale)},
        "hindsight": sorted(
            k for k, m in ctx.meta.items()
            if m.get("hindsight") and k in ctx.inputs and ctx.inputs[k].grade != "A"
        ),
        "missing": missing,
        "not_yet": not_yet,
        "vintages": {k: m.get("vintage") for k, m in sorted(ctx.meta.items())},
    }


def recent_changes(
    ctx: Context, fs: FactorSet, hindsight: set[str], alerts: list[dict[str, Any]]
) -> list[str]:
    """Labels, alerts and evidence readings that changed in the last 30 days.

    Labels are replayed day by day: today's data as known on each day, not that day's report."""
    days = pd.date_range(ctx.asof - pd.Timedelta(days=RECENT_DAYS), ctx.asof)
    views = [ctx.at(day) for day in days]
    labels, crossed = [], []
    for code, p in fs.pillars.items():
        members = [f for f in fs.factors if f.pillar == code]
        if p.kind == "pillar":
            voting = [f for f in members if f.direction]
            seen = pd.Series(
                [pillar_state(p, [read_factor(f, v) for f in voting], hindsight).label
                 for v in views], index=days)
            moved = days[seen != seen.shift()][1:]
            if not len(moved):
                continue
            first, last = seen.iloc[0], seen.iloc[-1]
            text = f"{first} → {last}" if first != last else (
                f"仍为{last}，中间曾为{'、'.join(x for x in seen.unique() if x != last)}")
            times = f"，变了 {len(moved)} 次" if len(moved) > 1 else ""
            labels.append(f"{pillar_name(p)} {text}（{moved[-1]:%m-%d} 起{times}）")
        elif p.kind == "evidence":
            for f in members:
                then, now = read_factor(f, views[0]), read_factor(f, ctx)
                if f.anchor and not then.missing and not now.missing and (
                        np.sign(then.value - f.anchor.value) != np.sign(now.value - f.anchor.value)):
                    crossed.append(f"{f.label} {fmt(then)} → {fmt(now)}（{f.anchor.label}）")
    start = days[0].date().isoformat()
    opened = [f"{a['label']}（{a['since'][5:]}）" for a in alerts if a["on"] and a["since"] >= start]
    closed = [f"{a['label']}（开到 {a['last_run'][1][5:]}）" for a in alerts
              if a["on"] is False and a["last_run"] and a["last_run"][1] >= start]
    return labels + crossed + [f"{what}：{'、'.join(rows)}" for what, rows in (
        ("新开的警报", opened), ("已关闭的警报", closed)) if rows]


def build(asof: object, regions: Sequence[str] = DEFAULT_REGIONS, root: Path = pit.DATA) -> Report:
    """Compute every factor and assemble the report as of `asof`."""
    fs = merge([region(r) for r in regions])
    ctx = Context(fs.inputs, asof, root=root, loaders=fs.loaders)
    readings = {f.id: read_factor(f, ctx) for f in fs.factors}
    factors = {f.id: f for f in fs.factors}
    # The PIT reader determines whether a version was available at the cutoff.
    hindsight = {
        f.id for f in fs.factors
        if any(
            ctx.meta.get(k, {}).get("hindsight")
            for k in f.inputs
        )
    }

    pillars, panels, evidence = [], [], []
    for code, p in fs.pillars.items():
        members = [r for r in readings.values() if r.factor.pillar == code]
        if p.kind == "pillar":
            pillars.append(pillar_state(p, members, hindsight))
        elif p.kind == "checklist":
            usable = [r for r in members if not r.missing and r.grade != "C" and not r.short
                      and r.factor.id not in hindsight]
            ext = [f"{r.factor.label}（{tier(r)}）" for r in usable
                   if r.extremity >= EXTREME and r.factor.headline]
            panels.append(Panel(code, p.name, p.region, len(usable), ext))
        else:
            for r in members:
                if r.missing:
                    evidence.append(f"`{r.factor.id}` {r.factor.label}：缺数据（{r.missing}）")
                    continue
                anchor = f"；{r.factor.anchor.label}" if r.factor.anchor else ""
                evidence.append(
                    f"`{r.factor.id}` {r.factor.label} = {fmt(r)}（数据 {r.data_date}{anchor}）"
                    + noted(r.factor.note)
                )
    describe = [r for r in readings.values() if fs.pillars.get(r.factor.pillar, None) is None
                or fs.pillars[r.factor.pillar].kind != "evidence"]

    extremes, extreme_ids = [], []
    for r in sorted(describe, key=lambda r: -r.extremity):
        if (r.missing or r.grade == "C" or r.extremity < EXTREME or r.short
                or r.factor.id in hindsight or not r.factor.headline):
            continue
        start = r.windows[0].start[:4] if r.windows and r.windows[0].start else "?"
        eps = (f"；此前同样极端：{'、'.join(r.episode_spans)}" if r.episode_spans
               else "；此前没有同样极端的时期")
        extreme_ids.append(r.factor.id)
        extremes.append(f"`{r.factor.id}` {r.factor.label} {fmt(r)}：{tier(r)}（自 {start}{eps}）"
                        + noted(r.factor.note))

    sensitive = []
    for r in describe:
        if r.missing or r.grade == "C" or not r.window_sensitive:
            continue
        parts = " / ".join(
            f"{WINDOW_NAMES.get(w.name, w.name)} P{pct5(w.pct)}" for w in r.windows
            if not math.isnan(w.pct)
        )
        sensitive.append(f"`{r.factor.id}` {r.factor.label} {fmt(r)}：{parts}" + noted(r.factor.note))

    changes = []
    for r in sorted(describe, key=lambda r: -abs(r.change_z) if not math.isnan(r.change_z) else 0):
        if (r.missing or r.stale or r.grade == "C" or math.isnan(r.change_z)
                or abs(r.change_z) < CHANGE_Z):
            continue
        changes.append(
            f"`{r.factor.id}` {r.factor.label}：1 个月 {r.change_1m:+.{r.factor.decimals}f}"
            f"（{r.change_z:+.1f}σ），现 {fmt(r)}"
        )

    hindsight_values = [
        f"`{r.factor.id}` {r.factor.label} = {fmt(r)}（数据 {r.data_date}）" for r in describe
        if r.grade == "C" and not r.missing
    ]

    checks: list[dict[str, Any]] = []
    for c in fs.checks:
        r = readings.get(c.factor)
        if r is None or unusable(r):
            checks.append({"id": c.id, "label": c.label, "holds": None, "since": None,
                           "why": unusable(r)})
            continue
        holds, since = check_state(r.history, r.value, c)
        checks.append({"id": c.id, "label": c.label, "holds": holds, "since": since,
                       "factor": c.factor, "value": r.value})

    alerts: list[dict[str, Any]] = []
    for a in fs.alerts:
        r = readings.get(a.factor)
        if r is None or unusable(r):
            alerts.append({"id": a.id, "label": a.label, "on": None, "why": unusable(r)})
            continue
        on, run, share, count = alert_state(daily_path(r.factor, ctx), a)
        alerts.append({"id": a.id, "label": a.label, "on": on,
                       "since": run[0] if on and run else None, "last_run": run,
                       "base_rate": share, "past_episodes": count, "factor": a.factor,
                       "value": r.value, "enter": list(a.enter), "stay": list(a.stay),
                       "note": a.note, "beside": a.beside(ctx) if on and a.beside else ""})

    decomps, skipped = [], []
    sides = member_sides(fs, pillars, readings, ctx)
    if sides.rows:
        decomps.append(sides)
    for fn in fs.decompositions:
        try:
            decomps.append(fn(ctx))
        except MissingInput as error:
            skipped.append(f"{getattr(fn, '__name__', '?')}（{error}）")
        except Exception as error:  # noqa: BLE001 -- one table failing must not drop the report
            decomps.append(Decomposition(getattr(fn, "__name__", "?"), "（计算失败）", [], [],
                                         f"{type(error).__name__}: {error}"))

    report = Report(
        ctx.asof.date().isoformat(), list(regions), readings, factors, pillars, panels, checks,
        alerts, extremes, extreme_ids, sensitive, changes, evidence, hindsight_values, decomps,
        freshness(ctx) | {"skipped_tables": skipped}, [],
        recent_changes(ctx, fs, hindsight, alerts), hindsight,
    )
    report.sentence = sentence(report)
    return report


def noted(note: str) -> str:
    return f"。{note}" if note else ""


def shown(rep: Report, names: dict[str, str]) -> list[tuple[str, Reading]]:
    return [(name, rep.readings[fid]) for fid, name in names.items()
            if fid in rep.readings and not rep.readings[fid].missing]


def sentence(rep: Report) -> list[str]:
    """The deterministic first-screen sentence, one line per region plus the shared lines."""
    lines = []
    for region in dict.fromkeys(p.region for p in rep.pillars):
        chips = "、".join(
            f"{p.name} {p.label}" + (f"（{p.note}）" if p.note else "")
            for p in rep.pillars if p.region == region
        )
        lines.append(f"{REGION_NAMES.get(region, region)}支柱：{chips}。")
    spreads = [
        f"{name} {fmt(r)}（3 个月 {r.change_3m:+.2f}"
        + ("，历史太短，没有长期分位" if r.short else f"，全样本 P{pct5(r.windows[0].pct)}")
        + ("，陈旧" if r.stale else "") + "）"
        for name, r in shown(rep, CREDIT_SPREADS)
    ]
    if spreads:
        lines.append("美国信用利差（不投票）：" + "、".join(spreads) + "。")
    core = [f"{name} {fmt(r)}（{str(r.data_date)[:7]}{'，陈旧' if r.stale else ''}）"
            for name, r in shown(rep, CORE_INFLATION)]
    if core:
        lines.append("核心通胀同比，对照 2% 目标：" + "、".join(core) + "。")
    held = [c for c in rep.checks if c["holds"]]
    if held:
        lines.append("周期清单成立：" + "、".join(f"{c['label']}（自 {c['since']}）" for c in held) + "。")
    top = [
        f"{rep.factors[i].label} {fmt(rep.readings[i])}（{tier(rep.readings[i])}）"
        for i in rep.extreme_ids[:5]
    ]
    if top:
        lines.append("所有窗口都极端的：" + "、".join(top) + "。")
    on = [a for a in rep.alerts if a["on"]]
    lines.append(
        ("开启的警报：" + "、".join(
            a["label"] + (f"（{a['beside']}）" if a["beside"] else "") for a in on) + "。")
        if on else "没有开启的警报。"
    )
    lines.append(f"近 {RECENT_DAYS} 天变化（今天的数据逐日重算，和当时存档可能不同）："
                 + ("；".join(rep.recent) or "签、警报和有证据的读数都没有变") + "。")
    if unknown := [c["label"] for c in rep.checks if c["holds"] is None]:
        lines.append("无法判断的清单项：" + "、".join(unknown) + "。")
    if unknown := [a["label"] for a in rep.alerts if a["on"] is None]:
        lines.append("无法判断的警报：" + "、".join(unknown) + "。")
    return lines


# ---------------------------------------------------------------------------------------------
# Output


def to_markdown(rep: Report) -> str:
    fr = rep.freshness
    windows = next((r.windows for r in rep.readings.values() if r.windows), [])
    wnames = [WINDOW_NAMES.get(w.name, w.name) for w in windows]
    out = [
        f"# 宏观位置 as-of {rep.asof}",
        "",
        (f"`{VERSION}` · 区域 {', '.join(rep.regions)} · 数据新鲜 {fr['fresh']}/{fr['inputs']}"
        + (f"（本次 {len(fr['failed'])} 项未能刷新，沿用旧值）" if fr.get("failed") else "") +
        " · **描述当前位置，不是预测**"),
        "",
        "## 一句话",
        "",
        *[f"- {line}" for line in rep.sentence],
        "",
        "## 支柱状态签",
        "",
        (f"签的规则：成员带符号分数（分位 − 50，按方向）的中位数，三个窗口（{' / '.join(wnames)}）"
        f"都 ≥ +{LABEL_THRESHOLD:.0f} 或都 ≤ −{LABEL_THRESHOLD:.0f} 才给方向词；两个方向都有极端成员为“分歧”。"
        "C 级和陈旧成员不投票。"),
        "",
        "| 区域 | 支柱 | 签 | 各窗口中位数 | 投票成员 | 偏高端极端 | 偏低端极端 |",
        "|---|---|---|---|---|---|---|",
    ]
    for p in rep.pillars:
        med = " / ".join("—" if math.isnan(m) else f"{m:+.0f}" for m in p.medians)
        label = p.label + (f"（{p.note}）" if p.note else "")
        out.append(
            f"| {REGION_NAMES.get(p.region, p.region)} | {p.name} | **{label}** | {med} | "
            f"{len(p.members)} | {', '.join(p.extreme_high) or '—'} | {', '.join(p.extreme_low) or '—'} |"
        )
    if split := next((d for d in rep.decompositions if d.id == "weak_pillar_members"), None):
        out += ["", f"“中性”是成员都平淡还是方向相抵，见“分解”一节的“{split.title}”。"]
    out += ["", "## 清单面板（只计数，不汇总）", ""]
    for c in rep.panels:
        out.append(
            f"- **{REGION_NAMES.get(c.region, c.region)} · {c.name}**：{len(c.extreme)}/{c.total} 项极端"
            + (f"：{'；'.join(c.extreme)}" if c.extreme else "")
        )
    out += ["", "## 所有窗口都极端（A/B 级，E ≥ 40）", ""]
    out += [f"- {e}" for e in rep.extremes] or ["- 无"]
    out += ["", "## 窗口敏感（窗口不同，结论相反）", ""]
    out += [f"- {s}" for s in rep.sensitive] or ["- 无"]
    out += ["", "## 周期清单", ""]
    for c in rep.checks:
        mark = "无法判断" if c["holds"] is None else ("✔" if c["holds"] else "✘")
        since = f"（自 {c['since']}）" if c.get("since") else ""
        since += f"（{c['why']}）" if c.get("why") else ""
        out.append(f"- {mark} {c['label']}{since} `{c['id']}`")
    out += ["", "## 警报（进入 / 保持两个阈值）", ""]
    for a in rep.alerts:
        if a["on"] is None:
            out.append(f"- 无法判断 {a['label']} `{a['id']}`：{a.get('why', '')}")
            continue
        state = f"**开启**（自 {a['since']}）" if a["on"] else (
            "未开启" + (f"（最近一次 {' 至 '.join(a['last_run'])}）" if a["last_run"] else ""))
        out.append(
            f"- {state} {a['label']} `{a['id']}`：当前 {a['value']:.2f}；进入 {a['enter'][0]} "
            f"{a['enter'][1]}，保持 {a['stay'][0]} {a['stay'][1]}；"
            + ("没有历史可比" if a["base_rate"] is None or math.isnan(a["base_rate"]) else
               f"历史上 {a['base_rate']:.0%} 的日子开启，共 {a['past_episodes']} 段（含最近一段）")
            + "".join(noted(x) for x in (a["beside"], a["note"]))
        )
    out += ["", f"## 一个月内的大变化（|Δ| ≥ {CHANGE_Z:.0f}σ）", ""]
    out += [f"- {c}" for c in rep.changes] or ["- 无"]
    out += ["", "## 有预注册证据的读数（和上面的描述分开）", ""]
    out += [f"- {e}" for e in rep.evidence] or ["- 无"]
    if rep.watch:
        out += ["", macro_watch.render(rep.watch, compact=True, preview=True)]
    if rep.flows:
        out += ["", market_flows.render(rep.flows, compact=True)]
    out += ["", "## 分解", ""]
    for d in rep.decompositions:
        out += [f"### {d.title}", ""]
        if d.columns:
            out.append("| " + " | ".join(d.columns) + " |")
            out.append("|" + "---|" * len(d.columns))
            out += ["| " + " | ".join("—" if x is None else str(x) for x in row) + " |" for row in d.rows]
        if d.note:
            out += ["", d.note]
        out.append("")
    out += ["## 事后值（C 级：模型输出、没有历史版本，不进极端榜、不投票）", ""]
    out += [f"- {h}" for h in rep.hindsight_values] or ["- 无"]
    out += ["", "## 附录：全因子表", "",
            ("分位四舍五入到 5；段数 = 此前至少和现在一样极端的独立时期（间隔 < 12 个月的合并，"
            "不含正在进行的这一段）。B 级的历史是今天的修订值（还没有接 ALFRED 实时版本）；"
            "C 级不报分位。全样本不足 120 个月的只排名、不分档、不投票。"),
            "",
            "| 因子 | 名称 | 值 | 数据日 | 级 | " + " | ".join(wnames) + " | 段数 | 1 个月变化 | 备注 |",
            "|---|---|---|---|---|" + "---|" * len(wnames) + "---|---|---|"]
    for fid, r in rep.readings.items():
        f = rep.factors[fid]
        if r.missing:
            out.append(f"| `{f.key}` | {f.label} | 缺 | — | — |" + " — |" * len(wnames)
                       + f" — | — | {r.missing[:60]} |")
            continue
        pcts = " | ".join(
            "—" if math.isnan(w.pct) or r.grade == "C"
            else f"P{pct5(w.pct)}（{w.start[:4] if w.start else ''}）"
            for w in r.windows
        )
        notes = [x for x in (
            "陈旧" if r.stale else "", "事后" if fid in rep.hindsight or r.grade == "C" else "",
            "窗口敏感" if r.window_sensitive else "",
            f"样本 {r.windows[0].n} 个月" if r.short and r.windows else "",
            *r.notes,
        ) if x]
        ch = "—" if math.isnan(r.change_1m) else f"{r.change_1m:+.{f.decimals}f}"
        out.append(
            f"| `{f.key}` | {f.label} | {fmt(r)} | {r.data_date} | {r.grade} | {pcts} | "
            f"{r.episodes if r.episodes is not None else '—'} | {ch} | {'、'.join(notes)} |"
        )
    out += ["", "## 数据", ""]
    if fr.get("failed"):
        out.append("- 本次未能刷新，沿用旧值：" + "，".join(fr["failed"]))
    if fr["stale"]:
        out.append("- 陈旧输入（最后观测）：" + "，".join(f"{k} {v}" for k, v in fr["stale"].items()))
    if fr["missing"]:
        out.append("- 缺失输入：" + "；".join(f"{k}（{v[:80]}）" for k, v in fr["missing"].items()))
    flagged = [f"`{fid}` {n}" for fid, r in rep.readings.items() for n in r.notes]
    if flagged:
        out.append("- 提示：" + "；".join(flagged))
    if fr.get("skipped_tables"):
        out.append("- 不适用的分解表：" + "；".join(fr["skipped_tables"]))
    if fr.get("not_yet"):
        out.append("- as-of 时尚未开始的输入（不计入）：" + "，".join(fr["not_yet"]))
    if fr["hindsight"]:
        out.append("- 事后版本（as-of 当天还没有抓取过的版本）：" + "，".join(fr["hindsight"]))
    out.append(f"- 共 {fr['inputs']} 个输入；版本明细见 JSON 的 `freshness.vintages`。")
    return "\n".join(out) + "\n"


def _clean(x: Any) -> Any:
    if isinstance(x, float):
        return None if math.isnan(x) else round(x, 6)
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if hasattr(x, "item"):  # numpy scalar
        return _clean(x.item())
    return x


def to_dict(rep: Report) -> dict[str, Any]:
    readings = {}
    for fid, r in rep.readings.items():
        f = rep.factors[fid]
        readings[f.key] = {
            "pillar": f.pillar, "label": f.label, "unit": f.unit, "direction": f.direction,
            "value": r.value, "data_date": r.data_date, "grade": r.grade,
            "windows": [{"name": w.name, "start": w.start, "n": w.n, "pct": w.pct} for w in r.windows],
            "episodes": r.episodes, "extremity": r.extremity, "side": r.side,
            "change_1m": r.change_1m, "change_3m": r.change_3m, "change_z": r.change_z,
            "stale": r.stale, "hindsight": fid in rep.hindsight,
            "window_sensitive": r.window_sensitive if not r.missing else False,
            "missing": r.missing, "short": r.short if not r.missing else None,
            "earlier_episodes": r.episode_spans, "notes": r.notes,
            "anchor": [f.anchor.value, f.anchor.label] if f.anchor else None, "note": f.note,
        }
    return _clean({
        "version": VERSION, "asof": rep.asof, "regions": rep.regions, "sentence": rep.sentence,
        "recent": rep.recent,
        "pillars": [vars(p) for p in rep.pillars], "panels": [vars(c) for c in rep.panels],
        "checks": rep.checks, "alerts": rep.alerts, "extremes": rep.extremes,
        "extreme_ids": rep.extreme_ids,
        "window_sensitive": rep.sensitive, "changes": rep.changes, "evidence": rep.evidence,
        "hindsight_values": rep.hindsight_values,
        "decompositions": [vars(d) for d in rep.decompositions],
        "freshness": rep.freshness, "readings": readings,
        **({"market_flows": rep.flows} if rep.flows else {}),
        **({"macro_watch": rep.watch} if rep.watch else {}),
    })


# ---------------------------------------------------------------------------------------------
# Archive: one directory per run, published atomically


REPORT_MD, REPORT_JSON, MANIFEST = "report.md", "report.json", "manifest.json"
_REGION_RE = re.compile(r"[a-z][a-z0-9_]*\Z")
_ASOF_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_SCOPE_RE = re.compile(r"[a-z][a-z0-9_]*(\+[a-z][a-z0-9_]*)*\Z")
_RUN_RE = re.compile(r"\d{8}T\d{12}Z-[0-9a-f]{8}\Z")


def normalize_regions(regions: str | Sequence[str]) -> tuple[str, ...]:
    """Known region names, lower-cased, de-duplicated, in canonical order (`DEFAULT_REGIONS` first).

    Raises ValueError for an empty list, a malformed name or an unknown region."""
    items = regions.split(",") if isinstance(regions, str) else list(regions)
    names: list[str] = []
    for raw in items:
        name = raw.strip().lower()
        if not name or name in names:
            continue
        if not _REGION_RE.match(name):
            raise ValueError(f"malformed region {raw!r}")
        if name not in REGIONS:
            raise ValueError(f"unknown region {name!r}; choose from {sorted(REGIONS)}")
        names.append(name)
    if not names:
        raise ValueError("no region given")
    order = {r: i for i, r in enumerate(DEFAULT_REGIONS)}
    return tuple(sorted(names, key=lambda r: (order.get(r, len(order)), r)))


def scope_name(regions: str | Sequence[str]) -> str:
    """Path component for a region selection, e.g. `us+cnhk+intl`."""
    return "+".join(normalize_regions(regions))


@dataclass(frozen=True)
class ArchivedReport:
    """One published run: `<out>/<asof>/<scope>/<run_id>/`."""

    asof: str
    scope: str
    run_id: str
    path: Path

    @property
    def md(self) -> Path:
        return self.path / REPORT_MD

    @property
    def json(self) -> Path:
        return self.path / REPORT_JSON

    @property
    def manifest(self) -> Path:
        return self.path / MANIFEST


def _real_dir(path: Path) -> Path:
    """`path` as an existing directory that is not a symlink (created if missing)."""
    if path.is_symlink():
        raise OSError(f"refusing to write through symlink {path}")
    path.mkdir(exist_ok=True)
    if path.is_symlink() or not path.is_dir():
        raise OSError(f"refusing to write through symlink or non-directory {path}")
    return path


def _write_new(path: Path, text: str) -> str:
    """Create `path` exclusively (never follows or replaces an existing entry); return its sha256."""
    data = text.encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o644)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    return hashlib.sha256(data).hexdigest()


def _run_id(now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).astimezone(UTC)
    return f"{stamp:%Y%m%dT%H%M%S%f}Z-{secrets.token_hex(4)}"


def archive(
    rep: Report, out: Path, *, now: datetime | None = None, historical: bool | None = None,
) -> ArchivedReport:
    """Write the report as a new MD + JSON pair under `out` and publish it with one rename.

    The report is rendered before anything touches the disk; a failure while writing removes
    the temporary directory, so a run is either fully published or absent. Existing runs and
    flat files from earlier versions are never modified."""
    md_text = to_markdown(rep)
    data = to_dict(rep)
    js_text = json.dumps(data, ensure_ascii=False, indent=1)
    scope = scope_name(rep.regions)
    if not _ASOF_RE.match(rep.asof):
        raise ValueError(f"malformed as-of {rep.asof!r}")
    run_id = _run_id(now)
    out.mkdir(parents=True, exist_ok=True)  # the base itself may be a symlink the user chose
    parent = _real_dir(_real_dir(out / rep.asof) / scope)
    final = parent / run_id
    tmp = parent / f".tmp-{run_id}"
    tmp.mkdir()  # fails if it exists
    try:
        created = datetime.strptime(run_id[:22], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC)
        files = {
            REPORT_MD: _write_new(tmp / REPORT_MD, md_text),
            REPORT_JSON: _write_new(tmp / REPORT_JSON, js_text),
        }
        ids, events = evidence.position(data)
        benchmarks = market_flows.covered_benchmarks(rep.flows) if rep.flows else []
        manifest = report_index.manifest(
            report_index.POSITION, run_id, scope, rep.asof, created, VERSION, files, ids + benchmarks, events,
            historical=historical,
            coverage=[f"factor:{key.rsplit('@', 1)[0]}" for key in data["readings"]] + benchmarks,
        ) | {
            "asof": rep.asof, "regions": list(normalize_regions(rep.regions)),
            "created_utc": created.isoformat(), "inputs_version": macro_inputs.VERSION,
            "events_version": evidence.VERSION,
        }
        _write_new(tmp / MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
        if os.path.lexists(final):
            raise FileExistsError(f"run already published: {final}")
        try:
            os.rename(tmp, final)
        except OSError as error:  # a non-empty directory or a file is in the way
            raise FileExistsError(f"cannot publish {final}: {error}") from error
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return ArchivedReport(rep.asof, scope, run_id, final)


def archived(
    out: Path, asof: str | None = None, regions: str | Sequence[str] | None = None
) -> list[ArchivedReport]:
    """Published runs under `out`, oldest first; optionally only one as-of day and/or scope.

    Temporary directories, incomplete runs and symlinked entries are skipped."""
    scope = scope_name(regions) if regions is not None else None

    def dirs(path: Path, pattern: re.Pattern[str], only: str | None) -> list[Path]:
        if not path.is_dir():
            return []
        return [p for p in path.iterdir()
                if pattern.match(p.name) and (only is None or p.name == only)
                and not p.is_symlink() and p.is_dir()]

    runs = []
    for day in dirs(out, _ASOF_RE, asof):
        for sc in dirs(day, _SCOPE_RE, scope):
            for run in dirs(sc, _RUN_RE, None):
                files = [run / n for n in (REPORT_MD, REPORT_JSON, MANIFEST)]
                if all(f.is_file() and not f.is_symlink() for f in files):
                    runs.append(ArchivedReport(day.name, sc.name, run.name, run))
    return sorted(runs, key=lambda r: (r.asof, r.run_id, r.scope))


def latest(
    out: Path, asof: str | None = None, regions: str | Sequence[str] | None = None
) -> ArchivedReport | None:
    """The newest published run (by as-of day, then creation time), or None."""
    runs = archived(out, asof, regions)
    return runs[-1] if runs else None


#: Files of tens of megabytes, read again only after this long. The BEA replaces its 35 MB file
#: about once a month, and the reading is dated, so a revision shows up some days late at worst.
#: A damaged log line does not bring the download forward while an earlier line still vouches.
#: `finqc.ingest.macro --source bea` reads it at once.
LARGE = {("bea", "fixed_investment"): timedelta(days=6)}


def fetch(regions: Sequence[str], root: Path = pit.DATA, *, flows: bool = False) -> list[dict[str, Any]]:
    """Download the stored inputs of the selected regions (new vintage only on change)."""
    from finqc.ingest import macro, macro_batch

    fs = merge([region(r) for r in regions])
    pairs = [(i.source, i.series) for i in fs.inputs]
    if flows:
        pairs.extend(market_flows.inputs())
        pairs.extend((r.source, r.series) for r in watch_inputs.INPUTS)
        # `refresh_due` below fetches the bulletins; these are what they are checked against.
        pairs.extend((r.source, r.series) for _, _, r, _ in china_macro.official.PAIRS)
    kept, now = [], datetime.now(UTC)
    for (source, series), age in LARGE.items():
        columns = macro.SOURCES[source].columns
        if (source, series) in pairs and (
            record := macro_batch.recent(
                root / "macro", source, series, columns, now - age, now, past_damage=True
            )
        ):
            kept.append({"ok": True, "reused": True} | record | {"written": False})
            pairs = [pair for pair in pairs if pair != (source, series)]
    planned, unknown = macro.plan(pairs)
    results = kept + macro.run_plan(root / "macro", planned)
    errors = dict.fromkeys(unknown, "input unavailable")
    if flows:
        from finqc.ingest import etf

        errors |= etf.update_cn(root / "macro", instruments.fund_symbols())
        errors |= dict.fromkeys(china_macro.refresh_due(root), "input unavailable")
    for key, error in errors.items():
        source, _, series = key.partition("/")
        results.append({"ok": False, "source": source, "series": series, "error": error})
    return results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    today = datetime.now(LOCAL).date().isoformat()
    parser.add_argument("--asof", "--as-of", dest="asof", default=today, help="YYYY-MM-DD")
    parser.add_argument("--regions", default=",".join(DEFAULT_REGIONS),
                        help="comma list of: " + ",".join(DEFAULT_REGIONS))
    parser.add_argument("--fetch", action="store_true", help="download inputs first")
    parser.add_argument("--root", type=Path, default=pit.DATA)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--flows", action="store_true", help="add cross-market flows, outside pillar votes")
    parser.add_argument("--print", action="store_true", help="also print the markdown")
    args = parser.parse_args(argv)
    try:
        regions = list(normalize_regions(args.regions))
        if pd.Timestamp(args.asof) > pd.Timestamp(today):
            raise ValueError("--asof is in the future")
    except ValueError as error:
        parser.error(str(error))
    bad = []
    if args.fetch:
        results = fetch(regions, args.root, flows=args.flows)
        bad = [r for r in results if not r["ok"]]
        print(f"fetch: {len(results) - len(bad)} ok, {len(bad)} failed")
        for r in bad:
            print(f"  {r['source']}/{r['series']}: {r['error'][:120]}")
    rep = build(args.asof, regions, args.root)
    used = {f"{i.source}/{i.series}" for r in regions for i in region(r).inputs}
    rep.freshness["failed"] = [k for r in bad if (k := f"{r['source']}/{r['series']}") in used]
    if args.flows:
        end = datetime.fromisoformat(rep.asof + "T23:59:59.999999").replace(tzinfo=LOCAL)
        failed = {f"{r['source']}/{r['series']}".rstrip("/"): r["error"] for r in bad}
        cutoff = min(end, datetime.now(LOCAL))
        rep.flows = market_flows.build(cutoff, args.root, failed=failed)
        rep.watch = macro_watch.build(cutoff, args.root, failed=failed)
    out = args.out or (args.root / "reports" / "macro_position")
    run = archive(rep, out, historical=rep.asof != today)
    if args.print:
        print(run.md.read_text(encoding="utf-8"))
    print(f"wrote {run.md} and {run.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
