"""Service container + background orchestration (the "engine").

Loops (all independent; one failing never stops the others):
* market   — poll quotes (1 s), validate, store ticks, advance open signals,
             sync candles, run analysis on every newly closed M1 bar
* news     — poll due news / calendar adapters (60 s)
* cross    — refresh cross-market data and correlations (15 min)
* reports  — daily / weekly / monthly reports at the configured Oman time
* health   — monitoring snapshot, Firestore mirror, Telegram check (30 s)
* upkeep   — retention pruning (hourly)
* telegram — long polling for bot commands
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from app.analysis.indicators import atr as atr_fn
from app.analysis.mtf import build_analysis
from app.config import Settings
from app.core.db import Database, dumps
from app.core.logs import EventLog
from app.core.security import Authenticator
from app.core.timeutils import MUSCAT, ensure_utc, iso, utcnow
from app.core.trading_settings import SettingsStore
from app.crossmarket import CrossMarketEngine
from app.data.manager import DataManager
from app.data.providers.base import MarketDataProvider
from app.data.storage import MarketStore
from app.domain import DataClass, Direction, Tick
from app.firebase.sync import FirestoreSync
from app.market_hours import GoldMarketHours
from app.ml.registry import ModelRegistry
from app.monitoring.health import Monitor
from app.news.engine import NewsEngine
from app.paper.engine import PaperTrader
from app.reports.generator import ReportGenerator, period_bounds
from app.services.notifier import Notifier
from app.signals import lifecycle
from app.signals.engine import EngineContext, SignalEngine
from app.signals.repository import SignalRepository

log = logging.getLogger("gold.engine")


def secret(v) -> str | None:
    return v.get_secret_value() if v is not None else None


def build_providers(s: Settings) -> list[MarketDataProvider]:
    from app.data.providers.mt5 import MT5Provider
    from app.data.providers.mt5_bridge import MT5BridgeProvider
    from app.data.providers.oanda import OandaProvider
    from app.data.providers.reference import AlphaVantageProvider, FinnhubProvider, TwelveDataProvider

    factory = {
        "mt5": lambda: MT5Provider(s.mt5_login, secret(s.mt5_password), s.mt5_server, s.mt5_terminal_path,
                                   s.mt5_symbol_override, s.mt5_server_utc_offset_hours),
        "mt5_bridge": lambda: MT5BridgeProvider(s.mt5_bridge_url, secret(s.mt5_bridge_token)),
        "oanda": lambda: OandaProvider(secret(s.oanda_api_token), s.oanda_account_id, s.oanda_environment),
        "twelvedata": lambda: TwelveDataProvider(secret(s.twelvedata_api_key)),
        "alphavantage": lambda: AlphaVantageProvider(secret(s.alphavantage_api_key)),
        "finnhub": lambda: FinnhubProvider(secret(s.finnhub_api_key)),
    }
    out = []
    for name in s.provider_order:
        if name in factory:
            p = factory[name]()
            if s.free_mode and p.capabilities.paid:
                continue
            out.append(p)
    return out


def build_news(s: Settings, db: Database) -> NewsEngine:
    from app.news.adapters.calendars import FredActuals, FredReleaseCalendar, ForexFactoryCalendar, ICSCalendar
    from app.news.adapters.feeds import (AlphaVantageNewsAdapter, FinnhubNewsAdapter, GDELTAdapter, MarketauxAdapter,
                                         NewsAPIAdapter, RSSAdapter)
    from app.news.adapters.base import make_client
    from app.news.sources import SOURCES

    client = make_client()
    news = []
    for src in SOURCES:
        if src.access == "rss" and src.enabled:
            for url in src.feeds:
                news.append(RSSAdapter(src, url, client))
    if s.enable_gdelt:
        news.append(GDELTAdapter(client))
    news.append(AlphaVantageNewsAdapter(secret(s.alphavantage_api_key), client))
    news.append(FinnhubNewsAdapter(secret(s.finnhub_api_key), client))
    if s.environment == "development":  # NewsAPI free plan is development-only
        news.append(NewsAPIAdapter(secret(s.newsapi_key), client))
    news.append(MarketauxAdapter(secret(s.marketaux_api_key), client))
    cal = [FredReleaseCalendar(secret(s.fred_api_key), client)]
    if s.enable_forexfactory_calendar:
        cal.append(ForexFactoryCalendar(client))
    for i, url in enumerate(s.calendar_ics_urls):
        cal.append(ICSCalendar(url, key=f"ics{i}", client=client))
    finbert = None
    if s.enable_finbert:
        from app.news.finbert import load_finbert

        finbert = load_finbert()
    return NewsEngine(db, news, cal, FredActuals(secret(s.fred_api_key), client), finbert)


class WSHub:
    def __init__(self) -> None:
        self.clients: set = set()

    async def broadcast(self, kind: str, data) -> None:
        if not self.clients:
            return
        msg = json.dumps({"type": kind, "data": data}, default=str)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


class Container:
    def __init__(self, settings: Settings, db: Database | None = None, store: MarketStore | None = None,
                 providers: list[MarketDataProvider] | None = None, news: NewsEngine | None = None,
                 telegram=None, firestore: FirestoreSync | None = None, cross: CrossMarketEngine | None = None):
        s = settings
        self.settings = s
        self.db = db or Database(s.sqlite_path)
        self.store = store or MarketStore(s.market_db_path)
        self.hours = GoldMarketHours()
        self.settings_store = SettingsStore(self.db)
        self.events = EventLog(self.db)
        self.repo = SignalRepository(self.db)
        self.paper = PaperTrader(self.db, s.paper_initial_balance)
        ts = self.settings_store.get()
        self.reports = ReportGenerator(self.db, self.repo, ts.risk.risk_per_trade_pct, s.paper_initial_balance)
        self.monitor = Monitor(self.db)
        self.registry = ModelRegistry(s.models_dir)
        self.engine = SignalEngine()
        self.data = DataManager(providers if providers is not None else build_providers(s), self.store, self.hours,
                                max_tick_age=ts.risk.max_tick_age_seconds)
        self.news = news if news is not None else build_news(s, self.db)
        self.cross = cross or CrossMarketEngine(secret(s.fred_api_key), mt5_fetch=self._mt5_symbol_fetch)
        if telegram is None and s.telegram_enabled and s.telegram_bot_token:
            from app.telegram.bot import TelegramBot

            telegram = TelegramBot(secret(s.telegram_bot_token), s.telegram_admin_ids, self.db)
        self.telegram = telegram
        self.firestore = firestore or FirestoreSync.from_settings(s)
        self.notifier = Notifier(self.telegram, s, self.settings_store, self.db)
        self.auth = Authenticator(s, self.db, on_new_login=self._login_alert)
        self.hub = WSHub()
        self.latest_analysis: dict | None = None
        self.latest_decision: dict | None = None
        self._last_m1_bar: pd.Timestamp | None = None
        self._tick_buffer: list[Tick] = []
        self._last_flush = utcnow()
        self._market_open_state: bool | None = None
        self._last_broadcast = 0.0
        self._report_sent: set[str] = set()
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task] = []
        self._analysis_lock = asyncio.Lock()
        self.data.on_event(self._on_data_event)
        self.news.listeners.append(self._on_news_item)
        self.backtests_dir = s.data_dir / "backtests"
        self.backtests_dir.mkdir(parents=True, exist_ok=True)
        from app.services.jobs import JobManager

        self.jobs = JobManager(self)

    # --------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self.events.system("info", "engine", f"starting (mode={self.settings.app_mode}, free_mode={self.settings.free_mode})")
        await self.data.start()
        self._stop.clear()
        loops = [self._market_loop, self._news_loop, self._cross_loop, self._report_loop, self._health_loop, self._upkeep_loop]
        self._tasks = [asyncio.create_task(self._guard(f.__name__, f)) for f in loops]
        if self.telegram is not None:
            self._tasks.append(asyncio.create_task(self.telegram.poll_forever(self.handle_command, self._stop)))
            await self.notifier.admin("GOLD AI SCALPER engine started (paper mode)" if not self.notifier.production
                                      else "GOLD AI SCALPER engine started (production notifications ON)")

    async def stop(self) -> None:
        self._stop.set()
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._flush_ticks(force=True)
        for p in self.data.providers:
            try:
                await p.disconnect()
            except Exception:
                pass

    async def _guard(self, name: str, fn) -> None:
        """Run a loop forever; log and restart after unexpected errors (automatic recovery)."""
        backoff = 1
        while not self._stop.is_set():
            try:
                await fn()
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.monitor.loop_errors[name] = f"{iso(utcnow())} {e.__class__.__name__}: {str(e)[:200]}"
                self.events.system("error", name, f"loop crashed, restarting: {e.__class__.__name__}: {e}")
                await asyncio.sleep(min(backoff, 60))
                backoff *= 2

    async def _sleep(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    # ------------------------------------------------------------ market
    async def _market_loop(self) -> None:
        last_sync = utcnow() - timedelta(minutes=5)
        while not self._stop.is_set():
            tick = await self.data.poll_tick()
            now = utcnow()
            q = self.data.quality
            self.monitor.record_availability(q.market_open, q.live_ok)
            await self._market_open_close(q.market_open)
            if tick is not None:
                self._tick_buffer.append(tick)
                self._flush_ticks()
                if tick.data_class == DataClass.LIVE:
                    await self.track_signals(tick, now)
                if (now.timestamp() - self._last_broadcast) >= 1:
                    self._last_broadcast = now.timestamp()
                    await self.hub.broadcast("tick", tick.to_dict() | {"quality": q.to_dict()})
            if (now - last_sync).total_seconds() >= 10:
                last_sync = now
                await self.data.sync_candles()
                await self._maybe_analyse(now)
            await self._sleep(1.0)

    def _flush_ticks(self, force: bool = False) -> None:
        if self._tick_buffer and (force or (utcnow() - self._last_flush).total_seconds() >= 10):
            self.store.append_ticks(self._tick_buffer)
            self._tick_buffer = []
            self._last_flush = utcnow()

    async def _market_open_close(self, is_open: bool) -> None:
        if self._market_open_state is None:
            self._market_open_state = is_open
            return
        if is_open != self._market_open_state:
            self._market_open_state = is_open
            await self.notifier.market("🔔 <b>Gold market open</b>" if is_open else "🔕 <b>Gold market closed</b>")

    async def _maybe_analyse(self, now: datetime) -> None:
        p = self.data.active
        if p is None:
            return
        last = self.store.load_candles(p.name, self.data.symbol, "M1", limit=2)
        if last.empty:
            return
        closed = last[last.index + pd.Timedelta(minutes=1) <= pd.Timestamp(now)]
        if closed.empty:
            return
        bar = closed.index[-1]
        if self._last_m1_bar is not None and bar <= self._last_m1_bar:
            return
        self._last_m1_bar = bar
        await self.run_analysis(now)

    async def run_analysis(self, now: datetime | None = None) -> dict:
        async with self._analysis_lock:
            now = ensure_utc(now or utcnow())
            frames = self.data.frames(now)
            tick = self.data.last_good_tick
            price = tick.bid if tick else None
            ma = None
            if frames and frames.get("M5") is not None and len(frames["M5"]) >= 30:
                ma = await asyncio.to_thread(build_analysis, frames, now, price)
            ts = self.settings_store.get()
            stats = self.repo.day_stats(now, ts.risk.risk_per_trade_pct)
            q = self.data.quality
            m1 = frames.get("M1") if frames else None
            blackout = self.news.blackout(now, ts.news, atr_fn(m1, 14) if m1 is not None and len(m1) > 20 else None)
            predictor = self.registry.predictor() if ts.ml.use_model else None
            ctx = EngineContext(
                now=now, bid=tick.bid if tick else None, ask=tick.ask if tick else None, data_class=q.data_class,
                data_ok=q.live_ok, data_reasons=q.reasons, hours=self.hours,
                news_for=lambda d: self.news.view(d, now), cross_for=self.cross.view, blackout=blackout,
                calendar_ok=self.news.calendar_ok(now, ts.news), signals_today=stats["signals_today"],
                risk_used_pct_today=stats["risk_used_pct"], consecutive_losses=stats["consecutive_losses"],
                last_loss_at=stats["last_loss_at"], open_signals=len(self.repo.open_signals()),
                recent_signals=self.repo.recent(ts.risk.duplicate_window_minutes + 5), model_predict=predictor,
                origin="engine", provider=q.provider, account_balance=self.paper.account()["balance"])
            res = self.engine.evaluate(ma, ctx, ts)
            self.monitor.last_analysis = now
            self.latest_analysis = ma.to_dict() if ma else None
            self.latest_decision = res.to_dict() | {"time": iso(now)}
            best = res.watch or (max((c for c in res.candidates if c.score), key=lambda c: c.score.total, default=None))
            if best is not None or res.signal is not None:
                self.db.execute("INSERT INTO candidates(time,decision,score,strategy,reasons,data) VALUES(?,?,?,?,?,?)",
                                (iso(now), res.decision.value, best.score.total if best and best.score else None,
                                 best.setup.strategy if best else None, dumps(res.reasons), dumps(best.to_dict() if best else {})))
            if res.signal is not None:
                await self._publish_signal(res.signal, ma, ctx)
            await self.hub.broadcast("decision", {"decision": res.decision.value, "reasons": res.reasons, "time": iso(now)})
            return self.latest_decision

    async def _publish_signal(self, s: dict, ma, ctx) -> None:
        self.repo.save(s)
        from app.signals.lifecycle import Update

        self.repo.add_update(Update(s["id"], s["status"], s["entry"], "signal published", "published"))
        self.monitor.last_signal = utcnow()
        self.events.system("info", "signals", f"signal {s['id']} {s['direction']} score {s['score']}")
        await self.notifier.signal(s)
        self.firestore.signal(s)
        await self.hub.broadcast("signal", s)

    async def track_signals(self, tick: Tick, now: datetime) -> None:
        ts = self.settings_store.get()
        closing = (self.hours.next_close(now) - now) <= timedelta(minutes=5) if self.hours.is_open(now) else True
        m5 = self.store.load_candles(tick.provider, self.data.symbol, "M5", limit=30)
        atr5 = float(atr_fn(m5, 14).iloc[-1]) if len(m5) > 15 else None
        for s in self.repo.open_signals():
            if s.get("provider") and s["provider"] != tick.provider:
                continue  # never track a signal with another venue's prices
            ups = lifecycle.advance(s, tick.bid, tick.ask, now, ts.risk, market_closing_soon=closing,
                                    approach_distance=(ts.notifications.approaching_distance_atr * atr5) if atr5 else None)
            if not ups:
                continue
            self.repo.save(s)
            for u in ups:
                self.repo.add_update(u, now)
                await self.notifier.signal_update(s, u.event, u.note, u.price)
                self.paper.on_signal_event(s, u.event, u.price, ts.risk, now=now)
                self.firestore.signal_update(s["id"], {"time": iso(now), "status": u.status, "event": u.event,
                                                       "price": u.price, "note": u.note})
                await self.hub.broadcast("signal_update", {"id": s["id"], "event": u.event, "status": s["status"],
                                                           "price": u.price, "note": u.note})
            self.firestore.signal(s)

    async def cancel_signal(self, sid: str, reason: str, actor: str) -> dict | None:
        s = self.repo.get(sid)
        if s is None:
            return None
        tick = self.data.last_good_tick
        price = (tick.bid if s["direction"] == "BUY" else tick.ask) if tick else None
        u = lifecycle.cancel(s, price, utcnow(), reason, self.settings_store.get().risk)
        if u:
            self.repo.save(s)
            self.repo.add_update(u)
            self.paper.on_signal_event(s, "cancelled", price, self.settings_store.get().risk)
            await self.notifier.signal_update(s, "cancelled", u.note, price)
            self.events.audit(actor, "signal_cancel", sid, details={"reason": reason})
        return s

    async def _on_data_event(self, kind: str, message: str, data: dict) -> None:
        level = "warning" if kind in ("data_disconnected", "provider_failover", "provider_restricted", "data_unavailable") else "info"
        self.events.system(level, "market_data", message, data)
        if kind in ("data_disconnected", "provider_failover", "data_unavailable", "data_connected"):
            await self.notifier.admin(f"Market data: {message}", kind)

    async def _mt5_symbol_fetch(self, symbol: str, tf: str, count: int):
        p = self.data.active
        if p is None or p.name not in ("mt5", "mt5_bridge"):
            return None
        if p.name == "mt5" and getattr(p, "client", None):
            client = p.client

            def fetch():
                mt5 = client.mt5  # read-only market data calls only
                with client._lock:
                    if not mt5.symbol_select(symbol, True):
                        return None
                    arr = mt5.copy_rates_from_pos(symbol, getattr(mt5, f"TIMEFRAME_{tf}"), 0, count)
                return client._rates_frame(arr) if arr is not None else None

            return await asyncio.to_thread(fetch)
        if p.name == "mt5_bridge":
            try:
                d = await p._get("/rates", {"timeframe": tf, "count": count, "symbol": symbol})
            except Exception:
                return None
            bars = d.get("bars") or []
            if not bars:
                return None
            df = pd.DataFrame(bars)
            df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("time"), utc=True))
            return df
        return None

    # -------------------------------------------------------------- news
    async def _news_loop(self) -> None:
        while not self._stop.is_set():
            await self.news.poll()
            await self._sleep(60)

    def _on_news_item(self, item) -> None:
        d = item.to_dict()
        self.firestore.news(d)
        if item.impact == "high" and item.verified and item.breaking and not item.suspicious:
            asyncio.get_event_loop().create_task(self.notifier.news(d))

    async def _cross_loop(self) -> None:
        while not self._stop.is_set():
            await self.cross.refresh_fred()
            await self.cross.refresh_mt5()
            p = self.data.active
            h1 = self.store.load_candles(p.name, self.data.symbol, "H1", limit=400) if p else None
            d1 = self.store.load_candles(p.name, self.data.symbol, "D1", limit=300) if p else None
            self.cross.compute(h1, d1["close"] if d1 is not None and not d1.empty else None)
            await self._sleep(900)

    # ----------------------------------------------------------- reports
    async def _report_loop(self) -> None:
        while not self._stop.is_set():
            now = utcnow()
            local = now.astimezone(MUSCAT)
            ns = self.settings_store.get().notifications
            if local.hour == ns.daily_report_hour_muscat:
                await self._maybe_report("daily", now)
                if local.weekday() == ns.weekly_report_weekday:
                    await self._maybe_report("weekly", now)
                if local.day == 1:
                    await self._maybe_report("monthly", now)
            await self._sleep(60)

    async def _maybe_report(self, kind: str, now: datetime) -> dict | None:
        start, end, label = period_bounds(kind, now)
        key = f"{kind}:{label}"
        if key in self._report_sent or self.db.one("SELECT 1 FROM reports WHERE kind=? AND period_start=?", (kind, iso(start))):
            self._report_sent.add(key)
            return None
        days = [(start + timedelta(days=i)).date().isoformat() for i in range((end - start).days)]
        r = self.reports.build(kind, start, end, label, self.monitor.availability(days))
        self._report_sent.add(key)
        await self.notifier.report(r)
        self.firestore.report(kind, r)
        return r

    # ------------------------------------------------------------ health
    def health(self) -> dict:
        q = self.data.quality
        ts = self.settings_store.get()
        comps = {
            "market_data": {"ok": q.live_ok or not q.market_open, "provider": q.provider, "data_class": q.data_class.value,
                            "tick_age_s": q.tick_age_seconds, "reasons": q.reasons},
            "news": {"ok": self.news.last_news_ok is not None, **self.news.status()},
            "calendar": {"ok": self.news.calendar_ok(utcnow(), ts.news)},
            "cross_market": {"ok": bool(self.cross.relationships), **self.cross.status()},
            "telegram": {"ok": self.telegram.connected if self.telegram else None,
                         **(self.telegram.status() if self.telegram else {"enabled": False})},
            "firestore": {"ok": None if not self.firestore.enabled else self.firestore.errors == 0, **self.firestore.status()},
            "ai_model": {"ok": True, "use_model": ts.ml.use_model,
                         "champion": (self.registry.champion() or {}).get("version")},
            "engine": {"ok": not self.monitor.loop_errors, "kill_switch": ts.kill_switch, "paused": ts.signals_paused,
                       "mode": self.settings.app_mode, "production_notifications": self.notifier.production},
        }
        return self.monitor.snapshot(comps)

    async def _health_loop(self) -> None:
        while not self._stop.is_set():
            h = self.health()
            self.firestore.system({k: v for k, v in h.items() if k != "components"} | {
                "market": self.data.quality.to_dict()})
            tick = self.data.last_good_tick
            if tick:
                self.firestore.snapshot({"time": iso(tick.time), "bid": tick.bid, "ask": tick.ask,
                                         "spread": tick.spread, "data_class": tick.data_class.value,
                                         "provider": tick.provider})
            if self.telegram is not None and not self.telegram.connected:
                await self.telegram.check()
            await self.hub.broadcast("health", {"overall": h["overall"], "problems": h["problems"]})
            await self._sleep(30)

    async def _upkeep_loop(self) -> None:
        while not self._stop.is_set():
            self.store.prune_ticks(14)
            self.events.prune(30)
            self.db.execute("DELETE FROM notification_logs WHERE time < ?", (iso(utcnow() - timedelta(days=90)),))
            await self._sleep(3600)

    # ------------------------------------------------------- admin hooks
    def set_kill_switch(self, on: bool, actor: str, reason: str | None = None) -> None:
        self.settings_store.patch({"kill_switch": on, "kill_switch_reason": reason if on else None}, actor)
        self.events.audit(actor, "kill_switch_on" if on else "kill_switch_off", details={"reason": reason})
        self.events.system("warning" if on else "info", "engine", f"kill switch {'ON' if on else 'OFF'} by {actor}")

    def _login_alert(self, p, ip: str) -> None:
        try:
            asyncio.get_event_loop().create_task(self.notifier.admin(f"New login: {p.label} ({p.role}) from {ip}", "login_alert"))
        except RuntimeError:
            pass

    # ----------------------------------------------------- telegram cmds
    async def handle_command(self, cmd: str, args: list[str], user_id: int, admin: bool) -> str:
        from app.services.commands import run_command

        return await run_command(self, cmd, args, user_id, admin)
