# Institutional frameworks that split macro into separate blocks / factors (as of 2 Dec 2026)

Scope: how sell-side banks, buy-side managers and index/risk vendors decompose macro monitoring into modules, which indicators go in each, how blocks are scored and used, and whether separate blocks beat one composite. Not repeated here (see `docs/global-macro/`): Goldman FCI and Fed FCI-G construction, NFCI, the basic Merrill Investment Clock, Macrosynergy/JPMaQS principles, Welch–Goyal evidence.

Source caveat: many primary PDFs (AQR, Two Sigma, Goldman, Macrosynergy) returned 403/404 or unparseable binary to automated fetch during this round. Where a finding rests on a search-engine summary or a secondary write-up rather than the primary document, it is marked "(secondary)" or "(search summary)". Sell-side notes are paywalled; component lists for GS/BofA/Citi/MS indicators come from press coverage and are flagged as such.

---

## 1. Buy-side and vendor macro factor models: what are the blocks, how are they defined, which tradable proxies?

### Takeaway
Every documented institutional macro factor model is modular, not a single composite. The blocks almost always include (a) equity/growth, (b) rates (often split into real rates and inflation), (c) credit, (d) commodities, then secondary blocks such as EM, FX and liquidity. They are built from tradable asset returns in a strict hierarchy: secondary factors are residualized against the core ones. Gold is never a top-level factor; it sits inside "commodities" or a residual. AQR's macro momentum / Economic Trend is the one framework that uses economic data rather than asset returns. It keeps five themes separate and maps each to each asset class with its own sign.

### Cited Findings

