"""Fact-checking & source verification.

Rules:
* Official primary sources (central banks, regulators, official exchange accounts) confirm.
* Otherwise a claim needs >= 2 INDEPENDENT credible sources (distinct domains/authors,
  not duplicates or copies of the same original).
* Re-posts of one original claim do NOT count as independent verification.
* Impersonation -> FALSE; coordinated amplification -> MISLEADING; corrections / old -> OUTDATED.
* Credible sources disagreeing on direction -> UNVERIFIED (conflicting reports).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.intel import text as tx
from app.intel.sources import root_domain


@dataclass
class Claim:
    id: int
    kind: str  # news | x_post
    source_key: str  # domain or @author
    text: str
    credibility: float
    published_at: datetime | None
    status: str
    sentiment: float
    content_hash: str
    cluster_key: str
    duplicate_of: str | None = None


def claim_from_news(n) -> Claim:
    return Claim(n.id, "news", root_domain(n.url), f"{n.title} {n.summary}", n.credibility, n.published_at,
                 n.verification_status, n.sentiment, n.content_hash, n.cluster_key)


def claim_from_post(p) -> Claim:
    return Claim(p.id, "x_post", "@" + p.author_username.lower(), p.text, p.credibility, p.published_at,
                 p.verification_status, p.sentiment, p.content_hash, p.cluster_key, p.duplicate_of)


def verify(claim: Claim, corpus: list[Claim], now: datetime | None = None, max_age_hours: int = 48) -> dict:
    now = now or datetime.now(UTC)
    if claim.status in ("FALSE", "MISLEADING"):
        return {"status": claim.status, "method": "source_flags", "independent_sources": []}
    if claim.published_at and now - claim.published_at > timedelta(hours=max_age_hours):
        return {"status": "OUTDATED", "method": "timestamp", "independent_sources": []}
    if tx.is_correction(claim.text):
        return {"status": "OUTDATED", "method": "correction_detected", "independent_sources": []}
    if claim.status == "CONFIRMED":
        return {"status": "CONFIRMED", "method": "official_primary_source", "independent_sources": [claim.source_key]}
    related = [
        c for c in corpus
        if c.id != claim.id or c.kind != claim.kind
    ]
    related = [c for c in related if c.cluster_key == claim.cluster_key or tx.jaccard(c.text, claim.text) >= 0.45]
    independent: dict[str, Claim] = {}
    seen_hashes = {claim.content_hash}
    for c in related:
        if c.source_key == claim.source_key or c.status in ("FALSE", "MISLEADING"):
            continue
        if c.content_hash in seen_hashes or c.duplicate_of:
            continue  # copies of the same original are not independent
        if c.credibility < 0.6:
            continue
        seen_hashes.add(c.content_hash)
        independent.setdefault(c.source_key, c)
    sources = sorted(independent)
    credible = [c for c in independent.values()]
    if credible and claim.sentiment:
        opposing = [c for c in credible if c.sentiment * claim.sentiment < 0 and abs(c.sentiment) > 0.2]
        if opposing:
            return {"status": "UNVERIFIED", "method": "conflicting_reports", "independent_sources": sources}
    if len(sources) >= 2 or (len(sources) >= 1 and claim.credibility >= 0.9):
        return {"status": "CONFIRMED", "method": "independent_corroboration", "independent_sources": sources}
    return {"status": "UNVERIFIED", "method": "insufficient_independent_sources", "independent_sources": sources}
