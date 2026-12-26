"""Point-in-time weekly macro panel. Keep release comparisons separate from packet changes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any

import pandas as pd

from finqc.features import macro_inputs as mi
from finqc.features import pit
from finqc.features.basic_stats import percent_change
from finqc.ingest.china import FEEDS, storage
from finqc.ingest.china.comparison import gap

VERSION = "macro-watch@4"
FX, MONEY, RATES = "topic:cn_forex", "topic:cn_money", "topic:global_rates"
FISCAL, TAX, DEBT = "topic:cn_fiscal", "topic:cn_tax", "topic:cn_debt"
US_FISCAL = "topic:us_fiscal"
PRICES, JOBS = "topic:global_prices", "topic:global_employment"
TOPICS = {
    FX: "汇率与外汇收支",
    MONEY: "货币与信用",
    RATES: "利率、期限与信用利差",
    FISCAL: "财政与付息",
    TAX: "税收结构",
    DEBT: "地方政府债务",
    US_FISCAL: "美国财政",
    PRICES: "海外通胀",
    JOBS: "海外就业",
    "topic:cn_prices": "价格",
    "topic:cn_economy": "生产、需求与投资",
    "topic:cn_employment": "就业",
    "topic:cn_income": "收入与消费",
    "topic:cn_property": "房地产",
    "topic:cn_industry": "工业企业",
    "topic:cn_trade": "外贸",
}

# A field's source module is its default home. Keep PBoC credit separate from local debt.
FIELDS = {
    "safe_fx": ("usd_cny", "hkd_cny"),
    "safe_flows": ("settled", "sold"),
    "safe_reserves": ("reserves",),
    "pbc_money": (
        "m0",
        "m0_yoy",
        "m1",
        "m1_yoy",
        "m2",
        "m2_yoy",
        "deposits",
        "deposits_yoy",
        "loans",
        "loans_yoy",
        "household_loans_ytd",
        "tsf",
        "tsf_yoy",
        "gov_bonds",
        "gov_bonds_yoy",
        "interbank_rate",
        "repo_rate",
        "gov_bond_net_ytd",
        "real_rmb_loans_ytd",
    ),
    "pbc_household": ("hh_ml_consumer",),
    "mof_fiscal": (
        "fiscal_revenue",
        "fiscal_spending",
        "central_revenue",
        "local_revenue",
        "central_spending",
        "local_spending",
        "non_tax",
        "interest",
        "fund_revenue",
        "fund_spending",
        "central_fund_revenue",
        "local_fund_revenue",
        "central_fund_spending",
        "local_fund_spending",
        "land_revenue",
        "land_spending",
        "tax_revenue",
        "vat",
        "consumption_tax",
        "corporate_tax",
        "personal_tax",
        "import_tax",
        "tariff",
        "export_rebate",
        "urban_tax",
        "vehicle_tax",
        "stamp_tax",
        "securities_stamp_tax",
        "resource_tax",
        "deed_tax",
        "property_tax",
        "land_use_tax",
        "land_vat",
        "farmland_tax",
        "environment_tax",
        "other_tax",
    ),
    "mof_debt": (
        "local_debt",
        "general_debt",
        "special_debt",
        "local_issuance",
        "local_new",
        "local_refinancing",
        "local_principal",
        "local_interest",
    ),
    "nbs_month": (
        "cpi_yoy",
        "ppi_yoy",
        "industrial_yoy",
        "retail_yoy",
        "retail_ytd_yoy",
        "investment_yoy",
        "unemployment",
        "property_investment_yoy",
        "home_sales_yoy",
        "home_sales_area_yoy",
        "new_starts_yoy",
        "unsold_area_yoy",
    ),
    "nbs_property": ("property_deposits_yoy",),
    "nbs_profit": ("profit_ytd_yoy", "finished_inventory_yoy"),
    "nbs_quarter": ("gdp_yoy", "income", "income_median", "consumption"),
    "customs_trade": ("exports_yoy", "imports_yoy", "trade_balance", "trade_balance_ytd"),
}

# Year-to-date rows also shown for the latest month alone, and the cumulative amount behind
# each. Single taxes stay out: their collection dates move between months.
SINGLE_MONTHS = {
    "cn:mof_fiscal.fiscal_revenue": "fiscal_revenue",
    "cn:mof_fiscal.fiscal_spending": "fiscal_spending",
    "cn:mof_fiscal.tax_revenue": "tax_revenue",
    "cn:mof_fiscal.land_revenue": "land_revenue",
    "cn:pbc_money.household_loans_ytd": "household_loans_ytd",
    "cn:nbs_month.investment_yoy": "investment",
    "cn:nbs_month.home_sales_yoy": "home_sales",
}
# Spending one month at a time, both budgets side by side, against the last two months together.
_SPENDING = {
    "budget_spending_month": ("一般公共预算支出单月同比", "fiscal_spending"),
    "fund_spending_month": ("政府性基金支出单月同比", "fund_spending"),
}
# Year-to-date credit flows and the year-on-year difference the bulletin prints for each.
_ANNOUNCED = {
    "gov_bond_net_ytd": "gov_bond_net_yoy_diff",
    "real_rmb_loans_ytd": "real_rmb_loans_yoy_diff",
}
# Later rows, for reading only. The China report has each release in full.
_REFERENCE = _SPENDING.keys() | {
    "cn:pbc_money.gov_bond_net_ytd",
    "cn:pbc_money.real_rmb_loans_ytd",
    "cn:pbc_household.hh_ml_consumer",
    "cn:nbs_month.new_starts_yoy",
    "cn:nbs_month.unsold_area_yoy",
    "cn:nbs_property.property_deposits_yoy",
    "cn:nbs_profit.profit_ytd_yoy",
    "cn:nbs_profit.finished_inventory_yoy",
}


@dataclass(frozen=True)
class Market:
    label: str
    first: mi.Raw
    second: mi.Raw | None = None
    op: str = "level"
    group: str | None = None

    @property
    def inputs(self) -> tuple[mi.Raw, ...]:
        return (self.first, self.second) if self.second else (self.first,)

    @property
    def topic(self) -> str:
        if self.group:
            return self.group
        if self.first in (mi.US_DEBT_GDP, mi.US_NET_LENDING, mi.US_INTEREST):
            return US_FISCAL
        if self.first == mi.US_M2:
            return MONEY
        return (
            FX
            if self.first in (mi.USD_BROAD, mi.EURUSD, mi.GBPUSD, mi.USDCNY)
            else RATES
        )


# Quotes are in yuan per listed currency unit. Crosses use the same H.10 observation day.
_REGULAR = {
    "broad_usd": Market("广义美元指数", mi.USD_BROAD),
    "eur_cny": Market("每欧元人民币交叉价", mi.EURUSD, mi.USDCNY, "multiply"),
    "gbp_cny": Market("每英镑人民币交叉价", mi.GBPUSD, mi.USDCNY, "multiply"),
    "jpy_cny": Market("每百日元人民币交叉价", mi.USDCNY, mi.USDJPY, "per100"),
    "us_m2": Market("美国 M2 同比", mi.US_M2, op="yoy"),
    "us_debt_gdp": Market("美国联邦债务占 GDP 比重", mi.US_DEBT_GDP),
    "us_net_lending": Market("美国政府净贷出（负为净借入）", mi.US_NET_LENDING),
    "us_interest": Market("美国联邦利息支出", mi.US_INTEREST),
    "cn_2y": Market("中债 2 年", mi.CGB2),
    "cn_10y": Market("中债 10 年", mi.CGB10),
    "cn_curve": Market("中债 10 年减 2 年", mi.CGB10, mi.CGB2, "spread"),
    "cn_us": Market("中债减美债 10 年（同源）", mi.CGB10, mi.UST10_MATCHED, "spread"),
    "hk_hibor": Market("港元 HIBOR 1 个月", mi.HIBOR_1M),
    "fed": Market(
        "联邦基金目标区间中点", mi.FED_TARGET_UPPER, mi.FED_TARGET_LOWER, "mid"
    ),
    "sofr": Market("美元 SOFR", mi.SOFR),
    "us_bill": Market("美债 3 个月", mi.UST3M),
    "us_2y": Market("美债 2 年", mi.UST2),
    "us_10y": Market("美债 10 年", mi.UST10),
    "us_curve": Market("美债 10 年减 2 年", mi.UST10, mi.UST2, "spread"),
    "tips": Market("美债实际利率 10 年", mi.TIPS10),
    "hy": Market("美国高收益债 OAS", mi.HY_OAS),
    "ecb": Market("欧央行存款便利利率", mi.ECB_DFR),
    "jp": Market("日本无担保隔夜拆借利率", mi.JP_CALL),
    "uk": Market("英国银行利率", mi.UK_BANK_RATE),
}

# Additional context only. Local series retain their existing refresh schedules.
_CASH = {
    "hk_cpi": Market("香港综合 CPI 同比", mi.HK_CPI, group=PRICES),
    "hk_composite": Market("港元银行综合利率", mi.HK_COMPOSITE),
    "hk_deposit_1m": Market("港元小额定存 1 个月月均报价", mi.HK_DEPOSIT_1M),
    "hk_deposit_3m": Market("港元小额定存 3 个月月均报价", mi.HK_DEPOSIT_3M),
    "hk_bill_364d": Market("港元外汇基金票据 364 日", mi.HK_BILL_364D, op="quote"),
    "us_bill_52w": Market("美国国库券 52 周拍卖投资利率", mi.US_BILL_52W, op="quote"),
}
_LOCAL = {
    "us_cpi": Market("美国 CPI 同比（季调指数）", mi.US_CPI, op="yoy", group=PRICES),
    "us_core_cpi": Market("美国核心 CPI 同比（季调指数）", mi.US_CORE_CPI, op="yoy", group=PRICES),
    "ea_hicp": Market("欧元区 HICP 同比", mi.EA_HICP, group=PRICES),
    "jp_cpi": Market("日本 CPI 同比", mi.JP_CPI, group=PRICES),
    "uk_cpi": Market("英国 CPI 同比", mi.UK_CPI, group=PRICES),
    "us_unemp": Market("美国失业率", mi.US_UNEMP, group=JOBS),
    # The monthly monitor also shows payroll growth y/y. Keep that distinct from headcount.
    "us_payrolls": Market("美国非农就业人数（季调）", mi.US_PAYROLLS, op="headcount", group=JOBS),
    "ea_unemp": Market("欧元区失业率", mi.EA_UNEMP, group=JOBS),
    "jp_unemp": Market("日本失业率", mi.JP_UNEMP, group=JOBS),
    "uk_unemp": Market("英国失业率（三个月中心月）", mi.UK_UNEMP, group=JOBS),
    "de_10y": Market("德国国债 10 年", mi.DE_BUND10),
    "jp_10y": Market("日本国债 10 年", mi.JP_JGB10),
    "uk_10y": Market("英国国债 10 年即期", mi.UK_GILT10),
}
MARKETS = _REGULAR | _CASH | _LOCAL
READ_ONLY = _CASH.keys() | _LOCAL.keys() | _REFERENCE
INPUTS = tuple(dict.fromkeys(
    raw for spec in (_REGULAR | _CASH).values() for raw in spec.inputs
))


def _daily(series: pd.Series, fx: bool) -> dict:
    """Calendar horizons, never pulling a later quote forward or crossing a long data gap."""
    end = series.index[-1]
    today = float(series.iloc[-1])
    result: dict[str, dict] = {}
    for n in (7, 30, 90):
        target = end - pd.Timedelta(days=n)
        i = series.index.searchsorted(target, side="right") - 1
        if i < 0 or (target - series.index[i]).days > 10:
            continue
        base = float(series.iloc[i])
        result[str(n)] = {
            "period": str(series.index[i].date()),
            "change": percent_change(today, base) if fx else 100 * (today - base),
        }
    return result


def _growth(series: pd.Series, t: pd.Timestamp) -> float | None:
    anchor = t - pd.DateOffset(years=1)
    if t not in series or anchor not in series:
        return None
    return percent_change(float(series[t]), float(series[anchor]))


def _calculate(values: dict, left: str, right: str, ratio: bool) -> float | None:
    if left not in values or right not in values or (ratio and values[right] <= 0):
        return None
    return 100 * values[left] / values[right] if ratio else values[left] - values[right]


def _markets(when: datetime, root: Path, rows: dict) -> None:
    @cache
    def frame(source: str, code: str, release: pit.Release) -> pd.DataFrame:
        try:
            return pit.released_frame(source, code, release, when, root=root)
        except FileNotFoundError:
            return pd.DataFrame()

    for key, spec in MARKETS.items():
        row: dict[str, Any] = {
            "topic": spec.topic,
            "label": spec.label,
            "unit": "%" if spec.topic != FX else ("点" if key == "broad_usd" else "元"),
            "subjects": ["raw:" + raw.key.replace("/", ".") for raw in spec.inputs],
            "vintages": {},
            "status": "missing",
        }
        rows[key] = row
        if key in _LOCAL and spec.op == "yoy":
            row["digits"] = 2
        if spec.op in ("level", "headcount") and spec.first.release.period in ("M", "Q"):
            row["unit"] = spec.first.unit
        legs = []
        for raw in spec.inputs:
            data = frame(raw.source, raw.series, raw.release)
            if raw.column not in data:
                break
            row["vintages"][raw.key] = data.attrs["vintage"]
            row["seen"] = max(row.get("seen", ""), data.attrs["fetched_at"])
            leg = data[raw.column].dropna().astype(float)
            legs.append(leg[leg > 0] if spec.topic == FX else leg)
        if len(legs) != len(spec.inputs) or any(s.empty for s in legs):
            continue
        series = legs[0]
        if len(legs) == 2:
            a, b = legs
            if spec.op == "spread":
                series = a - b
                row["unit"] = "个百分点"
            elif spec.op == "mid":
                series = (a + b) / 2
            elif spec.op == "multiply":
                series = a * b
            elif spec.op == "per100":
                series = 100 * a / b
            else:
                raise ValueError(spec.op)
            series = series.dropna()
        if series.empty:
            continue
        last = series.index[-1]
        # A stored quote can still be embargoed by the lag rule at the time a note is made.
        published = max(
            pit.published(pd.DatetimeIndex([last]), raw.release)[0]
            for raw in spec.inputs
        )
        row["available_at"] = max(
            datetime.fromisoformat(row["seen"]),
            published.to_pydatetime().replace(tzinfo=storage.LOCAL),
        ).isoformat()
        value = float(series.iloc[-1])
        rule = spec.first.release
        if spec.op == "quote":
            # Auction and bulletin quotes are irregular. Retain the observation day.
            row.update(period=str(last.date()), comparison="仅列报价")
        elif spec.op == "yoy":
            # A missing prior year must leave the latest month blank.
            row["period"] = str(last.date())[:7]
            rate = _growth(series, last)
            if rate is None:
                continue
            value = rate
            prior = _growth(series, last - pd.DateOffset(months=1))
            if prior is not None:
                row["change"] = value - prior
                row["comparison"] = "较上月（百分点）"
        elif rule.period in ("M", "Q"):
            quarterly = rule.period == "Q"
            row["period"] = f"{last.year}-Q{last.quarter}" if quarterly else str(last.date())[:7]
            anchor = last - pd.DateOffset(months=3 if quarterly else 1)
            if anchor in series:
                row["change"] = value - float(series[anchor])
                unit = "百分点" if row["unit"] == "%" else row["unit"]
                row["comparison"] = f"较上{'季' if quarterly else '月'}（{unit}）"
        else:
            row["period"] = str(last.date())
            row["windows"] = _daily(series, spec.topic == FX)
        # Four weeks between 52-week auctions, unlike daily Treasury quotes.
        limit = 45 if spec.first == mi.US_BILL_52W else mi.max_age(rule)
        stale = pit.stale_on(last.date(), when.date(), limit, rule.period)
        row.update(value=value, status="stale" if stale else "ok")


def _previous(period: str, freq: str) -> str:
    if freq == "Q":
        p = pd.Period(period, freq="Q") - 1
        return f"{p.year}-Q{p.quarter}"
    return str(pd.Period(period, freq="M") - 1)


def _context(feed: str, records: dict, when: datetime) -> dict:
    if not records:
        return {"status": "missing"}
    period = max(records)
    spec = FEEDS[feed]
    rec = records[period]
    freq = spec["freq"]
    stale = pit.stale_on(
        storage.period_start(period, freq),
        when.date(),
        mi.BULLETIN_MAX_AGE[freq],
        freq,
    )
    data = {k: rec[k] for k in ("id", "published", "seen", "url")}
    data.update(period=period, status="stale" if stale else "ok")
    if freq != "D":
        due = [
            p
            for p, end in storage.periods(spec, when)
            if p > period and (when.date() - end).days >= spec.get("lag", 0)
        ]
        if due:
            data["waiting"] = due[-1]
    return data


def official_topic(feed: str, field: str) -> str:
    if feed in ("pbc_money", "pbc_household"):  # not local government debt
        return RATES if field in ("interbank_rate", "repo_rate") else MONEY
    return "topic:cn_" + FEEDS[feed]["fields"][field][2]


def _base(row: dict, record: dict, value: float) -> None:
    """The comparison period can be revised independently of the headline."""
    row["base"] = {k: record[k] for k in ("id", "period", "seen", "published", "url")}
    row["base"]["value"] = value


def _year_ago(period: str) -> str:
    return str(int(period[:4]) - 1) + period[4:]


def _single(
    records: dict, period: str, amount: str, rate: str | None
) -> tuple[float, float] | None:
    """One month's amount this year and last, from consecutive year-to-date totals.

    January and February are published together. NBS growth is on a comparable basis that
    the stored totals lack, so `rate` backs last year's totals out of the published growth."""
    if period[5:] in ("01", "02"):
        return None
    pairs = []
    for p in (period, _previous(period, "M")):
        values = records.get(p, {}).get("values", {})
        total = values.get(amount)
        if rate is None:
            base = records.get(_year_ago(p), {}).get("values", {}).get(amount)
        else:
            growth = values.get(rate)
            base = growth if None in (total, growth) else total / (1 + growth / 100)
        if total is None or base is None:
            return None
        pairs.append((total, base))
    (total, base), (total_before, base_before) = pairs
    return total - total_before, base - base_before


