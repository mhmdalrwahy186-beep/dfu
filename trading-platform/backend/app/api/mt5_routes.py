"""MT5 bridge, execution-mode and manual-signal endpoints."""
from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.execution.router import execution_settings, set_execution_settings
from app.models import BridgeCommand, TradeProposal, TradingSignal, User
from app.runtime import get_runtime
from app.security.auth import get_current_user, require_role
from app.services import state

router = APIRouter(prefix="/api", tags=["mt5"])
TOKEN_KEY = "mt5_bridge_token"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def require_bridge(request: Request) -> None:
    """Bridge authentication: a dedicated token (stored hashed), never a user session."""
    token = request.headers.get("x-bridge-token", "")
    stored = state.get_state(TOKEN_KEY, {}).get("hash")
    if not token or not stored or not secrets.compare_digest(_hash(token), stored):
        raise HTTPException(401, "invalid bridge token")


# ------------------------------------------------------------------ bridge endpoints
class Snapshot(BaseModel):
    bridge_version: str = Field(max_length=32)
    utc_offset_seconds: int | None = None
    account: dict | None = None
    terminal: dict | None = None
    symbols: dict[str, dict] = Field(default_factory=dict)
    ticks: dict[str, dict] = Field(default_factory=dict)
    candles: dict[str, list[list[float]]] = Field(default_factory=dict)
    positions: list[dict] | None = None
    deals: list[dict] | None = None


@router.post("/mt5/bridge/snapshot", dependencies=[Depends(require_bridge)])
def bridge_snapshot(body: Snapshot):
    rt = get_runtime()
    if len(body.symbols) > 50 or sum(len(v) for v in body.candles.values()) > 20000:
        raise HTTPException(413, "snapshot too large")
    res = rt.mt5_store.ingest(body.model_dump(exclude_none=True))
    return {"ok": True, "watchlist": rt.settings.watchlist, **res}


class History(BaseModel):
    symbol: str = Field(pattern=r"^[A-Z0-9._]{3,20}$")
    timeframe: str
    rows: list[list[float]] = Field(max_length=20000)


@router.post("/mt5/bridge/history", dependencies=[Depends(require_bridge)])
def bridge_history(body: History):
    from app.market.types import TF_SECONDS

    if body.timeframe not in TF_SECONDS:
        raise HTTPException(422, "bad timeframe")
    return {"ok": True, "added": get_runtime().mt5_store.store_history(body.symbol, body.timeframe, body.rows)}


@router.get("/mt5/bridge/commands", dependencies=[Depends(require_bridge)])
def bridge_commands(db: Session = Depends(get_db)):
    now = datetime.now(UTC)
    out = []
    for c in db.scalars(select(BridgeCommand).where(BridgeCommand.status == "pending").order_by(BridgeCommand.created_at)):
        exp = c.expires_at if c.expires_at.tzinfo else c.expires_at.replace(tzinfo=UTC)
        if exp <= now:
            continue
        c.status, c.sent_at = "sent", now
        out.append({"id": c.id, "kind": c.kind, "payload": c.payload, "expires_at": exp.isoformat()})
    db.commit()
    return {"commands": out, "server_time": now.isoformat()}


class CommandResult(BaseModel):
    ok: bool
    retcode: int | None = None
    message: str | None = Field(default=None, max_length=500)
    price: float | None = None
    volume: float | None = None
    order_ticket: int | None = None
    deal_ticket: int | None = None
    position_ticket: int | None = None
    commission: float | None = None


@router.post("/mt5/bridge/commands/{cid}/result", dependencies=[Depends(require_bridge)])
async def bridge_result(cid: str, body: CommandResult):
    return await get_runtime().mt5.handle_result(cid, body.model_dump())


# ------------------------------------------------------------------ user endpoints
@router.get("/mt5/status")
def mt5_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rt = get_runtime()
    cmds = [{"id": c.id, "kind": c.kind, "status": c.status, "symbol": c.payload.get("symbol"), "side": c.payload.get("side"),
             "volume": c.payload.get("volume"), "result": c.result, "created_at": c.created_at.isoformat()}
            for c in db.scalars(select(BridgeCommand).order_by(BridgeCommand.created_at.desc()).limit(20))]
    tok = state.get_state(TOKEN_KEY, {})
    return {"provider_is_mt5": rt.settings.market_data_provider == "mt5", "token_configured": bool(tok.get("hash")),
            "token_created_at": tok.get("created_at"), "magic": rt.settings.mt5_magic, **rt.mt5_store.status(),
            "commands": cmds, "summary": rt.mt5.summary() if rt.mt5_store.account else None}


