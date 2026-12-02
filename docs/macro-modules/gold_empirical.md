# Gold module: empirical probe (exploratory, not preregistered)

Script: `notebooks/gold_module_probe.py`. Run from the repo root with `.venv/bin/python notebooks/gold_module_probe.py <cache_dir>`. It runs in about 8 seconds once the cache is filled. It checks the design in `gold_module.md` §6 and the **[local]** claims made in that file. Run date: 2026-12-02. Data run to 2026-11-27 for GLD, 2026-10 for the World Bank series and 2026-11-24 for COT.

## 1. Status and trial count

- **Exploratory, NOT preregistered.** Nothing here may go into `ledger/experiments/`. The test list in section 3 was written into this file before any test was run, and it is reproduced unchanged.
- **Trial count: 41 evaluations.** 38 were listed in advance. Three were added after the first run, and they are labelled where they appear:
  - two rows replicating the survey's GLD trend figure with its own timing (R1 and R2 entered at the signal close);
  - one control variant of the GPR interaction test (S5 with Δdollar and Δ10Y as controls).
- Each evaluation is reported at 1–4 horizons, so there are roughly 120 test statistics in total.
- **How to read the t-statistics.** With about 41 independent trials, the largest |t| expected under pure noise is roughly 2.5–2.7. No result in this note clears that bar convincingly. Newey–West t-statistics on overlapping returns overstate precision: in a simulation with this note's sample sizes and persistent signals, the NW t (about h lags) rejected a true null 9–19% of the time at a nominal 5%. Every overlapping-horizon test therefore also reports **t (n/h)**, the correlation's t on the effective sample n/h, as in the rates/FX probe (audit 2026-12-02). Read that one.
- **Holdout respected.** No gold return statistic starts before 1993-01. World Bank prices from 1960–1992 are used only to warm up 10/12-month lookbacks for signals dated 1993-01 or later. Contemporaneous statistics whose window would reach into 1992 are masked in the code: same-month and same-6-month returns in T6, and the contemporaneous gold/copper row in T7 (from 1993-04, audit fix).

## 2. Data, units and point-in-time handling

| Series | Source (cached under the scratch cache dir) | Units / definition | Coverage used | Point-in-time rule |
|---|---|---|---|---|
| Gold, silver, copper (long monthly) | World Bank Pink Sheet `CMO-Historical-Data-Monthly.xlsx`, sheet "Monthly Prices" (parsed with zipfile+lxml; units asserted in code) | Gold and silver: USD/troy oz, **monthly average** of the London PM fix. From June 2025 the gold series is a "spot average of daily rates" (a definition change). Copper: USD/metric ton, LME settlement average | 1960-01 to 2026-10. Statistics from 1993-01 only | Signal at the end of month t uses the month-t average (computable at month end from daily fixes). **Execution at the next month's average (TWAP).** The position decided at t earns avg(t+2)/avg(t+1) − 1, so no return overlaps the signal window |
| GLD, SLV, GDX, BIL | Local `data/market/us/clean/daily.parquet`, `adj_close`, `adj_imprecise` rows excluded | USD per share; GLD ≈ 0.09 oz with a 0.40%/yr fee drag | 2010-01-04 to 2026-11-27 | Daily: signal at the close of t, entry at the close of t+1. Monthly: signal at the last close of a *completed* month, entry at the close of the first session of the next month. November 2026 is incomplete and is excluded from monthly signals |
| 10Y TIPS yield | FRED `DFII10` | percent | 2003-01 → | Used from the next session (weekly tests start forward returns one week later) |
| Broad dollar | FRED `DTWEXBGS` (Jan 2006 = 100); before 2006, `DTWEXM` (Mar 1973 = 100, major currencies only) rescaled and spliced | index | 1973 → | H.10 is published weekly: the T6 states use it 7 days after the observation (audit fix); the weekly T1 tests start forward returns one week later |
| GVZ | FRED `GVZCLS` | annualised implied vol, % | 2008-06-03 → | Lagged one session |
| Fed funds, 2Y, 10Y, T-bill | FRED `DFF`, `DGS2`, `DGS10`, `TB3MS` | percent | 1954/1976/1962/1934 → | Daily series re-dated one business day, then month-end or monthly-average values, used the following month (T6 states; audit fix, they were unlagged) |
| COMEX gold positioning | CFTC Socrata disaggregated `72hh-3qpy` (managed money) and legacy `6dca-aqww` (non-commercial), code 088691 | net long / open interest | 2006-06 → / 1986-01 → | Tuesday positions, available Friday (report + 3 days), traded at the next session |
| Geopolitical risk | Caldara–Iacoviello `data_gpr_export.dta` (Stata file; read with pandas) | GPR-threats index (GPRT), 1985–2019 = 100 | 1985 → | Monthly average index, compared with avg-to-avg gold returns over the same month |
| US equity | Ken French `F-F_Research_Data_Factors` | monthly market excess return | to 2026-09 | Calendar month |
| Shanghai Gold Benchmark | SGE public page, fetched via AKShare `spot_golden_benchmark_sge` in a throwaway venv | CNY/g, PM fix | 2016-04-18 → 2026-11-30 | Converted at FRED `DEXCHUS`; monthly average compared with the World Bank London average; used one month later |
| PBoC gold reserves | AKShare `macro_china_foreign_exchange_gold` (Sina mirror of SAFE data) | 10k troy oz, converted to tonnes | 1978 → 2026-10 | Released about the 7th of the next month |
| Chinese gold ETF shares | SSE public page via AKShare `fund_etf_scale_sse` (518880 and other 518xxx funds), month ends | shares outstanding | 2016-01 → 2026-11 (130 of 131 months; 2020-01 missing) | Month end |

Notes.
- The China files are produced by a helper that the script embeds as `CHINA_HELPER`. If they are missing, the script writes the helper to `<cache>/china/fetch_china.py`, and it must be run in a throwaway AKShare venv. Nothing was installed into `.venv`.
- **Excluded on purpose:**
  - GLD tonnage history. It is reachable through AKShare `macro_cons_gold`, but that hits an unofficial jin10.com API outside the permitted source list. It was fetched once while probing and then deleted unused.
  - WGC Goldhub data (redistribution licence).
  - Stooq and LBMA price feeds. Both refused automated access (bot check / HTTP 403), and they were not worked around.
- **Validation of the China series against published facts:**
  - The premium peaks at +4.25% ($81/oz) in 2023-09, the WGC-reported record.
  - PBoC purchases are zero from May to October 2024, the known pause.
  - PBoC holdings are 2,435 t at 2026-10, matching WGC.
- **Current FRED vintages are used.** The market series used here are not revised.

## 3. Pre-written test list (written before running)

Rule-variant budget: 38 specifications (counted below). Each specification is evaluated at several horizons; horizons are reported, not searched, and are listed with each test.

Holdout: no gold return statistic is computed on data before 1993-01. Earlier prices are loaded only to warm up moving averages and 12-month lookbacks for signals dated 1993 onward. 1975–1992 stays untouched for a later preregistered trend test.

Point-in-time rules used throughout: a signal at date t uses only data published by t; trading starts at the next period. FRED daily series are used from the next session; COT positions (Tuesday) are used from the Friday release; monthly World Bank averages are used from the month after; expanding-window percentiles only (computed on data strictly before t, minimum history stated per test).

**T1 Fair-value gap (3 specifications).**
- F1: weekly (Friday) Δln GLD regressed on ΔDFII10 (pp) and Δln DTWEXBGS over a rolling 156-week window ending at t−1; out-of-sample residual e_t = y_t − b_{t−1}·x_t (intercept estimated but not subtracted, so the gap includes drift); 13-week cumulative residual divided by (rolling residual s.d. × √13).
- F2: as F1 with a 26-week cumulative residual.
- F3: monthly-average version on the World Bank series (2003+, 60-month window, 3-month cumulative residual), which reaches back to 2008.
- Report: rolling R² and betas by year (looking for the post-2022 break); cumulative residual path; Spearman IC and Newey-West t of the gap against forward 1/3/6/12-month returns (entry one week / one month later). No direction is assumed: negative IC = mean reversion, positive = momentum.

