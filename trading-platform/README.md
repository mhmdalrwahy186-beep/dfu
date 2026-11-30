# VX Trading — Multi-Agent Consensus Trading Platform

_(internal code name: Aegis)_

A risk-controlled, auditable trading platform where **21 specialized agents** evaluate the
same frozen market snapshot independently, and a **deterministic unanimous-consensus engine**
allows a trade only when *every* required agent approves the *exact same* proposal version.

> **Paper trading by default. No profits are guaranteed.** Simulated results are not real
> earnings. Real-money (live) trading is disabled; MetaTrader 5 execution is limited to DEMO accounts. The system is
> designed around one idea: **sometimes the best trade is no trade.**

| | |
|---|---|
| Backend | Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2.1, Alembic, asyncio, WebSockets |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4, TradingView Lightweight Charts, Recharts, Motion |
| Database | PostgreSQL 16 (production) · SQLite (development / tests) |
| Infra | Docker, Docker Compose, Caddy (automatic HTTPS), GitHub Actions |
| Tests | 287 automated tests (+7 parametrized skips), run on both SQLite and PostgreSQL |

## What is in the box

- **21 agents** (`backend/app/agents/`): Scanner, Technical (8 timeframes available, 4 used in voting),
  Fundamental/Macro, X/Twitter, News, Fact-Checking, Sentiment, On-Chain, Liquidity, Regime,
  Economic Calendar, Market Impact, Manipulation Detection (veto), Quant Strategy, Risk Management
  (absolute veto), Critical Review / Devil's Advocate (veto), Master Consensus, Execution,
  Shadow Trading, Learning, Smart Money Concepts.
- **Unanimous consensus engine** (`app/consensus.py`): pure function; no majority voting,
  no overrides, version-hash pinning, approval expiry, direction agreement, veto checks.
- **Deterministic risk engine** (`app/risk.py`): cost-aware position sizing, 0.5 % risk/trade,
  2 % daily loss, 5 % drawdown, ≥2:1 reward:risk after costs, 3 positions, no leverage,
  no borrowing, short selling off — all bounded by hard-coded safe limits.
- **MetaTrader 5 (demo) integration** via a Windows bridge (`mt5-bridge/`) with an
  **auto / manual** execution switch and a **Signals** page (Execute / Dismiss). See [docs/MT5.md](docs/MT5.md).
- **Signals-only Linux server** (no Windows / MT5): gold quotes from Twelve Data or OANDA, signals and
  TP/SL outcomes on Telegram, strategy validation and activation from Telegram (`/validate`).
  One-command install: [docs/VPS_AR.md](docs/VPS_AR.md).
- **Paper broker + execution engine**: order-book walking, partial fills, fees, spread,
  slippage, latency, minimum order sizes, idempotent client order IDs, stop/target management,
  ledger reconciliation.
- **Shadow trading** of rejected opportunities (separate ledger, no look-ahead).
- **Backtesting & validation**: next-bar fills, costs, walk-forward, out-of-sample,
  Monte Carlo, cost sensitivity, baseline comparisons; strategies trade only after
  passing validation *and* explicit human activation.
- **Learning engine** that only *recommends*; five gates (backtest → OOS → walk-forward →
  paper → human approval), versioning and rollback.
- **Intelligence engines**: permitted RSS feeds, official X API v2, economic calendar
  (feed or manual), FRED macro, Fear & Greed, Whale Alert — each with an honest
  disconnected state.
- **Security**: bcrypt, signed httpOnly session cookies, CSRF double-submit, RBAC
  (admin/trader/viewer), TOTP MFA, account lockout, Fernet-encrypted broker keys, rate
  limiting, security headers/CSP, prompt-injection detection, audit log.
- **Dashboard** (EN / العربية with RTL): dashboard, markets, agent control center, live
  consensus visualization, intelligence center, trade history (CSV), shadow center, risk
  center + kill switch, backtesting, learning, settings.

## Quick start (development)

