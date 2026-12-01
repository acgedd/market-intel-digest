"""Time format for API responses: ISO 8601 with a time zone (UTC, ending in Z).

The database stores UTC without a zone (SQLite has no zone type), so a naive
datetime read from it is UTC.
"""

from __future__ import annotations

from datetime import UTC, date, datetime


def iso_utc(value: datetime | None, *, timespec: str = "seconds") -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec=timespec).replace("+00:00", "Z")


def iso_date(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def from_epoch(seconds: float | None) -> str | None:
    return None if seconds is None else iso_utc(datetime.fromtimestamp(seconds, UTC))
