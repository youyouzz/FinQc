# 因子研究自动推进（factor loop）

作者用 `/loop` 让 AI 无人值守地做美股选股因子研究：提假设 → 写族计划 → 实现 → 在发现样本上跑 IC 和回测 → DSR/PBO → 审计 → 起草 holdout 预注册。**loop 不跑 holdout，也不写 `ledger/`**，这两步留给作者。启动用的提示词在 `prompt.md`。

本文件是所有子代理的共同规矩，派代理时让它先读这里和根目录 `AGENTS.md`。

## 样本：哪些能看，哪些不能碰

| 样本 | 用途 | 说明 |
|---|---|---|
| 美股市值前 500，2011-01-07 至 2022-12-30 | **发现样本**，loop 随便用 | 只通过截断快照 `data/snapshots/us-disc2022-b23b91a92c33` 读（2026-12-14 数据修复后重建；第一轮用的 `us-disc2022-2777fab6e507` 含坏价格，不再用），快照里没有 2023 年以后的行情，物理上看不到 |
| 美股 2023-01-03 以后的任何收益 | 保留，时间 holdout | 作者按预注册跑，一个族只跑一次 |
| 美股市值 501–1000 | 已用过一次（`ledger/experiments/20261130-*`） | 不再当 holdout，loop 也不用 |
| 美股市值 1001 名以后 | 保留，截面 holdout | 需要 `--buffer 2000` 的快照，作者决定何时建 |
| A 股、港股的个股收益 | 保留 | 另开研究线，不在本 loop |

**已知污染，写结论时照实说**：`docs/stock-factors.md` 里 2023–2026 年的表现（成长股主导、`us_combined@1` 落后 SPY）已经被看过。时间 holdout 对新因子仍有意义，但"知道那几年是什么行情"这件事无法撤销。

## 文件放哪

| 路径 | 内容 | 谁写 |
|---|---|---|
| `docs/factor-loop/进度.md` | 每批做了什么、提交号、停在哪 | 主会话 |
| `docs/factor-loop/待拍板.md` | 要作者决定的事，编号递增，只追加 | 任何代理 |
| `docs/factor-loop/trials.csv` | **每一次**回测和 IC 运行一行，只追加，失败的也记 | 跑命令的代理 |
| `docs/factor-loop/families/<族编号>-<名>.md` | 族计划 → 结果 → 审计 → 结论 | 该族的代理 |
| `docs/factor-loop/预注册草稿/` | 过了候选门槛的族的 holdout 预注册草稿 | 该族的代理 |
| `finqc/features/`、`models/combine.py`、`strategies/` | 新因子、新组合，照 `docs/stock-factors.md` 的分工表 | 实现代理 |
| `data/runs/factor-loop/` | 运行输出（不进 git） | 跑命令的代理 |

### `trials.csv` 的列

```
time_utc,family,trial_id,kind,config,snapshot,finqc_commit,run_dir,sharpe,ic_mean,ic_t,status,note
```

- `kind`：`ic`、`backtest`、`baseline`、`recheck`。`baseline`（`us_combined@1`、SPY）不计入试验数；`recheck` 是已有配置在修正后的数据上重跑，也不计入。
- `status`：`ok`、`failed`、`abandoned`。中途放弃的配置也要记，它们同样算试验。
- 累计试验数 = `docs/stock-factors.md` 已有的 14 个 + 本文件里 `kind=backtest` 且 `status!=failed` 的行数。DSR 一律用累计数。

### 已关闭方向的代码

F1、F2、F3、F5 未通过，代码已于 2026-12-24 从主干删除，标签 `closed-research-20261224` 保留全部实现和测试。族文件里提到的 `f1_ic`、`combined_f2`、`--buffer-exit` 等只在那里有。要复算旧结果：

```
git worktree add ../finqc-closed closed-research-20261224
```

F4 的代码保留（`models/weighting.py`），因为 `combined_cluster` 还没拍板。

五份复算审计 `families/F*-审计-复算.md` 也只在这个标签里。结论都是逐值复现、通过；F1 只有一处记录笔误，已在 `trials.csv` 追加更正行。

`trials.csv` 有些行是先跑、后提交，`finqc_commit` 记的那个提交里还没有当时用的代码。复算时用下面这些首次包含代码的提交，或直接用上面的标签：

