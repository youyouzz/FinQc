# Equity market-state module (US / A-shares / HK): indicators, evidence, and a recommended design

Research date: 2026-12-02. Scope: market-level equity state and exposure (how much equity to hold), not stock selection. Rates/FX/money and gold are separate modules. This note builds on and does not repeat `docs/market-signals.md`, `docs/global-macro.md` and `docs/global-macro/{academic_evidence,china_hk_perspective,finqc_empirical_probe}.md`. In particular, Welch–Goyal/GWZ, Neely et al., KMZ/Nagel, Moskowitz–Ooi–Pedersen, Moreira–Muir vs Cederburg et al., Asness–Ilmanen–Maloney "Sin a little", the Soochow ±1 scoring template, the M1 break and the northbound stop are already documented there and are referenced only.

Evidence tags: **[v]** = read on a fetched page this session; **[s]** = from search-result summaries only (not opened, treat cautiously); **[bk]** = background knowledge with a DOI/official link, not re-read this session. "IS" = in-sample, "OOS" = out-of-sample.

Local facts used as given (from the previous round, exploratory, not preregistered): a 10-month SMA trend rule on US equities lifted Sharpe from 0.60 to 0.76 and cut max drawdown from −50% to −18% (1993–2026); adding macro did not significantly beat it; neither the US trend (IC −0.02) nor own-index trend (IC 0.01 for CSI 300 TR, −0.08 for EWH) predicts next-month A-share or HK returns. Late-Nov 2026 local data: SPY 728.3 vs 779.1 peak on 2026-10-06 (−6.5%), VIX 23.8, 2026 VIX closing range 14.2–35.9.

---

## 1. Existing composites and indicators: construction, data, availability, and which have real OOS evidence beyond trend

### Takeaway
Of the long list of popular sentiment/breadth composites, only a handful have peer-reviewed OOS evidence for **aggregate** returns: the short-interest index (Rapach–Ringgenberg–Zhou), the PLS-aligned sentiment index (Huang–Jiang–Tu–Zhou), margin *credit capacity* (Deuskar–Kumar–Poland), the variance risk premium, and market-level breadth in a 64-country panel (IS, controls for trend). The famous practitioner composites (CNN Fear & Greed, BofA Bull & Bear / Sell Side Indicator, Goldman Bull/Bear and RAI, Citi Panic/Euphoria, Ned Davis, Investors Intelligence, Hulbert) have no published independent OOS tests; their track records are conditional hit-rates published by their owners. Rare-event breadth signals (Zweig thrust, Hindenburg Omen) cannot be statistically validated (≈20 thrusts since WWII; the Omen is wrong ~75% of the time). None of the sources shows a sentiment composite adding significantly to a price-trend rule in a preregistered OOS test; the closest is Zaremba et al., whose breadth effect survives trend controls but IS only.

### Cited Findings

**Inventory table (construction / data / frequency / history / free?)**