**T2 Trend (13 evaluations = 6 rules × 2 data sets + 1 daily rule).** Long gold or cash.
- R1 TSMOM12 (12-month return > 0); R2 SMA10 (price > 10-month average); R3 TSMOM6; R4 3/12-month average crossover; R5 trend state = mean(R1, R2) ∈ {0, ½, 1}; R6 R1 scaled by min(1.5, σ*/σ̂₁₂) where σ̂₁₂ is trailing 12-month realised vol and σ* its expanding median (scale-free vol targeting).
- Data set A: World Bank monthly average gold, 1993-01 to latest. Execution at the next month's average (TWAP), so the position decided at the end of month t earns avg(t+2)/avg(t+1) − 1; no return overlaps the signal window. Cash = 3-month T-bill (TB3MS).
- Data set B: GLD, month-end signal, entry at the close of the first session of the next month, 2011-01 to latest. Cash = BIL.
- R7: GLD daily, close > 200-day average, entry at the next close.
- Report: annualised excess return, vol, Sharpe, max drawdown, exposure, turnover versus buy-and-hold; subperiods (A: 1993–2000, 2001–2011, 2012–2019, 2020–latest; B: 2011–2018, 2019–latest); stationary block bootstrap (mean block 12 months, 2,000 draws) 90% interval for Sharpe(rule) − Sharpe(buy-and-hold).

**T3 Froth / crowding count (6 = composite + 5 components).**
- C1: GLD / 200-day average − 1 above its expanding 95th percentile.
- C2: GVZ above its expanding 90th percentile, or GVZ 5-day log change above its expanding 95th percentile.
- C3: GLD/SLV ratio below its expanding 5th percentile (silver froth).
- C4: ETF holdings 3-month change above the 90th percentile — only if a permitted source is found; otherwise a gap.
- C5: COMEX managed-money net long / open interest above its expanding 90th percentile (Friday release).
- C6: Shanghai premium (monthly, from 2016) outside its expanding 10th–90th percentile band — monthly tag, reported separately, not in the daily count.
- Minimum history for every expanding percentile: 126 daily observations (52 weekly for COT, 24 monthly for C6).
- Report: every episode where the daily count first reaches 1, 2, 3, … (new episode only after ≥ 21 sessions below the level) since 2008; forward 1/3/6-month GLD return and 3-month max drawdown; false positive = GLD higher 3 months later; base rates for comparison; October 2025 discussed explicitly.

**T4 Volatility state (2).** GVZ expanding percentile buckets (< 50, 50–90, > 90) and 20-day realised vol expanding percentile buckets; forward 1/3-month GLD return, share positive and forward 3-month max drawdown by state.

**T5 Positioning (4).**
- P1 disaggregated managed-money net/OI level (2006+) against forward 13/26/52-week GLD returns: full-sample quintiles (to replicate the claim) and expanding-percentile quintiles; both tails (bottom/top decile).
- P2 13-week change in P1.
- P3 legacy non-commercial net/OI level (1986+) against forward 3/6/12-month World Bank TWAP returns, 1993+.
- P4 3-month change in P3.

**T6 Conditioning on other modules' states (6).** Gold returns (World Bank TWAP, next month; same-month shown for context) split by:
- S1 dollar trend: sign of the 6-month change in the broad dollar (DTWEXM spliced before 2006), 1993+.
- S2 real-yield trend: sign of the 6-month change in DFII10, 2003+.
- S3 Fed cycle: sign of the 12-month change in the fed funds rate (DFF), 1993+.
- S4 Fed path: sign of DGS2 − DFF, 1993+.
- S5 geopolitical response: same-month gold return on standardised Δln GPR-threats (Caldara–Iacoviello), interacted with S3 easing vs tightening; plus the next 3 months cumulative. Tests BIS WP 1380's "only in easing" claim.
- S6 equity stress months (Fama–French market excess return ≤ −5%): gold return in those months by S3 state.

**T7 Ratios (4).**
- G1 gold/silver ratio (World Bank) expanding percentile → forward 3-month gold return.
- G2 same → forward 3-month US equity return.
- G3 gold/copper 3-month log change → next 3-month change in the 10Y yield (and the contemporaneous correlation for context).
- G4 GDX/GLD 3-month log change → forward 3-month GLD return (2010+).

**T8 China demand tags (reachability; no rule variants beyond C6).** SGE benchmark vs London in USD (premium), PBoC monthly gold reserves, Chinese gold ETF shares (518880 and SSE peers).

**T9 2024–2026 case study.** Month-by-month table of every module output from 2024-01 to the latest month.

Count: T1 3 + T2 13 + T3 6 + T4 2 + T5 4 + T6 6 + T7 4 = **38**.

## 4. Results

### T1 Fair-value gap

**The opportunity-cost fit broke after 2021, and the real-yield beta is what disappeared.** The table shows the rolling 156-week fit at each year end.

| Window ending | R² | β TIPS (log return per +1pp) | β dollar (elasticity) | Cumulative OOS residual since 2013 |
|---|---:|---:|---:|---:|
| 2013 | 0.30 | −0.054 | −1.63 | −17.5% |
| 2016 | 0.27 | −0.060 | −1.01 | +4.8% |
| 2019 | 0.48 | −0.102 | −0.87 | +26.2% |
| 2021 | **0.56** | **−0.125** | −0.95 | +32.9% |
| 2022 | 0.42 | −0.064 | −1.13 | +63.3% |
| 2023 | 0.35 | −0.039 | −1.19 | +72.4% |
| 2024 | 0.23 | −0.035 | −0.95 | +106.7% |
| 2025 | 0.16 | −0.017 | −1.22 | +152.0% |
| 2026-11 | **0.15** | **−0.007** | **−1.75** | +137.3% |

Static weekly fits by period:

| Period | R² | β TIPS | β dollar | Unexplained drift (alpha, ann.) |
|---|---:|---:|---:|---:|
| 2016–21 | 49.5% | −0.112 | −0.92 | +5.4% |
| 2022–24 | 23.9% | −0.035 | −0.95 | +18.8% |
| 2025–26 | 18.0% | −0.017 | −2.02 | +13.7% |
| 2026 YTD | 18.9% | −0.039 | −2.22 | −11.2% |

- The dollar beta did not break; it doubled in 2025–26. The real-yield beta fell from about −12% per 100bp to roughly zero, which matches the literature's 2022 break.
- Monthly-average version (60-month window): rolling R² averaged 0.29 in 2008–12, 0.40 in 2013–21 and 0.37 in 2022–26. Monthly fits degrade less than weekly ones.

**Attribution: real yields and the dollar explain little of the big moves on either side of the cycle.** The table splits GLD's log return (%) using out-of-sample rolling betas. Weeks are grouped by the year of their ending Friday, so a year's first week can include up to four sessions of the previous year.

| Year | Gold | Real-yield part | Dollar part | Residual (incl. drift) |
|---|---:|---:|---:|---:|
| 2013 | −31.5 | −9.5 | −4.5 | −17.5 |
| 2020 | +21.4 | +13.0 | +1.1 | +7.4 |
| 2022 | −0.8 | **−26.2** | −5.0 | **+30.4** |
| 2023 | +11.9 | +0.2 | +2.7 | +9.1 |
| 2024 | +23.3 | −2.1 | −8.9 | **+34.3** |
| 2025 | +54.6 | +0.7 | +8.5 | **+45.4** |
| 2026 weeks (from the 26 Dec 2025 close) | −22.0 | −1.8 | −5.6 | −14.7 |
| 2026 from the 2 Jan close (≈ YTD; calendar YTD is −17.0) | −17.5 | −1.7 | −5.4 | **−10.3** |
| From the peak weekly close (27 Feb) | −36.9 | −2.0 | −7.3 | **−27.6** |

- Most of the 2026 decline (log terms, to 27 Nov) is *residual*: about 60% of the year-to-date move (−10.3 of −17.5) and 75% of the fall from the peak weekly close (−27.6 of −36.9). The non-macro premium built up in 2022–25 is unwinding. Real yields and the dollar, with rolling betas, account for about 7pp of the YTD move and 9pp of the peak-to-date fall. (The first version called the −22.0 row "YTD"; it starts on 26 Dec 2025 and includes a −4.5% week that is mostly 2025.)
- This qualifies the survey's view that the rates/dollar repricing "explained the legs". It explains the direction of the 2026 legs, but with betas estimated on 2023–25 it explains little of their size. A static 2026-only fit (dollar beta −2.2) does better, but that is hindsight.

**Prediction test. The gap does not mean-revert; if anything it trends (positive IC = momentum).**

