# FinQc Agent Guide

FinQc 统一负责经济与金融研究、投资决策支持和个人财务分析。A 股、港股、美股日频数据下载到本地，在其上构建指标、因子、模型、策略、风控、研究评估与 AI。TradeMaster 只作为执行引擎。QuantConnect 暂不使用，调研见 `docs/quantconnect-mcp/README.md`。

## 项目分工

- 中国经济公报、人口结构、财政税收、房地产、货币信用、汇率情景和点预测复盘用 [china-macro](skills/china-macro/SKILL.md)。全球市场位置、跨市场资金和历史分位用 [macro-position](skills/macro-position/SKILL.md)。长期配置、购买力、宽基风格、商品与企业估值用 [long-term-investment](skills/long-term-investment/SKILL.md)。
- 金融数据、分析代码、方法与验证记录统一在 FinQc 维护。PersonalAgent 负责生活服务、通用检索和个人笔记管理。FinQc 独立运行，不调用 PersonalAgent 或自动读取个人知识库。私人财务复盘仍由本机隔离程序处理。

基金申赎、市场广度、跨境交易和持仓按[资金面板](docs/market-flows.md)统一计算。基准与产品在 `instruments.toml` 维护。长期研究和宏观位置共用同一份计算，价格与成交额不代表资金净流向。

三个 Skill 共用[研究对象、报告引用和复核规则](docs/shared-research.md)。共用原始列在 `finqc/features/macro_inputs.py` 定义修订和公布规则，统计函数放在 `basic_stats.py`。从 `subjects.catalog` 取得稳定 id，跨报告用 `report_index` 的固定引用。公开报告只发布公开证据，跨期问题只追加到本机研究区。复核提醒不自动修改判断或触发交易。

## 总原则

**自己写的东西都放在 FinQc。** TradeMaster 是同事的公开仓库（这里以 fork + submodule 引入），当作锁定版本的第三方库使用，只用其中三样：

- `trademaster.backtest`：快照、按目标权重成交、记账、净值；
- `trademaster.data` 的下载器：IndexOne、Tushare（含 A 股全市场下载 `tm-research-full-a` 及其限速客户端 `trademaster.research.tushare.RateLimitedTushareClient`）；
- `trademaster.reporting` 的绩效指标函数。

它的 `factors`、`signals`、`strategies`、`research`、`e2e` 是同事的参考实现，可以读、可以借鉴（Apache-2.0，重写时注明出处），但不作为 FinQc 的框架，也不 import。只有被引擎卡住时（bug、内存、缺少市场规则）才改 TradeMaster：单独开分支，按可被上游接受的标准写（英文文档、测试、spec），原因写在提交说明里。**绝不放策略、台账、AI 或任何私有内容**——fork 是公开的。

## 目录

| 路径 | 职责 |
|---|---|
| `finqc/ingest/` | 取数、质量检查、清洗（所有数据源）。每次下载后跑 `quality`、`clean`，见 `docs/data-quality.md`。 |
| `finqc/features/` | 所有指标和因子（个股 / 市场 / 宏观 / 资金流），以及唯一的按时点读取入口 `pit.py`。 |
| `finqc/models/` | 因子组合、机器学习。 |
| `finqc/strategies/` | 打分 → 持仓、风控与市场状态规则、策略配置。纯函数，不依赖引擎。 |
| `finqc/engine/` | 唯一接 TradeMaster 回测的地方：快照构建、`on_close` 适配器、回测入口。 |
| `finqc/research/` | 评估、统一摘要、预注册、holdout、DSR/PBO、台账 API。 |
| `finqc/ai/` | AI 提假设、自动挖因子、简报、预测、新闻。见下方 AI 规则。 |
| `skills/` | 项目级 AI 工作流。每项以 `<name>/SKILL.md` 为入口，`.agents/skills` 和 `.claude/skills` 都链接到这里。 |
| `jobs/` | 运行脚本。`daily.sh` 负责增量下载、质检和清洗，`long_term.sh` 负责长期研究面板和独立的本地复盘。 |
| `notebooks/` | 临时探索，不被任何代码 import。 |
| `ledger/` | 实验、预测、简报记录，只追加，见 `ledger/README.md`。 |
| `docs/` | 调研与设计文档。 |
| `data/` | 本地数据（不进 git），见下方数据规则。 |
| `TradeMaster/` | 引擎 submodule（fork 的 `finqc` 分支）。进入该目录工作时遵守 `TradeMaster/AGENTS.md`。 |

## 依赖规则（`tests/test_layout.py` 强制检查）

1. **只有 `finqc/engine/` 和 `finqc/ingest/` 能 import `trademaster`。** 其他模块需要引擎类型时从 `finqc.engine` 取。
2. **分层只能向下 import**：`ingest < features < models < strategies < engine < research < ai`。`notebooks/` 是终点，没有模块 import 它。引擎代码永远不 import `finqc`。
3. **所有数据读取都经过 `finqc/features/pit.py`**：它负责公布时间与滞后规则，保证决策时点只看到已公布的数据。特征函数只做因果计算（滚动、扩展窗口），在截断的历史上重算结果必须不变。
4. **指标、规则、模型都带 `id@version`**，定义或参数变了就升版本。实验记录写明 TradeMaster commit、`snapshot_id`、特征 / 规则 / 模型版本和 FinQc commit。

## AI 规则

