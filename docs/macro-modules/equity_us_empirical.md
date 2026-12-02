# US equity market-state module: empirical probe (2026-12-02)

Script: `notebooks/equity_us_module_probe.py` (run from the repo root: `.venv/bin/python notebooks/equity_us_module_probe.py <cache_dir>`; about 5 s). Tests the design in `equity_module.md` §8 on data.

## 1. Status and trial count

**Exploratory, not preregistered.** Nothing here may go into `ledger/experiments/`. The test list in §3 was written before any result was computed, and no threshold was changed after seeing results.

- Rule variants: **30** (L 19, V 3, B 6, C 2), each compared with one fixed comparator.
- Added after the first run (diagnostics, not rules): 7 pairwise comparisons of existing variants, 2 lag-1 reconciliation runs, per-year attribution of 4 differences, Zweig-EMA checks for 2020/2025.
- Changes after the first run: bootstrap draws went from 1,000 to 2,000 to resolve small p-values, and FRED timing was tightened to "latest value dated strictly before the session". No rule, threshold or sample changed. Sharpe ratios moved by at most 0.01.
- Six descriptive state-label tables (forward outcomes by state). These are not trading rules.
- Cumulative count for DSR in this research line: about 90 trials in earlier rounds (`global-macro`) + 30 here, so about **120**.
- Holdout: no data dated before 1985-01-01 is loaded. The 1926–1984 French daily file is untouched and stays reserved.

## 2. Data and point-in-time handling

| Input | Source | Span used | Timing |
|---|---|---|---|
| US market total return | Ken French daily Mkt-RF + RF (CRSP value-weighted) | 1985-01-02 to 2026-09-30 | close t |
| Splice after French end | local `SPY.US` adj_close (`data/market/us/clean/daily.parquet`), no imprecise rows | 2026-10-01 to 2026-11-27 | close t; corr(French, SPY daily) = 0.995 over 4,210 overlapping sessions |
| Cash | French daily RF; DGS3MO / 252 after the French end | | |
| VIX, VIX3M | FRED VIXCLS (1990–), VXVCLS (2007-12–) | | value dated d usable at the first session after d |
| Credit | FRED BAA10Y (1986–) | | same; 63-session change |
| Breadth | local constituents: common stocks (`instruments.security_type = 'Common Stock'`), ranked by `market_cap` at each month-end session among rows that are tradable and have no price/adjustment flag; top 500 apply from the next session to the next month-end; keyed by `instrument_id` (audit fix) | 2010-01 (ranking) / 2010-10 (first 200d value) to 2026-11-27 | close t |

- Execution: a decision at close t is traded at the close of t+1 (held weight = decision lagged two sessions). Cost 10 bp one-way per unit of weight.
- Breadth: % of universe members with adjusted close above their own 200-session SMA (at least 190 valid closes, rows flagged `price_imprecise` / `adj_imprecise` set to missing). Members without a valid close or SMA that day are left out of numerator and denominator; the day is dropped if fewer than 400 are valid. Valid members per day: min 481, median 493. Adjusted closes are back-adjusted, but the ratio close/SMA within a window depends only on returns up to t, so later adjustments do not leak information.
- Advancers/decliners for Zweig: members with a positive or negative daily return.
- Vol targeting: realized vol = standard deviation of daily log returns over 60 (or 20) sessions × √252. The target is either a **fixed 12%** or the **expanding median of 60-day vol since 1985** (at least 252 days). Weight = min(1, target/vol). The position moves only when the target differs from the held weight by more than 0.10.
- No z-scores or percentiles over the full sample. Thresholds come from `equity_module.md` §8 or `us_regime@1` and were fixed in advance.
- Two Sharpe ratios are reported: daily (excess returns × √252, the basis for all bootstraps) and monthly (compounded monthly excess returns × √12, comparable with the earlier probe). The daily Sharpe is systematically lower (buy-and-hold 0.51 vs 0.59) because daily returns have fatter tails and negative short-horizon autocorrelation.

## 3. Pre-written test list (written before any result was computed)

Common conventions for every rule:
- Market = Ken French daily US market (CRSP value-weighted, total return, Mkt-RF + RF), spliced with local SPY adjusted closes after the last French date. Cash earns RF (French daily RF; after its end, DGS3MO / 252).
- Signal at close t uses data known at close t (FRED daily values dated t are usable from t+1). Trade at the next session's close, so the weight from a decision at t earns returns from t+2. Cost 10 bp one-way per unit of weight traded.
- Sharpe on daily excess returns (x sqrt 252). Max drawdown on total-return wealth. Turnover = sum |dw| per year. Signals = number of weight changes; whipsaw = a weight change reversed within 21 sessions.
- Inference: circular block bootstrap (63-session blocks, 1000 draws, fixed seed) of the Sharpe difference vs the stated comparator on the variant's own sample, plus the same per subperiod 1993-2004, 2005-2015, 2016-2026.
- Holdout: nothing before 1985-01-01 is loaded; expanding windows start 1985-01.

Long sample L, 1993-01-04 to latest:

