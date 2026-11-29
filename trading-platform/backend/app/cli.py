"""Admin CLI: python -m app.cli create-admin EMAIL"""
from __future__ import annotations

import getpass
import sys

from app.config import get_settings
from app.db import create_all, init_engine, session_scope
from app.models import User, UserSettings
from app.security.auth import hash_password, validate_password_strength


def main() -> None:
    if len(sys.argv) < 3 or sys.argv[1] != "create-admin":
        print("usage: python -m app.cli create-admin EMAIL")
        sys.exit(2)
    init_engine(get_settings().database_url)
    create_all()
    email = sys.argv[2].lower()
    pw = getpass.getpass("Password (>=12 chars, letters+digits): ")
    problems = validate_password_strength(pw)
    if problems:
        print("password needs: " + ", ".join(problems))
        sys.exit(1)
    with session_scope() as s:
        u = User(email=email, role="admin", password_hash=hash_password(pw))
        u.settings = UserSettings()
        s.add(u)
    print(f"admin {email} created")


if __name__ == "__main__":
    main()
