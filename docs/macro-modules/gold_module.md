# Gold as a standalone monitoring module: existing models, driver blocks, evidence, recommended outputs, and the 2024–2026 cycle (as of 2 Dec 2026)

Scope note. This file builds on, and does not repeat, `docs/global-macro.md`, `docs/global-macro/cross_asset_signals.md` §1–2 and `docs/global-macro/finqc_empirical_probe.md`. Those files already establish: GLD weekly variance is 74% unexplained by SPY + Δ2Y + Δ10Y + UUP; the GLD beta to UUP is −0.91; the gold–TIPS *level* relationship broke in 2022 (Ali SSRN preprint, ECB 2025, RBC); Erb & Harvey's "Golden Dilemma"; copper/gold is redundant with yields; GLD peaked on 2026-01-29 at 495.9 and was down 32.6% by late November. Rates, FX, money and equities belong to other modules. Unless a figure is linked to a source, numbers marked **[local]** come from light computations run this session (2 Dec 2026) on public data: CFTC Socrata disaggregated COT (`publicreporting.cftc.gov/resource/72hh-3qpy`, COMEX gold code 088691), FRED `GVZCLS`, and FinQc local adjusted closes for GLD/SLV/GDX/GDXJ/BIL (2010-01 to 2026-11-27). These are exploratory and not preregistered. The return windows overlap and no significance tests were run.

## 1. Inventory of existing gold models and dashboards

### Takeaway
Only a handful of public gold frameworks are documented well enough to copy. (i) The WGC's GRAM is a regression attribution: it explains returns contemporaneously and does not forecast them. (ii) WGC GLTER and Erb–Harvey are long-horizon valuation anchors. (iii) The sell-side "flow" models (Goldman: tonnes → price; J.P. Morgan: quarterly tonnes → Δprice) are also contemporaneous. Their forecasts are only as good as the demand forecasts fed into them, and in 2026 they were badly wrong. Every one of them was bullish at the January 2026 top. None of these models is a timing tool. Their value for FinQc is as a template for decomposing moves and for labelling the market state.