| id | rule | comparator |
|---|---|---|
| L01 | buy and hold | — |
| L02 | 10-month SMA on month-end TR index, monthly, 0/1 (`sma10m`) | L01 |
| L03 | 200-day SMA, no band, checked daily | L01 |
| L04 | 200-day SMA, ±1% hysteresis band, checked daily (`ma200_d`) | L01 |
| L05 | same, checked weekly (last session of week) | L01 |
| L06 | same, checked monthly (month-end) | L01 |
| L07 | `sma10m` with risk-off weight 0.5 instead of 0 | L02 |
| L08 | vol target alone: 12% fixed target, 60-day realized vol, cap 1, rebalance when the target moves > 0.10 | L01 |
| L09 | same with 20-day realized vol | L01 |
| L10 | vol target alone, target = expanding median of 60-day vol since 1985 | L01 |
| L11 | `sma10m` x vol target (12%, 60d) | L02 |
| L12 | `sma10m` x vol target (expanding) | L02 |
| L13 | `sma10m` (risk-off 0.5) x vol target (12%, 60d) | L02 |
| L14 | `ma200_d` x vol target (12%, 60d) | L04 |
| L15 | `sma10m` x 0.5 while VIX panic alert (enter VIX >= 30, stay while >= 25; existing `us_regime@1` definition) | L02 |
| L16 | `sma10m`, credit confirmation: exit only if trend down AND BAA10Y 63-session change > 0 (month-end) | L02 |
| L17 | `sma10m`, credit vote: exposure = mean(trend up, BAA10Y 63-session change <= 0) (month-end) | L02 |
| L18 | `sma10m` + existing override: drawdown from running high >= 20% or VIX >= 30 -> exposure 1 while it holds | L02 |
| L19 | `ma200_d` + same override (= `us_exposure@1` without the HY rule) | L04 |

VIX term-structure sample V, 2008-01-02 onward (VIX3M starts 2007-12):

| id | rule | comparator |
|---|---|---|
| V01 | `sma10m` x 0.5 while VIX/VIX3M > 1 | L02 |
| V02 | `sma10m` + re-entry: after the trend exit, if VIX/VIX3M was > 1 and then falls below 0.9, exposure 1 until the next month-end evaluation | L02 |
| V03 | `ma200_d` + the same re-entry | L04 |

Breadth sample B, 2011-01-03 onward (local constituents; point-in-time top 500 common stocks by market cap at each month-end, effective next session):

| id | rule | comparator |
|---|---|---|
| B01 | breadth alone: 1 if % of universe above own 200-day SMA >= 50%, else 0, weekly | L01 |
| B02 | `sma10m` x 0.5 while % above 200d < 50% (weekly) | L02 |
| B03 | `sma10m` x 0.5 while divergence alert (index within 5% of its 252-day high and % above 200d < 50%), daily | L02 |
| B04 | buy and hold x 0.5 while divergence alert | L01 |
| B05 | `sma10m` + Zweig thrust re-entry (10-day EMA of adv/(adv+dec) from < 0.40 to > 0.615 within 10 sessions): exposure 1 until next month-end | L02 |
| B06 | `ma200_d` + Zweig thrust re-entry | L04 |

Combined candidates:

| id | rule | comparator |
|---|---|---|
| C01 | `sma10m` x vol target (12%, 60d) + V02 re-entry (2008+) | L02 |
| C02 | `sma10m` x vol target (12%, 60d) x 0.5 while divergence alert (2011+) | L02 |

Total rule variants: **30** (L 19, V 3, B 6, C 2). Baselines re-run on shorter samples are not new variants.

Descriptive state-label tables (not rules): forward 21-session excess return and forward 21-session realized vol by state for trend (up/down), VIX level (<15, 15-20, 20-30, >=30), VIX/VIX3M (<0.9, 0.9-1, >1), BAA10Y 63-session change (<0, 0-0.5, >0.5 pp), breadth % above 200d (<20, 20-50, 50-70, >70).

Event table: March 2020 (2020-02-19 to 2020-06-30), 2022 (2022-01-03 to 2022-12-30), August 2024 (2024-07-16 to 2024-09-30), April 2025 (2025-02-19 to 2025-06-30), November 2026 (2026-10-06 to latest). For each key rule: episode return, buy-and-hold return, minimum exposure, first cut date, date back to full exposure.

Valuation (item 6): Shiller `ie_data.xls` needs `xlrd`/`openpyxl`, which may not be installed in `.venv`, so valuation is listed as a gap and not tested. (Checked afterwards: neither is installed.)

## 4. Results

### 4.1 Performance, net of 10 bp one-way

