#!/bin/bash
# Copy the data that cannot be rebuilt (AGENTS.md, 备份与清理) to another disk and check it.
#
# Usage: jobs/backup.sh [--private] <directory>   or set FINQC_BACKUP_DIR
#        jobs/backup.sh [--private] --list        show what would be copied, write nothing
#
# The directory must exist already: an unplugged disk must not turn into a folder on this one.
# data/private/ is left out unless --private is given. It is then copied as it is, unencrypted,
# and only its size is shown.
#
# Any link among the data stops the job before it writes: a symbolic link on the way to a folder,
# one inside it, or a file with a second name could all bring private files along. So does a link
# or a Git repository in the destination, or a destination inside this repository.
#
# Use an APFS or HFS+ disk. Others drop permissions or round times, so every run copies again.
#
# Below <directory>/finqc-backup:
#   data/                    the copy, with the paths of this repository
#   replaced/<time>/         files a later run replaced; nothing is ever deleted
#   manifests/<time>.sha256  written only after every copy matched its source
#   .lock                    one run at a time
# To restore: copy data/ back, then `shasum -a 256 -c <manifest>` from the repository root.
#
# A copy is renewed when size or time differ. A file that changed without either is reported and
# left alone, because the good version may be the one in the backup.
set -euo pipefail
umask 077
export LC_ALL=C
unset CDPATH  # `cd` must not look anywhere else for a relative path

fail() { echo "$1" >&2; exit "${2:-1}"; }

private=0 list=0 target=""
for arg in "$@"; do
  case "$arg" in
    --private) private=1 ;;
    --list) list=1 ;;
    -*) fail "unknown option: $arg" 2 ;;
    *) [ -z "$target" ] || fail "only one destination" 2; target="$arg" ;;
  esac
done
target="${target:-${FINQC_BACKUP_DIR:-}}"
if [ "$list" = 0 ]; then
  [ -n "$target" ] || fail "no destination: name a directory or set FINQC_BACKUP_DIR" 2
  [ -d "$target" ] || fail "no such directory (is the disk connected?): $target" 2
  target="$(cd -- "$target" && pwd -P)"
fi

cd "$(dirname "$0")/.."
repo="$(pwd -P)"
[ -d data ] && [ ! -L data ] || fail "no data directory in $repo"

refuse() { fail "refusing a link: $1 (it can lead to private files or out of this repository)"; }
real() {  # real <path>: neither the path nor a folder above it is a link
  [ ! -L "$1" ] && [ "$(cd "$(dirname "$1")" && pwd -P)" = "$repo/$(dirname "$1")" ]
}
[ ! -L data/private ] || refuse data/private

shopt -s nullglob
# First the folders whose content the patterns below expand.
for path in data/market data/market/* data/market/cn/full-a; do
  [ ! -e "$path" ] && [ ! -L "$path" ] || real "$path" || refuse "$path"
done
paths=()
for path in \
  data/macro data/text data/snapshots \
  data/market/cn/full-a/raw data/market/cn/full-a/updates data/market/cn/full-a/updates*.jsonl \
  data/market/{hk,us}/indexone* data/market/{hk,us}/tushare data/market/*/fundamentals \
  data/market/{hk,us}/eod_status*.jsonl data/market/{hk,us}/updates*.jsonl; do
  if [ ! -e "$path" ] && [ ! -L "$path" ]; then echo "not found: $path" >&2; continue; fi
  real "$path" || refuse "$path"
  paths+=("$path")
done
[ "${#paths[@]}" -gt 0 ] || fail "nothing to back up"
links() { find "$@" \( -type l -o -type f -links +1 \) -print -quit; }
found="$(links "${paths[@]}")"
[ -z "$found" ] || refuse "$found"
if [ "$private" = 1 ]; then
  [ -d data/private ] || fail "no private directory"
  # Never print a private name, not even in an error.
  found="$(links data/private 2>/dev/null)" || fail "cannot read all of the private directory"
  [ -z "$found" ] || fail "refusing a link in the private directory"
  size="$(du -sh data/private 2>/dev/null)" || fail "cannot read all of the private directory"
fi

du -shc "${paths[@]}"
[ "$private" = 0 ] || echo "$size"
[ "$list" = 0 ] || exit 0

out="$target/finqc-backup"
found="$out"
if [ ! -L "$out" ]; then
  found=""
  [ ! -e "$out" ] || found="$(find "$out" \( -type l -o -name .git \) -print -quit)"
fi
case "$found" in
  "") ;;
  */.git) fail "the destination contains a Git repository: $found" 2 ;;
  *) fail "the destination contains a link: $found" 2 ;;
esac
# Compare the folders themselves: one folder can be spelled in several ways.
above="$out"
while :; do
  if [ "$above" -ef "$repo" ]; then fail "the destination is inside this repository" 2; fi
  if [ -e "$above/.git" ]; then fail "the destination is inside a Git repository" 2; fi
  [ "$above" != / ] || break
  above="$(dirname "$above")"
done
disk() { df -P "$1" | awk 'NR == 2 { print $1 }'; }
[ "$(disk "$target")" != "$(disk data)" ] ||
  echo "warning: the destination is on the same disk as the data" >&2
if pgrep -f 'finqc[.](ingest[.]|engine[.]|ai[.])|jobs/(daily|long_term)[.]sh' >/dev/null; then
  fail "a data job is running. Retry after it finishes."
fi

mkdir -p "$out/manifests"
exec 9> "$out/.lock"
lockf -s -t 0 9 || fail "another backup is writing to this destination"
# A second run within one second gets its own name, or it would replace what the first one kept.
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
first="$stamp" n=1
while [ -e "$out/replaced/$stamp" ] || [ -e "$out/manifests/$stamp.sha256" ]; do
  n=$((n + 1)) stamp="${first}_$n"
done
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# copy <name> <path...>: copy the regular files below the paths, then compare both sides.
copy() {
  local name="$1"; shift
  find "$@" -type f ! -name .DS_Store -print0 > "$work/$name" || return 1
  rsync -a --from0 --files-from="$work/$name" \
    --backup --backup-dir="$out/replaced/$stamp" ./ "$out/" || return 1
  xargs -0 shasum -a 256 < "$work/$name" > "$work/$name.sha256" || return 1
  (cd "$out" && shasum -a 256 -c "$work/$name.sha256") > "$work/$name.check" 2>&1 || true
  if grep -v ': OK$' "$work/$name.check" > "$work/$name.bad"; then return 1; fi
  [ "$(wc -l < "$work/$name.check")" = "$(wc -l < "$work/$name.sha256")" ] || return 1
  # Through a name on the same disk, so that a manifest is either complete or absent.
  cp "$work/$name.sha256" "$out/manifests/.$name.partial" || return 1
  mv "$out/manifests/.$name.partial" "$out/manifests/$name.sha256" || return 1
  echo "verified $(wc -l < "$work/$name.sha256" | tr -d ' ') files: $out/manifests/$name.sha256"
}

if ! copy "$stamp" "${paths[@]}"; then
  if [ -s "$work/$stamp.bad" ]; then
    head -20 "$work/$stamp.bad" >&2
    echo "These changed during the copy, or differ from their copy under the same time." >&2
  fi
  fail "backup incomplete, no manifest written"
fi
if [ "$private" = 1 ]; then
  copy "$stamp-private" data/private 2>/dev/null || fail "private backup incomplete"
fi
if [ -d "$out/replaced/$stamp" ]; then
  echo "replaced copies kept in $out/replaced/$stamp"
fi
