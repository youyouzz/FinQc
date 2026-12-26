"""US, dollar, commodity and gold factors of the macro position map.

Pillars follow docs/macro-position/audit_design.md §A.2: four summarisable US pillars (`inf`,
`gro`, `cred`, `val`) and three checklist panels (`pol`, `liq`, `cmd`). `ev` holds the readings
that passed a preregistered holdout (trend states); reports keep them apart from description.

`pol` (policy and real rates) was a pillar until 2026-12-10. Its scored members do not move
together: on month ends since 1990 the oriented 3-month changes average a Spearman correlation
of −0.06 (−0.12 since 2012), because the market-priced path (2Y − EFFR) and the inverted curve
(10Y − 3M) share the short rate with opposite signs (correlation of levels −0.66), and the path
also runs against the real funds rate (−0.51). The first eigenvalue beats its null only through
that opposition (members load with mixed signs), so by the co-movement rule
(docs/macro-position/cnhk_probe.md D1, sign check in notebooks/macro_position_coherence.py) it
is a checklist. Members, directions and versions are unchanged.

Publication rules (calendar days after the period ends; conservative where the schedule varies):
daily FRED market series next day; weekly claims Thursday after the week (5 days); H.4.1
balance sheet two days after its Wednesday in Shanghai, later around US holidays (`_h41`);
overnight reverse repos the next day; CPI ~15 days; PCE from 22 days; payrolls / unemployment / Sahm the
first Friday (7 days); Michigan final at month end; Cleveland Fed model series at month end;
BIS effective exchange rates from mid-month (22); World Bank Pink Sheet ~5 days; HLW ~150 days after
the quarter (2026Q2 came out 11-27); DKW updated monthly about 24 days late; Kim–Wright ~1 week
late; the loan officer survey from 3 days after its month (October 2026 came out on 11-02 in
Washington, 11-03 in Shanghai); national accounts from 28 days after the quarter (2026Q3 on 10-29),
then two revisions a month apart. The tables on these two only use versions fetched by the as-of day.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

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
    dash_note,
    kchange,
    kcoalesce,
    midrank_percentile,
    one_decimal,
    three_year_range,
)

R = pit.Release


def _fred(
    key: str, series: str, release: pit.Release, grade: str, note: str = "", max_age: int | None = None
) -> Input:
    return Input(key, "fred", series, release, grade, note=note, max_age_days=max_age)  # type: ignore[arg-type]


D1 = R("D", 1)
DKW = R("D", 24)  # the November file was out by 12-24
INPUTS: tuple[Input, ...] = (
    # policy and rates
    Input.of("tar_u", mi.FED_TARGET_UPPER, "A"),
    Input.of("tar_l", mi.FED_TARGET_LOWER, "A"),
    Input.of("tar", mi.FED_TARGET, "A", "point target, discontinued 2008-12", history_only=True),
    Input.of("ff_m", mi.FED_FUNDS_M, "A"),
    _fred("effr", "DFF", D1, "A"),
    Input.of("dgs2", mi.UST2, "A"),
    Input.of("dgs10", mi.UST10, "A"),
    Input.of("tips10", mi.TIPS10, "A"),
    _fred("curve", "T10Y3M", D1, "A"),
    _fred("be5y5y", "T5YIFR", D1, "A"),
    _fred("kw_tp", "THREEFYTP10", R("D", 7), "C", "Kim–Wright model, re-estimated"),
    _fred("sep_lr", "FEDTARMDLR", D1, "B", "SEP longer-run median (quarterly meetings)",
          max_age=100),
    _fred("exp10", "EXPINF10YR", R("M", 0), "B", "Cleveland Fed model; ALFRED shows few revisions"),
    _fred("clev_real10", "REAINTRATREARAT10Y", R("M", 0), "B"),
    Input("hlw", "hlw", "estimates", R("Q", 150), "C", column="rstar", max_age_days=330,
          note="NY Fed HLW r*, one-sided but re-estimated each release"),
    Input("lm", "lm", "estimates", R("Q", 90), "C", column="rstar", max_age_days=330,
          note="Richmond Fed Lubik–Matthes r* (median)"),
    Input("dkw_rshort", "dkw", "updates", DKW, "C", column="rshort10", max_age_days=75),
    Input("dkw_rtp", "dkw", "updates", DKW, "C", column="rtp10", max_age_days=75),
    Input("dkw_liq", "dkw", "updates", DKW, "C", column="liq10", max_age_days=75),
    Input("dkw_expinf", "dkw", "updates", DKW, "C", column="expinf10", max_age_days=75),
    Input("dkw_irp", "dkw", "updates", DKW, "C", column="irp10", max_age_days=75),
    Input("dkw_nom", "dkw", "updates", DKW, "C", column="nominal10", max_age_days=75),
    Input("dkw_ic", "dkw", "updates", DKW, "C", column="ic10", max_age_days=75),
    Input("gsw_tips10", "gsw", "tips", R("D", 7), "B", column="tips10",
          note="Fed Board GSW fitted TIPS par yield, 1999+"),
    # inflation
    Input.of("cpi", mi.US_CPI, "B"),
    Input.of("core_cpi", mi.US_CORE_CPI, "B"),
    _fred("core_pce", "PCEPILFE", R("M", 22), "B"),
    _fred("mich", "MICH", R("M", 1), "B"),
    # growth and labour
    _fred("sahm", "SAHMREALTIME", R("M", 7), "B", "built from real-time unemployment"),
    _fred("claims", "ICSA", R("W", 5), "B"),
    Input.of("payems", mi.US_PAYROLLS, "B", "history is revised data"),
    _fred("cfnai", "CFNAIMA3", R("M", 25), "B", "history is revised data"),
    _fred("indpro", "INDPRO", R("M", 16), "B", "history is revised data"),
    # credit and stress
    _fred("dbaa", "DBAA", D1, "A"),
    _fred("dgs30", "DGS30", D1, "A",
          "discontinued 2002-02-18 to 2006-02-09; FRED still has values, source not stated"),
    _fred("baa", "BAA", R("M", 1), "A"),
    Input.of("hy", mi.HY_OAS, "B", "FRED keeps only the latest three years"),
    _fred("vix", "VIXCLS", D1, "A"),
    _fred("vix3m", "VXVCLS", D1, "A"),
    _fred("nfci", "NFCI", R("W", 5), "B", "Chicago Fed NFCI, revised weekly"),
    # dollar, liquidity, funding
    Input.of("usd", mi.USD_BROAD, "B", "H.10 broad dollar, weekly; revised with trade weights",
             max_age=17),
    _fred("usd_reer", "RBUSBIS", R("M", 22), "B", "BIS real broad index, revised slightly"),
    Input.of("usdjpy", mi.USDJPY, "A", "H.10 noon rate, released weekly", max_age=17),
    Input.of("usdcny", mi.CNY_FIXING, "A", "central parity, beside the dollar alert only"),
    Input.of("sofr", mi.SOFR, "A"),
    _fred("iorb", "IORB", D1, "A"),
    _fred("walcl", "WALCL", R("D", 2), "A", "holiday weeks come later: read through `_h41`"),
    _fred("tga", "WDTGAL", R("D", 2), "A", "Wednesday level, as WALCL; WTREGEN is a weekly average"),
    _fred("rrp", "RRPONTSYD", D1, "A"),  # early afternoon in New York
    # commodities and gold
    Input.of("brent", mi.BRENT, "A", "EIA spot, released weekly"),
    _fred("gvz", "GVZCLS", D1, "A"),
    Input.of("wb_gold", mi.WB_GOLD, "A", "World Bank Pink Sheet monthly average (LBMA)"),
    Input.of("cape", mi.US_CAPE, "B", "Shiller CAPE; last rows revise (earnings lag, CPI estimate)"),
    # bank lending and investment: read by two decomposition tables, not by any factor
    *(Input(f"sloos_{c}", "sloos", "ci_loans", R("M", 3), "B", column=c, max_age_days=110)
      for c in ("tighter_large", "tighter_small", "demand_large", "demand_small")),
    *(Input(f"bea_{c}", "bea", "fixed_investment", R("Q", 28), "B", column=c, max_age_days=140)
      for c in ("nonres", "info_equip", "software", "info", "gdp")),
)


LOADERS = {"spy": MarketColumn("us", "SPY.US"), "gld": MarketColumn("us", "GLD.US")}


# ---------------------------------------------------------------------------------------------
# Building blocks


def ff_mid(ctx: Context, months_back: int = 0) -> Known:
    """Fed funds target midpoint: range midpoint from 2008-12, point target 1982–2008, monthly
    effective rate before that."""
    mid = (ctx.known("tar_u", months_back) + ctx.known("tar_l", months_back)) / 2.0
    return kcoalesce(mid, ctx.known("tar", months_back), ctx.known("ff_m", months_back))


def real10_proxy(ctx: Context) -> Known:
    """10Y nominal minus Cleveland Fed 10Y expected inflation (one definition since 1982)."""
    return ctx.known("dgs10") - ctx.known("exp10")


def baa_spread(ctx: Context) -> Known:
    """Moody's BAA minus the 30Y Treasury: both long, so the curve's slope stays out of it."""
    monthly = combine(ctx.obs("baa"), ctx.obs("dgs30").monthly("mean"), lambda a, b: a - b)
    return kcoalesce(ctx.known("dbaa") - ctx.known("dgs30"), ctx.known(monthly))


FEDERAL_HOLIDAYS = USFederalHolidayCalendar().holidays("2002-01-01", "2040-12-31")
#: Days without an H.4.1. The Board also skipped the working days beside Christmas in 2020, 2025
#: and 2026, so they never count; its calendar lists no release for the week of 2025-01-08, whose
#: figures therefore wait for the next one, on 01-16.
NO_H41 = FEDERAL_HOLIDAYS.union(pd.DatetimeIndex(
    [f"{year}-12-{day}" for year in range(2002, 2041) for day in (24, 26)])
).union(pd.bdate_range("2025-01-09", "2025-01-15"))


def _business_day(days: pd.DatetimeIndex, roll: str, closed: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """Each day itself, or the nearest open day in the `roll` direction ("forward", "backward")."""
    held = np.busday_offset(days.to_numpy().astype("datetime64[D]"), 0, roll=roll,  # type: ignore[call-overload]
                            holidays=closed.to_numpy().astype("datetime64[D]"))
    return pd.DatetimeIndex(held).as_unit(days.unit)


def _h41(ctx: Context, key: str) -> Obs:
    """A Wednesday figure of the H.4.1 with the Shanghai day it could first be read.

    The release is on Thursday at 16:30 in New York, or on the next business day after a holiday,
    which is the following morning in Shanghai. Checked against the 469 release days the Board's
    calendar lists for 2017–2022 and 2025–2027: never early, and a day late once (2019-12-26).
    Other years rest on the rule alone; an unscheduled closure there would go unnoticed."""
    obs = ctx.obs(key)
    out = _business_day(obs.values.index + pd.Timedelta(days=1), "forward", NO_H41)
    return Obs(obs.values, pd.Series(out + pd.Timedelta(days=1), index=obs.values.index), "W")


def _repos_on(ctx: Context, weeks: pd.DatetimeIndex) -> Obs:
    """Overnight reverse repos outstanding on each Wednesday, $bn.

    On a federal holiday there is no operation and the balance of the business day before is still
    out. Any other Wednesday without a figure is a gap in the data and stays empty. Before the
    daily facility (2013-09-23) an empty business day had no operation: zero."""
    obs = ctx.obs("rrp")
    idle = pd.bdate_range(obs.values.index[0], "2013-09-20").difference(obs.values.index)
    values = pd.concat([obs.values, pd.Series(0.0, index=idle)])
    pub = pd.concat([obs.pub, pd.Series(idle + pd.Timedelta(days=1), index=idle)])
    day = _business_day(weeks, "backward", FEDERAL_HOLIDAYS)
    balance = pd.Series(values.reindex(day).to_numpy(), index=weeks).dropna()
    return Obs(balance, pd.Series(pub.reindex(day).to_numpy(), index=weeks)[balance.index], "W")


def net_liquidity(ctx: Context) -> Obs:
    """Fed balance sheet minus Treasury General Account minus reverse repos on each Wednesday, $bn.

    Dated by the Wednesday and known once all three legs are, so a change always compares two
    Wednesdays and history read later equals what could be read at the time."""
    assets = combine(_h41(ctx, "walcl"), _h41(ctx, "tga"), lambda a, b: (a - b) / 1000.0)
    return combine(assets, _repos_on(ctx, assets.values.index), lambda a, b: a - b)


def net_liquidity_yoy(ctx: Context) -> Obs:
    """Percent change on the Wednesday 52 weeks earlier, known once both ends are."""
    net = net_liquidity(ctx)
    weeks = net.values.index
    base = weeks - pd.Timedelta(weeks=52)
    past = Obs(pd.Series(net.values.reindex(base).to_numpy(), index=weeks),
               pd.Series(net.pub.reindex(base).to_numpy(), index=weeks), "W")
    return combine(net, past, lambda a, b: (a / b - 1.0) * 100.0)


def _unused_balance_sheet(ctx: Context) -> str:
    """Says so when the newest H.4.1 cannot be used because a figure beside it is missing."""
    newest, used = (ctx.known(x).d.iloc[-1] for x in (_h41(ctx, "walcl"), net_liquidity_yoy(ctx)))
    return (f"{newest:%Y-%m-%d} 的资产负债表已公布，但当周或 52 周前缺 TGA 或逆回购的周三余额，"
            f"沿用 {used:%Y-%m-%d}") if newest > used else ""


def _log_returns(obs: Obs) -> pd.Series:
    return np.log(obs.values).diff()


def gold_ry_beta(ctx: Context, window: int = 126) -> Obs:
    """Rolling beta of daily GLD log returns (%) on daily changes of the 10Y TIPS yield (pp)."""
    gld, tips = ctx.obs("gld"), ctx.obs("tips10")
    frame = pd.concat([_log_returns(gld) * 100.0, tips.values.diff()], axis=1, join="inner").dropna()
    frame.columns = ["g", "r"]
    cov = frame["g"].rolling(window, min_periods=window).cov(frame["r"])
    var = frame["r"].rolling(window, min_periods=window).var()
    beta = (cov / var).dropna()
    pub = pd.concat([gld.pub, tips.pub], axis=1).max(axis=1).reindex(beta.index)
    return Obs(beta, pub, "D")


def gold_spy_corr(ctx: Context, window: int = 63) -> Obs:
    gld, spy = ctx.obs("gld"), ctx.obs("spy")
    frame = pd.concat([_log_returns(gld), _log_returns(spy)], axis=1, join="inner").dropna()
    corr = frame.iloc[:, 0].rolling(window, min_periods=window).corr(frame.iloc[:, 1]).dropna()
    pub = pd.concat([gld.pub, spy.pub], axis=1).max(axis=1).reindex(corr.index)
    return Obs(corr, pub, "D")


def core_pce_3m(ctx: Context) -> str:
    """The Fed's own gauge over three months, beside the CPI one that votes."""
    rate = ctx.obs("core_pce").ann(3).values
    return f"核心 PCE 3 个月年化 {rate.iloc[-1]:.2f}%（{rate.index[-1].date()}）" if len(rate) else ""