def _latest_month(records: dict, period: str, key: str, unit: str) -> dict:
    """The newest month and the one before it, since one month alone is noisy."""
    rate = key.rpartition(".")[2] if unit == "%" else None
    result: dict[str, Any] = {}
    for name, p in (("value", period), ("prior", _previous(period, "M"))):
        pair = _single(records, p, SINGLE_MONTHS[key], rate)
        if pair is None:
            break
        # Net new loans can be negative, which leaves no growth rate.
        if key == "cn:pbc_money.household_loans_ytd":
            result.update({name: pair[0], name + "_year": pair[1], "unit": unit})
        elif (change := percent_change(*pair)) is not None:
            result.update({name: change, "unit": "%"})
    return dict(result, estimated=rate is not None) if "value" in result else {}


def _spent(records: dict, amount: str, last: str, before: str) -> tuple[float | None, str]:
    """Growth of the spending after `before` up to `last`, or why there is none.

    Same rule as the China report: each year-to-date total must reproduce the announced growth,
    since the ministry restates last year's base without printing it."""
    pairs, gaps = [], []
    for p in (last, before):
        record, year = records.get(p, {}), _year_ago(p)
        values = record.get("values", {})
        total, announced = values.get(amount), values.get(amount + "_yoy")
        base = records.get(year, {}).get("values", {}).get(amount)
        if total is None:
            gaps.append(f"{p} {'金额' if record else ''}尚未取得")
        elif announced is None:
            gaps.append(f"{p} {gap(record, amount + '_yoy') or '缺公布的同比'}")
        if base is None:
            gaps.append(f"{year} 金额尚未取得")
        if None in (total, announced, base):
            continue
        growth = percent_change(total, base)
        if growth is None or abs(growth - announced) > 0.1 + 1e-9:
            gaps.append(f"{p} 基数与公报同比对不上")
        pairs.append((total, base))
    if gaps:
        return None, "、".join(gaps)
    (total, base), (total_before, base_before) = pairs
    return percent_change(total - total_before, base - base_before), "基数非正"


