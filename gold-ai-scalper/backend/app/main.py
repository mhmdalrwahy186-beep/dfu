"""FastAPI application entry point.

Run:  uvicorn app.main:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routers import admin, core, research, signals
from app.config import Settings, get_settings
from app.core.logs import setup_logging
from app.core.security import RateLimitMiddleware, SecurityHeadersMiddleware

log = logging.getLogger("gold.api")


def create_app(settings: Settings | None = None, container=None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if container is None:
            from app.services.container import Container

            app.state.container = Container(settings)
        else:
            app.state.container = container
        c = app.state.container
        if settings.run_engine and settings.environment != "test":
            await c.start()
        try:
            yield
        finally:
            if settings.run_engine and settings.environment != "test":
                await c.stop()

    app = FastAPI(title="GOLD AI SCALPER API", version="1.0.0", lifespan=lifespan,
                  description="XAUUSD scalping signal research platform. Analysis only — never executes trades.",
                  docs_url="/api/docs" if settings.environment != "production" else None,
                  redoc_url=None, openapi_url="/api/openapi.json" if settings.environment != "production" else None)
    if container is not None:
        app.state.container = container
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RateLimitMiddleware, per_minute=settings.rate_limit_per_minute, burst=settings.rate_limit_burst)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                       allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"])

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):  # never leak stack traces / secrets
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse({"detail": "internal error (logged)"}, status_code=500)

    for r in (core.router, signals.router, research.router, admin.router):
        app.include_router(r)
    return app


app = create_app()
