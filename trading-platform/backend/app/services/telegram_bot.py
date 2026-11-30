"""Telegram bot: Execute / Dismiss buttons for manual signals, plus /status and /stop.

* Long polling (getUpdates): works from a home PC, no public URL or webhook needed.
* Only the configured TELEGRAM_CHAT_ID may act; every other chat is refused and ignored.
* Buttons call the same code path as the dashboard (ExecutionRouter.confirm / dismiss), so all
  re-validation applies (expiry, price drift, kill switch, demo-only for MT5).
* /stop activates the emergency kill switch. Resuming trading is only possible from the dashboard,
  except in signals-only mode (nothing is executed there), where /resume asks for a confirmation button.
* Headless operation (Linux server without a dashboard): /validate runs every strategy through the
  validation pipeline and offers an "Activate" button for each one that PASSED (the human approval gate);
  /strategies lists them; /signals switches to signals-only mode.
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
HELP = ("🟡 <b>VX Trading</b>\n"
        "/status — الحالة / status\n"
        "/validate — اختبار كل الاستراتيجيات وتفعيل الناجحة / validate strategies\n"
        "/strategies — الاستراتيجيات المفعّلة / active strategies\n"
        "/auto — وضع تلقائي: اختبار أسبوعي وتفعيل الناجحة / auto mode\n"
        "/why — ليش ما وصلت صفقة؟ آخر تحليل وسببه / why no trade\n"
        "/open — الإشارات المفتوحة ونتيجتها الآن / open signals\n"
        "/report — تقرير النتائج (آخر 30 يوم) / performance\n"
        "/balance 10100 — رصيدك لحساب اللوت / sizing balance\n"
        "/broker XAUUSDm — اسم الرمز عند وسيطك / broker symbol\n"
        "/sell — تفعيل أو إيقاف صفقات البيع / enable sell signals\n"
        "/signals — وضع «إشارات فقط» / signals-only mode\n"
        "/stop — إيقاف طارئ / emergency stop\n"
        "/resume — استئناف (وضع الإشارات فقط) / resume\n"
        "الإشارات تصلك هنا تلقائياً.")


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
        if not mt5_info and hasattr(self.rt.market.provider, "lot_info"):
            mt5_info = self.rt.market.provider.lot_info(info["symbol"])
        size = f"{lots_for(info['quantity'], mt5_info)} lot" if mt5_info and info.get("venue") in ("mt5", "signals") else f"{info['quantity']:.6g}"
        try:
            exp = datetime.fromisoformat(info["expires_at"])
            mins = max(0, int((exp - datetime.now(UTC)).total_seconds() // 60))
        except (KeyError, ValueError):
            mins = None
        venue = {"mt5": "MT5 DEMO", "signals": "SIGNAL"}.get(info.get("venue"), "PAPER")
        if not buttons:
            return self._signal_card(info, buy, size), None
        text = (
            f"🟡 <b>VX Trading</b> — إشارة جديدة / New signal\n\n"
            f"<b>{_e(info['symbol'])}</b>  {'🟢 شراء BUY' if buy else '🔴 بيع SELL'}\n"
            f"الدخول Entry: <code>{info['entry']:.5g}</code>\n"
            f"وقف الخسارة SL: <code>{info['stop_loss']:.5g}</code>\n"
            f"جني الأرباح TP: <code>{info['take_profit']:.5g}</code>\n"
            f"الحجم Size: <code>{_e(size)}</code>  ·  {venue}\n"
            + (f"⏳ تنتهي خلال {mins} دقيقة / expires in {mins} min\n" if mins is not None else "")
            + (f"R:R <code>{info['reward_risk']:.2f}</code> · مخاطرة 0.5% من الحساب / 0.5% risk\n" if info.get("reward_risk") else "")
            + "\nكل الوكلاء المطلوبين وافقوا. يُعاد فحص السعر عند التنفيذ.\n"
            + "<i>ليست نصيحة مالية ولا ربح مضمون · Not financial advice</i>"
        )
        pid = info["proposal_id"]
        markup = {"inline_keyboard": [[{"text": "✅ تنفيذ Execute", "callback_data": f"x:{pid}"},
                                       {"text": "❌ تجاهل Dismiss", "callback_data": f"d:{pid}"}]]}
        return text, markup

    def _signal_card(self, info: dict, buy: bool, size: str) -> str:
        """Signals-only message: the professional card (entry zone, TP1-3, score, agent checklist, reason)."""
        from app.services import signal_assist, signal_format

        sig = signal_format.build(info["proposal_id"], size, signal_assist.broker_symbol(info["symbol"]))
        return signal_format.card(sig, signal_assist.prefs().get("lang", "ar"))

    def _authorized(self, chat_id) -> bool:
        return str(chat_id) == str(self.rt.settings.telegram_chat_id)

    # ------------------------------------------------------------------ incoming
    COMMANDS = [("start", "القائمة الرئيسية"), ("market", "نظرة على السوق"), ("gold", "تحليل الذهب"),
                ("scan", "فحص الأسواق الآن"), ("signals", "الإشارات النشطة"), ("agents", "قرارات الوكلاء"),
                ("performance", "الأداء"), ("history", "الإشارات السابقة"), ("why", "ليش ما في صفقة؟"),
                ("news", "الأخبار والأحداث"), ("risk", "إعدادات المخاطرة"), ("settings", "الإعدادات"),
                ("btc", "تحليل البيتكوين"), ("forex", "تحليل اليورو/دولار"), ("pause", "إيقاف الإشارات مؤقتاً"),
                ("resume", "استئناف"), ("status", "حالة النظام"), ("auto", "الوضع التلقائي"),
                ("validate", "اختبار الاستراتيجيات"), ("sell", "إشارات البيع"), ("stop", "إيقاف طارئ"),
                ("help", "المساعدة")]

    async def poll_once(self) -> int:
        if not self.configured:
            return 0
        if not getattr(self, "_menu_set", False):  # the "/" command menu in the Telegram app
            try:
                await self.call("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in self.COMMANDS]})
                self._menu_set = True
            except Exception:  # noqa: BLE001 - cosmetic; retried on the next poll
                pass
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
        if action in ("m", "k", "g"):
            await self._ui_callback(cq, action, pid, chat_id)
            return
        if action in ("a", "r", "u", "s"):
            await self._admin_callback(cq, action, pid, chat_id, msg)
            return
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
        parts = str(msg.get("text", "")).strip().split()
        text = (parts[0].split("@")[0].lower()) if parts else ""
        args = parts[1:]
        if not self._authorized(chat_id):
            if text.startswith("/"):
                await self._reply(chat_id, f"Not authorized. Your chat id is <code>{_e(chat_id)}</code>.")
            return
        if await self._ui_command(chat_id, text, args):
            return
        if text == "/status":
            await self._reply(chat_id, self.status_text())
        elif text == "/stop":
            from app.services.monitor import activate_kill_switch

            await activate_kill_switch(self.rt, f"Telegram /stop by {msg.get('from', {}).get('id')}", by="telegram")
            await self._reply(chat_id, "🛑 تم الإيقاف الطارئ. لا إشارات ولا صفقات جديدة.\n"
                                       "للاستئناف: /resume في وضع «إشارات فقط»، وإلا من لوحة التحكم (مشرف).")
        elif text == "/resume":
            from app.services import telegram_ui as ui

            if ui.paused():
                ui.set_paused(False, f"telegram:{chat_id}"[:32])
                await self._reply(chat_id, ui.L("▶️ تم استئناف الإشارات.", "▶️ Signals resumed."))
            if state.kill_switch().get("active") or not ui.paused():
                await self._resume_prompt(chat_id)
        elif text == "/strategies":
            await self._reply(chat_id, self.strategies_text())
        elif text == "/validate":
            await self._validate(chat_id, args)
        elif text == "/auto":
            await self._auto(chat_id, args)
        elif text in ("/why", "/ليش"):
            await self._reply(chat_id, self.why_text())
        elif text in ("/open", "/signals"):
            from app.services import signal_assist

            await self._reply(chat_id, await signal_assist.open_text(self.rt))
        elif text in ("/report", "/performance"):
            from app.services import signal_assist

            days = int(args[0]) if args and args[0].isdigit() and 1 <= int(args[0]) <= 365 else 30
            await self._reply(chat_id, signal_assist.report_text(days))
        elif text == "/balance":
            await self._balance(chat_id, args)
        elif text == "/broker":
            await self._broker(chat_id, args)
        elif text == "/sell":
            await self._sell(chat_id, args)

    async def _send(self, chat_id, text: str, markup: dict | None = None) -> None:
        body = {"chat_id": chat_id, "text": text[:4096], "parse_mode": "HTML", "disable_web_page_preview": True}
        if markup:
            body["reply_markup"] = markup
        await self.call("sendMessage", body)

    async def _ui_command(self, chat_id, text: str, args: list[str]) -> bool:
        """Menu-style commands (see app/services/telegram_ui.py). Returns True when handled."""
        from app.services import telegram_ui as ui

        if text == "/start":
            await self._send(chat_id, ui.start_text(self.rt), ui.main_menu())
        elif text == "/help":
            await self._send(chat_id, ui.help_text(), ui.main_menu())
        elif text in ("/gold", "/btc", "/forex"):
            sym = ui.ANALYSIS[text[1:]]
            if text == "/gold":
                sym = next((w for w in self.rt.settings.watchlist if w.upper().startswith("XAU")), sym)
            await self._send(chat_id, ui.L("⏳ جاري التحليل...", "⏳ Analysing..."))
            await self._send(chat_id, await ui.analysis_text(self.rt, args[0].upper() if args else sym))
        elif text == "/market":
            for sym in self.rt.settings.watchlist[:3]:
                await self._send(chat_id, await ui.analysis_text(self.rt, sym))
        elif text == "/scan":
            await self._send(chat_id, ui.L("⏳ جاري الفحص...", "⏳ Scanning..."))
            await self._send(chat_id, await ui.scan_text(self.rt))
        elif text == "/agents":
            await self._send(chat_id, ui.agents_text())
        elif text == "/history":
            await self._send(chat_id, ui.history_text())
        elif text == "/news":
            await self._send(chat_id, ui.news_text())
        elif text == "/risk":
            await self._send(chat_id, *ui.risk_view())
        elif text == "/settings":
            await self._send(chat_id, *ui.settings_view(self.rt))
        elif text == "/pause":
            ui.set_paused(True, f"telegram:{chat_id}"[:32])
            await self._send(chat_id, ui.L("⏸ أُوقفت الإشارات الجديدة مؤقتاً. الإشارات المفتوحة تبقى تحت المتابعة. للاستئناف: /resume",
                                           "⏸ New signals paused. Open signals are still monitored. Resume: /resume"))
        else:
            return False
        return True

    async def _ui_callback(self, cq: dict, action: str, data: str, chat_id) -> None:
        from app.services import auto_validation, signal_assist
        from app.services import telegram_ui as ui

        who = f"telegram:{(cq.get('from') or {}).get('id', '')}"[:32]
        await self.call("answerCallbackQuery", {"callback_query_id": cq["id"]})
        if action == "m":  # main-menu button -> same as the command
            cmd = "/" + data
            if cmd == "/performance":
                await self._send(chat_id, ui.performance_text())
            elif cmd == "/why":
                await self._send(chat_id, self.why_text())
            elif cmd == "/signals":
                await self._send(chat_id, await signal_assist.open_text(self.rt))
            else:
                await self._ui_command(chat_id, cmd, [])
        elif action == "k":  # risk option
            key, _, val = data.partition(":")
            try:
                msg = ui.apply_risk(key, float(val), who)
            except ValueError as exc:
                msg = f"⛔ {_e(exc)}"
            await self._send(chat_id, msg)
            await self._send(chat_id, *ui.risk_view())
        elif action == "g":  # settings toggles
            if data == "lang":
                signal_assist.set_pref("lang", "ar" if signal_assist.prefs().get("lang") == "en" else "en", who)
            elif data == "auto":
                if auto_validation.settings()["enabled"]:
                    auto_validation.disable(who)
                else:
                    await self._auto(chat_id, [])  # asks for the explicit approval button
                    return
            elif data == "sell":
                if state.risk_config().allow_short:
                    await self._sell(chat_id, ["off"])
                else:
                    await self._sell(chat_id, [])  # asks for the explicit approval button
                    return
            elif data == "pause":
                ui.set_paused(not ui.paused(), who)
            await self._send(chat_id, *ui.settings_view(self.rt))

    # ------------------------------------------------------------------ headless administration
    def _admin_id(self) -> str:
        from app.models import User

        with session_scope() as s:
            u = s.scalar(select(User).where(User.role == "admin").order_by(User.created_at))
            return u.id if u else "telegram"

    async def _resume_prompt(self, chat_id) -> None:
        if not state.kill_switch().get("active"):
            await self._reply(chat_id, "🟢 النظام يعمل أصلاً / already running.")
            return
        if self.rt.router.venue != "signals":
            await self._reply(chat_id, "⛔ الاستئناف من تيليجرام متاح فقط في وضع «إشارات فقط» (لا تنفيذ). استأنف من لوحة التحكم.")
            return
        await self.call("sendMessage", {"chat_id": chat_id, "parse_mode": "HTML", "text":
                                        "استئناف إرسال الإشارات؟ / Resume signals?",
                                        "reply_markup": {"inline_keyboard": [[{"text": "▶️ نعم، استأنف / Resume", "callback_data": "r:yes"}]]}})

    def validation_body(self, symbol: str | None = None):
        from app.api.routes import ValidateAllIn

        symbol = (symbol or (self.rt.settings.watchlist or ["XAUUSD"])[0]).upper()
        spread = self.rt.settings.assumed_spread_pct if self.rt.settings.market_data_provider == "twelvedata" else 0.02
        return ValidateAllIn(symbol=symbol, timeframe="1h", days=1200, fee_pct=0.0, spread_pct=spread, slippage_pct=0.02,
                             starting_capital=max(50.0, min(10_000_000.0, self.rt.settings.paper_starting_balance)))

    async def _validate(self, chat_id, args: list[str]) -> None:
        from app.api.routes import start_validate_all

        try:
            body = self.validation_body(args[0] if args else None)
            symbol = body.symbol
            await self._reply(chat_id, f"⏳ جاري تحميل تاريخ {_e(symbol)} واختبار كل الاستراتيجيات... قد يأخذ عدة دقائق.")

            from types import SimpleNamespace

            async def done(job):
                await self._send_validation(chat_id, job)

            res = await start_validate_all(body, SimpleNamespace(id=self._admin_id()), on_done=done)
        except Exception as exc:  # noqa: BLE001 - report the reason (e.g. no history, job already running)
            await self._reply(chat_id, f"⛔ تعذّر بدء الاختبار / could not start: {_e(getattr(exc, 'detail', exc))}")
            return
        await self._reply(chat_id, f"🧪 بدأ الاختبار على {res['bars']} شمعة ساعة ({_e(res['data_source'])}). سأرسل لك النتيجة هنا.")

    async def _send_validation(self, chat_id, job: dict) -> None:
        from app.services import auto_validation

        if job.get("status") != "done":
            await self._reply(chat_id, f"⛔ فشل الاختبار / validation failed: {_e(job.get('error'))}")
            if auto_validation.applies(self.rt):
                auto_validation.retry_later()
            return
        auto = auto_validation.applies(self.rt)
        if auto:
            auto_validation.mark_run()
        if state.risk_config().allow_short:
            state.set_state("shorts_validation", {"pending": False})  # this run validated both directions
        applied = auto_validation.apply_results(job, f"auto:{self._admin_id()}"[:32]) if auto else None
        lines = ["🧪 <b>نتيجة اختبار الاستراتيجيات</b> (بيانات تاريخية، ليست ضماناً للمستقبل)"]
        buttons = []
        for r in job["results"]:
            if r.get("status") == "error":
                lines.append(f"⚠️ {_e(r['strategy'])}: {_e(r.get('error'))}")
                continue
            ok = r["status"] == "awaiting_approval"
            pf = "∞" if r.get("profit_factor") is None and r.get("trades") else (f"{r['profit_factor']:.2f}" if r.get("profit_factor") is not None else "—")
            lines.append(f"{'✅' if ok else '❌'} <b>{_e(r['name'])}</b>: {r['trades']} صفقة · PF {pf} · "
                         f"{r['total_return_pct']:+.1f}% · DD {r['max_drawdown_pct']:.1f}%")
            if ok and not auto:
                buttons.append([{"text": f"✅ تفعيل {r['name']} v{r['version']}"[:60], "callback_data": f"a:{r['strategy']}:{r['version']}"}])
        if applied is not None:
            on = [r["name"] for r in applied["activated"]]
            off = [r["name"] for r in applied["deactivated"]]
            lines.append("\n🤖 <b>الوضع التلقائي</b>:")
            lines.append("✅ فُعّلت تلقائياً: " + _e("، ".join(on)) if on else "لم تنجح أي استراتيجية، فلا إشارات حتى الاختبار القادم.")
            if off:
                lines.append("⏸ أُوقفت (فشلت في الاختبار الجديد): " + _e("، ".join(off)))
            lines.append("الإشارات تصلك هنا تلقائياً. الاختبار القادم بعد 7 أيام.")
        elif buttons:
            lines.append("\nاضغط زر التفعيل للاستراتيجية التي توافق عليها. لن تُرسل إشارات إلا من استراتيجية مفعّلة.")
        else:
            lines.append("\nلم تنجح أي استراتيجية في كل المعايير، لذلك لن تُرسل إشارات. هذا تصرف حماية مقصود.")
        body = {"chat_id": chat_id, "parse_mode": "HTML", "text": "\n".join(lines)[:4000]}
        if buttons:
            body["reply_markup"] = {"inline_keyboard": buttons}
        await self.call("sendMessage", body)

    async def _balance(self, chat_id, args: list[str]) -> None:
        from app.services import signal_assist

        if not args:
            bal = signal_assist.prefs()["balance"]
            await self._reply(chat_id, f"💰 رصيد حساب اللوت: {bal if bal else self.rt.settings.paper_starting_balance}\n"
                                       "لتغييره: /balance 10100")
            return
        try:
            v = float(args[0].replace(",", ""))
            signal_assist.set_balance(v, f"telegram:{chat_id}"[:32])
        except ValueError:
            await self._reply(chat_id, "⛔ اكتب رقماً بين 50 و 10,000,000، مثل: /balance 10100")
            return
        await self._reply(chat_id, f"✅ تم. اللوت سيُحسب على رصيد {v:,.2f}$ بمخاطرة 0.5% لكل صفقة.")

    async def _broker(self, chat_id, args: list[str]) -> None:
        from app.services import signal_assist

        sym = (self.rt.settings.watchlist or ["XAUUSD"])[0]
        if not args:
            await self._reply(chat_id, f"🏷 الرمز في رسائلك: {_e(signal_assist.broker_symbol(sym))}\n"
                                       "لتغييره لاسم الرمز عند وسيطك: /broker XAUUSDm")
            return
        name = "".join(ch for ch in args[0] if ch.isalnum() or ch in "._-#")[:24]
        if not name:
            await self._reply(chat_id, "⛔ مثال: /broker XAUUSDm")
            return
        signal_assist.set_broker_symbol(sym, name, f"telegram:{chat_id}"[:32])
        await self._reply(chat_id, f"✅ تم. الإشارات ستظهر باسم <b>{_e(name)}</b> (نفس سعر {_e(sym)}).")

    async def _sell(self, chat_id, args: list[str]) -> None:
        cfg = state.risk_config()
        if args and args[0].lower() in ("off", "ايقاف", "إيقاف"):
            state.update_risk_config({"allow_short": False}, f"telegram:{chat_id}"[:32])
            state.set_state("shorts_validation", {"pending": False})
            await self._reply(chat_id, "⏸ أُوقفت إشارات البيع. ستصلك إشارات الشراء فقط.")
            return
        if cfg.allow_short:
            pending = state.get_state("shorts_validation", {}).get("pending", False)
            await self._reply(chat_id, "🔴 إشارات البيع مفعّلة" + (" (بانتظار انتهاء الاختبار)" if pending else "") + ".\nللإيقاف: /sell off")
            return
        await self.call("sendMessage", {"chat_id": chat_id, "parse_mode": "HTML", "text": (
            "🔴 <b>تفعيل إشارات البيع</b>\n"
            "• يرسل إشارات بيع عندما يتجه الذهب للهبوط، إضافة لإشارات الشراء.\n"
            "• يُعاد اختبار الاستراتيجيات على البيع والشراء معاً أولاً، ولا تُرسل أي إشارة بيع قبل نجاح الاختبار.\n"
            "• في وضع «إشارات فقط» لا تُنفَّذ أي صفقة.\n\nهل توافق؟"),
            "reply_markup": {"inline_keyboard": [[{"text": "✅ موافق، فعّل البيع", "callback_data": "s:on"}]]}})

    async def _auto(self, chat_id, args: list[str]) -> None:
        from app.services import auto_validation

        if args and args[0].lower() in ("off", "stop", "ايقاف", "إيقاف"):
            auto_validation.disable(f"telegram:{chat_id}"[:32])
            await self._reply(chat_id, "⏸ أُوقف الوضع التلقائي. الاستراتيجيات المفعّلة تبقى كما هي، والتفعيل يدوي من /validate.")
            return
        st = auto_validation.settings()
        if st["enabled"]:
            await self._reply(chat_id, f"🤖 الوضع التلقائي يعمل. آخر اختبار: {_e(st['last_run_at'] or 'قريباً')}.\nللإيقاف: /auto off")
            return
        await self.call("sendMessage", {"chat_id": chat_id, "parse_mode": "HTML", "text": (
            "🤖 <b>الوضع التلقائي</b>\n"
            "• يختبر كل الاستراتيجيات الآن ثم كل 7 أيام تلقائياً.\n"
            "• يفعّل تلقائياً كل استراتيجية <b>تنجح في كل معايير الاختبار</b> (المعايير لا تُخفَّف أبداً).\n"
            "• يوقف أي استراتيجية تفشل في الاختبار الجديد.\n"
            "• يعمل فقط في وضع «إشارات فقط»: لا تُنفّذ أي صفقة، تصلك الإشارات هنا.\n"
            "• للإيقاف في أي وقت: /auto off\n\nهل توافق؟"),
            "reply_markup": {"inline_keyboard": [[{"text": "✅ موافق، فعّل الوضع التلقائي", "callback_data": "u:yes"}]]}})

    async def run_auto_validation(self, chat_id=None) -> None:
        """Scheduled run (and the first run after /auto). Results are applied in _send_validation."""
        from types import SimpleNamespace

        from app.api.routes import start_validate_all
        from app.services import auto_validation

        scheduled = chat_id is None
        chat_id = chat_id or self.rt.settings.telegram_chat_id
        try:
            await start_validate_all(self.validation_body(), SimpleNamespace(id=self._admin_id()),
                                     on_done=lambda job: self._send_validation(chat_id, job))
        except Exception as exc:  # noqa: BLE001 - e.g. a manual run in progress (its result is applied too) or no data
            detail = str(getattr(exc, "detail", exc))
            if "already in progress" in detail:
                if not scheduled:
                    await self._reply(chat_id, "⏳ يوجد اختبار جارٍ الآن، وسأطبّق نتيجته تلقائياً عند انتهائه.")
            else:
                await self._reply(chat_id, f"⚠️ تعذّر الاختبار التلقائي، سأحاول بعد 6 ساعات: {_e(detail[:200])}")
                auto_validation.retry_later()
            return
        await self._reply(chat_id, "🤖 بدأ الاختبار التلقائي للاستراتيجيات. سأرسل لك النتيجة هنا.")

    async def _admin_callback(self, cq: dict, action: str, data: str, chat_id, msg: dict) -> None:
        from app.services import learning

        who = f"telegram:{(cq.get('from') or {}).get('id', '')}"[:32]
        if action == "s":
            state.update_risk_config({"allow_short": True}, who)
            state.set_state("shorts_validation", {"pending": True})
            await self.call("answerCallbackQuery", {"callback_query_id": cq["id"], "text": "OK"})
            if msg.get("message_id"):
                try:
                    await self.call("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": msg["message_id"],
                                                              "reply_markup": {"inline_keyboard": []}})
                except Exception:  # noqa: BLE001
                    pass
            await self._reply(chat_id, "🔴 تم تفعيل البيع. سأعيد اختبار الاستراتيجيات الآن على البيع والشراء؛ "
                                       "إشارات البيع تبدأ فقط بعد نجاح الاختبار.")
            from app.services import auto_validation

            if auto_validation.applies(self.rt):
                await self.run_auto_validation(chat_id)
            else:
                await self._validate(chat_id, [])
            return
        if action == "u":
            from app.services import auto_validation

            if self.rt.router.venue != "signals":
                from app.execution.router import set_execution_settings

                set_execution_settings("signals", "manual", self.rt.settings, self._admin_id())
            auto_validation.enable(who)
            text = "🤖 تم تفعيل الوضع التلقائي."
            await self.call("answerCallbackQuery", {"callback_query_id": cq["id"], "text": text})
            if msg.get("message_id"):
                try:
                    await self.call("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": msg["message_id"],
                                                              "reply_markup": {"inline_keyboard": []}})
                except Exception:  # noqa: BLE001
                    pass
            await self._reply(chat_id, text)
            await self.run_auto_validation(chat_id)
            return
        if action == "a":
            key, _, ver = data.partition(":")
            try:
                res = learning.activate_version(key, int(ver), self._admin_id())
                state.audit("strategy.activate", who, key, {**res, "via": "telegram"})
                text = f"✅ تم تفعيل {_e(key)} v{_e(ver)}. ستصلك الإشارات عندما يوافق جميع الوكلاء."
            except (PermissionError, ValueError, AttributeError):
                text = "⛔ لا يمكن تفعيل هذه النسخة (لم تنجح في الاختبار) / cannot activate"
        else:  # resume (signals-only mode)
            ks = state.kill_switch()
            if not ks.get("active"):
                text = "🟢 النظام يعمل أصلاً / already running."
            elif self.rt.router.venue != "signals":
                text = "⛔ الاستئناف من تيليجرام متاح فقط في وضع «إشارات فقط»."
            else:
                state.set_state("kill_switch", {**state.KILL_DEFAULT, "policy": ks.get("policy", "keep_protective"),
                                                "last_resumed_at": datetime.now(UTC).isoformat(), "last_resumed_by": who,
                                                "previous_reason": ks.get("reason")})
                state.audit("kill_switch.resume", who, details={"previous": ks, "via": "telegram", "venue": "signals"})
                from app.services.events import bus

                bus.publish("killswitch", state.kill_switch())
                text = "▶️ تم الاستئناف. الإشارات تعمل من جديد."
        await self.call("answerCallbackQuery", {"callback_query_id": cq["id"], "text": text[:190]})
        if msg.get("message_id"):
            try:
                await self.call("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": msg["message_id"],
                                                          "reply_markup": {"inline_keyboard": []}})
            except Exception:  # noqa: BLE001
                pass
        await self._reply(chat_id, text)

    def why_text(self) -> str:
        """Plain-language explanation of the latest scan: why a trade was (not) sent."""
        from app.models import ConsensusResult, TradingSignal
        from app.services import learning

        rt = self.rt
        lines = ["🔎 <b>ليش ما وصلت صفقة؟</b>"]
        if state.kill_switch().get("active"):
            lines.append("🛑 الإيقاف الطارئ مفعّل. أرسل /resume للاستئناف.")
        active = [k for k, v in learning.strategy_status().items() if v["status"] == "validated"]
        if not active:
            lines.append("⚠️ لا توجد استراتيجية مفعّلة، فلن تُرسل إشارات. أرسل /auto أو /validate.")
        else:
            lines.append(f"الاستراتيجية المفعّلة: {_e('، '.join(active))}")
        scan = getattr(rt.orchestrator, "last_scan", None) or {}
        if not scan:
            lines.append("لم يكتمل أي فحص بعد (الفحص كل 5 دقائق).")
        else:
            try:
                mins = int((datetime.now(UTC) - datetime.fromisoformat(scan["at"])).total_seconds() // 60)
                lines.append(f"آخر فحص: قبل {mins} دقيقة")
            except (KeyError, ValueError):
                pass
            if scan.get("skipped") == "market closed":
                lines.append("🌙 السوق مغلق الآن (عطلة أو استراحة يومية). لا إشارات حتى يفتح.")
            elif scan.get("skipped"):
                lines.append(f"تم التخطي: {_e(scan['skipped'])}")
            for sym, r in (scan.get("results") or {}).items():
                if r.get("error"):
                    lines.append(f"• {_e(sym)}: ⚠️ خطأ: {_e(str(r['error'])[:150])}")
                elif r.get("blocked"):
                    lines.append(f"• {_e(sym)}: ⚠️ مشكلة في بيانات السعر، لا تحليل: {_e('; '.join(r['blocked'])[:200])}")
                elif r.get("candidates") == 0:
                    lines.append(f"• {_e(sym)}: ⏳ السوق لم يحقق شروط الاستراتيجية بعد (لا توجد فرصة دخول الآن). "
                                 "هذا الوضع الطبيعي معظم الوقت.")
                elif r.get("skipped"):
                    lines.append(f"• {_e(sym)}: الفرصة الحالية فُحصت مسبقاً، بانتظار فرصة جديدة.")
                elif r.get("pre_vote_risk_block"):
                    lines.append(f"• {_e(sym)}: 🛡 إدارة المخاطر رفضت الفرصة: {_e('; '.join(r['pre_vote_risk_block'])[:200])}")
                elif r.get("decision") == "TRADE":
                    lines.append(f"• {_e(sym)}: ✅ وافق الجميع وأُرسلت الإشارة.")
                elif r.get("decision"):
                    lines.append(f"• {_e(sym)}: ❌ فرصة رُفضت من الوكلاء (التفاصيل بالأسفل).")
        with session_scope() as s:
            since = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
            n_sig = s.scalar(select(func.count()).select_from(TradingSignal).where(TradingSignal.created_at >= since)) or 0
            last = s.scalar(select(ConsensusResult).order_by(ConsensusResult.created_at.desc()))
            if last:
                p = s.get(TradeProposal, last.proposal_id)
                when = last.created_at if last.created_at.tzinfo else last.created_at.replace(tzinfo=UTC)
                hrs = (datetime.now(UTC) - when).total_seconds() / 3600
                lines.append(f"\nآخر فرصة وصلت للتصويت: {_e(p.symbol if p else '')} "
                             f"{'شراء' if p and p.direction == 'long' else 'بيع'} قبل {hrs:.1f} ساعة — "
                             f"{'✅ أُرسلت' if last.final_decision == 'TRADE' else '❌ رُفضت'} "
                             f"({last.approved_count}/{last.required_count} موافقة)")
                if last.final_decision != "TRADE":
                    for reason in (last.reasons or [])[:4]:
                        lines.append(f"  - {_e(str(reason)[:160])}")
            else:
                lines.append("\nلم تصل أي فرصة للتصويت بعد.")
        lines.append(f"فرص الدخول التي ظهرت اليوم: {n_sig}")
        lines.append("<i>النظام لا يرسل إلا إذا تحققت شروط الاستراتيجية ووافق كل الوكلاء — قلة الصفقات مقصودة لحماية حسابك.</i>")
        return "\n".join(lines)

    def strategies_text(self) -> str:
        from app.services import learning

        st = learning.strategy_status()
        active = [f"✅ {_e(k)} v{v['version']}" for k, v in st.items() if v["status"] == "validated"]
        lines = ["📊 <b>الاستراتيجيات / strategies</b>"]
        lines += active or ["لا توجد استراتيجية مفعّلة. أرسل /validate لاختبارها."]
        lines.append(f"غير مفعّلة: {len(st) - len(active)}")
        return "\n".join(lines)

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
        ]
        if rt.settings.market_data_provider == "mt5":
            lines.append(f"جسر MT5: {'متصل online' if st.get('online') else 'غير متصل offline'}")
        else:
            prov = rt.market.provider
            err = rt.market.last_error or getattr(prov, "last_error", None)
            lines.append(f"الأسعار: {_e(getattr(prov, 'label', prov.name))} — {'⚠️ ' + _e(err[:150]) if err else '🟢 تعمل'}")
            if hasattr(prov, "usage"):
                u = prov.usage()
                lines.append(f"رصيد الطلبات اليوم: {u['day_used']}/{u['day_limit']}")
            lines.append(f"السوق: {'مفتوح' if prov.is_market_open() else 'مغلق'}")
        if acct:
            lines.append(f"الحساب: {_e(acct.get('mode'))} · {_e(acct.get('equity'))} {_e(acct.get('currency'))}")
        if rt.router.venue == "signals":
            from app.services.shadow import open_signal_symbols, track_record

            tr = track_record(limit=500)
            lines += [f"إشارات مفتوحة: {len(open_signal_symbols())}",
                      f"النتائج: {tr['wins']} رابحة / {tr['losses']} خاسرة · {tr['total_r']:+.2f}R (افتراضية)"]
        else:
            lines += [f"صفقات مفتوحة: {open_pos}", f"إشارات تنتظرك: {pending}"]
        lines.append(self.strategies_text().split("\n", 1)[1])
        return "\n".join(lines)
