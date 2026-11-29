"""Shared fixtures. Tests use synthetic candles built here (clearly test fixtures) and a
temporary SQLite database. No test depends on external network access."""
from __future__ import annotations

import os
import tempfile
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

_TMP = tempfile.mkdtemp(prefix="aegis-test-")
os.environ.update({
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_TMP}/test.db"), "ENVIRONMENT": "test", "MARKET_DATA_PROVIDER": "simulated",
    "RUN_BACKGROUND_WORKER": "false", "SECRET_KEY": "test-secret-key-test-secret-key-0123456789",
    "RATE_LIMIT_PER_MINUTE": "100000", "LOGIN_RATE_LIMIT_PER_MINUTE": "1000",
})

from app.agents.base import AgentReport, Decision, ProposalView  # noqa: E402
from app.db import Base, get_engine, init_engine  # noqa: E402
from app.market.types import Candle, DataMode, MarketContext, OrderBook, SymbolRules, Ticker  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    init_engine(os.environ["DATABASE_URL"])
    from app import models  # noqa: F401

    Base.metadata.drop_all(get_engine())
    Base.metadata.create_all(get_engine())
    from app.security.ratelimit import limiter

    limiter.reset()
    yield


def make_candles(n=600, start=100.0, drift=0.0008, vol=0.006, seed=1, step_s=3600, end: datetime | None = None,
                 last_closed=True) -> list[Candle]:
    rng = np.random.default_rng(seed)
    end = end or datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    rets = rng.normal(drift, vol, n)
    closes = start * np.exp(np.cumsum(rets))
    out, prev = [], start
    for i, c in enumerate(closes):
        o = prev
        h = max(o, c) * (1 + abs(rng.normal(0, vol / 3)))
        lo = min(o, c) * (1 - abs(rng.normal(0, vol / 3)))
        t = end - timedelta(seconds=step_s * (n - 1 - i))
        out.append(Candle(t, float(o), float(h), float(lo), float(c), float(abs(rng.normal(1000, 100))),
                          closed=(i < n - 1) or last_closed))
        prev = c
    return out


def make_book(mid=100.0, spread=0.0002, depth=50, size=10.0) -> OrderBook:
    half = mid * spread / 2
    return OrderBook(bids=[(mid - half - i * mid * 0.0001, size) for i in range(depth)],
                     asks=[(mid + half + i * mid * 0.0001, size) for i in range(depth)], timestamp=datetime.now(UTC))


def make_context(symbol="BTCUSDT", price=100.0, mode=DataMode.LIVE, candles=None) -> MarketContext:
    cs = candles or make_candles()
    k = price / cs[-1].close
    cs = [Candle(c.open_time, c.open * k, c.high * k, c.low * k, c.close * k, c.volume, c.closed) for c in cs]
    ctx = MarketContext(symbol=symbol, asset_class="crypto", data_mode=mode, captured_at=datetime.now(UTC),
                        candles={"15m": cs, "1h": cs, "4h": cs, "1d": cs}, order_book=make_book(price),
                        ticker=Ticker(symbol, price, price * 0.9999, price * 1.0001, 1e6, 1e9, 1.0, datetime.now(UTC)),
                        rules=SymbolRules(symbol, "BTC", "USDT", 0.00001, 0.00001, 5.0, 0.01))
    from app.market.quality import validate_candles, validate_order_book

    for tf, c in ctx.candles.items():
        ctx.quality[f"candles_{tf}"] = validate_candles(c, "1h")
    ctx.quality["order_book"] = validate_order_book(ctx.order_book)
    return ctx


def make_proposal(direction="long", entry=100.0, stop=98.0, tp=105.0, qty=2.0, data_mode="LIVE", pid="p1") -> ProposalView:
    return ProposalView(id=pid, version=1, symbol="BTCUSDT", asset_class="crypto", strategy="trend_following",
                        direction=direction, current_price=entry, entry_price=entry, stop_loss=stop, take_profit=tp,
                        quantity=qty, notional=qty * entry, account_equity=1000, max_risk=4.6, est_fees=0.4,
                        est_slippage=0.2, reward_risk=2.2, data_mode=data_mode, snapshot_id="snap", created_at=datetime.now(UTC))


def report(prop: ProposalView, agent_id: str, decision=Decision.APPROVE, direction=None, ttl=300, version_hash=None,
           reasons=None) -> AgentReport:
    now = datetime.now(UTC)
    return AgentReport(agent_id=agent_id, proposal_id=prop.id, proposal_version_hash=version_hash or prop.version_hash,
                       symbol=prop.symbol, decision=decision, direction=direction, confidence=0.7,
                       rejection_reasons=reasons or ([] if decision == Decision.APPROVE else ["test"]),
                       timestamp=now, expires_at=now + timedelta(seconds=ttl))
