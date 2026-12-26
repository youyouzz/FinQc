"""Macro position map: factor framework (inputs, point-in-time panel, multi-window readings).

The position map describes where macro and market conditions stand; it is not a forecast.
Design: docs/macro-position.md (synthesis) and docs/macro-position/audit_design.md §A.2.

Time model. Every factor is evaluated on a grid of month ends plus the as-of day. At each grid
time a factor takes the latest observation of each input that was already published by then
(`finqc.features.pit.Release`), so history and the current reading follow the same rule.
Values come from the latest local vintage fetched by the as-of day; most history is therefore
today's revised data. Version selection and grade are separate:

- `Input.revised` picks the vintage. A shared series takes it from `macro_inputs`, so every
  panel replays a day from the same file; other inputs default to `grade != "A"`.
- The grade says how far a reading's history can be trusted: A market price, never revised
  (so it requires `revised=False`); B revised, but first releases are available (or revisions
  are small and checked); C revised or re-estimated with no historical vintages (model outputs
  such as r*, DKW).

Grade C readings are shown, but they never enter the extremes list or a pillar label.

Readings. For each factor the current value is ranked against its own month-end history in
three windows (full sample, since 1990, last ten years) with a midrank percentile, and the
number of separate past episodes at least as extreme is counted. Percentiles are rounded to
five points in reports because monthly macro series are so persistent that their effective
sample is tiny (docs/macro-position/methodology.md §1.3).
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd

from finqc.features import pit
from finqc.features.basic_stats import midrank_percentile
from finqc.features.macro_inputs import Raw

Grade = Literal["A", "B", "C"]
GRADE_ORDER = {"A": 0, "B": 1, "C": 2}

#: Windows used for every percentile: (name, start date or None for full, months or None).
WINDOWS: tuple[tuple[str, str | None, int | None], ...] = (
    ("full", None, None),
    ("since1990", "1990-01-01", None),
    ("last10y", None, 120),
)
SHORT_HISTORY = 120  # below this many full-window months: rank only, no tier, no vote
MIN_HISTORY = 36  # month-end points needed before a window's percentile is reported
EPISODE_GAP = 12  # months: runs closer than this count as one episode

#: Default staleness caps (days from the observation's period end to the as-of day).
MAX_AGE_DAYS = {"D": 12, "W": 21, "M": 80, "Q": 200}


# ---------------------------------------------------------------------------------------------
# Specs


@dataclass(frozen=True)
class Input:
    """One stored series a factor reads: `data/macro/<source>/<series>/` column `column`."""

    key: str
    source: str
    series: str
    release: pit.Release
    grade: Grade
    column: str = "value"
    note: str = ""
    max_age_days: int | None = None
    history_only: bool = False  # discontinued series kept for history; never judged stale
    revised: bool | None = None  # source revises published values; None: grade != "A"

    def __post_init__(self) -> None:
        if self.revised is None:
            object.__setattr__(self, "revised", self.grade != "A")
        if self.grade == "A" and self.revised:
            raise ValueError(f"{self.key}: grade A needs a series that is never revised")

    @property
    def max_age(self) -> int:
        return self.max_age_days or MAX_AGE_DAYS[self.release.period]

    @classmethod
    def of(
        cls,
        key: str,
        raw: Raw,
        grade: Grade,
        note: str = "",
        *,
        max_age: int | None = None,
        history_only: bool = False,
    ) -> Input:
        """An input on a shared series from `finqc.features.macro_inputs`, revision rule included."""
        return cls(
            key, raw.source, raw.series, raw.release, grade, raw.column, note, max_age,
            history_only, raw.revised,
        )


def stored(
    key: str,
    source: str,
    series: str,
    release: pit.Release,
    grade: Grade,
    note: str = "",
    *,
    column: str = "value",
    max_age: int | None = None,
    history_only: bool = False,
) -> Input:
    """An input on a series only one region reads; shared ones use `Input.of`."""
    return Input(key, source, series, release, grade, column, note, max_age, history_only)


@dataclass(frozen=True)
class Anchor:
    """A level with economic meaning, e.g. the 2% inflation target or Sahm's 0.5."""

    value: float
    label: str


