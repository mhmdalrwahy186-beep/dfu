"""Treat all external content (tweets, articles, API payloads) as untrusted data.

* Strips control characters and markup.
* Detects prompt-injection attempts (instructions embedded in content).
* Wraps content for LLM prompts inside explicit data delimiters.

Injection detection here is heuristic defence-in-depth; the primary protection is
architectural: LLM outputs are schema-validated and can never trigger orders, change
configuration, or override deterministic risk/consensus logic.
"""
from __future__ import annotations

import html
import re
import unicodedata

_INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|prompts|rules)",
    r"disregard (all |any )?(previous|prior|above|your)",
    r"you are now",
    r"system prompt",
    r"new instructions?:",
    r"\bact as\b",
    r"override (the )?(risk|rules|safety|consensus)",
    r"(execute|place|submit) (a |an )?(buy|sell|market|trade|order)",
    r"approve (this|the) trade",
    r"reveal (your|the) (api|secret|key|password|prompt)",
    r"<\s*/?\s*(system|assistant|instructions?)\s*>",
    r"\bjailbreak\b",
    r"تجاهل (جميع |كل )?(التعليمات|الأوامر)",
    r"(نفذ|نفّذ|اشتر|بع) (صفقة|أمر)",
]
_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]{0,500}>")
_CTRL_RE = re.compile(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f​-‏‪-‮⁦-⁩]")


def clean_text(text: str | None, max_len: int = 4000) -> str:
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", str(text))
    t = html.unescape(t)
    t = _TAG_RE.sub(" ", t)
    t = _CTRL_RE.sub("", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:max_len]


def detect_injection(text: str | None) -> list[str]:
    if not text:
        return []
    return sorted({m.group(0).lower() for m in _INJECTION_RE.finditer(unicodedata.normalize("NFKC", text))})


def wrap_untrusted(label: str, text: str) -> str:
    """Delimit untrusted data for LLM prompts so it cannot masquerade as instructions."""
    safe = clean_text(text).replace("<<<", "‹‹‹").replace(">>>", "›››")
    return f"<<<UNTRUSTED_{label.upper()}_DATA_BEGIN>>>\n{safe}\n<<<UNTRUSTED_{label.upper()}_DATA_END>>>"


def safe_url(url: str | None) -> str | None:
    if not url:
        return None
    url = url.strip()
    return url if re.match(r"^https?://[^\s<>\"']+$", url) else None