```bash
# Backend
cd trading-platform/backend
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
export DATABASE_URL=sqlite:///./aegis.db \
       MARKET_DATA_PROVIDER=binance \
       BOOTSTRAP_ADMIN_EMAIL=you@example.com BOOTSTRAP_ADMIN_PASSWORD='choose-a-strong-pass-123'
.venv/bin/uvicorn app.main:app --port 8000        # API docs: http://localhost:8000/docs

# Frontend (second terminal)
cd trading-platform/frontend
npm ci
NEXT_PUBLIC_WS_URL=ws://localhost:8000/ws BACKEND_URL=http://localhost:8000 npm run dev
# open http://localhost:3000
```

No network access to market data? Use `MARKET_DATA_PROVIDER=simulated` — every screen is
then labelled **SIMULATED DATA**, and the simulated provider is never used as a fallback.

Production: see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) (`docker compose up -d --build`).

## Run the tests

```bash
cd trading-platform/backend && .venv/bin/pytest -q          # SQLite
TEST_DATABASE_URL=postgresql+psycopg://user:pw@localhost/aegis_test .venv/bin/pytest -q
cd ../frontend && npm run typecheck && npm run build
```

`tests/test_pipeline_proof.py` proves, through the real orchestrator, consensus, execution
engine and database, that **no order is created** when any required agent rejects,
abstains, errors, times out, returns invalid output, or disagrees on direction
(12 required agents × 6 failure modes).

## Documentation

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, diagrams, decision pipeline, data model |
| [docs/AGENTS.md](docs/AGENTS.md) | All 20 agents: inputs, logic, veto rules, parameters |
| [docs/MT5.md](docs/MT5.md) | MetaTrader 5 setup (Arabic + English), auto/manual execution, safety |
| [docs/SIGNAL_BOT.md](docs/SIGNAL_BOT.md) | Telegram signal bot: requirements → implementation, gaps, credentials |
| [docs/VPS_AR.md](docs/VPS_AR.md) | Phone-only: signals server on a Linux VPS + Telegram (Arabic) |
| [docs/INSTALLATION.md](docs/INSTALLATION.md) | Local setup, configuration, first admin |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Docker Compose, HTTPS, backups, upgrades, operations |
| [docs/API.md](docs/API.md) | Endpoint reference (+ `docs/openapi.json`) |
| [docs/USER_MANUAL.md](docs/USER_MANUAL.md) | Using every screen (English + العربية) |
| [docs/SECURITY.md](docs/SECURITY.md) | Security controls and threat model |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Common problems and fixes |
| [docs/OPERATING_COSTS.md](docs/OPERATING_COSTS.md) | Cost estimates and cost controls |
| [docs/STATUS.md](docs/STATUS.md) | Completed / incomplete features, known blockers, test evidence |

## Repository layout

```
trading-platform/
├── backend/
│   ├── app/
│   │   ├── agents/        20 agents, contract, registry & voting policies
│   │   ├── api/           REST routes, auth routes, WebSocket
│   │   ├── execution/     paper broker, execution engine, portfolio
│   │   ├── intel/         news, X, fact-check, calendar, macro, sentiment, text analytics
│   │   ├── llm/           Claude / OpenAI / Gemini / local providers, budget manager
│   │   ├── market/        provider interface, Binance REST+WS, simulated, data quality
│   │   ├── security/      auth, crypto, sanitizer, rate limiting
│   │   ├── services/      orchestrator, backtest, shadow, learning, monitor, notifications
│   │   ├── consensus.py   deterministic unanimous consensus
│   │   ├── risk.py        deterministic risk engine
│   │   ├── strategies.py  quant strategies (shared by live & backtest)
│   │   └── indicators.py  causal technical indicators
│   ├── migrations/        Alembic
│   └── tests/
├── frontend/src/          Next.js app (app router), components, lib (api, i18n, events)
├── mt5-bridge/            Windows-side MetaTrader 5 bridge (Python, official MetaTrader5 package)
├── deploy/                Caddyfile, backup script
├── docs/
├── docker-compose.yml
└── .env.example
```

## Relationship to the rest of this repository

This repository also contains an unrelated, previously built project (the "دفء" clothing
donation platform) at its root. Per the instruction not to delete existing work, the trading
platform lives entirely in `trading-platform/` and shares no code or configuration with it.
