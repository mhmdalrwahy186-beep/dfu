"""Deterministic text analytics for English and Arabic financial content.

Lexicon-based sentiment is transparent and reproducible; an LLM may optionally
refine interpretation, but these scores are always computed and stored.
"""
from __future__ import annotations

import hashlib
import re

from app.security.sanitize import clean_text

ASSET_ALIASES: dict[str, list[str]] = {
    "BTC": ["btc", "bitcoin", "xbt", "بيتكوين", "البيتكوين"],
    "ETH": ["eth", "ethereum", "ether", "إيثريوم", "الإيثريوم", "ايثريوم"],
    "SOL": ["sol", "solana", "سولانا"],
    "BNB": ["bnb", "binance coin"],
    "XRP": ["xrp", "ripple", "ريبل"],
    "XAU": ["xau", "xauusd", "gold", "bullion", "الذهب", "ذهب", "المعدن الأصفر"],
    "XAG": ["xag", "xagusd", "silver", "الفضة"],
    "USD": ["fed", "fomc", "federal reserve", "powell", "cpi", "nonfarm", "payrolls", "الفيدرالي", "التضخم"],
    "CRYPTO": ["crypto", "cryptocurrency", "stablecoin", "sec", "etf", "العملات الرقمية", "الكريبتو", "العملات المشفرة"],
}

POSITIVE = {
    "surge", "soar", "rally", "gain", "gains", "bullish", "approve", "approved", "approval", "record", "beat",
    "beats", "upgrade", "inflow", "inflows", "adopt", "adoption", "partnership", "launch", "growth", "rise",
    "rises", "jump", "jumps", "optimism", "recover", "recovery", "cut", "cuts", "easing", "strong",
    "ارتفاع", "صعود", "مكاسب", "إيجابي", "موافقة", "قياسي", "نمو", "تعافي", "تفاؤل", "شراكة", "اعتماد", "يرتفع",
}
NEGATIVE = {
    "crash", "plunge", "drop", "drops", "fall", "falls", "bearish", "reject", "rejected", "ban", "banned",
    "hack", "hacked", "exploit", "lawsuit", "sue", "sues", "fraud", "outflow", "outflows", "selloff", "sell-off",
    "liquidation", "liquidations", "downgrade", "miss", "misses", "hike", "hikes", "tightening", "weak",
    "investigation", "halt", "halted", "outage", "insolvent", "bankrupt", "bankruptcy", "delist", "fear",
    "انهيار", "هبوط", "انخفاض", "سلبي", "حظر", "اختراق", "دعوى", "احتيال", "تصفية", "ضعف", "توقف", "إفلاس", "تحقيق", "ينخفض",
}
NEGATORS = {"not", "no", "never", "without", "لا", "لم", "لن", "ليس", "دون"}
BREAKING = ("breaking", "just in", "urgent", "flash", "عاجل", "خبر عاجل")
HIGH_IMPACT = ("rate decision", "interest rate", "etf", "hack", "exploit", "ban", "sec ", "lawsuit", "bankrupt",
               "insolvent", "halt", "outage", "delist", "cpi", "payrolls", "fomc", "war", "sanction",
               "سعر الفائدة", "اختراق", "حظر", "إفلاس", "عقوبات", "حرب")
CORRECTION = ("correction", "corrected", "retract", "retracted", "clarification", "update:", "denied", "denies",
              "fake", "false report", "تصحيح", "توضيح", "نفي", "ينفي", "شائعة")
SECURITY_INCIDENT = ("hack", "exploit", "breach", "drained", "stolen", "outage", "halted withdrawals",
                     "paused withdrawals", "اختراق", "سرقة", "تعليق السحب")


def detect_language(text: str) -> str:
    if not text:
        return "en"
    arabic = sum(1 for ch in text if "؀" <= ch <= "ۿ")
    return "ar" if arabic / max(1, len(text)) > 0.2 else "en"


def tokenize(text: str) -> list[str]:
    return re.findall(r"[\w\-']+", text.lower())


def sentiment(text: str) -> float:
    """Return sentiment in [-1, 1]."""
    toks = tokenize(text)
    score, hits = 0.0, 0
    for i, t in enumerate(toks):
        val = 1 if t in POSITIVE else -1 if t in NEGATIVE else 0
        # Arabic definite article prefix "ال"
        if not val and t.startswith("ال"):
            val = 1 if t[2:] in POSITIVE else -1 if t[2:] in NEGATIVE else 0
        if val:
            if any(n in toks[max(0, i - 3):i] for n in NEGATORS):
                val = -val
            score += val
            hits += 1
    return 0.0 if not hits else max(-1.0, min(1.0, score / (hits + 1)))


def related_assets(text: str, cashtags: list[str] | None = None) -> list[str]:
    low = f" {text.lower()} "
    found = set()
    for asset, aliases in ASSET_ALIASES.items():
        for a in aliases:
            if re.search(rf"(?<![\w]){re.escape(a)}(?![\w])", low) or f"${a}" in low:
                found.add(asset)
                break
    for c in cashtags or []:
        if c.upper() in ASSET_ALIASES:
            found.add(c.upper())
    return sorted(found)


def content_hash(text: str) -> str:
    norm = re.sub(r"https?://\S+", "", text.lower())
    norm = re.sub(r"[^\w\s]", "", norm)
    norm = re.sub(r"\s+", " ", norm).strip()
    return hashlib.sha256(norm.encode()).hexdigest()


_STOP = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "is", "are", "at", "by", "with", "as", "from",
         "after", "be", "its", "it", "this", "that", "will", "has", "have", "says", "said", "new", "في", "من",
         "على", "إلى", "عن", "أن", "مع", "هذا", "التي", "الذي"}


def cluster_key(text: str) -> str:
    """Event clustering key: the most informative tokens, order independent."""
    toks = [t for t in tokenize(text) if t not in _STOP and len(t) > 2 and not t.startswith("http")]
    top = sorted(set(toks), key=lambda t: (-len(t), t))[:6]
    return hashlib.sha256(" ".join(sorted(top)).encode()).hexdigest()[:16]


def jaccard(a: str, b: str) -> float:
    sa, sb = set(tokenize(a)), set(tokenize(b))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def impact_level(text: str, credibility: float) -> str:
    low = text.lower()
    hi = any(k in low for k in HIGH_IMPACT)
    if hi and credibility >= 0.7:
        return "high"
    if hi or credibility >= 0.85:
        return "medium"
    return "low"


def is_breaking(text: str) -> bool:
    low = text.lower()
    return any(k in low for k in BREAKING)


def is_correction(text: str) -> bool:
    low = text.lower()
    return any(k in low for k in CORRECTION)


def is_security_incident(text: str) -> bool:
    low = text.lower()
    return any(k in low for k in SECURITY_INCIDENT)


def normalize(text: str) -> str:
    return clean_text(text)
