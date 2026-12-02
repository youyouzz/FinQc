# Module states as risk forecasters: empirical probe (2026-12-02)

Script: `notebooks/risk_forecast_probe.py`, run from the repo root as
`.venv/bin/python notebooks/risk_forecast_probe.py <cache_dir>` (about 35 s, single process,
DuckDB `memory_limit='1500MB'`). Companion notes: [equity_us_empirical.md](equity_us_empirical.md),
[equity_cn_hk_empirical.md](equity_cn_hk_empirical.md), [rates_fx_empirical.md](rates_fx_empirical.md),
[gold_empirical.md](gold_empirical.md).

**Short answer.** Mostly no. Once a forecast uses the asset's own trailing volatility, the module
states add almost nothing out of sample. The one clear exception is **VIX for next-month US equity
volatility**: QLIKE falls 7.7%, MSE of log vol falls 12.7% (R² 0.50 → 0.56), NW t 2.5, and the gain has the same
sign in all three subperiods (no subperiod t reaches 2 on its own). A placebo simulation shows the
NW test is not oversized here (section 1); the cruder n/q-overlap t is 1.5. The GVZ percentile for gold volatility is suggestive (−11% QLIKE, t 1.7)
on a short sample. **No state improves drawdown-event probabilities** over a one-input own-vol logistic.
In 7 cells a state makes the Brier score significantly *worse*, and in none does it make it
significantly better. The descriptive contrasts in the module notes (GVZ > 90th percentile → 40% vs 7%
drawdown odds; VIX ≥ 30 → 2–3× volatility) are mostly volatility clustering restated. The few
exceptions sit in the extreme tail, where samples are small (section 4.5).

## 1. Status and variant count

- **Exploratory, not preregistered.** No number here may go into `ledger/experiments/`. The design
  (section 3) was written into this file before any code ran, and no threshold, target or feature
  was changed afterwards. Post-run changes are listed at the end of section 3.
- **Variants: 228 candidate models.** That is 57 candidates (51 single states + 6 combinations) ×
  2 target types (volatility, drawdown event) × 2 horizons (1M, 3M). On top of these come 36 baseline
  models and one overlay specification run with two forecast inputs per asset. Target (c),
  "return below its expanding 10th percentile", was not run.
- **Multiple testing.** 114 volatility and 114 event comparisons. At |t| ≥ 2, about 6 of each would
  pass by luck alone if the test were symmetric. *Audit simulation:* with a pure-noise AR(1) state
  (persistence of weekly log VIX) added to the real baselines on the real data, the NW t reaches
  ≥ +2 ("improves") in 0–0.7% of draws, but ≤ −2 ("worse") in 3–10%, because a useless regressor
  has a real estimation cost. So luck explains about 0–1 positive and 5–10 negative cells per 114.
  The negative cells below are what noise states produce; the two positive vol cells (VIX and the
  VIX-containing combination) are not. Observed: **6 volatility cells (2 positive, 4 negative) and 7 event cells (0
  positive, 7 negative)**. Overall, the grid looks like noise around a slightly negative mean. The
  US-equity VIX result is the only one that also passes the pre-written subperiod rule.
- **Holdout respected.** No fit or statistic uses data before 1993-01. Look-back inputs (200-day SMA,
  63-day vol and changes) read 1990–1992 levels only for rows dated 1993 or later.
  Expanding percentiles of the HSI dividend yield start in 1993-01.
- No LLM is called anywhere in the forecasting logic.
- Cumulative trial count for this research line (for any later DSR): about 120 (`global-macro` +
  US equity), plus 33 (rates/FX), about 41 (gold), the CN/HK rules, and now 228.

## 2. Data and point-in-time handling

| Input | Source | Units / check | Usable at |
|---|---|---|---|
| US equity target | Ken French daily Mkt-RF + RF (CRSP value-weighted TR) to 2026-09-30, then local SPY adj_close | decimals; corr(French, SPY) daily 0.995 (2010–2026) | close t |
| 10Y Treasury target | constant-maturity 10Y par bond rebuilt daily from FRED DGS10 (`cm_bond_returns`, copied) | corr with IEF daily 0.965, IEF beta 0.87 | close t |
| HYG, GLD, EWH | local `data/market/us/clean/daily.parquet`, `adj_close`, `adj_imprecise` rows excluded | 2010-01-04 to 2026-11-27, no imprecise rows | close t |
| CSI 300 TR | local `data/macro/csindex/H00300`, latest vintage | 2005-01-04 to 2026-11-27 | close t (Asia) |
| VIX, VIX3M | FRED VIXCLS, VXVCLS (2007-12-) | index points | next business day |
| BAA−10Y | FRED BAA10Y | percent; 63-observation change | next business day |
| 10Y rates vol | FRED DGS10 | 21-obs std of daily change, bp | next business day |
| Funding alert F6 | FRED DCPF3M − DTB3 (1997-) | bp; 5-day mean > 50 | next business day |
| Broad dollar | FRED DTWEXM spliced into DTWEXBGS at 2006-01 | index; 63-obs log change | observation + 7 days (H.10) |
| Core CPI | FRED CPILFESL (current vintage) | y/y % (date-matched; October 2025 was never published, so the October 2026 y/y is missing and the September value carries); I1 = y/y > 3 | end of the month after the reference month |
| GVZ | FRED GVZCLS (2008-06-) | expanding percentile, min 252 obs | next business day |
| CSI 300 valuation | legulegu month-end TTM PE (`stock_index_pe_lg`, cached by the CN/HK probe), 2005-04- | expanding percentile, min 36 months | session after the month end |
| HK valuation | legulegu HSI monthly dividend yield (`stock_hk_gxl_lg`, cached), non-zero from 1997-12 | 100 − expanding percentile from 1993, min 36 | end of the following month |

- Each target lives on its own trading calendar. The decision date is the last session of each
  W-FRI week. The forward windows are t+1…t+h sessions. For Asia-listed CSI 300, US data dated t−1
  is usable on t, because the FRED value dated d is re-dated to d + 1 business day.
- Training rows enter a fit only after their forward window has closed (end session ≤ t). Everything
  is refit every week. There are no full-sample statistics in any feature or model.
- Copied (not imported) from the module probes under audit:
  - from `rates_fx_module_probe.py`: `fred`, `ff_daily`, `known`, `monthly_release`,
    `splice_dollar`, `par_price` / `cm_bond_returns`, the RV10 definition, the F6 alert, and the I1
    inflation rule;
  - from `gold_module_probe.py`: the GVZ one-session lag and the expanding-percentile idea;
  - from `equity_cn_hk_module_probe.py`: the legulegu CSI 300 PE and HSI dividend-yield loaders and
    their lags.
