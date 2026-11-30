# Implementation status

Snapshot of what is built, verified, incomplete and blocked. Updated at the end of this
development session.

## Verified in this session

| Check | Result |
|---|---|
| Backend lint (`ruff check app tests`) | passing |
| Backend tests on SQLite | **271 passed**, 7 skipped (wrong-direction mode not applicable to non-directional agents) |
| Backend tests on PostgreSQL 16 | **271 passed**, 7 skipped |
| Alembic migrations (PostgreSQL) | `upgrade head`, `check` (no drift), `downgrade base` → `upgrade head` round-trip all passing |
| `pip-audit` (runtime requirements) | no known vulnerabilities |
| Frontend `tsc --noEmit` | passing |
| Frontend `next build` (13 routes) | passing |
| `npm audit --omit=dev` | 0 vulnerabilities |
| `docker compose config` | valid |
| End-to-end run (backend + frontend, SIMULATED data) | login, all 11 pages, scan → 12-agent vote → NO TRADE report, backtests, validation pipeline, Arabic RTL, 390 px mobile (no horizontal overflow) checked in a real browser |

### Key test evidence

- `test_pipeline_proof.py`: through the real orchestrator, consensus engine, execution engine
  and database, **no order or position is created** when any of the 12 default required
  agents rejects, abstains, errors, times out, returns invalid output, or (directional agents)
  disagrees on direction; also: disabled required agent, kill switch, configured-but-failing
  integration, market data failure, and price drift after approval all prevent execution.
  Unanimous approval executes exactly one paper position with stop-loss and take-profit orders.
- `test_consensus.py`: every rule, plus a 500-case randomized property test that TRADE occurs
  if and only if every required agent approved.
- Risk sizing (incl. $50/$100/$500/$1,000 accounts, minimum order and notional violations,
  excessive fees), indicator causality (no look-ahead), backtest look-ahead immunity, shadow
  trading uses only post-decision data, paper fills/partial fills/insufficient funds/gaps,
  duplicate order prevention, tampered proposal refusal, live mode refusal, reconciliation,
  RBAC, CSRF, lockout, session revocation, encrypted credentials, secrets not exposed,
  prompt-injection detection, fact-checking independence rules, impersonation and
  coordination detection, X/Binance adapters against recorded HTTP responses (including
  429/403/network failures without fabricated data), LLM failure fails closed, database
  failure creates nothing, state persists across restart.

## MetaTrader 5 integration (added after the first delivery)

| Item | Status |
|---|---|
| Windows bridge (`mt5-bridge/aegis_mt5_bridge.py`, official `MetaTrader5` package) | built; tested against an in-memory fake of the package, **not yet run against a real MT5 terminal** (requires Windows) |
| MT5 market-data provider (UTC conversion, data validation, history for backtests) | built and tested |
| Execution venue switch (internal paper / MT5 demo) and **auto / manual** mode | built and tested; browser-verified (manual Execute → bridge opened the order with SL/TP) |
| Signals page (pending signals, countdown, Execute / Dismiss, signal history) | built; English and Arabic verified |
| Safety: demo-only (server + bridge), re-validation, price-drift guard, idempotency + adoption, unexpected-position kill switch, MT5-equity loss limits | built and tested (19 MT5 tests) |
| Signals-only mode (Telegram notifications, no orders, hypothetical track record, TP/SL outcome alerts) | built and tested (`tests/test_signals_mode.py`) |
| Linux signals server without MT5: Twelve Data / OANDA providers (credit limiter, caching, history paging, market-hours), Telegram `/validate` + Activate buttons, `/resume` in signals mode, one-command installer `deploy/vps-install.sh` | built and tested with mocked APIs (`tests/test_fxdata.py`); the installer's Docker run was not executed in the build sandbox (no Docker daemon, external APIs blocked) |
| Found and fixed during live testing | comma-separated list env vars (e.g. `WATCHLIST=XAUUSD`) crashed start-up — fixed and covered by `tests/test_config.py` |

## Completed (by phase)

1. **Foundation**: architecture, project structure, 33-table schema + migrations,
   authentication (bcrypt, sessions, CSRF, RBAC, TOTP MFA, lockout), configuration, dashboard shell.
2. **Market data & analysis**: provider interface, Binance REST + WebSocket adapter (reconnect,
   rate-limit back-off, de-duplication, time sync), data-quality/staleness validation, explicit
   simulated provider, causal indicators, scanner, technical/regime/liquidity/quant agents.
3. **Intelligence**: RSS news engine, X API v2 engine (watchlists, credibility, coordination,
   impersonation, duplicates, corrections), fact-checking, EN/AR sentiment, calendar (feed +
   manual), FRED macro, Fear & Greed, Whale Alert, manipulation detection.
4. **Orchestration & consensus**: parallel independent stage-1 agents, stage-2 critical review,
   policy-based required-agent resolution, deterministic unanimous consensus, risk engine.
5. **Paper trading**: realistic paper broker, execution engine, position management,
   reconciliation, trade history and CSV export.
6. **Validation & learning**: backtesting (walk-forward, OOS, Monte Carlo, sensitivity,
   baselines), strategy versioning with human activation and rollback, shadow trading, agent
   effectiveness, learning recommendations with five gates.
7. **Dashboard**: 11 pages, live WebSocket updates, consensus visualization, EN/AR + RTL,
   responsive; notification system (in-app, Telegram, Discord, email; quiet hours).
8. **Hardening & deployment**: security headers/CSP, rate limiting, audit log, retention,
   Docker images, Compose stack with Caddy HTTPS and daily backups, CI workflow, docs.
9. **Live trading controls**: preflight checks, credential handling, refusal paths. (Order routing not built — see below.)

## Incomplete / not implemented

| Item | Status |
|---|---|
| Live (real-money) order routing | **Not implemented by design.** MT5 execution is demo-only; real accounts are refused. |
| Markets beyond crypto spot | Gold/forex/indices via MT5 (any symbol your broker offers; tested with XAUUSD). No other non-crypto adapters. |
| Official exchange/earnings fundamentals for stocks | Not implemented (crypto MVP). |
| Push notifications (mobile) | Not implemented; in-app, Telegram, Discord and email are. |
| Point-in-time news/social backtesting | Not available (no historical data source); documented as a backtest limitation. |
| Multi-replica scaling | Single backend replica; Redis pub/sub + shared rate limiter needed to scale out. |
| Automated browser (E2E) test suite | UI verified manually in a real browser this session; no committed Playwright suite yet. |
| Docker image build | Dockerfiles and Compose written and validated syntactically; images were not built here because no Docker daemon was available in the development sandbox. |

## External blockers in the development environment

- Outbound access to market/news/social hosts (Binance, X, RSS publishers, alternative.me,
  FRED, Whale Alert) was blocked by the sandbox network policy. The live adapters are tested
  against recorded HTTP responses; the running app correctly showed `UNAVAILABLE` / `down`
  states. They will work once deployed where these hosts are reachable.
- No API credentials were provided (X, Whale Alert, FRED, LLM providers, notification
  channels), so those integrations remain in their honest disconnected state.
- No strategy has been activated: on the SIMULATED random-walk data every strategy failed
  validation (as it should). Run the validation pipeline on real historical data after deployment.
