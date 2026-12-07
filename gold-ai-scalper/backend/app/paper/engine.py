"""Paper trading simulator (default operating mode).

* Virtual account with a starting balance; positions sized by the risk engine.
* Follows engine signals automatically: opens when a signal activates (the fill
  already includes real ask/bid, spread and slippage), closes partially at
  TP1/TP2/TP3 and fully at stop / time exit / cancellation.
* Commission is charged per closed fraction. P&L is in account currency (USD).
* Each trade keeps a journal (system events + user notes).
"""
from __future__ import annotations

import secrets
from datetime import datetime

from app.core.db import Database, dumps, loads
from app.core.timeutils import iso, utcnow
from app.core.trading_settings import RiskSettings
from app.signals.risk import position_size

DEFAULT_ACCOUNT = "default"


class PaperTrader:
    def __init__(self, db: Database, initial_balance: float = 10000.0):
        self.db = db
        self.ensure_account(DEFAULT_ACCOUNT, initial_balance)

    # ------------------------------------------------------------ account
    def ensure_account(self, account_id: str, initial_balance: float) -> None:
        if not self.db.one("SELECT 1 FROM paper_accounts WHERE id=?", (account_id,)):
            self.db.execute("INSERT INTO paper_accounts(id,created_at,currency,initial_balance,balance,data) VALUES(?,?,?,?,?,?)",
                            (account_id, iso(utcnow()), "USD", initial_balance, initial_balance, dumps({})))

    def account(self, account_id: str = DEFAULT_ACCOUNT) -> dict:
        a = self.db.one("SELECT * FROM paper_accounts WHERE id=?", (account_id,))
        open_trades = self.trades(account_id, status="open")
        a["open_positions"] = len(open_trades)
        a["equity_note"] = "Balance includes realised P&L only; open positions are marked in the trade list."
        return a

    def reset(self, account_id: str, initial_balance: float) -> None:
        self.db.execute("DELETE FROM paper_trades WHERE account_id=?", (account_id,))
        self.db.execute("UPDATE paper_accounts SET initial_balance=?, balance=? WHERE id=?",
                        (initial_balance, initial_balance, account_id))

    # ------------------------------------------------------------- trades
    def trades(self, account_id: str = DEFAULT_ACCOUNT, status: str | None = None, limit: int = 200) -> list[dict]:
        if status:
            rows = self.db.query("SELECT data FROM paper_trades WHERE account_id=? AND status=? ORDER BY opened_at DESC LIMIT ?",
                                 (account_id, status, limit))
        else:
            rows = self.db.query("SELECT data FROM paper_trades WHERE account_id=? ORDER BY opened_at DESC LIMIT ?",
                                 (account_id, limit))
        return [loads(r["data"]) for r in rows]

    def _save(self, t: dict) -> None:
        self.db.execute(
            "INSERT INTO paper_trades(id,account_id,signal_id,opened_at,closed_at,status,direction,strategy,pnl,data) "
            "VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET closed_at=excluded.closed_at, status=excluded.status, "
            "pnl=excluded.pnl, data=excluded.data",
            (t["id"], t["account_id"], t.get("signal_id"), t.get("opened_at"), t.get("closed_at"), t["status"],
             t["direction"], t.get("strategy"), t.get("pnl", 0.0), dumps(t)))

    def _by_signal(self, signal_id: str, account_id: str) -> dict | None:
        row = self.db.one("SELECT data FROM paper_trades WHERE signal_id=? AND account_id=?", (signal_id, account_id))
        return loads(row["data"]) if row else None

    def add_note(self, trade_id: str, note: str, author: str) -> dict | None:
        row = self.db.one("SELECT data FROM paper_trades WHERE id=?", (trade_id,))
        if not row:
            return None
        t = loads(row["data"])
        t.setdefault("journal", []).append({"time": iso(utcnow()), "author": author, "note": note[:2000]})
        self._save(t)
        return t

    # --------------------------------------------------------- following
    def on_signal_event(self, signal: dict, event: str, price: float | None, rs: RiskSettings,
                        account_id: str = DEFAULT_ACCOUNT, now: datetime | None = None) -> dict | None:
        now = now or utcnow()
        acct = self.account(account_id)
        t = self._by_signal(signal["id"], account_id)
        if event == "activated" and t is None:
            sizing = position_size(acct["balance"], rs.risk_per_trade_pct, signal["fill_price"], signal["stop_loss"], rs,
                                   spread=0.0)
            if sizing["lots"] <= 0:
                return None
            t = {"id": f"PT-{secrets.token_hex(4)}", "account_id": account_id, "signal_id": signal["id"],
                 "direction": signal["direction"], "strategy": signal.get("strategy"), "session": signal.get("session"),
                 "opened_at": iso(now), "closed_at": None, "status": "open", "entry": signal["fill_price"],
                 "stop_loss": signal["stop_loss"], "tps": [signal["tp1"], signal["tp2"], signal["tp3"]],
                 "lots": sizing["lots"], "remaining_lots": sizing["lots"], "pnl": 0.0, "commission": 0.0,
                 "journal": [{"time": iso(now), "author": "system", "note": f"opened {sizing['lots']} lots at {signal['fill_price']}"}]}
            self._save(t)
            return t
        if t is None or t["status"] != "open":
            return t
        fr = rs.tp_close_fractions
        close_lots = 0.0
        if event in ("tp1", "tp2"):
            close_lots = round(t["lots"] * fr[0 if event == "tp1" else 1], 2)
        elif event in ("tp3", "stop_loss", "time_exit", "market_close", "cancelled", "expired"):
            close_lots = t["remaining_lots"]
        if close_lots <= 0 or price is None:
            return t
        close_lots = min(close_lots, t["remaining_lots"])
        sgn = 1 if t["direction"] == "BUY" else -1
        gross = sgn * (price - t["entry"]) * close_lots * rs.contract_size
        comm = rs.commission_per_lot_round_turn * close_lots
        pnl = gross - comm
        t["pnl"] = round(t["pnl"] + pnl, 2)
        t["commission"] = round(t["commission"] + comm, 2)
        t["remaining_lots"] = round(t["remaining_lots"] - close_lots, 2)
        t["journal"].append({"time": iso(now), "author": "system",
                             "note": f"{event}: closed {close_lots} lots at {price:.2f} ({pnl:+.2f} USD)"})
        if t["remaining_lots"] <= 1e-9:
            t["status"] = "closed"
            t["closed_at"] = iso(now)
            t["exit_reason"] = event
        self.db.execute("UPDATE paper_accounts SET balance=balance+? WHERE id=?", (pnl, account_id))
        self._save(t)
        return t

    def performance(self, account_id: str = DEFAULT_ACCOUNT) -> dict:
        from collections import defaultdict

        closed = self.trades(account_id, status="closed", limit=10000)
        acct = self.account(account_id)
        pnl = [t["pnl"] for t in closed]
        wins = [p for p in pnl if p > 0]
        losses = [p for p in pnl if p < 0]
        by = defaultdict(list)
        for t in closed:
            by[t.get("strategy") or "unknown"].append(t["pnl"])
        return {
            "account": acct, "closed_trades": len(closed), "net_pnl": round(sum(pnl), 2),
            "win_rate": round(len(wins) / len(pnl), 4) if pnl else None,
            "profit_factor": round(sum(wins) / -sum(losses), 3) if losses else None,
            "avg_win": round(sum(wins) / len(wins), 2) if wins else None,
            "avg_loss": round(sum(losses) / len(losses), 2) if losses else None,
            "by_strategy": [{"strategy": k, "trades": len(v), "net_pnl": round(sum(v), 2)} for k, v in by.items()],
            "label": "PAPER TRADING — simulated with real quotes; not live results",
        }