| id | rule | from | ann ret % | vol % | Sharpe (daily) | Sharpe (monthly) | max DD % | avg expo | turnover/yr | trades | whipsaws | cost %/yr |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| L01 | buy & hold | 1993 | 10.8 | 18.5 | 0.51 | 0.59 | −54.6 | 1.00 | 0 | 0 | 0 | 0 |
| L02 | sma10m (10-month SMA, monthly) | 1993 | 9.4 | 12.7 | 0.58 | 0.65 | −24.9 | 0.77 | 1.48 | 50 | 13 | 0.15 |
| L03 | 200d no band, daily | 1993 | 8.4 | 11.9 | 0.53 | 0.56 | −24.2 | 0.77 | 6.29 | 213 | 162 | 0.63 |
| L04 | 200d ±1%, daily (`ma200_d`) | 1993 | 8.8 | 12.0 | 0.56 | 0.58 | −26.0 | 0.77 | 2.86 | 97 | 53 | 0.29 |
| L05 | 200d ±1%, weekly | 1993 | 8.9 | 12.2 | 0.56 | 0.59 | −25.6 | 0.77 | 1.92 | 65 | 22 | 0.19 |
| L06 | 200d ±1%, monthly | 1993 | 10.9 | 12.7 | **0.68** | **0.79** | −20.8 | 0.78 | 0.83 | 28 | 2 | 0.08 |
| L07 | sma10m, risk-off 0.5 | 1993 | 10.3 | 14.3 | 0.58 | 0.67 | −35.3 | 0.89 | 0.74 | 50 | 13 | 0.07 |
| L08 | vol target 12% (60d) alone | 1993 | 8.9 | 12.0 | 0.57 | 0.63 | −31.7 | 0.79 | 0.57 | 160 | 8 | 0.06 |
| L09 | vol target 12% (20d) alone | 1993 | 8.7 | 11.7 | 0.56 | 0.61 | −37.2 | 0.80 | 1.81 | 443 | 159 | 0.18 |
| L10 | vol target expanding (60d) alone | 1993 | 9.0 | 12.2 | 0.57 | 0.63 | −33.1 | 0.80 | 0.56 | 157 | 10 | 0.06 |
| L11 | sma10m × vol12 | 1993 | 8.0 | 10.2 | 0.56 | 0.63 | −18.6 | 0.66 | 1.43 | 172 | 21 | 0.14 |
| L12 | sma10m × vol-expanding | 1993 | 8.2 | 10.5 | 0.57 | 0.64 | −19.5 | 0.68 | 1.45 | 173 | 26 | 0.15 |
| L13 | sma10m(0.5) × vol12 | 1993 | 8.4 | 10.7 | 0.58 | 0.65 | −21.4 | 0.73 | 0.98 | 183 | 22 | 0.10 |
| L14 | ma200_d × vol12 | 1993 | 7.6 | 9.8 | 0.54 | 0.57 | −16.4 | 0.66 | 2.36 | 205 | 69 | 0.24 |
| L15 | sma10m × 0.5 if VIX panic | 1993 | 8.4 | 12.0 | 0.53 | 0.59 | −25.0 | 0.75 | 1.96 | 92 | 31 | 0.20 |
| L16 | sma10m, credit confirms exit | 1993 | 10.2 | 14.0 | 0.59 | 0.66 | −28.9 | 0.84 | 1.42 | 48 | 10 | 0.14 |
| L17 | sma10m + credit vote | 1993 | 8.4 | 10.9 | 0.56 | 0.64 | −19.2 | 0.68 | 2.13 | 130 | 25 | 0.21 |
| L18 | sma10m + override (DD ≥ 20% or VIX ≥ 30) | 1993 | 9.7 | 17.3 | 0.48 | 0.56 | **−47.1** | 0.89 | 3.07 | 104 | 69 | 0.31 |
| L19 | ma200_d + override (`us_exposure@1` without HY) | 1993 | 9.5 | 17.0 | 0.47 | 0.53 | **−54.1** | 0.89 | 4.81 | 163 | 124 | 0.48 |
| V01 | sma10m × 0.5 if VIX/VIX3M > 1 | 2008 | 7.2 | 11.9 | 0.52 | 0.57 | −21.5 | 0.75 | 5.43 | 181 | 124 | 0.54 |
| V02 | sma10m + VIX-TS re-entry | 2008 | 10.6 | 13.3 | **0.71** | **0.82** | −21.8 | 0.81 | 2.22 | 42 | 17 | 0.22 |
| V03 | ma200_d + VIX-TS re-entry | 2008 | 10.8 | 12.5 | **0.77** | **0.82** | −22.2 | 0.80 | 3.55 | 67 | 39 | 0.35 |
| B01 | breadth ≥ 50% alone, weekly | 2011 | 9.2 | 12.8 | 0.63 | 0.64 | −25.6 | 0.85 | 3.09 | 49 | 29 | 0.31 |
| B02 | sma10m × 0.5 if breadth < 50% | 2011 | 8.0 | 12.5 | 0.55 | 0.61 | −21.6 | 0.82 | 1.98 | 48 | 19 | 0.20 |
| B03 | sma10m × 0.5 if divergence | 2011 | 9.0 | 13.0 | 0.60 | 0.70 | −22.0 | 0.83 | 2.02 | 42 | 22 | 0.20 |
| B04 | buy & hold × 0.5 if divergence | 2011 | 13.5 | 17.6 | 0.72 | 0.84 | −34.2 | 1.00 | 0.76 | 24 | 21 | 0.08 |
| B05 | sma10m + Zweig thrust re-entry | 2011 | 9.1 | 13.6 | 0.59 | 0.67 | −23.0 | 0.87 | 2.39 | 38 | 20 | 0.24 |
| B06 | ma200_d + Zweig thrust re-entry | 2011 | 8.9 | 12.7 | 0.61 | 0.63 | −22.6 | 0.85 | 3.59 | 57 | 34 | 0.36 |
| C01 | sma10m × vol12 + VIX-TS re-entry | 2008 | 7.9 | 10.6 | 0.64 | 0.72 | −17.8 | 0.67 | 1.89 | 129 | 22 | 0.19 |
| C02 | sma10m × vol12 × 0.5 if divergence | 2011 | 7.3 | 10.8 | 0.56 | 0.63 | −18.6 | 0.72 | 1.92 | 114 | 26 | 0.19 |

For reference on the shorter samples (daily Sharpe): from 2008, buy-and-hold ≈ 0.55, sma10m 0.59, ma200_d 0.67. From 2011, buy-and-hold 0.72, sma10m 0.60, ma200_d 0.67, max DD −34% / −22% / −22%.

### 4.2 Sharpe difference vs comparator (daily, 95% circular block bootstrap, 63-session blocks, 2,000 draws)

