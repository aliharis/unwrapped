"""Display helpers shared by the CLI and HTML reports.

Analytics code keeps raw numbers. These functions are presentation only.
"""

from __future__ import annotations

from datetime import UTC, date, datetime


def format_duration(ms: int | None) -> str:
    """Format milliseconds as a compact duration. ``None`` is ``unknown``."""

    if ms is None:
        return "unknown"
    if ms < 0:
        return "unknown"
    total_seconds = round(ms / 1000)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours:,}h {minutes}m"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def format_percent(value: float | None) -> str:
    if value is None:
        return "unknown"
    return f"{value * 100:.1f}%"


def format_day(value: date | None) -> str:
    if value is None:
        return "unknown"
    return f"{value.day} {value.strftime('%b %Y')}"


def format_datetime(value: datetime | None) -> str:
    if value is None:
        return "unknown"
    utc = value.astimezone(UTC)
    return utc.strftime("%Y-%m-%d %H:%M UTC")


def isoformat_utc(value: datetime) -> str:
    """ISO 8601 in UTC with a ``Z`` suffix."""

    utc = value.astimezone(UTC)
    if utc.microsecond:
        return utc.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")