def _ratio(a: Obs, b: Obs, scale: float = 1.0) -> Obs:
    return combine(a, b, lambda x, y: x / y * scale)


# ---------------------------------------------------------------------------------------------
# Factors


def dollar_in_yuan(ctx: Context) -> str:
    """The yuan's move over the dollar alert's own three months: the broad dollar can rise while
    the dollar falls against the yuan."""
    try:
        usd, cny = ctx.obs("usd").values, ctx.obs("usdcny").values
    except MissingInput:
        return ""
    end = usd.index[-1]
    now, then = (_last_on_or_before(cny, d)[1] for d in (end, end - pd.DateOffset(months=3)))
    return "" if np.isnan(now / then) else f"同期美元对人民币中间价 {(now / then - 1) * 100:+.1f}%"


def F(fid: str, pillar: str, label: str, unit: str, inputs: tuple[str, ...], compute, *,
      version: str = "1", **kw) -> Factor:
    return Factor(fid, version, pillar, label, unit, inputs, compute, **kw)


FACTORS: tuple[Factor, ...] = (
    # -- policy and real rates (high = tighter)
    F("mp_pol_ff_mid", "pol", "联邦基金目标中值", "%", ("tar_u", "tar_l", "tar", "ff_m"),
      ff_mid, direction=0, decimals=3, note="水平本身不代表松紧；只展示"),
    F("mp_pol_ff_chg6m", "pol", "目标利率 6 个月变化", "pp", ("tar_u", "tar_l", "tar", "ff_m"),
      lambda c: kchange(ff_mid(c), ff_mid(c, 6)), direction=0, note="政策阶段：>0 加息、<0 降息"),
    F("mp_pol_real_ff", "pol", "实际联邦基金（−核心 PCE 同比）", "pp",
      ("tar_u", "tar_l", "tar", "ff_m", "core_pce"),
      lambda c: ff_mid(c) - c.known(c.obs("core_pce").pct(12)), version="2",
      note="平减口径不同会差 ±0.6pp（核心 CPI、1 年预期）"),
    F("mp_pol_path_2y", "pol", "2Y − EFFR（市场定价的路径）", "pp", ("dgs2", "effr"),
      lambda c: c.known(combine(c.obs("dgs2"), c.obs("effr"), lambda a, b: a - b)),
      anchor=Anchor(0.0, "0 = 不加不减"), note="policy_path_label@1 的连续版"),
    F("mp_pol_real10", "pol", "10Y TIPS 实际利率（2003 起）", "%", ("tips10",),
      lambda c: c.known("tips10"), version="2", direction=0, headline=False,
      note="只展示：2003 起的样本是低利率时代，分位有窗口效应（见分解表）；投票用 1982 起的代理"),
    F("mp_pol_real10_proxy", "pol", "10Y 名义 − 克利夫兰预期通胀（1982 起）", "%",
      ("dgs10", "exp10"), real10_proxy,
      note="长样本的实际利率口径；比 TIPS 低一个流动性溢价（见 mp_pol_tips_liq_gap）"),
    F("mp_pol_curve", "pol", "10Y − 3M 曲线", "pp", ("curve",), lambda c: c.known("curve"),
      direction=-1, anchor=Anchor(0.0, "0 = 倒挂线")),
    F("mp_pol_tp_kw", "pol", "10Y 期限溢价（Kim–Wright）", "pp", ("kw_tp",),
      lambda c: c.known("kw_tp")),
    F("mp_pol_tips_liq_gap", "pol", "TIPS − 克利夫兰实际利率（流动性异常）", "pp",
      ("tips10", "clev_real10"),
      lambda c: c.known(combine(c.obs("tips10").monthly("mean"), c.obs("clev_real10"),
                                lambda a, b: a - b)),
      direction=0, anchor=Anchor(1.0, ">1pp ≈ 2008 型流动性"), note="月均 DFII10 − REAINTRATREARAT10Y"),
    # -- inflation (high = hotter)
    F("mp_inf_core_cpi_yoy", "inf", "核心 CPI 同比", "%", ("core_cpi",),
      lambda c: c.known(c.obs("core_cpi").pct(12)), anchor=Anchor(2.0, "2% 目标"),
      note="基期缺失时为空（2025-10 停摆），不插值"),
    F("mp_inf_core_cpi_3m", "inf", "核心 CPI 3 个月年化", "%", ("core_cpi",),
      lambda c: c.known(c.obs("core_cpi").ann(3)), anchor=Anchor(2.0, "2% 目标")),
    F("mp_inf_core_pce_yoy", "inf", "核心 PCE 同比", "%", ("core_pce",),
      lambda c: c.known(c.obs("core_pce").pct(12)), version="2", anchor=Anchor(2.0, "2% 目标")),
    F("mp_inf_be5y5y", "inf", "5y5y 盈亏平衡通胀", "%", ("be5y5y",),
      lambda c: c.known("be5y5y"), note="含 TIPS 流动性溢价：水平低估通胀预期，分位也随溢价变动，不等于预期的位置"),
    F("mp_inf_mich1y", "inf", "密歇根 1 年通胀预期", "%", ("mich",), lambda c: c.known("mich")),
    F("mp_inf_cpi_yoy", "inf", "CPI 同比（整体）", "%", ("cpi",),
      lambda c: c.known(c.obs("cpi").pct(12)), direction=0, note="只展示；打分用核心"),
    # -- growth and labour (high = stronger)
    F("mp_gro_sahm", "gro", "实时 Sahm 指标", "pp", ("sahm",), lambda c: c.known("sahm"),
      direction=-1, anchor=Anchor(0.5, "0.5 = 衰退规则")),
    F("mp_gro_claims", "gro", "初请 13 周 / 52 周均值", "%", ("claims",),
      lambda c: c.known(c.obs("claims").map(
          lambda v: (v.rolling(13).mean() / v.rolling(52).mean() - 1.0) * 100.0)),
      direction=-1),
    F("mp_gro_payrolls", "gro", "非农 3 个月平均新增", "千人", ("payems",),
      lambda c: c.known(c.obs("payems").map(lambda v: v.diff().rolling(3).mean())),
      decimals=0, note="当前值为首发 / 二次估计，历史为修订值。人口增长放缓时，同样的绝对数不等于同样弱，要对照失业率"),
    F("mp_gro_cfnai", "gro", "CFNAI 3 个月均值", "σ", ("cfnai",), lambda c: c.known("cfnai"),
      anchor=Anchor(-0.7, "−0.7 ≈ 衰退阈值")),
    F("mp_gro_indpro", "gro", "工业产出同比", "%", ("indpro",),
      lambda c: c.known(c.obs("indpro").pct(12))),
    # -- equity volatility (high = more stress). The two credit spreads are shown beside the label
    #    on the first screen and do not vote: three equity members would outvote them.
    F("mp_cred_baa30y", "cred", "BAA − 30Y 信用利差", "pp", ("dbaa", "dgs30", "baa"),
      baa_spread, version="2", direction=0, note="1977 年起，1986 前用月均值。2002-02 至 2006-02 财政部停编 30 年期"
      "利率，FRED 这段仍有值但未注明来源"),
    F("mp_cred_hy_oas", "cred", "高收益债利差（OAS）", "pp", ("hy",), lambda c: c.known("hy"),
      direction=0, note="FRED 只保留近 3 年，没有长期分位"),
    F("mp_cred_vix", "cred", "VIX", "", ("vix",), lambda c: c.known("vix"), decimals=1),
    F("mp_cred_vix_ts", "cred", "VIX / VIX3M（期限结构）", "x", ("vix", "vix3m"),
      lambda c: c.known(_ratio(c.obs("vix"), c.obs("vix3m"))),
      anchor=Anchor(1.0, ">1 = 倒挂"), note="us_vix_ts@1"),
    F("mp_cred_spy_dd", "cred", "SPY 距 252 日高点", "%", ("spy",),
      lambda c: c.known(c.obs("spy").map(lambda v: (v / v.rolling(252, min_periods=60).max() - 1) * 100)),
      direction=-1, decimals=1, note="本地 IndexOne，2010 年起"),
    F("mp_cred_nfci", "cred", "芝加哥联储 NFCI（外部对照）", "σ", ("nfci",),
      lambda c: c.known("nfci"), direction=0, note="≈ BAA 利差 + VIX，不计入汇总"),
    # -- valuation (high = dearer)
    F("mp_val_cape", "val", "Shiller CAPE", "x", ("cape",), lambda c: c.known("cape"), version="2",
      decimals=1, relative=True),
    F("mp_val_ecy", "val", "超额 CAPE 收益率（1/CAPE − 10Y 实际利率）", "pp",
      ("cape", "dgs10", "exp10"),
      lambda c: c.known("cape").map(lambda v: 100.0 / v) - real10_proxy(c), direction=-1,
      note="实际利率用 1982 起的代理口径"),
    # -- dollar and liquidity (checklist; high = tighter)
    F("mp_liq_usd_6m", "liq", "广义美元 6 个月变化", "%", ("usd",),
      lambda c: c.known(c.obs("usd").pct(6)), note="dollar_state@1"),
    F("mp_liq_usd_3m", "liq", "广义美元 3 个月变化", "%", ("usd",),
      lambda c: c.known(c.obs("usd").pct(3)), note="fx_pressure：>+4% 报警"),
    F("mp_liq_usd_reer", "liq", "美元实际有效汇率（BIS，2020 = 100）", "", ("usd_reer",),
      lambda c: c.known("usd_reer"), decimals=1,
      note="1994 年起，对一篮子货币并扣除物价差。看的是贵贱，不是涨跌；贵不等于会跌"),
    F("mp_liq_usdjpy_3m", "liq", "USD/JPY 3 个月变化", "%", ("usdjpy",),
      lambda c: c.known(c.obs("usdjpy").pct(3)), direction=-1, note="日元急升 = 去杠杆压力"),
    F("mp_liq_sofr_iorb", "liq", "SOFR − IORB", "pp", ("sofr", "iorb"),
      lambda c: c.known(combine(c.obs("sofr"), c.obs("iorb"), lambda a, b: a - b)),
      decimals=3, anchor=Anchor(0.10, ">10bp = 资金紧"), note="2021-07 起"),
    F("mp_liq_netliq_yoy", "liq", "净流动性同比（资产负债表−TGA−RRP）", "%",
      ("walcl", "tga", "rrp"),
      lambda c: c.known(net_liquidity_yoy(c)), flag=_unused_balance_sheet,
      version="5", direction=-1, note="资产负债表、TGA、逆回购同取周三值，和 52 周前的周三比"),
    # -- commodities and gold (checklist; high = hotter / dearer)
    F("mp_cmd_real_gold", "cmd", "实际金价（金价 ÷ CPI）", "$/指数", ("wb_gold", "cpi"),
      lambda c: c.known(_ratio(c.obs("wb_gold"), c.obs("cpi"))), version="2", decimals=2, relative=True),
    F("mp_cmd_gold_6m", "cmd", "金价 6 个月变化", "%", ("wb_gold",),
      lambda c: c.known(c.obs("wb_gold").pct(6)), decimals=1),
    F("mp_cmd_brent_yoy", "cmd", "Brent 同比", "%", ("brent",),
      lambda c: c.known(c.obs("brent").pct(12)), decimals=1),
    F("mp_cmd_gvz", "cmd", "黄金波动率 GVZ", "", ("gvz",), lambda c: c.known("gvz"), decimals=1),
    F("mp_cmd_gold_ry_beta", "cmd", "金价对实际利率 β（126 日）", "%/pp", ("gld", "tips10"),
      lambda c: c.known(gold_ry_beta(c)), direction=0, decimals=1,
      anchor=Anchor(0.0, "≥0 = 与实际利率脱钩"), note="2016–21 年约 −10%/pp"),
    F("mp_cmd_gold_spy_corr", "cmd", "GLD–SPY 相关（63 日）", "", ("gld", "spy"),
      lambda c: c.known(gold_spy_corr(c)), version="2", direction=0,
      anchor=Anchor(0.3, ">0.3 = 同向，不分涨跌"),
      note="2016–21 年约 0。高相关不等于抛售，要看两者是否同跌"),
    # -- readings with preregistered evidence (kept apart from the description)
    F("mp_ev_us_trend", "ev", "美股 vs 10 个月均线（us_trend_sma10m@1）", "%", ("spy",),
      lambda c: c.known(c.obs("spy").monthly("last").map(
          lambda v: (v / v.rolling(10).mean() - 1.0) * 100.0)),
      direction=0, anchor=Anchor(0.0, ">0 持有 / <0 现金"), period="M",
      note="1927–1984 年 holdout 通过（回撤更小，夏普差不显著）；候选规则，人工审核前不进仓位；"
      "当月未完结时读上月末"),
    F("mp_ev_gold_trend", "ev", "黄金趋势（gold_trend@1：12 月动量与 10 月均线平均）", "",
      ("wb_gold",),
      lambda c: c.known(c.obs("wb_gold").map(
          lambda v: ((v > v.shift(12)).astype(float) + (v > v.rolling(10).mean()).astype(float))
          .where(v.shift(12).notna()) / 2.0)),
      direction=0, anchor=Anchor(0.5, "1 持有 / 0.5 半仓 / 0 现金"),
      note="1975–1992 年 holdout 通过，但只含两轮大行情，1993 年后夏普差不显著；候选规则，"
      "人工审核前不进仓位"),
)

