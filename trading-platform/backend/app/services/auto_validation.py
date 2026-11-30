"""Automatic strategy re-validation for signals-only mode (opt-in, one explicit owner approval).

When the owner enables it (Telegram /auto -> confirmation button), the platform:
* re-runs every strategy through the full validation pipeline every ``interval_days`` (default 7),
* ACTIVATES each version that passed ALL validation checks (the criteria are never loosened),
* DEACTIVATES an active strategy whose latest validation failed,
* reports the result on Telegram.

Only applies while the execution venue is "signals" (nothing is ever executed). In any other venue
the results are reported with manual "Activate" buttons instead. The standing approval is recorded
in the audit log and can be withdrawn at any time with /auto off.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import session_scope
from app.models import Strategy, StrategyVersion
from app.services import learning, state

log = logging.getLogger(__name__)
KEY = "auto_validation"
DEFAULT = {"enabled": False, "interval_days": 7, "last_run_at": None, "enabled_by": None, "enabled_at": None}


def settings() -> dict:
    return {**DEFAULT, **state.get_state(KEY, {})}


def enable(by: str) -> dict:
    new = {**settings(), "enabled": True, "enabled_by": by, "enabled_at": datetime.now(UTC).isoformat(), "last_run_at": None}
    state.set_state(KEY, new)
    state.audit("auto_validation.enable", by, details={"policy": "activate versions that pass all checks; signals venue only"})
    return new


def disable(by: str) -> dict:
    new = {**settings(), "enabled": False}
    state.set_state(KEY, new)
    state.audit("auto_validation.disable", by)
    return new


def applies(rt) -> bool:
    return settings()["enabled"] and rt.router.venue == "signals"


def due(now: datetime | None = None) -> bool:
    st = settings()
    if not st["enabled"]:
        return False
    if not st["last_run_at"]:
        return True
    now = now or datetime.now(UTC)
    return now - datetime.fromisoformat(st["last_run_at"]) >= timedelta(days=st["interval_days"])


def mark_run() -> None:
    state.set_state(KEY, {**settings(), "last_run_at": datetime.now(UTC).isoformat()})


def retry_later(hours: float = 6) -> None:
    """Make the next scheduled attempt happen in ``hours`` instead of a full interval."""
    st = settings()
    at = datetime.now(UTC) - timedelta(days=st["interval_days"]) + timedelta(hours=hours)
    state.set_state(KEY, {**st, "last_run_at": at.isoformat()})


def deactivate(strategy_key: str, by: str, reason: str) -> bool:
    with session_scope() as s:
        strat = s.scalar(select(Strategy).where(Strategy.key == strategy_key))
        if not strat:
            return False
        active = list(s.scalars(select(StrategyVersion).where(StrategyVersion.strategy_id == strat.id,
                                                               StrategyVersion.status == "active")))
        if not active:
            return False
        for v in active:
            v.status = "retired"
        strat.status = "experimental"
    state.audit("strategy.deactivate", by, strategy_key, {"reason": reason, "via": "auto_validation"})
    return True


def apply_results(job: dict, by: str) -> dict:
    """Activate passing versions, deactivate active strategies that failed. Returns what changed."""
    activated, deactivated = [], []
    active_before = {k for k, v in learning.strategy_status().items() if v["status"] == "validated"}
    for r in job.get("results", []):
        key = r.get("strategy")
        if r.get("status") == "awaiting_approval":
            learning.activate_version(key, r["version"], by)
            state.audit("strategy.activate", by, key, {"version": r["version"], "via": "auto_validation"})
            activated.append(r)
        elif r.get("status") == "failed" and key in active_before:
            if deactivate(key, by, "latest validation failed"):
                deactivated.append(r)
    return {"activated": activated, "deactivated": deactivated}
