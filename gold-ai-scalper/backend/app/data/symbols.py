"""Broker symbol mapping for gold.

Brokers name spot gold differently: ``XAUUSD``, ``XAUUSD.m``, ``XAUUSDm``,
``XAUUSD+``, ``GOLD``, ``XAUUSD.pro``, ``XAU/USD`` (Twelve Data), ``XAU_USD``
(OANDA). The canonical internal name is always ``XAUUSD``.
"""
from __future__ import annotations

import re

CANONICAL = "XAUUSD"

PROVIDER_SYMBOLS = {
    "twelvedata": "XAU/USD",
    "oanda": "XAU_USD",
    "finnhub": "OANDA:XAU_USD",
    "alphavantage": ("XAU", "USD"),
}

_GOLD_RE = re.compile(r"^(XAUUSD|GOLD)([._\-+#!]?[A-Za-z0-9]{0,6})?$", re.I)
# Things that look like gold but are a different instrument.
_EXCLUDE_RE = re.compile(r"(XAUEUR|XAUJPY|XAUAUD|XAUGBP|XAUCHF|GOLDEUR|FUT|_Z\d|_M\d|MINI|MICRO)", re.I)


def detect_mt5_symbol(available: list[str], override: str = "") -> str | None:
    """Pick the broker's spot-gold symbol from the terminal's symbol list."""
    if override:
        return override if override in available else None
    candidates = [s for s in available if _GOLD_RE.match(s) and not _EXCLUDE_RE.search(s)]
    if not candidates:
        return None

    def rank(s: str) -> tuple[int, int, str]:
        exact = 0 if s.upper() == "XAUUSD" else 1
        base = 0 if s.upper().startswith("XAUUSD") else 1
        return (exact, base, len(s), s)  # type: ignore[return-value]

    return sorted(candidates, key=rank)[0]


def canonical(symbol: str) -> str:
    s = symbol.upper().replace("/", "").replace("_", "")
    if s.startswith("XAUUSD") or s.startswith("GOLD") or s.endswith("XAUUSD"):
        return CANONICAL
    return s