| Gap | Horizon | n (weekly) | IC | NW t | t (n/h) | IC non-overlapping (n) | Forward return if gap > +1.5σ | if < −1.5σ | all |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|
| 13w | 1m | 708 | +0.08 | 1.10 | 1.01 | +0.07 (177) | +1.3% | −1.2% | +0.6% |
| 13w | 3m | 699 | +0.08 | 0.91 | 0.54 | +0.14 (54) | +3.7% | −0.3% | +2.2% |
| 13w | 6m | 686 | +0.12 | 1.05 | 0.60 | +0.23 (27) | +7.1% | −3.1% | +4.8% |
| 13w | 12m | 660 | +0.24 | 1.92 | 0.80 | +0.25 (13) | +20.7% | −3.7% | +10.9% |
| 26w | 1m | 695 | +0.09 | 1.18 | 1.23 | +0.04 (174) | +1.4% | +0.5% | +0.7% |
| 26w | 3m | 686 | +0.13 | 1.05 | 0.93 | +0.09 (53) | +4.3% | +3.5% | +2.3% |
| 26w | 6m | 673 | +0.17 | 0.98 | 0.85 | +0.22 (26) | +8.0% | +0.0% | +5.0% |
| 26w | 12m | 647 | +0.39 | 2.09 | 1.38 | +0.34 (13) | +24.5% | +5.8% | +11.3% |
| Monthly avg, 3m gap (2008-04+) | 1/3/6/12m | 221–210 | +0.05/+0.12/+0.18/+0.37 | 0.9/1.0/1.1/2.7 | 0.7/1.0/1.1/1.6 | | | | |

- A "rich" gap was followed by *higher* returns. The gap includes drift, so it is largely a residual-trend measure, and it overlaps with TSMOM.
- The 12-month result rests on about 13 independent years. On the effective sample its t is 0.8 (13w gap), 1.4 (26w gap) and 1.6 (monthly), not about 2, so it does not clear even a single-test bar.
- **Mean reversion is rejected in sign at every horizon. Momentum is suggestive, not established.**

### T2 Trend

**Data set A: World Bank monthly average gold, 1993-01 to 2026-08 signals (404 months), TWAP execution, cash = 3-month bill.**

| Rule | Ann. excess | Vol | Sharpe | Max DD | Exposure | Turnover/yr | SR 93–00 | SR 01–11 | SR 12–19 | SR 20–26 | ΔSR 90% CI | P(ΔSR>0) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| Buy & hold | 5.8% | 12.7% | 0.46 | −39% | 1.00 | 0 | −0.66 | 1.18 | −0.11 | 0.92 | | |
| R1 TSMOM12 | 5.8% | 10.7% | 0.54 | −21% | 0.65 | 1.6 | −0.72 | 1.06 | −0.14 | 0.83 | [−0.10, +0.27] | 0.72 |
| R2 SMA10 | 5.8% | 10.4% | 0.56 | −29% | 0.63 | 1.6 | −0.43 | 1.11 | −0.19 | 0.77 | [−0.09, +0.30] | 0.78 |
| R3 TSMOM6 | 4.8% | 10.4% | 0.47 | −30% | 0.62 | 1.7 | −0.73 | 0.99 | −0.29 | 0.85 | [−0.18, +0.20] | 0.49 |
| R4 MA 3/12 | 6.3% | 10.6% | 0.59 | −30% | 0.65 | 0.9 | −0.32 | 1.12 | −0.29 | 0.94 | [−0.05, +0.33] | 0.87 |
| R5 state (avg R1,R2) | 5.8% | 10.3% | 0.56 | −25% | 0.64 | 1.5 | −0.60 | 1.10 | −0.18 | 0.82 | [−0.07, +0.30] | 0.81 |
| R6 vol-scaled TSMOM12 | 5.5% | 9.1% | 0.61 | −20% | 0.57 | 1.7 | −0.59 | 1.20 | −0.19 | 1.01 | [−0.06, +0.35] | 0.88 |

**Data set B: GLD 2011-01 to 2026-09 signals (189 months), first-session execution, cash = BIL.**

| Rule | Ann. excess | Vol | Sharpe | Max DD | Exposure | Turnover/yr | SR 11–18 | SR 19–26 | ΔSR 90% CI | P(ΔSR>0) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| Buy & hold | 6.4% | 16.4% | 0.39 | −42.5% | 1.00 | 0 | 0.03 | 0.77 | | |
| R1 TSMOM12 | 4.4% | 13.5% | 0.33 | −32.1% | 0.63 | 1.7 | −0.04 | 0.63 | [−0.32, +0.17] | 0.29 |
| R2 SMA10 | 4.0% | 12.9% | 0.31 | −37.9% | 0.61 | 2.1 | −0.10 | 0.65 | [−0.36, +0.14] | 0.25 |
| R3 TSMOM6 | 5.5% | 13.1% | 0.42 | −27.1% | 0.63 | 2.2 | 0.15 | 0.66 | [−0.21, +0.22] | 0.56 |
| R4 MA 3/12 | 5.6% | 13.3% | 0.42 | −29.7% | 0.62 | 1.0 | 0.02 | 0.76 | [−0.18, +0.23] | 0.55 |
| R5 state | 4.2% | 12.8% | 0.33 | −34.3% | 0.62 | 1.8 | −0.07 | 0.66 | [−0.31, +0.16] | 0.27 |
| R6 vol-scaled | 5.8% | 13.9% | 0.42 | −35.2% | 0.66 | 2.3 | −0.09 | 0.83 | [−0.29, +0.27] | 0.50 |
| R7 daily 200-day average (2011+) | 4.5% | 13.4% | 0.33 | −34.0% | 0.61 | 8.6 | | | [−0.25, +0.23] | 0.48 |

**Replication of the survey's [local] figure** (added after the first run; same signal, entry at the signal month-end close): buy & hold Sharpe 0.38, max DD −42.9%; TSMOM12 Sharpe 0.35, max DD −28.9%.
- The drawdowns match the survey exactly (−42.9% / −28.9%), so the timing is reproduced.
- The survey's Sharpe figures were return/vol on *total* returns without subtracting the bill rate: 7.0/16.9 = 0.41 and 6.3/14.2 = 0.44. That flatters a rule that sits in cash 37% of the time.
- **On excess returns, GLD trend did not beat buy-and-hold in 2011–2026 (0.35 vs 0.38).**

Reading:
- Every trend rule cut the maximum drawdown: from about −40% to −20/−30% on the long series and from −43% to −27/−38% on GLD.
- No rule's Sharpe gain is distinguishable from zero. All bootstrap intervals contain 0, and the long-series point gains (+0.01 to +0.15; +0.08 to +0.15 without TSMOM6) are what one would expect from drawdown trimming in two bear markets (1996–2001 and 2012–15).
- The 1993–2000 bear made trend lose money too: Sharpe −0.3 to −0.7.
- Vol scaling (R6) is the best on the long series, but only by a statistically meaningless margin.

### T3 Froth / crowding count

- **Components used:** C1 extension, C2 GVZ, C3 GLD/SLV, C5 COT, so the count runs 0–4.
- **C4 ETF holdings** has no permitted source, and **C6 Shanghai premium** is monthly, so it is reported in T8.
- **Coverage:** all four components are valid from 2011-04-18. There is no daily gold series before 2010 (GLD clean data start in 2010), so 2008–09 cannot be scored.

| Level | Episodes (new after ≥21 sessions below) | With 3m forward | False positives (GLD higher 3m later) | Mean fwd 3m | Mean 3m max DD | Share of days at level |
|---|---:|---:|---:|---:|---:|---:|
| ≥1 | 33 | 32 | 22 (69%) | +2.9% | −3.5% | 24.6% |
| ≥2 | 16 | 16 | **15 (94%)** | +5.1% | −2.6% | 5.7% |
| ≥3 | 2 | 2 | 0 | −6.0% | −13.2% | 0.2% |
| ≥4 | 0 | | | | | 0 |
| All days (base rate) | | 3,863 | 57.4% of days up 3m later | +1.8% | −4.6% | |

Every episode at level ≥ 2 and ≥ 3:

