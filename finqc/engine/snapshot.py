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
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from trademaster.backtest import DailyPrice, Feature, Instrument, SnapshotWriter

from finqc.engine.adapters import MARKET_CAP
from finqc.features.pit import VINTAGE_FORMAT
from finqc.ingest.tables import connect

NEW_YORK = ZoneInfo("America/New_York")
VENUES = {"XNYS": "nyse", "XNAS": "nasdaq"}
SNAPSHOT_VERSION = "2"  # 2: imprecise rows are halts, not prices
US_ELIGIBLE = "us_eligible@1"
ELIGIBILITY_RULES = (US_ELIGIBLE,)
CAP_RATIO = 5.0  # us_eligible@1: implied / statement shares must lie in [1/5, 5].
STATEMENT_MAX_AGE = 456  # Days after the period end, as `FundamentalTable`.
CLASS_CAP_TOLERANCE = 0.02  # us_eligible@1: same-issuer cap gap of one company.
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
        for flag in ("foreign_isin", "cap_mismatch", "class_dup"):
            found = con.execute(
                f"SELECT count(DISTINCT instrument_id), count(*) FROM elig WHERE {flag}"
            ).fetchone()
            assert found is not None
            print(f"{rules.eligibility} {flag}: {found[0]} instruments, "
                  f"{found[1]} week-end stock-sessions")  # fmt: skip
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
