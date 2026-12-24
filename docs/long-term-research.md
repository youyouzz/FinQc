# 长期研究运行手册

T3 每周调用 [$long-term-investment](../skills/long-term-investment/SKILL.md)。研究内容在 Skill 内维护，分为[周报](../skills/long-term-investment/references/weekly.md)、[月度宏观](../skills/long-term-investment/references/monthly.md)、[季度企业](../skills/long-term-investment/references/quarterly.md)和[大宗商品与资源股](../skills/long-term-investment/references/commodities.md)。本手册说明本机脚本、数据隔离与计算口径。

## 运行

在 FinQc 根目录使用已有虚拟环境。环境变量沿用日常取数任务。试改 Skill 时先用只读预览。其余命令会按真实时钟检查或创建存档，不能指定过去的预测时间。

| 命令 | 用途 |
|---|---|
| `jobs/long_term.sh --preview` | 单独使用。只列最近两期研究的时间、标志和文件路径，按从新到旧排列。没有存档时返回 `[]`。不联网、不写入、不启动家庭复盘 |
| `jobs/long_term.sh --sync` | 周末完整流程。运行已有的三地增量、质检和清洗，周六按原规则刷新美股财报，再更新所需宏观数据、出报告和检查半年任务 |
| `jobs/long_term.sh --refresh` | 股票市场已更新时，刷新宏观和商品数据并生成报告 |
| `jobs/long_term.sh` | 不联网，仅使用本地数据。仍会按本周状态写入或结算预测 |
| `jobs/long_term.sh --full` | 离线重做完整观察面板，不覆盖任何旧报告。可叠加刷新选项 |
| `.venv/bin/python -m finqc.research.household --due-only` | 仅在本自然半年尚未复盘时执行。不带此选项时按新输入另存一次 |

生成流程只允许单实例运行。每个自然月、自然季第一次生成时，快照的 `monthly`、`quarterly` 分别为真。两项可同时触发。已有重任务时先等它完成。市场更新失败保留旧清洗结果并标注观测日。若只有某个市场在更新，切勿并行启动第二次下载。运行环境未提供密钥时，不寻找或输出密钥，报告取数缺口。调度由本机 T3 Code 项目负责，运行时项目和数据盘须可访问。脚本自身不安装后台服务。

[中国宏观公报](china-macro.md)的采集频率与月报展示分开。每次 `--sync` 或 `--refresh` 都检查十组公报，按期补缺，含汇率中间价和人口年报。完整同步中，日常增量将公报更新交给研究面板统一执行，每轮只检查一次。上一次离线或失败不会阻止下次补缺。月度或 `--full` 报告的 `china_macro` 展示其中八组的 27 项指标。刷新与独立命令共用写锁。未成功的来源或锁冲突会出现在 `fetch_failed` 中，已有数据附统计期、公布日和取得时间。离线生成只读已有版本，周报预览和补写沿用归档快照。该流程不发布中国专题点预测。

完整同步在同一批次内复用已校验的宏观序列。周报只引用截止时已生成的有效专题报告，不会为补齐引用而启动两项专题任务。新增行业、查询报告和跨专题开题见[跨专题研究与复核](shared-research.md)。

## 标的与跨期跟踪

公开基准和行业对照维护在 [instruments.toml](../finqc/features/instruments.toml)。每个标的有唯一 id。上期所铝用 `shfe:al`，世界银行月均铝价用 `wb:aluminum`，两者属于同一 `aluminum` 基准，各自保留报价单位、观察期和来源。证券用 `sec:<含市场后缀的代码>`。代码或交易所变更需人工核对后用 `related` 关联，旧记录保留原 id。调整公开配置时更新版本。

换代码时，从本地分组移除旧代码，在 `instruments` 中保留形如 `{"id":"sec:OLD.US","name":"原代码","retired":true}` 的条目。新代码正常登记并添加 `"related":["sec:OLD.US"]`。旧代码退出行情、例行检查和联动提醒，仍可查阅和跟进原有问题，不能新开问题。