| Level | Date | Fired | Ext. % | GVZ | Fwd 1m | Fwd 3m | Fwd 6m | 3m max DD | FP? |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| 2 | 2010-12-06 | C2+C3 (3 valid) | 15.3 | 20.9 | −2.0 | +2.1 | +9.8 | −6.3 | yes |
| 2 | 2011-02-24 | C2+C3 (3 valid) | 7.6 | 18.0 | +0.8 | +7.9 | +25.5 | −0.8 | yes |
| 2 | 2011-04-01 | C3+C5 (3 valid) | 7.6 | 17.2 | +5.6 | +5.6 | +15.1 | +1.3 | yes |
| 2 | 2011-08-02 | C1+C5 | 14.7 | 19.6 | +10.1 | +3.6 | +5.9 | −3.3 | yes |
| **3** | **2011-08-09** | C1+C2+C5 | 19.1 | 28.2 | +3.5 | −0.6 | −3.8 | −10.5 | no |
| 2 | 2016-06-27 | C1+C5 | 12.5 | 22.2 | +1.9 | +1.0 | −13.4 | −0.4 | yes |
| 2 | 2019-08-05 | C1+C2 | 12.0 | 15.0 | +3.0 | +2.3 | +5.5 | −0.0 | yes |
| 2 | 2020-02-24 | C1+C2 | 12.8 | 15.8 | −1.3 | +5.0 | +18.1 | −10.0 | yes |
| 2 | 2020-04-13 | C1+C2 | 13.0 | 27.6 | −0.7 | +4.6 | +11.0 | −2.9 | yes |
| 2 | 2020-07-23 | C1+C2 | 16.7 | 22.4 | +1.3 | +0.1 | −2.6 | −2.2 | yes |
| 2 | 2022-03-08 | C1+C2 | 12.9 | 29.7 | −2.9 | −7.0 | −14.4 | −9.2 | no |
| 2 | 2024-04-02 | C1+C2 | 14.3 | 16.2 | +0.2 | +2.5 | +15.5 | −0.6 | yes |
| 2 | 2024-09-12 | C1+C5 | 13.6 | 15.5 | +2.7 | +3.6 | +17.3 | −1.3 | yes |
| 2 | 2025-02-10 | C1+C5 | 14.4 | 16.2 | +2.9 | +12.0 | +15.6 | −1.5 | yes |
| 2 | 2025-04-03 | C1+C2 | 16.8 | 17.9 | +12.8 | +8.7 | +30.3 | −2.1 | yes |
| 2 | 2025-09-03 | C1+C2 | 15.9 | 19.8 | +9.5 | +18.4 | +44.9 | +1.3 | yes |
| 2 | **2025-10-10** | C1+C2 | 24.3 | 21.9 | +0.5 | **+11.5** | +16.5 | −4.2 | **yes** |
| **3** | **2026-01-26** | C1+C2+C3 | 35.2 | 30.0 | +0.3 | **−11.4** | −22.1 | −15.8 | no |

- The 33 level-1 episodes are in the script output. Their false-positive rate (69%) is *worse* than the 57% base rate.
- Three of the 16 level-≥2 episodes (2010-12 to 2011-04) were scored on only three components. Among fully scored episodes the record is 12 false positives out of 13, the same conclusion.
- **October 2025:**
  - GLD was 33.8% above its 200-day average on 20 Oct (count 2: C1+C2), and GLD then rose a further 19.8% in three months.
  - At level ≥2 this was a false positive. Level ≥3 did not fire.
  - The level-≥3 alert first fired on 2026-01-26, three sessions before the 29 Jan peak.
- **Survey claims verified:**
  - GLD was 43.1% above its 200-day average on 2026-01-28, the 2010–26 maximum (claim 43.1%).
  - GVZ was 46.0 on 29 Jan, the 98.7th percentile since 2008-06 with a median of 17.3 (claim 98.8, 17.5).
  - GLD/SLV was 4.68 on 28 Jan (claim 4.68).
  - Realised 20-day vol peaked at 59.6% on 2026-02-17 using log returns (claim 58%).
  - COT net/OI was 26.0% as released in the week before the top, about the 52nd expanding percentile (claim 24.2%, 48th percentile of 3 years).
- **Components one at a time** (all days with four valid components, mean forward 3-month return when on vs off):

| Component | Days on | On | Off | NW t | t (n/h) | 3m max DD on | off |
|---|---:|---:|---:|---:|---:|---:|---:|
| C1 extension | 11.0% | +3.4% | +1.7% | +0.7 | +0.5 | −4.7% | −4.6% |
| C2 GVZ | 13.7% | +0.2% | +2.1% | −1.0 | −0.6 | −6.9% | −4.3% |
| C3 GSR low | 0.4% | +1.0% | +1.9% | −0.2 | −0.1 | −6.9% | −4.6% |
| C5 COT | 5.5% | +0.6% | +1.9% | −0.4 | −0.3 | −4.9% | −4.6% |

- No component predicts the 3-month return.
- **The froth count is a bull-market thermometer at levels 1–2.** Level ≥3 caught the 2011 and 2026 tops with no false positive, but n = 2 is an anecdote. The 2011 hit also relies on an extension percentile built from only about 200 days of history.

### T4 Volatility state

| State | Bucket (expanding pct) | Days | Fwd 1m | Fwd 3m | P(fwd 3m > 0) | Mean 3m max DD | P(3m DD < −10%) |
|---|---|---:|---:|---:|---:|---:|---:|
| GVZ | < 50 | 2,503 | +0.9% | +2.5% | 63% | −3.9% | 7% |
| GVZ | 50–90 | 1,204 | +0.5% | +2.0% | 56% | −4.8% | 13% |
| GVZ | > 90 | 355 | +0.0% | −0.6% | 43% | −7.9% | **40%** |
| RV20 | < 50 | 2,274 | +0.7% | +1.8% | 60% | −4.2% | 8% |
| RV20 | 50–90 | 1,376 | +0.8% | +3.4% | 62% | −4.3% | 12% |
| RV20 | > 90 | 393 | +0.4% | −1.1% | 43% | −7.4% | 32% |

- The NW t of the >90 dummy on the 3-month return is −1.1 (GVZ) and −1.6 (RV20); on the effective sample (n/63) it is −0.8 and −1.0.
- "3m max DD" is the worst close in the next 63 sessions relative to the entry close, so it can be positive.
- The 40% figure rests on few episodes. The 355 GVZ > 90 days fall in seven clusters, and one cluster (2025-10 to 2026-08, 182 days) supplies half of them. Three clusters (2011, 2013, 2025–26) had a −10% drawdown on about half their days; four (2016, 2020, 2022, spring 2025) had almost none. Excluding 2026 the share is 22%, against 7% for the < 50 bucket and 12% for all days.
- **The volatility state predicts drawdown size, as volatility clustering implies. It does not predict direction.** That supports using it as a scaler or label, not as a timing signal.

### T5 Positioning

| Signal | Horizon | n | IC | NW t | IC early | IC late | Fwd, bottom decile (n) | Fwd, top decile (n) | Fwd, all |
|---|---|---:|---:|---:|---:|---:|---|---|---:|
| P1 MM net/OI level (2010+, weekly) | 13w / 26w / 52w | 818 / 804 / 777 | +0.02 / −0.01 / −0.05 | −0.1 / −0.1 / +0.1 | 2010–17: −0.07 / −0.13 / −0.15 | 2018–26: +0.15 / +0.22 / +0.27 | +2.0 / +3.6 / +4.9% (164) | +2.4 / +6.8 / **+21.9%** (57) | +2.0 / +4.1 / +8.7% |
| P2 MM 13w change | 13w / 26w / 52w | ~800 | −0.04 / −0.04 / +0.01 | ≈0 | −0.11 / −0.14 / −0.17 | +0.02 / +0.03 / +0.18 | +0.6 / +2.5 / +4.1% | +1.5 / +1.9 / +4.0% | +1.9 / +3.8 / +8.5% |
| P3 legacy non-comm net/OI (1993+, monthly, WB TWAP) | 3m / 6m / 12m | ~400 | **+0.17 / +0.23 / +0.30** | 2.2 / 2.5 / 2.8 (t n/h 2.0 / 1.9 / 1.8) | 1993–2009: +0.25 / +0.38 / +0.52 | 2010+: +0.13 / +0.13 / +0.17 | −0.3 / −0.4 / **−2.6%** (34) | +3.8 / +7.1 / +15.3% (~140) | +2.2 / +4.4 / +9.2% |
| P4 legacy 3m change | 3m / 6m / 12m | ~400 | −0.01 / −0.04 / −0.03 | ≈0 | | | | | |

Mean forward 52-week return by P1 quintile:

