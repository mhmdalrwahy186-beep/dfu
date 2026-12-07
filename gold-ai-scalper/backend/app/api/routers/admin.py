"""Settings, kill switch, notification approval, logs and configuration overview."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, ValidationError

from app.api.deps import get_container
from app.core.security import client_ip, current_principal, require_admin
from app.core.timeutils import iso, utcnow
from app.signals.lifecycle import outcome

router = APIRouter()


@router.get("/api/settings")
async def get_settings(c=Depends(get_container), p=Depends(current_principal)):
    return c.settings_store.get().model_dump()


@router.patch("/api/settings")
async def patch_settings(patch: dict[str, Any], request: Request, c=Depends(get_container), p=Depends(require_admin)):
    forbidden = {"notifications": {"production_approved", "approved_by", "approved_at"}}
    for k, fields in forbidden.items():
        if isinstance(patch.get(k), dict) and fields & set(patch[k]):
            raise HTTPException(422, "use /api/admin/approve-notifications to change production approval")
    if "kill_switch" in patch:
        raise HTTPException(422, "use /api/admin/kill-switch")
    try:
        before = c.settings_store.get().model_dump()
        new = c.settings_store.patch(patch, p.label)
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False))
    c.events.audit(p.label, "settings_changed", ip=client_ip(request), details={"patch": patch})
    if new.risk.max_tick_age_seconds != before["risk"]["max_tick_age_seconds"]:
        c.data.max_tick_age = new.risk.max_tick_age_seconds
    return new.model_dump()


class KillSwitch(BaseModel):
    on: bool
    reason: str | None = Field(None, max_length=200)


@router.post("/api/admin/kill-switch")
async def kill_switch(body: KillSwitch, c=Depends(get_container), p=Depends(require_admin)):
    c.set_kill_switch(body.on, p.label, body.reason)
    await c.notifier.admin(f"Kill switch {'ACTIVATED' if body.on else 'released'} by {p.label}"
                           + (f": {body.reason}" if body.reason else ""), "kill_switch")
    return {"kill_switch": body.on}


class Approval(BaseModel):
    approve: bool
    confirm: str = ""


@router.get("/api/admin/validation-summary")
async def validation_summary(c=Depends(get_container), p=Depends(require_admin)):
    sigs, total = c.repo.list(limit=500)
    closed = [s for s in sigs if outcome(s) in ("win", "loss", "breakeven")]
    r = [s["realized_r"] for s in closed]
    return {"engine_signals": total, "closed_filled": len(closed),
            "expectancy_r": round(sum(r) / len(r), 4) if r else None,
            "paper": c.paper.performance(), "backtests": [b for b in c.jobs.list() if b["status"] == "done"][:5],
            "recommendation": "Approve only after a meaningful sample (e.g. 50+ closed paper signals over several weeks) "
                              "with positive expectancy after costs and results consistent with out-of-sample backtests."}


@router.post("/api/admin/approve-notifications")
async def approve(body: Approval, request: Request, c=Depends(get_container), p=Depends(require_admin)):
    if body.approve and body.confirm != "I HAVE VALIDATED THE SYSTEM":
        raise HTTPException(422, 'confirm must equal "I HAVE VALIDATED THE SYSTEM"')
    patch = {"notifications": {"production_approved": body.approve,
                               "approved_by": p.label if body.approve else None,
                               "approved_at": iso(utcnow()) if body.approve else None}}
    c.settings_store.patch(patch, p.label)
    c.events.audit(p.label, "production_notifications_" + ("approved" if body.approve else "revoked"), ip=client_ip(request))
    await c.notifier.admin(f"Production notifications {'APPROVED' if body.approve else 'revoked'} by {p.label}", "approval")
    return {"production_approved": body.approve, "effective": c.notifier.production,
            "note": "Broadcast also requires APP_MODE=live_signals and TELEGRAM_CHANNEL_ID."}


@router.get("/api/system/health")
async def health(c=Depends(get_container), p=Depends(current_principal)):
    return c.health()


@router.get("/api/system/logs")
async def logs(level: str | None = Query(None, pattern="^(INFO|WARNING|ERROR|CRITICAL|info|warning|error|critical)$"),
               limit: int = Query(100, le=500), c=Depends(get_container), p=Depends(require_admin)):
    return {"items": c.events.recent_system(limit, level)}


@router.get("/api/system/audit")
async def audit(limit: int = Query(100, le=500), c=Depends(get_container), p=Depends(require_admin)):
    return {"items": c.events.recent_audit(limit)}


@router.get("/api/system/notifications")
async def notifications(limit: int = Query(100, le=500), c=Depends(get_container), p=Depends(require_admin)):
    return {"items": c.db.query("SELECT * FROM notification_logs ORDER BY id DESC LIMIT ?", (limit,))}


@router.get("/api/admin/config")
async def config_overview(c=Depends(get_container), p=Depends(require_admin)):
    """Which integrations are configured — booleans only, never secret values."""
    s = c.settings
    has = lambda v: v is not None and (v.get_secret_value() if hasattr(v, "get_secret_value") else v) not in ("", None)  # noqa: E731
    return {
        "app_mode": s.app_mode, "free_mode": s.free_mode, "auth_mode": s.auth_mode, "environment": s.environment,
        "provider_order": s.provider_order,
        "configured": {
            "mt5_login": bool(s.mt5_login), "mt5_bridge": bool(s.mt5_bridge_url) and has(s.mt5_bridge_token),
            "oanda": has(s.oanda_api_token), "twelvedata": has(s.twelvedata_api_key),
            "alphavantage": has(s.alphavantage_api_key), "finnhub": has(s.finnhub_api_key), "fred": has(s.fred_api_key),
            "bls": has(s.bls_api_key), "newsapi": has(s.newsapi_key), "marketaux": has(s.marketaux_api_key),
            "telegram": has(s.telegram_bot_token), "telegram_channel": bool(s.telegram_channel_id),
            "firebase": bool(s.firebase_credentials_path), "forexfactory_calendar": s.enable_forexfactory_calendar,
            "finbert": s.enable_finbert, "ics_calendars": len(s.calendar_ics_urls),
        },
        "warnings": free_tier_warnings(c),
    }


def free_tier_warnings(c) -> list[str]:
    s = c.settings
    w = []
    if not any(p.capabilities.live_capable and p.configured for p in c.data.providers):
        w.append("No live-capable market data provider configured (MT5, MT5 bridge or OANDA): signals cannot be generated.")
    if not s.fred_api_key and not s.enable_forexfactory_calendar and not s.calendar_ics_urls:
        w.append("No economic calendar source configured: with require_calendar=true, signals are blocked.")
    if s.alphavantage_api_key:
        w.append("Alpha Vantage free key: 25 requests/day shared by market data and news.")
    if s.twelvedata_api_key:
        w.append("Twelve Data free plan: 8 requests/min, 800/day, non-commercial; gold may need a paid plan.")
    if s.newsapi_key:
        w.append("NewsAPI free plan is for development only (24h delay); it is disabled outside development.")
    if s.firestore_sync_enabled:
        w.append(f"Firestore mirror limited to {s.firestore_daily_write_budget} writes/day to stay inside the Spark free tier.")
    w.append("Continuous operation needs this computer running, online and powered; when it is off, no signals are generated.")
    return w
