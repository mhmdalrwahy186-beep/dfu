"""REST API (OpenAPI docs at /docs). Every sensitive endpoint requires authorization."""
from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app import indicators as ind
from app import strategies as st
from app.agents.registry import AGENTS, DEFAULT_POLICIES, VOTING_AGENTS
from app.db import get_db
from app.execution.portfolio import get_paper_account, open_positions, summary
from app.market.types import TIMEFRAMES, Candle, DataMode
from app.models import (
    AgentConfig,
    AgentDecision,
    ApiUsage,
    AuditLog,
    BacktestResult,
    BrokerConfig,
    ConsensusResult,
    EconomicEvent,
    LearningRecommendation,
    NewsItem,
    Notification,
    Order,
    Position,
    RiskEvent,
    ShadowTrade,
    Strategy,
    StrategyVersion,
    SystemLog,
    TradeProposal,
    TradingSignal,
    User,
    XPost,
    XWatchAccount,
)
from app.risk import SAFE_BOUNDS
from app.runtime import get_runtime
from app.security.auth import get_current_user, require_role, verify_totp
from app.security.crypto import decrypt, encrypt, mask
from app.services import learning, state
from app.services.monitor import activate_kill_switch
from app.services.shadow import agent_effectiveness

api = APIRouter(prefix="/api")
viewer = Depends(get_current_user)
trader = Depends(require_role("trader"))
admin = Depends(require_role("admin"))


def iso(dt):
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def row(obj, fields: list[str]) -> dict:
    out = {}
    for f in fields:
        v = getattr(obj, f)
        out[f] = iso(v) if isinstance(v, datetime) else v
    return out


# =============================================================================== system
@api.get("/health", tags=["system"])
async def health():
    rt = get_runtime()
    return {"status": "ok", "uptime_s": int((datetime.now(UTC) - rt.started_at).total_seconds())}


@api.get("/system/status", tags=["system"])
async def system_status(user: User = viewer):
    rt = get_runtime()
    s = rt.settings
    mkt = await rt.market.status()
    return {
        "app": s.app_name, "environment": s.environment, "trading_mode": s.trading_mode,
        "live_trading_enabled": s.live_trading_enabled and state.live_authorization().get("authorized", False),
        "data_mode": mkt["data_mode"], "market": mkt, "kill_switch": state.kill_switch(),
        "integrations": rt.integrations(), "worker": {"enabled": s.run_background_worker, "heartbeat": rt.worker_heartbeat},
        "watchlist": s.watchlist, "last_scan": rt.orchestrator.last_scan, "started_at": rt.started_at.isoformat(),
        "execution": {"venue": rt.router.venue, "mode": rt.router.mode},
        "deployment_note": "The system runs continuously only while this server process is running on deployed infrastructure.",
    }


@api.get("/system/costs", tags=["system"])
def costs(user: User = viewer, db: Session = Depends(get_db)):
    rt = get_runtime()
    since = datetime.now(UTC) - timedelta(days=30)
    rows = db.execute(select(ApiUsage.category, ApiUsage.provider, func.count(), func.sum(ApiUsage.cost_usd),
                             func.sum(ApiUsage.tokens_in), func.sum(ApiUsage.tokens_out),
                             func.sum(case((ApiUsage.success.is_(True), 1), else_=0)))
                      .where(ApiUsage.created_at >= since).group_by(ApiUsage.category, ApiUsage.provider)).all()
    fees = db.scalar(select(func.coalesce(func.sum(Position.fees), 0.0)).where(Position.opened_at >= since)) or 0.0
    return {
        "period_days": 30,
        "usage": [{"category": c, "provider": p, "calls": n, "cost_usd": round(cost or 0, 4), "tokens_in": ti or 0,
                   "tokens_out": to or 0, "successful": ok or 0} for c, p, n, cost, ti, to, ok in rows],
        "ai_budget": rt.llm.spend(),
        "trading_fees_paper": round(fees, 6),
        "fixed_costs_note": "X API, market data subscriptions and hosting are billed by providers; enter them in docs/OPERATING_COSTS.md estimates.",
    }


@api.get("/system/logs", tags=["system"])
def logs(limit: int = Query(100, le=500), user: User = admin, db: Session = Depends(get_db)):
    return [row(r, ["id", "level", "component", "message", "created_at"])
            for r in db.scalars(select(SystemLog).order_by(SystemLog.created_at.desc()).limit(limit))]


@api.get("/system/audit", tags=["system"])
def audit_logs(limit: int = Query(100, le=500), user: User = admin, db: Session = Depends(get_db)):
    return [row(r, ["id", "user_id", "action", "target", "details", "ip", "created_at"])
            for r in db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit))]


@api.get("/system/events", tags=["system"])
def recent_events(user: User = viewer):
    from app.services.events import bus

    return bus.recent[-100:]


# =============================================================================== market
@api.get("/market/watchlist", tags=["market"])
async def watchlist(user: User = viewer):
    rt = get_runtime()
    out = []
    for sym in rt.settings.watchlist:
        item = {"symbol": sym, "data_mode": DataMode.UNAVAILABLE.value, "price": None}
        try:
            t = await rt.market._cached(("ticker", sym), lambda s=sym: rt.market.provider.get_ticker(s), ttl=5)
            item.update(price=t.last, change_pct_24h=t.change_pct_24h, quote_volume_24h=t.quote_volume_24h,
                        bid=t.bid, ask=t.ask, data_mode=rt.market.provider.data_mode.value, ts=t.timestamp.isoformat())
        except Exception as exc:  # noqa: BLE001
            item["error"] = str(exc)[:200]
        out.append(item)
    return out


class WatchlistIn(BaseModel):
    symbols: list[str] = Field(min_length=1, max_length=30)


@api.put("/market/watchlist", tags=["market"])
def set_watchlist(body: WatchlistIn, user: User = admin):
    import re

    syms = [s.upper() for s in body.symbols]
    if any(not re.fullmatch(r"[A-Z0-9]{3,20}", s) for s in syms):
        raise HTTPException(422, "invalid symbol")
    rt = get_runtime()
    rt.settings.watchlist = syms
    state.set_state("watchlist", {"symbols": syms})
    state.audit("watchlist.update", user.id, details={"symbols": syms})
    return {"symbols": syms, "note": "restart required for the live price stream to follow new symbols"}


def _nan(x):
    return None if x != x else round(float(x), 10)


@api.get("/market/candles", tags=["market"])
async def candles(symbol: str, timeframe: str = "1h", limit: int = Query(300, ge=50, le=1000), user: User = viewer):
    if timeframe not in TIMEFRAMES:
        raise HTTPException(422, f"timeframe must be one of {TIMEFRAMES}")
    rt = get_runtime()
    try:
        cs = await rt.market.get_candles(symbol.upper(), timeframe, limit)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"market data unavailable: {exc}") from None
    a = ind.arrays(cs)
    e20, e50, e200 = ind.ema(a["close"], 20), ind.ema(a["close"], 50), ind.ema(a["close"], 200)
    bu, bm, bl = ind.bollinger(a["close"])
    iset = ind.compute([c for c in cs if c.closed])
    return {
        "symbol": symbol.upper(), "timeframe": timeframe, "data_mode": rt.market.provider.data_mode.value,
        "candles": [{"time": int(c.open_time.timestamp()), "open": c.open, "high": c.high, "low": c.low, "close": c.close,
                     "volume": c.volume, "closed": c.closed} for c in cs],
        "overlays": {k: [{"time": int(c.open_time.timestamp()), "value": _nan(v)} for c, v in zip(cs, arr, strict=True) if v == v]
                     for k, arr in (("ema20", e20), ("ema50", e50), ("ema200", e200), ("bb_upper", bu), ("bb_mid", bm), ("bb_lower", bl))},
        "indicators": iset.as_dict() if iset else None,
    }


