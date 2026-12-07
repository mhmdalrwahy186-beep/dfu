"""Backtesting, paper trading, ML models, reports."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field

from app.api.deps import get_container, parse_dt
from app.backtest.engine import BacktestConfig
from app.core.security import current_principal, require_admin

router = APIRouter()


class BacktestRequest(BaseModel):
    provider: str = Field(..., min_length=2, max_length=60)
    start: str
    end: str
    initial_balance: float = Field(10000, gt=0, le=1e9)
    spread: float = Field(0.30, ge=0, le=10)
    latency_seconds: float = Field(2.0, ge=0, le=120)
    eval_timeframe: str = Field("M5", pattern="^(M1|M5|M15)$")
    news_mode: str = Field("neutral", pattern="^(neutral|unavailable)$")
    use_calendar_events: bool = True


@router.get("/api/datasets")
async def datasets(c=Depends(get_container), p=Depends(current_principal)):
    return {"datasets": c.store.datasets()}


@router.post("/api/backtests")
async def start_backtest(body: BacktestRequest, c=Depends(get_container), p=Depends(require_admin)):
    start, end = parse_dt(body.start, "start"), parse_dt(body.end, "end")
    if not start or not end or end <= start:
        raise HTTPException(422, "end must be after start")
    if not any(d["provider"] == body.provider and d["timeframe"] == "M1" for d in c.store.datasets()):
        raise HTTPException(422, "no M1 data stored for that provider (import CSV history first)")
    cfg = BacktestConfig(start=start, end=end, initial_balance=body.initial_balance, spread=body.spread,
                         latency_seconds=body.latency_seconds, eval_timeframe=body.eval_timeframe, news_mode=body.news_mode)
    jid = c.jobs.start_backtest(body.provider, cfg, p.label, body.use_calendar_events)
    return {"id": jid, "status": "running"}


@router.get("/api/backtests")
async def list_backtests(c=Depends(get_container), p=Depends(current_principal)):
    return {"items": c.jobs.list()}


@router.get("/api/backtests/{jid}")
async def get_backtest(jid: str, c=Depends(get_container), p=Depends(current_principal)):
    d = c.jobs.get(jid)
    if d is None:
        raise HTTPException(404, "backtest not found")
    return d


class WalkForwardRequest(BacktestRequest):
    folds: int = Field(4, ge=2, le=10)


@router.post("/api/backtests/walk-forward")
async def walk_forward(body: WalkForwardRequest, c=Depends(get_container), p=Depends(require_admin)):
    start, end = parse_dt(body.start, "start"), parse_dt(body.end, "end")
    cfg = BacktestConfig(start=start, end=end, initial_balance=body.initial_balance, spread=body.spread,
                         latency_seconds=body.latency_seconds, eval_timeframe=body.eval_timeframe, news_mode=body.news_mode)
    try:
        return await c.jobs.walk_forward(body.provider, cfg, body.folds)
    except ValueError as e:
        raise HTTPException(422, str(e))


# ------------------------------------------------------------------- paper
@router.get("/api/paper/account")
async def paper_account(c=Depends(get_container), p=Depends(current_principal)):
    return c.paper.account()


@router.get("/api/paper/trades")
async def paper_trades(status: str | None = Query(None, pattern="^(open|closed)$"), c=Depends(get_container),
                       p=Depends(current_principal)):
    return {"items": c.paper.trades(status=status)}


@router.get("/api/paper/performance")
async def paper_perf(c=Depends(get_container), p=Depends(current_principal)):
    return c.paper.performance()


class Note(BaseModel):
    note: str = Field(..., min_length=1, max_length=2000)


@router.post("/api/paper/trades/{tid}/notes")
async def paper_note(tid: str, body: Note, c=Depends(get_container), p=Depends(require_admin)):
    t = c.paper.add_note(tid, body.note, p.label)
    if t is None:
        raise HTTPException(404, "trade not found")
    return t


class PaperReset(BaseModel):
    initial_balance: float = Field(10000, gt=0, le=1e9)
    confirm: str


@router.post("/api/paper/reset")
async def paper_reset(body: PaperReset, c=Depends(get_container), p=Depends(require_admin)):
    if body.confirm != "RESET":
        raise HTTPException(422, 'type "RESET" to confirm')
    c.paper.reset("default", body.initial_balance)
    c.events.audit(p.label, "paper_reset", details={"balance": body.initial_balance})
    return c.paper.account()


# ---------------------------------------------------------------------- ML
@router.get("/api/ml/models")
async def models(c=Depends(get_container), p=Depends(current_principal)):
    ts = c.settings_store.get()
    items = c.registry.list()
    for m in items:
        m.pop("reference_quantiles", None)
    return {"items": items, "use_model": ts.ml.use_model, "champion": (c.registry.champion() or {}).get("version"),
            "baseline": "rule-based scoring is used until a validated model is promoted AND enabled"}


@router.post("/api/ml/train")
async def train(c=Depends(get_container), p=Depends(require_admin)):
    try:
        meta = await c.jobs.train_model(p.label)
    except ValueError as e:
        raise HTTPException(422, str(e))
    meta.pop("reference_quantiles", None)
    return meta


class Promote(BaseModel):
    force: bool = False
    confirm: str = ""


@router.post("/api/ml/models/{version}/promote")
async def promote(version: str, body: Promote, c=Depends(get_container), p=Depends(require_admin)):
    if body.force and body.confirm != "FORCE":
        raise HTTPException(422, 'forcing a model that failed validation requires confirm="FORCE"')
    try:
        meta = c.registry.promote(version, force=body.force)
    except KeyError:
        raise HTTPException(404, "model not found")
    except PermissionError as e:
        raise HTTPException(409, str(e))
    c.events.audit(p.label, "model_promoted", version, details={"forced": body.force})
    return {"version": meta["version"], "status": meta["status"]}


@router.post("/api/ml/rollback")
async def rollback(c=Depends(get_container), p=Depends(require_admin)):
    meta = c.registry.rollback()
    if meta is None:
        raise HTTPException(409, "no previous model to roll back to")
    c.events.audit(p.label, "model_rollback", meta["version"])
    return {"version": meta["version"], "status": meta["status"]}


@router.get("/api/ml/drift")
async def drift(c=Depends(get_container), p=Depends(current_principal)):
    sigs, _ = c.repo.list(limit=300)
    return c.registry.drift([s["features"] for s in sigs if s.get("features")])


# ----------------------------------------------------------------- reports
@router.get("/api/reports")
async def reports(kind: str | None = Query(None, pattern="^(daily|weekly|monthly)$"), c=Depends(get_container),
                  p=Depends(current_principal)):
    return {"items": c.reports.list(kind)}


class Generate(BaseModel):
    kind: str = Field("daily", pattern="^(daily|weekly|monthly)$")
    send_telegram: bool = False


@router.post("/api/reports/generate")
async def generate(body: Generate, c=Depends(get_container), p=Depends(require_admin)):
    from datetime import timedelta

    from app.core.timeutils import utcnow
    from app.reports.generator import period_bounds

    start, end, label = period_bounds(body.kind, utcnow())
    days = [(start + timedelta(days=i)).date().isoformat() for i in range((end - start).days)]
    r = c.reports.build(body.kind, start, end, label, c.monitor.availability(days))
    if body.send_telegram:
        await c.notifier.report(r)
    c.firestore.report(body.kind, r)
    return r


@router.get("/api/reports/{rid}.csv", response_class=PlainTextResponse)
async def report_csv(rid: str, c=Depends(get_container), p=Depends(current_principal)):
    from app.reports.generator import report_csv as to_csv

    r = c.reports.get(rid)
    if r is None:
        raise HTTPException(404, "report not found")
    return PlainTextResponse(to_csv(r), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename={rid}.csv"})


@router.get("/api/reports/{rid}.pdf")
async def report_pdf(rid: str, c=Depends(get_container), p=Depends(current_principal)):
    from app.reports.generator import report_pdf as to_pdf

    r = c.reports.get(rid)
    if r is None:
        raise HTTPException(404, "report not found")
    return Response(to_pdf(r), media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename={rid}.pdf"})
