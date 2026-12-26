# 跨市场资金面板

从仓库根目录执行。默认只读公开行情和宏观版本，不读取本机观察池、个人资料或台账。

```bash
.venv/bin/python -m finqc.research.market_flows
.venv/bin/python -m finqc.research.market_flows --json --as-of 2026-12-24T12:00:00+08:00
.venv/bin/python -m finqc.research.market_flows --fetch all
.venv/bin/python -m finqc.research.macro_position --flows
```

- `--fetch` 可选 `cn`（沪深 ETF 和中证全收益）、`us`（State Street）、`channels`（各地交易、存量与仓位）或 `all`。手工更新用当前时间。指定其他数据根用 `--root`，需含对应的交易日历和清洗行情。单独更新不刷新全市场行情。失败时保留已验证数据并标注失败来源和原因，命令返回 1。
- 宏观位置的 `--flows` 把同一截止时点的 `macro_watch` 和 `market_flows` 附在本次 Markdown 与 JSON 存档中，不改变任何支柱投票。附表比独立预览少单个产品的明细，JSON 相同。加 `--fetch` 一并更新市场序列和到期中国公报，不生成中国点预测。长期研究在 `--sync`、`--refresh` 时更新，在普通离线建档时复用本地版本。补写始终以旧快照为准。
- 只在能核实 [ICI 周估计](https://www.ici.org/research/stats/combined_flows)时，用 `--record-ici 周截止日期 公布日期 长期共同基金净流量 ETF净发行` 追加，日期均为 YYYY-MM-DD，金额带符号、单位十亿美元。程序合计两项，不把货基混入。以本地实际取得时间入库，保留修订。上游访问受限时不得模拟登录或批量抓取。
- 所有宏观表和 ETF 版本在 `data/macro/`，同样需要备份。外部数据仅作本地研究，首个版本以前不可见。行情为滚动清洗版本，不能还原早于该版本的历史行情。每次采集由一人执行，其余人按约定时间只读。

## 如何读

1. 查 `failed`（原因见 `failed_reasons`）、报价日、资金日、有效成员和缺口。收益使用 5、20 个交易日的复权行情或中证全收益。对照必须同起止日、同币种。`from_high` 是最新收盘相对最近 252 个交易日最高收盘的距离，历史不足时留空。百分数在 JSON 为小数，`comparisons` 为百分点。每个基准的行情只取一次。伯克希尔为普通股，不计入 ETF。
2. `groups` 每行一个经济敞口。分组、首选行情代码和 `tr` 由 [instruments.toml](../finqc/features/instruments.toml) 的 `funds` 维护。自动生成 `benchmark:sp500`、`sec:SPY.US`、`index:H20269` 等可追踪对象。本机别名和额外标的不进入下载请求。每组分别列出 5 日和 20 日有效产品数，分母为登记样本数。`quote_only` 表示暂未接入份额来源，行情也可能缺失。港股 ETF 只展示登记的港元柜台复权行情，未接入份额和净值。无有效报价时，资金表和周报逐组列出代码并标注“尚未取得行情”。指数点位不能代替份额、净值或成交价。同基准的其他产品报价见 `other_quotes`。
3. `5`、`20` 内 `products` 记录个别产品，`members` 只列可估金额成员。每日净创设估计等于当日份额减前日份额乘拆并比后，再乘当日单位净值。先按日合并同基准同币种产品的金额，再汇总窗口，除以同一成员期初净资产。缺披露规模时用期初份额乘净值。实际份额、实际本币金额留在 JSON，表中金额以亿计。只见份额不得跨产品相加。实物申赎、套利、跨类别转换都可能影响净额。
4. 仅对完整窗口报告金额。拆并疑点、净值未公布、缺交易日、规模校验失败分别处理。检查 `positive`、`negative` 与 `excluding_largest`。剔除绝对净额最大日后变号则 `flips` 为真。表中的＊更宽，最大单日的金额达到净额八成即标，`changes` 里的转向和强度提醒也附同样的说明。在所有净值晚到时，回退到最近仍有效的资金日，各产品的净值日见 `nav_day`。内缺交易日不插值。超过 5 个已收盘交易日判过期，日历未覆盖时用 7 个自然日。`calendars` 给出 A 股、港股和美股交易日历的最后一天，晚于它的报价和份额标“缺交易日历”，表前写明只到哪天。完全没有日历时只保留报价日，不给 5 日和 20 日回报。披露规模与份额乘净值偏差超过 1 个基点，整个相关窗口不计金额。
5. `channels` 分列当日净买入、跨境净交易、余额及分类期货净多仓。日频渠道另有 5 日和 20 日的 `windows`，流量求和，余额算变化。期货的 `oi_share` 为净多仓占持仓量。月季日期在 JSON 以期初标识，表中写期末月份，按期末加滞后并核对取得时刻。仓位变化不能当作申赎。资金线索只触发[配置复核](../skills/long-term-investment/references/allocation/flows.md)，不推导仓位或交易。

## 复核和扩展

独立预览和宏观周报展示当期截面。`changes` 只在长期研究有前一期快照时比较。每个基准只提醒一次。样本变化、同窗修订单列，刷新失败保留有效旧值并暂停新提醒。前后任一窗口剔除最大日会变号时，暂停方向和强度提醒。其余样本在 20 日净额变号且本期强度绝对值至少为 0.5%，或强度移动至少 2 个百分点时提醒。这两个阈值用于筛选复核工作，未经策略检验。

增加标的先核对基准、交易市场和币种，然后在 `instruments.toml` 的 `funds` 增加产品并升级版本。同指数不同产品共用一行。新发行人的份额来源通过采集层注册，未接入前保留可用报价。指数编制断点在 `method_change` 填生效日。跨越该日的窗口会提示。遇到代码重用、合并或改跟踪指数时，保留旧记录，分开核对有效期，不自动拼接。研究方法只在长期研究的 `references/` 增补。

## 数据与边界

- [上交所](https://www.sse.com.cn/market/funddata/volumn/etfvolumn/)和[深交所](https://www.szse.cn/market/fund/volume/etf/index.html)的万份换算为份。用已有 Tushare 客户端匹配 [fund_nav](https://tushare.pro/document/2?doc_id=119) 公告日与净值日，缺凭据时仍可更新份额。发行人[历史表](https://www.ssga.com/library-content/products/fund-data/etfs/us/navhist-us-en-spy.xlsx)覆盖部分美元基金。VOO、IVV、QQQ 等未核验到可靠日份额时仅展示报价，禁止由市值反推。
- 上证10年期国债（511260）和境内黄金 ETF（沪市 518880、518800，深市 159934、159937）按人民币估算净创设。行情缺失时回报留空，不用单位净值替代，也不把口径待核的 H11077 当作全收益指数。境内黄金和美元黄金信托 GLD 分组，分别注明样本覆盖。美国通胀保值国债 TIP 仅看行情，未接入份额。
- 港股基金行情随[港股增量](data-quality.md)按需接入。`market_flows@3` 用本地 Tushare `hk_tradecal` 核对报价日及 5 日、20 日窗口起点。日历缺失或未覆盖报价日时保留行情日并报缺，停牌或低精度行造成起点错位时撤下相应窗口。距高点要求截至报价日最近 252 个开市日都有合格复权收盘，缺一天就留空。资金表和周报按截止时刻前最后一次完成的港股增量，逐只标明清单未匹配、供应商权限或请求错误、空表、响应异常或缺最新交易日。只有客户端明确返回 HTTP 状态码时才列该码。失败组在 `quote` 中记 `refresh_failed` 和 `error`，不以旧报价冒充更新成功。
- 南向单位及日历见[历史核对](macro-modules.md)，北向日成交没有净方向。美国财政部 [TIC](https://home.treasury.gov/data/treasury-international-capital-tic-system-home-page) 按买入方向分别列美国和海外长期证券。短债持有变化含存量影响。银行存款、[OFR 货基](https://www.financialresearch.gov/money-market-funds/)和券商应收不等同申购金额。
- [英格兰银行黄金](https://www.bankofengland.co.uk/gold)仅指该行托管量。GLD 份额与托管黄金吨数不可相加。[CFTC 分类期货](https://www.cftc.gov/PressRoom/PressReleases/9336-26)使用两次实报日期，不假定间隔为一周，何时可见以取得时刻为准。具体列、时点和使用限制见[采集定义](../finqc/ingest/flow_sources.py)。
