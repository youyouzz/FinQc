"""Publish a TradeMaster data snapshot of large US common stocks from the cleaned IndexOne data.

    python -m finqc.engine.snapshot            # writes data/snapshots/us-top<N>-<clean hash>/
    python -m finqc.engine.snapshot --end 2022-12-30 --name-prefix us-disc2022
                                               # writes data/snapshots/us-disc2022-<clean hash>/

Modeling choices (also written into the snapshot's source evidence):

- **Universe.** Common stocks only (no ETFs, ADRs, REITs, partnerships). At every week-end
  session, a stock is eligible when it traded, its raw close is at least $5, neither price is
  flagged imprecise, and its market cap is known. The snapshot keeps every stock that ranked in
  the top `buffer` by market cap at some week-end, from `warmup` sessions before its first such
  week to `tail` sessions after its last, so a strategy holding it can always exit. Including a
  stock because it ranks high *later* is harmless: strategies rank by the point-in-time
  `market_cap` feature, which is published only at week-ends when the stock ranks in the top
  `buffer` (and set to None the week it drops out).
- **Prices.** Execution and valuation use the vendor's split- and dividend-adjusted open and
  close, so share counts are in adjusted units and dividends show up as price return. This avoids
  halting on splits (the engine needs explicit corporate-action records for raw prices) at the
  cost of not modeling dividend cash flows or per-share fees.
- **Missing data.** A session without a vendor row or without a close is a halt: the engine
  carries the previous mark and nothing trades. So is a row the cleaner flags `price_imprecise`
  or `adj_imprecise` (2-decimal rounding below $0.50, or a frozen adjusted close): its prices
  must not reach signals or fills. A row with zero volume or no open blocks both
  sides at the open.
- **Delisting.** When a stock's vendor history ends before the sample end (merger, bankruptcy,
  move to OTC), it gets `cashout` synthetic sessions after its last row in which it can only be
  sold, at its last close. This approximates a cash-out at the last traded price; real outcomes
  can be worse (OTC trading after an exchange delisting) or better.
- **Truncation.** With `--end`, every read of the cleaned daily table keeps only sessions on or
  before `end`, as if the data had been downloaded that evening: the calendar, week-end ranks,
  membership spans and the delisting test see nothing later, so a stock still trading after
  `end` is not mistaken for a delisting. The snapshot is for research that must not see the
  years after `end`; `end` is recorded in the source evidence.
- **Eligibility (opt-in, `--eligibility us_eligible@1`).** By default every stock-session that
  passes the universe filters above enters the week-end market-cap ranking. `us_eligible@1`
  removes three kinds of stock-sessions first, so the top `buffer` is ranked among the remaining
  names only (`_eligible`; the flags stay in the work table `elig`):
  1. *Domicile*: the instrument's ISIN is present and does not start with `US` (Canadian banks,
     European and Cayman listings booked as "Common Stock"). A missing ISIN is eligible: many are
     US companies acquired before the vendor recorded one, and dropping them would add
     survivorship bias.
  2. *Market-cap sanity*: implied shares `market_cap / split_adj_close` against the `shares` of
     the latest IndexOne TTM statement known at the session (vendor `available_date` on or
     before it; the statement with the latest `available_date`, then the latest period end;
     ignored if that period ended more than 456 days earlier, as `FundamentalTable`). Outside
     [1/5, 5] the stock-session is excluded; no statement, or no positive `shares`, is eligible.
     The vendor restates `shares` to today's split basis, the same basis as `split_adj_close`
     (checked on AAPL 2014 7:1, MA 2014 10:1, NFLX 2015 7:1, V 2015 4:1, GOOGL/GOOG 2014: the
     ratio stays at 1.00 across each split, while `market_cap / close` jumps by the split
     factor and, for AAPL and NFLX, is 4x and 10x off even after it because of their 2020 and
     2025 splits). The ratio is scale-free, so the later split factor in both terms cancels and
     carries no price information. Statements are joined by `source_id`, the issuer's id on
     every daily row.
  3. *Share classes*: the vendor's `market_cap` is the company's and is repeated, exactly or
     nearly, on every class (GOOG/GOOGL, BRK-A/BRK-B, FOX/FOXA). At each week-end, two
     instruments still eligible after 1-2 are the same company when (a) both have a US ISIN with
     the same CUSIP issuer number (ISIN characters 3-8) and market caps within 2% of each other
     (Liberty-style tracking stocks share an issuer number but not a cap, so they stay apart),
     or (b) either has no ISIN and their market caps are exactly equal. An instrument is dropped
     when a same-company instrument ranks ahead of it in a static order: earliest
     `first_session` in the cleaned instrument list, then lowest `instrument_id`. The choice
     does not depend on prices, so the kept class does not flip from week to week.
  The statements vintage is recorded in the source evidence; with the default (no rule) the
  output is unchanged.
- **Eligibility `us_eligible@2` (opt-in).** Keeps rules 1 (domicile) and 2 (statement shares) of
  `us_eligible@1`, replaces rule 3 and corrects the vendor's market cap where its price basis is
  wrong. The corrected cap is what ranks and what the `market_cap` feature publishes. The vendor's
  `split_adj_close` carries every later corporate action, so `r = split_adj_close / close`, read
  on the session's own row, is the vendor's factor for actions after the session: 1 without
  any, 1/n before an n-for-1 split, k before a 1-for-k reverse split, below 1 before a spin-off.
  It is today's label, like `split_adj_close` itself; @2 reads it only to undo what it did to
  the market cap. Every other input is a row on or before the session.
  1. *Copied histories*: IndexOne writes the trading of one security into another's history (the
     new WW INTERNATIONAL INC-NEW holds old WW's 2010-2025 trading at 93 times the price and
     1/93 the volume; RTX's into a 2025 issuer that took the UTX ticker; CSC's into DXC; GOOGL's
     into GOOG before 2014). At a week-end, instruments A and B are copies when their dollar
     volumes (`close * volume`, both at least $100k) agree within 0.5% on at least 15 of the
     21 sessions ending there (on all of them in the data's first 15 sessions); the one with the larger `instrument_id` (FIGI, allocated
     sequentially, so the later-created security) is dropped if A has a market cap that
     session. If the older one has no cap (JEC, LCC, DVMT), the copy is the only priced
     record of the company and stays. The copy test uses only those 21 sessions; the FIGI order
     is today's identifier.
  2. *Price scale*: when `r >= 3` the vendor cap `V` may be `r` times too large (a later
     reverse split or reorganization scaled the price but not the share count: SNCR, TDW, SCOR,
     FCEL, BNED, EAF). Two anchors do not depend on any share basis: valuation
     `ln(V / total_assets)` (assets of the latest statement known at the session) and turnover
     `-ln(dollar volume / V)` (dollar volume: median of `close * volume` over the last 63
     sessions). Each is measured as an excess over the week-end's median among stock-sessions
     with `1/3 < r < 3`, and summarised by its median over the instrument's rows so far since
     `r` last jumped by over 10% (expanding, so only past rows). The cap is a ghost when at
     least 4 of those rows have assets, both medians are at least 1 and they sum to at least
     3 (`V` about 20 times what assets and trading suggest). A ghost's cap becomes `V / r`
     (the raw close times the vendor's shares) or the raw close times the statement's shares,
     whichever is nearer the two anchors. Rows with `r >= 3` that cannot be checked are
     dropped: fewer than 4 rows with assets yet a turnover excess of at least 1 (TDW
     2010-2012, CIVI, Summit Midstream), or no trading to measure turnover (BGMS, PWCM).
     Genuine reverse splits keep `V`: the vendor restated their shares (GE, SIRI, Citigroup,
     Duke), or the stock is dear or thinly traded, but not both by enough (Valhi and
     Sculptor trade thinly at ordinary valuations; ANGI is dear but traded normally). A
     thinly traded genuine stock is dropped for its first 3 week-ends after `r` jumps. `r <=
     1/3` (later forward splits) is left alone: a wrong `V` there is too small, which cannot
     push a stock into the top, and the anchors read balance sheets swollen by clearing or
     client funds (ICE, Nasdaq) as false corrections.
  3. *Spin-offs*: when `0.4 <= r < 1` and `r` is not a split ratio (within 0.3% of `1/x` for
     `x` a product of at most two of 2, 3, 4, 5, 3/2, 4/3, 5/4), the vendor's price before a
     later spin-off is scaled by its factor while the share count is not, so the cap is too
     small (ABT before 2013, eBay and HPQ before 2015, UTX, MMM, DHR). The cap becomes `V / r`,
     i.e. the raw close times the vendor's shares, unless the vendor scaled its shares too
     (`share_ratio * r` closer to 1 than `share_ratio`, e.g. AT&T, whose cap is right). The
     split and spin parts of `r` cannot be told apart on one row: a later split *and* spin-off
     (`r = f / 2`) is read as a bigger spin-off and overstated (Liberty Global, Jacobs before
     their splits); `r` below 0.4 or above 1 is left alone (GE: `r = 4.8` is a 1-for-8 reverse
     split times 0.6, which cannot be resolved from one row, so GE stays about 40% too small).
  4. *Share classes*: same company as in `us_eligible@1` (issuer and vendor caps within 2%, or
     no ISIN and equal caps); a pair stays linked for 13 week-ends after the test last held, so
     classes whose caps drift just past 2% (MKC/MKC-V, BIO/BIO-B) do not split for a week. A
     class whose raw close is over 10 times a linked class's is never kept: a fractional class
     exists that whole-share fills can buy (BRK-B is 1/1500 of BRK-A). Of the others the one
     with the larger dollar volume is kept, and the class kept the week before stays until
     another trades more than twice as much (VIAC/VIACA, Z/ZG no longer alternate).
  5. *Rebuilt prices*: a row flagged `adj_imprecise` only because the adjusted price is below
     $0.50 (not frozen, raw prices precise, adjusted close at least $0.10) is no longer a halt.
     Its adjusted open and close are the raw ones times `K`, the ratio of summed adjusted to
     summed raw closes over the instrument's last 63 sessions (rows since its last split, a
     jump of over 10% in `r`). Rounding errors of up to 2.4% a row (NVDA at $0.21) average to
     about 0.15% in `K`, and `K` moves by a few basis points a day, so fills and closes are
     precise to that; the row ranks and trades. This undoes a lookahead: NVDA's later 40-fold
     split put its 2010-2015 adjusted price below $0.50 and kept it out of the universe.
  Domicile and REIT status stay today's labels (ISIN, security type): the data have no history
  for either (`docs/fundamental-loop/待拍板.md`, item 10). The work table `elig` keeps every
  flag and the cap's source.
- **Eligibility `us_eligible@3` (opt-in).** `us_eligible@2` with two bug fixes
  (`docs/fundamental-loop/directions/R4-us_eligible2-复查.md`, B2 and B3); @2's output is
  unchanged, every other rule and constant is the same.
  1. *Copied histories*: @2 drops the copy whenever the original has a market cap that
     session, so a company whose original is out of the ranking vanishes (Mylan 2010-2015:
     MYL has a foreign ISIN; CSC 2012-06 to 2017-02: frozen adjusted price). @3 drops the copy
     only when some original it matches is usable that session: tradable, raw close at the
     universe floor or above, and in the universe with no foreign ISIN, `cap_mismatch` or
     unknown scale. Otherwise the copy is the only usable priced record and is ranked under
     its own flags (VTRS for Mylan, DXC for CSC, STGW, PRMB). An original that fails on price
     or trading still drops its copy, which trades the same: WW INTERNATIONAL INC-NEW stays
     out the weeks old WW closed under $5. An original that ranks low because its own cap is
     wrong is still usable, so its copy stays dropped (IAC: PPLI's cap is a fifth of the
     truth through a spin-off factor below 0.4).
  2. *Price scale*: @2 summarises the ghost evidence from the last jump in `r`, so when the
     vendor later restates its shares (comScore from 2013-01: implied shares 33M to 1.7M, `V`
     right) or the business changes (Harbinger after the 2011 Spectrum Brands deal: assets
     0.15 to 24.5 billion) the old medians keep dividing a correct `V` by `r` for years. In
     @3 the evidence also restarts when the vendor's implied share count
     (`V / split_adj_close`) moves by a factor of 3 or more from the week before and the row
     after the move does not look inflated (valuation plus turnover excess below 1), and a
     row whose own valuation excess is 1 or more below the week-end median is never a
     ghost. Both read only the week-end's row and the one before it. TDW (implied shares
     alternate, every row still inflated) and the other ghosts stay corrected. Changed:
     comScore 2013-01 to 2015-12, Harbinger 2011-05 to 2012-11, and a few small stocks
     (VATE, TBCH; NEGG and IPDN are out on other flags).
- **Halt exit (opt-in, `--halt-exit halt_exit@1`).** By default a member's span ends `tail`
  sessions after its last top-`buffer` week even when that session is a halt (an imprecise row
  or no close, e.g. CSC's frozen adjusted close from 2012-06-15). A position still held then
  cannot be sold and the engine stops with missing data. With `halt_exit@1`, a span that ends
  before the vendor history does, on a session where nothing can be sold (a halt, or a row with
  zero volume or no open), gets `cashout` sell-only sessions at the last precise close up to its
  end, like a delisting.
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pyarrow as pa
from trademaster.backtest import DailyPrice, Feature, Instrument, SnapshotWriter

from finqc.engine.adapters import MARKET_CAP
from finqc.features.pit import VINTAGE_FORMAT
from finqc.ingest.tables import connect

NEW_YORK = ZoneInfo("America/New_York")
VENUES = {"XNYS": "nyse", "XNAS": "nasdaq"}
SNAPSHOT_VERSION = "2"  # 2: imprecise rows are halts, not prices
US_ELIGIBLE = "us_eligible@1"
US_ELIGIBLE_2 = "us_eligible@2"
US_ELIGIBLE_3 = "us_eligible@3"
ELIGIBILITY_RULES = (US_ELIGIBLE, US_ELIGIBLE_2, US_ELIGIBLE_3)
CAP_RATIO = 5.0  # us_eligible@1: implied / statement shares must lie in [1/5, 5].
STATEMENT_MAX_AGE = 456  # Days after the period end, as `FundamentalTable`.
CLASS_CAP_TOLERANCE = 0.02  # us_eligible@1: same-issuer cap gap of one company.
# us_eligible@2 (module docstring).
COPY_WINDOW = 21  # Sessions ending at the week-end in which copies are counted.
COPY_MIN = 15  # Sessions of matching dollar volume that make a copy.
COPY_TOLERANCE = 0.005  # Log dollar-volume gap of a matching session.
COPY_MIN_DOLLARS = 1e5  # Both sides trade at least this much on a matching session.
SCALE_SUSPECT = 3.0  # r at least this, or at most its inverse, may scale the cap.
GHOST_ROWS = 4  # Rows with assets needed to judge a scaled cap.
GHOST_EXCESS = 1.0  # Least median excess on each anchor of a ghost cap.
GHOST_SUM = 3.0  # Least summed median excess of a ghost cap.
REJUDGE_JUMP = 3.0  # us_eligible@3: implied-share move that can restart ghost evidence.
DOLLAR_VOLUME_WINDOW = 63  # Sessions of the trailing median dollar volume.
SPIN_MIN = 0.4  # Lowest r read as a spin-off factor.
SPLIT_TOLERANCE = 0.003  # Log gap within which r is a split ratio.
SPLIT_BASE = (2.0, 3.0, 4.0, 5.0, 1.5, 4 / 3, 1.25)
SPLIT_RATIOS = tuple(
    sorted({1.0, *SPLIT_BASE, *(a * b for a in SPLIT_BASE for b in SPLIT_BASE)})
)
CLASS_MEMORY = 13  # Week-ends a same-company link lasts after its test last held.
CLASS_SWITCH = 2.0  # Dollar-volume multiple that replaces the kept class.
CLASS_PRICE_RATIO = (
    10.0  # A class priced over this multiple of a linked one is not kept.
)
REBUILD_FLOOR = 0.10  # Lowest adjusted close rebuilt (rounding at most 5%).
REBUILD_WINDOW = 63  # Sessions averaged into the adjustment ratio K.
SPLIT_JUMP = 0.1  # Log jump in r that starts a new segment (rebuild K, ghost medians).
HALT_EXIT = "halt_exit@1"
HALT_EXIT_RULES = (HALT_EXIT,)
HALT_EXIT_EVIDENCE = (
    "synthetic sell-only session at the last precise close: the stock's snapshot span ended "
    "in a halt (halt_exit@1)"
)


@dataclass(frozen=True)
class UniverseRules:
    buffer: int = (
        1000  # Keep stocks that ever rank this high by market cap at a week-end.
    )
    min_price: float = 5.0  # Raw close, US dollars.
    warmup: int = 300  # Sessions kept before a stock's first top-`buffer` week (momentum lookback).
    tail: int = 63  # Sessions kept after its last top-`buffer` week, to exit positions.
    cashout: int = (
        21  # Sell-only sessions at the last close after a vendor history ends.
    )
    eligibility: str | None = None  # Opt-in rule from `ELIGIBILITY_RULES`.
    halt_exit: str | None = None  # Opt-in rule from `HALT_EXIT_RULES`.

    def evidence(self) -> str:
        """The rules as recorded in the source evidence; opt-in rules left at their default
        (None) are left out so snapshots built before they existed keep their ids."""
        rules = {k: v for k, v in self.__dict__.items() if v is not None}
        return json.dumps(rules, sort_keys=True)


def _price(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(round(value, 4)))


def _close_time(session: date) -> datetime:
    return datetime.combine(session, time(16), NEW_YORK)


def _daily_source(clean: Path, end: date | None) -> str:
    """SQL for the cleaned daily table, cut at `end` when given. Every read goes through it."""
    daily = f"read_parquet('{clean / 'daily.parquet'}')"
    if end is None:
        return daily
    return f"(SELECT * FROM {daily} WHERE session <= DATE '{end.isoformat()}')"


def _statements(market: Path) -> Path:
    """The latest vintage of the IndexOne TTM statements (`finqc.ingest.fundamentals`)."""
    folder = market / "fundamentals" / "ttm"
    vintages = []
    for path in folder.glob("*.parquet"):
        try:
            vintages.append((datetime.strptime(path.stem, VINTAGE_FORMAT), path))
        except ValueError:
            continue
    if not vintages:
        raise SystemExit(f"no fundamentals vintage under {folder}")
    return max(vintages)[1]


def _eligible(
    con: Any, daily: str, instruments: Path, universe: str, statements: Path
) -> None:
    """Table `elig`: every stock-session at a week-end that passes `universe`, with the
    `us_eligible@1` flags (module docstring) and `eligible` when none of them is set."""
    con.execute(f"""
        CREATE OR REPLACE TABLE stmt AS
        SELECT source_id, available_date, period_end, shares FROM (
            SELECT source_id, available_date, period_end, shares,
                   row_number() OVER (PARTITION BY source_id, available_date
                                      ORDER BY period_end DESC, shares DESC NULLS LAST) AS k
            FROM read_parquet('{statements}')
            WHERE source_id IS NOT NULL AND available_date IS NOT NULL
        ) WHERE k = 1
    """)
    con.execute(f"""
        CREATE OR REPLACE TABLE elig AS
        WITH base AS (
            SELECT d.instrument_id, d.source_id, w.idx, w.session, d.market_cap,
                   CASE WHEN d.split_adj_close > 0
                        THEN d.market_cap / d.split_adj_close END AS implied_shares,
                   coalesce(m.isin <> '' AND NOT starts_with(m.isin, 'US'), false)
                       AS foreign_isin,
                   coalesce(m.isin, '') = '' AS no_isin,
                   CASE WHEN starts_with(m.isin, 'US') THEN substr(m.isin, 3, 6) END
                       AS issuer,
                   coalesce(m.first_session, DATE '9999-12-31') AS first_session
            FROM {daily} d
            JOIN read_parquet('{instruments}') m USING (instrument_id)
            JOIN we w USING (session)
            WHERE {universe}
        ), known AS (
            SELECT b.*,
                   CASE WHEN s.shares > 0
                         AND b.session - s.period_end <= {STATEMENT_MAX_AGE}
                        THEN s.shares END AS statement_shares
            FROM base b ASOF LEFT JOIN stmt s
              ON b.source_id = s.source_id AND b.session >= s.available_date
        )
        SELECT *, implied_shares / statement_shares AS share_ratio,
               coalesce(implied_shares / statement_shares NOT BETWEEN {1 / CAP_RATIO}
                        AND {CAP_RATIO}, false) AS cap_mismatch,
               false AS class_dup
        FROM known
    """)
    # Share classes among the stock-sessions still eligible: a class is dropped when a class of
    # the same company comes first in the static order (first_session, instrument_id).
    con.execute("""
        CREATE OR REPLACE TEMP TABLE pool AS
        SELECT instrument_id, idx, market_cap, no_isin, issuer, first_session
        FROM elig WHERE NOT foreign_isin AND NOT cap_mismatch
    """)
    ahead = """(b.first_session < a.first_session
               OR (b.first_session = a.first_session AND b.instrument_id < a.instrument_id))"""
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE dominated AS
        SELECT a.instrument_id, a.idx FROM pool a JOIN pool b
          ON a.idx = b.idx AND a.issuer = b.issuer
        WHERE greatest(a.market_cap, b.market_cap)
              <= {1 + CLASS_CAP_TOLERANCE} * least(a.market_cap, b.market_cap)
          AND {ahead}
        UNION
        SELECT a.instrument_id, a.idx FROM pool a JOIN pool b
          ON a.idx = b.idx AND a.market_cap = b.market_cap
        WHERE (a.no_isin OR b.no_isin) AND {ahead}
    """)
    con.execute("""
        UPDATE elig SET class_dup = true FROM dominated d
        WHERE elig.instrument_id = d.instrument_id AND elig.idx = d.idx
    """)
    con.execute("""
        ALTER TABLE elig ADD COLUMN eligible BOOLEAN;
        UPDATE elig SET eligible = NOT (foreign_isin OR cap_mismatch OR class_dup);
    """)


