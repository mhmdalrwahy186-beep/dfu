"""Source credibility registry. Scores are configurable priors, refined by history."""
from __future__ import annotations

from urllib.parse import urlparse

DOMAIN_CREDIBILITY = {
    "federalreserve.gov": 1.0, "ecb.europa.eu": 1.0, "bankofengland.co.uk": 1.0, "boj.or.jp": 1.0,
    "sec.gov": 1.0, "cftc.gov": 1.0, "treasury.gov": 1.0, "bls.gov": 1.0, "bea.gov": 1.0,
    "reuters.com": 0.95, "bloomberg.com": 0.95, "ft.com": 0.93, "wsj.com": 0.92, "cnbc.com": 0.85,
    "apnews.com": 0.92, "binance.com": 0.9, "coinbase.com": 0.9, "kraken.com": 0.9,
    "coindesk.com": 0.75, "theblock.co": 0.75, "cointelegraph.com": 0.6, "decrypt.co": 0.65,
}
OFFICIAL_DOMAINS = {"federalreserve.gov", "ecb.europa.eu", "bankofengland.co.uk", "boj.or.jp", "sec.gov",
                    "cftc.gov", "treasury.gov", "bls.gov", "bea.gov"}
X_CATEGORY_CREDIBILITY = {
    "government": 0.95, "central_bank": 0.98, "institution": 0.85, "exchange": 0.85, "project": 0.75,
    "company": 0.8, "journalist": 0.75, "analyst": 0.5, "influencer": 0.35,
}


def root_domain(url: str) -> str:
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return ""
    parts = host.lower().split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "or", "europa", "gov"):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def domain_credibility(url: str, default: float = 0.4) -> float:
    return DOMAIN_CREDIBILITY.get(root_domain(url), default)


def is_official(url: str) -> bool:
    return root_domain(url) in OFFICIAL_DOMAINS
