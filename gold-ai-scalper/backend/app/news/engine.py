"""News intelligence engine: collect -> sanitise -> score -> cluster -> store -> aggregate."""
from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta

import pandas as pd

from app.core.db import Database, dumps, loads
from app.core.timeutils import ensure_utc, iso, parse_iso, utcnow
from app.core.trading_settings import NewsSettings
from app.domain import Direction
from app.news.adapters.base import BaseAdapter
from app.news.dedupe import cluster_items
from app.news.events import blackout_status, enrich_event, upcoming
from app.news.models import EconomicEvent, NewsItem
from app.news.sanitize import extractive_summary
from app.news.sentiment import category, classify_gold, impact_level, relevance
from app.news.sources import BY_KEY
from app.signals.scoring import NewsView

log = logging.getLogger("gold.news")
MIN_RELEVANCE = 0.15


def analyse_item(item: NewsItem, finbert=None) -> NewsItem:
    text = f"{item.title}. {item.snippet}"
    item.relevance = relevance(text)
    gs = classify_gold(text)
    item.sentiment, item.sentiment_score, item.sentiment_confidence = gs.label, gs.score, gs.confidence
    item.sentiment_rules = gs.rules
    item.volatility_risk = gs.volatility
    src = BY_KEY.get(item.source)
    item.category = category(text, src.default_category if src else "other")
    item.impact = impact_level(text, item.tier, gs)
    item.summary = "" if item.suspicious else extractive_summary(item.title, item.snippet)
    if finbert is not None and not item.suspicious:
        try:
            item.finbert = finbert(item.title)
        except Exception:
            item.finbert = None
    return item


