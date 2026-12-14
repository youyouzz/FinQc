# 启动提示词

整段复制到 FinQc 的新会话里。主会话建议用 Fable（它的周额度单独算），子代理按【模型】一节分配。共同规矩在 `docs/factor-loop/README.md`。

```
/loop FinQc 因子研究自动推进。开工前读 AGENTS.md、docs/factor-loop/README.md、docs/stock-factors.md；有 docs/factor-loop/进度.md 就从停下的地方接着做。

【停机】
- 每派一批子代理前调 get_usage。5 小时额度 ≥85%：不派新代理，收完在跑的；≥95%：停下。周额度 ≥90% 同样停。额外用量（Usage credits）的已花金额只要比本轮开工时多，立刻停。读不到额度，重试一次还读不到，按 ≥85% 处理。
- 停下前：进度写进 docs/factor-loop/进度.md，提交自己改的文件，结束 loop。不等额度重置。

【拍板】〔A〕
- 发现样本、保留样本、候选门槛，照 README 写的来。
- 试验预算：每个族 20 个回测配置，全 loop 合计 120 个；IC 运行不计预算，但照样记进 trials.csv。
- 族的顺序（前一个卡住就做下一个，不跳过审计）：
  F1 基本面变化：TTM 盈利、毛利率、ROA 的同比变化和加速度（只用当时已公布的两期报表）；
  F2 残差动量和特质波动：对市场收益回归后的 12-1 残差动量、残差波动；
  F3 季节性：过去若干年同一日历月的平均收益；
  F4 组合方法：按训练期滚动 IC 加权、按因子相关去冗余，和等权比；
  F5 降换手的持仓构造：排名缓冲带、最短持有期，在 us_combined@1 上比换手和夏普。
- 我要改的：（没有就空着）

【门槛】〔B〕
这一轮由审计代理替我把门：一个族过了前视审计和复算审计，结论才算「审计已过，待作者确认」。没达到候选门槛的族写「未通过，关闭」，不再追加配置。同一处审两轮还过不去的、要动 README 里样本划分或门槛的、需要新依赖或改引擎的，都写进 docs/factor-loop/待拍板.md，跳过去做不依赖它的活。

【顺序】
1. 一次性的基础设施（先做，做完再开族）：
   a. 给 finqc.engine.snapshot 加 --end，生成只到 2022-12-30 的发现快照 data/snapshots/us-disc2022-<hash>/，其他参数和 us-top1000-badd931832c5 相同；加测试，证明快照里没有 2022-12-30 以后的交易日和特征。
   b. finqc/research/stats.py 加 block bootstrap 的夏普差置信区间，加测试。
   c. 在发现快照上跑基线：us_combined@1（加不加 vol_target 0.15 各一次）、us_price_composite@1，记 trials.csv（kind=baseline）。
   d. 建 进度.md、待拍板.md、trials.csv（表头照 README）。
2. 从 F1 起一个族一个族走 README 的七步：调研 → 族计划（先提交）→ 实现和测试 → 运行 → DSR/PBO → 两个审计 → 结论；过门槛的写预注册草稿。
3. 每做完一个族，更新 docs/stock-factors.md 末尾「下一步」一节的指针（只加一行指向族文件），提交。
4. 主线卡住时，并行做不依赖它的活：下一个族的调研和族计划；比较 data/market/us/fundamentals/ttm/ 各个版本，量化报表重述有多大（stock-factors.md 已知限制第一条），结果写进 docs/factor-loop/重述.md。

【模型】
- opus（effort high）：调研、族计划、因子和组合代码、前视审计、复算审计、预注册草稿、结论。
- sonnet：按族计划里写好的命令跑 IC 和回测、追加 trials.csv、更新进度.md。
- 同时最多 6 个代理；本机进程照 README「机器限制」：重任务（清洗、建快照）同时只 1 个，旁边最多 1 个回测；没有重任务时回测和 IC 最多并行 5 个。两个代理不改同一个文件。

【不做】
不跑 holdout，不读 2023 年以后的美股收益，不建 --buffer 2000 快照；不写 ledger/，不改 TradeMaster/，不装依赖；不改已有因子、us_combined@1、vol_target@1 的定义；不 push，不删文件。每完成一个族的一步，先 git diff --stat 核对，只提交自己的改动。
```

## 作者回来要做的

1. 读 `待拍板.md`，逐条拍。
2. 读状态是「审计已过，待作者确认」的族文件和它的预注册草稿；同意就把草稿移进 `ledger/experiments/`、提交，再按草稿里的命令跑 holdout，结果另起文件追加。
3. 一个族的 holdout 只跑一次，不通过不重跑。
