"""Minimal, dependency-free Telegram Bot API client (httpx, long polling).

* Outgoing messages are rate limited (Telegram: ~1 msg/s per chat, ~30/s
  global) and retried on HTTP 429 using ``retry_after``.
* Every send is logged to ``notification_logs``.
* Commands are dispatched to a handler; admin-only commands are checked
  against ``TELEGRAM_ADMIN_IDS`` before the handler runs.
* The bot has no command that places, modifies or closes trades.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable

import httpx

from app.core.db import Database
from app.core.logs import redact
from app.core.timeutils import iso, utcnow

log = logging.getLogger("gold.telegram")

PUBLIC_COMMANDS = {"/start", "/status", "/gold", "/signals", "/active", "/news", "/calendar", "/performance",
                   "/report", "/help"}
ADMIN_COMMANDS = {"/settings", "/pause", "/resume"}
Handler = Callable[[str, list[str], int, bool], Awaitable[str]]


class TelegramBot:
    API = "https://api.telegram.org"

    def __init__(self, token: str, admin_ids: list[int], db: Database, client: httpx.AsyncClient | None = None):
        self.token = token
        self.admin_ids = set(admin_ids)
        self.db = db
        self.client = client or httpx.AsyncClient(timeout=35)
        self.offset = 0
        self._last_sent: dict[str, float] = {}
        self._global: list[float] = []
        self.connected = False
        self.last_ok: float | None = None
        self.last_error: str | None = None

    def _url(self, method: str) -> str:
        return f"{self.API}/bot{self.token}/{method}"

    async def _throttle(self, chat_id: str) -> None:
        now = time.monotonic()
        last = self._last_sent.get(chat_id)
        if last is not None and now - last < 1.05:
            await asyncio.sleep(1.05 - (now - last))
        self._global = [t for t in self._global if time.monotonic() - t < 1]
        if len(self._global) >= 25:
            await asyncio.sleep(1)
        self._last_sent[chat_id] = time.monotonic()
        self._global.append(time.monotonic())

    async def send(self, chat_id: str | int, text: str, kind: str = "message", signal_id: str | None = None,
                   disable_preview: bool = True) -> bool:
        chat = str(chat_id)
        for attempt in range(4):
            await self._throttle(chat)
            try:
                r = await self.client.post(self._url("sendMessage"), json={
                    "chat_id": chat, "text": text[:4096], "parse_mode": "HTML",
                    "disable_web_page_preview": disable_preview})
            except httpx.HTTPError as e:
                self.last_error = redact(f"{e.__class__.__name__}")
                await asyncio.sleep(2 ** attempt)
                continue
            if r.status_code == 429:
                retry = r.json().get("parameters", {}).get("retry_after", 5)
                await asyncio.sleep(min(float(retry), 60))
                continue
            ok = r.status_code == 200 and r.json().get("ok")
            self._log(chat, kind, "sent" if ok else "failed", None if ok else redact(r.text[:300]), signal_id)
            if ok:
                self.connected, self.last_ok = True, time.time()
            else:
                self.last_error = redact(r.text[:200])
            return bool(ok)
        self._log(chat, kind, "failed", self.last_error, signal_id)
        self.connected = False
        return False

    def _log(self, target: str, kind: str, status: str, error: str | None, signal_id: str | None) -> None:
        self.db.execute("INSERT INTO notification_logs(time,channel,target,kind,status,error,signal_id) VALUES(?,?,?,?,?,?,?)",
                        (iso(utcnow()), "telegram", target, kind, status, error, signal_id))

    async def check(self) -> bool:
        try:
            r = await self.client.get(self._url("getMe"))
            self.connected = r.status_code == 200 and r.json().get("ok", False)
            if self.connected:
                self.last_ok = time.time()
        except httpx.HTTPError as e:
            self.connected = False
            self.last_error = e.__class__.__name__
        return self.connected

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admin_ids

    async def handle_update(self, upd: dict, handler: Handler) -> str | None:
        msg = upd.get("message") or upd.get("edited_message")
        if not msg or "text" not in msg:
            return None
        text = msg["text"].strip()
        if not text.startswith("/"):
            return None
        parts = text.split()
        cmd = parts[0].split("@")[0].lower()
        args = parts[1:6]
        user_id = int(msg.get("from", {}).get("id", 0))
        chat_id = msg["chat"]["id"]
        admin = self.is_admin(user_id)
        if cmd in ADMIN_COMMANDS and not admin:
            reply = "⛔ This command is restricted to authorised administrators."
            self.db.execute("INSERT INTO audit_logs(time,actor,action,target,ip,details) VALUES(?,?,?,?,?,?)",
                            (iso(utcnow()), f"telegram:{user_id}", "unauthorized_command", cmd, None, "{}"))
        elif cmd not in PUBLIC_COMMANDS | ADMIN_COMMANDS:
            reply = "Unknown command. Send /help for the list of commands."
        else:
            try:
                reply = await handler(cmd, args, user_id, admin)
            except Exception as e:  # never leak internals to chat
                log.exception("telegram command failed")
                reply = f"Command failed ({e.__class__.__name__}). The error was logged."
        await self.send(chat_id, reply, kind=f"command:{cmd}")
        return reply

    async def poll_forever(self, handler: Handler, stop: asyncio.Event) -> None:
        backoff = 1
        while not stop.is_set():
            try:
                r = await self.client.get(self._url("getUpdates"), params={"offset": self.offset, "timeout": 25,
                                                                         "allowed_updates": '["message"]'})
                data = r.json()
                if not data.get("ok"):
                    raise RuntimeError(redact(str(data.get("description"))))
                self.connected, self.last_ok = True, time.time()
                backoff = 1
                for upd in data.get("result", []):
                    self.offset = max(self.offset, upd["update_id"] + 1)
                    await self.handle_update(upd, handler)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.connected = False
                self.last_error = redact(f"{e.__class__.__name__}: {e}")[:200]
                await asyncio.sleep(min(backoff, 60))
                backoff *= 2

    def status(self) -> dict:
        return {"connected": self.connected, "last_ok": self.last_ok, "last_error": self.last_error,
                "admins": len(self.admin_ids)}
