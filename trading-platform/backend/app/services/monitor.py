"""Autonomous monitoring: position management, health checks, automatic safety
restrictions (kill switch), equity snapshots, shadow resolution, retention."""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from app.db import session_scope
from app.execution.portfolio import get_paper_account, open_positions, reconcile
from app.models import AgentActivity, ApiUsage, MarketSnapshot, Order, SystemLog
from app.services import learning, shadow, state
from app.services.events import bus

log = logging.getLogger(__name__)

RETENTION_DAYS = {"system_logs": 90, "api_usage": 180, "market_snapshots": 30, "agent_activity": 60}


async def activate_kill_switch(rt, reason: str, by: str = "system", policy: str | None = None) -> dict:
    ks = state.kill_switch()
    if ks.get("active"):
        return ks
    policy = policy or ks.get("policy") or "keep_protective"
    cancelled = rt.execution.cancel_pending_entries() + rt.mt5.cancel_pending()
    ks = {"active": True, "reason": reason, "activated_at": datetime.now(UTC).isoformat(), "activated_by": by,
          "policy": policy, "cancelled_entry_orders": cancelled}
    closed = []
    if policy == "close_all":
        ks["mt5_close_commands"] = rt.mt5.queue_close_all()
        with session_scope() as s:
            acct = get_paper_account(s, rt.settings.paper_starting_balance)
            ids = [(p.id, p.symbol) for p in open_positions(s, acct.id)]
        for pid, sym in ids:
            try:
                book = await rt.market.provider.get_order_book(sym, 100)
                closed.append(await rt.execution.close_position(pid, book.mid, book, reason="emergency_close"))
            except Exception as exc:  # noqa: BLE001 - keep protective orders if we cannot exit safely
                closed.append({"position_id": pid, "error": f"could not close safely, protective orders kept: {exc}"})
        ks["closed_positions"] = closed
    state.set_state("kill_switch", ks)
    state.risk_event("kill_switch", "critical", f"Emergency kill switch activated: {reason}", ks)
    state.audit("kill_switch.activate", None if by == "system" else by, details=ks)
    bus.publish("killswitch", ks)
    await rt.notifier.notify("emergency", "EMERGENCY KILL SWITCH ACTIVATED",
                             f"Reason: {reason}. New positions disabled; pending entries cancelled ({cancelled}). "
                             f"Existing positions policy: {policy}. Explicit authorization required to resume.", "critical")
    return ks


