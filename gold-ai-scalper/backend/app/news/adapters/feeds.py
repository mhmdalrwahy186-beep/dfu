"""RSS/Atom and API news adapters (one class per provider)."""
from __future__ import annotations

from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

import feedparser

from app.core.timeutils import UTC, parse_iso, utcnow
from app.news.adapters.base import BaseAdapter, build_item
from app.news.models import NewsItem
from app.news.sources import Source

GOLD_QUERY = '(gold OR bullion OR "federal reserve" OR fomc OR inflation OR "treasury yields")'


def _struct_time(st) -> datetime | None:
    if not st:
        return None
    try:
        return datetime(*st[:6], tzinfo=UTC)
    except (TypeError, ValueError):
        return None


class RSSAdapter(BaseAdapter):
    """Generic RSS/Atom adapter bound to one registry source and feed URL."""

    def __init__(self, source: Source, url: str, client=None):
        super().__init__(client)
        self.key = source.key
        self.url = url
        self.min_interval_s = source.poll_minutes * 60
        self._etag: str | None = None
        self._modified: str | None = None

    async def fetch(self) -> list[NewsItem]:
        headers = {}
        if self._etag:
            headers["If-None-Match"] = self._etag
        if self._modified:
            headers["If-Modified-Since"] = self._modified
        r = await self.client.get(self.url, headers=headers)
        if r.status_code == 304:
            return []
        r.raise_for_status()
        self._etag = r.headers.get("ETag")
        self._modified = r.headers.get("Last-Modified")
        feed = feedparser.parse(r.content)
        out = []
        for e in feed.entries[:50]:
            pub = _struct_time(e.get("published_parsed") or e.get("updated_parsed"))
            item = build_item(e.get("link"), e.get("title"), e.get("summary") or e.get("description"), pub,
                              self.key, f"rss:{self.key}")
            if item:
                out.append(item)
        return out


class GDELTAdapter(BaseAdapter):
    """GDELT DOC 2.0 API, ArtList mode. Metadata only (title, URL, time, domain)."""

    key = "gdelt"
    min_interval_s = 900
    URL = "https://api.gdeltproject.org/api/v2/doc/doc"

    async def fetch(self) -> list[NewsItem]:
        params = {"query": f"{GOLD_QUERY} sourcelang:english", "mode": "ArtList", "format": "json",
                  "maxrecords": "75", "timespan": "2h", "sort": "DateDesc"}
        r = await self.polite_get(self.URL, params, min_gap=6.0)
        if r.status_code == 429:
            raise RuntimeError("GDELT rate limit (max ~1 request / 5 s)")
        r.raise_for_status()
        try:
            data = r.json()
        except ValueError:
            return []  # GDELT returns plain text for bad queries
        out = []
        for a in data.get("articles", []):
            seen = a.get("seendate")  # YYYYMMDDTHHMMSSZ
            pub = datetime.strptime(seen, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC) if seen else None
            item = build_item(a.get("url"), a.get("title"), "", pub, "gdelt", "gdelt")
            if item:
                out.append(item)
        return out


class AlphaVantageNewsAdapter(BaseAdapter):
    key = "alphavantage_news"
    min_interval_s = 7200
    URL = "https://www.alphavantage.co/query"

    def __init__(self, api_key: str | None, client=None):
        super().__init__(client)
        self.api_key = api_key or ""

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def fetch(self) -> list[NewsItem]:
        r = await self.client.get(self.URL, params={"function": "NEWS_SENTIMENT", "topics": "economy_monetary,economy_macro",
                                                    "sort": "LATEST", "limit": "50", "apikey": self.api_key})
        r.raise_for_status()
        data = r.json()
        if "feed" not in data:
            raise RuntimeError((data.get("Information") or data.get("Note") or "no feed")[:200])
        out = []
        for a in data["feed"]:
            tp = a.get("time_published")  # YYYYMMDDTHHMMSS
            pub = datetime.strptime(tp, "%Y%m%dT%H%M%S").replace(tzinfo=UTC) if tp else None
            item = build_item(a.get("url"), a.get("title"), a.get("summary"), pub, self.key, self.key)
            if item:
                out.append(item)
        return out


class FinnhubNewsAdapter(BaseAdapter):
    key = "finnhub_news"
    min_interval_s = 900
    URL = "https://finnhub.io/api/v1/news"

    def __init__(self, api_key: str | None, client=None):
        super().__init__(client)
        self.api_key = api_key or ""

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def fetch(self) -> list[NewsItem]:
        out = []
        for cat in ("general", "forex"):
            r = await self.polite_get(self.URL, {"category": cat, "token": self.api_key}, min_gap=1.5)
            r.raise_for_status()
            for a in r.json()[:60]:
                pub = datetime.fromtimestamp(a["datetime"], UTC) if a.get("datetime") else None
                item = build_item(a.get("url"), a.get("headline"), a.get("summary"), pub, self.key, self.key)
                if item:
                    out.append(item)
        return out


class NewsAPIAdapter(BaseAdapter):
    """Free Developer plan is development-only with a 24h delay: never used for live decisions."""

    key = "newsapi"
    min_interval_s = 3600
    URL = "https://newsapi.org/v2/everything"

    def __init__(self, api_key: str | None, client=None):
        super().__init__(client)
        self.api_key = api_key or ""

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def fetch(self) -> list[NewsItem]:
        r = await self.client.get(self.URL, params={"q": "gold AND (fed OR inflation OR dollar)", "language": "en",
                                                    "sortBy": "publishedAt", "pageSize": 50},
                                  headers={"X-Api-Key": self.api_key})
        r.raise_for_status()
        out = []
        for a in r.json().get("articles", []):
            item = build_item(a.get("url"), a.get("title"), a.get("description"), parse_iso(a.get("publishedAt")),
                              self.key, self.key)
            if item:
                out.append(item)
        return out


class MarketauxAdapter(BaseAdapter):
    key = "marketaux"
    min_interval_s = 3600
    URL = "https://api.marketaux.com/v1/news/all"

    def __init__(self, api_key: str | None, client=None):
        super().__init__(client)
        self.api_key = api_key or ""

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def fetch(self) -> list[NewsItem]:
        since = (utcnow() - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M")
        r = await self.client.get(self.URL, params={"search": "gold | fed | inflation", "language": "en",
                                                    "published_after": since, "api_token": self.api_key})
        r.raise_for_status()
        out = []
        for a in r.json().get("data", []):
            item = build_item(a.get("url"), a.get("title"), a.get("description") or a.get("snippet"),
                              parse_iso(a.get("published_at")), self.key, self.key)
            if item:
                out.append(item)
        return out


def parse_rfc822(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return parsedate_to_datetime(s).astimezone(UTC)
    except (TypeError, ValueError):
        return None
