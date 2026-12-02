# Rates / FX / money module: empirical probe (2026-12-02, exploratory, NOT preregistered)

Script: `notebooks/rates_fx_module_probe.py`, run from the repo root as
`.venv/bin/python notebooks/rates_fx_module_probe.py <cache_dir>`. It runs in a few seconds once the
cache is filled (the first run downloads the inputs), single process, DuckDB at
`memory_limit='1500MB'`. Design under test: section 8 of
[rates_fx_money_module.md](rates_fx_money_module.md). Previous round:
[finqc_empirical_probe.md](../global-macro/finqc_empirical_probe.md).

## 1. Status and trial count

- **Exploratory, not preregistered.** No number here may go into `ledger/experiments/`. Each result
  that looks useful is listed in section 8 as a hypothesis to preregister, with its holdout.
- **Trial count: 33 rule variants**, as planned before the first run: T1 5, T2 5, T3 3, T4 6, T5 2,
  T6 5, T7 7, T8 0. Across horizons, targets and subperiods they produce about 330 reported
  statistics: 126 China/HK ICs, 24 dollar ICs, about 70 policy-label cells, and the rest. At a 5%
  level, a dozen or more "significant" cells would appear by luck alone.
- **Holdout respected.** No statistic touches bond, dollar or US-equity data before 1993-01. Look-back
  inputs (12-month changes, 60-month rolling means) read 1987-1992 levels, but every expanding
  percentile and every performance number starts in 1993-01 (rates-vol and VIX labels in 1996-01,
  after a 36-month burn-in). The 1973-1992 window is untouched.
- **Changes after the first run (none adds a variant):**
  1. A bug truncated the 1993+ US-equity row of the T2 conditioning table to 2010+. It was fixed
     before any number was read off that row.
  2. Two descriptive tables were added: T6 by year, and T8 within-block correlations per block.
  3. DR007 (FDR007, history from 2017) is printed in the current state only.
  4. A custom HTTP User-Agent made FRED refuse connections, so it was removed.

## 2. Data, units and point-in-time handling

| Input | Source | Units / check | Usable at (signal date) |
|---|---|---|---|
| DGS10, DGS2, DGS3MO, DTB3, DTB4WK, DFF, EFFR, SOFR, SOFR99, DCPF3M, BAA10Y, DFII10 | FRED fredgraph.csv | percent | next business day |
| IORB (2021-07-29+) spliced with IOER (2008-10 to 2021-07-28) | FRED | percent | next business day |
| RPONTTLD (total temporary repo: Treasury + MBS + agency), RRPONTTLD | FRED | **billions** of USD (41.7 on 2026-11-30) | next business day |
| WRESBAL | FRED (H.4.1) | **millions** of USD (2,963,667 = $2.96tn), week average to Wednesday | Friday after the Wednesday |
| DTWEXM (1973-2019, **major currencies only**) spliced into DTWEXBGS (broad) at 2006-01 by log changes | FRED (H.10) | index | observation + 7 days |
| DEXCHUS, DEXHKUS, DEXJPUS | FRED (H.10 noon NY buying rates) | currency per USD; last obs 2026-11-23 on 2026-12-02 | observation + 7 days |
| VIXCLS, DCOILWTICO | FRED | index / $ per bbl | next business day |
| CPIAUCSL, CPILFESL | FRED | index, current vintage (small revisions) | one month after the reference month |
| IR3TIB01 US, DE (euro after 1999), GB, CA, JP (2002+) | FRED (OECD) | percent, monthly average; GB ends 2026-01 (forward-filled at most 2 months) | two months after the reference month |
| THREEFYTP10 (Kim-Wright) | FRED | percent; model output, revised | current state only (label) |
| Ken French monthly and daily factors | Dartmouth | percent → decimals; ends 2026-09 | equity index re-dated +1 business day |
| SPY daily (after 2026-09), IEF, TLT, LQD, HYG, EEM, FXI, ASHR, EWH, GLD, BIL | local `data/market/us/clean/daily.parquet`, `adj_imprecise` rows excluded | adjusted close | month-end close (targets only, plus the SPY splice) |
| CSI 300 TR (H00300), CSI Dividend TR (H00922) | local `data/macro/csindex` latest vintage | index | targets only |
| CGB 10Y, US 10Y | local `data/macro/eastmoney/treasury_yields` | percent, 2002+ | next business day |
| 1M HIBOR fixing, overnight HIBOR, Aggregate Balance (closing) | HKMA public API (reachable) | percent; balance in **HK$ millions** (54,114 = HK$54.1bn), 2002+ | next business day |
| FR007 (2006+) and FDR007 = DR007 (2017+) | ChinaMoney FrrHis (reachable) | percent | next business day |

Other construction rules:
- **Rebuilt 10Y bond.** A constant-maturity 10Y par bond is rebuilt from DGS10: buy at par with
  coupon y(t-1), reprice at y(t) with 10 years minus the elapsed time left, semiannual compounding,
  plus accrued coupon. The same function serves monthly and daily data.
  - Excess return is over the 1-month bill (Ken French RF), with DTB4WK after 2026-09.
  - Check, 2010-2026 monthly: correlation 0.992 with IEF (beta 0.89) and 0.942 with TLT
    (beta 1.81).
  - The rebuilt bond's own excess Sharpe over 1993-2026 is 0.28.
- **Lags and thresholds.** Every daily input is lagged one business day before month-end
  sampling. Positions take the signal from month end t and earn the return of month t+1. There are
  no full-sample z-scores or percentiles in any signal or label: thresholds are fixed or use an
  expanding window.
- **T8 exception.** The structure check standardises weekly changes over its 2010-2026 window. This
  is descriptive only and feeds nothing.

## 3. Pre-written test list (written before any test was run)

Trial accounting: a "rule variant" is one distinct signal or rule definition. Horizons, targets and
subperiods are reported for each variant but not counted as new variants; the number of individual
statistics (ICs, cell means) is reported separately so the multiple-testing load is visible.
Planned variants: T1 5 + T2 5 + T3 3 + T4 6 + T5 2 + T6 5 + T7 7 + T8 0 = **33**.

Holdout: no statistic is computed on bond, dollar or US-equity data before 1993-01. Look-back
inputs of a signal (for example a 12-month change or a 60-month rolling mean of an input) may read
1987-1992 levels; expanding percentiles and every performance number start in 1993-01.

**T1 Duration timing (5 variants).** Bond = constant-maturity 10Y par bond rebuilt monthly from
FRED DGS10 (buy at par with coupon y(t-1), reprice at y(t) with 10 - 1/12 years left, semiannual
compounding, plus one month of coupon); excess over the 1-month bill (Ken French RF). Daily inputs
are lagged one business day before month-end sampling. Each signal is +1 (long duration) or -1:
- S1 trend: trailing 12-month excess return of the rebuilt bond > 0.
- S2 carry: 10Y - 3M (DGS10 - DGS3MO) above its trailing 60-month mean.
- S3 equity: 12-month US equity excess return (Ken French daily, spliced with SPY after the file
  ends) below its trailing 60-month mean (strong equities -> short duration).
