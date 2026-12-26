"""Run the China macro panel from FinQc. Ingestion, PIT reads and reporting stay separate."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
from contextlib import nullcontext
from datetime import date, datetime, time
from pathlib import Path
from types import ModuleType

from finqc.features import china_macro as official
from finqc.features import pit
from finqc.ingest.china import FEEDS, MODULES, nbs_industry, select, storage, web
from finqc.ingest.china.storage import LOCAL
from finqc.models import china_macro as models
from finqc.models import cohort_factors, demography
from finqc.research import china_baselines, evidence, report_index
from finqc.research import china_report as report


def parse(argv):
    parser = argparse.ArgumentParser(
        description="中国宏观分析 · 增量采集、离线复算和换汇测算"
    )
    actions = parser.add_subparsers(dest="action", required=True)
    for name, desc in (
        ("run", "检查并更新，再生成报告"),
        ("update", "只更新数据"),
        ("analysis", "只用本地数据生成报告"),
        ("status", "查看覆盖与缺口"),
        ("backtest", "用首次取得的公布值复核预测"),
        ("fx", "以人民币计价的外币回报测算"),
    ):
        child = actions.add_parser(name, help=desc)
        child.add_argument(
            "--data-dir",
            type=Path,
            default=storage.DEFAULT_ROOT,
            help="数据根目录，默认使用 FinQc 项目下的 data，与启动目录无关",
        )
        if name in ("run", "update", "analysis", "status"):
            child.add_argument(
                "--module", help="逗号分隔。按整份公报更新，可选 " + ", ".join(MODULES)
            )
        if name in ("run", "update"):
            controls = child.add_mutually_exclusive_group()
            controls.add_argument(
                "--force", action="store_true", help="重查选中来源的全部默认历史窗口"
            )
            controls.add_argument(
                "--retry",
                action="store_true",
                help="不等一小时冷却，按到期清单立即再查。--force 重查旧期中断后要重跑 --force，不用这个",
            )
        if name == "update":
            child.add_argument(
                "--back-to",
                type=lambda s: datetime.strptime(s, "%Y-%m").date(),
                metavar="YYYY-MM",
                help="与 --force 合用，把月度、季度来源的重查窗口向前延长到该月，不早于 2024-01",
            )
        if name in ("run", "analysis"):
            child.add_argument(
                "--offline", action="store_true", help="禁用网络，analysis 默认离线"
            )
            child.add_argument(
                "--no-forecast",
                action="store_true",
                help="生成报告但不记录新的机械预测",
            )
        if name == "analysis":
            child.add_argument(
                "--preview",
                action="store_true",
                help="只读，在 JSON 中直接返回 Markdown",
            )
        if name != "update":
            child.add_argument(
                "--as-of",
                "--asof",
                type=date.fromisoformat,
                help="本地历史快照 YYYY-MM-DD，自动离线",
            )
        if name == "fx":
            child.add_argument("--currency", choices=("USD", "HKD"), default="USD")
            child.add_argument(
                "--entry",
                action="append",
                type=float,
                help="人民币买入价，可重复，等额人民币分批",
            )
            child.add_argument(
                "--exit", type=float, help="期末人民币卖出价，买卖价缺省取最新中间价"
            )
            child.add_argument(
                "--capital", type=float, default=10000, help="人民币本金，默认 10000"
            )
            child.add_argument(
                "--foreign-return", type=float, default=0, help="外币持有期收益率百分数"
            )
            child.add_argument(
                "--cny-return", type=float, default=0, help="同期间人民币收益率百分数"
            )
            child.add_argument(
                "--cost",
                type=float,
                default=0,
                help="往返综合成本百分数，不重复计已含价差",
            )
    args = parser.parse_args(argv)
    if (getattr(args, "force", False) or getattr(args, "retry", False)) and (
        getattr(args, "offline", False) or getattr(args, "as_of", None)
    ):
        parser.error("强制联网检查不能与离线或历史模式同时使用")
    if getattr(args, "back_to", None) and not args.force:
        parser.error("--back-to 须与 --force 合用")
    return args


def calculate_fx(args, data):
    latest = data.get("safe_fx", {})
    use_quote = not args.entry or args.exit is None
    if use_quote and not latest:
        if args.as_of:
            raise ValueError(
                "截至指定日期本地无中间价快照。可同时指定 --entry 与 --exit 做情景测算"
            )
        raise ValueError(
            "本地无中间价，请先运行 update --module forex，或同时指定 --entry 与 --exit"
        )
    p = max(latest) if use_quote else None
    ref = latest[p]["values"].get(args.currency.lower() + "_cny") if p else None
    if use_quote and ref is None:
        raise ValueError("中间价缺少所选币种")
    result = models.fx_return(
        args.entry or [ref],
        ref if args.exit is None else args.exit,
        args.foreign_return,
        args.cny_return,
        args.cost,
        args.capital,
    )
    return {
        "currency": args.currency,
        "reference_date": p,
        "return_unit": "%",
        "capital_cny": args.capital,
        "foreign_return": args.foreign_return,
        "domestic_return": args.cny_return,
        "cost": args.cost,
        **{k: round(v, 8) for k, v in result.items()},
    }


def refresh_due(root: Path) -> list[str]:
    """Refresh all due releases once, without publishing a report or forecast.

    A release that was stored without some of its figures is not a failed one: its row tells."""
    try:
        with storage.lock(root):
            result = refresh(root, FEEDS, datetime.now(LOCAL), clock=lambda: datetime.now(LOCAL))
    except (OSError, ValueError):
        return ["cn_official"]
    return [f"cn_official/{feed}" for feed in _failed(result)]


def untaken(root: Path, when: datetime) -> dict[str, list[str]]:
    """What `status` and the report say of figures left out, by title, for the weekly brief.

    A store that cannot be read may not stop the brief, and is no proof of there being none."""
    found = {}
    for feed, spec in FEEDS.items():
        try:
            rows = pit.china_releases([feed], when, root=root).get(feed, {})
            lines = storage.untaken(spec, rows)
        except OSError:
            lines = ["库内版本读不出，不知道有没有未采用的读数"]
        if lines:
            found[report.TITLES[feed]] = lines
    return found


def _failed(result: dict) -> list[str]:
    """Feeds that could not be brought up to date, not those with a figure left out."""
    gaps = result.get("gaps", {})
    return sorted(k for k, detail in result.get("errors", {}).items() if detail != gaps.get(k))


def refresh(
    root: Path, feeds: dict, now: datetime, *, force=False, retry=False, clock=None
) -> dict:
    """Call under storage.lock. The long-term job also uses this path, without publishing forecasts."""
    data = pit.china_releases(feeds, now, root=root)
    state = storage.check_state(root)
    client = nbs_industry.ReleaseClient(
        web.Client(), state, feeds, now, force or retry, data
    )
    result = storage.update(
        root,
        feeds,
        data,
        state,
        now,
        client,
        force=force,
        retry=retry,
        clock=clock,
    )
    client.save_errors(root, state, result, now)
    return result


def _digest(obj) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()


def _code_digest(*modules: ModuleType) -> str:
    """Version IDs document changes. Source hashes also catch a forgotten version bump."""
    hashes = []
    for module in modules:
        if not module.__file__:
            raise ValueError(f"无法核对报告代码 {module.__name__}")
        hashes.append(hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest())
    return _digest(hashes)


def _fingerprints(feeds, data, day):
    common = _code_digest(report, models)
    population = (
        _code_digest(demography, cohort_factors) if "nbs_year" in feeds else None
    )
    return {
        k: _digest(
            [
                common,
                population if k == "nbs_year" else None,
                report.section_version(k, spec, day),
                data.get(k, {}),
            ]
        )
        for k, spec in feeds.items()
    }


def _previous_report(root: Path, cache: dict) -> dict:
    # Trust only the old report's per-feed cursors, never its cached prose.
    if any(cache.get("keys", {}).values()):
        return cache
    path = storage.folder(root) / "reported.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else cache


def _filled(root: Path, data: dict, previous: dict, when: datetime) -> dict[str, int | None]:
    """Known periods per feed that only gained fields since the last report. Not revisions.

    Every edition since then is compared with the one before it, so a figure that changed and
    changed back, or was corrected after it was first read, still makes the period a revision.
    None if an older edition cannot be read: the report then says that the two are not told
    apart."""
    counts: dict[str, int | None] = {}
    for feed, rows in data.items():
        cursor = previous.get("keys", {}).get(feed, 0)
        latest = previous.get("latest", {}).get(feed) or ""
        if not any(r["id"] > cursor and p <= latest for p, r in rows.items()):
            continue
        editions: dict[str, dict] = {}
        reported: set[str] = set()
        again: set[str] = set()
        changed: set[str] = set()
        try:
            versions = list(pit.china_versions(feed, when, root=root))
        except OSError as exc:
            print(f"china_macro: 不再区分 {feed} 的补录和修订，{exc}", file=sys.stderr)
            counts[feed] = None
            continue
        for row in versions:
            period, values = row["period"], row["values"]
            before = editions.get(period, {})
            editions[period] = values
            if row["id"] <= cursor:
                reported.add(period)
                continue
            again.add(period)
            if storage.revised_fields(before, values):
                changed.add(period)
        counts[feed] = len(reported & again - changed)
    return counts


def _write(path: Path, body: str, *, exclusive=False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=path.parent, encoding="utf-8", delete=False
    ) as f:
        tmp = Path(f.name)
        try:
            f.write(body)
            f.flush()
            if exclusive:
                os.link(tmp, path)
            else:
                tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def _intact(folder: Path, cache: dict, text: str, when: datetime) -> bool:
    """Cache integrity only. Never read a report's evidence from the mutable latest.md."""
    run = str(cache.get("ref", "")).removeprefix(f"{report_index.CHINA}:")
    if not re.fullmatch(r"\d{8}-\d{6}-\d{6}-[a-f0-9]{8}", run):
        return False
    md, meta = folder / f"{run}.md", folder / f"{run}.json"
    if any(p.is_symlink() for p in (folder, md, meta)):
        return False
    try:
        age = (when.date() - date.fromisoformat(cache["as_of"])).days
        return (
            0 <= age <= evidence.MAX_DAYS[report_index.CHINA]
            and cache["ref"] == f"{report_index.CHINA}:{run}"
            and cache["hash"] == _digest(text)
            and md.read_bytes() == text.encode("utf-8")
            and hashlib.sha256(meta.read_bytes()).hexdigest() == cache["manifest_hash"]
        )
    except (KeyError, OSError, TypeError, ValueError):
        return False


