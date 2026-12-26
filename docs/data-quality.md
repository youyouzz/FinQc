# 数据质量检查与清洗规则

代码：`finqc/ingest/quality.py`（检查）、`finqc/ingest/clean.py`（清洗）、`finqc/ingest/tables.py`（共用加载）。
原始数据永不修改；清洗产物可随时删除重建，但行情更新后重建的内容会变，按旧清洗结果建的快照要保留。

## 用法

从仓库根目录运行。**一次只跑一个市场**：美股全量清洗约 1 分钟、峰值约 10GB。DuckDB 默认上限 8GB、10 线程，可用 `FINQC_DUCKDB_MEMORY`、`FINQC_DUCKDB_THREADS` 调整。

```bash
.venv/bin/python -m finqc.ingest.quality cn     # 也可以是 hk / us；有未处理的 error 时退出码为 1
.venv/bin/python -m finqc.ingest.clean cn       # 写出清洗产物和 clean.json
```

| 产物 | 位置 | 内容 |
|---|---|---|
| 检查报告 | `data/runs/qc/{market}-quality.json` | 每项检查的数值、级别、对应的清洗规则 |
| 检查工作库 | `data/runs/qc/{market}.duckdb` | 加载后的工作表；`--reuse` 复用，可删除 |
| 港股 / 美股清洗结果 | `data/market/{hk,us}/clean/` | `daily.parquet`、`instruments.parquet`、`clean.json` |
| A 股排除清单 | `data/market/cn/full-a/clean/` | `exclusions.parquet`、`clean.json` |

检查级别：

- **error**：下载本身有问题（缺交易日、重复、状态日志不符），需要重新下载。
- **warn**：已知的数据源缺陷，`handled_by` 写明由哪条清洗规则处理。
- **info**：策略必须遵守的数据特性（零成交日、缺口），不算缺陷。

## 已发现的问题（2026-11-26 首次检查）

### A 股（Tushare）：基本干净

4,102 个交易日全覆盖，5,860 只股票，1,463 万行；无重复，OHLC 无矛盾；前收盘与复权因子连续性仅 16 行不一致；指数行情、申万行业完整。

| 问题 | 规模 | 处理 |
|---|---|---|
| 北交所股票在 2021-11-15 开市前的新三板成交 | 229 只、81,330 行，最早到 2010 年；无复权因子 / 涨跌停 / daily_basic | `bj_pre_bse`：排除 |
| 北交所 2021-11-15 至 2022-12-30 无复权因子 | 136 只、10,153 行 | `missing_adj_factor`：无复权价 |
| 旧代码与新代码历史重复（000022→001872、000043→001914、300114→302132） | 3 只、7,637 行，不在 stock_basic | `not_in_stock_basic`：排除 |
| 复权因子下降 | 7 处，其中 3 处在 2026-11-23 | `adj_factor_decrease`：待复核 / 重新下载 |
| 财报完全重复行 | 28 / 39 / 15 行（利润表 / 资产负债表 / 现金流量表） | 时点（as-of）层去重 |

### 港股、美股（IndexOne）：共性问题

- **价格只有 2 位小数**：接口本身如此，适配器没有截断。港股 0.25 港元以下的最小价位是 0.001，所以：
  - 港股 34% 的行收盘价低于 0.5 港元（取整误差超过 1%），5.5 万行价格被取整为 0.00；
  - 美股约 8.5% 的普通股行收盘价低于 1 美元。
  - 无法补救，只能打标并在策略中过滤。
- **`delisted_at` 不可靠**：退市日之后仍有数据（港股 173 只中 160 只，美股 5,557 只中 2,296 只）。这些行 98–99% 是零成交量的平盘填充。
- **同一 ID 混入不同公司的历史**：有的 ID 拼接了两家公司（如 AMAC.US 前段是 2010–2011 年的旧公司，后段是 2026 年的新 SPAC）；有的新 ID 回填了旧 ID 的全部历史（如 BIP.US、LEDR.US），同一段历史出现两次。
- **其他**：港股数据截至 2026-11-24（下载时 11-25 尚未发布）；有零星原始数据错误，例如 2233.HK 在 2010-08-20 的收盘价为 695，应为 6.95。