class Monitor:
    def __init__(self, rt):
        self.rt = rt
        self.stale_since: datetime | None = None
        self.consecutive_veto_errors = 0

    async def _prices(self) -> tuple[dict, dict]:
        with session_scope() as s:
            acct = get_paper_account(s, self.rt.settings.paper_starting_balance)
            symbols = sorted({p.symbol for p in open_positions(s, acct.id)})
        prices, books = {}, {}
        for sym in symbols:
            lp = self.rt.market.live_prices.get(sym)
            if lp and (datetime.now(UTC) - lp["ts"]).total_seconds() < 10:
                prices[sym] = {"bid": lp["bid"], "ask": lp["ask"], "last": lp["price"]}
                continue
            try:
                book = await self.rt.market.provider.get_order_book(sym, 50)
                prices[sym] = {"bid": book.best_bid, "ask": book.best_ask, "last": book.mid}
                books[sym] = book
            except Exception:  # noqa: BLE001
                continue
        return prices, books

    async def manage_positions(self) -> None:
        prices, books = await self._prices()
        if prices:
            await self.rt.execution.manage(prices, books)
        rt = self.rt
        rt.router.expire_manual()
        rt.mt5.expire_commands()
        closed, unexpected = rt.mt5.reconcile()
        for e in closed:
            bus.publish("position.closed", e)
            cat = "stop_loss" if e["reason"] == "stop_loss" else "take_profit" if e["reason"] == "take_profit" else "position_closed"
            await rt.notifier.notify(cat, f"MT5 demo position closed: {e['symbol']} ({e['reason']})",
                                     f"Exit {e['exit_price']}, P&L {e['pnl']:+.2f} (demo account).")
        if unexpected and not state.kill_switch_active():
            state.risk_event("unexpected_orders", "critical", f"Unexpected MT5 positions with Aegis magic: {unexpected}")
            await activate_kill_switch(rt, f"unexpected MT5 positions detected: {unexpected}")

    async def snapshot_equity(self) -> None:
        from app.models import EquitySnapshot

        if self.rt.router.venue == "mt5" and self.rt.mt5_store.account:
            info = self.rt.mt5_store.account
            with session_scope() as s:
                acct = self.rt.mt5.account_row(s)
                s.add(EquitySnapshot(account_id=acct.id, equity=float(info.get("equity") or 0),
                                     cash=float(info.get("balance") or 0), exposure=0.0))
            return
        prices, _ = await self._prices()
        res = self.rt.execution.snapshot_equity({k: v["last"] for k, v in prices.items()})
        if not res["reconciliation"]["ok"]:
            await activate_kill_switch(self.rt, f"account balance cannot be reconciled: {res['reconciliation']}")

    async def health_check(self) -> dict:
        rt, problems = self.rt, []
        cfg = state.risk_config()
        prices, _ = await self._prices()
        with session_scope() as s:
            acct = get_paper_account(s, rt.settings.paper_starting_balance)
            positions = open_positions(s, acct.id)
            from app.execution.portfolio import equity

            eq = equity(acct, positions, {k: v["last"] for k, v in prices.items()})
            daily = (eq / acct.day_start_equity - 1) * 100 if acct.day_start_equity else 0
            dd = (1 - eq / acct.equity_peak) * 100 if acct.equity_peak else 0
            rec = reconcile(s, acct)
            unexpected = list(s.scalars(select(Order).where(Order.proposal_id.is_(None), Order.position_id.is_(None),
                                                            Order.status.in_(["new", "partially_filled"]))))
            have_positions = bool(positions)
            missing_price = [p.symbol for p in positions if p.symbol not in prices]
        if rt.router.venue == "mt5":
            with session_scope() as s:
                pf = rt.mt5.portfolio(s)
            if rt.mt5_store.account:  # safety limits apply to the MT5 account equity
                daily, dd = pf.daily_pnl_pct, pf.drawdown_pct
            rec = {"ok": True, "difference": 0.0}  # MT5 balances are authoritative at the broker
        if daily <= -cfg.max_daily_loss_pct:
            problems.append(f"daily loss {daily:.2f}% exceeded limit {cfg.max_daily_loss_pct}%")
        if dd >= cfg.max_drawdown_pct:
            problems.append(f"drawdown {dd:.2f}% reached limit {cfg.max_drawdown_pct}%")
        if not rec["ok"]:
            problems.append(f"balances cannot be reconciled (diff {rec['difference']:.6f})")
        if unexpected:
            problems.append(f"{len(unexpected)} unexpected orders detected")
        if have_positions and missing_price:
            self.stale_since = self.stale_since or datetime.now(UTC)
            if datetime.now(UTC) - self.stale_since > timedelta(minutes=5):
                problems.append(f"market data stale >5 min while positions open: {missing_price}")
        else:
            self.stale_since = None
        # critical agents unavailable: risk / manipulation agents erroring repeatedly
        veto_errors = [a for a in ("13", "15") if rt.agent_status.get(a, {}).get("last_decision") == "ERROR"]
        self.consecutive_veto_errors = self.consecutive_veto_errors + 1 if veto_errors else 0
        if self.consecutive_veto_errors >= 3:
            problems.append(f"critical agents unavailable: {veto_errors}")
        if problems and not state.kill_switch_active():
            for p in problems:
                state.risk_event("auto_safety", "critical", p)
            await activate_kill_switch(rt, "; ".join(problems))
        mkt = await rt.market.status()
        if rt.market.last_error and rt.market.last_success_at and datetime.now(UTC) - rt.market.last_success_at > timedelta(minutes=10):
            await rt.notifier.notify("api_disconnect", "Market data disconnected", rt.market.last_error[:500], "warning")
        bus.publish("health", {"market": mkt, "problems": problems})
        return {"problems": problems}

    async def resolve_shadow(self) -> None:
        resolved = await shadow.resolve_open(self.rt.market)
        if resolved:
            bus.publish("shadow.resolved", {"count": len(resolved)})
        for r in resolved:
            if r["kind"] != "signal":
                continue
            side = "BUY" if r["direction"] == "long" else "SELL"
            icon, ar = {"win": ("🎯🎯", "وصلت الهدف 2 (TP2) — الهدف الرئيسي"), "loss": ("❌", "ضربت وقف الخسارة")}.get(r["status"], ("⌛", "انتهت مدتها"))
            rtxt = f"{r['r']:+.2f}R" if r["r"] is not None else ""
            text = (f"{icon} <b>VX Trading</b> — نتيجة إشارة / signal result\n<b>{r['symbol']}</b> {side}: {ar} "
                    f"({r['status']}) {rtxt}\nالدخول {r['entry']:.5g} ← الخروج {r['exit']:.5g}\n<i>نتيجة افتراضية بسعر الإشارة</i>")
            await self.rt.notifier.notify("take_profit" if r["status"] == "win" else "stop_loss",
                                          f"Signal {r['symbol']} {side}: {r['status']} {rtxt}",
                                          f"Entry {r['entry']} -> exit {r['exit']} (hypothetical).", telegram_text=text)

    async def signal_management(self) -> None:
        """Signals-only: +1R break-even suggestions and high-impact news warnings for open signals."""
        if self.rt.router.venue != "signals":
            return
        from app.services import signal_assist

        await signal_assist.management_alerts(self.rt)

    async def auto_validate(self) -> None:
        """Weekly automatic re-validation (only when the owner enabled /auto and Telegram is configured)."""
        from app.services import auto_validation

        if self.rt.telegram.configured and auto_validation.due():
            await self.rt.telegram.run_auto_validation()

    async def hourly_maintenance(self) -> None:
        now = datetime.now(UTC)
        last = state.get_state("maintenance", {}).get("daily_at")
        if last and now - datetime.fromisoformat(last) < timedelta(hours=23):
            return
        learning.generate_recommendations()
        self.retention()
        perf = learning.performance_report()
        await self.rt.notifier.notify("daily_summary", "Daily performance summary (paper)",
                                      f"Closed trades: {perf['paper']['closed_trades']}, total P&L {perf['paper']['total_pnl']} "
                                      f"(virtual funds). Shadow (hypothetical) resolved: {perf['shadow_hypothetical']['resolved']}.")
        if now.weekday() == 0:
            await self.rt.notifier.notify("weekly_summary", "Weekly summary (paper)", str(perf["paper"])[:1500])
        state.set_state("maintenance", {"daily_at": now.isoformat()})

    @staticmethod
    def retention() -> dict:
        now = datetime.now(UTC)
        out = {}
        with session_scope() as s:
            for model, key, col in ((SystemLog, "system_logs", SystemLog.created_at), (ApiUsage, "api_usage", ApiUsage.created_at),
                                    (MarketSnapshot, "market_snapshots", MarketSnapshot.created_at),
                                    (AgentActivity, "agent_activity", AgentActivity.created_at)):
                res = s.execute(delete(model).where(col < now - timedelta(days=RETENTION_DAYS[key])))
                out[key] = res.rowcount
        return out
