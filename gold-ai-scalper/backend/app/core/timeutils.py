"""Time helpers. UTC everywhere internally; Asia/Muscat for display."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc
MUSCAT = ZoneInfo("Asia/Muscat")
NEW_YORK = ZoneInfo("America/New_York")
LONDON = ZoneInfo("Europe/London")
TOKYO = ZoneInfo("Asia/Tokyo")


def utcnow() -> datetime:
    return datetime.now(UTC)


def ensure_utc(dt: datetime) -> datetime:
    """Return an aware UTC datetime. Naive values are assumed to be UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def to_muscat(dt: datetime) -> datetime:
    return ensure_utc(dt).astimezone(MUSCAT)


def fmt_muscat(dt: datetime | None, fmt: str = "%Y-%m-%d %H:%M") -> str:
    if dt is None:
        return "-"
    return to_muscat(dt).strftime(fmt) + " GST"


def floor_time(dt: datetime, minutes: int) -> datetime:
    """Floor a UTC datetime to a timeframe boundary (bar open time).

    H4 bars are aligned to 00:00 UTC; D1 bars to 00:00 UTC. Brokers often align
    D1/H4 to their server time — :mod:`app.data.resample` documents this.
    """
    dt = ensure_utc(dt)
    epoch_min = int(dt.timestamp() // 60)
    floored = epoch_min - (epoch_min % minutes)
    return datetime.fromtimestamp(floored * 60, UTC)


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.strip().replace("Z", "+00:00")
    try:
        return ensure_utc(datetime.fromisoformat(v))
    except ValueError:
        return None


def iso(dt: datetime | None) -> str | None:
    return ensure_utc(dt).isoformat() if dt else None


def minutes(n: float) -> timedelta:
    return timedelta(minutes=n)