@api.get("/market/orderbook", tags=["market"])
async def orderbook(symbol: str, user: User = viewer):
    rt = get_runtime()
    try:
        b = await rt.market.provider.get_order_book(symbol.upper(), 20)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"order book unavailable: {exc}") from None
    return {"bids": b.bids[:20], "asks": b.asks[:20], "spread_pct": b.spread_pct * 100 if b.spread_pct else None,
            "mid": b.mid, "data_mode": rt.market.provider.data_mode.value, "timestamp": b.timestamp.isoformat()}


# =============================================================================== agents
@api.get("/agents", tags=["agents"])
def agents(user: User = viewer, db: Session = Depends(get_db)):
    rt = get_runtime()
    counts = {}
    for aid, dec, n, lat in db.execute(select(AgentDecision.agent_id, AgentDecision.decision, func.count(),
                                              func.avg(AgentDecision.latency_ms)).group_by(AgentDecision.agent_id, AgentDecision.decision)):
        counts.setdefault(aid, {"by_decision": {}, "latency": []})
        counts[aid]["by_decision"][dec] = n
        counts[aid]["latency"].append(lat or 0)
    cfgs = {c.agent_id: c for c in db.scalars(select(AgentConfig))}
    eff = agent_effectiveness()
    policy = state.active_policy("crypto")
    integrations = rt.integrations()
    out = []
    for aid, a in AGENTS.items():
        cfg = cfgs.get(aid)
        last = db.scalar(select(AgentDecision).where(AgentDecision.agent_id == aid).order_by(AgentDecision.created_at.desc()).limit(1))
        errors = [r[0] for r in db.execute(select(AgentDecision.rejection_reasons).where(
            AgentDecision.agent_id == aid, AgentDecision.decision == "ERROR").order_by(AgentDecision.created_at.desc()).limit(3))]
        live = rt.agent_status.get(aid, {})
        rule = policy.get(aid, "operational")
        integ_ok = True
        if a.integration:
            integ_ok = integrations.get(a.integration, {}).get("configured", False)
        status = live.get("status") or ("offline" if cfg and not cfg.enabled else
                                        "not_applicable" if rule == "required_if_configured" and not integ_ok else "waiting")
        c = counts.get(aid, {"by_decision": {}, "latency": []})
        out.append({
            "agent_id": aid, "name": a.name, "specialization": a.specialization, "voting": a.voting,
            "directional": a.directional, "stage": a.stage, "policy": rule, "enabled": cfg.enabled if cfg else True,
            "status": status, "current_task": live.get("task"), "data_sources": a.data_sources,
            "integration": a.integration, "integration_configured": integ_ok,
            "latest_decision": last.decision if last else None, "latest_confidence": last.confidence if last else None,
            "latest_at": iso(last.created_at) if last else None,
            "avg_latency_ms": round(sum(c["latency"]) / len(c["latency"]), 1) if c["latency"] else None,
            "stats": c["by_decision"], "recent_errors": [e for err in errors for e in err][:3],
            "effectiveness": eff.get(aid), "params": {**a.default_params, **(cfg.params if cfg else {})},
            "llm_provider": cfg.llm_provider if cfg else None,
        })
    return out


@api.get("/agents/{agent_id}/decisions", tags=["agents"])
def agent_decisions(agent_id: str, limit: int = Query(50, le=200), user: User = viewer, db: Session = Depends(get_db)):
    return [row(d, ["id", "proposal_id", "symbol", "decision", "direction", "confidence", "evidence", "rejection_reasons",
                    "risks", "data_sources", "data_freshness", "latency_ms", "created_at", "expires_at"])
            for d in db.scalars(select(AgentDecision).where(AgentDecision.agent_id == agent_id)
                                .order_by(AgentDecision.created_at.desc()).limit(limit))]


class AgentConfigIn(BaseModel):
    enabled: bool | None = None
    params: dict | None = None
    llm_provider: str | None = Field(default=None, pattern="^(anthropic|openai|gemini|local|none)$")
    timeout_seconds: float | None = Field(default=None, ge=1, le=120)


@api.patch("/agents/{agent_id}", tags=["agents"])
def update_agent(agent_id: str, body: AgentConfigIn, user: User = admin, db: Session = Depends(get_db)):
    if agent_id not in AGENTS:
        raise HTTPException(404, "unknown agent")
    cfg = db.get(AgentConfig, agent_id)
    if body.enabled is not None:
        cfg.enabled = body.enabled
    if body.params is not None:
        unknown = set(body.params) - set(AGENTS[agent_id].default_params)
        if unknown:
            raise HTTPException(422, f"unknown parameters: {sorted(unknown)}")
        cfg.params = body.params
    if body.llm_provider is not None:
        cfg.llm_provider = None if body.llm_provider == "none" else body.llm_provider
    if body.timeout_seconds is not None:
        cfg.timeout_seconds = body.timeout_seconds
    cfg.version += 1
    db.commit()
    state.audit("agent.config", user.id, agent_id, body.model_dump(exclude_none=True))
    return {"ok": True, "version": cfg.version,
            "note": "disabling a required agent blocks all trades (it is never silently removed from voting)"}


@api.get("/policies/{asset_class}", tags=["agents"])
def get_policy(asset_class: str, user: User = viewer):
    return {"asset_class": asset_class, "rules": state.active_policy(asset_class),
            "default": DEFAULT_POLICIES.get(asset_class), "voting_agents": VOTING_AGENTS}


class PolicyIn(BaseModel):
    rules: dict[str, str]


@api.put("/policies/{asset_class}", tags=["agents"])
def put_policy(asset_class: str, body: PolicyIn, user: User = admin):
    try:
        v = state.set_policy(asset_class, body.rules, user.id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"version": v}


# =============================================================================== proposals
PROPOSAL_FIELDS = ["id", "version", "symbol", "asset_class", "market", "strategy", "direction", "current_price", "entry_price",
                   "stop_loss", "take_profit", "quantity", "notional", "account_equity", "max_risk", "est_fees", "est_slippage",
                   "reward_risk", "data_mode", "status", "required_agents", "excluded_agents", "created_at", "expires_at"]


@api.get("/proposals", tags=["proposals"])
def proposals(status: str | None = None, symbol: str | None = None, limit: int = Query(50, le=500),
              user: User = viewer, db: Session = Depends(get_db)):
    q = select(TradeProposal).order_by(TradeProposal.created_at.desc()).limit(limit)
    if status:
        q = q.where(TradeProposal.status == status)
    if symbol:
        q = q.where(TradeProposal.symbol == symbol.upper())
    out = []
    for p in db.scalars(q):
        c = db.scalar(select(ConsensusResult).where(ConsensusResult.proposal_id == p.id))
        out.append({**row(p, PROPOSAL_FIELDS), "consensus": row(c, ["final_decision", "required_count", "approved_count",
                                                                    "rejected_count", "other_count", "reasons"]) if c else None})
    return out


