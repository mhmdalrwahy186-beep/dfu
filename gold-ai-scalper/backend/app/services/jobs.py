"""Background research jobs (backtests, walk-forward, model training)."""
from __future__ import annotations

import asyncio
import json
import secrets
from datetime import datetime
from pathlib import Path

from app.backtest.engine import BacktestConfig, Backtester, walk_forward
from app.core.db import dumps, loads
from app.core.timeutils import iso, parse_iso, utcnow


class JobManager:
    def __init__(self, container):
        self.c = container
        self.progress: dict[str, float] = {}
        self.running: dict[str, asyncio.Task] = {}

    def _dir(self) -> Path:
        return self.c.backtests_dir

    def start_backtest(self, provider: str, cfg: BacktestConfig, actor: str, use_events: bool = True) -> str:
        jid = f"BT-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
        self.c.db.execute("INSERT INTO backtests(id,created_at,status,config,metrics,error) VALUES(?,?,?,?,?,?)",
                          (jid, iso(utcnow()), "running", dumps(cfg.to_dict() | {"provider": provider, "actor": actor}), None, None))
        self.progress[jid] = 0.0
        self.running[jid] = asyncio.get_event_loop().create_task(self._run_backtest(jid, provider, cfg, use_events))
        self.c.events.audit(actor, "backtest_started", jid, details={"provider": provider})
        return jid

    async def _run_backtest(self, jid: str, provider: str, cfg: BacktestConfig, use_events: bool) -> None:
        try:
            m1 = self.c.store.load_candles(provider, self.c.data.symbol, "M1", start=None, end=cfg.end)
            ticks = None
            if cfg.start and cfg.end:
                ticks = self.c.store.load_ticks(provider, self.c.data.symbol, cfg.start, cfg.end)
                if ticks.empty:
                    ticks = None
            events = None
            if use_events and cfg.start:
                events = self.c.news.events(cfg.start, cfg.end or utcnow()) or None
            bt = Backtester(self.c.settings_store.get(), self.c.hours)
            res = await asyncio.to_thread(bt.run, m1, cfg, events, ticks,
                                          lambda p: self.progress.__setitem__(jid, round(p, 3)), f"{provider} (historical)")
            res.id = jid
            (self._dir() / f"{jid}.json").write_text(json.dumps(res.to_dict() | {"candidates": res.candidates}, default=str))
            metrics = {k: v for k, v in res.metrics.items() if k != "equity_curve"}
            self.c.db.execute("UPDATE backtests SET status=?, metrics=? WHERE id=?", ("done", dumps(metrics), jid))
        except Exception as e:
            self.c.db.execute("UPDATE backtests SET status=?, error=? WHERE id=?", ("failed", f"{e.__class__.__name__}: {e}"[:500], jid))
        finally:
            self.progress[jid] = 1.0
            self.running.pop(jid, None)

    def list(self) -> list[dict]:
        rows = self.c.db.query("SELECT * FROM backtests ORDER BY created_at DESC LIMIT 100")
        out = []
        for r in rows:
            out.append({"id": r["id"], "created_at": r["created_at"], "status": r["status"], "config": loads(r["config"], {}),
                        "metrics": loads(r["metrics"], None), "error": r["error"], "progress": self.progress.get(r["id"])})
        return out

    def get(self, jid: str) -> dict | None:
        p = self._dir() / f"{jid}.json"
        if not p.exists():
            row = self.c.db.one("SELECT * FROM backtests WHERE id=?", (jid,))
            return None if row is None else {"id": jid, "status": row["status"], "error": row["error"],
                                             "progress": self.progress.get(jid)}
        d = json.loads(p.read_text())
        d.pop("candidates", None)
        d["status"] = "done"
        return d

    def all_candidates(self) -> list[dict]:
        out = []
        for p in sorted(self._dir().glob("BT-*.json")):
            try:
                out += json.loads(p.read_text()).get("candidates", [])
            except (OSError, ValueError):
                continue
        seen, uniq = set(), []
        for c in out:
            k = c.get("setup_key")
            if k in seen:
                continue
            seen.add(k)
            uniq.append(c)
        return uniq

    async def walk_forward(self, provider: str, cfg: BacktestConfig, folds: int) -> dict:
        m1 = self.c.store.load_candles(provider, self.c.data.symbol, "M1", end=cfg.end)
        bt = Backtester(self.c.settings_store.get(), self.c.hours)
        return await asyncio.to_thread(walk_forward, bt, m1, cfg, folds)

    async def train_model(self, actor: str) -> dict:
        rows = self.all_candidates()
        closed_live, _ = self.c.repo.list(limit=500, origin="engine")
        rows += [s for s in closed_live if s.get("features")]
        ts = self.c.settings_store.get()
        meta = await asyncio.to_thread(self.c.registry.train, rows, 5, ts.ml.min_probability, ts.thresholds.strong)
        self.c.events.audit(actor, "model_trained", meta["version"], details={"gates_passed": meta["gates_passed"]})
        return meta
