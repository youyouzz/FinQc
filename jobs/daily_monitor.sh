#!/bin/bash
# Daily market monitor: refresh macro data, then build and push the report.
#
# Run from anywhere; the script switches to the repository root. Logs go to
# data/runs/monitor/logs/YYYY-MM-DD.log. The push needs FINQC_TELEGRAM_TOKEN and
# FINQC_TELEGRAM_CHAT_ID in the environment (cron and launchd do not read your shell profile,
# so put them in the job definition or a file you source here); without them the report is
# still written and the push is skipped.
#
# Scheduling (not installed by this script):
#   cron, Beijing 07:00 Tuesday-Saturday (after the US close):
#     0 7 * * 2-6 /Volumes/RC20/FinQc/jobs/daily_monitor.sh
#   launchd: a ~/Library/LaunchAgents/*.plist with ProgramArguments pointing here and
#     StartCalendarInterval {Hour 7, Minute 0} per weekday; load it with launchctl bootstrap.
#
# Usage: jobs/daily_monitor.sh [--no-push]
set -u

cd "$(dirname "$0")/.." || exit 1
PY=".venv/bin/python"
LOG_DIR="data/runs/monitor/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/$(date +%F).log"

# Domestic hosts are reliable only on a direct connection; FRED and Telegram use the system proxy.
export NO_PROXY="eastmoney.com,csindex.com.cn,localhost,127.0.0.1"
export no_proxy="$NO_PROXY"

PUSH="--push"
[ "${1:-}" = "--no-push" ] && PUSH=""

{
  echo "===== $(date '+%F %T') ====="
  # A failed download is not fatal: the report falls back to the stored data and flags it stale.
  "$PY" -m finqc.ingest.macro || echo "macro download failed (exit $?); using stored data"
  "$PY" -m finqc.monitor $PUSH
  status=$?
  echo "monitor exit $status"
} >> "$LOG" 2>&1

exit "${status:-1}"
