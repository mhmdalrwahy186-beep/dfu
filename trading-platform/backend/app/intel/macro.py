"""Macro data from FRED (St. Louis Fed) — requires a free FRED API key."""
from __future__ import annotations

from datetime import UTC, datetime

import httpx

from app.db import session_scope
from app.models import ApiUsage

SERIES = {"fed_funds": "FEDFUNDS", "cpi": "CPIAUCSL", "unemployment": "UNRATE", "real_gdp": "GDPC1"}


class MacroSource:
    def __init__(self, api_key: str | None, client: httpx.AsyncClient | None = None):
        self.api_key = api_key
        self._client = client
        self.data: dict | None = None
        self.last_success_at: datetime | None = None
        self.last_error: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def _series(self, client, sid: str, n: int = 14) -> list[float]:
        r = await client.get("https://api.stlouisfed.org/fred/series/observations", params={
            "series_id": sid, "api_key": self.api_key, "file_type": "json", "sort_order": "desc", "limit": n})
        r.raise_for_status()
        return [float(o["value"]) for o in r.json()["observations"] if o["value"] not in (".", "")]

    async def refresh(self) -> dict | None:
        if not self.api_key:
            return None
        client = self._client or httpx.AsyncClient(timeout=15)
        ok = False
        try:
            ff = await self._series(client, SERIES["fed_funds"])
            cpi = await self._series(client, SERIES["cpi"])
            un = await self._series(client, SERIES["unemployment"])
            cpi_yoy = (cpi[0] / cpi[12] - 1) * 100 if len(cpi) > 12 else None
            ff_trend = ff[0] - ff[3] if len(ff) > 3 else 0.0
            bias = "neutral"
            if ff_trend > 0.2 and (cpi_yoy or 0) > 3.5:
                bias = "risk_off"
            elif ff_trend < -0.2:
                bias = "risk_on"
            self.data = {"fed_funds_rate": ff[0], "fed_funds_3m_change": round(ff_trend, 3),
                         "cpi_yoy_pct": round(cpi_yoy, 2) if cpi_yoy is not None else None,
                         "unemployment_rate": un[0] if un else None, "bias": bias}
            self.last_success_at, self.last_error, ok = datetime.now(UTC), None, True
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"{type(exc).__name__}"[:200]
        finally:
            if self._client is None:
                await client.aclose()
        with session_scope() as s:
            s.add(ApiUsage(provider="fred", category="market", endpoint="observations", success=ok))
        return self.data
