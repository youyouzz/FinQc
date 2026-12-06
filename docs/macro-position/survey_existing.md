# 现成的综合宏观 / 周期位置指标：方法、样本外记录与呈现方式（2026-12-06）

本文是"宏观位置指标"这一轮调研的现成产品盘点，重点放在**方法和样本外记录**上，而不是再列一遍清单。以下内容已有覆盖，本文不重复，只引用或补正：产品清单和价格（[existing_dashboards_intl.md](../macro-modules/existing_dashboards_intl.md)）、机构因子框架（[institutional_frameworks.md](../macro-modules/institutional_frameworks.md)）、国内券商和网站（[china_brokers_and_sites.md](../macro-modules/china_brokers_and_sites.md)）、FCI 的构造和 ADS / WEI / GDPNow / Citi 意外指数（[fci_macro_composites.md](../global-macro/fci_macro_composites.md)），以及 [macro-modules.md](../macro-modules.md) §"现成产品"。

标注约定：
- **[local]**：本轮在本地复算，脚本在 scratchpad 的 `macropos/scripts/` 下（见文末）。用的是 FRED 最终版数据，只有 `SAHMREALTIME` 是实时序列。属于探索性计算，没有预注册，共检验了 9 条警报规则和 4 组回归。
- **（二手）**：来自搜索摘要或转述，原文没有打开。
- **（未核实）**：凭背景知识写的，本轮没有找到出处。

---

## 一句话

现成的"综合位置指标"分成三类，样本外记录差别很大：
- **描述"现在有多紧 / 多乱"的压力指数**：做得好，但本质上是两个市场变量。BAA−10Y 利差加 VIX，就能解释 STLFSI4 和 KCFSI 水平方差的 77%–78%、NFCI 的 56% [local]。
- **"衰退是否已经开始"的规则**：输入少、规则写死的那几条（Sahm、CFNAI-MA3、Chauvet-Piger）在样本外最能活，但它们基本是同步指标，信号的中位数出现在衰退开始**之后** 2 个月 [local]。真正领先的只有收益率曲线：领先约 10 个月，但 2022-11 到 2024-11 连续倒挂 25 个月却没有衰退 [local]。大而全的领先合成指数（Conference Board LEI、OECD CLI）记录最差：实时修订很大，2022–24 年又发了约两年的假警报。
- **"资产收益 / 体制 / 时钟"类**：没有一个有独立的样本外记录。能找到的正面证据都是管理人自己的回测，例如 Man / Mulliner 等人的相似度体制方法，毛夏普 0.82。

所以"位置图"能借的主要是两样：**分项贡献的呈现方式**，以及**写死规则、公开命中和误报表的警报**。不能借的是"一个 0–100 的总分"。

---

## 1. 金融条件 / 压力合成

### 1.1 方法对照表

