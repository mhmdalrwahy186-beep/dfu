"""System monitoring: component health, resources, uptime, availability."""
from __future__ import annotations

import time
from datetime import datetime

import psutil

from app.core.db import Database, dumps, loads
from app.core.timeutils import iso, utcnow


class Monitor:
    def __init__(self, db: Database):
        self.db = db
        self.started = time.time()
        self.last_analysis: datetime | None = None
        self.last_signal: datetime | None = None
        self.last_decision: dict | None = None
        self.loop_errors: dict[str, str] = {}
        self._avail_day: str | None = None
        self._avail = {"checks": 0, "live_ok": 0, "open_checks": 0}

    def record_availability(self, market_open: bool, live_ok: bool) -> None:
        day = utcnow().date().isoformat()
        if day != self._avail_day:
            if self._avail_day:
                self._persist_availability()
            self._avail_day = day
            self._avail = {"checks": 0, "live_ok": 0, "open_checks": 0}
        self._avail["checks"] += 1
        if market_open:
            self._avail["open_checks"] += 1
            if live_ok:
                self._avail["live_ok"] += 1

    def _persist_availability(self) -> None:
        self.db.execute("INSERT INTO settings(key,value,updated_at,updated_by) VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE "
                        "SET value=excluded.value, updated_at=excluded.updated_at",
                        (f"availability:{self._avail_day}", dumps(self._avail), iso(utcnow()), "monitor"))

    def availability(self, days: list[str] | None = None) -> float | None:
        """Share of market-open checks with LIVE-eligible data."""
        if days is None:
            a = self._avail
            return a["live_ok"] / a["open_checks"] if a["open_checks"] else None
        tot = ok = 0
        for d in days:
            if d == self._avail_day:
                v = self._avail
            else:
                row = self.db.one("SELECT value FROM settings WHERE key=?", (f"availability:{d}",))
                v = loads(row["value"], {}) if row else {}
            tot += v.get("open_checks", 0)
            ok += v.get("live_ok", 0)
        return ok / tot if tot else None

    def resources(self) -> dict:
        p = psutil.Process()
        return {"cpu_pct": psutil.cpu_percent(interval=None), "mem_pct": psutil.virtual_memory().percent,
                "process_rss_mb": round(p.memory_info().rss / 1e6, 1), "disk_pct": psutil.disk_usage("/").percent,
                "uptime_s": round(time.time() - self.started)}

    def snapshot(self, components: dict) -> dict:
        problems = [k for k, v in components.items() if isinstance(v, dict) and v.get("ok") is False]
        return {"time": iso(utcnow()), "overall": "ok" if not problems else "degraded", "problems": problems,
                "resources": self.resources(), "components": components,
                "last_analysis": iso(self.last_analysis), "last_signal": iso(self.last_signal),
                "loop_errors": self.loop_errors, "availability_today": self.availability()}
