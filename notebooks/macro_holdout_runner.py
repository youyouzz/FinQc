"""One-shot runner for the preregistered pre-1993 holdout test of the macro-module rules.

Preregistration: docs/macro-modules/prereg-pre1993-holdout-draft.md (copied into
ledger/experiments/ at registration). This script adds no rule and changes no parameter. Every
rule is the probe code at commit 9687031, imported by file path from
  notebooks/equity_us_module_probe.py   U0-U4 (window A)
  notebooks/rates_fx_module_probe.py    R1-R4 (window B)
  notebooks/gold_module_probe.py        G0-G2 and S8 (window C)
  notebooks/global_macro_probe.py       E1-E2 signal legs (window B)
The only differences between the two windows are the substitutions listed in the
preregistration (no SPY splice; drawdown-only override for U4; TB3MS for the 3-month rate;
WTISPLC same-month average for oil; sigma* for G2 expanding from 1972-01), plus the windows.

Modes (run from the repository root; <cache> holds equity_us/, rates_fx/ and gold/):
  --window insample   1993 onward. Validation: reproduces the audited exploratory numbers and
                      runs the holdout substitutions on the in-sample window as a code check.
  --window holdout    The preregistered test. Requires --registered <ledger/experiments/...md>;
                      the registration gate runs before any data is parsed.
  --coverage          Prints only first date, last date and row count of every input inside
                      each holdout window, and whether the look-back data start early enough.
  --hashes            Prints the SHA-256 of every holdout input file (for the registration).

Registration gate (holdout mode; input files are only hashed, nothing is parsed before it passes):
  - the registered file is under ledger/experiments/, tracked by git, without uncommitted changes;
  - this runner and the four probe scripts are tracked by git, without uncommitted changes;
  - the registered file contains, each on its own line and exactly as printed by --hashes,
    "<git blob hash>  <path>" for this runner and each probe script (`git hash-object`) and
    "<sha256>  <path>" for every input file;
  - the output file does not exist yet (one run only), unless --rerun-reason is given: the rerun
    is then written next to it as <out stem>.rerun<N>.json with the reason recorded inside.

Deterministic (fixed bootstrap seeds of the probes), no LLM calls, single process. DuckDB is
used only in insample mode (the probes' SPY / ETF loaders, memory_limit 1500MB). Downloads, if
a cached file is missing, use the default HTTP client (FRED drops custom User-Agents); holdout
mode never downloads.

Usage:
  .venv/bin/python notebooks/macro_holdout_runner.py <cache> --window insample
  .venv/bin/python notebooks/macro_holdout_runner.py <cache> --coverage
  .venv/bin/python notebooks/macro_holdout_runner.py <cache> --window holdout \
      --registered ledger/experiments/<date>-macro-modules-pre1993-holdout.md
The holdout output is always <registered stem>-result.json next to the registered file.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import io
import json
import math
import platform
import re
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
RUNNER = Path(__file__).resolve()
PROBES = {
    "EQ": "notebooks/equity_us_module_probe.py",
    "RF": "notebooks/rates_fx_module_probe.py",
    "GD": "notebooks/gold_module_probe.py",
    "GM": "notebooks/global_macro_probe.py",
}


def _load_probe(key: str) -> ModuleType:
    """Import a probe script by path (notebooks/ is not a package); never runs its main()."""
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(f"probe_{key}", ROOT / PROBES[key])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


EQ = _load_probe("EQ")
RF = _load_probe("RF")
GD = _load_probe("GD")
GM = _load_probe("GM")

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", 40)
pd.set_option("display.max_rows", 200)

OECD = [f"IR3TIB01{c}M156N" for c in ("US", "DE", "GB", "CA", "JP")]
FF_URL = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
COST_50BP = 0.005  # report-only cost sensitivity for window A
SHARPE_TOL = 0.05  # P1 / P5 non-inferiority margin (annualised Sharpe)

# ---------------------------------------------------------------- windows

WINDOWS: dict[str, dict] = {
    # In-sample validation: the probes' own evaluation windows and holdout guards.
    "insample": {
        "A": {
            "data_start": "1985-01-01",  # the equity probe never reads earlier rows
            "stat_start": EQ.LONG_START,
            "end": None,
            "subperiods": EQ.SUBPERIODS,
        },
        "B": {
            "start": RF.EVAL_START,
            "end": None,
            "subperiods": RF.PERIODS[1:],
            "split": [],
        },
        "R3": ("1994-01-31", None),  # probe T6 window
        "R4_periods": [
            ("1993-2026", RF.EVAL_START, None),
            ("1993-2007", RF.EVAL_START, "2007-12-31"),
            ("2008-2026", "2008-01-31", None),
        ],
        "C": {
            "start": "1993-01-31",
            "end": None,
            "periods": [
                ("1993-01", "2000-12"),
                ("2001-01", "2011-12"),
                ("2012-01", "2019-12"),
                ("2020-01", "2026-12"),
            ],
            "sigma_start": "1993-01-31",  # probe: FIRST_SIGNAL
        },
        "S8a": ("1993-01", None),
        "S8b": ("1993-01", None),
        "S8c": ("1993-01-31", None),
        "states_start": "1990-01-31",
        # probe holdout guards on contemporaneous gold returns (start in 1992 otherwise)
        "mask_same6_until": "1993-06",
        "mask_same_until": "1993-01",
    },
    # Preregistered holdout windows.
    "holdout": {
        "A": {
            "data_start": "1926-07-01",
            "stat_start": "1927-07-01",
            "end": "1984-12-31",
            "subperiods": [
                ("1927-1945", "1927-07-01", "1945-12-31"),
                ("1946-1965", "1946-01-01", "1965-12-31"),
                ("1966-1984", "1966-01-01", "1984-12-31"),
            ],
        },
        "B": {
            "start": "1973-01-31",
            "end": "1992-12-31",
            "subperiods": [
                ("1973-1982", "1973-01-31", "1982-12-31"),
                ("1983-1992", "1983-01-31", "1992-12-31"),
            ],
            # equity returns 1985-1992 were lightly seen: report the clean part separately
            "split": [
                ("1973-1984 clean", "1973-01-31", "1984-12-31"),
                ("1985-1992 light", "1985-01-31", "1992-12-31"),
            ],
        },
        "R3": ("1973-01-31", "1992-12-31"),
        "R4_periods": [
            ("1973-1992", "1973-01-31", "1992-12-31"),
            ("1973-1982", "1973-01-31", "1982-12-31"),
            ("1983-1992", "1983-01-31", "1992-12-31"),
        ],
        "C": {
            "start": "1975-01-31",
            "end": "1992-12-31",
            "periods": [("1975-01", "1980-12"), ("1981-01", "1992-12")],
            "sigma_start": "1972-01-31",
        },
        "S8a": ("1976-06", "1992-12"),
        "S8b": ("1985-01", "1992-12"),
        "S8c": ("1986-01-31", "1992-12-31"),
        "states_start": "1972-01-31",
        "mask_same6_until": None,
        "mask_same_until": None,
    },
}

# Inputs read by each mode, relative to <cache>.


def manifest(mode: str) -> list[str]:
    files = ["equity_us/ff/F-F_Research_Data_Factors_daily.csv"]
    if mode == "insample":
        files += ["equity_us/fred/VIXCLS.csv", "equity_us/fred/DGS3MO.csv"]
    files += [
        "rates_fx/ff/F-F_Research_Data_Factors.csv",
        "rates_fx/ff/F-F_Research_Data_Factors_daily.csv",
    ]
    rates = {"DGS10", "TB3MS", "WTISPLC", "DTWEXM", "DTWEXBGS", "CPILFESL", "CPIAUCSL"}
    rates |= {"DGS2", "DFF", *OECD, *GM.FRED_IDS}
    if mode == "insample":
        rates |= {"DGS3MO", "DCOILWTICO", "DTB4WK"}
    files += [f"rates_fx/fred/{s}.csv" for s in sorted(rates)]
    gold = ["TB3MS", "DGS10", "DFF", "DGS2", "DFII10", "DTWEXM", "DTWEXBGS"]
    files += [f"gold/fred/{s}.csv" for s in sorted(gold)]
    files += [
        "gold/wb/CMO-Historical-Data-Monthly.xlsx",
        "gold/gpr/data_gpr_export.dta",
        "gold/cftc/legacy_gold.csv",
    ]
    return files


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(cache: Path, rel: str) -> None:
    """Fetch one missing public input (default HTTP client; FRED drops custom agents)."""
    path = cache / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    name = path.name
    if "/fred/" in rel:
        r = requests.get(
            "https://fred.stlouisfed.org/graph/fredgraph.csv",
            params={"id": path.stem},
            timeout=120,
        )
        r.raise_for_status()
        path.write_text(r.text)
    elif "/ff/" in rel:
        r = requests.get(FF_URL + name.replace(".csv", "_CSV.zip"), timeout=120)
        r.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            path.write_bytes(z.read(name))
    elif rel.endswith(".xlsx"):
        page = requests.get(GD.WB_PAGE, timeout=120).text
        m = re.search(r"https://[^\"']*CMO-Historical-Data-Monthly\.xlsx", page)
        r = requests.get(m.group(0) if m else GD.WB_FALLBACK, timeout=120)
        r.raise_for_status()
        path.write_bytes(r.content)
    elif rel.endswith(".dta"):
        r = requests.get(GD.GPR_URL, timeout=120)
        r.raise_for_status()
        path.write_bytes(r.content)
    elif rel.endswith("legacy_gold.csv"):
        params = {
            "$select": "report_date_as_yyyy_mm_dd,open_interest_all,"
            "noncomm_positions_long_all,noncomm_positions_short_all",
            "$where": f"cftc_contract_market_code='{GD.GOLD_CODE}'",
            "$order": "report_date_as_yyyy_mm_dd",
            "$limit": 50000,
        }
        r = requests.get(GD.CFTC_URL.format("6dca-aqww"), params=params, timeout=120)
        r.raise_for_status()
        pd.DataFrame(r.json()).to_csv(path, index=False)
    else:
        raise SystemExit(f"no downloader for {rel}")


def ensure_inputs(cache: Path, mode: str, allow_download: bool) -> dict[str, str]:
    missing = [rel for rel in manifest(mode) if not (cache / rel).exists()]
    if missing and not allow_download:
        raise SystemExit(
            "missing input files (holdout mode never downloads): " + ", ".join(missing)
        )
    for rel in missing:
        download(cache, rel)
    return {rel: sha256(cache / rel) for rel in manifest(mode)}


# ---------------------------------------------------------------- registration gate


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=False
    )


def tracked_and_clean(rel: str) -> str | None:
    """None if `rel` is tracked and identical to HEAD (staged or not); else the reason."""
    if git("ls-files", "--error-unmatch", "--", rel).returncode != 0:
        return f"{rel} is not tracked by git"
    if git("diff", "--quiet", "HEAD", "--", rel).returncode != 0:
        return f"{rel} has uncommitted changes"
    return None


def blob_hash(rel: str) -> str:
    out = git("hash-object", "--", rel)
    if out.returncode != 0:
        raise SystemExit(f"git hash-object failed for {rel}: {out.stderr.strip()}")
    return out.stdout.strip()


def gate(registered: str | None, cache: Path) -> dict:
    """Registration gate for holdout mode. Raises SystemExit before any data is parsed: git
    checks first, then the input files are hashed (raw bytes, nothing parsed) and matched."""
    if not registered:
        raise SystemExit(
            "holdout mode requires --registered <path under ledger/experiments/>"
        )
    reg = (
        (ROOT / registered).resolve()
        if not Path(registered).is_absolute()
        else Path(registered).resolve()
    )
    ledger = (ROOT / "ledger" / "experiments").resolve()
    if ledger not in reg.parents:
        raise SystemExit(f"--registered must be under {ledger}: got {reg}")
    if not reg.is_file():
        raise SystemExit(f"registered file does not exist: {reg}")
    reg_rel = str(reg.relative_to(ROOT))
    scripts = [str(RUNNER.relative_to(ROOT)), *PROBES.values()]
    problems = [p for p in (tracked_and_clean(r) for r in [reg_rel, *scripts]) if p]
    if problems:
        raise SystemExit("registration gate failed: " + "; ".join(problems))
    input_hashes = ensure_inputs(cache, "holdout", allow_download=False)
    lines = {ln.strip() for ln in reg.read_text().splitlines()}
    blobs = {r: blob_hash(r) for r in scripts}
    # Each "<hash>  <path>" line printed by --hashes must appear verbatim on its own line.
    wanted = [f"{b}  {r}" for r, b in blobs.items()]
    wanted += [f"{h}  {r}" for r, h in input_hashes.items()]
    absent = [w for w in wanted if w not in lines]
    if absent:
        raise SystemExit(
            "registration gate failed, the registered file does not contain: "
            + "; ".join(absent)
        )
    return {
        "registered": reg_rel,
        "registered_sha256": sha256(reg),
        "head": git("rev-parse", "HEAD").stdout.strip(),
        "blobs": blobs,
        "inputs_sha256": input_hashes,
    }


def resolve_output(out: str | None, rerun_reason: str | None) -> tuple[Path, dict]:
    """One run only: refuse an existing output unless a rerun reason is given."""
    if not out:
        raise SystemExit("holdout mode requires --out <file.json>")
    path = Path(out) if Path(out).is_absolute() else ROOT / out
    if not path.exists():
        if rerun_reason:
            raise SystemExit(
                "--rerun-reason given but there is no earlier output to rerun"
            )
        return path, {}
    if not rerun_reason:
        raise SystemExit(
            f"{path} exists: the holdout runs once. A rerun needs --rerun-reason "
            '"<reason>" and may only fix errors unrelated to the rules.'
        )
    earlier = sorted(path.parent.glob(f"{path.stem}.rerun*.json"))
    new = path.with_name(f"{path.stem}.rerun{len(earlier) + 1}.json")
    prior = {str(p.name): sha256(p) for p in [path, *earlier]}
    return new, {"rerun_reason": rerun_reason, "earlier_outputs_sha256": prior}


# ---------------------------------------------------------------- statistics helpers


def norm_cdf(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def psr(x: np.ndarray, sr_star: float) -> float:
    """Probabilistic Sharpe ratio (Bailey and Lopez de Prado 2012): P(true per-period Sharpe >
    sr_star) from the sample Sharpe, skewness and kurtosis of per-period excess returns x."""
    s = pd.Series(np.asarray(x, dtype=float)).dropna()
    n, sr = len(s), s.mean() / s.std(ddof=1)
    g3, g4 = s.skew(), s.kurt() + 3
    return norm_cdf(
        (sr - sr_star)
        * math.sqrt(n - 1)
        / math.sqrt(1 - g3 * sr + (g4 - 1) / 4 * sr**2)
    )


def per_period_sharpe(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    return float(x.mean() / x.std(ddof=1))


def show(title: str, df: pd.DataFrame | None, digits: int = 3) -> None:
    print(f"\n=== {title} ===")
    if df is None or df.empty:
        print("(empty)")
        return
    print(df.round(digits).to_string())


def records(df: pd.DataFrame) -> list[dict]:
    d = df.reset_index() if not isinstance(df.index, pd.RangeIndex) else df
    d = d.astype(object).where(d.notna(), None)
    return d.to_dict(orient="records")


def jsonable(o):
    if isinstance(o, pd.DataFrame):
        return records(o)
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, list | tuple):
        return [jsonable(v) for v in o]
    if isinstance(o, np.bool_ | bool):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating | float):
        return None if not math.isfinite(float(o)) else float(o)
    if isinstance(o, pd.Timestamp):
        return o.strftime("%Y-%m-%d")
    return o


# ---------------------------------------------------------------- window A: US equity


def french_daily(cache: Path, first: str, last: str | None) -> pd.DataFrame:
    """Ken French daily market total return and risk-free rate between first and last
    (inclusive). Parsing is the equity probe's ff_daily() with explicit bounds instead of its
    hard-coded 1985 guard; insample mode asserts the two give identical frames."""
    lo = pd.Timestamp(first).strftime("%Y%m%d")
    hi = pd.Timestamp(last).strftime("%Y%m%d") if last else "99999999"
    rows = []
    text = (cache / "ff" / "F-F_Research_Data_Factors_daily.csv").read_text()
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if (
            len(parts) == 5
            and len(parts[0]) == 8
            and parts[0].isdigit()
            and lo <= parts[0] <= hi
        ):
            rows.append((parts[0], float(parts[1]), float(parts[4])))
    df = pd.DataFrame(rows, columns=["d", "mkt_rf", "rf"])
    df.index = pd.to_datetime(df["d"], format="%Y%m%d")
    return pd.DataFrame({"r": (df["mkt_rf"] + df["rf"]) / 100, "rf": df["rf"] / 100})


def equity_market(mode: str, cache: Path) -> tuple[pd.DataFrame, pd.Series | None]:
    """Market frame (r, rf, tr) and the VIX series used by the U4 override (None = none)."""
    win = WINDOWS[mode]["A"]
    if mode == "insample":
        pd.testing.assert_frame_equal(
            french_daily(cache, win["data_start"], None), EQ.ff_daily(cache)
        )
        con = EQ.duck()
        mkt = EQ.market(cache, con)  # French daily spliced with SPY, as in the probe
        con.close()
        vix = EQ.known_next_session(EQ.fred(cache, "VIXCLS"), mkt.index)
        return mkt, vix
    # Holdout: French daily only (no SPY splice), nothing after the window end.
    mkt = french_daily(cache, win["data_start"], win["end"])
    mkt["tr"] = (1 + mkt["r"]).cumprod()
    return mkt, None


def rf_quantisation(cache: Path, win: dict) -> dict:
    """Known-limitations note: how coarse the French daily risk-free rate is inside the
    statistics window (French rows only, in percent per day as published)."""
    rf = 100 * french_daily(cache, win["stat_start"], win["end"])["rf"]
    levels = np.sort(rf.round(6).unique())
    return {
        "days": len(rf),
        "distinct_values": len(levels),
        "smallest_step_%_per_day": round(float(np.diff(levels).min()), 6)
        if len(levels) > 1
        else None,
    }


def equity_rules(mkt: pd.DataFrame, vix: pd.Series | None) -> dict[str, pd.Series]:
    """U0-U4 = probe rules L01, L02, L06, L11, L18, built with the same expressions and helper
    functions as EQ.build_rules. vix=None gives the holdout drawdown-only override for U4."""
    idx = mkt.index
    tr = mkt["tr"]
    me = EQ.period_end_mask(idx, "M")
    me_tr = tr[me]
    sma10 = me_tr.rolling(10).mean()
    sma10m = (me_tr > sma10).astype(float).reindex(idx).ffill().fillna(1.0)
    gap200 = tr / tr.rolling(200).mean() - 1
    ma200_m = EQ.band_state(gap200, 0.01, me)
    lr = np.log1p(mkt["r"])
    vol60 = lr.rolling(60).std() * math.sqrt(252)
    v12_60 = np.minimum(1.0, 0.12 / vol60)
    dd_run = tr / tr.cummax() - 1
    if vix is None:
        opp = (dd_run <= -0.20).to_numpy()
    else:
        opp = ((dd_run <= -0.20) | (vix >= 30)).to_numpy()
    return {
        "U0": pd.Series(1.0, index=idx),
        "U1": sma10m,
        "U2": ma200_m,
        "U3": EQ.apply_band(sma10m * v12_60),
        "U4": sma10m.where(~opp, 1.0),
    }


U_NAMES = {
    "U0": "buy & hold",
    "U1": "us_trend_sma10m@1 (10-month SMA, monthly)",
    "U2": "200d +-1% band, month-end check",
    "U3": "U1 x min(1, 12% / 60d vol), band 0.10",
    "U4": "U1 + override (drawdown >= 20% [or VIX >= 30 in-sample])",
}
U_COMP = {"U1": "U0", "U2": "U1", "U3": "U1", "U4": "U1"}


def run_equity(mode: str, mkt: pd.DataFrame, rules: dict[str, pd.Series]) -> dict:
    win = WINDOWS[mode]["A"]
    sims = {
        k: EQ.simulate(w, mkt, win["stat_start"]).loc[: win["end"]]
        for k, w in rules.items()
    }
    perf, comp, sub, cost = [], [], [], []
    for k, sim in sims.items():
        row = {"id": k, "rule": U_NAMES[k], "from": f"{sim.index[0]:%Y-%m-%d}"}
        row["to"] = f"{sim.index[-1]:%Y-%m-%d}"
        row["days"] = len(sim)
        row.update(EQ.stats(sim))
        perf.append(row)
        # 50 bp one-way: subtract the extra 40 bp per unit traded from the 10 bp result
        extra = (COST_50BP - EQ.COST) * sim["trade"].abs()
        ret50, ex50 = sim["ret"] - extra, sim["ex"] - extra
        years = len(sim) / 252
        cost.append(
            {
                "id": k,
                "ann_ret_%": 100 * ((1 + ret50).prod() ** (1 / years) - 1),
                "sharpe": EQ.sharpe(ex50.to_numpy()),
                "maxdd_%": 100 * EQ.maxdd(ret50.to_numpy()),
                "_ex": ex50,
            }
        )
    cost_df = pd.DataFrame(cost).set_index("id")
    for k, base_id in U_COMP.items():
        sim, base = sims[k], sims[base_id]
        point, lo, hi, p0 = EQ.boot_sharpe_diff(
            sim["ex"].to_numpy(), base["ex"].to_numpy()
        )
        comp.append(
            {
                "id": k,
                "vs": base_id,
                "sharpe": EQ.sharpe(sim["ex"].to_numpy()),
                "comp_sharpe": EQ.sharpe(base["ex"].to_numpy()),
                "dSharpe": point,
                "ci_lo": lo,
                "ci_hi": hi,
                "P(d<=0)": p0,
                "maxdd_%": 100 * EQ.maxdd(sim["ret"].to_numpy()),
                "comp_maxdd_%": 100 * EQ.maxdd(base["ret"].to_numpy()),
                "dSharpe_50bp": EQ.sharpe(cost_df.loc[k, "_ex"].to_numpy())
                - EQ.sharpe(cost_df.loc[base_id, "_ex"].to_numpy()),
            }
        )
        for label, a, z in win["subperiods"]:
            s_sub, b_sub = sim.loc[a:z], base.loc[a:z]
            if len(s_sub) < 252:
                continue
            pt, lo2, hi2, _ = EQ.boot_sharpe_diff(
                s_sub["ex"].to_numpy(), b_sub["ex"].to_numpy()
            )
            sub.append(
                {
                    "id": k,
                    "vs": base_id,
                    "period": label,
                    "span": f"{s_sub.index[0]:%Y-%m}..{s_sub.index[-1]:%Y-%m}",
                    "sharpe": EQ.sharpe(s_sub["ex"].to_numpy()),
                    "comp": EQ.sharpe(b_sub["ex"].to_numpy()),
                    "d": pt,
                    "lo": lo2,
                    "hi": hi2,
                    "maxdd_%": 100 * EQ.maxdd(s_sub["ret"].to_numpy()),
                    "comp_maxdd_%": 100 * EQ.maxdd(b_sub["ret"].to_numpy()),
                }
            )
    return {
        "perf": pd.DataFrame(perf).set_index("id"),
        "comp": pd.DataFrame(comp).set_index("id"),
        "sub": pd.DataFrame(sub),
        "cost50": cost_df.drop(columns="_ex"),
        "_ex": {k: s["ex"].to_numpy() for k, s in sims.items()},
    }


# ---------------------------------------------------------------- window B: rates


def substituted_f(base_f, cache: Path, short: bool = True, oil: bool = True):
    """Holdout inputs for duration_signals: TB3MS for DGS3MO, WTISPLC for DCOILWTICO.
    duration_signals reads every input through me(known(x)) (re-date one business
    day, take the month-end value): TB3MS (dated the 1st, monthly average) then gives month m's
    average at the end of month m, and so does WTISPLC (the month-m average of daily spot
    prices is known at the end of month m; decided by the researcher on 2026-12-02 instead of an
    extra one-month lag, because its sign agrees with the original daily-oil signal in 92.9% of
    in-sample months against 85.7% for the lagged version). short / oil switch each
    substitution (holdout: both)."""

    def f(sid: str) -> pd.Series:
        if sid == "DGS3MO" and short:
            return RF.fred(cache, "TB3MS").rename("DGS3MO")
        if sid == "DCOILWTICO" and oil:
            return RF.fred(cache, "WTISPLC").rename("DCOILWTICO")
        return base_f(sid)

    return f


def rates_data(mode: str, cache: Path):
    """The rates probe's Data object (insample) or the same attributes built without the SPY /
    DTB4WK splices and with the holdout substitutions (holdout)."""
    if mode == "insample":
        return RF.Data(cache)
    ffm, ffd = RF.ff_monthly(cache), RF.ff_daily(cache)
    d = SimpleNamespace(cache=cache)
    d.f = substituted_f(lambda sid: RF.fred(cache, sid), cache)
    d.eq_daily = ffd["mkt_rf"] + ffd["rf"]
    d.rf_daily = ffd["rf"]
    d.rf_m = ffm["rf"]
    d.eq_ex_m = ffm["mkt_rf"]
    d.y10 = d.f("DGS10")
    today_me = pd.Timestamp.today().normalize() + pd.offsets.MonthEnd(0)
    d.bond_m = RF.cm_bond_returns(d.y10.resample("ME").last()).loc[
        lambda s: s.index < today_me
    ]
    d.bond_ex_m = (d.bond_m - d.rf_m.reindex(d.bond_m.index)).dropna()
    d.bond_d = RF.cm_bond_returns(d.y10)
    d.dollar = RF.splice_dollar(cache)
    return d


R_RULES = {"R1": "S1_trend", "R2": "S5_vote"}


def duration_frames(d, win: dict) -> tuple[pd.DataFrame, pd.Series]:
    sig = RF.duration_signals(d)
    mult = 1 + 0.5 * sig.shift(1)  # signal at t-1 sets month-t exposure (probe t1)
    return mult, d.bond_ex_m.loc[win["start"] : win["end"]]


def run_duration(mode: str, d) -> dict:
    win = WINDOWS[mode]["B"]
    mult, ex = duration_frames(d, win)
    full, sub, arrays = [], [], {}
    for rid, col in R_RULES.items():
        m = mult[col].loc[win["start"] : win["end"]]
        full.append({"id": rid} | RF.perf_rows(col, m, ex, True))
        x = pd.concat([m.rename("m"), ex.rename("x")], axis=1).dropna()
        arrays[rid] = ((x["m"] * x["x"]).to_numpy(), x["x"].to_numpy())
        periods = [*win["subperiods"], *(win["split"] if rid == "R2" else [])]
        for label, a, b in periods:
            r = RF.perf_rows(col, mult[col].loc[a:b], ex.loc[a:b], False)
            keys = (
                "months",
                "sharpe",
                "sharpe_bench",
                "d_sharpe",
                "overlay_t",
                "maxdd_%",
            )
            sub.append({"id": rid, "period": label} | {k: r[k] for k in keys})
    return {
        "full": pd.DataFrame(full).set_index("id"),
        "sub": pd.DataFrame(sub),
        "_arrays": arrays,
    }


def run_infl_regime(mode: str, d) -> dict:
    """R3 = probe T6 rule I1 (core CPI y/y > 3%) against I5 persistence and always-negative.
    Same rule frame and statistics as RF.t6, with an explicit window."""
    a, b = WINDOWS[mode]["R3"]
    c = RF.stock_bond_corr(d)
    s = RF.stance_inputs(d)
    core, head = s["core_yoy"], s["head_yoy"]
    rules = pd.DataFrame(
        {
            "I1_core>3": core > 3,
            "I2_head>3": head > 3,
            "I3_core>2.5&rising": (core > 2.5) & (core - core.shift(6) > 0),
            "I4_head>2.5&rising": (head > 2.5) & (head - head.shift(6) > 0),
            "I5_persistence": c["trail"] > 0,
        }
    ).where(core.notna())
    x = pd.concat([rules, (c["fwd"] > 0).rename("fwd_pos"), c["fwd"]], axis=1)
    x = x.loc[a:b].dropna(subset=["fwd", "I1_core>3"])

    def table(x: pd.DataFrame) -> pd.DataFrame:
        rows = []
        tr = x["fwd_pos"].astype(bool)
        for r in ("I1_core>3", "I5_persistence"):
            pr = x[r].astype(bool)
            rows.append(
                {
                    "rule": r,
                    "months": len(x),
                    "hit_rate": float((pr == tr).mean()),
                    "pred_pos": int(pr.sum()),
                    "true_pos": int((pr & tr).sum()),
                    "false_pos": int((pr & ~tr).sum()),
                    "missed_pos": int((~pr & tr).sum()),
                    "rule_switches": int((pr != pr.shift()).sum() - 1),
                }
            )
        rows.append(
            {
                "rule": "always_negative",
                "months": len(x),
                "hit_rate": float((~tr).mean()),
                "pred_pos": 0,
                "true_pos": 0,
                "false_pos": 0,
                "missed_pos": int(tr.sum()),
                "rule_switches": 0,
            }
        )
        return pd.DataFrame(rows).set_index("rule")

    out = {
        "window": f"{x.index[0]:%Y-%m}..{x.index[-1]:%Y-%m}",
        "full": table(x),
    }
    win = WINDOWS[mode]["B"]
    sub = []
    for label, p0, p1 in [*win["subperiods"], *win["split"]]:
        t = table(x.loc[p0:p1]).reset_index()
        t.insert(0, "period", label)
        sub.append(t)
    out["sub"] = pd.concat(sub, ignore_index=True) if sub else pd.DataFrame()
    return out


def run_dollar_ic(mode: str, d) -> dict:
    """R4 = probe T2 signal D3 (US minus foreign 3M OECD rate, two-month lag) against the next
    1- and 3-month log change of the broad dollar. The preregistered 'at least two foreign
    series' condition is applied on top of RF.dollar_signals (it never binds after 1993)."""
    s = RF.dollar_signals(d)
    us = RF.monthly_release(d.f("IR3TIB01USM156N"), 2)
    parts = [
        RF.monthly_release(d.f(sid), 2).reindex(us.index).ffill(limit=2)
        for sid in ("IR3TIB01DEM156N", "IR3TIB01GBM156N", "IR3TIB01CAM156N")
    ] + [RF.monthly_release(d.f("IR3TIB01JPM156N"), 2).reindex(us.index)]
    n_foreign = pd.concat(parts, axis=1).notna().sum(axis=1)
    d3 = s["D3_rate_diff"].where(n_foreign.reindex(s.index) >= 2)
    dm = d.dollar.resample("ME").last()
    dm = dm.loc[dm.index < pd.Timestamp.today().normalize() + pd.offsets.MonthEnd(0)]
    lr = np.log(dm).diff()
    rows = []
    for label, a, b in WINDOWS[mode]["R4_periods"]:
        for h in (1, 3):
            ic, n = RF.spearman(d3.loc[a:b], RF.fwd_sum(lr, h).loc[a:b])
            rows.append(
                {
                    "period": label,
                    "h": h,
                    "n": n,
                    "IC": ic,
                    "t_n/h": RF.t_from_ic(ic, n, h),
                }
            )
    return {"ic": pd.DataFrame(rows)}