| 行 | 记录的提交 | 首次包含代码的提交 |
|---|---|---|
| F1-I01、I02、I03 | 8c23079 | 879cbba |
| F2-I01 至 I06 | 9558a30 | 6cb8bd6 |
| F3-I01 至 I04 | e2f785f | 6496733 |
| F4-I01 至 I07 | 085d200 | 069cbcd |
| F5-R00 | be09645 | 0baa91a |
| DF-combined、DF-combined-vt15、DF-price、DF-F4-B06 | 2720cbb + 未提交的数据修复 | a7506e9 |

## 一个族怎么走

1. **调研**：出处、原始定义、在大盘股和近十年的已知衰减。TradeMaster 的 `factors`、`signals` 可以读、借鉴（注明出处），不 import。
2. **族计划**（`families/<族>.md` 的"计划"一节）：假设、每个因子的精确定义和方向、要跑的配置清单（不超过预算）、看哪些指标、什么结果算失败。**先提交，再跑任何东西**；提交时间就是这一族的探索预注册。之后要加配置，在计划末尾追加一行理由，计入预算。
3. **实现**：因子带 `id@version`，登记到 `registry.py`；必须有截断历史不变测试（在截到 t 日的历史上重算，t 日的值不变）；财报类只读 `pit` 给的、`available_date` 不晚于决策日的报表。`ruff`、`mypy`、`pytest` 全过才能跑。
4. **运行**：IC 用 `python -m finqc.research.factor_ic <发现快照> --end 2022-12-30`，回测用 `python -m finqc.research.us_equity <发现快照> ...`，输出放 `data/runs/factor-loop/`。每次运行立刻追加 `trials.csv`。
5. **过拟合检查**：`python -m finqc.research.overfit`，选中的配置对本族全部配置算 PBO，DSR 用累计试验数。
6. **审计**（两个独立代理，不给它们看作者代理的结论，只给命令和代码）：
   - 前视审计：逐个读新因子代码和测试，找用到决策日之后信息的地方（含 `shift` 方向、财报日期、市值日期、退市处理）；
   - 复算审计：从 `trials.csv` 的命令重跑选中配置和基线，关键数字（夏普、IC 均值）相差超过 1% 就算不通过。
7. **结论**：写进族文件的"结论"一节，状态三选一：`未通过，关闭`、`过了候选门槛，审计已过，待作者确认`、`审计未过，待拍板`。

## 候选门槛（全部在发现样本内）

- 相对 `us_combined@1` 基线（同一快照、同一持仓规则）的夏普差 > 0，且 block bootstrap 90% 区间下限 > −0.05；
- DSR ≥ 0.95（累计试验数）；
- 本族 PBO ≤ 0.5；
- 年换手不超过基线的 1.5 倍。

过了门槛只做一件事：在 `预注册草稿/` 写 holdout 预注册，格式照 `ledger/experiments/20261130-us-midcap-combined-voltarget.md`：固定规则、要跑的命令、事先定好的通过标准、结果的用法。**不跑。**

## 机器限制（Mac mini M6 32GB）

- 重任务（清洗、质量检查、建快照，峰值约 10GB）同一时间只跑 1 个，旁边最多再跑 1 个回测或 IC；没有重任务时，回测和 IC（峰值约 2GB、1GB，单核）最多并行 5 个。详见 `AGENTS.md`「运行环境」。DuckDB 临时目录每个进程一个；只读需要的列。
- 不往 `.venv` 装任何包。需要新依赖（如 scikit-learn、lightgbm）的，写进 `待拍板.md`。
- 从仓库根目录运行，显式传 `data/` 下的路径。

## 不做

- 不跑 holdout，不建 `--buffer 2000` 快照，不读 2023 年以后的美股收益（包括用完整快照"顺手看一眼"）。
- 不写 `ledger/`，不改 TradeMaster（引擎问题写进 `待拍板.md`）。
- 不改已有因子、`us_combined@1`、`vol_target@1` 的定义（后两者在模拟盘里）；要改就新建一个版本号。
- 不 push，不删文件，不碰本 loop 以外的研究文件。
- 两个代理不改同一个文件。提交前 `git diff --stat`，只提交自己的改动。
- 密钥不进代码、日志和文档。
