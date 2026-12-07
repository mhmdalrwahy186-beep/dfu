from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class NewsItem:
    url: str
    title: str
    source: str  # registry key
    source_name: str
    tier: int
    published_at: datetime | None
    fetched_at: datetime
    snippet: str = ""  # short excerpt only — never full article text
    origin_org: str | None = None  # wire/organisation that originally reported (reuters, ap, fed ...)
    lang: str = "en"
    category: str = "other"
    country: str | None = None
    relevance: float = 0.0
    sentiment: str = "neutral"
    sentiment_score: float = 0.0
    sentiment_confidence: float = 0.0
    sentiment_rules: list[str] = field(default_factory=list)
    impact: str = "low"
    volatility_risk: bool = False
    suspicious: bool = False  # possible prompt-injection / manipulation content
    summary: str = ""
    cluster_id: str | None = None
    verified: bool = False
    confirmations: int = 1
    breaking: bool = False
    publish_time_verified: bool = True
    finbert: dict | None = None
    adapter: str = ""

    @property
    def id(self) -> str:
        return hashlib.sha1(self.url.encode("utf-8")).hexdigest()[:20]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["id"] = self.id
        d["published_at"] = self.published_at.isoformat() if self.published_at else None
        d["fetched_at"] = self.fetched_at.isoformat()
        return d


@dataclass
class EconomicEvent:
    name: str
    country: str
    scheduled_at: datetime | None
    impact: str  # high / medium / low / holiday
    source: str
    source_url: str = ""
    event_key: str | None = None  # canonical catalogue key (cpi, nfp, fomc...)
    category: str = "other"
    previous: str | None = None
    forecast: str | None = None
    actual: str | None = None
    revised: str | None = None
    surprise: float | None = None  # actual - forecast (numeric, unit of the release)
    surprise_z: float | None = None
    gold_impact: str = "unknown"  # bullish / bearish / mixed / unknown (expected reaction)
    source_reliability: float = 0.5
    verification: str = "unverified"  # unverified / calendar / official / cross_verified
    published_at: datetime | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        t = self.scheduled_at.isoformat() if self.scheduled_at else "tbd"
        return hashlib.sha1(f"{self.country}|{self.name}|{t}".encode()).hexdigest()[:20]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["id"] = self.id
        d["scheduled_at"] = self.scheduled_at.isoformat() if self.scheduled_at else None
        d["published_at"] = self.published_at.isoformat() if self.published_at else None
        return d
