"""Generate a random bearer token for AUTH_MODE=local and print its SHA-256 for .env.

    python -m scripts.create_local_token admin
    python -m scripts.create_local_token viewer

Only the hash goes into .env. Keep the token itself in a password manager.
"""
import secrets
import sys

from app.core.security import sha256_hex

role = (sys.argv[1] if len(sys.argv) > 1 else "admin").lower()
if role not in ("admin", "viewer"):
    raise SystemExit("usage: create_local_token [admin|viewer]")
token = secrets.token_urlsafe(40)
print(f"Token ({role}) — paste into the dashboard login, store it safely:\n  {token}\n")
print(f"Add to .env:\n  LOCAL_{role.upper()}_TOKEN_SHA256={sha256_hex(token)}")
