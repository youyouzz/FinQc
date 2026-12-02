"""Fetch the public series that notebooks/equity_cn_hk_module_probe.py reads from <cache>/ext.

Exploratory helper, not part of the FinQc pipeline. It needs AKShare (tested with 1.20.73),
which is NOT a FinQc dependency: install it in a separate throwaway virtualenv and never in
.venv, e.g.

    python3 -m venv /tmp/akvenv && /tmp/akvenv/bin/pip install akshare==1.20.73
    /tmp/akvenv/bin/python notebooks/equity_cn_hk_fetch.py <cache_dir> [name ...] [--end YYYYMMDD]

Each series is written once to <cache_dir>/ext/<name>.csv (existing files are kept, so delete
a file to refresh it). Pass names to fetch only those. No API key is needed.

Series (file name: AKShare call -> upstream endpoint):
  margin_sh       ak.stock_margin_sse_js()      SSE margin balance and financing buys, Jin10
                  data centre (cdn.jin10.com/data_center/reports/fs_1.json)
  margin_sz       ak.stock_margin_szse_js()     SZSE margin balance and financing buys, Jin10
                  (cdn.jin10.com/data_center/reports/fs_2.json); stale after 2026-11-05
  southbound      ak.stock_hsgt_hist_em(symbol="南向资金")   southbound daily net buying,
                  Eastmoney data centre (datacenter-web.eastmoney.com/api/data/v1/get)
  hsi_gxl         ak.stock_hk_gxl_lg()          HSI monthly dividend yield, legulegu
                  (legulegu.com/api/stockdata/hs)
  hibor_3m        ak.interest_rate_interbank_em(market="香港银行同业拆借市场",
                  symbol="Hibor港币", indicator="3月")   3M HIBOR, Eastmoney data centre
  new_accounts    ak.stock_account_statistics_em()   CSDC monthly new investor accounts,
                  Eastmoney data centre (label only; ends 2023-08)
  hsi_sina        ak.index_hk_daily_sina(symbol="HSI")     HSI price index, Sina Finance
                  (finance.sina.com.cn/stock/hkstock/HSI/klc2_kl.js); sanity check only
  hsahp_sina      ak.index_hk_daily_sina(symbol="HSAHP")   AH premium index, Sina (label only)
  csi_H00905      ak.index_hist_csindex(symbol="H00905", ...)   CSI 500 total return,
                  csindex.com.cn/csindex-home/perf/index-perf
  csi_H00852      same endpoint, CSI 1000 total return
  csi_000905      same endpoint, CSI 500 price index with trailing PE
  csi_000852      same endpoint, CSI 1000 price index with trailing PE
  lg_pe_csi300    ak.stock_index_pe_lg(symbol="沪深300")   CSI 300 month-end trailing PE,
                  legulegu (legulegu.com/api/stockdata/index-basic-pe)
"""

from __future__ import annotations

import argparse
import datetime as dt
from collections.abc import Callable
from pathlib import Path

import akshare as ak  # only available in the throwaway virtualenv
import pandas as pd

CSI_START = "20050101"


def jobs(end: str) -> dict[str, Callable[[], pd.DataFrame]]:
    def csi(code: str) -> Callable[[], pd.DataFrame]:
        return lambda: ak.index_hist_csindex(
            symbol=code, start_date=CSI_START, end_date=end
        )

    return {
        "margin_sh": ak.stock_margin_sse_js,
        "margin_sz": ak.stock_margin_szse_js,
        "southbound": lambda: ak.stock_hsgt_hist_em(symbol="南向资金"),
        "hsi_gxl": ak.stock_hk_gxl_lg,
        "hibor_3m": lambda: ak.interest_rate_interbank_em(
            market="香港银行同业拆借市场", symbol="Hibor港币", indicator="3月"
        ),
        "new_accounts": ak.stock_account_statistics_em,
        "hsi_sina": lambda: ak.index_hk_daily_sina(symbol="HSI"),
        "hsahp_sina": lambda: ak.index_hk_daily_sina(symbol="HSAHP"),
        "csi_H00905": csi("H00905"),
        "csi_H00852": csi("H00852"),
        "csi_000905": csi("000905"),
        "csi_000852": csi("000852"),
        "lg_pe_csi300": lambda: ak.stock_index_pe_lg(symbol="沪深300"),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cache_dir", type=Path)
    ap.add_argument("names", nargs="*", help="series to fetch (default: all)")
    ap.add_argument(
        "--end",
        default=dt.date.today().strftime("%Y%m%d"),
        help="last date for the csindex series (YYYYMMDD, default today)",
    )
    args = ap.parse_args()
    out = args.cache_dir / "ext"
    out.mkdir(parents=True, exist_ok=True)
    todo = jobs(args.end)
    unknown = set(args.names) - set(todo)
    if unknown:
        raise SystemExit(f"unknown series: {sorted(unknown)}")
    for name, fetch in todo.items():
        if args.names and name not in args.names:
            continue
        path = out / f"{name}.csv"
        if path.exists():
            print(f"{name}: cached")
            continue
        try:
            df = fetch()
        except Exception as exc:  # noqa: BLE001 - one failing source must not stop the rest
            print(f"{name}: FAILED {type(exc).__name__}: {str(exc)[:200]}")
            continue
        df.to_csv(path, index=False)
        first, last = df.iloc[0, 0], df.iloc[-1, 0]
        print(f"{name}: {len(df)} rows, {first} .. {last}, columns {list(df.columns)}")


if __name__ == "__main__":
    main()