def run_macro_votes(mode: str, d, cache: Path) -> dict:
    """E1 (trend + credit + dollar vote) and E2 (yield sign conditioned on the stock-yield
    correlation), month-end signals from GM.us_signals, exposure applied to the next month's
    Ken French market excess return (the global probe's Part B convention)."""
    win = WINDOWS[mode]["B"]
    ffm = GM.ff_monthly(cache)
    sig = GM.us_signals(cache, ffm)

    def leg(x: pd.Series, bull: pd.Series) -> pd.Series:
        return bull.astype(float).where(x.notna())

    trend = leg(sig["eq_trend"], sig["eq_trend"] > 0)
    credit = leg(sig["credit_3m"], sig["credit_3m"] >= 0)  # 3-month change <= 0
    dollar = leg(sig["dollar_6m"], sig["dollar_6m"] >= 0)  # 6-month change <= 0
    vote = pd.concat([trend, credit, dollar], axis=1).mean(axis=1, skipna=False)
    # E2: trailing 52-week correlation of weekly equity returns with weekly 10Y changes
    eq_w = (1 + d.eq_daily).resample("W-FRI").prod() - 1
    dy_w = d.y10.resample("W-FRI").last().diff()
    w = pd.concat([eq_w.rename("eq"), dy_w.rename("dy")], axis=1).dropna()
    w = w.loc[w.index <= d.eq_daily.index[-1]]
    corr = w["eq"].rolling(52).corr(w["dy"]).resample("ME").last().reindex(sig.index)
    chg6 = -sig["y10_6m"]  # 6-month change of the month-end 10Y yield
    cond = ((np.sign(corr) * chg6) > 0).astype(float).where(corr.notna() & chg6.notna())
    fixed = leg(sig["y10_6m"], sig["y10_6m"] > 0)  # fixed sign: yields down = bullish

    def frame(rule: pd.Series, comp: pd.Series) -> pd.DataFrame:
        f = pd.concat(
            [
                rule.shift(1).rename("w"),
                comp.shift(1).rename("c"),
                ffm["mkt_rf"].rename("ex"),
                ffm["rf"].rename("rf"),
            ],
            axis=1,
        )
        return f.loc[win["start"] : win["end"]].dropna()

    def metrics(f: pd.DataFrame, col: str) -> dict:
        ex = f[col] * f["ex"]
        net = ex - 0.001 * f[col].diff().abs().fillna(0.0)
        return {
            "months": len(f),
            "from": f"{f.index[0]:%Y-%m}",
            "to": f"{f.index[-1]:%Y-%m}",
            "ann_ex_%": 1200 * ex.mean(),
            "vol_%": 100 * math.sqrt(12) * ex.std(),
            "sharpe": GM.sharpe(ex),
            "maxdd_%": 100 * GM.maxdd(ex + f["rf"]),
            "avg_expo": f[col].mean(),
            "turnover/yr": 12 * f[col].diff().abs().mean(),
            "sharpe_net10bp": GM.sharpe(net),
            "maxdd_net10bp_%": 100 * GM.maxdd(net + f["rf"]),
        }

    out = {}
    for test, rule, comp, names in (
        ("E1", vote, trend, ("E1 vote", "trend only")),
        ("E2", cond, fixed, ("E2 conditional", "fixed sign")),
    ):
        f = frame(rule, comp)
        a, b = (f["w"] * f["ex"]).to_numpy(), (f["c"] * f["ex"]).to_numpy()
        lo, hi, p0 = RF.boot_sharpe_diff(a, b)
        full = pd.DataFrame(
            [{"rule": names[0]} | metrics(f, "w"), {"rule": names[1]} | metrics(f, "c")]
        ).set_index("rule")
        diff = {
            "dSharpe": GM.sharpe(a) - GM.sharpe(b),
            "lo95": lo,
            "hi95": hi,
            "p(d<=0)": p0,
        }
        sub = []
        for label, p_a, p_b in [*win["subperiods"], *win["split"]]:
            g = f.loc[p_a:p_b]
            if len(g) < 12:
                continue
            ga, gb = g["w"] * g["ex"], g["c"] * g["ex"]
            sub.append(
                {
                    "period": label,
                    "months": len(g),
                    "sharpe": GM.sharpe(ga),
                    "comp_sharpe": GM.sharpe(gb),
                    "d_sharpe": GM.sharpe(ga) - GM.sharpe(gb),
                    "maxdd_%": 100 * GM.maxdd(ga + g["rf"]),
                    "comp_maxdd_%": 100 * GM.maxdd(gb + g["rf"]),
                }
            )
        out[test] = {"full": full, "diff": diff, "sub": pd.DataFrame(sub)}
    if mode == "insample":
        out["partB_check"] = partb_check(sig, ffm, trend, credit, dollar, fixed)
    return out


