"""Fear & Greed index (alternative.me public API) and optional on-chain whale data (Whale Alert)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx

from app.db import session_scope
from app.models import ApiUsage


class FearGreedSource:
    def __init__(self, url: str, client: httpx.AsyncClient | None = None):
        self.url = url
        self._client = client
        self.value: dict | None = None
        self.last_error: str | None = None

    async def refresh(self) -> dict | None:
        client = self._client or httpx.AsyncClient(timeout=10)
        ok = False
        try:
            r = await client.get(self.url, params={"limit": 1})
            r.raise_for_status()
            d = r.json()["data"][0]
            self.value = {"value": int(d["value"]), "classification": d["value_classification"],
                          "timestamp": datetime.fromtimestamp(int(d["timestamp"]), UTC), "retrieved_at": datetime.now(UTC)}
            self.last_error, ok = None, True
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"{type(exc).__name__}: {exc}"[:200]
        finally:
            if self._client is None:
                await client.aclose()
        with session_scope() as s:
            s.add(ApiUsage(provider="alternative.me", category="market", endpoint="fng", success=ok))
        return self.value

    def fresh_value(self, max_age_hours: int = 30) -> dict | None:
        if self.value and datetime.now(UTC) - self.value["retrieved_at"] < timedelta(hours=max_age_hours):
            return self.value
        return None


class WhaleAlertSource:
    """Verified large on-chain transfers (requires a Whale Alert API key)."""

    def __init__(self, api_key: str | None, client: httpx.AsyncClient | None = None, min_usd: int = 1_000_000):
        self.api_key = api_key
        self._client = client
        self.min_usd = min_usd
        self.transactions: list[dict] = []
        self.last_success_at: datetime | None = None
        self.last_error: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    async def refresh(self) -> list[dict]:
        if not self.api_key:
            return []
        start = int((datetime.now(UTC) - timedelta(hours=1)).timestamp())
        client = self._client or httpx.AsyncClient(timeout=15)
        ok = False
        try:
            r = await client.get("https://api.whale-alert.io/v1/transactions",
                                 params={"start": start, "min_value": self.min_usd}, headers={"X-WA-API-KEY": self.api_key})
            r.raise_for_status()
            txs = r.json().get("transactions", [])
            now = datetime.now(UTC)
            self.transactions = [t for t in self.transactions if now - t["ts"] < timedelta(hours=24)] + [{
                "symbol": str(t.get("symbol", "")).upper(), "amount_usd": float(t.get("amount_usd", 0)),
                "from_type": t.get("from", {}).get("owner_type"), "to_type": t.get("to", {}).get("owner_type"),
                "hash": t.get("hash"), "blockchain": t.get("blockchain"),
                "ts": datetime.fromtimestamp(int(t.get("timestamp", 0)), UTC)} for t in txs]
            self.last_success_at, self.last_error, ok = now, None, True
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"{type(exc).__name__}: {exc}"[:200]
        finally:
            if self._client is None:
                await client.aclose()
        with session_scope() as s:
            s.add(ApiUsage(provider="whale-alert", category="market", endpoint="transactions", success=ok))
        return self.transactions

    def flows(self, asset: str, hours: int = 6) -> dict:
        cutoff = datetime.now(UTC) - timedelta(hours=hours)
        rel = [t for t in self.transactions if t["symbol"] == asset and t["ts"] >= cutoff]
        inflow = sum(t["amount_usd"] for t in rel if t["to_type"] == "exchange" and t["from_type"] != "exchange")
        outflow = sum(t["amount_usd"] for t in rel if t["from_type"] == "exchange" and t["to_type"] != "exchange")
        stable_in = sum(t["amount_usd"] for t in self.transactions if t["symbol"] in ("USDT", "USDC")
                        and t["ts"] >= cutoff and t["to_type"] == "exchange")
        return {"exchange_inflow_usd": inflow, "exchange_outflow_usd": outflow, "stablecoin_exchange_inflow_usd": stable_in,
                "count": len(rel)}
