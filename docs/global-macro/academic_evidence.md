# Academic evidence: do macro and liquidity variables predict equity and bond returns out of sample, and does more complexity help?

Scope: aggregate (index-level) predictability for monthly or weekly timing of equity exposure, plus bond risk premia. Researched 2026-12-01.

How sourced each claim is:
- **[v]**: checked this session against the paper's own text, abstract or listing.
- **[bk]**: taken from background knowledge of a well-known published paper. The link points to the primary source (DOI or journal page), but I did not re-open it this session. These are standard results, but the report writer should treat any **[bk]** number as needing a check before it is quoted as exact.
- **[sec]**: from a secondary summary (blog, replication README, news). Weaker.

Abbreviations: IS = in-sample; OOS = out-of-sample; R²OS = Campbell–Thompson out-of-sample R² against the historical-mean forecast; CER = certainty-equivalent return gain.

## 1. Which variables still predict the aggregate equity premium out of sample? (Welch & Goyal 2008; Goyal, Welch & Zafirov 2024; Campbell & Thompson 2008)

### Takeaway
Almost all of the 40-odd published predictors fail out of sample against the historical-mean forecast, and many fail in-sample once the sample is extended to 2021. A few survive with small monthly R²OS (well under 1%). Interest-rate variables are among them: the T-bill rate and the long-term yield. Campbell–Thompson-style restrictions (correct coefficient sign, no negative premium forecasts) turn many forecasts from harmful into slightly positive. Even then, a small R²OS can still be economically meaningful for a mean-variance timer.