| id | vs | comparator Sharpe | ΔSharpe | 95% CI | P(Δ ≤ 0) | verdict |
|---|---|---:|---:|---|---:|---|
| L02 sma10m | L01 | 0.51 | +0.06 | [−0.18, +0.32] | 0.33 | noise on Sharpe; max DD −25% vs −55% |
| L03 200d no band | L01 | 0.51 | +0.02 | [−0.25, +0.28] | 0.47 | noise |
| L04 200d ±1% daily | L01 | 0.51 | +0.04 | [−0.23, +0.31] | 0.38 | noise |
| L05 200d ±1% weekly | L01 | 0.51 | +0.05 | [−0.22, +0.31] | 0.38 | noise |
| L06 200d ±1% monthly | L01 | 0.51 | +0.17 | [−0.07, +0.42] | 0.09 | suggestive, not significant |
| L07 risk-off 0.5 | L02 | 0.58 | +0.01 | [−0.15, +0.15] | 0.44 | noise; max DD worse (−35%) |
| L08 vol12 60d | L01 | 0.51 | +0.05 | [−0.06, +0.18] | 0.20 | noise |
| L09 vol12 20d | L01 | 0.51 | +0.05 | [−0.08, +0.18] | 0.26 | noise |
| L10 vol expanding | L01 | 0.51 | +0.05 | [−0.06, +0.17] | 0.21 | noise |
| L11 sma10m × vol12 | L02 | 0.58 | −0.01 | [−0.08, +0.06] | 0.63 | no gain; lower vol and max DD |
| L12 sma10m × vol-exp | L02 | 0.58 | −0.00 | [−0.07, +0.06] | 0.55 | no gain |
| L13 sma10m(0.5) × vol12 | L02 | 0.58 | +0.00 | [−0.13, +0.12] | 0.48 | no gain |
| L14 ma200_d × vol12 | L04 | 0.56 | −0.01 | [−0.10, +0.08] | 0.63 | no gain |
| L15 VIX-panic cut | L02 | 0.58 | −0.05 | [−0.11, +0.01] | 0.96 | hurts (significant in 2016–2026) |
| L16 credit confirm | L02 | 0.58 | +0.01 | [−0.12, +0.15] | 0.43 | noise; max DD worse |
| L17 credit vote | L02 | 0.58 | −0.01 | [−0.15, +0.11] | 0.60 | noise |
| L18 DD/VIX override | L02 | 0.58 | −0.10 | [−0.32, +0.12] | 0.78 | worse; max DD −47% |
| L19 `us_exposure@1`-like | L04 | 0.56 | −0.08 | [−0.32, +0.14] | 0.75 | worse; max DD −54% |
| V01 VIX-TS cut | L02 | 0.59 | −0.07 | [−0.14, +0.01] | 0.96 | hurts |
| **V02 VIX-TS re-entry** | L02 | 0.59 | **+0.13** | **[+0.04, +0.23]** | <0.001 | only addition that clears zero |
| **V03 VIX-TS re-entry on 200d** | L04 | 0.67 | **+0.10** | **[+0.02, +0.20]** | <0.001 | same idea, same sign |
| B01 breadth alone | L01 | 0.72 | −0.09 | [−0.39, +0.20] | 0.74 | noise, lower |
| B02 breadth cut | L02 | 0.60 | −0.05 | [−0.11, +0.01] | 0.95 | hurts slightly |
| B03 divergence cut | L02 | 0.60 | +0.00 | [−0.02, +0.03] | 0.54 | no effect (alert on 28 days) |
| B04 divergence cut on B&H | L01 | 0.72 | −0.00 | [−0.02, +0.02] | 0.58 | no effect |
| B05 Zweig re-entry | L02 | 0.60 | −0.01 | [−0.16, +0.13] | 0.54 | noise |
| B06 Zweig re-entry on 200d | L04 | 0.67 | −0.06 | [−0.23, +0.07] | 0.77 | noise |
| C01 sma10m × vol12 + VIX-TS | L02 | 0.59 | +0.05 | [−0.06, +0.16] | 0.21 | not significant |
| C02 sma10m × vol12 × divergence | L02 | 0.60 | −0.04 | [−0.14, +0.06] | 0.81 | noise |

Extra comparisons between existing variants (added after the run, so read them as diagnostics):

| comparison | sample | ΔSharpe | 95% CI | P(Δ ≤ 0) |
|---|---|---:|---|---:|
| L06 (200d ±1% monthly) vs L02 (sma10m) | 1993– | +0.11 | [+0.01, +0.22] | 0.015 |
| L06 (monthly check) vs L04 (daily check) | 1993– | +0.13 | [−0.03, +0.29] | 0.05 |
| L05 (weekly check) vs L04 (daily check) | 1993– | +0.00 | [−0.13, +0.13] | 0.48 |
| L11 (sma10m × vol12) vs L01 | 1993– | +0.05 | [−0.20, +0.32] | 0.37 |
| V02 vs L01 | 2008– | +0.16 | [−0.18, +0.52] | 0.20 |
| V03 vs L01 | 2008– | +0.22 | [−0.12, +0.55] | 0.11 |
| C01 vs L01 | 2008– | +0.09 | [−0.27, +0.44] | 0.35 |

Reconciliation with the earlier probe (sma10m monthly Sharpe 0.76 vs 0.60 for buy-and-hold): the same rule computed from daily-compounded French data, month-end trade, no costs, 1993-01 to 2026-09, gives **0.72** vs 0.60. Adding costs and Oct–Nov 2026 gives 0.69, and adding the one-session execution lag gives 0.65 (daily Sharpe 0.58). The 10-month rule's Sharpe edge is therefore sensitive to small details of data and execution. Its drawdown benefit is not.

### 4.3 Subperiods (ΔSharpe vs comparator, 95% CI)