### 美股特有

- IndexOne 的 "Mutual Fund" 类型中有 4,399 只是普通开放式基金（FNARX、VMGRX、TRRAX 等），只有净值、成交量全为 0，不能在交易所交易，约占美股行数的 35%。ETF/ETN 与它们类型相同，靠代码区分：开放式基金代码为 4 个以上字母且以 X 结尾，ETF 没有这种代码。
- 63 行落在交易所休市日（GC.US、INFO.US 等），1 个重复键。

## 清洗规则（ruleset 2）

### 港股 / 美股：按顺序执行

| 规则 | 内容 | 港股 | 美股 |
|---|---|---:|---:|
| `dedupe` | 每个 (id, date) 保留一行 | 0 | 1 |
| `no_reference` | 去掉证券参考表中没有的 id | 0 | 0 |
| `off_calendar` | 去掉 Tushare 交易日历中休市日的行 | 0 | 63 |
| `open_end_fund` | 去掉开放式基金（`^[A-Z]{4,}X\.US$` 且类型为 Mutual Fund） | 0 | 4,399 只 / 1,574 万行 |
| `price_spike` | 去掉单日 ×5 或 ÷5、次日反转的尖峰 | 378 | 830 |
| `stitched_history` | 拆分 ID：缺口超过 365 天且复权价跳变 3 倍以上，或缺口超过 3 年。前段改为 `<id>@<首日>`；其余缺口视为长期停牌，不拆 | 2 | 137 |
| `delisting_tail` | 去掉 `delisted_at` 之后、最后成交日之后的零成交行 | 12,879 | 72,790 |
| `duplicate_history` | 同代码两个标的的成交收盘价重合 ≥80%（且 ≥20 行）时去掉较短者 | 0 | 25 只 / 43,653 行 |
| `zero_price` | 取整为 0 的原始价 / 复权价置空（引擎要求原始价为正） | 55,013 | 140,110 |
| `adj_stuck`（ruleset 2，2026-12-14） | 复权收盘价连续 ≥5 个交易日完全不变、而原始收盘价在这段里变动 ≥5% 的整段行：供应商的复权序列冻住了，不是真实价格。标记并计入 `adj_imprecise`，不删行 | 118,654 行 | 33,395 行 |

清洗后：港股 2,812 个标的、761 万行；美股 15,279 个标的、2,968 万行。

`daily.parquet` 列：`instrument_id, source_id, symbol, session, open, high, low, close, volume, split_adj_close, adj_open, adj_close, market_cap, tradable, price_imprecise, adj_imprecise, adj_stuck`。

- `tradable`：成交量大于 0，且开盘、收盘价为正。
- `price_imprecise` / `adj_imprecise`：原始价 / 复权价低于 0.5，此时 2 位小数的取整误差可能超过 1%；`adj_imprecise` 也包括 `adj_stuck` 行。**策略的信号和股票池必须跳过这些行。** 美股快照（`finqc/engine/snapshot.py`，快照版本 2 起）把这两类行当作停牌：不给价格、不能成交，引擎沿用上一个价格。
- `adj_stuck`：复权价冻住的区段（见上表）。例：CSC（BBG000BGFZR8）2012-11-06 至 2016-05-24 共 892 个交易日复权收盘恒为 6.36，原始收盘在 30–71 之间；复权价不动使波动率、最大日涨幅为 0，低风险类因子会把它排在最前（F5 前视审计发现，见 `docs/factor-loop/待拍板.md` 第 7 条）。复权价 ≥ 0.5 的这类区段约 200 段；其余本来就低于 0.5。质量检查对应 `adj_close_stuck`。

`instruments.parquet` 的 `listed_on` / `delisted_on` 遵循引擎 `Instrument` 的约定：`delisted_on` 是第一个不在股票池内的交易日；仍在交易的标的为空。所有行都落在各自的上市区间内。

### A 股：排除清单

引擎的 full-A 面板直接读取原始数据，所以 A 股只输出 `exclusions.parquet`，列为 `ts_code, start_date, end_date, rule, action, rows`。使用方按 `action` 处理：

- `drop`：去掉该区间的行；
- `no_adjusted`：该区间不使用复权价；
- `review`：人工复核或重新下载。