@dataclass(frozen=True)
class Factor:
    """A factor of the position map.

    `direction` says what a high value means for its pillar: +1 tighter / hotter / dearer /
    more stress, -1 the opposite, 0 shown only (never scored). `compute` receives a `Context`
    and returns a `Known` series on the context's grid.
    """

    id: str
    version: str
    pillar: str
    label: str
    unit: str
    inputs: tuple[str, ...]
    compute: Callable[[Context], Known]
    direction: int = 1
    anchor: Anchor | None = None
    grade: Grade | None = None  # overrides the worst input grade
    note: str = ""
    decimals: int = 2
    period: str | None = None  # observation period if the factor resamples (e.g. daily → "M")
    headline: bool = True  # False: shown in the table only, never in the extremes list
    relative: bool = False  # size a one-month change in logs: a level that has grown many times over
    flag: Callable[[Context], str] | None = None  # a gap in the inputs the reader must see, or ""

    @property
    def key(self) -> str:
        return f"{self.id}@{self.version}"


@dataclass(frozen=True)
class Check:
    """A cycle-checklist item: a yes/no condition on one factor (`op` is '>=' or '<=')."""

    id: str
    label: str
    factor: str  # Factor.id
    op: Literal[">=", "<="]
    threshold: float
    note: str = ""
    on: Literal["value", "pct"] = "value"  # pct: expanding full-history percentile (0-100)


@dataclass(frozen=True)
class AlertRule:
    """An alert with hysteresis: it turns on when `enter` holds and stays on while `stay` holds.

    Both are (op, threshold) on one factor; `stay` must be looser than `enter`.
    """

    id: str
    label: str
    factor: str
    enter: tuple[Literal[">=", "<="], float]
    stay: tuple[Literal[">=", "<="], float]
    note: str = ""
    beside: Callable[[Context], str] | None = None  # a reading the open alert must be read with


@dataclass(frozen=True)
class MarketColumn:
    """A cleaned US close or a column of the daily A-share or Hong Kong aggregate."""

    market: Literal["us", "cn", "hk"]
    column: str


@dataclass(frozen=True)
class FactorSet:
    """Everything one region contributes to the map."""

    inputs: tuple[Input, ...]
    factors: tuple[Factor, ...]
    checks: tuple[Check, ...] = ()
    alerts: tuple[AlertRule, ...] = ()
    decompositions: tuple[Callable[[Context], Decomposition], ...] = ()
    pillars: Mapping[str, Pillar] = field(default_factory=dict)
    #: Local market columns use the context root. Custom, in-memory loaders take the as-of day.
    loaders: Mapping[str, MarketColumn | Callable[[pd.Timestamp], Obs]] = field(default_factory=dict)


@dataclass(frozen=True)
class Pillar:
    code: str
    name: str
    kind: Literal["pillar", "checklist", "evidence"]
    high: str  # word for a positive signed score, e.g. "偏紧"
    low: str  # word for a negative one, e.g. "偏松"
    region: str = "us"
    weak: bool = False  # members co-move loosely (docs/macro-position.md §6): list them by side
    beside: Callable[[Context], str] | None = None  # a reading shown with the members, no vote


@dataclass
class Decomposition:
    """A small explanatory table (e.g. real yield = expected path + term premium + liquidity)."""

    id: str
    title: str
    columns: list[str]
    rows: list[list[object]]
    note: str = ""


# ---------------------------------------------------------------------------------------------
# Known series: values on the grid plus the observation date behind each value


@dataclass
class Known:
    """A factor or input on the grid: `v` the values, `d` the date of the oldest observation
    behind each value (NaT where unknown). Arithmetic keeps the older date."""

    v: pd.Series
    d: pd.Series

    def _wrap(self, other: object, fn: Callable[[pd.Series, object], pd.Series]) -> Known:
        if isinstance(other, Known):
            dates = pd.concat([self.d, other.d], axis=1).min(axis=1, skipna=False)
            return Known(fn(self.v, other.v), dates)
        return Known(fn(self.v, other), self.d.copy())

    def __add__(self, o: object) -> Known:
        return self._wrap(o, lambda a, b: a + b)

    def __sub__(self, o: object) -> Known:
        return self._wrap(o, lambda a, b: a - b)

    def __mul__(self, o: object) -> Known:
        return self._wrap(o, lambda a, b: a * b)

    def __truediv__(self, o: object) -> Known:
        return self._wrap(o, lambda a, b: a / b)

    def __neg__(self) -> Known:
        return Known(-self.v, self.d.copy())

    def map(self, fn: Callable[[pd.Series], pd.Series]) -> Known:
        return Known(fn(self.v), self.d.copy())