| id | 1993–2004 | 2005–2015 (V: 2008–, B: 2011–) | 2016–2026 |
|---|---|---|---|
| L02 vs B&H | +0.13 [−0.24, +0.54] | +0.14 [−0.36, +0.64] | −0.09 [−0.53, +0.31] |
| L04 vs B&H | +0.08 [−0.37, +0.52] | +0.08 [−0.46, +0.61] | −0.05 [−0.39, +0.23] |
| L06 vs B&H | +0.24 [−0.12, +0.66] | +0.17 [−0.30, +0.66] | +0.09 [−0.30, +0.44] |
| L08 vs B&H | +0.06 [−0.09, +0.21] | +0.10 [−0.17, +0.33] | −0.01 [−0.20, +0.15] |
| L11 vs L02 | +0.02 [−0.11, +0.14] | +0.00 [−0.13, +0.12] | −0.06 [−0.17, +0.07] |
| L15 vs L02 | −0.01 [−0.13, +0.10] | −0.00 [−0.09, +0.08] | **−0.14 [−0.24, −0.05]** |
| L16 vs L02 | +0.05 [−0.15, +0.23] | +0.03 [−0.22, +0.29] | −0.04 [−0.26, +0.18] |
| L17 vs L02 | +0.03 [−0.20, +0.24] | +0.02 [−0.22, +0.27] | −0.09 [−0.28, +0.09] |
| L18 vs L02 | −0.13 [−0.51, +0.19] | −0.17 [−0.64, +0.30] | +0.02 [−0.30, +0.35] |
| L19 vs L04 | −0.16 [−0.51, +0.16] | −0.16 [−0.63, +0.34] | +0.10 [−0.13, +0.38] |
| V01 vs L02 | | −0.06 [−0.20, +0.09] | −0.07 [−0.16, +0.01] |
| V02 vs L02 | | +0.06 [−0.02, +0.17] | **+0.18 [+0.04, +0.34]** |
| V03 vs L04 | | +0.05 [−0.04, +0.15] | **+0.14 [+0.03, +0.27]** |
| B02 vs L02 | | −0.11 [−0.25, −0.01] | −0.02 [−0.09, +0.05] |
| B03 vs L02 | | +0.01 [−0.03, +0.09] | −0.01 [−0.03, +0.01] |
| B05 vs L02 | | −0.08 [−0.40, +0.21] | +0.02 [−0.13, +0.18] |
| C01 vs L02 | | +0.03 [−0.12, +0.17] | +0.06 [−0.09, +0.24] |

Max drawdown by subperiod, sma10m vs buy-and-hold: −25% vs −49% (1993–2004), −22% vs −55% (2005–2015), −22% vs −34% (2016–2026). The drawdown reduction holds in every subperiod. The Sharpe gain does not hold in 2016–2026.

Where the VIX-TS re-entry gain comes from (V02 − L02 excess return, % per year): 2011 +2.6, 2012 +1.4, 2015 +3.9, 2016 +8.3, 2019 +1.1, 2020 +6.9, 2022 +7.7, 2025 −0.6, 2026 +4.7, 2008 −0.4, other years 0. It is spread over about 8 post-crash episodes, not one. Over the same years, the existing override (L18 − L02) was −24.0 in 2008, then +9.8, +16.7, +18.6 and +7.4 in 2009, 2010, 2022 and 2025.

### 4.4 State labels: forward 21-session outcomes (descriptive; overlapping windows, no t-statistics)

| label | state | share of days | fwd 21d excess return (ann.) | fwd 21d realized vol | P(fwd 21d < 0) |
|---|---|---:|---:|---:|---:|
| trend sma10m (1993–) | up | 77% | 8.8% | 13.6% | 0.35 |
| | down | 23% | 4.7% | 23.2% | 0.40 |
| VIX (1993–) | < 15 | 33% | 7.0% | 10.3% | 0.35 |
| | 15–20 | 29% | 4.7% | 13.7% | 0.37 |
| | 20–30 | 29% | 6.5% | 19.5% | 0.40 |
| | ≥ 30 | 8% | 26.7% | 32.2% | 0.29 |
| VIX/VIX3M (2008–) | < 0.9 | 55% | 6.7% | 12.7% | 0.37 |
| | 0.9–1 | 35% | 12.0% | 18.4% | 0.32 |
| | > 1 | 10% | 16.1% | 32.7% | 0.34 |
| BAA10Y 63d change (1993–) | < 0 | 58% | 8.3% | 13.8% | 0.38 |
| | 0–0.5 pp | 36% | 4.4% | 16.5% | 0.36 |
| | > 0.5 pp | 6% | 23.4% | 30.7% | 0.31 |
| breadth % > 200d (2011–) | < 20 | 1.5% | 103% (61 days, mostly 2020) | 34.4% | 0.02 |
| | 20–50 | 13% | 13.8% | 24.1% | 0.38 |
| | 50–70 | 31% | 13.4% | 14.9% | 0.30 |
| | > 70 | 55% | 6.8% | 12.5% | 0.36 |
| divergence alert (2011–) | on | 0.7% (28 days) | −39.6% | 17.0% | 0.61 |

How to read it: every stress label (VIX ≥ 30, backwardation, credit widening > 0.5 pp, breadth < 20%) predicts **much higher forward volatility** (2–3× calm levels) and **higher, not lower, average forward returns**. Stress labels are therefore useful for vol and risk descriptions and as re-entry context. As "cut" signals they point the wrong way, which is why L15, V01 and B02 lose. Trend-down is the only state in which forward returns are lower *and* vol higher, and that is the source of the trend rule's benefit.

Breadth check against outside figures (2026, S&P 500 % above 200d): local top-500 47.6% on 09-30 (outside 41%), 56.3% on 10-06 (47%), 58.7% on 11-17 (56%), 56.8% on 11-25 (58% on 11-25). Same direction, but the local proxy reads several points higher at the October peak.

## 5. Episode table

Returns over each window (%, net of costs). Held exposure changes one session after the decision.

| episode (window) | B&H | L02 sma10m | L04 200d daily | L06 200d monthly | L11 sma10m×vol | L18 +override | L19 `@1`-like | V02 +VIX-TS | V03 | B05 +Zweig | C01 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Mar 2020 (02-19 to 06-30) | −6.3 | −6.6 | −18.1 | −6.6 | −8.0 | −8.7 | −12.1 | **−0.1** | −13.0 | −6.6 | −6.7 |
| 2022 (01-03 to 12-30) | −20.0 | −10.4 | −12.5 | −8.6 | −5.9 | +6.5 | +9.5 | −3.4 | −3.1 | −16.3 | −2.9 |
| Aug 2024 (07-16 to 09-30) | +2.4 | +2.4 | +2.4 | +2.4 | +1.1 | +2.4 | +2.4 | +2.4 | +2.4 | +2.4 | +1.1 |
| Apr 2025 (02-19 to 06-30) | +1.3 | −3.8 | −6.5 | −3.8 | −5.1 | +2.9 | +0.1 | −4.5 | −6.5 | −3.8 | −5.3 |
| Nov 2026 (10-06 to 11-27) | −6.0 | −6.0 | −11.0 | −6.0 | −6.5 | −6.0 | −11.5 | −6.0 | −11.0 | −6.0 | −6.5 |

