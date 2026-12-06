# 宏观位置指标：因子清单与按时点（PIT）可行性（2026-12-06）

本文是"宏观位置指标"研究轮的数据底账。它回答四个问题：要用哪些因子；每个因子从哪来、多久公布一次、会不会被修订；仓库里已经有什么；v1 先上哪约 30 个。设计层面的取舍（描述性位置图还是预测分数、要不要合成）不在本文，见同目录其他笔记和 `docs/macro-modules.md`。

标注约定：
- **[local]**：本轮实测，脚本在 `/private/tmp/claude-501/s/326582989626/scratchpad/macropos/scripts/`（`fred_test.py`、`tushare_test.py`、`tushare_depth.py`、`xl_peek.py`），下载缓存在同级 `dl/`。scratchpad 是会话临时目录，不持久。
- **[doc]**：仓库已有文档的结论，没有重新核实。
- **[未核实]**：没有找到一手来源。

实测时间是 2026-12-06（周日）10:40 北京时间，即美东 12-05（周六）晚。下文"最新观测"都以这个时点为准。

---

## 0. 结论摘要

1. **v1 用免费源可以做到，33 个 P0 因子。** 8 个支柱的 P0 源全部实测可下载（§3）。真正缺的免费数据只有三类：Brent 期限结构（EIA 的期货序列 2024-04 已停）、全球 PMI 合成值、恒指 PE 长序列。ISM 制造业 PMI 不在 FRED 上，但 **Tushare `eco_cal`（财经日历）带首次公布值、前值、预期值和北京时间公布时刻**，2010 年起可逐日取 [local]。它是本轮最有用的发现：一个接口同时给出 ISM、各国 PMI、中国 PMI 的"当时公布值"和公布日。
2. **修订是比滞后更大的 PIT 风险，而且已经实测到。**
   - NFCI：2020-03-27 这一周，2020-04-30 版是 −0.13，现在是 +0.27 [local, ALFRED]。
   - Kim–Wright 期限溢价：2020-03-23 当时是 −0.70，现在是 −0.44 [local, ALFRED]。
   - OECD CLI（美国）：2025-03 的值从 100.49 修订到 99.58 [local, ALFRED]。

   这三个序列在 ALFRED 上都有历史版本。**HLW / LM r\*、DKW、ACM、克利夫兰预期通胀（EXPINF\*，ALFRED 返回 404）、CAPE 的最近几行都没有历史版本**，过去的分位数只能当"事后值"使用。
3. **`pit.py` 的 vintage 机制只记录"我们什么时候抓到的"**，最早的一次抓取是 2026-11-30。它不能表示"某个观测值什么时候第一次公布"。另外，`LAGS` 按数据源统一设置（`fred` 为 1 个交易日），这对 FRED 上的周度和月度序列是错的。例如 H.10 汇率（DTWEXBGS、DEXJPUS）实际滞后 1–2 周，按 1 天滞后读取就会看到未来数据。缺口和建议见 §5。
4. **中国数据大部分可以用 Tushare 取（用户已有 Pro 权限）**：PMI、CPI/PPI、M0/M1/M2、社融、SHIBOR、LPR、HIBOR、FXCM 汇率（USDCNH、USDJPY）、两融、指数估值、恒指价格、财经日历。几个例外：
   - **`yc_cb`（中债曲线）没有权限**，继续用仓库里东方财富的 `cn10y`；
   - **`moneyflow_hsgt` 的口径断了**：北向 `north_money` 自 2024-08-19 起是成交额量级（8–17 万百万元），不再是净买入；南向 `south_money` 在 2024 年已是缓慢上升的累计量 [local]。南向净买入改用东方财富接口 `RPT_MUTUAL_DEAL_HISTORY`（MUTUAL_TYPE=006，实测可用，**不需要 AKShare**）。

   必须用 AKShare 或网页抓取的只剩：恒指股息率（乐咕乐股）、SGE 金价溢价、CFETS 人民币指数、AH 溢价。这些都列为 P1/P2。
5. **共享输入要单独登记**（§6）。DGS10/DFII10 至少进入 6 个因子，EFFR 进入 4 个。如果按支柱等权，美国利率会被重复计数。

---

## 1. 仓库现状（2026-12-06）

### 1.1 已在 `data/macro/`（`finqc/ingest/macro.py` 下载，`jobs/daily.sh` 每日运行）

| 源/序列 | 列 | 起止 | 首次抓取 |
|---|---|---|---|
| `fred/VIXCLS` | value | 1990-01-02 – 2026-11-26 | 2026-11-30 |
| `fred/BAMLH0A0HYM2` | value | 2023-11-28 – 2026-11-26（**FRED 只给最近约 3 年**） | 2026-11-30 |
| `fred/T10Y3M` | value | 1982-01-04 – 2026-11-27 | 2026-11-30 |
| `csindex/000300`、`000922` | close, pe | 2005-01 – 2026-11（PE 自 2011-06） | 2026-11-30 |
| `csindex/H00300`、`H00922` | close（全收益，无 PE） | 2005-01 – 2026-11 | 2026-11-30 |
| `eastmoney/treasury_yields` | cn2y, cn10y, us10y | 1990-12-19 – 2026-11-30 | 2026-11-30 |

上表来自各目录的 `fetch.jsonl` [local]。

### 1.2 本地行情可以直接算的

- **美股** `data/market/us/clean/daily.parquet`：15,111 个代码，2010-01-04 – 2026-11-27。宏观相关的 ETF 都在：SPY、RSP、GLD、IAU、TLT、TIP、UUP、HYG、USO、EEM、FXI、KWEB（2013-08 起）、CPER（2011-11 起）[local]。没有 VIX 指数，也没有 VIX ETF。
- **港股** `data/market/hk/clean`：2,812 只股票，2010-01 – 2026-11-30。**没有 ETF**，2800.HK 不在里面 [local]，与 [doc] `equity_cn_hk_empirical.md` 一致。恒指价格可以从 Tushare `index_global`（HSI，1990 年起）取。
- **A 股** `data/market/cn/full-a/raw`：daily、daily_basic、adj_factor、stk_limit、index_daily 等，2010 年起。`index_daily` 只有 8 个指数：000300、000001、000016、000985、399001、399006、000688、899050 [local]。**没有两融（margin）**，也没有沪深港通数据。

### 1.3 notebooks 已经下载过的外部序列（只在会话缓存里，不在 `data/`）

`notebooks/*_probe.py` 用到的源有：
- FRED fredgraph.csv，约 80 个 ID，包括 DFII5/7/10/30、T5YIFR、THREEFYTP10、EXPINF\*、SOFR、IORB、RRPONTSYD、WALCL、WTREGEN、WRESBAL、DTWEXBGS、DEX\*、GVZCLS、NFCI、MICH、IRLTLT01\*、IR3TIB01\* 等；
- Fed Board 的 GSW 曲线（feds200628/feds200805）和 DKW_updates.csv；
- NY Fed 的 ACM xls 和 HLW xlsx；
- World Bank Pink Sheet；
- Ken French；
- CFTC Socrata（`72hh-3qpy`）；
- GPR（Iacoviello）；
- BoE 实际利率 zip、BoC RRB；
- HKMA API；
- ChinaMoney FDR007；
- Philly Fed SPF；
- AKShare 辅助脚本（`notebooks/equity_cn_hk_fetch.py` 的说明：throwaway venv，akshare==1.20.73）。

