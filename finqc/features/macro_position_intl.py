"""Euro area, Japan and UK factors of the macro position map (see finqc.features.macro_position).

Descriptive only. These economies are the out-of-sample set of the planned one-shot test of the
US rules (docs/macro-position.md, M6: UK / CA / AU / DE / JP), so nothing here is fitted or
evaluated against their asset returns, and no threshold below was tuned on them: the map only
says where each reading sits in its own history.

Each economy gets the same three blocks, with the same definitions where the data allow:

- ``{ea,jp,uk}_pol`` policy and rates (checklist, + = tighter): the real policy rate (policy
  rate minus core inflation), the market-priced path (2-year yield minus the policy rate; the UK
  uses the 5-year, the Bank's fitted curves start at 5 years in the series used here), the
  10-year yield (the UK scores its 10-year real yield, the only economy with a long linker curve)
  and the curve (10-year minus the policy rate, counted the other way). The policy rate itself
  and its 6-month change are shown, not scored. Mirroring the US block, this was first built as
  a pillar; on month ends since 1999-07 its four scored members do not move together (mean
  pairwise correlation of the signed levels 0.00 / −0.15 / 0.02 for the euro area / Japan / UK,
  of 3-month changes −0.11 / −0.16 / −0.15: the path and the curve share the policy rate with
  opposite signs, −0.8 to −0.95), so by the rule of docs/macro-position.md it is a checklist.
- ``{ea,jp,uk}_inf`` inflation (pillar, + = hotter): core inflation (excluding energy, food,
  alcohol and tobacco everywhere) is the one voting member, so the pillar label is that
  reading's position; headline is shown, as in the US block.
- ``{ea,jp,uk}_mkt`` growth, funding and markets (checklist): unemployment and its 12-month
  change, the central bank's balance sheet (euro area, Japan), the currency against the dollar,
  the local equity market seen through its US-listed ETF, and for the euro area the BTP–Bund
  spread.

A cross-country checklist (``xc``) holds the 10-year and 2-year spreads against Treasuries, the
UK–US real-yield gap and the breadth of policy moves across the Fed, ECB, BoJ and BoE; a table
puts the four economies' policy rates, yields and core inflation side by side.

Publication rules (calendar days after the period ends; conservative where the schedule varies):
ECB deposit rate, Bundesbank yields and MOF JGB yields the next day (1); the BoJ call rate two
days (2); Bank of England fitted yields and Bank Rate three days (3); euro area HICP flash at the
start of the next month, at most a week after it ends (8, revised later: grade B); euro area
unemployment about five weeks (35); the ECB weekly statement the following Tuesday (6 after the
Friday); the BoJ balance sheet early in the next month (10); Japan CPI on the third or fourth
Friday (25); UK CPI on the third Wednesday (23); UK unemployment (three months to the month) as
late as ~11 weeks while the ONS Labour Force Survey runs late (80, staleness cap 115 days);
Japan's unemployment via the OECD copy on FRED about ten weeks (70, cap 110); OECD monthly
long-term rates about six weeks (40); H.10 dollar rates weekly (7, cap 17). Local ETF closes are
known at each session's close.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd

from finqc.features import pit
from finqc.features.macro_position import (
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
    drop_stale_history,
    kchange,
    kcoalesce,
)

R = pit.Release
D1 = R("D", 1)
H10 = R("D", 7)  # H.10 dollar rates, released weekly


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
    # --- euro area
    _in("ea_dfr", "fred", "ECBDFR", D1, "A", "ECB deposit facility rate (1999+)"),
    _in("ea_bund2", "bundesbank", "bund", D1, "A", "Bundesbank Svensson 2Y (1997-08+)",
        column="y2"),
    _in("ea_bund10", "bundesbank", "bund", D1, "A", "Bundesbank Svensson 10Y (1997-08+)",
        column="y10"),
    _in("ea_de10_m", "fred", "IRLTLT01DEM156N", R("M", 40), "A",
        "OECD German long-term rate, monthly average (1956+)"),
    _in("ea_it10_m", "fred", "IRLTLT01ITM156N", R("M", 40), "A",
        "OECD Italian long-term rate, monthly average (1991+)"),
    _in("ea_hicp", "eurostat", "hicp_ea", R("M", 8), "B", "HICP y/y, flash for the latest month"),
    _in("ea_core", "eurostat", "hicp_core_ea", R("M", 8), "B",
        "HICP excl. energy, food, alcohol and tobacco y/y (2000-12+)"),
    _in("ea_unemp", "eurostat", "unemp_ea", R("M", 35), "B", "unemployment rate, SA (2000+)"),
    _in("ea_assets", "fred", "ECBASSETSW", R("W", 6), "A", "Eurosystem total assets, weekly"),
    _in("ea_eurusd", "fred", "DEXUSEU", H10, "A", "USD per EUR, H.10", max_age=17),
    # --- Japan
    _in("jp_call", "boj", "call_rate", R("D", 2), "A",
        "uncollateralised overnight call rate, daily average (1998+)"),
    _in("jp_call_m", "fred", "IRSTCI01JPM156N", R("M", 40), "A",
        "OECD Japan call rate, monthly (1985-07+): history before the BoJ daily series",
        history_only=True),
    _in("jp_jgb2", "mof", "jgb", D1, "A", "MOF constant-maturity 2Y (1974-09+)", column="y2"),
    _in("jp_jgb10", "mof", "jgb", D1, "A", "MOF constant-maturity 10Y (1986-07+)", column="y10"),
    _in("jp_cpi", "statjp", "cpi", R("M", 25), "B", "national CPI y/y, all items (2021+)",
        column="all"),
    _in("jp_core", "statjp", "cpi", R("M", 25), "B",
        "national CPI y/y less food (excl. alcohol) and energy (2021+)", column="core"),
    _in("jp_cpi_oecd", "fred", "CPALTT01JPM659N", R("M", 25), "B",
        "OECD Japan CPI y/y (to 2021-06): history before the Statistics Bureau files",
        history_only=True),
    _in("jp_core_oecd", "fred", "JPNCPICORMINMEI", R("M", 25), "B",
        "OECD Japan CPI less food and energy, index (to 2021-06)", history_only=True),
    _in("jp_unemp", "fred", "LRHUTTTTJPM156S", R("M", 70), "B",
        "OECD copy of the Labour Force Survey rate, SA", max_age=110),
    _in("jp_assets", "fred", "JPNASSETS", R("M", 10), "A", "BoJ total assets, 100m yen (1998-04+)"),
    _in("jp_usdjpy", "fred", "DEXJPUS", H10, "A", "JPY per USD, H.10", max_age=17),
    # --- United Kingdom
    _in("uk_bank_rate", "boe", "rates", R("D", 3), "A", "Bank Rate (1975+)", column="bank_rate"),
    _in("uk_gilt5", "boe", "rates", R("D", 3), "A", "BoE nominal 5Y spot (1982+)", column="y5"),
    _in("uk_gilt10", "boe", "rates", R("D", 3), "A", "BoE nominal 10Y spot (1982+)",
        column="y10"),
    _in("uk_real10", "boe", "rates", R("D", 3), "A", "BoE real (RPI) 10Y spot (1985+)",
        column="real10"),
    _in("uk_cpi", "ons", "cpi_uk", R("M", 23), "B", "CPI 12-month rate (1989+)"),
    _in("uk_core", "ons", "core_uk", R("M", 23), "B",
        "CPI excl. energy, food, alcohol and tobacco 12-month rate (1989+)"),
    _in("uk_unemp", "ons", "unemp_uk", R("M", 80), "B",
        "unemployment rate 16+, SA, three months to the month; LFS published late", max_age=115),
    _in("uk_gbpusd", "fred", "DEXUSUK", H10, "A", "USD per GBP, H.10", max_age=17),
    # --- United States, for the cross-country rows (same FRED series as the US region,
    #     separate keys so both regions can run together)
    _in("xc_tar_u", "fred", "DFEDTARU", D1, "A"),
    _in("xc_tar_l", "fred", "DFEDTARL", D1, "A"),
    _in("xc_tar", "fred", "DFEDTAR", D1, "A", "point target, discontinued 2008-12",
        history_only=True),
    _in("xc_ff_m", "fred", "FEDFUNDS", R("M", 1), "A", "effective rate before the 1982 target",
        history_only=True),
    _in("xc_ust2", "fred", "DGS2", D1, "A"),
    _in("xc_ust10", "fred", "DGS10", D1, "A"),
    _in("xc_tips10", "fred", "DFII10", D1, "A"),
    _in("xc_core_cpi", "fred", "CPILFESL", R("M", 15), "B"),
)

_SPECS = {i.key: i for i in INPUTS}


# ---------------------------------------------------------------------------------------------
# Local ETF closes (US-listed, so in dollars: currency moves are part of the reading)


def _local_close(symbol: str) -> Callable[[pd.Timestamp], Obs]:
    def load(asof: pd.Timestamp) -> Obs:
        values = pit.asof(pit.close("us", symbol), asof).dropna()
        return Obs(values, pd.Series(values.index, index=values.index), "D")

    return load


LOADERS: dict[str, Callable[[pd.Timestamp], Obs]] = {
    "ea_fez": _local_close("FEZ.US"),
    "jp_ewj": _local_close("EWJ.US"),
    "uk_ewu": _local_close("EWU.US"),
}


# ---------------------------------------------------------------------------------------------
# Building blocks (spreads are taken on the grid: the latest known value of each side)


def us_policy(ctx: Context, months_back: int = 0) -> Known:
    """Fed funds target midpoint from 2008-12, point target 1982–2008, effective rate before."""
    mid = (ctx.known("xc_tar_u", months_back) + ctx.known("xc_tar_l", months_back)) / 2.0
    return kcoalesce(mid, ctx.known("xc_tar", months_back), ctx.known("xc_ff_m", months_back))


def ea_policy(ctx: Context, months_back: int = 0) -> Known:
    return ctx.known("ea_dfr", months_back)


def jp_policy(ctx: Context, months_back: int = 0) -> Known:
    """BoJ daily call rate from 1998, the OECD monthly call rate before."""
    return kcoalesce(ctx.known("jp_call", months_back), ctx.known("jp_call_m", months_back))


def uk_policy(ctx: Context, months_back: int = 0) -> Known:
    return ctx.known("uk_bank_rate", months_back)


def bund10(ctx: Context) -> Known:
    """Bundesbank daily 10Y from 1997-08, the OECD monthly average before."""
    return kcoalesce(ctx.known("ea_bund10"), ctx.known("ea_de10_m"))


def ea_core(ctx: Context) -> Known:
    return ctx.known("ea_core")


def jp_core(ctx: Context) -> Known:
    """Statistics Bureau rate from 2021, the OECD index's y/y before (index rounded to one
    decimal: the overlap 2021-01..06 differs by up to 0.15pp)."""
    return kcoalesce(ctx.known("jp_core"), ctx.known(ctx.obs("jp_core_oecd").pct(12)))


def jp_headline(ctx: Context) -> Known:
    return kcoalesce(ctx.known("jp_cpi"), ctx.known("jp_cpi_oecd"))


def uk_core(ctx: Context) -> Known:
    return ctx.known("uk_core")


def us_core(ctx: Context) -> Known:
    return ctx.known(ctx.obs("xc_core_cpi").pct(12))


def _change6(policy: Callable[..., Known]) -> Callable[[Context], Known]:
    return lambda ctx: kchange(policy(ctx), policy(ctx, 6))


def _drawdown(key: str) -> Callable[[Context], Known]:
    return lambda ctx: ctx.known(ctx.obs(key).map(
        lambda v: (v / v.rolling(252, min_periods=60).max() - 1.0) * 100.0))


def _fx_vs_usd(key: str, invert: bool) -> Callable[[Context], Known]:
    """6-month change of the local currency in dollars (%; + = local currency stronger)."""
    def run(ctx: Context) -> Known:
        obs = ctx.obs(key)
        if invert:
            obs = obs.map(lambda v: 1.0 / v)
        return ctx.known(obs.pct(6))
    return run


def _pct_change12(key: str) -> Callable[[Context], Known]:
    return lambda ctx: ctx.known(ctx.obs(key).pct(12))


def _diff12(key: str) -> Callable[[Context], Known]:
    return lambda ctx: ctx.known(ctx.obs(key).diff(12))


def _level(key: str) -> Callable[[Context], Known]:
    return lambda ctx: ctx.known(key)


def _btp_bund(ctx: Context) -> Known:
    return ctx.known("ea_it10_m") - ctx.known("ea_de10_m")


#: Policy moves of at least this size over six months count as hiking / cutting. Bank Rate, the
#: ECB deposit rate and the Fed target move in steps; the BoJ call rate is a market average that
#: drifts a few basis points between meetings, hence the lower bar.
MOVE = {"us": 0.24, "ea": 0.24, "jp": 0.2, "uk": 0.24}
POLICIES: dict[str, Callable[..., Known]] = {
    "us": us_policy, "ea": ea_policy, "jp": jp_policy, "uk": uk_policy,
}


def policy_breadth(ctx: Context) -> Known:
    """Central banks hiking minus central banks cutting over six months (Fed, ECB, BoJ, BoE);
    unknown unless all four are known (from 1999-07)."""
    moves = {c: kchange(fn(ctx), fn(ctx, 6)) for c, fn in POLICIES.items()}
    frame = pd.concat({c: k.v for c, k in moves.items()}, axis=1)
    net = sum((frame[c] >= MOVE[c]).astype(float) - (frame[c] <= -MOVE[c]).astype(float)
              for c in moves)
    net = pd.Series(net, index=frame.index, dtype=float)
    net[frame.isna().any(axis=1)] = np.nan
    d = pd.concat([k.d for k in moves.values()], axis=1).min(axis=1, skipna=False)
    d[net.isna()] = pd.NaT
    return Known(net, d)


# ---------------------------------------------------------------------------------------------
# Factors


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
    """A factor whose history skips data gaps (see `macro_position.drop_stale_history`)."""
    period = options.get("period")

    def run(ctx: Context) -> Known:
        return drop_stale_history(compute(ctx), _SPECS, inputs,
                                  period if isinstance(period, str) else None)

    return Factor(id, version, pillar, label, unit, inputs, run, **options)  # type: ignore[arg-type]


EA_POL = ("ea_dfr",)
JP_POL = ("jp_call", "jp_call_m")
UK_POL = ("uk_bank_rate",)
US_POL = ("xc_tar_u", "xc_tar_l", "xc_tar", "xc_ff_m")
EA_CORE = ("ea_core",)
JP_CORE = ("jp_core", "jp_core_oecd")
UK_CORE = ("uk_core",)
EA_10 = ("ea_bund10", "ea_de10_m")

TARGET = Anchor(2.0, "2% 目标")

FACTORS: tuple[Factor, ...] = (
    # --- euro area: policy and rates (+ = tighter)
    F("mp_ea_pol_dfr", "1", "ea_pol", "ECB 存款便利利率", "%", EA_POL, ea_policy, direction=0,
      note="水平本身不代表松紧；只展示。1999 起"),
    F("mp_ea_pol_chg6m", "1", "ea_pol", "ECB 存款利率 6 个月变化", "pp", EA_POL,
      _change6(ea_policy), direction=0, note="政策阶段：>0 加息、<0 降息"),
    F("mp_ea_pol_real", "1", "ea_pol", "实际政策利率（存款利率 − 核心 HICP 同比）", "pp",
      EA_POL + EA_CORE, lambda c: ea_policy(c) - ea_core(c), anchor=Anchor(0.0, "零实际利率"),
      note="核心 HICP 2000-12 起；最新月为快报"),
    F("mp_ea_pol_path_2y", "1", "ea_pol", "德国 2Y − 存款利率（市场定价的路径）", "pp",
      ("ea_bund2",) + EA_POL, lambda c: c.known("ea_bund2") - ea_policy(c),
      anchor=Anchor(0.0, "0 = 不加不减"),
      note="德国国债而非欧元区 €STR 互换：含德债稀缺溢价（2022 年前后明显）"),
    F("mp_ea_pol_bund10", "1", "ea_pol", "德国 10Y", "%", EA_10, bund10,
      note="1997-08 起为德银 Svensson 日度 10Y，之前为 OECD 月均（1956 起）"),
    F("mp_ea_pol_curve", "1", "ea_pol", "德国 10Y − 存款利率", "pp", EA_10 + EA_POL,
      lambda c: bund10(c) - ea_policy(c), direction=-1, anchor=Anchor(0.0, "0 = 倒挂线")),
    # --- euro area: inflation (+ = hotter)
    F("mp_ea_inf_core", "1", "ea_inf", "核心 HICP 同比", "%", EA_CORE, ea_core, anchor=TARGET,
      decimals=1, note="欧元区（成员可变口径），COICOP 2018 表 prc_hicp_minr；最新月为快报"),
    F("mp_ea_inf_hicp", "1", "ea_inf", "HICP 同比（整体）", "%", ("ea_hicp",),
      _level("ea_hicp"), direction=0, anchor=TARGET, decimals=1, note="只展示；打分用核心"),
    # --- euro area: growth, funding and markets (checklist)
    F("mp_ea_mkt_unemp", "1", "ea_mkt", "欧元区失业率", "%", ("ea_unemp",), _level("ea_unemp"),
      direction=-1, decimals=1, note="Eurostat une_rt_m，geo EA21（按现成员回溯），2000 起"),
    F("mp_ea_mkt_unemp_chg12", "1", "ea_mkt", "失业率 12 个月变化", "pp", ("ea_unemp",),
      _diff12("ea_unemp"), direction=-1, decimals=1),
    F("mp_ea_mkt_assets_12m", "1", "ea_mkt", "欧元体系总资产 12 个月变化", "%", ("ea_assets",),
      _pct_change12("ea_assets"), direction=-1, decimals=1,
      note="ECB 周报（FRED ECBASSETSW）；收缩 = 偏紧"),
    F("mp_ea_mkt_eur_6m", "1", "ea_mkt", "欧元兑美元 6 个月变化（+ = 欧元升值）", "%",
      ("ea_eurusd",), _fx_vs_usd("ea_eurusd", invert=False), decimals=1,
      note="本币走强 = 本地金融条件偏紧"),
    F("mp_ea_mkt_btp_bund", "1", "ea_mkt", "意大利 − 德国 10Y 利差", "pp",
      ("ea_it10_m", "ea_de10_m"), _btp_bund, note="OECD 月均（1991 起），比日度晚约 6 周"),
    F("mp_ea_mkt_fez_dd", "1", "ea_mkt", "FEZ（欧洲斯托克 50，美元计）距 252 日高点", "%",
      ("ea_fez",), _drawdown("ea_fez"), decimals=1, note="本地 IndexOne，2010 年起；含汇率"),
    # --- Japan: policy and rates
    F("mp_jp_pol_call", "1", "jp_pol", "无担保隔夜拆借利率", "%", JP_POL, jp_policy,
      direction=0, decimals=3, note="水平只展示。1998 起为日银日度，之前为 OECD 月度（1985-07 起）"),
    F("mp_jp_pol_chg6m", "1", "jp_pol", "拆借利率 6 个月变化", "pp", JP_POL,
      _change6(jp_policy), direction=0, decimals=3, note="政策阶段：>0 加息、<0 降息"),
    F("mp_jp_pol_real", "1", "jp_pol", "实际政策利率（拆借利率 − 核心 CPI 同比）", "pp",
      JP_POL + JP_CORE, lambda c: jp_policy(c) - jp_core(c), anchor=Anchor(0.0, "零实际利率"),
      note="核心 = 除食品（不含酒类）和能源；1989、1997、2014、2019 年消费税上调抬高当年同比"),
    F("mp_jp_pol_path_2y", "1", "jp_pol", "日本 2Y − 拆借利率（市场定价的路径）", "pp",
      ("jp_jgb2",) + JP_POL, lambda c: c.known("jp_jgb2") - jp_policy(c),
      anchor=Anchor(0.0, "0 = 不加不减")),
    F("mp_jp_pol_jgb10", "1", "jp_pol", "日本 10Y", "%", ("jp_jgb10",), _level("jp_jgb10"),
      note="MOF 固定期限（1986-07 起）；2016-09 至 2024-03 为收益率曲线控制，水平被压住"),
    F("mp_jp_pol_curve", "1", "jp_pol", "日本 10Y − 拆借利率", "pp", ("jp_jgb10",) + JP_POL,
      lambda c: c.known("jp_jgb10") - jp_policy(c), direction=-1,
      anchor=Anchor(0.0, "0 = 倒挂线")),
    # --- Japan: inflation
    F("mp_jp_inf_core", "1", "jp_inf", "核心 CPI 同比（除食品和能源）", "%", JP_CORE, jp_core,
      anchor=TARGET, decimals=1,
      note="美式核心口径（日本常说的「核心」只除生鲜食品）；2021 前为 OECD 指数同比；含消费税跳升"),
    F("mp_jp_inf_cpi", "1", "jp_inf", "CPI 同比（整体）", "%", ("jp_cpi", "jp_cpi_oecd"),
      jp_headline, direction=0, anchor=TARGET, decimals=1, note="只展示；打分用核心"),
    # --- Japan: growth, funding and markets (checklist)
    F("mp_jp_mkt_unemp", "1", "jp_mkt", "日本失业率", "%", ("jp_unemp",), _level("jp_unemp"),
      direction=-1, decimals=1, note="OECD 在 FRED 的副本，比总务省首发晚约 5 周"),
    F("mp_jp_mkt_unemp_chg12", "1", "jp_mkt", "失业率 12 个月变化", "pp", ("jp_unemp",),
      _diff12("jp_unemp"), direction=-1, decimals=1),
    F("mp_jp_mkt_assets_12m", "1", "jp_mkt", "日银总资产 12 个月变化", "%", ("jp_assets",),
      _pct_change12("jp_assets"), direction=-1, decimals=1, note="收缩 = 偏紧（2024 起缩减购债）"),
    F("mp_jp_mkt_jpy_6m", "1", "jp_mkt", "日元兑美元 6 个月变化（+ = 日元升值）", "%",
      ("jp_usdjpy",), _fx_vs_usd("jp_usdjpy", invert=True), decimals=1,
      note="日元急升 = 套息平仓压力；与美国区 mp_liq_usdjpy_3m 同源"),
    F("mp_jp_mkt_ewj_dd", "1", "jp_mkt", "EWJ（日本股市，美元计）距 252 日高点", "%",
      ("jp_ewj",), _drawdown("jp_ewj"), decimals=1, note="本地 IndexOne，2010 年起；含汇率"),
    # --- UK: policy and rates
    F("mp_uk_pol_bank_rate", "1", "uk_pol", "英国央行基准利率", "%", UK_POL, uk_policy,
      direction=0, note="水平只展示。1975 起"),
    F("mp_uk_pol_chg6m", "1", "uk_pol", "基准利率 6 个月变化", "pp", UK_POL,
      _change6(uk_policy), direction=0, note="政策阶段：>0 加息、<0 降息"),
    F("mp_uk_pol_real", "1", "uk_pol", "实际政策利率（基准利率 − 核心 CPI 同比）", "pp",
      UK_POL + UK_CORE, lambda c: uk_policy(c) - uk_core(c), anchor=Anchor(0.0, "零实际利率"),
      note="核心 CPI 1989 起"),
    F("mp_uk_pol_path_5y", "1", "uk_pol", "英国 5Y − 基准利率（市场定价的路径）", "pp",
      ("uk_gilt5",) + UK_POL, lambda c: c.known("uk_gilt5") - uk_policy(c),
      anchor=Anchor(0.0, "0 = 不加不减"),
      note="英央行拟合曲线 5Y 即期（1982 起）；比 2Y 多含期限溢价"),
    F("mp_uk_pol_real10", "1", "uk_pol", "英国 10Y 实际利率（RPI 挂钩）", "%", ("uk_real10",),
      _level("uk_real10"),
      note="英央行拟合实际曲线（1985 起）；RPI 比 CPI 高约 1pp，CPI 口径实际利率更高"),
    F("mp_uk_pol_gilt10", "1", "uk_pol", "英国 10Y 名义", "%", ("uk_gilt10",),
      _level("uk_gilt10"), direction=0, note="只展示；投票用实际利率"),
    F("mp_uk_pol_curve", "1", "uk_pol", "英国 10Y − 基准利率", "pp", ("uk_gilt10",) + UK_POL,
      lambda c: c.known("uk_gilt10") - uk_policy(c), direction=-1,
      anchor=Anchor(0.0, "0 = 倒挂线")),
    # --- UK: inflation
    F("mp_uk_inf_core", "1", "uk_inf", "核心 CPI 同比", "%", UK_CORE, uk_core, anchor=TARGET,
      decimals=1, note="ONS DKO8：除能源、食品、酒类和烟草"),
    F("mp_uk_inf_cpi", "1", "uk_inf", "CPI 同比（整体）", "%", ("uk_cpi",), _level("uk_cpi"),
      direction=0, anchor=TARGET, decimals=1, note="只展示；打分用核心"),
    # --- UK: growth, funding and markets (checklist)
    F("mp_uk_mkt_unemp", "1", "uk_mkt", "英国失业率", "%", ("uk_unemp",), _level("uk_unemp"),
      direction=-1, decimals=1, note="ONS MGSX，截至该月的三个月；劳动力调查样本问题，发布偏晚"),
    F("mp_uk_mkt_unemp_chg12", "1", "uk_mkt", "失业率 12 个月变化", "pp", ("uk_unemp",),
      _diff12("uk_unemp"), direction=-1, decimals=1),
    F("mp_uk_mkt_gbp_6m", "1", "uk_mkt", "英镑兑美元 6 个月变化（+ = 英镑升值）", "%",
      ("uk_gbpusd",), _fx_vs_usd("uk_gbpusd", invert=False), decimals=1,
      note="本币走强 = 本地金融条件偏紧"),
    F("mp_uk_mkt_ewu_dd", "1", "uk_mkt", "EWU（英国股市，美元计）距 252 日高点", "%",
      ("uk_ewu",), _drawdown("uk_ewu"), decimals=1, note="本地 IndexOne，2010 年起；含汇率"),
    # --- cross-country (checklist)
    F("mp_xc_us_de10", "1", "xc", "美 − 德 10Y 利差", "pp", ("xc_ust10",) + EA_10,
      lambda c: c.known("xc_ust10") - bund10(c), direction=0),
    F("mp_xc_us_jp10", "1", "xc", "美 − 日 10Y 利差", "pp", ("xc_ust10", "jp_jgb10"),
      lambda c: c.known("xc_ust10") - c.known("jp_jgb10"), direction=0),
    F("mp_xc_us_uk10", "1", "xc", "美 − 英 10Y 利差", "pp", ("xc_ust10", "uk_gilt10"),
      lambda c: c.known("xc_ust10") - c.known("uk_gilt10"), direction=0,
      note="英国为英央行拟合 10Y 即期，美国为 10Y 平价收益率：口径差几个 bp"),
    F("mp_xc_us_de2", "1", "xc", "美 − 德 2Y 利差", "pp", ("xc_ust2", "ea_bund2"),
      lambda c: c.known("xc_ust2") - c.known("ea_bund2"), direction=0,
      note="短端利差是欧元兑美元的常用解释变量（只展示）"),
    F("mp_xc_uk_us_real10", "1", "xc", "英 − 美 10Y 实际利率", "pp", ("uk_real10", "xc_tips10"),
      lambda c: c.known("uk_real10") - c.known("xc_tips10"), direction=0,
      note="英国按 RPI、美国按 CPI 挂钩：RPI 口径使英国实际利率低约 1pp。2003 起"),
    F("mp_xc_policy_breadth", "1", "xc", "四大央行 6 个月净加息家数（美、欧、日、英）", "家",
      US_POL + EA_POL + JP_POL + UK_POL, policy_breadth, decimals=0,
      anchor=Anchor(0.0, "加息与降息家数相同"),
      note="加息家数 − 降息家数；6 个月变化 ≥ 25bp（日本 ≥ 20bp）算一次。1999-07 起"),
)


# ---------------------------------------------------------------------------------------------
# Checklist items, alerts, decompositions, pillars


def _move_checks(code: str, bank: str, factor: str) -> tuple[Check, Check]:
    step = MOVE[code]
    bp = 20 if step < 0.24 else 25  # 0.24: a 25bp step, with room for float error
    return (
        Check(f"mp_chk_{code}_hiking", f"{bank}近 6 个月净加息 ≥ {bp}bp", factor, ">=", step),
        Check(f"mp_chk_{code}_cutting", f"{bank}近 6 个月净降息 ≥ {bp}bp", factor, "<=", -step),
    )


CHECKS: tuple[Check, ...] = (
    *_move_checks("ea", "ECB ", "mp_ea_pol_chg6m"),
    *_move_checks("jp", "日银", "mp_jp_pol_chg6m"),
    *_move_checks("uk", "英央行", "mp_uk_pol_chg6m"),
    Check("mp_chk_ea_curve_inverted", "德国 10Y 低于 ECB 存款利率", "mp_ea_pol_curve", "<=", 0.0),
    Check("mp_chk_jp_curve_inverted", "日本 10Y 低于拆借利率", "mp_jp_pol_curve", "<=", 0.0),
    Check("mp_chk_uk_curve_inverted", "英国 10Y 低于基准利率", "mp_uk_pol_curve", "<=", 0.0),
    Check("mp_chk_ea_unemp_rising", "欧元区失业率 12 个月上升 ≥ 0.5pp", "mp_ea_mkt_unemp_chg12",
          ">=", 0.5),
    Check("mp_chk_jp_unemp_rising", "日本失业率 12 个月上升 ≥ 0.5pp", "mp_jp_mkt_unemp_chg12",
          ">=", 0.5),
    Check("mp_chk_uk_unemp_rising", "英国失业率 12 个月上升 ≥ 0.5pp", "mp_uk_mkt_unemp_chg12",
          ">=", 0.5),
    Check("mp_chk_xc_easing", "四大央行中净降息 ≥ 2 家", "mp_xc_policy_breadth", "<=", -2.0),
    Check("mp_chk_xc_tightening", "四大央行中净加息 ≥ 2 家", "mp_xc_policy_breadth", ">=", 2.0),
)

ALERTS: tuple[AlertRule, ...] = (
    AlertRule("mp_alert_ea_btp_bund", "意大利 − 德国 10Y 利差 ≥ 2.5pp", "mp_ea_mkt_btp_bund",
              (">=", 2.5), (">=", 2.0),
              note="2011–12 主权债危机、2018 意大利预算、2020-03；月均数据，滞后约 6 周"),
)


def _value_at(fn: Callable[[Context], Known], ctx: Context) -> float:
    try:
        known = fn(ctx)
    except MissingInput:
        return float("nan")
    part = known.v[known.v.index <= ctx.asof].dropna()
    return round(float(part.iloc[-1]), 2) if len(part) else float("nan")


def policy_table(ctx: Context) -> Decomposition:
    """Policy rates, yields and core inflation of the four economies side by side."""
    rows_spec: list[tuple[str, Callable[..., Known], Callable[[Context], Known],
                          Callable[[Context], Known], Callable[[Context], Known]]] = [
        ("美国", us_policy, lambda c: c.known("xc_ust2"), lambda c: c.known("xc_ust10"), us_core),
        ("欧元区（德债）", ea_policy, lambda c: c.known("ea_bund2"), bund10, ea_core),
        ("日本", jp_policy, lambda c: c.known("jp_jgb2"), lambda c: c.known("jp_jgb10"), jp_core),
        ("英国（短端 5Y）", uk_policy, lambda c: c.known("uk_gilt5"),
         lambda c: c.known("uk_gilt10"), uk_core),
    ]
    rows: list[list[object]] = []
    for name, pol, short, long, core in rows_spec:
        rows.append([
            name,
            _value_at(pol, ctx),
            _value_at(lambda c, p=pol: kchange(p(c), p(c, 6)), ctx),
            _value_at(short, ctx),
            _value_at(long, ctx),
            _value_at(core, ctx),
            _value_at(lambda c, p=pol, k=core: p(c) - k(c), ctx),
        ])
    return Decomposition(
        "mp_xc_policy_table", "四大经济体政策利率、收益率与核心通胀",
        ["经济体", "政策利率 %", "6 个月变化 pp", "2Y %", "10Y %", "核心通胀 %", "实际政策利率 pp"],
        rows,
        note="美国核心为 CPI（美国区投票用核心 PCE）；欧元区核心 HICP 最新月为快报；日本为除食品和能源；"
             "英国短端为 5Y。各列为 as-of 时已公布的最新值，日期不完全一致。",
    )


PILLARS: dict[str, Pillar] = {
    "ea_pol": Pillar("ea_pol", "政策与利率", "checklist", "偏紧", "偏松", region="ea"),
    "ea_inf": Pillar("ea_inf", "通胀", "pillar", "偏热", "偏冷", region="ea"),
    "ea_mkt": Pillar("ea_mkt", "增长、资金与市场", "checklist", "偏热/偏紧", "偏冷/偏松",
                     region="ea"),
    "jp_pol": Pillar("jp_pol", "政策与利率", "checklist", "偏紧", "偏松", region="jp"),
    "jp_inf": Pillar("jp_inf", "通胀", "pillar", "偏热", "偏冷", region="jp"),
    "jp_mkt": Pillar("jp_mkt", "增长、资金与市场", "checklist", "偏热/偏紧", "偏冷/偏松",
                     region="jp"),
    "uk_pol": Pillar("uk_pol", "政策与利率", "checklist", "偏紧", "偏松", region="uk"),
    "uk_inf": Pillar("uk_inf", "通胀", "pillar", "偏热", "偏冷", region="uk"),
    "uk_mkt": Pillar("uk_mkt", "增长、资金与市场", "checklist", "偏热/偏紧", "偏冷/偏松",
                     region="uk"),
    "xc": Pillar("xc", "跨国利差与政策同步", "checklist", "偏紧", "偏松", region="xc"),
}

FACTOR_SET = FactorSet(
    inputs=INPUTS,
    factors=FACTORS,
    checks=CHECKS,
    alerts=ALERTS,
    decompositions=(policy_table,),
    pillars=PILLARS,
    loaders=LOADERS,
)
