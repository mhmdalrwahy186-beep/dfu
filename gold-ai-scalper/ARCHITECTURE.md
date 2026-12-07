# Architecture

```
                 ┌───────────────────── Windows PC / VM (optional) ─────────────────────┐
                 │  MetaTrader 5 terminal  ◄── read-only ──  mt5_bridge/server.py :8787  │
                 └───────────────────────────────────────────────▲──────────────────────┘
                                                                 │ LAN, bearer token
┌──────────────────────────────── Local machine (backend/) ──────┴─────────────────────────────┐
│  FastAPI app (app/main.py)  ── REST /api/*, WebSocket /ws, auth, rate limit, audit            │
│       │                                                                                       │
│  Container (services/container.py) ── background loops, each supervised & auto-restarted:     │
│   market loop ─► DataManager ─► providers (mt5 | mt5_bridge | oanda | reference)              │
│        │           validation, freshness, failover+hold, candle sync ─► MarketStore (SQLite)  │
│        ├─► lifecycle.advance(open signals, bid/ask) ─► repo, paper trader, notifier, firestore│
│        └─► on each closed M1 bar: frames (closed bars) ─► build_analysis (7 TFs)              │
│                 ─► SignalEngine.evaluate(gates ▸ strategies ▸ risk plan ▸ score ▸ decision)   │
│   news loop ─► NewsEngine (adapters ▸ sanitise ▸ sentiment ▸ cluster/verify ▸ store)          │
│   cross loop ─► CrossMarketEngine (FRED + broker symbols ▸ rolling correlations/regimes)       │
│   report loop ─► ReportGenerator (daily/weekly/monthly, PDF/CSV) ─► Telegram, Firestore       │
│   health loop ─► Monitor snapshot ─► Firestore mirror (quota-guarded)                         │
│   telegram ─► long polling ─► commands (no trading commands exist)                            │
│  Research jobs: Backtester (same engine), walk-forward, ModelRegistry (train/promote/rollback)│
└───────────────────────────────────────────────────────────────────────────────────────────────┘
        ▲ REST/WS (token)                                   │ Admin SDK (server only)
┌───────┴────────── frontend/ (React PWA) ─────────┐  ┌─────▼──────── Firebase ─────────────┐
│ 21 pages, i18n ar/en RTL, Lightweight Charts      │  │ Auth (ID tokens, role claims)       │
│ Firebase Auth or local token, service worker      │  │ Firestore mirror (read-only rules)  │
└───────────────────────────────────────────────────┘  │ Hosting (static dashboard)          │
                                                       └─────────────────────────────────────┘
```

## Key design decisions

* **One engine for live, paper and backtest.** `SignalEngine.evaluate` is a pure function of
  `(MarketAnalysis, EngineContext, TradingSettings)`. The backtester supplies historical
  context; the live loop supplies live context.
* **No look-ahead.** Frames contain closed bars only (`closed_bars`, `FramesIndex.at`).
  Swing points become usable only after their confirmation bars close. Tests cover both.
* **Data honesty.** Every quote carries a `DataClass` (LIVE / DELAYED / HISTORICAL / SIMULATED / UNAVAILABLE).
  Only LIVE from a live-capable provider passes the `live_data` gate. Candles are keyed by provider,
  so series are never spliced. After a failover, signals are held until warm-up completes and the
  price-compatibility check passes, and open signals are only tracked with their own provider's prices.
* **Rule-based baseline first.** ML is a meta-filter on rule-based setups. It is trained on backtest
  candidates whose outcomes are simulated independently, and deployed only via an audited promotion
  plus an explicit setting.
* **Free-tier safety.** Provider limiters (per minute and per day), GDELT ≥ 5 s spacing, polite RSS with
  ETag/If-Modified-Since, and a Firestore write/read budget that reserves capacity for signals.
* **Time.** UTC everywhere internally; `zoneinfo` handles London/New York DST for sessions and kill zones;
  Asia/Muscat for display and reporting periods.

## Source layout

```
backend/app
  config.py              environment settings (secrets)
  domain.py              core types (Tick, Candle, Zone, statuses, DataClass)
  market_hours.py        gold hours, sessions, kill zones (DST-aware)
  core/                  db, runtime trading settings, logs/audit, security, time utils
  data/                  providers/, manager (failover/quality), storage, resample, validation, importers, symbols
  analysis/              indicators, structure, smc, ict, classical, mtf
  strategies/            base helpers + strategy modules
  signals/               risk, scoring, engine, lifecycle, repository
  news/                  models, sources registry, sanitize, sentiment, dedupe, events, engine, impact, finbert, adapters/
  crossmarket.py         correlations & regimes
  backtest/              engine (+walk-forward), metrics (+Monte Carlo)
  paper/                 paper trading account
  ml/                    features, training (purged CV, calibration, gates), registry (versions, drift)
  telegram/              bot transport, message formatting
  firebase/              token verification, Firestore mirror with quota guard
  reports/               report builder, CSV/PDF
  monitoring/            health snapshot, availability
  services/              container (orchestration), notifier, commands, jobs
  api/                   routers
backend/scripts          tokens, import, backtest, train, verify sources, backup, set_role
mt5_bridge/server.py     Windows read-only bridge
frontend/src             lib (api, auth, i18n, hooks, format), components, pages
firebase/                hosting config, Firestore rules & indexes
```

## Data model

* **SQLite `gold_ai_scalper.db`:** signals, signal_updates, candidates, paper_accounts, paper_trades,
  news_articles, economic_events, settings, audit_logs, system_logs, notification_logs, reports,
  backtests, known_logins, api_usage.
* **SQLite `market_data.db`:** candles (provider, symbol, timeframe, t), ticks (14-day retention).
* **Firestore (mirror):** users, signals, signal_updates, market_snapshots, news_articles, news_sources,
  economic_events, strategies, strategy_results, backtests, model_versions, paper_trades, daily_reports,
  weekly_reports, system_logs, notification_logs, settings, audit_logs. Only the backend writes; browsers read per role.
* **Files:** `data/models/<version>/` (joblib + metadata), `data/backtests/*.json`, `data/backups/`.

## Retention

Ticks 14 days · system logs and engine candidates 30 days · notification logs 90 days ·
signals, reports, audit log and models are kept (back them up with `scripts/backup.py`).
