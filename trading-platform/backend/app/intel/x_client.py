"""X/Twitter Intelligence Engine using the official X API v2 (bearer token).

* Works within the permissions of the configured access tier; without a token the
  engine stays in an honest DISCONNECTED state.
* All post content is untrusted data: it is sanitized, scanned for prompt-injection,
  and never interpreted as instructions.
* A trade is never executed on the basis of an unverified post.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from app.db import session_scope
from app.intel import text as tx
from app.intel.sources import X_CATEGORY_CREDIBILITY
from app.models import ApiUsage, XPost, XWatchAccount
from app.security.sanitize import clean_text, detect_injection

log = logging.getLogger(__name__)

DEFAULT_KEYWORDS = ["$BTC", "$ETH", "bitcoin", "ethereum", "FOMC", "بيتكوين"]


def levenshtein(a: str, b: str) -> int:
    a, b = a.lower(), b.lower()
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def impersonation_of(username: str, watch: list[str]) -> str | None:
    u = username.lower()
    for w in watch:
        wl = w.lower()
        if u == wl:
            return None
        if levenshtein(u, wl) <= 2 or (wl in u and len(u) - len(wl) <= 6):
            return w
    return None


def detect_coordination(posts: list[dict], window_minutes: int = 60, min_authors: int = 4,
                        similarity: float = 0.8) -> set[str]:
    """Return post_ids that appear to be part of a coordinated campaign."""
    flagged: set[str] = set()
    posts = sorted(posts, key=lambda p: p["published_at"])
    for i, p in enumerate(posts):
        group = [p]
        for q in posts[i + 1:]:
            if (q["published_at"] - p["published_at"]) > timedelta(minutes=window_minutes):
                break
            if tx.jaccard(p["text"], q["text"]) >= similarity:
                group.append(q)
        authors = {g["author_username"] for g in group}
        if len(authors) >= min_authors:
            flagged.update(g["post_id"] for g in group)
    return flagged


class XEngine:
    def __init__(self, bearer_token: str | None, api_base: str, client: httpx.AsyncClient | None = None,
                 keywords: list[str] | None = None):
        self.token = bearer_token
        self.api_base = api_base.rstrip("/")
        self._client = client
        self.keywords = keywords or DEFAULT_KEYWORDS
        self.last_success_at: datetime | None = None
        self.last_error: str | None = None
        self.since_id: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.token)

    def _watchlist(self) -> list[XWatchAccount]:
        with session_scope() as s:
            return list(s.scalars(select(XWatchAccount).where(XWatchAccount.active.is_(True))))

    def build_queries(self, usernames: list[str]) -> list[str]:
        queries, chunk = [], []
        for u in usernames:
            candidate = " OR ".join(f"from:{x}" for x in [*chunk, u])
            if len(candidate) > 440:
                queries.append(f"({' OR '.join(f'from:{x}' for x in chunk)}) -is:retweet")
                chunk = [u]
            else:
                chunk.append(u)
        if chunk:
            queries.append(f"({' OR '.join(f'from:{x}' for x in chunk)}) -is:retweet")
        kw = " OR ".join(f'"{k}"' if " " in k else k for k in self.keywords)
        queries.append(f"({kw}) -is:retweet (lang:en OR lang:ar)")
        return queries

    async def search(self, query: str) -> dict:
        params = {"query": query, "max_results": 100,
                  "tweet.fields": "created_at,lang,public_metrics,author_id,entities,referenced_tweets",
                  "expansions": "author_id", "user.fields": "username,verified,created_at,public_metrics"}
        client = self._client or httpx.AsyncClient(timeout=20)
        try:
            r = await client.get(f"{self.api_base}/tweets/search/recent", params=params,
                                 headers={"Authorization": f"Bearer {self.token}"})
            with session_scope() as s:
                s.add(ApiUsage(provider="x", category="x", endpoint="tweets/search/recent",
                               success=r.status_code == 200))
            if r.status_code == 429:
                raise RuntimeError(f"X API rate limited; reset at {r.headers.get('x-rate-limit-reset')}")
            if r.status_code in (401, 403):
                raise RuntimeError(f"X API access denied (HTTP {r.status_code}) - check token and access tier")
            r.raise_for_status()
            return r.json()
        finally:
            if self._client is None:
                await client.aclose()

    def normalize(self, payload: dict, watch: dict[str, XWatchAccount]) -> list[dict]:
        users = {u["id"]: u for u in payload.get("includes", {}).get("users", [])}
        out = []
        now = datetime.now(UTC)
        for t in payload.get("data", []):
            user = users.get(t.get("author_id"), {})
            username = user.get("username", "unknown")
            text = clean_text(t.get("text", ""), 1000)
            cashtags = [c.get("tag", "") for c in t.get("entities", {}).get("cashtags", [])]
            acct = watch.get(username.lower())
            cred = acct.base_credibility if acct else X_CATEGORY_CREDIBILITY["influencer"]
            imp = impersonation_of(username, list(watch))
            published = datetime.fromisoformat(t["created_at"].replace("Z", "+00:00"))
            status = "UNVERIFIED"
            if imp:
                status, cred = "FALSE", 0.0
            elif tx.is_correction(text):
                status = "OUTDATED"
            elif acct and acct.category in ("government", "central_bank", "exchange") and acct.base_credibility >= 0.9:
                status = "CONFIRMED"  # official primary source account
            if (now - published) > timedelta(days=2):
                status = "OUTDATED"
            out.append({
                "post_id": t["id"], "author_id": t.get("author_id", ""), "author_username": username,
                "url": f"https://x.com/{username}/status/{t['id']}", "text": text,
                "language": t.get("lang") or tx.detect_language(text), "published_at": published,
                "retrieved_at": now, "assets": tx.related_assets(text, cashtags),
                "metrics": t.get("public_metrics", {}), "sentiment": tx.sentiment(text), "credibility": cred,
                "verification_status": status, "cluster_key": tx.cluster_key(text),
                "content_hash": tx.content_hash(text), "injection_flag": bool(detect_injection(text)),
                "impact": tx.impact_level(text, cred), "impersonates": imp,
            })
        return out

    def store(self, posts: list[dict]) -> int:
        coordinated = detect_coordination(posts)
        added = 0
        with session_scope() as s:
            for p in posts:
                p = dict(p)
                p.pop("impersonates", None)
                if s.scalar(select(XPost.id).where(XPost.post_id == p["post_id"])):
                    continue
                dup = s.scalar(select(XPost.post_id).where(XPost.content_hash == p["content_hash"]))
                p["duplicate_of"] = dup
                p["relevance"] = min(1.0, 0.35 * len(p["assets"]) + (0.3 if p["impact"] != "low" else 0))
                if p["post_id"] in coordinated:
                    p["verification_status"] = "MISLEADING"
                    p["credibility"] = min(p["credibility"], 0.1)
                    p["metrics"] = {**p["metrics"], "coordinated": True}
                s.add(XPost(**p))
                added += 1
        return added

    async def refresh(self) -> dict:
        if not self.configured:
            return {"configured": False, "added": 0}
        accounts = self._watchlist()
        watch = {a.username.lower(): a for a in accounts}
        added, errors = 0, []
        for q in self.build_queries([a.username for a in accounts]):
            try:
                added += self.store(self.normalize(await self.search(q), watch))
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc)[:300])
        if errors and not added:
            self.last_error = errors[0]
        else:
            self.last_success_at, self.last_error = datetime.now(UTC), None
        return {"configured": True, "added": added, "errors": errors}

    def status(self) -> dict:
        return {"configured": self.configured,
                "last_success_at": self.last_success_at.isoformat() if self.last_success_at else None,
                "last_error": self.last_error}
