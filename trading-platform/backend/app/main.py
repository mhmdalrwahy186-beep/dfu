"""FastAPI application entry point."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import runtime as runtime_mod
from app.api.auth_routes import router as auth_router
from app.api.mt5_routes import router as mt5_router
from app.api.routes import api
from app.api.ws import router as ws_router
from app.config import get_settings
from app.db import create_all, init_engine
from app.security.ratelimit import RateLimitMiddleware, SecurityHeadersMiddleware
from app.seed import seed

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("aegis")


def create_app(provider=None, llm=None, start_runtime: bool = True) -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        problems = settings.validate_for_production()
        if problems:
            raise RuntimeError("Insecure production configuration: " + "; ".join(problems))
        init_engine(settings.database_url)
        if settings.database_url.startswith("sqlite") or settings.environment != "production":
            create_all()  # production uses Alembic migrations (see docs/DEPLOYMENT.md)
        seed(settings)
        rt = runtime_mod.Runtime(settings, provider=provider, llm=llm)
        runtime_mod.runtime = rt
        if start_runtime:
            await rt.start()
        log.info("Aegis started: provider=%s mode=%s", settings.market_data_provider, settings.trading_mode)
        yield
        await rt.stop()

    app = FastAPI(title="Aegis Consensus Trading API", version="1.0.0", lifespan=lifespan,
                  description="Multi-agent AI trading platform with strict unanimous consensus. Paper trading by default.")
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RateLimitMiddleware, per_minute=settings.rate_limit_per_minute,
                       login_per_minute=settings.login_rate_limit_per_minute)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["content-type", "x-csrf-token", "x-bridge-token"])

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        return JSONResponse({"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]}, status_code=422)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        log.exception("unhandled error")
        return JSONResponse({"detail": "internal server error"}, status_code=500)

    app.include_router(auth_router)
    app.include_router(api)
    app.include_router(mt5_router)
    app.include_router(ws_router)
    return app


app = create_app()
