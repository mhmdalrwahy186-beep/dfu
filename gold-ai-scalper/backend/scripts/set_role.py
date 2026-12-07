"""Assign a dashboard role to a Firebase Auth user (custom claim), used by both
the backend and the Firestore rules.

    python -m scripts.set_role <uid-or-email> admin|viewer|none
"""
import sys

from firebase_admin import auth

from app.config import get_settings
from app.firebase.sync import init_firebase

if len(sys.argv) != 3 or sys.argv[2] not in ("admin", "viewer", "none"):
    raise SystemExit("usage: set_role <uid-or-email> admin|viewer|none")
s = get_settings()
if not init_firebase(s.firebase_credentials_path, s.firebase_project_id):
    raise SystemExit("FIREBASE_CREDENTIALS_PATH is not configured")
who = sys.argv[1]
user = auth.get_user_by_email(who) if "@" in who else auth.get_user(who)
claims = dict(user.custom_claims or {})
if sys.argv[2] == "none":
    claims.pop("role", None)
else:
    claims["role"] = sys.argv[2]
auth.set_custom_user_claims(user.uid, claims)
auth.revoke_refresh_tokens(user.uid)  # force a fresh token with the new claim
print(f"{user.email or user.uid}: role={claims.get('role')}")