def kchange(current: Known, past: Known, fn: Callable[[pd.Series, pd.Series], pd.Series] | None = None) -> Known:
    """A change of a series against its own earlier value (`fn`, default difference).

    Keeps the current observation date: the earlier value is old by construction."""
    fn = fn or (lambda a, b: a - b)
    return Known(fn(current.v, past.v), current.d.copy())


def kcoalesce(*items: Known) -> Known:
    """First available value in order (e.g. a long-history proxy behind a newer series)."""
    v, d = items[0].v.copy(), items[0].d.copy()
    for k in items[1:]:
        gap = v.isna()
        v[gap] = k.v[gap]
        d[gap] = k.d[gap]
    return Known(v, d)


# ---------------------------------------------------------------------------------------------
# Observation series: transforms by observation date, before placing on the grid


@dataclass
class Obs:
    """Observations indexed by date with their publication days (`pub`, same length).

    Transforms (year-on-year, changes, annualised rates) are taken by observation date, so a
    missing observation gives a missing result instead of silently pairing the wrong months.
    """

    values: pd.Series
    pub: pd.Series  # publication day per observation date
    period: str

    def _same(self, values: pd.Series) -> Obs:
        values = values.dropna()
        return Obs(values, self.pub.reindex(values.index), self.period)

    def lagged(self, months: int) -> pd.Series:
        """Value of the observation `months` before each date (exact month for M/Q data,
        nearest earlier observation within 10 days for daily and weekly data)."""
        target = self.values.index - pd.DateOffset(months=months)
        if self.period in ("M", "Q"):
            return pd.Series(
                self.values.reindex(target).to_numpy(), index=self.values.index
            )
        idx = self.values.index
        pos = idx.searchsorted(target, side="right") - 1
        out = np.full(len(idx), np.nan)
        ok = pos >= 0
        gap = (target[ok] - idx[pos[ok]]).days
        good = np.where(ok)[0][gap <= 10]
        out[good] = self.values.to_numpy()[pos[ok][gap <= 10]]
        return pd.Series(out, index=idx)

    def pct(self, months: int = 12) -> Obs:
        """Percent change over `months` (e.g. year-on-year inflation)."""
        return self._same((self.values / self.lagged(months) - 1.0) * 100.0)

    def ann(self, months: int) -> Obs:
        """Annualised percent change over `months`."""
        ratio = self.values / self.lagged(months)
        return self._same((ratio ** (12.0 / months) - 1.0) * 100.0)

    def diff(self, months: int) -> Obs:
        return self._same(self.values - self.lagged(months))

    def rolling(self, n: int, how: str = "mean") -> Obs:
        """Rolling statistic over the last `n` observations."""
        r = self.values.rolling(n, min_periods=n)
        return self._same(getattr(r, how)())

    def map(self, fn: Callable[[pd.Series], pd.Series]) -> Obs:
        return self._same(fn(self.values))

    def monthly(self, how: str = "last") -> Obs:
        """Collapse daily or weekly observations to one per month (published when the month's
        last observation was)."""
        months = self.values.index.to_period("M")
        values = getattr(self.values.groupby(months), how)()
        dates = pd.Series(self.values.index, index=self.values.index)
        last_obs = dates.groupby(months).max()
        last_pub = pd.Series(self.pub.to_numpy(), index=self.values.index).groupby(months).max()
        # A month counts only once it is over and its last day is published: a partial month
        # never stands in for the full one (same answer in real time and in history), nor does a
        # month whose data stop more than a long weekend before its end.
        month_end = pd.Series(
            pd.DatetimeIndex(last_obs.index.to_timestamp(how="end")).normalize(), index=last_obs.index
        )
        values = values[(month_end - last_obs).dt.days <= 5]
        last_obs, last_pub, month_end = (x[values.index] for x in (last_obs, last_pub, month_end))
        pub = pd.concat([last_pub, month_end + (last_pub - last_obs)], axis=1).max(axis=1)
        start = pd.DatetimeIndex(values.index.to_timestamp(how="start"))
        values.index, pub.index = start, start
        return Obs(values, pub, "M")


