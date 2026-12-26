# China / HK perspective on macro-liquidity timing: broker frameworks, US→China/HK transmission, domestic liquidity, data sources

Research date: 2026-12-01. Method: web search (Chinese and English) plus page fetches. Many broker PDFs on pdf.dfcfw.com could not be text-extracted in this environment (no poppler or pypdf), so several broker findings come from report summaries or search snippets, not full text. Search snippets sometimes did not say which of several URLs held a given claim; where that happened it is flagged "(attribution among listed URLs uncertain)". Evidence dates and sample periods are given inline. "IS" = in-sample, "OOS" = out-of-sample.

---

## 1. Chinese broker frameworks for macro-factor timing (indicators, construction, reported performance)

### Takeaway
The current mainstream framework in Chinese broker research is a transparent **多维度打分法 (multi-dimension ±1 scoring)**. Fundamentals (growth, money, credit), funding/leverage, the international block (中美利差 China–US rate spread, 汇率 FX), valuation (ERP 股债性价比) and technicals are each turned into ±1 signals using simple rules ("vs last month / vs 3-month mean / vs historical percentile") and added up with fixed weights. A recent example is Soochow (东吴) 2026-10, which gives the international block a 20% weight. In one historical study of the 美林时钟 (Merrill Lynch investment clock), the asset class favored by the clock performed best in about 40% of the phases in China and 88% in the US. The samples cover different periods. Published performance numbers are almost all in-sample. Where a report shows an IS/OOS split, the OOS Sharpe drops sharply.

