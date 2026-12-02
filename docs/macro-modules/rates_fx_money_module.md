# Rates / FX / Money monitoring module: existing indices, evidence and recommended design (as of 2026-12-02)

Scope: a single module covering money and funding, policy rates and expectations, the Treasury curve and term premium, bond volatility, dollar liquidity and FX (global, with US, China and HK emphasis). Gold and equities are separate modules. The previous round (`docs/global-macro.md` and `docs/global-macro/`) already established these points, which are **not re-derived here**:
- Fed net liquidity and global M2 have the wrong sign as equity timing signals.
- The broad dollar and credit spreads matter more than the Fed funds rate.
- The stock–bond correlation flips with the inflation regime.
- US 10Y falling and the CN–US spread have exploratory predictive power for A-shares.
- The construction of NFCI, FCI-G, OFR FSI and Howell's GLI is already documented.

Conventions:
- "[FRED, computed]" means I downloaded `fredgraph.csv` for that series on 2026-12-02 and computed the figure locally, from small files only.
- "[unverified]" marks claims from prior knowledge or from secondary sources I could not confirm in this session.
- "Inference" bullets are my own reasoning, not findings.

---

## 1. Inventory: which existing indices already summarise this block, how they are built, and which are free with history

### Takeaway
Almost every building block of a rates/FX/money monitor is free, daily and revision-free from FRED, the NY Fed, OFR and the HKMA. This covers policy rates, SOFR–IORB, SRF and ON RRP usage, reserves, Treasury yields, real yields, the Kim–Wright term premium, the broad, AFE, EM and real dollar indices, and G10/Asia FX. The ACM term premium and Atlanta Fed market-implied probabilities are also free downloads.

The *summary* indices are a different story. They are either model-based and revised (ACM and Kim–Wright term premia, HLW r-star, NFCI), suspended (Wu–Xia shadow rate) or discontinued (the Bank of Canada MCI). Others are licensed or paid: MOVE, DXY, CVIX, JPM VXY, bank FX carry indices, the cross-currency basis and JPMaQS. No free, official composite of "rates + FX + funding" exists that would beat a handful of raw market prices.

### Cited Findings