本机已有的 `universe.private.json` 继续可用，无需转换。保留 `as_of` 和原有分组，可在 `instruments` 数组补充标签、行业、上下游关系和频率。示例只用虚构的证券代码，勿覆盖现有配置。

```json
{
  "as_of": "2026-01-01",
  "groups": {"行业样本": {"DEMO.US": "示例公司"}},
  "instruments": [
    {"symbol": "DEMO.US", "industry": "铜", "tags": ["资源企业"],
     "related": ["shfe:cu", "wb:copper"], "cadence": "quarterly"}
  ]
}
```

同一证券只查一次行情，显示名按本机分组、本机补充项、公开配置的顺序取首个，标签与关联取并集。多组名称不同会保留别名。身份冲突或关联到不存在的标的会在联网前报错。只做观察的现金、债券、房地产或指数专题可设置 `kind` 为 `cash`、`bond`、`real_estate` 或 `index`，填写如 `cash:cny` 的 id 和名称，不填证券代码。默认每月复核，不自动下载报价。新建行业时优先补[行业模板](../skills/long-term-investment/references/industries/)和公开引用关系。已有数据源可以直接接入，新来源先补取数、按时点读取和测试。公司用[企业模板](../skills/long-term-investment/references/company.md)，无需按股票创建 Skill。

新快照保存 `instruments`、按基准归集的 `benchmarks` 和 [reviews](../finqc/research/reviews.py) 生成的 `tracking`。`subject_ids` 保存本期可跟踪的对象，`research.reports` 和 `research.events` 保存公开来源和新增事件。例行检查、数据变化和研究问题分别处理。

- `routine` 按 `weekly`、`monthly`、`quarterly` 在上海时间每个 ISO 周、自然月或自然季第一次出报告时提示。首次出现的标的列入建档，`--full` 复核所有标的。
- `alerts` 不受例行频率限制。除证券行情和新财报外，同合约周收盘价或世界银行月均价环比绝对变化达到 5%、交割仓库库存或仓单周变化达到 10% 时，提示复核品种及直接关联企业。上期所按本期数值减去交易所公布的增减量还原基数，换月不拼接不同合约。基数非正、数据缺失或过期时跳过。周行情和库存独立判断更新日期，同一观察日重跑不重复提示涨跌。阈值只决定要核查什么。
- `pending` 列出每个未结案问题最新的判断和记录 id，`original` 保留首期判断、原预测与目录名。证券行情供应商标识变化时标记 `identity_changed`，暂停沿用旧问题，须核实是否发生代码复用。`due` 表示日期已到，`active` 表示标的仍在本期范围内。移出标的后仍可跟进此前的问题。政策、项目进度等用 `next_event` 指明要核对的公告，需人工查证，不自动判断事件发生或论点成立。

### 追加和复盘

[tracking](../finqc/research/tracking.py) 只对本机公开研究区操作。同一标的允许有多个独立问题，按 `thread` 分别追溯，不要把账户和持仓信息写进来。读取历史时按实际写入时间倒序，`current` 标出每个问题截至指定时点的最新记录。下面的命令均为只读。

```bash
.venv/bin/python -m finqc.research.tracking history --instrument shfe:al
.venv/bin/python -m finqc.research.tracking history --instrument shfe:al --as-of 2026-12-01T10:00:00+08:00
.venv/bin/python -m finqc.research.tracking due
```

`due` 返回已到日期的未结案问题，以及仅约定了事件的问题。可用 `--on YYYY-MM-DD` 查看指定日期前需核查的项目，记录可见性仍受 `--as-of` 限制。旧版快照可以回看，不能伪造当时的判断。

