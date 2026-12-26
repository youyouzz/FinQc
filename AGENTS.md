# FinQc Agent Guide

FinQc 统一负责经济与金融研究、投资决策支持和个人财务分析：A 股、港股、美股日频数据下载到本地，在其上做指标、因子、模型、策略、风控和研究评估。TradeMaster 只作为执行引擎。FinQc 独立运行，不调用 PersonalAgent，也不自动读取个人知识库。

## 先看哪里

| 任务 | 入口 |
|---|---|
| 中国公报、人口、财税、房地产、信用、点预测 | [china-macro](skills/china-macro/SKILL.md)、[运行与恢复](docs/china-macro.md) |
| 全球宏观位置、跨市场资金 | [macro-position](skills/macro-position/SKILL.md)、[资金口径](docs/market-flows.md) |
| 长期配置、周报、企业估值、定时任务 | [long-term-investment](skills/long-term-investment/SKILL.md)、[运行手册](docs/long-term-research.md) |
| 共用对象、报告引用、跨期跟踪 | [shared-research](docs/shared-research.md) |
| 选股因子、市场信号 | [stock-factors](docs/stock-factors.md)、[market-signals](docs/market-signals.md) |
| 数据质量、清洗、每日增量 | [data-quality](docs/data-quality.md)、`jobs/daily.sh` |
| 等作者拍板的事 | [open-decisions](docs/open-decisions.md) |

## 目录与分层

只能向下 import，`tests/test_layout.py` 检查：`ingest < features < models < strategies < engine < research < ai`。

| `finqc/` 下 | 职责 |
|---|---|
| `ingest/` | 取数、质量检查、清洗 |
| `features/` | 指标、因子、市场状态规则。按时点读取只有 `pit.py` 一个入口，共用宏观列在 `macro_inputs.py`，标的在 `instruments.toml` |
| `models/`、`strategies/` | 因子组合与权重；打分 → 持仓、仓位叠加、控仓，纯函数 |
| `engine/` | 唯一接 TradeMaster 回测的地方：快照、适配器 |
| `research/`、`ai/` | 回测与报告入口、评估、DSR/PBO、跟踪；简报与前瞻预测 |

研究步骤和报告写法在 `skills/`，代码不导入它。`notebooks/` 是临时探索，不被任何代码 import。

## 硬规则

1. **TradeMaster 是同事的公开仓库**（fork + submodule），当作锁定版本的第三方库。只有 `engine/` 和 `ingest/` 能 import 它的回测、下载器和限速客户端；`factors`、`signals`、`strategies` 只可借鉴。被引擎卡住时才改：单独开分支，按上游标准写，原因写在提交说明里。**绝不放策略、台账、AI 或任何私有内容。**
2. **所有数据读取都经过 `pit.py`**，决策时点只看到已公布的数据。特征只做因果计算，在截断的历史上重算结果必须不变。
3. **指标、规则、模型都带 `id@version`**，定义或参数变了就升版本。实验记录写明 TradeMaster commit、`snapshot_id`、各版本和 FinQc commit。
4. **AI 不进入回测决策**，信号、仓位、风控都来自确定性代码：大模型记得历史走势，让它在历史时点做判断等于作弊。AI 只提假设、写代码、写报告、做带时间戳的前瞻预测，检索一律按 as-of 过滤。
5. 优化闭环：AI 提议 → 预注册 → 回测 → 样本外验证 → 人工审核。每个策略族有试验预算；holdout 只用一次；结论需过 DSR/PBO。
6. `ledger/` 只追加。AI 只能在 `forecasts/`、`briefs/` 新增文件；`experiments/` 的新实验需先写预注册。预览、补写和历史复盘不写预测、不登记跟踪。未经验证的结果不进入交易规则。
7. 回测只用清洗后的数据：港股 / 美股读 `clean/`，A 股套用 `clean/exclusions.parquet`；`price_imprecise` / `adj_imprecise` 行不进入信号。
8. 多人并行分析时只由一人更新数据，其余只读。不同来源只做同期核对，不互相覆盖。

## 隐私与密钥

- 私人资料只保存在 Git 忽略的 `data/private/`。不得将身份、家庭、账户、资产、持仓、交易或相关报告写入 Git、子模块、外部工具或定时任务提示词。不得强制添加被忽略的私有文件。定时研究只读公开研究面板，家庭复盘由本机程序独立处理，只返回状态和路径。见 [长期研究运行手册](docs/long-term-research.md)。
- 观察范围和跟踪记录不得写入 Git，Skill 里不写私人资料。
- 密钥（`TUSHARE_TOKEN`、`INDEXONE_API_KEY`）只从环境变量读取，不写入代码、日志、manifest 或台账。

## 备份与清理

- `market/*/raw`、增量目录与 `updates.jsonl`、`market/*/fundamentals/`、`macro/`、`text/` 不可重建，需备份；`market/*/clean`、`features/`、`models/`、`runs/` 可由原始数据重建，可清理。`snapshots/` 不能清理：行情每次更新后清洗结果都会变，旧快照无法按原样重建，而回测记录引用它们。港股 / 美股的原始数据是 `indexone*/`、`tushare/` 和 `eod_status*.jsonl`。
- `jobs/backup.sh <目录>` 复制上一条列出的不可重建数据并逐个校验，默认不含 `data/private/`。源目录或目的地里有链接时拒绝执行。
- 中国公报的检查记录、原始预测、报告对照基准和版本文件都要备份。停用字段时保留旧库的[历史字段定义](finqc/ingest/china/sqlite_v1.py)。

## 运行环境

- Mac mini M6，32GB，日常应用之外约剩 13GB。重任务（清洗、质量检查、建快照，峰值约 10GB）同一时间只跑 1 个，旁边最多再跑 1 个回测或 IC；没有重任务时，回测和 IC 最多并行 5 个。
- 用 `.venv/bin/python` 从仓库根目录运行，回测显式传入 `data/` 下的路径，避免 TradeMaster 把 `data/`、`artifacts/` 写进自己的目录。