- S4 commodity: 12-month WTI (DCOILWTICO) log change below its trailing 60-month mean.
- S5 vote: equal-weight mean of S1-S4.
Duration multiplier = 1 + 0.5 x signal, so within [0.5, 1.5]; benchmark = constant 1.0.
Report: annual excess return, vol, Sharpe, max drawdown, turnover, Sharpe difference vs benchmark
with a stationary block-bootstrap 95% interval (mean block 12 months, 2000 draws), subperiods
1993-2007 / 2008-2019 / 2020-2026; same multipliers applied to local IEF and TLT (2010+).

**T2 Dollar (5 variants).** Broad dollar = DTWEXM spliced into DTWEXBGS at 2006-01 by log
changes; the signal reads the value 7 calendar days before month end (H.10 is weekly).
Targets: next 1-month and 3-month log change of the spliced index. Spearman IC with t computed
on the non-overlapping effective sample, 1993-2007 / 2008-2026 / full.
- D1 dollar 6-month log change (trend).
- D2 US 2Y yield 3-month change.
- D3 US minus foreign 3M interbank rate (OECD IR3TIB01 for US vs mean of Germany/euro, UK,
  Canada, Japan from 2002), lagged 2 months.
- D4 6-month change of D3.
- D5 dollar state (D1 > 0 = up-trend) as a conditioning variable: mean next-month returns of EEM,
  FXI, ASHR, EWH, GLD, SPY (2010+ local) and US equity (1993+, Ken French), with Welch t.

**T3 Rates volatility (3 variants).** RV10 = std of daily DGS10 changes over 21 sessions (bp/day).
High state = month-end RV10 above its expanding 80th percentile (history from 1993-01, at least
36 months, so labels start 1996-01). Outcomes next 1 and 3 months: US equity excess, rebuilt 10Y
excess, BAA10Y spread change, next-month realised equity vol; LQD/HYG excess 2010+.
- R1 RV10 high vs low. R2 VIX high vs low (same construction; the comparison). R3 2x2 of R1 x R2
  and a regression of next-month equity realised vol on both states (does RV10 add to VIX?).

**T4 Funding and dollar-liquidity alerts (6 variants), daily, listed since 2018.** "Calendar days"
= last business day of a month, first two business days of a month, and the 15th (or next
business day). Alerts are usable the session after the data date.
- F1 SOFR - IORB (IOER before 2021-07-29) > 5bp on a non-calendar day.
- F2 EFFR - IORB (IOER) > 0bp on a non-calendar day.
- F3 standing / temporary repo usage RPONTTLD > $10bn on a non-calendar day.
- F4 month-end (calendar day) RPONTTLD above the maximum of the previous 12 month-end readings
  and above $5bn.
- F5 reserves WRESBAL 13-week change < -10%, usable the Friday after the H.4.1 week.
- F6 3M AA financial CP minus 3M bill (DCPF3M - DTB3), 5-day mean > 50bp.
Check against: Sep-Oct 2019, Mar-Apr 2020, Mar-Apr 2023, Oct-Dec 2025, and 2026. False alarm =
an alert spell (alerts within 10 business days merged) outside the four dated windows. Then: next-
month and same-month US equity / HYG / LQD excess returns and BAA10Y change, alert months vs others.

**T5 Policy stance labels (2 variants).** Month end, daily inputs lagged one day, CPI lagged one
month. Outcomes: next 6- and 12-month rebuilt-10Y and US equity excess returns, by state and
subperiod (1993-2007, 2008-2026).
- P1 market-implied path 2Y - fed funds (DFF): > +25bp hikes priced, < -25bp cuts priced, else
  neutral.
- P2 real policy rate DFF - core CPI y/y: > 1% restrictive, < 0 accommodative, else neutral.

**T6 Inflation-regime label (5 variants).** Target: sign of the forward 52-week correlation of
weekly US equity and rebuilt-10Y returns, at each month end 1993+. Rules use only CPI published
by then (one-month lag):
- I1 core CPI y/y > 3% -> positive regime. I2 headline CPI y/y > 3%. I3 core > 2.5% and its
  6-month change > 0. I4 headline > 2.5% and its 6-month change > 0.
- I5 persistence benchmark: sign of the trailing 52-week correlation.
Report hit rates, the confusion counts and number of regime switches.

**T7 China / HK block (7 signals).** Month end; CN yields, FR007 and HIBOR lagged one day; H.10
FX (DEXCHUS, DEXHKUS) lagged 7 days. Targets: next 1-month and 3-month total return of CSI 300 TR
(H00300), CSI Dividend TR (H00922) and EWH. Spearman IC by subperiod (2006-2015, 2016-2026).
- C1 -CGB 10Y level. C2 -CGB 10Y 6-month change. C3 CN-US 10Y spread 6-month change.
- C4 -USDCNY 6-month log change (CNY appreciation positive). C5 7.85 - USDHKD (distance to the
  weak side). C6 -FR007 (20-day mean) 3-month change (ChinaMoney, if reachable). C7 -(1M HIBOR
  fixing - 1M US bill) (HKMA API, if reachable).

**T8 Structure check (no rule variants).** Weekly changes 2010-2026 of 15 module indicators in three
proposed blocks (US rates pressure; funding and dollar stress; China/HK ease). Correlation matrix,
within- vs between-block mean |corr|, PCA eigenvalues vs a permutation (parallel-analysis) null,
loadings, and correlations of the three block composites.

## 4. Results

### T1 Duration timing (rebuilt 10Y, 1993-01 to 2026-11, 407 months; multiplier 1 + 0.5 x signal)

| Rule | Ann. excess | Vol | Sharpe | ΔSharpe vs 1.0x | 95% bootstrap CI of ΔSharpe | Overlay t | Max DD (bench −32.6%) | Avg mult. | Turnover/yr |
|---|---:|---:|---:|---:|---|---:|---:|---:|---:|
| constant 1.0x | | | 0.28 | | | | −32.6% | 1.00 | 0 |
| S1 trend | 3.1% | 9.4% | 0.33 | +0.06 | [−0.06, +0.19] | 1.73 | −27.2% | 1.11 | 1.2 |
| S2 carry | 2.1% | 8.2% | 0.25 | −0.02 | [−0.18, +0.13] | 0.07 | −31.1% | 0.90 | 0.8 |
| S3 equity | 2.6% | 8.1% | 0.32 | +0.04 | [−0.09, +0.17] | 0.91 | −29.6% | 0.92 | 1.6 |
| S4 commodity | 2.1% | 8.5% | 0.25 | −0.02 | [−0.18, +0.14] | 0.19 | −25.8% | 0.99 | 1.5 |
| S5 vote | 2.5% | 8.0% | 0.31 | +0.03 | [−0.05, +0.11] | 1.24 | −27.9% | 0.98 | 1.1 |

