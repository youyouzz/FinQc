"""Shell wiring for China bulletin updates. Fake interpreter only: no network or real data."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from finqc.ingest.china import FEEDS
from finqc.research import china_baselines
from finqc.research import china_macro as cli

REPO = Path(__file__).resolve().parents[1]
BIG = '{"coverage": {"safe_fx": "much JSON"}}'

FAKE_PYTHON = f"""#!/bin/bash
# Run lock helpers with the real interpreter; record and fake every module call.
if [ "$1" = -c ]; then exec {sys.executable} "$@"; fi
echo "$*" >> "$CALLS"
case "$*" in
  *finqc.ai.briefs.long_term*) echo "${{FINQC_MARKET_UPDATE-unset}}" > "$CALLS.market"
    echo "${{FINQC_STEP_LOG-unset}}" > "$CALLS.steps" ;;
esac
[ -n "${{FAKE_FAIL:-}}" ] && [ "$*" = "$FAKE_FAIL" ] && exit 1
case "$*" in
  *finqc.research.china_macro*)
    echo '{BIG}'
    [ -n "${{FAKE_CHINA_FAIL:-}}" ] && {{ echo "宏观分析未完成，lock" >&2; exit 2; }}
    exit 0 ;;
  *finqc.ai.briefs.long_term*) echo data/private/research/x/report.private.md ;;
esac
exit 0
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "jobs").mkdir()
    for name in ("daily.sh", "long_term.sh"):
        shutil.copy(REPO / "jobs" / name, tmp_path / "jobs" / name)
    fake = tmp_path / ".venv" / "bin" / "python"
    fake.parent.mkdir(parents=True)
    fake.write_text(FAKE_PYTHON)
    fake.chmod(0o755)
    # No other data job is running in this sandbox, whatever the host is doing.
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "pgrep").write_text("#!/bin/sh\nexit 1\n")
    (tools / "pgrep").chmod(0o755)
    return tmp_path


def run(repo: Path, script: str, *args: str, **env: str):
    base = {
        k: v
        for k, v in os.environ.items()
        if k not in ("TUSHARE_TOKEN", "INDEXONE_API_KEY", "FAKE_CHINA_FAIL")
    }
    base.update(
        CALLS=str(repo / "calls.log"),
        PATH=f"{repo / 'tools'}:{os.environ['PATH']}",
        **env,
    )
    result = subprocess.run(
        [str(repo / "jobs" / script), *args],
        cwd=repo,
        env=base,
        capture_output=True,
        text=True,
        check=False,
    )
    calls = repo / "calls.log"
    lines = calls.read_text().splitlines() if calls.exists() else []
    calls.unlink(missing_ok=True)
    return result, lines


def daily_log(repo: Path) -> str:
    return "".join(
        p.read_text() for p in sorted((repo / "data/runs/daily/logs").glob("*.log"))
    )


def test_daily_updates_china_bulletins_once_and_keeps_json_out_of_log(repo):
    result, calls = run(repo, "daily.sh")
    assert result.returncode == 0, result.stderr
    china = [c for c in calls if "china_macro" in c]
    assert china == ["-m finqc.research.china_macro update"]
    assert calls.index(china[0]) > calls.index("-m finqc.ingest.macro")
    log = daily_log(repo)
    assert "--- " in log and "china macro update" in log and BIG not in log
    assert "failed: none" in log
    (out,) = (repo / "data/runs/daily/logs").glob("china-macro-*.json")
    assert out.read_text().strip() == BIG
    assert not result.stdout and not (repo / "ledger").exists()


def test_daily_records_china_failure_and_still_runs_other_steps(repo):
    result, calls = run(repo, "daily.sh", "--fundamentals", FAKE_CHINA_FAIL="1")
    assert result.returncode == 1
    assert calls[-1] == "-m finqc.ingest.fundamentals --market us"
    log = daily_log(repo)
    assert "!!! china macro update failed" in log and "宏观分析未完成" in log
    assert "failed: china macro update" in log and BIG not in log


def test_daily_skip_download_never_starts_china_update(repo):
    result, calls = run(repo, "daily.sh", "--skip-download")
    assert result.returncode == 0, result.stderr
    assert calls and not any("china_macro" in c or "--update" in c for c in calls)
    assert not list((repo / "data/runs/daily/logs").glob("china-macro-*.json"))


BRIEF = "-m finqc.ai.briefs.long_term"


def test_sync_delegates_the_only_bulletin_update_to_the_brief(repo):
    keys = {"TUSHARE_TOKEN": "fake", "INDEXONE_API_KEY": "fake"}
    result, calls = run(repo, "long_term.sh", "--sync", **keys)
    assert result.returncode == 0, result.stderr
    assert "-m finqc.ingest.macro" in calls
    assert not any("china_macro" in c for c in calls)
    assert calls.count(f"{BRIEF} --refresh") == 1
    assert result.stdout.splitlines() == ["data/private/research/x/report.private.md"]