Timing (dates when the held position changed):

- **Mar 2020**: sma10m out 03-03 (February month-end decision), back 06-02. The daily 200d rule exited 03-02, re-entered 03-04 and then exited again (whipsaw, −18%). VIX-TS re-entry brought V02 back on **05-13**, three weeks before the trend. The existing override kept L18 fully invested through the crash because VIX ≥ 30 and DD ≥ 20% held. It was cut on 05-13 when both conditions cleared and the trend was still down, and was back on 05-15. In the top-500 universe the Zweig thrust **did not fire**: the 10-day EMA went from 0.27 on 03-12 to 0.66 only by 06-08.
- **2022** (slow bear): every trend rule helped (−10% vs −20%), and trend × vol helped more (−6%). The VIX/VIX3M re-entry on 03-23 caught the March rally, then the month-end evaluation took it back out (−3.4%). The override rules were the best performers in 2022 (+6.5% / +9.5%) because VIX ≥ 30 coincided with local lows. The Zweig thrust fired 07-28, so B05 re-entered 08-01 and lost in Aug–Sep (−16%).
- **Aug 2024**: no trend rule exited. The TR index never closed 1% below its 200d average and VIX/VIX3M was > 1 on only 9 days in 2024. Only vol targeting reacted (0.79 from 08-07), at a cost of about 1.3 pp. A Zweig thrust fired on 08-15 but nothing was out of the market.
- **Apr 2025**: sma10m out 04-02 (March month-end), back 06-03 (−3.8% vs +1.3%). The daily 200d rule exited 03-12, came back 03-27 and exited again. Override rules were best: L18 back on 04-08 (VIX ≥ 30), +2.9%. V02 came back on 05-20, before the trend but after most of the rebound. The Zweig thrust did not fire in the top-500 universe (EMA 0.365 on 04-08, 0.654 only by 05-02, more than 10 sessions apart), although the official NYSE thrust fired in late April.
- **Nov 2026**: sma10m stayed invested through October (decision provisional at the 11-27 close; see §10). The daily 200d rule exited 11-23 near the low (11-20 close) and was still out at 11-27, giving the −11% whipsaw loss predicted in `equity_module.md` §7. L19 flipped back in on 11-25 (VIX ≥ 30 was still known) and out again. Vol targeting cut to 0.60 by 11-09. The breadth **divergence alert fired 2026-09-30 to 10-01** (index within 5% of its high, 47.6% of the top 500 above 200d), one week before the 10-06 peak. It lasted 2 days and was too short to change exposure.

## 6. What adds to trend and what does not

**Adds to trend (with caveats)**
- **VIX term-structure re-entry (V02, V03).** After a trend exit, once VIX/VIX3M has been > 1, a fall below 0.9 restores full exposure until the next month-end. This is the only addition whose CI excludes zero: +0.13 [+0.04, +0.23] on sma10m and +0.10 [+0.02, +0.20] on the daily 200d rule, with a positive sign in both subperiods and the gain spread over about 8 episodes. Caveats: post-2008 sample only (one regime of VIX-futures trading); one of 30 trials (Bonferroni at 30 trials needs p < 0.0017; the bootstrap tail share P(Δ ≤ 0) is 0.0003–0.0010 across seeds and 21–252-session blocks, so this is met nominally, but not at the ~120 cumulative trials of §1, which need p < 0.0004; V02 and V03 are the same idea); not distinguishable from buy-and-hold (+0.16 [−0.18, +0.52]). Treat it as **the** hypothesis worth preregistering, not as a result.
- **Checking the 200d band monthly instead of daily (L06).** 28 trades and 2 whipsaws vs 97 and 53. Sharpe 0.68 vs 0.56 and max DD −21% vs −26%. Against sma10m: +0.11 [+0.01, +0.22], but that comparison was added after the run. Most of the trend family's cost comes from checking too often, not from the choice of average.

**Changes the risk profile but not Sharpe**
- **Vol targeting**, alone or on trend (L08–L14): Sharpe changes −0.01 to +0.05, all within noise. On trend it cuts vol from 12.7% to 10.2% and max DD from −25% to −19%, at average exposure 0.66 vs 0.77 and a lower return (8.0% vs 9.4%). This is a de-leveraging choice, not an information gain. A fixed 12% target and an expanding-median target give the same answer. A 20-day window adds trades (443) and gives a worse max DD.
- **Partial risk-off 0.5 (L07)**: same Sharpe, max DD −35%. It only moves the rule toward buy-and-hold.

**Does not add, or hurts**
- **Credit (BAA10Y 3-month change)** as confirmation or vote (L16, L17): no gain. Confirmation delays exits and worsens max DD (−29%).
- **Cutting on stress states** (VIX panic L15, VIX/VIX3M > 1 V01, breadth < 50% B02): all negative (−0.05 to −0.07). Stress states precede high returns as well as high vol (§4.4).
- **The existing `us_exposure@1` opportunity override** (DD ≥ 20% or VIX ≥ 30 → full exposure; L18, L19): Sharpe −0.08 to −0.10 and max DD **−47% to −54%**, about as bad as buy-and-hold. It is the best rule in V-shaped episodes (2020, 2022 lows, 2025) and catastrophic in 2008 (−24 pp vs trend in one year) and 2001–2002 (−5 pp and −15 pp). This confirms the local momentum-overlay finding in `docs/market-signals.md` on a 34-year sample. If FinQc keeps a re-entry rule, VIX term-structure normalisation is a better trigger than a VIX or drawdown level.
- **Breadth** (B01–B06, C02): nothing beyond trend on 2011–2026. The divergence alert was active on only 28 days in 16 years (late 2015, May 2023, Sep 2026), and the forward return after it was negative (−40% annualized on 28 days). The sample is too small to judge, so keep it as an alert. Breadth alone underperforms buy-and-hold. The Zweig thrust in a top-500 universe fires too often (35 times in 2011–2026) and missed the two V-shaped lows where it was supposed to help. The NYSE-calibrated thresholds do not carry over to a large-cap universe.
- **Daily-checked 200d rule without a band (L03)**: 162 whipsaws in 213 trades, cost 0.63%/yr. The ±1% band halves trades and monthly checking removes almost all whipsaws.