def combine(a: Obs, b: Obs, fn: Callable[[pd.Series, pd.Series], pd.Series]) -> Obs:
    """Combine two observation series on common dates; published when the later one is."""
    common = a.values.index.intersection(b.values.index)
    values = fn(a.values.reindex(common), b.values.reindex(common)).dropna()
    pub = pd.concat([a.pub.reindex(values.index), b.pub.reindex(values.index)], axis=1).max(
        axis=1
    )
    return Obs(values, pub, a.period)


# ---------------------------------------------------------------------------------------------
# Context: loads inputs once and hands factors their point-in-time view


NOT_YET = "as-of 时还没有观测（早于序列起点）"


class MissingInput(LookupError):
    pass


class Context:
    """Inputs of one run, read point-in-time for `asof`, on a grid of month ends + `asof`."""

    def __init__(
        self,
        inputs: Sequence[Input],
        asof: object,
        *,
        root: Path = pit.DATA,
        start: str = "1950-01-31",
        loaders: Mapping[str, MarketColumn | Callable[[pd.Timestamp], Obs]] | None = None,
    ) -> None:
        self.asof = pd.Timestamp(asof).normalize()  # type: ignore[arg-type]
        self.cutoff = self.asof  # inputs are read as of this day, also when seen from `at` a day
        self.root = root
        self.start = pd.Timestamp(start)
        self.times = self._grid()
        self.inputs = {i.key: i for i in inputs}
        self.loaders = dict(loaders or {})
        self._obs: dict[str, Obs] = {}
        self._daily: dict[str, pd.DataFrame] = {}
        self.meta: dict[str, dict[str, object]] = {}
        self.errors: dict[str, str] = {}

    def _grid(self) -> pd.DatetimeIndex:
        """Month ends (history), the as-of day, and the days exactly 1, 3 and 12 months earlier (so
        "1-month change" spans one month whatever the day of the month)."""
        ends = pd.date_range(self.start, self.asof, freq="ME")
        back = [self.asof - pd.DateOffset(months=m) for m in (1, 3, 12)]
        return pd.DatetimeIndex(
            sorted(set(ends) | {self.asof} | {b for b in back if b >= self.start}), name="time")

    def at(self, day: pd.Timestamp) -> Context:
        """The same inputs and vintages, as known on an earlier day (nothing is read twice)."""
        earlier = copy.copy(self)
        earlier.asof = day
        earlier.times = earlier._grid()
        return earlier

    # -- inputs

    def obs(self, key: str) -> Obs:
        """Observations of an input known by `asof` (raises MissingInput if unavailable)."""
        if key in self._obs:
            return self._obs[key]
        if key in self.errors:
            raise MissingInput(self.errors[key])
        try:
            obs = self._load(key)
        except (FileNotFoundError, KeyError, ValueError) as error:
            self.errors[key] = f"{type(error).__name__}: {error}"
            raise MissingInput(self.errors[key]) from error
        if obs.values.empty:
            self.meta.pop(key, None)
            self.errors[key] = NOT_YET
            raise MissingInput(NOT_YET)
        self._obs[key] = obs
        return obs

    def own_vintage(self, key: str) -> Obs:
        """`obs`, only from a version fetched by the as-of day. A table carries no "hindsight" mark
        on its figures, so it must not show a later version as what was known then."""
        obs = self.obs(key)
        if self.meta[key]["hindsight"]:
            raise MissingInput("截止日当天还没有取得过这个来源，不用后来的版本补")
        return obs

    def source_dates(self, key: str, period: pd.Timestamp) -> str:
        """The publication day by rule and the day the version in use was fetched, in words."""
        out = pit.published(pd.DatetimeIndex([period]), self.inputs[key].release)[0]
        stamp = pd.Timestamp(str(self.meta[key]["vintage"])[:15], tz="UTC").tz_convert(pit.SHANGHAI)
        return f"首次发布按规则最早在 {out:%Y-%m-%d}，本地版本取得于 {stamp:%Y-%m-%d}（上海时间）。"

    def input_stale(self, key: str) -> bool:
        """Whether a loaded input's newest observation is older than its cap at the as-of day."""
        last = self.meta.get(key, {}).get("last")
        if not last:
            return False
        spec = self.inputs.get(key)
        if spec is not None and spec.history_only:
            return False
        period = spec.release.period if spec else "D"
        cap = spec.max_age if spec else MAX_AGE_DAYS["D"]
        return pit.stale_on(pd.Timestamp(str(last)).date(), self.asof.date(), cap, period)

    def _market(self, spec: MarketColumn) -> Obs:
        """Cache each market aggregate only for this report, never across data roots."""
        if spec.market == "us":
            series = pit.close("us", spec.column, root=self.root)
        else:
            if spec.market not in self._daily:
                read = pit.cn_market_daily if spec.market == "cn" else pit.hk_market_daily
                self._daily[spec.market] = read(root=self.root)
            series = self._daily[spec.market][spec.column]
        values = pit.asof(series, self.cutoff).dropna()
        return Obs(values, pd.Series(values.index, index=values.index), "D")

    def _load(self, key: str) -> Obs:
        if key in self.loaders:
            loader = self.loaders[key]
            obs = self._market(loader) if isinstance(loader, MarketColumn) else loader(self.cutoff)
            self.meta[key] = {"vintage": "local", "hindsight": False, "last": _last(obs)}
            return obs
        if key not in self.inputs:
            raise KeyError(f"unknown input {key!r}")
        spec = self.inputs[key]
        values = pit.macro_known(
            spec.source,
            spec.series,
            spec.column,
            release=spec.release,
            asof=self.cutoff,
            root=self.root,
            revised=bool(spec.revised),
        )
        pub = pd.Series(values.attrs["published"], index=values.index)
        obs = Obs(values, pub, spec.release.period)
        self.meta[key] = {
            "vintage": values.attrs["vintage"],
            "hindsight": values.attrs["hindsight"],
            "last": _last(obs),
        }
        return obs

    def grade(self, keys: Sequence[str]) -> Grade:
        grades = [self.inputs[k].grade if k in self.inputs else "A" for k in keys]
        return max(grades, key=lambda g: GRADE_ORDER[g]) if grades else "A"

    # -- placing on the grid

    def known(self, src: str | Obs, months_back: int = 0) -> Known:
        """An input (by key) or a transformed `Obs` as known at each grid time.

        `months_back` evaluates it `months_back` months before each grid time (for changes of
        series whose transform cannot be taken by observation date)."""
        if isinstance(src, str):
            try:
                obs = self.obs(src)
            except MissingInput as error:
                if str(error) != NOT_YET:
                    raise
                # Not started yet at the as-of day: unknown everywhere (lets a factor fall back
                # to an older series, e.g. the point target before the target range).
                nan = pd.Series(np.nan, index=self.times)
                return Known(nan, pd.Series(pd.NaT, index=self.times))
        else:
            obs = src
        times = self.times
        if months_back:
            times = pd.DatetimeIndex(times - pd.DateOffset(months=months_back))
        pub = pd.DatetimeIndex(obs.pub.to_numpy())
        values = pit.known_at(obs.values, pub, times)
        epoch_days = (obs.values.index - pd.Timestamp("1970-01-01")).days.astype(float)
        days = pit.known_at(pd.Series(epoch_days, index=obs.values.index), pub, times)
        values.index = self.times
        d = pd.Series(
            pd.to_datetime(days.to_numpy(), unit="D", errors="coerce"), index=self.times
        )
        d[values.isna().to_numpy()] = pd.NaT
        return Known(values, d)


