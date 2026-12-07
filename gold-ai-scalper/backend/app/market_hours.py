"""Gold market hours, trading sessions and ICT kill zones.

All windows are defined in the *local* time of the relevant financial centre and
converted with ``zoneinfo``, so daylight-saving changes in London and New York
are handled automatically (the two switch on different dates, which shifts the
overlap in UTC for a few weeks each year).

Spot gold (XAUUSD CFD) at most brokers trades from Sunday 18:00 New York time to
Friday 17:00 New York time with a daily maintenance break 17:00-18:00 New York
time. Brokers differ slightly — every value is configurable.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.timeutils import LONDON, NEW_YORK, TOKYO, UTC, ensure_utc


@dataclass(frozen=True)
class LocalWindow:
    name: str
    tz: ZoneInfo
    start: time
    end: time  # may be < start for windows crossing midnight

    def bounds_for(self, d: date) -> tuple[datetime, datetime]:
        """UTC bounds of the window that *starts* on local date ``d``."""
        start = datetime.combine(d, self.start, self.tz)
        end_date = d if self.end > self.start else d + timedelta(days=1)
        end = datetime.combine(end_date, self.end, self.tz)
        return start.astimezone(UTC), end.astimezone(UTC)

    def contains(self, t: datetime) -> bool:
        t = ensure_utc(t)
        local = t.astimezone(self.tz)
        for d in (local.date() - timedelta(days=1), local.date()):
            s, e = self.bounds_for(d)
            if s <= t < e:
                return True
        return False

    def current_or_last(self, t: datetime) -> tuple[datetime, datetime]:
        """Bounds of the window containing t, or the most recent one that ended before t."""
        t = ensure_utc(t)
        local = t.astimezone(self.tz)
        best: tuple[datetime, datetime] | None = None
        for back in range(0, 8):
            s, e = self.bounds_for(local.date() - timedelta(days=back))
            if s <= t:
                if best is None or s > best[0]:
                    best = (s, e)
        assert best is not None
        return best


SESSIONS: dict[str, LocalWindow] = {
    "asian": LocalWindow("asian", TOKYO, time(9, 0), time(17, 0)),
    "london": LocalWindow("london", LONDON, time(8, 0), time(17, 0)),
    "new_york": LocalWindow("new_york", NEW_YORK, time(8, 0), time(17, 0)),
}

# ICT kill zones, conventionally quoted in New York time.
KILL_ZONES: dict[str, LocalWindow] = {
    "asian_kz": LocalWindow("asian_kz", NEW_YORK, time(20, 0), time(0, 0)),
    "london_kz": LocalWindow("london_kz", NEW_YORK, time(2, 0), time(5, 0)),
    "new_york_kz": LocalWindow("new_york_kz", NEW_YORK, time(7, 0), time(10, 0)),
    "london_close_kz": LocalWindow("london_close_kz", NEW_YORK, time(10, 0), time(12, 0)),
}

# ICT Asian range used for liquidity: 20:00-00:00 New York time.
ASIAN_RANGE = LocalWindow("asian_range", NEW_YORK, time(20, 0), time(0, 0))


def active_sessions(t: datetime) -> list[str]:
    return [name for name, w in SESSIONS.items() if w.contains(t)]


def session_label(t: datetime) -> str:
    """Primary session label: overlap > new_york > london > asian > off_hours."""
    act = set(active_sessions(t))
    if {"london", "new_york"} <= act:
        return "overlap"
    for name in ("new_york", "london", "asian"):
        if name in act:
            return name
    return "off_hours"


def kill_zone(t: datetime) -> str | None:
    for name, w in KILL_ZONES.items():
        if w.contains(t):
            return name
    return None


@dataclass
class GoldMarketHours:
    open_weekday: int = 6  # Sunday (Mon=0)
    open_time: time = time(18, 0)  # New York
    close_weekday: int = 4  # Friday
    close_time: time = time(17, 0)
    daily_break_start: time = time(17, 0)
    daily_break_end: time = time(18, 0)
    tz: ZoneInfo = NEW_YORK
    holidays: frozenset[date] = frozenset()  # full-day closures (configure per broker)

    def is_open(self, t: datetime) -> bool:
        t = ensure_utc(t)
        local = t.astimezone(self.tz)
        if local.date() in self.holidays:
            return False
        wd, lt = local.weekday(), local.time()
        if wd == 5:  # Saturday
            return False
        if wd == self.open_weekday:  # Sunday
            return lt >= self.open_time
        if wd == self.close_weekday and lt >= self.close_time:
            return False
        if self.daily_break_start <= lt < self.daily_break_end:
            return False
        return True

    def next_close(self, t: datetime) -> datetime:
        """Next moment the market closes (daily break or weekend)."""
        t = ensure_utc(t)
        probe = t.replace(second=0, microsecond=0)
        for _ in range(60 * 24 * 8):
            probe += timedelta(minutes=1)
            if not self.is_open(probe):
                return probe
        return probe

    def last_open(self, t: datetime) -> datetime:
        """Most recent moment the market (re)opened at or before t (minute precision)."""
        t = ensure_utc(t)
        probe = t.replace(second=0, microsecond=0)
        if not self.is_open(probe):
            return probe
        for _ in range(60 * 24 * 8):
            prev = probe - timedelta(minutes=1)
            if not self.is_open(prev):
                return probe
            probe = prev
        return probe

    def expected_gap(self, a: datetime, b: datetime) -> bool:
        """True when the interval (a, b) contains a scheduled closure, so a missing
        candle there is expected rather than a data problem."""
        a, b = ensure_utc(a), ensure_utc(b)
        probe = a + timedelta(minutes=1)
        while probe < b:
            if not self.is_open(probe):
                return True
            probe += timedelta(minutes=1)
        return False

    def status(self, t: datetime) -> dict:
        t = ensure_utc(t)
        is_open = self.is_open(t)
        return {
            "open": is_open,
            "session": session_label(t) if is_open else "closed",
            "active_sessions": active_sessions(t) if is_open else [],
            "kill_zone": kill_zone(t) if is_open else None,
            "next_close": self.next_close(t).isoformat() if is_open else None,
            "opened_at": self.last_open(t).isoformat() if is_open else None,
        }


def session_windows_for_day(d: date) -> dict[str, dict[str, str]]:
    """UTC bounds for each session that starts on local date d (for the Sessions page)."""
    out = {}
    for name, w in {**SESSIONS, **KILL_ZONES}.items():
        s, e = w.bounds_for(d)
        out[name] = {"start": s.isoformat(), "end": e.isoformat()}
    ls, le = SESSIONS["london"].bounds_for(d)
    ns, ne = SESSIONS["new_york"].bounds_for(d)
    os_, oe = max(ls, ns), min(le, ne)
    if os_ < oe:
        out["overlap"] = {"start": os_.isoformat(), "end": oe.isoformat()}
    return out