## 7. Proposed module spec (for review; nothing implemented)

Inputs (all point-in-time): US market total-return index (French daily + local SPY, or local SPY alone for live use); FRED VIXCLS, VXVCLS, BAA10Y (usable from the next session); local constituents for breadth (`data/market/us/clean`, PIT top-500 by month-end market cap).

| id@version (suggested) | output | definition | use |
|---|---|---|---|
| `us_trend_sma10m@1` | up / down | month-end TR > mean of last 10 month-end TR levels | exposure core |
| `us_trend_ma200@1` | gap, band state, whipsaw count | TR / SMA200 − 1; ±1% band; label "whipsaw" if ≥ 2 band crossings in 40 sessions | label (daily); candidate core if evaluated monthly |
| `us_vol_state@1` | calm / normal / elevated / stress; realized vol 20d, 60d | VIX < 15 / 15–20 / 20–30 / ≥ 30 (≥ 30 enters, stays while ≥ 25) | label; predicts forward vol |
| `us_vix_ts@1` | contango / flat / backwardation | VIX/VIX3M < 0.9 / 0.9–1 / > 1 | label; re-entry input |
| `us_credit_state@1` | tightening / widening / stress | BAA10Y 63-session change < 0 / 0–0.5 / > 0.5 pp | label only |
| `us_breadth_top500@1` | % above 200d; washed-out / weak / normal / broad | < 20 / 20–50 / 50–70 / > 70% | label only |
| `us_breadth_divergence@1` | alert | TR within 5% of 252-session high and % above 200d < 50% | alert only (score in `ledger/forecasts/`) |
| `us_reentry_vixts@1` | armed / fired | armed: trend out and VIX/VIX3M > 1 since the exit; fired: VIX/VIX3M < 0.9 while armed | alert now; exposure input only after preregistered test |
| `us_exposure@2` | 0 or 1 | `us_trend_sma10m@1`, decision at month-end close, traded at the next close | the exposure rule supported here (drawdown, not Sharpe) |
| `us_exposure@3` (candidate) | 0 or 1 | `@2` + `us_reentry_vixts@1` fired → 1 until the next month-end | only after preregistration and holdout |
| `us_exposure_volscaled@1` (option) | 0–1 | `@2` × min(1, 12% / 60d realized vol), 0.10 trade band | a risk-budget choice, not alpha |

Explicitly dropped from exposure: the DD ≥ 20% / VIX ≥ 30 opportunity override (`us_exposure@1`), credit confirmation, VIX/breadth cuts, Zweig thrust on a top-500 universe.

## 8. Hypotheses worth preregistering

| # | hypothesis (fixed parameters as in §3) | holdout | notes |
|---|---|---|---|
| H1 | `us_exposure@3` (sma10m + VIX-TS re-entry) beats `us_exposure@2` on daily Sharpe, net of 10 bp | VIX3M does not exist before 2007-12, so: (a) forward record from 2027-01, scored after ≥ 3 re-entry events; (b) one-shot proxy test on 1990–2007 with a pre-specified substitute (VIX / its own 63-session mean > 1.15 to arm, < 0.9 to fire), declared before running | strongest candidate; post-2008 only |
| H2 | 200d ±1% evaluated monthly ≥ sma10m on Sharpe, with fewer trades | French daily 1926–1984 (reserved; one use, shared with H3–H5 in one preregistration) | prompted by an after-the-run comparison |
| H3 | sma10m beats buy-and-hold on max DD by ≥ 15 pp, and on Sharpe by ≥ 0 | 1926–1984 | the drawdown claim is robust here; the Sharpe claim is not |
| H4 | sma10m × vol12 has Sharpe within −0.03 of sma10m and lower max DD | 1926–1984 | tests "vol scaling is a free de-risking" |
| H5 | drawdown-only override (DD ≥ 20% → full) lowers Sharpe and worsens max DD vs sma10m | 1926–1984 (no VIX: drawdown version only) | to retire `us_exposure@1` formally |
| H6 | divergence alert → forward 63-session return below unconditional | forward record (alerts scored as forecasts with Brier); optionally HK / A-share constituent breadth | too rare to test on 2011–2026 |

Every hypothesis tested on 1926–1984 should be put into **one** preregistration, so that the holdout is used once.

## 9. Known limitations

