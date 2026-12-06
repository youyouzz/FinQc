"""Throwaway AKShare fetch for the CN/HK macro-position probe. Usage: ak_extra.py <cache_dir> [names]"""
import sys
from pathlib import Path
import akshare as ak
out = Path(sys.argv[1]) / "ext"; out.mkdir(parents=True, exist_ok=True)
jobs = {
    "southbound": lambda: ak.stock_hsgt_hist_em(symbol="南向资金"),
    "hsi_gxl": ak.stock_hk_gxl_lg,
    "hsahp_sina": lambda: ak.index_hk_daily_sina(symbol="HSAHP"),
    "caixin_pmi": ak.macro_china_pmi_manufacturing_cx,
    "cny_fixing": ak.fx_central_parity_safe,
    "lpr_long": ak.interest_rate_lpr_em,
    "rrr": ak.macro_china_reserve_requirement_ratio,
}
names = sys.argv[2:] or list(jobs)
for n in names:
    p = out / f"{n}.csv"
    if p.exists():
        print(n, "cached"); continue
    try:
        df = jobs[n]()
        df.to_csv(p, index=False)
        print(n, len(df), list(df.columns)[:8], df.iloc[0].tolist()[:4], df.iloc[-1].tolist()[:4])
    except Exception as e:
        print(n, "FAILED", type(e).__name__, str(e)[:200])
