# Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Dashboard says **NO DATA**, decision NO_TRADE with `live_data` gate failed | No live-capable provider connected. On the Data Providers page, check *Last error*. Windows: MT5 running and logged in, *Allow algorithmic trading* enabled, `PROVIDER_ORDER=mt5`. macOS/Linux: bridge reachable (`curl -H "Authorization: Bearer $TOKEN" http://<ip>:8787/health`). |
| `The MetaTrader5 Python package only runs on Windows` | Expected on macOS/Linux. Use `mt5_bridge` or `oanda`. |
| `No XAUUSD symbol found in MT5 terminal` | Your broker uses another name (e.g. `XAUUSD.r`, `GOLDmicro`). Set `MT5_SYMBOL_OVERRIDE`, and make it visible in *Market Watch*. |
| Times look shifted by hours | MT5 server-time offset. It's auto-detected from fresh ticks; otherwise set `MT5_SERVER_UTC_OFFSET_HOURS` (e.g. 2 or 3). For CSV imports, pass `--offset`. |
| `stale price` reason | No tick within `risk.max_tick_age_seconds` (15 s) while the market is open. Check the terminal connection; raise the value in Settings only if your feed is genuinely slower. |
| `insufficient validated history (warm-up)` | Needs ≥ 200 M1, 150 H1 and 60 H4 bars from the *active* provider; shown again after a failover. MT5 loads these instantly; OANDA needs a few requests. |
| `calendar_available` gate failed | No calendar source succeeded within `news.calendar_max_age_hours`. Set `FRED_API_KEY` and/or `CALENDAR_ICS_URLS`, or opt in to Forex Factory. Disabling `news.require_calendar` is possible but not recommended. |
| Session gate failed at night | Asian session is disabled by default (thin liquidity). Enable it in Settings → sessions. |
| Many setups rejected with `net R:R … below minimum` | The stop is small relative to spread, slippage and commission. This is expected in quiet markets. Lower costs (ECN account) or adjust `risk.min_rr_tp2` with backtest evidence. |
| `required stop … exceeds max (not widened)` | Volatility is above the configured stop budget. The setup is rejected by design. |
| News adapters show `FAIL` | Run `python -m scripts.verify_sources`. Feeds move; update the URL in `app/news/sources.py`. 403/429 means rate limited or blocked: increase `poll_minutes`. |
| Telegram silent | `TELEGRAM_ENABLED=true`, a correct token, and your user id in `TELEGRAM_ADMIN_IDS`; you must `/start` the bot first. See Admin → Notification log. |
| Firestore writes stop | Daily quota guard reached (Admin → configuration / System Health → firestore). The budget resets at midnight Pacific time. |
| `401` in the dashboard | Local token mistyped, or its hash not in `.env`. Firebase: the user lacks a `role` claim or is not in `ADMIN_EMAILS` / `VIEWER_EMAILS` with a verified email. |
| `429 rate limit exceeded` | Raise `RATE_LIMIT_PER_MINUTE` if several devices share one IP (e.g. behind a tunnel). |
| Backtest `need at least ~3000 M1 bars` | Import more history; the engine needs about 10 days of warm-up before `start`. |
| Backtest slow | About 0.1–0.2 s per evaluation. Use `eval_timeframe=M15` for exploration, or shorter ranges. |
| Model promotion refused | It failed its validation gates (shown on the AI Model page). Forced promotion needs `FORCE` and is audited; prefer more data. |
| PWA shows an old version | The service worker updates on the next load; close all tabs or clear site data. API data is never cached. |