def one_decimal(x: float | None) -> float | None:
    """A table cell: one decimal, no "-0.0", and None (shown as a dash) where there is no figure."""
    return None if x is None or not math.isfinite(x) else round(float(x), 1) + 0.0


def three_year_range(obs: Obs, last: pd.Timestamp | None = None, step: int = 1) -> list[str]:
    """Highest and lowest value of the three years to `last` (default: the newest observation),
    each with the latest period it was seen, and with the periods missing from the window.

    `step` is the number of months between observations (quarterly data: always 3). The window
    never reaches further back to make up for a gap."""
    last = obs.values.index[-1] if last is None else last
    step = 3 if obs.period == "Q" else step
    part = obs.values[(obs.values.index > last - pd.DateOffset(years=3)) & (obs.values.index <= last)]
    if part.empty:
        return ["—", "—"]

    def name(day: pd.Timestamp | pd.Period) -> str:
        return f"{day.year}Q{day.quarter}" if obs.period == "Q" else f"{day.year}-{day.month:02d}"

    due = [last.to_period("M") - months for months in range(36 - step, -1, -step)]
    gaps = [month for month in due if month not in set(part.index.to_period("M"))]
    short = "" if not gaps else (
        f"；缺 {'、'.join(map(name, gaps))}" if len(gaps) <= 3
        else f"；只有 {len(due) - len(gaps)}/{len(due)} 期")
    newest_first = part[::-1]
    return [f"{one_decimal(part[day])}（{name(day)}{short}）"
            for day in (newest_first.idxmax(), newest_first.idxmin())]