- 长期理财的定时任务只指定 [long-term-investment](skills/long-term-investment/SKILL.md) 和运行模式。研究步骤与报告写法在 `skills/` 维护，严禁写入私人资料。确定性计算留在 `finqc/`，各层不导入 Skill。
- 公开标的及产业关联在 [instruments.toml](finqc/features/instruments.toml) 维护。资产、行业和企业研究方法在长期研究 Skill 的 `references/` 维护。共用宏观字段、频率和公布滞后统一定义于 [macro_inputs.py](finqc/features/macro_inputs.py)，各面板分别保留时点过滤和变换口径。
- 跨期问题只用 [tracking](finqc/research/tracking.py) 在当前研究目录追加，保留最初判断和后续修正。预览、补写和历史复盘不登记，事件提醒需核对原始披露。观察范围与记录不得写入 Git。宏观位置每次运行归档到独立目录，不覆盖同日旧版。
- **AI 不进入回测决策。** 回测中的任何信号、仓位、风控都来自确定性代码，不调用大模型。大模型记得历史走势，让它在历史时点做判断等于作弊。
- AI 负责：提出假设、写代码、读摘要写报告、做**带时间戳的前瞻**预测与简报。
- 所有检索与数据读取强制按 as-of 日期过滤，不得读取决策时点之后的信息。
- AI 只能在 `ledger/forecasts/`、`ledger/briefs/` 新增文件，不修改已有记录；`ledger/experiments/` 的新实验需先写预注册。
- 优化闭环：AI 提议 → 预注册 → 回测 → 样本外验证 → 人工审核。每个策略族有试验预算；holdout 只用一次；结论需过 DSR/PBO。
- 宏观 / 风控事件概率每周存档并按 Brier 分评分。中国公报的机械点预测按当期报告的实际生成时间去重追加，联网和离线报告均适用。只读预览、历史复盘、`--no-forecast` 和单独刷新不写中国点预测。复核使用原来源首次取得的公布值，报告数值误差。未经验证的结果不进入交易规则。

## 数据规则

- `data/macro/cn_official/<feed>/` 单独保存中国公报的完整 Parquet 版本。读取走 `pit.china_releases` 或 `pit.china_versions`，同时检查公布日期和实际取得时间。与 Tushare 等来源只做同期核对，禁止互相覆盖。首次取得前无可见数据。检查记录、原始预测、综合报告对照基准和版本文件都要备份。停用字段时保留旧库对应的[历史字段定义](finqc/ingest/china/sqlite_v1.py)。
- `jobs/daily.sh` 和长期研究的 `--sync`、`--refresh` 都按期检查十组中国公报，每轮只更新一次。多人并行分析时共享同一批次数据，只由一人更新，其余使用只读预览。见[公报运行与恢复](docs/china-macro.md)。

- `data/market/{cn,hk,us}`：行情与财务（Tushare：A 股；IndexOne：港股、美股，Tushare 补参考数据）。美股财报在 `market/us/fundamentals/<view>/`，每次抓取一个修订版本，每条报表带 `available_date`（可用日），按时点读取见 `features/fundamentals.py`。`data/macro/<source>/<series>/`：宏观与指数估值，每次抓取存一个修订版本（vintage）。`data/fx`：汇率。`data/text`：新闻与政策文本及索引。
- 每日增量：`jobs/daily.sh` 依次更新美股、港股、A 股与宏观数据，跑 `quality`、`clean`；周六另外全量刷新美股财报。增量写入 `market/{us,hk}/indexone-updates/`、`eod_status-updates.jsonl`、`market/cn/full-a/updates/`，每次运行在各市场根目录的 `updates.jsonl` 追加一行；同一行情以最新一次抓取为准。
- `market/*/raw`、增量目录与 `updates.jsonl`、`market/*/fundamentals/`、`macro/`、`text/` 不可重建，需备份；`market/*/clean`、`features/`、`models/`、`runs/` 可由原始数据重建，可清理。`snapshots/` 不能清理：行情每次更新后清洗结果都会变，旧快照无法按原样重建，而回测记录引用它们。港股 / 美股的原始数据是 `indexone*/`、`tushare/` 和 `eod_status*.jsonl`。
- 回测只用清洗后的数据：港股 / 美股读 `clean/`，A 股套用 `clean/exclusions.parquet`；`price_imprecise` / `adj_imprecise` 行不进入信号。
- 密钥（`TUSHARE_TOKEN`、`INDEXONE_API_KEY`）只从环境变量读取，不写入代码、日志、manifest 或台账。
- 私人资料只保存在 Git 忽略的 `data/private/`。不得将身份、家庭、账户、资产、持仓、交易或相关报告写入 Git、子模块、外部工具或定时任务提示词。不得强制添加被忽略的私有文件。定时研究只读公开研究面板，家庭复盘由本机程序独立处理，只返回状态和路径。见 [长期研究运行手册](docs/long-term-research.md)。

## 运行环境

- Mac mini M6，12 核，32GB；日常应用（Claude、Cursor 等）占用约 17–19GB，留给研究任务的约 13GB。
- 实测峰值内存（2026-12-14）：美股全量清洗约 10GB（DuckDB 8GB、10 线程，约 1 分钟）；一次回测约 2GB、一次 IC 约 1GB，都只用一个核。
- 重任务（清洗、质量检查、建快照）同一时间只跑 1 个，旁边最多再跑 1 个回测或 IC；没有重任务时，回测和 IC 最多并行 5 个。
- DuckDB 的内存上限和线程数在 `finqc/ingest/tables.py`，默认 8GB、10 线程；关掉日常应用的夜间任务可以用环境变量 `FINQC_DUCKDB_MEMORY`、`FINQC_DUCKDB_THREADS` 调高。每个进程用自己的临时目录；只读需要的列。
- 回测从仓库根目录运行，并显式传入 `data/` 下的路径，避免 TradeMaster 把 `data/`、`artifacts/` 写进自己的目录。
