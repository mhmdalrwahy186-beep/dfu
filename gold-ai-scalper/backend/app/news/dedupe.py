"""Duplicate detection, syndication handling and cross-source verification.

* Items are clustered when their normalised titles have word-shingle Jaccard
  similarity >= ``threshold`` and were published within ``window_hours``.
* Each item gets an ``origin_org``: the wire that originally produced it
  (Reuters, AP, AFP, Bloomberg, Dow Jones) when the text/byline reveals it,
  otherwise the publisher itself. Syndicated copies of one wire story count as
  ONE confirmation.
* A cluster is *verified* when it contains an official (tier-1) primary
  source, or >= 2 independent origins with tier <= 3.
"""
from __future__ import annotations

import hashlib
import re
from datetime import timedelta

from app.news.models import NewsItem

_WIRES = [
    ("reuters", re.compile(r"\breuters\b", re.I)),
    ("ap", re.compile(r"\(ap\)|\bassociated press\b", re.I)),
    ("afp", re.compile(r"\bafp\b|agence france-presse", re.I)),
    ("bloomberg", re.compile(r"\bbloomberg\b", re.I)),
    ("dowjones", re.compile(r"\bdow jones newswires\b", re.I)),
]
_SUFFIX = re.compile(r"\s+[-|–—]\s+[^-|–—]{2,40}$")
_NONWORD = re.compile(r"[^a-z0-9\s]")
STOP = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "as", "at", "by", "with", "is", "are", "after", "its"}


def normalise_title(title: str) -> str:
    t = _SUFFIX.sub("", title.strip()).lower()
    return " ".join(w for w in _NONWORD.sub(" ", t).split() if w not in STOP)


def shingles(text: str, k: int = 2) -> set[str]:
    words = text.split()
    if len(words) < k:
        return set(words)
    return {" ".join(words[i:i + k]) for i in range(len(words) - k + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def detect_origin(item: NewsItem) -> str:
    text = f"{item.title} {item.snippet}"
    for org, rx in _WIRES:
        if rx.search(text):
            return org
    return item.source


def cluster_items(items: list[NewsItem], threshold: float = 0.5, window_hours: float = 24) -> list[list[NewsItem]]:
    """Greedy clustering; assigns ``cluster_id``, ``confirmations``, ``verified``."""
    ordered = sorted(items, key=lambda i: (i.published_at or i.fetched_at))
    clusters: list[tuple[set[str], list[NewsItem]]] = []
    window = timedelta(hours=window_hours)
    for it in ordered:
        it.origin_org = it.origin_org or detect_origin(it)
        sh = shingles(normalise_title(it.title))
        t = it.published_at or it.fetched_at
        placed = False
        for sig, members in reversed(clusters[-200:]):
            t0 = members[0].published_at or members[0].fetched_at
            if abs(t - t0) <= window and jaccard(sh, sig) >= threshold:
                members.append(it)
                sig |= sh
                placed = True
                break
        if not placed:
            clusters.append((set(sh), [it]))
    out = []
    for _, members in clusters:
        cid = hashlib.sha1(normalise_title(members[0].title).encode()).hexdigest()[:16]
        origins = {m.origin_org for m in members if m.tier <= 3}
        official = any(m.tier == 1 for m in members)
        confirmations = len(origins) if origins else 1
        verified = official or confirmations >= 2
        for m in members:
            m.cluster_id = cid
            m.confirmations = confirmations
            m.verified = verified
        out.append(members)
    return out