def partb_check(sig, ffm, trend, credit, dollar, fixed) -> pd.DataFrame:
    """Validation only: the global probe's own Part B (trend only) and the single-signal rules
    for the E1 / E2 legs on Part B's 1993+ sample (all WIDE signals present)."""
    pb = GM.part_b(sig, ffm, "1993-01-31")
    rows = [
        {
            "check": "GM.part_b trend only",
            "months": int(pb.loc[pb["rule"] == "trend only", "months"].iloc[0]),
            "sharpe": float(pb.loc[pb["rule"] == "trend only", "sharpe"].iloc[0]),
            "maxdd_%": 100 * float(pb.loc[pb["rule"] == "trend only", "maxdd"].iloc[0]),
        }
    ]
    frame = pd.concat(
        [
            sig[GM.WIDE],
            ffm["mkt_rf"].shift(-1).rename("ex"),
            ffm["rf"].shift(-1).rename("rf"),
        ],
        axis=1,
    )
    frame = frame.loc["1993-01-31":].dropna(subset=GM.WIDE + ["ex"])
    for name, s in (
        ("leg eq_trend", trend),
        ("leg credit_3m", credit),
        ("leg dollar_6m", dollar),
        ("leg y10_6m (fixed sign)", fixed),
    ):
        ex = s.reindex(frame.index) * frame["ex"]
        rows.append(
            {
                "check": name,
                "months": len(frame),
                "sharpe": GM.sharpe(ex),
                "maxdd_%": 100 * GM.maxdd(ex + frame["rf"]),
            }
        )
    return pd.DataFrame(rows).set_index("check")


