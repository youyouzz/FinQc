"""Impact of `us_eligible@2` on the research universe, item by item (diagnostic, no returns).

Compares the market-cap-weighted top 500 of two research snapshots at every month's first
session from 2011-01-07 to 2019-12 (108 rebalances), as R0e would see it: each stock's latest
published `market_cap` feature at that close, the 500 largest, weights cap / sum. Only market
caps are read, never prices or returns.

    .venv/bin/python notebooks/elig3_impact.py \
        --old data/snapshots/us-disc2019-elig2-b23b91a92c33 \
        --new data/snapshots/us-disc2019-elig3-b23b91a92c33 \
        --work data/runs/snapshot/us-disc2019-elig3.duckdb

`--work` is the producer's work database of the new snapshot: its `elig` table says which rule
touched which stock-session (copy, cap source, class kept) and `rebuilt` which rows were rebuilt.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import duckdb

START = "2011-01-07"
TOP = 500


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--old", type=Path, required=True)
    parser.add_argument("--new", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument(
        "--instruments",
        type=Path,
        default=Path("data/market/us/clean/instruments.parquet"),
    )
    args = parser.parse_args()
    con = duckdb.connect()
    con.execute("SET TimeZone = 'America/New_York'")
    con.execute(f"ATTACH '{args.work}' AS w (READ_ONLY)")
    for tag, snap in (("old", args.old), ("new", args.new)):
        m = json.loads((snap / "manifest.json").read_text())
        con.execute(f"""
            CREATE TABLE f_{tag} AS
            SELECT instrument_id, CAST(available_at AS DATE) AS day, value
            FROM read_parquet('{snap / m["features"]["file"]}') WHERE name = 'market_cap'
        """)
    # Month's first session on or after START, from the work database's calendar.
    con.execute(f"""
        CREATE TABLE reb AS
        SELECT min(session) AS t FROM w.sess WHERE session >= DATE '{START}'
        GROUP BY year(session), month(session)
    """)
    for tag in ("old", "new"):
        con.execute(f"""
            CREATE TABLE top_{tag} AS
            WITH latest AS (
                SELECT r.t, f.instrument_id, arg_max_null(f.value, f.day) AS cap
                FROM reb r JOIN f_{tag} f ON f.day <= r.t
                GROUP BY r.t, f.instrument_id
            ), ranked AS (
                SELECT *, row_number() OVER (PARTITION BY t ORDER BY cap DESC, instrument_id)
                    AS rk
                FROM latest WHERE cap IS NOT NULL
            )
            SELECT t, instrument_id, cap, cap / sum(cap) OVER (PARTITION BY t) AS weight
            FROM ranked WHERE rk <= {TOP}
        """)
    con.execute("""
        CREATE TABLE both_ AS
        SELECT coalesce(o.t, n.t) AS t, coalesce(o.instrument_id, n.instrument_id) AS sid,
               coalesce(o.weight, 0) AS w_old, coalesce(n.weight, 0) AS w_new,
               o.cap AS cap_old, n.cap AS cap_new
        FROM top_old o FULL JOIN top_new n USING (t, instrument_id)
    """)
    # The work row of each stock at the latest week-end on or before the rebalance.
    con.execute("""
        CREATE TABLE tag AS
        SELECT r.t, e.instrument_id AS sid, arg_max(e.cap_source, e.idx) AS cap_source,
               arg_max(e.copy, e.idx) AS copy, arg_max(e.class_dup, e.idx) AS class_dup,
               arg_max(e.eligible, e.idx) AS eligible, arg_max(e.market_cap, e.idx) AS vendor,
               arg_max(e.scale_unknown, e.idx) AS scale_unknown, arg_max(e.r, e.idx) AS r,
               arg_max(e.cap, e.idx) AS cap, arg_max(e.issuer, e.idx) AS issuer,
               arg_max(e.session, e.idx) AS week_end
        FROM reb r JOIN w.elig e
          ON e.session <= r.t AND e.session > r.t - INTERVAL 7 DAY
        GROUP BY r.t, e.instrument_id
    """)
    con.execute("""
        CREATE TABLE rebuilt_at AS
        SELECT DISTINCT t.t, t.sid FROM tag t JOIN w.rebuilt b
          ON b.instrument_id = t.sid AND b.session = t.week_end
    """)
    con.execute(f"""
        CREATE TABLE sym AS SELECT instrument_id AS sid, symbol, name
        FROM read_parquet('{args.instruments}')
    """)
    n = con.execute("SELECT count(*) FROM reb").fetchone()
    print(f"rebalances: {n[0] if n else 0}")
    overall = con.execute("""
        SELECT avg(overlap), min(overlap), avg(half_l1), max(half_l1) FROM (
            SELECT t, count(*) FILTER (WHERE w_old > 0 AND w_new > 0) / 500.0 AS overlap,
                   0.5 * sum(abs(w_new - w_old)) AS half_l1
            FROM both_ GROUP BY t)
    """).fetchone()
    assert overall is not None
    print("overall: mean overlap {:.4f}, min {:.4f}; half-L1 mean {:.4f}, max {:.4f}".format(
        *overall))  # fmt: skip
    items = {
        "1 copy (dropped)": "x.copy",
        "2 price scale (corrected or unchecked)": (
            "x.cap_source IN ('statement_shares', 'raw_close') OR x.scale_unknown"
        ),
        "3a spin-off with r < 0.5 (some are a split and a spin-off)": (
            "x.cap_source = 'spin_off' AND x.r < 0.5"
        ),
        "3 spin-off": "x.cap_source = 'spin_off'",
        "5 rebuilt": "rb.sid IS NOT NULL",
    }
    for label, cond in items.items():
        report(con, label, cond)
    report_classes(con)
    print("\nremaining membership changes (entries/exits not tagged above), by name:")
    rows = con.execute("""
        SELECT s.symbol, count(*) FILTER (WHERE b.w_old = 0) AS entries,
               count(*) FILTER (WHERE b.w_new = 0) AS exits,
               round(avg(b.w_new) * 100, 3), round(avg(b.w_old) * 100, 3)
        FROM both_ b JOIN sym s ON s.sid = b.sid LEFT JOIN tag x ON x.t = b.t AND x.sid = b.sid
        LEFT JOIN rebuilt_at rb ON rb.t = b.t AND rb.sid = b.sid
        WHERE (b.w_old = 0 OR b.w_new = 0)
          AND NOT coalesce(
              x.copy OR x.scale_unknown OR x.cap_source <> 'vendor' OR rb.sid IS NOT NULL,
              false,
          )
        GROUP BY 1 ORDER BY entries + exits DESC LIMIT 25
    """).fetchall()
    for r in rows:
        print("  ", r)


def report(con: duckdb.DuckDBPyConnection, label: str, cond: str) -> None:
    """Stocks the rule touched at a rebalance, with their weights before and after."""
    summary = con.execute(f"""
        WITH hit AS (
            SELECT b.* FROM both_ b JOIN tag x ON x.t = b.t AND x.sid = b.sid
            LEFT JOIN rebuilt_at rb ON rb.t = b.t AND rb.sid = b.sid
            WHERE {cond}
        ), by_t AS (
            SELECT r.t, coalesce(sum(h.w_old), 0) AS w_old, coalesce(sum(h.w_new), 0) AS w_new,
                   count(h.sid) FILTER (WHERE h.w_old > 0 AND h.w_new = 0) AS out_,
                   count(h.sid) FILTER (WHERE h.w_old = 0 AND h.w_new > 0) AS in_
            FROM reb r LEFT JOIN hit h ON h.t = r.t GROUP BY r.t
        )
        SELECT avg(w_old), max(w_old), avg(w_new), max(w_new), avg(out_), avg(in_),
               (SELECT count(DISTINCT sid) FROM hit)
        FROM by_t
    """).fetchone()
    assert summary is not None
    print(f"\n{label}: {summary[6]} stocks in either top 500; weight old mean "
          f"{summary[0]:.3%} max {summary[1]:.3%}, new mean {summary[2]:.3%} max "
          f"{summary[3]:.3%}; per rebalance {summary[4]:.1f} out, {summary[5]:.1f} in")  # fmt: skip
    rows = con.execute(f"""
        SELECT s.symbol, s.name[:28], count(*) AS n,
               round(avg(b.w_old) * 100, 3), round(max(b.w_old) * 100, 3),
               round(avg(b.w_new) * 100, 3), round(max(b.w_new) * 100, 3),
               round(median(x.cap / x.vendor), 3), min(b.t), max(b.t)
        FROM both_ b JOIN tag x ON x.t = b.t AND x.sid = b.sid JOIN sym s ON s.sid = b.sid
        LEFT JOIN rebuilt_at rb ON rb.t = b.t AND rb.sid = b.sid
        WHERE {cond}
        GROUP BY 1, 2 ORDER BY sum(abs(b.w_new - b.w_old)) DESC LIMIT 25
    """).fetchall()
    print("   symbol, name, rebalances, old mean%, old max%, new mean%, new max%, "
          "cap/vendor, first, last")  # fmt: skip
    for r in rows:
        print("  ", r)


def report_classes(con: duckdb.DuckDBPyConnection) -> None:
    """Share classes: companies (one US issuer) with more than one class in either top 500
    or a different class kept than in the old snapshot."""
    rows = con.execute("""
        WITH classes AS (
            SELECT t, issuer FROM tag WHERE issuer IS NOT NULL AND NOT copy
            GROUP BY t, issuer HAVING count(*) > 1
        ), cls AS (
            SELECT b.t, x.issuer, b.sid, b.w_old, b.w_new FROM both_ b
            JOIN tag x ON x.t = b.t AND x.sid = b.sid
            JOIN classes k ON k.t = b.t AND k.issuer = x.issuer
        ), multi AS (
            SELECT t, issuer FROM cls GROUP BY t, issuer
            HAVING count(*) FILTER (WHERE w_old > 0) <> count(*) FILTER (WHERE w_new > 0)
                OR bool_or((w_old > 0) <> (w_new > 0))
        )
        SELECT s.symbol, count(*) AS n, round(avg(c.w_old) * 100, 3), round(avg(c.w_new) * 100, 3),
               count(*) FILTER (WHERE c.w_old > 0 AND c.w_new = 0) AS dropped,
               count(*) FILTER (WHERE c.w_old = 0 AND c.w_new > 0) AS added
        FROM cls c JOIN multi USING (t, issuer) JOIN sym s ON s.sid = c.sid
        GROUP BY 1 ORDER BY 1
    """).fetchall()
    print("\n4 share classes (companies whose kept classes changed): symbol, rebalances, "
          "old mean%, new mean%, dropped, added")  # fmt: skip
    for r in rows:
        print("  ", r)
    flips = con.execute("""
        WITH kept AS (
            SELECT x.issuer, b.t, string_agg(b.sid, ',' ORDER BY b.sid) AS kept, w
            FROM (SELECT t, sid, w_new, 'new' AS w FROM both_ WHERE w_new > 0
                  UNION ALL SELECT t, sid, w_old, 'old' FROM both_ WHERE w_old > 0) b
            JOIN tag x ON x.t = b.t AND x.sid = b.sid WHERE x.issuer IS NOT NULL
            GROUP BY 1, 2, 4
        )
        SELECT w, count(*) FROM (
            SELECT w, issuer, kept, lag(kept) OVER (PARTITION BY w, issuer ORDER BY t) AS prev
            FROM kept) WHERE prev IS NOT NULL AND prev <> kept
          AND issuer IN (SELECT issuer FROM tag WHERE NOT copy GROUP BY issuer, t
                         HAVING count(*) > 1)
        GROUP BY 1
    """).fetchall()
    print(
        "   class-set changes between consecutive rebalances (multi-class issuers):",
        flips,
    )


if __name__ == "__main__":
    main()
