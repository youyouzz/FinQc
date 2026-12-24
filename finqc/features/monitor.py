"""Forward-only observation panels for long-horizon research (monitor@4).

Series shared with other panels come from `finqc.features.macro_inputs`.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from finqc.features import instruments, pit
from finqc.features import macro_inputs as mi
from finqc.features.basic_stats import (
    midrank_percentile,
    percent_change,
    relative_change,
)

VERSION = "monitor@4"
R = pit.Release
DAY = mi.D1
H10 = mi.H10
QUARTER = R("Q", 60)


@dataclass(frozen=True)
class Series:
    label: str
    code: str
    release: R
    unit: str = "%"
    source: str = "fred"
    column: str = "value"
    yoy: bool = False

    @property
    def key(self) -> str:
        return f"{self.source}/{self.code}/{self.column}"

    @classmethod
    def of(
        cls, raw: mi.Raw, label: str, unit: str | None = None, yoy: bool = False
    ) -> Series:
        """A shared series; its display unit defaults to the stored unit, "%" for y/y."""
        unit = unit if unit is not None else "%" if yoy else raw.unit
        return cls(label, raw.series, raw.release, unit, raw.source, raw.column, yoy)

    def read(self, when: datetime, root: Path) -> pd.Series:
        return pit.released(
            self.source, self.code, self.release, when, self.column, root=root
        )


CNY = Series.of(mi.USDCNY, "美元兑人民币")
HKD = Series("美元兑港元", "DEXHKUS", H10, "HKD/USD")
CREDIT = Series.of(mi.HY_OAS, "美高收益债利差")
BILL = Series.of(mi.UST3M, "美债 3 月")
PINK_SHEET = tuple(
    Series.of(mi.pink_sheet(column, "美元/" + unit), label)
    for column, label, unit in (
        ("aluminum", "铝", "吨"),
        ("copper", "铜", "吨"),
        ("nickel", "镍", "吨"),
        ("zinc", "锌", "吨"),
        ("tin", "锡", "吨"),
        ("iron_ore", "铁矿石 CFR", "dmtu"),
        ("brent", "布伦特", "桶"),
        ("coal_au", "澳大利亚煤", "吨"),
        ("gas_us", "美国天然气", "MMBtu"),
        ("gas_eu", "欧洲天然气", "MMBtu"),
        ("gold", "黄金", "金衡盎司"),
        ("silver", "白银", "金衡盎司"),
        ("maize", "玉米", "吨"),
        ("wheat", "美国硬红冬麦", "吨"),
        ("soybeans", "大豆", "吨"),
    )
)
WEEKLY = (
    BILL,
    Series.of(mi.UST10, "美债 10 年"),
    Series.of(mi.TIPS10, "美债 10 年实际"),
    CREDIT,
    CNY,
    HKD,
    Series.of(mi.BRENT, "布伦特现货"),
    *PINK_SHEET,
    Series("沪深 300", "000300", DAY, "点", "csindex", "close"),
    Series.of(mi.CSI300_PE, "沪深 300 PE TTM"),
    Series.of(mi.US_CAPE, "美国 Shiller CAPE"),
)
MONTHLY = (
    Series.of(mi.US_CPI, "美国 CPI 同比", yoy=True),
    Series("美国失业率", "UNRATE", R("M", 7)),
    Series.of(mi.US_PAYROLLS, "美国非农就业同比", yoy=True),
    Series("美国实际可支配收入同比", "DSPIC96", R("M", 31), yoy=True),
    Series("美国实际消费同比", "PCEC96", R("M", 31), yoy=True),
    Series.of(mi.US_M2, "美国 M2 同比", yoy=True),
    Series("非农企业劳动份额", "PRS85006173", QUARTER, "2017=100"),
    Series("非农企业每小时产出同比", "OPHNFB", QUARTER, yoy=True),
    Series("美国全职实际周薪中位数同比", "LES1252881600Q", R("Q", 35), yoy=True),
    Series("美国名义 GDP 同比", "GDP", QUARTER, yoy=True),
    Series("美国实际 GDP 同比", "GDPC1", QUARTER, yoy=True),
    Series("美国 M2 流通速度", "M2V", QUARTER, "次/年"),
    Series("美国家庭还本付息/可支配收入", "TDSP", R("Q", 80)),
    Series("美国银行信用卡贷款逾期率", "DRCCLACBS", QUARTER),
    Series.of(mi.US_DEBT_GDP, "联邦债务/GDP"),
    Series.of(mi.US_NET_LENDING, "美国政府净贷出（负为净借入）"),
    Series.of(mi.US_INTEREST, "美国联邦利息支出"),
    Series.of(mi.CN_CPI, "中国 CPI 同比"),
    Series.of(mi.CN_PPI, "中国 PPI 同比"),
    Series.of(mi.CN_PMI, "中国制造业 PMI"),
    Series.of(mi.CN_M2, "中国 M2 同比"),
    Series.of(mi.CN_TSF_STOCK, "社融存量同比", yoy=True),
    Series.of(mi.EA_HICP, "欧元区 HICP 同比"),
    Series.of(mi.EA_UNEMP, "欧元区失业率"),
    Series.of(mi.JP_CPI, "日本 CPI 同比"),
    Series.of(mi.JP_UNEMP, "日本失业率"),
    Series.of(mi.UK_CPI, "英国 CPI 同比"),
    Series.of(mi.UK_UNEMP, "英国失业率"),
)


def fx(when: datetime, root: Path) -> tuple[str, float]:
    """CNY/HKD from a common H.10 day, never a mix of unrelated closing dates."""
    yuan, dollars = CNY.read(when, root), HKD.read(when, root)
    quotes = (yuan[yuan > 0] / dollars[dollars > 0]).dropna()
    if quotes.empty or (when.date() - quotes.index[-1].date()).days > 17:
        raise ValueError("no recent matched FX fixing")
    return quotes.index[-1].date().isoformat(), float(quotes.iloc[-1])


def percentile(values: pd.Series, minimum: int) -> float | None:
    if len(values) <= minimum or not values.iloc[-1] > 0:
        return None
    history = values.iloc[:-1].dropna()
    history = history[history > 0]
    if len(history) < minimum:
        return None
    return midrank_percentile(history.to_numpy(), float(values.iloc[-1]))


def max_age(rule: pit.Release) -> int:
    """Publication lag plus the normal interval to the next observation and a buffer."""
    return rule.lag_days + {"D": 10, "W": 14, "M": 45, "Q": 110}[rule.period]


def macro_panel(specs: Iterable[Series], when: datetime, root: Path) -> dict[str, dict]:
    result = {}
    pink_sheet = None
    for spec in specs:
        row: dict[str, Any] = {"label": spec.label, "unit": spec.unit}
        result[spec.key] = row
        try:
            if spec.source == "worldbank" and spec.code == "cmo":
                if pink_sheet is None:
                    pink_sheet = pit.released_frame(
                        spec.source, spec.code, spec.release, when, root=root
                    )
                values = pink_sheet[spec.column].dropna()
            else:
                values = spec.read(when, root)
        except (FileNotFoundError, KeyError):
            continue
        if values.empty:
            continue
        day = values.index[-1]
        row.update(
            day=str(day.date()),
            vintage=values.attrs["vintage"],
            stale=pit.stale_on(
                day.date(),
                when.date(),
                max_age(spec.release),
                spec.release.period,
            ),
        )
        value = float(values.iloc[-1])
        if spec.yoy:
            prior = values.get(day - pd.DateOffset(years=1))
            yoy = None if prior is None else percent_change(value, prior)
            if yoy is None:
                continue
            value = yoy
        row["value"] = value
        if spec.source == "worldbank" and spec.code == "cmo":
            for key, months in (("mom", 1), ("yoy", 12)):
                base = values.get(day - pd.DateOffset(months=months))
                change = None if base is None else relative_change(value, base)
                if change is not None:
                    row[key] = change
        if spec.unit == "倍":
            row["rank"] = percentile(values, 60 if spec.release.period == "M" else 488)
            row["start"] = str(values.index[0].date())
    return result


def _ratio(a: float, b: float) -> float | None:
    return float(a / b) if math.isfinite(a) and math.isfinite(b) and b > 0 else None


def company(history: pd.DataFrame, quote: pd.Series, currency: str) -> dict:
    """TTM statements available by the price date. Never pair non-matching currencies."""
    rows = history[
        (history.source_id == quote.source_id)
        & (history.available_date <= quote.session)
        & (history.period_end < quote.session)
    ].sort_values("period_end")
    if rows.empty:
        return {}
    f = rows.iloc[-1]
    out = {
        "period": str(f.period_end.date()),
        "available": str(f.available_date.date()),
        "currency": f.currency,
        "vintage": history.attrs["vintage"],
    }
    if (
        pd.isna(f.currency)
        or f.currency != currency
        or (quote.session - f.period_end).days > 200
    ):
        out["warning"] = "财报币种不匹配或期末超过 200 天"
        return out
    for key in ("revenue", "net_income", "free_cash_flow", "total_debt", "cash"):
        if math.isfinite(f[key]):
            out[key] = float(f[key])
    out.update(
        pe=_ratio(quote.market_cap, f.net_income),
        fcf_yield=_ratio(f.free_cash_flow, quote.market_cap),
        roe=_ratio(f.net_income, f.book_equity),
        gross_margin=_ratio(f.gross_profit, f.revenue)
        if f.gross_profit not in (0, f.revenue)
        else None,
    )
    investment = f.operating_cash_flow - f.free_cash_flow
    if math.isfinite(investment) and investment >= 0 and f.operating_cash_flow != 0:
        out["investment_proxy"] = float(investment)
    prior = rows[
        (rows.period_end - (f.period_end - pd.DateOffset(years=1))).abs()
        <= pd.Timedelta(days=35)
    ]
    if not prior.empty and prior.iloc[-1].currency == currency:
        for key in ("shares", "revenue", "net_income", "free_cash_flow"):
            change = _ratio(f[key], prior.iloc[-1][key])
            if change is not None:
                out[key + "_growth"] = change - 1
    return out


def prices_panel(
    groups: dict[str, dict[str, str]],
    when: datetime,
    root: Path,
    *,
    financials: bool = True,
) -> dict:
    """One row per symbol, queried once. `group` is the first group listing the symbol and
    its name comes from there; `groups` lists every group in order (see `instruments`)."""
    rows: dict[str, dict[str, Any]] = {}
    for group, members in groups.items():
        for s, name in members.items():
            row = rows.setdefault(s, {"name": name, "group": group, "groups": []})
            if group not in row["groups"]:
                row["groups"].append(group)
    funds = instruments.fund_symbols()
    for market, ends, currency in (
        ("us", (".US",), "USD"),
        ("hk", (".HK",), "HKD"),
        ("cn", (".SH", ".SZ", ".BJ"), "CNY"),
    ):
        symbols = [s for s in rows if s.endswith(ends)]
        if not symbols:
            continue
        try:
            prices = pit.watch_prices(market, symbols, when, root=root)
        except FileNotFoundError:
            continue
        statements = None
        if financials and market != "cn" and not prices.empty and set(symbols) - funds:
            ids = prices.loc[~prices.symbol.isin(funds), "source_id"].unique().tolist()
            try:
                statements = (
                    pit.fundamentals(
                        market,
                        vintage=when,
                        root=root,
                        source_ids=ids,
                        availability=pit.CONSERVATIVE,
                    )
                    if ids
                    else None
                )
            except FileNotFoundError:
                pass
        for symbol, frame in prices.groupby("symbol"):
            q = frame.iloc[-1]
            adj = frame.adjusted
            row = rows[str(symbol)]
            row.update(
                day=str(q.session.date()),
                start=str(frame.session.iloc[0].date()),
                clean=prices.attrs["clean"],
                currency=currency,
                price=float(q.close),
                stale=pit.stale_on(q.session.date(), when.date(), 7),
                drawdown=float(q.adjusted / adj.max() - 1),
            )
            if market != "cn":
                row["source_id"] = str(q.source_id)
            for days, key in ((5, "week"), (20, "twenty")):
                if len(adj) > days:
                    row[key] = float(q.adjusted / adj.iloc[-days - 1] - 1)
                    row[key + "_start"] = str(frame.session.iloc[-days - 1].date())
            if symbol in funds:
                continue
            if market == "cn":
                row.update(
                    pe=float(q.pe) if q.pe > 0 else None, rank=percentile(frame.pe, 488)
                )
            elif statements is not None:
                row["statement"] = company(statements, q, currency)
                row["pe"] = row["statement"].get("pe")
    return rows


def weekly_valuations(prices: dict, previous: dict) -> dict:
    """Keep one actually observed positive PE per quote week, excluding this week from its rank.

    Financials vendors restate history. A long history downloaded today cannot substitute
    for ratios that were available then. Ticker re-use starts a new series.
    """
    history = dict(previous)
    for row in prices.values():
        if "source_id" not in row or row["stale"] or (row.get("pe") or 0) <= 0:
            continue
        source = row["source_id"]
        week = pd.Timestamp(row["day"]).strftime("%G-W%V")
        earlier = {w: v for w, v in history.get(source, {}).items() if w < week}
        observations = list(earlier.values())
        row["pe_weeks"] = len(observations)
        row["rank"] = percentile(pd.Series([*observations, row["pe"]]), 52)
        history[source] = earlier | {week: row["pe"]}
    return history