@pytest.mark.parametrize(
    ("args", "brief"),
    [
        (["--sync"], f"{BRIEF} --refresh"),  # no credentials: daily.sh is skipped
        (["--refresh"], f"{BRIEF} --refresh"),
        (["--refresh", "--full"], f"{BRIEF} --refresh --full"),
        ([], BRIEF),
    ],
)
def test_long_term_without_daily_lets_brief_fill_china_gaps(repo, args, brief):
    result, calls = run(repo, "long_term.sh", *args)
    assert result.returncode == 0, result.stderr
    assert not any("china_macro" in c or "finqc.ingest" in c for c in calls)
    assert calls.count(brief) == 1
    assert any("finqc.research.household --due-only" in c for c in calls)
    expected = "skipped TUSHARE_TOKEN INDEXONE_API_KEY" if "--sync" in args else "none"
    assert market_state(repo) == expected


def market_state(repo) -> str:
    """What the fake brief found in FINQC_MARKET_UPDATE."""
    return (repo / "calls.log.market").read_text().strip()


def test_brief_learns_which_market_step_failed_and_never_a_key(repo):
    keys = {"TUSHARE_TOKEN": "s3cret-a", "INDEXONE_API_KEY": "s3cret-b"}
    failing = "-m finqc.ingest.quality hk"
    result, calls = run(repo, "long_term.sh", "--sync", FAKE_FAIL=failing, **keys)
    assert result.returncode == 0, result.stderr
    assert "-m finqc.ingest.clean hk" not in calls  # the earlier clean data stays
    state = market_state(repo)
    assert state.startswith(
        "ran;us update=ok;us quality=ok;us clean=ok;hk update=ok;hk quality=failed;"
        "cn update=ok;cn quality=ok;cn clean=ok;macro update=ok"
    )
    assert "s3cret" not in state + result.stdout + result.stderr
    # Say what failed. The markets are not to blame for a failed macro series or filing.
    assert "hk quality" in result.stderr and "market" not in result.stderr
    # The steps stay on disk, for a run whose brief never appears.
    (steps,) = (repo / "data/runs/daily/logs").glob("*.steps")
    assert "hk quality=failed\n" in steps.read_text() and "s3cret" not in steps.read_text()
    assert (repo / "calls.log.steps").read_text().strip() == f"data/runs/daily/logs/{steps.name}"

    failing = "-m finqc.ingest.macro"
    result, _ = run(repo, "long_term.sh", "--sync", FAKE_FAIL=failing, **keys)
    assert result.returncode == 0
    assert "macro update" in result.stderr and "market" not in result.stderr
    assert len(list((repo / "data/runs/daily/logs").glob("*.steps"))) == 2

    # One missing variable is named alone, and an old value is never passed on.
    old = {"FINQC_MARKET_UPDATE": "ran;us clean=ok"}
    result, calls = run(repo, "long_term.sh", "--sync", TUSHARE_TOKEN="s3cret-a", **old)
    assert market_state(repo) == "skipped INDEXONE_API_KEY"
    assert "INDEXONE_API_KEY" in result.stderr and "TUSHARE_TOKEN" not in result.stderr
    run(repo, "long_term.sh", "--refresh", **old)
    assert market_state(repo) == "none"


def test_daily_alone_needs_no_step_file(repo):
    result, _ = run(repo, "daily.sh", "--skip-download", FAKE_FAIL="-m finqc.ingest.clean us")
    assert result.returncode == 1 and not result.stderr
    assert "failed: us clean" in daily_log(repo)


def test_long_term_rejects_internal_flag_and_preview_stays_read_only(repo):
    result, calls = run(repo, "long_term.sh", "--defer-cn-official")
    assert result.returncode == 2 and not calls
    result, calls = run(repo, "long_term.sh", "--preview")
    assert result.returncode == 0 and calls == [f"-B {BRIEF} --preview"]
    assert not (repo / "data").exists()


def test_update_action_never_records_point_forecasts(tmp_path, monkeypatch):
    refresh = []
    monkeypatch.setattr(
        cli, "refresh", lambda *a, **k: refresh.append(a) or {"errors": {}}
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("update must not record forecasts")

    monkeypatch.setattr(china_baselines, "record", forbidden)
    args = cli.parse(["update", "--data-dir", str(tmp_path / "data")])
    result = cli.execute(args, datetime.now(cli.LOCAL))
    assert result["online"] and len(refresh) == 1 and set(refresh[0][1]) == set(FEEDS)
    assert "forecasts_added" not in result and "report" not in result
    assert not (tmp_path / "data" / "ledger").exists()
