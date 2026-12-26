"""Raw macro series shared by several panels (macro_inputs@8).

One definition per stored column: `data/macro/<source>/<series>/` column `column`, its
publication rule, the unit of the stored value and whether the source revises published values.
The long-term monitor (`monitor`), the macro position map (`macro_position_*`) and the
official-vs-vendor checks (`china_macro`) build their own specs from these, so a changed lag,
column or revision rule reaches all of them at once. PMI has a separate look-back lag:
the position map can use a later vintage to reconstruct dates before the first fetch.

`revised` is a property of the source, not of a reading: False only for values that are never
changed once published (market fixings, policy targets). The map's look-back reads
(`pit.macro_known`) pick the vintage from it, so every panel replays a day from the same file.
Strict reads (`pit.released`, the China bulletins) always use the vintage fetched by then.

`max_age` says when the latest reading of a series counts as stale, for every panel that shows
current readings (`monitor`, `market_flows`, `macro_watch`). The map keeps its own caps
(`macro_position.MAX_AGE_DAYS` and per input): they also decide which past month-ends enter its
percentiles, so changing one rewrites history.

How each consumer reads a series (strict `pit.released` or the look-back `pit.macro_known`), its
analysis grade, labels, display unit and transforms (y/y, monthly resampling) stay with the
consumer. A series used by one consumer only stays there too, unless a weekly row or an
official-vs-vendor check links to it: their `raw:` subject ids are made from this list.
`tests/test_macro_inputs.py` fails when two consumers define the same column apart.
"""

from __future__ import annotations

from dataclasses import dataclass

from finqc.features import pit

VERSION = "macro_inputs@8"
R = pit.Release
D0 = R("D", 0)
D1 = R("D", 1)  # daily market series posted the next morning
H10 = R("D", 7)  # Fed H.10 dollar rates, released weekly

#: Official China bulletins: days from the end of the reported period until it is stale.
BULLETIN_MAX_AGE = {"D": 10, "M": 80, "Q": 200}


def max_age(release: pit.Release) -> int:
    """Days from an observation's period end until it is stale: the publication lag plus the
    normal interval to the next observation and a buffer."""
    return release.lag_days + {"D": 10, "W": 14, "M": 45, "Q": 110}[release.period]


@dataclass(frozen=True)
class Raw:
    """A stored macro column and when each observation becomes known."""

    source: str
    series: str
    release: pit.Release
    column: str = "value"
    unit: str = ""  # unit of the stored value, before any transform
    revised: bool = True  # False: published values never change, any later vintage will do

    @property
    def key(self) -> str:
        return f"{self.source}/{self.series}/{self.column}"


def fred(series: str, release: pit.Release, unit: str = "%", *, revised: bool = True) -> Raw:
    return Raw("fred", series, release, unit=unit, revised=revised)


def tushare(series: str, release: pit.Release, unit: str = "%", *, revised: bool = True) -> Raw:
    return Raw("tushare", series, release, unit=unit, revised=revised)


def pink_sheet(column: str, unit: str, *, revised: bool = True) -> Raw:
    """World Bank Pink Sheet: one monthly table, so every column shares one release."""
    return Raw("worldbank", "cmo", R("M", 5), column, unit, revised)


# --- US policy and Treasury rates
FED_TARGET_UPPER = fred("DFEDTARU", D1, revised=False)
FED_TARGET_LOWER = fred("DFEDTARL", D1, revised=False)
FED_TARGET = fred("DFEDTAR", D1, revised=False)  # point target, discontinued 2008-12
FED_FUNDS_M = fred("FEDFUNDS", R("M", 1), revised=False)
SOFR = fred("SOFR", D1, revised=False)
UST3M = fred("DGS3MO", D1, revised=False)
UST2 = fred("DGS2", D1, revised=False)
UST10 = fred("DGS10", D1, revised=False)
TIPS10 = fred("DFII10", D1, revised=False)

HY_OAS = fred("BAMLH0A0HYM2", D1)
US_M2 = fred("M2SL", R("M", 22), "十亿美元")  # H.6, fourth Tuesday
US_DEBT_GDP = fred("GFDEGDQ188S", R("Q", 60))
US_NET_LENDING = fred("AD01RC1Q027SBEA", R("Q", 60), "十亿美元/年")
US_INTEREST = fred("A091RC1Q027SBEA", R("Q", 60), "十亿美元/年")

# --- US prices and labour
US_CPI = fred("CPIAUCSL", R("M", 15), "1982-84=100")
US_CORE_CPI = fred("CPILFESL", R("M", 15), "1982-84=100")
US_PAYROLLS = fred("PAYEMS", R("M", 7), "千人")

