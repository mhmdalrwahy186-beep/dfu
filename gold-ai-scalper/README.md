# GOLD AI SCALPER

A quantitative research and signal platform for **XAUUSD scalping**. It analyses
gold across seven timeframes, combines market structure (SMC/ICT), classical
technical analysis, official economic news, cross-market data and, optionally, a
validated machine-learning filter. It then emits **BUY / SELL / WAIT / NO TRADE**
decisions to a web dashboard and Telegram.

> **It never trades.** There is no code path that places, modifies or closes an
> order. A test (`tests/test_api_security.py::test_no_trade_execution_code_anywhere`)
> fails the build if any order-execution call appears. Signals are analysis, not
> financial advice, and no outcome is guaranteed.

**Paper trading is the default.** Until an administrator explicitly approves
production notifications after validation, every signal goes only to admin chats,
tagged *PAPER*.

---

## What's included

| Area | Implemented |
|---|---|
| Market data | MT5 (Windows native), Windows **MT5 bridge** for macOS/Linux, OANDA v20 (practice/live), Twelve Data / Alpha Vantage / Finnhub as *reference-only*. Failover, reconnection, validation, stale/crossed/spike checks, gap detection that respects market closures, broker symbol mapping (`XAUUSD.m`, `GOLD`…), server-time → UTC sync, per-provider rate limits. Providers are never mixed. |
| Storage | SQLite for candles/ticks (local, high-frequency) and app data; Firestore mirror for dashboard data only, with a free-tier quota guard. |
| Timeframes | M1, M3, M5, M15, M30, H1, H4. Missing timeframes are built from validated M1. Closed candles only, with no look-ahead (tested). |
| Analysis | EMA 9/20/50/100/200, RSI, MACD, ATR, ADX, Bollinger, Stoch RSI, tick-volume VWAP, Donchian, ROC, volume profile (labelled tick-volume). Swings, BOS, CHoCH, MSS, displacement, order blocks, breaker & mitigation blocks, FVG / inverse FVG, liquidity pools (EQH/EQL, BSL/SSL, internal/external), sweeps, premium/discount, OTE, PDH/PDL, PWH/PWL, Asian range, session highs/lows, kill zones, Power of Three, S/R, supply/demand, trendlines, pivots, Fibonacci, candlestick & double top/bottom patterns, range breakout, mean reversion. Every concept has a written mathematical definition in its module docstring. |
| Strategies | Liquidity Sweep + CHoCH/MSS + FVG/OB · Trend Pullback (OTE) · Breakout & Retest · Mean Reversion (off by default). Independent, configurable modules. |
| Scoring | 0–100 setup quality from 8 configurable weights. Correlated momentum indicators are merged into **one** component. The score is never presented as a probability. |
| Risk | Structure + ATR stops (a stop that would need widening rejects the setup instead), net-of-cost R:R, spread / volatility / low-liquidity filters, daily signal and risk budgets, loss-streak cooldown, duplicate prevention, expiry, market-close protection, severity- and volatility-aware news blackouts, kill switch, position-size calculator. |
| Signals | All required fields, plus the full lifecycle: Ready → Active → TP1/TP2/TP3 / Stop / Expired / Cancelled / Invalidated. Tracked from real bid/ask. Break-even after TP1 is only *suggested*. |
| News | 33-source registry (tiers 1–5) with reliability weights and licensing notes. Adapters: official RSS (Fed, ECB, BoE, BoJ, BEA, BLS…), GDELT, Alpha Vantage, Finnhub, NewsAPI (dev only), Marketaux, FRED release calendar + official actuals, ICS calendars, Forex Factory (opt-in). Untrusted-content sanitising and prompt-injection flagging, duplicate & syndication clustering (one wire story = one confirmation), cross-source verification, breaking-news detection, gold-specific rule-based sentiment, optional local FinBERT feature, economic surprise analysis, historical news-impact analysis. |
| Cross-market | DXY (broad dollar), 2y/10y/real yields, VIX, S&P 500, WTI (FRED daily) and broker symbols (DXY, XAGUSD, EURUSD, USDJPY, US500, USOIL). Correlations are measured on rolling short and long windows, with regime detection (stable / weakening / flipped). |
| ML | Meta-model on rule-based setups: Logistic Regression, Random Forest, Gradient Boosting, XGBoost and LightGBM. Purged walk-forward validation, calibration, champion/challenger, promotion gates, versioning, rollback and PSI drift monitoring. Never auto-deployed; the rule-based baseline is used until a model is promoted *and* enabled. |
| Backtesting | Runs the same engine as live. Spread, slippage, commission, delivery latency, pessimistic same-bar resolution (or tick replay), news blackouts from point-in-time schedules. Walk-forward threshold selection, Monte Carlo, breakdowns by strategy, session, direction and regime. |
| Paper trading | Virtual account that follows signals with real quotes, partial closes, commission and a journal. |
| Telegram | Signals, entry/approach/TP/SL/expiry/cancel updates, break-even suggestions, news, market open/close, data outages, system errors, daily/weekly/monthly reports. Commands: `/start /status /gold /signals /active /news /calendar /performance /report /settings /pause /resume` (admin-only commands enforced). |
| Dashboard | React + TypeScript + Tailwind. 21 pages, Arabic/English with RTL, dark/light themes, installable PWA, TradingView Lightweight Charts with OB/FVG/liquidity/S/R zones, signal levels and news markers. Every price is labelled LIVE / DELAYED / HISTORICAL. |
| Reports | Daily, weekly and monthly (Oman time). PDF and CSV export. Optional Telegram delivery. |
| Security | Firebase Auth or local hashed tokens, admin/viewer roles, Firestore rules, rate limiting, input validation, audit log, new-IP login alerts, secret redaction in logs, security headers, CORS allow-list, read-only MT5 bridge with a token, never-cached API responses in the PWA. |