ΔSharpe by subperiod (strategy minus constant duration; benchmark Sharpe 0.44 / 0.50 / −0.40):

| Rule | 1993-2007 | 2008-2019 | 2020-2026 |
|---|---:|---:|---:|
| S1 trend | −0.02 | −0.06 | +0.19 |
| S2 carry | −0.12 | +0.03 | −0.08 |
| S3 equity | +0.04 | +0.02 | +0.11 |
| S4 commodity | −0.16 | +0.01 | +0.18 |
| S5 vote | −0.04 | +0.02 | +0.07 |

Cross-check on local ETFs, 2010-02 to 2026-11 (202 months, excess over the bill):

| Rule | IEF Sharpe (bench 0.18) | IEF ΔSharpe [95% CI] | TLT Sharpe (bench 0.12) | TLT ΔSharpe [95% CI] |
|---|---:|---|---:|---|
| S1 trend | 0.33 | +0.16 [−0.06, +0.34] | 0.25 | +0.13 [−0.07, +0.29] |
| S2 carry | 0.23 | +0.06 [−0.18, +0.27] | 0.20 | +0.08 [−0.16, +0.29] |
| S3 equity | 0.20 | +0.03 [−0.18, +0.25] | 0.15 | +0.02 [−0.20, +0.24] |
| S4 commodity | 0.28 | +0.10 [−0.13, +0.33] | 0.19 | +0.07 [−0.17, +0.30] |
| S5 vote | 0.29 | +0.11 [+0.04, +0.18] | 0.22 | +0.09 [+0.01, +0.17] |

How to read T1:
- **Not distinguishable from noise over 1993-2026.** Every 95% interval contains zero and the
  best overlay t-stat is 1.7 (trend). Only S3 equity is positive in all three subperiods, by
  +0.02 to +0.11.
- **Trend and the vote help where bonds lost money.** Both cut drawdowns modestly (−27% vs −33%),
  and their gains come mostly from 2020-2026, when yields rose.
- **Carry and commodity hurt in 1993-2007.**
- **The vote is the smoothest rule.** It has the lowest volatility and its ETF interval excludes
  zero over 2010+. That window is short and overlaps 2020-2026, so it is not independent
  confirmation. The IEF interval also depends on the bootstrap block: its lower bound is +0.008
  with i.i.d. resampling, +0.035 with mean block 12 and +0.043 with 24 (the overlay returns are
  slightly negatively autocorrelated).
- **The Baltussen-Martens-Penninga result does not reproduce here at a useful size.** Their 1.09
  Sharpe came from a six-country global portfolio. The US 10Y alone, with fixed-sign ±1 votes,
  delivers +0.03 to +0.06 of Sharpe.

### T2 Dollar

Spearman IC against the next 1-month and 3-month change of the broad dollar (t-stats use the
effective n = n/h):

| Signal | h | 1993-2007 IC (t) | 2008-2026 IC (t) | 1993-2026 IC (t) |
|---|---:|---|---|---|
| D1 dollar 6m trend | 1 | 0.02 (0.3) | 0.03 (0.4) | 0.03 (0.7) |
| D1 | 3 | −0.02 | −0.03 | −0.02 |
| D2 US 2Y 3m change | 1 | −0.01 | 0.04 | 0.01 |
| D2 | 3 | −0.13 (−1.0) | 0.01 | −0.05 |
| D3 US − foreign 3M rate | 1 | 0.13 (1.7) | −0.02 | 0.07 (1.3) |
| D3 | 3 | 0.15 (1.2) | −0.05 | 0.06 |
| D4 6m change of D3 | 1 / 3 | 0.00 / 0.02 | 0.01 / 0.01 | −0.01 / 0.00 |

**Nothing predicts the broad dollar** (before 2006 the series is the major-currency index DTWEXM,
so the 1993-2007 column is mostly a majors test). The only hint is D3: before 2008, a higher US rate
differential preceded dollar strength, as the forward-premium puzzle would suggest (t 1.7). That
hint disappears after 2008.

Dollar state (6-month change > 0) as a conditioning variable, mean next-month return:

| Asset | Window | Up-trend months | Down-trend months | Up | Down | Diff | Welch t |
|---|---|---:|---:|---:|---:|---:|---:|
| EEM | 2010+ | 124 | 78 | 0.69% | 0.25% | +0.45% | 0.6 |
| FXI | 2010+ | 124 | 78 | 0.53% | 0.02% | +0.51% | 0.5 |
| ASHR | 2013-11+ | 98 | 58 | 0.70% | 0.42% | +0.28% | 0.3 |
| EWH | 2010+ | 124 | 78 | 0.81% | 0.34% | +0.47% | 0.6 |
| GLD | 2010+ | 124 | 78 | 0.93% | 0.30% | +0.63% | 0.9 |
| SPY | 2010+ | 124 | 78 | 1.25% | 1.09% | +0.16% | 0.3 |
| US equity excess (Ken French) | 1993+ | 222 | 184 | 0.54% | 0.99% | −0.45% | −1.1 |

**The dollar state carries no next-month information.**
- Since 2010 the point estimates even have the "wrong" sign: EM, China, HK and gold did *better*
  after dollar up-trends.
- Over 1993+, US equities did 0.45%/month worse after up-trends, the textbook sign, at t −1.1.
- The dollar's role found in the previous round was contemporaneous: weekly betas of −0.9 for gold
  and large negative betas for EEM. It does not show up as a lead.

### T3 Rates volatility (RV10 = 21-day std of daily ΔDGS10, bp/day; labels 1996-01 to 2026-11)

| State | Outcome | Mean, high state | Mean, low state | Diff | Welch t |
|---|---|---:|---:|---:|---:|
| R1 RV10 high (77 of 370 months) | next-month equity excess | 0.66% | 0.75% | −0.08% | −0.1 |
| | next 3m equity excess | 2.38% | 2.18% | +0.20% | 0.1 |
| | next-month rebuilt-10Y excess | 0.17% | 0.14% | +0.03% | 0.1 |
| | next 3m BAA−10Y change | −11bp | +3bp | −14bp | −1.2 |
| | next-month realised equity vol | 21.8% | 15.1% | +6.7pp | 4.4 |
| | next-month HYG excess (2010+) | 0.52% | 0.30% | +0.23% | 0.3 |
| R2 VIX high (105 of 370) | next-month equity excess | 1.24% | 0.53% | +0.71% | 1.1 |
| | next 3m equity excess | 4.13% | 1.46% | +2.67% | 1.6 |
| | next 3m BAA−10Y change | −10bp | +4bp | −14bp | −1.5 |
| | next-month realised equity vol | 23.2% | 13.9% | +9.4pp | 6.8 |

