"""Financial News Intelligence Engine: permitted RSS feeds / licensed APIs only.

Headlines are never fabricated: if no feed is configured or every feed fails,
the engine reports a disconnected state and stores nothing.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from time import mktime

import feedparser
import httpx
from sqlalchemy import select

from app.db import session_scope
from app.intel import text as tx
from app.intel.sources import domain_credibility, is_official, root_domain
from app.models import ApiUsage, NewsItem
from app.security.sanitize import clean_text, detect_injection, safe_url

log = logging.getLogger(__name__)


class NewsEngine:
    def __init__(self, feeds: list[str], client: httpx.AsyncClient | None = None):
        self.feeds = feeds
        self._client = client
        self.last_fetch_at: datetime | None = None
        self.last_success_at: datetime | None = None
        self.feed_status: dict[str, dict] = {}

    @property
    def configured(self) -> bool:
        return bool(self.feeds)

    async def _fetch(self, url: str) -> bytes:
        client = self._client or httpx.AsyncClient(timeout=15, follow_redirects=True,
                                                    headers={"User-Agent": "aegis-trading/1.0 (rss reader)"})
        try:
            r = await client.get(url)
            r.raise_for_status()
            return r.content
        finally:
            if self._client is None:
                await client.aclose()

    @staticmethod
    def parse_feed(raw: bytes, feed_url: str) -> list[dict]:
        parsed = feedparser.parse(raw)
        source = clean_text(parsed.feed.get("title", "")) or root_domain(feed_url)
        out = []
        for e in parsed.entries[:100]:
            link = safe_url(e.get("link"))
            if not link:
                continue
            title = clean_text(e.get("title", ""), 500)
            summary = clean_text(e.get("summary", ""), 2000)
            pub = None
            for key in ("published_parsed", "updated_parsed"):
                if e.get(key):
                    pub = datetime.fromtimestamp(mktime(e[key]), UTC)
                    break
            out.append({"source": source[:96], "url": link, "title": title, "summary": summary,
                        "author": clean_text(e.get("author", ""), 128) or None, "published_at": pub})
        return out

    @staticmethod
    def enrich(item: dict) -> dict:
        full = f"{item['title']} {item['summary']}"
        cred = domain_credibility(item["url"])
        item.update(
            language=tx.detect_language(full), sentiment=tx.sentiment(full), credibility=cred,
            assets=tx.related_assets(full), cluster_key=tx.cluster_key(item["title"]),
            content_hash=tx.content_hash(item["title"] + root_domain(item["url"])),
            injection_flag=bool(detect_injection(full)), breaking=tx.is_breaking(full),
            impact=tx.impact_level(full, cred),
            verification_status="CONFIRMED" if is_official(item["url"]) else "UNVERIFIED",
        )
        item["relevance"] = min(1.0, 0.3 * len(item["assets"]) + (0.3 if item["impact"] != "low" else 0))
        if item["published_at"] and (datetime.now(UTC) - item["published_at"]).days > 3:
            item["verification_status"] = "OUTDATED"
        return item

    def store(self, items: list[dict]) -> int:
        added = 0
        with session_scope() as s:
            for it in items:
                if s.scalar(select(NewsItem.id).where(NewsItem.content_hash == it["content_hash"])):
                    continue  # duplicate
                s.add(NewsItem(**it))
                added += 1
        return added

    async def refresh(self) -> dict:
        if not self.feeds:
            return {"configured": False, "added": 0}
        self.last_fetch_at = datetime.now(UTC)
        results = await asyncio.gather(*[self._fetch(f) for f in self.feeds], return_exceptions=True)
        items, ok = [], 0
        for url, res in zip(self.feeds, results, strict=True):
            success = not isinstance(res, BaseException)
            self.feed_status[url] = {"ok": success, "at": self.last_fetch_at.isoformat(),
                                     "error": None if success else f"{type(res).__name__}: {res}"[:300]}
            with session_scope() as s:
                s.add(ApiUsage(provider=root_domain(url) or "rss", category="news", endpoint="rss", success=success))
            if success:
                ok += 1
                items.extend(self.enrich(i) for i in self.parse_feed(res, url))
        if ok:
            self.last_success_at = self.last_fetch_at
        return {"configured": True, "feeds_ok": ok, "feeds_total": len(self.feeds), "added": self.store(items)}

    def status(self) -> dict:
        return {"configured": self.configured, "feeds": self.feed_status,
                "last_success_at": self.last_success_at.isoformat() if self.last_success_at else None}
