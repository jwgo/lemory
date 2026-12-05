"""Temporal awareness: note dates + recency intent in queries (KR/EN).

Everything here is rule-based and local · no LLM, no API. Two jobs:

1. `doc_date(...)` · when was a note "about"? Priority: frontmatter date
   (date/created/day/updated) > a date in the filename/title (daily notes:
   `2026-07-08.md`, `2026.07.08`, `20260708`) > file mtime.

2. `parse_temporal(query, now)` · does the query care about time?
   * vague recency: 요새/요즘/최근/얼마 전/recently/lately/these days …
     → exponential recency boost, no hard range
   * explicit ranges: 오늘/어제/그저께/이번 주/지난주/이번 달/지난달/N일 전/
     today/yesterday/this week/last week/this month/last month/N days ago
     → boost notes dated inside the range
"""

from __future__ import annotations

import contextvars
import json
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

_FILENAME_DATE_RES = [
    re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)"),
    re.compile(r"(?<!\d)(\d{4})\.(\d{2})\.(\d{2})(?!\d)"),
    re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)"),
]

_FM_DATE_KEYS = ("date", "created", "day", "updated", "modified")

_FM_VALUE_RES = [
    re.compile(r"(\d{4})-(\d{2})-(\d{2})"),
    re.compile(r"(\d{4})\.(\d{2})\.(\d{2})"),
    re.compile(r"(\d{4})/(\d{2})/(\d{2})"),
]


def _to_epoch(y: int, m: int, d: int) -> Optional[float]:
    try:
        return datetime(y, m, d, 12).timestamp()  # noon: stable across TZ math
    except ValueError:
        return None