### Cited Findings
**Soochow 东吴证券 宏观深度报告 (2026-10-20): "基于宏观微观的权益月度择时模型" (monthly equity timing from macro and micro factors)**
- Compared four model families (因子打分 factor scoring, 因子回归 factor regression, 事件冲击 event shocks, 美林时钟 Merrill clock). It chose factor scoring because the logic is transparent and it depends less on the sample. — [东方财富 report summary](https://data.eastmoney.com/report/info/AP202610211830734990.html); [PDF](https://pdf.dfcfw.com/pdf/H3_AP202610201830715769_1.pdf)
- 12 indicators in 5 dimensions, each giving +1/−1. Weights: **基本面 fundamentals (经济 growth, 货币 money, 信用 credit) 30%; 资金面 funding (杠杆 leverage, 期货 futures, 期权 options) 30%; 国际面 international (利差 spread, 汇率 FX) 20%; 估值面 valuation (ERP) 10%; 技术面 technicals 10%**. Composite score runs from −10 to +10. — [东方财富 summary](https://data.eastmoney.com/report/info/AP202610211830734990.html)
- Indicator admission rules: a clear economic rationale, a **training-set win rate >50%**, and excess return as high as possible. Signals only compare the current value with the prior month, the trailing 3-month mean, or a historical percentile. Parameters are deliberately **not tuned per indicator**, to limit overfitting. — [东方财富 summary](https://data.eastmoney.com/report/info/AP202610211830734990.html)
- Not visible in the summary: the names of the 12 indicators, the target index, the train/test split, and the backtest statistics. The 34-page PDF was downloaded but could not be text-extracted. — [东方财富 summary](https://data.eastmoney.com/report/info/AP202610211830734990.html)

**Other construction templates seen in broker work**
- A pure-bond timing report built a hierarchical factor library over 5 economic dimensions (增长 growth, 通胀 inflation, 生产 production, 融资 financing, 政策 policy). It kept 27 indicators and combined them in four layers, "因子→经济子类→经济维度→宏观总信号" (factor → sub-class → dimension → total signal), so that sub-classes with many indicators do not dominate. The final signal is a vote across dimensions. — [格隆汇](https://m.gelonghui.com/p/6734965); [格隆汇](https://m.gelonghui.com/p/6215382) (attribution among listed URLs uncertain)
- A stock-index multi-factor timing report showed a voting composite with **34.38% annualized return and Sharpe 1.57** (IS backtest table). In the same material a single factor had a daily win rate of 50.38% (IS) vs 50.1% (OOS), and its Sharpe fell from 0.5 IS to 0.3 OOS. — [格隆汇](https://m.gelonghui.com/p/6734965); [腾讯云](https://cloud.tencent.com/developer/article/1429693) (attribution among listed URLs uncertain)
- An unidentified broker report (2018–2020 era) built a macro-factor system with five factors: 增长 growth, 生活端通胀 consumer-side inflation, 生产端通胀 producer-side inflation, 利率 rates and 汇率 FX. It "asset-ized" them (built tradable factor-mimicking portfolios) so they could be tracked at high frequency, using a pipeline of core-factor selection → orthogonalization → exposure estimation → portfolio optimization. It reports that this works better for broad asset classes than at industry level. The issuer could not be confirmed (possibly Huatai). — [dfcfw PDF 2020-08](https://pdf.dfcfw.com/pdf/H3_AP202008041396320600_1.pdf); [dfcfw PDF 2018-08](https://pdf.dfcfw.com/pdf/H3_AP201808171180014134_1.pdf)
- Huatai 金工 (林晓明 team) factor-tracking notes (2020) say style-factor performance is closely tied to the macro environment and market direction. A 2020-11 note links firm operating states to macro states. Neither is the "周期三因子" (three-cycle factor) report itself. — [新浪 2020-07](https://finance.sina.cn/2020-07-12/detail-iivhvpwx4955799.d.html); [新浪 2020-11](https://finance.sina.cn/2020-11-17/detail-iiznezxs2262895.d.html)

**美林时钟 (Merrill clock) localization and why it fails**
- China's cycles mostly **jump or run counter-clockwise** in this study. The authors counted how often the asset class favored for each historical phase led actual performance. They reported **about 40% in China** (33 phases, December 2002 to September 2020) and **88% in the US** (34 phases, January 1970 to September 2020). These percentages tell us nothing about how accurately the phase could be identified in real time. The authors cite the PBoC's multiple policy objectives as one possible reason for the difference. — [新浪财经 2021-02-02](https://finance.sina.cn/2021-02-02/detail-ikftssap2321026.d.html)
- Huatai also attributes the clock's poor fit for China to the PBoC's multi-target framework. — [华尔街见闻](https://wallstreetcn.com/articles/3538291); [界面](https://m.jiemian.com/article/1386215.html) (attribution among listed URLs uncertain)
- Guosen 国信: after 2013, domestic and global inflation and output volatility fell and phase ordering became disorderly with faster rotation. Describing the yield curve by **level + term spread** relates more closely to asset performance and is a better China variant. — [华尔街见闻 投资时钟手册](https://wallstreetcn.com/articles/3452069); [华尔街见闻](https://wallstreetcn.com/articles/3633773) (attribution among listed URLs uncertain)
- Essence 安信 fixed income: two failure modes. (a) The mapping from growth/inflation to asset returns is unstable. (b) Fundamental forecasts are inaccurate. — [华尔街见闻](https://wallstreetcn.com/articles/3538291) (attribution uncertain)
- No Guotai Junan 国泰君安 report on Merrill clock localization was found. China-specific variants often replace "inflation" with **credit (信用)**, i.e. a 货币-信用 (money–credit) clock. — [华尔街见闻 "中国版投资时钟"](https://wallstreetcn.com/articles/3452069)

**DXY / FX block (China Merchants 招商策略)**
- During large DXY rallies, the probability that 全A (all A-shares) falls is high. Across four big USD up-legs, northbound flows stayed net positive overall but became much more volatile in the later stages. In all five large DXY up-legs since 2010, the RMB depreciated against the USD in the late stage. — [格隆汇 (招商策略)](https://m.gelonghui.com/p/550354)
- When the USD strengthened while RMB and HKD stayed stable, **northbound money custodied at foreign brokers (more FX-sensitive, typically hedge-fund style) was the main net buyer**, while money custodied at foreign banks (long-only) trimmed slightly. — [格隆汇 (招商策略)](https://m.gelonghui.com/p/550354)

**ERP 股债性价比 (equity–bond relative value)**
- Two common constructions: a trading version, 1/全A PE-TTM vs the 10Y CGB yield, and an allocation version, 沪深300 dividend yield / 10Y CGB yield. — [第一财经](https://www.yicai.com/news/101161343.html)
- On 2023-12-20, the 10Y CGB yield minus the HS300 dividend yield was −0.7%, close to 2σ below its 3-year mean. — [dfcfw PDF 2024-01](https://pdf.dfcfw.com/pdf/H3_AP202401081616758703_1.pdf)
- Tianfeng 天风: the HS300 and SSE50 equity–bond yield gaps hit about +2σ extremes in mid-2015 and early 2018. Bond bull markets and equity bear markets followed. — [网易 / 天风 summary](https://m.163.com/dy/article/HIC98VQE0519DS0K.html)
- Quant-style studies find ERP works at extremes but needs macro and policy context near the middle of its range. It is better for medium- to long-horizon positioning than for timing turns. A valuation signal alone does not beat buy-and-hold HS300/CSI500 without signal selection and combination. — [第一财经](https://www.yicai.com/news/101161343.html); [ASU dissertation](https://keep.lib.asu.edu/system/files/c7/Mei_asu_0010E_21586.pdf) (attribution among listed URLs uncertain)

### Inferences
- The Soochow design (±1 per indicator, fixed weights, rules referenced only to last month / 3-month mean / percentile, no per-indicator tuning) is close to a direct template for FinQc's `id@version` rule objects. It fits the repo's DSR/PBO discipline because the degrees of freedom are few and can be enumerated.
- The 20% international weight in a 2026 A-share model is a useful prior. Domestic brokers treat US/FX variables as a **secondary** block for A-shares, below fundamentals and funding (each 30%).
- Because published broker performance is almost all IS, any broker indicator FinQc adopts should be treated as a hypothesis for preregistration, not as validated evidence.
- Replacing "inflation" with credit (money–credit quadrants) and describing rates by level + slope are the two localizations with the clearest rationale.

### Gaps
- **华泰 "周期三因子" (three-cycle factor)**: no primary source found in this session. From prior knowledge (unverified here), Huatai 林晓明's 2016–2017 cycle series extracted roughly 42-month (Kitchin), ~100-month (Juglar) and ~200-month cycles from asset prices with spectral analysis / Gaussian filtering and built a "周期三因子" pricing and allocation model. Verify at research.htsc.com.cn or the 华泰金工 公众号 before citing.
- No primary material found for **中金 全球流动性 / 中金量化宏观择时 (CICC global liquidity / CICC quant macro timing), 兴业金工 宏观择时 (Industrial Securities), 招商金工 (as opposed to 招商策略), 海通 流动性指标体系 (Haitong liquidity indicator system), 广发 宏观择时 (GF), 天风/申万 经济-流动性-情绪 (Tianfeng/Shenwan economy–liquidity–sentiment), or 长江 库存周期 (Changjiang inventory cycle)**. These reports are behind broker portals and WeChat. Their indicator lists and backtests should not be assumed.
- The names of Soochow's 12 indicators and its backtest numbers: the PDF is saved at `/Users/linyanzuo/.claude/projects/-Volumes-RC20-FinQc/1231ce66-02a7-4946-a97c-28280406e19e/tool-results/webfetch-1796096150123-rlgjtq.pdf` and could be extracted after `brew install poppler`.
- No genuinely OOS (post-publication) track record for any broker macro-timing model was found.

---

## 2. US → Hong Kong transmission (HIBOR/peg, UST yields and HK valuations, southbound, USD/CNH)

### Takeaway
HIBOR is mechanically tied to USD rates through the Linked Exchange Rate System (LERS, the HKD peg) via the Aggregate Balance (银行体系总结余). It can deviate from USD rates for months when HKD liquidity is abundant or tight. HK equity valuations (especially Hang Seng Tech) are the China/HK asset most sensitive to US rates: CICC weights the HK risk-free rate 70% UST / 30% CGB. Since 2024–2025, however, **southbound (南向) flows have become a large and growing share of turnover (UBS: 23% in 2025 YTD vs 9% in 2020)**. That makes the equity risk premium, mainland flows and earnings revisions at least as important as UST moves, and there are documented episodes where HK rallied while UST yields rose.

### Cited Findings
- HKMA: HIBORs generally track their USD counterparts but are also affected by local HKD supply and demand. — [HKMA Annual Report 2024, Monetary Stability](https://www.hkma.gov.hk/media/eng/publication-and-research/annual-report/2024/14_Monetary_Stability.pdf); [AR 2025](https://www.hkma.gov.hk/media/eng/publication-and-research/annual-report/2025/14_Monetary_Stability.pdf)
- Mechanism: Convertibility Undertakings at 7.75 (strong side) and 7.85 (weak side). A strong-side trigger expands the Aggregate Balance and pushes HIBOR down; a weak-side trigger contracts it and pushes HIBOR up. — [HKMA AR 2023](https://www.hkma.gov.hk/media/eng/publication-and-research/annual-report/2023/14_Monetary_Stability.pdf); [HKMA AR 2022](https://www.hkma.gov.hk/media/eng/publication-and-research/annual-report/2022/14_Monetary_Stability.pdf)
- HKMA Occasional Paper (2011): HIBORs track LIBORs closely in the long term, but short-term deviations can persist, partly reflecting domestic liquidity. — [HKMA OP 11/02](https://www.hkma.gov.hk/media/eng/publication-and-research/research/occasional-papers/HKMAOP11_02.pdf)
- In 2024 the Aggregate Balance was little changed at about HK$44.7bn because the CUs were not triggered. In the Sept-2025 half-yearly report, after a weak-side CU trigger, HIBORs rose as the Aggregate Balance fell. — [HKMA AR 2024](https://www.hkma.gov.hk/media/eng/publication-and-research/annual-report/2024/14_Monetary_Stability.pdf); [HKMA QB 2025-09 Ch.4](https://www.hkma.gov.hk/media/eng/publication-and-research/quarterly-bulletin/qb202509/Chapter4.pdf)
- AMRO (2026 selected issue, "Inside the LERS: why HKD stability can coexist with wide rate differentials"): interest-rate arbitrage is a key channel through which FX pressure is transmitted under the LERS. — [AMRO](https://amro-asia.org/wp-content/uploads/2026/08/Selected-Issue-1_Inside-the-LERS-Why-HKD-Stability-Can-Coexist-with-Wide-Rate-Differentials_final.pdf)
- CICC 中金 HK valuation framework: the HK risk-free rate is **UST:CGB = 7:3**, so UST moves dominate. Record UST yields usually mean tighter USD liquidity and compressed HK valuations. Mainland money is about 25–30% of HK turnover. — [华尔街见闻 (CICC)](https://wallstreetcn.com/articles/3776337); [华尔街见闻](https://wallstreetcn.com/articles/3737539) (attribution among listed URLs uncertain)
- CICC (2025-03): short-term changes in the risk-free rate are limited, so focus on the **risk premium**. Short-term ERP depends on the nature of incoming money (e.g. rising southbound turnover), long-term ERP on earnings. The 2025 rally was mainly valuation (ERP compression), not earnings. — [财联社](https://www.cls.cn/detail/1966285); [新浪 2026-11](https://finance.sina.cn/2026-11-06/detail-inixtxky8352573.d.html)
- CICC (mid-2026): southbound inflows cooled clearly, and higher UST yields, a stronger USD and Fed-tightening worries added pressure, leaving liquidity in "紧平衡" (tight balance). — [华尔街见闻](https://wallstreetcn.com/articles/3776337); [华盛通 2026-07](https://www.hstong.com/news/detail/26070608350905269)
- Hang Seng Tech sensitivity: one investor-community post claims HSTECH has about **1.8×** the HSI's sensitivity to the USD risk-free rate and a **correlation of −0.67 with the 10Y UST yield over 2018 to 2026-03**. This is a single unverified source. — [东方财富财富号 2026-04-30](https://caifuhao.eastmoney.com/news/20260430091115399596020)
- Counter-example (2026-07): HSTECH rose while UST yields rose. Analysts attributed this to cross-market rebalancing by global funds rather than outright exits. — [证券之星 / 东方财富](https://finance.eastmoney.com/a/202606293786616942.html); [36kr](https://www.36kr.com/p/3707994542224128) (attribution among listed URLs uncertain)
- HK index performance is highly correlated with EPS consensus revisions (财联社). — [财联社](https://www.cls.cn/detail/2285682)
- A broker view (2026-11): falling UST yields plus returning funds could drive a new round of HK internet repair. HSTECH NTM PE was 17.6×, the 16.2% percentile of its 5-year range. — [新浪 2026-11-06](https://finance.sina.cn/2026-11-06/detail-inixtxky8352573.d.html)
- UBS: southbound Stock Connect was **23% of turnover in HK-listed Chinese companies in 2025 YTD, vs 18% in 2024 and 9% in 2020**. — [UBS](https://www.ubs.com/global/en/wealthmanagement/insights/marketnews/article.2487688.html)
- Federated Hermes: the 2025 HK rally was driven by mainland capital, with foreign institutional flows light and hedge funds leading activity. — [Hermes](https://www.hermes-investment.com/is/en/professional/?p=10893)
- Episode: the HSI fell 2.6% on an Oct 1 when the US 10Y yield hit a multi-decade high and mainland markets were closed for National Day, so there was no southbound support. The year is not stated in the snippet; likely 2023. — [Finimize](https://finimize.com/content/hong-kong-stocks-stumbled-as-yields-hit-fresh-highs)
- In late 2025, net Stock Connect inflows fell from about HK$7bn/day to under HK$1bn/day and sometimes turned negative. This was cited, together with higher UST yields, for HK underperformance. — [search snippet, Dec 2025 note via SCMP / theasset](https://www.scmp.com/business/china-business/article/3366736/hong-kong-stocks-face-double-threat-us-inflation-and-yen-carry-trade-risks) (attribution uncertain)

### Inferences
- For an HK regime label, a useful decomposition is HK discount rate ≈ 0.7·UST10Y + 0.3·CGB10Y (CICC weights) plus HK ERP, with **HIBOR − USD SOFR/LIBOR spread** and **Aggregate Balance** as the local liquidity state. When the Aggregate Balance is high and stable, HIBOR can sit well below USD rates (a carry trade). Weak-side CU triggers mark HKD liquidity draining.
- Southbound net buying (still published daily; see §5) is now a first-order HK factor. It is driven by mainland policy and liquidity, so HK is a **hybrid** market: the discount rate is US-driven, while marginal flow and risk premium are increasingly mainland-driven.
- HSTECH should get a larger US-rate beta than the HSI in any factor model. The −0.67 / 1.8× figures are unverified and should be re-estimated on FinQc data, e.g. weekly ΔlogPrice of HSTECH vs Δ US 10Y real yield, 2018–2026, with a rolling window to show instability.

### Gaps
- No peer-reviewed or HKMA study was found that directly regresses Hang Seng / HSTECH returns or valuations on US real yields. The only numbers are from broker commentary and an investor post.
- CICC's actual sensitivity (e.g. "UST −10bp → HK valuation +x%") was not found.
- CNH effects on HK equities (e.g. a CNH depreciation beta) were not specifically documented in these results.

---

## 3. US → A-share transmission (中美利差, RMB constraint on PBoC, northbound sensitivity, vs domestic policy)

### Takeaway
Academic work finds US monetary tightening spills over to China mainly through the **financial channel**: a proxy-VAR estimate puts the effect at about −1% on China output and +0.2% on inflation. For A-shares, though, the US channel looks **secondary and weakening**. Treasury yields' influence on Chinese stocks has been described as declining (2024). The China–US spread lost almost all of its explanatory power for USD/CNY in 2025–2026 (88% → 1%, per one article). A-shares partly "decoupled" from the RMB around Dec 2024. The large 2024–2025 A-share moves were driven by domestic policy: the Sept 24 2024 PBoC package, and Central Huijin's April 2025 role as a 类平准基金 (quasi-stabilization fund) backed by PBoC relending. Northbound net-flow data, the classic US/FX → A-share transmission gauge, **stopped being published daily on 2024-08-19**.

### Cited Findings
**Academic evidence**
- Zhang, Şensoy, Cheng and Zhao (2022, *Research in International Business and Finance* 61): proxy VAR with high-frequency identification. A US tightening raises China inflation by about 0.2% and lowers output by about 1%. The effect is immediate and significant through the trade, exchange-rate and financial channels, and the financial channel is the key one. — [RePEc](https://ideas.repec.org/a/eee/riibaf/v61y2022ics0275531922000587.html); [Bilkent repository](https://repository.bilkent.edu.tr/items/09d759de-9205-4b81-936d-c2d52f330c84)
- Bank of England / LSE CFM DP 2020-04: US monetary shocks propagate mainly through financial markets, Chinese shocks mainly through trade, commodities and value chains. — [LSE CFM DP2020-04](https://www.lse.ac.uk/CFM/assets/pdf/CFM-Discussion-Papers-2020/CFMDP2020-04-Paper.pdf)
- Rey and co-authors: US shocks propagate predominantly through financial conditions, risk indices, asset prices, private liquidity and capital flows (the global financial cycle). — [Dallas Fed conference slides](https://www.dallasfed.org/-/media/Documents/research/events/2021/21houston-rey1.pdf)
- IMF (Laeven and Tong): global stock prices rise after unexpected US loosening and fall after unexpected tightening. This is a global sample, not China-specific. — [IMF WP](https://www.imf.org/en/publications/wp/issues/2016/12/31/u-s-24435)
- ECB WP 2861 (Lodge, Manu and Van Robays): shocks from the US or global risk can have up to about 3× the impact of shocks originating in China. — [ECB WP 2861](https://ECB.eu/pub/pdf/scpwps/ecb.wp2861~8377c4b063.en.pdf)
- NBER conference paper: the international transmission of **Chinese** monetary policy via portfolio equity fund flows is statistically significant but economically small (mutual-fund data). — [NBER conf paper](https://conference.nber.org/conf_papers/f212169/f212169.pdf); related [NBER w34291](https://www.nber.org/system/files/working_papers/w34291/w34291.pdf)
- BIS WP 579 (Shu, He, Dong and Wang, 2016): China's stock and FX markets have significant spillovers to Asia-Pacific. China is a transmitter, not only a receiver. — [BIS WP 579](https://www.bis.org/publ/work579.pdf)

**Market evidence on spread / FX / northbound**
- Caixin Global (2024-05-30), "US Treasury yields' declining influence on Chinese stocks": falling UST yields did not translate into better liquidity for Chinese stocks. Full text could not be fetched. — [Caixin Global](https://www.caixinglobal.com/2024-05-30/analysis-us-treasury-yields-declining-influence-on-chinese-stocks-102201596.html)
- 界面: from 2018, A-shares and the RMB were highly positively correlated, but around Dec 2024 a "脱敏" (desensitization) appeared, attributed to the policy pivot and new retail investors. — [界面](https://www.jiemian.com/article/12072926.html)
- Wallstreetcn (弋文涛, about 2026-09-01): the China–US 10Y spread is about −300bp (CGB 10Y ≈1.69% vs UST >4.71%), described as a 22-year extreme. Even so, USD/CNY appreciated from about 7.35 (Apr 2025) to about 6.72 (>8%). The **single-factor explanatory power of the spread for the RMB fell from about 88% (2022–2024) to about 1% (2025 onward)**. The RMB–DXY rolling correlation fell from 0.80 (Nov 2025) to −0.48 (Aug 2026), and the trade surplus's rolling explanatory power rose to about 0.50. Thesis: "利差仅约束升值斜率" (the spread only constrains the pace of appreciation). This is one author's analysis, not a peer-reviewed estimate. — [华尔街见闻](https://wallstreetcn.com/articles/3780725)
- China Merchants 招商策略: DXY up-legs raise the probability of A-share declines, and northbound flows become more volatile in the late stages (see §1). — [格隆汇](https://m.gelonghui.com/p/550354)

**Domestic policy dominance (2024–2025 episodes)**
- 2024-09-24 PBoC package: (1) **证券、基金、保险公司互换便利 (SFISF, swap facility for securities firms, funds and insurers)**, which pledges bonds, equity ETFs and HS300 constituents for CGBs/bills, with proceeds usable only for equity investment and no base-money expansion; the first tranche was ¥500bn. (2) **股票回购增持再贷款 (relending for buybacks and stake increases)**. (3) A 50bp RRR cut (≈¥1tn of long-term liquidity). (4) An average 50bp cut in existing mortgage rates. The two equity tools totaled ¥800bn initially. On the day, the Shanghai Composite rose 4.15% and ChiNext 5.54%. — [新华网 2024-09-24](https://www.xinhuanet.com/20240924/ce1b8195363f4db196a4268e9b13686a/c.html); [第一财经](https://www.yicai.com/news/102284214.html)
- 2025-04-07 (the "黑色星期一" (Black Monday) after the US tariff shock): Central Huijin 中央汇金 announced it had again increased ETF holdings and would continue. The PBoC said it would firmly support Huijin's index-fund purchases and provide **ample relending when necessary**. Huijin was described as the "国家队" (national team) playing a **类平准基金** role. — [新华网 2025-04-08](https://www.news.cn/fortune/20250408/669ad0d5ff66446797ccddb7d42f2707/c.html); [上海证券报](https://paper.cnstock.com/html/2025-04/08/content_2046082.htm)
- Scale: per 2025 Q2 fund reports, Huijin and its vehicles bought at least 8 broad-based ETFs (HS300, SSE50, CSI500, CSI1000), with an estimated total of about **¥210bn** (财联社). 上海证券报 puts purchases of four HS300 ETFs plus the ChinaAMC SSE50 ETF at about **¥150bn**. The two estimates use different scopes. — [财联社](https://www.cls.cn/detail/2090695); [上海证券报](https://paper.cnstock.com/html/2025-04/14/content_2048511.htm)
- Northbound disclosure: real-time intraday Stock Connect flow data stopped in May 2024. **From 2024-08-19, daily northbound net-buy data was discontinued**. The exchanges now publish daily total turnover, ETF turnover and the top-10 active names, with **quarterly** aggregate holdings per stock (released on the 5th trading day of each quarter; the first was Q3 2024, published 2024-10-15). — [新京报](https://m.bjnews.com.cn/detail/1724066324129030.html); [Caixin Global 2024-07-30](https://www.caixinglobal.com/2024-07-30/china-to-stop-releasing-daily-global-stock-flows-in-mid-august-102221407.html); [财联社](https://www.cls.cn/detail/1767672)

### Inferences
- For A-shares, the US block should act mainly as a **constraint or regime variable**, not a return driver. Through 2024 the main mechanism was "wide negative spread → RMB depreciation pressure → limits on PBoC easing → foreign outflows". The 2025–2026 evidence (RMB appreciating despite a −300bp spread; spread R² ≈1%) suggests this constraint has loosened. A rolling-window estimate should be used, not a static beta.
- Domestic policy shocks (Sept 2024, Apr 2025) produce the largest A-share regime breaks. A **policy-event dummy / "national team backstop" regime label** (e.g. active since 2025-04-07) is probably more important than any US variable for drawdown risk. These events are not forecastable from US liquidity data.
- Northbound net flow cannot be a continuous daily factor after 2024-08-16. Proxies are daily northbound turnover, quarterly holdings changes, and HK-listed China ETF flows. The pre-2024-08 history is usable for research but creates a structural break.
- Because A-share and HK reactions to US rates differ, the "global liquidity core = US equities + UST yields + Fed funds" hypothesis likely explains HK (via the peg and the 70% UST discount-rate weight) much better than A-shares.

### Gaps
- No rigorous estimate was found of the share of A-share index variance explained by US factors vs domestic credit and policy, e.g. a variance decomposition over 2015–2026. This would need to be estimated in-house.
- No peer-reviewed study with northbound flows as the dependent variable and the China–US spread / DXY as regressors was found (CNKI was not reachable).
- The Caixin 2024-05 article's specific numbers could not be retrieved (fetch failed).

---

## 4. Domestic Chinese liquidity indicators and their evidence (社融/信贷脉冲, M1, PBoC ops, DR007, CGB 10Y, ERP)

### Takeaway
The standard domestic liquidity block consists of **credit impulse (信贷/社融脉冲)**, **M1 (and M1−M2 剪刀差, the M1–M2 gap)**, **PBoC operations and rates (OMO/MLF/RRR, DR007)**, **10Y CGB** and **ERP**. Two structural caveats matter for 2024–2026. First, **M1 was redefined from January 2025 data** (it now adds household demand deposits and non-bank payment-institution reserves; revised series back to Jan 2024). That breaks the historical M1 and M1−M2 series and makes M1 less volatile. Second, brokers report that the credit cycle's lead over the economy and equities has weakened.

### Cited Findings
- **M1 口径调整 (M1 redefinition)**: PBoC announced on 2024-12-02 that, starting with January 2025 data, M1 = M0 + 单位活期存款 (corporate demand deposits) + **个人活期存款 (household demand deposits)** + **非银行支付机构客户备付金 (client reserves at non-bank payment institutions)**. Revised M1 balances and growth from January 2024 were to be published with the February release. — [界面 2024-12-02](https://www.jiemian.com/article/12064207.html); [第一财经](https://www.yicai.com/news/102382860.html); [澎湃](https://m.thepaper.cn/newsDetail_forward_29521294)
- Huatai's estimate: under the new definition, end-Oct-2024 M1 rises to ¥105.1tn and YoY growth goes from **−6.1% to −2.3%**. Because household demand deposits are stable, M1 YoY volatility falls and the Spring-Festival distortion largely disappears. — [界面](https://www.jiemian.com/article/12064207.html)
- **Credit impulse definition** (Bloomberg-style): rolling 12-month sum of 社融 (total social financing) increments ÷ rolling 4-quarter nominal GDP. — [dfcfw PDF 2022-08](https://pdf.dfcfw.com/pdf/H3_AP202208191577367964_1.pdf); [dfcfw PDF 2022-08](https://pdf.dfcfw.com/pdf/H3_AP202208151577216857_1.pdf) (attribution among listed URLs uncertain)
- Brokers traditionally treat credit and financing as leading the economy. One report argues that as demand and expectations change, **the credit cycle's lead over the economic cycle weakens**. — [dfcfw PDF 2023-08](https://pdf.dfcfw.com/pdf/H3_AP202308081593483599_1.pdf); [dfcfw PDF 2024-07](https://pdf.dfcfw.com/pdf/H3_AP202407051637586986_1.pdf) (attribution uncertain)
- After 社融 fell short of expectations in April 2024, commentators argued that financial aggregates' signal for equities is changing and that annual 社融 matters less. — [第一财经](https://www.yicai.com/news/102107664.html)
- One 2023 report: broad credit impulse and 社融 impulse may diverge, with 社融 impulse more reliably rising, and a 社融 impulse upturn is usually followed by improving business conditions (景气). — [dfcfw PDF 2023-11](https://pdf.dfcfw.com/pdf/H3_AP202311141610699515_1.pdf); [dfcfw PDF 2023-02](https://pdf.dfcfw.com/pdf/H3_AP202302131583073460_1.pdf) (attribution uncertain)
- PBoC operations in the Sept-2024 package (50bp RRR cut ≈ ¥1tn, equity-specific facilities): see §3. — [新华网](https://www.xinhuanet.com/20240924/ce1b8195363f4db196a4268e9b13686a/c.html)
- ERP evidence (construction, 2σ extremes in 2015/2018, works at extremes only): see §1. — [第一财经](https://www.yicai.com/news/101161343.html); [dfcfw 2024-01](https://pdf.dfcfw.com/pdf/H3_AP202401081616758703_1.pdf)
- The Soochow 2026 model puts 经济 (growth), 货币 (money) and 信用 (credit) together in a 30% fundamentals block and 杠杆 (leverage, likely 两融 margin balance) in a 30% funding block. Domestic liquidity and leverage together outweigh the international block (20%). — [东方财富 summary](https://data.eastmoney.com/report/info/AP202610211830734990.html)
- **Release timing of 社融 / money data (2025)**: around mid-month with a variable date, e.g. Q1 data on 04-13, April data on 05-14, Jan–May data on 06-13, July data on 08-13, Q1–Q3 data on 10-15, Jan–Oct data on 11-13, full-year 2025 data on 2026-01-15. From 2025-10-15 the PBoC merged its three press releases into one, with data content unchanged. — [新浪 2025-10-15](https://finance.sina.cn/2025-10-15/detail-inftymnk1949938.d.html); [界面](https://m.jiemian.com/article/12902624.html); [第一财经](https://www.yicai.com/news/102864523.html); [财联社](https://www.cls.cn/detail/2002274) (dates compiled from release-day reports, not an official calendar)

### Inferences
- For point-in-time (`pit.py`) handling: 社融, M1/M2 and new loans for month t should be treated as **available on about the 15th of month t+1 at the earliest**. The safest rule is "available from the trading day after the actual release date", using a stored release calendar. A fixed lag of about 20 calendar days would also be conservative. Vintages matter: the M1 series was retroactively revised back to Jan 2024, so a pre-2025 snapshot and a post-2025 snapshot of "M1 YoY for 2024-10" differ (−6.1% vs about −2.3%).
- M1 and M1−M2 should be stored as two separate series ids (old definition through 2024-12, new definition from 2024-01 onward) rather than spliced silently. Any M1 rule needs a version bump at the 2025 break.
- Given brokers' claims that the credit lead is weakening, credit impulse is better used as a slow regime label (expanding / contracting credit) than as a monthly timing trigger.
- DR007 / R007 vs the 7-day OMO rate (the policy corridor) and the 10Y CGB level + slope fit the localized "level + term spread" clock variant (§1).

### Gaps
- No quantitative broker or academic estimate was found for **how many months credit impulse leads A-share earnings or index returns** (e.g. lead length, correlation, sample), nor for M1's lead over index returns. Both should be estimated in-house.
- No evidence was found in this session on the predictive value of DR007, MLF/OMO rate changes or RRR-cut announcements for A-share returns (event-study style).
- MLF operations were reportedly reformed in 2024–2025 (the 7-day reverse repo became the main policy rate). This was not verified here.

---

## 5. Free data sources for these indicators (Tushare, AKShare, official sites; history and publication lags)

### Takeaway
Tushare Pro covers most China macro series (社融 via `sf_month` at 2000 points, plus money supply, GDP, CPI, PPI, PMI, Shibor/LPR/Hibor/Libor, private lending rates) and US Treasury curves (nominal and real). AKShare (free, scraping 东方财富/新浪/同花顺/商务部/财新) covers 社融 increments, money supply, new credit, PMI, CPI, PPI, GDP, FX reserves and RRR, mostly from 2006–2008 onward. Two data-integrity facts are critical: **northbound daily net flows end 2024-08-16**, and **M1 has a definition break in Jan 2025 (revised back to Jan 2024)**. The Caixin PMI was renamed **标普中国 PMI (S&P Global China PMI) from July 2025**.

### Cited Findings
**Tushare Pro**
- `sf_month` (月度社融数据, monthly total social financing): requires **2000 积分 (points)**; up to 2000 rows per call. Params `m`, `start_m`, `end_m` (YYYYMM). Fields: `month`, `inc_month` (monthly increment, ¥100m), `inc_cumval` (cumulative increment, ¥100m), `stk_endval` (period-end stock, ¥tn). History start not stated (example uses 201901). — [Tushare doc_id=310](https://tushare.pro/document/2?doc_id=310)
- Tushare's macro navigation (Chinese titles): 中国经济数据发布日程 (China economic release calendar); 利率 (rates): Shibor利率, Shibor报价数据 (Shibor quotes), LPR贷款基础利率, Libor利率, Hibor利率, 温州民间借贷利率 (Wenzhou private lending rate), 广州民间借贷利率 (Guangzhou private lending rate); GDP; CPI; PPI; 货币供应量 (money supply) and 货币供应量（月）(monthly); 社会融资 (social financing) and 社融增量（月度）(monthly increment); PMI. International: 美国国债收益率曲线利率 (US Treasury yield curve), **国债实际收益率曲线利率 (US real yield curve)**, 短期国债利率 (bill rates), 国债长期利率 (long-term rates) and 长期利率平均值 (long-term average); US PMI, BLS, retail sales, housing starts, permits, JOLTS, core PCE, PPI. — [Tushare doc nav](https://tushare.pro/document/2?doc_id=310)
- A third-party MCP wrapper lists Tushare macro API names: `shibor`, `lpr`, `gdp`, `cpi`, `ppi`, `cn_m`, `cn_pmi`, `cn_sf`, `shibor_quote`, `libor`, `hibor`. It treats `shibor` as daily and `cn_m` as monthly, and gives `cn_sf` fields `month, inc_month, inc_cumval, stk_endval`. Third-party, not official. — [FinanceMCP macro_econ tool](https://glama.ai/mcp/servers/@Xxx00xxX33/FinanceMCP/tools/macro_econ)

**AKShare** (function names verified in `docs/data/macro/macro_china.md` on GitHub main, 2026-12)
| Series | Function | Upstream source | History start (per doc) |
|---|---|---|---|
| 社会融资规模增量 (TSF increment) | `macro_china_social_financing` | 商务部 data.mofcom.gov.cn/gnmy/shrzgm.shtml | 201501 |
| 货币供应量 M0/M1/M2 (money supply) | `macro_china_money_supply_em` | 东方财富 hbgyl | 200801 |
| 货币供应量 (money supply, Sina) | `macro_china_money_supply_sina` | 新浪 | n/s |
| 新增信贷 (new credit) | `macro_china_new_financial_credit` | 东方财富 xzxd | 200801 |
| 新增人民币贷款 (new RMB loans) | `macro_china_rmb_loan_ths` | 同花顺 | n/s |
| PMI (official) | `macro_china_pmi` | 东方财富 | 200801 |
| CPI | `macro_china_cpi` | 东方财富 | 200801 |
| PPI | `macro_china_ppi` | 东方财富 | 200601 |
| GDP | `macro_china_gdp` | 东方财富 | 200601 |
| 外汇和黄金储备 (FX and gold reserves) | `macro_china_fx_gold_em` / `macro_china_fx_gold_sina` | 东方财富 / 新浪 | 200801 / n/s |
| 存款准备金率 (RRR) | `macro_china_reserve_requirement_ratio` | 东方财富 ckzbj | n/s |
| 财新/标普中国 PMI (Caixin / S&P Global China PMI) | `macro_china_pmi_manufacturing_cx`, `macro_china_pmi_services_cx`, `macro_china_pmi_composite_cx` | yun.ccxe.com.cn | full history |
— [AKShare macro_china.md](https://raw.githubusercontent.com/akfamily/akshare/main/docs/data/macro/macro_china.md)
- The AKShare doc notes that 财新中国 PMI was renamed **标普中国 PMI** in July 2025. — [AKShare macro_china.md](https://raw.githubusercontent.com/akfamily/akshare/main/docs/data/macro/macro_china.md)

**Official / structural**
- HKMA publishes Aggregate Balance, CU triggers and HIBOR context in annual reports and half-yearly monetary stability reports. — [HKMA AR 2024](https://www.hkma.gov.hk/media/eng/publication-and-research/annual-report/2024/14_Monetary_Stability.pdf); [HKMA QB 2025-09](https://www.hkma.gov.hk/media/eng/publication-and-research/quarterly-bulletin/qb202509/Chapter4.pdf)
- Northbound: daily net buy discontinued from 2024-08-19 (last daily print 2024-08-16). Daily total and ETF turnover plus top-10 active names continue; per-stock aggregate holdings are quarterly (5th trading day of the following quarter). — [新京报](https://m.bjnews.com.cn/detail/1724066324129030.html); [财联社](https://www.cls.cn/detail/1767672)
- 社融 / money release dates: mid-month, variable (see §4). — [新浪](https://finance.sina.cn/2025-10-15/detail-inftymnk1949938.d.html)

### Inferences
- Minimum free stack for the FinQc China/HK macro factor:
  - Tushare: `sf_month` / `cn_sf`, `cn_m`, `cn_pmi`, `cn_cpi`/`cpi`, `cn_ppi`/`ppi`, `shibor`, `shibor_lpr`/`lpr`, `hibor`, and the US Treasury nominal and real curves.
  - AKShare: cross-checks and gaps (new loans, RRR, FX reserves, S&P/Caixin PMI).
  - HKMA: Aggregate Balance and HIBOR.
  - FRED: US series (covered by other researchers).
- Tushare's 中国经济数据发布日程 (release calendar) endpoint could supply the actual release dates `pit.py` needs. Its API name was not confirmed.
- Store every macro pull as a vintage (already the FinQc `data/macro/<source>/<series>/` rule). This is essential for M1 (revised back to 2024-01) and for GDP and 社融 revisions.

### Gaps (unverified in this session; prior-knowledge names to check against official docs before coding)
- Tushare API names not confirmed on official pages here: `cn_gdp`, `cn_cpi`, `cn_ppi`, `cn_m`, `cn_pmi`, `shibor`, `shibor_quote`, `shibor_lpr`, `libor`, `hibor`, `wz_index` (温州), `gz_index` (广州), `us_tycr` (US nominal curve), `us_trycr` (US real curve), `us_tbr` (bills), `us_tltr` / `us_trltr` (long-term), `eco_cal` (release calendar), `moneyflow_hsgt` (沪深港通 flows; north_money columns end 2024-08), `ggt_daily` (港股通 daily), `margin` / `margin_detail` (两融 margin). Points requirements and history start for each also need checking.
- AKShare functions believed to exist but not verified here: `bond_zh_us_rate` (中美国债收益率, China/US government bond yields), `rate_interbank` (Shibor/Hibor/Chibor), `macro_china_lpr`, `macro_china_shrzgm`, `stock_hsgt_hist_em` / `stock_hsgt_fund_flow_summary_em` (沪深港通 flows), `stock_margin_sse` / `stock_margin_szse` (两融), `stock_ebs_lg` (股债利差 equity–bond spread), `macro_bank_usa_interest_rate` (Fed decisions).
- DR007 / FR007 source: CFETS (chinamoney.com.cn) is the official publisher. Free API access was not checked. ChinaBond (中债) yield curves are official, but free bulk download terms were not checked.
- Wind / Choice (paid) coverage and pricing were not researched.