- **Bug found in copied code.** `dy.index + pd.offsets.MonthEnd(1)` (the CN/HK probe's HSI
  dividend-yield re-dating) maps leap-year rows dated Feb 28 onto Feb 29, which collides with the
  January row (Jan 31 + MonthEnd(1) = Feb 29). This produces duplicate dates in 2000, 2004, …, 2024.
  This script snaps to month end first. Whether the CN/HK probe is affected depends on how its
  `asof_on` treats duplicate dates. Worth a look by whoever audits that script.
- Sibling caches were copied read-only into the cache directory. No new downloads were needed.

## 3. Pre-written design (written 2026-12-02 before any forecast or statistic was computed)

**Question.** For each target, do module states improve out-of-sample forecasts of forward risk
(realised volatility, drawdown events) over a simple own-asset baseline?

**Targets** (each on its own trading calendar; decision date t = last session of each calendar week,
W-FRI; forward window = sessions t+1 … t+h, h = 21 (1M) and 63 (3M)):

| id | series | span loaded | 1M event | 3M event |
|---|---|---|---|---|
| US_EQ | Ken French daily Mkt-RF + RF (CRSP VW total return), spliced with local SPY adj_close after 2026-09-30 | 1990- (stats 1993-) | maxDD ≤ −5% | maxDD ≤ −10% |
| UST10 | constant-maturity 10Y par bond rebuilt daily from FRED DGS10 (function copied from rates_fx probe) | 1990- (stats 1993-) | maxDD ≤ −3% | maxDD ≤ −5% |
| HYG | local HYG adj_close | 2010- | maxDD ≤ −3% | maxDD ≤ −5% |
| GLD | local GLD adj_close | 2010- | maxDD ≤ −5% | maxDD ≤ −10% |
| CSI300 | local CSI 300 total return H00300 (latest csindex vintage) | 2005- | maxDD ≤ −8% | maxDD ≤ −15% |
| EWH | local EWH adj_close (HK proxy) | 2010- | maxDD ≤ −6% | maxDD ≤ −12% |

- Forward realised vol = sqrt(252/h · Σ r²) of daily log returns over t+1…t+h.
- Forward max drawdown = worst close over t+1…t+h relative to the running peak of the path that
  starts at the close of t (the close of t counts as the first peak).
- Target (c), "return below its expanding 10th percentile", is **not** run (kept out to limit the
  variant count).

**Own-asset inputs** (known at the close of t): RV_w, RV_m, RV_q = trailing 5-, 21-, 63-session
realised vol (annualised, log returns); trend-down = TR index below its 200-session SMA.

**Module states** (one at a time; all re-dated to the day they become usable, then taken as-of t):

| key | definition | usable | applied to |
|---|---|---|---|
| trend | own TR index < own 200-session SMA (0/1) | close t | all |
| vix | log VIXCLS | next session | all |
| vixts | log(VIXCLS / VXVCLS), VXV from 2007-12 | next session | all |
| baa | BAA10Y 63-observation change, pp | next session | all |
| rv10 | log of 21-observation std of daily ΔDGS10 (bp) | next session | all |
| fund | funding alert F6 (copied from rates_fx probe): 5-day mean of DCPF3M − DTB3 > 50bp (0/1), DCPF3M from 1997 | next session | all |
| usd | 63-observation log change of broad dollar (DTWEXM spliced into DTWEXBGS at 2006-01, copied) | observation + 7 days | all |
| infl | inflation regime I1: core CPI y/y > 3% (0/1) | end of the month after the reference month | all |
| gvz | expanding percentile rank of GVZCLS (min 252 obs, from 2008-06) | next session | GLD only |
| val | CSI 300: expanding percentile of legulegu month-end TTM PE (2005-04-, min 36 months), usable next session. EWH: 100 − expanding percentile of HSI monthly dividend yield (history from 1993-01, min 36), lagged one month. High = expensive | as stated | CSI300, EWH |

So US_EQ, UST10, HYG have 8 states; GLD, CSI300, EWH have 9: **51 single-state candidates**.