def make_report(root, feeds, data, coverage, when, *, historical=False, preview=False):
    day = when.date().isoformat()
    scores = china_baselines.backtest(when, root)
    folder = root / "reports" / "china_macro"
    selected = set(feeds) != set(FEEDS)
    archive_dir = folder / ("modules" if selected else "reports")
    if any(p.is_symlink() for p in (folder.parent, folder, archive_dir)):
        raise PermissionError("refusing linked report directory")
    tag = f"as-of-{day}" if historical else "latest"
    if selected:
        tag += "-" + "-".join(sorted(feeds))
    path = folder / f"{tag}.md"
    cache_path = folder / f".{tag}.json"
    cache = {}
    if path.is_symlink() or cache_path.is_symlink():
        raise PermissionError("refusing linked report file")
    if not historical and cache_path.is_file():
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    keys = report.release_keys(feeds, data)
    fingerprints = _fingerprints(feeds, data, day)
    signature = _digest(
        [
            models.BASELINE_VERSION,
            report_index.VERSION,
            evidence.VERSION,
            report.HEADER,
            report.TITLES,
            report.NO_NEWS,
            report.LIMITS,
            fingerprints,
            coverage,
            scores,
        ]
    )
    if (
        not preview
        and cache.get("signature") == signature
        and path.is_file()
        and _intact(archive_dir, cache, path.read_text(encoding="utf-8"), when)
    ):
        return {
            "path": str(path),
            "reused": True,
            "recalculated": [],
            "ref": cache.get("ref"),
        }
    cached = {
        k: v
        for k, v in cache.get("sections", {}).items()
        if k in fingerprints and cache.get("versions", {}).get(k) == fingerprints[k]
    }
    summary = None
    if not (historical or selected):
        previous = _previous_report(root, cache)
        summary = report.release_summary(
            data,
            keys,
            previous.get("keys"),
            previous.get("latest", {}),
            _filled(root, data, previous, when),
        )
    text, sections = report.render(
        feeds,
        data,
        coverage,
        day,
        summary=summary,
        scores=scores,
        cached=cached,
        historical=historical,
    )
    if preview:
        return {"markdown": text}
    ref = None
    if not historical:
        # Keep the existing latest.md pointers. A citation always targets a fixed pair.
        run = f"{when:%Y%m%d-%H%M%S-%f}-{secrets.token_hex(4)}"
        archive = archive_dir / f"{run}.md"
        ids, events = evidence.china(feeds, data, coverage, report.TITLES)
        meta = report_index.manifest(
            report_index.CHINA,
            run,
            tag,
            day,
            when,
            report.VERSION,
            {archive.name: report_index.digest(text)},
            ids,
            events,
            coverage=[
                f"cn:{feed}.{field}"
                for feed, spec in feeds.items()
                for field in spec["fields"]
            ],
        ) | {"events_version": evidence.VERSION}
        ref = meta["ref"]
        manifest_text = json.dumps(meta, ensure_ascii=False, indent=2)
        _write(archive, text, exclusive=True)
        _write(archive.with_suffix(".json"), manifest_text, exclusive=True)
    _write(path, text)
    if not historical:
        storage.write_json(
            cache_path,
            {
                "signature": signature,
                "ref": ref,
                "as_of": day,
                "manifest_hash": report_index.digest(manifest_text),
                "hash": _digest(text),
                "versions": fingerprints,
                "sections": sections,
                "keys": keys,
                "latest": {k: max(rows) for k, rows in data.items() if rows},
            },
        )
    return {
        "path": str(path),
        "reused": False,
        "ref": ref,
        "recalculated": sorted(set(feeds) - set(cached)),
    }


