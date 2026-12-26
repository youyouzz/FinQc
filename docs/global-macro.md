# 做小全球宏观因子：价格领跑，联储降级

不值得把经济、货币、汇率、黄金、粮食、大宗都塞进一个"全球宏观因子"去决定仓位。学术界对四十多个预测变量的样本外检验、央行与卖方的金融条件指数，以及 FinQc 在 1992–2026 年的本地复现都指向同一个结论：**复杂合成不带来样本外预测力**。把 16 个信号直接做回归，样本外 R² 是 **−166%**；改成等权平均也只回到 +0.25%，并不显著。真正有用的是价格里已经消化过的风险信息：只用一条 10 个月均线趋势，就把美股夏普从 0.60 提到 0.76，最大回撤从 −50% 压到 −18%；再加入利率、联储和宏观变量，都没有显著超过它。"美股 + 美债 + 联储利率是全球流动性核心"的起始假设对了一半。美股和美债收益率，再加上**美元**，确实是全球风险资产的公共因子，周度前两个主成分合计解释约 57% 的跨资产方差。但联储利率和"净流动性"作为择时信号**方向是反的**：加息的 12 个月里美股年化 12.0%，降息时只有 6.0%，因为联储是在回应经济，而不是领先经济。黄金、原油、农产品和 A 股的周度波动有 74%–90% 不能被美国核心解释，它们承载的是通胀、供给冲击、央行购金和中国政策的独立信息，并进流动性合成只会稀释信号。因此建议 FinQc 采用"小核心 + 拆开的模块"：趋势当主开关，信用利差、广义美元和波动作为确认与缩放；联储利率和流动性数量只做状态标签；黄金、通胀与供给冲击、中国国内、港股各成模块进入简报；大合成只作为嵌套挑战者走预注册。需要强调，下文所有本地数字都是**未预注册的探索结果**。FinQc 已经看过 1993–2026 年的美股和 2011–2026 年的 A 股，剩下的干净检验样本只有 1993 年以前的历史（严格干净的是 1973–1984 年）和未来的时间。

调研笔记在 [`global-macro/`](global-macro/)：全球流动性指标、金融条件与宏观合成、跨资产信号、学术证据、开源与数据源、A 股 / 港股视角，以及本地实证（[`finqc_empirical_probe.md`](global-macro/finqc_empirical_probe.md)，脚本 `notebooks/global_macro_probe.py`）。研究日期 2026-12-01。

> **后续修正（2026-12-02）：** 分模块的后续研究见 [macro-modules.md](macro-modules.md)。它按日频、含成本和次日成交重算后，本文"10 个月均线把美股夏普从 0.60 提到 0.76、最大回撤压到 −18%"应改为夏普 0.58 对 0.51（差异不显著）、回撤约 −25% 对 −55%；稳健的是回撤改善。

## 现成框架很多，但有样本外证据的几乎都是价格信号

可借鉴的框架来自五处：学术界、央行、卖方与从业者、中国券商、GitHub 开源社区。它们大多在**描述当下的状态**，而不是**预测未来收益**。少数有样本外证据的，是利率水平、市场流动性、价格趋势这类不会修订的市场价格。下表按"怎么构造、多快能用、有没有样本外证据"把主要框架排在一起。

| 来源 | 代表框架 | 怎么构造 | 频率 / 滞后 / 修订 | 样本外证据 |
|---|---|---|---|---|
| 学术 | Welch–Goyal、Goyal–Welch–Zafirov 预测变量 | 估值比、利率、利差、通胀等 40 多个变量，逐个做预测回归 | 月度；宏观变量会修订 | 大多失败；独立复现中只有短端利率 tbl、长端收益率 lty 的月度样本外 R² 为正（0.41%、0.48%） |
| 学术 | 预测组合（Rapach–Strauss–Zhou）、技术 + 宏观（Neely 等） | 单变量预测取平均、中位数或主成分 | 季度 / 月度 | 有，但幅度小，集中在衰退期 |
| 学术 | 全球金融周期因子（Miranda-Agrippino & Rey） | 用动态因子模型从全球风险资产价格中提取公共因子 | 月度 | 属于因果识别，不是预测；解释约 20%–25% 的方差 |
| BIS | Shin 的"美元晴雨表"、BIS 全球流动性指标 GLI | 广义美元、交叉货币基差；GLI 统计美元、欧元、日元对货币区外非银行借款人的信贷 | 美元为日度；GLI 为季度，滞后约 4 个月，会修订 | 美元对新兴市场增长下行风险的影响超出 VIX（季度、样本内）；GLI 没有收益检验 |
| 央行 FCI | NFCI（105 项）、STLFSI4（18 项）、OFR FSI（33 项）、CISS（15 项） | 按共变加权：动态因子、主成分或组合理论 | 周度 / 日度；重估权重导致修订 | 只在样本包含 2008 年时才"预测"得了股票 |
| 央行 FCI | 美联储理事会 FCI-G（7 项） | 用宏观模型对 GDP 的脉冲响应作权重 | 月度，实验性产品 | 不讨论收益预测；与大指数基本同步 |
| 现时预测 | ADS、WEI、GDPNow、CFNAI | 动态因子模型、桥方程 | 日 / 周 / 月；ADS 有实时 vintage | 同步指标，不领先股票 |
| 卖方 | 高盛 FCI | 利率、汇率、股票、信用，按对 GDP 的影响加权 | 专有 | 没有公开的收益检验 |
| 卖方 | CrossBorder 全球流动性指数 GLI | 央行、私人部门、跨境三类流动性，约 90 个金融体系，归一化为 0–100 的动量指数 | 专有，权重不公开 | 没有独立的样本外记录 |
| 从业者 | Fed 净流动性、"全球 M2" | WALCL − TGA − ON RRP；各国货币总量按即期汇率折成美元 | 周度 / 月度 | 只有样本内的水平值相关，已经失效 |
| 量化宏观 | Macrosynergy / JPMaQS | 3–6 个主题，每个主题是扩展窗口 z 分数的等权平均，严格按时点构造 | 按时点 | 卖方自测的朴素回测夏普 0.4–1，未扣成本 |
| 体制框架 | 美林时钟、桥水全天候、Hedgeye、Two Sigma 因子镜头 | 增长 × 通胀四象限；按收益分层 | 月度 | 样本内、用修订数据；美林时钟各阶段首选的大类资产在中国样本中约 40% 的时候表现最好 |
| 中国券商 | 东吴 2026 月度择时等 | 12 个指标、5 个维度，每个指标打 ±1，按固定权重相加 | 月度 | 样本内；单因子夏普从样本内 0.5 降到样本外 0.3 |
| GitHub | world-intel-mcp、macro-regime-nowcaster 等 | 净流动性对齐、按时点的动态因子模型、预注册检验 | — | 自报，未经验证 |

