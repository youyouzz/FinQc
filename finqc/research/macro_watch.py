"""Read-only macro review, also embedded in each long-term research packet."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from collections.abc import Callable, Collection
from datetime import date, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

import pandas as pd

from finqc.features import macro_inputs as mi
from finqc.features import macro_watch as indicators
from finqc.features import pit
from finqc.features.basic_stats import percent_change
from finqc.models.china_macro import fx_return, fx_stats, year_ago
from finqc.research.archive import LOCAL
from finqc.research.china_report import credit_change

#: @5: identify gaps in unscheduled series and date the last available observation.
VERSION = "macro-review@5"
#: Fixing, currency, historical roll rate and term, and independent one-year quote.
CASH = (
    ("usd_cny", "美元", mi.UST3M, 3, "us_bill_52w"),
    ("hkd_cny", "港元", mi.HIBOR_1M, 1, "hk_bill_364d"),
)
# Latest local ten-year and short-rate rows, including currencies with no long end.
SPREADS = (
    ("人民币", "cn_10y", "cn:pbc_money.interbank_rate"),
    ("美元", "us_10y", "us_bill"),
    ("港元", None, "hk_hibor"),
    ("欧元", "de_10y", "ecb"),
    ("日元", "jp_10y", "jp"),
    ("英镑", "uk_10y", "uk"),
)
FX_MOVE = 1.0
RATE_MOVE = 25.0
STATE = {
    "missing": "尚未取得",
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
    indicators.FISCAL: (
        "gap",
        "interest_share",
        "cn:mof_fiscal.land_revenue",
        "budget_spending_month",
        "fund_spending_month",
    ),
    indicators.TAX: (
        "cn:mof_fiscal.tax_revenue",
        "cn:mof_fiscal.vat",
        "cn:mof_fiscal.corporate_tax",
        "cn:mof_fiscal.personal_tax",
    ),
    indicators.DEBT: ("cn:mof_debt.local_debt", "refinancing_share"),
    indicators.US_FISCAL: ("us_debt_gdp", "us_net_lending", "us_interest"),
    indicators.PRICES: ("us_cpi", "us_core_cpi", "ea_hicp", "jp_cpi", "uk_cpi"),
    indicators.JOBS: ("us_unemp",),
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
        "cn:nbs_month.new_starts_yoy",
    ),
    "topic:cn_industry": (
        "cn:nbs_profit.profit_ytd_yoy",
        "cn:nbs_profit.finished_inventory_yoy",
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
    if key in indicators.READ_ONLY:
        return False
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
    # Check freshness before a failed refresh replaces the status of the cached quote.
    result["yuan"] = yuan_account(when, root, failed, readings=result["rows"])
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
    result.update(review_version=VERSION, alerts=alerts, spreads=_spreads(result["rows"]))
    return result


def _rate(
    values: pd.Series, published: pd.DatetimeIndex, limit: int, period: str
) -> Callable[[date], float | None]:
    """The last rate published by a day, or None when that one is stale."""

    def on(day: date) -> float | None:
        known = values[published <= pd.Timestamp(day)]
        if known.empty or pit.stale_on(known.index[-1].date(), day, limit, period):
            return None
        return float(known.iloc[-1])

    return on


def _interest(
    rate: Callable[[date], float | None], start: date, end: date, months: int
) -> float | None:
    """Percent earned by deposits of `months`, each at the rate published by its first day."""
    days = [d.date() for d in pd.date_range(start, end, freq=pd.DateOffset(months=months))]
    total = 1.0
    for first, last in pairwise(dict.fromkeys([*days, end])):
        quote = rate(first)
        if quote is None:
            return None
        total *= 1 + quote / 100 * (last - first).days / 365
    return 100 * (total - 1)


def yuan_account(
    when: datetime, root: Path = pit.DATA, failed: Collection[str] = (), *,
    readings: dict | None = None,
) -> dict[str, Any]:
    """A year of dollar and Hong Kong dollar cash in yuan, against yuan cash, and the rate at which
    the next year breaks even. Both ends are central parities of the same calendar day."""
    data = pit.china_releases(["safe_fx", "pbc_money"], when, root=root)
    quotes = {
        day: r["values"]
        for day, r in data.get("safe_fx", {}).items()
        if all(key in r["values"] for key, *_ in CASH)
    }
    today = when.astimezone(LOCAL).date()
    if not quotes or pit.stale_on(
        date.fromisoformat(max(quotes)), today, mi.BULLETIN_MAX_AGE["D"]
    ):
        return {}
    end = date.fromisoformat(max(quotes))
    start = year_ago(end)
    money = {
        p: r for p, r in sorted(data.get("pbc_money", {}).items()) if "interbank_rate" in r["values"]
    }
    yuan = _rate(
        pd.Series(
            [r["values"]["interbank_rate"] for r in money.values()],
            index=pd.PeriodIndex(list(money), freq="M").to_timestamp(),
            dtype=float,
        ),
        pd.DatetimeIndex([r["published"] for r in money.values()]),
        mi.BULLETIN_MAX_AGE["M"],
        "M",
    )
    home, home_now = _interest(yuan, start, end, 1), yuan(today)
    if readings is None:
        readings = indicators.panel(when, root)["rows"]
    whole = "cn_official" in failed
    kept = {"人民币中间价": end.isoformat()} if whole or "cn_official/safe_fx" in failed else {}
    if (home is not None or home_now is not None) and (whole or "cn_official/pbc_money" in failed):
        kept["人民币拆借"] = max(money)
    rows = []
    for key, name, raw, months, bill in CASH:
        stats = fx_stats({day: values[key] for day, values in quotes.items()})
        spot, change = stats["rate"], stats["changes"].get("1年")
        row: dict[str, Any] = {"name": name, "rate": spot}
        if change is not None:
            row.update(change=change, start_rate=spot / (1 + change / 100))
        rows.append(row)
        annual = readings[bill]
        if annual["status"] == "ok":
            row.update(annual=annual["value"], annual_period=annual["period"])
            bill_raw = indicators.MARKETS[bill].first
            if f"{bill_raw.source}/{bill_raw.series}" in failed:
                kept[name + "一年期利率"] = annual["period"]
            if home_now is not None:
                row["break_even"] = fx_return(
                    [spot], spot, annual["value"], home_now, 0, 100
                )["break_even"]
        try:
            series = pit.released(
                raw.source, raw.series, raw.release, when, raw.column, root=root
            )
        except (FileNotFoundError, KeyError):
            continue
        out = pit.published(pd.DatetimeIndex(series.index), raw.release)
        rate = _rate(series, out, mi.max_age(raw.release), raw.release.period)
        row["interest"], row["now"] = _interest(rate, start, end, months), rate(today)
        if row["now"] is not None:
            row["now_period"] = series.index[-1].date().isoformat()
            # How far the short end went since the one-year quote, which lags it by weeks.
            if "annual" in row and (then := rate(date.fromisoformat(row["annual_period"]))) is not None:
                row["since_annual"] = 100 * (row["now"] - then)
        if f"{raw.source}/{raw.series}" in failed and (
            row["now"] is not None or row["interest"] is not None
        ):
            kept[name + "短端利率"] = series.index[-1].date().isoformat()
        if None not in (change, row["interest"], home):
            past = fx_return([row["start_rate"]], spot, row["interest"], home, 0, 100)
            row.update(total=past["cny_return"], excess=past["vs_domestic_cny"])
        if None not in (row["now"], home_now):
            row["gap"] = row["now"] - home_now
    return {
        "start": start.isoformat(), "end": end.isoformat(),
        "home": home, "home_now": home_now, "rows": rows,
        "home_period": max(money) if home_now is not None else None, "kept": kept,
    }


def _yuan_table(account: dict[str, Any]) -> list[str]:
    title = ["### 美元、港元现金折成人民币", ""]
    if not account:
        return [*title, "缺近期中间价，本期不算。", ""]
    rows, home, now = account["rows"], account["home"], account["home_now"]

    def line(label: str, key: str, text: Callable[[dict], str]) -> str:
        cells = (text(r) if r.get(key) is not None else "—" for r in rows)
        return f"|{label}|" + "|".join(cells) + "|"

    kept = "、".join(f"{k}（截至 {v}）" for k, v in account["kept"].items())
    home_quote = f"{now:.2f}%（{account['home_period']}）" if now is not None else STATE["missing"]

    def break_even(r: dict) -> str:
        text = (
            f"{r['break_even']:.4f}（较现价 {100 * (r['break_even'] / r['rate'] - 1):+.1f}%，"
            f"一年期报价截至 {r['annual_period']}"
        )
        moved = r.get("since_annual", 0)
        if abs(moved) >= RATE_MOVE:
            text += f"，未反映其后短端{'上行' if moved > 0 else '下行'} {abs(moved):.0f} bp"
        return text + "）"

    without = [r["name"] for r in rows if "annual" not in r]
    return [
        *title,
        *([f"本次刷新失败，沿用旧值的有{kept}。", ""] if kept else []),
        f"|{account['start']} → {account['end']}|" + "|".join(r["name"] for r in rows) + "|",
        "|---|" + "---:|" * len(rows),
        line("中间价", "change", lambda r: (
            f"{r['start_rate']:.4f} → {r['rate']:.4f}，{r['change']:+.2f}%")),
        line("外币利息", "interest", lambda r: f"{r['interest']:+.2f}%"),
        line("折成人民币", "total", lambda r: f"**{r['total']:+.1f}%**"),
        line("比人民币现金" + (f"（{home:+.2f}%）" if home is not None else ""), "excess",
             lambda r: f"{r['excess']:+.1f} 个百分点"),
        line("现在的短端利差（年化）", "gap",
             lambda r: f"{r['gap']:+.1f} 个百分点（{r['now']:.2f}%，{r['now_period']}）"),
        line("一年期参考利率", "annual",
             lambda r: f"{r['annual']:.3f}%（{r['annual_period']}）"),
        line("一年盈亏平衡汇率", "break_even", break_even),
        "",
        (
            "过去一年按 3 个月美债、1 个月 HIBOR、人民币同业拆借月均利率滚动，各取滚动日已公布值。"
            f"当前人民币参考利率 {home_quote}。银行间利率不是个人能拿到的利率。"
        ),
        "",
        (
            "持平点按美国财政部 52 周国库券拍卖投资利率和香港金管局 364 日外汇基金票据年率估算，"
            "人民币端假设当前拆借月均利率维持一年。缺一年期报价时留空。未计换汇成本，不预测汇率。"
            "364 日票据由金管局按月成批公布，可能比短端晚几周。"
        ),
        "",
        *([
            (
                f"{'、'.join(without)}还没有可用的一年期报价，持平点空着。补法是联网运行 "
                "`.venv/bin/python -m finqc.ingest.macro --source hkma fiscaldata "
                "--series efb_364d bill_52w`。"
            ),
            "",
        ] if without else []),
    ]


def _hk_notes(rows: dict) -> list[str]:
    def reading(key: str) -> str:
        row = rows[key]
        if row["status"] != "ok":
            return STATE[row["status"]]
        return f"{number(row)}（{row['period']}）"

    return [
        (
            f"香港金融管理局银行综合利率 {reading('hk_composite')}，"
            "反映零售银行港元负债平均成本，含活期、同业资金和存单。"
            f"不足 10 万港元的定存月均报价，1 个月 {reading('hk_deposit_1m')}、"
            f"3 个月 {reading('hk_deposit_3m')}，不含优惠。"
            f"香港特区政府统计处网站的综合 CPI 同比 {reading('hk_cpi')}，"
            "采用总体口径，未剔除政府一次性措施。"
            "以上原值分别归香港金融管理局、香港特区政府所有，未用于现金折算。"
        ),
        "",
    ]


def _spreads(rows: dict) -> list[dict]:
    """One-year spread divided by the modified duration of a nine-year par bond."""
    result = []
    for currency, bond, cash in SPREADS:
        item: dict[str, Any] = {"currency": currency, "bond": bond, "cash": cash}
        result.append(item)
        if not bond or any(
            rows[k]["status"] != "ok" or rows[k].get("waiting") for k in (bond, cash)
        ):
            continue
        y = rows[bond]["value"]
        gap = (y - rows[cash]["value"]) * 100
        # Semiannual par coupons: modified duration is the discounted annuity factor / 2.
        duration = sum((1 + y / 200) ** -k for k in range(1, 19)) / 2
        item.update(spread_bp=gap, duration=duration)
        if gap > 0:
            item["rise_bp"] = gap / duration
    return result


def _gap(key: str, row: dict) -> str:
    """A missing input still needs a name and date outside the collapsed detail table."""
    spec = indicators.MARKETS.get(key)
    source = spec.first.key if spec else key
    period = row.get("period")
    last = f"最近观察期 {period}" if period else "无可见记录"
    reason = _status(row)
    if key == "us_core_cpi" and period and row["status"] == "missing":
        reason = "缺可比的上年同月基期"
    return f"—（{row['label']}，{source}，{reason}，{last}）"


def _spread_table(rows: dict, spreads: list[dict]) -> list[str]:
    def quote(key: str | None) -> str:
        if key is None:
            return "—（本库未接港元长债收益率）"
        row = rows[key]
        if row["status"] != "ok" or row.get("waiting"):
            return _gap(key, row)
        return f"{row['label']} {number(row)}（{row['period']}）"

    lines = [
        "### 同币种现时利差", "",
        "|币种|10 年长债|现金参照|长债减现金（bp）|修正久期（年）|抹平一年利差所需升幅（bp）|",
        "|---|---|---|---:|---:|---:|",
    ]
    for s in spreads:
        values = "—|—|—"
        if "spread_bp" in s:
            rise = f"{s['rise_bp']:.1f}" if "rise_bp" in s else "无正利差"
            values = f"{s['spread_bp']:+.1f}|{s['duration']:.2f}|{rise}"
        lines.append(f"|{s['currency']}|{quote(s['bond'])}|{quote(s['cash'])}|{values}|")
    return [
        *lines, "",
        (
            "各取最近可用报价，日期可能不同。欧元和英镑用政策利率代理现金。"
            "假设现金利率不变，10 年平价债半年付息，一年后剩 9 年，按当前收益率估修正久期。"
            "升幅约为正利差除以久期，假设曲线平移，忽略骑乘、凸性和税费。仅为敏感度估算。"
            "人民币拆借待新一期时，现金表沿用未过期值，利差表暂停计算人民币利差。"
        ),
        "",
    ]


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
    """A later public report may cite a release already present in the previous packet, also in an
    earlier edition when the figure has not changed since.

    Only a row that can remind counts. One shown for reference has told no one about the release."""
    if "edition" not in event:
        return False
    fields = links.intersection(event["subjects"])
    rows = previous.get("rows", {})
    return bool(fields) and all(
        field not in indicators.READ_ONLY
        and (row := rows.get(field, {})).get("status") == "ok"
        and not row.get("waiting")
        and event.get("since", {}).get(field, event["edition"])
        <= row.get("id", 0)
        <= event["edition"]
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
    digits = row.get("digits", digits)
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


def _no_change(row: dict) -> str:
    """Which reading is missing. The value beside it stands, so never call that one in doubt."""
    against = row.get("comparison", "")
    if "note" in row:
        return row["note"]
    if against.startswith("公报"):
        return "缺公布的同比增减"
    if "同比" in against or "上年" in against:
        return "缺上年同期，不列同比"
    return f"缺上{'季' if 'Q' in row['period'] else '月'}读数，不列变化"


def comparison(row: dict, brief: bool = False) -> str:
    if row.get("comparison") == "仅列报价":
        return "仅列报价"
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
        text = _no_change(row)
    elif row["comparison"] in ("原值同比（%）", "名义同比（%）"):
        text = f"{'名义' * row['comparison'].startswith('名义')}同比 {value:+.2f}%"
    elif row["comparison"] == "公报同比增减（亿元）":
        text = "公报同比增减 " + credit_change(value)
    else:
        label, _, unit = row["comparison"].partition("（")
        gap = "" if unit == "%）" else " "
        text = f"{label} {value:+,.{row.get('digits', 2)}f}{gap}{unit.removesuffix('）')}"
    return text + _single_month(row)


def _status(row: dict) -> str:
    state = STATE[row["state"]]
    if row["state"] == "missing":
        state = row.get("note", state)
    if row.get("waiting"):
        pending = "待 " + row["waiting"]
        return state + "，" + pending if row["status"] != "ok" else pending
    return state


def render(panel: dict, *, compact: bool = False, preview: bool = False) -> str:
    rows = panel["rows"]
    policy = (
        "人民银行自 2026-11-02 起将固定利率操作从 7 天改为隔夜，7 天改为多重价位中标。"
        "DR001 与政策利率的利差须分段看，换基准前后不能连线。"
        if panel["as_of"] >= "2026-11-02" else ""
    )
    lines = [
        "## 专题摘要" if preview else "## 宏观跟踪",
        "",
        "金额同比按上年同期原值重算，累计数只与同期累计数比较。利差为前者减后者，1 个百分点等于 100 bp。",
        "单月为相邻两期累计之差，1 至 2 月合并公布，不拆。投资和销售额的单月同比由公布的可比增速反推，标为估算，误差约 1 个百分点。",
        "境内拆借、质押式回购为月均值，未接入 LPR、隔夜逆回购利率、DR001 和存款挂牌利率。" + policy,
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
        lines.extend(["待发布或尚未取得：" + "、".join(indicators_by_topic) + "。", ""])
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
            if key == "us_core_cpi" and row["status"] != "ok":
                summary.append(_gap(key, row))
                continue
            if row.get("value") is None and row.get("change") is None:
                continue
            context = comparison(row, True)
            if row.get("value") is None:
                context = f"{_status(row)}；{context}"
            elif row["status"] != "ok" or row.get("waiting"):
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
        empty = rows[HEADLINES[topic][0]].get("note", STATE["missing"])
        lines.append(f"|{title}|{'<br>'.join(summary) or empty}|{status}|")
    lines.extend([
        "",
        "美国核心 CPI、德国和日本 10 年国债收益率没有定期抓取，仅随位置图取数更新。"
        + "美欧日英其余通胀与就业数据例行月检时取一次，官网可能已有新一期。",
        "",
        "两本预算的单月支出由累计数相减，累计同比与公报相差超过 0.1 个百分点时不列。"
        + "政府性基金支出可能含银行注资。工业企业的行业拆分、价格与利润率见中国公报报告“工业企业”一章。",
        "", *_yuan_table(panel["yuan"]), *_hk_notes(rows),
        *_spread_table(rows, panel["spreads"]),
    ])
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
                f"|{row['label']}|{row.get('period', '—')}|{number(row)}|{comparison(row) if 'value' in row or 'change' in row else '—'}|{state}|{source}|"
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
