"""Signals, news, calendar, performance and risk calculator."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, HttpUrl

from app.api.deps import get_container, parse_dt
from app.core.security import current_principal, require_admin
from app.core.timeutils import iso, parse_iso, utcnow
from app.domain import Direction

router = APIRouter()


@router.get("/api/signals")
async def list_signals(limit: int = Query(25, ge=1, le=200), offset: int = Query(0, ge=0), status: str | None = None,
                       direction: str | None = Query(None, pattern="^(BUY|SELL)$"), strategy: str | None = None,
                       start: str | None = None, end: str | None = None, c=Depends(get_container),
                       p=Depends(current_principal)):
    items, total = c.repo.list(limit, offset, status, direction, strategy, parse_dt(start), parse_dt(end))
    for s in items:
        s.pop("features", None)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/api/signals/active")
async def active_signals(c=Depends(get_container), p=Depends(current_principal)):
    items = c.repo.open_signals()
    for s in items:
        s.pop("features", None)
    return {"items": items}


@router.get("/api/signals/export.csv", response_class=PlainTextResponse)
async def export_signals(start: str | None = None, end: str | None = None, c=Depends(get_container),
                         p=Depends(current_principal)):
    from app.reports.generator import signals_csv

    items, _ = c.repo.list(500, 0, start=parse_dt(start), end=parse_dt(end))
    return PlainTextResponse(signals_csv(items), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=signals.csv"})


@router.get("/api/signals/{sid}")
async def get_signal(sid: str, c=Depends(get_container), p=Depends(current_principal)):
    s = c.repo.get(sid)
    if s is None:
        raise HTTPException(404, "signal not found")
    s.pop("features", None)
    return {"signal": s, "updates": c.repo.updates(sid)}


class CancelBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=200)


@router.post("/api/signals/{sid}/cancel")
async def cancel_signal(sid: str, body: CancelBody, c=Depends(get_container), p=Depends(require_admin)):
    s = await c.cancel_signal(sid, body.reason, p.label)
    if s is None:
        raise HTTPException(404, "signal not found")
    return {"signal": s}


# -------------------------------------------------------------------- news
@router.get("/api/news")
async def news(limit: int = Query(30, le=200), offset: int = Query(0, ge=0), impact: str | None = None,
               category: str | None = None, sentiment: str | None = None, official: bool = False, verified: bool = False,
               c=Depends(get_container), p=Depends(current_principal)):
    items, total = c.news.list_items(limit, offset, {"impact": impact, "category": category, "sentiment": sentiment,
                                                     "official": official, "verified": verified})
    return {"items": items, "total": total,
            "note": "Headlines and short excerpts only, with links to the original publishers. Summaries are extractive."}


@router.get("/api/news/sources")
async def news_sources(c=Depends(get_container), p=Depends(current_principal)):
    from app.news.sources import registry

    return {"sources": registry(), "adapters": c.news.status()["adapters"]}


@router.get("/api/news/sentiment")
async def news_sentiment(c=Depends(get_container), p=Depends(current_principal)):
    items = c.news.recent_items(hours=24)
    dist: dict[str, int] = {}
    for it in items:
        dist[it.sentiment] = dist.get(it.sentiment, 0) + 1
    buy, sell = c.news.view(Direction.BUY), c.news.view(Direction.SELL)
    timeline = sorted(({"time": iso(it.published_at or it.fetched_at), "score": it.sentiment_score, "impact": it.impact,
                        "title": it.title} for it in items), key=lambda x: x["time"])
    return {"distribution_24h": dist, "view_buy": buy.__dict__, "view_sell": sell.__dict__, "timeline": timeline[-200:],
            "method": "Rule-based gold-specific interpretation with source reliability, recency and verification weighting."}


@router.get("/api/news/impact")
async def news_impact(days: int = Query(30, le=365), c=Depends(get_container), p=Depends(current_principal)):
    from app.news.impact import news_impact as impact

    items, _ = c.news.list_items(limit=200)
    prov = c.data.active.name if c.data.active else None
    if prov is None:
        return {"groups": [], "n": 0, "note": "no market data provider"}
    m5 = c.store.load_candles(prov, c.data.symbol, "M5", start=utcnow() - timedelta(days=days))
    return impact(items, m5)


@router.get("/api/calendar")
async def calendar(days_back: int = Query(2, le=30), days_ahead: int = Query(7, le=60), c=Depends(get_container),
                   p=Depends(current_principal)):
    now = utcnow()
    evs = c.news.events(now - timedelta(days=days_back), now + timedelta(days=days_ahead))
    ts = c.settings_store.get()
    active, reason = c.news.blackout(now, ts.news)
    return {"events": [e.to_dict() for e in evs], "calendar_ok": c.news.calendar_ok(now, ts.news),
            "blackout": {"active": active, "reason": reason}, "server_time": iso(now)}


class ManualEvent(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    country: str = Field("US", min_length=2, max_length=4)
    scheduled_at: str
    impact: str = Field("high", pattern="^(high|medium|low)$")
    source_url: HttpUrl
    previous: str | None = Field(None, max_length=20)
    forecast: str | None = Field(None, max_length=20)
    actual: str | None = Field(None, max_length=20)


@router.post("/api/calendar/events")
async def add_event(ev: ManualEvent, c=Depends(get_container), p=Depends(require_admin)):
    from app.news.events import enrich_event
    from app.news.models import EconomicEvent

    t = parse_iso(ev.scheduled_at)
    if t is None:
        raise HTTPException(422, "scheduled_at must be ISO-8601 with timezone")
    e = enrich_event(EconomicEvent(ev.name, ev.country.upper(), t, ev.impact, f"manual:{p.label}", str(ev.source_url),
                                   previous=ev.previous, forecast=ev.forecast, actual=ev.actual,
                                   source_reliability=0.8, verification="manual"))
    c.news.upsert_events([e])
    c.events.audit(p.label, "calendar_event_added", e.id, details={"name": ev.name})
    return e.to_dict()


# ------------------------------------------------------------- performance
@router.get("/api/performance")
async def performance(days: int = Query(30, ge=1, le=365), c=Depends(get_container), p=Depends(current_principal)):
    from app.backtest.metrics import compute_metrics

    items, _ = c.repo.list(500, 0, start=utcnow() - timedelta(days=days))
    filled = [s for s in items if s.get("fill_price") is not None and s.get("closed_at")]
    ts = c.settings_store.get()
    m = compute_metrics(filled, c.settings.paper_initial_balance, ts.risk.risk_per_trade_pct,
                        sum(1 for s in items if s.get("fill_price") is None and s["status"] in ("expired", "invalidated", "cancelled")))
    return {"metrics": m, "signals": len(items), "days": days,
            "label": "engine signals — paper mode" if not c.notifier.production else "engine signals — production",
            "separation": "Backtest, paper-trading and user-reported live results are reported separately."}


class RiskCalc(BaseModel):
    balance: float = Field(..., gt=0, le=1e9)
    risk_pct: float = Field(..., gt=0, le=10)
    entry: float = Field(..., gt=0)
    stop_loss: float = Field(..., gt=0)
    spread: float = Field(0.3, ge=0, le=20)
    contract_size: float | None = Field(None, gt=0)
    commission_per_lot: float | None = Field(None, ge=0)
    take_profit: float | None = Field(None, gt=0)


@router.post("/api/risk/calculate")
async def risk_calc(body: RiskCalc, c=Depends(get_container), p=Depends(current_principal)):
    from app.signals.risk import position_size

    rs = c.settings_store.get().risk
    over = {}
    if body.contract_size:
        over["contract_size"] = body.contract_size
    if body.commission_per_lot is not None:
        over["commission_per_lot_round_turn"] = body.commission_per_lot
    rs = rs.model_copy(update=over)
    if body.entry == body.stop_loss:
        raise HTTPException(422, "stop loss must differ from entry")
    res = position_size(body.balance, body.risk_pct, body.entry, body.stop_loss, rs, body.spread)
    if body.take_profit:
        risk = abs(body.entry - body.stop_loss)
        reward = abs(body.take_profit - body.entry)
        cost = body.spread + 2 * rs.slippage_points + rs.commission_per_lot_round_turn / rs.contract_size
        res["rr_gross"] = round(reward / risk, 2)
        res["rr_net"] = round((reward - cost) / (risk + cost), 2)
    return res
