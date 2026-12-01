# Cross-asset macro signals: gold, commodities, grains, shipping and FX as inputs to an equity/bond macro factor (as of 1 Dec 2026)

Scope: whether gold, copper/oil/broad commodities, grains/food, shipping and FX add information to a core of US equities + US Treasury yields (nominal and real) + Fed policy rate, for a daily/weekly market-level exposure factor or regime label. Throughout, "in-sample" means correlation or full-sample regression; "OOS" means genuine out-of-sample forecasting. Most of the literature below is in-sample; this is flagged explicitly where it matters.

## 1. Gold: real yields, the post-2022 break, debasement/geopolitical hedge, equity predictability, and the 2024–2026 path

### Takeaway
Gold's tight inverse link to 10Y TIPS yields (roughly 2006–2021) broke in 2022: real yields rose sharply while gold went on to record highs, driven by >1,000 t/yr of official-sector buying after the Russia reserve freeze. The break is in the *level*, not necessarily in short-run *sensitivity*: in 2026 gold fell ~37–39% from its 29 Jan 2026 record (~$5,595) into late November as US inflation re-accelerated, the Fed moved toward hiking, real yields and the dollar rose — even though central-bank buying stayed strong. There is no credible evidence that gold predicts equity returns; the main long-horizon "valuation" argument (Erb & Harvey) was badly wrong over 2013–2025.

