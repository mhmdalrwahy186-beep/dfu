"""Firebase integration: ID-token verification and a quota-guarded Firestore mirror.

Only dashboard-relevant, low-frequency data is mirrored (signals, signal
updates, reports, throttled market snapshots, high-impact news, settings,
system status). Ticks and candles stay local.

Quota guard: daily write/read counters (reset at midnight Pacific time, like
the Spark plan) stop mirroring before ``FIRESTORE_DAILY_WRITE_BUDGET`` is
reached; low-priority writes (snapshots) stop at 70 % of the budget.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.timeutils import utcnow

log = logging.getLogger("gold.firebase")
PACIFIC = ZoneInfo("America/Los_Angeles")

COLLECTIONS = ["users", "signals", "signal_updates", "market_snapshots", "news_articles", "news_sources",
               "economic_events", "strategies", "strategy_results", "backtests", "model_versions", "paper_trades",
               "daily_reports", "weekly_reports", "system_logs", "notification_logs", "settings", "audit_logs"]


def init_firebase(credentials_path: str, project_id: str = ""):
    """Initialise firebase_admin once. Returns the app or None if not configured."""
    if not credentials_path:
        return None
    try:
        import firebase_admin
        from firebase_admin import credentials
    except ImportError:
        log.warning("firebase-admin not installed")
        return None
    if firebase_admin._apps:
        return firebase_admin.get_app()
    cred = credentials.Certificate(credentials_path)
    opts = {"projectId": project_id} if project_id else None
    return firebase_admin.initialize_app(cred, opts)


def verify_id_token(token: str) -> dict:
    from firebase_admin import auth

    return auth.verify_id_token(token, check_revoked=True)


class QuotaGuard:
    def __init__(self, write_budget: int, read_budget: int):
        self.write_budget, self.read_budget = write_budget, read_budget
        self.writes = self.reads = 0
        self.day = self._day()
        self._lock = threading.Lock()
        self.blocked_writes = 0

    @staticmethod
    def _day(now: datetime | None = None) -> str:
        return (now or utcnow()).astimezone(PACIFIC).date().isoformat()

    def _roll(self) -> None:
        d = self._day()
        if d != self.day:
            self.day, self.writes, self.reads, self.blocked_writes = d, 0, 0, 0

    def allow_write(self, n: int = 1, priority: str = "normal") -> bool:
        with self._lock:
            self._roll()
            limit = self.write_budget * (0.7 if priority == "low" else 1.0)
            if self.writes + n > limit:
                self.blocked_writes += n
                return False
            self.writes += n
            return True

    def allow_read(self, n: int = 1) -> bool:
        with self._lock:
            self._roll()
            if self.reads + n > self.read_budget:
                return False
            self.reads += n
            return True

    def status(self) -> dict:
        self._roll()
        return {"day_pacific": self.day, "writes": self.writes, "write_budget": self.write_budget,
                "reads": self.reads, "read_budget": self.read_budget, "blocked_writes": self.blocked_writes,
                "write_pct": round(100 * self.writes / max(1, self.write_budget), 1)}


class FirestoreSync:
    def __init__(self, client, guard: QuotaGuard, enabled: bool = True):
        self.client = client  # google.cloud.firestore.Client (or a fake in tests)
        self.guard = guard
        self.enabled = enabled and client is not None
        self.errors = 0
        self.last_error: str | None = None
        self._last_snapshot: float | None = None  # monotonic() starts at boot, so never assume 0 is 'long ago'

    @classmethod
    def from_settings(cls, settings) -> "FirestoreSync":
        guard = QuotaGuard(settings.firestore_daily_write_budget, settings.firestore_daily_read_budget)
        client = None
        if settings.firestore_sync_enabled and init_firebase(settings.firebase_credentials_path, settings.firebase_project_id):
            from firebase_admin import firestore

            client = firestore.client()
        return cls(client, guard, settings.firestore_sync_enabled)

    def _set(self, collection: str, doc_id: str, data: dict, priority: str = "normal", merge: bool = True) -> bool:
        if not self.enabled or not self.guard.allow_write(1, priority):
            return False
        try:
            self.client.collection(collection).document(doc_id).set(_clean(data), merge=merge)
            return True
        except Exception as e:  # network / permission errors never stop the engine
            self.errors += 1
            self.last_error = f"{e.__class__.__name__}"
            log.warning("firestore write failed: %s", self.last_error)
            return False

    def signal(self, s: dict) -> bool:
        public = {k: v for k, v in s.items() if k not in ("features",)}
        return self._set("signals", s["id"], public)

    def signal_update(self, signal_id: str, update: dict) -> bool:
        return self._set("signal_updates", f"{signal_id}-{update.get('time', '')}".replace(":", ""), {"signal_id": signal_id, **update})

    def report(self, kind: str, r: dict) -> bool:
        col = "daily_reports" if kind == "daily" else "weekly_reports" if kind == "weekly" else "strategy_results"
        return self._set(col, r["id"], r)

    def snapshot(self, data: dict, min_interval_s: float = 60) -> bool:
        import time

        if self._last_snapshot is not None and time.monotonic() - self._last_snapshot < min_interval_s:
            return False
        self._last_snapshot = time.monotonic()
        return self._set("market_snapshots", "latest", data, priority="low")

    def news(self, item: dict) -> bool:
        if item.get("impact") != "high":
            return False
        return self._set("news_articles", item["id"], {k: item.get(k) for k in (
            "title", "url", "source_name", "published_at", "sentiment", "impact", "verified", "confirmations", "category",
            "summary")}, priority="low")

    def system(self, status: dict) -> bool:
        return self._set("settings", "system_status", status, priority="low")

    def status(self) -> dict:
        return {"enabled": self.enabled, "errors": self.errors, "last_error": self.last_error, "quota": self.guard.status()}


def _clean(d):
    """Firestore rejects some python types; convert recursively."""
    if isinstance(d, dict):
        return {str(k): _clean(v) for k, v in d.items()}
    if isinstance(d, (list, tuple)):
        return [_clean(v) for v in d]
    if hasattr(d, "item"):
        return d.item()
    if isinstance(d, datetime):
        return d.isoformat()
    return d
