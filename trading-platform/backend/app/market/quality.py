"""Data quality validation and staleness detection."""
from __future__ import annotations

import math
from datetime import UTC, datetime

from app.market.types import TF_SECONDS, Candle, OrderBook


def validate_candles(candles: list[Candle], timeframe: str, now: datetime | None = None,
                     stale_factor: float = 2.5) -> dict:
    now = now or datetime.now(UTC)
    issues: list[str] = []
    if not candles:
        return {"ok": False, "issues": ["no candles"], "stale": True, "age_seconds": None}
    prev = None
    gaps = 0
    step = TF_SECONDS.get(timeframe, 60)
    for c in candles:
        vals = (c.open, c.high, c.low, c.close, c.volume)
        if any(v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))) for v in vals):
            issues.append(f"non-finite value at {c.open_time.isoformat()}")
            break
        if c.high < max(c.open, c.close) or c.low > min(c.open, c.close) or c.low <= 0:
            issues.append(f"inconsistent OHLC at {c.open_time.isoformat()}")
            break
        if c.volume < 0:
            issues.append("negative volume")
            break
        if prev is not None:
            delta = (c.open_time - prev.open_time).total_seconds()
            if delta <= 0:
                issues.append("non-monotonic or duplicate timestamps")
                break
            if delta > step * 1.5 and timeframe not in ("1w",):
                gaps += 1
        prev = c
    last_close_time = candles[-1].open_time.timestamp() + step
    age = now.timestamp() - min(last_close_time, now.timestamp())
    # the latest (possibly forming) candle must be recent
    stale = (now - candles[-1].open_time).total_seconds() > step * stale_factor
    if gaps:
        issues.append(f"{gaps} gap(s) in series")
    return {"ok": not any("non-finite" in i or "inconsistent" in i or "non-monotonic" in i for i in issues),
            "issues": issues, "stale": stale, "age_seconds": round(age, 1), "count": len(candles)}


def validate_order_book(book: OrderBook | None, now: datetime | None = None, max_age: float = 60) -> dict:
    now = now or datetime.now(UTC)
    if book is None:
        return {"ok": False, "issues": ["order book unavailable"], "stale": True}
    issues = []
    if not book.bids or not book.asks:
        issues.append("empty side")
    elif book.best_bid >= book.best_ask:  # type: ignore[operator]
        issues.append("crossed book")
    age = (now - book.timestamp).total_seconds()
    return {"ok": not issues, "issues": issues, "stale": age > max_age, "age_seconds": round(age, 1)}
