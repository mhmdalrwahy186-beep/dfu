# Implementation plan & progress tracker

Status as of 2026-12-07. ✅ done and tested · 🟡 implemented, needs verification on the operator's machine (external service) · ⬜ not done

## Phase 1 — Architecture & requirements validation ✅
- Inspected the repository. It already contained an unrelated Next.js project, so this platform lives in `gold-ai-scalper/` and touches nothing else.
- Checked current public docs (Dec 2026) for: MT5 Python API (Windows-only wheels), OANDA v20 practice hosts and pricing limits,
  Twelve Data (Basic: 8/min, 800/day; gold on paid plans), Alpha Vantage (25/day), Finnhub (~60/min, forex candles possibly premium),
  Fed RSS feeds, BLS API v2 limits, GDELT DOC 2.0 (~1 req / 5 s), NewsAPI (dev-only), Marketaux (100/day), Firestore Spark (50k reads / 20k writes per day),
  FinBERT (licence not stated on model card). Summary in NEWS_SOURCES.md.
- Unsupported / restricted: native MT5 on macOS/Linux (→ bridge); Reuters/Bloomberg/FT/WSJ/AP feeds (paid/paywalled → link + GDELT metadata);
  Investing.com (no API, scraping prohibited); DailyFX (discontinued); LBMA/CME data (licensed); Trading Economics (paid).

## Phase 2 — Market data integration ✅/🟡
✅ provider interface, failover, reconnection, validation, freshness, symbol mapping, server-time sync, rate limits, compatibility hold
🟡 live connectivity to MT5 / OANDA / Twelve Data / Alpha Vantage / Finnhub (needs credentials, and the build sandbox blocks these hosts)

## Phase 3 — Historical data storage ✅
SQLite candles/ticks per provider, CSV importers (MT5, Dukascopy, generic), retention, online backup

## Phase 4 — Technical analysis engine ✅
Indicators, structure (BOS/CHoCH/MSS), SMC, ICT, classical TA, multi-timeframe analysis with closed bars only

## Phase 5 — Risk management & signal engine ✅
Gates, 4 strategy modules, net-of-cost risk plans, scoring, signal lifecycle, duplicate prevention, kill switch

## Phase 6 — Multi-source news engine ✅/🟡
✅ registry, adapters, sanitising, clustering/verification, calendar parsing, blackouts
🟡 every feed URL must be confirmed with `scripts/verify_sources.py`

## Phase 7 — News sentiment ✅
Gold-specific rules (negation, contradictions, volatility), optional FinBERT feature, surprise analysis, historical impact analysis

## Phase 8 — Cross-market intelligence ✅/🟡
✅ rolling correlations and regimes, BUY/SELL view · 🟡 needs FRED key and broker symbols

## Phase 9 — Firebase ✅/🟡
✅ token verification, roles, quota-guarded mirror, rules, indexes, hosting config · 🟡 deploy to your project

## Phase 10 — Telegram ✅/🟡
✅ transport, rate limiting, retries, commands with admin restriction, all notification types · 🟡 needs a bot token

## Phase 11 — Website & dashboard ✅
21 pages, ar/en + RTL, dark/light, PWA, charts with zones/levels/markers, data-class labels. Checked visually in headless Chromium (desktop, Arabic RTL, mobile).

## Phase 12 — Backtesting ✅
Same engine, costs, latency, pessimistic intrabar handling or tick replay, walk-forward, Monte Carlo, breakdowns

## Phase 13 — Paper trading ✅
Virtual account following signals, partial closes, commission, journal, performance

## Phase 14 — Machine learning ✅
5 algorithms, purged walk-forward, calibration, gates, champion/challenger, rollback, drift

## Phase 15 — Security & performance testing ✅
Auth/role/rate-limit/validation/injection/no-execution tests; `pip-audit`: no known vulnerabilities; `npm audit`: transitive grpc-js advisory (not in the browser bundle, see SECURITY.md).
Performance: ~0.1–0.2 s per engine evaluation (fine live: one evaluation per closed M1 bar).

## Phase 16 — Documentation & deployment ✅
README, ARCHITECTURE, SECURITY, NEWS_SOURCES, API, DEPLOYMENT, TROUBLESHOOTING, Dockerfiles, compose, `.env.example`.
Docker images were not built here (no Docker daemon in the build sandbox); `docker compose config` validated.

## Test results (2026-12-07)
- Backend: `pytest` → **90 passed** (market data, analysis, signals/lifecycle, news, backtest/ML/paper, API/security/Telegram/Firestore/no-execution)
- Frontend: `tsc -b` clean, `vite build` OK, `vitest` **3 passed**
- Live smoke test: API + engine started with no credentials → degraded safely (NO_TRADE, reasons reported, no crash)

## Next steps for the operator
1. Fill in `.env` (data provider, `FRED_API_KEY`, tokens) and run `scripts/verify_sources.py`.
2. Import 6–12 months of M1 history from your broker; run backtests and walk-forward; review per-session and per-regime results.
3. Run paper mode for several weeks; then decide on production approval.
4. Suggested additions: CFTC COT adapter, Treasury FiscalData auctions adapter, Firestore read-only fallback in the hosted dashboard.
