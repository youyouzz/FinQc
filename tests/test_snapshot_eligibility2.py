"""`us_eligible@2` and `@3` of the US snapshot producer: copied histories out, vendor market
caps on a wrong price basis corrected, the most traded share class kept with stickiness, and
rows that are imprecise only through rounding rebuilt from raw prices; @3 keeps a copy whose
original is unusable and stops a ghost correction once the vendor's cap is right. Small
synthetic market, as `test_snapshot_eligibility.py`."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from test_snapshot_end import load, weekdays, write

from finqc.engine import snapshot as producer

DAYS = weekdays(date(2024, 1, 1), 30)  # Week-ends at 4, 9, 14, 19, 24, 29.
WEEK_ENDS = [DAYS[i] for i in (4, 9, 14, 19, 24, 29)]
END = DAYS[19]
VINTAGE = "20240301T000000Z.parquet"
TURNOVER = 0.01  # Daily dollar volume / true cap of an ordinary stock.
ADJ_RATIO = 0.0171  # REBUILT's true adjusted / raw price: below $0.50 once rounded.
PRICE_UNIT = 100_000_000  # Prices in the snapshot's market file are integers of 1e-8.


@dataclass(frozen=True)
class Stock:
    """A synthetic stock. Its true cap is `close * shares`; the vendor's columns follow
    `r` (`split_adj_close / close`), `vendor_shares` (the vendor's cap is `split_adj_close *
    vendor_shares`) and `statement_shares`. Assets equal the true cap on the first day over
    `dear`. From `DAYS[change_at]` on, `r_after` and `vendor_after` replace `r` and the
    vendor's shares, and a new statement multiplies assets by `assets_after`."""

    price: float
    shares: float
    r: float = 1.0
    vendor_shares: float | None = None  # Default: shares / r (a consistent vendor).
    statement_shares: float | None = None  # Default: vendor_shares; None: no statement.
    statement: bool = True
    isin: str | None = "US0000000000"
    cap: bool = True  # The vendor has a market cap.
    turnover: float = TURNOVER
    dear: float = 1.0  # True cap / total assets on the first day.
    # Rows DAYS[:copy_until] copy this stock's trading at `copy_scale` times its price.
    copy_of: str | None = None
    copy_scale: float = 1.0
    copy_until: int = len(DAYS)
    # Daily dollar volume by session, overriding turnover.
    dollars: tuple[float, ...] = ()
    change_at: int = len(DAYS)
    r_after: float | None = None
    vendor_after: float | None = None  # Default: shares / r_after, or unchanged.
    assets_after: float = 1.0

    def vendor(self) -> float:
        return (
            self.shares / self.r if self.vendor_shares is None else self.vendor_shares
        )

    def on(self, i: int) -> tuple[float, float]:
        """`r` and the vendor's shares on day `i`."""
        if i < self.change_at:
            return self.r, self.vendor()
        if self.vendor_after is not None:
            return self.r_after or self.r, self.vendor_after
        if self.r_after is not None:
            return self.r_after, self.shares / self.r_after
        return self.r, self.vendor()


def isin(issuer: int, issue: str = "10") -> str:
    return f"US{issuer:06d}{issue}00"


def steps(first: float, then: float, at: int = 10) -> tuple[float, ...]:
    return tuple(first if i < at else then for i in range(len(DAYS)))


B = 1e9
STOCKS: dict[str, Stock] = {
    # Ordinary stocks: they set the anchors (log cap / assets 0, log turnover ln 0.01).
    **{f"N{i}": Stock(price=20.0 + i, shares=(5 + i) * 0.1 * B, isin=isin(100 + i))
       for i in range(8)},
    # Rule 1. W2 copies W1's trading at 50 times the price (WW INTERNATIONAL INC-NEW). J2
    # copies J1, which has no market cap, so J2 is the company's only priced record. L2 copies
    # L1 until DAYS[10], then trades on its own. MY2 copies MY1, which has a foreign ISIN
    # (Mylan, VTRS): @2 drops the company, @3 ranks MY2. P2 copies P1 at 50 times the price;
    # P1 closes under $5, and the copy, which trades the same, stays out under @3 too.
    "W1": Stock(price=20.0, shares=0.2 * B, isin=isin(200)),
    "W2": Stock(price=20.0, shares=0.2 * B, isin=isin(200, "20"), copy_of="W1",
                copy_scale=50.0, vendor_shares=0.2 * B),
    "J1": Stock(price=30.0, shares=0.43 * B, isin=isin(201), cap=False),
    "J2": Stock(price=30.0, shares=0.43 * B, isin=isin(202), copy_of="J1"),
    "L1": Stock(price=25.0, shares=0.3 * B, isin=isin(203)),
    "L2": Stock(price=26.0, shares=0.28 * B, isin=isin(204), copy_of="L1", copy_until=10),
    "MY1": Stock(price=35.0, shares=0.45 * B, isin="NL0000000010"),
    "MY2": Stock(price=35.0, shares=0.45 * B, isin=isin(205), copy_of="MY1"),
    "P1": Stock(price=4.0, shares=0.32 * B, isin=isin(206)),
    "P2": Stock(price=4.0, shares=0.32 * B, isin=isin(207), copy_of="P1", copy_scale=50.0,
                vendor_shares=0.3 * B),
    # Rule 2. GHOST: a later 1-for-20 reverse split scaled the price, not the shares, and the
    # vendor's shares are 2.5 times off the statement's (TDW): the vendor cap is 8 times the
    # truth on both anchors, the statement cap is the truth. GHOSTX: a ghost without a
    # statement, which cannot be checked. RESTATED: a genuine later 1-for-10 (GE, SIRI).
    # LOWFLOAT: genuine after a later 1-for-4 but thinly traded (Sculptor): one anchor only.
    # DEAR: genuine after a later 1-for-10, 4 times dearer and 4 times thinner than usual
    # (ANGI): both anchors, but short of the summed excess. VALHI: genuine after a later
    # 1-for-10, 13.5 times thinner but only twice as dear: summed excess enough, valuation
    # excess short of 1. SILENT: a ghost that never trades (BGMS), so turnover cannot be
    # measured. GHOSTR: a ghost whose statement shares are 3 times the truth: the raw close
    # times the vendor's shares is nearer the anchors. RJUMP: a ghost at 10 times the truth
    # with r = 40 until DAYS[12], then r = 4 and the vendor cap right; the vendor's share
    # count does not move, only the jump in r restarts the evidence. GFIX: a ghost whose
    # vendor restates its shares to the new basis from DAYS[20] (comScore 2013): @2 keeps
    # dividing the right cap by 20, @3 restarts the evidence. SHELL: a genuine 1-for-6 that
    # looks like a ghost (dear and thin) until a merger multiplies its assets 160-fold from
    # DAYS[20] (Harbinger 2011): @2 keeps dividing by 6, @3 reads the row's own valuation.
    "GHOST": Stock(price=10.0, shares=0.15 * B, r=20.0, vendor_shares=0.06 * B,
                   statement_shares=0.15 * B, isin=isin(300)),
    "GHOSTX": Stock(price=12.0, shares=0.1 * B, r=20.0, vendor_shares=0.1 * B,
                    statement=False, isin=isin(301)),
    "RESTATED": Stock(price=8.0, shares=1.0 * B, r=10.0, isin=isin(302)),
    "LOWFLOAT": Stock(price=15.0, shares=0.4 * B, r=4.0, turnover=TURNOVER / 20,
                      isin=isin(303)),
    "SILENT": Stock(price=9.0, shares=0.1 * B, r=50.0, vendor_shares=0.1 * B,
                    dollars=steps(0.0, 0.0), isin=isin(305)),
    "DEAR": Stock(price=17.0, shares=0.45 * B, r=10.0, turnover=TURNOVER / 4, dear=4.0,
                  isin=isin(304)),
    "VALHI": Stock(price=19.0, shares=0.35 * B, r=10.0, turnover=TURNOVER / 13.5,
                   dear=2.0, isin=isin(306)),
    "GHOSTR": Stock(price=11.0, shares=0.2 * B, r=20.0, vendor_shares=0.2 * B,
                    statement_shares=0.6 * B, isin=isin(307)),
    "RJUMP": Stock(price=13.0, shares=0.24 * B, r=40.0, vendor_shares=0.06 * B,
                   change_at=12, r_after=4.0, vendor_after=0.06 * B, isin=isin(308)),
    "GFIX": Stock(price=14.0, shares=0.26 * B, r=20.0, vendor_shares=0.26 * B,
                  statement_shares=0.26 * B / 20**0.5, change_at=20,
                  vendor_after=0.26 * B / 20, isin=isin(309)),
    "SHELL": Stock(price=16.0, shares=0.28 * B, r=6.0, turnover=TURNOVER / 40, dear=40.0,
                   change_at=20, assets_after=160.0, isin=isin(310)),
    # Rule 3. SPIN: a later spin-off scaled the price by 0.55, not the shares (ABT): V / r.
    # SPINADJ: the vendor scaled its shares too (AT&T). SPLIT: a later 2-for-1, consistent.
    # DEEP: r below 0.4 is left alone.
    "SPIN": Stock(price=40.0, shares=0.5 * B, r=0.55, vendor_shares=0.5 * B,
                  isin=isin(400)),
    "SPINADJ": Stock(price=30.0, shares=0.5 * B, r=0.7, statement_shares=0.5 * B,
                     isin=isin(401)),
    "SPLIT": Stock(price=50.0, shares=0.35 * B, r=0.5, isin=isin(402)),
    "DEEP": Stock(price=45.0, shares=0.3 * B, r=0.35, vendor_shares=0.3 * B, isin=isin(403)),
    "STOCKDIV": Stock(price=33.0, shares=0.33 * B, r=1 / 1.05**3, isin=isin(404)),
    # Rule 4. BRKA / BRKB: one company; BRKA trades 30 times more but costs 600 times as much
    # a share, so BRKB is kept. CLA / CLB: CLB trades more at first; from DAYS[10] CLA trades
    # 1.2 times CLB, not enough to replace it. CLC / CLD: CLC trades 5 times CLD from DAYS[12]
    # and replaces it. MEMA / MEMB: caps 3% apart in the week ending DAYS[14] only; the link
    # holds and MEMB, which trades less, never ranks.
    # Rule 3 misreads a later stock dividend as a spin-off (B1, not fixed): STOCKDIV's
    # vendor cap is right, its r = 1 / 1.05^3 is no split ratio, so the cap is overstated.
    "BRKA": Stock(price=6000.0, shares=0.05 * B, isin=isin(500, "10"),
                  dollars=steps(6e6, 6e6)),
    "BRKB": Stock(price=10.0, shares=30.0 * B, isin=isin(500, "20"),
                  dollars=steps(2e5, 2e5)),
    "CLA": Stock(price=20.0, shares=0.25 * B, isin=isin(501, "10"),
                 dollars=steps(1e6, 1.8e6)),
    "CLB": Stock(price=20.0, shares=0.25 * B, isin=isin(501, "20"),
                 dollars=steps(1.5e6, 1.5e6)),
    "CLC": Stock(price=22.0, shares=0.25 * B, isin=isin(502, "10"),
                 dollars=steps(1.1e6, 7e6, at=12)),
    "CLD": Stock(price=22.0, shares=0.25 * B, isin=isin(502, "20"),
                 dollars=steps(1.3e6, 1.3e6)),
    "MEMA": Stock(price=24.0, shares=0.25 * B, isin=isin(503, "10"),
                  dollars=steps(2.2e6, 2.2e6)),
    "MEMB": Stock(price=24.0, shares=0.25 * B, isin=isin(503, "20"),
                  dollars=steps(8e5, 8e5)),
    # Rule 5. REBUILT: adjusted prices round to 2 decimals below $0.50 (NVDA 2011-2014); the
    # cleaner flags them adj_imprecise. STUCK: same, but a frozen adjusted close. REBUILT2:
    # like REBUILT, with r doubling from DAYS[22] (a later split's factor no longer applies).
    "REBUILT": Stock(price=20.0, shares=0.6 * B, r=ADJ_RATIO, isin=isin(600)),
    "STUCK": Stock(price=21.0, shares=0.8 * B, r=ADJ_RATIO, isin=isin(601)),
    "REBUILT2": Stock(price=12.0, shares=0.55 * B, r=ADJ_RATIO, change_at=22,
                      r_after=2 * ADJ_RATIO, isin=isin(602)),
}  # fmt: skip
MEMB_GAP = range(10, 25)  # MEMB's vendor cap is 3% above MEMA's: week-ends 14, 19, 24.
STUCK_FROM = 6  # STUCK's adjusted close is frozen from DAYS[6] on.


def close_of(sid: str, i: int) -> float:
    """Raw close: the own price (or the copied one, scaled), drifting so windows see variety."""
    s = STOCKS[sid]
    if s.copy_of is not None and i < s.copy_until:
        return close_of(s.copy_of, i) * s.copy_scale
    return round(s.price * (1 + 0.004 * i + 0.003 * math.sin(i + len(sid))), 2)


def true_cap(sid: str, i: int) -> float:
    s = STOCKS[sid]
    if s.copy_of is not None and i < s.copy_until:
        return true_cap(s.copy_of, i)
    return close_of(sid, i) * s.shares


def dollar_volume(sid: str, i: int) -> float:
    s = STOCKS[sid]
    if s.copy_of is not None and i < s.copy_until:
        return dollar_volume(s.copy_of, i)
    return s.dollars[i] if s.dollars else s.turnover * true_cap(sid, i)


def vendor_cap(sid: str, i: int) -> float:
    """The vendor's market cap: split-adjusted close times the vendor's shares."""
    s = STOCKS[sid]
    r, shares = s.on(i)
    cap = r * close_of(sid, i) * shares
    if sid == "MEMB" and i in MEMB_GAP:
        cap *= 1.03
    if s.copy_of is not None and i < s.copy_until and s.copy_scale == 1.0:
        cap = vendor_cap(s.copy_of, i) if STOCKS[s.copy_of].cap else cap
    return cap


def make_market(root: Path) -> Path:
    market = root / "us"
    write(
        market / "clean" / "instruments.parquet",
        [
            {"instrument_id": sid, "source_id": sid, "symbol": f"{sid}.US",
             "security_type": "Common Stock", "mic": "XNYS", "isin": s.isin,
             "first_session": date(2020, 1, 2)}
            for sid, s in STOCKS.items()
        ],
    )  # fmt: skip
    rows = []
    for i, d in enumerate(DAYS):
        for sid, s in STOCKS.items():
            close = close_of(sid, i)
            split_adj = round(s.on(i)[0] * close, 2)
            adj = split_adj
            stuck = sid == "STUCK" and i >= STUCK_FROM
            if stuck:
                adj = round(s.r * close_of(sid, STUCK_FROM), 2)
            rows.append({
                "instrument_id": sid, "source_id": sid, "symbol": f"{sid}.US", "session": d,
                "open": close, "high": close, "low": close, "close": close,
                "volume": dollar_volume(sid, i) / close,
                "split_adj_close": split_adj, "adj_open": adj, "adj_close": adj,
                "market_cap": vendor_cap(sid, i) if s.cap else None, "tradable": True,
                "price_imprecise": False, "adj_imprecise": adj < 0.5 or stuck,
                "adj_stuck": stuck,
            })  # fmt: skip
    # Only the intended copies trade the same dollar volume on more than a few sessions.
    for a in STOCKS:
        for b, stock in STOCKS.items():
            same = sum(
                abs(math.log(dollar_volume(a, i) / dollar_volume(b, i))) < 0.01
                for i in range(len(DAYS))
                if dollar_volume(a, i) > 0 and dollar_volume(b, i) > 0
            )
            assert a >= b or same <= 3 or stock.copy_of == a, (a, b, same)
    write(market / "clean" / "daily.parquet", rows)
    (market / "clean" / "clean.json").write_text(json.dumps({
        "ruleset_version": "2",
        "outputs": {"daily.parquet": "e" * 64, "instruments.parquet": "f" * 64},
    }))  # fmt: skip
    available = DAYS[0] - timedelta(days=30)
    statements = [
        {"source_id": sid, "symbol": f"{sid}.US", "period_end": available - timedelta(days=30),
         "currency": "USD", "filing_date": available - timedelta(days=1),
         "available_date": available,
         "shares": s.vendor() if s.statement_shares is None else s.statement_shares,
         "total_assets": true_cap(sid, 0) / s.dear}
        for sid, s in STOCKS.items()
        if s.statement
    ] + [
        {"source_id": sid, "symbol": f"{sid}.US",
         "period_end": DAYS[s.change_at] - timedelta(days=20), "currency": "USD",
         "filing_date": DAYS[s.change_at] - timedelta(days=1),
         "available_date": DAYS[s.change_at],
         "shares": s.vendor() if s.statement_shares is None else s.statement_shares,
         "total_assets": true_cap(sid, 0) / s.dear * s.assets_after}
        for sid, s in STOCKS.items()
        if s.statement and s.assets_after != 1.0
    ]  # fmt: skip
    write(market / "fundamentals" / "ttm" / VINTAGE, statements)
    cal = [{"cal_date": d.strftime("%Y%m%d"), "is_open": 1} for d in DAYS]
    cal.append(
        {"cal_date": (DAYS[-1] + timedelta(days=3)).strftime("%Y%m%d"), "is_open": 1}
    )
    write(market / "tushare" / "us_tradecal" / "x.parquet", cal)
    return market


RULES = producer.UniverseRules(
    buffer=100, warmup=3, tail=6, cashout=4, eligibility=producer.US_ELIGIBLE_2
)
RULES_3 = producer.UniverseRules(
    buffer=100, warmup=3, tail=6, cashout=4, eligibility=producer.US_ELIGIBLE_3
)
# @2's output on this market, from the code that built us-disc2019-elig3 (98f3682).
ELIGIBLE_2_ID = "7c8865b5d0e430f33c093c120101244190f5c41ed99ee41599c26971d9d780b0"


@pytest.fixture(scope="module")
def market(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_market(tmp_path_factory.mktemp("elig2"))


def build(
    market: Path, tmp: Path, rules: producer.UniverseRules = RULES, **kwargs: Any
) -> dict[str, Any]:
    name = f"{len(list(tmp.glob('work/*.duckdb')))}.duckdb"
    kwargs.setdefault("name_prefix", "us-elig2")
    return load(
        producer.build(market, tmp / "snaps", tmp / "work" / name, rules, **kwargs)
    )


@pytest.fixture(scope="module")
def snap2(market: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    return build(market, tmp_path_factory.mktemp("snap"))


@pytest.fixture(scope="module")
def snap3(market: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    return build(market, tmp_path_factory.mktemp("snap3"), RULES_3)


@pytest.fixture(params=[2, 3], ids=["v2", "v3"])
def snap(request: pytest.FixtureRequest) -> dict[str, Any]:
    """Both versions: the rules @3 leaves alone behave the same."""
    return request.getfixturevalue(f"snap{request.param}")  # type: ignore[no-any-return]


def caps(snap: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Instrument -> week-end -> published market cap."""
    out: dict[str, dict[str, float]] = {}
    for f in snap["features"]:
        if f["name"] == "market_cap" and f["value"] is not None:
            day = f["available_at"].date().isoformat()
            out.setdefault(f["instrument_id"], {})[day] = f["value"]
    return out


def weeks_of(snap: dict[str, Any], sid: str) -> list[bool]:
    ranked = caps(snap).get(sid, {})
    return [d.isoformat() in ranked for d in WEEK_ENDS]


def cap_ratio(snap: dict[str, Any], sid: str) -> list[float]:
    """Published cap / true cap at each week-end the stock ranks."""
    ranked = caps(snap).get(sid, {})
    return [
        ranked[d.isoformat()] / true_cap(sid, DAYS.index(d))
        for d in WEEK_ENDS
        if d.isoformat() in ranked
    ]


def test_copied_histories_are_dropped_while_the_original_is_priced(
    snap: dict[str, Any],
) -> None:
    # W2 is W1's trading at 50 times the price (and a 50 times cap): never ranked.
    assert weeks_of(snap, "W1") == [True] * 6
    assert weeks_of(snap, "W2") == [False] * 6
    # J1 has no market cap, so its copy J2 stays: the company's only priced record.
    assert weeks_of(snap, "J1") == [False] * 6
    assert weeks_of(snap, "J2") == [True] * 6
    # L2 copies L1 until DAYS[10]: dropped while 15 of the last 21 sessions match (all of
    # them before DAYS[15]), ranked from the first week-end where fewer do.
    assert weeks_of(snap, "L2") == [False, False, True, True, True, True]
    # P1 closes under $5; its copy P2 trades the same and stays out (old WW under $5).
    assert weeks_of(snap, "P1") == [False] * 6
    assert weeks_of(snap, "P2") == [False] * 6


def test_a_copy_stays_when_its_original_is_unusable(
    snap2: dict[str, Any], snap3: dict[str, Any]
) -> None:
    """B2: MY1 has a market cap but a foreign ISIN. @2 drops its copy anyway and the company
    vanishes (Mylan, VTRS 2010-2016); @3 ranks the copy, the only usable priced record."""
    for snap in (snap2, snap3):
        assert weeks_of(snap, "MY1") == [False] * 6
    assert weeks_of(snap2, "MY2") == [False] * 6
    assert weeks_of(snap3, "MY2") == [True] * 6
    assert all(abs(x - 1) < 1e-3 for x in cap_ratio(snap3, "MY2"))


def test_price_scale_errors_are_corrected_by_the_anchors(snap: dict[str, Any]) -> None:
    # Thin trading with r >= 3 and fewer than 4 week-ends with assets cannot be checked: out.
    # From the fourth week-end GHOST is judged a ghost and ranks at the statement cap.
    unchecked = [False, False, False, True, True, True]
    assert weeks_of(snap, "GHOST") == unchecked
    assert all(abs(x - 1) < 1e-3 for x in cap_ratio(snap, "GHOST"))
    assert weeks_of(snap, "GHOSTX") == [False] * 6
    assert weeks_of(snap, "SILENT") == [False] * 6
    # The statement's shares are 3 times off: the raw close times the vendor's shares wins.
    assert weeks_of(snap, "GHOSTR") == unchecked
    assert all(abs(x - 1) < 1e-3 for x in cap_ratio(snap, "GHOSTR"))
    # The jump in r at DAYS[12] restarts the evidence: unchecked before, the vendor's (now
    # right) cap after. Medians over both periods would still read a ghost.
    assert weeks_of(snap, "RJUMP") == [False, False, True, True, True, True]
    assert all(abs(x - 1) < 0.01 for x in cap_ratio(snap, "RJUMP"))
    # Genuine reverse splits keep the vendor cap: at once when they trade normally, after
    # the check when they trade thinly, also when they are dear.
    assert weeks_of(snap, "RESTATED") == [True] * 6
    assert weeks_of(snap, "LOWFLOAT") == unchecked
    assert weeks_of(snap, "DEAR") == unchecked
    # VALHI's summed excess passes but its valuation excess (ln 2) is below 1: not a ghost.
    assert weeks_of(snap, "VALHI") == unchecked
    for sid in ("RESTATED", "LOWFLOAT", "DEAR", "VALHI"):
        assert all(abs(x - 1) < 0.01 for x in cap_ratio(snap, sid))


def test_a_ghost_correction_stops_once_the_vendor_cap_is_right(
    snap2: dict[str, Any], snap3: dict[str, Any]
) -> None:
    """B3: the vendor fixes GFIX's shares from DAYS[20]; SHELL's assets jump 160-fold from
    DAYS[20]. Both are judged ghosts at DAYS[19]. @2's expanding medians keep dividing the
    right cap by r; @3 restarts on the share move and reads SHELL's own valuation."""
    for snap in (snap2, snap3):
        assert weeks_of(snap, "GFIX") == [False, False, False, True, True, True]
        assert weeks_of(snap, "SHELL") == [False, False, False, True, True, True]
    # @2: the statement's shares (on neither basis) beat V / r, still 4.5 times too small.
    assert cap_ratio(snap2, "GFIX") == pytest.approx([1, 20**-0.5, 20**-0.5], rel=1e-3)
    assert cap_ratio(snap3, "GFIX") == pytest.approx([1, 1, 1], rel=1e-3)
    # SHELL is genuine; before the merger it looks like a ghost under both versions.
    assert cap_ratio(snap2, "SHELL") == pytest.approx([1 / 6] * 3, rel=1e-3)
    assert cap_ratio(snap3, "SHELL") == pytest.approx([1 / 6, 1, 1], rel=1e-3)


def test_spin_off_parents_are_corrected_unless_the_vendor_scaled_its_shares(
    snap: dict[str, Any],
) -> None:
    assert len(cap_ratio(snap, "SPIN")) == 6
    assert all(abs(x - 1) < 0.01 for x in cap_ratio(snap, "SPIN"))
    # AT&T-like and a plain later split: the vendor cap is right and stays.
    for sid in ("SPINADJ", "SPLIT"):
        assert all(abs(x - 1) < 0.01 for x in cap_ratio(snap, sid))
    # r below 0.4 is not read as a spin-off: still 35% of the truth.
    assert all(abs(x - 0.35) < 0.01 for x in cap_ratio(snap, "DEEP"))
    # B1 (known, not fixed): a later stock dividend reads as a spin-off, cap overstated 1/r.
    assert cap_ratio(snap, "STOCKDIV") == pytest.approx([1.05**3] * 6, rel=1e-3)


def test_the_kept_share_class_trades_most_and_sticks(snap: dict[str, Any]) -> None:
    assert weeks_of(snap, "BRKB") == [True] * 6
    assert weeks_of(snap, "BRKA") == [False] * 6
    # CLA overtakes CLB by less than twice: CLB stays.
    assert weeks_of(snap, "CLB") == [True] * 6
    assert weeks_of(snap, "CLA") == [False] * 6
    # CLC's median dollar volume passes twice CLD's at DAYS[24] (13 of 25 sessions at 5x).
    assert weeks_of(snap, "CLD") == [True, True, True, True, False, False]
    assert weeks_of(snap, "CLC") == [False, False, False, False, True, True]
    # MEMB's cap drifts 3% away for three weeks; the link holds, MEMB never ranks.
    assert weeks_of(snap, "MEMA") == [True] * 6
    assert weeks_of(snap, "MEMB") == [False] * 6


def test_rounded_adjusted_prices_are_rebuilt_and_trade(snap: dict[str, Any]) -> None:
    assert weeks_of(snap, "REBUILT") == [True] * 6
    rows = {s: r for (s, sid), r in snap["daily"].items() if sid == "REBUILT"}
    # From the warm-up before its first top week (DAYS[4]) on.
    assert sorted(rows) == [d.isoformat() for d in DAYS[1:]]
    errors = []
    for i, day in enumerate(DAYS[1:], start=1):
        row = rows[day.isoformat()]
        assert not row["suspended"] and row["buy_at_open"] == "yes"
        assert row["open"] == row["close"]
        exact = close_of("REBUILT", i) * ADJ_RATIO
        errors.append(abs(row["close"] / PRICE_UNIT / exact - 1))
    # Rounding to 2 decimals is up to 1.5% a row; the rebuilt price is far closer once K
    # averages a few rows.
    vendor = [abs(round(close_of("REBUILT", i) * ADJ_RATIO, 2) / (close_of("REBUILT", i)
              * ADJ_RATIO) - 1) for i in range(10, len(DAYS))]  # fmt: skip
    assert max(errors) < 0.015
    assert max(errors[9:]) < 0.004 < max(vendor)
    # REBUILT2's r doubles at DAYS[22]: K counts only rows since, so the rebuilt price
    # follows at once; 63 rows across the jump would be a third off.
    assert weeks_of(snap, "REBUILT2") == [True] * 6
    errors = []
    for i in range(1, len(DAYS)):
        row = snap["daily"][(DAYS[i].isoformat(), "REBUILT2")]
        exact = close_of("REBUILT2", i) * STOCKS["REBUILT2"].on(i)[0]
        errors.append(abs(row["close"] / PRICE_UNIT / exact - 1))
    assert max(errors) < 0.025  # $0.21 rounds by up to 2.4% a row.
    assert max(errors[21:]) < 0.015
    # A frozen adjusted close is still a halt and does not rank.
    assert weeks_of(snap, "STUCK") == [True, False, False, False, False, False]
    stuck = snap["daily"][(DAYS[STUCK_FROM].isoformat(), "STUCK")]
    assert stuck["suspended"]


def test_the_published_cap_is_the_corrected_one(snap: dict[str, Any]) -> None:
    published = caps(snap)
    day = WEEK_ENDS[-1].isoformat()
    for sid in ("GHOST", "SPIN"):
        assert published[sid][day] == pytest.approx(
            true_cap(sid, len(DAYS) - 1), rel=1e-3
        )
    assert published["N0"][day] == pytest.approx(vendor_cap("N0", len(DAYS) - 1))


def test_the_rule_and_statements_are_recorded(
    snap2: dict[str, Any], snap3: dict[str, Any]
) -> None:
    for snap, rule in ((snap2, "us_eligible@2"), (snap3, "us_eligible@3")):
        evidence = snap["manifest"]["source_evidence"]
        assert json.loads(evidence["universe_rules"])["eligibility"] == rule
        assert evidence["eligibility_statements"] == f"fundamentals/ttm/{VINTAGE}"


def test_the_v2_output_is_pinned(snap2: dict[str, Any]) -> None:
    """@3 is a new version: @2's output stays byte for byte what it was."""
    assert snap2["manifest"]["snapshot_id"] == ELIGIBLE_2_ID


@pytest.mark.parametrize("rules", [RULES, RULES_3], ids=["v2", "v3"])
def test_end_cut_sees_nothing_later(
    market: Path,
    rules: producer.UniverseRules,
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> None:
    """Every rule reads only rows on or before the session, so a snapshot cut at END holds
    exactly the full snapshot's rows and caps up to END. r jumps before END (RJUMP) and
    after it (REBUILT2); GFIX's shares and SHELL's assets change after it."""
    snap = request.getfixturevalue("snap2" if rules is RULES else "snap3")
    cut = build(market, tmp_path, rules, end=END, name_prefix="us-elig2-disc")
    assert max(s for s, _ in cut["daily"]) == END.isoformat()
    assert cut["daily"] == {
        k: v for k, v in snap["daily"].items() if k[0] <= END.isoformat()
    }
    end_close = producer._close_time(END)
    key = ("instrument_id", "name", "available_at")
    got = {tuple(f[k] for k in key): f["value"] for f in cut["features"]}
    want = {
        tuple(f[k] for k in key): f["value"]
        for f in snap["features"]
        if f["available_at"] <= end_close
    }
    assert sorted(got) == sorted(want)
    # Rebuilt prices sum windows in DuckDB's order: the last bit can differ (REBUILT2).
    for k, v in want.items():
        assert got[k] == (v if v is None else pytest.approx(v, rel=1e-12, abs=0)), k