# ---------------------------------------------------------------- window C: gold


def gold_weights(
    wb: pd.DataFrame, win: dict
) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    avg = wb["gold"]
    w = GD.trend_weights(avg, avg.pct_change())
    wa = w.drop(columns="_vol").loc[win["start"] : win["end"], ["R5_state"]]
    wa["R6_volscaled"] = GD.vol_scale(w, pd.Timestamp(win["sigma_start"]))
    hold = GD.twap_hold(avg).loc[win["start"] : win["end"]]
    return wa, hold, w["_vol"]


def gold_excess(w: pd.Series, hold: pd.Series, rf: pd.Series) -> np.ndarray:
    """Per-month excess returns exactly as GD.perf_table builds them."""
    ex_bh = (hold - rf).dropna()
    d = pd.concat(
        [w.reindex(ex_bh.index).rename("w"), ex_bh.rename("bh"), rf.rename("rf")],
        axis=1,
    )
    d = d.dropna()
    return (d["w"] * d["bh"]).to_numpy()


def run_gold(mode: str, cache: Path, wb: pd.DataFrame) -> dict:
    win = WINDOWS[mode]["C"]
    wa, hold, vol = gold_weights(wb, win)
    if mode == "holdout":
        # sigma* needs at least 24 months of the expanding history before the first signal
        n_hist = int(vol.loc[win["sigma_start"] : win["start"]].iloc[:-1].notna().sum())
        if n_hist < 24:
            raise SystemExit(
                f"sigma* history before {win['start']} is {n_hist} < 24 months"
            )
    rf = (GD.fred(cache, "TB3MS").resample("ME").last() / 1200).shift(-1)
    rf = rf.reindex(hold.index)
    table = GD.perf_table(wa, hold, rf, 12, win["periods"])
    table = table.rename(
        index={"buy&hold": "G0", "R5_state": "G1", "R6_volscaled": "G2"}
    )
    arrays = {
        "G0": gold_excess(pd.Series(1.0, index=hold.index), hold, rf),
        "G1": gold_excess(wa["R5_state"], hold, rf),
        "G2": gold_excess(wa["R6_volscaled"], hold, rf),
    }
    return {"table": table, "_arrays": arrays}