@api.get("/proposals/{pid}", tags=["proposals"])
def proposal_detail(pid: str, user: User = viewer, db: Session = Depends(get_db)):
    p = db.get(TradeProposal, pid)
    if not p:
        raise HTTPException(404, "not found")
    decisions = [row(d, ["agent_id", "decision", "direction", "confidence", "evidence", "rejection_reasons", "risks",
                         "data_sources", "data_freshness", "latency_ms", "created_at", "expires_at", "proposal_version_hash"])
                 for d in db.scalars(select(AgentDecision).where(AgentDecision.proposal_id == pid).order_by(AgentDecision.agent_id))]
    for d in decisions:
        d["agent_name"] = AGENTS[d["agent_id"]].name
    c = db.scalar(select(ConsensusResult).where(ConsensusResult.proposal_id == pid))
    return {**row(p, PROPOSAL_FIELDS + ["version_hash", "risk_checks"]), "decisions": decisions,
            "consensus": row(c, ["final_decision", "required_count", "approved_count", "rejected_count", "other_count",
                                 "reasons", "report", "created_at"]) if c else None}


class ScanIn(BaseModel):
    symbols: list[str] | None = None


@api.post("/proposals/scan", tags=["proposals"])
async def scan_now(body: ScanIn, user: User = trader):
    rt = get_runtime()
    syms = [s.upper() for s in body.symbols] if body.symbols else None
    state.audit("scan.manual", user.id, details={"symbols": syms})
    return await rt.orchestrator.scan_once(syms)


@api.get("/signals", tags=["proposals"])
def signals(limit: int = Query(50, le=200), user: User = viewer, db: Session = Depends(get_db)):
    return [row(s, ["id", "symbol", "strategy", "direction", "score", "details", "created_at"])
            for s in db.scalars(select(TradingSignal).order_by(TradingSignal.created_at.desc()).limit(limit))]


# =============================================================================== portfolio
@api.get("/portfolio", tags=["portfolio"])
async def portfolio(user: User = viewer, db: Session = Depends(get_db)):
    rt = get_runtime()
    if rt.router.venue == "mt5":
        from app.models import EquitySnapshot

        out = rt.mt5.summary()
        out["equity_history"] = [{"t": iso(e.created_at), "equity": e.equity} for e in db.scalars(
            select(EquitySnapshot).where(EquitySnapshot.account_id == out["account_id"]).order_by(EquitySnapshot.created_at.desc()).limit(500))][::-1] \
            if out.get("account_id") else []
        return out
    acct = get_paper_account(db, rt.settings.paper_starting_balance)
    prices = {}
    for p in open_positions(db, acct.id):
        lp = rt.market.live_prices.get(p.symbol)
        prices[p.symbol] = lp["price"] if lp else (p.last_price or p.entry_price)
    out = summary(db, acct, prices)
    db.commit()
    from app.models import EquitySnapshot

    out["equity_history"] = [{"t": iso(e.created_at), "equity": e.equity} for e in db.scalars(
        select(EquitySnapshot).where(EquitySnapshot.account_id == acct.id).order_by(EquitySnapshot.created_at.desc()).limit(500))][::-1]
    return out


POSITION_FIELDS = ["id", "symbol", "side", "strategy", "quantity", "entry_price", "stop_loss", "take_profit", "status", "opened_at",
                   "closed_at", "exit_price", "realized_pnl", "fees", "entry_reason", "exit_reason", "data_mode", "mode",
                   "last_price", "proposal_id"]


@api.get("/positions", tags=["portfolio"])
def positions(status: str = Query("open", pattern="^(open|closed|all)$"), user: User = viewer, db: Session = Depends(get_db)):
    q = select(Position).order_by(Position.opened_at.desc()).limit(500)
    if status != "all":
        q = q.where(Position.status == status)
    return [row(p, POSITION_FIELDS) for p in db.scalars(q)]


class CloseIn(BaseModel):
    confirm: bool = False


@api.post("/positions/{pid}/close", tags=["portfolio"])
async def close_position(pid: str, body: CloseIn, user: User = trader, db: Session = Depends(get_db)):
    if not body.confirm:
        raise HTTPException(400, "confirmation required")
    rt = get_runtime()
    pos = db.get(Position, pid)
    if not pos or pos.status != "open":
        raise HTTPException(404, "open position not found")
    try:
        book = await rt.market.provider.get_order_book(pos.symbol, 100)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"cannot close without market data: {exc}") from None
    state.audit("position.manual_close", user.id, pid)
    return await rt.execution.close_position(pid, book.mid, book, "manual")


@api.get("/orders", tags=["portfolio"])
def orders(limit: int = Query(100, le=500), user: User = viewer, db: Session = Depends(get_db)):
    return [row(o, ["id", "proposal_id", "position_id", "client_order_id", "symbol", "side", "order_type", "purpose", "quantity",
                    "limit_price", "stop_price", "status", "filled_qty", "avg_fill_price", "fees", "reject_reason", "mode",
                    "created_at", "updated_at"])
            for o in db.scalars(select(Order).order_by(Order.created_at.desc()).limit(limit))]


def _trade_rows(db, symbol=None, strategy=None, since=None):
    q = select(Position).where(Position.status == "closed").order_by(Position.closed_at.desc())
    if symbol:
        q = q.where(Position.symbol == symbol.upper())
    if strategy:
        q = q.where(Position.strategy == strategy)
    if since:
        q = q.where(Position.closed_at >= since)
    rows = []
    for p in db.scalars(q.limit(5000)):
        decs = {d.agent_id: d.decision for d in db.scalars(select(AgentDecision).where(AgentDecision.proposal_id == p.proposal_id))}
        rows.append({**row(p, POSITION_FIELDS), "agent_decisions": decs})
    return rows


@api.get("/trades", tags=["portfolio"])
def trades(symbol: str | None = None, strategy: str | None = None, days: int | None = Query(None, ge=1, le=3650),
           user: User = viewer, db: Session = Depends(get_db)):
    since = datetime.now(UTC) - timedelta(days=days) if days else None
    return _trade_rows(db, symbol, strategy, since)


@api.get("/trades/export.csv", tags=["portfolio"])
def trades_csv(symbol: str | None = None, strategy: str | None = None, user: User = viewer, db: Session = Depends(get_db)):
    rows = _trade_rows(db, symbol, strategy)
    buf = io.StringIO()
    cols = ["id", "symbol", "side", "strategy", "quantity", "entry_price", "exit_price", "stop_loss", "take_profit", "opened_at",
            "closed_at", "realized_pnl", "fees", "status", "entry_reason", "exit_reason", "data_mode", "mode"]
    w = csv.writer(buf)
    w.writerow(cols + ["agent_decisions"])
    for r in rows:
        w.writerow([_csv_safe(r[c]) for c in cols] + [";".join(f"{k}:{v}" for k, v in sorted(r["agent_decisions"].items()))])
    state.audit("trades.export", user.id)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=trades.csv"})


