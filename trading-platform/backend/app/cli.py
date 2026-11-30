"""Admin CLI.

  python -m app.cli create-admin EMAIL                 (prompts for the password)
  python -m app.cli create-admin EMAIL --password-env VAR   (reads the password from environment variable VAR)
  python -m app.cli bridge-token                       (creates/rotates the MT5 bridge token and prints it once)
  python -m app.cli set-execution --venue mt5 --mode manual
  python -m app.cli set-execution --venue signals --mode manual   (signals only: notifications, no orders)
  python -m app.cli telegram-test                      (sends a test message to TELEGRAM_CHAT_ID)
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import os
import secrets
import sys
from datetime import UTC, datetime

from sqlalchemy import select

from app.config import get_settings
from app.db import create_all, init_engine, session_scope
from app.models import User, UserSettings
from app.security.auth import hash_password, validate_password_strength


def _init() -> None:
    init_engine(get_settings().database_url)
    create_all()


def create_admin(email: str, password_env: str | None) -> int:
    _init()
    email = email.strip().lower()
    pw = os.environ.get(password_env, "") if password_env else getpass.getpass("Password (>=12 chars, letters+digits): ")
    problems = validate_password_strength(pw)
    if problems:
        print("password needs: " + ", ".join(problems))
        return 1
    with session_scope() as s:
        existing = s.scalar(select(User).where(User.email == email))
        if existing:
            existing.password_hash, existing.role, existing.is_active = hash_password(pw), "admin", True
            existing.session_version += 1
            print(f"admin {email} updated")
            return 0
        u = User(email=email, role="admin", password_hash=hash_password(pw))
        u.settings = UserSettings()
        s.add(u)
    print(f"admin {email} created")
    return 0


def bridge_token() -> int:
    _init()
    from app.services import state

    token = "aegis_" + secrets.token_urlsafe(32)
    state.set_state("mt5_bridge_token", {"hash": hashlib.sha256(token.encode()).hexdigest(),
                                         "created_at": datetime.now(UTC).isoformat(), "created_by": "cli"})
    state.audit("mt5.token.create", None, details={"via": "cli"})
    print(token)
    return 0


def set_execution(venue: str, mode: str) -> int:
    _init()
    from app.execution.router import set_execution_settings

    try:
        print(set_execution_settings(venue, mode, get_settings(), None))
    except ValueError as exc:
        print(f"error: {exc}")
        return 1
    return 0


def telegram_test() -> int:
    import asyncio

    from app.services.notifications import Notifier

    _init()
    s = get_settings()
    if not (s.telegram_bot_token and s.telegram_chat_id):
        print("error: TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set")
        return 1
    try:
        ok = asyncio.run(Notifier(s)._telegram(
            "✅ <b>VX Trading</b>: السيرفر يعمل / server is running.\nأرسل /help لعرض الأوامر، ثم /validate لاختبار الاستراتيجيات.",
            None, html=True))
    except Exception as exc:  # noqa: BLE001
        ok = f"{type(exc).__name__}: {exc}"
    print("sent" if ok is True else f"error: {ok}")
    return 0 if ok is True else 1


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    ca = sub.add_parser("create-admin")
    ca.add_argument("email")
    ca.add_argument("--password-env", help="name of an environment variable holding the password")
    sub.add_parser("bridge-token")
    se = sub.add_parser("set-execution")
    se.add_argument("--venue", choices=["internal_paper", "mt5", "signals"], required=True)
    se.add_argument("--mode", choices=["auto", "manual"], required=True)
    sub.add_parser("telegram-test")
    a = p.parse_args(argv)
    if a.cmd == "telegram-test":
        sys.exit(telegram_test())
    if a.cmd == "create-admin":
        sys.exit(create_admin(a.email, a.password_env))
    if a.cmd == "set-execution":
        sys.exit(set_execution(a.venue, a.mode))
    sys.exit(bridge_token())


if __name__ == "__main__":
    main()