## 维护

- 每次增量下载后先跑 `quality`，出现 error 就停下排查；然后重跑 `clean`。
- 修改规则时提升 `clean.RULESET_VERSION`，并在实验记录中写明 ruleset 版本和 `clean.json` 中的 `outputs` 哈希。
- 多个 DuckDB 进程不能共用临时目录：各进程会覆盖对方的溢写文件，导致崩溃或**静默算错**。`tables.connect` 已为每个进程分配独立目录，不要改回共用。

## A 股每日增量（`finqc/ingest/cn.py`）

TradeMaster 的全市场计划只覆盖到 2026-11-25；新开计划会把全部财报重下一遍，所以增量由 FinQc 自己做，**不写 TradeMaster 的 `raw/` 和 catalog**。

```bash
python -m finqc.ingest.cn --update                       # 补到最近一个已完成的交易日
python -m finqc.ingest.cn --update --through 2026-11-27  # 只补到指定日期
python -m finqc.ingest.cn --update --dry-run             # 只列出要补的交易日
```

- **范围**：已有 `daily` 最后一个交易日之后的每个上交所交易日，取计划里的 6 个按日端点（`daily`、`adj_factor`、`daily_basic`、`stk_limit`、`suspend_d`、`stock_st`，字段与计划一致）；8 个基准指数的 `index_daily` 新增区间；当年的 `trade_cal`（SSE、SZSE）；`stock_basic` 全量快照（D/G/L/P）。
- **截止规则**：北京时间 18:00 之后当天才算完成（`daily_basic` 17:00 前更新完），否则只补到前一交易日。一个交易日 6 个端点全部成功，且 `adj_factor`、`daily_basic` 行数不少于 `daily` 的 98%，才写入该日；遇到第一个不完整的交易日就停止，不会越过缺口写后面的日子。
- **存储**：`full-a/updates/<dataset>/<key>@<抓取时间>-<内容哈希前 12 位>.parquet`，内容与同 key 最新文件相同就不写；每次运行在 `full-a/updates.jsonl` 追加一行记录。`updates/` 和 `raw/` 一样不可重建，需要备份。
- **读取**：`tables.tushare_scan` 和 `features/pit.py` 合并 `raw/` 与 `updates/`：按日数据集按交易日、`index_daily` 按 (代码, 日期)、`trade_cal` 按 (交易所, 日期) 取最新一次抓取；`stock_basic` 只用最新快照。
- **复权**：Tushare 的 `adj_factor` 是累计因子，历史值不随新事件改写（2026-11-30 抽查 2025-01-03 的 5,386 只股票，与计划下载的值完全一致），所以只拉新交易日即可。
- **待办**：财报（`income`、`balancesheet`、`cashflow`、`fina_indicator`）和申万行业成员尚未增量更新。建议按公告日增量：用 `*_vip` 接口按 `ann_date` 或 `period` 拉取新披露，写入同一 `updates/` 结构，as-of 层按 `ann_date`/`f_ann_date` 取当时可见的版本。

## 美股 / 港股每日增量（`finqc/ingest/update_indexone.py`）

```bash
python -m finqc.ingest.us --root data/market/us --update
python -m finqc.ingest.hk --root data/market/hk --update
```

