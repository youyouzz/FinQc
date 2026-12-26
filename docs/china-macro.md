# 中国宏观公报的运行与恢复

入口是 [china-macro](../skills/china-macro/SKILL.md)。本项目直接解析公开公报。运行不需要 PersonalAgent、个人笔记或市场密钥。从 FinQc 根目录使用已有虚拟环境。统计口径、发布窗口和人口参数见[方法说明](../skills/china-macro/references/methodology.md)。

## 例行使用

```bash
.venv/bin/python -m finqc.research.china_macro status
.venv/bin/python -m finqc.research.china_macro analysis --preview --module population
.venv/bin/python -m finqc.research.china_macro analysis --preview --module industry
.venv/bin/python -m finqc.research.china_macro analysis --preview --as-of 2026-12-23
.venv/bin/python -m finqc.research.china_macro backtest
```

以上操作只读。无历史版本时看 `no_snapshot`，不补入以后才抓取的值。写入操作共享一个内核写锁。退出码 1 时先查 `errors`，可用公报仍然保留。退出码 2 时检查参数、写锁和目录。

| 操作 | 联网 | 写入 |
|---|---|---|
| `update` | 仅查到期和缺口 | 公报版本与检查记录 |
| `run` | 同上 | 公报、报告及变化的机械点预测 |
| `analysis`、`analysis --offline` 或 `run --offline` | 否 | 当期报告及变化的机械点预测 |
| `analysis --no-forecast` | 否 | 只写报告及其缓存 |
| `run --no-forecast` | 仅查到期和缺口 | 公报、报告及其缓存 |
| `analysis --as-of 日期` 或 `run --as-of 日期` | 否 | 独立历史报告，不发布预测 |

先用 `update` 取数，再用 `analysis` 出报告，可以在断网时记录预测。记录时间是生成报告的真实时间。新记录的 `mode` 标明在线或离线。相同指标、目标期、预测值和算法不会重复记录。查看 `forecasts_added` 核对条数。只想读报告内容时加 `analysis --preview`，不会推进综合报告的对照基准。

默认数据根始终是 FinQc 项目的 `data/`。显式传入 `--data-dir` 时，相对路径按调用者所在目录解析。请传数据根，避免传入存放旧 SQLite 的目录或 `data/macro/`。隔离试验使用空目录，测试预测只进该目录内的 `ledger/forecasts/`。项目真实数据对应仓库根的 `ledger/forecasts/`。按需备份以下路径。