2x2 of the two states, next-month outcomes:

| RV10 high | VIX high | Months | Equity excess | Realised equity vol | 10Y excess | ΔBAA−10Y |
|---|---|---:|---:|---:|---:|---:|
| no | no | 228 | 0.53% | 13.6% | 0.19% | +0.5bp |
| no | yes | 65 | 1.49% | 20.7% | −0.06% | −0.3bp |
| yes | no | 37 | 0.48% | 15.9% | −0.27% | −3.1bp |
| yes | yes | 40 | 0.83% | 27.3% | 0.57% | −0.4bp |

Regression of next-month log realised equity vol, with Newey-West t:
- log VIX alone: R² 0.497.
- Adding log RV10: coefficient 0.009 (t 0.13), R² unchanged.
- Adding current realised vol as well: RV10 t −0.29.
- Next-month returns: no regressor is significant.

How to read T3:
- **RV10 adds nothing to VIX** for future equity vol or returns, and neither state predicts
  returns.
- **High rates vol does mark higher future equity volatility,** but VIX already carries that
  information. Only half the RV10-high months are VIX-high months; the correlation of the logs is
  0.44 (1993+).
- **Rates vol is a label for rates-specific turbulence,** such as rates-only shocks (RV10 high, VIX
  low: 37 months). In those months bonds lost 0.27%/month on average, which is not significant.

### T4 Funding alerts (daily, 2018-04-03 to 2026-11-30)

The calendar filter matters:
- 77 of 177 days with SOFR − IORB > 5bp fell on calendar days (month end, first two business
  days, mid-month).
- So did 45 of 189 days with repo usage above $10bn.

Alert spells (alerts within 10 business days merged; "peak" is over the whole spell, calendar days
included):

| Rule | Spell | Days | Peak | Classification |
|---|---|---:|---:|---|
| F1 SOFR − IORB > 5bp | 2018-11-16 | 1 | 6bp | false alarm |
| F1 | 2018-12-06 to 2019-01-09 | 7 | 75bp | false alarm (year-end 2018) |
| F1 | 2019-03-20 to 2019-05-28 | 23 | 36bp | false alarm (reserve-scarcity build-up) |
| F1 | 2019-06-25 to 2019-07-26 | 16 | 24bp | false alarm (build-up) |
| F1 | 2019-08-13 | 1 | 6bp | false alarm |
| F1 | 2019-09-05 to 2019-10-24 | 22 | 315bp | **Sep 2019** |
| F1 | 2020-03-04 to 2020-03-17 | 3 | 44bp | **Mar 2020** |
| F1 | 2024-12-26 to 2024-12-27 | 2 | 13bp | false alarm (year-end) |
| F1 | 2025-10-16 to 2025-12-08 | 18 | 32bp | **Q4 2025** |
| F1 | 2025-12-26 to 2025-12-30 | 3 | 12bp | **Q4 2025** |
| F1 | 2026-02-18; 2026-10-27; 2026-11-25 to 11-27 | 1; 1; 2 | 8; 5; 8bp | 2026, no dated episode |
| F2 EFFR − IORB > 0 | 2019-03-20 to 2019-11-05 | 128 | 20bp | **Sep 2019** (fired six months early and stayed on) |
| F2 | 2020-03-17 to 2020-03-24 | 6 | 15bp | **Mar 2020** |
| F3 repo > $10bn | 2019-09-17 to 2020-06-29 | 138 | $153bn | **Sep 2019** (then Fed-initiated operations, not stress) |
| F3 | 2025-10-29; 2025-11-25 to 26; 2025-12-26 to 29 | 1; 2; 2 | $10-26bn | **Q4 2025** |
| F3 | 2026-11-27 | 1 | $23bn | 2026 (Friday after Thanksgiving, pre-month-end) |
| F4 month-end repo record | 2019-09-30; 2019-10-31 | 1; 1 | $64bn; $73bn | **Sep 2019** |
| F4 | 2019-11-29 | 1 | $88bn | false alarm (Fed operations) |
| F4 | 2025-06-30 | 1 | $11bn | false alarm |
| F4 | 2025-10-31; 2025-12-31 | 1; 1 | $50bn; $75bn | **Q4 2025** |
| F5 reserves 13w < −10% | 2019-01, 2019-06, 2020-07 to 09, 2022-04 to 07, 2025-09-26 | 4; 1; 8; 13; 1 | down 11-18% | false alarms (mostly TGA swings) |
| F5 | 2019-09-20; 2025-10-17 to 12-05 | 1; 8 | −11%; −15% | **Sep 2019**, **Q4 2025** |
| F6 CP − bill (5-day mean) > 50bp | 2018-04-03 to 04-12; 2022-06-23 to 07-08 | 8; 11 | 58; 60bp | false alarms |
| F6 | 2020-03-12 to 03-31 | 14 | 243bp | **Mar 2020** |

Summary by rule:

| Rule | Alert days | Spells | False-alarm spells | Episodes caught (of Sep 2019, Mar 2020, Mar 2023, Q4 2025) |
|---|---:|---:|---:|---|
| F1 SOFR − IORB > 5bp | 100 | 13 | 6 (+3 in 2026) | 3: Sep 2019, Mar 2020, Q4 2025 |
| F2 EFFR − IORB > 0 | 134 | 2 | 0 | 2: Sep 2019, Mar 2020 (none since 2021) |
| F3 repo > $10bn | 144 | 5 | 0 (+1 in 2026) | 2: Sep 2019, Q4 2025 |
| F4 month-end repo record | 6 | 6 | 2 | 2: Sep 2019, Q4 2025 |
| F5 reserves −10% / 13w | 36 | 7 | 5 | 2: Sep 2019, Q4 2025 |
| F6 CP − bill > 50bp | 33 | 3 | 2 | 1: Mar 2020 |

**No rule caught March 2023 (SVB).** That was a bank-solvency and deposit episode: the Fed's BTFP and
discount window absorbed it, and repo spreads stayed calm. These funding gauges are blind to
bank-credit stress.

Does an alert month say anything about the next month? (2018-05 to 2026-11, any alert: 35 of 102
months)

| Outcome | Alert month (same month) | Other months (same month) | Welch t, same month | Alert month (next month) | Other months (next month) | Welch t, next month |
|---|---:|---:|---:|---:|---:|---:|
| SPY excess | 0.73% | 1.15% | −0.4 | 0.43% | 1.28% | −0.8 |
| HYG excess | 0.21% | 0.11% | 0.2 | 0.10% | 0.17% | −0.1 |
| LQD excess | 0.71% | −0.36% | 2.1 | 0.49% | −0.24% | 1.4 |
| ΔBAA−10Y | +2.8bp | −1.9bp | 0.9 | +1.9bp | −1.5bp | 0.6 |

