"""中国宏观的透明基线与汇率计算。纯函数，不读写存储，不做评分。

输入输出中的收益率与增速用百分数，水平值保持源单位。期间键为 ``YYYY`` 或
``YYYY-MM`` 这类字符串，日期键为 ISO 日期。调用方负责按 as-of 过滤输入。

迁移自 PersonalAgent ``skills/macro-analysis/scripts/models.py`` 的纯函数部分，接口与结果
未改动；预测存档与回测评分不在此模块。基线方法变化时升 ``BASELINE_VERSION``，
汇率口径变化时升 ``FX_VERSION``。
"""

import math
from datetime import date, timedelta
from statistics import median

from finqc.features.basic_stats import percent_change

VERSION = "china_macro@1"
BASELINE_VERSION = "china_baselines@1"
FX_VERSION = "china_fx@1"


def fx_return(entries, exit_rate, foreign, domestic, cost, capital):
    """Equal RMB tranches. Returns are for the holding period, cost charged once."""
    if not entries or not all(
        math.isfinite(x)
        for x in [*entries, exit_rate, foreign, domestic, cost, capital]
    ):
        raise ValueError("汇率和金额须为有限数字")
    if (
        min(entries) <= 0
        or exit_rate <= 0
        or min(foreign, domestic) <= -100
        or not 0 <= cost < 100
        or capital <= 0
    ):
        raise ValueError("价格和本金须为正，收益率须大于 -100%，成本在 [0,100) 内")
    entry = len(entries) / sum(1 / x for x in entries)
    multiplier = (1 + foreign / 100) * (1 - cost / 100)
    r = multiplier * exit_rate / entry - 1
    return {
        "entry": entry,
        "exit": exit_rate,
        "cny_return": 100 * r,
        "pnl_cny": r * capital,
        "vs_domestic_cny": (r - domestic / 100) * capital,
        "break_even": entry * (1 + domestic / 100) / multiplier,
        "required_foreign": 100
        * ((1 + domestic / 100) * entry / (exit_rate * (1 - cost / 100)) - 1),
    }


def year_ago(d, years=1):
    try:
        return d.replace(year=d.year - years)
    except ValueError:  # leap day
        return d.replace(year=d.year - years, day=28)


def fx_stats(series):
    """Use the last quote on or before the anniversary. Skip stale reference points."""
    end = date.fromisoformat(max(series))
    current = series[end.isoformat()]
    out = {"period": end.isoformat(), "rate": current, "changes": {}, "ranks": {}}
    for label, ref in (
        ("7日", end - timedelta(days=7)),
        ("30日", end - timedelta(days=30)),
        ("90日", end - timedelta(days=90)),
        ("1年", year_ago(end)),
    ):
        base = max((p for p in series if p <= ref.isoformat()), default=None)
        if base and (ref - date.fromisoformat(base)).days <= 10:
            out["changes"][label] = 100 * (current / series[base] - 1)
    for n in (3, 5, 10):
        left = year_ago(end, n)
        sample = [v for p, v in series.items() if p >= left.isoformat()]
        if (
            min(series) <= (left + timedelta(days=7)).isoformat()
            and len(sample) >= 200 * n
        ):
            out["ranks"][n] = 100 * sum(v <= current for v in sample) / len(sample)
    return out


def growth(y, x):
    return percent_change(y, x)


def forward(period, years=1):
    return str(int(period[:4]) + years) + period[4:]


def baselines(series):
    """Predict matching periods only. No mixing December totals with partial years.

    Yields ``(metric, period, target, estimate, method)``.
    """
    for key in (
        "births",
        "income",
        "local_debt",
        "fiscal_revenue",
        "cpi_yoy",
        "gdp_yoy",
    ):
        history = series.get(key)
        if not history:
            continue
        p = max(history)
        v = history[p]
        target = forward(p)
        if key in ("cpi_yoy", "gdp_yoy"):
            yield key, p, target, v, "同比增速不变"
            continue
        changes = []
        for i in range(3):
            x, y = forward(p, -i - 1), forward(p, -i)
            if x not in history or y not in history or history[x] <= 0:
                break
            changes.append(history[y] / history[x])
        if changes:
            yield (
                key,
                p,
                target,
                v * median(changes),
                f"近{len(changes)}次同期间增幅中位数",
            )