def run_gold_conditional(mode: str, cache: Path, wb: pd.DataFrame) -> dict:
    """S8: (a) Fed path 'easing priced' and next-month gold (probe T6 split); (b) GPR-threats
    response, easing vs tightening (probe T6 interaction, both specs); (c) legacy COT level IC
    (probe T5 P3) and its partial rank IC net of TSMOM12 (the 'beyond trend' reading)."""
    W = WINDOWS[mode]
    avg = wb["gold"]
    st = GD.module_states(cache, W["states_start"])
    nxt = 100 * GD.twap_hold(avg)
    same6 = 100 * (avg / avg.shift(6) - 1)
    same = 100 * (avg / avg.shift(1) - 1)
    if W["mask_same6_until"]:
        same6.loc[: W["mask_same6_until"]] = np.nan
    if W["mask_same_until"]:
        same.loc[: W["mask_same_until"]] = np.nan
    out = {}
    # (a)
    a, b = W["S8a"]
    d = pd.concat([st["fed_path"], nxt.rename("nxt"), same6.rename("same6")], axis=1)
    d = d.loc[a:b].dropna()
    rows = []
    for lvl, gg in d.groupby("fed_path"):
        dummy = (d["fed_path"] == lvl).astype(float)
        rows.append(
            {
                "level": lvl,
                "months": len(gg),
                "next_month_%": gg["nxt"].mean(),
                "NW_t(level vs rest)": GD.nw_t(dummy, d["nxt"], 2),
                "same_6m_%": gg["same6"].mean(),
            }
        )
    out["a_fed_path"] = pd.DataFrame(rows).set_index("level")
    out["a_window"] = f"{d.index[0]:%Y-%m}..{d.index[-1]:%Y-%m}"
    # (b)
    a, b = W["S8b"]
    g = GD.gpr(cache)
    shock = np.log(g["GPRT"]).diff()
    shock = (shock - shock.loc["1993":].mean()) / shock.loc["1993":].std()
    regime = st["fed_cycle"].shift(1)
    usd_m = np.log(GD.broad_dollar(cache).resample("ME").mean()).diff()
    y10_m = GD.fred(cache, "DGS10").resample("ME").mean().diff()
    d = pd.concat(
        [
            shock.rename("z"),
            same.rename("y"),
            regime.rename("r"),
            usd_m.rename("usd"),
            y10_m.rename("y10"),
        ],
        axis=1,
    ).loc[a:b]
    d = d.loc[d["r"].isin(["easing", "tightening"])].dropna()
    tight = (d["r"] == "tightening").astype(float)
    rows = []
    for label, extra in (("no controls", []), ("controls: dUSD, d10Y", ["usd", "y10"])):
        x = np.column_stack([d["z"], d["z"] * tight, tight, *[d[c] for c in extra]])
        beta, t = GD.nw_coef(x, d["y"].to_numpy(), 2)
        rows.append(
            {
                "spec": label,
                "months": len(d),
                "beta_easing": beta[1],
                "t_easing": t[1],
                "beta_tight_minus_easing": beta[2],
                "t_difference": t[2],
                "beta_tightening": beta[1] + beta[2],
            }
        )
    out["b_gpr"] = pd.DataFrame(rows).set_index("spec")
    out["b_window"] = f"{d.index[0]:%Y-%m}..{d.index[-1]:%Y-%m}" if len(d) else "empty"
    # (c)
    a, b = W["S8c"]
    lg = GD.cot(cache, "legacy").set_index("avail")["net_oi"]
    lm = lg.resample("ME").last().ffill()
    tsmom = GD.trend_weights(avg, avg.pct_change())["R1_tsmom12"]
    rows = []
    for h in (3, 6, 12):
        f = 100 * GD.twap_fwd(avg, h)
        d = pd.concat([lm.rename("s"), f.rename("f"), tsmom.rename("tsmom")], axis=1)
        d = d.loc[a:b].dropna()
        ic = GD.spearman(d["s"], d["f"])
        x = d[["tsmom"]].to_numpy()
        _, us = GD.ols(x, d["s"].rank().to_numpy())
        _, uf = GD.ols(x, d["f"].rank().to_numpy())
        pic = float(np.corrcoef(us, uf)[0, 1])
        rows.append(
            {
                "h_months": h,
                "n": len(d),
                "from": f"{d.index[0]:%Y-%m}",
                "to": f"{d.index[-1]:%Y-%m}",
                "IC": ic,
                "t_n/h": GD.t_eff(ic, len(d), h),
                "partial_IC_net_tsmom12": pic,
                "partial_t_n/h": GD.t_eff(pic, len(d), h),
            }
        )
    out["c_cot"] = pd.DataFrame(rows).set_index("h_months")
    return out