class NewsEngine:
    def __init__(self, db: Database, news_adapters: list[BaseAdapter], calendar_adapters: list[BaseAdapter],
                 actuals_adapter: BaseAdapter | None = None, finbert=None):
        self.db = db
        self.news_adapters = news_adapters
        self.calendar_adapters = calendar_adapters
        self.actuals = actuals_adapter
        self.finbert = finbert
        self.last_calendar_ok: datetime | None = None
        self.last_news_ok: datetime | None = None
        self._events_cache: list[EconomicEvent] | None = None
        self.listeners = []

    # ------------------------------------------------------------ polling
    async def poll(self, now: datetime | None = None) -> dict:
        now = ensure_utc(now or utcnow())
        new_items: list[NewsItem] = []
        for a in self.news_adapters:
            if not a.configured or not a.due(now):
                continue
            items = await a.run()
            if a.state.last_error is None:
                self.last_news_ok = now
            new_items += items
        stored = self.ingest(new_items) if new_items else []
        n_events = 0
        for a in self.calendar_adapters:
            if not a.configured or not a.due(now):
                continue
            evs = await a.run()
            if a.state.last_error is None and evs:
                self.last_calendar_ok = now
            n_events += self.upsert_events(evs)
        if self.actuals and self.actuals.configured and self.actuals.due(now):
            await self.actuals.run()
            self.cross_verify()
        return {"new_items": len(stored), "events": n_events}

    def ingest(self, items: list[NewsItem]) -> list[NewsItem]:
        fresh = []
        for it in items:
            if self.db.one("SELECT 1 FROM news_articles WHERE id=?", (it.id,)):
                continue
            analyse_item(it, self.finbert)
            if it.relevance < MIN_RELEVANCE and it.tier != 1:
                continue
            fresh.append(it)
        if not fresh:
            return []
        recent = self.recent_items(hours=24, include_suspicious=True)
        clusters = cluster_items(recent + fresh)
        now = utcnow()
        for members in clusters:
            fresh_in = [m for m in members if m in fresh]
            if not fresh_in:
                # existing cluster may have gained confirmations from new items -> update stored rows
                continue
            burst = [m for m in members if m.published_at and now - m.published_at <= timedelta(minutes=15)]
            for m in members:
                m.breaking = bool(m.published_at and now - m.published_at <= timedelta(minutes=20)
                                  and m.impact == "high" and (m.verified or len(burst) >= 3))
                self._store(m)
        for it in fresh:
            for cb in self.listeners:
                try:
                    cb(it)
                except Exception:
                    log.exception("news listener failed")
        return fresh

    def _store(self, it: NewsItem) -> None:
        self.db.execute(
            "INSERT INTO news_articles(id,url,source,source_tier,published_at,fetched_at,title,sentiment,impact,category,"
            "cluster_id,verified,data) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "cluster_id=excluded.cluster_id, verified=excluded.verified, data=excluded.data",
            (it.id, it.url, it.source, it.tier, iso(it.published_at), iso(it.fetched_at), it.title, it.sentiment,
             it.impact, it.category, it.cluster_id, int(it.verified), dumps(it.to_dict())))

    def recent_items(self, hours: float = 24, include_suspicious: bool = False) -> list[NewsItem]:
        since = iso(utcnow() - timedelta(hours=hours))
        rows = self.db.query("SELECT data FROM news_articles WHERE COALESCE(published_at, fetched_at) >= ? "
                             "ORDER BY COALESCE(published_at, fetched_at) DESC LIMIT 1000", (since,))
        out = []
        for r in rows:
            d = loads(r["data"], {})
            d.pop("id", None)
            d["published_at"] = parse_iso(d.get("published_at"))
            d["fetched_at"] = parse_iso(d.get("fetched_at")) or utcnow()
            try:
                it = NewsItem(**d)
            except TypeError:
                continue
            if it.suspicious and not include_suspicious:
                continue
            out.append(it)
        return out

    def list_items(self, limit: int = 50, offset: int = 0, filters: dict | None = None) -> tuple[list[dict], int]:
        f = filters or {}
        where, params = [], []
        if f.get("impact"):
            where.append("impact=?"); params.append(f["impact"])
        if f.get("category"):
            where.append("category=?"); params.append(f["category"])
        if f.get("sentiment"):
            where.append("sentiment=?"); params.append(f["sentiment"])
        if f.get("official"):
            where.append("source_tier=1")
        if f.get("verified"):
            where.append("verified=1")
        w = (" WHERE " + " AND ".join(where)) if where else ""
        total = self.db.one(f"SELECT COUNT(*) n FROM news_articles{w}", params)["n"]
        rows = self.db.query(f"SELECT data FROM news_articles{w} ORDER BY COALESCE(published_at, fetched_at) DESC "
                             "LIMIT ? OFFSET ?", (*params, min(limit, 200), offset))
        items = []
        for r in rows:
            d = loads(r["data"], {})
            if d.get("suspicious"):
                d["summary"] = ""
                d["snippet"] = ""
            items.append(d)
        return items, total

    # ------------------------------------------------------------- events
    def upsert_events(self, events: list[EconomicEvent]) -> int:
        n = 0
        for ev in events:
            existing = self.db.one("SELECT data FROM economic_events WHERE id=?", (ev.id,))
            if existing:
                old = loads(existing["data"], {})
                # never overwrite a known value with a missing one
                for k in ("previous", "forecast", "actual", "revised"):
                    if getattr(ev, k) is None and old.get(k) is not None:
                        setattr(ev, k, old[k])
                if old.get("verification") == "cross_verified":
                    ev.verification = "cross_verified"
                enrich_event(ev)
            self.db.execute(
                "INSERT INTO economic_events(id,name,country,scheduled_at,impact,category,source,data,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET impact=excluded.impact, data=excluded.data, "
                "updated_at=excluded.updated_at",
                (ev.id, ev.name, ev.country, iso(ev.scheduled_at), ev.impact, ev.category, ev.source,
                 dumps(ev.to_dict()), iso(utcnow())))
            n += 1
        self._events_cache = None
        return n

    def events(self, start: datetime | None = None, end: datetime | None = None) -> list[EconomicEvent]:
        if start is None and end is None and self._events_cache is not None:
            return self._events_cache
        s = iso(start or utcnow() - timedelta(days=3))
        e = iso(end or utcnow() + timedelta(days=14))
        rows = self.db.query("SELECT data FROM economic_events WHERE scheduled_at>=? AND scheduled_at<? "
                             "ORDER BY scheduled_at", (s, e))
        out = []
        for r in rows:
            d = loads(r["data"], {})
            d.pop("id", None)
            d["scheduled_at"] = parse_iso(d.get("scheduled_at"))
            d["published_at"] = parse_iso(d.get("published_at"))
            try:
                out.append(EconomicEvent(**d))
            except TypeError:
                continue
        if start is None and end is None:
            self._events_cache = out
        return out

    def cross_verify(self) -> None:
        if not self.actuals or not getattr(self.actuals, "latest", None):
            return
        from app.news.events import parse_value

        for ev in self.events(utcnow() - timedelta(days=40), utcnow()):
            rec = self.actuals.latest.get(ev.event_key or "")
            if not rec or ev.actual is None:
                continue
            a = parse_value(ev.actual)
            if a is None:
                continue
            tol = max(abs(rec["value"]) * 0.02, 0.11 if abs(rec["value"]) < 50 else 5000)
            if abs(a - rec["value"]) <= tol:
                ev.verification = "cross_verified"
                ev.notes.append(f"actual matches official {rec['series']} ({rec['date']})")
                self.upsert_events([ev])

    # ---------------------------------------------------------- decisions
    def calendar_ok(self, now: datetime, ns: NewsSettings) -> bool:
        if not any(a.configured for a in self.calendar_adapters):
            return False
        if self.last_calendar_ok is None:
            row = self.db.one("SELECT MAX(updated_at) t FROM economic_events")
            last = parse_iso(row["t"]) if row and row["t"] else None
            if last is None:
                return False
            self.last_calendar_ok = last
        return (ensure_utc(now) - self.last_calendar_ok) <= timedelta(hours=ns.calendar_max_age_hours)

    def blackout(self, now: datetime, ns: NewsSettings, m1_atr: pd.Series | None = None) -> tuple[bool, str]:
        active, reason, _ = blackout_status(self.events(), now, ns, m1_atr)
        if active:
            return True, reason
        # breaking, verified, high-impact news pauses new signals
        cutoff = ensure_utc(now) - timedelta(minutes=ns.breaking_news_pause_minutes)
        for it in self.recent_items(hours=1):
            if it.breaking and it.verified and it.published_at and it.published_at >= cutoff:
                return True, f"breaking news: {it.title[:80]}"
        return False, ""

    def view(self, direction: Direction, now: datetime | None = None) -> NewsView:
        now = ensure_utc(now or utcnow())
        available = self.last_news_ok is not None and now - self.last_news_ok <= timedelta(hours=3)
        items = [i for i in self.recent_items(hours=6) if i.relevance >= MIN_RELEVANCE]
        num = den = 0.0
        vol_items = 0
        for it in items:
            t = it.published_at or it.fetched_at
            age_min = max(0.0, (now - t).total_seconds() / 60)
            src = BY_KEY.get(it.source)
            w = (src.reliability if src else 0.4) * math.exp(-age_min / 120) * (1.5 if it.verified else 1.0) * it.relevance
            if it.sentiment in ("high_volatility_risk", "uncertain"):
                vol_items += 1
            num += w * it.sentiment_score
            den += w
        score = num / den if den > 0 else 0.0
        up = upcoming(self.events(), now, hours=4, min_impact="high")
        sgn = 1 if direction is Direction.BUY else -1
        if score * sgn > 0:
            frac = 0.6 + 0.4 * min(1.0, abs(score))
        else:
            frac = 0.6 - 0.6 * min(1.0, abs(score))
        risk = "low"
        parts = []
        if vol_items >= 2:
            frac = min(frac, 0.4)
            risk = "medium"
            parts.append(f"{vol_items} volatility/uncertain headlines")
        if up:
            frac = min(frac, 0.5)
            risk = "high" if any(ev.event_key in ("fomc_decision", "nfp", "cpi", "cpi_core") for ev in up) else "medium"
            parts.append("upcoming: " + ", ".join(f"{e.name} {e.scheduled_at.strftime('%H:%M')}Z" for e in up[:3]))
        lbl = "bullish" if score > 0.15 else "bearish" if score < -0.15 else "neutral"
        parts.insert(0, f"news tone for gold {lbl} ({score:+.2f}, {len(items)} items/6h)")
        return NewsView(round(frac, 3), risk, "; ".join(parts), available)

    def status(self) -> dict:
        return {"adapters": [a.describe() for a in self.news_adapters + self.calendar_adapters +
                             ([self.actuals] if self.actuals else [])],
                "last_news_ok": iso(self.last_news_ok), "last_calendar_ok": iso(self.last_calendar_ok)}
