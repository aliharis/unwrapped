"""Date filters for analytics, exports, and reports.

Boundaries are resolved in the configured IANA time zone and stored as UTC.
``start`` is inclusive and ``end`` is exclusive. ``--year``, ``--month``,
``--from``/``--to``, ``--last``, and ``--all-time`` cannot be combined.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from unwrapped.exceptions import PeriodError

_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
_DAY = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_LAST = re.compile(r"^(\d+)([dwmy])$")


@dataclass(frozen=True)
class ResolvedPeriod:
    label: str
    kind: str
    timezone: str
    start: datetime | None
    end: datetime | None

    @property
    def is_all_time(self) -> bool:
        return self.kind == "all_time"


def resolve_timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise PeriodError(
            f"Timezone {name!r} is not a recognised IANA name. "
            "Example: Europe/London. Set it in config.toml or with UNWRAPPED_TIMEZONE."
        ) from exc


def resolve_period(
    timezone_name: str,
    *,
    year: int | None = None,
    month: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    last: str | None = None,
    all_time: bool = False,
    today: date | None = None,
) -> ResolvedPeriod:
    zone = resolve_timezone(timezone_name)
    selected = [
        name
        for name, present in (
            ("--year", year is not None),
            ("--month", month is not None),
            ("--from/--to", from_date is not None or to_date is not None),
            ("--last", last is not None),
            ("--all-time", all_time),
        )
        if present
    ]
    if len(selected) > 1:
        joined = ", ".join(selected)
        raise PeriodError(f"Use only one date filter at a time. Got {joined}.")
    if not selected or all_time:
        return ResolvedPeriod("All time", "all_time", timezone_name, None, None)
    if year is not None:
        return _year(zone, timezone_name, year)
    if month is not None:
        return _month(zone, timezone_name, month)
    if from_date is not None or to_date is not None:
        return _range(zone, timezone_name, from_date, to_date)
    assert last is not None
    return _last(zone, timezone_name, last, today or datetime.now(zone).date())


def calendar_days(period: ResolvedPeriod, first: date | None, last_day: date | None) -> int | None:
    """Inclusive local days in the period.

    A bounded period uses its own start and end. All-time uses the first and
    last days that actually contain records. ``None`` means the span is unknown.
    """

    if period.start is not None and period.end is not None:
        zone = ZoneInfo(period.timezone)
        start_day = period.start.astimezone(zone).date()
        end_day = period.end.astimezone(zone).date()
        return (end_day - start_day).days
    if first is None or last_day is None:
        return None
    return (last_day - first).days + 1


def local_date(moment: datetime, timezone_name: str) -> date:
    return moment.astimezone(ZoneInfo(timezone_name)).date()


def _year(zone: ZoneInfo, name: str, year: int) -> ResolvedPeriod:
    if year < 1970 or year > 3000:
        raise PeriodError("--year must be between 1970 and 3000.")
    start = _midnight(zone, year, 1, 1)
    end = _midnight(zone, year + 1, 1, 1)
    return ResolvedPeriod(str(year), "year", name, start, end)


def _month(zone: ZoneInfo, name: str, month: str) -> ResolvedPeriod:
    match = _MONTH.fullmatch(month.strip())
    if match is None:
        raise PeriodError("--month must be a calendar month, for example 2026-12.")
    year = int(match.group(1))
    month_number = int(match.group(2))
    if month_number < 1 or month_number > 12:
        raise PeriodError("--month must be a calendar month, for example 2026-12.")
    start = _midnight(zone, year, month_number, 1)
    next_year = year + 1 if month_number == 12 else year
    next_month = 1 if month_number == 12 else month_number + 1
    end = _midnight(zone, next_year, next_month, 1)
    return ResolvedPeriod(f"{year:04d}-{month_number:02d}", "month", name, start, end)


def _range(
    zone: ZoneInfo,
    name: str,
    from_date: str | None,
    to_date: str | None,
) -> ResolvedPeriod:
    start_day = _parse_day("--from", from_date) if from_date else None
    end_day = _parse_day("--to", to_date) if to_date else None
    if start_day is not None and end_day is not None and start_day > end_day:
        raise PeriodError("--from must be on or before --to. Both dates are inclusive.")
    start = _midnight(zone, start_day.year, start_day.month, start_day.day) if start_day is not None else None
    end = None
    if end_day is not None:
        next_day = end_day + timedelta(days=1)
        end = _midnight(zone, next_day.year, next_day.month, next_day.day)
    label = f"{start_day.isoformat() if start_day else 'start'} to {end_day.isoformat() if end_day else 'latest'}"
    return ResolvedPeriod(label, "range", name, start, end)


def _last(zone: ZoneInfo, name: str, raw: str, today: date) -> ResolvedPeriod:
    match = _LAST.fullmatch(raw.strip())
    if match is None:
        raise PeriodError("--last must look like 90d, 12w, 6m, or 1y.")
    count = int(match.group(1))
    if count < 1:
        raise PeriodError("--last must be at least 1.")
    unit = match.group(2)
    if unit == "d":
        start_day = today - timedelta(days=count - 1)
    elif unit == "w":
        start_day = today - timedelta(days=count * 7 - 1)
    elif unit == "m":
        start_day = _shift_months(today, -count)
    else:
        start_day = _shift_months(today, -12 * count)
    end_day = today + timedelta(days=1)
    start = _midnight(zone, start_day.year, start_day.month, start_day.day)
    end = _midnight(zone, end_day.year, end_day.month, end_day.day)
    return ResolvedPeriod(f"Last {count}{unit}", "last", name, start, end)


def _parse_day(flag: str, value: str) -> date:
    match = _DAY.fullmatch(value.strip())
    if match is None:
        raise PeriodError(f"{flag} must be a date in YYYY-MM-DD form.")
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise PeriodError(f"{flag} is not a real calendar date.") from exc


def _midnight(zone: ZoneInfo, year: int, month: int, day: int) -> datetime:
    local = datetime(year, month, day, tzinfo=zone)
    return local.astimezone(UTC)


def _shift_months(value: date, months: int) -> date:
    index = value.month - 1 + months
    year = value.year + index // 12
    month = index % 12 + 1
    last = calendar.monthrange(year, month)[1]
    return date(year, month, min(value.day, last))
