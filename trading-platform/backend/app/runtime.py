"""Process-wide service container and background worker."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime, timedelta

from app.db import session_scope
from app.execution.engine import ExecutionEngine
from app.intel.calendar import CalendarEngine
from app.intel.macro import MacroSource
from app.intel.market_sentiment import FearGreedSource, WhaleAlertSource
from app.intel.news import NewsEngine
from app.intel.x_client import XEngine
from app.llm.manager import LLMManager
from app.market.service import MarketDataService, build_provider
from app.models import SystemLog
from app.services.notifications import Notifier

log = logging.getLogger(__name__)


def _recent(dt: datetime | None, minutes: int) -> bool:
    return bool(dt and datetime.now(UTC) - dt < timedelta(minutes=minutes))


class Runtime:
    def __init__(self, settings, provider=None, llm: LLMManager | None = None):
        self.settings = settings
        from app.mt5.store import BridgeStore

        self.mt5_store = getattr(provider, "store", None) or BridgeStore(settings.mt5_bridge_stale_seconds)
        self.market = MarketDataService(provider or build_provider(settings, self.mt5_store), settings.stale_data_seconds)
        self.news = NewsEngine(settings.news_rss_feeds)
        self.x = XEngine(settings.x_bearer_token, settings.x_api_base)
        from app.services.state import get_state

        self.calendar = CalendarEngine(get_state("calendar_url", {}).get("url") or settings.economic_calendar_url)
        self.fear_greed = FearGreedSource(settings.fear_greed_url)
        self.whales = WhaleAlertSource(settings.whale_alert_api_key)
        self.macro = MacroSource(settings.fred_api_key)
        self.llm = llm or LLMManager(settings)
        self.notifier = Notifier(settings)
        self.execution = ExecutionEngine(settings, self.notifier)
        from app.execution.router import ExecutionRouter
        from app.mt5.executor import MT5Executor

        self.mt5 = MT5Executor(settings, self.mt5_store, self.notifier)
        self.router = ExecutionRouter(self)
        from app.services.telegram_bot import TelegramBot

        self.telegram = TelegramBot(self)
        self.agent_status: dict[str, dict] = {}
        self.tasks: list[asyncio.Task] = []
        self.worker_heartbeat: dict[str, str] = {}
        self.started_at = datetime.now(UTC)
        from app.services.monitor import Monitor
        from app.services.orchestrator import Orchestrator

        self.orchestrator = Orchestrator(self)
        self.monitor = Monitor(self)

    def integrations(self) -> dict:
        return {
            "market_data": {"configured": True, "healthy": self.market.last_error is None and self.market.last_success_at is not None,
                            "provider": self.market.provider.name, "error": self.market.last_error},
            "news": {"configured": self.news.configured, "healthy": _recent(self.news.last_success_at, 120),
                     "last_success_at": self.news.last_success_at.isoformat() if self.news.last_success_at else None,
                     "error": next((v["error"] for v in self.news.feed_status.values() if v.get("error")), None)},
            "x": {"configured": self.x.configured, "healthy": _recent(self.x.last_success_at, 30),
                  "last_success_at": self.x.last_success_at.isoformat() if self.x.last_success_at else None, "error": self.x.last_error},
            "calendar": {"configured": self.calendar.configured, "healthy": not self.calendar.feed_stale(),
                         "feed_stale": self.calendar.feed_stale(), "error": self.calendar.last_error},
            "macro": {"configured": self.macro.configured, "healthy": _recent(self.macro.last_success_at, 24 * 60),
                      "error": self.macro.last_error},
            "onchain": {"configured": self.whales.configured, "healthy": _recent(self.whales.last_success_at, 120),
                        "error": self.whales.last_error},
            "fear_greed": {"configured": True, "healthy": self.fear_greed.fresh_value() is not None, "error": self.fear_greed.last_error},
            "llm": {"configured": bool(self.llm.available()), "providers": self.llm.available()},
            "notifications": self.notifier.channels(),
            "telegram_bot": {"configured": self.telegram.configured, "healthy": self.telegram.configured and self.telegram.last_error is None,
                             "error": self.telegram.last_error},
            "mt5_bridge": {"configured": self.settings.market_data_provider == "mt5" or self.mt5_store.last_seen is not None,
                           "healthy": self.mt5_store.online(), "account_mode": self.mt5_store.account_mode(),
                           "error": None if self.mt5_store.online() else "bridge offline"},
            "broker": {"paper": True, "mt5_demo": True, "live": False,
                       "live_note": "Live (real-money) execution is disabled in this build"},
        }

    # ------------------------------------------------------------------ worker
    async def start(self) -> None:
        try:
            from app.services import signal_assist

            await signal_assist.apply_server_defaults(self)
        except Exception:
            log.exception("could not apply server defaults")
        if self.settings.market_data_provider == "binance":
            from app.market.binance import BinanceStream

            stream = BinanceStream(self.settings.binance_ws_url, self.settings.watchlist, self.market.on_stream_price)
            self.market.stream = stream
            stream.start()
        if self.settings.run_background_worker:
            self.tasks = [
                asyncio.create_task(self._loop("positions", 5, self.monitor.manage_positions)),
                asyncio.create_task(self._loop("intel", 300, self.refresh_intel)),
                asyncio.create_task(self._loop("scan", self.settings.scan_interval_seconds, self.orchestrator.scan_once, delay=20)),
                asyncio.create_task(self._loop("health", 60, self.monitor.health_check, delay=10)),
                asyncio.create_task(self._loop("shadow", 600, self.monitor.resolve_shadow, delay=60)),
                asyncio.create_task(self._loop("equity", 300, self.monitor.snapshot_equity, delay=30)),
                asyncio.create_task(self._loop("daily", 3600, self.monitor.hourly_maintenance, delay=120)),
                asyncio.create_task(self._loop("autovalidate", 3600, self.monitor.auto_validate, delay=300)),
                asyncio.create_task(self._loop("signal_mgmt", 120, self.monitor.signal_management, delay=90)),
            ]
            if self.telegram.configured:
                self.tasks.append(asyncio.create_task(self._loop("telegram", 1, self.telegram.poll_once, delay=5)))
                if self.router.venue == "signals":
                    self.tasks.append(asyncio.create_task(self._ready_message()))

    async def _ready_message(self) -> None:
        """After (re)start, tell the owner on Telegram what the server is doing."""
        await asyncio.sleep(20)
        try:
            from app.services import signal_assist

            await self.notifier._telegram(signal_assist.setup_summary(self), None, html=True)
        except Exception:
            log.exception("ready message failed")

    async def stop(self) -> None:
        for t in self.tasks:
            t.cancel()
        for t in self.tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        if self.market.stream:
            await self.market.stream.stop()
        await self.market.provider.close()

    async def _loop(self, name: str, interval: float, fn, delay: float = 0) -> None:
        await asyncio.sleep(delay)
        while True:
            try:
                await fn()
                self.worker_heartbeat[name] = datetime.now(UTC).isoformat()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("worker %s failed", name)
                with session_scope() as s:
                    s.add(SystemLog(level="ERROR", component=f"worker.{name}", message=f"{type(exc).__name__}: {exc}"[:2000]))
            await asyncio.sleep(interval)

    async def refresh_intel(self) -> dict:
        results = await asyncio.gather(self.news.refresh(), self.x.refresh(), self.calendar.refresh(),
                                       self.fear_greed.refresh(), self.whales.refresh(), self.macro.refresh(),
                                       return_exceptions=True)
        names = ["news", "x", "calendar", "fear_greed", "onchain", "macro"]
        return {n: (str(r) if isinstance(r, BaseException) else (r if isinstance(r, dict) else {"ok": r is not None}))
                for n, r in zip(names, results, strict=True)}


runtime: Runtime | None = None


def get_runtime() -> Runtime:
    if runtime is None:
        raise RuntimeError("runtime not initialised")
    return runtime
