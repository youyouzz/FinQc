"""Selected Chinese official releases and same-period vendor comparisons."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from finqc.features import macro_inputs as mi
from finqc.features import pit
from finqc.ingest.china import FEEDS
from finqc.ingest.china.storage import LOCAL

VERSION = "china_official_panel@2"
MONTHLY = {
    "nbs_month": (
        "unemployment",
        "retail_ytd_yoy",
        "property_investment_yoy",
        "home_sales_yoy",
        "home_sales_area_yoy",
        "new_starts_yoy",
        "construction_area_yoy",
        "completions_yoy",
        "unsold_area_yoy",
    ),
    "nbs_quarter": (
        "income",
        "income_yoy",
        "income_median",
        "consumption",
        "consumption_yoy",
        "gdp_yoy",
    ),
    "mof_fiscal": ("fiscal_revenue", "tax_revenue", "land_revenue", "interest"),
    "mof_debt": (
        "local_debt",
        "local_refinancing",
        "local_principal",
        "local_interest",
    ),
    "pbc_money": ("tsf", "tsf_yoy", "gov_bonds", "household_loans_ytd", "deposits"),
    "customs_trade": ("trade_balance", "trade_balance_ytd"),
    "safe_flows": ("settled", "sold"),
    "safe_reserves": ("reserves",),
}
# Compare levels to levels, official yoy to published yoy. Do not splice different vintages.
# Vendor series are the shared definitions in `macro_inputs`, the same ones the map reads.
PAIRS = (
    ("nbs_month", "cpi_yoy", mi.CN_CPI, 1),
    ("nbs_month", "ppi_yoy", mi.CN_PPI, 1),
    ("pbc_money", "m1_yoy", mi.CN_M1, 1),
    ("pbc_money", "m2_yoy", mi.CN_M2, 1),
    ("pbc_money", "tsf", mi.CN_TSF_STOCK, 2),
    ("nbs_quarter", "gdp", mi.CN_GDP_YTD, 0),
    ("safe_fx", "usd_cny", mi.CNY_FIXING, 4),
)


def compare(data: dict, when: datetime, root: Path) -> dict:
    """Match by period on the coarser publication precision. Neither side wins automatically."""
    results = {}
    for feed, field, spec, precision in PAIRS:
        if feed not in data:
            continue
        row: dict = {
            "vendor": f"{spec.source}/{spec.series}",
            "matched": 0,
            "differences": [],
        }
        results[field] = row
        try:
            series = pit.released(
                spec.source, spec.series, spec.release, when, spec.column, root=root
            )
        except (FileNotFoundError, KeyError):
            continue
        row["vintage"] = series.attrs["vintage"]
        for d, v in zip(pd.DatetimeIndex(series.index), series, strict=True):
            p = (
                f"{d.year}-Q{d.quarter}"
                if spec.release.period == "Q"
                else d.strftime("%Y-%m")
                if spec.release.period == "M"
                else d.strftime("%Y-%m-%d")
            )
            rec = data[feed].get(p)
            if not rec or field not in rec["values"]:
                continue
            row["matched"] += 1
            row["latest_common"] = p
            value = rec["values"][field]
            if round(float(v), precision) != round(value, precision):
                row["differences"].append(
                    {
                        "period": p,
                        "official": value,
                        "vendor": float(v),
                        "url": rec["url"],
                        "seen": rec["seen"],
                    }
                )
    return results


def monthly(when: datetime, root: Path) -> dict:
    """Latest published rows only. A missing current field stays missing."""
    data = pit.china_releases(MONTHLY, when, root=root)
    latest = {}
    for feed, fields in MONTHLY.items():
        rows = data.get(feed, {})
        if not rows:
            continue
        period = max(rows)
        item = rows[period]
        end = pd.Period(period, freq=FEEDS[feed]["freq"]).end_time.date()
        latest[feed] = {
            "period": period,
            "published": item["published"],
            "seen": item["seen"],
            "url": item["url"],
            "values": {k: item["values"].get(k) for k in fields},
            "stale": pit.stale_on(
                end,
                when.astimezone(LOCAL).date(),
                mi.BULLETIN_MAX_AGE[FEEDS[feed]["freq"]],
            ),
        }
    return {"version": VERSION, "releases": latest, "checks": compare(data, when, root)}