| Indicator | Construction | Freq / history | Free? | Evidence on aggregate returns |
|---|---|---|---|---|
| CNN Fear & Greed | 7 inputs, each mapped to 0–100 and averaged: S&P 500 vs 125-day MA (momentum), NYSE 52-week highs vs lows (strength), up vs down volume breadth (McClellan Volume Summation per common descriptions), put/call ratio, VIX vs its MA, 20-day stock-minus-Treasury return (safe-haven demand), junk vs IG spread (junk demand) | Daily; CNN shows ~1 year of history, no official download | Display only; CNN page returned HTTP 451 to this fetcher | Blog backtests only (e.g. decile buckets of SPY forward returns); no peer-reviewed test. Components and weighting are described inconsistently by third parties (equal vs weighted; "52-week" vs 50-day) — [LuxAlgo](https://www.luxalgo.com/library/concept/fear-and-greed-index.md) [s]; [Backtest substack](https://backtest.substack.com/p/i-backtested-the-cnn-fear-and-greed) [s]; [TradingView script](https://www.tradingview.com/script/anTHLJZU-Simulated-Fear-Greed-CNN-calibrated-v2) [s] |
| BofA Sell Side Indicator | Average sell-side strategists' recommended equity allocation in balanced portfolios; contrarian | Monthly since 1985 | Paid (press reports readings) | Owner-reported hit rates: when SSI was as low or lower, 12m forward S&P 500 total returns positive 94% of the time vs 81–83% unconditional; near-sell readings (June 2007) followed by −13% 12m returns. No R² or OOS test published — [Yahoo/BofA](https://ca.finance.yahoo.com/news/bofas-indicator-signaling-p-500-110102295.html) [s]; [Fortune 2021](https://fortune.com/2021/03/02/wall-street-indicator-flashing-warning-signal) [s] |
| BofA Bull & Bear | Contrarian composite of fund flows, FMS cash, breadth, positioning | Weekly | Paid | No public OOS evidence found (gap) |
| Goldman Bull/Bear Market Indicator (GSBLBR) | Average percentile of 5 inputs: ISM, yield-curve slope, core inflation, unemployment, Shiller P/E | Monthly; history back to 1950s–60s per GS | Paid; occasional press readings | Reading of 73% in 2018 was "highest since late 1960s"; GS's own strategists discounted it at the time. No OOS tests found — [CNBC 2018](https://www.cnbc.com/2018/03/27/goldman-sachs-computer-model-warns-bear-market-is-near-but-the-firms-analysts-dont-believe-it.html) [s]; [Bloomberg 2018](https://www.bloomberg.com/news/articles/2018-09-10/goldman-bear-market-risk-indicator-at-highest-since-1969-chart) [s] |
| Goldman Risk Appetite Indicator, Citi Panic/Euphoria (Levkovich), Ned Davis Crowd Sentiment Poll, Morgan Stanley/JPM positioning, Investors Intelligence, Hulbert HSNSI | Proprietary composites/surveys | Various | All paid | No independent published OOS evidence found in this session (gap) |
| AAII Sentiment Survey | Weekly poll of members: bullish/neutral/bearish | Weekly since 1987 | Free (xls download for members/site) | AAII itself promotes contrarian use with anecdotal extreme-reading tables; no significance tests — [AAII](https://aaii.com/sentimentsurvey) [s]. Survey sentiment considered weak/low-frequency for return prediction (secondary summary citing Brown & Cliff 2004) — [Revisiting investor sentiment, IREF 2025](https://www.sciencedirect.com/science/article/pii/S1059056025002527) [s] |
| NAAIM Exposure Index | Weekly average equity exposure (−200% to +200%) reported by active-manager members | Weekly since 2006 | Free | No independent OOS study found (gap) |
| Baker–Wurgler sentiment | First PC of closed-end-fund discount, IPO count, IPO first-day returns, equity share of new issues, dividend premium (turnover dropped in later versions) | Monthly/annual, 1965– (data on Wurgler's site) | Free | Primarily a cross-sectional result (sentiment predicts returns of hard-to-value stocks) — [Baker & Wurgler 2006 JF](https://doi.org/10.1111/j.1540-6261.2006.00885.x) [bk] |
| Huang–Jiang–Tu–Zhou aligned sentiment (PLS on the same 6 proxies) | Partial least squares targeting future returns, removing common noise | Monthly, 1965– | Free (authors' page) | RFS 2015: beats macro predictors IS and OOS; summaries disagree on magnitude ("R² >5x" vs ">10x" BW). An independent slide deck reports ~3.14% OOS R² (8.45% IS) under a different sample — [RePEc](https://ideas.repec.org/a/oup/rfinst/v28y2015i3p791-837..html) [s]; [Alpha Architect](https://alphaarchitect.com/predicting-stock-returns-with-investor-sentiment/) [s]; [F. Jiang NUS slides](https://rmi.nus.edu.sg/wp-content/uploads/2020/10/6.-Fuwei-Jiang.pdf) [s]. Caution: PLS uses future returns in the weights each step; OOS must be recursive. |
| Short interest index (RRZ) | Equal-weighted average short interest/shares outstanding, log, detrended, standardized | Monthly; 1973–2012 sample, OOS 1990–2012 | Raw input free (FINRA/exchange twice-monthly short interest) | Authors: "arguably the strongest known predictor"; beats historical mean and 14 GW predictors OOS at 3/6/12-month horizons; works through cash-flow news. A later student replication finds the claim of "best predictor" not robust and cash-flow channel no longer significant — [RRZ 2016 JFE RePEc](https://econpapers.repec.org/RePEc:eee:jfinec:v:121:y:2016:i:1:p:46-65) [s]; [CXO summary](https://cxoadvisory.com/short-selling/aggregate-short-interest-and-future-stock-market-returns) [s]; [EUR thesis](https://thesis.eur.nl/pub/73709/Thesis_Final_Draft.pdf) [s]. Note: detrending is full-sample in the paper → look-ahead risk in naive replication. |
| FINRA margin debt | Customer debit balances (Rule 4521) | Monthly, ~3–4 week lag; NYSE series back to 1959 | Free | Raw margin-debt changes lag returns and have "very little" predictive ability (CXO). Margin *credit* (unused borrowing capacity) is a strong OOS-type predictor in Deuskar–Kumar–Poland (Rev. Finance 2020): 1 s.d. ↑ → 1.12% lower market return — [DKP paper](https://www.stern.nyu.edu/sites/default/files/assets/documents/DKP_Margin_Credit_20160901.pdf) [s]; [RePEc](https://ideas.repec.org/a/oup/revfin/v24y2020i5p1039-1077..html) [s]; [CXO](https://www.cxoadvisory.com/?p=41871) [s]. Quantpedia (1998–2024, no OOS split) requires both SPY and margin debt above their 6–12m MAs; reports higher return/risk than price-only trend, with the 1-month publication lag respected [v] — [Quantpedia](https://quantpedia.com/can-margin-debt-help-predict-spys-growth-bear-markets/) |
| VIX futures term structure (VIX/VIX3M or VX1/VX2) | Slope; backwardation = stress | Daily; VIX3M from 2007/08 | Free (Cboe) | Backwardation occurs <20% of the time since 2010 (Cboe). Fassas (2012) found a weak, IS-only negative relation between contango slope and future S&P returns, sample dominated by 2008–09 — [Cboe](https://www.cboe.com/insights/posts/inside-volatility-trading-is-vix-backwardation-necessarily-a-sign-of-a-future-down-market) [s]; [CXO](https://cxoadvisory.com/volatility-effects/change-in-vix-futures-term-structure-as-stock-market-return-predictor) [s] |
| Variance risk premium (VIX² − realized variance) | Implied minus realized variance | Monthly/daily, 1990– | Free (VIX + returns) | Predicts quarterly-horizon index returns positively — [Bollerslev, Tauchen & Zhou 2009 RFS](https://doi.org/10.1093/rfs/hhp008) [bk] |
| Earnings revision breadth (aggregate) | Net % of analyst estimate revisions up vs down, ~100-day window | Weekly/monthly | I/B/E/S paid; FactSet weekly PDFs free without history | Mostly a firm-level signal (IBKR); FEDS 2024-049 finds revision-based measures explain <10% of 3- and 6-month index-return variation (1994–2023); a UGA study finds directional net S&P revisions give no timing alpha — [IBKR Campus](https://ibkrcampus.com/?p=184159) [s]; [FEDS 2024-049](https://federalreserve.gov/econres/feds/files/2024049pap.pdf) [s]; [UGA FSR](https://openjournals.libs.uga.edu/fsr/article/download/3916/3361/10938) [s] |
| Zweig Breadth Thrust | 10-day EMA of NYSE advancers/(adv+dec) rises from <0.40 to >0.615 within 10 days | Event; ~20 signals since WWII | Computable free | Carson: after the previous 19 signals since 1943, S&P higher 6 and 12 months later every time (median +13.2% / +24.8%). April 2025 signal was the ~20th, the first when the market was within 5% of its high. Sentimentrader flags invalid signals in 1974 and 2008 — [Fool 2025-04-28](https://www.fool.com/investing/2025/04/28/the-market-did-something-for-20th-time-wwii/) [s]; [Sentimentrader](https://sentimentrader.com/blog/zweig-breadth-thrust-recovery) [s] |
| Hindenburg Omen | Simultaneous high counts of NYSE 52-week highs and lows + other conditions | Event | Computable | Fisher: 7 of 28 signals (1986–May 2013) accurate; creator acknowledged ~75% false signals — [Fisher Investments](https://fisherinvestments.com/en-us/marketminder/led-zeppelin) [s]; [AOL 2010](https://www.aol.com/2010/08/30/why-the-hindenburg-omen-is-hooey) [s] |
| Market breadth (adv − dec counts) | Average # rising − # falling stocks in a portfolio | Monthly; 64 countries 1973–2018 | Computable from constituents | High-breadth market/industry portfolios significantly outperform; robust to size, style, vol, skewness, momentum and **trend-following** controls; no OOS holdout reported; effect stronger with limits to arbitrage — [Zaremba et al. 2021, Economic Modelling 97](https://econpapers.repec.org/RePEc:eee:ecmode:v:97:y:2021:i:c:p:348-364) [v]. Practitioner test (2003–2017, 4 US breadth metrics): mixed/weak; NYSE up/down volume the most promising — [CXO](https://www.cxoadvisory.com/?p=30213) [s] |
| % of stocks above 200-day MA, McClellan Oscillator, new highs–lows | Constituent counts | Daily | Computable | No peer-reviewed OOS test found (gap). |
| ICI equity fund flows; buybacks | Weekly estimated flows; quarterly S&P 500 buybacks | Weekly (ICI), quarterly (S&P DJI) | Free | Flows are generally documented as contemporaneous with returns rather than predictive (Warther 1995, JFE) [bk, not re-verified]; net payout yield beats dividend yield IS — [Boudoukh et al. 2007 JF](https://doi.org/10.1111/j.1540-6261.2007.01224.x) [bk] |

### Inferences
- **What adds information beyond price trend?** Plausible candidates, ranked by evidence quality: (1) short interest (cash-flow channel, horizon 3–12m, but evidence ends 2012–2014 and replication is shaky); (2) margin credit *capacity*/leverage; (3) variance risk premium (quarterly horizon, distinct from trend because it uses option prices); (4) breadth (survives trend controls IS in a global panel). Survey sentiment (AAII, NAAIM, II) and composites (CNN F&G) are largely transformations of recent price moves and volatility, so they should be highly collinear with trend + VIX; treat as state labels/contrarian alerts only.
- Many composites embed trend already (CNN's 125-day momentum, F&G's VIX-vs-MA; BofA flow components). Adding them to a trend switch double-counts the same information.
- Sell-side indicators publish "conditional hit rate" statistics on overlapping 12-month windows; 94% vs 81–83% on ~40 years of monthly overlapping data is equivalent to only a handful of independent observations.
- For FinQc, the free, long-history, reproducible subset is: AAII (1987), NAAIM (2006), FINRA/NYSE margin debt (1959/1997), short interest (exchange/FINRA), VIX/VIX3M (1990/2007), VRP (1990), breadth from local constituents, ICI flows, S&P buybacks. CNN F&G can be *replicated* from components but not downloaded.

### Gaps
- No independent OOS evaluation of CNN F&G, BofA Bull & Bear, Goldman RAI, Citi Panic/Euphoria, Ned Davis, NAAIM or Investors Intelligence was found.
- RRZ short-interest results post-2014 (e.g. 2015–2026) were not found in peer-reviewed form.
- Put/call ratio at the market level: no reliable OOS study found this session (stock-level option-volume evidence exists but is a different question).
- CBOE SKEW: no evidence found that it predicts crashes or returns; treat as label only (unverified).
- CNN's official methodology page could not be fetched (HTTP 451); exact windows (e.g. 5-day put/call, 50- vs 52-week highs) remain unverified.

---

## 2. Valuation as a state variable (CAPE, ERP vs real yields, Fed-model critique, Buffett indicator)

### Takeaway
Valuation predicts 5–10-year returns reasonably well and next-month/next-quarter returns hardly at all. Practitioners avoid timing errors by using it as (a) a long-horizon expected-return/state label, (b) a small, bounded tilt on top of trend ("sin a little"), and (c) an input that only changes exposure when combined with trend or at extremes. The best-performing variant in recent practitioner OOS tests is an "excess CAPE yield" style measure (earnings yield minus **real** 10Y yield), not the nominal Fed model.

### Cited Findings
- PGIM (Jan 2025): among CAPE-based models with expanding-window estimation (OOS evaluation from 1993), earnings yield minus 10Y **real** Treasury yield ("stock excess yield"/Fed-model variant) had the best forecast accuracy; CAPE-based models persistently **underestimated** subsequent returns — [PGIM](https://www.pgim.com/us/en/borrower/insights/asset-class/multi-asset/multi-asset-solutions/using-cape-to-estimate-future-stock-returns) [s]
- A recent paper (via Alpha Architect) argues CAPE's apparent decay is partly measurement: CAPE built from aligned index constituents with cap weights reaches OOS R² 0.575 for 10-year returns vs 0.467 for aggregate CAPE; the summary explicitly frames CAPE as "a strategic allocation input", not a tactical timing tool — [Alpha Architect](https://alphaarchitect.com/cape-ratios/) [s]
- Asness's critique of the nominal Fed model: comparing E/P with a nominal bond yield is money illusion; E/P alone forecasts long-run real stock returns, and the Fed model describes how investors set prices, not what returns follow — [Asness 2003, "Fight the Fed Model", JPM](https://doi.org/10.3905/jpm.2003.319867) [bk]
- Value timing of US equities has been weak OOS; combining value with trend helps modestly; AQR recommends small disciplined tilts — already documented in `academic_evidence.md` §5 ([AQR Sin a little](https://www.aqr.com/Insights/Research/Journal-Article/Market-Timing-Sin-a-Little)) [bk]
- A-share ERP (股债性价比) practitioner use: definitions vary (CSI 300 1/PE − CGB10Y, or dividend yield − CGB10Y); thresholds such as ERP > 6% "very attractive", < 3% "bonds better" are rules of thumb without sample/test details; commentators say it is reliable mainly at extremes and over 3–6 months — [Xueqiu](https://www.xueqiu.com/2340719306/306645937) [s]; [Yicai](https://www.yicai.com/news/101161343.html) [s]; [WallstreetCN "神奇的指标"](https://wallstreetcn.com/articles/3659611) [s]
- Buffett indicator for A-shares (total market cap / prior-year GDP) is published by 乐咕乐股 from 2005 and downloadable via AKShare `stock_buffett_index_lg` — [AKShare valuation docs](https://raw.githubusercontent.com/akfamily/akshare/main/docs/data/stock/stock_valuation.md) [v]
- Index-level valuation percentiles ("temperature") are typically computed as rank of current PE/PB within the history (理杏仁 uses (rank−1)/(n−1)); they depend on window length; whole-market thermometers lose usefulness when large and small caps diverge — [理杏仁 wiki](https://www.lixinger.com/wiki/value-position) [s]; [Sina fund](https://finance.sina.cn/fund/jjgdxw/2020-12-04/detail-iiznctke4657277.d.html?vt=4) [s]

### Inferences
- In the module, valuation should output a **slow expected-return label** (cheap / fair / expensive by expanding-window percentile of ECY or ERP), update monthly, and affect exposure only via a bounded tilt (e.g. ±10–20% of the trend-implied exposure) or a floor (e.g. "never below 50% when ERP is in its top decile"). That bounded form is what Campbell–Thompson-style restrictions and "sin a little" support.
- Use **real** yields for US (DFII10 from 2003; before that, nominal minus trailing inflation proxy) and nominal CGB10Y for A-shares (as `csi300_valuation@2` already does); HK uses dividend yield minus 0.7·UST10Y + 0.3·CGB10Y (CICC weights from the prior round).
- Expanding-window percentiles avoid look-ahead but drift with structural shifts (e.g. lower A-share CGB yields after 2024 mechanically raise ERP). A rolling 10-year percentile as a second view is worth logging, but parameters must be fixed in preregistration.
- Valuation is the main candidate for an **A-share** exposure factor, given trend fails there (local finding); the evidence base is practitioner-only, so it must go through the holdout.

### Gaps
- No peer-reviewed OOS study of CSI 300 ERP-percentile timing was found; all A-share ERP claims are practitioner backtests or rules of thumb.
- The exact methodology of 有知有行's 全市场温度计 (which ratios, window, weighting) was not found publicly.
- No OOS study of the Buffett indicator as a timing tool was found.

---

## 3. Trend rules, TSMOM, volatility targeting, hysteresis, whipsaw, and V-shaped episodes

### Takeaway
Trend on a single equity index mostly buys drawdown protection in slow bears; it loses in fast V-shaped crashes (2020, Aug 2024, Apr 2025) through whipsaw. Volatility targeting reduces left tails and vol-of-vol for equities (Sharpe ≈0.40 → ≈0.48–0.51 in Harvey et al.), but implementable real-time versions are contested (Cederburg et al.; Bongaerts et al. on look-ahead). Practitioner evidence on the 200-day rule shows a large share of small losing whipsaws and a few big winners; smoothing or hysteresis cuts signal counts sharply. No post-2009 peer-reviewed, net-of-cost OOS evaluation of the 10-month/200-day S&P rule was found.

### Cited Findings
- Harvey, Hoyle, Korgaonkar, Rattray, Sargaison & Van Hemert (JPM 2018), 60+ assets, daily data from 1926 to 2017: vol targeting raises US equity Sharpe from ≈0.40 to ≈0.48–0.51, cuts vol-of-vol from 4.6% to 1.8%, reduces extreme returns; the Sharpe gain is concentrated in risk assets (leverage effect), negligible for bonds/FX/commodities — [Duke PDF](https://people.duke.edu/~charvey/Research/Published_Papers/P135_The_impact_of.pdf) [s]; [Man Institute](https://www.man.com/maninstitute/the-impact-of-volatility-targeting) [s]
- Bongaerts, Kang & van Dijk argue such results carry look-ahead via an ex-post scaling constant and propose an implementable conditional version — [Alpha Architect summary](https://alphaarchitect.com/volatility-targeting-improves-risk-adjusted-returns/) [s]
- 200-day rule whipsaw: on the S&P 500 1994–2019, ~180 price/200-day crosses; of 90 bullish signals, 20 winners averaging +13.69% and 70 losers averaging −1.32%; smoothing price with a 5-day SMA cut bullish signals to 34 over 25 years; long-only version was invested 72% of the time and short trades lost money — [StockCharts, A. Hill 2019](https://stockcharts.com/articles/arthurhill/2019/02/just-how-effective-is-the-200-day-moving-average.html) [s]
- Faber's "Revisited 10 Years Later" (JPM 2018) re-tests the 10-month rule with ~11 years OOS after 2005; independent work finds the TAA version not robust on 1927–1977 data and partly driven by long bonds — [Alpha Architect 2014](https://alphaarchitect.com/are-uber-simple-asset-allocation-systems-robust/) [s]; [etf.com Swedroe](https://www.etf.com/sections/index-investor-corner/swedroe-why-financial-trends-persist) [s]
- April 2025: trend CTAs lost (SG CTA ≈ −4%; IASG trend −4.59% in April) as equities and rates reversed after the tariff pause; equities clawed back April losses by month-end — [HedgeNordic](https://hedgenordic.com/2025/05/from-selloff-to-snapback-policy-swings-define-april-for-ctas/) [s]; [Institutional Investor](https://www.institutionalinvestor.com/index%2ephp/article/top-managed-futures-funds-are-down-sharply-liberation-day) [s]
- Zweig thrust fired in late April 2025 (the ~20th since WWII), i.e. a breadth "re-entry" signal arrived within weeks of the low — [Fool](https://www.fool.com/investing/2025/04/28/the-market-did-something-for-20th-time-wwii/) [s]. The S&P subsequently made records into October 2026 (2025 gain ≈16% per Siegel in CNBC) — [CNBC 2026-11-20](https://www.cnbc.com/2026/11/20/sp-500-correction-market-sell-off.html) [v]
- August 2024: S&P fell as much as 8.5% from July records; VIX hit 65 intraday on Aug 5 but closed 38.57; BIS says the S&P had recovered all the week's losses by Friday Aug 9; Cboe: full recovery within two weeks — [Kitco/Reuters](https://www.kitco.com/news/off-the-wire/2024-08-13/fear-fades-us-stocks-history-shows-quick-return-calm-unlikely) [s]; [BIS Bulletin 90](https://www.bis.org/publ/bisbull90.pdf) [s]; [Cboe](https://www.cboe.com/insights/posts/volatility-normalizes-yet-caution-remains) [s]
- Local: `us_exposure@1` (200d ±1% + HY rule + "drawdown ≥20% or VIX ≥30 → back to full") did not raise Sharpe on a momentum book 2011–2026 and did not cut the −37% max drawdown, because Feb–Mar 2020 took one month and the opportunity override re-levered — [market-signals.md](../market-signals.md) (local doc)
- Cederburg et al. critique of real-time vol management and TSMOM critique (Huang et al. 2020) are already in `academic_evidence.md` §5.

### Inferences
- Design implications: (1) **Monthly** evaluation of the trend switch (10-month SMA, as in the local probe) has far fewer whipsaws than daily 200-day crosses; a daily 200d rule should use a band (±1–3%) and/or N-day confirmation. (2) Use **partial** risk-off (e.g. 0.3–0.5) rather than zero, because in V-shaped episodes the cost is the missed rebound. (3) Fast crashes are better handled by a **volatility scaler** (realized vol over 20–60 days with a fixed target and cap ≤1.0) than by trend, accepting that it de-risks near bottoms (Aug 2024: VIX close 38.6 on the low day). (4) Re-entry accelerators: a breadth thrust or a drop in VIX term structure back into contango can bring exposure back before the 10-month SMA turns; these are rare events and must be preregistered as fixed rules, not fitted.
- The "drawdown ≥20% or VIX ≥30 → full exposure" override is a contrarian rule that conflicts with trend; it should be tested as a separate variant (already recommended in global-macro.md).
- A 12-month TSMOM sign is a near-duplicate of the 10-month SMA; using both as "two votes" adds little information but can serve as hysteresis (exit only when both negative).

### Gaps
- No peer-reviewed post-2009 net-of-cost OOS study of the S&P 10-month/200-day rule was found; Faber's 2018 OOS numbers were not retrieved.
- Whether the S&P 500 closed below its 200-day MA during August 2024 was not verified (probably not, given the 8.5% max drawdown from a record, but compute locally).
- Exact 2025 dates of the 200-day break and recovery were not retrieved; compute from local data.

---

## 4. A-shares: which indicators have documented predictive value, and where ready-made versions are published

### Takeaway
For A-shares the robust academic finding is that aggregate returns are predictable IS and OOS with combinations of predictors, and that sentiment (with turnover a standard component) matters more than in the US, but the specific practitioner thresholds (margin-financing share ≥10–12%, ERP > 6%, "地量" turnover, 破净率 spikes) are rules of thumb fitted on a few episodes (2007, 2015, 2018, 2024). The most defensible A-share exposure inputs are therefore: ERP/valuation percentile (slow), turnover and leverage extremes (contrarian alerts), and a policy-backstop regime label (Huijin/national team), not trend. Ready-made, downloadable series exist for most of these via 乐咕乐股 (through AKShare) and Tushare.

### Cited Findings
**Academic**
- Jiang, Tu, Rapach, Strauss & Zhou (J. Financial Research 2011): significant IS and OOS predictability of the Chinese aggregate market and component portfolios — [SMU](https://ink.library.smu.edu.sg/lkcsb_research/3146) [s]. Chen, Jiang & Tu (2015): OOS predictability supports market-timing gains of up to 600bp/yr over buy-and-hold (pre-cost, single study) — [SMU](https://ink.library.smu.edu.sg/lkcsb_research/4775) [s]. Predictability is time-varying and clusters around turmoil — [arXiv 1611.04090](https://arxiv.org/pdf/1611.04090) [s]
- Chinese sentiment indices typically combine turnover, new accounts, IPO first-day returns/counts, closed-end fund discount and consumer confidence; results depend on proxy choice; one study finds monthly sentiment predicts momentum (short-run continuation, long-run reversal) IS and OOS — [CUFE](https://sf.cufe.edu.cn/info/1198/6226.htm) [s]; [core.ac.uk](https://core.ac.uk/download/13246465.pdf) [s]
- General mechanism for turnover as sentiment: high market liquidity/turnover predicts lower subsequent returns — [Baker & Stein 2004, J. Financial Markets](https://doi.org/10.1016/j.finmar.2003.11.005) [bk]
- Ownership-breadth increases predict low returns in Shanghai data (a different breadth concept: number of investors) — [Choi, Jin & Yan, NBER w16591](https://www.nber.org/papers/w16591.pdf) [s]

**Practitioner thresholds (no OOS tests)**
- Margin balance / free-float market cap: 2015 peak 4.54% or 4.72% (sources differ); stable above 2.5% since Oct 2025. Financing buys / total turnover: >10% described as a "key threshold"; mostly >12% during 2015-06-12 to 06-18 — [CLS](https://www.cls.cn/detail/2408077) [s]; [The Paper](https://www.thepaper.cn/newsDetail_forward_31312948) [s]; [Ifeng](https://finance.ifeng.com/c/8mXYPZbEqEv) [s]
- Very low turnover ("地量") is commonly read as a bottoming signal (e.g. Shanghai turnover near historical lows, Jan 2019) — [Ifeng](https://finance.ifeng.com/c/7ZxhFyaYrUe) [s]

**National team / Huijin**
- April 2025: Huijin stated it acts as a 类平准基金 and would buy during abnormal volatility; Q2 2025 ETF purchases estimated at ¥150–210bn by different outlets (estimates from quarterly fund holdings × average price, not official); Huijin entities held >380bn ETF shares worth >¥1.5tn at end-2025; Jan 2026 equity ETF (ex cross-border) net outflow ¥792.2bn, with an inferred Huijin reduction in the Huatai-PineBridge CSI 300 ETF — [10jqka 2026-04-08](https://news.10jqka.com.cn/20260408/c675811824.shtml) [s]; [Jiemian](https://m.jiemian.com/article/13059828.html) [s]; [CNStock 2026-02-02](https://paper.cnstock.com/html/2026-02/02/content_2177137.htm) [s]
- Observable footprint: on 2026-11-18, late-session (last 30 min) turnover of ¥39.2bn in Huatai-PineBridge CSI 300 ETF (of ¥76.4bn for the day) and ¥30.6bn in ChinaAMC CSI 300 ETF (of ¥37.8bn); equity ETFs had ~¥580bn net creations in Q4 to date — [Eastmoney 2026-11-18](https://wap.eastmoney.com/a/202611183934033998.html) [v]

**Data sources (ready-made)**
- 乐咕乐股 via AKShare: `stock_ebs_lg` (股债利差 with CSI 300, from 2005-04), `stock_buffett_index_lg` (from 2005-04), `stock_a_ttm_lyr` (equal-weight/median A-share PE with percentiles, from 2005-01), `stock_a_all_pb` (median/equal-weight PB, from 2005-01), `stock_index_pe_lg`/`stock_index_pb_lg` (12 indices, 2005–), `stock_a_below_net_asset_statistics` (破净股 count and ratio, all-A from 2005-01, CSI 300 from 2005-04), `stock_a_high_low_statistics` (20/60/120-day highs/lows, only ~2 years), `stock_a_congestion_lg` (大盘拥挤度, ~4 years), `stock_a_gxl_lg` (A-share dividend yields, 2005–), `stock_hk_gxl_lg` (HSI dividend yield, monthly from 1973-05), `stock_market_activity_legu` (current snapshot of advancers/limit-ups only) — [AKShare valuation docs](https://raw.githubusercontent.com/akfamily/akshare/main/docs/data/stock/stock_valuation.md) [v]
- 有知有行 publishes a 全A valuation thermometer (Wind 全A); methodology not public in the sources found — [Sina](https://finance.sina.cn/fund/jjgdxw/2020-12-04/detail-iiznctke4657277.d.html?vt=4) [s]. 理杏仁 documents its percentile formula — [理杏仁 wiki](https://www.lixinger.com/wiki/value-position) [s]
- Northbound daily net flows stopped 2024-08-19 (already documented in china_hk_perspective.md).

**2026 A-share state (as reported)**
- Record daily turnover ¥3.94tn on 2026-01-14; 2026-11-18 turnover ¥1.37tn, lowest since 2025-07-07 (16-month low), below the prior 2026 low of ¥1.41tn on 2026-09-29 — [Eastmoney](https://wap.eastmoney.com/a/202611183934033998.html) [v]
- Margin balance first exceeded ¥2.6tn on 2026-01-07 — [10jqka 2026-01-09](https://stock.10jqka.com.cn/rzrq//20260109/c673874512.shtml) [s]; a search summary also claimed it exceeded ¥3tn at end-June (year not confirmed — unverified); on 2026-11-12 it was ¥2,302.9bn — [Stockstar 2026-11-13](https://wap.stockstar.com/detail/IG2026111300011594) [v]
- CSI 300 closed 3,976.46 on 2026-11-17 — [CNFin](https://www.cnfin.com/gs-lb/detail/20261118/4497194_1.html) [s]

### Inferences
- A-share block, ranked for testing: (1) **ERP percentile** (CSI 300, and dividend-yield version for CSI Dividend) as the slow exposure driver; (2) **turnover regime**: free-float turnover or 成交额/流通市值, expanding-window percentile; top decile = overheating alert, bottom decile = "地量" washout label; (3) **leverage**: margin balance/free-float cap and financing-buy share of turnover (exchange data, Tushare `margin`); (4) **破净率** (share of stocks below book) as a capitulation/bottom label (2005– history); (5) **limit-up/limit-down counts** and **new-high/new-low counts** computed from local constituent data (the AKShare high/low series has only ~2 years); (6) **policy-backstop label**: daily share changes and late-session volume spikes in the main broad ETFs (510300, 510310, 510050, 510500, 159919, 512100, 159845) as a national-team proxy; plus event dummies (2024-09-24, 2025-04-07).
- Expected direction: A-share sentiment/leverage indicators are contrarian at extremes (2007, 2015 tops), while ERP is pro-cyclical with expected returns. The 2026 state (turnover at a 16-month low, margin balance below its mid-year level, visible ETF support) reads as "deleveraged / backstopped" rather than euphoric — label only, not a validated signal.
- Mutual fund issuance, new account openings and IPO pace are policy-managed in China (CSRC slows IPOs in weak markets), so they are endogenous to the state; useful as labels, risky as predictors.
- Since own-index trend is uninformative locally for A-shares, the module should **not** port the US trend switch; any A-share trend component must be preregistered separately (e.g. on CSI 500/1000, which have not been examined).

### Gaps
- No peer-reviewed OOS evidence was found specifically for margin-financing share, 破净率, limit-up counts, new accounts or fund issuance as CSI 300/500/Dividend predictors.
- New-account data frequency/continuity (中国结算 changed publication over time) was not verified.
- 韭圈儿 methodology was not researched (paywalled app).
- The "> ¥3tn margin balance at end-June 2026" claim and the Huijin Jan-2026 reduction are unverified.

---

## 5. Hong Kong: southbound, HIBOR, short-selling ratio, AH premium, VHSI, HSI ERP

### Takeaway
Evidence is thin. The one peer-reviewed predictive result is that **southbound flows predict short-term HK returns** (driven by demand shocks). CICC's practitioner test finds a modest +1.7% average HSI gain over 20 trading days after top-quintile southbound inflow rates. The AH premium is mainly a cross-border flow/valuation label. No evidence was found for VHSI or the HKEX short-selling ratio as index predictors. HIBOR/aggregate balance belong to the rates module.

### Cited Findings
- Bian & Zhang (Pacific-Basin Finance Journal 2025, vol. 93): southbound capital flows significantly predict short-term HK stock returns; predictability is mainly driven by demand shocks — [RePEc](https://ideas.repec.org/a/eee/pacfin/v93y2025ics0927538x25002240.html) [s]
- CICC "smart money": when the southbound inflow rate was in its top 20% historically, the HSI rose 1.7% on average over the next 20 trading days; correlations with index earnings were near zero in some phases — [Webull/CICC](https://www.webull.com/news/15534327429194752) [s]
- AH premium: Hang Seng AH Premium Index fell below 120 from 157.89 in Feb 2024; a 1 s.d. higher A–H premium is associated with 0.138 s.d. more southbound flow (NBER w30893) — [Longbridge](https://longbridge.com/en/news/283481439) [s]; [NBER w30893](https://www.nber.org/system/files/working_papers/w30893/w30893.pdf) [s]
- Southbound flows: record HK$1,404.8bn net inflow in 2025; single-day record HK$35.88bn on 2025-08-15; 2026 inflows continued except for a net outflow in May; nearly HK$100bn net buying from July to 2026-09-11 — [CS.com.cn epaper 2026-01-14](https://epaper.cs.com.cn/zgzqb/images/2026-01/14/A07/zqDB0614.pdf) [s]; [Eastmoney 2026-09-12](https://finance.eastmoney.com/a/202609123872470558.html) [s]
- Southbound share of HK China-stock turnover rose from 9% (2020) to 23% (2025 YTD) — [UBS](https://www.ubs.com/global/en/wealthmanagement/insights/marketnews/article.2487688.html) (already in the prior round)
- HSI monthly dividend yield from 1973-05 is downloadable (AKShare `stock_hk_gxl_lg`, from 乐咕乐股) — [AKShare docs](https://raw.githubusercontent.com/akfamily/akshare/main/docs/data/stock/stock_valuation.md) [v]

### Inferences
- HK block: (1) **ERP** = HSI dividend yield (or 1/forward PE where available) − (0.7·UST10Y + 0.3·CGB10Y), expanding percentile, slow tilt; (2) **southbound**: 20-day net buying ÷ southbound-eligible market cap or ÷ HK turnover, percentile; top-quintile = supportive, net outflow streaks = warning; horizon ≤1 month; (3) **VHSI** level/percentile and VHSI − VIX as a local stress label; (4) **AH premium** as a relative-valuation/flow label (affects which listing to hold, not total exposure); (5) **US risk-off overlay**: because HK's contemporaneous beta is to SPY and the dollar (prior round), a US stress alert (VIX backwardation, US trend down) can cap HK exposure even though US trend does not predict HK next-month returns.
- Southbound is published daily via HKEX/Tushare (`moneyflow_hsgt` southbound fields, `ggt_daily`) unlike northbound; this is PIT-clean once the release time (after close) is respected.

### Gaps
- No study found on VHSI, HKEX short-selling turnover ratio, or HSI forward-PE ERP as predictors of HSI returns.
- No HSI forward P/E free long history was found (IBES-based series are paid).
- Whether southbound predictability survives costs and the 2024–2026 structural increase in flows is unknown.

---

## 6. Point-in-time-safe definitions for breadth and trend from local constituent data

### Takeaway
Breadth must be computed on the index membership (or a rule-based universe) as of each date, including stocks later delisted, using adjusted prices available at that date, with a minimum history requirement and explicit handling of suspensions. Where historical membership is unavailable (S&P 500 is paid), use a rule-based universe (e.g. top-500 by float market cap at each rebalance date from the local US universe), which is survivorship-free by construction.

### Cited Findings
- Zaremba et al. define breadth as average # rising minus # falling stocks within a portfolio (64 countries, 1973–2018), robust to momentum/trend controls — [Economic Modelling 2021](https://econpapers.repec.org/RePEc:eee:ecmode:v:97:y:2021:i:c:p:348-364) [v]
- Measurement matters for valuation too: CAPE from aligned index constituents with cap weights forecasts better than aggregate CAPE — [Alpha Architect](https://alphaarchitect.com/cape-ratios/) [s]
- Zweig thrust definition: 10-day average of advancers/(advancers+decliners) moving from <0.40 to >0.615 within 10 days — [Fool](https://www.fool.com/investing/2025/04/28/the-market-did-something-for-20th-time-wwii/) [s]
- 2026 example of breadth at index peak: % of S&P 500 stocks above 200-day MA was 74% in mid-August, 41% at end-September, 47% on the 2026-10-06 record, 56% on 2026-11-17; Nasdaq-100 63% → 43% — [OptionPundit](https://www.optionpundit.com/blog/stock-market-sell-off-what-fell-what-turned) [v]

### Inferences (recommended exact definitions)
- **Universe U(t)**: A-shares: CSI 300 / CSI 500 / CSI 1000 membership from Tushare `index_weight` (monthly snapshots; carry forward the last snapshot ≤ t). US: top-500 (and top-1000) by market cap at each month-end from local data (same rule as `us-top1000` snapshots). HK: HSI constituents if history is available, else top-100 by market cap in the local HK universe. Membership effective date = announcement-effective date, never later information.
- **% above MA(n)**: share of i ∈ U(t) with adjusted close_i(t) > SMA_n(adj close_i) over the last n trading days, using adjustment factors as known at t (back-adjust from t, not from today; or compute with returns). Require ≥ n valid observations; exclude stocks suspended on t (A-shares) from both numerator and denominator; exclude `price_imprecise`/`adj_imprecise` rows. Report n = 50 and 200.
- **Advance/decline**: daily count of i ∈ U(t) with r_i(t) > 0 minus r_i(t) < 0; A/D ratio = adv/(adv+dec); McClellan = EMA19 − EMA39 of (adv − dec)/(adv + dec) (ratio-adjusted, so universe size changes do not create drift); Zweig = EMA10 of adv/(adv+dec).
- **New highs/lows**: count of i ∈ U(t) at 252-day high/low (require 252 valid days); net = (NH − NL)/|U(t)|.
- **A-share limit counts**: limit-up/limit-down determined by board-specific limits on the date (main board 10%, ChiNext/STAR 20% after their reform dates, ST 5%, no limit on first listing days), using the exchange's rounded limit price, not a return threshold.
- **Equal-weight vs cap-weight**: EW index of U(t) / CW index of U(t) (RSP/SPY from 2003 as an external cross-check; CSI 300 EW 000984 vs 000300 for A-shares).
- **Trend on the index**: total-return index (CSI 300 TR H00300, CSI Dividend TR H00922; SPY adjusted or Ken French market) to avoid dividend drift; monthly 10-month SMA evaluated on month-end closes; daily variants with band and confirmation days as fixed parameters in the rule id.
- **Causality test**: each breadth series must be recomputed on truncated history and match exactly (existing FinQc rule).

### Gaps
- Free historical S&P 500 membership is not available from primary sources; the rule-based top-N proxy differs from the official index (sector/eligibility rules).
- Whether Tushare `index_weight` covers CSI 300 membership monthly back to 2005 was not verified this session.

---

## 7. What worked or failed in 2022, Aug 2024, Apr 2025, and 2026

### Takeaway
Slow bear (2022): trend-type rules are expected to help (verify locally). Fast shocks (Aug 2024, Apr 2025): trend and vol-scaling de-risked near lows and missed V-shaped recoveries; breadth thrusts and contrarian VIX/drawdown overrides caught the rebound. 2026: breadth weakened **before** the October peak (47% above 200d at the record vs 74% in August), the S&P broke its 200-day on 2026-11-17, reached a >10% drawdown intraday/close around 2026-11-20 (VIX >37 reported), then recovered to ~6.4% below the peak by month-end and reclaimed the 200-day — a likely whipsaw for daily trend rules. The equal-weight S&P outperformed (rising RSP/SPY), so an RSP/SPY breadth alert would **not** have fired, while % above 200d did diverge.

### Cited Findings
- 2026 sell-off timeline: record close 7,818.93 on 2026-10-06; 2026-11-17 close 7,340.53 (−6.1%), first close below the 200-day (~7,345) "since 7 April"; VIX 15 on the record day, 28.18 on 2026-11-05, 25.46 on 2026-11-17; equal-weight S&P +1.6% since the record day and only 3.8% below its high; Nasdaq-100 −13.5%; Russell 2000 −11.9%; 10Y 5.10%; NYSE 590 new lows vs 68 new highs on 2026-11-16 — [OptionPundit](https://www.optionpundit.com/blog/stock-market-sell-off-what-fell-what-turned) [v]
- 2026-11-20: S&P 500 and Dow "off more than 10% from their records" (correction); S&P broke the 200-day on Tuesday and "convincingly" on Thursday, triggering CTA selling; Nasdaq worst week since March 2020 (−10%); Nvidia −23% on the week; 10Y briefly above 5%; markets pricing Fed hikes in December and January — [CNBC](https://www.cnbc.com/2026/11/20/sp-500-correction-market-sell-off.html) [v]
- Schwab (search summary): S&P closed 6,910.39 on Nov 20 with VIX above 37 and 46% of members above their 200-day; month-end S&P 7,344, about 3% lower for November, vs an early-October high of 7,844 — [Schwab](https://www.schwab.com/learn/story/market-volatility) [s]. TheStreet: S&P back above its 200-day (~7,360) for the first time since Nov 16, VIX −12% to 19.25 — [TheStreet](https://pro.thestreet.com/market-commentary/tech-leads-again-as-the-sp-500-gets-back-above-its-200-dma) [s]. StreetStats: 58.2% of S&P 500 members above 200-day on Nov 25 — [StreetStats](https://streetstats.finance/markets/breadth-momentum/SP500) [s]
- Consistency check with local data: SPY 728.3 vs 779.1 peak (−6.5%) and VIX 23.8 at end-Nov agree with the month-end figures; local 2026 VIX closing max 35.9 vs "above 37" (Schwab) suggests the 37 figure is intraday or a different source — unresolved.
- August 2024 and April 2025 facts: see §3 (BIS, Cboe, Kitco; HedgeNordic, Fool).

### Inferences
- 2026 lessons for the module: (1) **% above 200d divergence at highs** (index within ~3% of its high while <50% of members are above their 200d) was an early warning for Oct 2026; (2) RSP/SPY is a "narrow leadership" label, not a crash warning, and its sign flipped in 2026 (cap-weight mega-cap AI stocks led the fall); (3) a daily 200d rule with ±1% band likely exited around Nov 17–20 and re-entered near month-end (round-trip loss); the monthly 10-month rule probably stayed invested (to verify locally); (4) VIX ≥30 with drawdown ≥10% (not 20%) occurred and reversed quickly, like Aug 2024.
- 2022 (to verify locally): a slow, inflation/rates-driven bear with breadth weak all year; the trend switch and 12m TSMOM should have cut exposure early in 2022; valuation (high CAPE, rising real yields → falling ECY) and a rates-driven negative stock–bond correlation were consistent warnings; contrarian sentiment extremes (AAII bearish readings) fired early and repeatedly (mid-2022) before the October low — this last point is background and unverified here.

### Gaps
- No sourced day-by-day 2022 trend/breadth audit was retrieved; compute locally.
- "First close below the 200-day since 7 April" — the year of that April date was not stated; local data should determine whether there was a spring-2026 break.
- Late-Nov 2026 AAII, NAAIM, CNN F&G, put/call and VIX term-structure readings were not found in sources.

---

## 8. Recommended module design: sub-blocks per market, best 2–4 indicators each, and outputs

### Takeaway
Output per market = one bounded exposure factor (0–1) + a small set of state labels + event alerts. The exposure factor should be driven by a minimal, preregistered core (US: trend + vol scaling; A-shares: ERP + turnover/leverage extremes; HK: ERP + southbound), with every other block producing labels and alerts only until it beats the core in a holdout. This mirrors the prior round's conclusion that complexity did not add OOS value.

### Cited Findings
- Simple trend captured most of the US timing benefit locally; macro voting mainly lowered average exposure and turnover — [global-macro.md](../global-macro.md) (local doc)
- Vol targeting improves equity tails and modestly raises Sharpe (Harvey et al.) — [Duke PDF](https://people.duke.edu/~charvey/Research/Published_Papers/P135_The_impact_of.pdf) [s]
- Breadth adds beyond trend IS across 64 markets (Zaremba et al.) — [Economic Modelling](https://econpapers.repec.org/RePEc:eee:ecmode:v:97:y:2021:i:c:p:348-364) [v]
- Short interest and margin capacity are the strongest academically documented positioning predictors (RRZ 2016; DKP 2020) — [RRZ](https://econpapers.repec.org/RePEc:eee:jfinec:v:121:y:2016:i:1:p:46-65) [s]; [DKP](https://ideas.repec.org/a/oup/revfin/v24y2020i5p1039-1077..html) [s]
- Southbound predicts short-term HK returns (Bian & Zhang 2025) — [RePEc](https://ideas.repec.org/a/eee/pacfin/v93y2025ics0927538x25002240.html) [s]

### Inferences

**Sub-block matrix (best 2–4 per market; E = may enter exposure after holdout; L = label; A = alert)**

| Block | US | A-shares | HK |
|---|---|---|---|
| Trend | 10-month SMA on TR index, monthly (E, core); 200d with band + confirmation as daily label (L); 12m TSMOM sign as hysteresis (L) | Own trend not predictive locally → label only (L); test CSI 500/1000 trend separately | Own trend not predictive locally → label (L) |
| Breadth | % of PIT top-500 above 200d (L, divergence A); Zweig thrust (A, re-entry candidate); NH−NL net (L); EW/CW ratio (L) | % of CSI 300/500 members above 200d (L); limit-up/limit-down counts (A at extremes); 破净率 (L, capitulation) | % of HSI/top-100 above 200d (L) |
| Valuation / ERP | ECY = 1/CAPE − DFII10 percentile (L; bounded tilt candidate E) | CSI 300 ERP (1/PE − CGB10Y) and dividend-yield ERP for CSI Dividend, expanding percentile (E, core candidate); Buffett indicator (L) | HSI dividend yield − (0.7·UST10Y + 0.3·CGB10Y) percentile (E candidate) |
| Sentiment / positioning | Short-interest index (E candidate, 3–12m horizon); AAII bull−bear 8-week avg (A at extremes); NAAIM (L) | Turnover percentile (free-float) (A: top decile overheat / bottom decile washout); new accounts, fund issuance (L) | Southbound 20d net buying percentile (E candidate, ≤1m horizon); AH premium (L) |
| Volatility / options | Realized-vol scaler, fixed target, cap 1.0 (E, core); VIX/VIX3M > 1 (A: stress); VRP (E candidate, quarterly) ; SKEW (L) | Realized vol of CSI 300 (scaler candidate); iVIX/中证300波指 if available (L) | VHSI percentile, VHSI − VIX (L) |
| Earnings / revisions | Aggregate forward-EPS revision breadth (L; paid data) | Consensus revisions (L; paid) | EPS revisions (L) |
| Flows / leverage | FINRA margin debt vs 6–12m MA, margin capacity (E candidate); ICI flows, buybacks (L) | Margin balance/free-float cap and financing-buy share of turnover (A at >10–12%); broad-ETF share changes + late-session volume (national-team label L/A); policy event dummies (L) | Southbound (above); short-selling turnover ratio (L) |

**Exposure factor (per market, deterministic, versioned)**
- US `us_exposure@2` candidate: e = clip(T × V × (1 + τ·val), 0, 1), with T = 1 if TR index > 10-month SMA else r_off (fixed, e.g. 0.3–0.5); V = min(1, σ_target / σ̂_60d); val ∈ {−1, 0, +1} from ECY terciles (expanding), τ ≤ 0.15. Optional re-entry: if Zweig thrust fires or VIX/VIX3M returns below 0.9 after a stress alert, set T = 1 until the next month-end evaluation. All parameters fixed in preregistration; compare against trend-only.
- A-shares `cn_exposure@1` candidate: e = base(ERP percentile bucket: e.g. 0.4 / 0.7 / 1.0) × overheat haircut (turnover top-decile AND financing-buy share >10% → ×0.7) with a floor when the policy-backstop label is active. This is a hypothesis with practitioner-only support; test on CSI 500/1000 and the forward record (CSI 300 2011–2026 is already contaminated).
- HK `hk_exposure@1` candidate: e = base(ERP percentile) × southbound modifier (top quintile ×1, net-outflow 20d bottom quintile ×0.8) × US-stress cap (if US VIX/VIX3M > 1 and US trend down, cap at 0.6).

**State labels (daily, for briefs; not inputs to exposure unless promoted)**
- trend: up / down / whipsaw (≥2 crosses in 40 days)
- breadth: broad (>70% above 200d) / narrow (index within 3% of high and <50%) / washed-out (<20%) / thrust (Zweig fired in last 20 days)
- valuation: cheap / fair / expensive (expanding terciles; deciles for extremes)
- sentiment: euphoric / neutral / panic (AAII, turnover, F&G replica percentiles)
- volatility: calm / elevated / stress (VIX percentile; term-structure backwardation)
- leverage: building / stable / unwinding (margin debt 6m change; A-share financing share)
- policy (A-shares): backstop active / inactive (ETF footprint, event dummies)

**Alerts (event flags; each with fixed definition and a forecast entry in `ledger/forecasts/` for scoring)**
- Divergence: index within 3% of 52-week high and % above 200d < 50% (fired in Oct 2026).
- Crash state: VIX/VIX3M > 1 and % above 50d < 20%.
- Thrust/re-entry: Zweig thrust; VIX term structure back in contango after a crash state.
- Leverage extreme: A-share financing-buy share > 10% or margin/float cap > 4%; US margin debt YoY in top decile.
- Washout: A-share turnover bottom decile + 破净率 top decile (Nov 2026 turnover at 16-month low).
- Policy footprint: broad-ETF late-session volume > k × 20d average with share creations.

**Discipline**
- Every E-candidate must beat the trend-only (US) or ERP-only (CN/HK) core in a preregistered holdout, with trial counts added to DSR (the previous round already used ~90 trials). Labels and alerts are scored as forecasts (Brier) before any promotion.
- Rare-event signals (Zweig thrust, Hindenburg Omen) cannot be validated statistically; if used, use them only as pre-specified overrides with small effect, and never fit their thresholds.

### Gaps
- None of the composite exposure rules above has been tested; they are design proposals that combine published evidence with the local findings.
- Free long-history data are missing for: US aggregate earnings revisions, HSI forward P/E, CNN F&G history, Investors Intelligence, and BofA/GS composites.