def _parse_date_value(value) -> Optional[float]:
    if isinstance(value, datetime):
        return value.timestamp()
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, 12).timestamp()
    if isinstance(value, (int, float)) and value > 1e9:
        return float(value)
    if isinstance(value, str):
        for pat in _FM_VALUE_RES:
            m = pat.search(value)
            if m:
                return _to_epoch(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def doc_date(title: str, path: str, frontmatter_json: str, mtime: float) -> float:
    """Best-effort 'when is this note about' timestamp (epoch seconds)."""
    try:
        fm = json.loads(frontmatter_json) if frontmatter_json else {}
    except json.JSONDecodeError:
        fm = {}
    if isinstance(fm, dict):
        for key in _FM_DATE_KEYS:
            if key in fm:
                ts = _parse_date_value(fm[key])
                if ts:
                    return ts
    for source in (title, path):
        for pat in _FILENAME_DATE_RES:
            m = pat.search(source)
            if m:
                ts = _to_epoch(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                if ts:
                    return ts
    return mtime


# ------------------------------------------------------------ reference time
# "today" for relative dates ('지난 화요일', 'two weeks ago'), recency and the
# optional as-of cut-off. Priority: an explicit reference time for the current
# call (Engine.search/ask(now=...), Engine.as_of(ts), or this context var) >
# the engine's `now` hook (`engine.now = lambda: ts`, kept for embedders and
# tests) > the wall clock. A context var, not engine state: concurrent
# requests on one engine (the HTTP server) never see each other's time.
_REF_TIME: "contextvars.ContextVar[Optional[float]]" = contextvars.ContextVar(
    "lemory_reference_time", default=None)


def reference_time(engine=None) -> float:
    """The moment of asking, as epoch seconds (see _REF_TIME)."""
    v = _REF_TIME.get()
    if v is not None:
        return float(v)
    fn = getattr(engine, "now", None)
    if callable(fn):
        return float(fn())
    return time.time()


@contextmanager
def as_of(ts: Optional[float]):
    """Evaluate searches / answers inside the block as if asked at `ts`
    (None = no override)."""
    if ts is None:
        yield
        return
    token = _REF_TIME.set(float(ts))
    try:
        yield
    finally:
        _REF_TIME.reset(token)


def parse_reference(value) -> Optional[float]:
    """'2023-05-28', '2023/05/28 (Sun) 06:47', '2023-05-28T06:47', an epoch
    number or a datetime -> epoch seconds (local time); None if unparseable."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, datetime):
        return value.timestamp()
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day).timestamp()
    m = re.match(r"\s*(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:\s*\(\w+\))?"
                 r"(?:[ T]+(\d{1,2}):(\d{2}))?", str(value))
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hh, mm = int(m.group(4) or 0), int(m.group(5) or 0)
    try:
        return datetime(y, mo, d, hh, mm).timestamp()
    except ValueError:
        return None


def end_of_day(ts: float) -> float:
    """Start of the day after ts's local date: notes carry dates, not times,
    so a note dated on the reference day is never 'after' it."""
    d = datetime.fromtimestamp(ts).date()
    return _day_bounds(d)[1]


# --------------------------------------------------------------- query intent
@dataclass
class TemporalIntent:
    recent: bool = False                      # vague "recent" prior
    range_start: Optional[float] = None       # explicit window (epoch)
    range_end: Optional[float] = None

    @property
    def active(self) -> bool:
        return self.recent or self.range_start is not None


_RECENT_RE = re.compile(
    # 최종/결국: 결정-회상의 최신성 표지 ("최종적으로 뭐 쓰기로 했지?" =
    # 가장 나중의 결정) — 에이전트 세션 기억에서 번복된 결정의 옛 세션이
    # 이기는 실패를 AgentMemQA가 잡아서 추가 (decision trap 0.5 → 0)
    r"요새|요즘|최근|얼마\s*전|근래|이즈음|지금|현재|이제|최종|결국|"
    r"\brecently\b|\blately\b|\bthese\s+days\b|\bnowadays\b|\bcurrently\b|"
    r"\bright\s+now\b|\bcurrent\b",
    re.IGNORECASE,
)

# ---- RETRIEVAL-3 relative expressions (resolved against the reference time)
# number words: Korean native numerals + English words ('두 달 전', 'two weeks ago')
_KO_NUM = {"한": 1, "두": 2, "세": 3, "석": 3, "네": 4, "넉": 4, "다섯": 5, "여섯": 6,
           "일곱": 7, "여덟": 8, "아홉": 9, "열": 10}
_EN_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
           "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
           "twelve": 12, "couple of": 2, "a couple of": 2, "few": 3, "a few": 3}
_KO_NUM_ALT = "다섯|여섯|일곱|여덟|아홉|한|두|세|석|네|넉|열"
_EN_NUM_ALT = ("a couple of|couple of|a few|few|one|two|three|four|five|six|seven|"
               "eight|nine|ten|eleven|twelve|an|a")
_KO_WEEKDAYS = "월화수목금토일"
_EN_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
                "sunday")

# '두 달 전', '3개월 전', '한 주 전', '1년 전' (units: 일/주/달/개월/년)
_KO_AGO_RE = re.compile(rf"(?<![\d가-힣])(\d+|{_KO_NUM_ALT})\s*(일|날|주|달|개월|년)\s*전")
_EN_AGO_RE = re.compile(rf"\b(\d+|{_EN_NUM_ALT})\s+(day|week|month|year)s?\s+ago\b",
                        re.IGNORECASE)
# rolling windows ending today: '지난 한 달 동안', '최근 2주간', 'past month',
# 'the past 3 weeks', 'last 2 months', 'over the past year'
_KO_ROLL_RE = re.compile(
    rf"(?:지난|최근|요\s*몇)\s*(\d+|{_KO_NUM_ALT})\s*(일|주|달|개월|년)\s*(?:간|동안|사이)?")
_EN_ROLL_RE = re.compile(
    rf"\b(?:past|last|previous)\s+(\d+|{_EN_NUM_ALT})?\s*(day|week|month|year)s?\b",
    re.IGNORECASE)
_KO_WEEKDAY_RE = re.compile(r"(지난|저번|이번|금주|다음)?\s*(?:주\s*)?([월화수목금토일])요일")
_EN_WEEKDAY_RE = re.compile(
    r"\b(last|this|next|every|on)?\s*(monday|tuesday|wednesday|thursday|friday|saturday|"
    r"sunday)\b", re.IGNORECASE)  # plural = recurring ('Tuesdays'): no window
_WEEKEND_RE = re.compile(r"(지난|저번|이번)?\s*주말|\b(last|this)?\s*weekend\b", re.IGNORECASE)
_YEAR_RE = re.compile(r"재작년|작년|지난\s*해|올해|금년|\b(?:last|this)\s+year\b",
                      re.IGNORECASE)
_UNIT_DAYS = {"일": 1, "날": 1, "day": 1, "주": 7, "week": 7}
_UNIT_MONTHS = {"달": 1, "개월": 1, "month": 1, "년": 12, "year": 12}


def _num(tok: Optional[str]) -> int:
    if tok is None or tok == "":
        return 1
    t = tok.strip().lower()
    if t.isdigit():
        return int(t)
    return _KO_NUM.get(t) or _EN_NUM.get(t) or 1


def _shift_months(d: date, months: int) -> date:
    """d moved `months` calendar months BACK (day clamped to month length)."""
    import calendar

    y, m = divmod(d.month - 1 - months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


_N_DAYS_RE = re.compile(r"(\d+)\s*(일|날)\s*전|\b(\d+)\s*days?\s+ago\b", re.IGNORECASE)
_N_WEEKS_RE = re.compile(r"(\d+)\s*주\s*전|\b(\d+)\s*weeks?\s+ago\b", re.IGNORECASE)
_LAST_N_DAYS_RE = re.compile(r"지난\s*(\d+)\s*일|\blast\s+(\d+)\s+days\b", re.IGNORECASE)


def _day_bounds(d: date) -> tuple[float, float]:
    start = datetime(d.year, d.month, d.day)
    return start.timestamp(), (start + timedelta(days=1)).timestamp()


def parse_temporal(query: str, now: Optional[float] = None) -> TemporalIntent:
    now = now or time.time()
    today = datetime.fromtimestamp(now).date()
    q = query.lower()

    def window(days_back_start: int, days_back_end: int = 0) -> TemporalIntent:
        s, _ = _day_bounds(today - timedelta(days=days_back_start))
        _, e = _day_bounds(today - timedelta(days=days_back_end))
        return TemporalIntent(recent=True, range_start=s, range_end=e)

    def span(a: date, b: date) -> TemporalIntent:
        return TemporalIntent(recent=True, range_start=_day_bounds(a)[0],
                              range_end=_day_bounds(b)[1])

    if re.search(r"그끄저께|그끄제", q):
        return window(3, 3)
    if re.search(r"그저께|그제|\bday\s+before\s+yesterday\b", q):
        return window(2, 2)
    if re.search(r"어제|\byesterday\b", q):
        return window(1, 1)
    if re.search(r"오늘|\btoday\b", q):
        return window(0, 0)
    monday = today - timedelta(days=today.weekday())
    # weekends: '지난 주말' / 'last weekend' = the Sat-Sun before this week;
    # '이번 주말' / 'this weekend' = this week's; a bare '주말에' = the latest
    # weekend that has started by today
    m = _WEEKEND_RE.search(q)
    if m:
        which = (m.group(1) or m.group(2) or "").lower()
        if which in ("이번", "this"):
            sat = monday + timedelta(days=5)
        elif which in ("지난", "저번", "last"):
            sat = monday - timedelta(days=2)
        else:
            sat = (monday + timedelta(days=5) if today.weekday() >= 5
                   else monday - timedelta(days=2))
        return span(sat, sat + timedelta(days=1))
    # weekdays: '지난 화요일' / 'last Tuesday' = the latest such day BEFORE
    # today; '이번 화요일' / 'this Tuesday' = this week's. A bare weekday
    # ('금요일에는 몇 시에 일어나?', 'on Tuesdays') is usually habitual, and
    # future ('다음', 'next') or recurring ('매주', 'every') mentions name no
    # past window · only the explicit 지난/이번/last/this forms resolve. One
    # day of slack each side (the session recording an event is often dated
    # the day after).
    wd = which = None
    m = _KO_WEEKDAY_RE.search(q)
    if m and m.group(1):
        which, wd = m.group(1), _KO_WEEKDAYS.index(m.group(2))
        which = {"저번": "지난", "금주": "이번"}.get(which, which)
    else:
        m = _EN_WEEKDAY_RE.search(q)
        if m and m.group(1):
            which, wd = m.group(1).lower(), _EN_WEEKDAYS.index(m.group(2).lower())
            which = {"last": "지난", "this": "이번"}.get(which, which)
    if wd is not None and which in ("지난", "이번"):
        if which == "이번":
            d = monday + timedelta(days=wd)
        else:
            back = (today.weekday() - wd) % 7
            if which == "지난" and back == 0:
                back = 7
            d = today - timedelta(days=back)
        return span(d - timedelta(days=1), d + timedelta(days=1))
    # rolling windows that end today ('지난 한 달 동안', 'past 2 weeks'); a
    # bare 'last week/month/year' stays the CALENDAR period (handled below)
    m = _KO_ROLL_RE.search(q) or _EN_ROLL_RE.search(q)
    if m and not (m.re is _EN_ROLL_RE and m.group(1) is None
                  and re.search(r"\blast\s+(?:week|month|year)\b", q)):
        n, unit = _num(m.group(1)), m.group(2).lower()
        if unit in _UNIT_DAYS:
            return window(n * _UNIT_DAYS[unit], 0)
        return span(_shift_months(today, n * _UNIT_MONTHS[unit]), today)
    # 'N units ago' with digits or number words ('두 달 전', 'two weeks ago'):
    # days +-1, weeks +-3 days, months +-15 days, years +-half a year
    m = _KO_AGO_RE.search(q) or _EN_AGO_RE.search(q)
    if m:
        n, unit = _num(m.group(1)), m.group(2).lower()
        if unit in ("일", "날", "day"):
            return window(n + 1, max(0, n - 1))
        if unit in ("주", "week"):
            return window(n * 7 + 3, max(0, n * 7 - 3))
        center = _shift_months(today, n * _UNIT_MONTHS[unit])
        half = 15 if _UNIT_MONTHS[unit] == 1 else 182
        return span(center - timedelta(days=half),
                    min(today, center + timedelta(days=half)))
    # calendar years: 작년/지난해/last year, 재작년, 올해/금년/this year (to date)
    m = _YEAR_RE.search(q)
    if m:
        t = m.group(0).lower()
        if t.startswith("재작년"):
            return span(date(today.year - 2, 1, 1), date(today.year - 2, 12, 31))
        if t == "작년" or t.startswith("지난") or t.startswith("last"):
            return span(date(today.year - 1, 1, 1), date(today.year - 1, 12, 31))
        return span(date(today.year, 1, 1), today)
    if re.search(r"지난\s*주|지난주|\blast\s+week\b", q):
        monday = today - timedelta(days=today.weekday())
        return TemporalIntent(
            recent=True,
            range_start=_day_bounds(monday - timedelta(days=7))[0],
            range_end=_day_bounds(monday - timedelta(days=1))[1],
        )
    if re.search(r"이번\s*주|금주|\bthis\s+week\b", q):
        monday = today - timedelta(days=today.weekday())
        return TemporalIntent(recent=True, range_start=_day_bounds(monday)[0],
                              range_end=_day_bounds(today)[1])
    if re.search(r"지난\s*달|지난달|\blast\s+month\b", q):
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        first_prev = last_prev.replace(day=1)
        return TemporalIntent(recent=True, range_start=_day_bounds(first_prev)[0],
                              range_end=_day_bounds(last_prev)[1])
    if re.search(r"이번\s*달|이달|\bthis\s+month\b", q):
        return TemporalIntent(recent=True,
                              range_start=_day_bounds(today.replace(day=1))[0],
                              range_end=_day_bounds(today)[1])
    m = re.search(r"(?<!\d)(\d{1,2})\s*월(?!\d)", q) or re.search(
        r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\b",
        q,
    )
    if m:
        month_names = ["january", "february", "march", "april", "may", "june", "july",
                       "august", "september", "october", "november", "december"]
        raw = m.group(1)
        month = int(raw) if raw.isdigit() else month_names.index(raw) + 1
        if 1 <= month <= 12:
            year = today.year if month <= today.month else today.year - 1
            first = date(year, month, 1)
            last = (date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)) - timedelta(days=1)
            return TemporalIntent(recent=True, range_start=_day_bounds(first)[0],
                                  range_end=_day_bounds(min(last, today))[1])

    m = _N_DAYS_RE.search(q)
    if m:
        n = int(next(g for g in m.groups() if g))
        return window(n + 1, max(0, n - 1))  # ±1 day slack around "N days ago"
    m = _N_WEEKS_RE.search(q)
    if m:
        n = int(next(g for g in m.groups() if g))
        return window(n * 7 + 3, max(0, n * 7 - 3))
    m = _LAST_N_DAYS_RE.search(q)
    if m:
        n = int(next(g for g in m.groups() if g))
        return window(n, 0)

    if _RECENT_RE.search(q):
        return TemporalIntent(recent=True)
    return TemporalIntent()


def recency_weight(doc_ts: float, now: float, half_life_days: float) -> float:
    """Exponential decay in [0, 1]: 1.0 for 'right now', 0.5 at one half-life.

    Age is quantized to week bands: to a person, "요새/최근" doesn't
    distinguish today from five days ago · within a band, relevance must
    decide the order; across bands, recency does.
    """
    age_days = max(0.0, (now - doc_ts) / 86400.0)
    banded = (age_days // 7.0) * 7.0
    return 0.5 ** (banded / max(half_life_days, 0.1))
