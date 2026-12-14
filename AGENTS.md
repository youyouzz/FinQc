# FinQc Agent Guide

FinQc 是私有研究系统：A 股、港股、美股日频数据下载到本地，在其上构建指标、因子、模型、策略、风控、研究评估与 AI。TradeMaster 只作为执行引擎。QuantConnect 暂不使用，调研见 `docs/quantconnect-mcp/README.md`。

## 总原则

**自己写的东西都放在 FinQc。** TradeMaster 是同事的公开仓库（这里以 fork + submodule 引入），当作锁定版本的第三方库使用，只用其中三样：

- `trademaster.backtest`：快照、按目标权重成交、记账、净值；
- `trademaster.data` 的下载器：IndexOne、Tushare（含 A 股全市场下载 `tm-research-full-a` 及其限速客户端 `trademaster.research.tushare.RateLimitedTushareClient`）；
- `trademaster.reporting` 的绩效指标函数。

它的 `factors`、`signals`、`strategies`、`research`、`e2e` 是同事的参考实现，可以读、可以借鉴（Apache-2.0，重写时注明出处），但不作为 FinQc 的框架，也不 import。只有被引擎卡住时（bug、内存、缺少市场规则）才改 TradeMaster：单独开分支，按可被上游接受的标准写（英文文档、测试、spec），并在 `docs/engine-changes.md` 记一行原因。**绝不放策略、台账、AI 或任何私有内容**——fork 是公开的。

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
| `jobs/` | 定时任务：`daily.sh`（增量下载 → 质量检查 → 清洗）。 |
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

- **AI 不进入回测决策。** 回测中的任何信号、仓位、风控都来自确定性代码，不调用大模型。大模型记得历史走势，让它在历史时点做判断等于作弊。
- AI 负责：提出假设、写代码、读摘要写报告、做**带时间戳的前瞻**预测与简报。
- 所有检索与数据读取强制按 as-of 日期过滤，不得读取决策时点之后的信息。
- AI 只能在 `ledger/forecasts/`、`ledger/briefs/` 新增文件，不修改已有记录；`ledger/experiments/` 的新实验需先写预注册。
- 优化闭环：AI 提议 → 预注册 → 回测 → 样本外验证 → 人工审核。每个策略族有试验预算；holdout 只用一次；结论需过 DSR/PBO。
- 宏观 / 风控预测每周存档并按 Brier 分评分；连续达标的部分才可固化为规则。

## 数据规则

- `data/market/{cn,hk,us}`：行情与财务（Tushare：A 股；IndexOne：港股、美股，Tushare 补参考数据）。美股财报在 `market/us/fundamentals/<view>/`，每次抓取一个修订版本，每条报表带 `available_date`（可用日），按时点读取见 `features/fundamentals.py`。`data/macro/<source>/<series>/`：宏观与指数估值，每次抓取存一个修订版本（vintage）。`data/fx`：汇率。`data/text`：新闻与政策文本及索引。
- 每日增量：`jobs/daily.sh` 依次更新美股、港股、A 股与宏观数据，跑 `quality`、`clean`；周六另外全量刷新美股财报。增量写入 `market/{us,hk}/indexone-updates/`、`eod_status-updates.jsonl`、`market/cn/full-a/updates/`，每次运行在各市场根目录的 `updates.jsonl` 追加一行；同一行情以最新一次抓取为准。
- `market/*/raw`、增量目录与 `updates.jsonl`、`market/*/fundamentals/`、`macro/`、`text/` 不可重建，需备份；`market/*/clean`、`features/`、`models/`、`snapshots/`、`runs/` 可由原始数据重建，可清理。港股 / 美股的原始数据是 `indexone*/`、`tushare/` 和 `eod_status*.jsonl`。
- 回测只用清洗后的数据：港股 / 美股读 `clean/`，A 股套用 `clean/exclusions.parquet`；`price_imprecise` / `adj_imprecise` 行不进入信号。
- 密钥（`TUSHARE_TOKEN`、`INDEXONE_API_KEY`）只从环境变量读取，不写入代码、日志、manifest 或台账。

## 运行环境

- Mac mini M6，12 核，32GB；日常应用（Claude、Cursor 等）占用约 17–19GB，留给研究任务的约 13GB。
- 实测峰值内存（2026-12-14）：美股全量清洗约 10GB（DuckDB 8GB、10 线程，约 1 分钟）；一次回测约 2GB、一次 IC 约 1GB，都只用一个核。
- 重任务（清洗、质量检查、建快照）同一时间只跑 1 个，旁边最多再跑 1 个回测或 IC；没有重任务时，回测和 IC 最多并行 5 个。
- DuckDB 的内存上限和线程数在 `finqc/ingest/tables.py`，默认 8GB、10 线程；关掉日常应用的夜间任务可以用环境变量 `FINQC_DUCKDB_MEMORY`、`FINQC_DUCKDB_THREADS` 调高。每个进程用自己的临时目录；只读需要的列。
- 回测从仓库根目录运行，并显式传入 `data/` 下的路径，避免 TradeMaster 把 `data/`、`artifacts/` 写进自己的目录。
