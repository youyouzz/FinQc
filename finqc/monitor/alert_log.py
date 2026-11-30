"""Alert state across runs: the hysteresis base for today and an append-only change log.

`alerts.json` holds the session the alerts were last computed for, the active alerts before that
session (`base`) and after it (`active`), per US index symbol. A rerun for the same session
starts again from `base`, so it cannot double-apply hysteresis, and only logs a change it has not
logged yet. A run for an older session (a historical rerun) neither reads nor writes the state.
Changes are appended to `alerts.jsonl`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

Alerts = dict[str, frozenset[str]]


@dataclass(frozen=True)
class Change:
    symbol: str
    entered: frozenset[str]
    cleared: frozenset[str]


def _decode(raw: dict[str, list[str]]) -> Alerts:
    return {symbol: frozenset(ids) for symbol, ids in raw.items()}


def _encode(alerts: Alerts) -> dict[str, list[str]]:
    return {symbol: sorted(ids) for symbol, ids in sorted(alerts.items())}


class AlertLog:
    def __init__(self, folder: Path) -> None:
        self.state_path = folder / "alerts.json"
        self.log_path = folder / "alerts.jsonl"

    def _state(self) -> dict[str, object] | None:
        if not self.state_path.exists():
            return None
        state: dict[str, object] = json.loads(self.state_path.read_text())
        return state

    def previous(self, session: date) -> Alerts | None:
        """Active alerts to start `session` from; None for a session older than the state."""
        state = self._state()
        if state is None:
            return {}
        stored = date.fromisoformat(str(state["session"]))
        if session < stored:
            return None
        key = "base" if session == stored else "active"
        return _decode(state[key])  # type: ignore[arg-type]

    def record(self, session: date, base: Alerts, active: Alerts) -> list[Change]:
        """Save today's alerts and append the changes not logged yet; returns those changes."""
        state = self._state()
        logged = base
        if state is not None and date.fromisoformat(str(state["session"])) == session:
            logged = _decode(state["active"])  # type: ignore[arg-type]
        changes = []
        for symbol in sorted(set(base) | set(active) | set(logged)):
            now, before = (
                active.get(symbol, frozenset()),
                logged.get(symbol, frozenset()),
            )
            if now != before:
                changes.append(Change(symbol, now - before, before - now))
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(
            json.dumps(
                {
                    "session": session.isoformat(),
                    "base": _encode(base),
                    "active": _encode(active),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
        if changes:
            with self.log_path.open("a") as log:
                for c in changes:
                    log.write(
                        json.dumps(
                            {
                                "session": session.isoformat(),
                                "symbol": c.symbol,
                                "entered": sorted(c.entered),
                                "cleared": sorted(c.cleared),
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
        return changes


def diff(base: Alerts, active: Alerts) -> list[Change]:
    """Changes from `base` to `active` (for reports of runs that do not persist state)."""
    out = []
    for symbol in sorted(set(base) | set(active)):
        now, before = active.get(symbol, frozenset()), base.get(symbol, frozenset())
        if now != before:
            out.append(Change(symbol, now - before, before - now))
    return out