正式研究可按快照登记。用户明确要求从公报或宏观因子开始跟踪时，也可[按公开报告登记](shared-research.md#从公报开题在周报复核)。将下列示意中的 `snapshot` 换成当期最新的研究目录名，替换成已核对的内容与原始来源，先做无写入校验。通过后在同一命令的 `append` 后加 `--write` 才会保存。记录的 id 和时间由系统生成，校验返回的临时 id 不可用于跟进。

```bash
.venv/bin/python -m finqc.research.tracking append <<'JSON'
{
  "snapshot": "20261226T100000-research", "instrument_id": "shfe:al",
  "question": "库存下降能否持续？", "thesis": "单周下降仍需后续周报验证",
  "assumptions": ["交割仓库范围可比"], "evidence": ["本期同口径周报"],
  "counter_evidence": ["连续两周回升"], "sources": ["上期所库存周报，填写实际日期和链接"],
  "forecast": "未来两周累计库存下降", "next_event": "后续两期交割仓库周报"
}
JSON
```

新问题省略 `follows`。后续仍用最新研究目录和相同标的 id，`follows` 填该问题上一条正式记录的 `id`。填写新的 `thesis`、实际结果 `actual`、偏差原因 `deviation` 和新增证据。更正用 `kind=correction`。证据不足保留 `status=open` 并重填下一次核验事件或 `next_review`（上海日期，不能早于写入日）。证实用 `confirmed`，证伪用 `refuted`，其他结案用 `closed`。记录以 `track-*.private.json` 独占新增，无法覆盖、回填时间或把同一问题接到另一标的。历史复盘、预览和补写不新增记录。

## 隔离和审计

- `data/private/research/universe.private.json` 只含公开标的和研究范围。每次生成 `YYYYMMDDTHHMMSS-research/`，内有 `report.private.md` 和 `snapshot.private.json`。AI 分析另建同目录 `analysis.private.md`，只用公开信息，独占创建，不重写。更正另加带时间的文件。
- `data/private/household/` 仅供用户和本地家庭理财复盘程序使用。自动研究不得读取、转发或总结其中任何内容，终端只返回成功路径、跳过或错误类型。两次运行不重复生成同一自然半年的例行报告。没有新账单时保留资料日期，不能据此推算收益。
- 所有私有目录仅属主可进入，文件仅属主可读写。程序检查 Git 忽略规则、已跟踪文件和软链接。Git 忽略不提供磁盘加密，换机需另行安全备份，不使用远端仓库备份。程序没有交易接口。禁止把私人资料放进示例、测试、日志、提示词、Git 台账或子模块。
- 只含公开信用利差的预测及评分放在 `ledger/forecasts/`。归档采用真实时间、独占写入和独立评分文件。不要自动执行 git add、commit、push。Git 的本地历史可用于审计，研究数据不会由任务自动发送至 GitHub。

## 本地半年复盘

半年复盘由本地程序单独生成。按币种列出金融资产、已确认的流动储备和可长期投资的闲置资金。后两项不得重复计算，未确认就留空。核对日常预算、经常性非工资收入、净租金减少时的现金差额及已核实的区间实际收益，不把资金流入当作收益。

## 商品数据

离线运行 `.venv/bin/python -m finqc.features.commodities` 可检查公开数据覆盖，不读取观察池，不生成研究或预测。快照的 `commodity_coverage` 与终端使用同一口径。上期所逐品种检查主合约、周涨跌、结算和两个近月，库存表检查库存、仓单及两项增减，世界银行逐项检查月均价、环比、同比。有空缺或过期时命令返回非零并列明字段，其他可用观测仍可供报告引用。可用 `--root` 指向另一套含 `macro/` 的数据根目录。

`--sync` 和 `--refresh` 更新以下公开数据。单独运行 `.venv/bin/python -m finqc.ingest.macro --source shfe shfe_stock worldbank` 只更新这三类数据，不生成研究或家庭报告。保留每次有变化的版本，旧报告不补写。

- `shfe_weekly@1` 在上海时间周五 18 时以后检查[上期所周报](https://www.shfe.com.cn/reports/tradedata/dailyandweeklydata/)。遇休市日的 404 在同周回找，不跨周补价。价格来自 `shfe/weekly`，选随后 12 个交割月中有成交、持仓最大的合约，同持仓优先成交量和较近月份。周涨跌直接取交易所该合约的收盘价差。价差固定为下月减下下月结算价，缺一项就留空。换月须核对合约代码。
- `shfe_stock/{al,ao,cu}` 分别读取铝、氧化铝、铜交割仓库的库存与仓单总计，核对上周、本周与增减。独立列示报告日，不混入厂库和社会库存。超过七天的周报标为过期。每张表的日期、原始链接和抓取版本随快照 `commodities` 保存。
- [世界银行 Pink Sheet](https://www.worldbank.org/en/research/commodity-markets) 的 `worldbank/cmo` 在快照 `macro` 中保留。月均价须同时满足版本已抓取和月末后五天的保守滞后。环比和同比严格匹配上月和上年同月，缺月留空。旧版本未采集的品种同样留空。
- 三家电解铝企业作为行业对照加入现有 A 股行情查询，沿用原有分组和名称，不改本地观察名单。LME 现货与三个月价差、国内社会库存、项目进度、公司权益销量和成本仍需逐期查询披露。缺项不得用期货价格、证券评级或旧研报补齐。

## 计算边界

- `monitor@3` 只读截止时刻已抓取且达到发布滞后的版本，无合格版本则缺失。行情须有合格清洗批次，最晚到已收盘交易日，复权回撤使用本地可用样本。A 股使用排除表。港美不使用两类精度不足的报价，只在同一证券积累至少 52 个有效的历史周 PE 后计算分位。宏观分位仅将当期与先前有效正值比较。每次存档后不重算覆盖。滚动清洗库不能用于回放过去的原始数据状态。
- `commodity_profit@1` 供正向价格敞口的资源企业做条件推算。情景利润等于基期归母利润加价格变化对应的税后权益增量和其他净变化。以市值除以假设正常化 PE 得到所需利润，再反解商品价。亏损时模型按零派息且不报 PE，缺可比自由现金流时不报覆盖率。未计存量现金分红或借款分红，不从单季峰值自动年化。
- 五个有效交易日涨跌至少 5%、回撤首次达到 30%、PE 向下穿过第 10 百分位、短债或高收益债利差变动至少 25 bp 仅触发核查。收盘超过七天不触发估值试算。财报按可用日及 `conservative@1` 筛选。报表币种不同、样本过旧或缺失时不推断比率。
- `fcf_sensitivity@1` 以市值和 TTM FCF 推算每股现金流。年末价格等于每股现金流乘退出倍数。按目标回报折现得到情景起始价。现金利率仅作静态比较，初始版本没有股息、税费、换汇或终值概率。属于统一敏感性试算，不能直接当成企业公允价值。
- `dividend_exit_pe@1` 适用于有派息记录的手工核查。按假设的每股盈利增长率、派息比例及退出 PE 推算股息和期末售价，返回内部收益率、满足回报门槛的起始价与现价隐含增长。与只计价格回报的 FCF 情景分开解读。
- `hy_widen_28d@1` 对 [FRED 美国高收益债 OAS](https://fred.stlouisfed.org/series/BAMLH0A0HYM2) 发起每个 ISO 周至多一次的前瞻记录。到期日为发布日加 28 个日历日。取到期日起七日内首个观测，相对预测时最新值增加至少 0.50 个百分点则为 1，缺数不评分。基准为无重叠四周窗口的加一平滑频率，至少 12 个窗口。Brier 为概率与结果之差的平方，越小越好。连续周预测的结果区间重叠，不可将样本数当作独立试验次数，不直接转成交易规则。
- `household_finance@1` 只核对当前资产、预算和已实现回报。按同日交叉汇率换算支出，不假设可转移资金。真实区间收益只用已核对的无出入金时段，发生入金或提款要分段，不能将短期收益年化外推。