PILLARS = {
    "pol": Pillar("pol", "政策与实际利率", "checklist", "偏紧", "偏松"),  # see module docstring
    "inf": Pillar("inf", "通胀", "pillar", "偏热", "偏冷", weak=True, beside=core_pce_3m),
    "gro": Pillar("gro", "增长与就业", "pillar", "偏强", "偏弱", weak=True),
    "cred": Pillar("cred", "股市波动", "pillar", "波动高", "波动低"),
    "val": Pillar("val", "估值", "pillar", "偏贵", "偏便宜"),
    "liq": Pillar("liq", "美元与流动性", "checklist", "偏紧", "偏松"),
    "cmd": Pillar("cmd", "商品与黄金", "checklist", "偏热", "偏冷"),
    "ev": Pillar("ev", "有预注册证据的读数", "evidence", "", ""),
}

CHECKS: tuple[Check, ...] = (
    Check("mp_chk_hiking", "近 6 个月目标利率净上调 ≥ 25bp", "mp_pol_ff_chg6m", ">=", 0.25),
    Check("mp_chk_cutting", "近 6 个月目标利率净下调 ≥ 25bp", "mp_pol_ff_chg6m", "<=", -0.25),
    Check("mp_chk_curve_inverted", "10Y−3M 倒挂", "mp_pol_curve", "<=", 0.0),
    Check("mp_chk_sahm", "实时 Sahm ≥ 0.3", "mp_gro_sahm", ">=", 0.3),
    Check("mp_chk_claims", "初请趋势上行 ≥ 10%", "mp_gro_claims", ">=", 10.0),
    Check("mp_chk_credit_tight", "投资级信用利差（BAA − 30Y）在历史低 10%", "mp_cred_baa30y", "<=",
          10.0, on="pct"),
    Check("mp_chk_credit_stress", "投资级信用利差（BAA − 30Y）在历史高 10%（压力）", "mp_cred_baa30y", ">=", 90.0,
          on="pct"),
    Check("mp_chk_val_rich", "CAPE 在历史高 10%", "mp_val_cape", ">=", 90.0, on="pct"),
    Check("mp_chk_core_infl", "核心 PCE ≥ 3%", "mp_inf_core_pce_yoy", ">=", 3.0),
)