def _rebuild(con: Any, daily: str) -> str:
    """`us_eligible@2` rule 5: view `daily2`, the daily table with rebuilt adjusted prices on
    rows imprecise only through rounding; returns its name for every later read."""
    ok = f"""d.adj_imprecise AND NOT d.adj_stuck AND NOT d.price_imprecise
             AND d.adj_close >= {REBUILD_FLOOR} AND d.open > 0 AND d.close > 0"""
    con.execute(f"""
        CREATE OR REPLACE TABLE rebuilt AS
        WITH rows AS (
            SELECT d.instrument_id, d.session, d.open, d.close, {ok} AS rebuild,
                   CASE WHEN d.close > 0 AND d.adj_close >= {REBUILD_FLOOR}
                             AND NOT d.adj_stuck THEN d.adj_close END AS adj,
                   CASE WHEN d.close > 0 AND d.adj_close >= {REBUILD_FLOOR}
                             AND NOT d.adj_stuck THEN d.close END AS raw,
                   d.split_adj_close / d.close AS r
            FROM {daily} d
            WHERE d.instrument_id IN (SELECT instrument_id FROM {daily} d WHERE {ok})
        ), seg AS (
            SELECT *, sum(CASE WHEN abs(ln(r / prev_r)) > {SPLIT_JUMP} THEN 1 ELSE 0 END)
                          OVER (PARTITION BY instrument_id ORDER BY session) AS segment
            FROM (SELECT *, lag(r) OVER (PARTITION BY instrument_id ORDER BY session) AS prev_r
                  FROM rows)
        ), k AS (
            SELECT *, sum(adj) OVER w / sum(raw) OVER w AS k
            FROM seg
            WINDOW w AS (PARTITION BY instrument_id, segment ORDER BY session
                         ROWS BETWEEN {REBUILD_WINDOW - 1} PRECEDING AND CURRENT ROW)
        )
        SELECT instrument_id, session, open * k AS rebuilt_open, close * k AS rebuilt_close
        FROM k WHERE rebuild AND k > 0
    """)
    con.execute(f"""
        CREATE OR REPLACE TEMP VIEW daily2 AS
        SELECT d.* REPLACE (coalesce(b.rebuilt_open, d.adj_open) AS adj_open,
                            coalesce(b.rebuilt_close, d.adj_close) AS adj_close,
                            d.adj_imprecise AND b.session IS NULL AS adj_imprecise),
               b.session IS NOT NULL AS rebuilt
        FROM {daily} d LEFT JOIN rebuilt b
          ON b.instrument_id = d.instrument_id AND b.session = d.session
    """)
    return "daily2"