def _spending(records: dict, common: dict, rows: dict) -> None:
    period = common.get("period")
    month = int(period[5:]) if period else 0
    for code, (label, amount) in _SPENDING.items():
        row = dict(
            common,
            topic=FISCAL,
            label=label,
            unit="%",
            digits=1,
            comparison="近两月合计同比（%）",
            subjects=[f"cn:mof_fiscal.{amount}"],
        )
        rows[code] = row
        # Either figure can be known without the other: a month missing in between stops the
        # single month, not the two together.
        value, note, two, why = None, "尚未取得", None, ""
        if month > 2:
            before = _previous(period, "M")
            value, note = _spent(records, amount, period, before)
            if month > 3:
                two, why = _spent(records, amount, period, _previous(before, "M"))
            else:
                why = "2 月未单独公布"
        elif month:
            note = "1 至 2 月合并公布，不拆"
        if two is not None:
            row["change"] = two
        if value is not None:
            row["value"] = value
            if two is None:
                row["note"] = why
        else:
            if two is None and why not in ("", note):
                note = f"单月 {note}，近两月 {why}"
            row.update(status="missing", note=note)


def _official(data: dict, when: datetime, rows: dict) -> None:
    for feed, fields in FIELDS.items():
        records = data.get(feed, {})
        common = _context(feed, records, when)
        period = common.get("period")
        freq = FEEDS[feed]["freq"]
        latest = records.get(period, {}).get("values", {})
        prior = {}
        year = {}
        if period and freq != "D":
            previous = _previous(period, freq)
            prior = records.get(previous, {}).get("values", {})
            annual = _year_ago(period)
            year = records.get(annual, {}).get("values", {})
        for field in fields:
            key = f"cn:{feed}.{field}"
            label, unit, _ = FEEDS[feed]["fields"][field]
            topic = official_topic(feed, field)
            row = dict(common, topic=topic, label=label, unit=unit, subjects=[key])
            rows[key] = row
            if field not in latest:
                row["status"] = "missing"
                if why := gap(records.get(period, {}), field, _ANNOUNCED.get(field)):
                    row["note"] = why
                continue
            value = latest[field]
            row["value"] = value
            if (
                period
                and key in SINGLE_MONTHS
                and (single := _latest_month(records, period, key, unit))
            ):
                row["single"] = single
            if freq == "D":
                quotes = {
                    pd.Timestamp(p): r["values"][field]
                    for p, r in records.items()
                    if r["values"].get(field, 0) > 0
                }
                if quotes and value > 0:
                    row["windows"] = _daily(pd.Series(quotes).sort_index(), True)
                    for window in row["windows"].values():
                        base = records[window["period"]]
                        window.update(id=base["id"], seen=base["seen"])
                else:
                    row.pop("value")
                    row["status"] = "missing"
            elif unit == "%":
                row["comparison"] = (
                    "较上季（百分点）" if freq == "Q" else "较上月（百分点）"
                )
                if field in prior:
                    row["change"] = value - prior[field]
                    _base(row, records[previous], prior[field])
            elif field in _ANNOUNCED:
                # Never the difference of two rounded totals: the row stays without a change.
                row["comparison"] = "公报同比增减（亿元）"
                if (announced := latest.get(_ANNOUNCED[field])) is not None:
                    row["change"] = announced
                elif why := gap(records[period], _ANNOUNCED[field]):
                    row["note"] = why
            elif field in (
                "household_loans_ytd",
                "trade_balance",
                "trade_balance_ytd",
            ):
                row["comparison"] = f"较上年同期（{unit}）"
                if field in year:
                    row["change"] = value - year[field]
                    _base(row, records[annual], year[field])
            else:
                # The bureau announces real growth of these three. The amounts give nominal.
                nominal = feed == "nbs_quarter"
                row["comparison"] = "名义同比（%）" if nominal else "原值同比（%）"
                if field in year:
                    row["change"] = percent_change(value, year[field])
                    _base(row, records[annual], year[field])
        for code, label, topic, left, right, ratio in CALCULATIONS.get(feed, ()):
            unit = (
                "%"
                if ratio
                else (
                    "个百分点" if left == "m1_yoy" else FEEDS[feed]["fields"][left][1]
                )
            )
            row = dict(
                common,
                topic=topic,
                label=label,
                unit=unit,
                subjects=[f"cn:{feed}.{f}" for f in (left, right)],
            )
            rows[code] = row
            value = _calculate(latest, left, right, ratio)
            if value is None:
                row["status"] = "missing"
                continue
            row["value"] = value
            ytd = feed == "mof_fiscal"
            prior_value = _calculate(year if ytd else prior, left, right, ratio)
            row["comparison"] = ("较上年同期" if ytd else "较上月") + (
                "（百分点）" if ratio or unit == "个百分点" else f"（{unit}）"
            )
            if prior_value is not None:
                row["change"] = value - prior_value
                _base(row, records[annual if ytd else previous], prior_value)
        if feed == "mof_fiscal":
            _spending(records, common, rows)