ALERTS: tuple[AlertRule, ...] = (
    AlertRule("mp_alert_sahm", "Sahm 衰退规则", "mp_gro_sahm", (">=", 0.5), (">=", 0.3)),
    AlertRule("mp_alert_curve", "曲线倒挂", "mp_pol_curve", ("<=", -0.25), ("<=", 0.0)),
    AlertRule("mp_alert_vix", "VIX ≥ 30", "mp_cred_vix", (">=", 30.0), (">=", 25.0)),
    AlertRule("mp_alert_vix_ts", "VIX 期限结构倒挂", "mp_cred_vix_ts", (">=", 1.05), (">=", 1.0)),
    AlertRule("mp_alert_dollar", "美元 3 个月 > +4%", "mp_liq_usd_3m", (">=", 4.0), (">=", 2.5),
              beside=dollar_in_yuan),
    AlertRule("mp_alert_funding", "SOFR − IORB > 10bp", "mp_liq_sofr_iorb", (">=", 0.10), (">=", 0.05),
              note="月末前后几天多为日历效应"),
    AlertRule("mp_alert_tips_liq", "TIPS 流动性异常（2008 型）", "mp_pol_tips_liq_gap",
              (">=", 1.0), (">=", 0.7)),
    AlertRule("mp_alert_gold_decouple", "金价与实际利率脱钩（β ≥ 0）", "mp_cmd_gold_ry_beta",
              (">=", 0.0), (">=", -3.0)),
    AlertRule("mp_alert_gold_liquidation", "GLD–SPY 正相关 > 0.3（同涨或同跌）", "mp_cmd_gold_spy_corr",
              (">=", 0.3), (">=", 0.2)),
)


