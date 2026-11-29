"""Economic calendar: configured feed (JSON list) and/or manually entered events."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from app.db import session_scope
from app.models import ApiUsage, EconomicEvent
from app.security.sanitize import clean_text

HIGH_IMPACT_KEYWORDS = ("fomc", "rate decision", "interest rate", "cpi", "ppi", "non-farm", "nonfarm",
                        "payrolls", "gdp", "unemployment", "powell", "fed chair")


class CalendarEngine:
    def __init__(self, url: str | None, client: httpx.AsyncClient | None = None):
        self.url = url
        self._client = client
        self.last_success_at: datetime | None = None
        self.last_error: str | None = None
        self.last_attempt_at: datetime | None = None
        self.min_interval = timedelta(hours=1)  # feeds update at most hourly; be a polite client

    def has_data(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        with session_scope() as s:
            return bool(s.scalar(select(EconomicEvent.id).where(
                EconomicEvent.scheduled_at >= now - timedelta(days=1),
                EconomicEvent.scheduled_at <= now + timedelta(days=7)).limit(1)))

    @property
    def configured(self) -> bool:
        return bool(self.url) or self.has_data()

    @staticmethod
    def parse(rows: list[dict]) -> list[dict]:
        out = []
        for r in rows:
            try:
                when = datetime.fromisoformat(str(r.get("date") or r.get("scheduled_at")).replace("Z", "+00:00"))
            except ValueError:
                continue
            if when.tzinfo is None:
                when = when.replace(tzinfo=UTC)
            title = clean_text(r.get("title", ""), 255)
            impact = str(r.get("impact", "low")).lower()  # e.g. "High" / "Medium" / "Low" / "Holiday"
            if any(k in title.lower() for k in HIGH_IMPACT_KEYWORDS) and impact not in ("high",):
                impact = "high" if impact == "medium" else impact
            out.append({"title": title, "country": clean_text(r.get("country", ""), 16).upper(),
                        "impact": impact if impact in ("low", "medium", "high") else "low",
                        "scheduled_at": when.astimezone(UTC), "forecast": clean_text(str(r.get("forecast") or ""), 64) or None,
                        "previous": clean_text(str(r.get("previous") or ""), 64) or None, "source": "feed"})
        return out

    def store(self, events: list[dict]) -> int:
        added = 0
        with session_scope() as s:
            for e in events:
                exists = s.scalar(select(EconomicEvent.id).where(
                    EconomicEvent.title == e["title"], EconomicEvent.country == e["country"],
                    EconomicEvent.scheduled_at == e["scheduled_at"]))
                if not exists:
                    s.add(EconomicEvent(**e))
                    added += 1
        return added

    async def refresh(self, force: bool = False) -> dict:
        if not self.url:
            return {"configured": self.configured, "source": "manual" if self.configured else None, "added": 0}
        now = datetime.now(UTC)
        if not force and self.last_attempt_at and now - self.last_attempt_at < self.min_interval:
            return {"configured": True, "skipped": "fetched less than an hour ago"}
        self.last_attempt_at = now
        client = self._client or httpx.AsyncClient(timeout=15)
        try:
            r = await client.get(self.url)
            r.raise_for_status()
            rows = r.json()
            added = self.store(self.parse(rows if isinstance(rows, list) else rows.get("events", [])))
            self.last_success_at, self.last_error = datetime.now(UTC), None
            ok = True
        except Exception as exc:  # noqa: BLE001
            self.last_error, added, ok = f"{type(exc).__name__}: {exc}"[:300], 0, False
        finally:
            if self._client is None:
                await client.aclose()
        with session_scope() as s:
            s.add(ApiUsage(provider="calendar", category="news", endpoint="calendar", success=ok))
        return {"configured": True, "added": added, "error": self.last_error}

    def feed_stale(self, max_age_hours: int = 24) -> bool:
        if not self.url:
            return False
        return self.last_success_at is None or datetime.now(UTC) - self.last_success_at > timedelta(hours=max_age_hours)

    @staticmethod
    def upcoming(hours: int = 168, now: datetime | None = None) -> list[EconomicEvent]:
        now = now or datetime.now(UTC)
        with session_scope() as s:
            return list(s.scalars(select(EconomicEvent).where(
                EconomicEvent.scheduled_at >= now - timedelta(hours=2),
                EconomicEvent.scheduled_at <= now + timedelta(hours=hours)).order_by(EconomicEvent.scheduled_at)))

    def status(self) -> dict:
        return {"configured": self.configured, "feed_url_set": bool(self.url), "feed_url": self.url,
                "last_success_at": self.last_success_at.isoformat() if self.last_success_at else None,
                "last_error": self.last_error}