def _not_split(r: str) -> str:
    """SQL: true when the factor `r` is not within SPLIT_TOLERANCE of a split ratio 1/x."""
    ratios = ", ".join(repr(x) for x in SPLIT_RATIOS)
    return (
        f"list_min(list_transform([{ratios}], lambda x: abs(ln({r} * x))))"
        f" > {SPLIT_TOLERANCE}"
    )


def _eligible_2(
    con: Any,
    daily: str,
    instruments: Path,
    universe: str,
    statements: Path,
    version: int = 2,
    min_price: float = 5.0,
) -> None:
    """Table `elig` with the `us_eligible@2` (or, with `version=3`, `us_eligible@3`) flags,
    the corrected `cap` and its `cap_source` (module docstring), and `eligible` when no
    exclusion flag is set. `min_price` is the universe's raw-close floor (@3 only)."""
    if version not in (2, 3):
        raise ValueError(f"unknown us_eligible version {version}")
    # @3: the ghost evidence restarts when the vendor's implied share count moves by
    # REJUDGE_JUMP or more and the row after the move no longer looks inflated (summed excess
    # below GHOST_EXCESS): the vendor fixed its share basis (comScore 2013). A row whose own
    # valuation excess is GHOST_EXCESS or more below the median is not read as a ghost
    # (Harbinger after the Spectrum Brands deal).
    rejudge = (
        ""
        if version == 2
        else f"""
                               OR (abs(ln(implied_shares / prev_shares))
                                   >= {math.log(REJUDGE_JUMP)}
                                   AND coalesce(over_value, 0) + coalesce(over_turnover, 0)
                                       < {GHOST_EXCESS})"""
    )
    previous = (
        ""
        if version == 2
        else """,
                   lag(implied_shares) OVER (PARTITION BY instrument_id ORDER BY idx)
                       AS prev_shares"""
    )
    current = (
        ""
        if version == 2
        else f"\n                            AND coalesce(over_value > {-GHOST_EXCESS}, true)"
    )
    dropped = "prev_r" if version == 2 else "prev_r, prev_shares"
    con.execute(f"""
        CREATE OR REPLACE TABLE stmt AS
        SELECT source_id, available_date, period_end, shares, total_assets FROM (
            SELECT source_id, available_date, period_end, shares, total_assets,
                   row_number() OVER (PARTITION BY source_id, available_date
                                      ORDER BY period_end DESC, shares DESC NULLS LAST) AS k
            FROM read_parquet('{statements}')
            WHERE source_id IS NOT NULL AND available_date IS NOT NULL
        ) WHERE k = 1
    """)
    con.execute(f"""
        CREATE OR REPLACE TABLE base AS
        SELECT d.instrument_id, d.source_id, w.idx, w.session, d.market_cap, d.close,
               d.split_adj_close / d.close AS r,
               CASE WHEN d.split_adj_close > 0
                    THEN d.market_cap / d.split_adj_close END AS implied_shares,
               coalesce(m.isin <> '' AND NOT starts_with(m.isin, 'US'), false) AS foreign_isin,
               coalesce(m.isin, '') = '' AS no_isin,
               CASE WHEN starts_with(m.isin, 'US') THEN substr(m.isin, 3, 6) END AS issuer
        FROM {daily} d
        JOIN read_parquet('{instruments}') m USING (instrument_id)
        JOIN we w USING (session)
        WHERE {universe}
    """)
    # Trailing dollar volume of every instrument in `base`, at week-ends.
    con.execute(f"""
        CREATE OR REPLACE TABLE dollars AS
        SELECT instrument_id, idx, dollars FROM (
            SELECT d.instrument_id, s.idx,
                   median(d.close * coalesce(d.volume, 0)) OVER (
                       PARTITION BY d.instrument_id ORDER BY s.idx
                       ROWS BETWEEN {DOLLAR_VOLUME_WINDOW - 1} PRECEDING AND CURRENT ROW
                   ) AS dollars
            FROM {daily} d JOIN sess s USING (session)
            WHERE d.instrument_id IN (SELECT DISTINCT instrument_id FROM base)
        ) WHERE idx IN (SELECT idx FROM we)
    """)
    # Rule 1: copied histories. Sessions where two common stocks trade the same dollar volume.
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE traded AS
        SELECT d.instrument_id, s.idx, ln(d.close * d.volume) AS l,
               floor(ln(d.close * d.volume) / {COPY_TOLERANCE})::BIGINT AS bucket
        FROM {daily} d JOIN sess s USING (session)
        JOIN read_parquet('{instruments}') m USING (instrument_id)
        WHERE m.security_type = 'Common Stock' AND d.volume > 0 AND d.close > 0
          AND d.close * d.volume >= {COPY_MIN_DOLLARS}
    """)
    same = " UNION ALL ".join(
        f"""SELECT a.instrument_id AS a, b.instrument_id AS b, a.idx
            FROM traded a JOIN traded b
              ON b.idx = a.idx AND b.bucket = a.bucket + ({offset})
            WHERE a.instrument_id < b.instrument_id AND abs(a.l - b.l) < {COPY_TOLERANCE}"""
        for offset in (-1, 0, 1)
    )
    con.execute(f"CREATE OR REPLACE TEMP TABLE matched AS {same}")
    con.execute(f"""
        CREATE OR REPLACE TABLE copies AS
        WITH pairs AS (
            -- Only to save work: a pair can be a copy at some week-end only if it matched
            -- {COPY_MIN} times in all or once within the data's first {COPY_MIN} sessions.
            SELECT a, b FROM matched GROUP BY a, b
            HAVING count(*) >= {COPY_MIN} OR min(idx) < {COPY_MIN}
        ), counted AS (
            SELECT m.a, m.b, w.idx, w.session
            FROM matched m JOIN pairs USING (a, b)
            JOIN we w ON m.idx BETWEEN w.idx - {COPY_WINDOW - 1} AND w.idx
            GROUP BY m.a, m.b, w.idx, w.session
            HAVING count(*) >= least({COPY_MIN}, w.idx + 1)
        )
        SELECT DISTINCT c.b AS instrument_id, c.idx, c.a AS original
        FROM counted c JOIN {daily} d ON d.instrument_id = c.a AND d.session = c.session
        WHERE d.market_cap > 0
    """)
    con.execute(f"""
        CREATE OR REPLACE TABLE known AS
        SELECT b.*, v.dollars,
               CASE WHEN s.shares > 0 AND b.session - s.period_end <= {STATEMENT_MAX_AGE}
                    THEN s.shares END AS statement_shares,
               CASE WHEN s.total_assets > 0 AND b.session - s.period_end <= {STATEMENT_MAX_AGE}
                    THEN s.total_assets END AS assets,
               r >= {SCALE_SUSPECT} OR r <= {1 / SCALE_SUSPECT} AS suspect
        FROM base b
        LEFT JOIN dollars v USING (instrument_id, idx)
        ASOF LEFT JOIN stmt s ON b.source_id = s.source_id AND b.session >= s.available_date
    """)
    # Anchors: medians over the week-end's stock-sessions whose r cannot scale the cap.
    con.execute("""
        CREATE OR REPLACE TEMP TABLE anchors AS
        SELECT idx,
               median(ln(market_cap / assets)) FILTER (WHERE assets > 0) AS m_value,
               median(ln(dollars / market_cap)) FILTER (WHERE dollars > 0) AS m_turnover
        FROM known WHERE NOT suspect GROUP BY idx
    """)

    def value(cap: str) -> str:
        return f"CASE WHEN assets > 0 THEN abs(ln(({cap}) / assets) - m_value) END"

    def turnover(cap: str) -> str:
        return f"CASE WHEN dollars > 0 THEN abs(ln(dollars / ({cap})) - m_turnover) END"

    def score(cap: str) -> str:
        """SQL: summed distance of candidate `cap` to the anchors."""
        return f"coalesce({value(cap)}, 0) + coalesce({turnover(cap)}, 0)"

    raw_cap, stmt_cap = "market_cap / r", "close * statement_shares"
    con.execute(f"""
        CREATE OR REPLACE TABLE elig AS
        WITH excess AS (
            SELECT k.*, a.m_value, a.m_turnover,
                   implied_shares / statement_shares AS share_ratio,
                   CASE WHEN assets > 0 THEN ln(market_cap / assets) - a.m_value END
                       AS over_value,
                   CASE WHEN dollars > 0 THEN a.m_turnover - ln(dollars / market_cap) END
                       AS over_turnover,
                   lag(r) OVER (PARTITION BY instrument_id ORDER BY idx) AS prev_r{previous}
            FROM known k LEFT JOIN anchors a USING (idx)
        ), segmented AS (
            SELECT *, sum(CASE WHEN abs(ln(r / prev_r)) > {SPLIT_JUMP}{rejudge}
                               THEN 1 ELSE 0 END)
                          OVER (PARTITION BY instrument_id ORDER BY idx) AS segment
            FROM excess
        ), evidence AS (
            SELECT *, count(over_value) OVER w AS value_rows,
                   median(over_value) OVER w AS m_over_value,
                   median(over_turnover) OVER w AS m_over_turnover
            FROM segmented
            WINDOW w AS (PARTITION BY instrument_id, segment ORDER BY idx
                         ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
        ), judged AS (
            SELECT * EXCLUDE ({dropped}),
                   coalesce(r >= {SCALE_SUSPECT} AND value_rows >= {GHOST_ROWS}
                            AND m_over_value >= {GHOST_EXCESS}
                            AND m_over_turnover >= {GHOST_EXCESS}
                            AND m_over_value + m_over_turnover >= {GHOST_SUM}{current},
                            false)
                       AS ghost
            FROM evidence
        ), sourced AS (
            SELECT *,
                   CASE WHEN ghost AND statement_shares > 0
                             AND {score(stmt_cap)} < {score(raw_cap)}
                        THEN 'statement_shares'
                        WHEN ghost THEN 'raw_close'
                        WHEN NOT suspect AND r >= {SPIN_MIN} AND r < 1 AND {_not_split("r")}
                             AND NOT coalesce(abs(ln(share_ratio * r)) < abs(ln(share_ratio)),
                                              false)
                        THEN 'spin_off'
                        ELSE 'vendor' END AS cap_source,
                   r >= {SCALE_SUSPECT} AND NOT ghost
                   AND (value_rows < {GHOST_ROWS} OR m_over_turnover IS NULL)
                   AND coalesce(m_over_turnover >= {GHOST_EXCESS}, true) AS scale_unknown
            FROM judged
        )
        SELECT *,
               CASE cap_source WHEN 'statement_shares' THEN {stmt_cap}
                               WHEN 'vendor' THEN market_cap
                               ELSE {raw_cap} END AS cap,
               coalesce(share_ratio NOT BETWEEN {1 / CAP_RATIO} AND {CAP_RATIO}, false)
                   AS cap_mismatch,
               coalesce(c.is_copy, false) AS copy,
               false AS class_dup
        FROM sourced
        LEFT JOIN (SELECT DISTINCT instrument_id, idx, true AS is_copy FROM copies) c
          USING (instrument_id, idx)
    """)
    if version == 3:
        # A copy stays when every original it matches is out of the ranking that session for
        # a data or label reason (foreign ISIN, imprecise or frozen prices, other security
        # type, cap_mismatch, scale_unknown), not for a market one (raw close below the
        # floor, untradable): then the copy is the company's only usable priced record.
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE copy_kept AS
            SELECT c.instrument_id, c.idx
            FROM copies c
            JOIN we w USING (idx)
            JOIN {daily} d ON d.instrument_id = c.original AND d.session = w.session
            LEFT JOIN elig o ON o.instrument_id = c.original AND o.idx = c.idx
            GROUP BY c.instrument_id, c.idx
            HAVING bool_and(d.tradable AND d.close >= {min_price}
                            AND coalesce(o.foreign_isin OR o.cap_mismatch
                                         OR o.scale_unknown, true))
        """)
        con.execute("""
            UPDATE elig SET copy = false FROM copy_kept k
            WHERE elig.instrument_id = k.instrument_id AND elig.idx = k.idx
        """)
    _class_choice(con)
    con.execute("""
        ALTER TABLE elig ADD COLUMN eligible BOOLEAN;
        UPDATE elig SET eligible = NOT (foreign_isin OR cap_mismatch OR copy OR class_dup
                                        OR scale_unknown);
    """)


