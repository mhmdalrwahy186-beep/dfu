"""Notification system: in-app (always), Telegram, Discord, email when configured.

Messages never include credentials; bodies are built from plain fields only.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
import time
from datetime import UTC, datetime
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import httpx

from app.db import session_scope
from app.models import ApiUsage, Notification
from app.services.events import bus
from app.services.state import get_state

log = logging.getLogger(__name__)

CATEGORIES = ["opportunity", "trade_approved", "trade_rejected", "position_opened", "position_closed",
              "stop_loss", "take_profit", "breaking_news", "suspicious_activity", "api_disconnect",
              "agent_failure", "risk_limit", "emergency", "daily_summary", "weekly_summary"]
ALWAYS_SEND = {"emergency", "risk_limit"}
# Signals-only mode: the phone receives trades only (signals and their TP/SL outcomes) plus safety alerts.
SIGNALS_TELEGRAM = {"opportunity", "take_profit", "stop_loss", "emergency", "risk_limit", "api_disconnect"}
# Minimum seconds between two external messages with the same category and title (anti-spam).
THROTTLE_SECONDS = {"api_disconnect": 6 * 3600, "agent_failure": 3600, "trade_rejected": 1800}


def _in_quiet_hours(prefs: dict, now: datetime) -> bool:
    q = prefs.get("quiet_hours") or {}
    if not q.get("start") or not q.get("end"):
        return False
    tz = ZoneInfo(prefs.get("timezone", "UTC"))
    local = now.astimezone(tz).strftime("%H:%M")
    s, e = q["start"], q["end"]
    return (s <= local < e) if s < e else (local >= s or local < e)


class Notifier:
    def __init__(self, settings):
        self.s = settings
        self._last_sent: dict[tuple, float] = {}

    def channels(self) -> dict[str, bool]:
        return {"in_app": True, "telegram": bool(self.s.telegram_bot_token and self.s.telegram_chat_id),
                "discord": bool(self.s.discord_webhook_url),
                "email": bool(self.s.smtp_host and self.s.smtp_from and self.s.notify_email_to)}

    async def notify(self, category: str, title: str, body: str, severity: str = "info",
                     telegram_text: str | None = None, telegram_markup: dict | None = None,
                     telegram: bool = True, telegram_photo: bytes | None = None) -> None:
        prefs = get_state("notification_prefs", {"enabled": {c: True for c in CATEGORIES}})
        enabled = prefs.get("enabled", {}).get(category, True)
        statuses = {"in_app": "stored"}
        external = enabled and (category in ALWAYS_SEND or not _in_quiet_hours(prefs, datetime.now(UTC)))
        if external and category in THROTTLE_SECONDS:
            key = (category, title)
            now_m = time.monotonic()
            if now_m - self._last_sent.get(key, -1e12) < THROTTLE_SECONDS[category]:
                external = False
            else:
                self._last_sent[key] = now_m
        if get_state("execution", {}).get("venue") == "signals" and category not in SIGNALS_TELEGRAM:
            telegram = False
        ch = self.channels()
        tasks = {}
        if external:
            text = f"[{severity.upper()}] {title}\n{body}"[:3500]
            if ch["telegram"] and telegram:
                tasks["telegram"] = (self._telegram_photo(telegram_photo, telegram_text or text, telegram_text is not None)
                                     if telegram_photo else
                                     self._telegram(telegram_text or text, telegram_markup, html=telegram_text is not None))
            if ch["discord"]:
                tasks["discord"] = self._discord(text)
            if ch["email"]:
                tasks["email"] = asyncio.to_thread(self._email, title, body)
        if tasks:
            results = await asyncio.gather(*tasks.values(), return_exceptions=True)
            for name, res in zip(tasks, results, strict=True):
                statuses[name] = "sent" if res is True else f"failed: {type(res).__name__ if isinstance(res, BaseException) else res}"
        elif not external:
            statuses["external"] = "suppressed (quiet hours or disabled)"
        with session_scope() as s:
            n = Notification(category=category, severity=severity, title=title[:255], body=body, channels=statuses)
            s.add(n)
            s.flush()
            nid = n.id
        bus.publish("notification", {"id": nid, "category": category, "severity": severity, "title": title, "body": body})

    async def _telegram(self, text: str, markup: dict | None = None, html: bool = False) -> bool:
        body = {"chat_id": self.s.telegram_chat_id, "text": text, "disable_web_page_preview": True}
        if markup:
            body["reply_markup"] = markup
        if html:
            body["parse_mode"] = "HTML"
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(f"https://api.telegram.org/bot{self.s.telegram_bot_token}/sendMessage", json=body)
        self._usage("telegram", r.status_code == 200)
        return r.status_code == 200

    async def _telegram_photo(self, photo: bytes, caption: str, html: bool) -> bool:
        """Chart + text in one message (caption limit 1024); longer text goes as a second message."""
        data = {"chat_id": str(self.s.telegram_chat_id)}
        if len(caption) <= 1000:
            data["caption"] = caption
            if html:
                data["parse_mode"] = "HTML"
        try:
            async with httpx.AsyncClient(timeout=20) as c:
                r = await c.post(f"https://api.telegram.org/bot{self.s.telegram_bot_token}/sendPhoto", data=data,
                                 files={"photo": ("signal.png", photo, "image/png")})
            ok = r.status_code == 200
        except httpx.HTTPError:
            ok = False
        if not ok or "caption" not in data:
            return await self._telegram(caption, None, html=html)  # text always arrives, even if the photo failed
        self._usage("telegram", ok)
        return ok

    async def _discord(self, text: str) -> bool:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(self.s.discord_webhook_url, json={"content": text[:1900]})
        ok = r.status_code in (200, 204)
        self._usage("discord", ok)
        return ok

    def _email(self, subject: str, body: str) -> bool:
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = f"[VX Trading] {subject}", self.s.smtp_from, self.s.notify_email_to
        msg.set_content(body)
        with smtplib.SMTP(self.s.smtp_host, self.s.smtp_port, timeout=15) as smtp:
            smtp.starttls()
            if self.s.smtp_user:
                smtp.login(self.s.smtp_user, self.s.smtp_password or "")
            smtp.send_message(msg)
        self._usage("email", True)
        return True

    @staticmethod
    def _usage(provider: str, ok: bool):
        with session_scope() as s:
            s.add(ApiUsage(provider=provider, category="notify", endpoint="send", success=ok))
