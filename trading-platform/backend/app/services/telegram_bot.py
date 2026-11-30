"""Telegram bot: Execute / Dismiss buttons for manual signals, plus /status and /stop.

* Long polling (getUpdates): works from a home PC, no public URL or webhook needed.
* Only the configured TELEGRAM_CHAT_ID may act; every other chat is refused and ignored.
* Buttons call the same code path as the dashboard (ExecutionRouter.confirm / dismiss), so all
  re-validation applies (expiry, price drift, kill switch, demo-only for MT5).
* /stop activates the emergency kill switch. Resuming trading is only possible from the dashboard.
"""
from __future__ import annotations

import html
import logging
from datetime import UTC, datetime

import httpx
from sqlalchemy import func, select

from app.db import session_scope
from app.models import Position, TradeProposal
from app.services import state

log = logging.getLogger(__name__)
API = "https://api.telegram.org"


def _e(x) -> str:
    return html.escape(str(x))


class TelegramBot:
    def __init__(self, rt, client: httpx.AsyncClient | None = None):
        self.rt = rt
        self._client = client
        self.last_error: str | None = None

    @property
    def configured(self) -> bool:
        s = self.rt.settings
        return bool(s.telegram_bot_token and s.telegram_chat_id)

    async def call(self, method: str, payload: dict, timeout: float = 15) -> dict:
        url = f"{API}/bot{self.rt.settings.telegram_bot_token}/{method}"
        client = self._client or httpx.AsyncClient(timeout=timeout + 10)
        try:
            r = await client.post(url, json=payload)
            data = r.json()
        finally:
            if self._client is None:
                await client.aclose()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method} failed: {data.get('description', r.status_code)}")
        return data

    # ------------------------------------------------------------------ outgoing
    def signal_message(self, info: dict, buttons: bool = True) -> tuple[str, dict | None]:
        from app.mt5.executor import lots_for

        buy = info["direction"] == "long"
        mt5_info = self.rt.mt5_store.symbols.get(info["symbol"])
        size = f"{lots_for(info['quantity'], mt5_info)} lot" if mt5_info and info.get("venue") in ("mt5", "signals") else f"{info['quantity']:.6g}"
        try:
            exp = datetime.fromisoformat(info["expires_at"])
            mins = max(0, int((exp - datetime.now(UTC)).total_seconds() // 60))
        except (KeyError, ValueError):
            mins = None
        venue = {"mt5": "MT5 DEMO", "signals": "SIGNAL"}.get(info.get("venue"), "PAPER")
        text = (
            f"🟡 <b>VX Trading</b> — إشارة جديدة / New signal\n\n"
            f"<b>{_e(info['symbol'])}</b>  {'🟢 شراء BUY' if buy else '🔴 بيع SELL'}\n"
            f"الدخول Entry: <code>{info['entry']:.5g}</code>\n"
            f"وقف الخسارة SL: <code>{info['stop_loss']:.5g}</code>\n"
            f"جني الأرباح TP: <code>{info['take_profit']:.5g}</code>\n"
            f"الحجم Size: <code>{_e(size)}</code>  ·  {venue}\n"
            + (f"⏳ تنتهي خلال {mins} دقيقة / expires in {mins} min\n" if mins is not None and buttons else "")
            + (f"R:R <code>{info['reward_risk']:.2f}</code> · مخاطرة 0.5% من الحساب / 0.5% risk\n" if info.get("reward_risk") else "")
            + ("\nكل الوكلاء المطلوبين وافقوا. يُعاد فحص السعر عند التنفيذ.\n" if buttons else
               "\nكل الوكلاء المطلوبين وافقوا. نفّذها بنفسك في تطبيق MT5 إذا قررت ذلك، "
               "وتأكد أن السعر لم يبتعد كثيرًا عن سعر الدخول.\n")
            + "<i>ليست نصيحة مالية ولا ربح مضمون · Not financial advice</i>"
        )
        if not buttons:
            return text, None
        pid = info["proposal_id"]
        markup = {"inline_keyboard": [[{"text": "✅ تنفيذ Execute", "callback_data": f"x:{pid}"},
                                       {"text": "❌ تجاهل Dismiss", "callback_data": f"d:{pid}"}]]}
        return text, markup

    def _authorized(self, chat_id) -> bool:
        return str(chat_id) == str(self.rt.settings.telegram_chat_id)

    # ------------------------------------------------------------------ incoming
    async def poll_once(self) -> int:
        if not self.configured:
            return 0
        st = state.get_state("telegram", {"offset": 0})
        try:
            data = await self.call("getUpdates", {"offset": st.get("offset", 0), "timeout": 20,
                                                  "allowed_updates": ["message", "callback_query"]}, timeout=20)
            self.last_error = None
        except Exception as exc:  # noqa: BLE001 - network hiccups: retry next tick
            self.last_error = f"{type(exc).__name__}: {exc}"[:300]
            return 0
        n = 0
        for upd in data.get("result", []):
            st["offset"] = int(upd["update_id"]) + 1
            state.set_state("telegram", st)  # advance first: never process an update twice
            try:
                await self.handle(upd)
            except Exception:
                log.exception("telegram update failed")
            n += 1
        return n

    async def handle(self, upd: dict) -> None:
        if cq := upd.get("callback_query"):
            await self._callback(cq)
        elif msg := upd.get("message"):
            await self._command(msg)

    async def _reply(self, chat_id, text: str, reply_to: int | None = None) -> None:
        body = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_to:
            body["reply_to_message_id"] = reply_to
        await self.call("sendMessage", body)

    async def _callback(self, cq: dict) -> None:
        msg = cq.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        if not self._authorized(chat_id):
            await self.call("answerCallbackQuery", {"callback_query_id": cq["id"], "text": "Not authorized", "show_alert": True})
            state.audit("telegram.unauthorized", None, str(chat_id))
            return
        action, _, pid = str(cq.get("data", "")).partition(":")
        who = f"telegram:{(cq.get('from') or {}).get('id', '')}"[:32]
        try:
            if action == "x":
                res = await self.rt.router.confirm(pid, who)
                if res.get("queued"):
                    text = f"✅ أُرسل إلى MT5: {_e(res.get('side', '').upper())} {_e(res.get('lots'))} lot {_e(res.get('symbol'))}"
                elif res.get("executed"):
                    text = "✅ نُفّذت في الحساب الورقي / executed (paper)"
                else:
                    text = "⛔ لم تُنفذ / not executed:\n" + _e("; ".join(res.get("reasons", [])) or "refused")
            elif action == "d":
                await self.rt.router.dismiss(pid, who)
                text = "❌ تم التجاهل / dismissed"
            else:
                text = "?"
        except ValueError:
            text = "⚠️ الإشارة لم تعد متاحة (انتهت أو نُفذت) / signal no longer pending"
        await self.call("answerCallbackQuery", {"callback_query_id": cq["id"], "text": text[:190]})
        if msg.get("message_id"):
            try:  # remove the buttons so the signal cannot be pressed twice
                await self.call("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": msg["message_id"],
                                                          "reply_markup": {"inline_keyboard": []}})
            except Exception:  # noqa: BLE001
                pass
        await self._reply(chat_id, text, msg.get("message_id"))

    async def _command(self, msg: dict) -> None:
        chat_id = (msg.get("chat") or {}).get("id")
        text = str(msg.get("text", "")).strip().split("@")[0].lower()
        if not self._authorized(chat_id):
            if text.startswith("/"):
                await self._reply(chat_id, f"Not authorized. Your chat id is <code>{_e(chat_id)}</code>.")
            return
        if text in ("/start", "/help"):
            await self._reply(chat_id, "🟡 <b>VX Trading</b>\n/status — الحالة / status\n/stop — إيقاف طارئ / emergency stop\n"
                                       "إشارات الوضع اليدوي تصلك هنا بأزرار تنفيذ وتجاهل.")
        elif text == "/status":
            await self._reply(chat_id, self.status_text())
        elif text == "/stop":
            from app.services.monitor import activate_kill_switch

            await activate_kill_switch(self.rt, f"Telegram /stop by {msg.get('from', {}).get('id')}", by="telegram")
            await self._reply(chat_id, "🛑 تم الإيقاف الطارئ. لا صفقات جديدة.\nالاستئناف من لوحة التحكم فقط (مشرف).")

    def status_text(self) -> str:
        rt = self.rt
        st = rt.mt5_store.status()
        acct = st.get("account") or {}
        ks = state.kill_switch()
        with session_scope() as s:
            pending = s.scalar(select(func.count()).select_from(TradeProposal).where(TradeProposal.status == "awaiting_manual")) or 0
            open_pos = s.scalar(select(func.count()).select_from(Position).where(Position.status == "open")) or 0
        lines = [
            "🟡 <b>VX Trading — status</b>",
            f"{'🛑 التداول متوقف (kill switch)' if ks.get('active') else '🟢 التداول يعمل'}",
            f"التنفيذ: {rt.router.venue} / {rt.router.mode}",
            f"جسر MT5: {'متصل online' if st.get('online') else 'غير متصل offline'}",
        ]
        if acct:
            lines.append(f"الحساب: {_e(acct.get('mode'))} · {_e(acct.get('equity'))} {_e(acct.get('currency'))}")
        lines += [f"صفقات مفتوحة: {open_pos}", f"إشارات تنتظرك: {pending}"]
        return "\n".join(lines)