| 路径 | 内容 |
|---|---|
| `data/macro/cn_official/<feed>/` | 每次变化保存一个 UTC 时间戳命名的全量 Parquet 版本。列包含统计期起点、原期别、公布日、取得时间、链接、版本编号、各数值字段 |
| `data/macro/cn_official/checks.json` | 各期检查时间、结果及分来源故障冷却。检查时间不参与计算发布日期 |
| `data/macro/cn_official/imported_forecasts.json` | 导入时保留的历史机械点预测，使用原发布时间复核。后续记录单独追加 |
| `data/macro/cn_official/reported.json` | 旧库有上次综合报告记录时，保留该报告每组最后使用的版本编号和最大统计期，用于首次对照 |
| `data/reports/china_macro/` | `latest.md` 为综合报告，专题和历史文件独立命名。当期综合报告和专题报告分别在 `reports/`、`modules/` 成对保存正文及清单，引用用 [report.ref](shared-research.md#找到可引用的报告)。历史回放单独保存，原有文档和图表归入 `legacy/` |
| `ledger/forecasts/*-china-macro-*.json` | 正式运行新增的公开点预测，按估计值减首次取得实绩计算误差。不能把事后修订当首值 |

[读取入口](../finqc/features/pit.py)按北京时间的公布日及带时区的实际取得时间过滤。综合报告中的原值重算和官方可比同比分别保留。`cross_checks` 只核对共同统计期，不拼接来源或覆盖现有序列。长期研究月度面板也使用同一读取入口。

## 刷新与复核

[日常增量](../jobs/daily.sh)和[长期研究](../jobs/long_term.sh)的 `--sync`、`--refresh` 都检查全部公报，含人民币中间价和人口年报。每组按各自的发布时间、缺口及失败冷却决定是否发请求。一次完整同步由研究面板统一执行公报更新，避免重复抓取。单独执行日常增量时，结果在 `data/runs/daily/logs/china-macro-*.json`。这些更新均不发布中国公报预测。日常增量的 `--skip-download` 和长期研究的离线、预览模式不抓公报。

单独补工业企业用 `update --module industry`。工业生产、企业利润、产能利用率和制造业调查共用国家统计局数据发布目录。首次检查近 13 个月及 5 个季度，约需 45 至 50 次请求。制造业调查一页含 13 个月，回填期沿用该页发布日期。四组分开存版、按各自最新期展示，利润和产量缺单月时不由累计数倒推。最新期缺项见 `coverage` 的 `missing_fields`。

工业稿解析失败时，`errors` 列出期次和原因，其余期次继续入库。近期坏稿至少隔 7 天重查，较早的缺期按 30 天间隔复查。修复解析器后可用 `update --module industry --retry` 提前重试。

货币与信用同时读取金融统计报告和住户人民币信贷表，外汇同时读取银行结售汇与代客涉外收付款公报、外储公告和官方储备资产表。住户余额与黄金储备各自独立更新，查一个年度各需目录、年度页和附件共 3 次请求。住户表在月末后第 12 天起检查，若最新月份尚未列出，次日起每天运行更新时会再查一次，单个年度每次仍需 3 个请求。两张表的旧月都按实际取得的版本使用，黄金数据只供本机研究。财政报告按一般公共预算、全国和地方政府性基金预算并列单月和两月支出，缺可比基数时不报差分同比。

解析器新增字段后，例行更新只会在一周复查时补上最近三个整月和两个季度，更早的期次要强制重查一次。以就业模块为例，它正好选中统计局的月度和季度两组：

```bash
.venv/bin/python -m finqc.research.china_macro update --force --module employment
```

强制重查只覆盖默认窗口，月度是最近 15 个整月，季度是 9 个季度。要补更早的期次，另加 `--back-to 2025-09`，窗口就向前延长到该月，只对这一次有效，不会缩短默认窗口。最早到 2024-01，每多一期约多一次请求。

输出的 `new` 是新期次的读数个数，`filled` 是旧期补读新字段的个数，`revised` 和 `revisions` 只含真正改过的旧值。`errors` 按组写失败原因，`coverage` 的 `missing` 列默认窗口内库里没有的期次。综合报告开头同样把“旧期补读新字段”与修订分开写，没有变化的组不列。附表第一次就没有某一行时，只有对应的新字段缺省，最新一期会列入 `missing_fields`，更早的期次不提示。已经存过的字段在重查时消失，或要读的行重名而无法区分，则报错并保留旧版本。

金融统计、财政收支、地方债、结售汇的旧期补列需一次性重查。例行更新不会补齐整个历史窗口。需要完整回填时运行 `.venv/bin/python -m finqc.research.china_macro update --module money,debt,fiscal,forex --force`，这也会复查外汇中间价和外储公告。随后以相同模块运行 `analysis --preview` 核对缺口和统计期。

带 `--force` 的重查中断后，已读到的期次会保留，其余旧期仍缺新字段，而 `missing` 是空的，因为这些期次早已入库。这时要重跑原来带 `--force` 的命令，重复读到的期次不会算成修订。`--module` 按模块选，不能只选一组：`fiscal` 只有财政收支，`money` 带 2 组，`employment` 带月报和季报，`debt` 带 3 组，`forex` 带 4 组。`--retry` 只跳过一小时冷却，仍按到期清单检查。没有到期的期次就不发请求，并在 `errors` 里说明。恰好有例行复查到期时会照常请求，顺带补上那几期的新字段，但补不齐其余旧期。

新版报告按实际数据、字段、版本、模板与计算源码校验缓存。人口参数变动单独使人口章节失效。模型或参数改变仍须升版本。首份综合报告沿用旧库的上次报告基准，后续以最近一次综合报告为准。专题报告与历史复盘不推进这一基准。

房地产专稿和 70 城房价稿从统计局“最新发布”目录按标题逐页查找。首次取数约 37 次请求（目录约 14 页，正文 23 篇），之后每月十余次，包括发布前查目录、新稿和近三期复查。每次实际请求后停 2 秒，首次因此多花约 75 秒。目录重复、不再往前、翻过 30 页、返回空页或改了版面就报错，只有这一组留缺，其他公报照常更新。网站拒绝访问（403、429 等，404 和 410 除外）或返回验证页后，一小时内同一进程不再请求这个目录和其中的稿件，旬价也一样。先查拒访和校验的字样，再看版面。标题带“国家统计局”不能证明是正常页面，没有本站目录或稿件标识的一律按拒访处理。2026 年 12 月首次运行时，70 城会提示缺 2025-12，那一期用的是旧权数，不接入，次月起不再提示。这两组只进中国宏观报告，不在长期研究的月度面板里。

每旬生产资料价格不属于公报库，按宏观序列保存在 `data/macro/nbs_tenday/prices/`，长期研究的 `--sync` 和 `--refresh` 每周更新，也可单独运行 `.venv/bin/python -m finqc.ingest.macro --source nbs_tenday`。每次取最近三旬，4 到 5 次请求，同样每次停 2 秒，遇限流不重试。每旬至少运行一次，间隔超过一个月会缺期。

## 从旧库恢复到空目录

导入只用于首次转换、异机恢复或独立核验，日常运行不需要旧数据库。使用停止写入后备份的公开公报 SQLite 文件，先导入，再开启采集。若目标已有 `cn_official`，不要删除，改选空目录恢复并比对。以下示例不改动现有数据。

```bash
dest="$(mktemp -d)"
.venv/bin/python -m finqc.research.import_china_macro /path/to/macro.sqlite3 --data-dir "$dest"
.venv/bin/python -m finqc.research.china_macro status --data-dir "$dest"
.venv/bin/python -m finqc.research.china_macro backtest --data-dir "$dest"
```

导入器只读打开源库，先检查数据库完整性，再按原取得时间构造各版公报。它在临时目录通过新接口逐行核对发布版本、检查记录、预测和报告对照基准，全部一致才以目录重命名发布。写锁冲突、导入期间源库发生变化或目标已存在时停止发布。`import.json` 留存源文件摘要、转换时间和计数。旧报告和图表由迁移时另行按原文件内容归档，不进入计算。旧版页面缓存可重建。

导入沿用[切换时的十组公报和 113 个字段](../finqc/ingest/china/sqlite_v1.py)。采集器以后停用指标也能从备份恢复。复核预测时同时查截止日以前的历史版本，使用原来源首次取得的实绩。来源改名时在[历史兼容模块](../finqc/ingest/china/legacy.py)的 `RENAMED` 登记新旧名称。不同来源使用同名指标时，用预测发出时可见的基期记录确认来源，无法唯一确认则标记为无法验证。

如需回退，先停止写入并保存迁入后新增的公报和预测。对照迁移备份清单校验旧文件，在空目录恢复原库和配套代码。项目指南与注册表按差异合并，保留迁移后的其他修改。避免在原工作区批量还原文件。