# ---------------------------------------------------------------- verdicts


def verdicts(mode: str, eq: dict, dur: dict, gold: dict) -> dict:
    """Mechanical PASS/FAIL for P1-P5, unrounded numbers, exactly as preregistered."""
    perf, comp, sub = eq["perf"], eq["comp"], eq["sub"]
    res = {}
    # P1: U1 vs U0
    dd1, dd0 = perf.loc["U1", "maxdd_%"], perf.loc["U0", "maxdd_%"]
    s1 = sub[sub["id"] == "U1"]
    n_better = int((s1["maxdd_%"] > s1["comp_maxdd_%"]).sum())
    d_sr = comp.loc["U1", "dSharpe"]
    c = {
        "maxdd_U1 <= 2/3 maxdd_U0": bool(abs(dd1) <= 2 / 3 * abs(dd0)),
        "subperiods with smaller drawdown >= 2": bool(n_better >= 2),
        "dSharpe >= -0.05": bool(d_sr >= -SHARPE_TOL),
    }
    res["P1"] = {
        "criteria": c,
        "values": {
            "maxdd_U1_%": dd1,
            "maxdd_U0_%": dd0,
            "ratio": dd1 / dd0,
            "subperiods_smaller_dd": n_better,
            "subperiods": len(s1),
            "dSharpe": d_sr,
        },
        "pass": all(c.values()),
    }
    # P2: U4 harmful vs U1
    c = {
        "sharpe_U4 < sharpe_U1": bool(
            perf.loc["U4", "sharpe"] < perf.loc["U1", "sharpe"]
        ),
        "maxdd_U4 worse than maxdd_U1": bool(
            perf.loc["U4", "maxdd_%"] < perf.loc["U1", "maxdd_%"]
        ),
    }
    res["P2"] = {
        "criteria": c,
        "values": {
            "sharpe_U4": perf.loc["U4", "sharpe"],
            "sharpe_U1": perf.loc["U1", "sharpe"],
            "maxdd_U4_%": perf.loc["U4", "maxdd_%"],
            "maxdd_U1_%": perf.loc["U1", "maxdd_%"],
        },
        "pass": all(c.values()),
    }
    # P3 / P4: duration rules vs constant duration
    full, dsub = dur["full"], dur["sub"]
    win = WINDOWS[mode]["B"]
    labels = [p[0] for p in win["subperiods"]]
    for p, rid in (("P3", "R1"), ("P4", "R2")):
        s = dsub[(dsub["id"] == rid) & dsub["period"].isin(labels)]
        c = {
            "overlay t > 1.5": bool(full.loc[rid, "overlay_t"] > 1.5),
            "dSharpe > 0 in every subperiod": bool(
                len(s) == len(labels) and (s["d_sharpe"] > 0).all()
            ),
        }
        res[p] = {
            "criteria": c,
            "values": {
                "overlay_t": full.loc[rid, "overlay_t"],
                "dSharpe_full": full.loc[rid, "d_sharpe"],
                **{f"dSharpe {r.period}": r.d_sharpe for r in s.itertuples()},
            },
            "pass": all(c.values()),
        }
    # P5: G1 vs G0
    t = gold["table"]
    c = {
        "maxdd_G1 smaller than maxdd_G0": bool(
            t.loc["G1", "maxdd_%"] > t.loc["G0", "maxdd_%"]
        ),
        "dSharpe >= -0.05": bool(
            t.loc["G1", "sharpe"] - t.loc["G0", "sharpe"] >= -SHARPE_TOL
        ),
    }
    res["P5"] = {
        "criteria": c,
        "values": {
            "maxdd_G1_%": t.loc["G1", "maxdd_%"],
            "maxdd_G0_%": t.loc["G0", "maxdd_%"],
            "dSharpe": t.loc["G1", "sharpe"] - t.loc["G0", "sharpe"],
        },
        "pass": all(c.values()),
    }
    # PSR (report only) and the rough chance that a pass is luck: p_i = 1 - PSR against the
    # claim's boundary (for P2 the claim is 'worse', so p = PSR of U4 against U1's Sharpe).
    a = eq["_ex"]
    tol_d, tol_m = SHARPE_TOL / math.sqrt(252), SHARPE_TOL / math.sqrt(12)
    r1, b1 = dur["_arrays"]["R1"]
    r2, b2 = dur["_arrays"]["R2"]
    ga = gold["_arrays"]
    psrs = {
        "P1": (
            psr(a["U1"], per_period_sharpe(a["U0"])),
            psr(a["U1"], per_period_sharpe(a["U0"]) - tol_d),
        ),
        "P2": (psr(a["U4"], per_period_sharpe(a["U1"])), None),
        "P3": (psr(r1, per_period_sharpe(b1)), None),
        "P4": (psr(r2, per_period_sharpe(b2)), None),
        "P5": (
            psr(ga["G1"], per_period_sharpe(ga["G0"])),
            psr(ga["G1"], per_period_sharpe(ga["G0"]) - tol_m),
        ),
    }
    for p, (vs_comp, vs_margin) in psrs.items():
        res[p]["psr_vs_comparator"] = vs_comp
        res[p]["psr_vs_margin"] = vs_margin
        if p == "P2":
            res[p]["p_luck"] = vs_comp
        elif vs_margin is not None:
            res[p]["p_luck"] = 1 - vs_margin
        else:
            res[p]["p_luck"] = 1 - vs_comp
    passed = [p for p in ("P1", "P2", "P3", "P4", "P5") if res[p]["pass"]]
    res["n_passed"] = len(passed)
    res["p_at_least_one_lucky_pass"] = (
        1 - float(np.prod([1 - res[p]["p_luck"] for p in passed])) if passed else 0.0
    )
    both = res["P3"]["pass"] and res["P4"]["pass"]
    res["duration_choice_if_both_pass"] = (
        ("R1" if full.loc["R1", "d_sharpe"] >= full.loc["R2", "d_sharpe"] else "R2")
        if both
        else None
    )
    return res


def secondary_flags(
    eq: dict, gold: dict, r3: dict, r4: dict, votes: dict, s8: dict
) -> dict:
    """Report-only: whether each secondary test went the stated way (no rule changes)."""
    perf, comp = eq["perf"], eq["comp"]
    t = gold["table"]
    ic = r4["ic"]
    first = ic["period"].iloc[0]
    f3 = r3["full"]
    return {
        "S1 U2 sharpe >= U1 and fewer trades": bool(
            perf.loc["U2", "sharpe"] >= perf.loc["U1", "sharpe"]
            and perf.loc["U2", "trades"] < perf.loc["U1", "trades"]
        ),
        "S2 U3 sharpe >= U1 - 0.03 and smaller drawdown": bool(
            comp.loc["U3", "dSharpe"] >= -0.03
            and perf.loc["U3", "maxdd_%"] > perf.loc["U1", "maxdd_%"]
        ),
        "S3 G2 sharpe > G0": bool(t.loc["G2", "sharpe"] > t.loc["G0", "sharpe"]),
        "S4 R3 hit rate > persistence": bool(
            f3.loc["I1_core>3", "hit_rate"] > f3.loc["I5_persistence", "hit_rate"]
        ),
        "S5 R4 IC > 0 (h=1)": bool(
            ic[(ic["period"] == first) & (ic["h"] == 1)]["IC"].iloc[0] > 0
        ),
        "S5 R4 IC > 0 (h=3)": bool(
            ic[(ic["period"] == first) & (ic["h"] == 3)]["IC"].iloc[0] > 0
        ),
        "S6 E1 sharpe not above trend only": bool(
            votes["E1"]["full"]["sharpe"].iloc[0]
            <= votes["E1"]["full"]["sharpe"].iloc[1]
        ),
        "S6 E1 drawdown not smaller than trend only": bool(
            votes["E1"]["full"]["maxdd_%"].iloc[0]
            <= votes["E1"]["full"]["maxdd_%"].iloc[1]
        ),
        "S7 E2 sharpe not above fixed sign": bool(votes["E2"]["diff"]["dSharpe"] <= 0),
        "S8a easing-priced NW t >= 1.96": bool(
            "easing" in s8["a_fed_path"].index
            and s8["a_fed_path"].loc["easing", "NW_t(level vs rest)"] >= 1.96
        ),
        "S8b interaction |t| >= 1.96 (no controls)": bool(
            len(s8["b_gpr"]) and abs(s8["b_gpr"]["t_difference"].iloc[0]) >= 1.96
        ),
        "S8c partial IC t_n/h >= 1.96 at any horizon": bool(
            (s8["c_cot"]["partial_t_n/h"] >= 1.96).any()
        ),
    }