**Policy stance and expectations**
- **Policy rates (FRED).** EFFR runs from 2000-07 and was 3.89% on 2026-11-30. IORB runs from 2021-07-29 and is 3.90%. SOFR runs from 2018-04-03 and was 4.03% on 2026-11-30. All are daily and unrevised [FRED, computed] — [FRED EFFR](https://fred.stlouisfed.org/series/EFFR); [FRED IORB](https://fred.stlouisfed.org/series/IORB); [FRED SOFR](https://fred.stlouisfed.org/series/SOFR)
- **2Y yield as the policy indicator.** The monetary-shock literature prefers 1–2Y yields because they embed forward guidance; Gertler–Karadi call the 2Y conceptually preferred. `DGS2` is daily from 1976-06-01 [FRED, computed] — [Gertler & Karadi, NBER w19260](https://www.nber.org/system/files/working_papers/w19260/revisions/w19260.rev2.pdf); [FRED DGS2](https://fred.stlouisfed.org/series/DGS2)
- **Atlanta Fed Market Probability Tracker.**
  - It estimates probability distributions for the policy rate from CME options on 3-month compounded SOFR.
  - It updates daily, usually with the previous day's data, and covers the four nearest quarterly contracts.
  - The page links "MPT Historical Data" and source code.
  - One Atlanta Fed page still describes it in fed-funds terms, so the methodology appears to have migrated to SOFR.

  — [Atlanta Fed MPT](https://www.atlantafed.org/research-and-data/data/market-probability-tracker); [what to know](https://www.atlantafed.org/research-and-data/data/market-probability-tracker/what-to-know)
- **CME FedWatch.** Late-2026 hike probabilities were reported as about 77% on 7 November, about 95% on 18 November and 99.6% on 30 November for the 8–9 December FOMC. These figures come from secondary sources quoting FedWatch. I found no free bulk history download for FedWatch [unverified] — [24/7 Wall St](https://247wallst.com/investing/2026/11/18/traders-now-see-a-95-chance-the-fed-hikes-rates-in-december/); [Bitfinex Alpha](https://blog.bitfinex.com/bitfinex-alpha/bitcoins-weak-november-leaves-december-exposed/)
- **SF Fed products.** The SF Fed publishes a "Market-Based Monetary Policy Uncertainty" indicator and a "Proxy Funds Rate" (updated 2026-08-04). I did not read their construction this session — [SF Fed MPU](https://www.frbsf.org/research-and-insights/data-and-indicators/market-based-monetary-policy-uncertainty/); [SF Fed proxy funds rate](https://www.frbsf.org/research-and-insights/data-and-indicators/proxy-funds-rate/)

**Shadow rates**
- **Wu–Xia.** The Atlanta Fed suspended updates after the March 2022 liftoff — [Atlanta Fed Wu–Xia](https://www.atlantafed.org/research-and-data/data/wu-xia-shadow-federal-funds-rate)
- **Krippner.** The files (US shadow short rate, expected time to zero, effective monetary stimulus; plus an international file for the US, euro area, Japan and UK) are hosted by the RBNZ.
  - They come at daily, month-end and monthly-average frequency.
  - The model is K-ANSM(2) with a fixed 12.5bp lower bound.
  - The last refresh date is unknown.

  — [RBNZ Krippner page](https://www.rbnz.govt.nz/research-and-publications/research/our-research-and-analysis/additional-research/measures-of-the-stance-of-us-and-international-monetary-policy)
- **Model dependence.** In 2014 Wu–Xia reached about −3% while Krippner reached about −9%, and the estimates are "very sensitive" to the assumed lower bound — [KC Fed 2014](https://www.kansascityfed.org/documents/1375/2014-Evaluating%20Monetary%20Policy%20at%20the%20Zero%20Lower%20Bound.pdf); [MPRA 80542](https://mpra.ub.uni-muenchen.de/80542/1/MPRA_paper_80542.pdf)

**r-star and policy stance**
- **HLW release calendar.** The NY Fed lists 2026 HLW release dates of 20 March, 29 May, 27 August and 27 November — [NY Fed r-star](https://www.newyorkfed.org/research/policy/rstar)
- **HLW level.** HLW and Laubach–Williams were about 1% in early 2026, and in May 2026 HLW was "a little less than 1%", the lowest of the alternatives the St Louis Fed compared — [Liberty Street, Feb 2026](https://libertystreeteconomics.newyorkfed.org/2026/02/the-post-pandemic-global-r); [St Louis Fed, May 2026](https://www.stlouisfed.org/on-the-economy/2026/may/comparing-fomc-estimate-r-star-alternative-estimates)
- **NY Fed caveat.** The NY Fed states that these estimates are not official forecasts — [NY Fed r-star](https://www.newyorkfed.org/research/policy/rstar)
- **Medium-run natural rate.** The SF Fed published a medium-run natural-rate assessment in August 2026 (not read) — [FRBSF EL 2026](https://frbsf.org/research-and-insights/publications/economic-letter/2026/08/assessing-medium-run-natural-rate-of-interest/)

**Monetary conditions index (MCI)**
- The Bank of Canada discontinued its MCI effective 31 December 2006, noting it had not used it as a policy input "for some time".
- Its weights were 1 on the interest rate and 1/3 on the exchange rate, estimated from output effects.
- Staff work notes that weight uncertainty makes MCIs "uninformative", and that infinitely many (r, q) pairs give the same MCI value.

— [BoC archived MCI page](https://bac-lac.wayback.archive-it.org/web/20061206230206/http://www.bankofcanada.ca/en/rates/mci2.html); [Wikipedia MCI](https://en.wikipedia.org/wiki/Monetary_conditions_index); [uOttawa study](https://ruor.uottawa.ca/items/bcc96b1f-820d-4ba8-9575-0c02438322ec)

**Term premium**
- **ACM (Adrian–Crump–Moench, NY Fed).** The spreadsheet `ACMTermPremium.xls` downloads freely from the NY Fed media library (HTTP 200, about 10.2MB on 2026-12-02). I could not parse it locally because no xls reader is installed. Secondary sources describe a daily series from 1961. The latest ACM value is therefore not verified here — [NY Fed ACM file](https://www.newyorkfed.org/medialibrary/media/research/data_indicators/ACMTermPremium.xls); [NY Fed term premia page](https://www.newyorkfed.org/research/data_indicators/term-premia-tabs); [eco3min dataset description](https://eco3min.fr/en/us-term-premium-dataset/)
- **Kim–Wright (Fed Board).** `THREEFYTP10` is daily from 1990-01-02 [FRED, computed]:
  - The 10Y term premium was 0.571 at end-2025, fell to a low of 0.463 on 2026-02-27, peaked at 1.097 on 2026-10-05 and was 0.873 on 2026-11-27.
  - The 2025 range was 0.38–0.81.
  - The 2Y term premium (`THREEFYTP2`) was 0.41.

  — [FRED THREEFYTP10](https://fred.stlouisfed.org/series/THREEFYTP10)
- **Conflicting reports on the 2026 path.**
  - IndraStra claims the ACM 10Y premium *fell* about 0.11pp from end-2025 to 6 November 2026.
  - Phemex says the ACM premium hit 0.89% on 17 August 2026, its 2026 high.
  - Apollo says the NY Fed measure moved "sideways" over 12 months.

  Kim–Wright instead shows +30bp YTD with a +63bp intra-year swing. I cannot reconcile these from secondary sources — [IndraStra](https://www.indrastra.com/2026/11/long-treasury-yields-have-changed-their.html); [Phemex](https://phemex.com/academy/term-premium-warsh-jackson-hole); [Apollo](https://www.apollo.com/insights-news/insights/daily-spark/bessent-is-right)
- **Fed Board FEDS Note, February 2026.**
  - The note decomposes the 9–10Y forward rate into pi-star, r-star and a risk premium.
  - The total risk premium "has trended upward in recent years".
  - The real risk premium nearly equals the total over the last two years, implying a small inflation risk premium.
  - The note shows CBO projections of debt near 120% of GDP by 2035.

  — [FEDS Note 2026-02-12](https://www.federalreserve.gov/econres/notes/feds-notes/why-have-far-forward-nominal-treasury-rates-increased-so-much-in-the-past-few-years-accessible-20260212.htm)
- **Cleveland Fed 10Y expected inflation.** `EXPINF10YR` is monthly from 1982 and was 2.67% in November 2026 [FRED, computed] — [FRED EXPINF10YR](https://fred.stlouisfed.org/series/EXPINF10YR)
- **SF Fed "Treasury Yield Premiums".** The SF Fed publishes this product too (not read) — [FRBSF](https://www.frbsf.org/research-and-insights/data-and-indicators/treasury-yield-premiums/)

**Bond volatility**
- **What MOVE is.** ICE BofA MOVE is the implied yield volatility of one-month OTC options on 2Y, 5Y, 10Y and 30Y Treasuries. ICE lists it as a licensed data product with history since 1996, and an NYU thesis says it dates from 1988. Its full methodology is not public — [ICE developer catalog](https://developer.ice.com/fixed-income-data-services/catalog/ice-data-indices-move-index); [Schwab](https://www.schwab.com/learn/story/whats-move-index-and-why-it-might-matter); [NYU thesis](https://shanghai.nyu.edu/sites/default/files/media/xilin_chen_thesis_nyush_honors_2022.docx)
- **No free full history.** I found no free official full-history source. Barchart downloads appear to be a premium feature, and Convex shows about 5 years of history. MOVE is not on FRED — [Barchart](https://www.barchart.com/stocks/quotes/$MOVE/historical-download); [Convex](https://convextrade.com/metrics/move-index/history)

**Funding and reserves**
- **SOFR distribution and tri-party rates.** `SOFR99` (99th percentile) and `TGCRRATE` are daily from 2018 and were 4.10% and 3.99% on 2026-11-30 [FRED, computed] — [FRED SOFR99](https://fred.stlouisfed.org/series/SOFR99); [FRED TGCRRATE](https://fred.stlouisfed.org/series/TGCRRATE)
- **Standing repo (SRF) usage.** `RPONTTLD` (total temporary repo operations: Treasury plus MBS collateral) is daily from 2000 [FRED, computed]. Note that `RPONTSYD` covers only Treasury collateral and understates usage: it showed $29.4bn on 2025-10-31 against a $50.35bn total — [FRED RPONTTLD](https://fred.stlouisfed.org/series/RPONTTLD); [FRED RPONTSYD](https://fred.stlouisfed.org/series/RPONTSYD)
- **ON RRP and reserves.** `RRPONTTLD` and `WRESBAL` (weekly, H.4.1) are available [FRED, computed] — [FRED RRPONTTLD](https://fred.stlouisfed.org/series/RRPONTTLD); [FRED WRESBAL](https://fred.stlouisfed.org/series/WRESBAL)
- **NY Fed Reserve Demand Elasticity (RDE).**
  - Launched in October 2024 and published monthly.
  - It measures the bp change in fed funds for a reserve increase equal to 1% of bank assets.
  - Staff Report 1019 puts satiation at about 12–13% of bank assets.
  - Perli (March 2026) cautioned that the RDE "may have been held down" by special factors.
  - I did not obtain the November 2026 reading.

  — [NY Fed press release](https://www.newyorkfed.org/newsevents/news/research/2024/20241017); [Liberty Street 2024](https://libertystreeteconomics.newyorkfed.org/2024/10/tracking-reserve-ampleness-in-real-time-using-reserve-demand-elasticity); [SR1019](https://www.newyorkfed.org/research/staff_reports/sr1019); [Perli Mar 2026](https://www.newyorkfed.org/newsevents/speeches/2026/per260326)
- **OFR Short-term Funding Monitor.**
  - Public JSON API with no token or registration (`data.financialresearch.gov/v1`); the `repo` dataset covers centrally cleared and tri-party repo by tenor and collateral.
  - The preliminary release is published daily at 3pm. Cleared repo comes with a 1-day lag and tri-party with a 2-day lag.
  - Preliminary data are revised into final series; the first final series came on 2021-06-30.
  - Some series are masked for confidentiality.

  — [OFR STFM API](https://financialresearch.gov/short-term-funding-monitor/api); [OFR repo release](https://www.financialresearch.gov/short-term-funding-monitor/datasets/repo/); [OFR press release 2020](https://www.financialresearch.gov/press-releases/2020/09/09/ofr-begins-publishing-repo-data-unveils-short-term-funding-monitor/)
- **Commercial paper vs bills.** `DCPF3M` (3M AA financial CP) is daily from 1997 and was 4.26% on 2026-11-30. `DTB3` (3M bill) runs from 1954 and was 4.21%, so the gap is about 5bp [FRED, computed] — [FRED DCPF3M](https://fred.stlouisfed.org/series/DCPF3M); [FRED DTB3](https://fred.stlouisfed.org/series/DTB3)
- **Cross-currency basis.** It is the gap between the cash USD rate and the FX-swap-implied USD rate, and Shin reads its widening as incipient deleveraging. No free daily source was found; it is Bloomberg-only per the prior round — [BIS sp161115](https://www.bis.org/speeches/sp161115.htm); [Avdjiev et al. BIS WP 592](https://www.bis.org/publ/work592.pdf)

**Composite stress indices (already covered in the prior round)**
- OFR FSI uses 33 variables and is daily.
- STLFSI4 is weekly with about a 5-day lag; its v4 swapped in Term SOFR.
- NFCI was −0.444 on 2026-11-20, is reweighted weekly and revises history.

— [OFR FSI](https://www.financialresearch.gov/financial-stress-index/); [FRED STLFSI4](https://fred.stlouisfed.org/series/STLFSI4); [FRED NFCI](https://fred.stlouisfed.org/series/NFCI)

**Dollar**
- **Fed dollar indices [FRED, computed].**
  - Nominal broad `DTWEXBGS`: from 2006, 123.99 on 2026-11-27.
  - AFE `DTWEXAFEGS`: 116.76.
  - EM `DTWEXEMEGS`: 133.13.
  - Real broad `RTWEXBGS`: monthly, 117.41 in November 2026.

  — [FRED DTWEXBGS](https://fred.stlouisfed.org/series/DTWEXBGS); [FRED DTWEXEMEGS](https://fred.stlouisfed.org/series/DTWEXEMEGS); [FRED RTWEXBGS](https://fred.stlouisfed.org/series/RTWEXBGS)
- **Broad dollar vs DXY.** In November 2026 DXY reached an 18-month high while the broad dollar rose only about half as much. DXY is an ICE index [unverified licensing] — [FXStreet](https://www.fxstreet.com/analysis/why-the-us-dollars-rally-isnt-as-strong-as-it-looks-202611111707)
- **BIS global liquidity indicators (GLI).** Quarterly, about 4 months' lag, revised (methodology change at end-Q3 2025) — [BIS GLI methodology](https://www.bis.org/statistics/gli/gli_methodology.pdf); [BIS gli2601](https://www.bis.org/statistics/gli2601.htm)

**FX carry and FX volatility indices**
- **JPMaQS FX data.** Macrosynergy/JPMaQS publishes FX forward returns and carry (1M forward, 10% vol-targeted variants). This is a paid product, with some panels on Kaggle — [Macrosynergy FX forward returns](https://macrosynergy.com/?p=62371); [FX forward carry](https://macrosynergy.com/?p=69344)
- **Bank indices.** Deutsche Bank CVIX, JPM VXY, and the Citi and Goldman FX carry indices are proprietary or licensed. I found no free history in this session [unverified; prior knowledge].

### Inferences
- **Inference: build from raw prices, not composites.** The module should use free raw series as its building blocks and treat every published composite (term premia, r-star, shadow rates, FSIs, MCI) as a cross-check label, not an input to scores.
  - The MCI experience is the clearest warning: a two-variable composite with estimated weights was abandoned by the central bank that popularised it.
  - The ACM vs Kim–Wright disagreement in 2026 shows that term premium "levels" are model-dependent.
- **Inference: free substitutes for paid series.**
  - For MOVE: the realised volatility of daily `DGS10` and `DGS2` changes (free, from 1962/1976).
  - For FRA–OIS (dead with LIBOR): `DCPF3M − DTB3` and `SOFR − IORB`.
  - For CVIX: realised volatility of a G10 basket built from FRED H.10 rates.
  - For the cross-currency basis: no good free substitute. The broad dollar is the practical proxy under Shin's framework.

### Gaps
- The ACM latest value and the exact file layout (daily or monthly sheets, whether history is re-estimated each update) were not parsed. Check with an xls reader, store each download as a vintage and diff history.
- The CME FedWatch history-download policy, the current Krippner update date and the latest NY Fed RDE reading were not obtained.
- I did not check the free status of BIS effective exchange rates, IMF COFER reserves and EM FX reserve data this session.

---

## 2. China and Hong Kong: which money/rates/FX variables practitioners use as state variables, and what they predict

### Takeaway
The practical China monetary state block has four pieces:
- **The price corridor:** DR007 vs the 7-day reverse repo rate, which has been 1.40% and the main policy rate since May 2025.
- **The curve:** 10Y CGB level and change, and the CN–US 10Y spread.
- **Credit quantity:** TSF stock growth, M1 (broken series from 2025) and loans.
- **FX management:** the USDCNY fixing vs spot or model, CNH–CNY, the CFETS basket and policy actions such as the FX risk reserve ratio.

Hong Kong reduces to HIBOR vs SOFR, the Aggregate Balance and USDHKD's distance to the 7.85 weak-side convertibility undertaking. Predictive evidence for any of these on equity returns is almost entirely in-sample broker work. The exceptions are the exploratory US 10Y and CN–US spread IC already found locally, and CNH order flow predicting the central parity. These variables are therefore best used as state labels and event flags.

### Cited Findings
- **Policy rates.**
  - The 7-day reverse repo rate (main policy rate) has been 1.40% since its May 2025 cut.
  - 1Y LPR is 3.00% and 5Y LPR 3.50%, unchanged for 16 months as of 20 September 2026; an October report headline says 17 months.
  - Low bank net interest margins (1.40% at end-Q1) were cited as the obstacle to further LPR cuts.

  — [新华网 2026-09-21](https://www.news.cn/20260921/7745aa66d4864417be230868676479b2/c.html); [界面 LPR 17 months](https://m.jiemian.com/article/15210242.html); [新浪](https://cj.sina.com.cn/articles/view/1733360754/6750fc7202001gbhe)
- **PBoC balance-sheet tools in 2026.** Net Treasury purchases were ¥150bn in October 2026, up from ¥100bn in September. A ¥1tn outright reverse repo was conducted in July 2026. Institutions expected DR001 at 1.25–1.35% — [东方财富 债市观察 2026-11-16](https://finance.eastmoney.com/a/202611163931639680.html); [东方财富 2026-11-09](https://finance.eastmoney.com/a/202611093925750690.html)
- **10Y CGB.** The yield fell 6.32bp in the week of 2–6 November 2026 to 1.5868%, briefly a record low. It then rose in mid-November on tax-period funding tightness, a PBoC report on the tax treatment of bond interest, and wealth-management redemptions. One institution sees a 1.45–1.75% range for 2027 — [东方财富 2026-11-09](https://finance.eastmoney.com/a/202611093925750690.html); [东方财富 2026-11-16](https://finance.eastmoney.com/a/202611163931639680.html)
- **October 2026 financial data (released 13 November 2026).**
  - TSF stock was ¥469.16tn (+7.2% y/y); January–October TSF flow was ¥28.61tn, ¥2.29tn less than a year earlier.
  - M1 was +4.4% (low base effect), M2 +7.1% and RMB loans +4.7%.

  — [光明网](https://m.gmw.cn/2026-11/13/content_1304585914.htm); [澎湃](https://m.thepaper.cn/newsDetail_forward_34468189); [每经](https://www.mrjjxw.com/articles/2026-11-13/4647507.html)
- **M1 break (prior round).** M1 was redefined from January 2025 data, with a revised series back to January 2024, so it must be stored as separate series ids — [界面](https://www.jiemian.com/article/12064207.html)
- **USDCNY in 2026 [FRED, computed].** USDCNY (H.10) went from 6.9931 at end-2025 to 6.6643 on 2026-11-23 (low 6.648 on 2026-11-02), an RMB appreciation of about 4.7% — [FRED DEXCHUS](https://fred.stlouisfed.org/series/DEXCHUS)
- **PBoC leaning against appreciation.** The PBoC cut the FX risk reserve ratio on forward FX sales from 20% to 0 effective 2 March 2026 to slow appreciation — [investing.com CN](https://cn.investing.com/analysis/article-200496889) (via search summary); [新华网 2026-02-26](https://www.news.cn/money/20260226/3a18ee5406144a4fbcfaee8609202f64/c.html)
- **Fixing vs model.** In late November 2026 the PBoC kept the fixing "well above model estimates to slow yuan gains" — [Vantage Markets](https://www.vantagemarkets.com/market-analysis/usdcnh-weekly-analysis/)
- **Counter-cyclical factor.** It was introduced in May 2017 and effectively paused in January 2018. A single 2026 commentary says the factor "turned positive" to smooth appreciation [unverified] — [观察者网](https://www.guancha.cn/Wanzhao/2018_01_10_442507.shtml); [格隆汇](https://m.gelonghui.com/p/6698903)
- **CFETS RMB index.**
  - Trade-weighted geometric average of fixings, base 31 December 2014 = 100, reweighted annually; 2026 weights are USD 18.31% and EUR 17.86%.
  - It was 103.41 in the week of 23 October 2026, the lowest since January 2026.

  — [investing.com CN](https://cn.investing.com/analysis/article-200496889); [东方财富 2026-10-26](https://finance.eastmoney.com/a/202610263907864135.html)
- **CNH–CNY spread.** The May 2026 average absolute CNY–CNH spread was 41bp — [新浪 境外人民币市场综述](https://cj.sina.com.cn/articles/view/6314832590/17864b2ce00101dyea)
- **CNH predicts the fixing.** One study finds CNH returns and CNH order flow, but not CNY, have significant out-of-sample predictive power for the official central parity — [core.ac.uk](https://core.ac.uk/download/323959069.pdf) (authors not identified in snippet)
- **What drives CNH–CNY deviations.** BIS work notes their size and volatility vary with economic conditions and global markets — [BIS WP 492](https://www.bis.org/publ/work492.pdf)
- **Broker frameworks (prior round).** The Soochow 2026 model weights money and credit within a 30% fundamentals block, and gives rate spreads and FX 20%. Its results are in-sample — [东方财富](https://data.eastmoney.com/report/info/AP202610211830734990.html)
- **HKMA mechanism and 2025 episode.**
  - The weak-side CU was triggered 12 times between late June and mid-August 2025; the HKMA bought HK$119.9bn and HIBORs rose as the Aggregate Balance fell.
  - No CU was triggered in 2026 through August, and the Aggregate Balance held at about HK$54.2bn at end-August 2026.

  — [HKMA QB 2025-09 Ch.4](https://www.hkma.gov.hk/media/eng/publication-and-research/quarterly-bulletin/qb202509/Chapter4.pdf); [HKMA Bulletin 2026-09 Ch.4](https://www.hkma.gov.hk/media/eng/publication-and-research/bulletin/202609/Chapter4.pdf); [HKMA press release 2026-06-15](https://www.hkma.gov.hk/eng/news-and-media/press-releases/2026/06/20260615-5/)
- **USDHKD in 2026 [FRED, computed].** It rose from 7.7833 at end-2025 to a high of 7.8486 on 2026-10-20, close to the 7.85 weak-side CU, and was 7.8422 on 2026-11-23 — [FRED DEXHKUS](https://fred.stlouisfed.org/series/DEXHKUS)
- **HKMA daily data.** The HKMA publishes overnight HIBOR, 1M HIBOR fixing and opening/closing Aggregate Balance daily at about 7pm HKT. Intraday AB is under HKMAOOB. Open API coverage for these series was not confirmed — [HKMA Daily Monetary Statistics](https://www.hkma.gov.hk/eng/data-publications-and-research/data-and-statistics/daily-monetary-statistics/)
- **AMRO on the peg.** AMRO (2026) explains how HKD stability can coexist with wide HIBOR–USD rate differentials, with interest arbitrage as the transmission channel — [AMRO 2026](https://amro-asia.org/wp-content/uploads/2026/08/Selected-Issue-1_Inside-the-LERS-Why-HKD-Stability-Can-Coexist-with-Wide-Rate-Differentials_final.pdf)
- **Local probe evidence (prior round, exploratory).**
  - US 10Y 6-month decline: next-month IC 0.21 for CSI 300 and 0.29 for ASHR.
  - CN–US 10Y spread rising: 0.19 and 0.24.
  - CGB 10Y decline alone: only 0.11.

  — [FinQc probe](../global-macro/finqc_empirical_probe.md)

### Inferences
- **Inference: China state variables, ranked by usefulness.**
  1. The CN–US 10Y spread and the US 10Y channel are the only items with any return evidence, and that evidence is local and exploratory.
  2. DR007 minus the 7-day RR rate, as a 20-day average, is a clean daily "corridor tightness" gauge. The policy rate has been frozen since May 2025, so this spread and PBoC bond purchases carry the marginal policy information.
  3. The CGB 10Y level and its distance from the policy rate measure the bond market's easing expectations. The record-low 1.59% in November 2026 with a 1.40% policy rate implies a very flat curve.
  4. FX management. Fixing minus spot (or minus a model fixing) and CNH–CNY are daily policy-intent signals. CNH leads the fixing, so CNH–CNY widening is an early warning of depreciation pressure.
  5. TSF stock growth and M1 are slow monthly labels for credit expansion or contraction, with breaks (M1 2025) and mid-month release dates.
- **Inference: the 2026 China state.** The RMB is appreciating, the PBoC is leaning against strength, long yields are at record lows and the policy rate is unchanged. China's monetary block is therefore easing in quantity and curve terms but neutral in policy-rate terms, and it is decoupled from the US (US 10Y 4.93% vs CGB about 1.6%, a spread of about −330bp).
- **Inference: the HK state.** HK is in "post-drain normal": the Aggregate Balance has been stable at about HK$54bn since the 2025 weak-side episode. But USDHKD was near 7.85 in October 2026, so a renewed weak-side trigger, which drains HKD liquidity and lifts HIBOR, is the main HK alert to watch. A useful flag: USDHKD ≥ 7.845 together with the HIBOR−SOFR gap below −100bp (carry incentive).

### Gaps
- November 2026 DR007 levels, the current counter-cyclical factor status and HIBOR 2026 levels were not retrieved.
- No study was found linking DR007, the corridor, CNH–CNY or CFETS moves to A-share or HK returns out of sample.
- PBoC balance-sheet totals for 2026 and MLF operation details since its 2025 reform were not verified.

---

## 3. Japan and yen carry: is it worth a sub-block?

### Takeaway
Yes, but as a small stress-trigger sub-block, not a continuous predictor. 2025–2026 made Japan a genuine global rates channel:
- The BoJ hiked to 1.25% in September 2026.
- 10Y JGBs reached about 3.1% in October 2026, the highest since 1996, and 30Y set a record.
- USDJPY hit about 164 in July 2026, prompting a record ¥7.98tn intervention on 30 July, coordinated with the US.

The August 2024 unwind shows that sharp yen appreciation is the best-documented carry-stress indicator.

### Cited Findings
- **BoJ policy path.**
  - Raised to 0.75% in December 2025, held in April 2026, raised to 1.0% in June 2026 and to 1.25% on 18 September 2026.
  - The September vote was 7–2, the shortest gap between hikes since 1990.
  - The yen *fell* after the September hike because of dovish dissents and no guidance.

  — [Nation Thailand](https://www.nationthailand.com/news/world/40071184); [NST](https://www.nst.com.my/amp/business/economy/2026/09/1535285/bank-japan-raises-interest-rates-31-year-high); [Benzinga](https://www.benzinga.com/node/61866509); [BabyPips](https://www.babypips.com/news/headline-boj-rate-hike-september-2026-yen-falls-dovish-ueda)
- **Intervention.** Japan disclosed on 9 November 2026 a record ¥7.98tn single-day yen purchase on 30 July. It was part of ¥15.399tn in July–August, described as the first joint action with the US to strengthen the yen since 1998. The yen had approached 164 per dollar — [Nation Thailand](https://www.nationthailand.com/business/40073293); [The Standard HK](https://www.thestandard.com.hk/finance/article/338872/Yen-leaps-stocks-and-bonds-drop-as-Japan-confirms-joint-intervention-with-US)
- **USDJPY [FRED, computed].**
  - 2026: 156.8 at end-2025, a peak of 163.86 on 2026-07-29 and 159.28 on 2026-11-23.
  - The 2025 low was 140.81 on 2025-04-21.

  — [FRED DEXJPUS](https://fred.stlouisfed.org/series/DEXJPUS)
- **JGB yields.** 10Y JGB reached about 3.12% intraday on 1 and 6 October 2026, the highest since 1996, and eased to about 2.78% by mid-November. The 30Y hit a record 4.235% on 5 October. The FRED monthly 10Y JGB (`IRLTLT01JPM156N`) was 2.755% in October 2026 and lags about 1–2 months [FRED, computed] — [Admiral Markets](https://admiralmarkets.com/analytics/traders-blog/jgb-yields-record-japan-bond-market); [Trading Economics](https://tradingeconomics.com/japan/government-bond-yield/news/600949); [FRED IRLTLT01JPM156N](https://fred.stlouisfed.org/series/IRLTLT01JPM156N)
- **August 2024 unwind.**
  - A weak US release plus tighter yen funding triggered leveraged unwinding of currency and equity carry, with the yen carry hit hardest.
  - BIS's rough mid estimate of the carry stock is ¥40tn (about $250bn), likely understated.
  - Markets stabilised quickly.

  — [BIS Bulletin 90](https://www.bis.org/publ/bisbull90.htm); [BIS QR Sept 2024](https://bis.org/publ/qtrpdf/r_qt2409a.htm)
- **Carry and global FX volatility.** High-yield currencies load negatively on global FX volatility innovations, and low-yielders such as JPY hedge. The volatility proxy captures more than 90% of the cross-section of five carry portfolios — [Menkhoff, Sarno, Schmeling & Schrimpf, JF 2012](https://econpapers.repec.org/RePEc:bla:jfinan:v:67:y:2012:i:2:p:681-718); [working paper](https://openaccess.city.ac.uk/id/eprint/3391/1/CTVOL_R3_v4_paper.pdf)

### Inferences
- **Inference: proposed Japan / carry sub-block.**
  - USDJPY 10-day log change, as a z-score against an expanding window; the flag is a yen appreciation of more than about 2.5σ or more than 5% in 10 days.
  - The US–Japan 2Y spread change.
  - The 10Y JGB level and 1-month change, as a global term-premium channel.
  - Event labels for BoJ meetings and MoF interventions.
- **Inference: why it carries separate information.** JPY has only a modest weight in the Fed broad dollar but about 14% in DXY (prior round). Yen stress is also partly BoJ- and MoF-driven, so it is not a duplicate of US rates or the broad dollar.
- **Inference: a two-sided risk.** The 2026 configuration (intervention near 160–164, BoJ at 1.25%, Fed hiking) creates both directions of risk. A Fed pivot or a BoJ surprise could trigger an August-2024-style unwind, while continued yen weakness raises intervention risk.

### Gaps
- No systematic out-of-sample study of yen appreciation as an equity-drawdown predictor was found.
- The BoJ's October and December 2026 decisions and CFTC JPY positioning (free weekly COT data) were not retrieved.

---

## 4. Evidence: what rates/FX variables predict bond returns, FX returns and spillovers, and what is robust out of sample

### Takeaway
Robust out of sample:
- **Bonds:** simple, price-based signals. Bond trend and time-series momentum, the curve slope (carry), and cross-asset signals (lagged equity and commodity returns) predict government bond excess returns across six countries over 70 years, including a 1950–81 holdout and after costs.
- **FX:** the "dollar carry" (average forward discount) predicts the dollar basket, and global FX volatility explains carry crashes.

Fragile:
- Sophisticated term-structure factors: the Cochrane–Piazzesi forward-rate factor fails to beat the historical mean out of sample, for both bonds and currencies.
- Macro-augmented bond predictors (Ludvigson–Ng type), which shrink once real-time data and small-sample bias corrections are used.

Spillovers to equities and EM run mainly through the broad dollar and through yields conditioned on the inflation regime. Both are established in the prior round.

### Cited Findings

**Bond returns**
- **Cochrane–Piazzesi out of sample.** Hodrick & Tomunen (Critical Finance Review 2021) take the CP model out of sample over 2004-01 to 2016-12. Its forecasts "fail to beat historical average return forecasts" for bond and currency excess returns in recursive analysis, and coefficients differ across samples — [NBER w25092](https://www.nber.org/papers/w25092); [CFR](https://nowpublishers.com/article/Details/CFR-0107)
- **Macro-augmented predictors.** Real-time data substantially weaken bond-return predictability (Ghysels, Horan & Moench), and small-sample corrections shrink the macro-over-yield evidence (Bauer & Hamilton 2018) — [NY Fed SR581](https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr581.html); [Bauer & Hamilton RFS 2018](https://doi.org/10.1093/rfs/hhx116)
- **Baltussen, Martens & Penninga (FAJ 2021), "Predicting Bond Returns: 70 Years of International Evidence".**
  - 10Y bonds in the US, UK, Germany, Japan, Canada and Australia, 1949–2019; predictors are the yield spread, bond trend, equity returns and commodity returns.
  - The 1950–81 out-of-sample (rising-yield) period gives a Global strategy Sharpe of 1.09, against 0.73 in-sample over 1981–2019.
  - All four predictors give positive Sharpe ratios in all six countries, robust to nine more countries and to costs.
  - The summary does not state signs; the original paper uses a positive slope, positive trend, negative equity and negative commodity signs [sign detail unverified].

  — [CFA summary of FAJ 2021](https://rpc.cfainstitute.org/research/financial-analysts-journal/2021/predicting-bond-returns)
- **Time-series momentum.** In Moskowitz, Ooi & Pedersen, 12-month TSMOM is positive for every one of 58 futures, including sovereign bonds, 1985–2009, with partial reversal after about a year. Hurst, Ooi & Pedersen extend this to 67 markets including 15 bond markets over a century — [MOP](https://fairmodel.econ.yale.edu/ec439/jpde.pdf); [AQR data](https://www.aqr.com/insights/datasets/time-series-momentum-original-paper-data); [Hurst, Ooi & Pedersen](https://fairmodel.econ.yale.edu/ec439/hurst.pdf)
- **Cross-country bond momentum and yield-curve momentum.** Cross-country bond momentum is "positive yet fairly small" (Asness et al. 2013). Sihvonen attributes yield-curve momentum to autocorrelation in yield changes rather than in carry — [search summary of Sihvonen, AEA 2022](https://aeaweb.org/conference/2022/preliminary/paper/zGaBAAG8)
- **Newfound on 10Y Treasuries.** Higher carry (curve slope) relative to its own past is a positive indicator of future returns, and combining carry with trend improves risk-adjusted returns. This is practitioner, in-sample research — [Newfound](https://blog.thinknewfound.com/tag/duration)
- **Morgan Stanley QDS.** Five duration signals are individually weak but more reliable combined. This is vendor research — [MSIM QDS](https://www.morganstanley.com/im/en-us/financial-advisor/insights/articles/the-msim-qds-model.html)
- **Macrosynergy duration carry.** It decomposes duration carry into term premium plus roll-down. This is data documentation, not a performance claim — [Macrosynergy duration carry](https://macrosynergy.com/?p=63444)

**FX returns**
- **Lustig, Roussanov & Verdelhan (JFE 2014), "dollar carry".**
  - The average forward discount (foreign minus US short rates) predicts returns on a long-foreign/short-USD basket: about 3% R² at 1 month, rising to about 13–15% at 12 months depending on the draft.
  - A 100bp rise in the average forward discount raises expected excess returns by about 250bp a year.
  - Individual-currency carry gives Sharpe about 0.3, near zero after costs (per the working-paper version).

  — [NBER w16427](https://www.nber.org/papers/w16427.pdf); [MIT version](https://dspace.mit.edu/bitstream/1721.1/114867/1/Verdelhan_Countercyclical.pdf)
- **Carry and global FX volatility.** Global FX volatility innovations price the carry cross-section (more than 90%) — [Menkhoff et al. JF 2012](https://econpapers.repec.org/RePEc:bla:jfinan:v:67:y:2012:i:2:p:681-718)
- **Mixed post-publication evidence.**
  - One paper finds average out-of-sample Sharpe ratios of carry, momentum and value decline after publication, read as mispricing.
  - Jordà & Taylor report strong in- and out-of-sample forecastability from combined carry, momentum and value signals.
  - Another NBER paper finds the dollar-carry model cannot explain the cross-section of currency returns.
  - Authors and years were not confirmed from the snippets.

  — [core.ac.uk](https://core.ac.uk/download/18460402.pdf); [NBER w32900](https://nber.org/system/files/working_papers/w32900/w32900.pdf)
- **Long-history FX tests.** Currency momentum is robust in history back to 1788 unless the sample goes back far enough, and the 1920s–30s serve as a natural out-of-sample test for carry, momentum and value — [WU Vienna conference paper](https://www.wu.ac.at/fileadmin/wu/d/ri/isk/VSFX_2020/1_2a_Chen_FX_History_20200624.pdf); [Glasgow](https://www.gla.ac.uk/media/Media_734975_smxx.pdf)
- **Macrosynergy (vendor) on FX carry.**
  - Naive nominal carry has a long-run Sharpe of 0.4–0.5 with huge episodic drawdowns tied to tightening funding.
  - Real carry has similar correlation but lower accuracy (53.4%, balanced 51.8%).
  - An external-strength macro FX score reports Sharpe of about 0.8 before costs.

  — [Macrosynergy FX carry](https://macrosynergy.com/?p=43153); [FX carry part 1](https://macrosynergy.com/?p=40952)

**Spillovers (established in the prior round, listed for completeness)**
- **Dollar to EM growth.** A 1pp broad-dollar appreciation lowers EM GDP growth by more than 0.3pp after a year, an effect beyond VIX — [Hofmann & Park, BIS QR 2020](https://www.bis.org/publ/qtrpdf/r_qt2012b.htm)
- **Dollar as risk barometer.** "When the dollar is strong, risk appetite is weak" — [Shin 2016](https://www.bis.org/speeches/sp161115.htm)
- **Rate surprises.** An unexpected 25bp cut lifts equities about 1% — [Bernanke & Kuttner 2005](https://doi.org/10.1111/j.1540-6261.2005.00757.x)
- **Yield curve and recessions.** 10Y−3M predicts recessions 2–6 quarters ahead, not next-month returns — [Estrella & Mishkin 1998](https://doi.org/10.1162/003465398557320)
- **Stock–bond correlation regime.** The sign depends on whether growth or inflation uncertainty dominates — [AQR 2023](https://www.aqr.com:443/-/media/AQR/Documents/Alternative-Thinking/A-Changing-Stock-Bond-Correlation_JPM.pdf?sc_lang=en)

### Inferences
- **Inference: what survives out of sample is the same class of signal the prior round found for equities.** That means trend, carry/slope and the dollar: price-based and revision-free. Model-based term-structure factors (CP), macro-augmented regressions and r-star gaps do not have robust out-of-sample records.
- **Inference: forecasting variables vs conditioning variables.**
  - Forecasting: bond trend, curve slope, the average forward discount and the broad dollar.
  - Conditioning: FX volatility and funding stress, which mark when carry and trend break.
  - Labels: policy-rate levels, term premium estimates and r-star.
- **Inference: the DSR trial count must include everything the module ever tests.** The Baltussen et al. holdout (1950–81) supports a preregistered duration test for FinQc on pre-1993 US data. That fits the plan's strictly clean 1973–1984 window, a high-inflation regime in which bond signals should still work, since their holdout was the rising-yield era.

### Gaps
- Bond-only TSMOM Sharpe ratios after 2009, and especially through 2022, were not retrieved.
- No out-of-sample evidence was found for MOVE, the term premium level or SOFR–IORB as predictors of equity or bond returns. They appear only as coincident stress measures.
- Exact signs and weights in Baltussen et al. were not confirmed from the full text.

---

## 5. Bond-specific signals for a holder of bond ETFs (duration timing)

### Takeaway
The best-evidenced duration-timing toolkit for someone holding IEF or TLT-type ETFs is a small, fixed-sign vote with bounded duration (for example 0.5–1.5× benchmark, or a TLT/IEF/SHV switch):
- **Bond trend:** 12-month TSMOM or price vs a 10-month moving average.
- **Curve carry:** 10Y−3M or 10Y−2Y slope relative to its own history.
- **Cross-asset:** lagged equity returns (strong equities, lower bond returns) and commodity returns (rising commodities, lower bond returns).

Term-premium levels, CP factors and macro composites should not drive duration.

### Cited Findings
- All four Baltussen et al. predictors (yield spread, bond trend, equity returns, commodity returns) are positive in all six countries, hold in the 1950–81 out-of-sample period (Sharpe 1.09) and survive costs — [CFA summary](https://rpc.cfainstitute.org/research/financial-analysts-journal/2021/predicting-bond-returns)
- TSMOM is positive for bond futures, with about a 12-month lookback and reversal after about a year — [MOP](https://fairmodel.econ.yale.edu/ec439/jpde.pdf)
- Carry plus trend on 10Y improves risk-adjusted returns (practitioner research) — [Newfound](https://blog.thinknewfound.com/tag/duration)
- The CP factor fails out of sample after 2003 — [Hodrick & Tomunen](https://www.nber.org/papers/w25092)
- **Curve and duration state in 2026 [FRED, computed].**
  - 10Y−2Y fell from 71bp at end-2025 to 19bp on 2026-11-30, the 2026 low: a bear flattening.
  - 10Y−3M was 61bp (range 30–109bp in 2026).
  - 10Y ranged 3.97–5.31% (peak 2026-10-05) and was 4.93% on 2026-11-30.
  - Real 10Y ranged 1.72–2.95% and was 2.78%.

  — [FRED T10Y2Y](https://fred.stlouisfed.org/series/T10Y2Y); [FRED T10Y3M](https://fred.stlouisfed.org/series/T10Y3M); [FRED DGS10](https://fred.stlouisfed.org/series/DGS10); [FRED DFII10](https://fred.stlouisfed.org/series/DFII10)
- From the prior round's local data, IEF and TLT are 97% and 91% explained by weekly Δ10Y and Δ2Y, so duration timing is essentially 10Y timing — [FinQc probe](../global-macro/finqc_empirical_probe.md)

### Inferences
- **Inference: proposed `duration_tilt@1` for preregistration.** Inputs are fixed-sign, monthly, each scored ±1:
  1. 10Y yield below its 12-month average, i.e. bond trend up: long duration.
  2. 10Y−3M slope above its expanding-window median: long, positive carry.
  3. S&P 500 12-month return below its median: long.
  4. Commodity index or oil 12-month return below its median: long.

  The output is a duration multiplier = 1 + 0.25 × (sum/2), bounded to 0.5–1.5. Test on 1962/1973–1992 using FRED yields to build constant-maturity returns, then forward-record. This is my design, not a published rule.
- **Inference: the 2026 reading.** Signals were mixed. Yields rose and then partly retraced: 10Y 4.93% vs about a 4.6–4.8% 12-month average, so trend is near neutral to negative. The slope is positive but flattening, and equity and oil 12-month returns were strong (oil +99% YTD per the prior round). This points to below-benchmark duration, which illustrates why a vote is better than any single signal.
- **Inference: the inflation-regime label decides the hedge.** It determines whether duration hedges equities, with negative stock–bond correlation only in low-inflation regimes. The bond module should therefore publish that label alongside the tilt.

### Gaps
- No free data source for international 10Y bond total returns over 1950–2019 was identified. The FinQc replication would be US-only unless Global Financial Data or similar (paid) is used.

---

## 6. What happened in 2025–2026 that the monitor must handle (verified where possible)

### Takeaway
The block moved from "abundant reserves, falling rates" to "ample-to-tight reserves, rising rates". Verified points:
- ON RRP is essentially empty (about $0.2–0.6bn).
- QT ended on 1 December 2025.
- The SRF lost its aggregate cap on 11 December 2025 and now sees routine month-end usage of $20–75bn.
- SOFR trades above IORB at month-ends.
- The Fed hiked 25bp on 16 September 2026, 12–0, to 3.75–4.00%.
- The 10Y peaked at 5.31% and the Kim–Wright term premium at about 1.10% on 5 October 2026.
- The curve bear-flattened to 19bp, and the broad dollar is up 3.5% YTD.

Abroad, the BoJ hiked to 1.25% amid record intervention, China's 10Y hit record lows near 1.59% while the RMB rose about 4.7%, and USDHKD approached the weak side.

### Cited Findings
- **Fed decision.** FOMC, 16 September 2026: "raise the target range… to 3¾ to 4 percent", vote 12–0, "continuing its policy of maintaining ample reserves" — [Fed press release 2026-09-16](https://www.federalreserve.gov/newsevents/pressreleases/monetary20260916a.htm)
- **Funding rates [FRED, computed].** IORB was 3.90% and EFFR 3.89% on 2026-11-30 — [FRED IORB](https://fred.stlouisfed.org/series/IORB); [FRED EFFR](https://fred.stlouisfed.org/series/EFFR)
- **Next FOMC.** 8–9 December 2026; markets priced a hike at about 99.6% (secondary) — [Bitfinex Alpha](https://blog.bitfinex.com/bitfinex-alpha/bitcoins-weak-november-leaves-december-exposed/)
- **SOFR − IORB [FRED, computed].**
  - Positive on 130 of 476 days since January 2025, with a maximum of +32bp on 2025-10-31.
  - Other peaks: +23bp on 2025-11-03 and +22bp on 2025-11-28, 2025-12-01 and 2025-12-31.
  - In November 2026 it moved between −2 and +8bp intra-month and hit +13bp on 2026-11-30 (month-end).

  — [FRED SOFR](https://fred.stlouisfed.org/series/SOFR)
- **SRF usage (`RPONTTLD`) [FRED, computed].**
  - Records of $74.6bn on 2025-12-31 and $50.35bn on 2025-10-31.
  - $41.7bn on 2026-11-30 and $34.0bn on 2026-12-01, against about $0 on most November 2026 days.

  — [FRED RPONTTLD](https://fred.stlouisfed.org/series/RPONTTLD)
- **SRF rule change.** Standing overnight repo operations moved to full allotment with no aggregate limit effective 11 December 2025 — [NY Fed operating policy 251210](https://www.newyorkfed.org/markets/opolicy/operating_policy_251210)
- **ON RRP [FRED, computed].** $0.24–0.57bn in late November 2026 — [FRED RRPONTTLD](https://fred.stlouisfed.org/series/RRPONTTLD)
- **Reserves.** The weekly average was $2,963.7bn (week to 2026-11-25) [FRED, computed]. H.4.1 showed T-bill holdings up $387bn y/y and MBS down $183bn y/y — [FRED WRESBAL](https://fred.stlouisfed.org/series/WRESBAL); [H.4.1](https://www.federalreserve.gov/releases/h41/current/)
- **QT, reserve-management purchases (RMPs) and the reserves review.**
  - QT ended on 1 December 2025; RMPs began in December 2025.
  - They were about $40bn a month, cut to $10bn by June 2026 and paused from mid-August to mid-October 2026.
  - A task force is reviewing the ample-reserves regime.

  — [Fed MPR July 2026](https://www.federalreserve.gov/monetarypolicy/2026-07-mpr-part2.htm); [Bloomberg 2026-09-14](https://www.bloomberg.com/news/articles/2026-09-14/fed-prolongs-pause-on-reserve-management-purchases-to-mid-oct)
- **RMP mechanics.** A NY Fed Teller Window piece (March 2026) describes how RMPs are implemented to keep reserves ample — [Teller Window](https://tellerwindow.newyorkfed.org/2026/03/31/the-implementation-of-reserve-management-purchases-to-maintain-ample-reserves/)
- **Yields and term premium [FRED, computed].**
  - 10Y: max 5.31% on 2026-10-05 (min 3.97% on 2026-02-27).
  - 2Y: max 4.92% on 2026-09-28; 4.74% on 2026-11-30.
  - Kim–Wright 10Y TP: max 1.097% on 2026-10-05; 0.873% on 2026-11-27.

  — [FRED DGS10](https://fred.stlouisfed.org/series/DGS10); [FRED THREEFYTP10](https://fred.stlouisfed.org/series/THREEFYTP10)
- **Dollar [FRED, computed].** The broad dollar went from 119.75 at end-2025 to 123.99 on 2026-11-27 (+3.5%), with a low of 117.44 on 2026-01-29 and a high of 124.10 on 2026-11-25 — [FRED DTWEXBGS](https://fred.stlouisfed.org/series/DTWEXBGS)
- **Treasury issuance, November 2026 refunding.**
  - Nominal coupon and FRN auction sizes are expected to stay unchanged "for the next several quarters".
  - TIPS sizes are unchanged; a short-dated CMB was possible around end-November, and bill sizes rise across the curve in January.
  - TD Securities forecast about $678bn of net bill supply for November 2026–January 2027.
  - Wells Fargo sees the bill share reaching 24%, against TBAC's recommended 15–20%.
  - The press-release URL is my best match among the search results.

  — [Treasury press release](https://home.treasury.gov/news/press-releases/sb0678); [TBAC Q4 2026 presentation](https://home.treasury.gov/system/files/221/TreasuryPresentationToTBACQ42026.pdf); [TBAC financing table 2026-11-04](https://home.treasury.gov/system/files/221/TBACRecommendedFinancingTableByRefundingQuarter-11042026.pdf)
- **ECB.** An enhanced euro repo facility for non-euro central banks (EUREP) was announced in February 2026, applying from Q3 2026 with drawings possible from Q4 2026. This is relevant to global funding-stress backstops — [ECB press release 2026-02-14](https://ecb.europa.eu/press/pr/date/2026/html/ecb.pr260214~076e09a6cc.en.html)
- **Japan, China and HK.** See sections 2 and 3: BoJ at 1.25%, record intervention, 10Y JGB about 3.12%; CGB 10Y record low 1.587%; USDCNY 6.66; USDHKD 7.8486 peak.
- **r-star.** HLW is about 1% or slightly below — [St Louis Fed](https://www.stlouisfed.org/on-the-economy/2026/may/comparing-fomc-estimate-r-star-alternative-estimates)

### Inferences
- **Inference: the module must be month-end aware.** With SRF at full allotment and ON RRP empty, SRF usage and SOFR–IORB spikes on month-, quarter- and year-end are now routine. Raw thresholds would fire a false alarm every month-end.
  - Use a "non-calendar-day" filter: exclude the last business day and the first 2 business days of a month, plus mid-month Treasury settlement dates.
  - Alternatively, compare against the same calendar day in prior months.
  - Fire a stress alert only when SOFR − IORB > 5bp, or SRF > $10bn, on non-calendar days, or when month-end peaks exceed the previous 12 month-end peaks.
- **Inference: the regime break.** Pre-2025 funding indicators were mute because reserves were abundant and ON RRP was large. So expanding-window percentiles over 2018–2024 will make any 2025–2026 reading look extreme. Use fixed, economically motivated thresholds (bp over IORB) rather than percentiles for the funding sub-block.
- **Inference: bear flattening and inflation.** 2Y +127bp vs 10Y +75bp YTD, with a hiking Fed and a term premium of about 0.9–1.1%, is a policy-driven tightening. Combined with the prior round's near-zero stock–bond correlation (+0.16 in 2026), rate signals for equities are least reliable now.

### Gaps
- The date and size of the December 2025 Fed cut were not re-verified. The MPR confirms only that the range was 3.50–3.75% through July 2026.
- Whether RMPs resumed after mid-October 2026 is unclear: one low-authority site reports only reinvestment purchases in November.
- The current bill share of marketable debt and the 2026 MOVE level were not obtained.
- The reason for the September hike (inflation data) was not retrieved.

---

## 7. Point-in-time pitfalls by series (release time, revisions, methodology breaks)

### Takeaway
Market-price series (yields, policy rates, SOFR, FX, repo usage) are revision-free and need only a correct availability lag. The dangerous ones fall into four groups:
- **Model outputs re-estimated over full history:** ACM, Kim–Wright, HLW r-star, NFCI. Store every download as a vintage and never use the current history in backtests.
- **Series with methodology or definition breaks:** STLFSI v4, M1 2025, the Atlanta MPT fed funds→SOFR switch, LIBOR to SOFR in 2021–2023, and the China MLF/LPR reforms.
- **Series with variable release dates:** China monthly money data, BIS GLI.
- **Truncated or stale FRED series:** ICE OAS is limited to 3 years; the IMF China discount rate stops in 2025-06.

### Cited Findings / series table

| Series | Source / ID | Start | Availability rule for `pit.py` | Revisions / breaks |
|---|---|---|---|---|
| UST CMT yields, real yields | FRED `DGS2`, `DGS10`, `DFII10`, `T10Y2Y`, `T10Y3M` | 1976 / 1962 / 2003 / 1976 / 1982 | Next business day (conservative) | None |
| EFFR, SOFR, TGCR, SOFR99 | FRED; NY Fed | 2000 / 2018 | Next business day morning. NY Fed publishes SOFR and EFFR the following morning [unverified time] | Rare same-day corrections [unverified] |
| IORB | FRED `IORB` | 2021-07-29 | Known at FOMC statement time, effective the next day | Replaced IOER in July 2021, so splice IOER before then |
| SRF and ON RRP usage | FRED `RPONTTLD` (not `RPONTSYD`), `RRPONTTLD` | 2000 / 2003 | Same day (afternoon results); FRED next day | SRF cap removed 2025-12-11 ([NY Fed](https://www.newyorkfed.org/markets/opolicy/operating_policy_251210)). Units are billions, while WALCL is millions (prior round) |
| Reserves | FRED `WRESBAL` | 2002-12 | H.4.1 Thursday 16:30 ET | Weekly average vs Wednesday level (prior round) |
| OFR repo | OFR STFM API | ~2019+ | Cleared repo T+1, tri-party T+2 | Preliminary later replaced by final ([OFR](https://www.financialresearch.gov/short-term-funding-monitor/datasets/repo/)) |
| NY Fed RDE | NY Fed | 2024 product (history back-estimated) | Monthly | Model-based; NY Fed itself cautions on interpretation ([Perli](https://www.newyorkfed.org/newsevents/speeches/2026/per260326)) |
| Kim–Wright TP | FRED `THREEFYTP10` | 1990 | Last obs 2026-11-27 when checked on 2026-12-02, so about a 3–4 business-day lag [FRED, computed] | Model; history can change [unverified]. Store vintages |
| ACM TP | NY Fed xls | ~1961 | Unknown lag | Model re-estimation; store vintages [unverified] |
| HLW r-star | NY Fed | 1960s | Quarterly on scheduled dates (2026: 20 Mar, 29 May, 27 Aug, 27 Nov) ([NY Fed](https://www.newyorkfed.org/research/policy/rstar)) | Re-estimated each release [unverified] |
| Atlanta MPT | Atlanta Fed | — | Previous day's data ([Atlanta Fed](https://www.atlantafed.org/research-and-data/data/market-probability-tracker)) | Underlying moved from fed funds to SOFR options |
| Shadow rates | Wu–Xia; Krippner (RBNZ) | 1990s | — | Wu–Xia suspended 2022; Krippner depends on the lower-bound assumption |
| MOVE | ICE (licensed) | 1988/1996 | Same day close | Proprietary methodology; licence restricts redistribution |
| Broad, AFE, EM dollar | FRED `DTWEXBGS`, `DTWEXAFEGS`, `DTWEXEMEGS` | 2006 | H.10 weekly, so lag 1 week (prior round) | Low. Pre-2006 needs `DTWEXM`/`TWEXMMTH` splice (prior round) |
| Real broad dollar | FRED `RTWEXBGS` | 2006 | Monthly | CPI-based, so revisable [unverified] |
| H.10 FX (USDCNY, USDJPY, USDHKD) | FRED `DEXCHUS`, `DEXJPUS`, `DEXHKUS` | 1971/1981 | Last obs 2026-11-23 when checked 2026-12-02, so about a 1-week lag [FRED, computed] | Noon NY buying rates, not the onshore fixing |
| JGB 10Y | FRED `IRLTLT01JPM156N` (monthly OECD) | 1989 | Lags 1–2 months [FRED, computed] | Use MoF Japan daily for timely data [unverified] |
| China discount rate | FRED `INTDSRCNM193N` | 1990 | **Stale: last obs 2025-06** [FRED, computed] | Do not use |
| HY OAS | FRED `BAMLH0A0HYM2`, `BAMLHE00EHYIOAS` | Truncated to 2023-12 [FRED, computed] | Next day | ICE licence limits history; use `BAA10Y` for long tests (prior round) |
| DR007, R007, SHIBOR | CFETS / chinamoney; Tushare; AKShare | DR007 2014 [unverified] | Same day after close | R007 includes non-bank borrowing and is spikier than DR007 [unverified] |
| 7-day RR rate, LPR, MLF | PBoC; NIFC | — | LPR on the 20th each month [unverified time] | Main policy rate became the 7-day RR in 2024–2025; MLF repriced or reformed [unverified] |
| CGB yields | ChinaBond curve; AKShare | 2002+ [unverified] | Same day | ChinaBond valuation vs CFETS curve differ slightly [unverified] |
| USDCNY fixing, CFETS index | CFETS | 2006 / 2015 | Fixing 9:15 Beijing daily; CFETS index weekly [unverified] | Counter-cyclical factor (2017–2018 and later, opaque); CFETS weights change every January ([investing.com CN](https://cn.investing.com/analysis/article-200496889)) |
| TSF, M1, M2, loans | PBoC; Tushare `sf_month`, `cn_m` | 2002+ | Actual release date, about the 13th–15th of month t+1 (October 2026 data on 13 November) ([光明网](https://m.gmw.cn/2026-11/13/content_1304585914.htm)) | M1 redefined January 2025, back-revised to January 2024 ([界面](https://www.jiemian.com/article/12064207.html)); TSF definition expanded several times [unverified] |
| HIBOR, Aggregate Balance | HKMA daily | 1990s | About 7pm HKT the same day ([HKMA](https://www.hkma.gov.hk/eng/data-publications-and-research/data-and-statistics/daily-monetary-statistics/)) | AB moves only on CU triggers, issuance and dividends, so it is step-like |
| BIS GLI | BIS | 2000 | About 4 months after quarter-end | Revised; EMDE method change at end-Q3 2025 ([BIS](https://www.bis.org/statistics/gli2601.htm)) |
| NFCI, STLFSI4 | FRED | 1971 / 1993 | Weekly; about a 5-day lag | NFCI re-weighted weekly; STLFSI v4 (November 2022) uses Term SOFR ([FRED STLFSI4](https://fred.stlouisfed.org/series/STLFSI4)) |

### Inferences
- **Inference: LIBOR break.** Any spread built on LIBOR (TED, FRA–OIS) ends in 2021–2023. Build a stitched "unsecured funding stress" series instead: TED (3M LIBOR − bill) before 2018, then 3M financial CP − 3M bill (`DCPF3M − DTB3`, from 1997), with `SOFR − IORB` as the post-2018 repo complement. Version it as a new id at each splice.
- **Inference: H.10 lag.** FRED FX lags about a week. The China and HK sub-blocks therefore need same-day local sources: CFETS fixing and CNY/CNH from Tushare or AKShare, and USDHKD from HKMA or the exchange. FRED should serve only as a long-history backfill.
- **Inference: store model outputs as vintages from now on.** Treat ACM, Kim–Wright, HLW and RDE strictly as briefing labels until enough vintages accumulate. The dated folder structure (`data/macro/<source>/<series>/<vintage>`) already supports this.

### Gaps
- Exact publication times (SOFR and EFFR morning release, LPR hour, CFETS index day) and revision policies for Kim–Wright and ACM were not verified from primary pages this session.

---

## 8. Recommended sub-structure, shortlist of 2–4 indicators per sub-block, and what the module should output

### Takeaway
Seven sub-blocks, each with two to four free, mostly revision-free indicators. The module outputs three things:
1. **A state label per sub-block:** three levels with fixed, preregistered thresholds.
2. **Three bounded scores:** US rates pressure, funding and dollar stress, China/HK monetary ease.
3. **Event alerts with explicit firing rules.**

Only signals with out-of-sample evidence (bond trend/carry for duration; the broad dollar and the prior round's US 10Y/CN–US spread for equities) may feed positions, and only after a preregistered holdout. Everything else feeds the AI brief and the forecast ledger. This follows from the evidence:
- Composites do not add out-of-sample power (prior round).
- MCI-style weighted indices were abandoned.
- Term premia and r-star are model-dependent.
- Funding indicators underwent a regime break in 2025, so they suit fixed-threshold alerts rather than percentile scores.

### Cited Findings (supporting design choices)
- Equal-weighted or expanding-window z-score themes with strict point-in-time construction are the most transparent professional template. Macrosynergy reports naive Sharpe 0.4–1, vendor-tested — [Macrosynergy method](https://macrosynergy.com/academy/macro-quantamental-factors)
- Combining many predictors helps only by shrinkage toward the mean, and 16-signal OLS failed locally (−166% R²) — [FinQc global-macro](../global-macro.md); [RSZ 2010](https://doi.org/10.1093/rfs/hhp063)
- MCI weights are uninformative under uncertainty, and the Bank of Canada discontinued its index — [BoC archive](https://bac-lac.wayback.archive-it.org/web/20061206230206/http://www.bankofcanada.ca/en/rates/mci2.html)
- ACM and Kim–Wright give different 2026 term premium paths — [IndraStra](https://www.indrastra.com/2026/11/long-treasury-yields-have-changed-their.html); [FRED THREEFYTP10](https://fred.stlouisfed.org/series/THREEFYTP10)
- Bond trend, slope and cross-asset signals are robust out of sample — [Baltussen et al.](https://rpc.cfainstitute.org/research/financial-analysts-journal/2021/predicting-bond-returns)
- The dollar carry predicts the dollar basket, and FX volatility prices carry crashes — [LRV](https://www.nber.org/papers/w16427.pdf); [Menkhoff et al.](https://econpapers.repec.org/RePEc:bla:jfinan:v:67:y:2012:i:2:p:681-718)
- A sharp yen appreciation marked the August 2024 deleveraging — [BIS Bulletin 90](https://www.bis.org/publ/bisbull90.htm)
- The 2Y is the preferred stance indicator — [Gertler & Karadi](https://www.nber.org/system/files/working_papers/w19260/revisions/w19260.rev2.pdf)

### Inferences (design proposal, my own)

**Sub-blocks and indicators.** All are daily unless stated. "Free" means free with history.

| Sub-block | Indicators (2–4) | Source | What it is for | Evidence class |
|---|---|---|---|---|
| A. Policy stance and expectations | (1) 2Y − EFFR, i.e. the implied path over about 2 years; (2) Δ2Y over 3 months; (3) real policy rate EFFR − Cleveland 1Y expected inflation, minus HLW r* (monthly or quarterly, label only); (4) Atlanta MPT next-meeting probability (brief only) | FRED `DGS2`, `EFFR`; Cleveland Fed; NY Fed; Atlanta Fed | Tightening / neutral / easing label | Label. Policy-rate direction has the wrong sign for equity timing (prior round) |
| B. Curve level, slope, real yield, term premium | (1) 10Y level and 6-month change; (2) 10Y−3M slope; (3) real 10Y `DFII10`; (4) Kim–Wright TP with an ACM cross-check | FRED; NY Fed | Duration tilt inputs; recession label (slope); "term premium shock" label | Trend and slope are out-of-sample robust for bonds; 10Y↓ is exploratory for A-shares; TP is a label |
| C. Rates volatility | (1) 21-day realised vol of daily ΔDGS10 (bp/day, annualised); (2) the same for ΔDGS2; (3) MOVE if licensed | FRED; ICE | Normal / elevated / stress label; scaler for duration exposure | Conditioning variable; no out-of-sample return evidence found |
| D. Funding and dollar liquidity stress | (1) SOFR − IORB and SOFR99 − IORB on non-calendar days; (2) SRF usage `RPONTTLD` vs prior month-ends; (3) reserves `WRESBAL` (level and 13-week change), with NY Fed RDE monthly; (4) 3M financial CP − 3M bill | FRED; NY Fed; OFR | Alerts; "reserve scarcity" label | Coincident stress; fixed thresholds |
| E. Credit (shared with the equity module) | (1) `BAA10Y` 3-month change; (2) HY OAS (3-year history only) for the current state | FRED | Confirmation | Established in prior round |
| F. Dollar, FX and carry | (1) broad dollar `DTWEXBGS` 6-month change; (2) EM dollar `DTWEXEMEGS` 3-month change; (3) USDJPY 10-day change z-score plus US–JP 2Y spread; (4) G10 FX realised vol (basket from H.10 or Tushare FX) | FRED; local | Dollar regime label; carry-unwind alert | Dollar is out-of-sample useful (prior round; LRV); yen move is an event flag |
| G1. China money and rates | (1) DR007 − 7-day RR rate (20-day average); (2) CGB 10Y level and 6-month change, plus CN–US 10Y spread; (3) USDCNY fixing − spot and CNH − CNY; (4) TSF stock y/y and new-definition M1 y/y (monthly) | Tushare/AKShare, CFETS, ChinaBond, PBoC | China easing/tightening label; RMB pressure alert | CN–US spread exploratory (prior round); rest are labels |
| G2. Hong Kong | (1) 1M HIBOR − 1M Term SOFR; (2) Aggregate Balance level and change; (3) USDHKD distance to 7.85 | HKMA | HK liquidity label; weak-side alert | Mechanical (LERS); label and alert |

**Output design.**
1. **State labels.** One per sub-block, with three levels: easing/neutral/tightening for A, B and G1, or normal/elevated/stress for C, D, F and G2. Rules:
   - Thresholds are fixed and written in the preregistration.
   - Fixed economic thresholds for funding and HK (bp over IORB, $bn SRF, 7.845 HKD).
   - Expanding-window percentiles (80th/95th) for volatility and dollar moves.
   - Hysteresis: two consecutive closes to switch.
   - Each label is versioned (e.g. `rates_state@1`).
2. **Three scores in [−1, +1].** Each is an equal-weight average of the sub-block's ±1 or 0 votes:
   - **US rates pressure** = A + B + C.
   - **Funding and dollar stress** = D + F (plus E as confirmation).
   - **China/HK monetary ease** = G1 + G2.

   They stay separate and are never summed into one number, matching the module-not-composite principle. Only scores that pass a holdout may feed position rules:
   - US rates pressure feeds `duration_tilt@1`, after the 1973–1992 test.
   - Dollar stress feeds the prior round's `us_exposure@2` candidate.
   - China ease feeds the E4 forward test.
3. **Alerts** (event flags, logged to the brief). Examples:
   - SOFR − IORB > 10bp on a non-calendar day.
   - Month-end SRF usage above the maximum of the prior 12 month-ends.
   - 21-day 10Y realised vol above the 95th percentile.
   - Broad dollar 3-month change above +4%.
   - USDJPY −5% in 10 days, i.e. yen appreciation.
   - USDHKD ≥ 7.845, or a CU trigger reported by HKMA.
   - CNH − CNY > 300 pips, or fixing−spot at its widest in 12 months.
   - 2Y −50bp in 20 days, a repricing to cuts.
   - FOMC, BoJ or PBoC decision days as calendar labels.
4. **Conditioning label exported to other modules.** The inflation regime, from the sign of the 52-week rolling stock–bond correlation plus breakevens (prior round), tells the equity module which sign the rate signals take. The bond module tells holders whether duration is currently a hedge.
5. **Forecast ledger hooks.** Brier-scored weekly forecasts in `ledger/forecasts/`, e.g. "SRF usage > $50bn by year-end", "Fed hike at next FOMC" (benchmark against MPT/FedWatch), "USDJPY < 150 in 3 months", "HKMA weak-side trigger in Q1".

**Current reading (2026-12-02, illustrative, under the proposed rules).**
- **A tightening:** 2Y − EFFR is +85bp and a hike is priced.
- **B tightening to neutral:** 10Y is 4.93%, up 75bp YTD but below its 5.31% peak; the slope is positive and flattening; TP is 0.87.
- **C elevated:** not computed.
- **D elevated at month-end, normal intra-month:** SOFR − IORB was +13bp and SRF $41.7bn on 2026-11-30, versus about 0 on most days.
- **F dollar tightening:** +3.5% YTD; USDJPY near intervention levels.
- **G1 easing:** CGB at a record low and RMB strong, while the PBoC leans against appreciation.
- **G2 neutral with a weak-side watch:** USDHKD 7.84, Aggregate Balance about HK$54bn.

### Gaps
- Thresholds above are proposals and have not been back-tested. Each must go through preregistration and count toward the DSR trial budget.
- Realised rates-vol percentiles, G10 FX vol and HIBOR−SOFR were not computed in this session.
- No source tests whether sub-block labels like these improve equity or bond outcomes out of sample. The only out-of-sample evidence is for the individual price signals noted in section 4.
