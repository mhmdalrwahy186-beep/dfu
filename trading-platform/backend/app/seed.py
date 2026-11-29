"""Idempotent bootstrap data: strategies, agent configs, optional first admin. No market data is seeded."""
from __future__ import annotations

import logging

from sqlalchemy import func, select

from app import strategies as st
from app.agents.registry import AGENTS
from app.db import session_scope
from app.models import AgentConfig, Strategy, User, UserSettings
from app.security.auth import hash_password, validate_password_strength
from app.services import state

log = logging.getLogger(__name__)


def seed(settings) -> None:
    with session_scope() as s:
        for key, spec in st.SPECS.items():
            if not s.scalar(select(Strategy).where(Strategy.key == key)):
                s.add(Strategy(key=key, name=spec.name, description=spec.description, status="experimental", current_version=0))
        for aid, a in AGENTS.items():
            if not s.get(AgentConfig, aid):
                s.add(AgentConfig(agent_id=aid, name=a.name, enabled=True, params={}))
        if not s.scalar(select(func.count()).select_from(User)):
            if settings.bootstrap_admin_email and settings.bootstrap_admin_password:
                problems = validate_password_strength(settings.bootstrap_admin_password)
                if problems:
                    log.error("BOOTSTRAP_ADMIN_PASSWORD too weak (needs %s); admin not created", ", ".join(problems))
                else:
                    u = User(email=settings.bootstrap_admin_email.lower(), role="admin",
                             password_hash=hash_password(settings.bootstrap_admin_password))
                    u.settings = UserSettings()
                    s.add(u)
                    log.warning("Bootstrap admin %s created. Change the password and enable MFA.", u.email)
            else:
                log.warning("No users exist. Set BOOTSTRAP_ADMIN_EMAIL/BOOTSTRAP_ADMIN_PASSWORD or run `python -m app.cli create-admin`.")
    wl = state.get_state("watchlist", {}).get("symbols")
    if wl:
        settings.watchlist = wl