这些文件都在 `/private/tmp/claude-501/s/326582989626/scratchpad/tips/` [local]。**正式指标不能依赖 notebooks 的缓存**，P0 源都需要进入 `finqc/ingest`。

### 1.4 代码

- `finqc/features/pit.py`：`macro()` 读取最新 vintage，或 `vintage=` 时点之前的最新 vintage；`align()` 按交易日滞后、向前填充；`LAGS = {"fred": 1, "csindex": 1, "eastmoney": 1}`；市场只有 `us`、`cn`。
- `finqc/features/macro.py`：`rolling_percentile`、`expanding_percentile`（按观测个数计窗口，默认面向日频）、`change`、`erp`、`eps_from_pe`、`ratio_to_rolling_max`。
- `finqc/features/regime.py`：美国市场 regime，提醒有进入/保持两个阈值（滞回），输入缺失时保持原状态。
- `finqc/features/registry.py`：`FeatureSpec(id, version, scope ∈ {market, instrument, fundamental}, fn, description)`。
- `finqc/features/valuation_bands.py`：沪深300 股债利差估值档位。
- `finqc/ingest/macro.py`：内容变化才写新 vintage，`fetch.jsonl` 记录每次抓取。schema 是 `date` 加 float 列，日期严格递增。

---

## 2. 主表

列说明：
- **免费**：免费 / 付费 / 注册。
- **滞后**：给 `pit` 用的保守可用规则。"T+1" 指下一个交易日收盘前已知；"实测最新"指 2026-12-05 美东晚上能看到的最后一个观测。
- **修订**：无 / 小（季节因子年度修订）/ 大 / 模型重估。**V**：历史版本可得的位置（ALFRED / 自存 / 无）。
- **仓库**：在库 / 缓存（只在会话 scratchpad）/ 本地可算 / 新下载器。
- **P**：P0 = v1 必需；P1 = 第二步；P2 = 只作标签或暂缓。

### 2.1 政策与实际利率

