#!/bin/bash
# Daily job: incremental market and macro downloads, quality checks and cleaning.
#
# Each market downloads only through its latest closed session (US 1.5 h after the New York
# close, HK 2 h after the Hong Kong close, A-shares after 18:00 Beijing), so the job can run at
# any time and picks up whatever has closed since the last run. A market is cleaned only when its
# update and quality checks pass; otherwise the previous clean data stays. Markets run one at a
# time to keep DuckDB within the Mac mini's memory.
#
# US company fundamentals (a full refetch, ~20 minutes) run on Saturdays or with --fundamentals;
# a new vintage is stored only when IndexOne's figures changed.
#
# China official bulletins (all 10 feeds) are checked by `finqc.research.china_macro update`,
# which keeps its own cadence, failure cooldown, gap checks and lock, saves good periods on
# partial failure and never records point forecasts. Its JSON result goes to
# data/runs/daily/logs/china-macro-YYYY-MM-DD-HHMMSS-PID.json, not into the log.
#
# Under jobs/long_term.sh --sync, FINQC_MACRO_BATCH marks this run's macro fetches so the
# brief's refresh reuses them instead of downloading again (finqc.ingest.macro_batch), and
# FINQC_STEP_LOG names a file that receives one "<step>=ok" or "<step>=failed" line per step,
# and from the macro step a "fetch <source>/<series>=<kind>" line per series that failed.
#
# Logs: data/runs/daily/logs/YYYY-MM-DD.log.
#
# Suggested schedule (Beijing time; not installed by this script):
#   07:00 Tue-Sat after the US close:           0 7 * * 2-6   /Volumes/RC20/FinQc/jobs/daily.sh
#   18:30 Mon-Fri after the A-share/HK close:   30 18 * * 1-5 /Volumes/RC20/FinQc/jobs/daily.sh
#
# Usage: jobs/daily.sh [--skip-download] [--fundamentals] [--defer-cn-official]
# --defer-cn-official lets the calling research job fetch the bulletins and report errors itself.
set -u

cd "$(dirname "$0")/.." || exit 1
PY=".venv/bin/python"
LOG_DIR="data/runs/daily/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/$(date +%F).log"

# Domestic hosts are reliable only on a direct connection; FRED and IndexOne use the system proxy.
export NO_PROXY="eastmoney.com,csindex.com.cn,localhost,127.0.0.1"
export no_proxy="$NO_PROXY"

DOWNLOAD=1
BULLETINS=1
FUNDAMENTALS=0
[ "$(date +%u)" = 6 ] && FUNDAMENTALS=1
for arg in "$@"; do
  case "$arg" in
    --skip-download) DOWNLOAD=0 ;;
    --defer-cn-official) BULLETINS=0 ;;
    --fundamentals) FUNDAMENTALS=1 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

failed=()
step() {  # step <name> <command...>: run, log, remember failures
  local name="$1"; shift
  echo "--- $(date '+%T') $name"
  if "$@"; then echo "$name=ok" >> "${FINQC_STEP_LOG:-/dev/null}"; return 0; fi
  echo "$name=failed" >> "${FINQC_STEP_LOG:-/dev/null}"
  echo "!!! $name failed"
  failed+=("$name")
  return 1
}

china_out="$LOG_DIR/china-macro-$(date +%F-%H%M%S)-$$.json"
china_update() {  # JSON result to its own file; stderr (failure reasons) stays in the log
  "$PY" -m finqc.research.china_macro update > "$china_out"
}

{
  echo "===== $(date '+%F %T') ====="
  for market in us hk cn; do
    if [ "$DOWNLOAD" = 1 ]; then
      step "$market update" "$PY" -m finqc.ingest."$market" --update || continue
    fi
    step "$market quality" "$PY" -m finqc.ingest.quality "$market" || continue
    step "$market clean" "$PY" -m finqc.ingest.clean "$market"
  done
  [ "$DOWNLOAD" = 1 ] && step "macro update" "$PY" -m finqc.ingest.macro
  if [ "$DOWNLOAD" = 1 ] && [ "$BULLETINS" = 1 ]; then
    step "china macro update" china_update
    echo "china macro result: $china_out"
  fi
  if [ "$DOWNLOAD" = 1 ] && [ "$FUNDAMENTALS" = 1 ]; then
    step "us fundamentals" "$PY" -m finqc.ingest.fundamentals --market us
  fi
  echo "===== done; failed: ${failed[*]:-none} ====="
} >> "$LOG" 2>&1

[ ${#failed[@]} -eq 0 ]
