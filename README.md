# FinQc

经济、投资与个人金融研究系统。覆盖中国经济公报、全球宏观位置、长期理财和 A 股、港股、美股量化研究。TradeMaster 负责回测执行。QuantConnect 暂不使用，见[调研](docs/quantconnect-mcp/README.md)。规则与目录说明见 [AGENTS.md](AGENTS.md)。

## 初始化

```bash
git clone --recurse-submodules <FinQc 仓库地址>
cp .env.example .env   # 填入 TUSHARE_TOKEN、INDEXONE_API_KEY
uv sync                # 需要 Python 3.12+、uv、Rust 1.97+（会编译 TradeMaster 的 Rust 扩展）
```

## 同步引擎上游

```bash
cd TradeMaster
git fetch upstream
git checkout main && git merge --ff-only upstream/main && git push origin main
git checkout finqc && git merge main && git push origin finqc
cd .. && git add TradeMaster && git commit -m "Bump TradeMaster"
```

## 研究技能

项目 Skill 统一放在 [skills/](skills/)。Codex 的 `.agents/skills` 和 Claude 的 `.claude/skills` 指向同一目录。新增技能时创建 `skills/<name>/SKILL.md`，保持研究指令和程序分开。

| 我想做什么 | 改哪里 |
|---|---|
| 调整长期理财研究的目的、执行顺序或运行模式 | [long-term-investment 主入口](skills/long-term-investment/SKILL.md) |
| 改周报结构、月度问题或季度分析 | [每周报告](skills/long-term-investment/references/weekly.md) · [月度宏观](skills/long-term-investment/references/monthly.md) · [季度企业](skills/long-term-investment/references/quarterly.md) |
| 只读查看汇率、货币信用、利率与财政税收 | `.venv/bin/python -m finqc.research.macro_watch` · [每期宏观跟踪](docs/long-term-research.md#每期宏观跟踪) |
| 新增公开标的、行业关系或复核频率 | [标的注册表](finqc/features/instruments.toml) · [本地配置和跟踪示例](docs/long-term-research.md#标的与跨期跟踪) |
| 维护资产方法、行业研究和企业复核 | [资产](skills/long-term-investment/references/assets/) · [行业](skills/long-term-investment/references/industries/) · [企业模板](skills/long-term-investment/references/company.md) |
| 调整商品供需和资源股研究 | [大宗商品](skills/long-term-investment/references/assets/commodities.md) · [铝产业链](skills/long-term-investment/references/industries/aluminum.md) |
| 给公报、因子和商品建立关联，引用专题报告并跟进同一问题 | [跨专题研究与复核](docs/shared-research.md) · [对象目录](finqc/features/subjects.py) · [报告索引](finqc/research/report_index.py) |
| 调整复核条件或查旧判断 | [复核规则](finqc/research/reviews.py) · [跟踪记录](finqc/research/tracking.py) |
| 跨市场资金、ETF 申赎与资产配置复核 | `.venv/bin/python -m finqc.research.market_flows` · [资金面板](docs/market-flows.md) |
| 单独检查宏观位置 | [macro-position](skills/macro-position/SKILL.md) |
| 中国经济公报、人口与债务专题、换汇情景、点预测复核 | [china-macro](skills/china-macro/SKILL.md) · [数据与计算口径](skills/china-macro/references/methodology.md) |

中国宏观研究可独立运行，无需行情密钥。下列命令只读本地数据。需要更新并生成报告时用 `run`，已有数据离线出报告用 `analysis`。两种当期报告都会记录变化的机械预测，只保存报告时加 `--no-forecast`。日常增量和长期研究刷新检查全部十组公报。旧库只向空目录导入，详见[运行与恢复](docs/china-macro.md)。

```bash
.venv/bin/python -m finqc.research.china_macro status
.venv/bin/python -m finqc.research.china_macro analysis --preview --module fiscal,tax,debt
.venv/bin/python -m finqc.research.china_macro backtest
```

在项目对话中输入 `$long-term-investment 只读预览最近一期，按新写法试写` 即可试改。T3 的每周任务调用同一个 Skill，运行时读取本地版本。改研究内容只需改上述文件，改运行时间才需要调整调度。

取数、指标、预测评分和本地复盘的程序说明见[运行手册](docs/long-term-research.md)。私人输入和报告只放在 Git 忽略的 `data/private/`。