How to read T4:
- **The alerts are coincident or slightly leading for funding stress, and silent about returns.**
  The sample is short and dominated by two episodes, so nothing is distinguishable from noise.
- **The only |t| > 2 cell is the wrong way round for "stress".** LQD did better in alert months,
  because the Fed cut rates or bought assets in 2019 and 2020.
- **The calendar filter is not enough in the post-2025 regime.** Pressure now starts two or three
  sessions *before* month end: 2025-11-25/26, 2025-12-26/29 and 2026-11-25/27 all fired.
- **F2 is dead under IORB.** EFFR has not printed above IORB since 2021, even in Q4 2025: EFFR was
  −1bp to IORB on 2026-11-30.

### T5 Policy-stance labels (forward excess returns, annualised; t vs the other states uses n/h)

| Label, state | h | 1993-2007: 10Y | 1993-2007: equity | 2008-2026: 10Y | 2008-2026: equity |
|---|---:|---:|---:|---:|---:|
| P1 2Y−FF > +25bp (hikes priced) | 6 | 3.5% | 8.7% | 2.6% | 5.8% (t −1.5) |
| P1 neutral | 6 | 2.1% | 7.3% | −0.1% | 18.2% (t 1.4) |
| P1 < −25bp (cuts priced) | 6 | 1.9% | −1.0% | −1.2% | 14.1% |
| P1 hikes priced | 12 | 3.2% | 8.5% | 2.5% | 9.7% |
| P1 cuts priced | 12 | 4.2% | −5.7% | 0.4% | 10.9% |
| P2 real rate > 1% (restrictive) | 6 | 3.4% | 7.5% | 0.3% (n 23) | 16.3% |
| P2 0-1% (neutral) | 6 | −2.9% (n 14) | 6.6% | 2.9% | 11.4% |
| P2 < 0 (accommodative) | 6 | 3.4% | 4.1% | 1.0% | 10.6% |
| P2 restrictive | 12 | 3.7% | 5.8% | −0.4% | 14.9% |
| P2 accommodative | 12 | 1.8% | 5.8% | 0.6% | 12.4% |

How to read T5:
- **No cell reaches |t| = 2.**
- **Equity signs flip across subperiods.** "Cuts priced" was the worst equity state before 2008
  and among the best after. "Restrictive" was average before 2008 and the best after.
- **Bonds are the only consistent sign, and it is weak.** "Hikes priced" was followed by
  above-average bond excess returns in both subperiods (+3.5% and +2.6% a year), consistent with
  hikes being already priced. The t-stats are 0.4-0.9.
- **These stay labels.**

### T6 Inflation-regime label (target: sign of the forward 52-week weekly stock-bond correlation; 1994-01 to 2025-10, 382 months)

| Rule | Hit rate | Predicted positive | Correct | False positive | Missed positive | Mean forward corr, rule on / off | Rule switches |
|---|---:|---:|---:|---:|---:|---|---:|
| always "negative" (base rate) | 0.72 | 0 | | | 107 | | 0 |
| I1 core CPI > 3% | **0.80** | 57 | 44 | 13 | 63 | +0.17 / −0.23 | 10 |
| I2 headline > 3% | 0.69 | 110 | 50 | 60 | 57 | −0.05 / −0.21 | 25 |
| I3 core > 2.5% and rising | 0.73 | 54 | 29 | 25 | 78 | +0.01 / −0.20 | 29 |
| I4 headline > 2.5% and rising | 0.65 | 123 | 48 | 75 | 59 | −0.07 / −0.21 | 49 |
| I5 persistence (trailing 52w sign) | 0.76 | 112 | 63 | 49 | 44 | +0.10 / −0.28 | 15 |

Positive forward-correlation years: 1994-1996, part of 1997-1999 and 2005-2006, 2022-2023, and
part of 2021, 2024 and 2025. The forward sign switched 16 times in 32 years.

How to read T6:
- **Core CPI > 3% is the best simple rule.** It beats the base rate (0.80 vs 0.72) and persistence
  (0.76).
- **Its value is concentrated in one turn.** Over 1994-2020 the three are nearly tied (I1 0.82,
  persistence 0.81, always-negative 0.79); over 2021-2025 (58 months) I1 scores 0.71 against 0.47
  and 0.31. In 2021 the rule switched on in mid-year, while the
  trailing correlation was still negative all year. It therefore flagged the 2022-2023 positive
  regime 6-9 months earlier than persistence.
- **It misses the 1990s positive regime.** Core was 2.4-3.0% then, so the rule was mostly off; it
  is also wrong in 2024, when core was 3.5% but the forward correlation was mostly negative.
- **Effective sample is two or three regimes.** This is suggestive, not established.
- **Headline-based rules are worse than doing nothing.**

### T7 China / HK block (Spearman IC)

Next 1 month:

| Signal | CSI300 TR 2006-15 | CSI300 TR 2016-26 | CSI300 TR full (t) | Div TR full (t) | EWH 2010-15 | EWH 2016-26 | EWH full (t) |
|---|---:|---:|---|---|---:|---:|---|
| C1 −CGB 10Y level | 0.31 | −0.01 | 0.07 (1.1) | 0.09 (1.4) | 0.08 | −0.01 | −0.01 |
| C2 −CGB 10Y 6m change | 0.10 | −0.02 | 0.06 (1.0) | 0.08 (1.3) | 0.04 | −0.09 | −0.04 |
| C3 CN−US 10Y spread 6m change | 0.05 | **0.32** | **0.17 (2.7)** | 0.10 (1.5) | 0.23 | 0.14 | **0.16 (2.4)** |
| C4 CNY appreciation 6m | −0.09 | 0.01 | −0.04 | −0.05 | −0.04 | 0.00 | −0.01 |
| C5 7.85 − USDHKD | 0.07 | 0.09 | 0.12 (1.9) | 0.11 (1.8) | −0.07 | 0.10 | 0.07 (0.9) |
| C6 −FR007 20d 3m change | −0.01 | −0.01 | −0.01 | −0.02 | −0.02 | −0.13 | −0.07 |
| C7 −(1M HIBOR − 1M bill) | 0.19 | 0.01 | 0.06 (1.0) | 0.06 (1.0) | −0.17 | 0.00 | −0.05 |

Next 3 months (t uses n/3):