# ---------------------------------------------------------------------------------------------
# Decompositions


def _last_on_or_before(series: pd.Series, when: pd.Timestamp) -> tuple[pd.Timestamp | None, float]:
    part = series[series.index <= when].dropna()
    return (part.index[-1], float(part.iloc[-1])) if len(part) else (None, float("nan"))


def dkw_decomposition(ctx: Context) -> Decomposition:
    """10Y TIPS yield = expected real short rate + real term premium + TIPS liquidity premium."""
    names = [("dkw_rshort", "预期实际短端利率"), ("dkw_rtp", "实际期限溢价"),
             ("dkw_liq", "TIPS 流动性溢价"), ("dkw_expinf", "预期通胀"),
             ("dkw_irp", "通胀风险溢价")]
    series = {k: ctx.obs(k).values for k, _ in names}
    tips = combine(ctx.obs("dkw_nom"), ctx.obs("dkw_ic"), lambda a, b: a - b).values
    last = tips.index[-1]
    year_start = pd.Timestamp(year=last.year, month=1, day=1) - pd.Timedelta(days=1)
    anchors: list[tuple[str, pd.Timestamp]] = []
    spike, _ = _last_on_or_before(tips, pd.Timestamp("2008-11-21"))
    if spike is not None and spike >= pd.Timestamp("2008-10-01") and spike < last:
        anchors.append((f"{spike.date()}（2008 流动性尖峰）", spike))
    start, _ = _last_on_or_before(tips, year_start)
    if start is None:
        raise MissingInput("DKW history too short")
    anchors += [(f"{start.date()}（年初）", start), (f"{last.date()}（最新）", last)]
    rows: list[list[object]] = []
    for label, when in anchors:
        row: list[object] = [label]
        for k, _ in names:
            row.append(round(_last_on_or_before(series[k], when)[1], 2))
        row.append(round(_last_on_or_before(tips, when)[1], 2))
        rows.append(row)
    change: list[object] = ["年初以来变化"] + [
        round(float(a) - float(b), 2)  # type: ignore[arg-type]
        for a, b in zip(rows[-1][1:], rows[-2][1:], strict=True)
    ]
    rows.append(change)
    return Decomposition(
        "dkw_10y", "10Y 实际利率分解（Fed 理事会 DKW 模型）",
        ["时点", *[n for _, n in names], "TIPS 零息（原始）"], rows,
        note=f"DKW 每月更新、约晚 4 周，参数会重估（C 级）。最新一期 {last.date()}，"
        "之后的变化没有分解。TIPS = 预期实际短端 + 实际期限溢价 + 流动性溢价 + 拟合误差；"
        "预期通胀和通胀风险溢价属于名义收益率，不参与相加。",
    )