### Cited Findings
**World Gold Council (WGC) / Goldhub**
- **GRAM (Gold Return Attribution Model).** A multiple regression of gold returns, published in monthly and weekly versions. Drivers are grouped into four themes: economic expansion, risk & uncertainty, opportunity cost (split into FX and interest rates), and momentum & trends. WGC says the drivers "have been shown to reliably explain its behaviour since 2007". The tool is behind a free Goldhub login. — [WGC GRAM tool](https://www.gold.org/goldhub/tools/gold-return-attribution-model); [WGC short-term gold price drivers](https://www.gold.org/goldhub/data/short-term-gold-price-drivers)
- GRAM coefficients are averages over the full estimation window and leave a residual. For June 2023, GRAM estimated −3.9% against an actual −2.2%. WGC attributed the unexplained part mainly to central-bank buying and, to a lesser extent, to an event-risk premium. Re-estimating on a 5-year window cut the residual to about 20bp. — [WGC Gold Focus, Jul 2023](https://www.gold.org/goldhub/gold-focus/2023/07/the-drivers-behind-golds-june-and-h1-performance)
- GRAM attribution for 2025: the four drivers contributed "in almost equal measure". Risk & uncertainty added about 8pp in 2025 (3pp in 2024), mainly through the geopolitical risk index. Opportunity cost added about 8pp, mainly through FX (5pp in 2024). WGC's Artigas called momentum one of the primary drivers. Gold returned over 60% in 2025 with more than 50 all-time highs. Through H1 2025, GRAM explained about 16pp of a 26% gain. — [WGC Gold Outlook 2026](https://www.gold.org/goldhub/research/gold-outlook-2026); [Kitco, 30 Dec 2025](https://www.kitco.com/news/article/2025-12-30/four-key-drivers-will-determine-golds-price-trajectory-2026-wgcs-artigas)
- WGC's long-run framework treats risk/uncertainty and momentum as less important over long horizons but heavily weighted in the short run. — [WGC "the cube"](https://gold.org/goldhub/research/golds-long-term-expected-returns/the-cube)
- **GLTER (Gold's Long-Term Expected Return).** Gold's long-run return ≈ 3 × global nominal GDP growth − 1 × growth of the global stock-and-bond portfolio. It fits 8.6% p.a. over 1971–2024 against 8.0% actual, and projects 5.2% p.a. over the next 15 years from Oxford Economics GDP forecasts and J.P. Morgan LTCMA inputs. GDP history comes from FRED. WGC says explicitly that it is not a price forecast. — [WGC building-block approach](https://www.gold.org/goldhub/research/golds-long-term-expected-returns/building-block-approach); [SUERF policy brief](https://www.suerf.org/suerf-policy-brief/glter-golds-long-term-expected-return/); [Kitco, Oct 2024](https://www.kitco.com/news/article/2024-10-17/new-wgc-model-predicts-gold-will-provide-annual-return-5-2025-2040)
- An LBMA slide deck (Nov 2025) gives a GLTER "current fair value" of US$2,209 and a forward value of US$3,027. Spot gold was about US$4,000 at the time, so GLTER put it far above fair value throughout the run-up. I have not checked these figures against a WGC publication. — [LBMA deck](https://cdn.lbma.org.uk/downloads/Golds-Long-term-Expected-Return.pdf)
- **Free Goldhub datasets** (registration required; the licence restricts redistribution): COMEX net-long positioning — [Goldhub COMEX positioning](https://www.gold.org/goldhub/data/comex-net-long-positioning); local price premium/discount, including the Shanghai premium, with a published methodology — [Goldhub premium data](https://www.gold.org/goldhub/data/local-gold-price-premiumdiscount), [WGC Chinese premium methodology PDF](https://www.gold.org/sites/default/files/downloads/2019-01/Chinese-premium-discount-methodology.pdf); monthly ETF flows — [WGC ETF flows Jan 2026](https://www.gold.org/goldhub/research/gold-etfs-holdings-and-flows/2026/02); quarterly Gold Demand Trends (GDT) — [GDT hub](https://gold.org/goldhub/research/gold-demand-trends).

**Academic valuation anchors**
- Erb & Harvey (2013, FAJ; NBER w18706), "The Golden Dilemma", and "The Golden Constant" (real gold price measured against CPI or against the pay of a Roman soldier): a high real gold price has historically been followed by low 10-year real returns. — [NBER w18706](https://www.nber.org/papers/w18706); [Golden Constant PDF](https://people.duke.edu/~charvey/Research/Published_Papers/P128_The_golden_constant.pdf); [Duke Fuqua, 2024](https://www.fuqua.duke.edu/duke-fuqua-insights/future-gold-prices)
- Erb, Harvey & Viskanta (FAJ 2020): a high real price makes gold "an expensive inflation hedge with a low prospective real return". — [CFA Institute FAJ 2020](https://rpc.cfainstitute.org/research/financial-analysts-journal/2020/0015198x-2020-1817698). The 2013 framework implied about $800. The actual 2015 low was about $1,046, and gold then went far higher (critics' view) — [Kitco opinion, May 2024](https://www.kitco.com/opinion/2024-05-15/proven-wrong-academics-harvey-erb-take-3rd-stab-gold)

**Sell-side frameworks (public descriptions)**
- **Goldman Sachs.** Every 100t of net purchases by "conviction holders" (central banks, speculators, ETFs) corresponds to about a 1.7% rise in the price. Another quoted GS estimate is "at least 2.4% per 100t of physical demand", with date and definition unverified. — [Goldman Sachs Insights](https://goldmansachs.com/insights/articles/gold-forecast-to-rise-by-the-middle-of-2026) (as summarised in search results)
- In May 2026 GS revised its central-bank demand nowcast, which is built from trade data, after finding unreported flows: about 50t/month on a 12-month moving average, up from 29t. — [Kitco, 19 May 2026](https://www.kitco.com/news/article/2026-05-19/central-banks-are-buying-more-gold-expected-and-purchases-will-increase); [Bloomberg, 18 May 2026](https://www.bloomberg.com/news/articles/2026-05-18/goldman-says-central-banks-to-step-up-gold-buying-aiding-prices)
- GS (17 Nov 2026) base case: central banks buy 60t/month in 2026–28, against a pre-2022 average of 17t. Gold reaches $4,650 at end-2027 and reclaims $5,600 by end-2028 as four Fed cuts (Nov 2027–Sep 2028) bring Western ETF investors back. A 300t ETF unwind would lower end-2027 to $4,265. — [Kitco, 17 Nov 2026](https://kitco.com/news/article/2026-11-17/gold-will-reclaim-5600oz-2028-rate-cuts-bring-western-investors-back)
- GS's May 2026 base case of 50bp of cuts in 2026 was worth about $120/oz through ETF inflows. A June 2026 GS note said a hawkish Fed "helps fade the debasement theme". These come from search-result summaries of [Kitco, 30 Jun 2026](https://www.kitco.com/news/article/2026-06-30/gold-not-done-and-sovereign-demand-will-drive-price-4900oz-2026-goldman). GS raised its 2026 target to $5,400 on 22 Jan 2026, a week before the peak — [Kitco, 22 Jan 2026](https://www.kitco.com/news/article/2026-01-22/goldman-sachs-raises-2026-gold-price-target-5400oz-private-sector-joins)
- **J.P. Morgan.** Quarterly net demand from investors plus central banks (tonnes) explains about 70% of the quarter-on-quarter change in the gold price. Roughly 350t or more per quarter is needed for prices to rise. In Feb 2026 JPM assumed 585t/quarter for 2026 and a $6,300 end-2026 target. JPM later cut this. JPM's page also says that, on reported data, central banks were net sellers of about 129t in Q1 2026, with net reported purchases of only 16t. — [J.P. Morgan Global Research](https://www.jpmorgan.com/insights/global-research/commodities/gold-prices); [Kitco, 25 Feb 2026](https://www.kitco.com/news/article/2026-02-25/gold-price-will-rise-22-above-current-level-reach-6300-year-end-2026-jp)
- **In Gold We Trust 2026** ("Back to the Monetary Future", 20 May 2026): a "remonetisation" thesis. It says the 2020 target of $4,800 by 2030 had already been reached and adds an inflationary scenario of $8,900. — [Kitco, 21 May 2026](https://www.kitco.com/news/article/2026-05-21/golds-golden-decade-enters-next-phase-new-8900-target-gold-we-trust-report); [Sprott summary](https://sprott.com/insights/in-gold-we-trust-report-2026-back-to-the-monetary-future/); free compact version: [IGWT 2026 compact PDF](https://ingoldwetrust.report/wp-content/uploads/2026/05/In-Gold-We-Trust-report-2026-Compact-Version-english.pdf)

**Central-bank and academic research**
- **BIS WP 1380** (Guerra & Zelpo, Sept/Oct 2026, "Chasing El Dorado"). Monthly data Jan 1990–Mar 2026, local projections over 12 months. Controls: broad dollar, 10Y UST, oil, US industrial production; Goldman Sachs FCI as the state variable. Findings: a 1-s.d. rise in GPR *threats* raises gold returns by 0.45% on impact. Effects are stronger when financial conditions are loose. The amplification runs mainly through the credit/liquidity channel. During US easing cycles a GPR threat shock adds 0.6% on impact and a GPR events shock peaks at 0.8% at h=4, while there is "no statistical evidence" of an effect in tightening cycles. The authors say 2024–26 combined loose conditions with geopolitical escalation: the Fed cut 175bp, BBB spreads fell almost 100bp and the dollar fell about 11.5%. — [BIS WP 1380](https://www.bis.org/publications/working-paper-1380-chasing-el-dorado-gold-under-shifting-geopolitical-and-financial-condition.pdf)
- WGC: adding GPR to a multiple regression, a 100-point GPR rise is worth about +2.5% in gold return. GPR spikes have recently been short-lived, and oil absorbs part of the effect. — [WGC "You asked, we answered: geopolitics"](https://www.gold.org/goldhub/gold-focus/2023/10/you-asked-we-answered-whats-impact-of-geopolitics-on-gold)

### Inferences
- GRAM-type attribution is the right template for the module's *explanatory* layer: a rolling regression whose residual is reported. GLTER and Erb–Harvey suit a slow "valuation stretch" label, not timing. GLTER said "overvalued" for the whole 2024–25 run-up.
- The sell-side tonnage models, plus GS's admission that official flows are undercounted (29→50t/month nowcast) and WGC's restatement of Q1 2026 central-bank buying (244t→57t, section 7), mean that "central-bank demand" readings carry very large measurement error at the time FinQc would have to act on them.
- Institutional forecasts make a useful sentiment indicator: GS raised its target to $5,400 a week before the peak, JPM forecast $6,300 four weeks after it, and IGWT added $8,900 in May 2026.

### Gaps
- I could not see GRAM's exact variable list or estimation window; the tool needs a login. Qaurum, WGC's scenario-based valuation tool, was not covered by any source retrieved this session, so I have no verified description of it.
- I found no public UBS or Citi gold framework description with quantitative rules.
- Barsky & Summers (1988, JPE, "Gibson's Paradox and the Gold Standard") explain the gold–real-rate link as an opportunity-cost effect. I did not re-fetch the paper this session.

## 2. Driver blocks and the best 2–4 indicators in each

### Takeaway
Six blocks are worth monitoring. (1) Opportunity cost / dollar: the only block with a stable short-run beta. (2) Official-sector demand: slow, revised, not a floor. (3) Western investment flows: ETF holdings and COMEX positioning. (4) Asian/China physical demand: Shanghai premium, SGE withdrawals, Chinese ETFs, PBoC. (5) Froth / market internals: extension from trend, GVZ, gold/silver ratio, miners/gold. (6) Geopolitical / debasement narrative: GPR conditioned on financial conditions. A seventh "trend" state sits on top. Several blocks are *outputs* of other modules (real yields, broad dollar, FCI) and should be imported, not rebuilt.

### Cited Findings
| Block | Best indicators | Why / evidence |
|---|---|---|
| 1 Opportunity cost / dollar | Δ10Y TIPS yield (FRED DFII10); Δbroad dollar (DTWEXBGS); Fed-path repricing (2Y, from the rates module) | GLD beta to UUP −0.91 and real-yield correlation by year, already in `finqc_empirical_probe.md` §C. In 2026 the short-run channel worked strongly. WGC attributes US ETF outflows to "a stronger dollar, higher yields and delayed rate-cut expectations" — [WGC US GDT Q2 2026](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-us-focus-q2-2026) |
| 2 Official sector | WGC quarterly central-bank demand (GDT); IMF IFS / WGC monthly central-bank stats; PBoC monthly reserve change | Q3 2026 central-bank buying was 321t (+42% y/y), of which only about 120t was reported and about 63% was unreported — [WGC GDT Q3 2026 press release](https://www.gold.org/news-and-events/press-releases/central-bank-buying-and-etf-inflows-support-gold-demand-q3/); PBoC: 24 consecutive months, +26t in Oct 2026, holdings 2,435t — [WGC China update, Nov 2026](https://www.gold.org/goldhub/gold-focus/2026/11/china-gold-market-update-robust-demand-october) |
| 3 Western investment flows | Global ETF holdings (WGC monthly; GLD/IAU daily); COMEX managed-money net long as % of open interest (CFTC weekly) | US ETFs lost 85t in March 2026 and 40t in June 2026 — [WGC US GDT Q2 2026](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-us-focus-q2-2026) |
| 4 China / Asia physical | Shanghai–London premium; SGE withdrawals; Chinese gold ETF holdings (e.g. 518880); SHFE top-20 net longs | Chinese bar & coin hit a record 393t in 9M 2026 — [WGC GDT Q3 2026 investment](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q3-2026/investment); Chinese ETF holdings a record 310t (Oct 2026) — [WGC China update, Nov 2026](https://www.gold.org/goldhub/gold-focus/2026/11/china-gold-market-update-robust-demand-october) |
| 5 Froth / internals | GLD distance from 200-day MA (percentile); GVZ level and 5-day jump; gold/silver ratio; GDX/GLD | See section 7 **[local]**: all were extreme on 28–29 Jan 2026 |
| 6 Geopolitics / debasement | Caldara–Iacoviello GPR (threats vs acts), conditioned on FCI or the Fed cycle; fiscal-uncertainty proxies | Response is state-dependent (strong in easing, nil in tightening) — [BIS WP 1380](https://www.bis.org/publications/working-paper-1380-chasing-el-dorado-gold-under-shifting-geopolitical-and-financial-condition.pdf) |
| 7 Trend | 10-month MA; 12-month TSMOM sign | Section 3 |

- Copper/gold and gold/oil ratios are mainly growth/inflation signals already covered by other modules. Copper/gold is redundant with yields (see `cross_asset_signals.md` §2). Not recommended as gold-module indicators.
- Miners: GDX/GLD rose from 0.143 (Jan 2025) to 0.227 (28 Jan 2026) and 0.237 (27 Nov 2026) **[local]**. Miners kept outperforming the metal through the drawdown: GDX −31.6% and GDXJ −39.3% from their 27 Feb 2026 peaks, against SLV −62.7% from its 28 Jan peak **[local]**. AISC margin data come from company reports or paid aggregators; I found no free series.

### Inferences
- Import Block 1 from the rates/FX modules (DFII10, DTWEXBGS, 2Y) and use it only as the regressor set for the gold "fair-value gap". Do not rebuild it.
- Blocks 2–4 are slow and revised. Use them as *labels* ("official bid strong/weak", "Western flow in/out", "China premium/discount"), not as price predictors.
- Block 5 is the only block that flagged the January 2026 top in real time (section 7).

### Gaps
- No free daily series for global ETF holdings. GLD's holdings CSV URL (`spdrgoldshares.com/assets/dynamic/GLD/GLD_US_archive_EN.csv`) now redirects (HTTP 301) to `api.spdrgoldshares.com/api/v1/barlist?underlying=gld`, which returned a PDF bar list this session, not a time series. Holdings history needs another route, such as shares outstanding × gold per share, or archived copies.
- No free gold lease-rate or convenience-yield series was found (GOFO publication ended years ago, from training knowledge; not verified this session).

## 3. What each indicator explains contemporaneously versus what it predicts

### Takeaway
Most gold indicators are *coincident*: real yields, the dollar, ETF flows, positioning changes and GPR all explain same-period returns. Evidence for 1–12-month *prediction* is thin.
- Trend/TSMOM is positive but modest for gold: in 2011–2026 it cut drawdowns more than it raised Sharpe.
- One academic risk-premium model reports an out-of-sample R² of about 12% at one year (predictors not verified).
- The exchange rate is the most useful predictor in a dynamic model-averaging study.
- Contrarian positioning does *not* hold up in 2010–2026 COMEX data **[local]**. If anything, high managed-money length preceded *higher* returns.
- The extension / vol / ratio froth signals marked the January 2026 top. They give an n=1 warning, not tested evidence.

### Cited Findings
**Trend / momentum**
- Time-series momentum, typically the sign of the past 12-month return, was profitable on average for each of the 58 liquid futures studied, gold included. Levine & Pedersen use gold as their worked example. — [Moskowitz, Ooi & Pedersen 2012 (via Levine & Pedersen)](https://research-api.cbs.dk/ws/files/60084063/lasse_heje_pedersen_et_al_which_trend_is_your_friend_publishersversion.pdf); since 1985 TSMOM has been profitable for nearly all commodity futures — [Hurst, Ooi & Pedersen](https://fairmodel.econ.yale.edu/ec439/hurst.pdf). A gold-only Sharpe was not reported in what I retrieved.
- **[local]** GLD monthly, 2011-01 to 2026-11 (191 months):

| Rule (cash = BIL when out) | Ann. return | Vol | Sharpe | Max DD |
|---|---|---|---|---|
| Buy & hold | 7.0% | 16.9% | 0.41 | −42.9% |
| 10-month MA | 4.9% | 13.3% | 0.37 | −38.9% |
| 12-month TSMOM | 6.3% | 14.2% | 0.45 | −28.9% |

- **[local]** In 2026 the 10-month MA signal turned off at the end of June (GLD 368, already about −26% from the daily peak). The 12-month momentum sign turned negative only at the end of October (−3.4% y/y). Trend helped avoid the second leg but not the first.

**Macro / risk-premium predictability (academic)**
- Nguyen, Prokopczuk & Wese Simen, "The risk premium of gold" (JIMF 2019, vol. 94): a parsimonious model predicts gold returns in and out of sample at horizons from 1 month to 2 years. The out-of-sample R² is about 12.44% at the one-year horizon in the working-paper version. Predictability holds in stress and normal periods. Expected gold returns do not co-move significantly with inflation. — [EconPapers](https://econpapers.repec.org/RePEc:eee:jimfin:v:94:y:2019:i:c:p:140-159); [Liverpool repository](https://livrepository.liverpool.ac.uk/3052275/)
- Dynamic model averaging over 28 predictors (monthly, out-of-sample 1999–2013): dynamic model selection is best across horizons, and the exchange rate has the strongest forecasting power. — [Aye et al., Univ. Pretoria](https://repository.up.ac.za/handle/2263/45456)
- Wavelet decomposition + SVR on a few predictors improves out-of-sample forecasts and trading results (machine learning; higher data-mining risk). — [Risse, IJF 2019](https://ideas.repec.org/a/eee/intfor/v35y2019i2p601-615.html)
- GPR: in-sample positive with a 0–4 month horizon. It is state-dependent, and the BIS paper notes the link weakened in 2024–26 as GPR decoupled from financial conditions. — [BIS WP 1380](https://www.bis.org/publications/working-paper-1380-chasing-el-dorado-gold-under-shifting-geopolitical-and-financial-condition.pdf). A century-long ML forecasting study warns that in-sample GPR evidence need not carry over out of sample. — [Computational Economics 2024](https://ideas.repec.org/a/kap/compec/v64y2024i1d10.1007_s10614-023-10452-w.html)
- Long-horizon valuation (Erb–Harvey real price, GLTER) predicts 10-year returns in sample. It gives no 1–12-month signal (section 1).

**Positioning / flows as reversal signals**
- Practitioner analysis of CFTC data 2006–2026: after the most bearish 10% of months (managed money net long ≤6.46% of OI, n=24), gold rose over the next year in 22 of 24 cases, with a median gain of 15.1%. The bullish-extreme result was not retrievable. Non-academic; overlapping windows. — [Bullion Trading LLC blog](https://bulliontradingllc.com/blog/gold-cot-report-hedge-fund-positioning/); the Perth Mint says positioning "does not guarantee" moves — [Perth Mint](https://www.perthmint.com/news/investor/market-research-and-analysis/what-managed-money-gold-positions-might-be-telling-us/)
- **[local]** COMEX managed money net long / OI (weekly from 2006-06-13; release assumed 3 days after the Tuesday position date) against forward GLD returns, 2010–2026:

| Net/OI quintile | Mean net/OI | Fwd 13w | Fwd 26w | Fwd 52w |
|---|---|---|---|---|
| Q1 (lowest) | 2% | +3.2% | +6.3% | +11.7% |
| Q2 | 15% | −0.3% | +0.4% | +2.4% |
| Q3 | 23% | +0.1% | −0.5% | +2.6% |
| Q4 | 30% | +4.6% | +8.7% | +12.0% |
| Q5 (highest) | 37% | +3.3% | +7.6% | +18.4% |

- **[local]** Spearman correlation with forward return is +0.05 at 13w, +0.07 at 26w and +0.06 at 52w. By sub-period it is +0.02/+0.06 in 2010–2017 and +0.15/+0.22 in 2018–2026, i.e. momentum-like, not contrarian. Only the very-short extreme (Q1) is followed by above-average returns, which matches the practitioner blog.
- ETF flows: WGC describes US ETF redemptions in June 2026 as "reinforcing the decline" — they move with price at the same time — [WGC US GDT Q2 2026](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-us-focus-q2-2026). I found no study showing that ETF flows predict reversals.

**Safe-haven literature (context)**
- Baur & Lucey (2010, Financial Review) and Baur & McDermott (2010, JBF): gold is a hedge for equities on average and a short-lived safe haven in extreme equity sell-offs. Cited from training knowledge and not re-fetched this session. BIS WP 1380 cites this literature and adds that safe-haven behaviour depends on "investors' balance sheets, opportunity costs and the ability to adjust their portfolios" — [BIS WP 1380](https://www.bis.org/publications/working-paper-1380-chasing-el-dorado-gold-under-shifting-geopolitical-and-financial-condition.pdf)

### Inferences
| Indicator | Contemporaneous | Predictive 1–12m | Sign stable? | Regime dependence |
|---|---|---|---|---|
| ΔTIPS 10Y, Δbroad dollar | Strong (weekly R² ≈ 26% with the US core) | Dollar: some (DMA study); real yield: none | Short-run beta stable; level broke in 2022 | Beta weaker in 2022–25 when official demand dominated; strong again in 2026 |
| Central-bank demand | Weak/medium (GRAM residual) | None demonstrated; not a floor in 2026 | — | Structural since 2022 |
| ETF flows | Strong (pro-cyclical) | None found; reinforces moves | Stable | Larger in the West when rates move |
| COMEX net/OI | Medium (changes) | Weak, positive (momentum) 2018–26; contrarian only at the very low extreme | Unstable | — |
| GPR | Positive in easing, nil in tightening | 0–4m in sample only | Conditional | Strong |
| Trend (12m TSMOM, 10m MA) | — | Modest; mainly drawdown control | Stable in the literature | Fails in V-shaped reversals |
| Froth (200d extension, GVZ, gold/silver) | — | Top-warning anecdote (2011, 2020, 2026) | Untested | — |
| Real price / GLTER | — | 10-year horizon only | — | — |

- The module's job is therefore description plus a small set of alerts. Only trend (and perhaps the dollar) is a candidate for anything positional, and it would need preregistration.

### Gaps
- I did not see which predictors the Nguyen–Prokopczuk–Wese Simen model uses (the full text was blocked), so the 12% out-of-sample R² cannot yet be turned into a FinQc signal.
- No academic test of "gold froth" composites (extension + implied vol + ratio) was found.
- No Pierdzioch et al. (boosted trees) paper was retrieved this session.

## 4. Is gold useful as a signal for other assets?

### Takeaway
No out-of-sample evidence was found that gold, gold residuals or gold ratios predict equities or yields (the earlier round found the same, and copper/gold is redundant). Gold is better used as a *consumer* of other modules' states — FCI, Fed cycle, broad dollar — and as a descriptive stress/debasement narrative indicator, than as an input to them.

### Cited Findings
- Expected gold returns move positively with expected stock and bond returns, while realised co-movements are zero or negative on average. That fits a diversifier, not a leading indicator. — [Nguyen et al., Liverpool repository](https://livrepository.liverpool.ac.uk/3052275/)
- The gold response to geopolitical shocks depends on financial conditions and the Fed cycle. The causality runs from macro state → gold. — [BIS WP 1380](https://www.bis.org/publications/working-paper-1380-chasing-el-dorado-gold-under-shifting-geopolitical-and-financial-condition.pdf)
- BIS WP 1380 also tests the decline in the US Treasury convenience yield (negative since 2019, per Du, Keerati & Schreger 2026) as a candidate driver of gold's rise. The decline coincides with gold's strongest gains, which supports a "debasement / safe-asset substitution" reading that the paper treats only as a robustness channel. — [BIS WP 1380](https://www.bis.org/publications/working-paper-1380-chasing-el-dorado-gold-under-shifting-geopolitical-and-financial-condition.pdf)
- In 2026, war-driven geopolitical risk *lowered* gold, because the oil → inflation → real yields/dollar channel dominated. Bloomberg data put gold down about 14% since the war began. — [Morningstar](https://global.morningstar.com/en-ca/markets/why-is-gold-price-falling-despite-iran-war-uncertainty) (via search summary); [Al Jazeera, 14 Jun 2026](https://www.aljazeera.com/economy/2026/6/14/why-is-the-price-of-gold-trending-down)

### Inferences
- A "gold vs real rates divergence = debasement/stress" signal for other assets is a narrative, not a tested signal. The 2022–25 divergence came from official demand and the 2026 re-coupling erased part of it. Report it in the brief and do not feed it into positions elsewhere.
- One cross-module output is still worth publishing: the gold *residual* after rates and dollar (the official/geopolitical component). The China and inflation modules can read it as context.

### Gaps
- No out-of-sample study of gold → equity/yield prediction was located (unchanged from the previous round).

## 5. China angle: role in 2024–2026 and data access

### Takeaway
Chinese demand was a major and *persistent* support. Record bar & coin and ETF buying plus 24 months of PBoC purchases continued through the 2026 drawdown, so China does not explain the drawdown. Its signals (premium, SGE withdrawals, SHFE net longs, A-share gold-ETF shares) are free through SGE/SHFE/Tushare/AKShare, but the APIs need verification before use.

### Cited Findings
- Q1 2026: Chinese bar & coin was a record 206.9t (+67% y/y). Asian ETFs took +84t while North America lost 16t. — [WGC GDT Q1 2026 investment](https://www.gold.org/index%2ephp/goldhub/research/gold-demand-trends/gold-demand-trends-q1-2026/investment); Chinese ETFs bought a record RMB59bn (about 50t) in Q1 — [Kitco, 14 Apr 2026](https://www.kitco.com/news/article/2026-04-14/chinese-gold-etfs-see-record-inflows-q1-investors-wholesalers-and-pboc)
- June 2026: Chinese gold ETFs lost RMB15bn, their worst month on record (via search summary of WGC China updates) — [WGC China update, Jul 2026](https://www.gold.org/goldhub/gold-focus/2026/07/china-gold-market-update-june-concludes-divided-h1)
- 9M 2026 Chinese bar & coin: 393t, a record and 11% above 2013. Q3: 78.9t. — [WGC GDT Q3 2026 investment](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q3-2026/investment)
- August 2026: SGE withdrawals 62t (−22% m/m, −27% y/y); PBoC +20.2t, the largest since Oct 2023, 22nd straight month; holdings 2,387t; Chinese ETF holdings 293t; SHFE top-20 net longs 154t. — [WGC China update, Sep 2026](https://www.gold.org/goldhub/gold-focus/2026/09/china-gold-market-update-official-buying-accelerated-august)
- October 2026: SGE withdrawals 94t; Chinese ETF holdings a record 310t (+62t YTD); PBoC +26t, 24th straight month, 2,435t (8.1% of FX reserves); SHFE top-20 net longs 134t; imports 129t (Sept). VAT reform from late 2025 benefited bullion and weighed on jewellery. Gold fell 9.4% YTD in RMB against 7.1% in USD because of RMB appreciation. — [WGC China update, Nov 2026](https://www.gold.org/goldhub/gold-focus/2026/11/china-gold-market-update-robust-demand-october)
- Insurance pilot (Feb 2025): 10 insurers may hold up to 1% of assets in gold, with an estimated potential of about RMB200bn (US$27bn). No 2026 purchase figures were found; a Jan 2026 headline said insurers were cautious. — [Insurance Journal, Feb 2025](https://www.insurancejournal.com/news/international/2025/02/10/811333.htm); [People's Daily](https://en.people.cn/n3/2025/0207/c90000-20273935.html); [Asia Insurance Review, 30 Jan 2026](https://www.asiainsurancereview.com/News/View-NewsLetter-Article/id/94305/Type/eCin)
- Shanghai premium in 2026: Reuters dealer surveys (via search summary) reported a sharp widening in late January 2026. A blog table shows about +$3 in January and a $4–8 *discount* in June 2026. The sources conflict and are low quality. Historic extremes: a record spike in Sep 2023 — [WGC Gold Focus, Oct 2023](https://www.gold.org/goldhub/gold-focus/2023/10/chinas-gold-market-september-local-premium-rocketed-and-demand-continued); an import-quota-driven premium — [CME OpenMarkets](https://cmegroup.com/openmarkets/metals/2024/The-Rise-and-Fall-of-Chinas-Gold-Premium.html)
- Data access:
  - AKShare exposes SGE functions `spot_hist_sge` (historical quotes), `spot_golden_benchmark_sge` (Shanghai gold benchmark) and `spot_quotations_sge`. Verified only through the Rust port's documentation. — [docs.rs akshare spot](https://docs.rs/crate/akshare/0.1.0/source/docs/spot.md)
  - SGE's own daily report pages list OHLC, volume and OI for Au99.99, Au(T+D), etc. — [SGE daily report example](https://en.sge.com.cn/data_DailyReport/10001559)
  - China FX and gold reserves: AKShare `macro_china_fx_gold_em` / `_sina` (from 2008-01), already listed in `china_hk_perspective.md`.

### Inferences
- China indicators to carry: (a) Shanghai premium = SGE Au99.99 (CNY/g → USD/oz at USDCNY) − LBMA/COMEX, following the WGC methodology; (b) SGE monthly withdrawals; (c) A-share gold ETF share counts (518880 and peers) as a daily flow proxy; (d) PBoC monthly reserve change; (e) SHFE top-20 net longs.
- China mattered for the *level* and the *floor zone*. WGC notes bargain hunting below RMB900/g and near US$4,000/oz in Q3 — [WGC GDT Q3 2026 investment](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q3-2026/investment). It did not stop a USD-led drawdown, partly because the RMB appreciated.

### Gaps
- Tushare's SGE endpoint (thought to be `sge_daily`) and its fund share endpoint for 518880 were not verified. The Python AKShare function signatures were not verified. SGE withdrawals: the publication format and lag for 2026 were not confirmed.
- No reliable daily Shanghai premium series for 2026 was obtained.
- India: only Q3 data were gathered — bar & coin 55t (−40% y/y), ETFs +6t, and fund-of-fund subscriptions suspended in mid-October ([WGC GDT Q3 2026 investment](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q3-2026/investment)). A search summary mentions a record Mumbai discount of $207/oz after India raised import duty, which I did not verify.

## 6. Recommended module output: state labels, fair-value gap, crowding alert, trend state

### Takeaway
The weekly gold module should emit four objects plus a driver attribution:
1. **Trend state**: 12-month TSMOM sign and 10-month MA, giving up / down / mixed.
2. **Short-run fair-value gap**: the cumulative residual of a rolling regression of Δgold on Δ10Y real yield and Δbroad dollar (optionally Δoil), together with the share of variance explained.
3. **Froth/crowding alert**: built from 200-day extension percentile, GVZ level and jump, gold/silver ratio, ETF holdings 3-month change, COMEX net/OI percentile, and the Shanghai premium.
4. **Demand-regime labels**: official bid, Western flow, China premium.

Plus a GRAM-style attribution table and a slow valuation stretch reading (real price percentile, GLTER gap). None of this should drive positions except, after preregistration, the trend state.

### Cited Findings
- The template is GRAM's four buckets (expansion, risk, opportunity cost, momentum), with the residual attributed to central banks and event risk — [WGC GRAM](https://www.gold.org/goldhub/tools/gold-return-attribution-model); [WGC Jul 2023](https://www.gold.org/goldhub/gold-focus/2023/07/the-drivers-behind-golds-june-and-h1-performance)
- Conditioning: the GPR effect depends on FCI and the Fed cycle, so the module should read the rates/FX module's FCI or Fed-cycle label — [BIS WP 1380](https://www.bis.org/publications/working-paper-1380-chasing-el-dorado-gold-under-shifting-geopolitical-and-financial-condition.pdf)
- **[local]** Froth readings at the 2026 top:
  - GLD was 43.1% above its 200-day MA on 28 Jan 2026, the highest reading in 2010–2026, against +28.6% at the Aug 2011 top, +25.9% in Aug 2020 and +33.8% in Oct 2025.
  - GVZ rose from 24.8 (20 Jan) to 39.7 (28 Jan) and 46.0 on 29 Jan, the 98.8th percentile since 2008 (median 17.5).
  - GLD/SLV fell from 8.0 (mid-Oct 2025) to 4.68 (28 Jan 2026), so silver was far more stretched than gold.
  - COMEX managed money net/OI was only 24.2% on 27 Jan 2026, about the 48th percentile of the prior 3 years. The crowding was not in COMEX gold futures.
  - Realised 20-day volatility peaked at 58% on 17 Feb 2026, the maximum since 2010.

### Inferences
Proposed specification. Weekly, Friday close, using only data available by Friday.

| Output | Construction | Values | Use |
|---|---|---|---|
| Trend state | GLD (or a spliced LBMA/World Bank series pre-2004) month-end vs 10m MA; 12m return sign | Up (both +), Down (both −), Mixed | Candidate preregistered exposure rule; brief |
| Volatility state | GVZ percentile (since 2008) and 20d realised vol | Calm < 50th pct; Elevated 50–90; Stress > 90 | Scaling; brief |
| Fair-value gap (short run) | Rolling 156-week OLS: Δln gold ~ ΔDFII10 + Δln DTWEXBGS (+ Δln oil). Report the cumulative 13w/26w residual in s.d. units and the rolling R² | Rich > +1.5σ; Cheap < −1.5σ; R² falling = "non-macro regime" | Explains how much of a move is opportunity cost versus "other" |
| Valuation stretch (long run) | Real gold (vs CPI) percentile since 1971; GLTER-style gap | Percentile | Context only; 10-year horizon |
| Crowding / froth alert | Count of: 200d extension > 95th pct; GVZ > 90th pct or 5-day jump > 30%; gold/silver ratio z < −2 (5y); ETF holdings 3m change > 90th pct; COMEX net/OI 3y pct > 90; Shanghai premium extreme (either sign) | 0–6; alert at ≥ 3 | Brief alert; candidate for preregistered de-risking tests |
| Demand regime | Central-bank buying 4Q average vs 2010–21 mean; WGC global ETF 3m flow sign; China premium sign / SGE withdrawals y/y; PBoC streak | Tags | Narrative; flags data revisions |
| Attribution | Weekly GRAM-like decomposition into rates, dollar, oil/inflation, risk (VIX/GPR), momentum, residual | Table | Brief |

- Report the January 2026 case as a known-in-sample event. The thresholds above were chosen *after* seeing it and must be preregistered before any test. The clean evaluation sample is pre-2010 (GVZ starts in 2008, COT disaggregated in 2006, legacy COT in 1986) and the future.
- Keep the gold module out of the "core" exposure switch, consistent with `global-macro.md`.

### Gaps
- None of the alert thresholds has been tested out of sample. The froth composite rests on three tops (2011, 2020, 2026) and one of them, Oct 2025, was followed by further gains rather than a top. That is a direct false-positive risk.

## 7. The 2024–2026 gold cycle: run-up, drawdown, and what flagged it

### Takeaway
- **Run-up (2024 to Jan 2026, +~160% in GLD):** loose global financial conditions (Fed −175bp, a weaker dollar), record investment demand (2025 ETFs 801t / $89bn, a record 2,175t of total investment, Chinese retail), structural official buying and a geopolitical/debasement narrative, ending in a momentum/silver blow-off.
- **Drawdown (GLD −32.6% to 27 Nov 2026, spot about −35–39%):** a hawkish repricing in three legs. (1) A blow-off crash on 30 Jan triggered by the Warsh nomination and CME margin hikes. (2) The US/Israel–Iran war from late February: oil above $115 → inflation 4.2% → no cuts, a stronger dollar, US ETF liquidations in March and June, visible central-bank selling. (3) After a Q3 rebound, a Fed hike on 16 Sep, priced December/January hikes, 10Y above 5%, real yields about 2.8% and a firm dollar in Oct–Nov.
- **What flagged it:** froth/vol indicators flagged the top in advance or at the time. The rates/dollar repricing explained the legs as they happened. Trend exited late (June). Central-bank buying, COMEX positioning, GPR and the valuation models flagged nothing useful.

### Cited Findings
**Price path (sources disagree on exact levels — flagged)**
- LBMA PM quarterly averages, from WGC GDT tables:

| Quarter | Q1'25 | Q2'25 | Q3'25 | Q4'25 | Q1'26 | Q2'26 | Q3'26 |
|---|---|---|---|---|---|---|---|
| LBMA PM average (US$/oz) | 2,859.6 | 3,280.4 | 3,456.5 | 4,135.2 | 4,872.9 (record) | 4,506.29 | ~4,262 |

  — [WGC GDT Q1 2026 exec summary](https://www.gold.org/download/file/20774/GDT-Q1-2026-Exec-Summary.pdf); [WGC Q2 2026 press release](https://www.gold.org/news-and-events/press-releases/gold-market-shows-resilience-price-momentum-cools-q2); the Q3 average comes via a search summary of [WGC GDT Q3 2026](https://www.gold.org/sites/default/files/downloads/2026-11/Gold-Demand-Trends-Q3-2026.pdf)
- January 2026 peak: LBMA PM high US$5,405 — [WGC GDT Q1 2026](https://www.gold.org/download/file/20774/GDT-Q1-2026-Exec-Summary.pdf); intraday about $5,595 on 29 Jan (Reuters, via [The Conversation](https://theconversation.com/silver-and-gold-hit-record-highs-then-crashed-before-joining-the-rush-you-need-to-know-this-274622)); $5,303 on 28 Jan per [Al Jazeera](https://www.aljazeera.com/economy/2026/6/14/why-is-the-price-of-gold-trending-down), probably a close.
- Conflict: BIS WP 1380 says gold "peaked" in April 2026 on its monthly data, rising over 130% from January 2024 — [BIS WP 1380](https://www.bis.org/publications/working-paper-1380-chasing-el-dorado-gold-under-shifting-geopolitical-and-financial-condition.pdf). That is inconsistent with the daily data. **[local]** GLD's highest month-end close was Feb 2026 (483.75); its daily peak was 495.9 on 29 Jan.
- **[local]** GLD: 190.7 (2 Jan 2024) → 245.4 (2 Jan 2025) → 396.3 (end-2025) → 495.9 (29 Jan 2026) → 334.4 (27 Nov 2026). On 30 Jan 2026 GLD fell 10.3%, its worst day in 2010–2026. Spot fell about 9.5–9.8%, the biggest one-day drop since 1983 per Reuters (via [The Conversation](https://theconversation.com/silver-and-gold-hit-record-highs-then-crashed-before-joining-the-rush-you-need-to-know-this-274622)).
- November 2026: low about $3,426 on 25 Nov per [CEOWORLD](https://ceoworld.biz/2026/11/30/from-4036-to-3426-and-back-to-3700-golds-brutal-november-in-three-numbers/) (secondary). WGC says the LBMA PM closed at US$3,870 on 16 Nov as "its lowest daily close in 2026" — [WGC China update, Nov 2026](https://www.gold.org/goldhub/gold-focus/2026/11/china-gold-market-update-robust-demand-october). The two conflict; the WGC date may be wrong, or the page may predate the late-November fall. GLD at 334.4 on 27 Nov implies spot near $3,650.

**Run-up drivers (2024–Jan 2026)**
- 2025: total demand a record (5,002t; another WGC summary says 4,974t); 53 all-time highs; ETFs +801t / US$89bn, with the US contributing 437t / US$50bn; investment a record 2,175t (+84%); central banks above 1,000t for a third year per WGC (Kitco reports 863t — reported vs estimated). — [WGC FY2025 press release](https://www.gold.org/download/file/20498/FY_2025_GDT_Press_Release.pdf); [WGC FY2025 investment](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-full-year-2025/investment); [Kitco, 29 Jan 2026](https://www.kitco.com/news/off-the-wire/2026-01-29/global-gold-demand-hits-record-high-2025-wgc-says)
- GRAM for 2025: drivers roughly equal; risk & uncertainty +8pp (GPR); opportunity cost +8pp (FX); momentum among the primary drivers — [WGC Outlook 2026](https://www.gold.org/goldhub/research/gold-outlook-2026); [Kitco](https://www.kitco.com/news/article/2025-12-30/four-key-drivers-will-determine-golds-price-trajectory-2026-wgcs-artigas)
- Loose financial conditions plus geopolitics (Fed −175bp, BBB −~100bp, dollar −11.5%) — [BIS WP 1380](https://www.bis.org/publications/working-paper-1380-chasing-el-dorado-gold-under-shifting-geopolitical-and-financial-condition.pdf)
- Q1 2026 bar & coin of 474t was the second-highest quarter on record, led by Asia; ETFs +62t, with Jan–Feb inflows partly offset by March outflows — [WGC GDT Q1 2026](https://www.gold.org/download/file/20774/GDT-Q1-2026-Exec-Summary.pdf)

**Drawdown drivers**
- **Leg 1 (late Jan–early Feb).**
  - On 13 Jan 2026 CME switched precious-metal margins to a percentage of notional. Repeated hikes followed: five within nine days by one count, and on 6 Feb gold margin went from 8% to 9% and silver from 15% to 18%. — [Benzinga/Finviz](https://finviz.com/news/275751/cme-changes-margin-calculation-as-silver-eyes-100-per-ounce); [Engineering News/Reuters, 2 Feb 2026](https://www.engineeringnews.co.za/article/gold-silver-selloff-deepens-after-cme-hikes-margins-2026-02-02)
  - On 30 Jan Trump nominated Kevin Warsh as Fed chair; markets read him as hawkish and the dollar rose. — [The Conversation](https://theconversation.com/silver-and-gold-hit-record-highs-then-crashed-before-joining-the-rush-you-need-to-know-this-274622); [FinancialContent](https://www.financialcontent.com/article/marketminute-2026-1-30-precious-metals-flash-crash-gold-and-silver-plunge-as-fed-leadership-shift-rattles-markets)
  - On 2 Feb gold fell 3.6% to $4,686.51 and silver 6.7% to $78.96 amid forced liquidation. — [Engineering News/Reuters](https://www.engineeringnews.co.za/article/gold-silver-selloff-deepens-after-cme-hikes-margins-2026-02-02)
  - Silver peaked above $120 and fell to the $70s. — [S&P Global](https://www.spglobal.com/market-intelligence/en/news-insights/research/2026/02/the-rise-and-fall-of-the-silver-price) (via search summary)
- **Leg 2 (late Feb–June).**
  - The US and Israel attacked Iran in late February 2026 and Hormuz was blocked. US inflation reached 4.2%, and hike odds for December exceeded 50% by June. Gold fell to $4,235 by 12 Jun. — [Al Jazeera, 14 Jun 2026](https://www.aljazeera.com/economy/2026/6/14/why-is-the-price-of-gold-trending-down)
  - Oil went from about $75 to above $115 (via search summary) — [Fortune, Jul 2026](https://fortune.com/2026/07/13/oil-price-rises-inflation-expectations-warsh-fed-goldman/)
  - US ETFs: −85t (US$13bn) in March, from "forced de-risking, crowded positioning, momentum-driven liquidation" and liquidity-raising after the war began; −40t in June, with "ETF redemptions reinforcing the decline" and a repricing of real yields and the dollar. Excluding those two months, US ETFs would have taken +65t in H1. — [WGC US GDT Q2 2026](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-us-focus-q2-2026)
  - Global ETFs −45t in Q2 — [WGC Q2 2026](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q2-2026/investment)
  - Q1 central-bank demand was restated from 244t to 57t (187t reclassified to OTC) amid a "visible uptick in selling activity" — [WGC GDT Q1 2026 erratum](https://www.gold.org/download/file/20774/GDT-Q1-2026-Exec-Summary.pdf); on reported data, central banks were net sellers of about 129t in Q1 — [J.P. Morgan](https://www.jpmorgan.com/insights/global-research/commodities/gold-prices)
- **Q3 rebound.** ETFs +211t to a record 4,256t, led by Europe +92t and North America +81t. Central banks bought 321t (+42% y/y; about 63% unreported). — [WGC GDT Q3 2026](https://www.gold.org/news-and-events/press-releases/central-bank-buying-and-etf-inflows-support-gold-demand-q3/); [WGC Q3 investment](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q3-2026/investment). **[local]** GLD was 408 at end-August.
- **Leg 3 (Sept–Nov).**
  - The Fed hiked on 16 Sep to 3.75–4.00% and held on 28 Oct. October CPI was +0.4% m/m. A December hike was about 99% priced (from the previous round's notes; CEOWORLD, secondary).
  - **[local]** 10Y real yield 2.79%; broad dollar +3.5% YTD (from `finqc_empirical_probe.md` §E).
  - In October, flows rotated out of equities and futures into bonds — [WGC China update, Nov 2026](https://www.gold.org/goldhub/gold-focus/2026/11/china-gold-market-update-robust-demand-october)
  - North American ETFs saw outflows in October — [WGC Q3 investment](https://www.gold.org/goldhub/research/gold-demand-trends/gold-demand-trends-q3-2026/investment); global ETFs lost 14t in November per a Bloomberg tally (via search summary; [Advisor Perspectives/Bloomberg, 1 Dec 2026](https://www.advisorperspectives.com/articles/2026/12/01/gold-rises-traders-fed-rate-hike-bets-rally) — page blocked, unverified).
- **Positioning through the drawdown.** COMEX net longs fell 23% to 93,438 contracts (the lowest since October) in the week to 3 Feb — [Saxo](https://www.home.saxo/en-gb/content/articles/commodities/cot-on-forex-and-commodities---week-to-3-february-2026-09022026). Managed funds' gross longs hit a two-year low in February, and net length had roughly halved from the Q4 2025 peak — [StoneX, 9 Feb 2026](https://www.stonex.com/en/insights/commodity-futures-positioning-metals-oil-cot-report-9-feb-2026/). **[local]** The latest reading is net/OI 26% on 24 Nov 2026 (122,882 long / 21,471 short).

**Indicator scorecard for the January 2026 top and the drawdown**

| Indicator | In advance (before 29 Jan) | At the time (coincident) | Not at all / wrong |
|---|---|---|---|
| GLD 200d extension **[local]** | Yes: record +43% on 28 Jan (but +34% in Oct 2025 was followed by more gains) | | |
| GVZ **[local]** | Yes: 24.8 → 46.0 in 7 sessions | Yes: stayed above 35 into March | |
| Gold/silver ratio **[local]** | Yes: 4.68, extreme silver froth | | |
| CME margin regime change | Yes: 13 Jan and later hikes | Yes | |
| Sell-side targets raised (GS $5,400 on 22 Jan) | Sentiment extreme (contrarian, anecdotal) | | |
| Warsh / Fed-path repricing, 2Y | | Yes (30 Jan; and Mar–Nov) | |
| Broad dollar, real yields | | Yes (legs 2–3) | |
| Oil shock → inflation | | Yes (leg 2) | |
| ETF flows | | Yes: March and June liquidations, Nov outflows | Not leading |
| COMEX managed money **[local]** | No: net/OI 24%, mid-range | Fell with price | Low readings in Feb–Apr did not mark the bottom |
| Central-bank buying | No | Restated after the fact (Q1 244→57t) | Did not floor the price (Q3 321t while price fell in Q4) |
| GPR | No | War raised GPR while gold fell (tightening regime) | Sign flipped |
| Trend (10m MA / 12m TSMOM) **[local]** | No | Exit end-June (−26% from peak) / end-Oct | Late |
| Valuation (GLTER $2,209 fair value; Erb–Harvey real price) | "Overvalued" since 2023–24 | | No timing value |

### Inferences
- The gold drawdown was mainly a *macro opportunity-cost shock amplified by a positioning/leverage unwind outside COMEX gold* (silver, retail, ETF, margin), not a collapse of structural demand. That supports splitting the module into an "opportunity cost" block that measures it and a "froth" block that warns, while official/China demand is described, not used as a floor.
- The BIS result (geopolitics helps gold only in easing regimes) is the cleanest ex-ante rule consistent with 2026. It should be encoded as a conditional label, "GPR supportive: yes/no", read from the rates module's Fed-cycle state.

### Gaps
- Exact intraday peak and November-low levels are unresolved: $5,595 vs LBMA PM $5,405 vs $5,303 close for the peak, and $3,426 vs $3,870 for the low. WGC/LBMA daily data are needed. Reuters primary articles were not fetched.
- Which central banks sold in Q1 2026 (e.g., Russia, Turkey) was not established.
- November 2026 global ETF flows (WGC) and the GLD tonnage path were not retrieved.
- The Shanghai premium path through the drawdown is unverified.

## 8. Data access and point-in-time details

### Takeaway
Everything needed for a weekly module is free, except the LBMA benchmark history (licensed) and GRAM internals (login). The main point-in-time hazards are central-bank demand (heavily revised and largely unreported), WGC ETF and demand data (monthly/quarterly with revisions), and the COT release lag (Tuesday positions released Friday).

### Cited Findings
| Series | Source | Start | Freq | Release lag | Revisions | Licence / access |
|---|---|---|---|---|---|---|
| Gold price (daily) | GLD close (local); COMEX GC; SGE Au99.99 / Shanghai gold benchmark (AKShare) | GLD 2004 (local copy 2010); SGE benchmark 2016 (training knowledge) | Daily | T+0 | None | Free. LBMA PM removed from FRED in 2022 and historical data withdrawn by WGC in 2025 (see `global-macro.md`) |
| Gold price (long) | World Bank Pink Sheet | 1960 | Monthly | Early next month | Rare | Free |
| 10Y TIPS / broad dollar | FRED DFII10 / DTWEXBGS | 2003 / 2006 | Daily | T+1 | None | Free |
| GVZ | FRED GVZCLS — verified this session, first obs 2008-06-03, last 2026-11-30 | 2008-06 | Daily | T+1 | None | Free |
| COMEX positioning | CFTC disaggregated futures-only, Socrata `72hh-3qpy`, code 088691 — verified, first report 2006-06-13, latest 2026-11-24 | 2006 (legacy COT from 1986, training knowledge) | Weekly (Tue) | Fri after | Occasional | Free, no key |
| ETF holdings | WGC monthly global ETF flows; SPDR GLD site (archive URL now redirects to an API — see section 2) | WGC ~2003 | Monthly / daily | ~1 week | Some | Goldhub registration; redistribution restricted |
| Supply/demand, central banks | WGC Gold Demand Trends (Metals Focus) | 2010 quarterly | Quarterly | ~4–5 weeks | **Large**: Q1'26 central banks 244→57t; ~63% of Q3'26 central-bank buying unreported | Free (registration) |
| Official reserves | IMF IFS (via WGC monthly central-bank stats); PBoC/SAFE monthly reserves | Decades | Monthly | ~1–2 months; PBoC ~1 week | Revised | Free |
| China demand | WGC China monthly updates (SGE withdrawals, ETFs, premium, SHFE top-20); SGE/SHFE sites; AKShare | Varies | Monthly / daily | ~2–3 weeks | Some | Free |
| GPR | Caldara–Iacoviello (matteoiacoviello.com) | Monthly from 1900; daily from 1985 (training knowledge) | Daily / monthly | Days | Text index can be re-estimated | Free |
| GS FCI (used by BIS) | Goldman Sachs | — | Daily | — | — | **Paid**; substitute Chicago Fed NFCI (FRED) |

- Sources for the table: [WGC GDT Q3 2026 press release](https://www.gold.org/news-and-events/press-releases/central-bank-buying-and-etf-inflows-support-gold-demand-q3/) for the unreported share; [WGC GDT Q1 2026 erratum](https://www.gold.org/download/file/20774/GDT-Q1-2026-Exec-Summary.pdf) for the revision; [Goldhub COMEX positioning](https://www.gold.org/goldhub/data/comex-net-long-positioning) for the WGC copy of the COT data; the CFTC and FRED endpoints were queried directly this session ([CFTC public reporting](https://publicreporting.cftc.gov/resource/72hh-3qpy.json); [FRED GVZCLS](https://fred.stlouisfed.org/series/GVZCLS)).

### Inferences
- Store WGC GDT and central-bank figures as vintages (one file per release), because restatements of hundreds of tonnes happen.
- Lag COT by 3 calendar days (Tuesday → Friday release), monthly WGC ETF data by ~7 days, and GDT by ~5 weeks after quarter-end.
- Do not backtest on "central-bank demand" without vintages.
- For history before 2004, splice the World Bank monthly gold series. GVZ-based rules cannot be tested before 2008; realised volatility can serve as a proxy.

### Gaps
- Exact current release calendars for WGC ETF flows and IMF IFS gold (since IMF's data-portal migration) were not verified. The SGE benchmark start date, AKShare/Tushare function signatures and the GLD holdings API format need checking before implementation.