| Signal | CSI300 2006-15 | CSI300 2016-26 | CSI300 full (t) | Div full (t) | EWH 2016-26 | EWH full (t) |
|---|---:|---:|---|---|---:|---|
| C1 | 0.41 | 0.02 | 0.17 (1.5) | 0.19 (1.7) | 0.05 | 0.02 |
| C3 | −0.01 | 0.39 | 0.16 (1.4) | 0.05 | 0.14 | 0.20 (1.6) |
| C4 | −0.18 | −0.12 | −0.15 (−1.4) | −0.16 (−1.5) | −0.07 | −0.07 |
| C5 | 0.09 | 0.20 | 0.13 (1.2) | 0.16 (1.5) | 0.31 | 0.19 (1.6) |
| C6 | −0.07 | −0.20 | −0.11 (−1.0) | −0.15 (−1.3) | −0.18 | −0.11 |
| C7 | 0.32 | −0.04 | 0.13 (1.1) | 0.13 (1.2) | −0.01 | −0.05 |

Count of |t| > 2: 6 of 42 in 2006-2015, 4 of 42 in 2016-2026 and 2 of 42 full-sample. About 2 per
42 would be expected by luck.

How to read T7:
- **The CN−US spread is the only signal that survives full-sample,** for CSI 300 and for EWH. It
  is not independent of the previous probe: same data, nearly the same definition. For CSI 300 its
  strength is entirely 2016-2026 (0.05 in 2006-2015); for EWH it was positive in both halves (0.23 in
  2010-2015, 0.14 in 2016-2026). With 2 of 42 full-sample |t| > 2, one such cell is what chance
  alone delivers.
- **CGB level and HIBOR − bill worked only in 2006-2015,** when China's rate cycle was large. They
  are near zero since.
- **No support for the "China ease" story.**
  - CNY appreciation is followed by slightly *lower* returns.
  - Falling FR007 is followed by slightly lower returns at 3 months.
  - Both are noise-level.
- **The HKD distance to the weak side** has a positive but insignificant IC. A strong HKD was
  followed by higher returns, mostly at 3 months in 2016-2026.

### T8 Structure (weekly changes, 2010-01-08 to 2026-11-27, 831 weeks, 15 indicators)

- **Mean |corr| within the proposed blocks:**
  - US rates pressure: 0.40 (0.64 without RV10).
  - Funding/dollar stress: 0.09.
  - China/HK ease: 0.08.
  - Between blocks: 0.085.
- **Only the US rates block is internally coherent.** The other two "blocks" are no more correlated
  inside than across.
- **PCA:** four eigenvalues exceed the 95% permutation null (3.20, 1.84, 1.52, 1.18; null about
  1.28, 1.22, 1.18, 1.14). Together they explain 52%. Monthly changes give a similar spectrum
  (21%, 17%, 12%, 9%).
- **What the four components are:**
  - **PC1, US rates level** (21%): 2Y, 10Y, 10Y−3M, 2Y−EFFR, loadings 0.42-0.51; BAA−10Y −0.26.
  - **PC2, dollar / FX** (12%): broad dollar 0.60, USDCNY 0.54, BAA−10Y 0.34, USDHKD 0.31,
    CP−bill 0.25. The dollar's largest correlation is with USDCNY (0.51), not with any funding
    gauge (|corr| ≤ 0.10).
  - **PC3, money-market spreads** (10%): 1M HIBOR − bill 0.56 against USDHKD −0.51 (the peg
    mechanism), plus CP−bill 0.45.
  - **PC4, plumbing residue** (8%): reserves, FR007, RV10, EFFR−IORB. These series are close to
    uncorrelated with everything at weekly frequency (|corr| < 0.13).
- **The three proposed composites are nearly uncorrelated** (−0.12, 0.00, 0.15). That is because
  the funding and China blocks average unrelated series, not because three clean factors exist.
- **Inference: three scores is the wrong cut.** The data support:
  1. **US rates.** A coherent continuous score.
  2. **Dollar / FX.** Broad dollar plus CNY and HKD, as a continuous score or label.
  3. **Funding plumbing.** Event-driven, so alerts rather than a score.
  4. **China domestic rates.** CGB 10Y correlates 0.2 with US yields, more than with CNY (−0.07).
     A label.

  HK is mechanically split between the FX block (USDHKD) and the money-market block (HIBOR). That
  gives **two scores plus an alert block plus labels**, not three scores.

## 5. Alert and episode summary (T4 against the named episodes)

| Episode | F1 SOFR−IORB | F2 EFFR−IORB | F3 repo > $10bn | F4 month-end record | F5 reserves | F6 CP−bill | Lead? |
|---|---|---|---|---|---|---|---|
| Sep 2019 repo | yes, from 09-05 (spike 09-17) | yes, on since 2019-03-20 | yes, 09-17 (Fed ops began) | yes, 09-30 | 09-20 | no | F1 and F2 fired months earlier in 2019 H1, counted as false alarms under the rule |
| Mar 2020 | 03-04 | 03-17 | no (already on) | no | no | 03-12 | about coincident with the equity crash (SPY peak 02-19) |
| Mar 2023 SVB | no | no | no | no | no | no | blind |
| Oct-Dec 2025 | from 10-16 | no | 10-29 | 10-31, 12-31 | from 10-17 | no | coincident |
| 2026 | 02-18, 10-27, 11-25 to 27 | no | 11-27 | no | no | no | month-end leakage; no confirmed episode |

**False alarms:** 15 of 36 spells across all rules, 6 of 13 for F1, plus 4 unclassified 2026
spells. The best trade-off is F3 (0 false alarms, 2 of 4 episodes) and F1 (3 of 4, noisy).

## 6. What has support and what does not

**Some support (exploratory; noise not ruled out):**
- **Bond trend and the 4-signal vote for duration.**
  - They give positive but small Sharpe gains (+0.03 to +0.06) and shallower drawdowns.
  - The gain is concentrated in 2020-2026; the full-sample intervals include zero. The ETF
    interval for the vote excludes zero over 2010+.
  - Worth a holdout test because the prior from the literature is strong.
- **Core CPI > 3% as the inflation-regime label.** Hit rate 0.80 vs 0.72 base and 0.76 persistence.
  It led the 2022 turn, but the effective sample is two or three regimes.
- **The CN−US 10Y spread change for CSI 300 and EWH.** Next-month IC 0.17 / 0.16 (t 2.7 / 2.4).
  This is the same finding as the previous round, not new evidence.
- **Funding alerts F1 and F3 as coincident stress flags,** for repo-type episodes (2019, Q4 2025)
  but not bank-credit episodes (2023).
- **RV10 and VIX as volatility-forecasting labels.** High states precede higher realised equity vol
  (t 4-7). This is known vol clustering, and RV10 adds nothing beyond VIX.

**No support:**
- Curve carry and lagged commodity returns as stand-alone US duration signals. Both lose to
  constant duration in 1993-2007 and over the full sample.
