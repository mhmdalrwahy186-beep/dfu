"""Global system state: kill switch, risk config, voting policies, live-trading authorization."""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.registry import DEFAULT_POLICIES, validate_policy
from app.db import session_scope
from app.models import AuditLog, RiskEvent, SystemState, VotingPolicy
from app.risk import RiskConfig


def get_state(key: str, default: dict | None = None, s: Session | None = None) -> dict:
    def _get(sess):
        row = sess.get(SystemState, key)
        return dict(row.value) if row else dict(default or {})
    if s is not None:
        return _get(s)
    with session_scope() as sess:
        return _get(sess)


def set_state(key: str, value: dict, s: Session | None = None) -> None:
    def _set(sess):
        row = sess.get(SystemState, key)
        if row:
            row.value = value
            row.updated_at = datetime.now(UTC)
        else:
            sess.add(SystemState(key=key, value=value))
    if s is not None:
        _set(s)
    else:
        with session_scope() as sess:
            _set(sess)


# ----------------------------------------------------------------------------- kill switch
KILL_DEFAULT = {"active": False, "reason": None, "activated_at": None, "activated_by": None, "policy": "keep_protective"}


def kill_switch() -> dict:
    return get_state("kill_switch", KILL_DEFAULT)


def kill_switch_active() -> bool:
    return bool(kill_switch().get("active"))


def audit(action: str, user_id: str | None = None, target: str = "", details: dict | None = None, ip: str | None = None):
    with session_scope() as s:
        s.add(AuditLog(user_id=user_id, action=action, target=target, details=details or {}, ip=ip))


def risk_event(event_type: str, severity: str, message: str, details: dict | None = None):
    with session_scope() as s:
        s.add(RiskEvent(event_type=event_type, severity=severity, message=message, details=details or {}))


# ----------------------------------------------------------------------------- risk config
def risk_config() -> RiskConfig:
    return RiskConfig.from_dict(get_state("risk_config", {}))


def update_risk_config(changes: dict, user_id: str | None) -> RiskConfig:
    current = risk_config().as_dict()
    current.update({k: v for k, v in changes.items() if k not in ("leverage", "auto_borrow")})
    cfg = RiskConfig.from_dict(current)  # raises ValueError if outside safe bounds
    set_state("risk_config", {k: v for k, v in cfg.as_dict().items() if k not in ("leverage", "auto_borrow")})
    audit("risk_config.update", user_id, details=changes)
    return cfg


# ----------------------------------------------------------------------------- voting policy
def active_policy(asset_class: str) -> dict[str, str]:
    with session_scope() as s:
        row = s.scalar(select(VotingPolicy).where(VotingPolicy.asset_class == asset_class, VotingPolicy.active.is_(True))
                       .order_by(VotingPolicy.version.desc()))
        if row:
            return dict(row.rules)
    return dict(DEFAULT_POLICIES.get(asset_class, DEFAULT_POLICIES["crypto"]))


def set_policy(asset_class: str, rules: dict[str, str], user_id: str | None) -> int:
    problems = validate_policy(rules)
    if problems:
        raise ValueError("; ".join(problems))
    with session_scope() as s:
        prev = s.scalar(select(VotingPolicy).where(VotingPolicy.asset_class == asset_class, VotingPolicy.active.is_(True))
                        .order_by(VotingPolicy.version.desc()))
        version = (prev.version + 1) if prev else 1
        if prev:
            prev.active = False
        s.add(VotingPolicy(asset_class=asset_class, rules=rules, version=version, active=True, created_by=user_id))
    audit("voting_policy.update", user_id, asset_class, {"rules": rules, "version": version})
    return version


# ----------------------------------------------------------------------------- live trading
def live_authorization() -> dict:
    return get_state("live_authorization", {"authorized": False})