**BlackRock (macro factors, Aladdin / Factor-Based Strategies)**
- A 2017 Journal of Portfolio Management paper by BlackRock researchers defines six macro factors: economic growth, real rates, inflation, credit, emerging markets and commodity, following Greenberg, Babu & Ang (2016) — (search summary of BlackRock/JPM paper) [BlackRock "Total portfolio factor, not just asset allocation" reprint](https://www.top1000funds.com/wp-content/uploads/2017/10/Total-portfolio-factor-not-just-asset-allocation-2.pdf)
- Same paper: economic growth is the primary risk driver for global equities; real rates and inflation are the main contributors to global aggregate bond risk. Factor mapping is constrained, so a government bond loads only on real rates and inflation, never on growth — (search summary) [same source](https://www.top1000funds.com/wp-content/uploads/2017/10/Total-portfolio-factor-not-just-asset-allocation-2.pdf)
- A later BlackRock factor-investing page lists a different six: economic growth, credit, emerging markets, liquidity, real rates and inflation. Commodities drop out and liquidity is added — (search summary) [BlackRock Market Advantage](https://www.blackrock.com/institutions/en-zz/strategies/factor-based-investing/market-advantage)
- Exact proxy definitions (for example which index represents "real rates" or "liquidity") were not retrievable. The Aladdin Risk product page describes factor-level exposure analysis but does not define the factors — [Aladdin Risk](https://www.blackrock.com/aladdin/platforms/products/aladdin-risk)

**Two Sigma Factor Lens (Venn)**
- The original 2018 lens had 8 factors split into Core Macro and Secondary Macro. A June 2022 revision added 10 more in two new groups (Macro Styles, Equity Styles), for 18 in total — [Two Sigma, "Revisiting the Two Sigma Factor Lens", 13 Jun 2022](https://www.twosigma.com/articles/revisiting-the-two-sigma-factor-lens)
- Core Macro = Equity, Interest Rates, Credit, Commodities. Secondary Macro = Emerging Markets, Foreign Currency, Local Inflation, each residualized against the four core factors — (search summary of Venn docs) [Venn help: factors in the lens](https://help.venn.twosigma.com/en/articles/1075609-what-are-the-factors-within-the-two-sigma-factor-lens); [Venn factor lens update](https://www.venn.twosigma.com/resources/factor-lens-update)
- "Local Inflation" is described as the value of a pure inflation hedge beyond what is entangled with higher-tier factors. "Emerging Markets" is the sovereign and economic risk of EM relative to DM — (search summary) [Venn help](https://help.venn.twosigma.com/en/articles/1075609-what-are-the-factors-within-the-two-sigma-factor-lens)
- Within the core, the 2018 paper places Equity and Interest Rates on top and residualizes Credit and Commodities against them (previous round, from the 2018 PDF) — [Two Sigma 2018](https://www.twosigma.com/wp-content/uploads/Introducing-the-Two-Sigma-Factor-Lens.10.18.pdf)
- A Venn monthly report title ("Active Factors Beyond Tier 1 Macro", Nov 2025) shows the tiered presentation is still current — [Venn Nov 2025 report](https://www.venn.twosigma.com/insights/active-factors-beyond-tier-1-macro-november-2025-performance-report)

**MSCI Multi-Asset Class (MAC) Factor Model**
- Four tiers of increasing granularity. Tier 1 has about 9 factor groups (strategic allocation, board reporting), Tier 2 has 25 factors, Tier 3 has 70+ (regional and sector tactical), Tier 4 has about 3,000 (country level). Each tier is offered at short to long horizons (MAC.S … MAC.L) — [MSCI MAC factsheet](https://www.msci.com/documents/1296102/11854897/MSCI-MAC-Factor-Model-Factsheet.pdf); [Tier 1 factsheet](https://www.msci.com/documents/1296102/11854897/MSCI_MAC_Factor_Model_Tier1_Factsheet_July+2020.pdf/2bc1bf5d-f97d-0bbe-f7d5-5ace0d10ece9)
- The Tier 2 factsheet documents sign conventions for the rates, inflation and credit factors, which shows these are separate blocks — (search summary) [Tier 2 factsheet](https://www.msci.com:443/documents/1296102/11854897/MSCI_MAC_Factor_Model_Tier2_Factsheet_July+2020.pdf/b2ef0a59-d546-bd50-0947-a2d052dc924d)
- A 2019 MSCI paper combines traditional beta factors (equity, rates, commodities) with systematic strategy factors (value, momentum, carry) and maps factor targets to asset weights — [MSCI Research Insight, "Factor allocation to asset allocation"](https://www.msci.com/downloads/web/msci-com/research-and-insights/paper/factor-allocation-to-asset-allocation/Research-Insight-Factor-allocation-to-asset-allocation.pdf)
- The exact Tier 1 factor names were not extracted (factsheet PDFs not parseable in this session). Unverified recollection, not confirmed here: Tier 1 includes Equity, Interest Rate, Credit, Commodity, FX, Inflation and alternatives/private blocks.

**AQR: Macro Momentum (Brooks 2017) and Economic Trend (Brooks, Feilbogen, Ooi & Akant 2023/2024)**
- Macro momentum: go long assets whose fundamental macro trends are improving and short those whose trends are deteriorating. Claimed low correlation to traditional assets and diversification in equity bear markets and rising-yield environments — [AQR, "A Half Century of Macro Momentum", J. Brooks, 10 Aug 2017](https://www.aqr.com/library/aqr-publications/a-half-century-of-macro-momentum)
- Economic Trend uses five themes, each a 12-month change (secondary): growth = change in GDP growth forecasts; inflation = change in CPI inflation forecasts; international trade = local currency spot change against an export-weighted basket; monetary policy = change in 2-year yields; risk aversion = equal-weighted trailing equity return plus credit-spread change — [CXO Advisory summary, 6 Mar 2024](https://cxoadvisory.com/economic-indicators/economic-trend-following); [AQR Economic Trend whitepaper (search excerpt)](https://www.Aqr.Com/-/media/AQR/Documents/Whitepapers/Economic-Trend_.pdf?sc_lang=en)
- Asset-class-specific signs, as given by CXO (secondary). Each theme is mapped separately per asset class:
  - Equities: growth +, inflation −, trade +, monetary policy (rising yields) −, risk sentiment +
  - Bonds: growth −, inflation −, trade −, monetary policy −, risk sentiment −
  - Currencies: growth +, inflation +, trade −, monetary policy +, risk sentiment +
  - Commodities: growth +, inflation +, trade −, monetary policy −, risk sentiment +
  — [CXO Advisory](https://cxoadvisory.com/economic-indicators/economic-trend-following)
- Universe 1970–2022: 15 equity futures, 9 bond futures, 7 interest-rate futures, 8 currency forwards and 20 commodity futures. Portfolios are built per asset class and per fundamental, then combined with equal risk weights at a 10% vol target. Headline gross Sharpe is 1.1 for Economic Trend vs 1.4 for price trend (1/3/12-month returns) — [CXO Advisory](https://cxoadvisory.com/economic-indicators/economic-trend-following)
- AQR reports that Economic Trend delivers attractive risk-adjusted returns across asset classes, has low correlation to traditional markets and performs strongly in equity and bond drawdowns. A strategy combining price and economic trend beats either alone — [AQR whitepaper excerpt](https://www.Aqr.Com/-/media/AQR/Documents/Whitepapers/Economic-Trend_.pdf?sc_lang=en); (secondary) [IBKR Campus / Alpha Architect summary](https://www.interactivebrokers.com/campus/ibkr-quant-news/economic-momentum/)
- Paper dating differs across sources: an AQR whitepaper (Apr 2023) and journal/SSRN versions (Jan–Feb 2024) — [search result set](https://www.interactivebrokers.com/campus/?p=204618)

**AQR: macro sensitivities (Ilmanen, Maloney & Ross, JPM Spring 2014)**
- Tests asset classes and style premia against five environments: growth, inflation, real yields, volatility and illiquidity. Growth = CFNAI plus industrial production surprise; inflation = YoY inflation plus CPI surprise. Finding: style premia carry much less macro exposure than asset classes, and diversification across return sources reduces macro risk — (search summary) [AQR, "Exploring Macroeconomic Sensitivities"](https://www.aqr.com/Insights/Research/Journal-Article/Exploring-Macroeconomic-Sensitivities)
- AQR notes the practical problem: macro factors are not directly investable — (search summary) [Exploring Macroeconomic Sensitivities Supplement](https://www.aqr.com/insights/research/journal-article/exploring-macroeconomic-sensitivities-supplement)

**Bridgewater**
- All Weather is built on four environments: growth rising or falling, crossed with inflation rising or falling, with risk balanced across them — [Bridgewater, "The All Weather Story"](https://www.bridgewater.com/research-and-insights/the-all-weather-story)
- Bridgewater publishes "liquidity" as a separate theme in its own research, for example "The Liquidity Hole Is Expanding" (2022) — [Bridgewater](https://bridgewater.com/research-and-insights/the-liquidity-hole-is-expanding)
- Its September 2025 paper argues the negative stock-bond correlation of recent decades was the exception rather than the rule — [Bridgewater, "A New Era of Higher Inflation Risks", Sep 2025](https://www.bridgewater.com/research-and-insights/a-new-era-of-higher-inflation-risks)

**Man Group**
- Man's "Fire & Ice" framework uses inflation level and direction to define four regimes (Inflation, Disinflation, Deflation, Reflation). The stock-bond correlation is broadly positive in the high-inflation regimes and negative in the low-inflation ones. It was tested on UK data back to 1764 — [Man Group, "The inflation diversification problem"](https://www.man.com/insights/inflation-diversification-problem)
- Rule of thumb: the stock-bond correlation flips positive when inflation is sticky above about 2.5–3%. Man's May 2025 "secular reflation" view uses smoothed inflation above 3% and smoothed stock-bond correlation above +0.2 as regime flags — [Man Group](https://www.man.com/insights/inflation-diversification-problem); [Man, "What would inflation do to risk assets"](https://www.man.com/insights/what-would-inflation-do-to-risk-assets)

### Inferences
- The convergent institutional template is modular: **growth/equity | rates (real + inflation) | credit | commodities | secondary (EM, FX, liquidity, local inflation)**. This supports the user's split. One difference: institutions put **FX under rates/money only as a secondary, residualized factor**, and none promotes gold to a top-level factor.
- The hierarchy and residualization (Two Sigma, BlackRock's mapping constraints) is the key design idea to borrow. Define the money/rates/FX block first. Then define the equity block's *residual* sentiment or valuation after removing the rates block, so the blocks do not double-count the common risk-off factor.
- AQR Economic Trend is the closest published analogue to "separate blocks, asset-specific signs". It shows the same theme (for example rising short yields) has opposite implications for bonds, equities and FX, which a single composite cannot express.

### Gaps
- Exact BlackRock factor proxies (especially "liquidity") and the 2016 Greenberg–Babu–Ang construction were not retrieved.
- The full list and proxies of Two Sigma's 18 factors could not be confirmed from a primary page in this session (Venn pages failed to load; the 2018 PDF was unparseable).
- No public documentation found for PIMCO's or GMO's macro block structure. Man AHL's macro factor models beyond the inflation-regime research were not found.
- AQR Economic Trend per-theme and per-asset-class Sharpe ratios, correlation to price trend and 2022 result were behind paywalls or unparsed PDFs.

---

## 2. Sell-side indicator suites: which blocks do the banks keep separate?

### Takeaway
Banks run **parallel, separately branded gauges**, not one master index. A typical set is (i) a fundamentals or cycle gauge (growth, unemployment, inflation, curve, valuation), (ii) a sentiment, risk-appetite or positioning gauge (cross-asset, mostly equity-centric), (iii) an activity nowcast and economic surprise index, (iv) a financial conditions index (rates + FX + credit + equity), and (v) separate commodity and gold models. Goldman explicitly pairs a fundamentals gauge (Bull/Bear) with a sentiment gauge (Risk Appetite). BofA, Citi and DB run sentiment and positioning gauges that are explicitly contrarian. Methodologies are proprietary; component lists below come from press coverage.

### Cited Findings

**Goldman Sachs**
- Goldman's own bear-market report describes the **Bull/Bear Market Indicator (GSBLBR)** as fundamentals-based and the **Risk Appetite Indicator (GSRAII)** as sentiment-based, used together to identify inflection points — (search summary of GS page; direct fetch 403) [GS, "Bear Repair: the bumpy road to recovery"](https://www.goldmansachs.com/insights/goldman-sachs-research/bear-repair-the-bumpy-road-to-recovery)
- GSBLBR inputs (secondary): equity valuation, growth momentum (ISM), unemployment, core inflation and yield-curve slope. In Sep 2018 it was at its highest since 1969 — [Bloomberg, 10 Sep 2018](https://www.bloomberg.com/news/articles/2018-09-10/goldman-bear-market-risk-indicator-at-highest-since-1969-chart)
- GSRAII: a reading of 1.09 was reported as the highest since 2021; downside risk is said to rise below 0 — (secondary) [StreetInsider](https://www.streetinsider.com/Basic+Content/Goldmans+Risk+Appetite+Indicator+at+highest+levels+since+2021/25896194.html). An unofficial open-source proxy uses 4 equally weighted z-scores: VIX, SPY/IEF, oil/gold and HY spreads. It admits the real index includes undisclosed proprietary inputs — [TradingView proxy (unofficial)](https://id.tradingview.com/script/KEPvkE6t-Goldman-Sachs-Risk-Appetite-Proxy/). Unverified recollection: GS describes RAI as a cross-asset factor of about 25–30 equity, rates, credit and commodity series. Not confirmed on a primary source here.
- **Current Activity Indicator (CAI)**: a real-time gauge of sequential growth from 50+ indicators (manufacturing, construction, services, labour), split into hard and soft contributions; the global CAI is PPP-weighted — (secondary) [SentimenTrader](https://sentimentrader.com/blog/what-im-looking-at-momentum-macd-medium-term-risk-levels-gs-current-activity-indicator); [GS report via search](https://www.goldmansachs.com/intelligence/pages/currency-wars-f/report.pdf)
- No public methodology for GS's "MAP" surprise scores was found.

**Morgan Stanley**
- **US Cycle Indicator**: a composite of about 10 components spanning macro, credit and corporate aggression (unemployment, 2s10s curve, M&A, real-estate loans, etc.). It classifies four phases: repair, recovery, expansion, downturn — (secondary) [Business Insider India, 2019](https://businessinsider.in/morgan-stanleys-recession-dashboard-is-flashing-a-signal-its-never-shown-before-and-the-firm-has-put-together-a-game-plan-to-avoid-the-losses-to-come/articleshow/68676563.cms); [ii.co.uk](https://ii.co.uk/analysis-commentary/morgan-stanleys-cycle-model-flashing-downturn-ii527055)
- Phase-change rule (one secondary source): more than 60% of components must improve vs six months earlier, sustained for three months — [Finimize](https://finimize.com/content/morgan-stanleys-cycle-model-is-flashing-downturn) (unverified on primary)
- No source describing an "MSRI" (MS risk indicator) was found; it is unverified whether this name exists publicly.

**BofA (Hartnett)**
- **Bull & Bear Indicator** (0–10, contrarian; above 8 = sell signal, below 2 = buy signal). Inputs per secondary sources: hedge fund positioning, equity and bond fund flows, global equity breadth, credit spreads/HY flows and FMS cash levels — [Investing.com](https://www.investing.com/news/stock-market-news/bofas-hartnett-sees-markets-at-extreme-optimism-issues-sell-signal-4475325); [Fortune, 19 Dec 2025](https://fortune.com/2025/12/19/stocks-bank-of-america-warns-contrarian-sell-signal/)
- **FMS cash rule**: FMS cash at or below 4.0% triggers a contrarian sell signal (secondary). Reported readings in 2025–2026 conflict across sources (8.5, 9.7, 7.4), so the current level is unverified — [valueaddvc blog](https://valueaddvc.com/blog/bofa-bull-bear-indicator-at-97-the-sell-signal-vs-what-markets-did-next); [Fortune](https://fortune.com/2025/12/19/stocks-bank-of-america-warns-contrarian-sell-signal/)
- **Flow Show**: weekly EPFR-based flows reported **separately by asset class**: stocks, bonds, cash (money market), gold and crypto — [Newsquawk headline](https://www.newsquawk.com/headlines/bofa-weekly-flow-data-shows-usd-562bln-into-stocks-usd-154bln-into-bonds-usd-34bln-into-cash-usd-05bln-out-of-crypto-usd-17bln-out-of-gold); [BofA Flow Show sample PDF (2023)](https://advisoranalyst.com/wp-content/uploads/2023/07/bofa-hartnett-the-flow-show-overshoots-xxx-soft-landings-20230727.pdf)

**Citi**
- **Panic/Euphoria model** (equity sentiment only, contrarian). Inputs (secondary, 2013–2020): NYSE short interest, margin debt, Nasdaq/NYSE volume, Investors Intelligence and AAII surveys, retail money funds, put/call ratios, put-vs-call premia, commodity prices (CRB) and gasoline prices. Below the "panic" line implied about a 90% probability of higher stocks in 6 months (Levkovich, 2013); euphoria implied about 83% odds of 12-month losses — [Business Insider India 2013](https://businessinsider.in/citi-we-see-a-clear-warning-sign-of-substantial-complacency/articleshow/25238293.cms); [SentimenTrader](https://sentimentrader.com/indicators/panic-euphoria-model)
- SentimenTrader found its replica did not always match Citi's published reading, implying undisclosed weights — [SentimenTrader 2020](https://sentimentrader.com/blog/moving-beyond-optimism-to-euphoria)
- **Citi Economic Surprise Index**: data releases vs Bloomberg survey medians, scaled by historical standard deviation, weighted by each release's high-frequency spot-FX impact, with time decay over a rolling 3-month window. The 45-day half-life is unverified — (secondary) [globalinvesting guide](https://globalinvesting.github.io/guide-economic-surprises.html); [Business Insider India](https://businessinsider.in/the-state-of-the-world-as-seen-through-citis-economic-surprise-indices/articleshow/27867628.cms); [Citi market insights, Nov 2025](https://marketinsights.citi.com/Market-Commentary/Weekly-Market-Update/Welcome-Back-US-Economic-Data.html)

**JPMorgan**
- The Global Markets Strategy team (Panigirtzoglou) runs a **cross-asset positioning** analysis per asset class: equities, bonds and commodities, by investor type (non-bank aggregate, momentum/CTA traders). It uses the beta of MSCI ACWI returns to economic news as an indirect positioning measure. Example (Sep 2024): equity positioning elevated, bonds somewhat long, commodities depressed — (search summary of JPM open research PDF) [JPM research](https://markets.jpmorgan.com/research/open/url/t59R6MoBP2SZHRv6fM0I6dhRYW4EtqwIimtjL1JKg8Huqft0SeA-tUEWpYQ_Y4JgT1hhH0XIQJ5-OJMOZjt85WBMFct9jNAzrX2tFvzL_aBuzuLCKikGjxNZlOqIP9qw?forcePdf=1)
- JPM notes also refer to a "financial conditions impulse" proxy and a bond-flow proxy adjusted for unrealized gains — (search summary) [JPM research](https://markets.jpmorgan.com/research/open/url/t59R6MoBP2SjtD8MX15ke-Hx7VrkwBDz0d4BlG2HYFUdAey48oy7Fjw1j_4HFBucYpK7iM2Q8ixpgDBIV49LaNXkxiMj0NTX?forcePdf=1)
- No public construction of a JPM "global liquidity" index was found.

**Deutsche Bank**
- **Consolidated equity positioning**: a z-score plus percentile combining discretionary and systematic (CTA, vol-control, risk parity) positioning. Feb 2025: aggregate −0.45 sd (23rd pct), systematic −0.77 (18th pct). June 2026: about +0.05 sd (42nd pct), CTA equity exposure at the 63rd pct, copper CTA longs at the 94th pct — (secondary reposts of DB research) [Tickmill Feb 2025](https://try.tickmill.com/blog/institutional-insights-deutsche-bank-investor-flows-positioning-020625); [Tickmill Jun 2026](https://www.tickmill.com/blog/institutional-insights-deutsche-bank-flows-positioning-22626)

**UBS, Barclays, Nomura**
- No reliable public description of block structure was found. The Nomura CTA model (McElligott) and Barclays equity positioning indicator did not surface in searches.

### Inferences
- Sell-side practice splits along **function**: a fundamental/cycle block, a sentiment/positioning block (contrarian), an activity/surprise block and a financial conditions block (rates + FX + credit + equity). Positioning and flow gauges are almost always **reported per asset class** (BofA Flow Show: stocks/bonds/cash/gold/crypto; JPM and DB positioning by asset class), even when a headline composite exists.
- The sentiment gauges (BofA B&B, Citi P/E, GS RAI) are **equity-centric and contrarian at extremes**, while the cycle gauges are directional. Mixing contrarian and directional signals in one composite would cancel information, which is an argument for keeping an "equity sentiment" block separate from a "money/rates" block.
- Several sentiment composites include commodity or gold ratios (oil/gold in the RAI proxy, CRB and gasoline in Citi P/E). The user's gold module should avoid feeding the same gold series into the equity sentiment block, or the two will double-count.

### Gaps
- No primary methodology for GS RAI, GSBLBR, MAP, MS Cycle Indicator, BofA B&B or Citi P/E. All component lists are secondary and possibly dated (2013–2019 press).
- No published out-of-sample hit rates from the banks themselves, except anecdotal Citi probabilities (2013) and BofA claims in press.

---

## 3. Is there a dedicated "monetary conditions" block (rates + FX + money) kept separate from equity conditions?

### Takeaway
Yes, historically. The Bank of Canada's Monetary Conditions Index (MCI) combined only a short-term interest rate and the exchange rate. Several central banks used MCIs in the 1990s, but the Bank of Canada stopped using it for policy and discontinued it at end-2006 because of construction and interpretation problems. Modern practice folds rates and FX into broader FCIs that also include equity and credit. The user's "money/rates/FX" block is therefore closer to the old MCI (plus credit and dollar funding) than to the GS FCI. Institutional factor models (Two Sigma, BlackRock, MSCI) keep rates, inflation and FX as distinct factors from equity.

### Cited Findings
- The MCI measured the ease or tightness of monetary conditions relative to a base period. It captured policy transmission through both interest rates and the exchange rate as a weighted average of changes in the two, with weights reflecting each component's effect on aggregate demand — [Bank of Canada archived MCI page (2006)](https://bac-lac.wayback.archive-it.org/web/20061206230206/http://www.bankofcanada.ca/en/rates/mci2.html); [BoC topic page](https://bankofcanada.ca/topic/monetary-conditions-index)
- The Bank of Canada discontinued the MCI and C-6 index effective 31 Dec 2006 and said it had not used the MCI as a policy input "for some time". The commonly cited 3:1 rate:FX weight is **not verified** in sources found this round — [BoC archived page](https://bac-lac.wayback.archive-it.org/web/20061206230206/http://www.bankofcanada.ca/en/rates/mci2.html)
- An analysis attributes the move away from the MCI mainly to problems with its construction and interpretation — (search summary) [uOttawa thesis](https://ruor.uottawa.ca/items/bcc96b1f-820d-4ba8-9575-0c02438322ec)
- BIS conference paper on MCIs (1990s central bank usage) — [BIS confp06i](https://www.bis.org/publ/confp06i.pdf) (not read in full)
- Bank of Canada later published a US FCI under the same topic tag, a sign that FCIs superseded MCIs — [BoC "A Financial Conditions Index for the United States"](https://bankofcanada.ca/topic/monetary-conditions-index)
- In GS-style FCIs, equities (about 5% weight) drive much of the movement because of their volatility (previous round). This is an argument for **excluding** equity from a money/rates block if the goal is a pure monetary signal — [BIS QR Dec 2018](https://www.bis.org/publ/qtrpdf/r_qt1812s.htm)
- BlackRock's 2026 fall outlook frames liquidity through **real front-end policy rates**: low real short rates supply liquidity and keep financial conditions loose. It treats real policy rates (US, China) as a block distinct from its equity views — [BlackRock Multi-Asset Fall Macro Outlook 2026](https://www.blackrock.com/us/financial-professionals/insights/fall-macro-2026)

### Inferences
- A modern "money/rates/FX" block would revive the MCI idea (real short rate + trade-weighted FX) and add term premium/curve, credit spreads and dollar-funding stress (cross-currency basis, covered in `global_liquidity_measures.md`). It should exclude equity prices, so the block is not contaminated by the equity risk factor that dominates FCIs.
- The MCI's failure mode is worth remembering: fixed weights broke when the source of FX moves changed (terms-of-trade vs portfolio flows). April 2025, when the dollar fell together with Treasuries (section 6), is the same issue. The sign of the FX contribution depends on *why* FX moves.

### Gaps
- No current (2024–2026) public Goldman or Bloomberg "MCI" variant was found. Primary weights for the BoC MCI were not confirmed.
- No ECB/BoE public monetary-conditions block separate from equity was located in this round (the CISS is covered elsewhere).

---

## 4. Who keeps gold as its own model, separate from the macro composite?

### Takeaway
Gold is consistently modelled **on its own** by the World Gold Council (GRAM, a four-bucket driver regression) and by sell-side commodity teams such as Goldman (a buyer-group flow model: central banks, ETFs, speculative positioning). The reason given is that gold's price is increasingly set by structural central bank demand that macro or rates factors miss. In factor models (Two Sigma, BlackRock, MSCI) gold is not a top-level factor; it sits in commodities or the residual. BofA reports gold flows as a separate line in its Flow Show. (Details of gold models are left to the other researcher.)

### Cited Findings
- WGC **GRAM**: a multiple regression of gold returns in four themes: Economic Expansion, Risk & Uncertainty, Opportunity Cost (FX and interest rates), Momentum & Trend. Run monthly or weekly; the drivers are said to explain gold reliably since 2007. The residual in 2023 was attributed to central bank buying and event-risk premium — [WGC GRAM tool](https://www.gold.org/goldhub/tools/gold-return-attribution-model); [WGC June/H1 2023 note](https://www.gold.org/goldhub/gold-focus/2023/07/the-drivers-behind-golds-june-and-h1-performance)
- In April 2025 GRAM attributed gold's gain mainly to the dollar plunge, with momentum a drag — [WGC April 2025 commentary](https://gold.org/goldhub/research/gold-market-commentary-april-2025)
- **Goldman** models gold through buyer groups. "Conviction" buyers (central banks, ETFs) set the trend: about 1.7% price per 100 t of net purchases. ETF holdings are modelled against rates. Speculative positioning is treated as short-term noise around fair value. Since 2022, central bank buying has reset the rates-gold relationship — (secondary) [Kitco, Oct 2025](https://www.kitco.com/news/article/2025-10-07/goldman-sachs-now-sees-4900-gold-q2-2026-rising-etf-and-steady-central-bank); [GS insights](https://www.goldmansachs.com/insights/articles/why-gold-prices-are-forecast-to-rise-to-new-record-highs)
- GS 2026 gold targets reported in press range from $4,900 (end-2026) to a later $5,400 year-end after a central bank model revision; the dates conflict — (secondary) [Kitco Jun 2026](https://www.kitco.com/news/article/2026-06-30/gold-not-done-and-sovereign-demand-will-drive-price-4900oz-2026-goldman); [Kitco Dec 2025](https://www.kitco.com/news/article/2025-12-11/goldman-sachs-sees-significant-upside-its-2026-gold-price-target-4900oz)
- Two Sigma's core macro block has Commodities but no gold factor (search summary) — [Venn help](https://help.venn.twosigma.com/en/articles/1075609-what-are-the-factors-within-the-two-sigma-factor-lens). BlackRock's 2017 six factors include "commodity" but no gold — [top1000funds reprint](https://www.top1000funds.com/wp-content/uploads/2017/10/Total-portfolio-factor-not-just-asset-allocation-2.pdf)
- BofA Flow Show reports gold flows as a separate line next to stocks, bonds, cash and crypto — [Newsquawk](https://www.newsquawk.com/headlines/bofa-weekly-flow-data-shows-usd-562bln-into-stocks-usd-154bln-into-bonds-usd-34bln-into-cash-usd-05bln-out-of-crypto-usd-17bln-out-of-gold)

### Inferences
- A standalone gold module matches practice. Its inputs (real rates, dollar) overlap with the money/rates/FX block, so it is best framed as **gold = f(money block) + gold-specific residual (central bank demand, ETF flows, positioning, geopolitics)**, in the spirit of Two Sigma residualization.

### Gaps
- No JPM, UBS or Morgan Stanley primary gold-model documentation was checked (deferred to the gold researcher).

---

## 5. Evidence that block-specific or asset-specific signals beat one global composite

### Takeaway
There is **no clean published head-to-head** of "one global macro composite" against "separate blocks" for the same target. The indirect evidence favours separation with asset-specific mapping. AQR Economic Trend builds signals per theme and per asset class with different signs, and gets a gross Sharpe of 1.1 across asset classes from 1970 to 2022, diversifying price trend. Macrosynergy's scorecards are asset-specific: duration, equity and FX each get their own theme mix. AQR's macro sensitivity work shows growth and inflation shocks hit asset classes with different signs, so a single composite averages away offsetting effects. Combining blocks *within* an asset by simple equal weights ("conceptual parity") is the recommended method, not optimisation.

### Cited Findings
- Economic Trend portfolios are built per asset class and per fundamental, then risk-parity combined. Economic Trend Sharpe 1.1 vs price trend 1.4 (gross, 1970–2022). Combining economic trend with price trend beats either alone — [CXO Advisory](https://cxoadvisory.com/economic-indicators/economic-trend-following); [IBKR/Alpha Architect summary](https://www.interactivebrokers.com/campus/ibkr-quant-news/economic-momentum/)
- AQR reports a positive Sharpe in nearly every asset universe and strong performance in equity and bond drawdowns — (search summary) [AQR Economic Trend](https://www.Aqr.Com/-/media/AQR/Documents/Whitepapers/Economic-Trend_.pdf?sc_lang=en)
- Macrosynergy builds separate scorecards per market:
  - duration (excess inflation, excess growth and others) — [Macrosynergy scorecards](https://macrosynergy.com/academy/macro-quantamental-scorecards)
  - global equity allocation — [A scorecard for global equity allocation](https://macrosynergy.com/?p=69918)
  - fixed-income Python kit — [Macrosynergy](https://macrosynergy.com/?p=51172)
- Macrosynergy: a simple, non-optimised composite score added significant value beyond risk-parity exposure to equity futures. A composite import score added value to duration through timing, curve and cross-country allocation. Overheating/inflation composites are recommended as the signal for equity-duration risk parity — (search summaries; site 403) [Macrosynergy equity-duration](https://macrosynergy.com/?p=68714); [Examples of macro trading factors](https://macrosynergy.com/?p=45149)
- Macrosynergy names two valid ways to merge factors into one signal: "conceptual parity" (equal weights by theme) and machine learning — (search summary) [Macrosynergy FX trading signals](https://macrosynergy.com/research/tag/economic-data)
- Macrosynergy's "Macroeconomic cycles and asset class returns" academy notebook (not fetched, 403) — [link](https://macrosynergy.com/?p=68908)
- AQR: growth shocks push stocks and bonds in opposite directions, inflation shocks push them together (via secondary coverage) — [WealthManagement](https://www.wealthmanagement.com/node/152421). Style premia have much less macro exposure than asset classes — [AQR Exploring Macroeconomic Sensitivities](https://www.aqr.com/Insights/Research/Journal-Article/Exploring-Macroeconomic-Sensitivities)
- Previous round (not repeated): the GS FCI is dominated by equities; FCI-G (7 variables) tracks big FCIs; FCI "predictability" depends on 2008 — see `docs/global-macro/fci_macro_composites.md`.

### Inferences
- The strongest argument for blocks is **sign heterogeneity**. The same macro move (higher short yields, stronger currency, higher inflation) is bullish for one asset and bearish for another (Economic Trend sign table). An "overall risk" composite must pick one sign and so discards information. For overall risk-on/risk-off the composite is fine; for per-asset positioning, blocks mapped per asset are what practitioners use.
- A practical design follows: blocks are computed once (money/rates/FX, growth, inflation, risk sentiment, gold-specific), and **each asset (equities, bonds, gold) has its own signed linear combination**, with equal "conceptual parity" weights instead of fitted weights.
- None of this evidence is a clean out-of-sample horse race. Economic Trend and Macrosynergy are vendor or manager backtests, gross of costs.

### Gaps
- No paper found that directly tests "global composite vs asset-specific blocks" out of sample on the same target.
- Ilmanen's "Investing Amid Low Expected Returns" (2022) was not retrieved this round.
- Per-theme Economic Trend Sharpe ratios (which theme works for which asset) were not accessible.

---

## 6. What frameworks got right and wrong in 2022 and in 2025–2026

### Takeaway
2022 vindicated separating **inflation** from **growth**. Frameworks that treated bonds as a growth hedge (risk parity, All Weather style leverage on bonds) suffered when the stock-bond correlation flipped positive. Trend and macro-momentum strategies (short bonds) profited. In April 2025 the dollar and Treasuries fell together with US equities. This broke the assumption that the dollar and Treasuries are risk-off hedges, which matters for any block that treats "strong dollar = tight/risk-off". By late 2026, Bridgewater and Man both argue the negative stock-bond correlation regime was the exception.

### Cited Findings
- Man: trend-following outperformed stocks, bonds and hedge funds in 2022, with positive bond attribution from **short** bond exposure, unlike past crises — [Man, Trend-following 2022 review](https://www.man.com/insights/trend-following-2022-review); [Man, "Gaining momentum"](https://www.man.com/maninstitute/gaining-momentum-trend). SG CTA Index up more than 21% in H1 2022 — [Hedgeweek](https://www.hedgeweek.com/macro-strategies-and-ctas-soar-amid-inflationary-pressure-and-geopolitical/)
- Chicago Fed WP 2023-08: many historical hedging relationships failed in 2020–2022 as policy tightening lagged inflation — [Chicago Fed WP 2023-08](https://www.Chicagofed.Org/-/media/publications/working-papers/2023/wp2023-08.pdf?sc_lang=en)
- All Weather's 2022 drawdown is put at about 22% by a secondary site; **unverified on a Bridgewater primary source**. The same site says the 24-month stock-bond correlation went from about −0.2 (2000s average) to about +0.65 in 2022 — [Angel Investors Network (secondary, low quality)](https://angelinvestorsnetwork.com/market-analysis/risk-parity-hedge-fund-strategy-bridgewater-all-weather)
- Bridgewater Pure Alpha lost 7.6% in 2023 (Bloomberg). 2022 Pure Alpha gains were not checked here — [Bloomberg, 4 Jan 2024](https://www.bloomberg.com/news/articles/2024-01-04/bridgewater-s-flagship-pure-alpha-fund-lost-7-6-last-year)
- Bridgewater (Sep 2025): the negative stock-bond correlation of recent decades was the exception rather than the rule — [Bridgewater](https://www.bridgewater.com/research-and-insights/a-new-era-of-higher-inflation-risks)
- Man (May 2025) "secular reflation" flags: smoothed inflation above 3% and stock-bond correlation above +0.2 — [Man](https://www.man.com/insights/inflation-diversification-problem)
- April 2025: the dollar fell about 4% in the month as US stocks and Treasuries sold off together. JPM analysts wrote that the dollar had lost its "safe-haven bid". Over five days the S&P fell more than 11%, the 10y yield rose 12 bp and DXY fell 1.3%. The dollar and Treasuries recovered in later weeks — [Bloomberg, 30 Apr 2025](https://www.bloomberg.com/news/articles/2025-04-30/dollar-eyes-more-losses-after-biggest-monthly-drop-since-2022); [Fortune](https://fortune.com/article/why-is-us-dollar-sinking/); [CFR](https://www.cfr.org/article/lessons-financial-markets-liberation-day)
- Cross-asset correlations after 2 Apr 2025 differed from typical risk-off episodes — [CEPR VoxEU](https://cepr.org/index%2ephp/voxeu/columns/recent-patterns-global-risk-behaviour-financial-markets). Brookings: a possible fiscal risk premium, with the dollar falling while US rates rose — [Brookings](https://www.brookings.edu/articles/worrying-signs-for-the-us-dollar)
- BlackRock (2022–2024 outlooks): the "Great Moderation" is over, with higher inflation and rates and more volatile growth and inflation — [BII 2024 outlook](https://blackrock.com/ca/institutional/en/literature/market-commentary/bii-2024-global-outlook-ca.pdf); [BII 2022 midyear](https://www.ishares.com/lu/intermediaries/literature/whitepaper/bii-2022-midyear-global-outlook.pdf). Fall 2026: real policy rates are too loose to return inflation to target, so nominal bonds are unattractive; it prefers US and Japanese equities — [BlackRock fall macro 2026](https://www.blackrock.com/us/financial-professionals/insights/fall-macro-2026)
- Morgan Stanley's cycle indicator entered "downturn" in 2019, for the first time since 2007, and MS noted downturn historically means worse-than-average but not immediate risk-asset losses (secondary) — [ii.co.uk](https://ii.co.uk/analysis-commentary/morgan-stanleys-cycle-model-flashing-downturn-ii527055). No 2022–2026 accuracy record found.

### Inferences
- Lesson 1: inflation must be its own block (or regime switch) that **changes the sign** of the rates→equity relation. This matches the prior FinQc probe, in which the yield sign flipped by inflation regime.
- Lesson 2: within the money/rates/FX block, the dollar's risk-off sign is regime-dependent. A US-originated policy or fiscal shock can produce a weak dollar together with weak US assets. The block should therefore monitor the dollar–Treasury–equity *co-movement* (for example the rolling correlation sign) as a diagnostic, not hard-code "strong USD = risk-off".
- Lesson 3: price-based trend blocks were the robust performers in 2022. Macro-data blocks are best used as complements, as AQR's combination result suggests.

### Gaps
- No verified 2022 or 2025 performance for GS RAI/Bull-Bear, BofA B&B or Citi P/E signals.
- No verified 2022 return for All Weather from Bridgewater. AQR's own 2022 macro-momentum attribution was not found.
- 2026-specific evaluations of these frameworks (beyond BlackRock's and Bridgewater's views) were not found.
