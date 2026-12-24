"""China and Hong Kong factors of the macro position map (see finqc.features.macro_position).

Blocks follow docs/macro-position/cnhk_probe.md (§4, §7): China markets (`cn_mkt`), Hong Kong
funding and the peg (`hk_fund`) and Hong Kong markets (`hk_mkt`) move together enough to be
summarised as pillars; China macro and policy (`cn_macro`, internal correlation ~0.075) is a
checklist panel only. Near-duplicates found by the probe (3-month changes correlated above 0.8)
keep one member each: M1−M2 over M1, TSF growth over the credit impulse, CPI / PPI over the
FR007 real rates, the CSI 300 valuation over its 200-day deviation, HK breadth over the HSI
200-day deviation.

Publication rules (calendar days after the period ends; conservative where the schedule
varies): official PMI on the month's last day (1); CPI / PPI around the 9th–10th, later around
the Spring Festival (15); M1 / M2 / TSF between the 10th and 15th, not on a fixed day (20);
quarterly GDP within three weeks (25); Tushare index valuation, margin balances and Eastmoney
yields the next day (1); HKMA HIBOR fixings, aggregate balance and closing rates, SAFE's central
parity the same day and southbound flows that evening, after the close (0); H.10 dollar rates
weekly (7); SOFR and bills next day (1). Local A-share and HK aggregates are known at each
session's close.

Not built because the only source is AKShare (not a FinQc dependency): HSI dividend yield
(legulegu), Caixin PMI (Jin10), AH premium (Sina, history from 2026-07 only), LPR / benchmark
lending rates and RRR history. Northbound flows stopped being published in 2024-08.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd

from finqc.features import macro_inputs as mi
from finqc.features import pit
from finqc.features.macro_position import (
    AlertRule,
    Anchor,
    Check,
    Context,
    Decomposition,
    Factor,
    FactorSet,
    Input,
    Known,
    MarketColumn,
    MissingInput,
    Obs,
    Pillar,
    combine,
    stored,
)

R = pit.Release
D0, D1 = R("D", 0), R("D", 1)

PEG_BAND_START = "2005-05-18"  # two-sided 7.75-7.85 Convertibility Undertakings in force
SOFR_START = "2018-04-03"  # first SOFR fixing; earlier USD short rate: 1-month bill
# Southbound trades on every day both markets open; before, it also closed ahead of holidays.
SOUTHBOUND_CALENDAR_START = "2023-04-24"


_in = stored
INPUTS: tuple[Input, ...] = (
    # China macro (Tushare); yoy rates are published values, not revised in practice
    Input.of("cn_cpi", mi.CN_CPI, "B", "NBS CPI y/y via Tushare cn_cpi"),
    Input.of("cn_ppi", mi.CN_PPI, "B", "NBS PPI y/y via Tushare cn_ppi"),
    Input.of("cn_pmi", mi.CN_PMI, "B", "NBS manufacturing PMI, not revised"),
    Input.of("cn_m1", mi.CN_M1, "B", "M1 definition widened from 2025-01"),
    Input.of("cn_m2", mi.CN_M2, "B"),
    Input.of("cn_tsf_stock", mi.CN_TSF_STOCK, "B",
             "TSF stock, CNY trn; December-only before 2015, definition jump in 2017-01"),
    _in("cn_tsf_flow", "tushare", "tsf_flow", R("M", 20), "B", "TSF monthly flow, CNY 100m"),
    Input.of("cn_gdp_cum", mi.CN_GDP_YTD, "C",
             "nominal GDP year to date; benchmark revisions without vintages"),
    # China markets
    Input.of("cn_csi300_pe", mi.CSI300_PE, "B",
             "CSI 300 PE TTM (Tushare index_dailybasic, 2005-04+)"),
    Input.of("cn_margin", mi.CN_MARGIN, "A", "SSE + SZSE financing balance, CNY"),
    Input.of("cn_cgb10", mi.CGB10, "A"),
    Input.of("cn_ust10", mi.UST10_MATCHED, "A"),
    Input.of("cn_fixing", mi.CNY_FIXING, "A", "USD/CNY central parity (SAFE)"),
    Input.of("cnhk_usd_broad", mi.USD_BROAD, "B",
             "H.10 broad dollar, weekly; revised with trade weights", max_age=17),
    # Hong Kong
    Input.of("hk_hibor1m", mi.HIBOR_1M, "A", "HKMA 1-month HIBOR fixing"),
    _in("hk_aggbal", "hkma", "aggregate_balance", D0, "A", "closing aggregate balance, HKD m"),
    Input.of("hk_usdhkd", mi.USDHKD, "A", "H.10 noon rate, released weekly", max_age=17),
    Input.of("hk_sofr", mi.SOFR, "A"),
    _in("hk_bill1m", "fred", "DGS1MO", D1, "A", "USD short rate before SOFR",
        history_only=True),
    Input.of("hk_bill3m", mi.UST3M, "A", "fallback when DGS1MO is not stored",
             history_only=True),
    Input.of("hk_southbound", mi.SOUTHBOUND, "A",
        "Connect southbound net buying, HKD m throughout"),
)


# ---------------------------------------------------------------------------------------------
# Local market aggregates, computed once per report through finqc.features.pit.


LOADERS = {
    "cn_breadth200": MarketColumn("cn", "breadth200"),
    "cn_turnover": MarketColumn("cn", "turnover"),
    "cn_circ_mv": MarketColumn("cn", "circ_mv"),
    "hk_breadth200": MarketColumn("hk", "breadth200"),
    "hk_turnover": MarketColumn("hk", "turnover"),
    "hk_mcap": MarketColumn("hk", "market_cap"),
}


# ---------------------------------------------------------------------------------------------
# Observation helpers


def _plain(values: pd.Series) -> pd.Series:
    """A copy without `attrs` (pit attaches publication metadata that `pd.concat` compares)."""
    out = values.copy()
    out.attrs = {}
    return out


def weekly(obs: Obs) -> Obs:
    """Last observation of each week ending Friday, dated on that Friday.

    A week counts as published only once its Friday would be (Friday + the series' lag), so a
    partial week seen mid-week never stands in for the complete one: a run as of any day and a
    later run agree on what was known that day.
    """
    days = pd.DatetimeIndex(obs.values.index)
    week = days.to_period("W-FRI")
    dates = days.to_series()
    values = obs.values.groupby(week).last()
    last_pub = pd.DatetimeIndex(obs.pub.groupby(week).last().to_numpy())
    lag = last_pub - pd.DatetimeIndex(dates.groupby(week).last().to_numpy())
    index = pd.DatetimeIndex([p.end_time.normalize() for p in values.index])
    pub = pd.DatetimeIndex(np.maximum(last_pub.to_numpy(), (index + lag).to_numpy()))
    return Obs(pd.Series(values.to_numpy(), index=index), pd.Series(pub, index=index), "W")


def rolling_corr(a: Obs, b: Obs, weeks: int, min_weeks: int) -> Obs:
    """Rolling correlation of weekly log changes of two daily series."""
    wa, wb = weekly(a.map(np.log)), weekly(b.map(np.log))
    common = wa.values.index.intersection(wb.values.index)
    full = pd.date_range(common.min(), common.max(), freq="W-FRI")
    da = wa.values.reindex(full).diff()
    db = wb.values.reindex(full).diff()
    corr = da.rolling(weeks, min_periods=min_weeks).corr(db)
    corr = corr.reindex(common).dropna()
    pub = pd.concat([wa.pub.reindex(corr.index), wb.pub.reindex(corr.index)], axis=1).max(axis=1)
    return Obs(corr, pub, "W")


def tsf_growth(stock: Obs, flow: Obs) -> Obs:
    """Year-on-year growth of the TSF stock (%), bridged over the 2017-01 definition jump.

    From 2018-01: stock over the stock 12 months earlier (both on the new definition). Through
    2016-12: 12-month flow over the stock 12 months earlier, the stock log-interpolated between
    the published (December) points; the probe found this within 1.3pp on average of the direct
    growth where both exist. 2017 is left empty. Every value uses only stocks and flows that are
    published by the time the value itself is (a December stock comes out in January).
    """
    if stock.values.empty or flow.values.empty:
        return Obs(pd.Series(dtype=float), pd.Series(dtype="datetime64[ns]"), "M")
    start = min(stock.values.index.min(), flow.values.index.min())
    end = max(stock.values.index.max(), flow.values.index.max())
    months = pd.date_range(start, end, freq="MS")
    stk = _plain(stock.values).reindex(months) * 1e4  # CNY trn -> CNY 100m, the flow's unit
    flw = _plain(flow.values).reindex(months)
    direct = (stk / stk.shift(12) - 1.0) * 100.0
    interpolated = np.exp(np.log(stk).interpolate(limit_area="inside"))
    approx = flw.rolling(12, min_periods=12).sum() / interpolated.shift(12) * 100.0
    growth = pd.concat([approx[:"2016-12-31"], direct["2018-01-01":]]).dropna()
    pub = pd.Series(pit.published(pd.DatetimeIndex(growth.index), R("M", 20)), index=growth.index)
    # Never earlier than the inputs behind the value (same rule, but keep it explicit).
    later = pd.concat(
        [pub, stock.pub.reindex(growth.index), flow.pub.reindex(growth.index)], axis=1
    ).max(axis=1)
    return Obs(growth, later, "M")


def gdp_growth(cumulative: Obs) -> Obs:
    """Nominal GDP growth (%), single quarter over the same quarter a year earlier, from
    year-to-date totals."""
    cum = cumulative.values
    quarters = pd.DatetimeIndex(cum.index)
    previous = cum.groupby(quarters.year).shift(1)
    quarter = cum - previous
    first = quarters.quarter == 1
    quarter[first] = cum[first]
    values = quarter.dropna()
    return Obs(values, cumulative.pub.reindex(values.index), "Q").pct(12)


def usd_short_rate(ctx: Context) -> Obs:
    """SOFR from its start, the 1-month bill before (3-month bill if DGS1MO is not stored)."""
    try:
        bill = ctx.obs("hk_bill1m")
    except MissingInput:
        bill = ctx.obs("hk_bill3m")
    cut = pd.Timestamp(SOFR_START)
    old = _plain(bill.values[bill.values.index < cut])
    try:
        sofr = ctx.obs("hk_sofr")
    except MissingInput:  # as-of before SOFR existed
        return Obs(old, bill.pub.reindex(old.index), "D")
    new = _plain(sofr.values[sofr.values.index >= cut])
    values = pd.concat([old, new])
    pub = pd.concat([bill.pub.reindex(old.index), sofr.pub.reindex(new.index)])
    return Obs(values, pub, "D")


# ---------------------------------------------------------------------------------------------
# Factor computations


# Spreads of two series are taken on the grid (latest known value of each), not by pairing
# observation dates: pairing would depend on which observations happen to be published yet.


def _earnings_yield(ctx: Context) -> Known:
    return ctx.known(ctx.obs("cn_csi300_pe").map(lambda s: 100.0 / s[s > 0]))


def _erp(ctx: Context) -> Known:
    return _earnings_yield(ctx) - ctx.known("cn_cgb10")


def _cn_margin(ctx: Context) -> Known:
    # Same-day pairs only: the free-float value moves with prices every day.
    obs = combine(ctx.obs("cn_margin"), ctx.obs("cn_circ_mv"), lambda a, b: a / b * 100.0)
    return ctx.known(obs)


def _southbound(ctx: Context) -> Known:
    # HKD million over HKD market value. A day both markets traded without a stored flow leaves
    # the sums over it empty instead of stretching the window to an older day.
    flow = ctx.obs("hk_southbound")
    both = ctx.obs("hk_mcap").values.index.intersection(ctx.obs("cn_circ_mv").values.index)
    due = both[(both >= SOUTHBOUND_CALENDAR_START) & (both <= flow.values.index[-1])]
    flow20 = flow.map(lambda s: s.reindex(s.index.union(due)).rolling(20).sum())
    return ctx.known(flow20) * 1e8 / ctx.known("hk_mcap")


def _hibor_usd(ctx: Context) -> Known:
    return ctx.known("hk_hibor1m") - ctx.known(usd_short_rate(ctx))


def _usdhkd(ctx: Context) -> Known:
    return ctx.known(ctx.obs("hk_usdhkd").map(lambda s: s[s.index >= PEG_BAND_START]))


def _r_minus_g(ctx: Context) -> Known:
    return ctx.known("cn_cgb10") - ctx.known(gdp_growth(ctx.obs("cn_gdp_cum")))


def _cn_us10(ctx: Context) -> Known:
    return ctx.known("cn_cgb10") - ctx.known("cn_ust10")


def _cny_dollar_corr(ctx: Context) -> Known:
    return ctx.known(rolling_corr(ctx.obs("cn_fixing"), ctx.obs("cnhk_usd_broad"), 26, 20))


def _m1_m2(ctx: Context) -> Known:
    return ctx.known(combine(ctx.obs("cn_m1"), ctx.obs("cn_m2"), lambda a, b: a - b))


def _tsf(ctx: Context) -> Known:
    return ctx.known(tsf_growth(ctx.obs("cn_tsf_stock"), ctx.obs("cn_tsf_flow")))


def _pct100(key: str) -> Callable[[Context], Known]:
    return lambda ctx: ctx.known(ctx.obs(key).map(lambda s: s * 100.0))


def _mean20_pct(key: str) -> Callable[[Context], Known]:
    return lambda ctx: ctx.known(ctx.obs(key).rolling(20).map(lambda s: s * 100.0))


def _level(key: str) -> Callable[[Context], Known]:
    return lambda ctx: ctx.known(key)


F = Factor
FACTORS: tuple[Factor, ...] = (
    # --- cn_mkt: China markets (+ = hotter / dearer / more crowded)
    F("mp_cn_mkt_erp", "1", "cn_mkt", "沪深 300 股权溢价（1/PE − 中债 10Y）", "pp",
      ("cn_csi300_pe", "cn_cgb10"), _erp, direction=-1,
      note="国债收益率在历史低位时，溢价高不等于市盈率低，看构成表"),
    F("mp_cn_mkt_breadth200", "1", "cn_mkt", "全 A 站上 200 日线占比", "%",
      ("cn_breadth200",), _pct100("cn_breadth200"), anchor=Anchor(50.0, "一半个股"),
      decimals=1,
      note="按股票家数计，不按市值；2010 年起"),
    F("mp_cn_mkt_turnover", "1", "cn_mkt", "全 A 换手率（20 日均）", "%",
      ("cn_turnover",), _mean20_pct("cn_turnover"),
      note="成交额 ÷ 流通市值，2010 年起；流通股比例上升会抬高长期水平"),
    F("mp_cn_mkt_margin", "1", "cn_mkt", "融资余额 / 流通市值", "%",
      ("cn_margin", "cn_circ_mv"), _cn_margin,
      note="沪深两市融资余额，2010-03 起"),
    # --- hk_fund: HKD funding and the peg (+ = tighter)
    F("mp_hk_fund_hibor_usd", "1", "hk_fund", "1M HIBOR − 美元短端利率", "pp",
      ("hk_hibor1m", "hk_sofr", "hk_bill1m"), _hibor_usd, anchor=Anchor(0.0, "无利差"),
      note="美元端 2018-04 起为 SOFR，之前为 1 个月国库券，接缝未调整；负值时套息使港元偏向弱方"),
    F("mp_hk_fund_usdhkd", "2", "hk_fund", "美元兑港元（7.75–7.85 区间）", "HKD",
      ("hk_usdhkd",), _usdhkd, direction=-1, anchor=Anchor(7.85, "弱方兑换保证"), decimals=4,
      note="H.10 正午价，每周公布，2005-05 起；接近 7.85 为弱方，触及后金管局买入港元、总结余下降"),
    F("mp_hk_fund_aggbal_6m", "1", "hk_fund", "总结余 6 个月对数变化", "%",
      ("hk_aggbal",), lambda ctx: ctx.known(
          ctx.obs("hk_aggbal").map(np.log).diff(6).map(lambda s: s * 100.0)),
      direction=-1, decimals=1,
      note="2002 年起；2008 年前后和 2022 年后的水平不可比，所以只看变化"),
    F("mp_hk_fund_hibor_3m", "1", "hk_fund", "1M HIBOR 3 个月变化", "pp",
      ("hk_hibor1m",), lambda ctx: ctx.known(ctx.obs("hk_hibor1m").diff(3)),
      anchor=Anchor(0.0, "不变"),
      note="年末含跨年资金因素，1 月通常回落；水平仍松时也可能上升很快，与 HIBOR − 美元利率一起看"),
    # --- hk_mkt: Hong Kong markets (+ = hotter)
    F("mp_hk_mkt_breadth200", "1", "hk_mkt", "港股前 200 大站上 200 日线占比", "%",
      ("hk_breadth200",), _pct100("hk_breadth200"), anchor=Anchor(50.0, "一半个股"),
      decimals=1,
      note="按上月末市值取前 200 家，2010 年起"),
    F("mp_hk_mkt_southbound", "2", "hk_mkt", "南向 20 日净买入 / 港股市值", "%",
      ("hk_southbound", "hk_mcap", "cn_circ_mv"), _southbound, decimals=3,
      note="分母是本地市值，H 股按 A+H 总股本计，约为港交所口径的 1.3–1.65 倍，水平不可外比；2014-11 起"),
    F("mp_hk_mkt_turnover", "1", "hk_mkt", "港股换手率（20 日均）", "%",
      ("hk_turnover",), _mean20_pct("hk_turnover"), decimals=3,
      note="分母是本地市值，H 股按 A+H 总股本计，约为港交所口径的 1.3–1.65 倍，水平不可外比；2010 年起"),
    # --- cn_macro: China macro and policy (checklist; + = hotter or tighter)
    F("mp_cn_macro_pmi", "1", "cn_macro", "官方制造业 PMI", "",
      ("cn_pmi",), _level("cn_pmi"), anchor=Anchor(50.0, "荣枯线"), decimals=1,
      note="国家统计局，2005 年起"),
    F("mp_cn_macro_ppi", "1", "cn_macro", "PPI 同比", "%",
      ("cn_ppi",), _level("cn_ppi"), anchor=Anchor(0.0, "零"), decimals=1,
      note="国家统计局，1990-12 起；上游价格权重大，油价会带动，要和 CPI、信用一起看"),
    F("mp_cn_macro_cpi", "1", "cn_macro", "CPI 同比", "%",
      ("cn_cpi",), _level("cn_cpi"), anchor=Anchor(2.0, "约 2% 目标"), decimals=1,
      note="国家统计局，1990 年起；政府目标 2025 年起约 2%，之前多为约 3%"),
    F("mp_cn_macro_m1m2", "1", "cn_macro", "M1 − M2 同比", "pp",
      ("cn_m1", "cn_m2"), _m1_m2, anchor=Anchor(0.0, "持平"), decimals=1,
      note="M1 自 2025-01 起按新口径公布（加入个人活期存款和支付机构备付金），所存序列从 2024-12 起为新口径；"
           "前后水平不可比，未拼接"),
    F("mp_cn_macro_tsf", "1", "cn_macro", "社融存量同比", "%",
      ("cn_tsf_stock", "cn_tsf_flow"), _tsf,
      note="2018 年起为存量直接同比，2016 年及以前按流量 ÷ 上年存量，2017 年口径跳变留空；"
           "2018、2019 年的扩口径已回溯到 2017-01"),
    F("mp_cn_macro_cgb10", "1", "cn_macro", "中债 10Y", "%",
      ("cn_cgb10",), _level("cn_cgb10"), decimals=2,
      note="2002 年起；股权溢价、r − g、中美利差都含它，同一件事会在几行里出现"),
    F("mp_cn_macro_r_g", "1", "cn_macro", "r − g（中债 10Y − 名义 GDP 同比）", "pp",
      ("cn_cgb10", "cn_gdp_cum"), _r_minus_g, anchor=Anchor(0.0, "r = g"),
      note="名义 GDP 由累计值换算单季同比；GDP 会修订且没有历史版本，所以是 C 级"),
    F("mp_cn_macro_cn_us10", "1", "cn_macro", "中美 10Y 利差（中债 − 美债）", "pp",
      ("cn_cgb10", "cn_ust10"), _cn_us10,
      note="正值 = 中国利率高于美国"),
    F("mp_cn_macro_cny_6m", "1", "cn_macro", "人民币中间价 6 个月变化（+ = 贬值）", "%",
      ("cn_fixing",), lambda ctx: ctx.known(ctx.obs("cn_fixing").pct(6)), direction=0,
      decimals=2,
      note="1994 年起；只展示，贬值本身不等于偏热或偏紧"),
    F("mp_cn_macro_cny_usd_corr", "2", "cn_macro", "人民币中间价与美元周度相关（26 周）", "",
      ("cn_fixing", "cnhk_usd_broad"), _cny_dollar_corr, direction=0, decimals=2, period="W",
      headline=False,
      note="低 = 中间价没有跟随美元波动；26 周相关的样本误差约 ±0.2，即期汇率的相关可能正常"),
)


# ---------------------------------------------------------------------------------------------
# Checklist items, alerts, decompositions, pillars


CHECKS: tuple[Check, ...] = (
    Check("mp_chk_cn_pmi_contraction", "官方制造业 PMI 低于 50", "mp_cn_macro_pmi", "<=", 49.95),
    Check("mp_chk_cn_cpi_low", "CPI 同比 ≤ 1%", "mp_cn_macro_cpi", "<=", 1.0),
    Check("mp_chk_cn_ppi_deflation", "PPI 同比 ≤ 0（工业通缩）", "mp_cn_macro_ppi", "<=", 0.0),
    Check("mp_chk_cn_m1_below_m2", "M1 增速低于 M2", "mp_cn_macro_m1m2", "<=", 0.0),
)

ALERTS: tuple[AlertRule, ...] = (
    AlertRule("mp_alert_hk_weak_side", "港元接近弱方兑换保证", "mp_hk_fund_usdhkd",
              (">=", 7.845), (">=", 7.835),
              note="金管局在 7.85 买入港元，总结余随之下降"),
    AlertRule("mp_alert_hk_hibor_jump", "1M HIBOR 3 个月上升 ≥ 1pp", "mp_hk_fund_hibor_3m",
              (">=", 1.0), (">=", 0.5), note="年末含跨年资金因素，1 月通常回落"),
    AlertRule("mp_alert_hk_carry", "HIBOR 低于美元利率 ≥ 1pp（套息压力）",
              "mp_hk_fund_hibor_usd", ("<=", -1.0), ("<=", -0.5)),
    AlertRule("mp_alert_cn_breadth_washout", "A 股宽度极低（站上 200 日线 ≤ 15%）",
              "mp_cn_mkt_breadth200", ("<=", 15.0), ("<=", 25.0)),
)


def _value_at(known: Known, when: pd.Timestamp) -> float:
    part = known.v[known.v.index <= when].dropna()
    return float(part.iloc[-1]) if len(part) else float("nan")


def erp_decomposition(ctx: Context) -> Decomposition:
    """CSI 300 equity premium = earnings yield − CGB 10Y, now and 3 / 12 months earlier."""
    ey, cgb = _earnings_yield(ctx), ctx.known("cn_cgb10")
    erp = ey - cgb
    rows: list[list[object]] = []
    for name, months in (("现在", 0), ("3 个月前", 3), ("12 个月前", 12)):
        when = ctx.asof - pd.DateOffset(months=months)
        rows.append([name] + [round(_value_at(k, when), 2) for k in (ey, cgb, erp)])
    return Decomposition(
        "mp_cn_erp_parts", "沪深 300 股权溢价的构成", ["时点", "盈利收益率 %", "中债 10Y %",
                                                      "股权溢价 pp"], rows,
        note="国债收益率下降和市盈率下降都会让溢价变高，这张表把两者分开。",
    )


PILLARS: dict[str, Pillar] = {
    "cn_mkt": Pillar("cn_mkt", "中国市场", "pillar", "偏热", "偏冷", region="cn"),
    "hk_fund": Pillar("hk_fund", "香港资金与联系汇率", "pillar", "偏紧", "偏松", region="hk"),
    "hk_mkt": Pillar("hk_mkt", "香港市场", "pillar", "偏热", "偏冷", region="hk"),
    "cn_macro": Pillar("cn_macro", "中国宏观与政策", "checklist", "偏热/偏紧", "偏冷/偏松",
                       region="cn"),
}

FACTOR_SET = FactorSet(
    inputs=INPUTS,
    factors=FACTORS,
    checks=CHECKS,
    alerts=ALERTS,
    decompositions=(erp_decomposition,),
    pillars=PILLARS,
    loaders=LOADERS,
)