- **Market series**: French data end 2026-09-30, so Oct–Nov 2026 is SPY total return (daily correlation 0.995). The French daily RF is published to 0.01% per day, so it is quantised (0, 2.52 or 5.04% a year; e.g. 0% in 2015–2017 when bills paid 0.05–0.95%, 2.52% in 2018–2019 vs about 2.0%). Excess returns are unaffected (held × (Mkt−RF)), so no Sharpe ratio or bootstrap depends on it, but total-return levels, max drawdown and the TR index the trend rules read do. Rebuilding the TR index with DGS3MO instead flips the sma10m state on 66 of ~8,500 days and moves L02's daily Sharpe from 0.58 to 0.60 and its max DD from −24.9% to −21.9% (L04 0.56 → 0.55, L06 0.68 → 0.66, V02 unchanged): another sign that trend-rule Sharpe differences of a few hundredths are within data noise. The French daily file differs slightly from the monthly file used in the earlier probe, which moves sma10m's monthly Sharpe from 0.76 to 0.72 on its own.
- **Execution**: one-session lag, 10 bp cost, no slippage or taxes, cash at T-bill rates. Daily Sharpe is lower than monthly Sharpe for every rule. Both are reported.
- **Breadth universe**: ranks by `market_cap` but excludes names with a missing cap (about 34% of common-stock rows in 2010, under 3% from 2023). The missing caps are concentrated in names that later delisted (audit check, month-end rows: in 2010, 41% of later-delisted common stocks have a cap vs 97% of survivors; 60% vs 97% in 2013, 83% vs 97% in 2016, equal from 2020), so the 2011–2015 top-500 is tilted toward survivors. Not fixable without another cap source; breadth showed no value anyway. It differs from the S&P 500: no float, sector or eligibility rules, and dual share classes both count. Only 2011–2026 (one slow bear, 2022), so power is low. Zweig thresholds are NYSE-calibrated and do not transfer.
- **VIX term structure** only from 2008. VIX level from 1990, so neither can use the 1926–1984 holdout.
- **Credit**: BAA10Y is a weaker stress gauge than high-yield OAS, which FRED provides only from 2023-12.
- **FRED quirk**: VIXCLS has a value dated 2026-11-26 (Thanksgiving, market closed). It is treated as known at the 11-27 close and makes no difference to any rule.
- **Multiple testing**: 30 rules plus 7 after-the-run comparisons, on top of about 90 earlier trials. Bootstrap CIs assume stationarity with 63-session blocks. No DSR/PBO computed here.
- **Valuation not tested**: Shiller `ie_data.xls` needs `xlrd` or `openpyxl`, neither of which is in `.venv`, and installing is not allowed. This remains a gap (`equity_module.md` §2 candidate ECY = 1/CAPE − DFII10).
- `BEST_RULE` in the script (L02) was chosen after the run as the simplest rule with long-sample support.

## 10. Current state (latest session 2026-11-27, printed by the script)

- **Trend**: the month-end TR is −0.6% vs its 10-month SMA, so sma10m = **DOWN** (exposure 0). This is **provisional**: 11-27 is the last session in the data, and the real evaluation is at the 11-30 close. The live 200d gap is −0.8%, so the daily band rule is OFF. The 200d monthly band rule (L06) is still ON (−0.8% is inside the ±1% band). The drawdown from the 252-session high is −6.7%.
- **Breadth**: 61% of the top 500 are above their 200d (491 valid), so the state is normal. The divergence alert is off (it fired 09-30 to 10-01). The last Zweig thrust in this universe was 2024-08-15.
- **Volatility**: known VIX is 26.8 (dated 11-26) and the same-day value 23.81. VIX/VIX3M is 1.02 known and 1.00 same-day, i.e. flat to backwardated. The panic alert (30/25) is still on. Realized vol is 32.4% over 20 days and 20.3% over 60 days, so the vol-target weight is 0.59.
- **Credit**: BAA−10Y is 1.63 pp, +0.03 pp over 63 sessions (flat). No stress.
- **Suggested exposure under the best-supported simple rule (L02 sma10m)**: **0.00**, provisional on the 11-30 close. Candidates for information only: L06 = 1.00, L11 = 0.00, V02 = 0.00, C01 = 0.00. The VIX-TS re-entry is **armed** (VIX/VIX3M > 1 since the exit) and would restore exposure if VIX/VIX3M fell below 0.9. The rules disagree because the index sits within 1% of both averages, which is exactly the whipsaw zone.

## 11. Audit corrections (2026-12-02, independent review)

An independent audit re-ran the script, checked every shift / resample / rolling call, and ran a truncation test (all 30 rule weights and the main state series recomputed on data cut at 2008-10-15, 2016-06-30, 2020-03-18, 2022-06-30 and 2026-10-16, with breadth rebuilt from a truncated parquet for two of the cuts): no value at or before a cut changed. Execution lag (held weight = decision two sessions earlier), cost on |Δweight|, the paired circular block bootstrap, and the 1985 holdout boundary (French, FRED and expanding windows all start 1985-01-02; local data start 2010) were confirmed. The VIX-TS result is stable across bootstrap seeds and block lengths of 21–252 sessions (V02 − L02: lower 95% bound 0.036–0.041, upper 0.226–0.239 in every case).

| change | before | after |
|---|---|---|
| **Bug fixed:** the breadth universe joined `instruments` on `symbol`. 94 common-stock symbols map to several instruments (reused tickers, stitched histories), which duplicated members (on average 499 distinct names instead of 500, as few as 497) and mixed different companies' prices in the 200-day SMA. The universe and price matrix are now keyed by `instrument_id`. | | |
| valid breadth members per day | min 480, median 492 | min 481, median 493 |
| divergence alert | 29 days, fwd 21d −32.9% ann., 2026 alert 09-29 to 10-01 | 28 days, −39.6%, 09-30 to 10-01 |
| B03 vs L02 | −0.00 [−0.03, +0.02] | +0.00 [−0.02, +0.03] |
| B04 Sharpe (daily / monthly) | 0.71 / 0.83 | 0.72 / 0.84 |
| C02 vs L02 | −0.05 [−0.14, +0.05] | −0.04 [−0.14, +0.06] |
| local pct200 on 2026-09-30 / 10-06 / 11-17 / 11-25 | 47.5 / 56.2 / 58.6 / 56.7% | 47.6 / 56.3 / 58.7 / 56.8% |

No headline number outside the breadth family moved (L01–L19, V01–V03, C01 identical). Wording tightened: the V02 Bonferroni statement now says it fails at the cumulative trial count. Limitations added: survivor tilt of the 2010–2015 breadth universe and the quantised French RF (§9). Not changed (not a bug for any reported number): `sma10m` is 0 rather than missing for the first nine months of 1985, before any evaluation window starts.