**Combination** (one per asset, chosen now): equal-weight mean of the expanding z-scores (mean and
std of the feature's own weekly history up to t−1, min 52 obs) of three states, entered as one
extra regressor:
US_EQ: vix, baa, trend. UST10: rv10, vix, infl. HYG: vix, baa, trend. GLD: gvz, usd, trend.
CSI300: val, trend, vix. EWH: vix, trend, usd. → **6 combination candidates**.

**Models** (numpy only; refit every week on an expanding window; a training row is used only
once its forward window has closed, i.e. end session ≤ t; training rows start 1993-01 or when
all inputs exist; first forecast after 156 training rows):

- Volatility baseline (HAR): OLS of log fwd RV on [1, log RV_w, log RV_m, log RV_q]. Variance
  forecast = exp(2ŷ + 2s²) with s² the training residual variance (log-normal correction).
- Volatility candidate: same + one state (or the combination).
- Event baselines: (i) expanding base rate; (ii) logistic on [1, log((RV_w+RV_m+RV_q)/3)].
- Event candidate: logistic on [1, log own vol, state] (two inputs). Inputs standardised with
  training mean/std, ridge penalty 1.0 on slopes (stability with rare binary states), Newton.

**Variant count**: 57 candidates × 2 target types (vol, event) × 2 horizons = **228 candidate
variants**; baselines 3 × 6 assets × 2 horizons = 36. Overlay: 1 specification.

**Evaluation** (every comparison on the common dates where both models have forecasts):
- Vol: OOS R² of log vol vs the expanding mean (baseline quality); R² gain = 1 − MSE_cand/MSE_base
  (log vol); QLIKE on variance, L = RV²/σ̂² − log(RV²/σ̂²) − 1; Diebold-Mariano t on the QLIKE
  differential with Newey-West lag 8 (1M) / 26 (3M) weeks.
- Events: Brier of base rate, own-vol logistic, candidate; Brier skill vs both; 95% circular block
  bootstrap interval (block 26 / 52 weeks, 2,000 draws, seed 7) of BSS vs own-vol; NW t on the
  Brier differential. Reliability tables (bins 0–5, 5–10, 10–20, 20–30, 30–50, 50–100%) for
  own-vol and combination models.
- Subperiods: ≤2007, 2008–2016, 2017–2026.
- Reading rule (fixed now): a gain counts only if the NW |t| ≥ 2 **and** the sign holds in every
  subperiod with data; with 228 variants about 11 would pass |t| ≥ 2 by luck, so passing is a
  reason to archive and score forward, not a conclusion.

**Overlay check** (one specification): weekly vol target, weight = min(1, target / σ̂_1M), target
= expanding median of the asset's trailing 21-session realised vol since the training start;
decided at close t, traded at close t+1, held to the next decision; 10bp one-way cost; uninvested
cash earns 0 (same for every variant). Compared on the common OOS window: buy-and-hold, HAR
baseline forecast, the asset's combination forecast, and (flagged as in-sample selection) the
single state with the best full-sample QLIKE at 1M. Reported: return, vol, return/vol, max DD,
average weight, std of non-overlapping 21-session realised vol, 95th percentile of rolling
21-session vol.

**Holdout / causality**: no statistic or fit on data before 1993-01 (lookback inputs may read
1990–1992 levels); FRED daily usable next session; dollar +7 days; CPI one month after the reference
month ends; monthly valuation as stated; expanding percentiles and z-scores only.

**Changes after the first run.** None adds a variant or changes a target, feature or threshold.
1. *Crash, before any number was read.* Leap-year duplicate dates in the HSI dividend yield (see
   section 2).
2. *Logistic divergence.* The first complete run showed a nonsense own-vol Brier for US_EQ 3M (BSS
   −0.77 vs the base rate). The cause: plain Newton with a warm start diverged after early training
   windows that contained no events. The fit is now damped Newton with backtracking, with a tiny
   intercept penalty (1e-4). When either class has fewer than 5 cases in the training window, the
   forecast falls back to the base rate. Checked on simulated data: recovers the true coefficients.
3. *Overlay windows.* The first overlay run forced every variant onto the shortest common window.
   For US_EQ that started in 2011 because of VIX3M. It is now two blocks, each on its own common
   window: (a) HAR vs combination, (b) HAR vs the ex-post best single state. Selection is by the
   highest 1M QLIKE t instead of the lowest ΔQLIKE%, because ΔQLIKE% on unequal samples picked
   short-sample states (vixts).
4. *Added diagnostic (descriptive).* The label restatement check in section 4.5. Its CSI 300
   valuation threshold was set to the top tercile (> 66.7) after > 80 turned out to occur zero times
   in the OOS sample.
5. *Added to the printout.* Post-run challenger columns in the current-forecast table (section 8).

## 4. Results

### 4.1 Baselines on their own full OOS samples

| target | h | OOS from | weeks | HAR R² of log vol vs expanding mean | event rate | Brier base rate | Brier own-vol | BSS own-vol vs base rate |
|---|---|---|---:|---:|---:|---:|---:|---:|
| US_EQ | 1M | 1996-02 | 1,604 | 0.50 | 29.1% | 0.215 | 0.185 | **+14.0%** |
| US_EQ | 3M | 1996-03 | 1,588 | 0.40 | 22.5% | 0.183 | 0.170 | +7.5% |
| UST10 | 1M | 1996-02 | 1,604 | 0.42 | 15.8% | 0.134 | 0.124 | +7.7% |
| UST10 | 3M | 1996-04 | 1,586 | 0.39 | 18.8% | 0.155 | 0.145 | +6.4% |
| HYG | 1M | 2013-05 | 704 | 0.49 | 15.1% | 0.130 | 0.108 | **+17.3%** |
| HYG | 3M | 2013-06 | 688 | 0.30 | 14.2% | 0.130 | 0.127 | +2.7% |
| GLD | 1M | 2013-05 | 704 | 0.38 | 26.7% | 0.198 | 0.192 | +3.4% |
| GLD | 3M | 2013-06 | 688 | 0.33 | 20.6% | 0.169 | 0.155 | +8.4% |
| CSI300 | 1M | 2008-06 | 938 | 0.52 | 18.9% | 0.162 | 0.143 | +11.5% |
| CSI300 | 3M | 2008-08 | 921 | 0.44 | 15.3% | 0.147 | 0.140 | +4.9% |
| EWH | 1M | 2013-05 | 704 | 0.20 | 27.1% | 0.200 | 0.198 | +0.6% |
| EWH | 3M | 2013-06 | 688 | 0.17 | 24.6% | 0.190 | 0.190 | −0.4% |

- The own-asset baseline is strong. HAR explains 42–52% of the variance of log forward vol at 1M
  for US equity, Treasuries, HYG and CSI 300, and 39–44% at 3M except HYG (30%), and the own-vol logistic beats the base rate for every target
  except EWH.
- **EWH is the exception.** Its own vol barely forecasts its drawdowns (BSS ≈ 0), and HAR R² is
  only 0.17–0.20.

### 4.2 Volatility: baseline + one state vs HAR

The table shows ΔQLIKE % versus HAR (negative = better), with the NW t of the loss differential in
parentheses (positive = candidate better). **Bold** marks |t| ≥ 2. Each cell is computed on that
candidate's own common sample with HAR. The full table (R² gain, MSE t, subperiods) is in the
script output.

1M

| state | US_EQ | UST10 | HYG | GLD | CSI300 | EWH |
|---|---:|---:|---:|---:|---:|---:|
| trend | −0.9 (+0.9) | +0.7 (−0.8) | −0.8 (+0.2) | +1.1 (−1.0) | +2.2 (−1.5) | −0.4 (+0.1) |
| vix | **−7.7 (+2.5)** | −3.9 (+1.7) | −8.0 (+1.1) | −0.4 (+0.1) | +1.2 (−1.8) | −3.8 (+0.6) |
| vixts | −8.6 (+1.1) | −1.7 (+0.4) | −6.9 (+1.3) | −1.5 (+0.3) | +2.1 (−1.5) | −7.4 (+1.2) |
| baa | +0.6 (−1.8) | +0.4 (−0.2) | −0.3 (+0.3) | +1.7 (−1.0) | +2.1 (−2.0) | −3.0 (+2.0) |
| rv10 | −0.8 (+0.5) | −1.7 (+0.9) | +0.4 (−1.4) | +3.0 (−1.4) | +0.8 (−1.3) | −0.3 (+0.1) |
| fund | −0.5 (+0.3) | −0.6 (+0.4) | +3.1 (−1.0) | +1.3 (−1.1) | −0.9 (+0.5) | +2.0 (−1.0) |
| usd | −0.0 (+0.0) | +1.0 (−1.3) | **+0.5 (−3.2)** | +2.0 (−1.6) | +1.2 (−1.2) | +0.9 (−1.8) |
| infl | −0.4 (+0.6) | +0.4 (−0.6) | **+1.9 (−2.2)** | +1.2 (−1.6) | +3.8 (−1.1) | +0.4 (−0.3) |
| gvz | | | | −11.2 (+1.7) | | |
| val | | | | | +0.2 (−0.2) | +1.8 (−0.9) |
| combo | **−1.7 (+2.3)** | −2.1 (+1.5) | −4.4 (+1.95) | +4.4 (−1.2) | +1.0 (−0.4) | +0.9 (−0.2) |

3M

| state | US_EQ | UST10 | HYG | GLD | CSI300 | EWH |
|---|---:|---:|---:|---:|---:|---:|
| trend | +0.0 (−0.0) | −0.2 (+0.1) | −1.3 (+0.7) | +2.5 (−1.4) | +3.3 (−1.1) | −1.5 (+0.4) |
| vix | −2.3 (+0.8) | −3.0 (+0.5) | −3.2 (+0.8) | +2.6 (−0.6) | +2.1 (−1.7) | +5.9 (−0.7) |
| vixts | −7.4 (+0.7) | +9.1 (−1.2) | +0.7 (−1.3) | +1.6 (−0.4) | +3.2 (−1.0) | −0.5 (+0.2) |
| baa | +1.0 (−1.8) | +0.0 (−0.0) | +1.7 (−1.2) | +4.2 (−1.2) | +2.6 (−1.1) | −1.0 (+0.3) |
| rv10 | −1.5 (+0.8) | +0.1 (−0.0) | +0.4 (−0.6) | +1.3 (−1.1) | **+1.7 (−2.4)** | −1.6 (+0.5) |
| fund | −6.4 (+1.3) | −2.1 (+0.5) | +1.1 (−1.1) | −0.7 (+1.0) | −2.6 (+0.8) | +1.7 (−1.0) |
| usd | +0.4 (−0.3) | +3.6 (−1.0) | −0.6 (+0.4) | +1.6 (−1.5) | +5.6 (−1.5) | +1.0 (−0.6) |
| infl | −1.4 (+0.6) | +1.0 (−0.7) | **+3.7 (−2.2)** | +0.4 (−0.4) | +7.0 (−1.0) | −0.5 (+0.2) |
| gvz | | | | −6.4 (+1.0) | | |
| val | | | | | −0.0 (+0.0) | +5.9 (−1.1) |
| combo | −2.2 (+1.9) | −2.3 (+0.7) | +3.7 (−0.6) | +4.8 (−0.8) | +6.9 (−1.1) | +8.3 (−0.9) |

**US_EQ 1M + VIX, the one robust gain.**

| sample | ΔQLIKE % | NW t |
|---|---:|---:|
| full, 1996-02 to 2026-10, 1,604 weeks | −7.7 | 2.5 |
| ≤2007 | −15.4 | 1.9 |
| 2008–16 | −4.0 | 0.8 |
| 2017–26 | −5.7 | 1.5 |

- R² of log vol rises from 0.50 to 0.56 (MSE of log vol −12.7%, t 4.9).
- Robustness of the t (audit): the conservative n/q t (iid standard error with n/5 effective
  weeks, column `t_QL_nq`) is 1.5. Under a placebo null with the same data and overlap the NW t
  has a standard deviation of about 0.9 and never reached +2 in 500 draws, so the NW t of 2.5 is
  the better-calibrated number; the n/q t is a lower bound. With 114 vol cells, 2.5 is still below
  a Bonferroni-style bar (about 3.3).
- The gain shrinks at 3M (−2.3%, t 0.8), as expected for implied vol, which prices about one month
  ahead.

Other results:
- **The US_EQ combination** (vix, baa, trend) passes t 2.3 but fails the subperiod rule (+0.5% in
  ≤2007). Its gain is a diluted version of VIX alone, and baa and trend add only noise.
- **VIX/VIX3M.** Large point gains for US_EQ, HYG and EWH (−7% to −9%), but the sample only starts
  in 2011 and every t is ≤ 1.3. It is not distinguishable from VIX itself, with which it correlates
  highly.
- **GVZ for GLD** (−11.2%, t 1.7, 2013–2026, 704 weeks). The gain comes from 2017–26 (−13%), with
  only −2.9% in 2013–16. Suggestive at best, though the restatement check below backs it in the tail.
- **Never helps any target:** baa, rv10 (not even for the 10Y bond's own volatility, −1.7%, t 0.9),
  fund, usd, infl, val, trend. The four significant cells for these states all have the wrong sign
  (the state makes the forecast worse).

### 4.3 Drawdown events: own-vol logistic + one state vs own-vol logistic

The table shows the Brier skill score vs the own-vol logistic in % (positive = better), with the NW t
in parentheses. Block-bootstrap 95% intervals are in the script output; every interval with a
positive point estimate contains zero.

1M

| state | US_EQ | UST10 | HYG | GLD | CSI300 | EWH |
|---|---:|---:|---:|---:|---:|---:|
| trend | −0.1 (−0.0) | −0.4 (−0.5) | +9.9 (+1.8) | **−1.3 (−2.3)** | −1.3 (−1.5) | −1.0 (−0.8) |
| vix | +0.2 (+0.1) | −0.7 (−0.5) | −0.3 (−0.2) | −0.8 (−0.9) | −0.2 (−0.3) | −0.1 (−0.1) |
| vixts | +0.2 (+0.2) | **−1.1 (−2.8)** | −1.0 (−0.7) | −0.9 (−0.6) | **−2.1 (−3.2)** | −1.2 (−1.9) |
| baa | −2.2 (−1.8) | −2.3 (−1.9) | +0.3 (+0.1) | −1.1 (−1.3) | −1.4 (−1.8) | −0.7 (−1.7) |
| rv10 | −0.7 (−0.6) | **−0.7 (−2.3)** | −1.4 (−1.4) | −1.0 (−1.3) | −0.6 (−0.9) | −0.8 (−0.8) |
| fund | −2.5 (−1.8) | **−1.4 (−2.8)** | −4.6 (−1.0) | −2.2 (−1.5) | +2.0 (+0.9) | −0.3 (−0.4) |
| usd | −0.7 (−0.8) | −0.7 (−1.7) | −0.2 (−0.3) | −0.1 (−0.2) | −0.6 (−0.6) | −0.5 (−0.8) |
| infl | −1.6 (−1.5) | +0.8 (+0.6) | −2.2 (−0.5) | −1.4 (−1.1) | −0.3 (−0.5) | −0.2 (−0.1) |
| gvz | | | | +2.6 (+1.2) | | |
| val | | | | | +0.6 (+0.3) | −1.8 (−1.4) |
| combo | −1.0 (−1.1) | +1.3 (+1.0) | +6.3 (+1.5) | −1.3 (−1.2) | −0.0 (−0.0) | −2.1 (−1.7) |

3M

| state | US_EQ | UST10 | HYG | GLD | CSI300 | EWH |
|---|---:|---:|---:|---:|---:|---:|
| trend | +1.8 (+0.9) | +0.9 (+0.3) | +10.2 (+1.4) | **−3.4 (−2.8)** | −3.6 (−1.9) | −1.2 (−0.6) |
| vix | −0.9 (−1.6) | +2.2 (+0.8) | −1.5 (−0.6) | −0.7 (−0.6) | −6.3 (−1.4) | −1.4 (−0.7) |
| vixts | +0.1 (+0.0) | −1.3 (−0.7) | −3.7 (−1.1) | −2.7 (−1.4) | −3.9 (−1.6) | −1.6 (−1.6) |
| baa | −1.7 (−0.8) | −0.3 (−0.1) | −3.5 (−0.5) | −4.3 (−0.9) | −4.4 (−1.3) | −2.7 (−0.7) |
| rv10 | −2.0 (−1.3) | −0.4 (−1.1) | −2.5 (−0.5) | +1.2 (+0.7) | −4.7 (−1.6) | −0.7 (−0.6) |
| fund | +0.6 (+0.2) | +0.1 (+0.1) | +1.0 (+0.6) | −4.4 (−1.6) | −0.5 (−0.1) | −0.2 (−0.3) |
| usd | −1.5 (−1.0) | **−2.4 (−2.1)** | −0.2 (−0.1) | −2.5 (−1.4) | +2.4 (+0.3) | −1.3 (−1.1) |
| infl | −2.9 (−1.3) | +1.7 (+0.5) | −16.0 (−1.1) | −1.0 (−0.2) | −3.8 (−1.6) | −1.0 (−0.2) |
| gvz | | | | −3.5 (−1.0) | | |
| val | | | | | −2.6 (−0.4) | −2.1 (−1.1) |
| combo | +0.1 (+0.1) | +4.9 (+1.2) | +1.1 (+0.2) | −5.4 (−1.5) | −11.8 (−1.5) | −4.8 (−1.98) |

- **Nothing improves event forecasts.** VIX improves US vol forecasts by 8% but leaves the US
  drawdown Brier unchanged (+0.2% at 1M, −0.9% at 3M). The extra vol it predicts does not turn into
  more ≥5% / ≥10% drawdowns beyond what own vol already implies (see section 4.5).
- **HYG trend** is the only state with a sizeable positive point estimate (+10% at both horizons).
  But the t is 1.8 / 1.4, the bootstrap CIs are [−0.5%, +18.9%] and [−2.1%, +19.9%], and there is
  one effective cycle (2015–16 energy, 2020, 2022). It is a candidate to score forward, not a
  finding.
- **UST10 3M combo** (rv10, vix, infl): +4.9%, t 1.2, positive in all three subperiods. Same verdict
  as HYG trend.
- **GLD trend hurts** at both horizons (t −2.3 / −2.8).
- **CSI 300 combo 3M:** −11.8%, mostly in 2012–16.

### 4.4 Calibration (reliability, own-vol logistic; full tables in the script output)

| target | h | bin | n | mean forecast | observed |
|---|---|---|---:|---:|---:|
| US_EQ | 1M | 0–5% | 85 | 3% | 13% |
| US_EQ | 1M | 30–50% | 376 | 39% | 36% |
| US_EQ | 1M | 50–100% | 219 | 66% | 62% |
| US_EQ | 3M | 0–5% | 229 | 2% | 11% |
| US_EQ | 3M | 50–100% | 137 | 68% | 42% |
| UST10 | 1M | 10–20% | 597 | 15% | 16% |
| UST10 | 1M | 30–50% | 138 | 37% | 34% |
| CSI300 | 1M | 50–100% | 86 | 69% | 54% |
| CSI300 | 3M | 50–100% | 59 | 70% | 32% |
| GLD | 3M | 20–30% | 225 | 24% | 14% |
| EWH | 1M | 20–30% | 417 | 25% | 27% |

- **Calibrated in the middle, wrong in the tails.** The middle bins are well calibrated. At the
  tails, the log-vol logistic is overconfident:
  - after vol spikes it predicts 3M drawdowns that often do not come (US_EQ 68% vs 42%, CSI300 70%
    vs 32%), because vol mean-reverts and a 3M drawdown needs fresh losses;
  - in calm markets it predicts almost none (2% vs 11%).
- The combination logistic does not fix this (US_EQ 3M top bin 68% vs 40%). A forward ledger should
  report reliability next to Brier and consider shrinking the top-bin forecasts at 3M.
- The EWH own-vol forecasts sit almost entirely in 20–30%, i.e. close to the base rate.

### 4.5 Label restatement check (added after the first run; descriptive)

For the labels quoted in the module notes, the table shows the raw contrast, then the contrast of
the OOS baseline *residual*. Vol: realised log vol minus HAR forecast, NW t of the on/off difference.
Events: realised event minus own-vol probability.

| target, h | label | weeks on / off | fwd vol on / off | HAR forecast when on | residual log vol on − off (t) | event rate on / off | own-vol P when on | event − P, on / off (pp) |
|---|---|---|---|---:|---|---|---:|---|
| US_EQ 1M | VIX ≥ 30 | 146 / 1,458 | 32.5% / 14.9% | 28.7% | +0.06 (1.4) | 66% / 25% | 65% | +0.4 / +1.4 |
| US_EQ 1M | VIX/VIX3M > 1 | 101 / 885 | 32.2% / 15.0% | 25.7% | **+0.16 (3.0)** | 51% / 25% | 57% | −5.3 / −1.2 |
| US_EQ 3M | VIX ≥ 30 | 146 / 1,442 | 27.9% / 16.0% | 27.6% | −0.07 (−1.7) | 40% / 21% | 58% | **−18.1** / +3.3 |
| GLD 1M | GVZ pct > 90 | 35 / 669 | 26.4% / 14.6% | 22.5% | +0.13 (1.8) | 63% / 25% | 43% | **+19.6** / −4.0 |
| GLD 3M | GVZ pct > 90 | 33 / 655 | 24.3% / 14.9% | 21.0% | +0.16 (2.0) | 61% / 19% | 48% | **+12.9** / −4.6 |
| HYG 1M | VIX ≥ 30 | 32 / 672 | 16.3% / 5.7% | 11.3% | +0.30 (2.2) | 50% / 13% | 43% | +6.9 / −1.7 |
| UST10 1M | RV10 > expanding 80th pct | 328 / 1,276 | 9.4% / 6.5% | 8.8% | +0.05 (1.8) | 30% / 12% | 31% | −0.2 / +0.8 |
| CSI300 3M | valuation pct > 66.7 | 39 / 882 | 22.2% / 21.1% | 22.3% | +0.06 (0.8) | 28% / 15% | 19% | +9.1 / −5.7 |
| EWH 3M | VIX ≥ 30 | 32 / 656 | 25.4% / 17.9% | 20.9% | +0.15 (2.0) | 19% / 25% | 29% | −10.6 / +3.9 |

How to read this table:
- **Raw contrasts are large, residuals are small.** The raw contrasts reproduce the module notes'
  "2× vol, 2–3× drawdown odds". Most of them disappear once own vol is in the forecast: VIX ≥ 30 for
  the 1M US vol residual, RV10-high for Treasuries, CSI 300 valuation. VIX correlates 0.89 with log
  own vol; GVZ correlates 0.78.
- **VIX ≥ 30 at 3M** makes the own-vol model *too* pessimistic: 40% realised vs 58% predicted.
  Panic levels mean-revert.
- **Where something is left, it is the extreme tail:**
  - VIX backwardation for US vol (+0.16 log vol, t 3.0);
  - VIX ≥ 30 for HYG vol (+0.30, t 2.2, 32 weeks);
  - GVZ > 90th percentile for gold. The own-vol logistic under-predicts drawdown events by 13–20pp
    when it is on, on 33–35 weeks. These come from about four episodes: March–April 2020, April 2025,
    October 2025, and 2026, which supplies 24 of the 35 weeks (2020: 7, 2025: 4). So this is close to a single-episode
    result.
- These tail flags are too rare for a linear-logistic slope on the continuous state to capture.
  That is why the continuous GVZ percentile did not improve the Brier score. A threshold flag might,
  but it was not pre-specified, and with about four episodes it cannot be tested here.

### 4.6 Vol-target overlay (one specification; weekly weight = min(1, target/σ̂_1M); uninvested cash earns 0)

Block (a): HAR vs the pre-specified combination, on their common window.

| target | from | variant | ann. ret | vol | ret/vol | max DD | avg weight | sd of 21d vol | p95 21d vol |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| US_EQ | 1997-05 | buy & hold | 9.8% | 19.4% | 0.51 | −54.6% | 1.00 | 10.0 | 32.7 |
| | | HAR | 7.4% | 12.5% | 0.59 | −35.7% | 0.79 | 4.1 | 17.9 |
| | | combo | 7.5% | 12.5% | 0.60 | −35.6% | 0.79 | 4.1 | 18.0 |
| UST10 | 1997-04 | buy & hold | 4.1% | 7.6% | 0.53 | −27.1% | 1.00 | 2.6 | 12.3 |
| | | HAR | 3.7% | 6.4% | 0.57 | −23.2% | 0.90 | 1.6 | 9.0 |
| | | combo | 3.7% | 6.4% | 0.58 | −22.1% | 0.89 | 1.5 | 8.8 |
| HYG | 2014-11 | buy & hold | 3.9% | 8.1% | 0.49 | −22.0% | 1.00 | 5.1 | 13.5 |
| | | HAR | 1.9% | 4.9% | 0.39 | −12.5% | 0.82 | 2.0 | 7.7 |
| | | combo | 2.2% | 5.0% | 0.45 | −11.9% | 0.84 | 2.0 | 7.6 |
| GLD | 2015-01 | buy & hold | 8.7% | 16.5% | 0.53 | −34.9% | 1.00 | 6.9 | 28.7 |
| | | HAR | 8.2% | 13.4% | 0.61 | −23.0% | 0.89 | 4.1 | 20.3 |
| | | combo | 8.6% | 13.8% | 0.62 | −23.3% | 0.90 | 4.5 | 21.4 |
| CSI300 | 2012-07 | buy & hold | 6.3% | 21.3% | 0.30 | −46.1% | 1.00 | 9.6 | 37.0 |
| | | HAR | 7.2% | 18.1% | 0.40 | −40.2% | 0.93 | 6.4 | 30.0 |
| | | combo | 7.2% | 18.7% | 0.39 | −40.2% | 0.94 | 6.8 | 31.7 |
| EWH | 2014-11 | buy & hold | 3.6% | 19.6% | 0.18 | −42.7% | 1.00 | 7.6 | 32.6 |
| | | HAR | 1.5% | 16.0% | 0.09 | −43.7% | 0.86 | 5.2 | 24.6 |
| | | combo | 1.6% | 16.4% | 0.10 | −42.1% | 0.88 | 5.4 | 24.2 |

Block (b): HAR vs the ex-post best single state (highest 1M QLIKE t; in-sample selection, so
optimistic), on that state's window.

| target | from | state | ret/vol HAR → state | max DD HAR → state | sd 21d vol HAR → state |
|---|---|---|---|---|---|
| US_EQ | 1996-02 | vix | 0.62 → 0.62 | −35.7% → −36.6% | 4.1 → 4.0 |
| UST10 | 1996-02 | vix | 0.54 → 0.53 | −23.2% → −23.6% | 1.6 → 1.5 |
| HYG | 2013-05 | vixts | 0.38 → 0.38 | −14.2% → −14.6% | 1.9 → 1.8 |
| GLD | 2013-05 | gvz | 0.45 → 0.50 | −26.8% → −26.6% | 3.9 → 3.3 |
| CSI300 | 2008-06 | fund | 0.28 → 0.28 | −43.0% → −42.5% | 7.1 → 7.5 |
| EWH | 2013-05 | baa | 0.13 → 0.13 | −43.7% → −43.5% | 4.9 → 4.7 |

- **Volatility targeting itself matters; which forecast drives it hardly does.**
  - Every vol-targeted variant cuts the dispersion of realised 21-day vol by a third (CSI 300,
    EWH, Treasuries) to more than a half (US equity, HYG). It also cuts
    the US equity max DD from −55% to −36% and the gold max DD from −35% to −23%.
  - Swapping HAR for a state-augmented forecast moves return/vol by at most ±0.06 (HYG combo
    +0.06, GLD gvz +0.05), max DD by about 1pp, and vol stability by a few tenths of a point.
  - The 8% QLIKE gain from VIX does not show up at all at the portfolio level. A weekly-rebalanced
    min(1, ·) cap, already scaled by own vol, leaves little for VIX to add.
- **Vol targeting lowers return/vol for HYG and EWH** versus buy-and-hold. Their large losses came
  in fast gaps (for example March 2020) that a weekly 1M-vol rule meets late.

## 5. What adds to the own-vol baseline and what does not

**Adds, with the pre-written rule met.**
- **log VIX → next-month US equity realised vol.** QLIKE −7.7%, MSE of log vol −12.7%, t 2.5,
  gain in all subperiods.
- Caveats: it does not improve US drawdown probabilities, and it does not change a vol-target
  overlay. Its value is as a better volatility number, not as a better alarm.

**Suggestive, not established (score forward before using).**
- VIX/VIX3M > 1 as a tail flag for US vol: residual +0.16 log vol, t 3.0. But the continuous
  variable in the regression only reaches t 1.1, on 2011+.
- GVZ for gold: continuous −11% QLIKE (t 1.7). As a tail flag (> 90th percentile), the own-vol model
  under-predicts gold drawdowns by 13–20pp, but 24 of its 35 weeks fall in 2026.
- Trend-down for HYG drawdown events: BSS +10%, t 1.4–1.8, short sample.
- VIX ≥ 30 for HYG vol: residual +0.30, 32 weeks.
- The UST10 3M combination (rv10, vix, infl) for drawdown events: +4.9%, t 1.2, positive in every
  subperiod.

**Does not add (restatement of volatility clustering, or noise).**
- **BAA−10Y 3-month change:** never helps; wrong-signed significant cells for CSI 300 vol.
- **10Y rates vol (RV10):** adds nothing, even for the 10Y bond's own vol. Worse for Treasury events
  (t −2.3) and CSI 300 3M vol (t −2.4).
- **Funding alert F6:** on 13.5% of days since 1997, almost all in 1997–2000 and 2007–08 (wide
  CP−bill spreads in those regimes). Worse
  for Treasury events (t −2.8). Its post-2018 calibration does not travel back in time.
- **Dollar 3-month change:** never helps; wrong-signed for HYG vol (t −3.2) and Treasury 3M events.
- **Inflation regime I1:** effectively a 2021–24 dummy; wrong-signed for HYG.
- **CSI 300 and HK valuation percentiles:** no risk information at either horizon. They may still
  be return signals, which was the CN/HK note's question, not this one.
- **Own-asset trend as a risk input:** nothing, except possibly HYG. It hurts gold.
- **Combinations:** none beats its best component. The CSI 300, EWH and GLD combinations are
  negative.

**So the answer to the question.** For drawdown probabilities, the monitor's risk labels are a
restatement of "volatility clusters". For volatility levels, the information is in implied
volatility (VIX, perhaps GVZ), not in the macro/credit/funding/dollar/inflation/valuation states.

## 6. Recommended forecast definitions for a weekly ledger

General conventions:
- Archive every Friday close, or the last session of the week on each target's calendar. Score once
  the window closes.
- Events: Brier score, with the expanding base rate and the own-vol logistic as reference forecasts.
  Vols: QLIKE.
- Show a reliability table every quarter.
- These are hypotheses to *score*, not rules. Per AGENTS.md, a component can be hardened into a rule
  only after it keeps beating its reference forward.

Shared model definitions (as in the script):
- own vol = (RV_5 + RV_21 + RV_63)/3 from daily log returns, annualised.
- logistic = ridge-logistic on standardised inputs, refit weekly on every closed window from
  1993-01 (or from the target's start).
- HAR = OLS of log fwd RV on log RV_5, RV_21, RV_63, with variance forecast exp(2ŷ + 2s²).

| id (proposed) | target / event | horizon | model archived | reference(s) | status |
|---|---|---|---|---|---|
| `risk_us_dd5_1m@1` | US equity (SPY TR) maxDD ≤ −5% within 21 sessions | 1M | own-vol logistic | base rate | archive (BSS +14%) |
| `risk_us_dd10_3m@1` | US equity maxDD ≤ −10% within 63 sessions | 3M | own-vol logistic | base rate | archive (BSS +7.5%); watch top-bin overconfidence |
| `risk_us_vol_1m@1` | US equity realised vol, next 21 sessions | 1M | HAR + log VIX (previous session's close) | HAR | archive as the vol number (QLIKE −7.7%, t 2.5) |
| `risk_ust10_dd3_1m@1` | 10Y Treasury (rebuilt CM10 or IEF) maxDD ≤ −3% | 1M | own-vol logistic | base rate | archive (BSS +7.7%) |
| `risk_ust10_dd5_3m@1` | 10Y Treasury maxDD ≤ −5% | 3M | own-vol logistic; challenger: + combo(rv10, vix, infl) | base rate, own-vol | archive both |
| `risk_hyg_dd3_1m@1` | HYG maxDD ≤ −3% | 1M | own-vol logistic; challenger: + trend-down | base rate, own-vol | archive both (BSS +17% own-vol; trend +10%, t 1.8) |
| `risk_hyg_vol_1m@1` | HYG realised vol | 1M | HAR; challenger: HAR + combo(vix, baa, trend) | HAR | archive both (combo −4.4%, t 1.95) |
| `risk_gld_dd10_3m@1` | GLD maxDD ≤ −10% | 3M | own-vol logistic; challenger: + GVZ percentile | base rate, own-vol | archive both; also log the GVZ > 90 flag beside it |
| `risk_gld_vol_1m@1` | GLD realised vol | 1M | HAR; challenger: HAR + GVZ percentile | HAR | archive both (−11%, t 1.7) |
| `risk_csi300_dd8_1m@1` | CSI 300 TR maxDD ≤ −8% | 1M | own-vol logistic | base rate | archive (BSS +11.5%) |
| `risk_csi300_dd15_3m@1` | CSI 300 TR maxDD ≤ −15% | 3M | own-vol logistic | base rate | archive (BSS +4.9%); top bin badly overconfident |

- **EWH:** neither own vol nor any state beats the base rate for drawdowns. Archive only the base
  rate as a reference, or drop. If HK matters, a better local HK series (2800.HK or HKCW100) should
  be tested first.
- **Drop as risk labels:** baa (3M change), rv10, F6 funding alert, dollar 3M change, inflation
  regime I1, CSI 300 / HK valuation percentiles, own-asset trend (except the HYG challenger), and
  the CSI300 / EWH / GLD / US_EQ combinations. Each can stay on a dashboard as a *description*;
  none should carry a "risk up" label. VIX ≥ 30 should not be labelled "3M drawdown risk high"
  without the own-vol context, because own vol already over-predicts there.

## 7. Known limitations

- **Short samples for four of six targets.** HYG, GLD and EWH are 2010–2026, with OOS from 2013;
  VIX/VIX3M is 2008+. With 700 weekly rows and 13-week overlap, there are about 55 independent 3M
  windows and a handful of stress episodes. NW and block-bootstrap intervals are wide, and tail
  flags rest on few episodes: GVZ > 90 has four, about two thirds of its weeks in 2026.
- **Pre-2010 gold is untested.** No permitted daily gold price exists before 2010 (Stooq/LBMA
  refuse, Bundesbank no longer serves the fix).
- **One functional form.** Linear-in-state for log vol, logistic in (log own vol, state) for events.
  Threshold (flag) effects and interactions were not pre-specified, and the restatement check
  suggests that is where any residual information sits.
- **The own-vol logistic is miscalibrated at the tails** (section 4.4). A better-calibrated
  baseline (binned, or with a 3M mean-reversion term) would make the states look even less useful.
- **Conservative timing.** VIX, VIX3M and GVZ are lagged one session even though the CBOE close is
  known at the US close. Same-day values would modestly help the implied-vol states, and nothing
  else.
- **Current vintages.** CPI and the dollar are current vintages (small revisions). The legulegu
  CSI 300 PE is month-end only, so it is up to a month stale within the month.
- **Valuation data source.** The HSI dividend yield and CSI 300 PE come from legulegu via AKShare
  (cached by the CN/HK probe), not from a primary source.
- **US equity before 2026-10 is the CRSP VW market, not SPY.**
- **The overlay ignores cash returns** (the same for every variant) and uses one target rule. It is
  a sanity check, not a strategy test.
- **The F6 funding alert has a 1997 start** and a threshold calibrated on post-2018 data. The
  SOFR−IORB alert (F1, 2018+) is too short to test as a risk forecaster.

## 8. Current risk forecasts (decision date 2026-11-27; FRED data to 2026-11-30)

Model states on the decision date:
- VIX 26.8 (previous session) and VIX/VIX3M ≈ 1.08: backwardation, the one tail flag with residual
  information for US vol.
- GVZ at the 96th percentile: the gold tail flag is on.
- Every target is below its 200-day SMA. Core CPI is 2.57% y/y (September 2026, the latest computable 12-month change; I1 off). F6 is off.

| target | h | event | base rate | own-vol P | combo P | challenger P | trailing RV_63 | HAR vol | HAR + challenger vol | median fwd vol |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| US_EQ | 1M | DD ≤ −5% | 27% | **60%** | 59% | – | 19.8% | 26.7% | 24.8% (VIX) | 13.2% |
| US_EQ | 3M | DD ≤ −10% | 20% | **47%** | 44% | – | 19.8% | 25.4% | 24.1% (VIX) | 13.6% |
| UST10 | 1M | DD ≤ −3% | 16% | 18% | 18% | – | 6.9% | 7.5% | – | 6.6% |
| UST10 | 3M | DD ≤ −5% | 19% | 21% | 21% | – | 6.9% | 7.5% | – | 6.7% |
| HYG | 1M | DD ≤ −3% | 16% | 6% | 19% | 23% (trend) | 4.1% | 5.1% | 6.2% (combo) | 5.2% |
| HYG | 3M | DD ≤ −5% | 17% | 11% | 37% | 47% (trend) | 4.1% | 6.0% | 6.9% (combo) | 5.5% |
| GLD | 1M | DD ≤ −5% | 28% | 52% | 51% | 56% (GVZ) | 26.3% | 25.7% | 27.2% (GVZ) | 14.0% |
| GLD | 3M | DD ≤ −10% | 23% | **60%** | 59% | 63% (GVZ) | 26.3% | 23.1% | 24.2% (GVZ) | 14.5% |
| CSI300 | 1M | DD ≤ −8% | 22% | 22% | 22% | – | 16.2% | 22.7% | – | 18.9% |
| CSI300 | 3M | DD ≤ −15% | 20% | 19% | 27% | – | 16.2% | 22.8% | – | 20.3% |
| EWH | 1M | DD ≤ −6% | 27% | 30% | 32% | – | 18.1% | 19.8% | – | 16.5% |
| EWH | 3M | DD ≤ −12% | 25% | 26% | 29% | – | 18.1% | 20.1% | – | 17.1% |

- **US equity and gold.** Both are in high-risk states on their own volatility. US 1M drawdown odds
  are about 2.2× the base rate, and gold 3M odds about 2.7×.
- **US equity, 3M.** The own-vol 3M probability sits in the bin that has historically been
  over-predicted (section 4.4: 68% forecast vs 42% realised in the top bin). Read 47% as an upper
  end.
- **US equity vol.** The VIX-augmented 1M vol (24.8%) is a little below HAR (26.7%), because the
  recent week's realised vol (RV_5 = 44%) is above what implied vol prices.
- **HYG.** The models disagree. Own vol is low (6% / 11%), while the trend challenger and the
  combination say about base rate or above (23% / 47%). This is exactly the kind of disagreement a
  forward ledger should score.
- **Treasuries, CSI 300 and EWH** are near their base rates.

## Audit corrections (2026-12-02, independent audit of the script)

Reproduced the run exactly before changing anything. Checks that found **no bug**: a truncation
test (all inputs cut at 2013-09-18, 2016-02-10, 2020-03-18 and 2024-11-06; every feature, OOS
forecast, benchmark mean and current-forecast value dated on or before the cut is identical, about
900,000 row comparisons, zero differences); training rows exclude unfinished windows (at 3M the
12 most recent weekly rows before t are dropped, at 1M 4); forward windows start at t+1; forward
vol and drawdown (from the running peak, the close of t counted as the first peak) recomputed by
hand; HAR coefficients plausible (slopes sum 0.54–0.77); the logistic converges at every fit (max
KKT gradient 2e-10 across 5,000+ fits) and recovers simulated coefficients; ETFs map to one
`instrument_id` each with no duplicate sessions; the HSI dividend-yield re-dating has no duplicate
dates; FRED daily states carry +1 business day and the dollar +7 days; overlay weights are known at
t and earn from t+2.

Changes:
1. **Core CPI y/y (bug).** `core.shift(12)` was positional. FRED has no October 2025 value, so for
   reference months November 2025 to October 2026 the "y/y" compared with the month 13 months
   earlier (e.g. 2.87% instead of 2.57%). Now date-matched (`shift(12, freq="ME")`). The I1 flag
   (> 3%) is unchanged in every month, so **no statistic moved**; only section 8's quoted CPI
   (2.87% → 2.57%, now printed by the script) changed.
2. **Holdout (minor).** The data-check `max |daily ret|` was taken over 1990–2026; now 1993+.
   Printed values unchanged (0.120, 0.045, …).
3. **Added a conservative t** (`t_QL_nq`, `t_nq_vs_ov`: iid standard error with n/q effective
   observations, q = 5 / 13 weeks). Simulation under a true null (two independent placebo states,
   and placebo vs baseline, on the real data) shows the NW t is *not* oversized for gains (pair-null
   two-sided rejection 0–2.8% vs 4.6% nominal), so the NW t remains the headline; the n/q t is a lower
   bound. Headline cells, NW → n/q: US_EQ 1M vix 2.52 → 1.47; US_EQ 1M combo 2.30 → 1.13; GLD 1M gvz
   1.72 → 1.43; HYG 1M combo 1.95 → 1.05; HYG 1M trend (events) 1.80 → 1.45.
4. **Wording.** Multiple-testing reading (section 1) now reflects the asymmetric luck rates; HAR R²
   range stated per horizon (HYG 3M is 0.30, not 40–50%); GVZ > 90 weeks in 2026 are 24 of 35, not
   26 ("three quarters" → "about two thirds").

Every other number in sections 4–8 is unchanged after the rerun.