- **港股基金**。默认只取普通股、REIT 和 Equity。先在独立目录核实 IndexOne 权限、日线和复权，再给要取基金的每次港股增量设置 `FINQC_HK_FUNDS=1`。只取公开登记表 `[funds]` 中在 XHKG 以港元交易、代码唯一的 `Mutual Fund`。清单无法唯一匹配时记录 `hk_fund_unmatched`。不要给初次全市场下载设置此开关。
- **失败隔离**。增量先按原批次取股票，再按基金逐只请求。首次、停用后恢复及上次失败的基金补整段历史，其他基金查相同的重叠窗口，遇复权基准变化再重取历史。基金请求失败、空表、最新交易日缺行等逐只记在 `updates.jsonl` 的 `hk_funds`，不算股票失败。质检和清洗只在工作表中排除当次失败或停用的基金 ID（`hk_fund_excluded_ids`），原始证据和日志保留。若股票请求或共用参考数据失败，仍按原规则停止该市场更新。周报显示取不到的基金和原因。
- **退回**。取消每日环境中的 `FINQC_HK_FUNDS`，再跑一次正常的港股更新、质检、清洗。也可依次执行 `FINQC_HK_FUNDS=0 .venv/bin/python -m finqc.ingest.hk --update`、`.venv/bin/python -m finqc.ingest.quality hk`、`.venv/bin/python -m finqc.ingest.clean hk`，每步成功后继续。关闭后的增量不会再请求已记入状态或待重试的基金。检查最新一条 `updates.jsonl` 中 `hk_funds` 为空，且 `failures` 为 0。无需删状态、清缓存或恢复备份。只改环境变量不会改写已有清洗表。
- **统计范围**。香港市场汇总先用 `clean.json` 核对两张清洗表的哈希，并检查每个 `instrument_id` 唯一对应一个证券类型。缺失、重复或版本不符时报缺。月末排名、广度、市值与换手仍只计原三类。基金报价走 `pit.watch_prices`，剔除不可交易行和两种低精度行。纳入基金后重建的清洗表及哈希会变化，旧快照保留原样。直接读取清洗表的探索脚本也须按 `instrument_id` 关联证券表并按 `security_type` 筛选，尤其是 `equity_cn_hk_module_probe.py` 和 `macro_position_cnhk_probe.py`。
- **截止规则**：只取到"最近一个已收盘交易日"（Tushare 交易日历；美股收盘 16:00 纽约后 1.5 小时、港股 16:00 香港后 2 小时）。IndexOne 盘中就会返回当天的行，这些行不请求。收盘后几个小时内 IndexOne 仍会修订最新一天的价格（全量下载在美东晚间运行，存下的 2026-11-25 收盘价有约 3,900 只与次日返回的不同），所以最新一天可能是初值，下次更新的窗口会把它替换掉。
- **窗口**：从当前数据最后一个交易日往前 7 个交易日开始，到截止日为止；按 1,000 个 id 一批查询（`id in [...]`）。窗口里的行按"最新抓取优先"替换已有行，修正后的K线和补发的行由此生效；中间漏跑几天会自然补上。
- **复权基准**：IndexOne 的全复权价在每次分红、拆股后整体改写历史，拆股复权价在拆股后改写，原始收盘价不变。所以在重叠交易日上，**原始收盘价不变而 splitAdjClose 或 adjClose 变了**（价格为 2 位小数，差 > 0.005 即为真实变化），说明复权基准变了，整段重拉该证券 2010 年起的历史（25 个 id 一批，超过行数上限时自动对半拆分）。原始收盘价变了只是K线修正，不重拉。另外这些情况也整段重拉：已有的重叠行在新返回里消失、停牌后复牌（重叠期内没有已存行，无法校验）、此前为空的证券开始有数据、新上市证券。
- **读取**：`tables.load_indexone` 读取所有 `indexone*/` 缓存，同一 (id, 日期) 取抓取时间（各缓存 `indexone.duckdb` 的 `fetched_at`）最新的文件；同一文件内的重复仍交给 `dedupe` 规则。证券参考表同样取最新抓取。`status_rowcount_mismatch` 改为只比较状态记录 `[first, last]` 区间内的行数（之后的行来自增量）。
- **记录**：增量缓存在 `indexone-updates/`，重拉和新上市证券的状态写入 `eod_status-updates.jsonl`，每次运行在市场根目录 `updates.jsonl` 追加一行（截止日、窗口起点、查询数、行数、重拉 id、新上市 id、失败 id）。必需请求无失败的运行才把数据窗口的 `end` 推进到截止日（`tables.indexone_window`）；有失败时下次运行重复同一窗口，并重试上次没拉成的整段历史。`indexone-updates/` 和其他 `indexone*/` 一样不可重建，需要备份。
- **参考数据**：每次更新刷新 IndexOne 证券列表（发现新上市）和 Tushare 的 `us_basic`/`hk_basic`、交易日历。日历只拉到当天：读日历的代码（`features/pit.py`、`clean` 的 `cal`）会把未来的交易日当成缺数据。
- 每次更新后照常跑 `quality`、`clean`。