def _csv_safe(v):
    """Neutralise spreadsheet formula injection."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") and not s.replace(".", "", 1).lstrip("-").isdigit() else s


class ResetIn(BaseModel):
    starting_balance: float = Field(ge=50, le=1_000_000)
    confirm: bool = False


@api.post("/paper/reset", tags=["portfolio"])
def paper_reset(body: ResetIn, user: User = trader):
    if not body.confirm:
        raise HTTPException(400, "confirmation required")
    rt = get_runtime()
    res = rt.execution.reset_paper_account(body.starting_balance)
    state.audit("paper.reset", user.id, details=res)
    return res


# =============================================================================== intelligence
NEWS_FIELDS = ["id", "source", "url", "title", "summary", "author", "published_at", "retrieved_at", "assets", "language",
               "sentiment", "credibility", "verification_status", "relevance", "impact", "breaking", "injection_flag"]
POST_FIELDS = ["id", "post_id", "author_username", "url", "text", "language", "published_at", "retrieved_at", "assets", "metrics",
               "sentiment", "credibility", "verification_status", "relevance", "impact", "injection_flag", "duplicate_of"]


@api.get("/intel/news", tags=["intelligence"])
def news(status: str | None = None, limit: int = Query(100, le=500), user: User = viewer, db: Session = Depends(get_db)):
    q = select(NewsItem).order_by(NewsItem.retrieved_at.desc()).limit(limit)
    if status:
        q = q.where(NewsItem.verification_status == status.upper())
    return [row(n, NEWS_FIELDS) for n in db.scalars(q)]


@api.get("/intel/x", tags=["intelligence"])
def x_posts(status: str | None = None, limit: int = Query(100, le=500), user: User = viewer, db: Session = Depends(get_db)):
    q = select(XPost).order_by(XPost.published_at.desc()).limit(limit)
    if status:
        q = q.where(XPost.verification_status == status.upper())
    return [row(p, POST_FIELDS) for p in db.scalars(q)]


@api.get("/intel/status", tags=["intelligence"])
def intel_status(user: User = viewer):
    rt = get_runtime()
    return {"news": rt.news.status(), "x": rt.x.status(), "calendar": rt.calendar.status(),
            "fear_greed": {"value": rt.fear_greed.value, "error": rt.fear_greed.last_error},
            "onchain": {"configured": rt.whales.configured, "error": rt.whales.last_error,
                        "recent": [{**t, "ts": iso(t["ts"])} for t in rt.whales.transactions[-50:]]},
            "macro": {"configured": rt.macro.configured, "data": rt.macro.data, "error": rt.macro.last_error}}


@api.post("/intel/refresh", tags=["intelligence"])
async def intel_refresh(user: User = trader):
    return await get_runtime().refresh_intel()


@api.get("/intel/alerts", tags=["intelligence"])
def suspicious(user: User = viewer, db: Session = Depends(get_db)):
    since = datetime.now(UTC) - timedelta(days=2)
    posts = db.scalars(select(XPost).where(XPost.retrieved_at >= since, (XPost.injection_flag.is_(True)) |
                                           XPost.verification_status.in_(["FALSE", "MISLEADING"])).limit(100))
    items = db.scalars(select(NewsItem).where(NewsItem.retrieved_at >= since, NewsItem.injection_flag.is_(True)).limit(100))
    manip = db.scalars(select(AgentDecision).where(AgentDecision.agent_id == "13", AgentDecision.created_at >= since,
                                                   AgentDecision.decision == "REJECT").limit(50))
    return {"posts": [row(p, POST_FIELDS) for p in posts], "news": [row(n, NEWS_FIELDS) for n in items],
            "manipulation_vetoes": [row(d, ["proposal_id", "symbol", "rejection_reasons", "created_at"]) for d in manip]}


@api.get("/calendar", tags=["intelligence"])
def calendar(hours: int = Query(168, le=24 * 31), user: User = viewer, db: Session = Depends(get_db)):
    now = datetime.now(UTC)
    return [row(e, ["id", "title", "country", "impact", "scheduled_at", "forecast", "previous", "actual", "source"])
            for e in db.scalars(select(EconomicEvent).where(EconomicEvent.scheduled_at >= now - timedelta(hours=6),
                                                            EconomicEvent.scheduled_at <= now + timedelta(hours=hours))
                                .order_by(EconomicEvent.scheduled_at))]


class EventIn(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    country: str = Field(min_length=2, max_length=16)
    impact: str = Field(pattern="^(low|medium|high)$")
    scheduled_at: datetime
    forecast: str | None = Field(default=None, max_length=64)
    previous: str | None = Field(default=None, max_length=64)


@api.post("/calendar", tags=["intelligence"])
def add_event(body: EventIn, user: User = trader, db: Session = Depends(get_db)):
    from app.security.sanitize import clean_text

    when = body.scheduled_at if body.scheduled_at.tzinfo else body.scheduled_at.replace(tzinfo=UTC)
    e = EconomicEvent(title=clean_text(body.title, 255), country=body.country.upper(), impact=body.impact,
                      scheduled_at=when.astimezone(UTC), forecast=body.forecast, previous=body.previous, source=f"manual:{user.id}")
    db.add(e)
    db.commit()
    state.audit("calendar.add", user.id, e.title)
    return {"id": e.id}


@api.delete("/calendar/{eid}", tags=["intelligence"])
def delete_event(eid: int, user: User = trader, db: Session = Depends(get_db)):
    e = db.get(EconomicEvent, eid)
    if not e:
        raise HTTPException(404, "not found")
    db.delete(e)
    db.commit()
    return {"ok": True}


class WatchAccountIn(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_]{1,15}$")
    category: str = Field(pattern="^(government|central_bank|institution|journalist|project|exchange|company|analyst|influencer)$")
    base_credibility: float = Field(ge=0, le=1)


@api.get("/intel/x/watchlist", tags=["intelligence"])
def x_watchlist(user: User = viewer, db: Session = Depends(get_db)):
    return [row(a, ["id", "username", "category", "base_credibility", "active", "reliability_history"])
            for a in db.scalars(select(XWatchAccount).order_by(XWatchAccount.username))]


@api.post("/intel/x/watchlist", tags=["intelligence"])
def add_x_account(body: WatchAccountIn, user: User = admin, db: Session = Depends(get_db)):
    if db.scalar(select(XWatchAccount).where(XWatchAccount.username == body.username)):
        raise HTTPException(409, "exists")
    db.add(XWatchAccount(**body.model_dump()))
    db.commit()
    return {"ok": True}


@api.delete("/intel/x/watchlist/{aid}", tags=["intelligence"])
def del_x_account(aid: int, user: User = admin, db: Session = Depends(get_db)):
    a = db.get(XWatchAccount, aid)
    if a:
        db.delete(a)
        db.commit()
    return {"ok": True}


# =============================================================================== risk
@api.get("/risk", tags=["risk"])
async def risk(user: User = viewer, db: Session = Depends(get_db)):
    rt = get_runtime()
    cfg = state.risk_config()
    acct = get_paper_account(db, rt.settings.paper_starting_balance)
    pos = open_positions(db, acct.id)
    prices = {p.symbol: (rt.market.live_prices.get(p.symbol, {}).get("price") or p.last_price or p.entry_price) for p in pos}
    summ = summary(db, acct, prices)
    corr = {}
    syms = sorted({p.symbol for p in pos})
    if len(syms) > 1:
        from app.services.orchestrator import _corr

        data = {}
        for s_ in syms:
            try:
                data[s_] = await rt.market.get_candles(s_, "1h", 300)
            except Exception:  # noqa: BLE001
                pass
        for i, a in enumerate(syms):
            for b in syms[i + 1:]:
                if a in data and b in data:
                    corr[f"{a}/{b}"] = round(_corr(data[a], data[b]), 3)
    events = [row(e, ["id", "event_type", "severity", "message", "details", "created_at"])
              for e in db.scalars(select(RiskEvent).order_by(RiskEvent.created_at.desc()).limit(50))]
    open_risk = sum(p.quantity * abs(p.entry_price - p.stop_loss) for p in pos)
    return {"config": cfg.as_dict(), "bounds": SAFE_BOUNDS, "portfolio": summ, "open_risk": open_risk,
            "open_risk_pct": round(open_risk / summ["equity"] * 100, 4) if summ["equity"] else 0,
            "correlations": corr, "events": events, "kill_switch": state.kill_switch(),
            "limits_usage": {"daily_loss_pct": summ["daily_pnl_pct"], "drawdown_pct": summ["current_drawdown_pct"],
                             "positions": f"{summ['open_positions']}/{cfg.max_positions}"},
            "disclaimer": "Stop-loss orders do not guarantee an exact maximum loss during gaps, illiquidity or execution failures."}


@api.put("/risk/config", tags=["risk"])
def put_risk(body: dict, user: User = admin):
    try:
        cfg = state.update_risk_config(body, user.id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from None
    return cfg.as_dict()


# =============================================================================== kill switch / live
class KillIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    policy: str = Field("keep_protective", pattern="^(keep_protective|close_all)$")


@api.get("/killswitch", tags=["safety"])
def ks_get(user: User = viewer):
    return state.kill_switch()


@api.post("/killswitch/activate", tags=["safety"])
async def ks_activate(body: KillIn, user: User = viewer):
    # Any authenticated user (even a viewer) may STOP trading. Only admins may resume.
    return await activate_kill_switch(get_runtime(), body.reason, by=user.id, policy=body.policy)


class ResumeIn(BaseModel):
    confirmation: str
    mfa_code: str | None = None


@api.post("/killswitch/resume", tags=["safety"])
def ks_resume(body: ResumeIn, user: User = admin):
    if body.confirmation != "RESUME TRADING":
        raise HTTPException(400, "type RESUME TRADING to confirm")
    if user.mfa_enabled and not (body.mfa_code and verify_totp(decrypt(user.mfa_secret_enc), body.mfa_code)):
        raise HTTPException(401, "valid MFA code required")
    ks = state.kill_switch()
    if not ks.get("active"):
        return ks
    new = {**state.KILL_DEFAULT, "policy": ks.get("policy", "keep_protective"), "last_resumed_at": datetime.now(UTC).isoformat(),
           "last_resumed_by": user.id, "previous_reason": ks.get("reason")}
    state.set_state("kill_switch", new)
    state.audit("kill_switch.resume", user.id, details={"previous": ks})
    from app.services.events import bus

    bus.publish("killswitch", new)
    return new


@api.get("/live/preflight", tags=["safety"])
async def live_preflight(user: User = viewer, db: Session = Depends(get_db)):
    rt = get_runtime()
    brokers = list(db.scalars(select(BrokerConfig).where(BrokerConfig.environment == "live")))
    closed = db.scalar(select(func.count()).select_from(Position).where(Position.status == "closed", Position.mode == "paper")) or 0
    strat = learning.strategy_status()
    checks = {
        "live_flag_enabled_in_env": rt.settings.live_trading_enabled,
        "live_broker_configured": bool(brokers),
        "live_broker_adapter_available": False,
        "broker_permissions_verified": any(b.status == "verified" for b in brokers),
        "risk_configuration_valid": True,
        "system_health_ok": not state.kill_switch_active() and rt.market.last_error is None,
        "data_fresh": rt.market.last_success_at is not None and (datetime.now(UTC) - rt.market.last_success_at).total_seconds() < 300,
        "validated_strategy_exists": any(v.get("status") == "validated" and v.get("data_source") != "SIMULATED" for v in strat.values()),
        "paper_trading_evaluated_30_trades": closed >= 30,
        "emergency_shutdown_tested": bool(state.get_state("kill_switch").get("last_resumed_at")),
    }
    return {"checks": checks, "ready": all(checks.values()), "authorization": state.live_authorization(),
            "blocker": "Live order routing is intentionally not implemented in this build; live trading cannot be enabled."}


# =============================================================================== brokers
class BrokerIn(BaseModel):
    name: str = Field(max_length=64)
    provider: str = Field(pattern="^(binance|kraken|coinbase|alpaca|ibkr|mt5)$")
    environment: str = Field(pattern="^(paper|live)$")
    api_key: str = Field(min_length=8, max_length=512)
    api_secret: str = Field(min_length=8, max_length=512)
    permissions: list[str] = Field(default_factory=list)


@api.get("/brokers", tags=["settings"])
def brokers(user: User = admin, db: Session = Depends(get_db)):
    return [{**row(b, ["id", "name", "provider", "environment", "permissions", "status", "last_verified_at", "created_at"]),
             "api_key_hint": mask(decrypt(b.api_key_enc)) if b.api_key_enc else None} for b in db.scalars(select(BrokerConfig))]


@api.post("/brokers", tags=["settings"])
def add_broker(body: BrokerIn, user: User = admin, db: Session = Depends(get_db)):
    if any(p.lower() in ("withdraw", "withdrawal", "transfer", "margin", "futures") for p in body.permissions):
        raise HTTPException(422, "withdrawal/transfer/margin permissions must NOT be granted to trading keys")
    b = BrokerConfig(name=body.name, provider=body.provider, environment=body.environment, api_key_enc=encrypt(body.api_key),
                     api_secret_enc=encrypt(body.api_secret), permissions={"declared": body.permissions}, status="unverified")
    db.add(b)
    db.commit()
    state.audit("broker.add", user.id, b.id, {"provider": body.provider, "environment": body.environment})
    return {"id": b.id, "status": b.status}


@api.delete("/brokers/{bid}", tags=["settings"])
def del_broker(bid: str, user: User = admin, db: Session = Depends(get_db)):
    b = db.get(BrokerConfig, bid)
    if b:
        db.delete(b)
        db.commit()
        state.audit("broker.delete", user.id, bid)
    return {"ok": True}


# =============================================================================== backtesting
class BacktestIn(BaseModel):
    strategy: str
    symbol: str = Field(pattern=r"^[A-Z0-9]{3,20}$")
    timeframe: str = "1h"
    days: int = Field(180, ge=30, le=1500)
    starting_capital: float = Field(1000, ge=50, le=10_000_000)
    fee_pct: float = Field(0.1, ge=0, le=1)
    spread_pct: float = Field(0.02, ge=0, le=1)
    slippage_pct: float = Field(0.05, ge=0, le=2)
    latency_bars: int = Field(0, ge=0, le=5)
    risk_per_trade_pct: float = Field(0.5, ge=0.05, le=1.0)
    min_reward_risk: float = Field(2.0, ge=1.5, le=5)
    agent_filters: bool = True
    params: dict = Field(default_factory=dict)


async def _load_history(body_symbol: str, timeframe: str, days: int):
    rt = get_runtime()
    prov = rt.market.provider
    end = datetime.now(UTC)
    start = end - timedelta(days=days)
    if not hasattr(prov, "get_historical_candles"):
        raise HTTPException(400, "provider has no historical data endpoint")
    try:
        cs = await prov.get_historical_candles(body_symbol, timeframe, start, end)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"historical data unavailable: {exc}") from None
    source = "SIMULATED" if prov.data_mode == DataMode.SIMULATED else "HISTORICAL"
    return [c for c in cs if c.closed], source


def _bt_config(body: BacktestIn):
    from app.risk import RiskConfig
    from app.services.backtest import BacktestConfig

    if body.strategy not in st.SPECS:
        raise HTTPException(422, f"unknown strategy; choose from {list(st.SPECS)}")
    risk = RiskConfig.from_dict({**state.risk_config().as_dict(), "risk_per_trade_pct": body.risk_per_trade_pct,
                                 "min_reward_risk": body.min_reward_risk})
    return BacktestConfig(strategy=body.strategy, timeframe=body.timeframe, params=body.params,
                          starting_capital=body.starting_capital, fee_pct=body.fee_pct, spread_pct=body.spread_pct,
                          slippage_pct=body.slippage_pct, latency_bars=body.latency_bars, risk=risk,
                          agent_filters=body.agent_filters)


def _store_bt(db, user, body, report, source) -> str:
    r = BacktestResult(user_id=user.id, strategy=body.strategy, symbols=[body.symbol], params=body.model_dump(),
                       data_source=source, metrics={**report["metrics"], "in_sample": report["in_sample"],
                                                    "out_of_sample": report["out_of_sample"], "walk_forward": report["walk_forward"],
                                                    "monte_carlo": report["monte_carlo"], "baselines": report["baselines"],
                                                    "sensitivity": report["sensitivity"]},
                       equity_curve=report["equity_curve"], trades=report["trades"][-2000:],
                       validation=report["validation"], limitations=report["limitations"])
    db.add(r)
    db.commit()
    return r.id


@api.post("/backtests", tags=["backtesting"])
async def run_bt(body: BacktestIn, user: User = trader, db: Session = Depends(get_db)):
    import asyncio

    from app.services.backtest import full_report

    cs, source = await _load_history(body.symbol, body.timeframe, body.days)
    cfg = _bt_config(body)
    try:
        report = await asyncio.to_thread(full_report, cs, cfg, source)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    rid = _store_bt(db, user, body, report, source)
    return {"id": rid, "data_source": source, **{k: report[k] for k in ("metrics", "validation", "limitations", "baselines")}}


@api.post("/backtests/upload", tags=["backtesting"])
async def run_bt_csv(file: UploadFile, strategy: str, symbol: str, timeframe: str = "1h", user: User = trader,
                     db: Session = Depends(get_db)):
    """Backtest on user-supplied OHLCV CSV: columns open_time(ISO or ms),open,high,low,close,volume."""
    import asyncio

    from app.services.backtest import full_report

    raw = (await file.read(20_000_000)).decode("utf-8", errors="replace")
    cs = []
    for r in csv.DictReader(io.StringIO(raw)):
        try:
            t = r["open_time"]
            ot = datetime.fromtimestamp(int(t) / 1000, UTC) if t.isdigit() else datetime.fromisoformat(t.replace("Z", "+00:00"))
            cs.append(Candle(ot if ot.tzinfo else ot.replace(tzinfo=UTC), float(r["open"]), float(r["high"]), float(r["low"]),
                             float(r["close"]), float(r["volume"])))
        except (KeyError, ValueError):
            raise HTTPException(422, "CSV must have open_time,open,high,low,close,volume") from None
    cs.sort(key=lambda c: c.open_time)
    body = BacktestIn(strategy=strategy, symbol=symbol.upper(), timeframe=timeframe)
    report = await asyncio.to_thread(full_report, cs, _bt_config(body), "HISTORICAL")
    rid = _store_bt(db, user, body, report, "HISTORICAL")
    return {"id": rid, "metrics": report["metrics"], "validation": report["validation"]}


@api.get("/backtests", tags=["backtesting"])
def list_bt(user: User = viewer, db: Session = Depends(get_db)):
    return [{**row(b, ["id", "strategy", "symbols", "params", "data_source", "created_at"]),
             "metrics": {k: b.metrics.get(k) for k in ("total_return_pct", "trades", "win_rate", "max_drawdown_pct", "profit_factor", "sharpe")},
             "validation_passed": b.validation.get("passed")}
            for b in db.scalars(select(BacktestResult).order_by(BacktestResult.created_at.desc()).limit(100))]


@api.get("/backtests/{bid}", tags=["backtesting"])
def get_bt(bid: str, user: User = viewer, db: Session = Depends(get_db)):
    b = db.get(BacktestResult, bid)
    if not b:
        raise HTTPException(404, "not found")
    return row(b, ["id", "strategy", "symbols", "params", "data_source", "metrics", "equity_curve", "trades", "validation",
                   "limitations", "created_at"])


@api.get("/backtests/{bid}/export.csv", tags=["backtesting"])
def bt_csv(bid: str, user: User = viewer, db: Session = Depends(get_db)):
    b = db.get(BacktestResult, bid)
    if not b:
        raise HTTPException(404, "not found")
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = ["entry_time", "exit_time", "direction", "entry", "exit", "qty", "pnl", "fees", "r_multiple", "reason", "bars"]
    w.writerow(cols)
    for t in b.trades:
        w.writerow([t.get(c) for c in cols])
    w.writerow([])
    w.writerow(["metric", "value"])
    for k, v in b.metrics.items():
        if not isinstance(v, dict | list):
            w.writerow([k, v])
    w.writerow(["data_source", b.data_source])
    for lim in b.limitations:
        w.writerow(["limitation", lim])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename=backtest-{bid}.csv"})


@api.get("/strategies", tags=["backtesting"])
def strategies(user: User = viewer, db: Session = Depends(get_db)):
    out = []
    for s_ in db.scalars(select(Strategy)):
        versions = [row(v, ["version", "status", "params", "validation", "approved_by", "approved_at", "created_at", "notes"])
                    for v in db.scalars(select(StrategyVersion).where(StrategyVersion.strategy_id == s_.id).order_by(StrategyVersion.version.desc()))]
        out.append({**row(s_, ["key", "name", "description", "status", "current_version"]), "versions": versions,
                    "defaults": st.SPECS[s_.key].defaults, "compatible_regimes": sorted(st.COMPATIBLE_REGIMES[s_.key])})
    return out


@api.post("/strategies/{key}/validate", tags=["backtesting"])
async def validate_strategy(key: str, body: BacktestIn, user: User = trader, db: Session = Depends(get_db)):
    import asyncio

    from app.services.backtest import full_report

    if key != body.strategy:
        raise HTTPException(422, "strategy mismatch")
    cs, source = await _load_history(body.symbol, body.timeframe, body.days)
    report = await asyncio.to_thread(full_report, cs, _bt_config(body), source)
    _store_bt(db, user, body, report, source)
    params = {**st.SPECS[key].defaults, **body.params}
    res = learning.record_validation(key, params, report, user.id)
    state.audit("strategy.validate", user.id, key, res)
    return {**res, "checks": report["validation"]["checks"], "data_source": source,
            "next_step": "an admin must explicitly activate this version" if res["status"] == "awaiting_approval" else "validation failed"}


class ActivateIn(BaseModel):
    version: int
    confirm: bool = False


@api.post("/strategies/{key}/activate", tags=["backtesting"])
def activate_strategy(key: str, body: ActivateIn, user: User = admin):
    if not body.confirm:
        raise HTTPException(400, "explicit confirmation required")
    try:
        res = learning.activate_version(key, body.version, user.id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    state.audit("strategy.activate", user.id, key, res)
    return res


@api.post("/strategies/{key}/rollback", tags=["backtesting"])
def rollback_strategy(key: str, user: User = admin):
    try:
        res = learning.rollback(key, user.id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    state.audit("strategy.rollback", user.id, key, res)
    return res


@api.post("/strategies/{key}/disable", tags=["backtesting"])
def disable_strategy(key: str, user: User = admin, db: Session = Depends(get_db)):
    s_ = db.scalar(select(Strategy).where(Strategy.key == key))
    if not s_:
        raise HTTPException(404, "unknown")
    s_.status = "disabled"
    db.commit()
    state.audit("strategy.disable", user.id, key)
    return {"ok": True}


# =============================================================================== shadow
@api.get("/shadow", tags=["shadow"])
def shadow_trades(user: User = viewer, db: Session = Depends(get_db)):
    rows = [row(t, ["id", "proposal_id", "symbol", "direction", "strategy", "entry_price", "stop_loss", "take_profit", "quantity",
                    "decision_time", "expires_at", "status", "exit_price", "exit_time", "hypothetical_pnl", "hypothetical_fees",
                    "rejection_reasons", "rejecting_agents", "data_mode"])
            for t in db.scalars(select(ShadowTrade).where(ShadowTrade.kind == "rejected")
                                .order_by(ShadowTrade.decision_time.desc()).limit(500))]
    resolved = [r for r in rows if r["status"] != "open"]
    approved = db.scalars(select(Position).where(Position.status == "closed")).all()
    return {
        "label": "HYPOTHETICAL — these trades were rejected and never executed",
        "trades": rows,
        "summary": {"total": len(rows), "open": len(rows) - len(resolved),
                    "would_have_won": sum(1 for r in resolved if r["status"] == "win"),
                    "losses_avoided": sum(1 for r in resolved if (r["hypothetical_pnl"] or 0) <= 0),
                    "hypothetical_pnl": round(sum(r["hypothetical_pnl"] or 0 for r in resolved), 6),
                    "missed_opportunity_pnl": round(sum(r["hypothetical_pnl"] for r in resolved if (r["hypothetical_pnl"] or 0) > 0), 6),
                    "losses_avoided_pnl": round(-sum(r["hypothetical_pnl"] for r in resolved if (r["hypothetical_pnl"] or 0) <= 0), 6)},
        "approved_comparison": {"closed_paper_trades": len(approved),
                                "paper_pnl": round(sum(p.realized_pnl or 0 for p in approved), 6)},
        "agent_effectiveness": agent_effectiveness(),
    }


# =============================================================================== learning
@api.get("/learning/report", tags=["learning"])
def learning_report(user: User = viewer):
    return learning.performance_report()


@api.get("/learning/recommendations", tags=["learning"])
def recs(user: User = viewer, db: Session = Depends(get_db)):
    return [row(r, ["id", "title", "description", "target", "proposed_change", "evidence", "validation", "status", "decided_by",
                    "decided_at", "created_at"])
            for r in db.scalars(select(LearningRecommendation).order_by(LearningRecommendation.created_at.desc()))]


@api.post("/learning/generate", tags=["learning"])
def gen_recs(user: User = trader):
    return {"created": learning.generate_recommendations()}


class GateIn(BaseModel):
    gate: str
    result: str = Field(pattern="^(passed|failed)$")
    evidence: dict = Field(default_factory=dict)


@api.post("/learning/recommendations/{rid}/gate", tags=["learning"])
def rec_gate(rid: int, body: GateIn, user: User = trader):
    try:
        r = learning.set_gate(rid, body.gate, body.result, {**body.evidence, "recorded_by": user.id})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"status": r.status, "validation": r.validation}


@api.post("/learning/recommendations/{rid}/approve", tags=["learning"])
def rec_approve(rid: int, user: User = admin):
    try:
        r = learning.approve(rid, user.id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None
    state.audit("learning.approve", user.id, str(rid))
    return {"status": r.status, "note": "Approval records the decision; apply changes via a new validated strategy version."}


# =============================================================================== notifications
@api.get("/notifications", tags=["notifications"])
def notifications(limit: int = Query(50, le=200), user: User = viewer, db: Session = Depends(get_db)):
    return [row(n, ["id", "category", "severity", "title", "body", "channels", "read_at", "created_at"])
            for n in db.scalars(select(Notification).order_by(Notification.created_at.desc()).limit(limit))]


@api.post("/notifications/{nid}/read", tags=["notifications"])
def notification_read(nid: int, user: User = viewer, db: Session = Depends(get_db)):
    n = db.get(Notification, nid)
    if n:
        n.read_at = datetime.now(UTC)
        db.commit()
    return {"ok": True}


@api.get("/notifications/preferences", tags=["notifications"])
def notif_prefs(user: User = viewer):
    from app.services.notifications import CATEGORIES

    rt = get_runtime()
    return {"channels": rt.notifier.channels(), "categories": CATEGORIES,
            "prefs": state.get_state("notification_prefs", {"enabled": {c: True for c in CATEGORIES}, "quiet_hours": {}, "timezone": "UTC"})}


class NotifPrefsIn(BaseModel):
    enabled: dict[str, bool]
    quiet_hours: dict[str, str] = Field(default_factory=dict)
    timezone: str = "UTC"


@api.put("/notifications/preferences", tags=["notifications"])
def put_notif_prefs(body: NotifPrefsIn, user: User = trader):
    import re

    for k in ("start", "end"):
        if k in body.quiet_hours and not re.fullmatch(r"\d{2}:\d{2}", body.quiet_hours[k]):
            raise HTTPException(422, "quiet hours must be HH:MM")
    state.set_state("notification_prefs", body.model_dump())
    return body.model_dump()


@api.post("/notifications/test", tags=["notifications"])
async def notif_test(user: User = trader):
    await get_runtime().notifier.notify("daily_summary", "Test notification", "This is a test from Aegis.")
    return {"ok": True}


# =============================================================================== settings
@api.get("/settings", tags=["settings"])
def settings_view(user: User = viewer):
    rt = get_runtime()
    s = rt.settings
    return {
        "market_data_provider": s.market_data_provider, "watchlist": s.watchlist, "primary_timeframe": s.primary_timeframe,
        "scan_interval_seconds": s.scan_interval_seconds, "trading_mode": s.trading_mode,
        "paper_starting_balance": s.paper_starting_balance, "approval_ttl_seconds": s.approval_ttl_seconds,
        "agent_timeout_seconds": s.agent_timeout_seconds,
        "news_feeds": s.news_rss_feeds, "economic_calendar_url_set": bool(s.economic_calendar_url),
        "secrets_configured": {  # booleans only — secrets never leave the server
            "x_bearer_token": bool(s.x_bearer_token), "anthropic": bool(s.anthropic_api_key), "openai": bool(s.openai_api_key),
            "gemini": bool(s.gemini_api_key), "local_llm": bool(s.local_llm_url), "fred": bool(s.fred_api_key),
            "whale_alert": bool(s.whale_alert_api_key), "telegram": bool(s.telegram_bot_token), "discord": bool(s.discord_webhook_url),
            "smtp": bool(s.smtp_host)},
        "llm_models": {"anthropic": s.anthropic_model, "openai": s.openai_model, "gemini": s.gemini_model, "local": s.local_llm_model},
        "ai_budget": {"daily_usd": s.ai_daily_budget_usd, "monthly_usd": s.ai_monthly_budget_usd},
        "token_unlocks": state.get_state("token_unlocks", {"items": []})["items"],
    }


class UnlockIn(BaseModel):
    asset: str = Field(pattern=r"^[A-Z0-9]{2,12}$")
    date: datetime
    pct_supply: float = Field(ge=0, le=100)
    source_url: str | None = Field(default=None, max_length=500)


@api.post("/settings/token-unlocks", tags=["settings"])
def add_unlock(body: UnlockIn, user: User = trader):
    items = state.get_state("token_unlocks", {"items": []})["items"]
    d = body.date if body.date.tzinfo else body.date.replace(tzinfo=UTC)
    items.append({"asset": body.asset, "date": d.isoformat(), "pct_supply": body.pct_supply, "source_url": body.source_url})
    state.set_state("token_unlocks", {"items": items[-200:]})
    return {"ok": True}


# =============================================================================== calendar feed (admin)
FOREXFACTORY_WEEKLY = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"


class CalendarUrlIn(BaseModel):
    url: str | None = Field(default=None, max_length=500)


@api.put("/settings/calendar-url", tags=["settings"])
async def set_calendar_url(body: CalendarUrlIn, user: User = admin):
    from app.security.sanitize import safe_url

    url = (body.url or "").strip() or None
    if url and (not safe_url(url) or not url.startswith("https://")):
        raise HTTPException(422, "calendar feed must be an https:// URL")
    rt = get_runtime()
    rt.calendar.url = url or rt.settings.economic_calendar_url
    state.set_state("calendar_url", {"url": url})
    state.audit("calendar.url", user.id, details={"url": url})
    res = await rt.calendar.refresh(force=True) if rt.calendar.url else {"configured": rt.calendar.configured}
    return {"url": rt.calendar.url, "refresh": res, "presets": {"forexfactory_weekly": FOREXFACTORY_WEEKLY}}


@api.post("/calendar/refresh", tags=["intelligence"])
async def calendar_refresh(user: User = trader):
    return await get_runtime().calendar.refresh(force=True)


# =============================================================================== validate all strategies (background job)
_jobs: dict[str, dict] = {}
_job_tasks: set = set()  # strong references so running jobs are not garbage-collected


class ValidateAllIn(BaseModel):
    symbol: str = Field(pattern=r"^[A-Z0-9]{3,20}$")
    timeframe: str = "1h"
    days: int = Field(1200, ge=30, le=1500)
    starting_capital: float = Field(10000, ge=50, le=10_000_000)
    fee_pct: float = Field(0.0, ge=0, le=1)
    spread_pct: float = Field(0.02, ge=0, le=1)
    slippage_pct: float = Field(0.02, ge=0, le=2)
    risk_per_trade_pct: float = Field(0.5, ge=0.05, le=1.0)
    min_reward_risk: float = Field(2.0, ge=1.5, le=5)
    agent_filters: bool = True


@api.post("/strategies/validate-all", tags=["backtesting"])
async def validate_all(body: ValidateAllIn, user: User = trader):
    return await start_validate_all(body, user)


async def start_validate_all(body: ValidateAllIn, user, on_done=None) -> dict:
    """Start the validate-all background job. ``on_done(job)`` is awaited when it finishes (used by Telegram)."""
    import asyncio

    from app.models import new_id
    from app.services.backtest import full_report

    if any(j["status"] == "running" for j in _jobs.values()):
        raise HTTPException(409, "a validation run is already in progress")
    cs, source = await _load_history(body.symbol, body.timeframe, body.days)
    job_id = new_id()
    keys = list(st.SPECS)
    job = {"id": job_id, "status": "running", "total": len(keys), "done": 0, "current": None, "results": [],
           "data_source": source, "bars": len(cs), "started_at": datetime.now(UTC).isoformat(), "error": None}
    _jobs.clear()
    _jobs[job_id] = job
    state.audit("strategy.validate_all", user.id, body.symbol, body.model_dump())

    async def run():
        from app.db import SessionLocal

        try:
            for key in keys:
                job["current"] = key
                bt = BacktestIn(strategy=key, symbol=body.symbol, timeframe=body.timeframe, days=body.days,
                                starting_capital=body.starting_capital, fee_pct=body.fee_pct, spread_pct=body.spread_pct,
                                slippage_pct=body.slippage_pct, risk_per_trade_pct=body.risk_per_trade_pct,
                                min_reward_risk=body.min_reward_risk, agent_filters=body.agent_filters)
                try:
                    report = await asyncio.to_thread(full_report, cs, _bt_config(bt), source)
                except ValueError as exc:
                    job["results"].append({"strategy": key, "status": "error", "error": str(exc)})
                    job["done"] += 1
                    continue
                with SessionLocal() as db:
                    _store_bt(db, user, bt, report, source)
                res = learning.record_validation(key, {**st.SPECS[key].defaults}, report, user.id)
                m, oos = report["metrics"], report["out_of_sample"]
                job["results"].append({"strategy": key, "name": st.SPECS[key].name, "status": res["status"], "version": res["version"],
                                       "checks": report["validation"]["checks"], "trades": m["trades"],
                                       "total_return_pct": m["total_return_pct"], "profit_factor": m["profit_factor"],
                                       "win_rate": m["win_rate"], "max_drawdown_pct": m["max_drawdown_pct"],
                                       "expectancy_r": m["expectancy_r"], "oos_profit_factor": oos["profit_factor"],
                                       "skipped": m.get("skipped_signals")})
                job["done"] += 1
            job["status"] = "done"
        except Exception as exc:  # noqa: BLE001 - surface the failure to the UI
            job["status"], job["error"] = "failed", f"{type(exc).__name__}: {exc}"[:500]
        job["current"] = None
        job["finished_at"] = datetime.now(UTC).isoformat()
        if on_done:
            try:
                await on_done(job)
            except Exception:  # noqa: BLE001 - a notification failure must not break the job record
                pass

    task = asyncio.create_task(run())
    _job_tasks.add(task)
    task.add_done_callback(_job_tasks.discard)
    return {"job_id": job_id, "total": len(keys), "bars": len(cs), "data_source": source}


@api.get("/strategies/validate-all/{job_id}", tags=["backtesting"])
def validate_all_status(job_id: str, user: User = viewer):
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(404, "job not found (it may have been replaced by a newer run or the server restarted)")
    return job


@api.get("/strategies/validate-all", tags=["backtesting"])
def validate_all_latest(user: User = viewer):
    return next(iter(_jobs.values()), None)
