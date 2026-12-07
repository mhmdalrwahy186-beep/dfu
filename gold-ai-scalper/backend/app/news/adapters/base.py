"""Common adapter plumbing: polite HTTP client, quotas, item construction."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

import httpx

from app.core.timeutils import ensure_utc, utcnow
from app.news.models import EconomicEvent, NewsItem
from app.news.sanitize import clean_text, clean_url, domain_of, looks_injected
from app.news.sources import BY_KEY, Source, source_for_domain

USER_AGENT = "GoldAIScalper/1.0 (open-source research tool; polite polling)"
log = logging.getLogger("gold.news")


def make_client(timeout: float = 15.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True)


class AdapterState:
    def __init__(self) -> None:
        self.last_run: datetime | None = None
        self.last_ok: datetime | None = None
        self.last_error: str | None = None
        self.items_last_run = 0
        self.errors = 0
        self.disabled_reason: str | None = None

    def to_dict(self) -> dict:
        return {"last_run": self.last_run.isoformat() if self.last_run else None,
                "last_ok": self.last_ok.isoformat() if self.last_ok else None, "last_error": self.last_error,
                "items_last_run": self.items_last_run, "errors": self.errors, "disabled_reason": self.disabled_reason}


class BaseAdapter:
    key: str = "base"
    kind: str = "news"  # news / calendar
    min_interval_s: float = 300

    def __init__(self, client: httpx.AsyncClient | None = None):
        self.client = client or make_client()
        self.state = AdapterState()
        self._last_request: float | None = None

    @property
    def source(self) -> Source | None:
        return BY_KEY.get(self.key)

    @property
    def configured(self) -> bool:
        return True

    def due(self, now: datetime) -> bool:
        if self.state.last_run is None:
            return True
        return (now - self.state.last_run).total_seconds() >= self.min_interval_s

    async def polite_get(self, url: str, params: dict | None = None, min_gap: float = 1.0) -> httpx.Response:
        gap = None if self._last_request is None else time.monotonic() - self._last_request
        if gap is not None and gap < min_gap:
            await asyncio.sleep(min_gap - gap)
        self._last_request = time.monotonic()
        return await self.client.get(url, params=params)

    async def run(self) -> list:
        self.state.last_run = utcnow()
        try:
            out = await self.fetch()
            self.state.last_ok = utcnow()
            self.state.items_last_run = len(out)
            self.state.last_error = None
            return out
        except Exception as e:  # adapters fail independently
            self.state.errors += 1
            self.state.last_error = f"{e.__class__.__name__}: {str(e)[:200]}"
            log.warning("news adapter %s failed: %s", self.key, self.state.last_error)
            return []

    async def fetch(self) -> list:  # pragma: no cover - abstract
        raise NotImplementedError

    def describe(self) -> dict:
        return {"key": self.key, "kind": self.kind, "configured": self.configured, "interval_s": self.min_interval_s,
                **self.state.to_dict()}


def build_item(url: str | None, title: str | None, snippet: str | None, published: datetime | None,
               fallback_source: str, adapter: str) -> NewsItem | None:
    """Sanitise and attribute an item. Returns None for unusable entries."""
    url = clean_url(url)
    title = clean_text(title, 300)
    if not url or not title:
        return None
    snip = clean_text(snippet, 400)
    src = source_for_domain(domain_of(url)) or BY_KEY.get(fallback_source)
    now = utcnow()
    pub = ensure_utc(published) if published else None
    time_ok = True
    if pub is not None and pub > now:  # future timestamps are not trusted
        pub, time_ok = now, False
    item = NewsItem(url=url, title=title, source=src.key if src else fallback_source,
                    source_name=src.name if src else domain_of(url), tier=src.tier if src else 5,
                    published_at=pub, fetched_at=now, snippet=snip, adapter=adapter,
                    country=src.country if src else None, publish_time_verified=time_ok and pub is not None)
    item.suspicious = looks_injected(title, snip)
    return item