## Requirements

* Python **3.11+** (developed and tested on 3.13) · Node **20+** (tested on 22)
* For live signals: a **live-capable data source** —
  * Windows: MetaTrader 5 terminal logged in to your broker (demo is fine), or
  * macOS/Linux: the MT5 terminal on a Windows PC/VM running `mt5_bridge/server.py`, or
  * an OANDA v20 account token (practice is free; XAU_USD availability depends on your region).
* For the economic-calendar gate: `FRED_API_KEY` (free) and/or official `.ics` URLs, or opt-in `ENABLE_FOREXFACTORY_CALENDAR=true`.
  Without calendar data the engine **blocks** signals (`news.require_calendar=true`).

## Setup — Windows (native MT5)

```powershell
git clone <your repo> ; cd gold-ai-scalper
copy .env.example .env                       # then edit .env
cd backend
py -3.13 -m venv .venv ; .venv\Scripts\activate
pip install -r requirements-windows.txt -r requirements-dev.txt
python -m scripts.create_local_token admin   # put LOCAL_ADMIN_TOKEN_SHA256 in .env, keep the token
python -m pytest -q                          # optional: run the test-suite
cd ..\frontend
npm ci
```

In `.env` set `PROVIDER_ORDER=mt5`. The MT5 terminal must be installed and either
already logged in, or `MT5_LOGIN` / `MT5_PASSWORD` / `MT5_SERVER` must be set. In
MT5, enable *Tools → Options → Expert Advisors → Allow algorithmic trading*: the
Python API needs it to *read* data. This project never sends orders.

## Setup — macOS / Linux

The official `MetaTrader5` package ships Windows wheels only. Choose one:

1. **Windows MT5 bridge (recommended):** on a Windows PC/VM in your LAN, run
   ```powershell
   pip install -r mt5_bridge\requirements.txt
   $env:BRIDGE_TOKEN = "<32+ random chars>" ; $env:BRIDGE_HOST = "192.168.1.20"
   python mt5_bridge\server.py
   ```
   Then on the Mac/Linux machine set `PROVIDER_ORDER=mt5_bridge` with `MT5_BRIDGE_URL=http://192.168.1.20:8787` and `MT5_BRIDGE_TOKEN=<same token>`.
2. **OANDA:** `PROVIDER_ORDER=oanda` with `OANDA_API_TOKEN` and `OANDA_ACCOUNT_ID`. Note that OANDA's prices are OANDA's, not your broker's.

```bash
cp .env.example .env            # edit
cd backend && python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m scripts.create_local_token admin
python -m pytest -q
cd ../frontend && npm ci
```

## Start