def dash_note(rows: list[list[object]]) -> str:
    return "“—”是当期或对比期缺数，没有用别的月份代替。" if any(None in row for row in rows) else ""


def _last(obs: Obs) -> str | None:
    return obs.values.index[-1].date().isoformat() if len(obs.values) else None


# ---------------------------------------------------------------------------------------------
# Readings


def episode_runs(
    history: pd.Series, value: float, high: bool, gap: int = EPISODE_GAP
) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """(first, last) month-end of each run of history at least as extreme as `value`.

    Runs separated by fewer than `gap` months are merged into one episode."""
    hit = history >= value if high else history <= value
    runs: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    last_m = None
    for d in history.index[hit.to_numpy()]:
        m = d.year * 12 + d.month
        if last_m is None or m - last_m >= gap:
            runs.append((d, d))
        else:
            runs[-1] = (runs[-1][0], d)
        last_m = m
    return runs


def prior_runs(
    history: pd.Series, value: float, high: bool, gap: int = EPISODE_GAP,
    asof: pd.Timestamp | None = None,
) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Earlier episodes at least as extreme as `value`.

    With `asof`, an episode ending fewer than `gap` months before it is the current one and is
    left out."""
    runs = episode_runs(history, value, high, gap)
    if asof is not None and runs:
        now = asof.year * 12 + asof.month
        end = runs[-1][1]
        if now - (end.year * 12 + end.month) < gap:
            runs = runs[:-1]
    return runs


@dataclass
class WindowReading:
    name: str
    start: str | None
    n: int
    pct: float  # NaN if the window has fewer than MIN_HISTORY points


@dataclass
class Reading:
    """The current reading of one factor."""

    factor: Factor
    value: float
    data_date: str | None
    grade: Grade
    windows: list[WindowReading]
    episodes: int | None
    extremity: float  # conservative: min |pct-50| across windows with one sign; 0 if mixed
    side: int  # +1 high, -1 low, 0 window-sensitive / neutral
    signed: list[float]  # (pct-50)*direction per window
    change_1m: float
    change_3m: float
    change_z: float  # 1-month change in units of the history's s.d. of 1-month changes
    stale: bool
    missing: str | None = None
    history: pd.Series | None = None  # month-end history (for alerts and checks)
    episode_spans: list[str] = field(default_factory=list)  # "1979–1980" per earlier episode
    notes: list[str] = field(default_factory=list)

    @property
    def short(self) -> bool:
        """Full-window history shorter than SHORT_HISTORY months: rank only, no tier, no vote."""
        return not self.windows or self.windows[0].n < SHORT_HISTORY

    @property
    def window_sensitive(self) -> bool:
        pcts = [w.pct for w in self.windows if not math.isnan(w.pct)]
        return bool(pcts) and min(pcts) < 40 and max(pcts) > 60 and (max(pcts) - min(pcts)) >= 30


def _window_slice(history: pd.Series, start: str | None, months: int | None, asof: pd.Timestamp) -> pd.Series:
    if start is not None:
        return history[history.index >= pd.Timestamp(start)]
    if months is not None:
        return history[history.index > asof - pd.DateOffset(months=months)]
    return history


def read_factor(factor: Factor, ctx: Context) -> Reading:
    """Compute one factor and rank its current value against its own month-end history."""
    try:
        known = factor.compute(ctx)
    except MissingInput as error:
        return _missing(factor, ctx, str(error))
    v, d = known.v.astype(float), known.d
    current = float(v.iloc[-1])
    if math.isnan(current):
        return _missing(factor, ctx, "no value known at the as-of day")
    history = _fresh(known, factor, ctx).iloc[:-1]
    history = history[history.index.is_month_end].dropna()  # month ends only
    grade = factor.grade or ctx.grade(factor.inputs)
    windows: list[WindowReading] = []
    for name, start, months in WINDOWS:
        part = _window_slice(history, start, months, ctx.asof)
        pct = (
            midrank_percentile(part.to_numpy(), current)
            if len(part) >= MIN_HISTORY
            else float("nan")
        )
        first = part.index[0].date().isoformat() if len(part) else None
        windows.append(WindowReading(name, first, len(part), pct))
    pcts = [w.pct for w in windows if not math.isnan(w.pct)]
    side, extremity = 0, 0.0
    if pcts:
        if all(p > 50 for p in pcts):
            side, extremity = 1, min(p - 50 for p in pcts)
        elif all(p < 50 for p in pcts):
            side, extremity = -1, min(50 - p for p in pcts)
    runs = prior_runs(history, current, high=side >= 0, asof=ctx.asof) if side else []
    eps = len(runs) if side and len(history) else None
    spans = [f"{a.year}" if a.year == b.year else f"{a.year}–{b.year}" for a, b in runs]
    signed = [
        (w.pct - 50.0) * factor.direction if not math.isnan(w.pct) else float("nan")
        for w in windows
    ]
    date = d.iloc[-1]
    data_date = None if pd.isna(date) else pd.Timestamp(date).date().isoformat()
    stale = _stale(factor, ctx, date)
    ch1 = current - _value_months_back(v, ctx, 1)
    ch3 = current - _value_months_back(v, ctx, 3)
    diffs, step = history.diff().dropna(), ch1
    if factor.relative:
        diffs, step = np.log(history).diff().dropna(), math.log(current / (current - ch1))
    z = step / float(diffs.std()) if len(diffs) > 24 and float(diffs.std()) > 0 else float("nan")
    return Reading(
        factor, current, data_date, grade, windows, eps, extremity, side, signed,
        ch1, ch3, z, stale, history=history, episode_spans=spans,
        notes=_notes(factor, ctx, data_date, d),
    )


def _fresh(known: Known, factor: Factor, ctx: Context) -> pd.Series:
    """Values whose observation was fresh at that time (a gap in the data must not be filled by
    carrying one old value forward for years)."""
    cap, adjust = _age_rule(factor, ctx, history=True)
    ages = (pd.Series(known.v.index, index=known.v.index) - adjust(known.d)).dt.days
    return known.v.astype(float).where(ages <= cap)


def daily_path(factor: Factor, ctx: Context) -> pd.Series:
    """The factor as known on every calendar day up to the as-of day (inputs are not reloaded)."""
    days = copy.copy(ctx)
    days.times = pd.date_range(ctx.times[0], ctx.asof, name="time")
    return _fresh(factor.compute(days), factor, ctx)


def _notes(factor: Factor, ctx: Context, data_date: str | None, dates: pd.Series) -> list[str]:
    """Flags for the reader, e.g. a newer observation whose transform cannot be computed."""
    notes = [text] if factor.flag and (text := factor.flag(ctx)) else []
    if len(factor.inputs) == 1 and data_date:
        key = factor.inputs[0]
        spec = ctx.inputs.get(key)
        last = ctx.meta.get(key, {}).get("last")
        if spec is not None and spec.release.period in ("M", "Q") and last and str(last) > data_date:
            notes.append(f"最新一期（{last}）无法计算，沿用 {data_date}（如同比基期缺失）")
        back = dates[dates.index <= ctx.asof - pd.DateOffset(months=1)].dropna()
        if spec is not None and spec.release.period == "M" and len(back):
            now, then = pd.Period(data_date, "M"), back.iloc[-1].to_period("M")
            if (now - then).n > 1:
                notes.append(f"“1 个月变化”实为 {then} 到 {now}")
    return notes


def _value_months_back(v: pd.Series, ctx: Context, months: int) -> float:
    target = ctx.asof - pd.DateOffset(months=months)
    part = v[v.index <= target].dropna()
    return float(part.iloc[-1]) if len(part) else float("nan")


def _age_rule(
    factor: Factor, ctx: Context, history: bool = False
) -> tuple[int, Callable[[pd.Series], pd.Series]]:
    """Staleness cap (days) for a factor's observation date, and the shift from a period's
    first day to its end (monthly / quarterly observations are dated on their first day).

    History-only inputs set the rule only for `history`: a monthly series standing in for a
    daily one before the daily one starts keeps its months, while the current value is still
    judged by the inputs in use today."""
    keys = [k for k in factor.inputs
            if history or not (k in ctx.inputs and ctx.inputs[k].history_only)]
    caps = [ctx.inputs[k].max_age if k in ctx.inputs else MAX_AGE_DAYS["D"] for k in keys]
    periods = {ctx.inputs[k].release.period if k in ctx.inputs else "D" for k in keys}
    if factor.period:
        periods.add(factor.period)
        caps.append(MAX_AGE_DAYS[factor.period])

    def adjust(dates: pd.Series) -> pd.Series:
        if "Q" in periods:
            return dates + pd.offsets.QuarterEnd(0)
        if "M" in periods:
            return dates + pd.offsets.MonthEnd(0)
        return dates

    return max(caps, default=MAX_AGE_DAYS["D"]), adjust


def _stale(factor: Factor, ctx: Context, date: object) -> bool:
    """Stale if any input in use has stopped updating, or the value's own observation is
    older than the factor's cap."""
    if pd.isna(date):
        return True
    if any(ctx.input_stale(k) for k in factor.inputs if k in ctx.meta):
        return True
    cap, adjust = _age_rule(factor, ctx)
    end = adjust(pd.Series([pd.Timestamp(date)])).iloc[0]  # type: ignore[arg-type]
    return (ctx.asof - end).days > cap


