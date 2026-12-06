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
parity and southbound flows the same day (0); H.10 dollar rates weekly (7); SOFR and bills next
day (1). Local A-share and HK aggregates are known at each session's close.

Not built because the only source is AKShare (not a FinQc dependency): HSI dividend yield
(legulegu), Caixin PMI (Jin10), AH premium (Sina, history from 2026-07 only), LPR / benchmark
lending rates and RRR history. Northbound flows stopped being published in 2024-08.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache

import numpy as np
import pandas as pd

from finqc.features import pit
from finqc.features.macro_position import (
    MAX_AGE_DAYS,
    AlertRule,
    Anchor,
    Check,
    Context,
    Decomposition,
    Factor,
    FactorSet,
    Grade,
    Input,
    Known,
    MissingInput,
    Obs,
    Pillar,
    combine,
)

R = pit.Release
D0, D1 = R("D", 0), R("D", 1)

PEG_BAND_START = "2005-05-18"  # two-sided 7.75-7.85 Convertibility Undertakings in force
SOFR_START = "2018-04-03"  # first SOFR fixing; earlier USD short rate: 1-month bill


def _in(
    key: str,
    source: str,
    series: str,
    release: pit.Release,
    grade: Grade,
    note: str = "",
    *,
    column: str = "value",
    max_age: int | None = None,
    history_only: bool = False,
) -> Input:
    return Input(key, source, series, release, grade, column, note, max_age, history_only)


INPUTS: tuple[Input, ...] = (
    # China macro (Tushare); yoy rates are published values, not revised in practice
    _in("cn_cpi", "tushare", "cpi_yoy", R("M", 15), "B", "NBS CPI y/y via Tushare cn_cpi"),
    _in("cn_ppi", "tushare", "ppi_yoy", R("M", 15), "B", "NBS PPI y/y via Tushare cn_ppi"),
    _in("cn_pmi", "tushare", "pmi_mfg", R("M", 1), "B", "NBS manufacturing PMI, not revised"),
    _in("cn_m1", "tushare", "m1_yoy", R("M", 20), "B", "M1 definition widened from 2025-01"),
    _in("cn_m2", "tushare", "m2_yoy", R("M", 20), "B"),
    _in("cn_tsf_stock", "tushare", "tsf_stock", R("M", 20), "B",
        "TSF stock, CNY trn; December-only before 2015, definition jump in 2017-01"),
    _in("cn_tsf_flow", "tushare", "tsf_flow", R("M", 20), "B", "TSF monthly flow, CNY 100m"),
    _in("cn_gdp_cum", "tushare", "gdp_cum", R("Q", 25), "C",
        "nominal GDP year to date; benchmark revisions without vintages"),
    # China markets
    _in("cn_csi300_pe", "tushare", "csi300_pe_ttm", D1, "B",
        "CSI 300 PE TTM (Tushare index_dailybasic, 2005-04+)"),
    _in("cn_margin", "tushare", "margin_rzye", D1, "A", "SSE + SZSE financing balance, CNY"),
    _in("cn_cgb10", "eastmoney", "treasury_yields", D1, "A", column="cn10y"),
    _in("cn_ust10", "eastmoney", "treasury_yields", D1, "A", column="us10y"),
    _in("cn_fixing", "safe", "cny_fixing", D0, "A", "USD/CNY central parity (SAFE)"),
    _in("cnhk_usd_broad", "fred", "DTWEXBGS", R("D", 7), "A", "H.10 broad dollar, weekly",
        max_age=17),
    # Hong Kong
    _in("hk_hibor1m", "hkma", "hibor_1m", D0, "A", "HKMA 1-month HIBOR fixing"),
    _in("hk_aggbal", "hkma", "aggregate_balance", D0, "A", "closing aggregate balance, HKD m"),
    _in("hk_usdhkd", "hkma", "usdhkd", D0, "A", "HKMA closing rate, posted a few days late",
        max_age=14),
    _in("hk_sofr", "fred", "SOFR", D1, "A"),
    _in("hk_bill1m", "fred", "DGS1MO", D1, "A", "USD short rate before SOFR",
        history_only=True),
    _in("hk_bill3m", "fred", "DGS3MO", D1, "A", "fallback when DGS1MO is not stored",
        history_only=True),
    _in("hk_southbound", "eastmoney_hsgt", "southbound_net", D0, "A",
        "Connect southbound net buying, CNY m"),
)


# ---------------------------------------------------------------------------------------------
# Local market aggregates (read through finqc.features.pit; computed once per process)


@cache
def _cn_daily() -> pd.DataFrame:
    return pit.cn_market_daily()