### Cited Findings
- **Welch & Goyal (2008, RFS 21(4))** [bk]:
  - What they tested: the classic predictors, mostly valuation ratios (D/P, D/Y, E/P, B/M), rates and spreads (T-bill rate, long-term yield, term spread, default spread and default return), plus inflation, net equity expansion, the consumption-wealth ratio (cay), stock variance and the investment/capital ratio.
  - Data: annual from the 1870s, quarterly from 1947, monthly from 1927, all through 2005.
  - Result: most models were unstable or even spurious, and performed poorly both in-sample and out-of-sample over roughly the prior 30 years. They would not have helped a real-time investor time the market.
  - Source: [Welch & Goyal 2008, RFS](https://doi.org/10.1093/rfs/hhm014)
- **Goyal, Welch & Zafirov (2024, RFS 37(11):3490–3557)** [v]:
  - What they tested: 29 variables from 26 papers published after GW2008, plus the original 17.
  - Sample: each variable's original sample period, extended to end-2021.
  - In-sample: more than one-third of the newer variables no longer show significance even in-sample.
  - Out-of-sample: of those still significant in-sample, about half perform poorly out-of-sample. Only "a small number" do reasonably well on both measures.
  - Source: [RePEc listing](https://ideas.repec.org/a/oup/rfinst/v37y2024i11p3490-3557..html); [SFI listing](https://sfi.ch/en/publications/a-comprehensive-2022-look-at-the-empirical-performance-of-equity-premium-prediction)
- The 2021 working-paper version of GWZ was blunter: much of the literature "seems obsolete", and a majority of variables lack empirical support even in-sample [v, via search snippet of the SFI WP 21-85 listing] — [SFI WP 21-85](https://www.sfi.ch/en/publications/n-21-85-a-comprehensive-look-at-the-empirical-performance-of-equity-premium-prediction-ii)
- **Independent replication of GWZ** [sec]. Public data, main sample Jan 1927–Dec 2021, with OOS R² computed Campbell–Thompson style (negative forecasts set to zero):
  - 11 of 40 predictors beat the historical mean OOS at the 10% level; 7 are jointly significant.
  - Monthly survivors: T-bill rate (tbl) R²OS 0.41%; long-term yield (lty) 0.48%; inflation (infl) 0.22%, significant at 10% only.
  - Lower-frequency survivors: quarterly bank credit standards (crdstd) 4.14%, and annual consumption growth (gpce) 3.38%.
  - crdstd's gains come mostly from 2000–2002, which matches a GWZ warning.
  - Caveats: these numbers are the replicator's, not GWZ's own table, and the GWZ columns in the README were transcribed, not checked.
  - Source: [GitHub replication of GWZ](https://github.com/giacomobandinelli/equity-premium-prediction-replication)
- Another source summarising GWZ says almost all equity premium prediction is "weak and unstable" OOS. A separate paper that reuses GWZ data reports counts of significant predictors that do not match GWZ's, so the exact counts are disputed [sec] — [search results incl. arXiv 2501.03938](https://arxiv.org/pdf/2501.03938)
- **Campbell & Thompson (2008, RFS 21(4))** [bk]:
  - Imposing weak economic restrictions makes many predictors beat the historical mean OOS. The restrictions are: set the slope to zero when it has the "wrong" sign, and truncate negative premium forecasts at zero. (They also consider fixed-coefficient valuation-based forecasts, such as the earnings yield adjusted for growth.)
  - The resulting monthly R²OS are small, at most about 1%.
  - These are still economically meaningful. A mean-variance investor's proportional gain in expected return is roughly R²OS divided by the squared monthly Sharpe ratio, and that squared Sharpe ratio is itself only about 1%.
  - Source: [Campbell & Thompson 2008, RFS](https://doi.org/10.1093/rfs/hhm055)
- **Rapach & Zhou (2013 Handbook of Economic Forecasting survey)** [bk]: OOS equity-premium predictability exists but is small, and it is concentrated in recessions and bad times. Methods that impose economic restrictions, combine forecasts, or shrink toward the mean are the most reliable — [Rapach & Zhou 2013, Handbook of Economic Forecasting vol 2A](https://doi.org/10.1016/B978-0-444-53683-9.00006-2)
- Other ways to stabilise forecasts that improve OOS performance [bk]:
  - Economic constraints, such as bounds on the conditional Sharpe ratio and non-negative premia — [Pettenuzzo, Timmermann & Valkanov 2014, JFE](https://doi.org/10.1016/j.jfineco.2014.07.015)
  - Time-varying coefficients — [Dangl & Halling 2012, JFE](https://doi.org/10.1016/j.jfineco.2012.04.003)

### Inferences
- The variables in the user's proposed small core (the T-bill rate or policy rate, and the long-term Treasury yield) belong to the short list of predictors that still show small positive monthly R²OS over 1927–2021 in the replication. Valuation ratios do not, nor do most "novel" macro series.
- Typical surviving monthly R²OS is about 0.2–0.5%. Any composite claiming several percent monthly R²OS from macro data should be presumed overfit until a holdout shows otherwise.
- The Campbell–Thompson restrictions are a cheap, preregisterable design choice: sign restriction plus non-negative premium. They should be the default in FinQc's exposure factor.

### Gaps
- I could not open GWZ's full text this session. Their exact table of surviving variables, and the R²OS values in their own words, are not verified here. The replication is the only variable-level source above.
- Whether the GWZ survivors (tbl, lty) remain significant after 2021 (the 2022–2025 rate shock) is not established in any paper I found.

## 2. Does combining many predictors help? (Forecast combination, diffusion indexes/PCA, shrinkage, bond risk premia, FRED-MD)

### Takeaway
Combining many weak predictors helps, but only through heavy averaging and shrinkage. Equal-weight forecast combination, the first few principal components, and PLS or elastic-net combination all reduce forecast variance and give modest, more stable OOS gains than any single variable. The gains are small and concentrated in recessions. Sophisticated combination weights rarely beat a simple mean.

For bonds, factors extracted from 100+ macro series looked strongly predictive in revised data. Much of that edge shrinks or disappears with real-time vintages and small-sample bias corrections.

### Cited Findings
- **Rapach, Strauss & Zhou (2010, RFS 23(2))** [bk]:
  - Data: quarterly, 15 Goyal–Welch-type variables, 1947–2005, with OOS windows starting 1965, 1976 and 2000.
  - Individual predictors fail OOS, but a simple combination (mean, median, trimmed mean, discounted-MSPE weights) delivers consistent, statistically and economically significant OOS gains.
  - Why it works: combination cuts forecast variance and stabilises the forecast, and the combined forecast is linked to real-economy fluctuations (business-cycle variables).
  - Source: [Rapach, Strauss & Zhou 2010, RFS](https://doi.org/10.1093/rfs/hhp063)
- **Neely, Rapach, Tu & Zhou (2014, Management Science 60(7):1772–1791)** [v for the qualitative findings]:
  - Monthly US data. Technical indicators (moving averages, momentum and volume-based rules on the S&P 500) have statistically and economically significant IS and OOS power, matching or exceeding 14 macro variables.
  - Technical indicators pick up the typical decline in the equity premium near business-cycle peaks; macro variables pick up the rise near troughs.
  - Combining the two, via principal components of both sets, significantly improves forecasts.
  - Sample: the working-paper version is reported as 1960–2008 [sec]. My recollection of the published version is 1950:12–2011:12 with OOS from 1966 [bk].
  - Sources: [St. Louis Fed WP 2010-008](https://files.stlouisfed.org/files/htdocs/wp/2010/2010-008.pdf); [RePEc listing](https://econpapers.repec.org/RePEc:inm:ormnsc:v:60:y:2014:i:7:p:1772-1791)
- **Diffusion indexes, Stock & Watson (2002, JASA and JBES)** [bk]: forecasts using a few principal components from 100–200+ US macro series beat autoregressions, small VARs and leading-indicator models for real activity and inflation. That is a macro-forecasting result, not an equity-return result — [Stock & Watson 2002, JASA](https://doi.org/10.1198/016214502388618960)
- **FRED-MD, McCracken & Ng (2016, JBES 34(4))** [bk]: a public monthly database of ~130 US macro series, updated monthly with vintages. Its factors closely track the Stock–Watson factors, and the first factor is essentially real activity/employment — [McCracken & Ng 2016, JBES](https://doi.org/10.1080/07350015.2015.1086655)
- **Ludvigson & Ng (2009, RFS 22(12))** [bk]:
  - Data: factors from 132 monthly macro series, 1964–2003.
  - Real-activity and inflation factors predict one-year excess Treasury returns beyond the forward-rate (Cochrane–Piazzesi) factor, with evidence also out of sample. The implied bond risk premia are countercyclical.
  - Source: [Ludvigson & Ng 2009, RFS](https://doi.org/10.1093/rfs/hhp081)
- **Equity analogue, Ludvigson & Ng (2007, JFE)** [bk]: factors from about 380 series predict market excess returns and volatility — [Ludvigson & Ng 2007, JFE](https://doi.org/10.1016/j.jfineco.2005.12.002)
- **Real-time critique, Ghysels, Horan & Moench (2018, RFS 31(2):678–714; NY Fed Staff Report 581)** [v]:
  - Using real-time instead of revised macro data "significantly diminishes" IS and OOS Treasury return predictability.
  - A "sizeable fraction" of the bond return predictability documented with revised macro data appears spurious.
  - Much of the predictive power comes from the revision and publication-lag components.
  - Real-time survey forecasts contain orthogonal, genuinely useful information.
  - Sources: [NY Fed SR581](https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr581.html); [RFS RePEc](https://econpapers.repec.org/RePEc:oup:rfinst:v:31:y:2018:i:2:p:678-714.)
- **Small-sample bias, Bauer & Hamilton (2018, RFS)** [bk]: with persistent regressors and overlapping returns, bootstrap tests that impose the null leave much weaker evidence that macro variables add to the yield curve for predicting bond returns. Much of it is consistent with the "spanning hypothesis" — [Bauer & Hamilton 2018, RFS](https://doi.org/10.1093/rfs/hhx116)
- **Machine learning for bonds, Bianchi, Büchner & Tamoni (2021, RFS)** [bk]: neural networks on yields plus a large macro panel (FRED-MD) improve OOS bond excess-return forecasts over linear and PCA benchmarks. The evidence is weaker once real-time data are taken into account — [Bianchi, Büchner & Tamoni 2021, RFS](https://doi.org/10.1093/rfs/hhaa062)
- **Combining many anomaly portfolios, Dong, Li, Rapach & Zhou (2022, JF)** [bk]: combining about 100 long-short anomaly returns through forecast combination and shrinkage (elastic net plus combination) gives significant monthly OOS predictability of the market excess return. A dimension-reduction or shrinkage step is essential; unrestricted OLS on all predictors fails — [Dong, Li, Rapach & Zhou 2022, JF](https://doi.org/10.1111/jofi.13099)

### Inferences
- "More variables" helps only when the method behaves like averaging toward the historical mean: equal-weight combination, the first one to three PCs, or ridge/elastic net shrunk toward zero. Combination's gains come mainly from variance reduction, not from discovering new signal.
- For the user's composite, a 100-series global monitor reduces in practice to a handful of factors: real activity, inflation, rates or term structure, dollar or risk appetite, and commodity/inflation. A small core plus trend and volatility likely captures most of whatever is extractable.
- The bond-predictability results that motivate macro composites (Ludvigson–Ng) are the ones most damaged by real-time data. Market-price predictors (yields, curve, spreads, equity trend and volatility) carry no revision risk.

### Gaps
- I did not find a clean study that directly answers whether the first PC of FRED-MD beats a 3–5 variable core for monthly equity-index timing in real-time vintages. This is a testable FinQc experiment.
- Exact R²OS and CER numbers for Rapach–Strauss–Zhou and Neely et al. were not verified this session. A search snippet attributed "R²OS 1.18%, CER 2.97%" to a combined forecast, but I could not confirm which paper or table it belongs to, so I have not used it.

## 3. The "virtue of complexity" debate: Kelly, Malamud & Zhou (JF 2024) and its critics (2023–2025)

### Takeaway
KMZ claimed that heavily over-parameterised ridge(less) regressions improve OOS market timing, even with 12-month training windows. Their setup used thousands of random Fourier features (RFF) of about 15 Goyal–Welch predictors. By late 2025 a cluster of critiques argued the headline market-timing result is not evidence of learning from macro data: Nagel, Buncic, Cartea–Jin–Shi, Berk, Elmore–Strauss and Fallahgoul. The main mechanism they identify is a mechanically induced, volatility-timed momentum strategy.

Kelly & Malamud replied in November 2025 that the critiques do not undermine their theory. No published resolution exists as of December 2026. The prudent reading is that complexity does not let you extract macro timing signals from short samples. Volatility-scaled trend is a simple, transparent strategy that captures most of what the complex model delivered.

### Cited Findings
- **KMZ (JF 2024, 79(1):459–503)** [v for setup, via Nagel's description]:
  - Target: excess returns on the CRSP value-weighted index.
  - Model: P = 12,000 RFF built from K = 15 variables (Goyal–Welch predictors plus lagged index returns), fitted with ridgeless regression on rolling windows as short as T = 12 months.
  - Result: a market-timing strategy with strong OOS performance; OOS performance rises with model complexity.
  - Sources: [KMZ JF listing](https://ideas.repec.org/a/bla/jfinan/v79y2024i1p459-503.html); [KMZ JF PDF (Yale)](https://economics.yale.edu/sites/default/files/2024-01/The%20Journal%20of%20Finance%20-%202023%20-%20KELLY%20-%20The%20Virtue%20of%20Complexity%20in%20Return%20Prediction%20%281%29.pdf)
- **Nagel (2025, NBER WP 34104 / BFI WP 2025-104, "Seemingly Virtuous Complexity in Return Prediction", July 2025)** [v, full text read]:
  - **Mechanism:**
    - When P ≫ T, the RFF forecast becomes a weighted average of the T training-window returns, with weights set by how similar the current predictor vector is to past ones.
    - Because the predictors are persistent, similarity is mostly temporal proximity, so the forecast is a recency-weighted average of past returns, i.e. momentum.
    - Because similarity falls when predictor volatility rises, the strategy is volatility-timed momentum.
  - **Replication with simple rules:** a simple rule matches the RFF strategy's positions and OOS performance: past-12-month return scaled by inverse predictor volatility. As a factor, it explains most of the RFF strategy's abnormal returns. The RFF strategy de-risks before recessions "not because of any foresight", but because predictor volatility rises.
  - **Reversal test:** on artificial returns with an added negative-autocorrelation MA(2) component (reversals instead of momentum), the RFF regression still produces the same momentum-like weights. It delivers *negative* OOS abnormal returns, so it does not learn from the data.
  - **Bootstrap test:** a wild bootstrap of the predictors (Rademacher sign flips) removes linear and first-order-interaction predictive content but keeps persistence and heteroskedasticity. The RFF strategy delivers nearly the same OOS abnormal returns as on the real predictors.
  - **Theory:** with T = 12 and P in the thousands, attainable Sharpe ratios under KMZ's own calibration are tiny, for example 0.017–0.06 annualised. KMZ's empirical Sharpe ratio of about 0.30 at T = 12 "cannot plausibly be attributed to the virtue of complexity".
  - **Conclusion:** the finding does "not challenge the broader idea" that a complex model can beat a sparse misspecified one. It does challenge the claim that complexity enables substantial OOS index predictability from extremely small training sets. Conventional wisdom, that decades of data are needed if predictability exists at all, is upheld. And "even when training samples are expanded to include all available data, sample sizes remain modest relative to the number of potentially useful informative variables".
  - Sources: [NBER w34104](https://www.nber.org/papers/w34104); [Nagel full text, UChicago](https://bpb-us-w2.wpmucdn.com/voices.uchicago.edu/dist/f/575/files/2025/07/Complexity_2.pdf); [Chicago Booth listing](https://www.chicagobooth.edu/research/fama-miller/finance-research/working-papers/2025/seemingly-virtuous-complexity-in-return-prediction)
- **Buncic (2025, SSRN 5239006)** [v, abstract-level]: KMZ's results hinge on two implementation choices, not complexity:
  - a zero-intercept restriction;
  - an unconventional aggregation that averages performance across random-feature draws instead of averaging forecasts first.
  - These choices make simple models look worse and can produce negative Sharpe ratios alongside positive expected returns. Per Nagel, when forecasts are aggregated across RFF draws before performance is measured, the rising performance–complexity relation disappears.
  - Sources: [Buncic SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5239006); [Stockholm Univ. summary](https://www.su.se/english/divisions/stockholm-business-school/news/articles/2025-09-25-new-research-debunks-the-virtue-of-complexity-in-return-prediction-in-finance); [Nagel p.4](https://bpb-us-w2.wpmucdn.com/voices.uchicago.edu/dist/f/575/files/2025/07/Complexity_2.pdf)
- **Berk (2023 comment)** [v via Nagel]: the reported Sharpe ratios are averages across 1,000 draws of random weights and are not actually achievable by any single investor — [Nagel 2025](https://bpb-us-w2.wpmucdn.com/voices.uchicago.edu/dist/f/575/files/2025/07/Complexity_2.pdf)
- **Cartea, Jin & Shi (2025, "The Limited Virtue of Complexity in a Noisy World", Oxford WP)** [v via Nagel; details sec]: measurement error in predictors limits the virtue of complexity. Simulations show more complex models need not perform better when inputs are noisy — [Nagel 2025](https://bpb-us-w2.wpmucdn.com/voices.uchicago.edu/dist/f/575/files/2025/07/Complexity_2.pdf); [CXO Advisory summary](https://www.cxoadvisory.com/investing-expertise/factor-model-complexity-versus-predictive-power)
- **Fallahgoul (2025)** [v via Nagel]: information-theoretic bounds show that learning complex predictive relationships is impossible at KMZ's training sample sizes — [Nagel 2025](https://bpb-us-w2.wpmucdn.com/voices.uchicago.edu/dist/f/575/files/2025/07/Complexity_2.pdf)
- **Elmore & Strauss (2025, Economics Letters)** [sec]: more complexity does not beat standard ridge regression and does not generate high Sharpe ratios — [blog summary of Bloomberg coverage](https://climateerinvest.blogspot.com/2025/08/aqrs-hard-to-believe-study-spurs-clash.html)
- **FX evidence, Federal Reserve FEDS 2025-089 ("Virtue or Mirage? Complexity in Exchange Rate Prediction")** [v, search snippet]: the intercept critique is material for equities but inconsequential for statistical predictability in FX, though it still matters for economic performance there — [FEDS 2025-089r1](https://www.federalreserve.gov/econres/feds/files/2025089r1pap.pdf)
- **Kelly & Malamud (Nov 2025, "Understanding The Virtue of Complexity", SFI WP 25-96 / SSRN 5346842 / AQR)** [v, abstract]:
  - The challenges "ultimately have little bearing on the theoretical arguments or empirical findings of KMZ".
  - The paper discusses small-sample learning, "nominal vs effective complexity", implicit regularisation and limits to learning, and introduces "ensemble complexity".
  - Per Nagel, Kelly–Malamud also argue that aggregating across draws at low P is itself an ensemble of simple models, which is effectively complex.
  - Their placebo test uses homoskedastic simulated predictors. Nagel notes this destroys the volatility-timing channel, so it cannot rule out his mechanism.
  - Sources: [SFI WP 25-96](https://www.sfi.ch/en/publications/n-25-96-understanding-the-virtue-of-complexity); [AQR WP page](https://www.aqr.com/Insights/Research/Working-Paper/Understanding-The-Virtue-of-Complexity); [Nagel 2025 pp.4, 26](https://bpb-us-w2.wpmucdn.com/voices.uchicago.edu/dist/f/575/files/2025/07/Complexity_2.pdf)
- Press coverage counted at least six papers challenging KMZ [sec] — [blog summary](https://climateerinvest.blogspot.com/2025/08/aqrs-hard-to-believe-study-spurs-clash.html)

### Inferences
- The current state is contested, but the weight of independent evidence (Nagel, Buncic, Fallahgoul, Cartea et al., Elmore–Strauss) says the KMZ market-timing gains are not macro signal extraction. The original authors still dissent.
- For FinQc the practical lesson is that any complex model on macro data should be benchmarked against volatility-scaled 12-month trend. If it does not beat that, it adds nothing.
- Nagel's reversal and wild-bootstrap placebos are directly reusable diagnostics for any learned exposure model. Check whether the model's performance survives when the predictive content of the inputs is destroyed but their persistence and volatility are kept.

### Gaps
- No peer-reviewed publication of Nagel, Buncic or the Kelly–Malamud reply was found as of this search, and no 2026 follow-up turned up.
- Elmore–Strauss and Cartea et al. details come from secondary sources.

## 4. Machine learning at the market level (Gu, Kelly & Xiu 2020)

### Takeaway
GKX's machine-learning models are mainly a cross-sectional result. At the index level, they report an S&P 500 timing strategy with an OOS Sharpe ratio of 0.77 against 0.51, built by aggregating stock-level neural-network forecasts. Market-level R²OS is much smaller than the cross-sectional gains, and the macro inputs enter mainly as interactions with stock characteristics.

### Cited Findings
- **GKX (2020, RFS 33(5):2223–2273)** [v for the Sharpe figure]:
  - A portfolio strategy timing the S&P 500 with neural-network forecasts has an annualised OOS Sharpe ratio of 0.77 versus 0.51. The snippet did not name the benchmark; it is presumably buy-and-hold.
  - The paper emphasises high OOS R² relative to earlier literature, robust across ML specifications.
  - Sources: [NBER w25398](https://nber.org/papers/w25398); [AQR-hosted PDF](https://www.aqr.com:443/-/media/AQR/Documents/Journal-Articles/Empirical-Asset-Pricing-in-Machine-Learning.pdf?sc_lang=en); [RFS RePEc](https://econpapers.repec.org/RePEc:oup:rfinst:v:33:y:2020:i:5:p:2223-2273.)
- GKX design [bk]: monthly, March 1957–December 2016, nearly 30,000 stocks, 94 characteristics interacted with 8 Goyal–Welch macro predictors, OOS from 1987 — [GKX RFS](https://doi.org/10.1093/rfs/hhaa009)
- **ML for the equity premium** [sec, title only]: ML does not reliably beat the historical average for the equity premium without restrictions — [Quantitative Finance 2024 article](https://www.tandfonline.com/doi/full/10.1080/14697688.2024.2409278)

### Inferences
- GKX's market-timing result uses the full cross-section of individual stocks, not macro series alone. That is a different and richer information set than a macro composite.
- It is also a single 30-year OOS window from authors who designed the model, with no transaction costs in the headline Sharpe ratio.

### Gaps
- I could not verify GKX's aggregate-market R²OS numbers or the exact benchmark for the 0.51 Sharpe ratio.

## 5. Market timing in practice, net of costs: trend, volatility management, value timing, yield curve and credit spreads

### Takeaway
The most robust timing evidence is not macro. It comes from price-based signals:
- **Trend and time-series momentum** has a century of evidence across asset classes. For single equity indices it mainly cuts drawdowns rather than raising returns, and it has weakened since 2009.
- **Volatility scaling of the market** has better evidence than vol-scaling factors, but real-time implementations of vol management fail for most strategies.

Macro and valuation timing gives only small gains; AQR's advice is to "sin a little". The yield curve and credit spreads predict recessions well, but translating that into equity timing gains is weaker and slower.

### Cited Findings
- **Time-series momentum, Moskowitz, Ooi & Pedersen (2012, JFE 104(2))** [bk]:
  - Data: 58 liquid futures and forwards (equity indices, currencies, commodities, bonds), monthly, 1965–2009.
  - An asset's past 12-month excess return predicts its next-month return. A diversified volatility-scaled TSMOM portfolio earns significant returns and performs well in extreme markets.
  - Source: [Moskowitz, Ooi & Pedersen 2012, JFE](https://doi.org/10.1016/j.jfineco.2011.11.003)
- **Long history, Hurst, Ooi & Pedersen (2017, "A Century of Evidence on Trend-Following Investing", J. Portfolio Management)** [bk]: a diversified trend strategy was positive in every decade from 1880 on, across 67 markets, net of estimated fees and costs — [AQR page](https://www.aqr.com/Insights/Research/Journal-Article/A-Century-of-Evidence-on-Trend-Following-Investing)
- **Critique, Huang, Li, Wang & Zhou (2020, JFE, "Time series momentum: Is it there?")** [bk]: evidence of time-series predictability asset by asset is weak. TSMOM profits are matched by a strategy exploiting cross-sectional differences in mean returns, so they are not clearly due to return autocorrelation — [Huang et al. 2020, JFE](https://doi.org/10.1016/j.jfineco.2019.08.004)
- **Volatility-managed portfolios, Moreira & Muir (2017, JF 72(4))** [bk]:
  - Method: scale factor exposure by the inverse of last month's realised variance (monthly, US factors back to 1926).
  - Result: positive alphas against the unmanaged factors and large utility gains for mean-variance investors, including for the market factor.
  - Source: [Moreira & Muir 2017, JF](https://doi.org/10.1111/jofi.12513)
- **Critique, Cederburg, O'Doherty, Wang & Yan (2020, JFE 138(1):95–117)** [v]:
  - Across 103 equity strategies, volatility-managed portfolios do not systematically beat their unmanaged versions in direct comparisons.
  - Moreira–Muir's spanning-regression alphas use ex post optimal combination weights. Real-time implementable versions "typically underperform" the unscaled portfolios because the spanning regressions are structurally unstable.
  - Sources: [Lehigh-hosted paper](https://www.lehigh.edu/~xuy219/research/COWY.pdf); [RePEc](https://econpapers.repec.org/RePEc:eee:jfinec:v:138:y:2020:i:1:p:95-117); [Alpha Architect summary](https://alphaarchitect.com/does-portfolio-timing-based-on-volatility-signals-outperform-buy-and-hold/)
- **Downside-volatility management, Wang & Yan (2021)** [sec]: scaling by downside volatility improves real-time performance, with positive alphas for 89 of 94 anomalies — [Lehigh-hosted paper](https://www.lehigh.edu/~xuy219/research/Downside.pdf)
- **Value and momentum timing, Asness, Ilmanen & Maloney (2017, "Market Timing: Sin a Little", J. of Investment Management)** [bk]: timing US equities with valuation (e.g. CAPE) has been weak OOS, adding a little at best. Combining value with momentum or trend helps modestly. They recommend only small, disciplined tilts rather than large timing bets — [AQR page](https://www.aqr.com/Insights/Research/Journal-Article/Market-Timing-Sin-a-Little)
- **Yield curve and recessions, Estrella & Mishkin (1998, REStat 80(1))** [bk]: the term spread is the best single financial predictor of US recessions 2–6 quarters ahead (quarterly, post-1959). Stock prices help mainly at 1–3 quarter horizons — [Estrella & Mishkin 1998](https://doi.org/10.1162/003465398557320)
- **Credit spreads, Gilchrist & Zakrajšek (2012, AER 102(4))** [bk]: the "excess bond premium" component of corporate spreads predicts economic activity better than standard spreads, and a rise in it signals reduced risk appetite in the financial sector — [Gilchrist & Zakrajšek 2012](https://doi.org/10.1257/aer.102.4.1692)
- In the Goyal–Welch dataset the default spread and term spread are not among the robust OOS equity predictors. Only tbl, lty and infl survive monthly in the replication [sec] — [GitHub replication](https://github.com/giacomobandinelli/equity-premium-prediction-replication)

### Inferences
- For a weekly or monthly equity-exposure factor, the evidence favours price-based components (12-month or 10-month trend on the index, recent realised volatility) over macro composites. Their turnover is low, so costs are small with futures or ETFs. Even these mostly improve drawdowns and risk-adjusted returns, not raw return.
- Yield-curve and credit signals are better framed as slow-moving regime or risk labels, such as recession-probability buckets, than as monthly return forecasts. Their lead times (2–6 quarters) are long and variable, and equity markets often bottom before the macro data do.
- To avoid the Cederburg critique, volatility scaling should use fixed, preregistered parameters (target volatility, lookback, caps), not estimated spanning weights.

### Gaps
- I did not verify numbers for net-of-cost performance of single-index trend rules (e.g. a 10-month moving average on the S&P 500) after 2009, or for credit-spread equity-timing backtests in peer-reviewed work.
- The Barroso & Detzel (2021, JFE) result on transaction costs in vol-managed portfolios (that only the market survives costs) is from memory and unverified.

## 6. Regime models (Markov-switching / HMM): do they work out of sample?

### Takeaway
Regime-switching models fit equity history well in-sample: a low-volatility bull state versus a high-volatility, high-correlation bear state. The economic value of regime-aware allocation is largest when cash or bonds can be held. But OOS reliability is limited. Filtered (real-time) regime probabilities lag turning points, smoothed probabilities look ahead, and published regime-allocation gains are largely in-sample or from a single OOS window.

### Cited Findings
- **Ang & Bekaert (2002, RFS 15(4))** [bk]:
  - Model: international equity returns under a two-regime model, with a bear regime of higher volatility and correlations.
  - Result: ignoring regimes costs little for all-equity portfolios but more when a risk-free asset is available. The regime-switching strategy outperforms static allocation out of sample in their tests.
  - Source: [Ang & Bekaert 2002, RFS](https://doi.org/10.1093/rfs/15.4.1137)
- **Kritzman, Page & Turkington (2012, "Regime Shifts: Implications for Dynamic Strategies", Financial Analysts Journal 68(3))** [bk]: two-state hidden Markov models on market turbulence, inflation and economic growth identify regimes. Tilting a portfolio by regime improves performance relative to static allocation, though the evidence is largely in-sample or backtest — [FAJ](https://doi.org/10.2469/faj.v68.n3.3)
- **Guidolin & Timmermann (2007, J. Economic Dynamics & Control)** [bk]: a four-regime multivariate model of stocks and bonds gives OOS asset-allocation gains, but with significant estimation risk — [Guidolin & Timmermann 2007](https://doi.org/10.1016/j.jedc.2006.12.004)

### Inferences
- A regime label in FinQc should be built only from filtered probabilities (or simpler threshold rules), estimated on expanding windows, with the regime definition preregistered. Simple, transparent rules may match HMMs once their lag and parameter instability are taken into account; examples are volatility above its long-run percentile, or the index below its 10-month average.
- Regime switching is most useful for deciding the cash/bond versus equity split, not for selection within equities. This matches the user's intended use (a market-level exposure label).

### Gaps
- I did not find in this session a rigorous recent study (2020–2026) of HMM regime-allocation OOS performance net of costs with multiple-testing corrections. Kritzman et al.'s exact OOS design is unverified.

## 7. Real-time data, publication lags, look-ahead, revisions and multiple testing

### Takeaway
Real-time data issues materially inflate macro-based predictability: revisions, publication lags and look-ahead in smoothing or normalisation. Market-price predictors are free of revisions and are favoured for that reason. Multiple-testing and overfitting adjustments raise the bar further: Harvey–Liu–Zhu t > 3, the deflated Sharpe ratio, and the probability of backtest overfitting (PBO). So do biases from persistent regressors (Stambaugh) and the low power of OOS tests.

### Cited Findings
- **Revisions matter.** Using real-time instead of revised macro data significantly cuts bond-return predictability, much of it explained by revisions and publication lags [v] — [Ghysels, Horan & Moench, NY Fed SR581](https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr581.html)
- **Vintage databases** [bk]: the Philadelphia Fed Real-Time Data Set for Macroeconomists (Croushore & Stark 2001) and the St. Louis Fed's ALFRED archive record each vintage of macro data. Croushore's survey shows forecast evaluations and model rankings can change materially when real-time rather than final data are used — [Croushore & Stark 2001, J. Econometrics](https://doi.org/10.1016/S0304-4076(01)00080-5); [Croushore 2011, JEL](https://doi.org/10.1257/jel.49.1.72)
- **Publication lag.** Welch–Goyal lag inflation (CPI) by an extra month to reflect release timing, because using it contemporaneously would be look-ahead [bk] — [Welch & Goyal 2008](https://doi.org/10.1093/rfs/hhm014)
- **Multiple testing, Harvey, Liu & Zhu (2016, RFS 29(1))** [bk]: given hundreds of factors tested, a new factor should clear t > 3.0, not 2.0 — [HLZ 2016](https://doi.org/10.1093/rfs/hhv059)
- **Overfitting statistics** [bk]:
  - The deflated Sharpe ratio adjusts for the number of trials, non-normality and track length — [Bailey & López de Prado 2014, JPM](https://doi.org/10.3905/jpm.2014.40.5.094)
  - The probability of backtest overfitting (PBO) uses combinatorially symmetric cross-validation — [Bailey, Borwein, López de Prado & Zhu 2017, J. Computational Finance](https://doi.org/10.21314/JCF.2016.322)
- **Persistent predictors** [bk]: predictors like valuation ratios and yields bias predictive-regression slopes and overstate t-statistics in finite samples, and long-horizon overlapping regressions are especially misleading — [Stambaugh 1999, JFE](https://doi.org/10.1016/S0304-405X(99)00041-0); [Boudoukh, Richardson & Whitelaw 2008, RFS](https://doi.org/10.1093/rfs/hhl042)
- **Nested-model testing** [bk]: OOS comparisons with the historical mean nested inside the alternative need the Clark–West adjusted MSPE test. The standard Diebold–Mariano test is undersized for nested models — [Clark & West 2007, J. Econometrics](https://doi.org/10.1016/j.jeconom.2006.05.023)
- **Placebo diagnostics.** Nagel's methods detect mechanically induced performance: replace returns with reversal-type artificial data, or wild-bootstrap the predictors to remove signal while keeping persistence and volatility [v] — [Nagel 2025](https://bpb-us-w2.wpmucdn.com/voices.uchicago.edu/dist/f/575/files/2025/07/Complexity_2.pdf)

### Inferences
- FinQc's existing controls (pit.py with publication lags, preregistration, a single holdout, DSR/PBO) address the main documented failure modes.
- For macro series, FinQc should store ALFRED-style vintages rather than latest values; `data/macro/<source>/<series>/` vintages already fit this. FinQc should also count every composite variant tried in the DSR trial number.
- Revision-free inputs (yields, policy-rate target, index prices, implied and realised volatility, FX, gold and commodity futures prices) remove one whole class of bias. This is a concrete argument for the user's small core.
- One more bias specific to composites: z-scoring or percentile-ranking each series over the full sample is look-ahead. Normalisation must use expanding or rolling windows.

### Gaps
- No single study quantifies how much of the equity-premium predictability of macro (not price) variables disappears with vintages. Ghysels et al. is for bonds.

## 8. Fed policy and stock returns: pre-FOMC drift and monetary policy shocks

### Takeaway
Two results look like candidates for a "Fed rate" timing component: the pre-FOMC drift and the equity response to policy surprises. Neither works as a timing signal. The pre-FOMC drift was large in 1994–2011 but appears to have faded since about 2015–2016; the evidence on this is mixed. Bernanke–Kuttner show that equities react strongly to *surprises* in the policy rate. Surprises are not forecastable from the level of the rate, so the policy rate's value for timing has to come from the slower rate-level and rate-change channels (tbl, lty), not from announcement effects.

### Cited Findings
- **Pre-FOMC drift, Lucca & Moench (2015, JF 70(1))** [bk]: from 1994 to 2011 the S&P 500 rose about 49 bp on average in the 24 hours before scheduled FOMC announcements. That accounts for more than 80% of the realised annual US equity premium over the period — [Lucca & Moench 2015, JF](https://doi.org/10.1111/jofi.12196)
- **Kurov, Wolfe & Gilbert (2021, Finance Research Letters vol. 40)** [v]: extending the sample to December 2019, the pre-FOMC drift essentially disappeared after 2015, with or without press conferences. They attribute this to reduced uncertainty — [KWG working paper](https://www.skidmore.edu/economics/documents/KurovWolfeGilbert-TheDisappearingPre-FOMC-Announce-Drift-200914.pdf); [RePEc FRL](https://ideas.repec.org/a/eee/finlet/v40y2021ics1544612320315956.html)
- **Conflicting evidence** [v, as reported by KWG]: Ben Dor & Rosa (2019) find no change after 2015 — [KWG working paper](https://www.skidmore.edu/economics/documents/KurovWolfeGilbert-TheDisappearingPre-FOMC-Announce-Drift-200914.pdf)
- **New York Fed, Liberty Street Economics (2018)** [v]:
  - On days without a press conference there is "no longer any evidence" of pre-statement excess returns.
  - On press-conference days the drift was about 40 bp in their window.
  - Whether the drift returns was left open.
  - Source: [Liberty Street 2018](https://libertystreeteconomics.newyorkfed.org/2018/11/the-pre-fomc-announcement-drift-more-recent-evidence.html)
- **Ignatieva & Ohashi (2025, Applied Economics 57(17))** [v, snippet]: find a pre-FOMC drift, but the announcement effect is short-lived — [RePEc](https://ideas.repec.org/a/taf/applec/v57y2025i17p2021-2037.html)
- **FOMC cycle, Cieslak, Morse & Vissing-Jørgensen (2019, JF)** [bk]: since 1994 the US equity premium has been earned mostly in even weeks of the FOMC cycle, linked to Fed communication — [CMVJ 2019, JF](https://doi.org/10.1111/jofi.12818)
- **Policy surprises, Bernanke & Kuttner (2005, JF 60(3))** [bk]:
  - Data: event study of fed funds futures-based surprises, 1989–2002.
  - An unanticipated 25 bp cut in the funds-rate target is associated with about a 1% rise in broad US stock indexes.
  - The response works mostly through expected excess returns (risk premia), not real rates or expected dividends.
  - Source: [Bernanke & Kuttner 2005, JF](https://doi.org/10.1111/j.1540-6261.2005.00757.x)

### Inferences
- An FOMC-calendar component ("hold full exposure into FOMC days") is an anomaly whose post-publication decay is documented. If FinQc tests it, it should be preregistered on post-2016 data only, with the expectation of small or zero effect.
- The Fed policy rate belongs in the small core as a *state* variable: its level, its change over 3–12 months, and its spread to the 10-year yield. That fits the tbl/lty survival result and the term-spread recession evidence. It does not belong as an announcement-event signal.

### Gaps
- I did not find authoritative post-2019 updates (2020–2026) on whether the pre-FOMC drift reappeared during the 2022–2023 tightening cycle.
- High-frequency identification debates (information effects, Fed response to news) were not researched in this session.

## 9. Implications for designing a small vs a large macro/liquidity composite

### Takeaway
The literature supports the user's instinct. A small, mostly market-price-based core (US equity trend and volatility, the short rate or policy rate, long yields and the curve), combined with forecast-combination or shrinkage discipline, captures most of the robust, documented OOS signal. A large global macro composite adds many sources of overfitting (revisions, publication lags, normalisation look-ahead, trial counts) for little expected gain. Its information mostly collapses into a few PCs that the core already proxies.

### Cited Findings
These are the findings above that bear directly on the design choice:
- Robust monthly OOS survivors are few and are rate variables: tbl and lty, with R²OS of about 0.4–0.5% in the replication 1927–2021 [sec] — [GitHub replication](https://github.com/giacomobandinelli/equity-premium-prediction-replication). Overall: [GWZ 2024](https://ideas.repec.org/a/oup/rfinst/v37y2024i11p3490-3557..html)
- Combination and shrinkage beat single predictors and unrestricted multivariate models — [Rapach, Strauss & Zhou 2010](https://doi.org/10.1093/rfs/hhp063); [Dong et al. 2022](https://doi.org/10.1111/jofi.13099)
- Technical (price-trend) and macro information are complementary over the business cycle — [Neely et al. 2014](https://econpapers.repec.org/RePEc:inm:ormnsc:v:60:y:2014:i:7:p:1772-1791)
- Revised macro data overstate predictability — [Ghysels, Horan & Moench 2018](https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr581.html)
- Complex models on short samples reduce to volatility-timed momentum — [Nagel 2025](https://www.nber.org/papers/w34104)
- Real-time vol management is fragile — [Cederburg et al. 2020](https://econpapers.repec.org/RePEc:eee:jfinec:v:138:y:2020:i:1:p:95-117)
- Pre-FOMC drift has faded — [Kurov, Wolfe & Gilbert 2021](https://ideas.repec.org/a/eee/finlet/v40y2021ics1544612320315956.html)

### Inferences
Concrete design implications for FinQc:
1. **Core (preregister first).** Use 4–6 inputs, all revision-free, and apply sign restrictions plus a non-negative premium (Campbell–Thompson):
   - Equity: 10- or 12-month trend on the S&P 500 or the relevant index; 1-month realised volatility, or the VIX.
   - Rates: 3-month T-bill or fed funds level and 6–12-month change; 10-year yield; 10y–3m curve.
2. **Combination method.** Use an equal-weight average of single-predictor forecasts or signals, or the first one or two PCs of the core, shrunk toward the historical mean or toward constant exposure. Do not fit unrestricted multivariate regressions or learned weights, given monthly sample sizes of about 600–1,100 observations and persistent predictors.
3. **Output form.** Make the output a bounded exposure scalar (e.g. 0.5–1.5× or 0–1) or a 2–3 state regime label. Exposure tilts should be modest ("sin a little"), with fixed vol-target parameters (Cederburg critique).
4. **Large composite as a challenger, not the base.** If FinQc builds the global monitor (economy, rates, money, FX, gold, grains, commodities), test it as a *nested* challenger against the core:
   - Same holdout. Clark–West test. CER gains net of costs.
   - DSR, with the trial count including every variant.
   - PBO via combinatorially symmetric cross-validation.
   - Nagel-style placebos: wild-bootstrapped inputs, and reversal-type artificial returns.

   Expect it to win only in recession-transition periods, if at all.
5. **Data hygiene for any macro series.** Store vintages (ALFRED/FRED-MD vintages); apply release-date lags in pit.py; normalise only on expanding windows; for China and HK, treat official macro series as revision-prone and lagged.
6. **Horizon and evaluation.** Monthly R²OS of 0.3–0.5% is "good". Focus on CER, drawdown reduction and performance during recessions rather than R². Require decades of training data (Nagel), which argues for US data back to the 1950s or earlier for the core before applying it to A-share or HK markets.

### Gaps
- Evidence specific to A-share and Hong Kong index timing with macro or liquidity variables (e.g. PBoC policy rates, TSF/M2, southbound flows) was outside this search. It is a material gap for applying the conclusions beyond US data.
- No study found directly compares a "small core" against a "100+ series global composite" for equity-index exposure under real-time vintages. FinQc would have to run this experiment itself under preregistration.