def rstar_range(ctx: Context) -> Decomposition:
    """Real rate minus r* across three real-rate measures and three r* estimates."""
    reals = {
        "10Y TIPS": ctx.obs("tips10").values,
        "10Y 名义 − 克利夫兰预期": combine(ctx.obs("dgs10").monthly("mean"), ctx.obs("exp10"),
                                    lambda a, b: a - b).values,
        "实际联邦基金（−核心 PCE）": None,
    }
    ffm = ff_mid(ctx).v.iloc[-1]
    core = ctx.known(ctx.obs("core_pce").pct(12)).v.iloc[-1]
    stars: dict[str, float] = {}
    for key, label in (("hlw", "HLW"), ("lm", "LM")):
        try:
            stars[label] = float(ctx.obs(key).values.iloc[-1])
        except MissingInput:
            pass
    try:
        stars["SEP 长期点 − 2"] = float(ctx.obs("sep_lr").values.iloc[-1]) - 2.0
    except MissingInput:
        pass
    rows: list[list[object]] = []
    for label, s in reals.items():
        value = float(ffm - core) if s is None else float(s.iloc[-1])
        rows.append([label, round(value, 2), *[round(value - r, 2) for r in stars.values()]])
    return Decomposition(
        "rstar_range", "实际利率 − r*（跨口径区间）", ["实际利率口径", "当前", *stars], rows,
        note=(f"r* 各估计相差约 {max(stars.values()) - min(stars.values()):.2f}pp，" if stars else "")
        + "所以只报区间，不报分位（C 级）。r* 是短端利率的中性水平，前两行是 10 年期，"
        "差额含期限与流动性溢价，不等于政策偏紧的幅度。"
        + "；".join(f"{k} = {v:.2f}" for k, v in stars.items()),
    )


