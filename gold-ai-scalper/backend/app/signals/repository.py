"""Signal persistence (SQLite) + daily risk statistics."""
from __future__ import annotations

from datetime import datetime, timedelta

from app.core.db import Database, dumps, loads
from app.core.timeutils import MUSCAT, ensure_utc, iso, utcnow
from app.domain import SignalStatus
from app.signals.lifecycle import Update, outcome

OPEN_STATUSES = (SignalStatus.READY.value, SignalStatus.ACTIVE.value, SignalStatus.TP1.value, SignalStatus.TP2.value)


class SignalRepository:
    def __init__(self, db: Database):
        self.db = db

    def save(self, s: dict) -> None:
        self.db.execute(
            "INSERT INTO signals(id,created_at,updated_at,status,direction,score,strategy,session,data_class,provider,origin,data) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at, "
            "status=excluded.status, score=excluded.score, data=excluded.data",
            (s["id"], s["created_at"], iso(utcnow()), s["status"], s["direction"], s["score"], s["strategy"],
             s.get("session"), s.get("data_class", "live"), s.get("provider"), s.get("origin", "engine"), dumps(s)),
        )

    def add_update(self, u: Update, time: datetime | None = None) -> None:
        self.db.execute("INSERT INTO signal_updates(signal_id,time,status,price,note) VALUES(?,?,?,?,?)",
                        (u.signal_id, iso(time or utcnow()), u.status, u.price, f"{u.event}: {u.note}"))

    def get(self, sid: str) -> dict | None:
        row = self.db.one("SELECT data FROM signals WHERE id=?", (sid,))
        return loads(row["data"]) if row else None

    def updates(self, sid: str) -> list[dict]:
        return self.db.query("SELECT time,status,price,note FROM signal_updates WHERE signal_id=? ORDER BY id", (sid,))

    def open_signals(self, origin: str = "engine") -> list[dict]:
        q = ",".join("?" * len(OPEN_STATUSES))
        rows = self.db.query(f"SELECT data FROM signals WHERE status IN ({q}) AND origin=? ORDER BY created_at",
                             (*OPEN_STATUSES, origin))
        return [loads(r["data"]) for r in rows]

    def list(self, limit: int = 50, offset: int = 0, status: str | None = None, direction: str | None = None,
             strategy: str | None = None, start: datetime | None = None, end: datetime | None = None,
             origin: str | None = "engine") -> tuple[list[dict], int]:
        where, params = [], []
        if status:
            if status == "open":
                where.append(f"status IN ({','.join('?' * len(OPEN_STATUSES))})")
                params += list(OPEN_STATUSES)
            else:
                where.append("status=?")
                params.append(status)
        for col, val in (("direction", direction), ("strategy", strategy), ("origin", origin)):
            if val:
                where.append(f"{col}=?")
                params.append(val)
        if start:
            where.append("created_at>=?")
            params.append(iso(start))
        if end:
            where.append("created_at<?")
            params.append(iso(end))
        w = (" WHERE " + " AND ".join(where)) if where else ""
        total = self.db.one(f"SELECT COUNT(*) n FROM signals{w}", params)["n"]
        rows = self.db.query(f"SELECT data FROM signals{w} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                             (*params, min(limit, 500), offset))
        return [loads(r["data"]) for r in rows], total

    def recent(self, minutes: int = 600, origin: str = "engine") -> list[dict]:
        since = iso(utcnow() - timedelta(minutes=minutes))
        rows = self.db.query("SELECT data FROM signals WHERE created_at>=? AND origin=? ORDER BY created_at DESC",
                             (since, origin))
        return [loads(r["data"]) for r in rows]

    def day_stats(self, now: datetime, risk_per_trade_pct: float, origin: str = "engine") -> dict:
        """Counters for the trading day in Oman time (signals today, risk budget, loss streak)."""
        local = ensure_utc(now).astimezone(MUSCAT)
        day_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        rows = self.db.query("SELECT data FROM signals WHERE created_at>=? AND origin=? ORDER BY created_at",
                             (iso(day_start), origin))
        sigs = [loads(r["data"]) for r in rows]
        risk_used = 0.0
        for s in sigs:
            # risk is consumed by open signals and by any signal that was filled
            if s.get("fill_price") is not None or not SignalStatus(s["status"]).is_terminal:
                risk_used += s.get("recommended_risk", {}).get("risk_per_trade_pct", risk_per_trade_pct)
        closed = self.db.query(
            "SELECT data FROM signals WHERE origin=? AND status IN (?,?,?,?,?) ORDER BY updated_at DESC LIMIT 20",
            (origin, SignalStatus.STOP_LOSS.value, SignalStatus.TP3.value, SignalStatus.EXPIRED.value,
             SignalStatus.CANCELLED.value, SignalStatus.INVALIDATED.value))
        streak, last_loss = 0, None
        for r in closed:
            s = loads(r["data"])
            o = outcome(s)
            if o == "not_triggered":
                continue
            if o == "loss":
                streak += 1
                if last_loss is None:
                    last_loss = s.get("closed_at")
            else:
                break
        return {"signals_today": len(sigs), "risk_used_pct": round(risk_used, 3), "consecutive_losses": streak,
                "last_loss_at": datetime.fromisoformat(last_loss) if last_loss else None}