# --- dollar, commodities, US valuation
USD_BROAD = fred("DTWEXBGS", H10, "2006-01=100")  # trade weights revised
USDCNY = fred("DEXCHUS", H10, "CNY/USD", revised=False)
EURUSD = fred("DEXUSEU", H10, "USD/EUR", revised=False)
GBPUSD = fred("DEXUSUK", H10, "USD/GBP", revised=False)
USDJPY = fred("DEXJPUS", H10, "JPY/USD", revised=False)
USDHKD = fred("DEXHKUS", H10, "HKD/USD", revised=False)
BRENT = fred("DCOILBRENTEU", R("D", 8), "美元/桶", revised=False)  # EIA spot, released weekly
WB_GOLD = pink_sheet("gold", "美元/金衡盎司", revised=False)
US_CAPE = Raw("shiller", "ie_data", R("M", 5), "cape", "倍")

# --- China (Tushare copies of NBS / PBoC releases; SAFE fixing)
CN_CPI = tushare("cpi_yoy", R("M", 15))
CN_PPI = tushare("ppi_yoy", R("M", 15))
# A strict monthly read already requires a published print in a vintage fetched by the cutoff.
CN_PMI = tushare("pmi_mfg", R("M", 0), "点")
PMI_LOOKBACK = R("M", 4)  # estimate for reconstructed history: 2026-02 came out on March 4
CN_M1 = tushare("m1_yoy", R("M", 20))
CN_M2 = tushare("m2_yoy", R("M", 20))
CN_TSF_STOCK = tushare("tsf_stock", R("M", 20), "万亿元")
CN_GDP_YTD = tushare("gdp_cum", R("Q", 25), "亿元")
CSI300_PE = tushare("csi300_pe_ttm", D1, "倍")
CNY_FIXING = Raw("safe", "cny_fixing", D0, unit="CNY/USD", revised=False)

CN_MARGIN = Raw("tushare", "margin_rzye", D1, unit="元", revised=False)
SOUTHBOUND = Raw("eastmoney_hsgt", "southbound_net", D0, unit="百万港元", revised=False)

CGB2 = Raw("eastmoney", "treasury_yields", D1, "cn2y", "%", revised=False)
CGB10 = Raw("eastmoney", "treasury_yields", D1, "cn10y", "%", revised=False)
UST10_MATCHED = Raw("eastmoney", "treasury_yields", D1, "us10y", "%", revised=False)
HIBOR_1M = Raw("hkma", "hibor_1m", D0, unit="%", revised=False)

# Cash comparisons. Estimated monthly lags never replace the actual vintage cutoff.
HK_CPI = Raw("censtatd", "composite_cpi_yoy", R("M", 21), unit="%")
HK_COMPOSITE = Raw("hkma", "composite_rate", R("M", 25), unit="%", revised=False)
HK_DEPOSIT_1M = Raw("hkma", "deposit_1m", R("M", 12), unit="%")
HK_DEPOSIT_3M = Raw("hkma", "deposit_3m", R("M", 12), unit="%")
HK_BILL_364D = Raw("hkma", "efb_364d", R("M", 12), unit="%")  # daily dates, monthly batch
US_BILL_52W = Raw("fiscaldata", "bill_52w", D1, unit="%")  # US auction date + one day
US_UNEMP = fred("UNRATE", R("M", 7))

# --- euro area, Japan, United Kingdom
ECB_DFR = fred("ECBDFR", D1, revised=False)
JP_CALL = Raw("boj", "call_rate", R("D", 2), unit="%", revised=False)
UK_BANK_RATE = Raw("boe", "rates", R("D", 3), "bank_rate", "%", revised=False)
EA_HICP = Raw("eurostat", "hicp_ea", R("M", 8), unit="%")
EA_UNEMP = Raw("eurostat", "unemp_ea", R("M", 35), unit="%")
JP_CPI = Raw("statjp", "cpi", R("M", 25), "all", "%")
JP_UNEMP = fred("LRHUTTTTJPM156S", R("M", 70))
UK_CPI = Raw("ons", "cpi_uk", R("M", 23), unit="%")
UK_UNEMP = Raw("ons", "unemp_uk", R("M", 80), unit="%")
DE_BUND10 = Raw("bundesbank", "bund", D1, "y10", "%", revised=False)
JP_JGB10 = Raw("mof", "jgb", D1, "y10", "%", revised=False)
UK_GILT10 = Raw("boe", "rates", R("D", 3), "y10", "%", revised=False)