def execute(args, now, *, clock=None):
    root = storage.data_root(args.data_dir)
    feeds = select(getattr(args, "module", None))
    cutoff = getattr(args, "as_of", None)
    now = now.astimezone(LOCAL)
    if cutoff:
        if cutoff > now.date():
            raise ValueError("历史快照不能选未来日期")
        now = min(now, datetime.combine(cutoff, time.max, tzinfo=LOCAL))
    if getattr(args, "back_to", None):
        if not date(2024, 1, 1) <= args.back_to <= now.date():
            raise ValueError("--back-to 须在 2024-01 至本月之间")
        feeds = {
            k: spec if spec["freq"] == "D" else dict(spec, back_to=args.back_to)
            for k, spec in feeds.items()
        }
    if args.action == "backtest":
        scores = china_baselines.backtest(now, root)
        return {"scored": sum("actual" in r for r in scores), "forecasts": scores}
    if args.action == "fx":
        quotes = (
            {}
            if args.entry and args.exit is not None
            else pit.china_releases(["safe_fx"], now, root=root)
        )
        return calculate_fx(args, quotes)
    online = args.action in ("run", "update") and not (
        getattr(args, "offline", False) or cutoff
    )
    preview = getattr(args, "preview", False)
    result = {"online": online, "requests": 0}
    writing = args.action != "status" and not preview
    with storage.lock(root) if writing else nullcontext():
        if online:
            result.update(
                refresh(
                    root, feeds, now, force=args.force, retry=args.retry, clock=clock
                )
            )
            if clock:
                now = clock()
        data = pit.china_releases(feeds, now, root=root)
        if cutoff:
            result["no_snapshot"] = sorted(set(feeds) - data.keys())
        failures = {} if cutoff else storage.check_state(root).get("failures", {})
        errors = {
            k: v["detail"]
            for k, v in failures.items()
            if k in feeds and datetime.fromisoformat(v["checked"]) <= now
        }
        coverage = storage.coverage(feeds, data, now, errors)
        missing = {
            k: c["missing"]
            for k, c in coverage.items()
            if c["missing"] or not c["latest"]
        }
        if args.action != "status":
            for c in coverage.values():
                c.pop("unconfirmed_dates", None)
        if args.action in ("analysis", "run"):
            result["cross_checks"] = official.compare(data, now, root)
        untold = {k: c["untaken"] for k, c in coverage.items() if c["untaken"]}
        # What this run says about a failure comes before the record it left or found.
        errors |= result.get("errors", {})
        series = report.flatten(data)
        result.update(
            coverage=coverage,
            missing=missing,
            untaken=untold,
            errors=errors,
            observations=sum(c["observations"] for c in coverage.values()),
            indicators=len(series),
            as_of=now.date().isoformat(),
        )
        if args.action in ("analysis", "run"):
            # The old workflow allowed update followed by a separate offline report.
            # Only a current, non-preview report may log newly changed point forecasts.
            if not (preview or cutoff or args.no_forecast):
                result["forecasts_added"] = china_baselines.record(
                    series, now, root, offline=not online
                )
            result["report"] = make_report(
                root,
                feeds,
                data,
                coverage,
                now,
                historical=bool(cutoff),
                preview=preview,
            )
    return result


def main(argv=None):
    args = parse(argv)

    def clock():
        return datetime.now(LOCAL)

    try:
        result = execute(args, clock(), clock=clock)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        # A figure that was left out is told among the errors, but the release did come in.
        return int(bool(_failed(result)))
    except (ValueError, OSError) as exc:
        print(f"宏观分析未完成，{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