- The lagged equity signal is positive in every subperiod but tiny (+0.04 Sharpe; interval
  −0.09 to +0.17).
- Any predictor of the broad dollar: own trend, Δ2Y, the rate differential and its change are all
  |t| < 1.7.
- The dollar state as a next-month conditioning variable for EM, China, HK, gold or US equities.
- Rates volatility as a return predictor for equities, credit or bonds.
- Funding alerts as predictors of next-month equity or credit returns.
- Policy-stance labels (2Y−FF, real rate) as return predictors. Equity signs flip across
  subperiods.
- Headline-CPI regime rules.
- China ease signals (CGB level and change, FR007, HIBOR, CNY) after 2015.
- The three-score structure (T8).

## 7. Proposed module spec (`rates_fx` module, revised by the evidence)

Inference, my design. Every threshold below is fixed now and would be frozen in preregistration.

| Sub-block | Inputs | Output | Type | Suggested id |
|---|---|---|---|---|
| R1 US rates and curve | DGS2, DGS10, DGS3MO, EFFR; 2Y−EFFR; 10Y 6m change; 10Y−3M | continuous score = mean of three ±1/0 votes: sign(2Y 3m change), 10Y 6m change beyond ±50bp, 2Y−EFFR beyond ±25bp; label easing / neutral / tightening | **score, label only** (the policy-path label has no return evidence) | `us_rates_pressure@1`, `policy_path_label@1` (P1) |
| R2 Duration tilt | rebuilt 10Y trend, 10Y−3M vs 60m mean, equity 12m vs 60m mean, oil 12m vs 60m mean | multiplier 1 + 0.5 × vote in [0.5, 1.5]; trend-only variant | **candidate position input** for Treasury ETF holders, only after the 1973-1992 holdout | `duration_tilt@1` (vote), `duration_trend@1` |
| R3 Rates volatility | 21d std of ΔDGS10 (bp/day), expanding 80th / 95th percentile from 1993 | normal / elevated / stress | label (VIX already carries the equity information) | `rates_vol_state@1` |
| F Dollar and FX | broad dollar 6m and 3m log change; USDCNY; USDHKD; USDJPY 2w change | up / down-trend label; alert at 3m > +4%; yen-appreciation alert | label and alerts (no lead found) | `dollar_state@1`, `fx_pressure@1` |
| D Funding plumbing | SOFR−IORB, repo usage RPONTTLD, month-end repo vs prior 12 month ends, reserves 13w change, CP−bill | event alerts; no score | alerts to the brief; never position inputs | `funding_alert_sofr_iorb@1` (F1), `funding_alert_repo@1` (F3), `funding_alert_monthend_repo@1` (F4) |
| G1 China rates | CGB 10Y level and 6m change, CN−US 10Y spread 6m change, FR007/DR007 20d | easing / neutral / tightening; CN−US spread as the only candidate signal | label; spread is a forward-test candidate (prior round's E4) | `cn_rates_state@1`, `cnus_spread_signal@1` |
| G2 Hong Kong peg | USDHKD distance to 7.85, 1M HIBOR − 1M bill, Aggregate Balance | normal / weak-side watch (≥ 7.835) / weak-side stress (≥ 7.845) | label and alert | `hk_peg_state@1` |
| X Inflation regime (export) | core CPI y/y (one-month lag), trailing 52w stock-bond correlation | "positive" if core > 3%, else "negative"; report persistence alongside | label for the equity and bond modules | `infl_regime@1` |

Dropped or demoted from the survey design:
- F2 (EFFR − IORB): dead since 2021.
- F5 (reserves −10% in 13 weeks): 5 of 7 spells false, mostly TGA swings. At most it becomes a
  slow reserve-scarcity label.
- F6 (CP − bill > 50bp): one hit in 8 years. Keep it as a dash-for-cash flag only.
- The China/HK "ease" composite and the funding/dollar composite: both average unrelated series.

## 8. Hypotheses worth preregistering

| # | Hypothesis | Holdout | Criterion (to be frozen) |
|---|---|---|---|
| H1 | `duration_tilt@1` (vote) improves on constant 10Y duration | 1973-1992, untouched. Rebuild the 10Y from DGS10 (1962+); slope from TB3MS (DGS3MO starts 1981); oil from WTISPLC lagged one month (DCOILWTICO starts 1986); equity from Ken French | overlay t > 1.5 and ΔSharpe > 0 in both 1973-1982 and 1983-1992 |
| H2 | `duration_trend@1` alone does the same | same holdout | same; H1 and H2 share the budget (2 trials) |
| H3 | `infl_regime@1` (core > 3%) beats persistence for the sign of the forward stock-bond correlation | 1973-1992 (core CPI from 1957; equity and bond holdout), plus forward recording | hit rate > persistence; note that 1973-1992 is mostly high-inflation, so the switch points (1991-1992) carry the test |
| H4 | The CN−US 10Y spread 6m change has positive next-month IC for CSI 300 TR | forward only, 2027-01 onward (all history is used) | IC > 0 over 24 months; joins the prior round's E4 |
| H5 | A refined F1 (also exclude the last 3 business days before month end) has fewer false alarms without missing episodes | forward recording plus Brier-scored quarterly forecast "SOFR − IORB > 10bp on a non-calendar day" in `ledger/forecasts/` | count of false-alarm spells per year |
| H6 | The US − foreign 3M rate differential predicts the broad dollar (forward-premium sign) | 1973-1992 (DTWEXM from 1973, OECD rates) | IC > 0 at 1 and 3 months |

Only H1 and H2 could ever feed positions. H3 to H6 are labels or forecasts.

## 9. Known limitations and unreachable data

Data limitations:
- **Vintages.** FRED current vintages are used. CPI revisions are small. Kim-Wright is a revised
  model output and appears only in the current state.
- **Rebuilt bond.** The rebuilt 10Y ignores the on-the-run / off-the-run difference and
  financing; it tracks IEF at 0.99 correlation.
- **Equity series.** Ken French data end 2026-09; SPY is spliced in for 2026-10 and 2026-11.
- **H.10 FX** is noon New York, not the onshore close or the fixing, and lags about a week.
- **OECD foreign short rates** are monthly averages with a two-month lag. The UK series ends
  2026-01 and Japan starts 2002.
- **T7 targets** are price-based total-return indices. There is no local 2800.HK: HK ETFs are absent
  from `data/market/hk/clean`, so EWH is the HK proxy.

Statistical limitations:
- **Short funding sample.** The 2018-2026 funding sample has 102 months and three or four
  episodes, so every alert statistic is anecdotal.
- **Overlap.** Forward 6/12-month returns (T5) and 52-week correlations (T6) overlap heavily. The
  t-stats use n/h. In a simulation with persistent signals and these sample sizes, n/h rejected a
  true null 1-5% of the time at a nominal 5%, so it is about right or conservative; T6 reports no
  t-stats, and its effective sample is the 16 sign switches.
- **Multiplicity.** With 33 variants and about 330 statistics, the handful of |t| > 2 cells is
  roughly what chance produces, except the T1 drawdown pattern and the T7 spread, which match
  priors.

Unreachable or not used:

| Wanted | Status | Source I would use |
|---|---|---|
| USDCNY fixing (fixing − spot) | ChinaMoney `CcprHisNew` returned HTTP 403 | CFETS via Tushare or AKShare, or a local daily scrape |
| CNH (CNH − CNY) | not on FRED | Tushare FX (`fx_daily` USDCNH), or HKMA / exchange data |
| DR007 history before 2017 | ChinaMoney FDR007 starts mid-2017 (FR007 used for T7) | ChinaMoney / Tushare `repo_daily` |
| 7-day reverse repo policy rate (for DR007 − policy rate) | not fetched | PBoC open-market announcements, Tushare |
| HIBOR vs 1M Term SOFR | Term SOFR is licensed (CME); 1M bill used instead | CME Term SOFR licence, or keep the bill proxy |
| MOVE | licensed (ICE); RV10 used instead | ICE licence |
| ACM term premium | not parsed (xls, no reader in .venv) | NY Fed xls, stored as vintages |
| OFR repo rates, NY Fed RDE | not used | OFR STFM API, NY Fed |
| Aggregate Balance history in tests | fetched (HKMA, 2002+); current state only, not tested | HKMA API (already reachable) |

## Current state (as printed by the script, data to 2026-11-30 / 12-02)

- **A policy:** 2Y 4.74 − EFFR 3.89 = +85bp, so tightening (hikes priced). The real policy rate is
  +1.31%: restrictive.
- **B curve:** 10Y 4.93, 6-month change +46bp, so neutral (threshold ±50bp). 10Y−3M is +61bp, real
  10Y 2.78 and Kim-Wright term premium 0.87 (label only).
- **C rates vol:** RV10 is 6.0bp/day, at the 67th percentile of 1993+ month ends: normal.
- **D funding** (2026-11-30): SOFR−IORB +13bp and repo usage $41.7bn, both on a calendar day. On
  non-calendar days, F1 fired 11-25 to 11-27 and F3 fired 11-27. Two active alerts make the label
  "stress" under the illustrative rule, but this is month-end leakage, not a confirmed episode.
  Reserves are $2.96tn (+1.3% over 13 weeks) and CP−bill is +5bp.
- **F dollar:** broad dollar +4.2% over 6 months and +4.3% over 3 months, an up-trend. The 3m > +4%
  alert is ON. USDJPY is 159.3.
- **G1 China:** CGB 10Y 1.584, 6-month change −12bp, so neutral. The CN−US spread is −335bp,
  USDCNY 6.664 (CNY +1.9% over 6 months), FR007 20d 1.41% and DR007 1.29%.
- **G2 HK:** USDHKD 7.8422, 78 pips from 7.85: weak-side watch. 1M HIBOR − bill is −57bp, and the
  Aggregate Balance HK$54.1bn.
- **Inflation regime:** the trailing 52w stock-bond correlation is −0.12, so negative and duration
  hedges equities. Core CPI is 2.57% (September 2026, the latest month with a year-ago value), falling, so I1 says negative (headline is 3.72%).
- **Duration tilt:** trend −1, carry +1, equity +1, commodity −1, so the vote is 0 and the
  multiplier 1.00x. Trend alone would be 0.50x.

## Audit corrections (2026-12-02)

An independent audit re-ran the script (output unchanged except item 1), checked every shift,
resample, reindex and rolling call, and ran two truncation tests: all inputs cut at six month ends
from 2005 to 2025 (no signal value on or before the cut changed), and inputs cut one business day
(seven days for H.10) before each month end. No month-end signal changed, with two expected
exceptions: the daily funding alerts, which are dated by data date by design (the monthly test
moves them +1 business day), and the T6 persistence benchmark, whose trailing correlation uses
market closes up to the month end (observable at the close; it moved by at most 0.01). Changes:

1. **Holdout:** the T3 "corr(log rv, log vix)" used the full sample from 1990, i.e. 1990-1992
   holdout data. Now 1993+: 0.429 → 0.439. No other statistic reads pre-1993 data.
2. **Wording:** the CN−US spread's "strength is entirely 2016-2026" holds for CSI 300 but not for
   EWH (0.23 in 2010-2015); "broad dollar" before 2006 is the major-currency index; the n/h t-stats
   were called "still optimistic", but simulation shows them about right or conservative; the run
   time is seconds, not two minutes, once the cache exists.
3. **Added context, no new statistics on new rules:** the split of the I1 hit rate before and after
   2021, and the bootstrap-block sensitivity of the IEF vote interval.

4. **CPI year-over-year alignment (found by a later audit of the risk-forecast probe, fixed
   2026-12-02):** FRED has no October 2025 CPI value, and the y/y was a positional 12-row shift
   on a series with that month dropped, so from November 2025 the "y/y" compared against 13
   months earlier. Now date-aligned. Current core CPI 2.87% → 2.57% and headline 4.08% → 3.72%
   (September 2026; the October 2026 y/y cannot be computed), real policy rate +1.01% → +1.31%.
   In T5 four months move between the neutral and restrictive real-rate states; no cell reaches
   |t| = 2 before or after. The I1 flag (core > 3%) does not flip in any month, so T6 is unchanged.

Checked and found correct: the rebuilt 10Y (within 1-2bp a month of exact cash-flow pricing for
±50-100bp moves; carry = coupon accrual; correlation 0.992 with IEF; daily and monthly versions
agree to 0.02%/yr), excess returns over the Ken French / DTB4WK bill, the stationary bootstrap
(paired resampling of strategy and benchmark, mean block 12, 95% interval), compounding,
annualisation, drawdowns (on excess returns) and turnover, positions applied to the month after
the signal, FRED units (RPONTTLD in billions, 41.7 on 2026-11-30; WRESBAL in millions, dated on
Wednesdays and used from Friday; SOFR / EFFR / IORB in percent; IOER → IORB splice on 2021-07-29),
the DTWEXM → DTWEXBGS log-change splice, OECD rates lagged two months, CPI lagged one month, the
expanding 80th percentiles (from 1993, strictly earlier observations), the calendar filter and
spell / false-alarm counts, and the PCA (standardised weekly changes on one aligned sample,
permutation null). The episode windows appear in the pre-written test list; whether that list
really predates the run cannot be checked (the note is untracked). The script fetches all of its
public inputs itself (FRED, Ken French, HKMA, ChinaMoney); nothing depends on code outside the repo.