def tips_windows(ctx: Context) -> Decomposition:
    """The window effect behind the chart's 'P99.75': same real yield, different histories."""
    rows: list[list[object]] = []
    now = float(ctx.obs("tips10").values.iloc[-1])
    for label, key in (("DFII10（2003 起）", "tips10"), ("GSW TIPS 曲线（1999 起）", "gsw_tips10")):
        try:
            s = ctx.obs(key).monthly("mean").values
        except MissingInput:
            continue
        hist = s.iloc[:-1]
        cur = float(s.iloc[-1])
        rows.append([label, round(cur, 2), hist.index[0].date().isoformat(),
                     round(midrank_percentile(hist.to_numpy(), cur))])
    proxy = combine(ctx.obs("dgs10").monthly("mean"), ctx.obs("exp10"), lambda a, b: a - b).values
    rows.append(["10Y 名义 − 克利夫兰预期（1982 起）", round(float(proxy.iloc[-1]), 2),
                 proxy.index[0].date().isoformat(),
                 round(midrank_percentile(proxy.iloc[:-1].to_numpy(), float(proxy.iloc[-1])))])
    return Decomposition(
        "tips_windows", "10Y 实际利率：同一水平在不同历史里的分位（窗口效应）",
        ["口径", "当前（月均）", "样本起点", "分位"], rows,
        note=f"最新日度 DFII10 = {now:.2f}%。2003 年以来的样本恰好是低利率时代，"
        "所以 TIPS 的高分位主要是窗口造成的；相对 r* 的缺口另见 rstar_range。",
    )