| 指标 | 输入 | 标准化 | 加总 | 频率 / 滞后 | 修订 | 样本外记录与已知失败 | 私人用户能否拿到 | FinQc 可借 |
|---|---|---|---|---|---|---|---|---|
| **Chicago Fed NFCI / ANFCI** | 105 个指标，分风险、信用、杠杆三个子指数 | 每个指标去均值、除以标准差；1971 年起全样本均值为 0、标准差为 1 | 动态因子模型，EM 估计，可处理不平衡、混频面板 | 周度 | 每周重估，历史值会变 | 2022 年 3 月到 2023 年底加息最快的时候，NFCI 最高只到 −0.099（2022-10-07），**一周都没有转正**；ANFCI 最高 0.000 [local]。芝加哥联储自己承认：因为危机尖峰把均值拉高，NFCI 约 70% 的时间低于 0，于是推出以中位数和 MAD 标准化的"renormalized NFCI"，它在 2023 年转正，原版没有（[Chicago Fed Insights 2024](https://www.chicagofed.org/publications/chicago-fed-insights/2024/nfci-future-economic-growth)） | 免费，FRED / 官网 | 三个子指数分开展示；**均值口径和中位数口径并列** |
| **Fed Board FCI-G** | 7 个：联邦基金利率、10Y、按揭利率、BBB 收益率、股指、房价、美元 | 不做统计标准化。单位是"未来一年对 GDP 增速的拖累或助推，百分点" | 用 FRB/US 等模型的脉冲响应做权重（理论权重） | 月度，每月 20 日发布 | 实验性产品，可能修订 | 2023 年与统计型 FCI 背离：它显示 2022 年加息的滞后拖累，统计型指数显示宽松。没有收益预测记录（[FEDS Note](https://www.federalreserve.gov/econres/notes/feds-notes/a-new-index-to-measure-us-financial-conditions-20230630.html)） | 免费，有 CSV 和代码 | **有经济单位**的读数（"拖累 X 个百分点"），比"Z 个标准差"好解释 |
| **GS FCI** | 无风险利率、汇率、股票估值、信用利差 | — | 按各变量对一年 GDP 的影响加权 | 日度 | — | 股票权重约 5%，但波动大，主导了指数的变动。2018 年四季度约 0.75σ 的收紧主要来自股市回调（[BIS QR 2018-12](https://www.bis.org/publ/qtrpdf/r_qt1812s.htm)） | 专有 | 引以为戒：小权重、高波动的成分会"偷走"指数 |
| **Bloomberg US FCI** | 货币市场、债券、股票三块，第三方称约 50 个变量（二手） | z 分数，基期没有核实（常见说法是 1994 至 2008 年 6 月，未核实） | 里士满联储把它列为**等权**指数的例子（[Richmond Fed EB 21-01](https://www.richmondfed.org/publications/research/economic_brief/2021/eb_21-01)） | 日度 | — | 没有找到公开评估 | 终端专有 | — |
| **St. Louis STLFSI4** | 18 个周度序列：7 个利率、6 个利差、5 个其他 | 标准化 | 主成分 | 周度，约 5 天滞后 | 已出 4 个版本（2020、2022-01、2022-11），旧版停更 | 2023-03-17（SVB）达 1.135 [local]。按"转正"做警报，13 段里有 7 段是误报 [local] | 免费 | 版本断点必须当作序列断点处理（对应 `id@version`） |
| **OFR FSI** | 33 个变量，5 类（信用、股票估值、融资、避险资产、波动）× 3 个地区 | 标准化 | 按协动设权的统计算法 | 日度，数据滞后 2 个工作日 | 有修订史表格；2026 年 5 月出过 CEMBI 数据源错误，已更正（[OFR](https://www.financialresearch.gov/financial-stress-index/)） | 没有找到收益预测评估 | 免费下载 | **分类 × 地区贡献条**是最好的呈现范例 |
| **KC Fed KCFSI** | 11 个变量 | 均值 0、标准差 1 | 主成分，载荷用 1990-02 至当月的数据重估，所以"历史值修订是方法内在的"（[KC Fed](https://www.kansascityfed.org/data-and-trends/kansas-city-financial-stress-index)；[Hakkio & Keeton 2009](https://fedinprint.org/item/fedker/31620)） | 月度 | 每月重估 | 按"转正"做警报，10 段里 6 段误报 [local]。2018 年 Cook & Doh 改版（二手） | 免费，FRED | — |
| **ECB CISS** | 15 个压力指标，分 5 个市场板块 | 先按经验累积分布函数（CDF）转成序数分位（未核实），再用投资组合理论加总 | 板块间时变相关作权重，多个板块同时承压时放大，体现"系统性" | 周度；新版有日度 | — | 2023 年 WP 2842 推出日度增强版（覆盖欧元区和美国），并用 **bootstrap 检验指数是否高于"正常无害"水平**，代替拍脑袋阈值。分位数 VAR 显示系统性压力是大衰退的主因，对新冠衰退贡献小（[ECB WP 1426](https://ECB.eu/pub/pdf/scpwps/ecbwp1426.pdf)；[WP 2842](https://econpapers.repec.org/RePEc:ecb:ecbwps:20232842)） | 免费，ECB 数据门户 | "同时性"加权的思路；**用统计检验定阈值** |
| **IMF GFSR** | 两层：(a) 脆弱性矩阵 / 热力图，行是银行、非银、家庭、企业、政府，列是估值、杠杆、期限错配、外债、关联度；(b) 增长在险（GaR），各国 FCI 最多用 17 个变量 | 热力图的标准化方法在文中没有写明 | IMF 自己说矩阵"不能单独给出一个定量严重度"（[IMF SDN 2019](https://www.imf.org/en/publications/staff-discussion-notes/issues/2019/08/23/a-monitoring-framework-for-global-financial-stability-46645)） | 半年度 | — | GaR 的读数例子：2025 年 4 月的 GFSR 称未来一年全球增速有 5% 的概率低于 0.4%（[GFSR 2025-04](https://www.imf.org/-/media/files/publications/gfsr/2025/april/english/text.pdf.md)）；2026 年 4 月是 0.75%（[GFSR 2026-04](https://www.imf.org/-/media/files/publications/gfsr/2026/april/english/text.pdf.md)）。SDN 没有给出样本外评估 | 报告免费，底层数据不公开 | 用热力图呈现"哪个部门 × 哪类脆弱性"，**不汇总成一个数** |

### 1.2 本轮新增的三条证据

**(a) 压力指数之间高度冗余，两个市场变量就能张成大部分 [local]。** 我用周度 BAA−10Y 信用利差和 VIX 两个变量做线性回归（脚本 `survey_fci_redundancy.py`）：

| 指数 | 水平 R² | 4 周变化 R² | 样本起点 |
|---|---:|---:|---|
| STLFSI4 | 0.77 | 0.62 | 1993-12 |
| KCFSI（月度） | 0.78 | — | 1990-02 |
| NFCI | 0.56 | 0.43 | 1990-01 |
| ANFCI | 0.53 | 0.40 | 1990-01 |

三个官方指数水平之间的相关是 0.86–0.91，4 周变化之间是 0.63–0.67。这填上了 fci_macro_composites.md 留下的空白（"没找到官方 FCI 与少数市场变量的相关表"）。NFCI 被张成得最少，因为它的杠杆子指数是慢变量。另外，本地缓存里的 ICE BofA HY OAS（`BAMLH0A0HYM2`）只从 2023-12 开始，FRED 现在似乎只给最近约 3 年，所以长样本只能用 Moody's 的 BAA10Y。

**(b) BIS 2025：单一 FCI 把两个不同的东西混在了一起。** Lombardi、Manea、Schrimpf 用 2002–2025 年的动态因子模型，从融资条件里提取"安全收益率因子"和"风险因子"两个因子，合计解释 60% 以上的方差。风险因子对 GDP、投资、通胀的预测力强于安全收益率因子。作者的结论是：现有指数构造不透明，把这两个维度混在一起，应该分开监测（[BIS WP 1272](https://www.bis.org/publications/working-paper-1272-financial-conditions-and-macroeconomy-two-factor-view)）。这为 macro-modules.md 的"不合成"提供了一条独立的外部论据。2022 年 NFCI 不转正，正是两个因子方向相反的结果：利率在收紧，风险溢价在宽松。

**(c) 增长在险（GaR）的样本外证据比原论文弱。** Adrian、Boyarchenko、Giannone（2019）发现 NFCI 主要影响未来 GDP 的左尾（[AER](https://www.aeaweb.org/doi/10.1257/aer.20161923)）。但 Plagborg-Møller、Reichlin、Ricco、Hasenzagl 在 13 个发达经济体上做了包括完全实时在内的样本外评估，结论是：**在实体指标之外，金融变量对 GDP 分布预测的增量很小**（[BPEA 2020](https://ideas.repec.org/a/bin/bpeajo/v51y2020i2020-01p167-229.html)；[会议稿](https://www.brookings.edu/wp-content/uploads/2020/03/Plagborg-M%C3%B8ller-et-al-Conference-Draft.pdf)）。这与本仓库"模块状态对风险几乎没有增量"的结论同向。

### 1.3 对收益的预测

结论沿用前文：FCI 只有在样本包含 2008 年时才"能预测"股票收益（[Aramonte et al. FEDS 2013-39](https://www.federalreserve.gov/econres/feds/assessing-and-combining-financial-conditions-indexes.htm)）。本轮没有找到相反的证据。

---

## 2. 周期 / 衰退合成

### 2.1 方法与记录

| 指标 | 输入 / 方法 | 修订 | 样本外记录与已知失败 | FinQc 可借 |
|---|---|---|---|---|
| **Conference Board LEI** | 10 个成分固定权重。"3Ds"规则：6 个月扩散指数 ≤ 50，**并且**6 个月年化跌幅低于阈值 | 成分和权重多次调整 | Diebold & Rudebusch（1991，JASA）用当时实际发布的数据做递归样本外预测，发现 LEI 的精度大幅下降；修订数据上的好成绩主要来自**事后调整成分**（二手，经 [Conference Board WP E-0012-03](https://www.conference-board.org/pdf_free/workingpapers/E-0012-03-WP.pdf) 转述）。2022–24 年 LEI 持续下跌，Conference Board 一直预告衰退，直到 2024 年底才宣布"不再发出衰退信号"（[LEI 2024-11](https://conference-board.org/topics/us-leading-indicators/press/us-lei-nov-2024)）。批评者认为它是改规则而不是认错（[Yardeni](https://www.yardeniquicktakes.com/misleading-indicators-still-misleading/)）；有二手说法称连续 21 个月发出衰退信号，同期实际 GDP 年化增长 2.9%（[eco3min](https://eco3min.fr/en/qa/conference-board-lei-false-signals/)，二手）。阈值本身也在漂移：2025 年 1 月的新闻稿写 −4.4%，2026 年 10 月写 −4.3%（[2026-10 新闻稿](https://www.conference-board.org/pdf_free/press/US%20LEI%20PRESS%20RELEASE-%20October%202026.pdf)） | 用**扩散度**加**幅度**的双条件做警报；同时警惕阈值被事后调整 |
| **OECD CLI** | 各国约 8 个成分，滤波去趋势，振幅调整后以 100 为长期趋势（[OECD 方法文件](https://oecd.org/content/dam/oecd/en/data/methods/OECD-System-of-Composite-Leading-Indicators.pdf)） | 滤波有端点问题，最近几个月修订大；OECD 研究过用 MDFA 替代 HP 滤波（二手） | 美国 CLI 低于 99.5：1955 年以来 17 段，6 段误报，包括 **2022-07 至 2024-09**；2025-04 起的一段还没有到判定期 [local]。注意，FRED 上的美国 CLI（`USALOLITOAASTSAM`）已经更新到 2026-10 [local]，fci_macro_composites.md 说"OECD CLI 镜像停更"只适用于它列的那几个序列 | 不建议用：滤波加修订，不适合按时点使用 |
| **Sahm rule** | 失业率 3 个月均值减去前 12 个月最低值，≥ 0.5 触发 | `SAHMREALTIME` 用实时数据 | 1961 年以后的 8 次衰退全部捕捉。信号中位数在衰退开始后约 2 个月；误报 2 段：1976-11，以及 **2024-07 至 2024-09（峰值 0.57，2024-08）** [local]。2024 年触发后没有衰退。Sahm 本人承认规则分不清劳动供给上升（移民）和需求下降（[Fortune 2024-08](https://fortune.com/2024/08/02/recession-indicator-claudia-sahm-rule-trigger-unemployment-rate-jobs-report/)；[Britannica](https://britannica.com/money/sahm-rule-recession-indicator)）。RSM 估计至少 19% 的失业率上升来自供给（[RSM](https://rsmus.com/insights/economics/why-the-labor-market-is-stronger-than-the-unemployment-rate-indicates.html)） | 实时构造、规则一句话、可复算，是好警报的范本。但它是**同步**指标，不是领先指标 |
| **收益率曲线（NY Fed 概率模型）** | 10Y − 3M 利差做 probit，预测 12 个月后是否衰退（[NY Fed](https://www.newyorkfed.org/research/capital_markets/ycfaq)） | 利差不修订 | 1982 年以来，月均倒挂 7 段：4 次衰退前都倒挂过，领先中位数约 10 个月；**2022-11 至 2024-11 连续倒挂后 24 个月内没有衰退**；2025-03 至 2025-08 再次倒挂，还没有到判定期 [local]。日度最低 −1.89（2023-05-04），最近一次倒挂在 2025-10-16，2026-12-04 为 +0.67 [local]。2023 年 9 月圣路易斯联储的同类模型给出 12 个月内衰退概率 65%（[St. Louis Fed](https://www.stlouisfed.org/on-the-economy/2023/sep/what-probability-recession-message-yield-spreads)）。NY Fed 2025 年的文章专门讨论了这个概率本身的估计不确定性（[Liberty Street 2025-05](https://libertystreeteconomics.newyorkfed.org/2025/05/how-uncertain-is-the-estimated-probability-of-a-future-recession)）。Fed Board 2018 年的研究认为近端远期利差比 10Y−3M 更有信息（[FEDS Note 2018](https://www.federalreserve.gov/econres/notes/feds-notes/dont-fear-the-yield-curve-20180628.htm)） | 少数真正领先的变量；呈现时必须带上"领先期分布很宽，有过长期误报" |
| **CFNAI-MA3 < −0.7** | 85 个月度指标的第一主成分 | 修订 | 10 段，0 误报，但信号中位数在衰退开始后约 2 个月；而且用的是最终版数据 [local] | 同步确认工具 |
| **Chauvet-Piger 平滑衰退概率** | 4 个同步变量，动态因子 + Markov 切换 | 平滑概率会修订 | 按 > 50% 判定，最终版数据下 2001 年衰退期间最高只有 28.8%，**漏报** [local]；其余衰退都在开始后约 2 个月确认 | 动态因子 + 状态切换是"状态标签"的一种透明做法 |
| **KC Fed LMCI** | 24 个劳动市场变量做因子分析，第一因子是"活动水平"，第二因子是"动量"，经 varimax 旋转（[KC Fed](https://www.kansascityfed.org/data-and-trends/labor-market-conditions-indicators/)；[附录](https://www.kansascityfed.org/documents/9439/Industry-LMCI-Data-Appendix-03_22_23.pdf)） | 重估 | 没有找到正式的样本外评估。2025 年底因为政府数据延迟，另发了一个剔除延迟序列的版本（二手） | **"水平 + 动量"两轴**，比单一读数更能表达"位置" |
| ADS / GDPNow / WEI / Citi 意外指数 | 见 [fci_macro_composites.md §2](../global-macro/fci_macro_composites.md) | — | GDPNow 自 2011 年起 RMSE 1.22 个百分点；Citi 意外指数按构造会均值回归 | — |

### 2.2 警报规则的分段记录 [local]

脚本 `survey_alert_track.py` 把每条规则的触发月份合并成段（间隔 ≤ 3 个月算同一段）。判定标准：段的起点前 12 个月到后 24 个月内有 NBER 衰退开始，算命中，否则算误报。领先期 = 衰退开始月 − 信号段起点，负数表示信号晚于衰退开始。注意，除 Sahm 外都是最终版数据，会高估实时表现；阈值是常用值，没有优化。

| 规则 | 样本 | 段数 | 命中 | 误报 | 领先中位数（月） | 误报段 |
|---|---|---:|---:|---:|---:|---|
| Sahm 实时 ≥ 0.5 | 1959–2026 | 14 | 12 | 2 | −2 | 1976-11；2024-07..09 |
| 10Y−3M < 0 | 1982–2026 | 7 | 5 | 1 | +10 | 2022-11..2024-11（另有 2025-03 起一段未判定） |
| CFNAI-MA3 < −0.7 | 1967–2026 | 10 | 10 | 0 | −2 | — |
| Chauvet-Piger > 50% | 1967–2026 | 8 | 8 | 0 | −2 | 漏报 2001 |
| OECD CLI 美国 < 99.5 | 1955–2026 | 17 | 10 | 6 | +3 | 1962、1966–67、1995–96、2011、2015–16、2022-07..2024-09 |
| NFCI > 0 | 1971–2026 | 11 | 6 | 5 | +8 | 1975、1983、1984、1987–91、1998 |
| ANFCI > 0 | 1971–2026 | 16 | 9 | 7 | +7 | 1984–90 多段、1998、2010、2011 |
| STLFSI4 > 0 | 1993–2026 | 13 | 5 | 7 | +7 | 1997、1998–2003、2010、2011–12、2015、2015–16、2022-05..2023-03 |
| KCFSI > 0 | 1990–2026 | 10 | 3 | 6 | +5 | 1992、1998–2003、2011–12、2015–16、2022、2023 |

读法：
1. 不误报的规则，基本都是确认"衰退已经开始"的同步规则。
2. 能领先的规则（曲线、CLI、FCI）都有大量误报。
3. 压力指数**不是**衰退指标：一半左右的转正段之后没有衰退。它适合描述"现在乱不乱"，不适合预告周期。

---

## 3. 体制 / 时钟框架

| 框架 | 方法 | 样本外记录 | 可得性 | 评价 |
|---|---|---|---|---|
| **Merrill 投资时钟**（2004） | 产出缺口 × CPI 相对趋势，分四相；用修订数据回测 1973 年以来 | 原报告自称不是实时规则（见 fci_macro_composites.md §3）。一份中国本土检验称整体正确率 40%，各相 30%–50%（[富途转载泽平宏观](https://news.futunn.com/post/8880443/china-s-merrill-lynch-clock-the-period-of-overheating-the)，二手，方法未核实） | 公开概念 | 相位"顺时针轮动"的隐含假设在 2008 年后和 2022 年都不成立 |
| **Fidelity 商业周期**（早期 / 中期 / 晚期 / 衰退） | 资产配置研究团队（AART）"定量支撑、概率化"判断周期阶段，与战术（1–12 个月）、长期（10–30 年）两个层面并列（[Fidelity 白皮书](https://institutional.fidelity.com/app/literature/white-paper/953042/the-business-cycle-approach-to-asset-allocation.html)；[Fidelity 学习中心](https://www.fidelity.com/learning-center/trading-investing/markets-sectors/business-cycle-investing-implications)） | 没有公开的阶段判定规则或实时命中率。资产 × 阶段的收益表是事后按阶段分组的统计 | 免费的季度更新 | 好的一点是同时给出"各阶段概率"；问题是阶段事后才确定 |
| **Bridgewater All Weather / Hedgeye GIP / 42 Macro GRID** | 增长 × 通胀四象限 | 见前文：没有独立记录 | 专有 | 前文已建议不要把模块硬塞进一个象限 |
| **Two Sigma GMM 体制**（2021） | 对因子镜头的 17 个因子收益拟合 4 簇高斯混合模型；事后看簇的均值和波动来命名：Crisis、Steady State、Inflation、Walking on Ice（[Two Sigma](https://www.twosigma.com/articles/a-machine-learning-approach-to-regime-modeling)） | 作者明说模型"不具预测性"；逐期独立判断，常有突然切换；没有样本外验证 | 文章免费 | 适合做描述性标签；切换频繁这一点，说明需要 `regime.py` 那样的滞回机制 |
| **Man / Mulliner, Harvey, Xia, Fang, Van Hemert "Regimes"**（JPM 2026） | 7 个变量：标普 500、10Y−3M、WTI、铜、短债收益率、VIX、3 年股债相关。每个变量取 12 个月变化，除以滚动 10 年标准差，截断在 ±3；对每个历史月份算欧氏距离，**排除最近 36 个月**以免变成动量；取最相似的 20% 月份，按其后的因子收益决定 6 个因子的多空（[Man Institute](https://www.man.com/insights/regimes-systematic-models-power-of-prediction)；[CXO](https://cxoadvisory.com/economic-indicators/history-rhymes-premium)；[Duke](https://scholars.duke.edu/publication/1704567)） | 1985–2024，"最相似减最不相似"组合**毛**夏普 0.82，alpha 约 3 个标准误。作者自己列出的问题：变量选择有前视；表示方式、期限、阈值、权重都会影响结果；"最相似五分位最好"是看过五分位结果之后才确定的 | 论文 | **类比清单**的最好范本：距离透明、可复算。但 7 个变量全是市场价格，它的"体制"本质上是市场状态，不是宏观状态 |
| **State Street MRI** | 隐含股票波动、隐含外汇波动、信用利差，合成为 0–100%；分 Euphoria、Low Risk、Normal、High Risk、Crisis 五档（[SSGA MRI 2023Q2](https://ssga.com/hk/en/institutional/ic/insights/mri-q2-2023)；[2024Q2](https://ssga.com/us/en/individual/insights/mri-q2-2024)） | SSGA 自称经过 12 个月以上的测试、能用于交易，没有公开数据。另有一套 23 特征的混合模型研究，与 MRI 是两回事（[SSGA 2026](https://www.ssga.com/library-content/assets/pdf/global/pc/2026/decoding-market-regimes-machine-learning-insights.pdf)） | 只有季度评论 | 本质上是"波动 + 利差"，与 1.2(a) 一致 |
| **BlackRock** | 六个宏观因子：增长、实际利率、通胀、信用、新兴市场、商品或流动性（见 institutional_frameworks.md） | 风险归因工具，不是体制预测 | 专有 | — |
| **MacroMicro MM 指数** | 分资产基本面指数，权重随市况动态调整、不公开（见前文） | 没有公开复盘 | 付费，个人版不能下载 | 只能当指标清单 |
| **台湾国发会景气对策信号** | 9 个构成项目（M1B、股价、工业生产、加班工时、出口、机电进口、批发零售餐饮营业额、制造业销售量、制造业营业气候测验点），每项按阈值亮灯计分，合计分数对应红、黄红、绿、黄蓝、蓝五灯；2026 年 9 月为 41 分红灯（[中时](https://wantrich.chinatimes.com/news/20261030900060-420501)；[TechNews](https://technews.tw/?p=213023)；每项 1–5 分、总分 9–45 的计分表未在一手文件核实） | 官方没有公开的预测评估 | 免费 | 官方"灯号计分卡"的成熟例子：**每一项各自亮灯**，总分只是附属。缺点是阈值固定，结构变化后会长期偏红或偏蓝 |
| **国内券商 / 有知有行等** | 国盛赔率 / 胜率 / 趋势 / 拥挤度、华泰五因子、中金、招商、有知有行温度计 | 只有自报跟踪；华泰承认近两年宏观因子模型超额不佳（见 china_brokers_and_sites.md §6） | — | 前文已覆盖 |

---

## 4. 估值 / 位置"温度计"

| 指标 | 方法 | 记录与问题 | FinQc 可借 |
|---|---|---|---|
| **巴菲特指标**（CurrentMarketValuation） | 美股总市值（1970 年后用 Wilshire 5000）÷ 名义 GDP（当季用 GDPNow）。对比率拟合**指数趋势线**，按偏离趋势的标准差分档。2026-06-30 读数 244%，高于趋势约 81%（约 2.6σ），标为"Strongly Overvalued"（[CMV](https://www.currentmarketvaluation.com/models/buffett-indicator.php)） | 页面没说趋势线是否全样本拟合。如果是，每加一个新点趋势都会重算，历史上的"偏离"不是当时能看到的。海外收入、利率水平等结构变化也被页面自己列为局限 | 若要用，趋势必须扩展窗口重估，并同时展示原始分位 |
| **CAPE** | 价格 ÷ 10 年平均实际盈利 | Asness、Ilmanen、Maloney（2017）：样本内看起来很强，但逆向择时在过去约 60 年**跑输**；与未来 5–10 年收益的关系更可靠；建议加动量、只"小罪"（[AQR](https://www.aqr.com/Insights/Research/Journal-Article/Market-Timing-Sin-a-Little)）。会计准则变化会造成断点（Siegel 2016 的观点，未核实） | 只作长期赔率维度，不作择时开关（与华创 ERP 复盘的结论一致） |
| **ERP 看板** | Damodaran 月度隐含 ERP（[NYU](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/implpr.html)，本轮未打开）；"Fed 模型"式的盈利收益率减国债收益率 | Fed 模型把名义和实际混用，学界早有批评（Asness 2003，未核实）。华创的内资 / 外资双 ERP 见前文 | 用两种口径并列；分位要标明窗口 |
| **黄金 vs 实际利率**（Longtermtrends 等） | 金价对 10Y TIPS 收益率的比值图（[Longtermtrends](https://www.longtermtrends.com/)） | 2022 年水平关系断裂，2026 年 1–9 月 β 回归，10–11 月又消失（见 [tips-gold-2026.md](../tips-gold-2026.md)） | 只展示，不当公允价 |
| **CNN 恐惧贪婪** | 7 项（动量、新高新低、广度、看跌看涨比、VIX、垃圾债需求、避险需求），每项按偏离自身常态的程度映射到 0–100，再**等权**平均（[CNN](https://money.cnn.com/data/fear-and-greed/)；[NerdWallet](https://www.nerdwallet.com/article/investing/what-is-the-fear-and-greed-index)，二手） | 没有官方的预测评估 | 等权、子项全部公开，比动态权重诚实；但一个总分仍然掩盖了子项分歧 |

---

## 5. 问题一：哪些合成方法在样本外活下来了，对什么目标

**按目标分开看，结论很不一样。**

1. **压力的即时描述（nowcast）**：动态因子、主成分、CISS 式的组合加权、等权 z 分数，几种方法的结果高度一致。官方指数之间的水平相关有 0.86–0.91，两个市场变量就能张成其中 53%–78% [local]。能活下来的原因很简单：目标就是"当下"，不需要预测。方法选择的影响很小，**标准化方式**（均值还是中位数、全样本还是扩展窗口）的影响反而更大，见 NFCI 和 renormalized NFCI 的分歧。
2. **衰退**：
   - 活得最好的是**输入少、有理论、规则写死**的指标：Sahm（实时构造）、CFNAI-MA3、Chauvet-Piger 的动态因子 + Markov 切换、收益率曲线。
   - 前三个其实是"确认"，信号晚于衰退开始约 2 个月。
   - 收益率曲线是唯一稳健领先的，但 2022–24 年出现了一次 25 个月的误报。
   - 大而全的固定权重领先指数（LEI、CLI）样本外最差：实时修订（Diebold & Rudebusch 1991）、事后改成分、2022–24 年的长假警报。
   - GaR 类的"金融条件预测衰退尾部"，在严格样本外几乎没有增量（Plagborg-Møller 等 2020）。
3. **资产收益**：
   - 用估计权重合成很多宏观变量，样本外全军覆没：Welch–Goyal；本仓库 16 信号合成的样本外 R² 为 −166%。
   - 少数还能站住的有三类：
     - **对各变量的预测做等权平均**，而不是先合成输入再估计。Rapach、Strauss、Zhou（2010）在 Welch–Goyal 的同一批变量上得到统计和经济上都显著的样本外增益（[RFS](https://ideas.repec.org/a/oup/rfinst/v23y2010i2p821-862.html)）。具体数字我记得是季度 R² 约 3%，未核实。
     - **价格趋势**。
     - **估值，仅在 5–10 年期限上**。
   - 相似度体制、GMM 体制、四象限时钟，都没有独立样本外记录。Man 的结果是毛回测，而且作者自己承认有选择偏差。

**方法排序（推断）**：
- 做描述时，等权 z 分数、主成分、动态因子差别不大，选最透明的一种即可。
- 做预测时，权重越是估计出来的，越容易过拟合。预测组合优于输入组合（"组合之谜"，Stock & Watson 2004，未核实）。
- 理论权重（FCI-G 的脉冲响应）给出有经济单位的读数，可解释性最好，但没有证据说它预测更准。

---

## 6. 问题二：合成指数的常见失败模式

| 失败模式 | 典型案例 | 对位置图的含义 |
|---|---|---|
| **结构断点** | LEI 偏重利率敏感、偏制造业的成分，服务业主导的扩张期误报（2022–24）；Sahm 碰上移民带来的劳动供给冲击（2024）；收益率曲线受期限溢价和 QE 影响（2022–24 长倒挂）；STLFSI 已出 4 个版本；Cleveland CFSI 因计算错误在 2016 年停更；bluetouff 看板 2026-08-03 换版 | 每个子项都要带 `id@version`；跨版本不算变化；同一个阈值不要横跨断点使用 |
| **标准化窗口与基准** | NFCI 约 70% 的时间低于 0，"0 = 平均"不等于"典型"。最新 NFCI 为 −0.407，读作"比平均宽松 0.4σ"，但它正好落在全样本第 **48** 百分位，也就是完全典型 [local]。TIPS 分位在 2003 年起算是 P99.75，1982 年起算是 P55（tips-gold-2026.md） | 同时给出均值 z、中位数口径和分位，并**写明窗口**；必要时再给锚定差（如实际利率 − r*） |
| **重复计算** | NFCI 有 105 个变量，很多高度共线；GS FCI 的股票成分只占 5% 权重却主导了变动；BIS 发现单一 FCI 混合了利率和风险两个因子；FCI 之间相关 0.86–0.91 [local] | 一个变量只进一个子项；子项之间公布相关矩阵；不要把 NFCI、STLFSI、OFR FSI 同时当作"三个独立信号" |
| **修订** | LEI 在实时数据上失效（Diebold & Rudebusch）；KCFSI 的主成分每月重估，"历史值修订是方法内在的"；NFCI 的动态因子重估；OFR FSI 的数据错误更正；CLI 滤波端点；巴菲特指标的趋势线重拟合 | 官方合成指数从现在起按周存 vintage；回测只用不修订的原始市场序列或 ALFRED vintage |
| **权重和阈值过拟合** | FCI 的选材受 2008 年启发（Hatzius et al. 2010 自己承认）；LEI 的"3Ds"阈值漂移（−4.4% → −4.3%），规则也从"连跌 3 个月"改过；Man 的"最佳五分位"是事后选的；42 Macro 自称"97% 的涨幅在 risk-on"，没有审计 | 阈值预注册；改阈值就升版本，并保留旧版本的读数 |
| **误报和"早得太久"** | LEI、CLI、收益率曲线在 2022–24 年；Sahm 在 2024 年；压力指数转正后约一半没有衰退 [local]；ERP 在 2021–24 年高位钝化（华创） | 每条警报旁边都附上历史命中和误报表，以及"上次触发后发生了什么" |
| **把同步指标当领先指标卖** | CFNAI、Sahm、Chauvet-Piger 的信号中位数在衰退开始后 2 个月 [local] | 标签上写明"确认型"还是"领先型" |
| **数据可得性悄悄变化** | FRED 上的 ICE BofA OAS 只剩近 3 年 [local]；OECD 部分序列在 FRED 上停更 | 数据源健康检查，缺失时降级展示，不静默插值 |

---

## 7. 问题三：好产品怎样呈现"位置"，哪些呈现会误导

### 7.1 值得借鉴的呈现

1. **分项贡献条**（OFR FSI 的 5 类 × 3 个地区；NFCI 的三个子指数）：先回答"是什么在动"，再看总读数。
2. **两种标准化并列**（芝加哥联储的 NFCI 与 renormalized NFCI）：读者能直接看到"比平均紧，但比典型松"这类分歧。
3. **带单位的读数**（FCI-G 的"未来一年 GDP 拖累 X 个百分点"；GaR 的"5% 概率增速低于 Y"）：比无单位的 σ 好懂，也更容易事后检验。
4. **分布而不是点**（GaR 的扇形图；Atlanta Fed MPT 的利率路径分布）。
5. **规则写死、可复算的警报**（Sahm ≥ 0.5；CFNAI-MA3 < −0.7；CISS 的 bootstrap 显著性阈值；LEI 的扩散 + 幅度双条件）。好的做法是把历史命中和误报表一起摆出来。
6. **两轴位置**（KC LMCI 的水平 × 动量）：天然对应"在哪里"和"往哪走"，比单一温度更接近用户问的"位置"。
7. **逐项灯号计分卡**（台湾景气对策信号；IMF 部门 × 脆弱性热力图）：每一项各自亮灯，用户能看到分歧。IMF 明说热力图不汇总成一个严重度。
8. **类比清单**（Man / Mulliner）：列出最相似的历史月份及其距离，最好再加上那些月份之后结果的**离散度**，而不只是平均值。

### 7.2 会误导的呈现

1. **单一 0–100 仪表盘**（CNN 恐惧贪婪、SSGA MRI、各种"温度计"）：隐藏了子项分歧、窗口选择和权重。CNN 起码公开了等权和子项，动态权重的产品（MacroMicro）连这一点都做不到。
2. **"0 = 正常"的暗示**：在右偏分布上（NFCI），0 不是中位数。最新 NFCI 为 −0.41，对应第 48 百分位 [local]。
3. **全样本拟合的趋势线偏离**（巴菲特指标的"Strongly Overvalued"）：趋势本身用到了未来数据，而且结构变化会让"高估"持续多年。
4. **不标窗口的分位**：同一个 TIPS 收益率可以是 P99.75，也可以是 P55。
5. **相位时钟**（Merrill、Fidelity）：画成圆圈，暗示确定的顺时针轮动和可知的当前相位。实际上相位常常是事后才定，有二手检验称正确率只有 40%。
6. **没有校准的"概率"**：probit 给出的"65% 衰退概率"看起来很精确，但估计不确定性很大（NY Fed 2025），而且最近一次没有兑现。概率读数应附上 Brier 分或校准图。
7. **价格路径叠图类比**：把今天的走势叠在 1929 年、1987 年或 2008 年上。样本只有 1 个，又是按形状挑出来的。本仓库 tips-gold-2026.md 对 2013 / 2022 / 1994 类比已经写明"N 极小，只作叙事"。
8. **事后调阈值的颜色**：LEI 的阈值漂移，以及任何"重新校准"后的历史回填。颜色看起来一直是对的，但当时并不是这个颜色。

---

## 8. 对 FinQc 的借鉴清单（推断）

| 借什么 | 来源 | 怎么用 |
|---|---|---|
| 分项贡献条，不出总分 | OFR FSI；IMF 热力图；BIS 两因子 | 位置图每个模块显示子项读数；利率因子和风险因子分开 |
| 均值 z、中位数口径、扩展窗口分位并列，并写明窗口 | 芝加哥联储 renormalized NFCI；tips-gold 的窗口效应 | 每个读数三个数字加窗口标签 |
| 有经济单位的读数 | FCI-G、GaR | 能换算单位的子项（如利率 − r*）优先展示单位 |
| 规则写死的警报，附命中 / 误报表 | Sahm、CFNAI-MA3、CISS bootstrap | 警报进 `ledger/forecasts/`，用 Brier 评分；规则带 `id@version`；标明"确认型"还是"领先型" |
| 水平 × 动量两轴 | KC LMCI | 每个模块的位置用两轴表示，而不是一个温度 |
| 类比清单：距离透明，排除最近 36 个月，展示结果离散度 | Man / Mulliner | 只作描述；样本量要标出来 |
| 官方合成指数按周存 vintage | NFCI、STLFSI4、OFR FSI、KCFSI 都会修订 | `data/macro/<source>/<series>/` 按 vintage 存，只用作对照和简报 |
| 两个市场变量的"压力"代理 | 1.2(a) [local] | 用 BAA−10Y（长样本）加 VIX，就能复现官方压力指数的大部分；官方指数只作校验 |
| **不借** | 单一 0–100 总分；相位时钟；全样本趋势线；没有校准的概率 | — |

---

## 9. 未能核实与局限

- 本轮没有打开原文、只依赖二手转述的有：Bloomberg FCI 的成分和基期；CISS 的 CDF 转换细节；KCFSI 的 2018 年改版细节；Diebold & Rudebusch 1991 的具体数字；Rapach 等 2010 的 R² 数字；Siegel 2016 和 Asness 2003 的论点；Merrill 时钟"40% 正确率"的方法；台湾景气灯号的逐项计分表；CNN 恐惧贪婪的官方方法页。
- NY Fed 收益率曲线模型的参数和 2023 年峰值概率没有拿到一手页面（交互页抓不到），只引用了圣路易斯联储 65% 的同类读数。
- OECD 是否在 2023 年改过 CLI 方法，没有找到确证。
- [local] 的警报表用最终版数据（Sahm 除外），会高估实时表现。命中判定窗口（−12 到 +24 个月）、段合并间隔（3 个月）和阈值都是我选的，只跑了一组，没有做敏感性分析。NBER 衰退只有 4–8 次，误报率的置信区间很宽。
- SSGA MRI 的阈值、Fidelity 的阶段判定规则、MacroMicro 的权重都是专有的，无法评估。
- 截至 2026-12，USREC 仍为 0（NBER 没有宣布 2024 年以后的衰退）。如果日后追认 2025–26 年有衰退，"2025-03 起倒挂""2025-04 起 CLI / STLFSI / KCFSI"这几段的判定会改变。

## 文件

- 本文：`docs/macro-position/survey_existing.md`
- 探索脚本（scratchpad，不进仓库）：`/private/tmp/claude-501/s/326582989626/scratchpad/macropos/scripts/survey_alert_track.py`（警报规则分段记录）、`/private/tmp/claude-501/s/326582989626/scratchpad/macropos/scripts/survey_fci_redundancy.py`（压力指数冗余度）
- 新下载的 FRED 序列：`/private/tmp/claude-501/s/326582989626/scratchpad/macropos/dl/fred/` 下的 ANFCI、KCFSI、USREC、T10Y3M、CFNAIMA3、RECPROUSM156N、USALOLITOAASTSAM、USSLIND、VIXCLS