def _components(nodes: Iterable[str], links: list[tuple[str, str]]) -> list[list[str]]:
    """Connected components of `nodes` under `links` (union-find)."""
    parent = {n: n for n in nodes}

    def root(n: str) -> str:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for a, b in links:
        parent[root(a)] = root(b)
    groups: dict[str, list[str]] = {}
    for n in parent:
        groups.setdefault(root(n), []).append(n)
    return list(groups.values())


def _class_choice(con: Any) -> None:
    """`us_eligible@2` rule 4: set `elig.class_dup` on every class but the kept one of each
    company, week-end by week-end, as the module docstring describes."""
    con.execute("""
        CREATE OR REPLACE TEMP TABLE pool AS
        SELECT instrument_id, idx, market_cap, no_isin, issuer, close,
               coalesce(dollars, 0) AS dollars
        FROM elig WHERE NOT (foreign_isin OR cap_mismatch OR copy OR scale_unknown)
    """)
    # The `us_eligible@1` test, as two equi-joins (by issuer, and by equal cap without ISIN).
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE tests AS
        SELECT a.idx, a.instrument_id AS a, b.instrument_id AS b FROM pool a JOIN pool b
          ON a.idx = b.idx AND a.issuer = b.issuer AND a.instrument_id < b.instrument_id
        WHERE greatest(a.market_cap, b.market_cap)
              <= {1 + CLASS_CAP_TOLERANCE} * least(a.market_cap, b.market_cap)
        UNION
        SELECT a.idx, a.instrument_id, b.instrument_id FROM pool a JOIN pool b
          ON a.idx = b.idx AND a.market_cap = b.market_cap AND a.instrument_id < b.instrument_id
        WHERE a.no_isin OR b.no_isin
    """)
    tests = con.execute("SELECT idx, a, b FROM tests ORDER BY 1, 2, 3").fetchall()
    weeks = [r[0] for r in con.execute("SELECT idx FROM we ORDER BY idx").fetchall()]
    position = {idx: n for n, idx in enumerate(weeks)}
    rows: dict[int, dict[str, float]] = {}
    closes: dict[int, dict[str, float]] = {}
    for idx, sid, dollars, close in con.execute("""
        SELECT idx, instrument_id, dollars, close FROM pool
        WHERE instrument_id IN (SELECT a FROM tests UNION SELECT b FROM tests) ORDER BY 1, 2
    """).fetchall():
        rows.setdefault(idx, {})[sid] = float(dollars)
        closes.setdefault(idx, {})[sid] = float(close)
    held: dict[tuple[str, str], int] = {}  # Pair -> last week-end position it held.
    by_week: dict[int, list[tuple[str, str]]] = {}
    for idx, a, b in tests:
        by_week.setdefault(idx, []).append((a, b))
    kept_before: set[str] = set()
    dropped: list[tuple[str, int]] = []
    for idx in weeks:
        now = position[idx]
        for pair in by_week.get(idx, []):
            held[pair] = now
        present, close = rows.get(idx, {}), closes.get(idx, {})
        links = [
            (a, b)
            for (a, b), last in held.items()
            if now - last <= CLASS_MEMORY and a in present and b in present
        ]
        kept_now: set[str] = set()
        for members in _components(present, links):
            cheapest = min(close[s] for s in members)
            buyable = [s for s in members if close[s] <= CLASS_PRICE_RATIO * cheapest]
            by_volume = sorted(buyable, key=lambda s: (-present[s], s))
            best = by_volume[0]
            incumbents = [s for s in by_volume if s in kept_before]
            keep = best
            if incumbents and present[best] <= CLASS_SWITCH * present[incumbents[0]]:
                keep = incumbents[0]
            kept_now.add(keep)
            dropped.extend((s, idx) for s in members if s != keep)
        kept_before = kept_now
    dominated = pa.table({
        "instrument_id": pa.array([sid for sid, _ in dropped], pa.string()),
        "idx": pa.array([idx for _, idx in dropped], pa.int32()),
    })  # fmt: skip
    con.register("dominated", dominated)
    con.execute("""
        UPDATE elig SET class_dup = true FROM dominated d
        WHERE elig.instrument_id = d.instrument_id AND elig.idx = d.idx
    """)
    con.unregister("dominated")


def _prepare(
    con: Any,
    clean: Path,
    cal: list[str],
    rules: UniverseRules,
    end: date | None = None,
    statements: Path | None = None,
) -> None:
    daily, instruments = _daily_source(clean, end), clean / "instruments.parquet"
    con.execute(f"""
        CREATE OR REPLACE TABLE sess AS
        SELECT session, (row_number() OVER (ORDER BY session) - 1)::INT AS idx
        FROM (SELECT DISTINCT session FROM {daily})
    """)
    con.execute("""
        CREATE OR REPLACE TABLE we AS
        SELECT s.session, s.idx FROM sess s LEFT JOIN sess n ON n.idx = s.idx + 1
        WHERE n.session IS NULL OR yearweek(s.session) <> yearweek(n.session)
    """)
    universe = f"""m.security_type = 'Common Stock' AND d.tradable
              AND NOT d.price_imprecise AND NOT d.adj_imprecise
              AND d.close >= {rules.min_price} AND d.market_cap > 0
              AND d.adj_open IS NOT NULL AND d.adj_close IS NOT NULL"""
    if rules.eligibility is None:
        ranked = f"""
            SELECT d.instrument_id, w.idx, d.market_cap
            FROM {daily} d
            JOIN read_parquet('{instruments}') m USING (instrument_id)
            JOIN we w USING (session)
            WHERE {universe}"""
    elif rules.eligibility == US_ELIGIBLE:
        if statements is None:
            raise ValueError(f"{US_ELIGIBLE} needs the fundamentals statements")
        _eligible(con, daily, instruments, universe, statements)
        ranked = "SELECT instrument_id, idx, market_cap FROM elig WHERE eligible"
    elif rules.eligibility in (US_ELIGIBLE_2, US_ELIGIBLE_3):
        if statements is None:
            raise ValueError(f"{rules.eligibility} needs the fundamentals statements")
        daily = _rebuild(con, daily)  # Prices below read the rebuilt rows too.
        version = 2 if rules.eligibility == US_ELIGIBLE_2 else 3
        _eligible_2(
            con, daily, instruments, universe, statements, version, rules.min_price
        )
        ranked = "SELECT instrument_id, idx, cap AS market_cap FROM elig WHERE eligible"
    else:
        raise ValueError(
            f"unknown eligibility rule {rules.eligibility!r}; use {ELIGIBILITY_RULES}"
        )
    con.execute(f"""
        CREATE OR REPLACE TABLE top AS
        SELECT * FROM (
            SELECT instrument_id, idx, market_cap,
                   row_number() OVER (PARTITION BY idx
                                      ORDER BY market_cap DESC, instrument_id) AS rk
            FROM ({ranked})
        ) WHERE rk <= {rules.buffer}
    """)
    con.execute(f"""
        CREATE OR REPLACE TABLE dm AS
        SELECT d.instrument_id, s.idx,
               CASE WHEN NOT imprecise THEN d.adj_open END AS adj_open,
               CASE WHEN NOT imprecise THEN d.adj_close END AS adj_close,
               d.tradable, imprecise
        FROM (SELECT *, price_imprecise OR adj_imprecise AS imprecise FROM {daily}) d
        JOIN sess s USING (session)
        WHERE d.instrument_id IN (SELECT DISTINCT instrument_id FROM top)
    """)
    final = len(cal) - 1
    con.execute(f"""
        CREATE OR REPLACE TABLE members AS
        WITH spans AS (
            SELECT instrument_id, min(idx) AS first_top, max(idx) AS last_top
            FROM top GROUP BY 1
        ), rows AS (
            SELECT instrument_id, min(idx) AS first_row, max(idx) AS last_row,
                   arg_max(adj_close, idx) FILTER (WHERE adj_close IS NOT NULL) AS last_close
            FROM dm GROUP BY 1
        ), bounds AS (
            SELECT *, greatest(first_row, first_top - {rules.warmup}) AS lo,
                      least(last_row, last_top + {rules.tail}) AS hi
            FROM spans JOIN rows USING (instrument_id)
        )
        SELECT b.*, m.mic,
               CASE WHEN hi = last_row AND last_row < {final}
                    THEN least({final}, hi + {rules.cashout}) ELSE hi END AS hi2
        FROM bounds b JOIN read_parquet('{instruments}') m USING (instrument_id)
    """)
    if rules.halt_exit is None:
        return
    if rules.halt_exit != HALT_EXIT:
        raise ValueError(
            f"unknown halt-exit rule {rules.halt_exit!r}; use {HALT_EXIT_RULES}"
        )
    # A span ending before the vendor history, on a session where a held position cannot be
    # sold (halt or no trading), gets sell-only sessions at the last precise close up to `hi`.
    con.execute("""
        CREATE OR REPLACE TABLE halt_exits AS
        SELECT m.instrument_id, m.hi,
               (SELECT arg_max(p.adj_close, p.idx) FROM dm p
                WHERE p.instrument_id = m.instrument_id AND p.idx <= m.hi
                  AND p.adj_close IS NOT NULL) AS close_at_hi
        FROM members m LEFT JOIN dm d ON d.instrument_id = m.instrument_id AND d.idx = m.hi
        WHERE m.hi < m.last_row
          AND NOT coalesce(NOT d.imprecise AND d.tradable
                           AND d.adj_open IS NOT NULL AND d.adj_close IS NOT NULL, false)
    """)
    con.execute(f"""
        UPDATE members SET hi2 = least({final}, members.hi + {rules.cashout}),
                           last_close = h.close_at_hi
        FROM halt_exits h WHERE members.instrument_id = h.instrument_id
    """)


def _instruments(con: Any, cal: list[date]) -> list[Instrument]:
    rows = con.execute(
        "SELECT instrument_id, mic, lo, hi2 FROM members ORDER BY 1"
    ).fetchall()
    final = len(cal) - 1
    return [
        Instrument(
            instrument_id,
            venue=VENUES.get(mic or "", "other"),
            buy_lot_size=1,
            tick_size=Decimal("0.0001"),
            settlement="t0",
            currency="USD",
            listed_on=cal[lo],
            delisted_on=cal[hi2 + 1] if hi2 < final else None,
        )
        for instrument_id, mic, lo, hi2 in rows
    ]


def _features(con: Any, cal: list[date]) -> list[Feature]:
    """Market cap at each week-end a stock ranks in the buffer; None the week it drops out."""
    rows = con.execute("""
        SELECT instrument_id, idx, market_cap FROM (
            SELECT m.instrument_id, w.idx, t.market_cap,
                   lag(t.market_cap IS NOT NULL, 1, false)
                       OVER (PARTITION BY m.instrument_id ORDER BY w.idx) AS was_in
            FROM members m JOIN we w ON w.idx BETWEEN m.lo AND m.hi2
            LEFT JOIN top t ON t.instrument_id = m.instrument_id AND t.idx = w.idx
        ) WHERE market_cap IS NOT NULL OR was_in
    """).fetchall()
    return [
        Feature(
            instrument_id,
            MARKET_CAP,
            cap,
            _close_time(cal[idx]),
            version=SNAPSHOT_VERSION,
        )
        for instrument_id, idx, cap in rows
    ]


def _daily(con: Any, cal: list[date]) -> Iterator[DailyPrice]:
    reader = con.sql("""
        SELECT s.idx, m.instrument_id, s.idx > m.hi AS cashout, m.last_close,
               d.adj_open, d.adj_close, d.tradable, d.imprecise,
               m.hi < m.last_row AS halt_exit
        FROM members m JOIN sess s ON s.idx BETWEEN m.lo AND m.hi2
        LEFT JOIN dm d ON d.instrument_id = m.instrument_id AND d.idx = s.idx
        ORDER BY s.idx, m.instrument_id
    """).to_arrow_reader(200_000)
    for batch in reader:
        columns = batch.to_pydict()
        for (
            idx,
            sid,
            cashout,
            last_close,
            adj_open,
            adj_close,
            tradable,
            imprecise,
            halt_exit,
        ) in zip(*columns.values(), strict=True):
            session = cal[idx]
            if cashout:
                px = _price(last_close)
                yield DailyPrice(
                    session, sid, px, px,
                    buy_at_open="no", sell_at_open="yes", buy_reason="delisted",
                    evidence=HALT_EXIT_EVIDENCE if halt_exit else
                    "synthetic sell-only session at the last vendor close after the "
                    "IndexOne history ends",
                )  # fmt: skip
            elif imprecise:
                yield DailyPrice(
                    session, sid, None, None,
                    buy_at_open="no", sell_at_open="no",
                    buy_reason="no_price", sell_reason="no_price", suspended=True,
                    evidence="IndexOne price flagged imprecise by the cleaner (below $0.50 or "
                    "a frozen adjusted close); treated as a halt",
                )  # fmt: skip
            elif adj_close is None:
                yield DailyPrice(
                    session, sid, None, None,
                    buy_at_open="no", sell_at_open="no",
                    buy_reason="no_price", sell_reason="no_price", suspended=True,
                    evidence="no IndexOne EOD close for this session; treated as a halt",
                )  # fmt: skip
            elif tradable and adj_open is not None:
                yield DailyPrice(
                    session, sid, _price(adj_open), _price(adj_close),
                    evidence="IndexOne EOD: volume > 0 with positive open and close",
                    adjusted_close=adj_close,
                )  # fmt: skip
            else:
                yield DailyPrice(
                    session, sid, _price(adj_open), _price(adj_close),
                    buy_at_open="no", sell_at_open="no",
                    buy_reason="no_trading", sell_reason="no_trading",
                    evidence="IndexOne EOD: zero volume or no open",
                    adjusted_close=adj_close,
                )  # fmt: skip


def _next_session(market: Path, last: date) -> date:
    import pyarrow.parquet as pq

    days = [
        date(int(d[:4]), int(d[4:6]), int(d[6:]))
        for f in sorted((market / "tushare").glob("*_tradecal/*.parquet"))
        for d, is_open in zip(
            *pq.read_table(f, columns=["cal_date", "is_open"]).to_pydict().values(),
            strict=True,
        )
        if is_open == 1
    ]
    later = sorted(d for d in days if d > last)
    if later:
        return later[0]
    # The calendar ends at the download date. `next_session` only labels a target decided at
    # the final close, so the next weekday is an acceptable stand-in.
    following = last + timedelta(days=1)
    while following.weekday() >= 5:
        following += timedelta(days=1)
    print(f"warning: calendar ends at {last}; using {following} as the next session")
    return following


def build(
    market: Path,
    out_root: Path,
    work: Path,
    rules: UniverseRules,
    end: date | None = None,
    name_prefix: str | None = None,
) -> Path:
    """Write the snapshot to `out_root/<name_prefix>-<clean daily hash>/`. `name_prefix`
    defaults to `us-top<buffer>`; a truncated snapshot (`end`) must name its own prefix so it
    can never be mistaken for the full one."""
    if end is not None and name_prefix is None:
        raise SystemExit("a snapshot cut at --end needs its own --name-prefix")
    clean = market / "clean"
    manifest = json.loads((clean / "clean.json").read_text())
    con = connect(work)
    cal: list[date] = [r[0] for r in con.execute(
        f"SELECT DISTINCT session FROM {_daily_source(clean, end)} ORDER BY 1"
    ).fetchall()]  # fmt: skip
    statements = None if rules.eligibility is None else _statements(market)
    _prepare(con, clean, [d.isoformat() for d in cal], rules, end, statements)
    counts = con.execute("SELECT count(*), sum(hi2 - lo + 1) FROM members").fetchone()
    assert counts is not None
    n_members, n_rows = counts
    print(f"{n_members} instruments, {n_rows} daily rows, {len(cal)} sessions")
    if statements is not None:
        flags = ["foreign_isin", "cap_mismatch", "class_dup"]
        if rules.eligibility in (US_ELIGIBLE_2, US_ELIGIBLE_3):
            sources = ("statement_shares", "raw_close", "spin_off")
            flags += ["copy", "scale_unknown"] + [
                f"cap_source = '{s}'" for s in sources
            ]
        for flag in flags:
            found = con.execute(
                f"SELECT count(DISTINCT instrument_id), count(*) FROM elig WHERE {flag}"
            ).fetchone()
            assert found is not None
            print(f"{rules.eligibility} {flag}: {found[0]} instruments, "
                  f"{found[1]} week-end stock-sessions")  # fmt: skip
    if rules.eligibility in (US_ELIGIBLE_2, US_ELIGIBLE_3):
        found = con.execute(
            "SELECT count(DISTINCT instrument_id), count(*) FROM rebuilt"
        ).fetchone()
        assert found is not None
        print(f"{rules.eligibility} rebuilt prices: {found[0]} instruments, "
              f"{found[1]} rows")  # fmt: skip
    if rules.halt_exit is not None:
        exits = con.execute(
            "SELECT instrument_id FROM halt_exits ORDER BY 1"
        ).fetchall()
        print(f"{rules.halt_exit}: {len(exits)} spans end in a halt: "
              f"{', '.join(r[0] for r in exits)}")  # fmt: skip

    prefix = f"us-top{rules.buffer}" if name_prefix is None else name_prefix
    out = out_root / f"{prefix}-{manifest['outputs']['daily.parquet'][:12]}"
    if out.exists():
        raise SystemExit(f"{out} already exists; delete it to rebuild")
    instruments = _instruments(con, cal)
    features = _features(con, cal)
    print(f"{len(features)} market-cap observations")
    evidence = {
        "finqc_snapshot": f"us_large_cap:v{SNAPSHOT_VERSION}",
        "clean_ruleset": manifest["ruleset_version"],
        "clean_daily_sha256": manifest["outputs"]["daily.parquet"],
        "clean_instruments_sha256": manifest["outputs"]["instruments.parquet"],
        "universe_rules": rules.evidence(),
        "prices": "IndexOne split- and dividend-adjusted open/close; shares in adjusted units",
    }
    if end is not None:
        evidence["end"] = end.isoformat()
    if statements is not None:
        evidence["eligibility_statements"] = f"fundamentals/ttm/{statements.name}"
    with SnapshotWriter(
        out,
        sessions=cal,
        next_session=_next_session(market, cal[-1]),
        instruments=instruments,
        features=features,
        close_times={d: _close_time(d) for d in cal},
        source_evidence=evidence,
    ) as writer:
        writer.add(_daily(con, cal))
    print(f"snapshot {writer.snapshot_id} -> {out}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--market", type=Path, default=Path("data/market/us"))
    parser.add_argument("--out", type=Path, default=Path("data/snapshots"))
    parser.add_argument(
        "--work", type=Path, default=Path("data/runs/snapshot/us.duckdb")
    )
    parser.add_argument("--buffer", type=int, default=UniverseRules.buffer)
    parser.add_argument(
        "--end",
        type=date.fromisoformat,
        help="keep only sessions on or before this date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--name-prefix", help="output directory prefix (default us-top<buffer>)"
    )
    parser.add_argument(
        "--eligibility",
        choices=ELIGIBILITY_RULES,
        help="rank only stock-sessions this rule admits (default: all)",
    )
    parser.add_argument(
        "--halt-exit",
        choices=HALT_EXIT_RULES,
        help="cash out spans that end in a halt (default: off)",
    )
    args = parser.parse_args()
    build(
        args.market,
        args.out,
        args.work,
        UniverseRules(
            buffer=args.buffer, eligibility=args.eligibility, halt_exit=args.halt_exit
        ),
        end=args.end,
        name_prefix=args.name_prefix,
    )


if __name__ == "__main__":
    main()
