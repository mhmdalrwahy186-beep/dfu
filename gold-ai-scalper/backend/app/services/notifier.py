"""Notification routing.

Until an administrator explicitly approves production notifications (after
validation) and the app mode is ``live_signals``, every signal notification
goes ONLY to the admin chats and is tagged PAPER / TEST.
"""
from __future__ import annotations

import logging

from app.core.db import Database
from app.core.timeutils import iso, utcnow
from app.telegram import formatter as fmt

log = logging.getLogger("gold.notify")


class Notifier:
    def __init__(self, bot, settings, settings_store, db: Database):
        self.bot = bot
        self.s = settings
        self.store = settings_store
        self.db = db

    @property
    def production(self) -> bool:
        ts = self.store.get()
        return self.s.app_mode == "live_signals" and ts.notifications.production_approved and bool(self.s.telegram_channel_id)

    def _targets(self, broadcast: bool) -> list[str]:
        t = [str(a) for a in self.s.telegram_admin_ids]
        if broadcast and self.production:
            t.append(self.s.telegram_channel_id)
        return t

    async def _send(self, text: str, kind: str, broadcast: bool, signal_id: str | None = None) -> int:
        if self.bot is None:
            self.db.execute("INSERT INTO notification_logs(time,channel,target,kind,status,error,signal_id) VALUES(?,?,?,?,?,?,?)",
                            (iso(utcnow()), "telegram", None, kind, "skipped", "telegram disabled", signal_id))
            return 0
        n = 0
        for chat in self._targets(broadcast):
            if await self.bot.send(chat, text, kind=kind, signal_id=signal_id):
                n += 1
        return n

    async def signal(self, s: dict) -> int:
        return await self._send(fmt.signal_message(s, self.s.public_base_url, paper=not self.production), "signal", True, s["id"])

    async def signal_update(self, s: dict, event: str, note: str, price: float | None) -> int:
        if event == "approaching" and not self.store.get().notifications.send_price_approaching:
            return 0
        return await self._send(fmt.update_message(s, event, note, price, paper=not self.production),
                                f"signal_{event}", True, s["id"])

    async def news(self, item: dict) -> int:
        if not self.store.get().notifications.send_news_alerts or not self.s.telegram_news_alerts:
            return 0
        return await self._send(fmt.news_message(item), "news", True)

    async def report(self, r: dict) -> int:
        return await self._send(fmt.report_message(r), f"report_{r['kind']}", True)

    async def admin(self, text: str, kind: str = "system") -> int:
        return await self._send(fmt.e(text), kind, False)  # always escaped: may contain external error text

    async def market(self, text: str) -> int:
        return await self._send(text, "market", True)
