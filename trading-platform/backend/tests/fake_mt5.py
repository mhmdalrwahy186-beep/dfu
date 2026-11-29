"""A minimal in-memory stand-in for the MetaTrader5 Python package (test-only).

It mimics the functions and fields the bridge uses. Times are returned in *broker server
time* (UTC + offset), like the real terminal.
"""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import numpy as np


class FakeMT5:
    TIMEFRAME_M15, TIMEFRAME_H1, TIMEFRAME_H4, TIMEFRAME_D1 = 15, 16385, 16388, 16408
    TF_SECONDS = {15: 900, 16385: 3600, 16388: 14400, 16408: 86400}
    TRADE_ACTION_DEAL, ORDER_TYPE_BUY, ORDER_TYPE_SELL, ORDER_TIME_GTC = 1, 0, 1, 0
    ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN, POSITION_TYPE_BUY = 0, 1, 2, 0

    def __init__(self, trade_mode=0, offset_h=2, price=2600.0, balance=100_000.0, currency="USD", profit_ccy="USD",
                 broker_symbol="XAUUSD", trade_allowed=True, seed=3):
        self.trade_mode, self.offset = trade_mode, int(offset_h * 3600)
        self.price, self.balance, self.currency, self.profit_ccy = price, balance, currency, profit_ccy
        self.broker_symbol, self.trade_allowed, self.seed = broker_symbol, trade_allowed, seed
        self.positions, self.deals, self.sent = [], [], []
        self._ticket = 1000

    def _now(self):
        return int(time.time())

    def initialize(self, path=None):
        return True

    def shutdown(self):
        return True

    def last_error(self):
        return (0, "ok")

    def account_info(self):
        eq = self.balance + sum(p.profit for p in self.positions)
        return NS(login=12345678, server="Demo-Server", company="Fake Broker", currency=self.currency, balance=self.balance,
                  equity=eq, margin_free=eq, leverage=100, trade_mode=self.trade_mode, trade_allowed=True, trade_expert=True)

    def terminal_info(self):
        return NS(connected=True, trade_allowed=self.trade_allowed, build=4410, name="MetaTrader 5")

    def symbol_select(self, sym, enable):
        return sym == self.broker_symbol

    def symbol_info(self, sym):
        if sym != self.broker_symbol:
            return None
        return NS(digits=2, point=0.01, trade_tick_size=0.01, trade_tick_value=1.0, trade_contract_size=100.0, volume_min=0.01,
                  volume_max=50.0, volume_step=0.01, currency_profit=self.profit_ccy, currency_base="XAU", filling_mode=1,
                  trade_stops_level=10, spread=20, trade_mode=4)

    def symbol_info_tick(self, sym):
        if sym != self.broker_symbol:
            return None
        return NS(bid=self.price - 0.1, ask=self.price + 0.1, last=0.0, time=self._now() + self.offset)

    def copy_rates_from_pos(self, sym, tf, start, count):
        step = self.TF_SECONDS[tf]
        rng = np.random.default_rng(self.seed + tf)
        last_open = (self._now() // step) * step
        rets = rng.normal(0.0004, 0.003, count)
        closes = np.exp(np.cumsum(rets))
        closes = closes / closes[-1] * self.price
        rows, prev = [], closes[0]
        for i, c in enumerate(closes):
            o = prev
            h, lo = max(o, c) * 1.0008, min(o, c) * 0.9992
            rows.append({"time": last_open - (count - 1 - i) * step + self.offset, "open": o, "high": h, "low": lo,
                         "close": c, "tick_volume": 1000 + i % 50})
            prev = c
        return rows

    def positions_get(self, symbol=None, ticket=None):
        return [p for p in self.positions if (symbol is None or p.symbol == symbol) and (ticket is None or p.ticket == ticket)]

    def history_deals_get(self, *args, ticket=None):
        if ticket is not None:
            return [d for d in self.deals if d.ticket == ticket]
        return list(self.deals)

    def order_send(self, req):
        self.sent.append(req)
        self._ticket += 1
        t = self._ticket
        if "position" in req:  # close
            pos = self.positions_get(ticket=req["position"])[0]
            self.positions.remove(pos)
            self._add_deal(pos, req["price"], entry=1, reason=3)
            return NS(retcode=10009, order=t, deal=t, price=req["price"], volume=req["volume"], comment="Request executed")
        pos = NS(ticket=t, symbol=req["symbol"], type=req["type"], volume=req["volume"], price_open=req["price"],
                 price_current=req["price"], sl=req["sl"], tp=req["tp"], profit=0.0, magic=req["magic"],
                 comment=req["comment"], time=self._now() + self.offset)
        self.positions.append(pos)
        self.deals.append(NS(ticket=t, position_id=t, entry=0, reason=3, price=req["price"], volume=req["volume"], profit=0.0,
                             commission=-3.5, swap=0.0, fee=0.0, magic=req["magic"], type=req["type"], symbol=req["symbol"],
                             time=self._now() + self.offset))
        return NS(retcode=10009, order=t, deal=t, price=req["price"], volume=req["volume"], comment="Request executed")

    def _add_deal(self, pos, price, entry, reason):
        self._ticket += 1
        sign = 1 if pos.type == 0 else -1
        profit = sign * (price - pos.price_open) * pos.volume * 100
        self.balance += profit
        self.deals.append(NS(ticket=self._ticket, position_id=pos.ticket, entry=entry, reason=reason, price=price,
                             volume=pos.volume, profit=profit, commission=-3.5, swap=0.0, fee=0.0, magic=pos.magic,
                             type=1 - pos.type, symbol=pos.symbol, time=self._now() + self.offset))

    def hit_stop(self, ticket):
        pos = self.positions_get(ticket=ticket)[0]
        self.positions.remove(pos)
        self._add_deal(pos, pos.sl, entry=1, reason=4)
