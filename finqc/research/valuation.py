"""Per-share valuation scenarios for forward research."""

from __future__ import annotations

import math

VERSION = "fcf_sensitivity@1"
# Annual FCF/share growth, terminal price / FCF. No assumed distributions.
SCENARIOS = (("悲观", -0.03, 12), ("中性", 0.04, 18), ("乐观", 0.09, 24))


def sensitivity(price: float, fcf_yield: float, cash_rate: float, years: int) -> dict:
    """Price-only CAGR and entry prices for a hurdle of the bill yield + 4 percentage points."""
    if (
        not all(map(math.isfinite, (price, fcf_yield, cash_rate)))
        or min(price, fcf_yield) <= 0
    ):
        raise ValueError("positive price and FCF yield required")
    hurdle = cash_rate + 0.04
    if years <= 0 or hurdle <= -1:
        raise ValueError("invalid horizon or hurdle")
    scenarios = {}
    for name, growth, multiple in SCENARIOS:
        factor = fcf_yield * (1 + growth) ** years * multiple
        scenarios[name] = {
            "cagr": factor ** (1 / years) - 1,
            "entry": price * factor / (1 + hurdle) ** years,
        }
    return {
        "scenarios": scenarios,
        "hurdle": hurdle,
        "implied_growth": (1 + hurdle) / (fcf_yield * SCENARIOS[1][2]) ** (1 / years)
        - 1,
    }


DIVIDEND_VERSION = "dividend_exit_pe@1"
COMMODITY_VERSION = "commodity_profit@1"


def commodity_case(
    *,
    market_cap: float,
    base_profit: float,
    base_price: float,
    price: float,
    profit_per_1000: float,
    other_profit_delta: float,
    normal_pe: float,
    payout: float,
    free_cash_flow: float | None = None,
) -> dict[str, float | None]:
    """One conditional producer scenario using consistent annual parent-company amounts.

    Price and sensitivity use the same benchmark and tax basis. profit_per_1000 is
    the net profit change per 1,000 price units after tax, hedges and minorities.
    Non-price effects are held fixed when solving for the price implied by normal_pe.
    FCF must be comparable to the parent dividend. No assumed borrowing or loss payout.
    """
    inputs = (
        market_cap,
        base_profit,
        base_price,
        price,
        profit_per_1000,
        other_profit_delta,
        normal_pe,
        payout,
    )
    if not all(map(math.isfinite, inputs)) or (
        free_cash_flow is not None and not math.isfinite(free_cash_flow)
    ):
        raise ValueError("finite scenario inputs required")
    if (
        min(market_cap, base_price, profit_per_1000, normal_pe) <= 0
        or price < 0
        or not 0 <= payout <= 1
    ):
        raise ValueError("invalid producer scenario")
    fixed = base_profit + other_profit_delta
    profit = fixed + (price - base_price) * profit_per_1000 / 1000
    required = market_cap / normal_pe
    implied = base_price + (required - fixed) * 1000 / profit_per_1000
    dividend = max(profit, 0.0) * payout
    return {
        "profit": profit,
        "pe": market_cap / profit if profit > 0 else None,
        "free_cash_flow": free_cash_flow,
        "dividend": dividend,
        "dividend_yield": dividend / market_cap,
        "dividend_coverage": free_cash_flow / dividend
        if dividend > 0 and free_cash_flow is not None
        else None,
        "profit_per_1000_to_cap": profit_per_1000 / market_cap,
        "required_profit": required,
        "implied_price": implied if implied >= 0 else None,
    }


def dividend_case(
    price: float,
    eps: float,
    growth: float,
    payout: float,
    multiple: float,
    years: int,
    hurdle: float,
) -> dict[str, float]:
    """Constant EPS growth, year-end distributions and terminal sale at ex-dividend PE.

    Given positive earnings, a constant payout and an exit multiple, the present value is
    strictly decreasing in the discount rate. Solve the total-return IRR without assuming
    a dividend reinvestment price. Invert the same equation for required EPS growth.
    """
    if not all(map(math.isfinite, (price, eps, growth, payout, multiple, hurdle))):
        raise ValueError("finite inputs required")
    if (
        min(price, eps, multiple, years) <= 0
        or min(hurdle, growth) <= -1
        or not 0 <= payout <= 1
    ):
        raise ValueError("invalid valuation assumptions")

    def pv(ratio: float) -> float:
        return eps * (
            payout * math.fsum(ratio**t for t in range(1, years + 1))
            + multiple * ratio**years
        )

    # ratio = (1 + growth) / (1 + discount rate)
    lo, hi = 0.0, (price / (eps * multiple)) ** (1 / years)
    for _ in range(80):
        mid = (lo + hi) / 2
        if pv(mid) < price:
            lo = mid
        else:
            hi = mid
    return {
        "irr": (1 + growth) / hi - 1,
        "entry": pv((1 + growth) / (1 + hurdle)),
        "implied_growth": hi * (1 + hurdle) - 1,
    }
