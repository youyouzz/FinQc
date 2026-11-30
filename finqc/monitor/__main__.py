"""Generate the daily market report, and optionally push it.

    python -m finqc.monitor                     # report as of now, no push
    python -m finqc.monitor --push              # also send it to Telegram
    python -m finqc.monitor --asof 2026-11-24   # rerun as of that day (end of the New York day)

Writes `<root>/runs/monitor/<date>.md` and keeps alert state in `<root>/runs/monitor/alerts.json`
(changes appended to `alerts.jsonl`). A historical rerun older than the saved state does not
touch the state.
"""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from finqc.monitor import freshness, report, state, telegram
from finqc.monitor.alert_log import AlertLog, diff


def run(root: Path, now: datetime, report_date: date, *, push: bool) -> Path:
    folder = root / "runs" / "monitor"
    log = AlertLog(folder)
    session = freshness.expected_session("us", now, root=root).session
    market = state.build(root=root, now=now)
    # Alerts are replayed from the data, so the report always shows the change from the
    # previous session; the log only records changes it has not recorded yet.
    base = market.previous_alerts
    changes = diff(base, market.alerts)
    if log.previous(session) is not None:  # None: a rerun older than the saved state
        log.record(session, base, market.alerts)
    text = report.render(market, report_date, changes, report.warnings_for(market))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{report_date.isoformat()}.md"
    path.write_text(text)
    print(f"报告：{path}")
    if push:
        telegram.send(text)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--asof", type=date.fromisoformat, help="YYYY-MM-DD；默认现在")
    parser.add_argument("--root", type=Path, default=Path("data"))
    parser.add_argument("--push", action="store_true", help="推送到 Telegram")
    args = parser.parse_args()
    if args.asof is None:
        now = datetime.now(UTC)
        report_date = now.astimezone(ZoneInfo("Asia/Shanghai")).date()
    else:
        now = datetime.combine(args.asof, time(23, 59), ZoneInfo("America/New_York"))
        report_date = args.asof
    run(args.root, now, report_date, push=args.push)


if __name__ == "__main__":
    main()
