"""Auditor's independent recomputation of load-bearing current readings (2026-11 decision month)
and of the 2025-10 CPI interpolation base effect. Exploratory; reads raw caches only."""
import re, sys, zipfile
from pathlib import Path
import numpy as np, pandas as pd
from lxml import etree

C = Path(sys.argv[1])  # macropos cache


def fr(sid, folder="fred"):
    d = pd.read_csv(C / folder / f"{sid}.csv", na_values=".")
    s = pd.Series(pd.to_numeric(d.iloc[:, 1], errors="coerce").to_numpy(), index=pd.to_datetime(d.iloc[:, 0]))
    return s.dropna()


def pct(hist, v):
    hist = np.asarray(hist, float); hist = hist[~np.isnan(hist)]
    return 100 * (hist <= v + 1e-12).mean(), 100 * (hist < v).mean(), len(hist)


# ---------- WB gold (own xlsx parse)
z = zipfile.ZipFile(C / "wb" / "CMO-Historical-Data-Monthly.xlsx")
ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
ss = ["".join(si.itertext()) for si in etree.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns)]
wb = etree.fromstring(z.read("xl/workbook.xml"))
rels = etree.fromstring(z.read("xl/_rels/workbook.xml.rels"))
rid = [s.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id") for s in wb.find("m:sheets", ns) if s.get("name") == "Monthly Prices"][0]
tgt = [r.get("Target") for r in rels if r.get("Id") == rid][0]
sh = etree.fromstring(z.read("xl/" + tgt.split("xl/")[-1]))
rows = {}
for row in sh.iter("{%s}row" % ns["m"]):
    r = {}
    for c in row.findall("m:c", ns):
        v = c.find("m:v", ns)
        if v is None: continue
        col = re.match(r"[A-Z]+", c.get("r")).group(0)
        r[col] = ss[int(v.text)] if c.get("t") == "s" else v.text
    rows[int(row.get("r"))] = r
gcol = None
for r in rows.values():
    for k, v in r.items():
        if v.strip() == "Gold": gcol = k
    if gcol: break
gold = {}
for r in rows.values():
    a = r.get("A", "")
    if re.fullmatch(r"\d{4}M\d{2}", a) and gcol in r:
        try: gold[pd.Timestamp(f"{a[:4]}-{a[5:]}-01")] = float(r[gcol])
        except ValueError: pass
gold = pd.Series(gold).sort_index()
print("WB gold last 3:", gold.tail(3).round(1).to_dict())

cpi = fr("CPIAUCNS"); core = fr("CPILFENS")
print("CPIAUCNS 2025-08..2025-12:", cpi["2025-08":"2025-12"].to_dict())
print("CPIAUCNS 2026-08..:", cpi["2026-08":].to_dict())

# ---------- CPI base effect
def yoy_interp(s):
    full = s.reindex(pd.date_range(s.index[0], s.index[-1], freq="MS"))
    full = np.exp(np.log(full).interpolate())
    return 100 * (full / full.shift(12) - 1), full


for name, s in (("CPI", cpi), ("core", core)):
    y, full = yoy_interp(s)
    # alternative base: Oct-2025 = Sep-2025 * median Sep->Oct NSA ratio 2010-2024 (ex 2020)
    r = [s[f"{yy}-10-01"] / s[f"{yy}-09-01"] for yy in range(2010, 2025) if yy != 2020]
    alt = s["2025-09-01"] * np.median(r)
    yalt = 100 * (s["2026-10-01"] / alt - 1)
    # 2-year annualised Oct-2024 -> Oct-2026 vs Sep
    two_oct = 100 * ((s["2026-10-01"] / s["2024-10-01"]) ** 0.5 - 1)
    two_sep = 100 * ((s["2026-09-01"] / s["2024-09-01"]) ** 0.5 - 1)
    print(f"{name}: interp base {full['2025-10-01']:.3f}, seasonal-ratio base {alt:.3f} (median Sep->Oct {100*(np.median(r)-1):+.3f}%)."
          f" Oct-26 yoy interp {y['2026-10-01']:.2f}, alt-base {yalt:.2f} (diff {y['2026-10-01']-yalt:+.2f}pp); Sep-26 yoy {y['2026-09-01']:.2f};"
          f" 2y annualised Oct {two_oct:.2f} / Sep {two_sep:.2f}")
    print(f"   Nov-25 yoy {y['2025-11-01']:.2f}; Sep-25 {y['2025-09-01']:.2f}; Nov-25 m/m vs Sep (2m) {100*(s['2025-11-01']/s['2025-09-01']-1):+.2f}% vs median 2010-24 "
          f"{100*(np.median([s[f'{yy}-11-01']/s[f'{yy}-09-01'] for yy in range(2010,2025) if yy!=2020])-1):+.2f}%")

# ---------- readings
gs10 = fr("GS10"); baa = fr("BAA"); mich = fr("MICH")
_, corefull = yoy_interp(core)
core_y = 100 * (corefull / corefull.shift(12) - 1)
m36 = core_y.rolling(36).mean()
gs_nov = gs10["2026-11-01"]
print(f"\nGS10 Nov-26 {gs_nov:.2f}; core yoy 36m mean to Oct-26 {m36['2026-10-01']:.3f} (to Sep-26 {m36['2026-09-01']:.3f})")
real10 = gs10 - m36.shift(1, freq="MS").reindex(gs10.index)  # L1
rstar_q2 = 1.00864835850403; rstar_q1 = 1.0916929150564101
print(f"real10 proxy Nov-26 {real10['2026-11-01']:.3f}; minus HLW Q2 r* {real10['2026-11-01']-rstar_q2:.3f}; minus Q1 r* {real10['2026-11-01']-rstar_q1:.3f}")
# core alt base for Oct-26 (replace one month in 36m mean)
r = [core[f"{yy}-10-01"] / core[f"{yy}-09-01"] for yy in range(2010, 2025) if yy != 2020]
alt = core["2025-09-01"] * np.median(r)
cy_alt = core_y.copy(); cy_alt["2026-10-01"] = 100 * (core["2026-10-01"] / alt - 1)
cy_alt["2025-10-01"] = 100 * (alt / core["2024-10-01"] - 1)
m36a = cy_alt.rolling(36).mean()
print(f"  with seasonal-ratio Oct-25 core: 36m mean {m36a['2026-10-01']:.3f} -> gap {gs_nov - m36a['2026-10-01'] - rstar_q2:.3f}")

sp = baa - gs10
print(f"BAA-GS10 Nov-26 {sp['2026-11-01']:.2f}; pct since 1953 / 1973 / 1982 / 2003 (<=):",
      [round(pct(sp[a:], sp['2026-11-01'])[0], 1) for a in ('1953', '1973', '1982', '2003')])
print(f"MICH last: {mich.tail(3).to_dict()}; Oct-26 4.7 pct since 1978 (<=, <): {[round(x,1) for x in pct(mich[:'2026-10-01'], mich['2026-10-01'])[:2]]}; Nov value pct: {[round(x,1) for x in pct(mich, mich.iloc[-1])[:2]]}")

# CAPE from Shiller col 12
shd = pd.read_csv(C / "shiller" / "ie_data.csv", header=None, dtype=str)
cape = {}
for _, row in shd.iterrows():
    try: x = float(row[0])
    except (TypeError, ValueError): continue
    if np.isnan(x): continue
    y_, m_ = int(x), int(round((x - int(x)) * 100))
    v = pd.to_numeric(row[12], errors="coerce")
    if 1 <= m_ <= 12 and pd.notna(v): cape[pd.Timestamp(y_, m_, 1)] = float(v)
cape = pd.Series(cape).sort_index()
cv = cape["2026-11-01"]
print(f"CAPE Nov-26 {cv:.2f}; pct since 1881 {pct(cape[:'2026-11-01'], cv)[0]:.1f}, since 1947 {pct(cape['1947':'2026-11-01'], cv)[0]:.1f}, since 1973 {pct(cape['1973':'2026-11-01'], cv)[0]:.1f};"
      f" max {cape.max():.1f} ({cape.idxmax():%Y-%m}); ratio to median since 1881 {cv / cape[:'2026-11-01'].median():.2f}; median since 1881 {cape[:'2026-11-01'].median():.2f}")
# real gold: WB monthly avg / CPI (L1)
cpif = np.exp(np.log(cpi.reindex(pd.date_range(cpi.index[0], cpi.index[-1], freq="MS"))).interpolate())
rg = 100 * np.log(gold / cpif.shift(1, freq="MS").reindex(gold.index))
v = rg["2026-11-01"]
print(f"real gold (log, /CPI L1) Nov-26 {v:.2f}; pct since 1960 {pct(rg['1960':'2026-11-01'], v)[0]:.2f}; since 1973 {pct(rg['1973':'2026-11-01'], v)[0]:.2f}; since 2003 {pct(rg['2003':'2026-11-01'], v)[0]:.2f};"
      f" vs 1980-01 {v - rg['1980-01-01']:+.1f} log pts; max {rg.max():.1f} ({rg.idxmax():%Y-%m}); months above now: {list(rg[rg > v].index.strftime('%Y-%m'))}")
print(f"gold Nov-26 avg {gold['2026-11-01']:.0f}, peak {gold.max():.0f} ({gold.idxmax():%Y-%m}), drawdown {100*(gold['2026-11-01']/gold.max()-1):.1f}%; 12m log chg {100*np.log(gold['2026-11-01']/gold['2025-11-01']):.1f}")