# ---------------------------------------------------------------- substitution checks


def substitution_checks(mkt, rules, eq, d, dur, gold, cache_g, wb) -> dict:
    """In-sample only: the three holdout substitutions run on 1993+ (new evaluations)."""
    win_a = WINDOWS["insample"]["A"]
    out = {}
    u4 = equity_rules(mkt, None)["U4"]
    sim = EQ.simulate(u4, mkt, win_a["stat_start"])
    base = EQ.simulate(rules["U1"], mkt, win_a["stat_start"])
    pt, lo, hi, _ = EQ.boot_sharpe_diff(sim["ex"].to_numpy(), base["ex"].to_numpy())
    orig = eq["comp"].loc["U4"]
    out["U4 drawdown-only override"] = {
        "original": {
            "sharpe": orig["sharpe"],
            "maxdd_%": orig["maxdd_%"],
            "dSharpe_vs_U1": orig["dSharpe"],
            "ci": [orig["ci_lo"], orig["ci_hi"]],
            "trades": int(eq["perf"].loc["U4", "trades"]),
        },
        "substituted": {
            "sharpe": EQ.sharpe(sim["ex"].to_numpy()),
            "maxdd_%": 100 * EQ.maxdd(sim["ret"].to_numpy()),
            "dSharpe_vs_U1": pt,
            "ci": [lo, hi],
            "trades": int(EQ.stats(sim)["trades"]),
        },
    }
    win_b = WINDOWS["insample"]["B"]
    o = dur["full"].loc["R2"]
    keys = (
        "sharpe",
        "d_sharpe",
        "d_sharpe_lo95",
        "d_sharpe_hi95",
        "overlay_t",
        "maxdd_%",
        "months",
    )
    for label, short, oil in (
        ("R2 with TB3MS and WTISPLC", True, True),
        ("R2 decomposition: TB3MS only", True, False),
        ("R2 decomposition: WTISPLC only", False, True),
    ):
        d2 = copy.copy(d)
        d2.f = substituted_f(d.f, d.cache, short=short, oil=oil)
        mult, ex = duration_frames(d2, win_b)
        r = RF.perf_rows("S5_vote", mult["S5_vote"].loc[win_b["start"] :], ex, True)
        out[label] = {
            "original": {k: o[k] for k in keys},
            "substituted": {k: r[k] for k in keys},
        }
    win_c = dict(WINDOWS["insample"]["C"], sigma_start="1972-01-31")
    wa, hold, _ = gold_weights(wb, win_c)
    rf = (
        (GD.fred(cache_g, "TB3MS").resample("ME").last() / 1200)
        .shift(-1)
        .reindex(hold.index)
    )
    t_sub = GD.perf_table(wa[["R6_volscaled"]], hold, rf, 12, [])
    keys = ("sharpe", "maxdd_%", "dSR_5%", "dSR_95%", "expo")
    out["G2 sigma* from 1972-01"] = {
        "original": {k: float(gold["table"].loc["G2", k]) for k in keys},
        "substituted": {k: float(t_sub.loc["R6_volscaled", k]) for k in keys},
    }
    return out


# ---------------------------------------------------------------- coverage


def coverage(cache: Path) -> None:
    """Prints first / last date and row count inside each holdout window, and whether the
    look-back data start early enough. Nothing else is computed or printed."""
    e, r, g = cache / "equity_us", cache / "rates_fx", cache / "gold"

    def idx_ff_daily(c: Path) -> pd.DatetimeIndex:
        return french_daily(c, "1900-01-01", None).index

    def idx_ff_monthly(c: Path) -> pd.DatetimeIndex:
        return RF.ff_monthly(c).index

    def idx_fred(c: Path, sid: str):
        return lambda: RF.fred(c, sid).index

    specs = [
        # (series, loader, window label, window start, window end, look-back needed from)
        (
            "French daily (A)",
            lambda: idx_ff_daily(e),
            "A",
            "1926-07-01",
            "1984-12-31",
            "1926-07-01",
        ),
        (
            "French daily (B)",
            lambda: idx_ff_daily(r),
            "B",
            "1973-01-01",
            "1992-12-31",
            "1967-01-01",
        ),
        (
            "French monthly (B)",
            lambda: idx_ff_monthly(r),
            "B",
            "1973-01-01",
            "1992-12-31",
            "1966-02-01",
        ),
        (
            "DGS10 (B: R1-R3, E1-E2)",
            idx_fred(r, "DGS10"),
            "B",
            "1973-01-01",
            "1992-12-31",
            "1968-01-01",
        ),
        (
            "TB3MS (B: R2 slope)",
            idx_fred(r, "TB3MS"),
            "B",
            "1973-01-01",
            "1992-12-31",
            "1968-01-01",
        ),
        (
            "WTISPLC (B: R2 oil, same month)",
            idx_fred(r, "WTISPLC"),
            "B",
            "1973-01-01",
            "1992-12-31",
            "1967-01-01",
        ),
        (
            "CPILFESL (B: R3)",
            idx_fred(r, "CPILFESL"),
            "B",
            "1973-01-01",
            "1992-12-31",
            "1971-12-01",
        ),
        (
            "DTWEXM (B: R4 target)",
            idx_fred(r, "DTWEXM"),
            "B",
            "1973-01-01",
            "1992-12-31",
            "1973-01-31",  # month-end level of 1973-01 for the first target change
        ),
        (
            "DTWEXM (B: E1 6m change)",
            idx_fred(r, "DTWEXM"),
            "B",
            "1973-01-01",
            "1992-12-31",
            "1972-06-01",
        ),
        *[
            (
                f"{sid} (B: R4, lag 2)",
                idx_fred(r, sid),
                "B",
                "1973-01-01",
                "1992-12-31",
                "1972-11-01",
            )
            for sid in OECD[:4]
        ],
        (
            "IR3TIB01JPM156N (B: R4; in the mean only from 2002, by design)",
            idx_fred(r, "IR3TIB01JPM156N"),
            "B",
            "1973-01-01",
            "1992-12-31",
            None,
        ),
        (
            "BAA (B: E1 credit)",
            idx_fred(r, "BAA"),
            "B",
            "1973-01-01",
            "1992-12-31",
            "1972-09-01",
        ),
        (
            "World Bank gold (C)",
            lambda: GD.world_bank(g)["gold"].dropna().index,
            "C",
            "1975-01-01",
            "1992-12-31",
            "1970-12-01",
        ),
        (
            "TB3MS (C: cash)",
            idx_fred(g, "TB3MS"),
            "C",
            "1975-01-01",
            "1992-12-31",
            "1975-01-01",
        ),
        (
            "DGS2 (S8a)",
            idx_fred(g, "DGS2"),
            "S8a",
            "1976-06-01",
            "1992-12-31",
            "1976-06-01",
        ),
        (
            "DFF (S8a / S8b)",
            idx_fred(g, "DFF"),
            "S8a",
            "1976-06-01",
            "1992-12-31",
            "1983-12-01",
        ),
        (
            "GPR GPRT (S8b)",
            lambda: GD.gpr(g)["GPRT"].dropna().index,
            "S8b",
            "1985-01-01",
            "1992-12-31",
            "1984-12-01",
        ),
        (
            "DTWEXM (S8b control)",
            idx_fred(g, "DTWEXM"),
            "S8b",
            "1985-01-01",
            "1992-12-31",
            "1984-12-01",
        ),
        (
            "DGS10 (S8b control)",
            idx_fred(g, "DGS10"),
            "S8b",
            "1985-01-01",
            "1992-12-31",
            "1984-12-01",
        ),
        (
            "legacy COT (S8c, report date)",
            lambda: pd.DatetimeIndex(GD.cot(g, "legacy")["report"]),
            "S8c",
            "1986-01-01",
            "1992-12-31",
            "1986-01-28",  # released 3 days after the report: usable at the 1986-01 end
        ),
    ]
    rows = []
    for name, loader, wname, a, b, need in specs:
        try:
            ix = pd.DatetimeIndex(loader()).sort_values()
        except FileNotFoundError as err:
            rows.append(
                {"series": name, "window": wname, "status": f"MISSING ({err.filename})"}
            )
            continue
        inside = ix[(ix >= a) & (ix <= pd.Timestamp(b) + pd.Timedelta(hours=23))]
        ok_start = need is None or (len(ix) > 0 and ix[0] <= pd.Timestamp(need))
        rows.append(
            {
                "series": name,
                "window": f"{wname} {a[:7]}..{b[:7]}",
                "first_in_window": f"{inside[0]:%Y-%m-%d}" if len(inside) else "-",
                "last_in_window": f"{inside[-1]:%Y-%m-%d}" if len(inside) else "-",
                "rows_in_window": len(inside),
                "lookback_needed_from": need,
                "earliest_available": f"{ix[0]:%Y-%m-%d}" if len(ix) else "-",
                "status": "not needed"
                if need is None
                else ("ok" if ok_start and len(inside) else "SHORT"),
            }
        )
    print(pd.DataFrame(rows).to_string(index=False))