# Each calculation takes both legs from one release with the same statistical period.
CALCULATIONS = {
    "pbc_money": (
        ("m1_m2", "M1 与 M2 增速差", MONEY, "m1_yoy", "m2_yoy", False),
        ("bond_share", "政府债券占社融存量", MONEY, "gov_bonds", "tsf", True),
    ),
    "safe_flows": (("fx_net", "银行结售汇差额（当月）", FX, "settled", "sold", False),),
    "mof_fiscal": (
        (
            "gap",
            "一般公共预算支出减收入（累计）",
            FISCAL,
            "fiscal_spending",
            "fiscal_revenue",
            False,
        ),
        (
            "interest_share",
            "付息占一般公共预算收入",
            FISCAL,
            "interest",
            "fiscal_revenue",
            True,
        ),
        (
            "tax_share",
            "税收占一般公共预算收入",
            TAX,
            "tax_revenue",
            "fiscal_revenue",
            True,
        ),
    ),
    "mof_debt": (
        (
            "refinancing_share",
            "再融资占地方债发行（当月）",
            DEBT,
            "local_refinancing",
            "local_issuance",
            True,
        ),
    ),
}


def panel(when: datetime, root: Path = pit.DATA) -> dict:
    """Build from the current local vintages only, even if no public report was generated."""
    if when.utcoffset() is None:
        raise ValueError("macro watch needs an aware cutoff")
    local = when.astimezone(storage.LOCAL)
    rows: dict[str, dict] = {}
    _official(pit.china_releases(FIELDS, local, root=root), local, rows)
    _markets(local, root, rows)
    return {
        "version": VERSION,
        "as_of": local.date().isoformat(),
        "cutoff": local.isoformat(),
        "rows": rows,
    }