def gold_attribution(ctx: Context) -> Decomposition:
    """Weekly gold move split into real-yield, dollar and residual parts with betas frozen on
    2016–2021 (the last stable regime), year to date and from the 52-week high."""
    gld, tips, usd = ctx.obs("gld"), ctx.obs("tips10"), ctx.obs("usd")
    weekly = pd.concat(
        [np.log(gld.values).resample("W-FRI").last(),
         tips.values.resample("W-FRI").last(),
         np.log(usd.values).resample("W-FRI").last()], axis=1).dropna()
    weekly.columns = ["g", "r", "d"]
    ch = weekly.diff().dropna()
    fit = ch[(ch.index >= "2016-01-01") & (ch.index <= "2021-12-31")]
    x = np.column_stack([np.ones(len(fit)), fit["r"], fit["d"]])
    beta = np.linalg.lstsq(x, fit["g"].to_numpy(), rcond=None)[0]
    rows: list[list[object]] = []
    # Betas are weekly; the two spans start on the actual day, not on the nearest Friday.
    last = min(weekly.index[-1], gld.values.index[-1])
    daily = pd.concat([np.log(gld.values), tips.values, np.log(usd.values)], axis=1,
                      keys=["g", "r", "d"]).sort_index().ffill().loc[:last]
    year_start = daily.index[daily.index < pd.Timestamp(year=ctx.asof.year, month=1, day=1)][-1]
    peak = daily["g"][daily.index > last - pd.Timedelta(days=365)].idxmax()
    for label, start in (("年初以来", year_start), ("52 周高点以来", peak)):
        a, b = daily.loc[start], daily.iloc[-1]
        dg, dr, dd = (b - a)["g"] * 100, (b - a)["r"], (b - a)["d"]
        ry, dol = beta[1] * dr * 100, beta[2] * dd * 100
        rows.append([f"{label}（{start.date()} → {daily.index[-1].date()}）",
                     *(round(float(x), n) for x, n in ((dg, 1), (dr, 2), (ry, 1), (dol, 1), (dg - ry - dol, 1)))])
    return Decomposition(
        "gold_attrib", "金价变动归因（冻结 2016–21 年周度 β）",
        ["区间", "GLD（对数点）", "ΔTIPS（pp）", "实际利率部分", "美元部分", "残差"], rows,
        note=f"β：实际利率 {beta[1]:.3f}（每 1pp 的对数收益），美元弹性 {beta[2]:.2f}。"
        "β 取哪段样本是归因差异的最大来源；2022 年后的滚动 β 会给出小得多的利率部分。"
        "残差是没被这两项解释的全部，含常数项和噪声。",
    )


def bank_credit(ctx: Context) -> Decomposition:
    """What banks say about lending to firms: a low credit spread is the bond market's price, not
    easy bank credit. Standards and demand stay together, since either can hold lending back."""
    legs = [(label, ctx.own_vintage(key)) for key, label in (
        ("sloos_tighter_large", "标准净收紧：大中型企业"), ("sloos_tighter_small", "标准净收紧：小企业"),
        ("sloos_demand_large", "需求净增强：大中型企业"), ("sloos_demand_small", "需求净增强：小企业"))]
    survey = max(obs.values.index[-1] for _, obs in legs)  # one survey for all rows
    before = [survey - pd.DateOffset(months=m) for m in (0, 3, 12)]
    rows: list[list[object]] = [
        [label, *(one_decimal(obs.values.get(day)) for day in before),
         *three_year_range(obs, survey, step=3)] for label, obs in legs]
    asked = [survey - pd.DateOffset(months=m) for m in (3, 1)]
    return Decomposition(
        "us_bank_credit", "美国银行的工商贷款：信贷标准和贷款需求（联储高级信贷员调查）",
        ["净百分比（国内银行）", f"{survey:%Y-%m} 调查", "上一次", "一年前", "近三年最高", "近三年最低"], rows,
        note="净百分比 = 答收紧（或需求增强）的银行占比 − 答放松（或减弱）的占比。0 表示两边一样多，不表示宽松；"
             f"联储把 0 到 5 称为基本不变。{survey:%Y-%m} 调查问的是此前三个月"
             f"（{asked[0]:%Y-%m} 至 {asked[1]:%Y-%m}）；{ctx.source_dates('sloos_tighter_large', survey)}"
             "大中型企业指年销售额 5,000 万美元以上。信用利差是债券市场的价格，利差低不等于银行放贷宽松。"
             f"只列读数，不投票。{dash_note(rows)}",
    )


def investment_split(ctx: Context) -> Decomposition:
    """Whether investment is broad or sits in information equipment and software."""
    total, equipment, software, info, gdp = (ctx.own_vintage(f"bea_{c}") for c in (
        "nonres", "info_equip", "software", "info", "gdp"))
    last = max(obs.values.index[-1] for obs in (total, equipment, software, info, gdp))
    year, quarter = (last - pd.DateOffset(months=m) for m in (12, 3))
    grown = total.diff(12).values.get(last)  # None or zero: no share of it can be given
    rows: list[list[object]] = []
    for label, part in (("非住宅投资合计", total), ("信息处理设备", equipment), ("软件", software),
                        ("其余", combine(total, info, lambda a, b: a - b))):
        share, yoy, more = _ratio(part, gdp, 100.0), part.pct(12), part.diff(12).values.get(last)
        rows.append([label, *map(one_decimal, (
            share.values.get(last), share.values.get(year), yoy.values.get(last), yoy.values.get(quarter),
            more / grown * 100.0 if grown and more is not None else None)), *three_year_range(yoy, last)])
    shrunk = "合计比一年前减少，“占一年增量”为正表示这一项也在减少。" if grown and grown < 0 else ""
    return Decomposition(
        "us_investment_split", f"美国非住宅投资的构成（BEA，{last.year} 年{'一二三四'[last.quarter - 1]}季度）",
        ["名义投资", "占 GDP %", "一年前占比 %", "同比 %", "上季同比 %", "占一年增量 %",
         "同比近三年最高", "同比近三年最低"], rows,
        note=f"季调年率，每季发布三次，会修订；{ctx.source_dates('bea_nonres', last)}"
             "“其余”用合计减 BEA 自己合并的“信息处理设备和软件”一项，软件已在里面，没有再减一次。"
             "数据中心的厂房算在“其余”里，设备和软件也有普通用途，所以这张表量不出人工智能投资的总额。"
             f"{shrunk}只列读数，不投票。{dash_note(rows)}",
    )


FACTOR_SET = FactorSet(
    inputs=INPUTS,
    factors=FACTORS,
    checks=CHECKS,
    alerts=ALERTS,
    decompositions=(tips_windows, rstar_range, dkw_decomposition, gold_attribution, bank_credit,
                    investment_split),
    pillars=PILLARS,
    loaders=LOADERS,
)