```bash
# terminal 1 — API + engine (from backend/, venv active)
uvicorn app.main:app --host 127.0.0.1 --port 8000
# terminal 2 — dashboard (from frontend/)
npm run dev            # http://localhost:5173  (proxies /api and /ws to :8000)
```

Sign in with the token printed by `create_local_token`. API docs (development):
http://127.0.0.1:8000/api/docs.

Docker (macOS/Linux, with the bridge or OANDA): `docker compose up -d --build` → http://127.0.0.1:8080

## Required configuration values

| Purpose | Variables |
|---|---|
| Login | `AUTH_MODE=local` + `LOCAL_ADMIN_TOKEN_SHA256` (or Firebase: `AUTH_MODE=firebase`, `FIREBASE_PROJECT_ID`, `FIREBASE_CREDENTIALS_PATH`, `ADMIN_EMAILS`) |
| Live market data | `PROVIDER_ORDER` and the matching MT5 / bridge / OANDA values |
| Calendar gate | `FRED_API_KEY` and/or `CALENDAR_ICS_URLS` and/or `ENABLE_FOREXFACTORY_CALENDAR=true` |
| Telegram (optional) | `TELEGRAM_ENABLED=true`, `TELEGRAM_BOT_TOKEN` (from @BotFather), `TELEGRAM_ADMIN_IDS` |
| Production broadcast (after validation) | `APP_MODE=live_signals`, `TELEGRAM_CHANNEL_ID`, then approval on the Admin page |

## Historical data and research workflow

1. Import history: Data Providers page → *Import CSV*, or
   `python -m scripts.import_csv XAUUSD_M1.csv --name mybroker --offset 2`.
   Supports MT5 *Export bars*, Dukascopy and generic CSV. The live provider also accumulates history automatically.
2. Backtest: Backtesting page or `python -m scripts.run_backtest --provider import:mybroker --start 2025-01-06 --end 2025-03-01`.
   Expect roughly 0.1–0.2 s per evaluation on a laptop, so one month evaluated on M5 takes about 10–20 minutes.
3. Walk-forward on the Backtesting page.
4. Train a challenger on the AI Model page (`python -m scripts.train_model`). Promote it only if the gates pass, then enable `ml.use_model` in Settings.
5. Run paper trading for several weeks, then review Admin → *Production signal notifications*.

## Free vs optional paid

**Free mode (`FREE_MODE=true`, default):** MT5 broker feed (free with a demo/live account), OANDA practice, FRED, BLS, official RSS feeds, GDELT, the free tiers of Alpha Vantage / Finnhub / Marketaux, Telegram Bot API, Firebase Spark, and local ML. No OpenAI, Anthropic, Bloomberg, Reuters or other premium APIs are required.

**Optional paid adapters (not required):** Twelve Data Grow+ (commodities and real-time), Alpha Vantage premium, Finnhub paid forex, NewsAPI business (production use), Trading Economics API, licensed Reuters/Bloomberg feeds. Only the first four have adapters. The free tiers are limited as described in [NEWS_SOURCES.md](NEWS_SOURCES.md).

## Operating notes and limitations

* **Continuous operation needs this computer running, online and powered.** When the engine is off, nothing is analysed or sent.
* When required data is missing (no live tick, stale price, warm-up incomplete, calendar unavailable, provider failover hold), the engine returns NO_TRADE and lists the reasons on the dashboard.
* Feed URLs and free-tier limits were checked against public documentation in December 2026. The build environment could not reach those hosts, so run `python -m scripts.verify_sources` once on your machine.
* Spot gold has no consolidated exchange volume. Everything volume-based uses broker tick volume and is labelled that way.
* All weights, thresholds and filters are *initial experimental settings*. Run backtests, walk-forward tests and paper trading before relying on any of them.
* Scalping gold is high risk. Backtest and paper results do not predict live results (latency, slippage and broker execution differ).

More: [ARCHITECTURE.md](ARCHITECTURE.md) · [SECURITY.md](SECURITY.md) · [NEWS_SOURCES.md](NEWS_SOURCES.md) · [API.md](API.md) · [DEPLOYMENT.md](DEPLOYMENT.md) · [TROUBLESHOOTING.md](TROUBLESHOOTING.md) · [PROGRESS.md](PROGRESS.md)