@router.post("/mt5/token")
def create_token(user: User = Depends(require_role("admin"))):
    token = "aegis_" + secrets.token_urlsafe(32)
    state.set_state(TOKEN_KEY, {"hash": _hash(token), "created_at": datetime.now(UTC).isoformat(), "created_by": user.id})
    state.audit("mt5.token.create", user.id)
    return {"token": token, "note": "Shown once. Put it in the bridge config (AEGIS_BRIDGE_TOKEN). Creating a new token revokes the old one."}


@router.delete("/mt5/token")
def revoke_token(user: User = Depends(require_role("admin"))):
    state.set_state(TOKEN_KEY, {})
    state.audit("mt5.token.revoke", user.id)
    return {"ok": True}


@router.get("/execution/settings")
def get_exec(user: User = Depends(get_current_user)):
    rt = get_runtime()
    return {**execution_settings(), "provider": rt.settings.market_data_provider,
            "venues": {"internal_paper": "Internal paper broker (virtual funds)", "mt5": "MetaTrader 5 DEMO account via bridge",
                       "signals": "Signals only: notifications, nothing is executed"}}


class ExecIn(BaseModel):
    venue: str = Field(pattern="^(internal_paper|mt5|signals)$")
    mode: str = Field(pattern="^(auto|manual)$")
    confirm: bool = False


@router.put("/execution/settings")
def put_exec(body: ExecIn, user: User = Depends(require_role("admin"))):
    if body.mode == "auto" and body.venue != "signals" and not body.confirm:
        raise HTTPException(400, "switching to automatic execution requires explicit confirmation")
    try:
        return set_execution_settings(body.venue, body.mode, get_runtime().settings, user.id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/signals/pending")
def pending_signals(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rt = get_runtime()
    now = datetime.now(UTC)
    out = []
    for p in db.scalars(select(TradeProposal).where(TradeProposal.status == "awaiting_manual").order_by(TradeProposal.created_at.desc())):
        exp = p.expires_at if p.expires_at.tzinfo else p.expires_at.replace(tzinfo=UTC)
        info = rt.mt5_store.symbols.get(p.symbol)
        lots = None
        if info:
            from app.mt5.executor import lots_for

            lots = lots_for(p.quantity, info)
        out.append({"proposal_id": p.id, "symbol": p.symbol, "direction": p.direction, "strategy": p.strategy,
                    "entry": p.entry_price, "stop_loss": p.stop_loss, "take_profit": p.take_profit, "quantity": p.quantity,
                    "lots": lots, "max_risk": p.max_risk, "reward_risk": p.reward_risk, "data_mode": p.data_mode,
                    "created_at": p.created_at.isoformat(), "expires_at": exp.isoformat(),
                    "seconds_left": max(0, int((exp - now).total_seconds()))})
    return {"mode": execution_settings()["mode"], "venue": execution_settings()["venue"], "signals": out}


@router.get("/signals/history")
def signal_history(limit: int = 100, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Raw scanner signals (before voting) joined with the outcome of their proposal, newest first."""
    since = datetime.now(UTC) - timedelta(days=30)
    sigs = list(db.scalars(select(TradingSignal).where(TradingSignal.created_at >= since)
                           .order_by(TradingSignal.created_at.desc()).limit(min(limit, 500))))
    props = {p.snapshot_id: p for p in db.scalars(select(TradeProposal).where(
        TradeProposal.snapshot_id.in_([s.snapshot_id for s in sigs if s.snapshot_id])))}
    out = []
    for s_ in sigs:
        p = props.get(s_.snapshot_id)
        out.append({"id": s_.id, "symbol": s_.symbol, "strategy": s_.strategy, "direction": s_.direction, "score": s_.score,
                    "entry": s_.details.get("entry"), "stop_loss": s_.details.get("stop"), "take_profit": s_.details.get("tp"),
                    "created_at": s_.created_at.isoformat(), "proposal_id": p.id if p else None,
                    "outcome": p.status if p else "not evaluated (duplicate signal or risk pre-check)"})
    return out


@router.post("/signals/{pid}/execute")
async def execute_signal(pid: str, user: User = Depends(require_role("trader"))):
    try:
        return await get_runtime().router.confirm(pid, user.id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/signals/{pid}/dismiss")
async def dismiss_signal(pid: str, user: User = Depends(require_role("trader"))):
    try:
        return await get_runtime().router.dismiss(pid, user.id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get("/signals/track-record")
def signals_track_record(user: User = Depends(get_current_user)):
    from app.services.shadow import track_record_full

    return track_record_full(get_runtime().settings)
