"""AI usage management: provider routing, response caching, budget enforcement, usage logging."""
from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy import func, select

from app.db import session_scope
from app.llm.providers import LLMError, LLMProvider, build_providers
from app.models import ApiUsage


class LLMManager:
    def __init__(self, settings, providers: dict[str, LLMProvider] | None = None, cache_ttl: float = 3600):
        self.settings = settings
        self.providers = providers if providers is not None else build_providers(settings)
        self.cache_ttl = cache_ttl
        self._cache: dict[str, tuple[float, BaseModel]] = {}

    def available(self) -> list[str]:
        return list(self.providers)

    def spend(self) -> dict:
        now = datetime.now(UTC)
        day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
        month0 = day0.replace(day=1)
        with session_scope() as s:
            day = s.scalar(select(func.coalesce(func.sum(ApiUsage.cost_usd), 0.0)).where(
                ApiUsage.category == "ai", ApiUsage.created_at >= day0)) or 0.0
            month = s.scalar(select(func.coalesce(func.sum(ApiUsage.cost_usd), 0.0)).where(
                ApiUsage.category == "ai", ApiUsage.created_at >= month0)) or 0.0
        return {"day_usd": round(day, 4), "month_usd": round(month, 4),
                "daily_limit_usd": self.settings.ai_daily_budget_usd,
                "monthly_limit_usd": self.settings.ai_monthly_budget_usd}

    def budget_ok(self) -> bool:
        sp = self.spend()
        return sp["day_usd"] < sp["daily_limit_usd"] and sp["month_usd"] < sp["monthly_limit_usd"]

    async def complete_json(self, provider_name: str, system: str, user: str, schema: type[BaseModel],
                            purpose: str, max_tokens: int = 1500) -> BaseModel:
        provider = self.providers.get(provider_name)
        if not provider:
            raise LLMError(f"LLM provider '{provider_name}' is not configured")
        key = hashlib.sha256(f"{provider_name}|{provider.model}|{schema.__name__}|{system}|{user}".encode()).hexdigest()
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < self.cache_ttl:
            self._log(provider_name, purpose, 0, 0, 0.0, True, cached=True)
            return hit[1]
        if not self.budget_ok():
            raise LLMError("AI spending limit reached")
        try:
            result, usage = await provider.complete_json(system, user, schema, max_tokens)
        except LLMError:
            self._log(provider_name, purpose, 0, 0, 0.0, False)
            raise
        self._log(provider_name, purpose, usage.tokens_in, usage.tokens_out, usage.cost_usd, True)
        self._cache[key] = (time.monotonic(), result)
        return result

    @staticmethod
    def _log(provider, endpoint, tin, tout, cost, ok, cached=False):
        with session_scope() as s:
            s.add(ApiUsage(provider=provider, category="ai", endpoint=endpoint[:128], tokens_in=tin,
                           tokens_out=tout, cost_usd=cost, success=ok, cached=cached))