# ---------------------------------------------------------------- main


def run(mode: str, cache: Path, meta: dict) -> dict:
    eq_cache, r_cache, g_cache = cache / "equity_us", cache / "rates_fx", cache / "gold"
    print(
        f"Mode: {mode}. Windows: "
        + json.dumps(jsonable({k: v for k, v in WINDOWS[mode].items()}))
    )

    mkt, vix = equity_market(mode, eq_cache)
    rules = equity_rules(mkt, vix)
    eq = run_equity(mode, mkt, rules)
    show(
        "A: performance, net of 10 bp one-way (daily, next-close execution)", eq["perf"]
    )
    show(
        "A: Sharpe difference vs comparator (63-day circular block bootstrap, 2,000, 95%, seed 7)",
        eq["comp"],
    )
    show("A: subperiods", eq["sub"].set_index("id") if len(eq["sub"]) else eq["sub"])
    show("A: report-only cost sensitivity, 50 bp one-way", eq["cost50"])
    eq["rf_note"] = rf_quantisation(eq_cache, WINDOWS[mode]["A"])
    print("A: French daily risk-free quantisation:", eq["rf_note"])

    d = rates_data(mode, r_cache)
    dur = run_duration(mode, d)
    show(
        "B: duration R1 / R2 vs constant 1.0x (stationary bootstrap, mean block 12, 2,000, 95%, seed 20261202)",
        dur["full"],
    )
    show(
        "B: duration subperiods (and clean / light split for R2)",
        dur["sub"].set_index("id"),
    )
    r3 = run_infl_regime(mode, d)
    show(f"B: R3 inflation regime, window {r3['window']}", r3["full"])
    show(
        "B: R3 by period",
        r3["sub"].set_index("period") if len(r3["sub"]) else r3["sub"],
    )
    r4 = run_dollar_ic(mode, d)
    show("B: R4 dollar IC (Spearman, t on n/h)", r4["ic"].set_index("period"))
    votes = run_macro_votes(mode, d, r_cache)
    for k in ("E1", "E2"):
        show(
            f"B: {k} (Part B convention: exposure at month end t, next-month excess return)",
            votes[k]["full"],
        )
        print(f"{k} dSharpe vs comparator: " + json.dumps(jsonable(votes[k]["diff"])))
        show(
            f"B: {k} by period",
            votes[k]["sub"].set_index("period")
            if len(votes[k]["sub"])
            else votes[k]["sub"],
        )
    if mode == "insample":
        show(
            "Validation: global probe Part B and single-signal legs, 1993+ (Part B sample)",
            votes["partB_check"],
        )

    wb = GD.world_bank(g_cache)
    gold = run_gold(mode, g_cache, wb)
    show(
        "C: gold G0-G2 (TWAP execution, cash TB3MS; stationary bootstrap, mean block 12, 2,000, 90%, seed 20261202)",
        gold["table"],
    )
    s8 = run_gold_conditional(mode, g_cache, wb)
    show(
        f"C: S8a Fed path and next-month gold, window {s8['a_window']}",
        s8["a_fed_path"],
    )
    show(
        f"C: S8b GPR-threats response, easing vs tightening, window {s8['b_window']}",
        s8["b_gpr"],
    )
    show("C: S8c legacy COT level: IC and partial rank IC net of TSMOM12", s8["c_cot"])

    v = verdicts(mode, eq, dur, gold)
    flags = secondary_flags(eq, gold, r3, r4, votes, s8)
    tag = "" if mode == "holdout" else "  [in-sample code-path check, not a test]"
    print("\n=== Primary tests ===")
    for p in ("P1", "P2", "P3", "P4", "P5"):
        crit = "; ".join(
            f"{k}: {'yes' if ok else 'no'}" for k, ok in v[p]["criteria"].items()
        )
        print(f"{p}: {'PASS' if v[p]['pass'] else 'FAIL'}{tag}  ({crit})")
        print(f"    values {json.dumps(jsonable(v[p]['values']))}")
        print(
            f"    PSR vs comparator {v[p]['psr_vs_comparator']:.3f}"
            + (
                f", vs margin {v[p]['psr_vs_margin']:.3f}"
                if v[p]["psr_vs_margin"] is not None
                else ""
            )
            + f", p_luck {v[p]['p_luck']:.3f}"
        )
    print(
        f"Passed {v['n_passed']} of 5; rough P(at least one pass is luck) "
        f"{v['p_at_least_one_lucky_pass']:.3f}; duration rule if P3 and P4 both pass: "
        f"{v['duration_choice_if_both_pass']}"
    )
    print("\n=== Secondary tests (report only, expected direction met?) ===")
    for k, ok in flags.items():
        print(f"{k}: {'yes' if ok else 'no'}")

    result = {
        "meta": meta,
        "windows": WINDOWS[mode],
        "A": {k: v_ for k, v_ in eq.items() if not k.startswith("_")},
        "B": {
            "duration": {k: v_ for k, v_ in dur.items() if not k.startswith("_")},
            "R3": r3,
            "R4": r4,
            "E1_E2": votes,
        },
        "C": {"gold": gold["table"], "S8": s8},
        "primary": v,
        "secondary_flags": flags,
    }
    if mode == "insample":
        checks = substitution_checks(mkt, rules, eq, d, dur, gold, g_cache, wb)
        print(
            "\n=== Holdout substitutions on the in-sample window (new in-sample evaluations: "
            "3 substitutions + 2 R2 decomposition runs) ==="
        )
        for k, val in checks.items():
            print(f"{k}: {json.dumps(jsonable(val))}")
        result["substitution_checks"] = checks
    return result


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("cache", type=Path)
    ap.add_argument("--window", choices=["insample", "holdout"])
    ap.add_argument("--coverage", action="store_true")
    ap.add_argument("--hashes", action="store_true")
    ap.add_argument("--registered")
    ap.add_argument("--out")
    ap.add_argument("--rerun-reason")
    args = ap.parse_args()
    cache = args.cache.resolve()
    if sum([bool(args.window), args.coverage, args.hashes]) != 1:
        raise SystemExit("choose exactly one of --window, --coverage, --hashes")
    if args.coverage:
        coverage(cache)
        return
    if args.hashes:
        for rel, h in ensure_inputs(cache, "holdout", allow_download=True).items():
            print(f"{h}  {rel}")
        print("\nGit blob hashes (git hash-object):")
        for rel in [str(RUNNER.relative_to(ROOT)), *PROBES.values()]:
            print(f"{blob_hash(rel)}  {rel}")
        return
    meta = {
        "mode": args.window,
        "run_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "numpy": np.__version__,
        "head": git("rev-parse", "HEAD").stdout.strip(),
        "bootstrap": {
            "A": "circular blocks of 63 sessions, 2,000 draws, 95%, seed 7 (EQ.boot_sharpe_diff)",
            "B": "stationary, mean block 12 months, 2,000 draws, 95%, seed 20261202 (RF)",
            "C": "stationary, mean block 12 months, 2,000 draws, 90%, seed 20261202 (GD)",
        },
    }
    if args.window == "holdout":
        # Gate first: nothing below this line reads a data file until it passes.
        # The output path is derived from the registration, so a different --out cannot be
        # used to get around the one-run rule.
        if not args.registered:
            raise SystemExit(
                "holdout mode requires --registered <path under ledger/experiments/>"
            )
        reg = Path(args.registered)
        expected = (reg if reg.is_absolute() else ROOT / reg).resolve()
        expected = expected.with_name(expected.stem + "-result.json")
        if args.out:
            given = Path(args.out)
            given = (given if given.is_absolute() else ROOT / given).resolve()
            if given != expected:
                raise SystemExit(
                    f"holdout output is fixed by the registration: {expected}"
                )
        out, rerun = resolve_output(str(expected), args.rerun_reason)
        meta |= gate(args.registered, cache) | rerun
    else:
        if args.registered or args.rerun_reason:
            raise SystemExit(
                "--registered / --rerun-reason only apply to --window holdout"
            )
        out = Path(args.out) if args.out else cache / "insample_result.json"
        meta["inputs_sha256"] = ensure_inputs(cache, "insample", allow_download=True)
    result = run(args.window, cache, meta)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(jsonable(result), indent=1, ensure_ascii=False) + "\n")
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()
