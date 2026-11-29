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
    cancelled = rt.execution.cancel_pending_entries()
    ks = {"active": True, "reason": reason, "activated_at": datetime.now(UTC).isoformat(), "activated_by": by,
          "policy": policy, "cancelled_entry_orders": cancelled}
    closed = []
    if policy == "close_all":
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

    async def snapshot_equity(self) -> None:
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
        n = await shadow.resolve_open(self.rt.market)
        if n:
            bus.publish("shadow.resolved", {"count": n})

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
