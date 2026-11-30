#!/bin/bash
# Daily job: incremental market and macro downloads, quality checks, cleaning, then the monitor.
#
# Each market downloads only through its latest closed session (US 1.5 h after the New York
# close, HK 2 h after the Hong Kong close, A-shares after 18:00 Beijing), so the job can run at
# any time and picks up whatever has closed since the last run. A market is cleaned only when its
# update and quality checks pass; otherwise the previous clean data stays and the monitor flags
# it as stale. Markets run one at a time to keep DuckDB within the Mac mini's memory.
#
# Logs: data/runs/daily/logs/YYYY-MM-DD.log. The push needs FINQC_TELEGRAM_TOKEN and
# FINQC_TELEGRAM_CHAT_ID in the environment (cron and launchd do not read your shell profile);
# without them the report is still written and the push is skipped.
#
# Suggested schedule (Beijing time; not installed by this script):
#   07:00 Tue-Sat  after the US close:            0 7 * * 2-6  /Volumes/RC20/FinQc/jobs/daily.sh
#   18:30 Mon-Fri  after the A-share/HK evening:  30 18 * * 1-5 /Volumes/RC20/FinQc/jobs/daily.sh --no-push
# With launchd, use a ~/Library/LaunchAgents/*.plist whose ProgramArguments point here and whose
# StartCalendarInterval lists the same times; load it with launchctl bootstrap.
#
# Usage: jobs/daily.sh [--no-push] [--skip-download]
set -u

cd "$(dirname "$0")/.." || exit 1
PY=".venv/bin/python"
LOG_DIR="data/runs/daily/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/$(date +%F).log"

# Domestic hosts are reliable only on a direct connection; FRED, IndexOne and Telegram use the
# system proxy.
export NO_PROXY="eastmoney.com,csindex.com.cn,localhost,127.0.0.1"
export no_proxy="$NO_PROXY"

PUSH="--push"
DOWNLOAD=1
for arg in "$@"; do
  case "$arg" in
    --no-push) PUSH="" ;;
    --skip-download) DOWNLOAD=0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

failed=()
step() {  # step <name> <command...>: run, log, remember failures
  local name="$1"; shift
  echo "--- $(date '+%T') $name"
  if "$@"; then return 0; fi
  echo "!!! $name failed"
  failed+=("$name")
  return 1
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
  step "monitor" "$PY" -m finqc.monitor $PUSH
  echo "===== done; failed: ${failed[*]:-none} ====="
} >> "$LOG" 2>&1

[ ${#failed[@]} -eq 0 ]
