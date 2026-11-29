"""Encryption at rest for stored credentials (broker keys, MFA secrets)."""
from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings


def _fernet() -> Fernet:
    s = get_settings()
    key = s.credentials_encryption_key
    if not key:
        if s.environment == "production":
            raise RuntimeError("CREDENTIALS_ENCRYPTION_KEY is required in production")
        # Development only: derive a key from SECRET_KEY so encryption still happens.
        key = base64.urlsafe_b64encode(hashlib.sha256(s.secret_key.encode()).digest()).decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:  # wrong key / tampered
        raise ValueError("credential could not be decrypted") from exc


def mask(secret: str | None) -> str | None:
    """Return a display-safe hint; never the secret itself."""
    if not secret:
        return None
    return "••••" + secret[-4:] if len(secret) > 8 else "••••"
