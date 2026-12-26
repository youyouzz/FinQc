#!/bin/bash
# --sync first updates the markets. Both --sync and --refresh check all China bulletins
# once in the brief so it can report failures, including lock contention, from this run.
# Without either flag, work offline. Never print private input or results.
set -eu
umask 077
cd "$(dirname "$0")/.."
export TZ=Asia/Shanghai
export NO_PROXY="eastmoney.com,csindex.com.cn,localhost,127.0.0.1"
export no_proxy="$NO_PROXY"
PY=.venv/bin/python
# Preview must exit before locking, fetching, publishing or starting the family review.
if [ "${1:-}" = --preview ]; then
  [ "$#" = 1 ] || { echo "--preview must be used alone" >&2; exit 2; }
  exec env -u INDEXONE_API_KEY -u TUSHARE_TOKEN "$PY" -B -m finqc.ai.briefs.long_term --preview
fi
args=()
sync=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --sync) sync=1; args+=(--refresh) ;;
    --refresh|--full) args+=("$1") ;;
    --probability) args+=("$1" "${2:?missing probability}"); shift ;;
    *) echo "unknown option" >&2; exit 2 ;;
  esac
  shift
done

# Use a kernel lock so a crashed process does not block the next scheduled run.
mkdir -p data/runs
exec 9>data/runs/long-term.lock
"$PY" -c 'import fcntl; fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)' || exit 1
# What happened to the markets, for the head of the brief. Never inherit an earlier value.
FINQC_MARKET_UPDATE=none
unset FINQC_STEP_LOG
if [ "$sync" = 1 ]; then
  if pgrep -f 'finqc[.](ingest[.](cn|hk|us|clean|quality|macro|fundamentals)|engine[.])|jobs/daily[.]sh' >/dev/null; then
    echo "Another data job is active. Retry after it finishes." >&2
    exit 1
  fi
  # One short-lived batch for this sync: the brief's refresh reuses the macro series daily.sh
  # already fetched (same data root and series, logged success, intact vintage). An id only.
  FINQC_MACRO_BATCH="$(date -u +%Y%m%dT%H%M%SZ)-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
  export FINQC_MACRO_BATCH
  # What each step came to, by name and kind only. It stays on disk for a run without a brief.
  mkdir -p data/runs/daily/logs
  export FINQC_STEP_LOG="data/runs/daily/logs/$FINQC_MACRO_BATCH.steps"
  : > "$FINQC_STEP_LOG"
  missing=""
  for name in TUSHARE_TOKEN INDEXONE_API_KEY; do
    [ -n "${!name:-}" ] || missing="$missing $name"  # the name only, never a value
  done
  if [ -n "$missing" ]; then
    echo "Markets not updated, unset or empty:$missing. Checking cached quotes." >&2
    FINQC_MARKET_UPDATE="skipped$missing"
  else
    if ! jobs/daily.sh --defer-cn-official; then
      failed="$(sed -n 's/=failed$//p' "$FINQC_STEP_LOG" | paste -sd, -)"
      echo "Daily job failed at: ${failed:-an unknown step}. See its log and the report." >&2
    fi
    FINQC_MARKET_UPDATE="ran$(sed 's/^/;/' "$FINQC_STEP_LOG" | tr -d '\n')"
  fi
fi
export FINQC_MARKET_UPDATE

status=0
"$PY" -m finqc.ai.briefs.long_term ${args[@]+"${args[@]}"} || status=1
# Separate process: no credentials, no network calls, only a path or a generic status on stdout.
env -u INDEXONE_API_KEY -u TUSHARE_TOKEN "$PY" -m finqc.research.household --due-only || status=1
exit "$status"