| ID | 定义 | 来源与序列 | 免费 | 频率·起始 | 滞后（PIT） | 修订·V | 仓库 | 许可 | P |
|---|---|---|---|---|---|---|---|---|---|
| `ff_mid` | 联邦基金目标区间中值 | FRED `DFEDTARU`/`DFEDTARL`（2008-12 起），之前用 `DFEDTAR`（1982–2008），长史用 `DFF`（1954 起） | 免费 | 日·1954/1982/2008 | 决议日 14:00 ET 已知；保守 T+1。**FRED 会提前登出生效日**（IORB 12-05 已显示 12-07 的值 [local]），所以必须按观测日截断，不能取"最后一行" | 无 | 缓存 | 公共 | P0 |
| `real_ff` | EFFR − 核心 PCE 同比；备选平减：核心 CPI、克利夫兰 1Y 预期 | FRED `EFFR`（2000 起）/`DFF`，`PCEPILFE`，`EXPINF1YR` | 免费 | 日+月·1959 | EFFR T+1（次日 9:00 ET 公布）；PCE 约次月末（实测最新 2026-10） | PCE 大修订·ALFRED；EXPINF 是模型·**无**（ALFRED 404 [local]） | 缓存 | 公共 | P0 |
| `rstar_gap` | DFII10 − HLW r\*；real_ff − r\*；LM r\* 作交叉检验 | NY Fed [HLW xlsx](https://www.newyorkfed.org/medialibrary/media/research/economists/williams/data/Holston_Laubach_Williams_current_estimates.xlsx)；Richmond Fed [LM xlsx](https://www.richmondfed.org/-/media/RichmondFedOrg/research/economists/bios/data/lubik_matthes_natural_rate_interest.xlsx)（**旧路径 404，已迁移** [local]） | 免费 | 季·1961/1967 | HLW 按季度定期发布（2026 年是 3/20、5/29、8/27、11/27 [doc]）；11 月版的末点是 2026Q2，约滞后 5 个月 [local]。LM 末点 2026-06-30 [local] | **模型重估，单侧估计但参数每期重估**·无官方版本档案[未核实]；从现在起自存 | 缓存 | NY Fed 使用条款 | P0 |
| `path_2y` | DGS2 − EFFR（市场隐含的约 2 年路径） | FRED `DGS2`、`EFFR` | 免费 | 日·1976/2000 | T+1（周五的 H.15 数据周一才出） | 无 | 缓存 | 公共 | P0 |
| `tips10` | 10Y TIPS 收益率（水平 + 多窗口分位） | FRED `DFII10`（2003 起）；长史拼接 Fed GSW TIPS（feds200805，1999 起）、克利夫兰 `REAINTRATREARAT10Y`（1982 起，月度模型值） | 免费 | 日·2003 | T+1 | 无（克利夫兰是模型，无版本） | 缓存 | 公共 | P0 |
| `be5y5y` | 5y5y 远期盈亏平衡 | FRED `T5YIFR` | 免费 | 日·2003 | T+1（实测最新 12-04，比 H.15 早一天：来源是财政部曲线） | 无 | 缓存 | 公共 | P0 |
| `tp_kw` | Kim–Wright 10Y 期限溢价 | FRED `THREEFYTP10` | 免费 | 日·1990 | 3–6 个交易日（实测最新 11-27） | **模型重估·ALFRED 有**：2020-03-23 当时 −0.70、现在 −0.44 [local] | 缓存 | 公共 | P0 |
| `tips_liq` | DKW TIPS 流动性溢价；辅以 DFII10 − 克利夫兰实际利率 | Fed Board [DKW_updates.csv](https://www.federalreserve.gov/econres/notes/feds-notes/DKW_updates.csv) | 免费 | 日（按月更新）·1983 | 约 5 周（12-06 时最新 2026-10-30 [local]） | 模型重估·无；自存 | 缓存 | 公共 | P0 |
| `tp_acm` | ACM 期限溢价，与 KW 交叉检验 | NY Fed [ACMTermPremium.xls](https://www.newyorkfed.org/medialibrary/media/research/data_indicators/ACMTermPremium.xls)（月表 + 日表） | 免费 | 日/月·1961 | 月度更新（最新 2026-11-30 [local]） | 模型重估·无；自存 | 缓存（.venv 读不了 xls，需要 xlrd） | NY Fed 条款 | P1 |
| `policy_global` | 各国政策利率（中、日、欧、英等） | BIS SDMX `WS_CBPOL`（实测可用 [local]） | 免费 | 日·1940s+ | 数天 | 少 | 新下载器 | BIS 条款，需注明来源 | P1 |
| `mpt_path` | Atlanta Fed 市场概率追踪（下次会议的分布） | [mpt_histdata.xlsx](https://www.atlantafed.org/-/media/Project/Atlanta/FRBA/Documents/research-and-data/data/market-probability-tracker/mpt_histdata.xlsx)（链接已找到，未下载） | 免费 | 日·约 2022 | T+1 | 底层从 FF 期权换成 SOFR 期权 [doc] | 新下载器 | 条款 | P2 |

### 2.2 通胀

| ID | 定义 | 来源与序列 | 免费 | 频率·起始 | 滞后 | 修订·V | 仓库 | 许可 | P |
|---|---|---|---|---|---|---|---|---|---|
| `core_cpi` | 核心 CPI 3 个月年化和同比 | FRED `CPILFESL` | 免费 | 月·1957 | BLS 约次月 10–15 日 08:30 ET（实测最新 2026-10）。**2025-10 因停摆缺失** [doc] | 小（季调 5 年回修）·ALFRED [local] | 缓存 | 公共 | P0 |
| `core_pce` | 核心 PCE 同比（也是 `real_ff` 的输入） | FRED `PCEPILFE` | 免费 | 月·1959 | 约次月末 | 大·ALFRED | 缓存 | 公共 | P0（与 real_ff 共用） |
| `be10` | 10Y 盈亏平衡 | FRED `T10YIE` | 免费 | 日·2003 | T+1 | 无（但含 TIPS 流动性溢价，见 `tips_liq`） | 缓存 | 公共 | P0 |
| `infl_exp_survey` | 密歇根 1Y（MICH）、SPF 10Y CPI | FRED `MICH`；Philly Fed SPF xlsx（**本轮猜的路径返回 HTML**，tips 缓存里有可用文件） | 免费 | 月/季·1978/1991 | MICH 在 FRED 上实测最新 2026-10，比初值晚 1 个月以上[原因未核实]；SPF 季度 | MICH 有初值/终值·ALFRED[未核实]；SPF 天然是实时数据 | 缓存 | MICH 有版权限制[未核实] | P1 |
| `infl_exp_model` | 克利夫兰 1Y/10Y 预期通胀 | FRED `EXPINF1YR`、`EXPINF10YR` | 免费 | 月·1982 | 约当月中旬（实测最新 2026-11） | **模型修订·无**（ALFRED 404 [local]） | 缓存 | 公共 | P1 |
| `oil` | Brent 现货水平、同比、分位；本地 USO 日频 | FRED `DCOILBRENTEU`（EIA）；`data/market/us/clean` USO | 免费 | 日·1987 | 3–4 个交易日（实测最新 12-01） | 极少 | 缓存 / 本地可算 | EIA 公共领域 | P0 |
| `oil_curve` | Brent/WTI 期限结构（近月 − 第 4 个月） | EIA `RCLC1..4`：**2024-04-05 后停更** [local]；ICE/CME 付费 | 付费 | 日 | — | — | — | CME/ICE 许可 | P2 |

### 2.3 增长与就业

| ID | 定义 | 来源与序列 | 免费 | 频率·起始 | 滞后 | 修订·V | 仓库 | 许可 | P |
|---|---|---|---|---|---|---|---|---|---|
| `claims` | 初请 4 周均值相对 52 周低点 | FRED `ICSA` | 免费 | 周·1967 | 周四 08:30 ET 公布截至上周六的数据（滞后 5 天） | 小（次周修订 + 年度季调）·ALFRED [local] | 缓存 | 公共 | P0 |
| `sahm` | 实时 Sahm 指标 | FRED `SAHMREALTIME` | 免费 | 月·1959 | 每月第一个周五（实测最新 2026-11） | 用实时数据构造；2020-03 两个版本一致（0.30）[local]·ALFRED | 新 | 公共 | P0 |
| `payrolls` | 非农 3 个月平均增量 | FRED `PAYEMS` | 免费 | 月·1939 | 每月第一个周五 | **大**（两次月度修订 + 年度基准）·ALFRED [local] | 新 | 公共 | P1 |
| `ism_mfg` | ISM 制造业 PMI 及新订单、物价；同时记录"实际 − 预期" | **Tushare `eco_cal`**（逐日调用，每次 ≤100 行，可按 `currency='USD'` 过滤；2010 年起有值 [local]）；免费备选 Philly Fed `GACDFSA066MSFRBPHI`（1968 起）、Empire `GACDISA066MSFRBNY`（2001 起）。ISM 2016 年已从 FRED 移除 | Tushare 积分 | 月·2010 | 每月第一个工作日 10:00 ET（eco_cal 记录为北京时间 22:00/23:00） | eco_cal 只存首次公布值，天然 PIT。Philly/Empire 每年回修季调 | 新下载器 | Tushare 个人使用，不得再分发；ISM 原始数据有版权 | P0 |
| `gdpnow` | Atlanta Fed GDPNow 当季跟踪值 | [GDPTrackingModelDataAndForecasts.xlsx](https://www.atlantafed.org/-/media/Project/Atlanta/FRBA/Documents/research-and-data/data/gdpnow/GDPTrackingModelDataAndForecasts.xlsx)，`TrackingArchives`/`TrackingDeepArchives` 两张表有按预测日排列的实时历史（2011-08 起）[local]；旧路径 404 | 免费 | 约每周 2 次·2011 | 当日 | 档案天然 PIT | 新下载器（文件 11MB） | 条款 | P1 |
| `cfnai` | CFNAI-MA3 | FRED `CFNAIMA3` | 免费 | 月·1967 | 约次月末（实测最新 2026-10） | 修订·ALFRED | 新 | 公共 | P1 |
| `lei` | OECD CLI（美国、中国、G20） | FRED `USALOLITOAASTSAM`（最新 2026-10，**ALFRED 显示 2025-03 的值从 100.49 修订到 99.58** [local]）；OECD SDMX `DSD_STES@DF_CLI`（实测可用，最新 2026-10 [local]）。注意 `USALOLITONOSTSAM` 停在 2024-01，Conference Board LEI 付费，`USSLIND` 停在 2020-02 | 免费 | 月·1955 | 约 5–6 周 | **大**·ALFRED（只覆盖美国 ID） | 新 | OECD 开放许可[未核实具体版本] | P1 |
| `recession_prob` | 平滑衰退概率（Chauvet–Piger） | FRED `RECPROUSM156N` | 免费 | 月·1967 | 约 2 个月 | 修订[未核实是否有 ALFRED] | 新 | 公共 | P2 |

### 2.4 信用与金融条件

| ID | 定义 | 来源与序列 | 免费 | 频率·起始 | 滞后 | 修订·V | 仓库 | 许可 | P |
|---|---|---|---|---|---|---|---|---|---|
| `credit_long` | Baa − 10Y：日频 `BAA10Y`（1986 起）；月频 `BAA` − `GS10`（1953 起，BAA 本身 1919 起） | FRED `BAA10Y`、`DBAA`、`BAA`、`GS10` | 免费 | 日/月·1986/1953 | T+1 | 无 | 缓存 | Moody's 数据经 FRED 发布[条款未核实] | P0 |
| `hy_oas` | 高收益 OAS 水平和 3 个月变化，只用于描述当前状态 | FRED `BAMLH0A0HYM2` | 免费 | 日·**FRED 只给 2023-12 起** | T+1 | 无·在库 | 在库 | **ICE 版权：FRED 截断到约 3 年，禁止再分发**；长历史分位只能用 `credit_long` | P0（与 credit_long 一起） |
| `ig_oas` | IG OAS | FRED `BAMLC0A0CM` | 免费 | 日·同样只有 3 年 | T+1 | 无 | 缓存 | ICE | P1 |
| `nfci` | Chicago Fed NFCI（P1 加 ANFCI） | FRED `NFCI`、`ANFCI` | 免费 | 周·1971 | 周三 08:30 ET 公布截至上周五的数据 | **大，每周重新加权**：2020-03-27 当时 −0.13、现在 +0.27 [local]·ALFRED | 新 | 公共 | P0 |
| `stlfsi` | 圣路易斯 FSI v4；KCFSI | FRED `STLFSI4`、`KCFSI` | 免费 | 周/月·1993/1990 | 约 1 周 | v4 有方法断点 [doc]·ALFRED | 新 | 公共 | P1 |
| `funding` | SOFR − IORB（2021-07 前用 IOER 拼接）；SOFR 99 分位 | FRED `SOFR`、`IORB`、`IOER`；NY Fed Markets API（实测可用 [local]，带分位数和成交量） | 免费 | 日·2018 | 次日 08:00 ET | 偶有更正[未核实] | 缓存 | NY Fed 条款 | P0 |
| `srf` | SRF 使用量 | FRED `RPONTTLD` | 免费 | 日·2000 | 当日下午 / FRED T+1 | 无 | 缓存 | 公共 | P1 |
| `repo_ofr` | OFR STFM 回购利率和成交量 | OFR API [doc] | 免费 | 日·2019 | T+1 / T+2 | 初值会被终值替换 [doc] | 新 | 公共 | P2 |

### 2.5 流动性与美元

| ID | 定义 | 来源与序列 | 免费 | 频率·起始 | 滞后 | 修订·V | 仓库 | 许可 | P |
|---|---|---|---|---|---|---|---|---|---|
| `usd_broad` | 美元广义指数，6 个月变化和分位（2006 年前拼接 DTWEXM） | FRED `DTWEXBGS`、`DTWEXEMEGS` | 免费 | 日·2006 | **H.10 每周一发布上周数据：最长约 10 天**（实测最新 11-27）。现有 `LAGS["fred"]=1` 对它是错的 | 少 | 缓存 | 公共 | P0 |
| `net_liq` | WALCL − WTREGEN − RRPONTSYD（换成相同单位：WALCL/WTREGEN 是百万，RRP 是十亿） | FRED `WALCL`、`WTREGEN`、`RRPONTSYD`；TGA 日频用财政部 DTS API（实测可用 [local]） | 免费 | 周/日·2002 | H.4.1 周四 16:30 ET 公布周三数据，所以 T+1；RRP 当日 | 无 | 缓存 | 公共 | P0 |
| `reserves` | 准备金水平和 13 周变化 | FRED `WRESBAL` | 免费 | 周·2002 | 同 H.4.1 | 无 | 缓存 | 公共 | P1 |
| `usdjpy` | USDJPY 10 日变化的 z 值（套息平仓预警） | Tushare `fx_daily` `USDJPY.FXCM`（当日）；长史用 FRED `DEXJPUS`（1971 起，实测最新 11-23，**滞后约 2 周**） | Tushare/免费 | 日·1971 | FXCM 当日；H.10 约 1–2 周 | 无 | 新 | FXCM 数据经 Tushare 提供，个人使用 | P0 |
| `usdcnh` | USDCNH 水平和 3 个月变化；CNH − CNY | Tushare `fx_daily` `USDCNH.FXCM`（2015-01 起 [local]）；FRED `DEXCHUS`（1981 起，滞后约 2 周） | Tushare | 日·2015 | 当日 | 无 | 新 | 同上 | P0 |
| `cny_fix` | 中间价 − 即期、CFETS 指数 | ChinaMoney（`CcprHisNew` 曾返回 403 [doc]）；AKShare | 免费 | 日/周 | 9:15 北京时间 | 逆周期因子不透明 [doc] | 新 | 未核实 | P2 |
| `global_m2` | 美、中、欧、日 M2 合计的美元同比 | FRED `M2SL`；Tushare `cn_m`；ECB `BSI.M.U2.Y.V.M30...`（M3，实测可用 [local]）；BOJ 未测 | 免费 | 月 | 1–2 个月 | 小（季调） | 新 | 各自条款 | P2 |

### 2.6 风险偏好与估值

| ID | 定义 | 来源与序列 | 免费 | 频率·起始 | 滞后 | 修订·V | 仓库 | 许可 | P |
|---|---|---|---|---|---|---|---|---|---|
| `cape` | Shiller CAPE（多窗口分位） | shillerdata.com：**每次更新换文件哈希路径，要先抓首页再找链接**；旧 URL 停在 2024-09，tips 缓存停在 2023-09 [local]。当前版本到 2026-12（"Dec price is Dec 3rd close"），CAPE 38.3 [local] | 免费 | 月·1881 | 当月部分值 + CPI 估计值 | **最后几行会修订（盈利滞后、CPI 估计）**·无；自存 | 新下载器 | 免责声明，学术用途 | P0 |
| `erp_us` | Damodaran 隐含 ERP（月初） | [ERPbymonth.xlsx](https://pages.stern.nyu.edu/~adamodar/pc/implprem/ERPbymonth.xlsx)（2008-09 起，2026-12 为 3.97%）；年度 `histimpl` 从 1960 起[未测] | 免费 | 月·2008 | 月初 | 方法偶有调整·无 | 新 | 学术免费 | P1 |
| `fwd_ey_gap` | 远期盈利收益率 − DFII10 | FactSet Earnings Insight PDF（每周，tips 缓存里有一份）；没有免费的结构化远期 PE | 免费 PDF | 周 | 当周 | — | 手工 | FactSet 版权 | P2 |
| `vix_ts` | VIX 水平分位；VIX/VIX3M（>1 表示倒挂） | FRED `VIXCLS`（在库）、`VXVCLS`（2007-12 起） | 免费 | 日·1990/2007 | T+1 | 无 | VIX 在库 / VXV 新 | Cboe 版权（FRED 注明）[条款细节未核实] | P0 |
| `us_breadth` | 美股站上 200 日均线的比例（市值前 N 只，按时点成分）；RSP/SPY 3 个月相对表现 | `data/market/us/clean` | — | 日·2010 | T+0 收盘 | 无 | 本地可算（`regime.py` 已有 RSP/SPY） | — | P0 |
| `margin_debt` | FINRA 保证金借方余额 / 市值，同比 | [FINRA margin-statistics.xlsx](https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx)（1997-01 – 2026-10 [local]） | 免费 | 月·1997 | 约次月第 3 周 | 偶有更正 | 新 | FINRA 条款 | P1 |
| `move` | MOVE 债券波动率 | ICE | 付费 | — | — | — | — | 许可 | P2（用 DGS10 日变化的 21 日已实现波动率代替） |

### 2.7 大宗商品与黄金

| ID | 定义 | 来源与序列 | 免费 | 频率·起始 | 滞后 | 修订·V | 仓库 | 许可 | P |
|---|---|---|---|---|---|---|---|---|---|
| `gold_real` | 实际金价（金价 / CPI）分位；日频用 GLD | World Bank [CMO monthly xlsx](https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/CMO-Historical-Data-Monthly.xlsx)（1960 起，2026M11 = 3,821 [local]）；GLD 在 `data/market/us/clean` | 免费 | 月·1960；日·2010 | 次月初 | 极少；**2025-06 口径变化**（从伦敦 PM 定盘价均值改为现货均值）[doc] | 缓存 / 本地 | WB 是 CC BY 4.0 | P0 |
| `gold_ry_beta` | GLD 对 ΔDFII10 的 126 日滚动 β，上行日和下行日分开（`gold_ry_asym_126d`）；GLD–SPY 63 日相关 | 本地 GLD/SPY + FRED DFII10 | — | 日·2010 | T+1 | 无 | 本地可算 | — | P0 |
| `copper_gold` | 铜/金比（CPER/GLD；长史用 PCOPPUSDM / WB 金价） | 本地 CPER（2011-11 起）；FRED `PCOPPUSDM`（1992 起，IMF 月度） | 免费 | 日/月 | T+0 / 约 5 周 | 无 | 本地可算 | IMF 条款 | P1 |
| `cot_gold` | COMEX 黄金 managed money 净多头 / 总持仓，3 年分位 | CFTC Socrata `72hh-3qpy`，代码 088691（实测最新 2026-12-01 [local]） | 免费 | 周·2006（legacy 1986） | 周二持仓、周五 15:30 ET 公布：用 +3 天 | 偶有更正 | 缓存 | 公共领域 | P1 |
| `gvz` | 黄金波动率 GVZ | FRED `GVZCLS` | 免费 | 日·2008-06 | T+1 | 无 | 缓存 | Cboe | P1 |
| `cb_gold` | 央行购金（WGC 季度）；PBoC 黄金储备（SAFE 月度） | WGC Goldhub（需注册，手工）；SAFE | 注册 | 季/月 | WGC 约 5 周，PBoC 约 1 周 | **大**：WGC 曾把 2026Q1 央行购金从 244 吨改为 57 吨 [doc]·按发布自存 | 手工 | WGC 限制再分发 | P2 |
| `sge_premium` | 上海金溢价 | AKShare（SGE）[doc] | 免费 | 日 | T+0 | 无 | 需 AKShare | 网站条款不清 | P2 |

### 2.8 中国

| ID | 定义 | 来源与序列 | 免费 | 频率·起始 | 滞后 | 修订·V | 仓库 | 许可 | P |
|---|---|---|---|---|---|---|---|---|---|
| `cgb10` | 中债 10Y 水平和 6 个月变化；中美 10Y 利差 | 本地 `eastmoney/treasury_yields`（cn10y、us10y）；Tushare `yc_cb` **无权限** [local] | 免费 | 日·2002 | T+1 | 无 | 在库 | 东方财富条款不清 | P0 |
| `cn_funding` | DR007 20 日均值 − 7 天逆回购利率 | ChinaMoney `FrrHis`（FDR007/FR007，实测可用 [local]，FDR007 自 2017 年中 [doc]）；7 天逆回购利率暂无测通的源（PBoC 公告 / AKShare [未核实]）；LPR 用 Tushare `shibor_lpr`（实测 [local]） | 免费 | 日 | 当日收盘后 | 政策利率框架 2024–25 年有改革 [doc] | 新 | ChinaMoney 条款 | P1 |
| `tsf_impulse` | 社融存量同比；信用脉冲 = 12 个月新增社融 / GDP 的 12 个月变化 | Tushare `sf_month`（2002-01 起 [local]）+ `cn_gdp` | Tushare | 月·2002 | **约次月 10–15 日，日期不固定**（10 月数据 11-13 公布 [doc]）。接口不带公布日，要从 `eco_cal` 推 | 口径多次扩充 [doc][细节未核实] | 新 | Tushare 个人 | P0 |
| `m1_m2` | M1 同比 − M2 同比 | Tushare `cn_m`（1990 起 [local]） | Tushare | 月·1990 | 同上，日期不固定 | **M1 2025-01 起换口径，回溯到 2024-01** [doc]：作为新的序列 id 存 | 新 | 同上 | P0 |
| `cn_pmi` | 官方制造业 PMI（及新订单） | Tushare `cn_pmi`（2005-01 起 [local]），字段 `pmi010000` 等 | Tushare | 月·2005 | 当月最后一天 09:30 北京时间 | 不做季调；基本不修订 | 新 | 同上 | P0 |
| `cn_ppi` | PPI 同比（P1 加 CPI） | Tushare `cn_ppi`（1990-12 起）、`cn_cpi` | Tushare | 月·1990 | 约次月 9–10 日 | 少 | 新 | 同上 | P0 |
| `a_breadth` | 全 A 站上 200 日均线的比例；成交额 / 流通市值（20 日）；涨跌停占比 | 本地 `data/market/cn/full-a`（daily、daily_basic、stk_limit；套用 `clean/exclusions.parquet`） | — | 日·2010 | T+0（18:00 后） | 无 | 本地可算（[doc] `equity_cn_hk_empirical.md` 已有实现思路） | — | P0 |
| `a_margin` | 融资余额 / 流通市值；融资买入额占比 | Tushare `margin`（2010-03-31 起 [local]） | Tushare | 日·2010 | T+1 | 无 | 新 | 同上 | P1 |
| `csi300_erp` | 1/PE − cn10y（沪深300） | 本地 csindex 000300 PE + eastmoney cn10y；Tushare `index_dailybasic`（2005-04 起，带 pe_ttm、换手率 [local]） | 免费 | 日·2011（PE） | T+1 | 无 | 在库（`valuation_bands.py`） | 中证条款 | P0 |
| `northbound` | 北向净买入 | Tushare `moneyflow_hsgt`：**2024-08-19 起口径断裂**（north_money 变成成交额量级 8–17 万百万元）[local]；交易所 2024-08 起停发每日净买入 [doc] | — | 日·2014-11 | — | 断点 | — | — | P2（只作历史标签） |

### 2.9 香港

| ID | 定义 | 来源与序列 | 免费 | 频率·起始 | 滞后 | 修订·V | 仓库 | 许可 | P |
|---|---|---|---|---|---|---|---|---|---|
| `hk_peg` | 1M HIBOR − SOFR（或 1M 美债）；USDHKD 距 7.85 的距离；总结余水平 | HKMA API `daily-figures-interbank-liquidity`（含 hibor_overnight、hibor_fixing_1m、强弱方兑换保证、总结余，实测最新 12-04 [local]）；Tushare `hibor`（2002-12 起 [local]）；USDHKD 用 HKMA `er-eeri-daily`（最新 11-30，有几天滞后）或 FXCM | 免费 | 日·2002 | 当天约 19:00 HKT [doc] | 无 | 缓存 / 新 | HKMA 开放 API 条款 | P0 |
| `southbound` | 南向当日净买入（20 日合计）的分位 | 东方财富 `datacenter-web` `RPT_MUTUAL_DEAL_HISTORY`，MUTUAL_TYPE=006（合计）/002/004（实测可用，最新 12-04，NET_DEAL_AMT 3,781 百万元 [local]）。**Tushare 的 south_money 口径已变** [local] | 免费 | 日·2014-11 | 当日收盘后 | 无 | 新下载器（与已有 eastmoney 源同一个 host，需要直连） | 东方财富条款不清 | P0 |
| `hsi_trend` | 恒指相对 200 日均线、回撤 | Tushare `index_global` HSI（1990 起 [local]）；本地 HKCW100 自建指数 [doc] | Tushare | 日·1990 | T+1 | 无 | 新 / 本地可算 | 恒指公司版权 | P1 |
| `hsi_val` | 恒指股息率（月度）；PE 没有免费长序列 | 乐咕乐股 `stock_hk_gxl_lg`（AKShare，1973 起，滞后一个月 [doc]） | 免费 | 月·1973 | 1 个月 | — | 需 AKShare | 网站条款不清 | P1 |
| `ah_premium` | AH 溢价指数 | 新浪只有 2026-07 起 [doc] | — | — | — | — | — | — | P2 |

### 2.10 全球

| ID | 定义 | 来源与序列 | 免费 | 频率·起始 | 滞后 | 修订·V | 仓库 | 许可 | P |
|---|---|---|---|---|---|---|---|---|---|
| `real_yield_global` | 英国、加拿大 10Y 实际利率（判断美国的变化是全球性的还是美国自己的） | BoE GLC real zip（1985 起；**脚本自动下载不稳，要用 curl 手动取** [doc]）；BoC RRB csv（tips 缓存）；Bund 通胀挂钩债未测 | 免费 | 日·1985 | 1–2 天 | BoE 曲线拟合会重估[未核实] | 缓存 | BoE/BoC 条款 | P1 |
| `jgb10` | JGB 10Y（日频） | 财务省 [jgbcme_all.csv](https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/historical/jgbcme_all.csv)（1974 起，最新 2026-11-30 [local]）+ 当月文件 `jgbcme.csv`；`jgbcm.csv` 返回 404 [local] | 免费 | 日·1974 | 1 天 | 无 | 新 | 财务省条款 | P1 |
| `global_pmi` | 全球制造业 PMI | JPM/S&P Global 付费；**免费替代**：用 `eco_cal` 的各国 Markit/官方 PMI 首次公布值（美、欧元区、英、德、法、日、中、印等）自建等权"PMI > 50 的国家占比" | 付费 / Tushare | 月·2010 | 每月第 1–3 个工作日 | 首次公布值 | 新 | S&P Global 版权 | P2 |
| `cli_global` | OECD CLI（G20、中国） | OECD SDMX（实测 [local]） | 免费 | 月 | 约 5–6 周 | 大·无版本档案 | 新 | 同上 | P2 |
| `gpr` | 地缘政治风险指数 | Iacoviello（tips 缓存里有 dta） | 免费 | 日/月·1985/1900 | 数天 | 文本指数会重估 [doc] | 缓存 | 学术 | P2 |

---

## 3. P0 源下载实测（2026-12-06）

### 3.1 成功

**FRED fredgraph.csv**（默认 requests UA）。下表"最新"是 12-05 美东晚上能看到的最后一个观测 [local, `fred_test.py`]：

| ID | 起 | 最新 | 最新值 |
|---|---|---|---|
| DFF / EFFR | 1954-07-01 / 2000-07-03 | 12-03 | 3.89 |
| DFEDTARU | 2008-12-16 | 12-05 | 4.00 |
| DGS2 / DGS10 | 1976 / 1962 | 12-03 | 4.86 / 5.08 |
| DFII10 / DFII5 | 2003-01-02 | 12-03 | 2.95 / 2.77 |
| T10YIE / T5YIFR | 2003-01-02 | 12-04 | 2.11 / 2.10 |
| CPILFESL / PCEPILFE | 1957 / 1959 | 2026-10 | — |
| UNRATE / SAHMREALTIME | 1948 / 1959-12 | 2026-11 | 4.0 / −0.03 |
| ICSA | 1967 | 11-28 | 181k |
| PAYEMS | 1939 | 2026-11 | 159,209k |
| BAMLH0A0HYM2 / BAMLC0A0CM | **2023-12-05** | 12-03 | 3.48 / 0.93 |
| BAA10Y / DBAA | 1986-01-02 | 12-03 | 1.52 / 6.60 |
| BAA / AAA / GS10（月） | 1919 / 1919 / 1953 | 2026-11 | 6.51 / 6.06 / 4.97 |
| NFCI / ANFCI | 1971-01-08 | 11-27 | −0.407 / −0.428 |
| STLFSI4 | 1993-12-31 | 11-27 | −0.143 |
| KCFSI | 1990-02 | 2026-11 | −0.62 |
| SOFR / IORB | 2018-04 / 2021-07 | 12-03 / **12-07（提前登出的生效日）** | 3.93 / 3.90 |
| RPONTTLD / RRPONTSYD | 2000 / 2003 | 12-04 | ≈0 / 0.504 |
| DTWEXBGS / DTWEXEMEGS | 2006-01-02 | 11-27 | 123.99 |
| WALCL / WTREGEN / WRESBAL | 2002-12-18 | 12-02 | 6.738 万亿 / 0.963 万亿 / 2.905 万亿 |
| VIXCLS / VXVCLS / GVZCLS | 1990 / 2007-12 / 2008-06 | 12-03 | 18.46 / 20.31 / 29.18 |
| DCOILBRENTEU / DCOILWTICO | 1987 / 1986 | 12-01 | 98.28 / 86.72 |
| PCOPPUSDM | 1992 | 2026-10 | 14,508 |
| DEXJPUS / DEXCHUS / DEXHKUS | 1971 / 1981 / 1981 | **11-23** | 159.28 / 6.664 / 7.842 |
| THREEFYTP10 | 1990 | 11-27 | 0.873 |
| EXPINF1YR / EXPINF10YR / REAINTRATREARAT10Y | 1982 | 2026-11 | 3.04 / 2.67 / 2.26 |
| MICH | 1978 | 2026-10 | 4.7 |
| T10Y3M / T10Y2Y | 1982 / 1976 | 12-04 | 0.67 / 0.22 |
| GDPNOW（季） / CFNAI / CFNAIMA3 | 2011 / 1967 / 1967 | 2026-10 | 3.10 / −0.06 / −0.05 |
| USALOLITOAASTSAM | 1955 | 2026-10 | 100.96 |
| GACDFSA066MSFRBPHI / GACDISA066MSFRBNY | 1968 / 2001 | 2026-11 | 6.3 / 7.8 |
| M2SL / TB3MS / NASDAQCOM | 1959 / 1934 / 1971 | 2026-10 / 11 / 12-04 | — |

**ALFRED**：`https://alfred.stlouisfed.org/graph/alfredgraph.csv?id=X,X&vintage_date=D1,D2` 一次请求可以返回多个版本列，不需要 API key [local]。实测：

| 序列 | 观测 | 早期版本 | 当前版本 |
|---|---|---|---|
| PAYEMS | 2020-02 | 152,544（2020-04-01 版） | 152,463（2020-05-15 版） |
| NFCI | 2020-03-27 | −0.13 | +0.266 |
| THREEFYTP10 | 2020-03-23 | −0.7026 | −0.4430 |
| SAHMREALTIME | 2020-03 | 0.30 | 0.30 |
| DFII10 | — | 不修订 | 不修订 |
| USALOLITOAASTSAM | 2025-03 | 100.49（2025-06 版） | 99.58 |

EXPINF10YR 在 ALFRED 上返回 404。

**其他源** [local]：
- NY Fed HLW xlsx：末点 2026Q2，单侧估计；有 US/CA/EA 三套，带输入数据表。
- Richmond Fed LM xlsx：新路径可用，2026-06-30 中值 1.85。
- Fed Board DKW_updates.csv：4.6MB，到 2026-10-30。
- NY Fed ACM xls：10MB，月表到 2026-11-30。
- Atlanta GDPNow xlsx：11MB，`TrackingArchives` 到 2026-10-28。
- Shiller ie_data.xls：新链接到 2026-12。
- Damodaran ERPbymonth：2026-12 为 3.97%。
- FINRA：到 2026-10。
- World Bank CMO：到 2026M11。
- CFTC：到 2026-12-01。
- HKMA：到 12-04。
- ChinaMoney FrrHis：到 12-04，FDR007 为 1.27。
- NY Fed SOFR API：可用。
- BIS SDMX `WS_CBPOL`：可用。中国一栏是 1 年期 LPR，2019-08 之前是贷款基准利率。
- OECD SDMX CLI：可用。
- 财政部 DTS（TGA）：到 12-03。
- ECB M3：到 2026-10。
- 财务省 JGB：到 11-30。
- 东方财富南向：到 12-04。

**Tushare**（token 只从环境变量读取，没有打印）[local, `tushare_test.py`、`tushare_depth.py`]：

| 接口 | 起始 / 最新 |
|---|---|
| cn_pmi | 2005-01 起，到 2026-11 |
| cn_m | 1990-01 起，到 2026-10 |
| sf_month | 2002-01 起，到 2026-10 |
| cn_cpi / cn_ppi | 1990-12 起，到 2026-10 |
| cn_gdp | 到 2026Q3 |
| shibor | 2006-10 起 |
| shibor_lpr | — |
| hibor | 2002-12 起 |
| fx_daily | USDCNH.FXCM 2015-01 起；USDJPY.FXCM |
| margin | 2010-03-31 起 |
| index_dailybasic 000300 | 2005-04 起 |
| index_global HSI | 1990 起 |
| us_tycr / us_trycr | 美国名义和实际曲线 |
| eco_cal | 2010 年起有值 |

### 3.2 失败或需要注意

| 项 | 现象 | 处理 |
|---|---|---|
| FRED `GACDINA066MSFRBNY` | 404：ID 写错了 | 正确 ID 是 `GACDISA066MSFRBNY` |
| FRED `WILL5000PR` | 404：已下架 | 用本地 SPY 或 NASDAQCOM |
| FRED `USALOLITONOSTSAM` | 停在 2024-01 | 用 `USALOLITOAASTSAM`（最新 2026-10）或 OECD SDMX |
| FRED `USSLIND` | 停在 2020-02 | 不用 |
| FRED `BAMLH0A0HYM2` 等 ICE 序列 | 只有 2023-12 起 | 长历史用 `BAA10Y`（1986 起）、`BAA − GS10`（1953 起） |
| FRED `SP500` | 只有 2016-12 起（S&P 授权限制） | 用本地 SPY / Shiller |
| Shiller 旧 URL | 停在 2024-09；tips 缓存停在 2023-09 | 先抓 shillerdata.com 首页解析当期链接 |
| EIA `RCLC1d.xls` 期货 | 2024-04-05 后停更 | Brent 期限结构列为 P2（付费） |
| Richmond LM、Atlanta GDPNow 旧路径 | 404 | 已在网页上找到新路径（见主表） |
| Philly SPF（本轮猜的路径） | 返回 HTML | 沿用 tips 缓存的已知路径，在 notebooks 里 |
| 财务省 `jgbcm.csv` | 404 | 用 `historical/jgbcme_all.csv` 加当月文件 |
| ALFRED `EXPINF10YR` | 404 | 克利夫兰模型序列没有版本，只能从现在起自存 |
| Tushare `yc_cb` | 无权限 | 用 eastmoney `cn10y`（在库） |
| Tushare `moneyflow_hsgt` | 北向 2024-08-19 起口径断裂；南向 2024 年已是近似累计量（33k→55k 平滑上升，疑似 ≈ 东方财富 ACCUM_DEAL_AMT/100，未核实） | 南向用东方财富；北向只作 2024-08 之前的历史标签 |
| Tushare `eco_cal` | 每次最多 100 行，同一天会被截断（2012-06-01 不加过滤时没有 ISM） | 必须按 `currency` 过滤并逐日调用。2010–2026 约 4,000 天 × 3 种货币 ≈ 1.2 万次调用，要按积分限速分夜跑 |
| ChinaMoney | `FrrHis` 可用（[doc] 中返回 403 的是 `CcprHisNew`） | 中间价仍未测通 |

---

## 4. 中国数据：Tushare 还是 AKShare

| 需求 | Tushare（主） | AKShare / 直连（备） | 结论 |
|---|---|---|---|
| PMI、CPI、PPI、M0/M1/M2、社融、GDP | `cn_pmi`、`cn_cpi`、`cn_ppi`、`cn_m`、`sf_month`、`cn_gdp` ✓ | — | Tushare |
| 这些数据的**公布日** | 接口本身不带；`eco_cal` 的"中国官方制造业 PMI"等事件带日期和时刻 ✓ | — | 用 Tushare eco_cal 建发布日历；缺的月份按规则保守滞后（PMI 当月末、CPI/PPI 次月 10 日、货币和社融次月 15 日） |
| 中债 10Y | `yc_cb` ✗（无权限） | 东方财富（在库）✓ | 东方财富 |
| SHIBOR、LPR、HIBOR | ✓ | — | Tushare |
| DR007 | 未测 `repo_daily` | ChinaMoney FrrHis 直连 ✓ | ChinaMoney 直连 |
| 7 天逆回购利率 | 未找到接口 | AKShare / PBoC 公告 [未核实] | P1，待定 |
| USDCNH、USDJPY、USDHKD | `fx_daily` FXCM ✓ | — | Tushare |
| CNY 中间价、CFETS 指数 | — | AKShare / ChinaMoney（曾 403） | P2 |
| 两融 | `margin` ✓ | 金十（AKShare）在 [doc] 中断更过 3 周 | Tushare |
| 南向净买入 | 口径断裂 ✗ | 东方财富直连 ✓（不需要 AKShare） | 东方财富 |
| 恒指股息率、AH 溢价、SGE 溢价、新增开户 | — | AKShare（乐咕乐股、新浪、SGE）| P1/P2；只在 throwaway venv 跑，结果存成 CSV 再由正式 ingest 读入 |

AKShare 的规则沿用 [doc] `notebooks/equity_cn_hk_fetch.py`：在 scratchpad 建临时 venv，`pip install akshare==1.20.73`，不进项目 `.venv`。本轮没有新建 AKShare 环境，因为 P0 源都不需要它。

---

## 5. `pit.py` / `registry.py`：已经支持什么，还缺什么

### 5.1 已支持

- **vintage 存储**：`data/macro/<source>/<series>/<fetched_at>.parquet`。内容变化才写新文件，不修改不删除；`macro(..., vintage=t)` 能读到"t 时刻我们手里的那一份"。用于从现在起自存模型输出（HLW、DKW、ACM、CAPE），这个机制已经够用。
- **交易日对齐**：`align(obs, market, lag_sessions)` 按交易日滞后、向前填充、跳过缺失；`macro_aligned()` 套用源级 `LAGS`。
- **因果特征**：`expanding_percentile`（当前值不进历史）、`rolling_percentile`、`change`。
- **提醒滞回**：`regime.py` 的进入/保持阈值，输入缺失时保持原状态。可以直接推广到各支柱的标签。
- **版本号**：`FeatureSpec.key = id@version`。

### 5.2 缺口（按对本指标的影响排序）

1. **滞后按源设置，不按序列设置。** `LAGS["fred"] = 1` 只对 H.15 利率、VIX、OAS 成立：
   - H.10 汇率和美元指数实际滞后 1–2 周（DTWEXBGS 最新 11-27，DEXJPUS 最新 11-23）；
   - 周度的 NFCI、ICSA、WALCL 有固定的发布星期；
   - 月度的 CPI、PCE、PAYEMS 滞后 1–6 周。

   如果把这些序列加进 `fred` 源而不改 `LAGS`，`macro_aligned` 会给出**前视结果**。需要按序列配置发布规则，至少三类：
   - (a) 交易日滞后；
   - (b) 观测期末 + 固定日历天数，或"第 n 个星期 x"；
   - (c) 显式发布日表：来自 ALFRED 首个包含该观测的版本日期、Tushare `eco_cal`，或 FRED release dates（需要 API key）。
2. **没有"首次公布日 / 当时值"的表示方式。** 现在的 vintage 是我们的抓取时刻，最早 2026-11-30。修订序列在此之前的历史，读到的都是今天的修订值。建议：
   - 另设实时表 `data/macro/alfred/<series>/<fetched_at>.parquet`，长格式 `(date, realtime_start, realtime_end, value)`，本身仍按抓取时刻存 vintage；
   - pit 增加 `macro_known(source, series, asof)`：优先 ALFRED 实时表，其次自存 vintage，最后才用最新值；
   - 返回时带 `pit_quality` 标记（A 市场价格不修订 / B 有实时版本 / C 修订但无版本，即事后值）。

   `ingest/macro.store()` 拒绝比现有文件更早的 vintage，也只接受 `date` 加 float 列，所以 ALFRED 和 eco_cal（带 `released_at`、`consensus`）都需要新的 schema，不能硬塞进现有源。
3. **没有陈旧上限。** `align()` 会把最后一个值无限期向前填充。对已经停更的序列（USSLIND 2020-02、FRED 旧 OECD ID 2024-01、ICE OAS 截断之前的历史为空、EIA 期货 2024-04），会产生"看起来仍然有效"的值。每个序列需要 `max_age`，超过就变成 NaN，并在位置图上显示"过期"。
4. **混频对齐和月度快照。** 需要 `snapshot(asof) -> DataFrame`，每行一个因子，列为：
   - 值、观测期、已知时刻、`pit_quality`；
   - 多窗口分位（全样本、2003 年以来、近 10 年），因为 tips-gold 的教训是窗口决定结论；
   - 锚定差（例如减 r\*）、近 3/6 个月变化、陈旧标记。

   月末快照存到 `data/features/macro_position/<asof>.parquet`（可重建）；对外的提醒才写进 `ledger/forecasts/`。`expanding_percentile` 的 `min_periods` 按观测个数计（默认 488，面向日频），月度和季度序列需要按时间长度给最小历史。
5. **市场只有 `us`、`cn`。** 港股的 HIBOR、南向、恒指要对齐到港股日历（`data/market/hk/tushare/hk_tradecal` 已有），需要 `Market = Literal["us", "cn", "hk"]`。中国月度数据按"北京时间公布时刻是否早于决策收盘"处理：PMI 09:30 公布，当天 15:00 收盘可用；美国 08:30 ET 公布，当天 16:00 收盘可用。
6. **registry 没有宏观元数据。** `FeatureSpec` 缺这些字段：输入序列列表、频率、发布规则、`pit_quality`、所属支柱、方向（数值大是"紧"还是"松"）、以及"共享输入"标记。缺少这些，就没法自动检查 §6 的重复计数，也没法在位置图上标注"这一格是事后值"。建议新增 `scope="macro"`，并加 `inputs`、`pillar` 字段，或者另设 `MacroSpec`。
7. **ingest 覆盖面。** 现有 `SOURCES` 只有 3 个 FRED 序列。v1 至少要新增：
   - FRED 约 30 个 ID；
   - ALFRED 实时表（NFCI、ICSA、PAYEMS、CPILFESL、PCEPILFE、THREEFYTP10、UNRATE、USALOLITOAASTSAM）；
   - nyfed_hlw、richmond_lm、fedboard_dkw、shiller、worldbank_cmo、hkma；
   - tushare_macro（cn_m、sf_month、cn_pmi、cn_ppi、fx_daily、hibor、margin、eco_cal）；
   - eastmoney_southbound。

   xls 文件（ACM、Shiller、EIA）需要 `xlrd`，项目 `.venv` 里没有。依赖要加到项目里，或者改用其他格式。

---

## 6. 共享输入（防止重复计数）

| 原始序列 | 进入的因子 |
|---|---|
| DGS10 / DFII10 | tips10、rstar_gap、tp_kw（同一条曲线）、be10（DGS10 − DFII10）、gold_ry_beta、fwd_ey_gap / erp_us、cgb10 中的中美利差 |
| EFFR / DFF | ff_mid（近似）、real_ff、path_2y、funding（SOFR − IORB 与 EFFR 高度共线） |
| 核心 PCE / CPI | core_cpi、core_pce、real_ff（平减项）、gold_real（CPI 平减） |
| GLD | gold_real（日频）、gold_ry_beta、copper_gold |
| SPY / 美股成分 | us_breadth、cape（同一个市场）、vix_ts（隐含波动率） |
| 美元 | usd_broad、usdjpy、usdcnh（广义指数里人民币约 13%、日元约 6%[权重未核实]） |
| 中国货币 | m1_m2、tsf_impulse（M2 和社融高度共线） |
| HIBOR | hk_peg，以及 FRED 美国短端（HIBOR − SOFR） |

建议：位置图按支柱展示，**不做跨支柱合成**（与 `macro-modules.md` 一致）。如果某个视图一定要汇总，同一个原始序列在一个汇总里只允许出现一次。

---

## 7. v1（P0）清单：33 个因子

| 支柱 | P0 因子 | 个数 |
|---|---|---|
| 政策与实际利率 | ff_mid、real_ff、rstar_gap、path_2y、tips10、be5y5y、tp_kw、tips_liq | 8 |
| 通胀 | core_cpi（含 core_pce）、be10、oil | 3 |
| 增长与就业 | claims、sahm、ism_mfg | 3 |
| 信用与金融条件 | credit_long + hy_oas、nfci、funding | 3 |
| 流动性与美元 | usd_broad、net_liq、usdjpy、usdcnh | 4 |
| 风险偏好与估值 | cape、vix_ts、us_breadth | 3 |
| 大宗与黄金 | gold_real、gold_ry_beta | 2 |
| 中国 | cgb10、tsf_impulse、m1_m2、cn_pmi、cn_ppi、a_breadth、csi300_erp | 7 |
| 香港 | hk_peg、southbound | 2 |
| **合计** | | **35 项，合并同源后约 33 个** |

按 PIT 质量分级：
- **A，市场价格，不修订**：约 20 个。可以放心计算历史分位。
- **B，有 ALFRED 实时版本**：claims、sahm、core_cpi/pce、nfci、tp_kw。必须用实时表回填历史。
- **C，修订但没有版本**：rstar_gap（HLW/LM）、tips_liq（DKW）、cape 的最后几行、中国月度数据（修订少，但有口径断点）。位置图上要明确标注"历史分位是事后值"，只用于描述，不进任何回测。

v1 需要的新增下载器：FRED 扩表（按序列设滞后）、ALFRED、nyfed_hlw、richmond_lm、fedboard_dkw、shiller、worldbank_cmo、hkma、tushare_macro（含 eco_cal）、eastmoney_southbound。全部免费，或在用户已有的 Tushare 权限内。

---

## 8. 未解决和未核实

- HLW、LM、DKW、ACM 有没有官方历史版本档案：没有核实。没有的话，只能从现在起自存。
- MICH 在 FRED 上晚 1 个月以上的原因（授权延迟还是更新节奏）没有核实；它在 ALFRED 上是否保留初值也没有核实。
- Tushare `south_money` 2024 年后的具体含义（是否 ≈ 累计成交净买入 / 100）没有核实。北向 2024-08-19 之后的字段含义也没有核实。
- 7 天逆回购利率的稳定免费来源没有测通。
- eco_cal 2010 年之前有没有数据、积分限速多少，没有核实。同一指标的事件名称会变（例如"(五月)"这样的月份后缀），需要做名称归一化。
- ICE、Cboe、Moody's 经 FRED 发布的数据，在私人研究中的再分发边界，只按 FRED 页面的一般说明处理，没有逐条读条款。
- 本文没有做任何实证检验，所以不涉及多重检验计数。所有"P0"只表示数据可得、PIT 可控，不表示有预测力。
