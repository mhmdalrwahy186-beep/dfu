"""Untrusted-content handling for external news.

Everything fetched from feeds/APIs is DATA. It is never executed, never used
as instructions and never sent to a language model with instructions. This
module:
* strips markup, scripts, control and zero-width characters;
* truncates to a short excerpt (no full-article reproduction);
* flags text that looks like prompt injection or manipulation, so it is
  excluded from summaries, notifications and sentiment aggregation;
* normalises URLs (http/https only, tracking parameters removed).
"""
from __future__ import annotations

import html
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_TAG = re.compile(r"<[^>]{0,2000}>", re.S)
_SCRIPT = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
_WS = re.compile(r"\s+")
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿‪‫‬‭‮"), None)
_INJECTION = re.compile(
    r"(ignore\s+(all\s+|any\s+)?(previous|prior|above)\s+(instructions|prompts?)|disregard\s+(the\s+)?(previous|above)|"
    r"system\s*prompt|you\s+are\s+now\s+|act\s+as\s+(an?\s+)?(ai|assistant|admin)|\bassistant\s*:|\bsystem\s*:|"
    r"begin\s+(prompt|instructions)|jailbreak|developer\s+mode|send\s+(me\s+)?(your\s+)?(api|private)\s+key|"
    r"\{\{.*?\}\}|<\s*/?\s*(script|iframe|object)\b)", re.I)
_TRACKING = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid", "mc_cid", "mc_eid"}


def clean_text(text: str | None, max_len: int = 400) -> str:
    if not text:
        return ""
    t = _SCRIPT.sub(" ", str(text))
    t = _TAG.sub(" ", t)
    t = html.unescape(t)
    t = t.translate(_ZERO_WIDTH)
    t = "".join(ch for ch in t if unicodedata.category(ch)[0] != "C" or ch in "\n\t")
    t = _WS.sub(" ", t).strip()
    if len(t) > max_len:
        cut = t[:max_len].rsplit(" ", 1)[0]
        t = cut + "…"
    return t


def looks_injected(*texts: str) -> bool:
    return any(_INJECTION.search(t or "") for t in texts)


def clean_url(url: str | None) -> str | None:
    if not url:
        return None
    url = url.strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() not in _TRACKING]
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, urlencode(q), ""))


def domain_of(url: str) -> str:
    try:
        d = urlsplit(url).netloc.lower()
    except ValueError:
        return ""
    return d[4:] if d.startswith("www.") else d


def extractive_summary(title: str, snippet: str, max_len: int = 240) -> str:
    """Automated extractive summary: the first one or two sentences of the
    publisher's own excerpt (no generative rewriting, no added claims)."""
    text = snippet or title
    sentences = re.split(r"(?<=[.!?])\s+", text)
    out = ""
    for s in sentences:
        if len(out) + len(s) > max_len:
            break
        out = (out + " " + s).strip()
    return out or text[:max_len]