### Cited Findings
**Pre-2022 relationship and the break**
- Secondary sources put the pre-2022 gold vs 10Y real yield correlation around −0.85 (2005–2022) and R² ≈ 0.82; one frames it as a "16-year relationship" that broke — [HackerNoon](https://hackernoon.com/why-gold-broke-its-16-year-relationship-with-real-interest-rates); [Wise With Gold](https://wisewithgold.com/the-gold-lens/real-yields-rising-gold/) (both commentary; figures not independently verified and they differ across sites).
- An SSRN preprint dates a structural break to January 2022 (one month before Russian reserves were sanctioned); after the break the sensitivity of gold returns to real yields falls by roughly 70%, and geopolitical risk becomes a significant positive driver of gold returns; the author concludes standard opportunity-cost models need revision (not peer reviewed) — [Ali, SSRN 7237438](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7237438).
- UN DESA links the surge in official purchases from mid-2022 to sanctions on Russia; official purchases ran above 1,000 t/yr in 2022–2024 vs a pre-2022 run rate of roughly 400–500 t; central-bank buying was "a significant factor" in the price rise but not the only one — [UN DESA Monthly Briefing No.193, Aug 2025](https://policy.desa.un.org/sites/default/files/publications/2025-08/mb193_0.pdf).
- ECB: central banks bought more than 1,000 t of gold in 2024, double the earlier annual average; sanctions are associated with increases in the share of reserves held in gold; surveys show diversification as the main motive with geopolitical hedging second (OMFIF survey of 73 central banks: diversification 68%, geopolitical hedge 40%; WGC survey of ~60 central banks, Feb–Apr 2024) — [ECB, International role of the euro, June 2025](https://www.ecb.europa.eu/press/other-publications/ire/html/ecb.ire202506.en.html). The June 2026 edition says geopolitical tensions continue to drive strong central-bank gold demand — [ECB IRE June 2026](https://www.ecb.europa.eu/press/other-publications/ire/html/ecb.ire202606.en.html).
- Practitioners attribute the break to fiscal policy/currency debasement, central-bank buying and geopolitical uncertainty — [T. Rowe Price, Q4 2024](https://www.troweprice.com/content/dam/trp-ecl/global/en/ipc/assets/global-expanded/2024/q4/what-is-driving-gold-prices-to-all-time-record-highs/what-is-driving-gold-prices-to-all-time-record-highs.pdf); RBC says the inverse relationship "has broken down" and central-bank buying, geopolitics and diversification now matter more — [RBC Wealth Management](https://www.rbcwealthmanagement.com/en-us/insights/golds-regime-change).
- Counter-view: the relationship survived in weekly moves even as the level decoupled; one commentary claims that in 2025 (gold ~$2,632 → ~$4,553) gold and real yields rose and fell together — [Wise With Gold](https://wisewithgold.com/the-gold-lens/real-yields-rising-gold/) (commentary; attribution of the 2025 figures within the search summary not fully verified).
- The "price-insensitive central bank buying" claim is assertion from commentary, not a tested result — noted in [Wise With Gold](https://wisewithgold.com/the-gold-lens/real-yields-rising-gold/) / [whatdoyougot guide](https://whatdoyougot.com/guides/gold-real-yields-central-bank-reserves).

**Gold as a predictor / valuation**
- Erb & Harvey (2013, FAJ; NBER w18706): the real gold price was historically very high and may mean-revert, but if large EMs increase gold holdings the real price "may rise even further" — [NBER w18706](https://www.nber.org/papers/w18706). Harvey: when gold is at an all-time high, historically the subsequent 10-year expected return is very low — [Duke Fuqua Insights](https://www.fuqua.duke.edu/duke-fuqua-insights/future-gold-prices).
- Critics note the 2012-era framework implied ~$800 gold (actual low ~$1,046 in 2015) before prices went far higher; Erb & Harvey published a third paper in 2024 ("Is There Still a Golden Dilemma?") — [Kitco opinion, May 2024](https://www.kitco.com/opinion/2024-05-15/proven-wrong-academics-harvey-erb-take-3rd-stab-gold) (opinion piece); [Marginal Revolution, May 2024](https://marginalrevolution.com/marginalrevolution/2024/05/the-new-economics-of-gold-investment.html).
- I found no study showing gold returns (or gold/real-yield residuals) predict equity returns out of sample.

**Gold's 2024–2026 path (dated; sources partly low quality — flagged)**
- Start of 2025 ≈ $2,632; 2025 rise to ≈ $4,553 (commentary) — [Wise With Gold](https://wisewithgold.com/the-gold-lens/real-yields-rising-gold/).
- Record: $5,595.46/oz intraday on 29 Jan 2026 per the Forbes gold tracker (an auto-generated feed printed $5,518 as the 52-week high — conflict) — [OriginalPricing, Nov 2026](https://originalpricing.com/gold-price-november-2026/); a second report gives ≈$5,594.82 — [Political.org, 29 Nov 2026](https://political.org/2026/11/29/gold-prices-stay-well-below-january-record-as-analysts-predict-a-slow-bumpy-recovery/).
- November 2026: started near $4,036; 20 Nov close $3,521.38 (37.1% below record; −14.6% on the month, −13.7% y/y); 25 Nov 15-month low $3,426.35; 27 Nov close $3,653 (+3.2% w/w); 30 Nov touched $3,703 — [CEOWORLD, 30 Nov 2026](https://ceoworld.biz/2026/11/30/from-4036-to-3426-and-back-to-3700-golds-brutal-november-in-three-numbers/); [OriginalPricing](https://originalpricing.com/gold-price-november-2026/). Conflict: another report puts the 25 Nov low near $3,665 ("lowest since Aug 2025") — [Political.org](https://political.org/2026/11/29/gold-prices-stay-well-below-january-record-as-analysts-predict-a-slow-bumpy-recovery/); a 6 Nov report had gold ~$4,050 after a strong jobs report lifted the dollar — [USAGOLD, 6 Nov 2026](https://www.usagold.com/daily-precious-metals-market-report-november-6-2026/).
- Drivers cited for the 2026 drawdown: hotter US inflation (October CPI +0.4% m/m), Fed held at 3.75–4.00% on 28 Oct 2026 with markets pricing ~99% odds of a hike at the 8–9 Dec meeting and ~69% for another in January; rising real yields; dollar near its strongest in 22 months — [CEOWORLD](https://ceoworld.biz/2026/11/30/from-4036-to-3426-and-back-to-3700-golds-brutal-november-in-three-numbers/); 10Y Treasury back above 5% in mid-November and ~$1bn global gold ETF outflow in the week to 6 Nov (via Money Metals, which names no primary source) — [OriginalPricing](https://originalpricing.com/gold-price-november-2026/); "more Fed hikes are expected" — [Forbes/Frank Holmes, 16 Nov 2026](https://www.forbes.com/sites/frankholmes/2026/11/16/why-central-bank-buying-is-keeping-gold-afloat-as-more-fed-hikes-are-expected/).
- 10Y TIPS real yield 2.74% on 16 Oct 2026 — [ConvexTrade DFII10](https://convextrade.com/metrics/dfii10).
- Central-bank demand did not collapse: Q3 2026 net purchases 321 t (+42% y/y), 675 t in 9M 2026 (+6% vs 9M 2025); PBoC added 25.8 t in October 2026, its 24th straight monthly purchase — [CEOWORLD](https://ceoworld.biz/2026/11/30/from-4036-to-3426-and-back-to-3700-golds-brutal-november-in-three-numbers/); [OriginalPricing](https://originalpricing.com/gold-price-november-2026/).
- Goldman Sachs cut its end-2026 gold target to $4,150 in early November 2026 — [GoldRepublic](https://www.goldrepublic.com/en-us/gold-price/forecast) (secondary).

### Inferences
- Model gold as two components: (i) a short-run, still-operative opportunity-cost/dollar beta (Δgold on Δreal yield and Δbroad dollar, estimated on rolling windows), and (ii) a slow "official-sector/geopolitical" drift that shifted the intercept after 2022. The 2026 crash during a hawkish Fed pivot — with central-bank buying still rising — is consistent with (i) being alive and (ii) not being a floor.
- For a macro factor, the *residual* of gold after regressing on real yields and the broad dollar is the potentially independent piece (geopolitical/de-dollarization stress). The raw gold price is now a poor real-yield proxy at the level, and a level-based gold–TIPS model fitted pre-2022 would have been badly wrong 2022–2025.
- Treat gold mainly as a regime/brief variable (debasement/geopolitics narrative) rather than an equity return predictor; no OOS evidence supports the latter.

### Gaps
- I found no reliable primary 2024 price path (only the implied ~$2,632 start of 2025); World Gold Council or LBMA data should be used for dated year-end closes.
- No peer-reviewed estimate of the post-2022 gold/real-yield beta; the 70% drop is from one unrefereed preprint.
- No evidence (either way) located on gold predicting equities OOS; the low-quality nature of several 2026 price sources means exact November lows ($3,426 vs $3,521 vs $3,665) are unresolved.

## 2. Copper/gold ratio as a growth signal and its relation to the 10Y yield (Gundlach)

### Takeaway
The copper/gold ratio is a practitioner heuristic for the cyclical direction of the 10Y yield (copper = growth, gold = haven), popularized by Gundlach. It has broken down repeatedly (2020 per Bloomberg; and structurally after 2022, because central-bank buying inflated the gold denominator). There is no published OOS evidence that it leads yields; it is largely redundant with yields, the dollar and equities.

### Cited Findings
- Gundlach (2017) uses the copper-to-gold ratio for a short-term cyclical read on the 10Y Treasury yield; a rising ratio signals higher yields and possibly inflation — [CNBC, Aug 2017](https://www.cnbc.com/2017/08/08/jeff-gundlach-obscure-chart-tells-him-yields-to-rise-stocks-to-fall.html). He frames it as one input: on the margin it should push a manager toward shorter duration than the index — [Mining.com](https://www.mining.com/web/gundlach-sees-bad-news-for-treasury-bulls-in-this-metals-ratio/).
- In 2020 the ratio broke from yields: copper rallied while gold plunged, pushing the ratio to levels that implied the 10Y should be roughly double its actual level — [Bloomberg (via BloombergQuint)](https://www.bloombergquint.com/markets/gundlach-s-favored-metals-ratio-breaks-from-yields-in-new-normal).
- CFA Institute (2023): the ratio's usefulness weakens when the dollar and Treasuries respond to other macro drivers; dollar-sensitive metrics such as the copper-gold ratio should diverge from rates given their correlation with the dollar — [CFA Institute Enterprising Investor, Mar 2023](https://rpc.cfainstitute.org/blogs/enterprising-investor/2023/is-the-copper-gold-ratio-a-leading-indicator-on-rates) (full text not retrieved; summary only).
- The ratio has also been cited as a recession signal — [Mining.com](https://www.mining.com/?p=1118504).

### Inferences
- Because gold has carried an official-sector bid since 2022 (Section 1), the ratio has a structural downward drift unrelated to growth; any use requires de-trending or replacing gold with a cleaner defensive denominator (e.g., Treasuries or JPY), or simply using copper's residual vs. the global commodity factor.
- Copper is also exposed to China credit (Section 10) and its own supply shocks; the ratio mixes China growth, US real rates and official gold demand. For a US-yield signal it adds little beyond the yield itself; for a China/EM growth signal, copper vs. the broad commodity index is likelier to be useful.

### Gaps
- Could not retrieve the CFA article's correlation/lead-lag numbers (fetch failed). No academic OOS test of the ratio leading yields was found. No 2026 reading of the ratio or 2026 Gundlach commentary was found.

## 3. Oil: supply vs demand shocks (Kilian), equity effects and structural breaks

### Takeaway
The sign of the oil–equity relationship depends on *why* oil moves: global demand shocks lift both oil and stocks, while oil-specific (precautionary) demand and supply shocks hurt stocks. Raw oil returns are therefore a mixture; the demand part is largely redundant with equities/global growth, the supply part is the genuinely independent (stagflationary) information. The oil–equity correlation is also regime-dependent: it rose sharply at the zero lower bound (late 2008–2017).

### Cited Findings
- Kilian & Park (2009, International Economic Review): the response of US real stock returns to an oil price shock differs greatly depending on whether it is driven by demand or supply; oil demand and supply shocks together explain ~22% of the long-run variation in US real stock returns; oil-specific (precautionary) demand shocks lower stock returns, while global supply shocks matter less than aggregate and oil-specific demand shocks — [EconPapers: Kilian & Park 2009](https://econpapers.repec.org/RePEc:ier:iecrev:v:50:y:2009:i:4:p:1267-1287); summary of supply-vs-demand importance — [UConn WP 2008-51](https://media.economics.uconn.edu/working/2008-51.pdf).
- Decomposition: oil price changes split into oil-supply shocks, global aggregate-demand shocks and oil-specific (precautionary, later "speculative") demand shocks — [Kilian & Park via EconPapers](https://econpapers.repec.org/RePEc:ier:iecrev:v:50:y:2009:i:4:p:1267-1287).
- Re-estimation with alternative identification: for the original 1973–2006 sample, supply shocks explain 14.1% and demand shocks 16.8% of US real stock returns — [Dallas Fed Globalization Institute WP 249 (2015)](https://www.dallasfed.org/institute/~/media/documents/institute/wpapers/2015/0249.pdf).
- Once demand effects are accounted for, there is little relationship between precautionary demand shocks and equity returns, contrary to Kilian & Park — [QUT: "Which oil shocks really matter in equity markets?"](https://eprints.qut.edu.au/128372/1/Which%20oil%20shocks%20really%20matter%20in%20equity%20markets.pdf).
- A time-varying VAR study reports the contribution of oil supply shocks to stock returns trended down from ~17% to ~5% over 1973–2012 — [RIETI DP 19-E-003](https://www.rieti.go.jp/jp/publications/dp/19e003.pdf) (attribution from search summary; not verified in full text).
- Structural break: Datta, Johannsen, Kwon & Vigfusson (AEJ: Macro 2021) find oil and equity returns moved together much more since 2008 (elevated correlation roughly late 2008–2017) and both became more responsive to macro news; a new-Keynesian model attributes this to the ZLB; similar increases appear in other ZLB countries — [Federal Reserve FEDS 2018-058](https://www.federalreserve.gov/econres/feds/oil-equities-and-the-zero-lower-bound.htm); [St. Louis Fed summary](https://www.stlouisfed.org/on-the-economy/2018/june/strange-relations-correlation-oil-equities-zero-lower-bound). Discussant Cynthia Wu questions the ZLB attribution, citing financialization and recessions as alternatives — [BIS conference discussion](https://www.bis.org/events/ccacloseconf2016/wu.pdf).
- US vs non-US production matters for the oil–US stock market link (shale era) — [ANU CAMA note](https://crawford.anu.edu.au/cama/content-centre/research/impact-oil-price-shocks-us-stock-market-note-roles-us-and-non-us-oil) (title only; findings not retrieved).

### Inferences
- For a daily/weekly factor, a structural VAR at monthly frequency is too slow; a practical proxy is to decompose daily oil returns using contemporaneous equity/copper returns (demand) and the residual (supply/precautionary). The residual is the piece most likely to add independent information about stagflation risk for bonds and equities.
- With policy rates far from zero in 2022–2026 (Fed at 3.75–4.00% and pricing hikes in late 2026, Section 1), the ZLB-era positive oil–equity correlation should not be assumed; rolling correlations and regime conditioning on the policy rate are warranted.
- All evidence here is in-sample variance decomposition, not OOS return forecasting.

### Gaps
- No OOS evidence found that identified oil shocks forecast equity or bond returns. No 2025–2026 oil price data or shock decompositions were gathered (searches focused elsewhere). Whether the NY Fed's oil price decomposition products or Baumeister–Hamilton shock series remain publicly updated was not checked.

## 4. Broad commodity indices (BCOM/GSCI), term structure (basis/backwardation), momentum and futures open interest as macro signals

### Takeaway
Commodity prices are dominated by a single global factor tied to world activity, increasingly so since the early 2000s — so a broad commodity index is mostly a growth/risk-on proxy, overlapping heavily with equities and the dollar. The more distinctive macro information lies in futures-market positioning/term structure: commodity open interest growth predicts *bond* returns and the short rate beyond standard predictors (Hong & Yogo), and carry/basis factors are priced in commodity cross-sections. Most results are in-sample.

### Cited Findings
- Delle Chiaie, Ferrara & Giannone ("Common Factors of Commodity Prices", J. Applied Econometrics 2022; ECB WP 2112/BdF WP 645, 2017): the bulk of commodity price fluctuations is well summarized by a single global factor, closely related to global economic activity, whose importance has risen since the early 2000s, especially for oil; before the 2000s fuel-specific factors (e.g., the 1986 OPEC collapse) drove oil; the factor forecasts commodity prices well, especially at short horizons — [ECB WP 2112](https://ecb.europa.eu/pub/pdf/scpwps/ecb.wp2112.bg.pdf); [Banque de France WP 645](https://publications.banque-france.fr/sites/default/files/medias/documents/wp645.pdf); [JAE via EconPapers](https://econpapers.repec.org/RePEc:wly:japmet:v:37:y:2022:i:3:p:461-476). The global factor explains a significant share of individual price moves but has limited effect on relative prices — [ECB Research Bulletin, Oct 2018](https://www.ecb.europa.eu/pub/economic-research/resbull/2018/html/ecb.rb181016.en.html).
- Bakshi, Gao & Rossi (Management Science 2019): a three-factor model (average commodity factor, carry/basis factor, momentum factor) describes the cross-section of commodity returns; no traditional macro variable satisfactorily explains momentum returns — [EconPapers](https://econpapers.repec.org/RePEc:inm:ormnsc:v:65:y:2019:i:2:p:619-641); [Maryland Smith](https://www.rhsmith.umd.edu/research/cross-section-commodity-returns). A related paper characterizes the carry factor as compensation for low returns in periods of high global equity volatility, while momentum does well in other conditions — [NBER conference paper](https://conference.nber.org/conf_papers/f89296/f89296.pdf) (as summarized).
- Basis-momentum (Boons & Prado 2019) outperforms basis and momentum in predicting commodity spot and term premiums in time series and cross-section; predictability is maturity-specific — [vLex: Basis-Momentum](https://law-journals-books.vlex.com/vid/basismomentum-855609687); [UEA commodity forecasting paper](https://ueaeprints.uea.ac.uk/66256/1/Commodity_Forecasting_JBF.pdf).
- Hong & Yogo (JFE 2012): commodity futures open interest predicts commodity returns, bond returns and short-rate movements even after controlling for known predictors; a 1-s.d. rise in commodity market interest lowers expected bond returns by 0.32%/month (highly significant), interpreted as hedging demand anticipating stronger activity and inflation; stock-market open interest has the weakest predictive evidence — [NBER w16712](https://www.nber.org/papers/W16712).

### Inferences
- A broad commodity index (BCOM/GSCI) is likely largely redundant with global equities + broad dollar for a risk-on/off factor; its marginal value is in the inflation dimension for bonds.
- Candidate independent signals for a bond-focused sub-factor: commodity open-interest growth (CFTC/exchange data, Hong & Yogo) and aggregate term structure (backwardation as inventory tightness). These need OOS validation in FinQc's own preregistration framework before use.
- Commodity momentum/carry are cross-sectional commodity strategies; their macro-timing value for equities/bonds is not established.

### Gaps
- No OOS study located that uses aggregate commodity basis or momentum to forecast equity or bond index returns. Macrosynergy/Goldman/Bridgewater public notes on commodity term structure as a macro signal were not retrieved. No 2026 BCOM/GSCI levels gathered.

## 5. Grains, food (FAO Food Price Index), fertilizer: inflation link, market value, frequency

### Takeaway
Global food prices are a monthly, slow signal whose main channel is EM inflation: pass-through to domestic CPI is roughly four times larger in emerging/developing economies than in advanced ones, and smaller where central banks are more autonomous. That makes food an independent *inflation-regime* input for EM/China policy that is not captured by US yields — but I found no evidence that FAO/grain prices predict equity or bond returns.

### Cited Findings
- FAO Food Price Index, October 2026 (released 6 Nov 2026): 133.9 points, −1.2% m/m, third consecutive monthly decline, still ~6% above a year earlier; cereals −4.5% (wheat fell after four monthly increases), sugar +6.6% (fourth straight rise, highest since Dec 2024), meat −1.2%, dairy −1.1%, vegetable oils +0.3%, rice +1.6% — [bdnews24, 6 Nov 2026](https://bdnews24.com/world/jd567gkbte); [NewKerala, Nov 2026](https://www.newkerala.com/news/a/global-food-prices-fall-12-october-as-wheat-788.htm). FAO forecasts 2026 cereal production at 2,999 Mt, the second-highest on record, below 2025's record — same sources. The November 2026 index was not yet released as of 1 Dec 2026.
- Long-run pass-through of international food prices to domestic inflation is roughly four times larger in EMDEs than in advanced economies (a 10 pp food price shock → ~0.2 pp in AEs); food weights alone do not explain the gap; countries with more autonomous central banks saw smaller CPI increases in 2008 — [IMF F&D, Gelos 2012](https://www.imf.org/external/pubs/ft/fandd/2012/12/gelos.htm).
- 2000s food price shocks hit EMs much harder than AEs, reflecting larger food shares and less-anchored expectations — [IMF WP, Furceri, Loungani, Simon & Wachter](https://www.imf.org/en/publications/wp/issues/2016/12/31/global-food-prices-and-domestic-inflation-some-cross-country-evidence-43024).
- Sub-Saharan Africa: average pass-through to domestic food prices of 32% from world food prices and 17% from exchange rates; significant in over a third of countries — [IMF WP 16/247](https://www.imf.org/external/pubs/ft/wp/2016/wp16247.pdf).
- Six EMs including China, Brazil, India and Turkey: short-term pass-through coefficients of only 0.02–0.16 — [RBI study](https://website.rbi.org.in/web/rbi/-/pass-through-of-international-food-prices-to-emerging-market-economies-a-revisit-3880).
- Small island states: larger pass-through and asymmetry (positive shocks bigger than negative) — [IMF WP 2025/138](https://www.imf.org/-/media/files/publications/wp/2025/english/wpiea2025138-print-pdf.pdf).

### Inferences
- For FinQc's A-share/HK book, global food prices matter mostly through China CPI/PBOC policy space, but the RBI estimate of small short-run pass-through for China suggests domestic drivers dominate; global grains are a second-order China inflation input.
- Food/fertilizer is a plausible *independent* inflation-shock factor (weather, war, export bans) that does not load on the US risk-on/dollar factor in the way metals do; suitable for briefs and an "EM inflation pressure" regime flag rather than a daily exposure signal.
- Publication lag matters for PIT reading: the FAO index for month m is released early in month m+1 (October 2026 released 6 Nov), so `pit.py` should lag it accordingly.

### Gaps
- No study found on FAO index or grain futures predicting equity/bond returns (in- or out-of-sample). No fertilizer-price evidence located. China CPI composition (pork cycle) vs global grains was not sourced. Daily grain futures (CBOT wheat/corn/soy) history and free sources were not verified in this session.

## 6. Shipping / real activity: Baltic Dry Index, container rates, supply-chain indices

### Takeaway
The BDI's 3-month growth rate predicted global stock, commodity and industrial-production growth in-sample over 1985–2010, but the effect fades by ~6 months and rests on fat-tailed data. Freight rates mix demand with fleet supply and disruption shocks, so they are better read as supply-chain/inflation-pressure gauges; the NY Fed GSCPI (which embeds BDI and Harpex) is a cleaner, free, monthly alternative.

### Cited Findings
- Bakshi, Panayotov & Skoulakis (2011 WP): the 3-month BDI growth rate predicts returns of a number of stock markets (conservative in-sample inference), commodity index returns and global economic activity growth — [SlideShare copy of paper](https://pt.slideshare.net/neiracar/baltic-dry-index-paper-as-predictor-of-economic-activity-and-stock-returns); data mostly May 1985–2010: 4 MSCI regional, 19 developed and 12 EM country indexes, 3 spot commodity indexes, IP for 20 countries; predictive power vanishes at 6-month horizons; tests may be unreliable given non-normal distributions — [CXO Advisory summary](https://www.cxoadvisory.com/economic-indicators/baltic-dry-index-as-return-predictor).
- Follow-up evidence on BDI predictive content — [Apergis & Payne, IJFS 2013](https://doaj.org/article/3046360408bf4b379f26bb171bb063b5); shipping investor sentiment and international stock predictability — [City, University of London paper](https://openaccess.city.ac.uk/id/eprint/15620/1/Shipping%20Investor%20Sentiment%20and%20International%20Stock%20Return%20Predictability.pdf) (findings not retrieved).
- NY Fed Global Supply Chain Pressure Index: combines the BDI, the Harpex container rate index (chosen partly for a longer sample than Drewry spot indexes), BLS air freight price indices and PMI supply-chain subcomponents (27 indicators), expressed in standard deviations from the average since 1997; BDI daily data go back to 1985, Harpex is weekly — [NY Fed press release, May 2022](https://www.newyorkfed.org/newsevents/news/research/2022/20220518); [FreightWaves](https://www.freightwaves.com/news/new-index-measures-supply-chain-pressure-and-its-really-high); [NY Fed Staff Report 1017](https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr1017.pdf).
- GSCPI was 0.41 in January 2026 (December 2025 revised 0.54) — [Trading Economics](https://tradingeconomics.com/world/supply-chain-pressure-index) (page last updated Mar 2026).
- Critique: the BDI means little to firms importing intermediate inputs (containers, not dry bulk) — [ITLN commentary](https://itln.in/new-york-fed-draws-up-new-supply-chain-index-but-does-it-capture-the-real-issues).

### Inferences
- BDI is a dry-bulk (iron ore, coal, grain) price, heavily China-steel-linked; as a growth signal it overlaps with copper/iron ore and the China credit impulse; as a stock predictor the evidence is in-sample, short-horizon and 15+ years old.
- GSCPI is the better candidate for an "inflation from supply chains" regime input (free, monthly, since 1997), but it is revised and published with a lag; store vintages.

### Gaps
- No OOS validation of BDI predictability after 2010 was found. No container-rate (Drewry WCI, SCFI) evidence or 2025–2026 freight data were gathered. GSCPI's inflation-forecasting track record was not found. BDI is licensed by the Baltic Exchange; a reliable free daily history source was not confirmed.

## 7. The US dollar (DXY vs broad trade-weighted DTWEXBGS) as a global liquidity / risk-off indicator; dollar and EM

### Takeaway
The broad dollar is the strongest-evidenced cross-asset add-on: it acts as a barometer of global risk-taking capacity (bank leverage, CIP deviations, cross-border lending), and a stronger broad dollar lowers EM growth and growth-at-risk *over and above the VIX*, via financial rather than trade channels. Use the Fed broad index rather than DXY (57.6% euro, no CNY/MXN). In late 2026 the two diverged: DXY at an 18-month high (~103) vs the broad dollar up only ~2% YTD.

### Cited Findings
- Avdjiev, Du, Koch & Shin (AER: Insights 2019): the dollar is a key barometer of risk-taking capacity in global capital markets; it is the spot dollar exchange rate that matters — [AEA](https://www.aeaweb.org/doi/10.1257/aeri.20180322); [BIS WP 695](https://www.bis.org/publ/work695.pdf). A stronger dollar coincides with larger CIP deviations and less cross-border lending — [Fed IFDP 1366](https://www.federalreserve.gov/econres/ifdp/files/ifdp1366.pdf).
- Hofmann & Park (BIS QR, Dec 2020; quarterly, 21 EMEs, 1990Q1–2019Q4): a 1 pp broad-dollar appreciation lowers cumulative EME GDP growth by >0.3 pp after one year and growth-at-risk (5th percentile) by ~0.6 pp; effects fade after ~6 quarters; investment GaR falls up to 1.6 pp; a 1-s.d. quarterly dollar move (~2.5 pp) cuts GaR by ~1.4 pp, comparable to stock volatility (−1.2) and 3-year credit growth (−1.4); small AEs only ~−0.2 pp; effect is larger where dollar debt and foreign ownership of local-currency bonds are high; dollar invoicing is not significant; other safe-haven currencies (JPY, EUR, CHF) show no similar negative effect; the broad dollar gauges risk appetite "over and above other gauges such as the VIX" — [BIS QR Dec 2020](https://www.bis.org/publ/qtrpdf/r_qt2012b.htm).
- Global risk shocks induce dollar appreciation, which amplifies their contractionary effects via tighter financial conditions — [ECB WP 2628, Georgiadis, Müller & Schumann](https://www.ecb.europa.eu//pub/pdf/scpwps/ecb.wp2628~1f46b7ba26.en.pdf).
- Post-GFC, the dollar's value is closely tied to global risk appetite and US foreign bond purchases — [Fed IFDP 1366](https://www.federalreserve.gov/econres/ifdp/files/ifdp1366.pdf).
- Lustig, Roussanov & Verdelhan (JFE 2014): a "dollar carry" strategy (long foreign basket vs USD when the basket's average forward discount is positive) is uncorrelated with high-minus-low carry yet has a higher Sharpe ratio; the average forward discount explains ~1–5% of next-month dollar basket returns, rising to ~13–15% at 12 months; adding US IP growth and consumption-growth volatility raises in-sample R² to ~23% at one year — [NBER w16427](https://www.nber.org/papers/W16427) (in-sample).
- DXY composition: euro 57.6%, yen 13.6%, pound 11.9% (euro+yen ≈71%), plus CAD, SEK, CHF; weights unchanged since 1999; excludes CNY and MXN — [InvestingLive explainer](https://investinglive.com/Education/us-dollar-index-dxy-is-a-measure-of-the-dollar-vs-six-major-foreign-currencies-20250122); [Wikipedia: U.S. Dollar Index](https://wikipedia.com/wiki/USD_Index). The Fed broad index covers 26 currencies weighted by trade — [Federal Reserve H.10 weights](https://www.federalreserve.gov/Releases/h10/weights).
- November 2026: DXY near 103 at an 18-month high, but against the wider trading-partner basket the dollar gained about half as much; the Fed broad index was up ~2% YTD through 6 Nov — [FXStreet, 11 Nov 2026](https://www.fxstreet.com/analysis/why-the-us-dollars-rally-isnt-as-strong-as-it-looks-202611111707). Another report describes the dollar as near its strongest in 22 months — [CEOWORLD](https://ceoworld.biz/2026/11/30/from-4036-to-3426-and-back-to-3700-golds-brutal-november-in-three-numbers/) (horizon discrepancy).

### Inferences
- The broad dollar (DTWEXBGS, plus its AFE/EME sub-indices) belongs in the core, not as an optional add-on: it carries information beyond VIX/equities specifically for EM and HK/China-linked assets. Its EM sub-index is especially relevant for HK equities.
- DXY is effectively a EUR/USD + JPY signal; in 2026 its divergence from the broad index means DXY overstates dollar tightening for EM. Prefer the broad index for regime labels.
- Evidence is quarterly/in-sample (growth-at-risk), not daily OOS equity-return forecasting; daily use is as a contemporaneous stress indicator, with monthly/quarterly changes as the conditioning variable.

### Gaps
- No OOS daily/weekly equity-return forecasting evidence for the broad dollar was found. Gourinchas et al. (dollar as safe haven) and Bruno & Shin (dollar and bank leverage) were not retrieved directly; the Avdjiev et al. line covers the same mechanism.

## 8. USDJPY and yen carry-trade unwinds (August 2024)

### Takeaway
Yen-funded carry is a tail-risk amplifier rather than a steady signal: in August 2024 a weak US macro print plus tighter yen funding (BoJ) triggered leveraged unwinding of currency and equity positions, with the yen carry the hardest-hit segment (~¥40tn / ~$250bn rough mid estimate, likely understated). A sharp yen appreciation is a useful *stress trigger* for a regime label.

### Cited Findings
- BIS Bulletin No 90 (Aquilina, Lombardi, Schrimpf, Sushko, 27 Aug 2024): volatility returned in early August 2024 after a negative US macro release; leveraged unwinding of equity and currency trades amplified the reaction; markets stabilized quickly; yen carry trades were hit hard; size hard to measure, rough mid estimate ¥40tn (~$250bn) going into the event, likely an underestimate; procyclical deleveraging and margin increases amplified volatility; outright dysfunction was avoided — [BIS Bulletin 90](https://www.bis.org/publ/bisbull90.htm).
- Tighter yen funding conditions were one trigger, after which the BoJ signaled caution on further hikes — [BIS QR Sept 2024, "Carry off, carry on"](https://bis.org/publ/qtrpdf/r_qt2409a.htm); hedge-fund carry exposure — [BIS QR box](https://bis.org/publ/qtrpdf/r_qt2409x.htm).
- The yen rose ~14% vs USD between 10 Jul and 5 Aug 2024 — [Schwab](https://schwab.com.sg/story/carry-trade-unwind-is-it-really-over) (secondary); a secondary source citing BIS gives yen appreciation as of 5 Aug at 6% vs 3.5% for CHF (measure/window unclear) — [globaltrading.net](https://globaltrading.net/?p=36090). The BIS warned markets remained vulnerable to further volatility spikes — [DL News](https://www.dlnews.com/articles/markets/central-bank-body-says-carry-trade-crash-far-from-over/).

### Inferences
- Monitoring variables: USDJPY rolling change/z-score, JPY vs high-yielders, US–Japan short-rate spread, and BoJ policy events. These carry information partly independent of US yields (BoJ-driven) and the broad dollar (JPY has only modest weight in DTWEXBGS but ~14% in DXY).
- Use as an event/trigger component (e.g., yen +X% in N days → de-risk flag) rather than a continuous predictor; the August 2024 episode reversed within days.

### Gaps
- Magnitudes of the Nikkei/Topix, VIX and EM FX moves in August 2024 were not retrieved from the primary PDF. No 2025–2026 USDJPY or BoJ policy data gathered. No systematic study of yen appreciation as an OOS equity drawdown predictor was found.

## 9. USDCNY/CNH and Chinese/HK equities; cross-currency basis

### Takeaway
USD/CNH has historically moved inversely with the Hang Seng, and in 2026 CNH reportedly became more tightly tied to the CSI 300 as portfolio flows broadened. The RMB is managed, so the informative component is often policy (the daily fixing vs model estimates) and exporter/capital flows rather than the level. In late 2026 the RMB was strong (USD/CNH ~6.67) with the PBOC leaning against appreciation. Cross-currency basis is theoretically linked to dollar strength but lacks free daily data.

### Cited Findings
- Moves in USD/CNH have often been inversely correlated to swings in the Hang Seng Index — [Phillip Nova](https://www.phillipnova.com.sg/market_trends/cnh-offshore-rmb-drivers-and-how-cnh-crosses-can-help-a-portfolio/) (older background piece, no figures).
- CNH became more closely tied to the CSI 300 since March 2026; portfolio flows broadened beyond equities — [Sucden Financial, July 2026](https://www.sucdenfinancial.com/media/uqkcecxi/cnh-strength-beyond-the-dollar.pdf) (fragmentary extract).
- 24 Nov 2026: USD/CNH 6.6656; offshore yuan rebounded as exporters converted year-end dollars, while the PBOC kept its fixing well above model estimates to slow yuan gains — [Vantage Markets](https://www.vantagemarkets.com/market-analysis/usdcnh-weekly-analysis/). USD/CNH ~6.708 on 13 Sep 2026 — [Vantotrade](https://vantotrade.com/forex/cny-vs-cnh-offshore-yuan/).
- Hong Kong ECM raised close to $44bn in H1 2026, the highest in five years; Hang Seng closed at 25,143 on 20 Jul 2026 — [BBN Times](https://www.bbntimes.com/companies/hong-kong-stock-exchange-hang-seng-surges-2-4-to-25-143-as-offshore-chinese-equities-lead-regional-gains).
- Research on CNY/CNH parallel markets and the onshore–offshore forward gap — [Bahaj & Reis, "The anatomy of a peg"](https://personal.lse.ac.uk/reisr/papers/99-anatomypeg.pdf); [arXiv 2605.25392 (2026)](https://arxiv.org/pdf/2605.25392); [Bayes Business School paper, "The Offshore Renminbi Exchange Rate: Microstructure and Links to the Onshore"](https://www.bayes.citystgeorges.ac.uk/__data/assets/pdf_file/0010/219988/125.-Rime-v2.pdf) (findings not retrieved).
- Cross-currency basis: a stronger dollar coincides with larger CIP deviations and less cross-border lending — [Fed IFDP 1366](https://www.federalreserve.gov/econres/ifdp/files/ifdp1366.pdf); [Avdjiev et al., AER: Insights](https://www.aeaweb.org/doi/10.1257/aeri.20180322).

### Inferences
- For the A-share/HK book, candidate China-specific FX signals: CNH–CNY spread (offshore pressure), fixing deviation from consensus/model (policy stance), and CNH vs broad dollar residual (China-specific risk). These are not captured by US yields or DXY (CNY is absent from DXY).
- Because the broad dollar's effect on EMs runs through financial channels (Section 7), CNH and the broad-dollar EME sub-index likely share a common component; orthogonalize before adding both.
- Cross-currency basis is a high-frequency dollar-funding stress gauge but largely co-moves with broad dollar strength; given no free daily data, the broad dollar is a reasonable substitute.

### Gaps
- No quantified 2026 rolling CNH–HSI or CNH–CSI300 correlation found. No 2026 Southbound/Northbound flow data gathered. No free daily cross-currency basis source identified (typically Bloomberg). Onshore CNY is on FRED (DEXCHUS); a free CNH daily history was not confirmed.

## 10. China credit impulse as a global commodity/growth driver

### Takeaway
China's credit impulse is a policy-driven global demand shock: Fed research finds Chinese credit shocks move global risk sentiment, asset prices and commodity prices more than earlier studies implied. Practitioners cite a 6–9 month lead over metals demand/global activity (some 9–12 months for global measures), but the relationship has failed in specific episodes (e.g., 2021). It is monthly and published with a lag.

### Cited Findings
- Fed IFDP 1360 builds a China credit impulse from bank loans, shadow credit and local government bonds, treated as policy-driven demand shocks; Chinese credit shocks move global risk sentiment, asset prices and commodity prices, larger than previously found spillovers — [Federal Reserve IFDP 1360](https://www.federalreserve.gov/econres/ifdp/files/ifdp1360.pdf).
- Jefferies: Chinese credit growth leads metals demand with a ~6–9 month lag — [Mining Journal](https://www.mining-journal.com/capital-markets/news/4067833/chinas-credit-growth-news-metals-demand); Saxo: China's credit pulse transmits to EM/DM economies with a 6–9 month lag — [Saxo, Apr 2019](https://www.home.saxo/en-au/content/articles/macro/chinas-stimulus-is-kicking-in-but-its-too-soon-to-call-victory-02042019); Saxo's global credit impulse leads the real economy by 9–12 months — [Saxo, Aug 2019](https://www.home.saxo/en-hk/content/articles/macro/global-credit-impulse-is-giving-signs-of-life-29082019).
- Copper has a long history of positive correlation with China credit growth — [ING](https://think.ing.com/snaps/copper-receives-a-boost-thanks-to-strong-credit-growth-from-china/). "Prices peak when credit peaks" (Mysteel); Citi cited a lag between peak credit and peak demand; Macquarie's Larry Hu: the inflection of industrial metal prices often coincides with China's credit cycle but need not every time — [Engineering News, May 2021](https://www.engineeringnews.co.za/article/first-warning-sign-in-the-global-commodity-boom-flashes-in-china-2021-05-24).
- 2021 breakdown: the impulse had signaled turns in the global economic pulse "like clockwork", but commodity prices kept rising despite China's policy restraint — [Investing.com, 2021](https://investing.com/analysis/chart-of-the-week-china-credit-impulse-and-the-global-pmi-200598648).

### Inferences
- For FinQc, a China credit impulse (from TSF data, which Tushare-type sources carry) is likely the most useful *leading* commodity/EM-growth input, and it is largely independent of US yields/dollar at the source (Chinese policy). It should be lagged by its publication delay in `pit.py` and evaluated OOS at 3–12 month horizons on metals, HK and A-share returns.
- The 2021 failure and the post-2022 shift in China's credit mix (local government bonds vs property) suggest using a broad definition (incl. government bonds, as in IFDP 1360) and allowing for structural breaks.

### Gaps
- No 2025–2026 credit impulse readings or recent lead-lag estimates found; lag estimates (6–12 months) come from 2017–2021 sell-side commentary, not OOS tests. TSF publication timing was not sourced.

## 11. Redundancy: common factor structure across commodities, FX and risk assets; which signals carry independent information

### Takeaway
A large share of commodity and FX variation loads on a common global "risk/activity/dollar" factor: one factor explains ~20–25% of variance across world risky assets (correlated with VIX, driven partly by US monetary policy), and a single global factor explains the bulk of commodity price fluctuations. So broad commodities, copper, copper/gold and DXY are mostly redundant with a core of US equities + yields + broad dollar. The pieces with documented independent content are: the broad dollar beyond VIX (for EM), commodity futures open interest for bond returns, oil supply/precautionary shocks (opposite equity sign to demand shocks), food/fertilizer for EM inflation, yen-funding stress (BoJ-driven), China credit (China policy-driven), and gold's post-2022 official-sector residual.

### Cited Findings
- Miranda-Agrippino & Rey: a single global factor in international risky asset prices explains ~20% of variance (later versions ~25%) and is highly correlated with risk-appetite measures such as VIX — [NBER w21722](https://www.nber.org/system/files/working_papers/w21722/w21722.pdf); [LBS summary](https://www.london.edu/faculty-and-research/academic-research/w/world-asset-markets-and-the-global-financial-cycle). Commodity prices contract, with a delay but significantly, after US monetary tightening — [Miranda-Agrippino, Nenova & Rey (NBER conference paper)](https://conference.nber.org/conf_papers/f104426/f104426.pdf); the global financial cycle factor plays a role in the global trade and commodity cycle — [CEPR DP16580](https://repec.cepr.org/repec/cpr/ceprdp/DP16580.pdf).
- Commodity prices: the bulk of fluctuations is captured by a single global factor tied to world activity, more so since the 2000s — [Delle Chiaie, Ferrara & Giannone (BdF WP 645)](https://publications.banque-france.fr/sites/default/files/medias/documents/wp645.pdf).
- The broad dollar measures risk appetite over and above VIX for EM growth-at-risk, and other safe-haven currencies do not have the same effect — [BIS QR Dec 2020](https://www.bis.org/publ/qtrpdf/r_qt2012b.htm).
- Commodity open interest predicts bond returns and short rates after controlling for other known predictors — [Hong & Yogo, NBER w16712](https://www.nber.org/papers/W16712).
- Oil supply vs demand shocks have different equity effects; demand + supply shocks explain ~22% of long-run US real stock return variation — [Kilian & Park 2009](https://econpapers.repec.org/RePEc:ier:iecrev:v:50:y:2009:i:4:p:1267-1287); oil–equity correlation is regime-dependent (ZLB) — [Datta et al., FEDS 2018-058](https://www.federalreserve.gov/econres/feds/oil-equities-and-the-zero-lower-bound.htm).
- Food price pass-through to CPI is ~4× larger in EMDEs — [IMF F&D 2012](https://www.imf.org/external/pubs/ft/fandd/2012/12/gelos.htm).
- Gold's post-2022 drivers (official purchases, sanctions, geopolitical risk) are distinct from real yields — [ECB IRE 2025](https://www.ecb.europa.eu/press/other-publications/ire/html/ecb.ire202506.en.html); [Ali SSRN preprint](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7237438).
- Dollar carry (average forward discount) returns are uncorrelated with standard carry — [Lustig, Roussanov & Verdelhan](https://www.nber.org/papers/W16427).

### Inferences
- Recommended architecture: (a) core = US equity index, 2Y/10Y nominal, 10Y real (DFII10), breakevens, Fed funds/expected path, broad dollar (DTWEXBGS and EME sub-index); (b) estimate a first principal component ("global risk/dollar") across core + broad commodities + metals + EM FX; (c) add only the *orthogonalized residuals* of: oil (supply/precautionary component), gold (vs real yield + dollar), food/fertilizer (monthly, EM-inflation flag), USDJPY (stress trigger), CNH (fixing deviation/CNH–CNY spread), China credit impulse (monthly lead), commodity open interest (bond sub-signal). Each residual must earn its place via preregistered OOS tests and DSR/PBO per FinQc rules.
- Likely redundant once the core is in place: BCOM/GSCI level, copper/gold ratio, DXY, BDI.
- Regime dependence is pervasive (ZLB oil–equity correlation; 2022 gold break; 2021 China credit failure; 2020 copper/gold break), so rolling-window loadings and explicit break tests are needed; full-sample correlations will overstate stability.
- Nearly all evidence above is in-sample; the only explicit forecasting claims are Delle Chiaie et al. (commodity prices, short horizons) and Hong & Yogo (controls for known predictors; still in-sample regressions). Expect OOS decay.

### Gaps
- No single study estimates the joint factor structure of exactly this set (gold, copper, oil, grains, BDI, DXY/broad dollar, JPY, CNH) against US yields and equities; Macrosynergy, Bridgewater, Variant Perception and Goldman public analyses on redundancy were not retrieved. This is a natural first FinQc empirical exercise (PCA + incremental OOS R² on the user's own data).

## 12. Free daily data sources and history length

### Takeaway
Nearly all core and FX series are free and daily on FRED (most from 1962–2006); commodities are patchier: oil is daily on FRED, gold and copper daily require exchange/other sources (LBMA gold is no longer on FRED to my knowledge), and food, World Bank Pink Sheet, IMF commodity prices, GSCPI and China credit are monthly. Licensing (Baltic Exchange, LBMA, LME) is the main constraint.

### Cited Findings
- BDI daily data back to 1985; Harpex weekly; GSCPI monthly since 1997 — [NY Fed SR 1017](https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr1017.pdf); [FreightWaves](https://www.freightwaves.com/news/new-index-measures-supply-chain-pressure-and-its-really-high).
- FAO Food Price Index is monthly, released early the following month (October 2026 index released 6 Nov 2026) — [bdnews24](https://bdnews24.com/world/jd567gkbte).
- Fed broad dollar index (26 currencies, trade-weighted) and weights — [Federal Reserve H.10](https://www.federalreserve.gov/Releases/h10/weights).
- Series codes and start dates below are from FRED/provider metadata as I know it and were **not re-fetched in this session — verify at ingestion**:
  - US yields/policy: DGS10 (10Y nominal, daily, 1962), DGS2 (1976), DFII10 (10Y TIPS real yield, daily, 2003), T10YIE (10Y breakeven, daily, 2003), DFF (effective fed funds, daily, 1954) — [FRED DFII10](https://fred.stlouisfed.org/series/DFII10).
  - Dollar: DTWEXBGS (nominal broad dollar, daily, Jan 2006), DTWEXAFEGS (vs advanced foreign economies), DTWEXEMEGS (vs EMEs), same start; older broad index discontinued — [FRED DTWEXBGS](https://fred.stlouisfed.org/series/DTWEXBGS).
  - FX: DEXJPUS (JPY/USD, daily, 1971), DEXCHUS (onshore CNY/USD, daily, 1981) — [FRED DEXJPUS](https://fred.stlouisfed.org/series/DEXJPUS).
  - Oil/gas: DCOILWTICO (WTI spot, daily, 1986), DCOILBRENTEU (Brent, daily, 1987), DHHNGSP (Henry Hub, daily, 1997) — [FRED DCOILWTICO](https://fred.stlouisfed.org/series/DCOILWTICO).
  - Monthly commodities: World Bank Pink Sheet (CMO historical data, monthly from 1960, incl. gold, copper, wheat, maize, soybeans, fertilizers); IMF Primary Commodity Prices (monthly, e.g., FRED PCOPPUSDM copper); FAO FFPI (monthly from 1990, 2014–16 = 100) — [World Bank Commodity Markets](https://www.worldbank.org/en/research/commodity-markets); [FAO FFPI](https://www.fao.org/worldfoodsituation/foodpricesindex/en/).

### Inferences
- For daily gold, copper and grains, the practical free route is futures settlement data (COMEX GC/HG, CBOT ZW/ZC/ZS) or Chinese futures (SHFE gold/copper, DCE soybeans/iron ore) via Tushare, which FinQc already uses for A-shares; this also gives China-local commodity signals with A-share-aligned trading calendars.
- Monthly series (FAO, Pink Sheet, GSCPI, China TSF) must be stored as vintages with `available_date` and read through `pit.py`, consistent with the existing macro vintage design.

### Gaps
- Start dates above need verification against FRED. LBMA gold removal from FRED (believed ~2022, licensing) not confirmed this session. No free daily sources confirmed for BDI, CNH, LME copper or cross-currency basis. China TSF/credit impulse source and release calendar not verified.