@cache
def _hk_daily() -> pd.DataFrame:
    return pit.hk_market_daily()


def _local(frame: Callable[[], pd.DataFrame], column: str) -> Callable[[pd.Timestamp], Obs]:
    """Loader of one aggregate column, cut at the as-of day, known at each session's close."""

    def load(asof: pd.Timestamp) -> Obs:
        values = frame()[column].dropna()
        values = values[values.index <= pd.Timestamp(asof)]
        return Obs(values, pd.Series(values.index, index=values.index), "D")

    return load


LOADERS: dict[str, Callable[[pd.Timestamp], Obs]] = {
    "cn_breadth200": _local(_cn_daily, "breadth200"),
    "cn_turnover": _local(_cn_daily, "turnover"),
    "cn_circ_mv": _local(_cn_daily, "circ_mv"),
    "hk_breadth200": _local(_hk_daily, "breadth200"),
    "hk_turnover": _local(_hk_daily, "turnover"),
    "hk_mcap": _local(_hk_daily, "market_cap"),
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
    flow20 = ctx.known(ctx.obs("hk_southbound").rolling(20, "sum"))
    # CNY million over HKD market value: the currency gap (HKD/CNY ~1.1) is left in.
    return flow20 * 1e8 / ctx.known("hk_mcap")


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


_SPECS = {i.key: i for i in INPUTS}


def drop_stale_history(known: Known, keys: tuple[str, ...], period: str | None = None) -> Known:
    """Blank month-end history whose observation is older than the factor's staleness cap.

    `Context.known` carries the last value forward indefinitely, which would fill gaps in the
    history (annual-only PPI and M2 in the early 1990s, the empty 2017 of TSF growth) with
    copies of one old value. The cap and the period-end rule are those of the framework's
    staleness flag; the current (last) value is left for that flag to judge.
    """
    specs = [_SPECS[k] for k in keys if k in _SPECS and not _SPECS[k].history_only]
    local = [k for k in keys if k not in _SPECS]
    caps = [s.max_age for s in specs] + [MAX_AGE_DAYS["D"]] * len(local)
    periods = {s.release.period for s in specs} | ({"D"} if local else set())
    if period:
        periods.add(period)
        caps.append(MAX_AGE_DAYS[period])
    end = known.d
    if "M" in periods:
        end = end + pd.offsets.MonthEnd(0)
    if "Q" in periods:
        end = end + pd.offsets.QuarterEnd(0)
    age = (pd.Series(known.v.index, index=known.v.index) - end).dt.days
    old = (age > max(caps, default=MAX_AGE_DAYS["D"])).to_numpy(copy=True)
    old[-1] = False
    v, d = known.v.copy(), known.d.copy()
    v[old] = np.nan
    d[old] = pd.NaT
    return Known(v, d)


def F(
    id: str,
    version: str,
    pillar: str,
    label: str,
    unit: str,
    inputs: tuple[str, ...],
    compute: Callable[[Context], Known],
    **options: object,
) -> Factor:
    """A factor whose history skips data gaps (see `drop_stale_history`)."""
    period = options.get("period")

    def run(ctx: Context) -> Known:
        return drop_stale_history(compute(ctx), inputs, period if isinstance(period, str) else None)

    return Factor(id, version, pillar, label, unit, inputs, run, **options)  # type: ignore[arg-type]


FACTORS: tuple[Factor, ...] = (
    # --- cn_mkt: China markets (+ = hotter / dearer / more crowded)
    F("mp_cn_mkt_erp", "1", "cn_mkt", "沪深 300 股权溢价（1/PE − 中债 10Y）", "pp",
      ("cn_csi300_pe", "cn_cgb10"), _erp, direction=-1,
      note="Tushare index_dailybasic pe_ttm (2005-04+) and Eastmoney CGB 10Y; existing id "
           "cn_val_erp_dom@1 uses the CSI index PE (2011+). Record-low CGB yields make it look "
           "cheap while 1/PE alone is mid-range; PE TTM point-in-time not verifiable."),
    F("mp_cn_mkt_breadth200", "1", "cn_mkt", "全 A 站上 200 日线占比", "%",
      ("cn_breadth200",), _pct100("cn_breadth200"), anchor=Anchor(50.0, "一半个股"),
      decimals=1,
      note="Local Tushare full-A (2010+), adjusted closes, clean/exclusions applied; existing "
           "id cn_breadth200@1."),
    F("mp_cn_mkt_turnover", "1", "cn_mkt", "全 A 换手率（20 日均）", "%",
      ("cn_turnover",), _mean20_pct("cn_turnover"),
      note="Traded value / free-float market value per day, local full-A; drifts up "
           "structurally as the free float and retail share change."),
    F("mp_cn_mkt_margin", "1", "cn_mkt", "融资余额 / 流通市值", "%",
      ("cn_margin", "cn_circ_mv"), _cn_margin,
      note="Tushare margin (SSE + SZSE, 2010-03+) over local full-A free-float value."),
    # --- hk_fund: HKD funding and the peg (+ = tighter)
    F("mp_hk_fund_hibor_usd", "1", "hk_fund", "1M HIBOR − 美元短端利率", "pp",
      ("hk_hibor1m", "hk_sofr", "hk_bill1m"), _hibor_usd, anchor=Anchor(0.0, "无利差"),
      note="HKMA 1M HIBOR minus SOFR from 2018-04-03, the 1-month T-bill (DGS1MO, or DGS3MO "
           "when not stored) before: the splice and tenor mismatch are not adjusted. Negative "
           "= carry trade pushes HKD to the weak side. Part of hk_peg_state@1."),
    F("mp_hk_fund_usdhkd", "1", "hk_fund", "美元兑港元（7.75–7.85 区间）", "HKD",
      ("hk_usdhkd",), _usdhkd, direction=-1, anchor=Anchor(7.85, "弱方兑换保证"), decimals=4,
      note="HKMA closing rate since the two-sided band (2005-05-18). Near 7.85 = loose HKD "
           "liquidity (weak side); the HKMA then drains the aggregate balance. Part of "
           "hk_peg_state@1."),
    F("mp_hk_fund_aggbal_6m", "1", "hk_fund", "总结余 6 个月对数变化", "%",
      ("hk_aggbal",), lambda ctx: ctx.known(
          ctx.obs("hk_aggbal").map(np.log).diff(6).map(lambda s: s * 100.0)),
      direction=-1, decimals=1,
      note="HKMA closing aggregate balance (2002+). The level itself spans different regimes "
           "(before 2008-09, after 2022) and is not ranked."),
    F("mp_hk_fund_hibor_3m", "1", "hk_fund", "1M HIBOR 3 个月变化", "pp",
      ("hk_hibor1m",), lambda ctx: ctx.known(ctx.obs("hk_hibor1m").diff(3)),
      anchor=Anchor(0.0, "不变"),
      note="Funding can tighten fast while the level still looks loose (2022-06, 2026-11): "
           "read with mp_hk_fund_hibor_usd, not averaged away."),
    # --- hk_mkt: Hong Kong markets (+ = hotter)
    F("mp_hk_mkt_breadth200", "1", "hk_mkt", "港股前 200 大站上 200 日线占比", "%",
      ("hk_breadth200",), _pct100("hk_breadth200"), anchor=Anchor(50.0, "一半个股"),
      decimals=1,
      note="Local IndexOne HK data (2010+): top 200 by market value at the previous month "
           "end, adjusted closes. Moves with the HSI 200-day deviation (0.92), kept instead."),
    F("mp_hk_mkt_southbound", "1", "hk_mkt", "南向 20 日净买入 / 港股市值", "%",
      ("hk_southbound", "hk_mcap"), _southbound, decimals=3,
      note="Eastmoney Connect southbound net buying (2014-11+) over local HK market value; "
           "existing id hk_southbound@1. CNY over HKD, currency gap not removed."),
    F("mp_hk_mkt_turnover", "1", "hk_mkt", "港股换手率（20 日均）", "%",
      ("hk_turnover",), _mean20_pct("hk_turnover"), decimals=3,
      note="Volume × close over market value of tradable HK securities (local IndexOne, "
           "2010+). Not in the probe; added to give the pillar a crowding member."),
    # --- cn_macro: China macro and policy (checklist; + = hotter or tighter)
    F("mp_cn_macro_pmi", "1", "cn_macro", "官方制造业 PMI", "",
      ("cn_pmi",), _level("cn_pmi"), anchor=Anchor(50.0, "荣枯线"), decimals=1,
      note="NBS via Tushare (2005+), published on the month's last day."),
    F("mp_cn_macro_ppi", "1", "cn_macro", "PPI 同比", "%",
      ("cn_ppi",), _level("cn_ppi"), anchor=Anchor(0.0, "零"), decimals=1,
      note="NBS via Tushare (1990-12+). Oil-driven in 2026: read with CPI and credit."),
    F("mp_cn_macro_cpi", "1", "cn_macro", "CPI 同比", "%",
      ("cn_cpi",), _level("cn_cpi"), anchor=Anchor(2.0, "约 2% 目标"), decimals=1,
      note="NBS via Tushare (1990+). Target ~2% from 2025, 3% before (from memory, "
           "unverified)."),
    F("mp_cn_macro_m1m2", "1", "cn_macro", "M1 − M2 同比", "pp",
      ("cn_m1", "cn_m2"), _m1_m2, anchor=Anchor(0.0, "持平"), decimals=1,
      note="PBoC via Tushare. M1 widened from 2025-01 (personal demand deposits, payment "
           "reserves): a level break, not spliced. Kept instead of M1 growth (0.94)."),
    F("mp_cn_macro_tsf", "1", "cn_macro", "社融存量同比", "%",
      ("cn_tsf_stock", "cn_tsf_flow"), _tsf,
      note="PBoC via Tushare. 2017-01 definition jump bridged: direct growth from 2018-01, "
           "flow / earlier stock through 2016, 2017 empty; later widenings (2018, 2019) "
           "unadjusted. Kept instead of the credit impulse (0.86)."),
    F("mp_cn_macro_cgb10", "1", "cn_macro", "中债 10Y", "%",
      ("cn_cgb10",), _level("cn_cgb10"), decimals=2,
      note="Eastmoney CGB 10Y (2002+); existing id cn_rates_state@1. Shared with the ERP, "
           "r − g and the China–US spread: one fact counted in several rows."),
    F("mp_cn_macro_r_g", "1", "cn_macro", "r − g（中债 10Y − 名义 GDP 同比）", "pp",
      ("cn_cgb10", "cn_gdp_cum"), _r_minus_g, anchor=Anchor(0.0, "r = g"),
      note="Nominal GDP from year-to-date totals (Tushare cn_gdp); GDP is revised without "
           "vintages, so grade C."),
    F("mp_cn_macro_cn_us10", "1", "cn_macro", "中美 10Y 利差（中债 − 美债）", "pp",
      ("cn_cgb10", "cn_ust10"), _cn_us10,
      note="Both from the Eastmoney yield table. Transmission item: + = China rates high "
           "relative to US."),
    F("mp_cn_macro_cny_6m", "1", "cn_macro", "人民币中间价 6 个月变化（+ = 贬值）", "%",
      ("cn_fixing",), lambda ctx: ctx.known(ctx.obs("cn_fixing").pct(6)), direction=0,
      decimals=2,
      note="SAFE USD/CNY central parity (1994+; unified rate). Shown, not scored: "
           "depreciation is neither clearly hotter nor tighter."),
    F("mp_cn_macro_cny_usd_corr", "1", "cn_macro", "人民币中间价与美元周度相关（26 周）", "",
      ("cn_fixing", "cnhk_usd_broad"), _cny_dollar_corr, direction=0, decimals=2, period="W",
      note="Correlation of weekly log changes of the central parity and the broad dollar "
           "(DTWEXBGS, 2006+). Low = the fixing is managed against the dollar's moves "
           "(relationship break candidate; no frozen threshold yet)."),
)


# ---------------------------------------------------------------------------------------------
# Checklist items, alerts, decompositions, pillars


CHECKS: tuple[Check, ...] = (
    Check("mp_chk_cn_pmi_contraction", "官方制造业 PMI 低于 50", "mp_cn_macro_pmi", "<=", 49.95),
    Check("mp_chk_cn_cpi_low", "CPI 同比 ≤ 1%", "mp_cn_macro_cpi", "<=", 1.0),
    Check("mp_chk_cn_ppi_deflation", "PPI 同比 ≤ 0（工业通缩）", "mp_cn_macro_ppi", "<=", 0.0),
    Check("mp_chk_cn_m1_below_m2", "M1 增速低于 M2（货币活化不足）", "mp_cn_macro_m1m2", "<=", 0.0),
)

ALERTS: tuple[AlertRule, ...] = (
    AlertRule("mp_alert_hk_weak_side", "港元接近弱方兑换保证", "mp_hk_fund_usdhkd",
              (">=", 7.845), (">=", 7.835),
              note="HKMA buys HKD at 7.85, draining the aggregate balance (2018, 2022-23)."),
    AlertRule("mp_alert_hk_hibor_jump", "1M HIBOR 3 个月上升 ≥ 1pp", "mp_hk_fund_hibor_3m",
              (">=", 1.0), (">=", 0.5)),
    AlertRule("mp_alert_hk_carry", "HIBOR 低于美元利率 ≥ 1pp（套息压力）",
              "mp_hk_fund_hibor_usd", ("<=", -1.0), ("<=", -0.5)),
    AlertRule("mp_alert_cn_breadth_washout", "A 股宽度投降区（站上 200 日线 ≤ 15%）",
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
        note="Cheapness from a falling CGB yield and from a falling PE look the same in the "
             "premium; this table separates them.",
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