| Quintile | 1 (low) | 2 | 3 | 4 | 5 (high) |
|---|---:|---:|---:|---:|---:|
| Full-sample quintiles (survey's method) | +12.2% | +3.0% | +3.0% | +11.8% | +19.3% |
| Expanding (causal) quintiles | +5.7% | +2.2% | +6.8% | +15.2% | +24.0% |

- **Confirmed: COMEX positioning is not contrarian.** The survey's full-sample quintiles replicate (Q1 +12.2%, Q5 +19.3%).
- Its "only the very-short extreme is bullish" reading does not survive causal percentiles: the expanding bottom quintile is *below* average, and in the legacy data from 1993 the bottom decile was followed by losses.
- The 2010+ level IC changes sign between halves (−0.15 → +0.27 at 52 weeks).
- The legacy level IC is positive (+0.30 at 12 months; NW t 2.8, but 1.8 on the effective sample of about 33 years), which looks like trend in disguise: speculative length rises with the price trend. It was not tested net of TSMOM.
- Position *changes* carry nothing.

### T6 Conditioning on imported states

States use the rates/FX module's proposed definitions, rebuilt here because that module does not exist yet:
- **dollar:** sign of the 6-month change in the broad dollar;
- **real yield:** sign of the 6-month change in DFII10;
- **Fed cycle:** 12-month change in fed funds, beyond ±25bp;
- **Fed path:** 2Y − fed funds, beyond ±25bp.

| State | Level | Months | Next-month gold (TWAP) | NW t (level vs rest) | Gold over the same 6 months |
|---|---|---:|---:|---:|---:|
| Dollar | down | 180 | +0.44% | −1.05 | +9.3% |
| Dollar | up | 218 | +0.86% | +1.05 | +0.5% |
| Real yield (2003+) | down | 141 | +0.84% | −0.46 | +10.6% |
| Real yield | up | 137 | +1.07% | +0.46 | +1.9% |
| Fed cycle | easing | 129 | +1.19% | +1.69 | +8.3% |
| Fed cycle | neutral | 129 | +0.18% | −1.78 | +1.7% |
| Fed cycle | tightening | 140 | +0.63% | −0.15 | +3.5% |
| Fed path | easing priced | 74 | **+1.69%** | **+2.49** | +9.6% |
| Fed path | neutral | 106 | +0.12% | −1.69 | +5.8% |
| Fed path | tightening priced | 218 | +0.58% | −0.44 | +2.1% |

- **The dollar and real-yield channels are strong contemporaneously** (+9.3% vs +0.5% over the same six months). **They are useless one month ahead.** The dollar split is also fragile: dating the dollar when H.10 publishes it (7 days later) flips the state in 23 of about 400 months and moves the up/down gap from +0.03 to +0.42 points a month (t +0.07 → +1.05), still noise.
- "Easing priced" (2Y more than 25bp below fed funds) is the best conditioning result: +1.7% per month, t = 2.5. But its 74 months come from eight runs, and two gold bull runs dominate them: 2006-08 to 2008-04 (21 months) and 2023-03 to 2024-12 (22 months). The t of 2.5 is also at the noise ceiling for 41 trials.

**BIS WP 1380 check (S5).** The regression is the same-month gold return on standardised Δln GPR-threats, split by the Fed cycle known at t−1, 1993–2026.

| Horizon | Fed cycle | Months | β (% per s.d.) | NW t |
|---|---|---:|---:|---:|
| Same month | easing | 136 | +0.49 | 1.96 |
| Same month | neutral | 129 | +0.36 | 1.40 |
| Same month | tightening | 140 | +0.00 | 0.02 |
| Next 3 months (avg t → t+3) | easing | 134 | −0.83 | −1.93 (t n/h −0.72) |
| Next 3 months | tightening | 140 | +0.37 | 0.79 (t n/h 0.35) |

The interaction test pools easing and tightening months (276 months):

| Spec | β easing (t) | β tightening − easing (t) |
|---|---|---|
| No controls | +0.49 (2.1) | −0.48 (−1.3) |
| Same-month Δdollar and Δ10Y as controls (added after the first run) | +0.31 (1.4) | −0.11 (−0.3) |

- The sign pattern matches the BIS claim: there is a response in easing and none in tightening. But the easing–tightening difference is not significant, and it shrinks from −0.48 to −0.11 once the dollar and yields are controlled for.
- In easing, the point estimate *reverses* over the next three months, but on the effective sample that is t −0.7, i.e. nothing.
- **The conditional-geopolitics claim is consistent with the data but not distinguishable from noise here.**

**Equity stress months (S6).** These are months with a market excess return of −5% or worse, 42 since 1993. Gold is measured around the stress month (avg t+1 / avg t−1).

| Fed cycle | Stress months | Gold | Share up | Gold in other months |
|---|---:|---:|---:|---:|
| Easing | 19 | +3.8% | 74% | +2.3% |
| Neutral | 12 | +1.5% | 33% | +0.3% |
| Tightening | 11 | +0.5% | 45% | +1.3% |

The safe-haven bid looks conditional on easing, but the samples are very small.

### T7 Ratios

| Specification | n | IC | NW t | t (n/h) | IC first half / second half |
|---|---:|---:|---:|---:|---|
| G1 gold/silver ratio pct → gold fwd 3m (WB, 1995+) | 378 | +0.21 | 1.94 | 2.35 | +0.21 / +0.35 |
| G2 gold/silver ratio pct → US equity fwd 3m | 378 | +0.05 | 0.65 | 0.60 | +0.05 / −0.00 |
| G3 Δ3m ln(gold/copper) → next 3m Δ10Y (skip 1 month) | 403 | +0.00 | 0.39 | 0.05 | +0.00 / −0.01 |
| (context) same, contemporaneous Δ10Y (1993-04+) | 403 | −0.44 | −7.9 | −5.7 | |
| G4 Δ3m ln(GDX/GLD) → GLD fwd 3m (2010+) | 196 | +0.05 | 0.83 | 0.38 | +0.03 / +0.00 |

- **Gold/copper is a coincident yield proxy with no lead.** GDX/GLD and the gold/silver ratio carry nothing for equities.
- G1 is the only borderline item (t 1.9–2.4 depending on the overlap correction; World Bank average-price returns are themselves autocorrelated, so neither is exact), and its sign is the opposite of the folklore: a *high* ratio (cheap silver) was followed by better gold returns. The ratio is near-unit-root persistent, and this is probably a trend artefact. **Folklore, as expected.**

### T8 China demand tags

- **Reachable (free):** the SGE benchmark (daily from 2016-04), PBoC gold reserves (monthly), and SSE gold-ETF shares outstanding (month ends from 2016).
- **Shanghai premium**, computed as the monthly average SGE PM fix in USD over the World Bank London average:
  - 122 months from 2016-05; mean +0.55% (+$9.7/oz).
  - IC with gold's forward 3-month return is +0.12 (NW t 1.5; 0.7 on the effective sample).
  - In "high" months (above the expanding 90th percentile; n = 18) the forward 3-month return averaged +6.9%, against +4.5% in "low" months (n = 15) and +3.2% overall.
  - **This is noise-level.** The premium was very high in 2023-09 to 2024-04 (+2 to +4%) while gold rallied, and it was flat to negative through 2025–26.
- **PBoC:** 24 straight months of purchases to 2026-10, +25.8 t in October, holdings 2,435 t. Buying *accelerated* through the 2026 drawdown (+5 t/month in March to +26 t in October).
- **518880 shares:** 11.36bn at end-November, −2.6% over 3 months. Outflows were −12% (3 months to June 2026) and −7% (to July); November 2025 to January 2026 saw inflows of +23 to +33%.
- **Not reachable or not used:**
  - SGE withdrawals and SHFE top-20 net longs: they appear in WGC China updates under a licence; SHFE via AKShare was not tried.
  - GLD and global ETF tonnage: no permitted source.
  - WGC central-bank demand: licence restrictions, and it is heavily revised.
  - Daily Shanghai premium: a reliable daily figure would need a London daily fix, which is not freely available, so the premium is monthly only.
  - The local A-share data has no ETFs (518880 is not available locally).

## 5. The 2024–2026 case study (month-end values; November 2026 to the 27th)

- **Trend** = TSMOM12 / SMA10 on completed month-ends / daily 200-day rule.
- **GVZ** = level (expanding percentile, state).
- **Froth max** = highest daily count in the month, with the components that fired on any day of the month.
- **COT** = managed-money net/OI (expanding percentile).
- **GPR-T z** = standardised monthly change in GPR-threats.
- **SH prem** = Shanghai premium.
- **PBoC Δt** = monthly change in tonnes.

| Month | GLD | m/m % | FV gap z26 / R² | Trend 12m/10m/200d | Ext. 200d % | GVZ (pct, state) | RV20 % | Froth max (fired) | COT net/OI % (pct) | USD 6m % | TIPS 6m pp | Fed cycle/path | GPR-T z | SH prem % | PBoC Δt | 518880 3m % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2024-01 | 188.4 | -1.4 | +0.9/0.35 | 1/1/1 | +3 | 13 (20, calm) | 10 | 0 | 13 (27) | +2.3 | +0.22 | tightening/easing | +0.1 | +2.5 | +10 | +9 |
| 2024-02 | 189.3 | +0.5 | +0.9/0.35 | 1/1/1 | +4 | 11 (5, calm) | 9 | 0 | 12 (25) | +0.7 | +0.08 | tightening/easing | -0.0 | +2.7 | +12 | +14 |
| 2024-03 | 205.7 | +8.7 | +2.0/0.35 | 1/1/1 | +12 | 14 (23, calm) | 12 | 1 C2 | 27 (62) | -0.3 | -0.32 | tightening/easing | -0.6 | +1.8 | +5 | +5 |
| 2024-04 | 211.9 | +3.0 | +1.7/0.31 | 1/1/1 | +13 | 17 (53, elev.) | 19 | 2 C1+C2 | 28 (64) | -0.7 | -0.22 | tightening/easing | +1.4 | +2.1 | +2 | +21 |
| 2024-05 | 215.3 | +1.6 | +1.7/0.29 | 1/1/1 | +12 | 16 (40, calm) | 17 | 1 C1 | 31 (73) | +0.8 | +0.13 | tightening/easing | -1.0 | +1.5 | +0 | +28 |
| 2024-06 | 215.0 | -0.1 | +2.3/0.27 | 1/1/1 | +10 | 15 (32, calm) | 19 | 1 C1 | 35 (85) | +4.2 | +0.35 | tightening/easing | -0.2 | +1.3 | +0 | +36 |
| 2024-07 | 226.6 | +5.4 | +2.4/0.28 | 1/1/1 | +13 | 16 (47, calm) | 17 | 1 C1 | 28 (66) | +2.5 | +0.10 | neutral/easing | -1.1 | +0.3 | +0 | +27 |
| 2024-08 | 231.3 | +2.1 | +2.3/0.27 | 1/1/1 | +12 | 17 (56, elev.) | 15 | 1 C1+C2+C5 | 38 (94) | +0.3 | -0.23 | neutral/easing | +1.1 | -0.1 | +0 | +8 |
| 2024-09 | 243.1 | +5.1 | +2.1/0.28 | 1/1/1 | +15 | 19 (69, elev.) | 13 | 2 C1+C5 | 39 (94) | +0.2 | -0.28 | neutral/easing | +0.3 | -0.6 | +0 | -5 |
| 2024-10 | 253.5 | +4.3 | +1.9/0.26 | 1/1/1 | +16 | 19 (69, elev.) | 12 | 2 C1+C5 | 36 (87) | +1.5 | -0.27 | easing/easing | -0.2 | +0.1 | +0 | +3 |
| 2024-11 | 245.6 | -3.1 | +1.9/0.24 | 1/1/1 | +10 | 17 (49, calm) | 22 | 1 C1+C5 | 38 (93) | +4.8 | -0.20 | easing/easing | +0.3 | -0.5 | +5 | +8 |
| 2024-12 | 242.1 | -1.4 | +1.8/0.23 | 1/1/1 | +6 | 15 (31, calm) | 14 | 1 C5 | 36 (88) | +3.4 | +0.21 | easing/easing | -0.3 | -0.3 | +10 | +18 |
| 2025-01 | 258.6 | +6.8 | +2.2/0.23 | 1/1/1 | +11 | 16 (44, calm) | 12 | 1 C5 | 36 (88) | +3.2 | +0.24 | easing/neutral | -0.4 | -0.4 | +5 | +1 |
| 2025-02 | 263.3 | +1.8 | +2.1/0.23 | 1/1/1 | +11 | 16 (48, calm) | 14 | 2 C1+C5 | 35 (83) | +4.7 | +0.21 | easing/neutral | +0.7 | +0.4 | +5 | +15 |
| 2025-03 | 288.1 | +9.4 | +2.4/0.25 | 1/1/1 | +18 | 16 (48, calm) | 12 | 1 C1 | 34 (80) | +3.9 | +0.30 | easing/easing | +1.4 | +0.3 | +3 | +22 |
| 2025-04 | 303.8 | +5.4 | +1.9/0.25 | 1/1/1 | +20 | 22 (88, elev.) | 30 | 2 C1+C2 | 26 (57) | -1.2 | +0.01 | easing/easing | -0.8 | +1.7 | +2 | +66 |
| 2025-05 | 303.6 | -0.1 | +1.9/0.24 | 1/1/1 | +16 | 20 (76, elev.) | 27 | 2 C1+C2 | 25 (55) | -4.8 | +0.12 | easing/easing | +1.0 | +0.3 | +2 | +51 |
| 2025-06 | 304.8 | +0.4 | +1.4/0.23 | 1/1/1 | +13 | 16 (48, calm) | 18 | 1 C1 | 29 (64) | -5.6 | -0.24 | easing/easing | +1.3 | +0.3 | +2 | +38 |
| 2025-07 | 303.0 | -0.6 | +1.1/0.22 | 1/1/1 | +10 | 16 (48, calm) | 13 | 1 C1 | 33 (76) | -6.2 | -0.18 | easing/easing | -2.5 | +0.3 | +2 | -0 |
| 2025-08 | 318.1 | +5.0 | +1.3/0.20 | 1/1/1 | +13 | 16 (46, calm) | 10 | 0 | 32 (74) | -5.4 | -0.11 | easing/easing | +0.2 | +0.1 | +2 | -7 |
| 2025-09 | 355.5 | +11.8 | +1.5/0.18 | 1/1/1 | +22 | 19 (73, elev.) | 12 | 2 C1+C2 | 30 (69) | -5.2 | -0.10 | easing/easing | -0.5 | -0.8 | +1 | +0 |
| 2025-10 | 368.1 | +3.6 | +2.0/0.17 | 1/1/1 | +20 | 25 (94, stress) | 36 | 2 C1+C2 | 23 (49) | -1.7 | -0.14 | easing/easing | +0.6 | +1.0 | +1 | +16 |
| 2025-11 | 387.9 | +5.4 | +2.4/0.16 | 1/1/1 | +22 | 22 (87, elev.) | 18 | 2 C1+C2 | 25 (54) | +0.4 | -0.34 | easing/easing | -1.4 | -0.0 | +1 | +33 |
| 2025-12 | 396.3 | +2.2 | +3.3/0.16 | 1/1/1 | +19 | 25 (94, stress) | 20 | 2 C1+C2 | 28 (60) | -1.4 | -0.10 | easing/neutral | +0.8 | -0.2 | +1 | +23 |
| 2026-01 | 444.9 | +12.3 | +3.2/0.13 | 1/1/1 | +28 | 46 (100, stress) | 47 | 3 C1+C2+C3 | 24 (52) | -0.6 | -0.07 | easing/neutral | +1.6 | +0.5 | +1 | +24 |
| 2026-02 | 483.8 | +8.7 | +3.7/0.12 | 1/1/1 | +34 | 33 (99, stress) | 57 | 2 C1+C2 | 23 (49) | -1.9 | -0.07 | easing/neutral | -1.3 | -0.1 | +1 | +14 |
| 2026-03 | 430.3 | -11.1 | +1.6/0.13 | 1/1/1 | +14 | 43 (100, stress) | 36 | 2 C1+C2 | 23 (48) | +0.4 | +0.24 | easing/neutral | +2.8 | +0.9 | +5 | +16 |
| 2026-04 | 423.7 | -1.5 | +1.0/0.13 | 1/1/1 | +8 | 28 (96, stress) | 21 | 1 C2 | 25 (55) | -1.8 | +0.14 | easing/neutral | -0.6 | +0.2 | +8 | +2 |
| 2026-05 | 417.1 | -1.5 | +0.5/0.14 | 1/1/1 | +4 | 25 (92, stress) | 20 | 1 C2 | 28 (61) | -2.1 | +0.29 | easing/tightening | -0.6 | +0.2 | +10 | -1 |
| 2026-06 | 368.4 | -11.7 | -0.8/0.14 | 1/0/0 | -10 | 28 (95, stress) | 30 | 1 C2 | 33 (77) | +1.4 | +0.26 | easing/tightening | -0.4 | +0.1 | +15 | -12 |
| 2026-07 | 371.5 | +0.9 | -1.3/0.14 | 1/0/0 | -10 | 24 (91, stress) | 22 | 1 C2 | 31 (72) | +1.5 | +0.52 | easing/tightening | -0.4 | +0.2 | +20 | -7 |
| 2026-08 | 408.4 | +9.9 | -1.2/0.15 | 1/0/0 | -2 | 25 (92, stress) | 28 | 1 C2 | 34 (80) | +0.3 | +0.68 | easing/tightening | -1.3 | -0.1 | +20 | +4 |
| 2026-09 | 380.8 | -6.8 | -0.3/0.14 | 1/0/0 | -9 | 24 (90, elev.) | 23 | 1 C2 | 31 (71) | -0.0 | +0.87 | easing/tightening | +1.1 | +0.4 | +23 | +16 |
| 2026-10 | 355.8 | -6.6 | -1.0/0.16 | 0/0/0 | -14 | 23 (85, elev.) | 21 | 0 | 27 (57) | +2.2 | +0.67 | neutral/tightening | -0.4 | +0.1 | +26 | +10 |
| 2026-11 (to 27th) | 334.4 | -6.0 | -1.1/0.15 | (prov.) 200d 0 | -17 | 36 (99, stress) | 35 | 1 C2 | 27 (59) | +4.0 | +0.73 | neutral/tightening | -0.9 |  |  | -3 |

What the table shows, phase by phase.

**Run-up (2024 to Jan 2026)**
- Trend was on throughout.
- The fair-value gap read **"rich" for 24 straight months** (2024-03 to 2026-02: between +1.1σ and +3.7σ, and above +1.5σ in 21 of them) while GLD rose another 135%. A mean-reversion use of the gap would have been very costly.
- Rolling R² slid from 0.35 to 0.12, so the module would have flagged a "non-macro regime" from mid-2025.
- COMEX length was high (83rd–94th percentile) from mid-2024 to early 2025, but **not** at the top (about the 50th percentile).
- The froth count sat at 1–2 for most of the period, mainly from extension, and reached 3 only in late January 2026.
- The Shanghai premium was high in early 2024 and near zero in 2025.

**Peak (Jan–Feb 2026)**
- Extension +28% to +34% at month ends (+43% intraday on 28 Jan); GVZ at the 100th percentile; RV20 47–57%.
- Froth hit 3 on 26 Jan.
- The imported states were still benign: the dollar was falling, and both the Fed cycle and Fed path labels showed easing or neutral.

**Drawdown (Mar–Nov 2026)**
- The real-yield label turned "up" in March and the Fed path turned "tightening" in May (2Y − fed funds above +25bp). The Fed-cycle label, which uses the 12-month change, still read "easing" until September; the 2Y-based path label is the better real-time read.
- The daily 200-day rule and SMA10 exited at the end of June (GLD 368, −26% from the peak); TSMOM12 exited at the end of October (GLD 356). Trend avoided the second leg but not the first.
- From June the gap turned "cheap" (−0.8 to −1.4σ), yet gold kept falling. This matches the momentum reading in T1, not reversion.
- GVZ stayed above the 90th percentile in 9 of 11 months.
- PBoC buying accelerated while the price fell.

## 6. What has support, and what does not

| Claim / component | Verdict | Evidence |
|---|---|---|
| Gold's short-run link to real yields and the dollar is a usable *explanatory* layer | **Partly.** The dollar beta is stable (−0.9 to −2.0); the real-yield beta collapsed after 2021 (−0.125 → −0.007 per pp); rolling R² fell from 0.56 to 0.15 | T1 |
| The fair-value gap mean-reverts | **No.** The sign is the opposite (momentum-like) at every horizon; the 12m IC of +0.24 to +0.39 has NW t ≈ 2 but effective-sample t 0.8–1.6, so the momentum reading is not established either | T1 |
| The 2026 drawdown was explained by the rates/dollar repricing | **Only in direction.** With rolling betas they explain about 7pp of the −17.5% (log) YTD and 9pp of the −36.9% fall from the peak weekly close; the rest (60% and 75%) is the residual unwinding | T1 attribution |
| Trend improves Sharpe | **Not distinguishable from zero.** Long series +0.01 to +0.15, GLD −0.08 to +0.03; every bootstrap interval contains 0 | T2 |
| Trend cuts drawdowns | **Yes, consistently** (−39% → −20/−30% from 1993; −43% → −27/−38% on GLD), at the cost of late exits in V-shaped or fast declines | T2, case study |
| Survey: GLD 12m momentum Sharpe 0.45 vs 0.41 | **Artefact.** It used total returns without subtracting cash. On excess returns: 0.35 vs 0.38. The drawdown figures (−29% vs −43%) are correct | T2 replication |
| Vol scaling helps | Best point estimate on the long series (0.61 vs 0.46, max DD −20%); not significant | T2 |
| Froth count ≥ 2 warns of tops | **No.** 15 of 16 episodes were false positives (12 of 13 with all four components scored), including Oct 2025 | T3 |
| Froth count ≥ 3 warns of tops | **Anecdote.** 2 of 2 (Aug 2011, Jan 2026); n = 2; thresholds chosen after seeing 2026 | T3 |
| Individual froth components predict returns | **No** (all \|t\| ≤ 1) | T3 |
| High-vol state → larger drawdowns | **Yes, as a risk statement, on few episodes:** 40% vs 7% chance of a 3m drawdown worse than −10%, but half the high-vol days are one 2025–26 cluster; 22% excluding 2026. No directional signal (t −1.1 NW, −0.8 effective) | T4 |
| COMEX positioning is not contrarian | **Confirmed.** The bottom-extreme bullish reading fails with causal percentiles; legacy length is momentum-like (NW t 2.8, effective-sample t 1.8), probably trend in disguise | T5 |
| Dollar / real-yield states predict next-month gold | **No** (\|t\| ≤ 1.05; the dollar split even changes size with a one-week publication lag); they are contemporaneous drivers | T6 |
| Fed easing (priced) → better gold returns | **Suggestive** (+1.7%/month, t 2.5, two episodes dominate) | T6 |
| GPR helps gold only in easing (BIS WP 1380) | **Same sign, not significant** (difference t −1.3, −0.3 with controls); the 3-month reversal is not significant either | T6 |
| Gold safe-haven in equity stress depends on easing | **Suggestive, tiny samples** (+3.8% in 19 easing stress months vs +0.5% in 11 tightening ones) | T6 |
| Gold/silver, gold/copper, GDX/GLD as signals | **No** (G1 borderline with the opposite sign and likely a trend artefact) | T7 |
| Shanghai premium predicts gold | **No** (NW t 1.5, effective-sample t 0.7) | T8 |

## 7. Proposed module spec

**Inputs**
- Gold price: GLD daily (spot when a licensed feed exists), plus the World Bank monthly average for long history.
- **Imported from the rates/FX module, not rebuilt:** DFII10 level and 6m change; the broad-dollar 6m change; the Fed-path label (2Y − EFFR).
- Gold-specific: GVZCLS, CFTC disaggregated COT 088691, GPR-threats (monthly), and the China tags (SGE benchmark with USDCNY, PBoC reserves, SSE gold-ETF shares).
- No WGC data (licence); no ETF tonnage until a permitted source exists.

**Outputs and state labels** (weekly, Friday close, data available by Friday)

| Output | Suggested id | Construction | Labels | Use |
|---|---|---|---|---|
| Trend state | `gold_trend@1` | TSMOM12 and SMA10 on completed month-ends (or World Bank TWAP for history) | up (both on) / mixed / down | **The only output that may become a position input**, and only after the preregistered test in section 8 (H1/H2). Optional vol scaling via `gold_vol_state@1` (R6) |
| Volatility state | `gold_vol_state@1` | GVZ expanding percentile (RV20 before 2008) | calm < 50 / elevated 50–90 / stress > 90 | Risk label; scaler candidate inside H2 only |
| Macro fit and gap | `gold_macro_fit@1` | Rolling 156w OLS of Δln GLD on ΔDFII10 and Δln broad dollar; OOS residual; 13w/26w gap z; R²; betas | rich > +1.5σ / cheap < −1.5σ; "macro regime" R² ≥ 0.3, "non-macro regime" R² < 0.2 | Brief and attribution only. **Explicitly not a mean-reversion signal** |
| Attribution | `gold_attrib@1` | Weekly and YTD split into real-yield, dollar and residual (OOS betas) | table | Brief |
| Froth alert | `gold_froth@1` | Count of C1 (extension > expanding 95th pct), C2 (GVZ > 90th pct or 5-day jump > 95th pct), C3 (GLD/SLV < 5th pct), C5 (COT net/OI > 90th pct) | 0–4; **alert only at ≥ 3** | Brief alert with its record stated (2/2 at ≥3, 1/16 at ≥2). No positions |
| Positioning | `gold_cot@1` | MM net/OI and its expanding percentile | low / mid / high | Label; never contrarian |
| Conditioning | `gold_conditions@1` | Imported dollar, real-yield and Fed-path labels; "geopolitics supportive" = Fed path easing | tags | Brief; feeds the forecast ledger |
| China demand | `gold_china@1` | Monthly Shanghai premium (% and $/oz) with C6 band; PBoC Δt and streak; 518880 3m share change | premium high/normal/low; official bid on/off; China ETF in/out | Narrative tags |

**Alerts** (event flags for the brief)
- Froth count reaches 3.
- GVZ crosses its 90th percentile.
- A trend-state change on a completed month.
- Rolling R² crosses 0.2.
- Gap beyond ±2σ, reported as a regime fact, not a trade.
- Shanghai premium outside its 10–90 band.
- PBoC streak broken.
- Fed-path label flips.

## 8. Hypotheses worth preregistering, with their holdouts

| # | Hypothesis | Holdout | Notes |
|---|---|---|---|
| H1 | `gold_trend@1` (TSMOM12 and SMA10 average, long/cash) gives a lower max drawdown than buy-and-hold and a Sharpe difference ≥ 0 | **1975-01 to 1992-12**, World Bank monthly average, TWAP execution, 3-month bill as cash. Used once | 1975–80 is a bubble and 1980–92 a bear market, so it is a real test. Two-sided reporting |
| H2 | R6 vol-scaled TSMOM12 beats buy-and-hold on Sharpe | Same 1975–1992 holdout (trailing 12m realised vol on monthly averages) | Counts as a separate trial within the trend family |
| H3 | Froth ≥ 3 is followed by a 3m max drawdown ≤ −10% more often than the base rate (about 12% of all days; 40% of days with GVZ above its 90th percentile) | **Forward only, from 2027-01** (2010–26 has been seen; no daily gold before 2010 locally). A monthly analogue for 1986–1992 (extension vs 10m average, realised vol, World Bank GSR, legacy COT) is possible but short | Low power; log every alert to `ledger/forecasts/` with a timestamp |
| H4 | "Easing priced" (2Y − fed funds < −25bp) → higher next-month gold returns | **1976-06 to 1992-12** (DGS2 starts 1976), World Bank TWAP | One-sided; few episodes |
| H5 | The same-month gold response to GPR-threats shocks is larger in easing than in tightening | **1985-01 to 1992-12** (monthly GPR starts 1985), plus forward | Short holdout; the forward record matters more |
| H6 | Legacy non-commercial net/OI level carries information *beyond* TSMOM12 | **1986-01 to 1992-12**, legacy COT | Should be tested as an incremental regression on top of the trend state |

## 9. Known limitations and unreachable data

**Data gaps**
- **No daily gold before 2010.** GLD clean data start in 2010-01. Stooq and LBMA refused automated access, Bundesbank no longer serves the London fix, and FRED/ALFRED dropped it. The daily froth and volatility tests therefore cover 2010/11–2026 only (two big tops), and 2008 is not covered.
- **Monthly averages:**
  - World Bank gold is a monthly average. TWAP execution removes look-ahead, but averaged returns understate volatility (by about √(2/3) for a random walk), which inflates Sharpe levels for both rules and buy-and-hold. Differences are more reliable than levels.
  - The World Bank gold definition changed in June 2025 (from the London PM fix average to a spot average).
- **GLD is not spot.** It carries a 0.40%/yr fee drag, and GLD/SLV is not exactly the spot gold/silver ratio (a small, steady fee-differential drift).
- **ETF holdings are missing** (froth C4). The only free daily history found goes through an unofficial jin10 API in AKShare (`macro_cons_gold`), so it is not used. It could become C4 if that source is approved, or once a SPDR holdings archive is reachable.
- **China:**
  - The premium is monthly only, because there is no free daily London fix. It is computed against a monthly average that changed definition in June 2025.
  - 518880 is in shares, not grams. SZSE gold ETFs are not included.
  - SGE withdrawals and SHFE top-20 net longs were not obtained.

**Method**
- **Imported states are rebuilt here** with the rates/FX module's proposed definitions, because that module is not built yet. Its 12-month Fed-cycle label lags turning points: in 2026 it read "easing" until September.
- **Expanding percentiles** need a minimum history (126 days / 52 weeks / 24 months). Early thresholds, notably the 2011 extension threshold, are noisy.
- **Multiple testing:** 41 evaluations at 1–4 horizons, overlapping forward windows and small effective samples. Every "t ≈ 2" here should be read as noise until a holdout confirms it. Newey–West t-statistics with about h lags are oversized on overlapping samples of this length, so the tables also give t on the effective sample n/h; where the two differ, the n/h figure is the honest one (except for average-price returns, whose own autocorrelation n/h ignores).
- **Revisions:** GPR is a text-based index that can be re-estimated (current vintage used). FRED market series are not revised.
- **Not covered:** GRAM-style oil, inflation and risk terms; the valuation stretch (real gold vs CPI, GLTER); central-bank demand vintages.

## Audit corrections (2026-12-02)

An independent audit re-ran the script, checked every shift and window, ran a truncation test (all inputs cut at 2016-06, 2020-08, 2024-04 and 2026-01; no signal value on or before the cut changed) and simulated the t-statistics. Changes:

1. **Overlapping-horizon t-statistics.** The Newey–West t with about h lags rejected a true null 9–19% of the time at a nominal 5% in simulation (n and h as here, persistent signal). The script now adds `t_n/h` next to every NW t on overlapping horizons. Headline t's that moved: fair-value gap 12m 1.92 / 2.09 / 2.73 → 0.80 / 1.38 / 1.56; legacy COT 3/6/12m 2.2 / 2.5 / 2.8 → 2.0 / 1.9 / 1.8; GVZ and RV20 > 90 dummies −1.1 / −1.6 → −0.8 / −1.0; Shanghai premium 1.46 → 0.73; GPR next-3-month easing NW −1.96 (−1.93 after item 3) → −0.72. G1 gold/silver goes the other way (1.94 → 2.35). No verdict changes, but nothing in the note now has t ≈ 2.8.
2. **2026 attribution mislabelled.** The "2026 YTD" row grouped weeks by their ending Friday, so it started at the 26 Dec 2025 close and included a −4.5% week that is mostly 2025: −22.0% vs a calendar YTD of −17.0%. Added rows from the 2 Jan close (−17.5%: real yields −1.7, dollar −5.4, residual −10.3) and from the peak weekly close of 27 Feb (−36.9%: −2.0, −7.3, −27.6). "About two thirds residual" becomes 60% of the YTD move and 75% of the peak-to-date fall.
3. **Imported states were not lagged to publication.** The T6 / case-study states used unlagged month-end FRED values, against this note's own point-in-time rule. The broad dollar (H.10, weekly) is now re-dated +7 days and DFII10, DFF and DGS2 +1 business day, as in the rates/FX module. The dollar state flips in 23 months: the next-month dollar split moves from +0.65% / +0.68% (t ±0.07) to +0.44% / +0.86% (t ±1.05); real yield t ±0.62 → ±0.46; Fed path easing 73 → 74 months, +1.70% → +1.69%, t 2.50 → 2.49; GPR easing–tightening difference t −1.59 → −1.33 (−0.63 → −0.32 with controls). The case-study USD / TIPS / Fed columns were refreshed.
4. **Holdout:** the contemporaneous gold/copper row (G3') started in 1993-01, so its first three 3-month windows reached into 1992. It now starts in 1993-04 (IC −0.439 → −0.444).
5. **Wording:** the trend Sharpe-gain ranges were +0.08 to +0.15 (long series) and −0.06 to +0.03 (GLD); the output gives +0.01 to +0.15 and −0.08 to +0.03. The froth ≥ 2 record now also gives 12 of 13 for fully scored episodes. The fed-path "easing" months come from eight runs, not seven. The T4 drawdown figure now says how few episodes it rests on.

Checked and found correct: World Bank average-price TWAP timing (no overlap with the signal; the skipped month also removes the averaging-induced autocorrelation), excess-return Sharpes throughout T2 (cash = TB3MS / BIL; drawdowns on total returns), the stationary bootstrap (paired, mean block 12, 90% interval as stated), TIPS units (log return per 1pp), the DTWEXM→DTWEXBGS splice, CFTC field definitions (managed money and legacy non-commercial over total open interest; Tuesday positions used from Friday), the SGE column order (晚盘价 = PM) and the CNY/g → USD/oz conversion, PBoC 10k oz → tonnes, COT/GVZ lags in the froth count, and the expanding percentiles (strictly earlier observations). The China helper is embedded in the script as `CHINA_HELPER` with its throwaway-venv instructions, and it matches the copy that produced the cached files.