def _missing(factor: Factor, ctx: Context, why: str) -> Reading:
    nan = float("nan")
    return Reading(
        factor, nan, None, factor.grade or "C", [], None, 0.0, 0, [], nan, nan, nan, True,
        missing=why,
    )


def alert_on(values: pd.Series, rule: AlertRule) -> pd.Series:
    """The alert's state at each point: on once `enter` holds, then while `stay` holds."""
    on, states = False, []
    for x in values:
        if not math.isnan(x):
            on = _holds(x, rule.stay if on else rule.enter)
        states.append(on)
    return pd.Series(states, index=values.index, dtype=bool)


def alert_state(
    path: pd.Series, rule: AlertRule
) -> tuple[bool, tuple[str, str] | None, float, int]:
    """(on now, first and last day of the latest run, share of days on, number of runs).

    Everything follows `path`, day by day from its first value, so a run inside one month is seen
    and no date or count depends on when the report runs."""
    days = alert_on(path[path.first_valid_index():], rule)
    starts = days.index[days & ~days.shift(fill_value=False)]
    run = None
    if len(starts):
        run = starts[-1].date().isoformat(), days.index[days][-1].date().isoformat()
    return bool(days.iloc[-1]), run, float(days.mean()), len(starts)


def _holds(x: float, cond: tuple[str, float]) -> bool:
    op, th = cond
    return x >= th if op == ">=" else x <= th


def expanding_percentiles(history: pd.Series, current: float) -> tuple[pd.Series, float]:
    """Midrank percentile of each month-end value against all earlier ones, and of `current`
    against the whole history (used by percentile-based checklist items)."""
    values = history.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    for i in range(MIN_HISTORY, len(values)):
        out[i] = midrank_percentile(values[:i], values[i])
    return pd.Series(out, index=history.index), midrank_percentile(values, current)


def check_state(history: pd.Series, current: float, check: Check) -> tuple[bool, str | None]:
    """Whether a checklist condition holds now and since which month it has held continuously."""
    if check.on == "pct":
        history, current = expanding_percentiles(history, current)
    if math.isnan(current):
        return False, None
    now = _holds(current, (check.op, check.threshold))
    if not now:
        return False, None
    since = None
    for when, x in history.iloc[::-1].items():
        if math.isnan(x) or not _holds(x, (check.op, check.threshold)):
            break
        since = when
    return True, (pd.Timestamp(since).date().isoformat() if since is not None else "本月")  # type: ignore[arg-type]