学术界对"宏观变量能否择时"越来越悲观。Welch 与 Goyal 发现，经典预测变量在样本内外的表现都"差且不稳定"（[Welch & Goyal 2008](https://doi.org/10.1093/rfs/hhm014)）。Goyal、Welch 与 Zafirov 把 2008 年以后发表的 29 个新变量延长到 2021 年重测：**超过三分之一连样本内都不再显著**，剩下的约一半样本外表现差（[GWZ 2024](https://ideas.repec.org/a/oup/rfinst/v37y2024i11p3490-3557..html)）。一份独立复现给出的月度幸存者恰好是起始假设关心的利率：短期国债利率 tbl 的样本外 R² 为 0.41%，长端收益率 lty 为 0.48%，样本期 1927–2021（[GitHub 复现](https://github.com/giacomobandinelli/equity-premium-prediction-replication)）。不过这是复现者的数字，不是 GWZ 的原表，而且 2022 年以后的加息周期里是否仍然成立，还没有研究。Campbell 与 Thompson 证明，只要加上"系数符号要对、预测溢价不能为负"这样的弱约束，许多变量就能从有害变成略有帮助（[Campbell & Thompson 2008](https://doi.org/10.1093/rfs/hhm055)）。Rapach、Strauss 与 Zhou 发现单个变量都失败，简单平均的组合预测却稳定胜出（[RSZ 2010](https://doi.org/10.1093/rfs/hhp063)）。Neely 等发现，均线、动量这类技术指标的样本外能力不逊于 14 个宏观变量，而且两者在经济周期上互补：技术指标抓住周期顶部附近溢价的下降，宏观变量抓住底部附近的回升（[Neely et al. 2014](https://econpapers.repec.org/RePEc:inm:ormnsc:v:60:y:2014:i:7:p:1772-1791)）。值得注意的是，真正有样本外证据的"流动性"是**市场流动性**，而不是宏观数量：经过调整的总体非流动性指标在样本外胜过历史均值和常见预测变量（[Chen, Eaton & Paye 2018](https://www.sciencedirect.com/science/article/abs/pii/S0304405X1830148X)）。

"全球流动性"最严肃的学术版本，是 Miranda-Agrippino 与 Rey 的全球金融周期因子。它从全世界风险资产价格中提取一个公共因子，解释**约 20%–25% 的方差**，与 VIX 高度相关，并在美国货币紧缩后显著下降（[MAR REStud](https://helenerey.eu/Content/_Documents/MirandaAgrippinoRey_REStud_Final.pdf)；[MAR Handbook](https://www.helenerey.eu/Content/_Documents/MirandaAgrippino_Rey_Handbook.pdf)）。但它回答的是因果问题，即美联储的冲击如何传到全球，并没有证明这个因子能预测收益。BIS 的 Hyun Song Shin 进一步指出，危机以后，衡量杠杆偏好的晴雨表已经从 VIX 换成了美元："美元强时，风险偏好弱"（[Shin 2016](https://www.bis.org/speeches/sp161115.htm)；[Avdjiev et al. 2019](https://www.aeaweb.org/doi/10.1257/aeri.20180322)）。BIS 自己的全球流动性指标 GLI 统计的是美元、欧元、日元对货币区以外非银行借款人的信贷。它按季度发布，滞后约 4 个月，而且会修订，比如 2025 年三季度的数据就改了新兴和发展中经济体美元信贷的口径（[BIS GLI 方法](https://www.bis.org/statistics/gli/gli_methodology.pdf)；[BIS gli2601](https://www.bis.org/statistics/gli2601.htm)）。所以它不能当日频或周频信号用。

央行的金融条件指数（FCI）在构造上分两派。一派按共变加权。芝加哥联储的 NFCI 合成 105 个指标，用大样本动态因子模型估计；模型每周重估，所以整段历史都会修订（[Chicago Fed NFCI](https://www.chicagofed.org/research/data/nfci/about)）。圣路易斯联储的 STLFSI4 用 18 个周度序列（[FRED STLFSI4](https://fred.stlouisfed.org/series/STLFSI4)）。OFR 金融压力指数覆盖三大区域的 33 个变量，每日更新（[OFR FSI](https://www.financialresearch.gov/financial-stress-index/)）。欧洲央行的 CISS 用组合理论，按时变相关性把 15 个指标聚合起来，多个市场同时承压时读数会被放大（[ECB WP 1426](https://ECB.eu/pub/pdf/scpwps/ecbwp1426.pdf)）。另一派按对 GDP 的影响加权。美联储理事会的 FCI-G 只有 7 个变量：联邦基金利率、10 年期国债收益率、30 年房贷利率、BBB 收益率、股指、房价、广义美元。即便如此，它在过去三十年的大部分时间里**与那些大型指数走势基本一致**，只在短暂的压力期和 2023 年（加息的滞后效应）出现分歧（[FCI-G FEDS Note](https://www.federalreserve.gov/econres/notes/feds-notes/a-new-index-to-measure-us-financial-conditions-20230630.html)）。高盛 FCI 中股票的权重只有约 5%，但因为波动大，主导了指数的变动（[BIS QR 2018](https://www.bis.org/publ/qtrpdf/r_qt1812s.htm)）。至于预测收益，Aramonte、Rosen 与 Schindler 发现，FCI 只有在样本包含 2008 年危机时才"预测"得了股票收益（[FEDS 2013-39](https://www.federalreserve.gov/econres/feds/assessing-and-combining-financial-conditions-indexes.htm)）。Adrian 等的"增长风险"研究证明的是金融条件能预测 GDP 的下尾，而不是股票收益（[Adrian et al. 2019](https://www.aeaweb.org/doi/10.1257/aer.20161923)）。

卖方和从业者的流动性指标最流行，证据却最弱。CrossBorder Capital 的 GLI 由央行流动性、私人部门流动性和跨境资金三部分构成，覆盖约 90 个金融体系，归一化为 0–100 的动量指数，权重和输入都不公开（[CrossBorder 摘要](https://www.macrovoices.com/guest-content/list-guest-publications/5794-cross-border-captial-glc-summary/file)）。它的"65 个月周期"是一条拟合在指数上的正弦波，拐点日期在不同表述里先说 2025 年 8 月见顶，又推到 2026 年，最新说法是 2027 年年中见底（[Stock Market Cycles](https://stockmarketcycles.substack.com/p/global-liquidity-the-five-year-cycle)；[Stocktwits](https://stocktwits.com/news-articles/markets/cryptocurrency/michael-howell-bitcoin-2026-outlook-30-year-yield/cZYQe8bRJVn)）。我没有找到任何独立的样本外记录。"Fed 净流动性"即 WALCL − TGA − ON RRP，号称与标普 500 相关 0.85（[Convex](https://convextrade.com/glossary/net-liquidity)），但那是两个趋势序列的水平值相关。独立检验显示，周度变化的相关"接近零"，52 周滚动相关在 2025 年年中已经转负（[Eco3min](https://eco3min.fr/en/net-liquidity-index-dataset/)）。"全球 M2"和"四大央行资产负债表"都按即期汇率折成美元，**机械地包含了美元的反向变动**，本质上是一个改了名的做空美元因子。它与比特币的滚动相关在 +0.95 到 −0.90 之间摇摆（[CryptoSlate M2](https://cryptoslate.com/m2-money-supply-is-surging-again-so-why-isnt-this-bullish-for-bitcoin-anymore/)；[CryptoSlate FX](https://cryptoslate.com/bitcoin-m2-liquidity-dollar-strength-explained/)）。

公开方法最完整的量化宏观体系是 Macrosynergy / JPMaQS。它只设 3–6 个主题（增长、超额通胀、信用等），每个主题是扩展窗口 z 分数的等权平均，所有步骤严格按时点构造。它报告的朴素回测夏普为 0.4–1，未扣成本，属于卖方自测（[Macrosynergy 方法](https://macrosynergy.com/academy/macro-quantamental-factors)；[示例](https://macrosynergy.com/?p=45149)）。美林时钟、桥水全天候、Hedgeye 四象限等体制框架都是"增长 × 通胀"结构。它们的公开证据都是用修订数据做的样本内条件均值，而实时判断当前处在哪个阶段，是公认的弱点（[Berkeley 复现](https://www.stat.berkeley.edu/~aldous/Research/Ugrad/Tiantian_first_draft.pdf)；[Bridgewater](https://www.bridgewater.com/research-and-insights/the-all-weather-story)）。Two Sigma 的因子镜头把股票和利率放在最上层，信用和商品都对这两者做残差化，等于从业者承认两个因子承担了大部分跨资产宏观风险（[Two Sigma Factor Lens](https://www.twosigma.com/wp-content/uploads/Introducing-the-Two-Sigma-Factor-Lens.10.18.pdf)）。

中国券商的主流做法是透明的"多维度打分"。东吴证券 2026 年 10 月的月度权益择时模型用 5 个维度、12 个指标，每个指标打 ±1，固定权重为：**基本面（经济、货币、信用）30%，资金面（杠杆、期货、期权）30%，国际面（利差、汇率）20%，估值（ERP）10%，技术面 10%**。每个指标只和上月、近 3 个月均值或历史分位比较，刻意不逐个调参（[东方财富摘要](https://data.eastmoney.com/report/info/AP202610211830734990.html)）。另一份纯债择时报告把 27 个指标按"因子 → 子类 → 维度 → 总信号"四层合成，避免指标多的子类主导结果（[格隆汇](https://m.gelonghui.com/p/6734965)）。这些报告的业绩几乎都是样本内的。一份股指多因子择时材料里，投票合成年化 34.38%、夏普 1.57，可同一材料中单因子的夏普从样本内 0.5 跌到了样本外 0.3（[格隆汇](https://m.gelonghui.com/p/6734965)）。一项研究按美林时钟划分历史阶段，统计各阶段理论上首选的大类资产实际表现最好的比例。中国样本为 2002-12 至 2020-09 的 33 段，约 40% 命中。美国样本为 1970-01 至 2020-09 的 34 段，约 88% 命中。该指标不衡量实时判断阶段的准确率。作者将差异部分归因于人民银行要兼顾多重目标（[新浪财经](https://finance.sina.cn/2021-02-02/detail-ikftssap2321026.d.html)）。本土化有两个方向：用"信用"替代"通胀"（货币-信用时钟），以及用"利率水平 + 期限利差"描述收益率曲线（[华尔街见闻](https://wallstreetcn.com/articles/3452069)）。港股方面，中金把无风险利率按美债 : 中债 = 7 : 3 合成（[华尔街见闻](https://wallstreetcn.com/articles/3776337)）。东吴模型只给国际面 20% 的权重，说明国内券商也把美国变量当作 A 股的次要板块。

GitHub 上没有成熟的"全球流动性监控"可以整体采用：按 `topic:global-liquidity` 搜索没有结果，Fed 净流动性相关的仓库大多只有 0–6 颗星。值得借的是零件。`world-intel-mcp`（MIT）按 H.4.1 的周三对齐净流动性，并写明每个序列的单位和发布滞后（[liquidity.py](https://github.com/marc-shade/world-intel-mcp/blob/main/src/world_intel_mcp/sources/liquidity.py)）。`macro-regime-nowcaster`（MIT）使用 ALFRED vintage、取滤波而非平滑的状态、做前缀不变性测试，设计原则与 FinQc 一致，但它自报的衰退 AUC 0.936 没有经过验证（[macro-regime-nowcaster](https://github.com/AndrewFSee/macro-regime-nowcaster)）。`HP2306/fed-net-liquidity`（MIT）是一个预注册的净流动性检验（[fed-net-liquidity](https://github.com/HP2306/fed-net-liquidity)）。statsmodels 的 `DynamicFactorMQ` 实现了混频动态因子模型和 news 分解（[statsmodels](https://www.statsmodels.org/dev/generated/statsmodels.tsa.statespace.dynamic_factor_mq.DynamicFactorMQ.html)）。许可证细节见第四节。

## 16 个信号的样本外 R² 是 −166%：复杂度只换来更低的仓位

文献中"变量越多越好"只在一种条件下成立：方法本身相当于向历史均值收缩。组合预测的收益主要来自降低预测方差，而不是发现新信号（[RSZ 2010](https://doi.org/10.1093/rfs/hhp063)）。把约 100 个异象组合起来预测市场，结果显著，但 elastic net 加组合这样的降维收缩步骤必不可少，不加约束的 OLS 会失败（[Dong et al. 2022](https://doi.org/10.1111/jofi.13099)）。Kelly、Malamud 与 Zhou 的"复杂性的美德"曾声称，用 12 个月窗口、上万个随机特征也能择时（[KMZ 2024](https://ideas.repec.org/a/bla/jfinan/v79y2024i1p459-503.html)）。Nagel 证明，当参数个数远大于样本长度时，这类模型的预测退化为按近期加权的历史收益平均，也就是**按波动率择时的动量**。一条"过去 12 个月收益 ÷ 预测变量波动"的简单规则就能复制它的仓位和样本外表现。把收益换成带反转的人造数据后，模型仍输出同样的动量权重，结果是负收益；对预测变量做 wild bootstrap，抹掉预测内容但保留持续性和异方差，策略表现几乎不变。按 KMZ 自己的校准，12 个月训练窗口理论上能达到的夏普只有 0.017–0.06，而 KMZ 报告的约为 0.30（[Nagel 2025](https://www.nber.org/papers/w34104)；[全文](https://bpb-us-w2.wpmucdn.com/voices.uchicago.edu/dist/f/575/files/2025/07/Complexity_2.pdf)）。Buncic 把 KMZ 的结果归因于零截距约束和一种非常规的聚合方式（[Buncic 2025](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5239006)）。Kelly 与 Malamud 在 2025 年 11 月回应称，这些批评与他们的理论无关（[SFI WP 25-96](https://www.sfi.ch/en/publications/n-25-96-understanding-the-virtue-of-complexity)）。这场争论尚无定论，但独立证据的分量站在 Nagel 一边。数据层面的打击更直接：改用实时数据而不是修订后的宏观数据后，债券收益的可预测性"显著减弱"，相当一部分来自修订和发布滞后（[Ghysels, Horan & Moench 2018](https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr581.html)）；再做小样本偏差校正，宏观变量相对收益率曲线的增量证据也大幅缩水（[Bauer & Hamilton 2018](https://doi.org/10.1093/rfs/hhx116)）。

FinQc 的本地探针复现了这一点，见 `notebooks/global_macro_probe.py`（[本地实证](global-macro/finqc_empirical_probe.md)）。信号统一按"数值大 = 理论上看多"取向，月末可知。core 是起始假设的三项：美股相对 10 个月均线、10Y 收益率 6 个月下行、联邦基金利率 12 个月下行。core+ 再加信用利差、VIX 偏离和期限利差。wide 共 16 项，再加美元、油、铜、食品、NFCI、通胀、工业产出、Sahm 规则、初请和实际 M2。

| 方案 | 信号数 | 样本外 R²，2005–2026（OLS / 等权） | 规则夏普，1993–2026 | 最大回撤 | 平均仓位 | 年换手 |
|---|---:|---:|---:|---:|---:|---:|
| 买入持有 | — | — | 0.60 | −50% | 100% | 0 |
| 只用趋势 | 1 | −1.0% / — | **0.76** | **−18%** | 77% | 1.4 |
| core 投票（share） | 3 | −1.0% / +0.07% | 0.58 | −28% | 60% | 1.4 |
| core+ 投票（share） | 6 | −3.1% / −0.3% | 0.64 | −28% | 64% | 1.3 |
| wide 投票（share） | 16 | **−166%** / +0.25% | 0.73 | −27% | 61% | 0.9 |

没有任何组合能显著预测下月收益：Clark-West 检验的 p 值在 0.08 到 0.60 之间。长样本（1963 年起训练，1985–2026 年样本外，共 500 个月）的 R² 在 −1.2% 到 +0.15% 之间，也没有一个在 10% 水平显著。16 个变量直接放进 OLS 是一场灾难，主要是 2020 年 M2、初请等极端值让预测发散；等权平均把它拉回到 0 附近，也只是"不亏"。规则仓位的结果更说明问题：**单一价格趋势拿走了几乎全部好处**。加入利率、联储、信用和宏观之后，夏普最多与趋势持平。wide 投票在 2005 年以后略高（0.86 对 0.80），但从 1993 年算起更低（0.73 对 0.76），这点差距在多重检验下不显著。wide 投票的主要效果是信号相互抵消，把**平均仓位降到 61%、换手降到 0.9**，并没有提高择时能力（[本地实证](global-macro/finqc_empirical_probe.md)）。

趋势本身的好处也要打折扣。`us_exposure@1`（200 日均线 + 滞回 + 高收益债利差预警）叠加在美股动量组合上，2011–2026 年**没有提高夏普**（0.60 降到 0.56–0.59），最大回撤仍是 −37%：2020 年的暴跌只用了一个月，均线来不及反应，而"回撤 ≥ 20% 或 VIX ≥ 30 恢复满仓"的规则又把仓位拉了回去（[market-signals](market-signals.md)）。这个窗口里没有 2000–2002 年或 2008 年那种持续数月的慢熊。我的推断是，趋势择时的好处主要集中在慢熊里，在快速暴跌中帮不上忙。

复杂度并非一无是处，只是用错了地方。它真正的价值有三点：一是在信号相互抵消时**平滑仓位、降低换手**；二是**诊断和解释**，比如 CISS 那样识别多个市场同时承压的系统性压力（[ECB WP 1426](https://ECB.eu/pub/pdf/scpwps/ecbwp1426.pdf)），或者说明是哪一块在动；三是监测**不属于流动性的冲击**（见下节）。另一方面，指标越多，坑也越多：修订带来的前视、全样本归一化的前视、发布滞后错配，以及不断累积的试验次数。本次探针就试了约 90 个变体，这个数字今后必须计入 DSR 的试验数。

## 起始假设只对一半：美元比联储更像流动性核心

把"美股 + 美债 + 联储利率是全球流动性核心"拆成几个子命题，证据给出的判断各不相同。

| 子命题 | 判断 | 关键证据 |
|---|---|---|
| 美股代表全球风险偏好 | 成立 | 周度第一主成分占 32.2%；SPY 单独解释 EFA 71%、HYG 55%、EEM 51% 的周度方差 |
| 美债收益率是第二根主轴 | 成立，但它对股票的方向随通胀状态翻转 | 第二主成分占 25.2%；SPY 与 Δ10Y 的相关 2010–2012 年为 +0.54 至 +0.73，2022–2024 年为 −0.22 至 −0.32 |
| 联储利率是核心、可用来择时 | 作为状态描述成立，作为择时信号方向反了 | 加息期美股年化 12.0%，降息期 6.0%；单信号夏普 0.24 |
| 净流动性 / M2 决定美股 | 不成立 | 净流动性上升时年化 8.4%，下降时 11.6% |
| 这三项足以代表全球流动性 | 漏了美元和信用 | GLD 对美元的 β 为 −0.91；美元对新兴市场增长下行风险的影响超出 VIX |
| 应覆盖黄金、粮食、大宗 | 应拆出去，不并入 | GLD 74%、USO 90%、DBA 90% 的周度方差未被解释 |
| 覆盖 A 股 / 港股 | 港股部分成立，A 股只通过利差渠道 | EWH 只有 28%、ASHR 只有 17% 被解释；美债 10Y 下行对 A 股的 IC 为 0.21–0.29 |

### 美股与美债收益率确实是全球风险资产的两根主轴

用 2014–2026 年的本地 ETF 周收益，加上 FRED 的收益率和 VIX 变化做主成分分析：PC1 占 32.2%，是全球风险偏好，SPY、EFA、EEM、港股、中概、A 股、高收益债、铜和商品都是正载荷，美元 −0.18，VIX −0.28，**美债收益率的载荷为 0**；PC2 占 25.2%，是美国利率与久期；PC3 占 8.7%，是原油和大宗，与中国股票反向。前 3 个主成分累计 66%，前 6 个累计 82%（[本地实证](global-macro/finqc_empirical_probe.md)）。再用"美国核心四项"（SPY、Δ2Y、Δ10Y、美元 UUP）回归各资产的周收益：

| 资产 | 只用 SPY 的 R² | 核心四项的 R² | 未解释 | 主要驱动 |
|---|---:|---:|---:|---|
| IEF / TLT | 1% | 97% / 91% | 3% / 9% | 10Y |
| EFA（发达市场） | 71% | 78% | 22% | SPY、美元 |
| LQD | 18% | 63% | 37% | 10Y、SPY |
| HYG | 55% | 59% | 41% | SPY |
| EEM | 51% | 55% | 45% | SPY、美元 |
| EWH（港股） | 26% | 28% | 72% | SPY、美元 |
| GLD（黄金） | 2% | 26% | 74% | 美元（β −0.91）、10Y |
| FXI | 24% | 25% | 75% | — |
| CPER（铜） | 15% | 22% | 78% | 美元、SPY |
| ASHR（A 股） | 16% | 17% | 83% | — |
| USO / DBA（原油 / 农产品） | 6% / 6% | 10% / 10% | 90% / 90% | — |

这和学术界、央行的结论一致。全球金融周期因子与 VIX 高度相关，并在美国紧缩后下降（[MAR REStud](https://helenerey.eu/Content/_Documents/MirandaAgrippinoRey_REStud_Final.pdf)）。美联储理事会自己挑选 FCI-G 的 7 个变量时，选的就是政策利率、长端利率、信用、股票、房价和美元（[FCI-G](https://www.federalreserve.gov/econres/notes/feds-notes/a-new-index-to-measure-us-financial-conditions-20230630.html)）。所以，起始假设中"美国股票和利率是公共因子"这部分是对的。

### 联储加息期美股年化 12.0%，降息期只有 6.0%

把"别和美联储作对"做成固定符号的择时规则（联邦基金利率 12 个月下降就看多），1993–2026 年夏普只有 **0.24**，最大回撤 −50%。看多的月份（降息期）美股年化 6.0%，看空的月份（加息期）反而有 12.0%。Fed 净流动性（WALCL − TGA − RRP，修正了 RRP 的单位之后）和实际 M2 也一样方向相反：流动性上升时年化 8.4%，收缩时分别是 11.6% 和 12.6%（[本地实证](global-macro/finqc_empirical_probe.md)）。原因是内生性：联储在经济好的时候加息，在危机中降息，利率变化是对经济的反应，而不是领先信号。真正驱动股价的是**意外**，即期货定价之外的利率变动：意外降息 25bp 大约对应股指上涨 1%（[Bernanke & Kuttner 2005](https://doi.org/10.1111/j.1540-6261.2005.00757.x)），而意外按定义无法从利率水平中预测。曾被当成"联储效应"的 FOMC 会前漂移，2015 年后基本消失（[Kurov, Wolfe & Gilbert 2021](https://ideas.repec.org/a/eee/finlet/v40y2021ics1544612320315956.html)）。如果一定要用一个数字刻画货币立场，**2Y 收益率比隔夜利率更好**，因为它包含了前瞻指引；货币冲击文献也倾向于用 1–2 年期收益率作为政策指标（[Gertler & Karadi](https://www.nber.org/system/files/working_papers/w19260/revisions/w19260.rev2.pdf)；[Hanson & Stein](https://www.federalreserve.gov/pubs/feds/2012/201246/201246pap.pdf)）。影子利率依赖模型设定，Wu–Xia 序列在 2022 年加息后已停更（[Atlanta Fed](https://www.atlantafed.org/research-and-data/data/wu-xia-shadow-federal-funds-rate)）。结论是：联储利率应当保留，但它的角色是**状态描述**（处于紧缩还是宽松阶段、市场在定价什么路径），而不是仓位信号。

### 美债收益率的符号随通胀状态翻转

"收益率上升看空股票"这条规则只拿到 0.46 的夏普，低于买入持有。原因在下表：股票与收益率变化的相关会随通胀阶段变号。

| 年份 | SPY ~ Δ10Y | SPY ~ Δ2Y | GLD ~ Δ实际利率 | GLD ~ 美元 | EEM ~ 美元 |
|---|---:|---:|---:|---:|---:|
| 2010–2012 | +0.54 至 +0.73 | +0.3 | −0.2 至 −0.5 | −0.1 至 −0.5 | −0.5 至 −0.6 |
| 2014–2021 | +0.16 至 +0.53 | +0.35 至 +0.59 | −0.25 至 −0.75 | −0.40 至 −0.65 | −0.6 至 +0.16 |
| 2022 | −0.22 | −0.33 | −0.33 | −0.46 | −0.66 |
| 2023 | −0.32 | −0.06 | −0.56 | −0.47 | −0.62 |
| 2024 | −0.23 | −0.08 | −0.23 | −0.24 | −0.38 |
| 2025 | +0.38 | +0.41 | **+0.29** | −0.41 | −0.38 |
| 2026 | +0.16 | +0.16 | −0.25 | −0.33 | −0.30 |

低通胀时期，"收益率上升 = 增长好 = 股票涨"；2022–2024 年高通胀时期，"收益率上升 = 紧缩 = 股票跌"（[本地实证](global-macro/finqc_empirical_probe.md)）。AQR 给出了机制：股票和债券对增长消息的敏感度符号相反，对通胀消息的敏感度符号相同，所以股债相关性取决于增长和通胀哪一种不确定性占主导（[AQR 2023](https://www.aqr.com:443/-/media/AQR/Documents/Alternative-Thinking/A-Changing-Stock-Bond-Correlation_JPM.pdf?sc_lang=en)）。因此，美债收益率可以作为信号，但前提是**先判断通胀状态**。固定符号的利率规则注定会在状态切换时失效。

### 被漏掉的核心是广义美元和信用利差

在本地数据里，美元比联储利率更像流动性的核心。黄金对美元的周度 β 为 −0.91，EEM、EFA、铜也都对美元有很大的负 β。作为单一择时信号，"美元 6 个月走弱看多"的夏普为 0.61，最大回撤 −23%，看多与看空期的年化收益分别是 11.9% 和 6.7%；"信用利差 3 个月收窄看多"的夏普为 0.57，回撤 −24%；Sahm 规则的夏普为 0.67，看空期年化只有 3.3%（[本地实证](global-macro/finqc_empirical_probe.md)）。外部证据与此吻合：在 21 个新兴经济体中，广义美元升值 1 个百分点，一年后 GDP 增速累计下降 0.3 个百分点以上，增长下行风险（第 5 百分位）下降约 0.6 个百分点；这种效应超出 VIX 等其他风险偏好指标，日元、欧元、瑞郎等避险货币则没有类似效应（[Hofmann & Park, BIS QR 2020](https://www.bis.org/publ/qtrpdf/r_qt2012b.htm)）。注意要用**广义美元指数**而不是 DXY：2026 年 11 月 DXY 到了 18 个月高点，广义美元的涨幅却只有它的一半左右（[FXStreet](https://www.fxstreet.com/analysis/why-the-us-dollars-rally-isnt-as-strong-as-it-looks-202611111707)）。所以，起始假设的三项核心应当改成"美股 + 美债收益率 + 广义美元 + 信用利差"。

### 黄金、原油、粮食有 74%–90% 的波动不是流动性

美国核心对黄金、原油、农产品的解释力分别只有 26%、10% 和 10%，因为它们各有驱动力。黄金与 TIPS 实际利率的相关在 2005–2021 年为 84%，2022–2023 年降到约 3%，2024 年后约 7%。同期央行购金连续三年超过每年 1,000 吨，约为 2010–2021 年均值的两倍，起因是 2022 年俄罗斯储备被冻结（[RBC Wealth Management](https://www.rbcwealthmanagement.com/en-us/insights/golds-regime-change)；[ECB 2025](https://www.ecb.europa.eu/press/other-publications/ire/html/ecb.ire202506.en.html)）。一篇未经同行评审的预印本把结构断点定在 2022 年 1 月，并估计断点后金价对实际利率的敏感度下降约 70%（[Ali, SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7237438)）。不过，断掉的是**水平关系**，短期 β 还在：2026 年鹰派转向时，GLD 从 1 月 29 日的高点回撤了 32.6%（[本地实证](global-macro/finqc_empirical_probe.md)），而据二手报道，同期央行购金仍很强，三季度 321 吨，同比 +42%（[CEOWORLD](https://ceoworld.biz/2026/11/30/from-4036-to-3426-and-back-to-3700-golds-brutal-november-in-three-numbers/)）。

原油对股票的影响取决于它为什么涨：全球需求冲击推动油价和股价同涨，原油特有的预防性需求冲击则压低股价（[Kilian & Park 2009](https://econpapers.repec.org/RePEc:ier:iecrev:v:50:y:2009:i:4:p:1267-1287)）。油股相关在零利率下限时期明显升高（[Datta et al.](https://www.federalreserve.gov/econres/feds/oil-equities-and-the-zero-lower-bound.htm)）。本地检验里，"油价 6 个月上涨看多"在 1993–2026 年有效（看多时年化 14.4%，看空时 4.8%），说明这段时期以需求驱动为主；一旦遇到供给冲击，符号就会反过来。粮食的主要通道是新兴市场通胀：国际食品价格对国内 CPI 的传导，新兴和发展中经济体大约是发达经济体的 4 倍（[IMF F&D](https://www.imf.org/external/pubs/ft/fandd/2012/12/gelos.htm)）。商品价格的大部分波动由一个与全球经济活动挂钩的公共因子概括（[Delle Chiaie et al.](https://ecb.europa.eu/pub/pdf/scpwps/ecb.wp2112.bg.pdf)），所以宽基商品指数和铜金比与核心高度重复。铜金比在 2020 年还与收益率脱钩过一次（[Bloomberg](https://www.bloombergquint.com/markets/gundlach-s-favored-metals-ratio-breaks-from-yields-in-new-normal)）。真正独立的信息在三处：油价中的供给 / 预防性部分、粮食与化肥的通胀冲击，以及黄金在实际利率和美元之外的残差（央行购金、地缘政治）。把这些并进流动性合成，只会稀释它们。

### A 股走利差渠道，港股是美国贴现率加内地资金

A 股和港股的下月收益几乎不受美股趋势和自身趋势影响，但美债收益率一端有信号。

| 信号（月末可知，2011–2026） | 沪深300全收益 | ASHR | EWH（港股） | FXI |
|---|---:|---:|---:|---:|
| 美债 10Y 6 个月下行 | **0.21（t 2.9）** | **0.29（t 3.8）** | 0.08 | 0.15（t 2.1） |
| 中美利差（中债 10Y − 美债 10Y）6 个月上行，即倒挂收窄 | **0.19（t 2.6）** | **0.24（t 3.1）** | 0.14（t 1.9） | 0.17（t 2.4） |
| 中债 10Y 6 个月下行 | 0.11 | 0.11 | −0.05 | 0.05 |
| 联邦基金利率 12 个月下行 | 0.06 | 0.13 | 0.07 | 0.04 |
| 净流动性 6 个月变化 | 0.07 | 0.14 | 0.01 | 0.05 |
| 广义美元 6 个月走弱 | 0.05 | 0.04 | 0.01 | −0.01 |
| 美股趋势 | −0.02 | −0.02 | −0.10 | −0.04 |
| 自身趋势 | 0.01 | 0.06 | −0.08 | −0.10 |

表中是下月收益的 Spearman IC。分段看，美债 10Y 下行对沪深300的 IC 在 2006–2012 年为 +0.03，2013–2019 年为 +0.36，2020–2026 年为 +0.24；中美利差依次为 +0.06、+0.16、+0.30（[本地实证](global-macro/finqc_empirical_probe.md)）。中美利差的信息大部分来自美债一端，因为中债下行本身只有 0.11 的 IC。只有 ASHR 的两个 t 值超过了 Harvey–Liu–Zhu 建议的 3.0 门槛（[HLZ 2016](https://doi.org/10.1093/rfs/hhv059)）。在 52 个检验里出现几个 |t| > 2 本属正常运气，好在四个标的高度相关，独立检验数远少于 52。

这个结果与流行叙事有张力。有分析认为，中美利差对人民币的单因子解释力从 2022–2024 年的约 88% 跌到 2025 年以后的约 1%（[华尔街见闻](https://wallstreetcn.com/articles/3780725)，单一作者分析）；财新 2024 年也写过美债收益率对中国股票的影响在下降（[Caixin](https://www.caixinglobal.com/2024-05-30/analysis-us-treasury-yields-declining-influence-on-chinese-stocks-102201596.html)）。而本地数据中，2020–2026 年这一段的 IC 反而更高。一个可能的调和是：传导渠道不在汇率，而在人民银行的宽松空间和外资的风险偏好。学术上，美国紧缩主要通过金融渠道外溢到中国，估计使中国产出下降约 1%（[Zhang et al. 2022](https://ideas.repec.org/a/eee/riibaf/v61y2022ics0275531922000587.html)）。但 A 股最大的几次体制断点都来自国内政策：2024 年 9 月 24 日人民银行推出互换便利和回购增持再贷款当天，上证综指涨 4.15%（[新华网](https://www.xinhuanet.com/20240924/ce1b8195363f4db196a4268e9b13686a/c.html)）；2025 年 4 月 7 日关税冲击后，中央汇金承担起"类平准基金"的角色，人民银行承诺必要时提供再贷款（[新华网](https://www.news.cn/fortune/20250408/669ad0d5ff66446797ccddb7d42f2707/c.html)）。这些事件都无法从美国流动性数据中预测。还有一个数据断点：北向资金日度净买入从 2024-08-19 起停止披露（[新京报](https://m.bjnews.com.cn/detail/1724066324129030.html)），这条经典传导指标从此不能做连续因子。

港股是混合体。它的贴现率由美国决定：联系汇率下 HIBOR 跟随美元利率，但本地流动性可以让两者偏离数月（[HKMA 2024](https://www.hkma.gov.hk/media/eng/publication-and-research/annual-report/2024/14_Monetary_Stability.pdf)），中金也按美债 70% 的权重计算无风险利率（[华尔街见闻](https://wallstreetcn.com/articles/3776337)）。但边际资金越来越来自内地：南向资金占港股中资股成交的比例从 2020 年的 9% 升到 2025 年（年初至今）的 23%（[UBS](https://www.ubs.com/global/en/wealthmanagement/insights/marketnews/article.2487688.html)）。本地数据中，EWH 的同期 β 主要来自 SPY 和美元，但下月可预测性很弱。

### 2026 年：价格和美元在收紧，信用和股市还没认账

| 指标（截至 2026-11-27/30） | 2025 年末 | 最新 | 2026 年区间 / 备注 |
|---|---:|---:|---|
| 联邦基金有效利率 | 3.64% | 3.88% | 目标区间 3.75–4.00% |
| 2Y 美债 | 3.47% | 4.69% | 3.38–4.92%，年内上行约 120bp |
| 10Y 美债 | 4.18% | 4.94% | 3.97–5.31% |
| 10Y 实际利率 | 1.93% | 2.79% | 1.72–2.95% |
| 广义美元 | 119.7 | 124.0 | 年内 +3.5%；UUP（DXY 系）+10% |
| VIX | 14.95 | 23.8 | 14.2–35.9 |
| BAA − 10Y 信用利差 | 1.72 | 1.56 | 1.39–1.85，信用仍很紧 |
| WTI 原油 | 57.3 | 82.2 | 56–115；USO 年内 +99%，10 月 23 日见顶 |
| ON RRP | 1,060 亿美元 | 约 2.4 亿美元 | 基本耗尽 |
| GLD | 396.3 | 334.4 | 1 月 29 日见顶 495.9，回撤 32.6% |
| SPY | 676.6 | 728.3 | 10 月 6 日见顶 779.1，回撤 6.5% |

按上面的拆法看 2026 年，各条轴的信号并不一致，这恰好说明为什么要分模块（数据见[本地实证](global-macro/finqc_empirical_probe.md)）。**价格轴明确在收紧。** 据二手来源，联储于 2026-09-16 加息 25bp 至 3.75%–4.00%（[fomcdiff](https://fomcdiff.com/statement/20261028)），与纽约联储公布的 EFFR 3.88% 相符（[NY Fed API](https://markets.newyorkfed.org/api/rates/unsecured/effr/last/1.json)）；12 月加息的概率被定价到 95%–99.6%（[24/7 Wall St](https://247wallst.com/investing/2026/11/18/traders-now-see-a-95-chance-the-fed-hikes-rates-in-december/)；[Bitfinex](https://blog.bitfinex.com/bitfinex-alpha/bitcoins-weak-november-leaves-december-exposed/)，均为二手）。**数量轴持平略降。** QT 于 2025-12-01 结束，储备管理购债 8 月以后暂停（[Fed MPR 2026-07](https://www.federalreserve.gov/monetarypolicy/2026-07-mpr-part2.htm)；[Bloomberg](https://www.bloomberg.com/news/articles/2026-09-14/fed-prolongs-pause-on-reserve-management-purchases-to-mid-oct)）。11 月 25 日储备为 2.93 万亿美元，比 7 月 1 日的 3.08 万亿美元少了约 1,500 亿美元；净流动性约为 6,732 − 924 − 0.3 ≈ 5,808 十亿美元，即约 5.81 万亿美元，7 月以来的下降几乎全部来自 TGA 回补（[H.4.1](https://www.federalreserve.gov/releases/h41/current/)）。只看数量的净流动性模型会把现在读成"中性"，漏掉价格和美元的收紧。**美元轴在收紧。** DXY 在 11 月中旬升到约 103.4，是 2025 年 4 月以来的最高点（[GV Wire](https://gvwire.com/2026/11/17/dollar-lower-after-mixed-us-data-stays-near-april-2025-high/)）。**通胀与供给冲击模块亮红灯**，原油年内一度涨到 115 美元。**黄金模块**显示，短期的机会成本 β 依然有效，央行购金并没有托住金价。

然而，进入仓位的价格核心并没有转向规避风险：信用利差处在年内低位，SPY 只比高点低 6.5%。2026 年的股债相关为 +0.16（2025 年为 +0.38），正处在接近零的过渡区，**此刻收益率信号的方向最不可靠**。还要注意，按本地历史，加息期本身并不是卖出信号。Howell 的周期说预期流动性在 2027 年年中见底（[Stocktwits](https://stocktwits.com/news-articles/markets/cryptocurrency/michael-howell-bitcoin-2026-outlook-30-year-yield/cZYQe8bRJVn)），这类说法只能写进简报。

## FinQc 方案：趋势当主开关，其余拆成状态和模块

### 进入仓位的核心只保留四个不修订的价格信号

仓位因子的默认版本应该是**只用趋势**，也就是现在 `us_exposure@1` 的 200 日均线加滞回。信用利差、广义美元和波动是候选的确认和缩放信号，必须在 holdout 上证明自己胜过"只用趋势"，才能进入正式版本。组合方式遵循 Campbell–Thompson 和"Sin a little"的纪律：符号事先固定，不拟合权重；输出是有界的仓位（0–1 或 0.5–1）；波动目标的参数事先固定，以避开 Cederburg 等指出的实时波动管理失效问题（[Campbell & Thompson](https://doi.org/10.1093/rfs/hhm055)；[AQR](https://www.aqr.com/Insights/Research/Journal-Article/Market-Timing-Sin-a-Little)；[Cederburg et al. 2020](https://econpapers.repec.org/RePEc:eee:jfinec:v:138:y:2020:i:1:p:95-117)）。

| 信号 | 定义（周末 / 月末可知） | 数据与历史 | 看多方向 | 修订 | 在 FinQc 的现状 |
|---|---|---|---|---|---|
| 趋势（主开关） | 指数相对 200 日或 10 个月均线，±1% 滞回 | 本地 clean；1926 年起可用 Ken French 市场收益 | 在均线之上 | 无 | 已在 `us_exposure@1` |
| 信用利差 | BAA − 10Y 的 3 个月变化 | FRED `BAA10Y`（1986）；月度 `BAA` − 10Y（1962） | 收窄 | 无 | **替换高收益债 OAS**：FRED 只剩约 3 年，`us_exposure@1` 的 HY 规则在 2023-11 以前实际不起作用 |
| 广义美元 | 6 个月变化 | `DTWEXBGS`（2006）拼接 `DTWEXM` / `TWEXMMTH`（1973） | 走弱 | 低 | 新增 |
| 波动 | VIX 分位或相对 12 个月均值；1990 年以前用已实现波动 | `VIXCLS`（1990）；日收益 | 低波动 | 无 | 已有 VIX 分位 |

升级时，信号版本应改为 `us_exposure@2`（参数变了就升版本）。"回撤 ≥ 20% 或 VIX ≥ 30 恢复满仓"这条覆盖规则在 2011–2026 年正是最大回撤没有下降的原因，应作为预注册中的一个变体单独检验，而不是默认开启（[market-signals](market-signals.md)）。

### 联储、净流动性和期限利差降为状态标签

状态标签每天计算，进入简报，但不进入仓位。**价格轴**包括联邦基金利率的水平和 12 个月变化、2Y − 联邦基金利率（隐含路径）、10Y 实际利率 `DFII10`。**数量轴**包括储备 `WRESBAL`，以及按 H.4.1 周三对齐的净流动性。**期限利差轴**看 10Y−3M 是否倒挂，它衡量的是 2–6 个季度后的衰退风险，而不是下月收益（[Estrella & Mishkin 1998](https://doi.org/10.1162/003465398557320)）。**通胀状态**用过去 52 周 SPY 与 Δ10Y 相关的符号，加上 `T10YIE` 和 CPI 动量来判断，这个标签决定利率信号该取哪个方向。**增长轴**用 ADS（日度，有实时 vintage）、CFNAI 和 Sahm 规则（[Philadelphia Fed ADS](https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/ads)）。价格 × 数量 × 美元三轴同时收紧的象限，是简报中最值得强调的组合。2026 年下半年已经接近这个象限：价格和美元在收紧，数量轴持平略降。

### 黄金、通胀与供给冲击、中国、港股各成模块

| 模块 | 回答的问题 | 主要输入 | 频率 / 滞后 | 用途 |
|---|---|---|---|---|
| 黄金 | 金价变动中多少是机会成本，多少是央行购金和地缘政治 | 滚动回归 Δ金价 ~ Δ实际利率 + Δ广义美元，残差即独立部分；GLD、世界银行 Pink Sheet 月度金价（1960 起）、上期所 / 上金所日度（Tushare / AKShare） | 日度；Pink Sheet 次月初发布 | 简报；黄金配置单独立项研究 |
| 通胀与供给冲击 | 油价上涨是需求还是供给；食品与供应链压力 | 原油对股票和铜做回归，残差视为供给 / 预防性部分；FAO 食品价格指数（次月第一周发布）、Pink Sheet 谷物与化肥、GSCPI（会修订）、`T10YIE` | 日 / 月 | 简报，并作为通胀状态标签的输入 |
| 中国国内 | A 股流动性与政策状态 | 社融脉冲（12 个月社融增量 ÷ 4 个季度名义 GDP）、M1（新旧口径分开）、DR007 对 7 天 OMO 利率（2026-11-02 起固定利率操作改为隔夜，7 天改为多重价位中标，这个利差到此为止，不能与之后连线）、中债 10Y 的水平与斜率、ERP（已有 `csi300_valuation@2`）、中美利差与美债 10Y 渠道、政策事件标签（2024-09-24、2025-04-07）、CNH − CNY | 月度为主，次月中旬发布 | 预注册通过后可成为 A 股仓位因子；东吴式 ±1 打分是现成模板 |
| 港股 | 贴现率与资金面 | 0.7 × 美债 10Y + 0.3 × 中债 10Y、HIBOR − SOFR、总结余与强弱方兑换保证触发、南向资金、EPS 修正 | 日度 | 简报；港股仓位因子的候选 |
| 压力触发 | 杠杆平仓的尾部风险 | 日元 N 日急升（2024 年 8 月日元套利平仓规模粗估约 40 万亿日元）、SOFR − IORB、常备回购用量 | 日度 | 事件旗标 |

日元一行的依据是 [BIS Bulletin 90](https://www.bis.org/publ/bisbull90.htm)。社融脉冲的定义见 [东方财富 PDF](https://pdf.dfcfw.com/pdf/H3_AP202208191577367964_1.pdf)；美联储研究也发现，中国信贷冲击对全球风险情绪和商品价格的影响比以往估计更大（[Fed IFDP 1360](https://www.federalreserve.gov/econres/ifdp/files/ifdp1360.pdf)）。

### 只进简报、不进仓位的指标

以下指标只放进简报：CrossBorder GLI 和 65 个月周期；净流动性"合理估值"公式（NL ÷ 1.1 − 1625，常数没有推导，[X 帖子](https://x.com/0xaporia/status/1576623934434611200)）；按美元折算的全球 M2；BIS GLI（季度，滞后 4 个月）；官方 FCI（NFCI、STLFSI4、OFR FSI、CISS），只作交叉验证；铜金比、BDI、经济意外指数、FedWatch 隐含概率。简报由 AI 撰写，读取各模块的输出，所有检索按 as-of 日期过滤，写入 `ledger/briefs/`。AI 的前瞻预测写入 `ledger/forecasts/`，比如下次 FOMC 的决定、信用利差 3 个月内是否走阔 100bp、SPY 4 周后是否在 200 日均线之下。预测按 Brier 分评分，并以市场隐含概率和气候基准作为对照，连续达标的部分才能固化为规则。

### 数据源与按时点读取的坑

| 序列 | 来源 / ID | 起始 | `pit.py` 可用日 | 修订 / 注意 |
|---|---|---|---|---|
| 收益率、实际利率、盈亏平衡通胀 | FRED `DGS2`、`DGS10`、`DFII10`、`T10YIE` | 1976 / 1962 / 2003 / 2003 | 次一交易日 | 不修订 |
| 联邦基金利率 | `DFF`；NY Fed API | 1954 | 次一交易日 | 不修订 |
| 信用利差 | `BAA10Y`；月度 `BAA`、`AAA` | 1986 / 1919 | 次一交易日 | ICE HY OAS 自 2026-04 起 FRED 只提供 3 年，且禁止转载 |
| 广义美元 | `DTWEXBGS` + `DTWEXM` | 2006 / 1973 | 保守滞后 1 周（H.10 每周发布） | 不用 DXY |
| 美联储资产负债表 | `WALCL`、`WDTGAL`、`WRESBAL` | 2002-12 | 周四 16:30 ET 发布，用于周五收盘 | WALCL 是周三水平，TGA 应配同为周三水平的 `WDTGAL`，不要用周均值 `WTREGEN` |
| ON RRP | `RRPONTSYD`；NY Fed API | 2003 | 当日 | 单位是十亿美元，WALCL 是百万美元；本地探针就因此出过错 |
| 日度 TGA | FiscalData DTS | 2005 | 次一工作日 | 2022-04-18 起 `close_today_bal` 为空，需按账户类型读取 |
| NFCI | `NFCI`、`ANFCI` | 1971 | 周三发布上周五的数据 | 每周重估；ALFRED vintage 自 2011-05-25 起 |
| 失业率、初请、CPI、工业产出、M2 | FRED，配合 ALFRED | 1919–1967 | 按实际发布日 | 会修订；本次探针用的是当前版本，含前视偏差 |
| 黄金 | Pink Sheet；COMEX / 上金所 | 1960 | 次月初 / 当日 | LBMA 于 2022 年移出 FRED；Pink Sheet 每月覆盖，需逐次存档 |
| 中国社融、M1、M2 | Tushare `sf_month`（2000 积分）、`cn_m`（600 积分）；AKShare | — | 次月约 15 日的实际发布日 | M1 自 2025 年改口径并回溯到 2024-01 |
| 北向资金 | Tushare 沪深港通 | — | — | 日度净买入 2024-08-16 以后停发 |
| PMI | 国家统计局（Tushare / AKShare）；美国区域联储调查 | — | — | ISM 于 2016 年移出 FRED，需授权 |

表中几项的出处如下：ICE 数据截短见 [FRED](https://fred.stlouisfed.org/series/BAMLH0A0HYM2)；LBMA 移出 FRED 见 [FRED 公告](https://news.research.stlouisfed.org/2022/01/ice-benchmark-administration-ltd-iba-data-to-be-removed-from-fred/)，世界黄金协会也于 2025 年撤下了历史数据（[WGC](https://www.gold.org/goldhub/data/gold-prices)）；ISM 见 [FRED 公告](https://news.research.stlouisfed.org/2016/06/institute-for-supply-management-data-to-be-removed-from-fred/)；DTS 见 [FiscalData](https://fiscaldata.treasury.gov/datasets/daily-treasury-statement/deposits-withdrawals-operating-cash)；NFCI 的 vintage 见 [ALFRED](https://alfred.stlouisfed.org/release?rid=221)；M1 改口径见 [界面](https://www.jiemian.com/article/12064207.html)；社融接口见 [Tushare](https://tushare.pro/document/2?doc_id=310)。

落到代码上，有五条原则。第一，`finqc/ingest/macro.py` 现在通过 `fredgraph.csv` 只能拿到当前版本，这对市场价格序列够用，因为它们不修订，每次抓取存一个 vintage 即可。会修订的宏观序列需要另走 ALFRED：用 `fredapi` 的 `get_series_as_of_date`，密钥放在环境变量 `FRED_API_KEY` 里（[fredapi](https://github.com/mortada/fredapi)）。需要注意的是，ALFRED 页面提示 2026-01-04 以后 FRED 账户不再连接 ALFRED，这是否影响 API 尚未核实（[ALFRED](https://alfred.stlouisfed.org/search?st=chicago)）。另一条路是使用 FRED-MD 自 1999-08 起的月度 vintage（[FRED-MD](https://www.stlouisfed.org/research/economists/mccracken/fred-databases)）。第二，`pit.py` 现在对 `fred` 一律滞后 1 个交易日，需要细化为按序列设定发布规则：H.4.1 周四发布、月度宏观按发布日历、中国数据按实际发布日。第三，所有 z 分数和分位**只用扩展窗口**，全样本归一化本身就是前视。第四，本地 `data/macro/fred/BAMLH0A0HYM2` 只有约 3 年历史，没有更早的 vintage 可以备份，长回测的信用利差只能用 BAA 系列。第五，M1、北向资金、Caixin PMI 改名标普中国 PMI（2025 年 7 月）这几处断点，都应拆成不同的序列 id，而不是悄悄拼接（[AKShare 文档](https://raw.githubusercontent.com/akfamily/akshare/main/docs/data/macro/macro_china.md)）。

### 可借鉴的开源代码与许可证

| 项目 | 许可证 | 借什么 | 怎么用 |
|---|---|---|---|
| [world-intel-mcp](https://github.com/marc-shade/world-intel-mcp) | MIT | 净流动性周三对齐、单位说明、陈旧度上限（月度 75 天、周度 16 天、日度 6 天）、ECB SDMX 键 | 改写进 `finqc/ingest/`，注明出处 |
| [macro-regime-nowcaster](https://github.com/AndrewFSee/macro-regime-nowcaster) | MIT | ALFRED vintage、滤波状态、前缀不变性测试、Estrella–Mishkin probit | 参考设计；它的 GPT 叙事代理不能进回测 |
| [fed-net-liquidity](https://github.com/HP2306/fed-net-liquidity) | MIT | 预注册检验模板 | 对照阅读 |
| [FredMD](https://github.com/joe5saia/FredMD) | MIT | FRED-MD 变换码、Bai–Ng 因子数 | 复制并注明出处 |
| statsmodels | BSD-3 | `DynamicFactorMQ`、`MarkovRegression` | 直接依赖 |
| [Nowcasting-Python](https://github.com/Halalified/Nowcasting-Python) | BSD-3 | 纽约联储现时预测模型的 Python 版 | 参考 |
| fredapi、[sdmx1](https://github.com/khaeru/sdmx) | Apache-2.0 | ALFRED；ECB / BIS / IMF / OECD SDMX | 直接依赖 |
| [AKShare](https://github.com/akfamily/akshare)、Tushare | MIT、BSD-3 | 中国宏观数据 | 依赖；原始输出逐次存 vintage |
| [macrosynergy](https://github.com/macrosynergy/macrosynergy) | BSD-3 | 面板 z 分数工具（JPMaQS 数据付费） | 可选 |
| [ruptures](https://github.com/deepcharles/ruptures)、[hmmlearn](https://github.com/hmmlearn/hmmlearn) | BSD-2、BSD-3 | 变点检测、HMM | 只在截断的历史上运行 |
| [OpenBB](https://github.com/OpenBB-finance/OpenBB) | 当前 LICENSE 为 Apache-2.0（2024-05 起曾为 AGPL） | 各数据源的 fetcher | 只读代码；复制时注明具体 commit |
| DBnomics Python 客户端、[libre-terminal](https://github.com/samlazs/libre-terminal)、[tsseg](https://github.com/fchavelli/tsseg) | AGPL-3.0 | — | 不引入；DBnomics 直接调用其 REST API |
| [DMA_FCI](https://github.com/korobilis/DMA_FCI) | GPL-3.0 | — | 按论文重写 |
| [fcistar](https://github.com/alp-simsek/fcistar)、[New-York-Nowcast](https://github.com/FRBNY-RG/New-York-Nowcast) | 无许可证 | — | 只读 |

MIT、BSD、Apache 的代码可以复制，但要保留版权声明，这与 FinQc 重写 TradeMaster 代码时注明出处的做法一致。GPL 的义务在分发时才触发，AGPL 在通过网络提供服务时就会触发，所以凡是将来可能做成网页或 AI 服务的部分，都不要碰 AGPL 代码。OpenBB 的许可证经历过 MIT → AGPL → Apache 的变化，复制时必须注明具体 commit（[OpenBB 公告](https://openbb.co/blog/license-change-openbb-platform-goes-agpl/)）。以上是对许可证的一般解读，不构成法律意见。

### 检验计划：干净样本只剩 1993 年以前和未来

FinQc 已经用 1993–2026 年的美股和 2011–2026 年的 A 股做过探索，这两段在任何新检验里都不再算样本外。剩下两种干净的检验方式：一是 **1973–1992 年的历史 holdout**，美元信号要到布雷顿森林体系结束后才有意义；规则投票（Part B）从没碰过这一段，但长样本 OLS（Part A'）用 1963–1984 年训练、并把 1985 年起的样本外结果与 1993 年以后合在一起看过，所以严格干净的只有 **1973–1984 年**，1985–1992 年是"轻度污染"（只看过与后期合并的汇总统计）；二是**从 2026 年 12 月起的前瞻记录**。1970 年代的高通胀、股债负相关时期，恰好是检验"利率信号随通胀状态翻转"的理想样本。

| 编号 | 问题 | 检验样本 | 事先固定的规则 | 通过标准（全部事先写明） |
|---|---|---|---|---|
| E1 | 确认 / 缩放信号能否胜过只用趋势 | 1973-01 至 1992-12，月度；用 Ken French 市场收益、月度 BAA − 10Y、`TWEXMMTH`、已实现波动 | A：只用趋势；B：趋势 + 信用 + 美元投票；C：B 再加固定参数的波动目标 | B 或 C 扣 10bp 成本后的 CER ≥ A，且最大回撤不劣于 A；DSR ≥ 0.95（试验数包含约 90 次探索）；PBO < 0.5 |
| E2 | 利率信号按通胀状态翻转是否有效 | 同 E1，包含 1970 年代 | 过去 52 周股票与 Δ10Y 相关为正时，"收益率上升看多"；为负时"看空" | 相对固定符号版本，CER 提高且 Clark-West p < 0.05 |
| E3 | 大合成作为嵌套挑战者能否胜出 | 同 E1，另加前瞻记录 | wide 16 项等权；FRED-MD 第一主成分（按 vintage） | Clark-West p < 0.05 且 CER > 0；同时通过 Nagel 的两个安慰剂检验 |
| E4 | 美债 10Y 下行 / 中美利差对 A 股是否有效 | 前瞻记录；加上未检验过的标的，如中证500、中证1000 全收益和恒生科技 | `y10_6m`、`cn_us_spread_6m`，固定符号 | IC > 0 且 t ≥ 2；在此之前只作低权重的倾斜候选 |
| E5 | 宏观 / 风控预测是否有技能 | 每周写入 `ledger/forecasts/` | AI 前瞻预测，按 as-of 检索 | Brier 分优于市场隐含概率和气候基准，连续达标才固化 |

统计工具都是现成的：DSR 和 PBO 用 `finqc.research.stats` 里的 `deflated_sharpe` 与 `pbo`（[DSR](https://doi.org/10.3905/jpm.2014.40.5.094)；[PBO](https://doi.org/10.21314/JCF.2016.322)），嵌套模型比较用 Clark-West（[Clark & West 2007](https://doi.org/10.1016/j.jeconom.2006.05.023)）。Nagel 的安慰剂检验有两个：把收益换成带反转的人造数据，以及对输入做符号随机翻转的 wild bootstrap。如果一个模型在输入的预测内容被抹掉后表现依旧，说明它学到的只是波动择时下的动量（[Nagel 2025](https://bpb-us-w2.wpmucdn.com/voices.uchicago.edu/dist/f/575/files/2025/07/Complexity_2.pdf)）。

E4 要放低预期。如果月度 IC 是 0.2，t 值约为 0.2 × √n，要 t ≥ 2 需要约 100 个月，要 t ≥ 3 需要约 225 个月。所以仅靠前瞻记录验证 A 股信号，至少要 8 年。

美股仓位族建议设一个试验预算，比如不超过 8 个配置，每个配置都写进预注册。holdout 只用一次，不通过就不调参重跑。所有回测中的信号都来自确定性代码，AI 只负责提出假设和撰写简报。

## 结论

这项研究真正改变的，是"复杂还是简单"这个问题本身。关键不在指标数量，而在**每个指标是价格还是政策反应**。联储利率、净流动性、M2 都是对经济的反应，所以它们在择时检验中方向相反，却在解释当下时不可或缺。趋势、信用利差、美元则是市场已经消化过的风险价格，所以它们能进入仓位。起始假设的三项核心里真正缺的是广义美元。真正需要监控的"体制"，是决定股债相关性符号的通胀状态，而不是流动性总量的高低。

由此得出的设计不是一个"全球宏观因子"，而是一块**分模块的仪表盘**。仓位只听趋势，再在 holdout 中检验少数价格确认信号。黄金、油、粮、中国政策这些非流动性冲击各自保留，以便在 2026 年这种"价格与美元收紧、信用与股市未动"的分歧期，看清楚分歧来自哪里。今后最稀缺的资源不是数据，而是没被看过的样本：1973–1992 年的历史只能用一次，A 股信号的前瞻验证要以年计。所以每一个新指标，都应该先写进预注册，再进入代码。
