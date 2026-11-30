# VX Trading — AI multi-agent Telegram signal bot

This document maps the "AI Multi-Agent Telegram Trading Bot" requirements onto this code base,
and states plainly what is different or not implemented. Install: [VPS_AR.md](VPS_AR.md) (Arabic, phone-only).

## How a signal is produced

```
market data (Twelve Data / OANDA / MT5 / Binance)  ──► validated snapshot (stale / gap / quality checks)
        │
        ▼
strategy candidate (only strategies that PASSED validation and were activated)
        │
        ▼
21 agents analyse the SAME frozen snapshot independently ──► deterministic unanimous consensus
        │                                                     (any reject / abstain / error / timeout → NO TRADE)
        ▼
risk engine (absolute veto) ──► signal card + chart on Telegram ──► lifecycle monitoring
```

When uncertain the answer is **NO TRADE**. Nothing is executed in signals-only mode; live (real-money)
order execution is disabled.

## Requirement → implementation

| Requirement | Where | Notes |
|---|---|---|
| Market Analysis agent (structure, S/R, trend, liquidity, MTF) | agents 01 Scanner, 10 Regime, 09 Volume & Liquidity, 02 (support/resistance) | `app/agents/market_agents.py` |
| Technical Analysis agent (RSI, MACD, EMA 20/50/200, Bollinger, ATR, Fibonacci, volume, candles, VWAP) | agent 02 | multi-timeframe weighted score; never a single indicator |
| News & Sentiment (X API, news, calendar, central banks) | agents 03, 04, 05, 06 (fact-check), 07, 11, 12 | external text is sanitised, prompt-injection checked, treated as data |
| Risk Management (SL/TP, R:R, sizing, daily loss, spread, slippage, correlation) | agent 15 + `app/risk.py` | absolute veto; deterministic; bounded by hard safety limits |
| Smart Money Concepts (OB, FVG, BOS, CHoCH, sweeps, premium/discount) | agent 21 `app/agents/smc_agent.py` | hypotheses; rejects only on clear contrary structure |
| Historical Analysis (backtest, PF, DD, EV, OOS, walk-forward) | agent 14 + `app/services/backtest.py` | strategies trade only after validation (auto weekly with `/auto`) |
| Manipulation detection | agent 13 (veto) | flags conditions, never claims proof |
| Final decision | agent 16 critical review + `app/consensus.py` | version-hash pinned, expiry, same direction required |
| Signal format (entry zone, SL, TP1-3, R:R, score, TF, expiry, trend, risk level, agent checklist, reason, chart) | `app/services/signal_format.py`, chart in `signal_assist.py` | TP3 is labelled "not validated"; score is not a probability |
| Lifecycle (TP1, TP2, TP3, SL, expiry, invalidation, news) | `signal_assist.management_alerts`, `monitor.resolve_shadow` | each alert once; restart-safe (state in DB) |
| Commands `/start /market /scan /gold /btc /forex /signals /agents /performance /history /risk /news /settings /pause /resume /help` | `app/services/telegram_ui.py`, `telegram_bot.py` | inline buttons; Arabic / English |
| Dashboard (win rate, PF, DD, simulated balance, by asset/strategy/month, agents, rejected, active, history) | Signals, Shadow, Agents, Trades pages (Next.js) | simulated vs executed clearly labelled; costs estimated |
| Data: MT5, Binance, Twelve Data, OANDA | `app/market/*`, `app/mt5/*` | reconnection, rate limits, stale-data detection, never fabricated |
| Security | `app/security/*`, Telegram chat-id allow-list, audit log | secrets only in `.env`; never sent in messages |
| Deployment, auto-restart, recovery | `docker-compose.vps.yml` (`restart: unless-stopped`), `deploy/vps-install.sh` | signal monitoring state lives in PostgreSQL |

## Differences from the requested stack (deliberate)

| Requested | Used | Why |
|---|---|---|
| Aiogram | own small Telegram client on httpx (long polling) | already in production, fully tested, no extra dependency |
| LangGraph | deterministic orchestrator (`app/services/orchestrator.py`) | the decision must be deterministic and auditable; LLMs are optional helpers |
| Redis | PostgreSQL + in-process event bus | single process; no cross-process queue needed |
| APScheduler | asyncio background loops (`runtime.py`) | same behaviour, fewer moving parts |
| Plotly | matplotlib (Telegram PNG), Recharts (dashboard) | static PNG for Telegram, interactive charts in the web app |

## Not implemented (honest list)

* TradingView webhooks and Alpha Vantage data provider.
* Entry-zone "reached" alerts: signals are sent at the current market price, so the price is already in the zone.
* Real-money execution (disabled by design).

## Needs credentials or paid plans

| Integration | Needs |
|---|---|
| Telegram | bot token from @BotFather (free) |
| Twelve Data | API key (free plan: 800 credits/day, 8/min; free-plan coverage of XAU/USD and data delay must be checked on your account) |
| OANDA | practice-account token (availability depends on your country) |
| X (Twitter) | API v2 bearer token (recent search requires a paid tier) |
| FRED, Whale Alert | free API keys |
| Anthropic / OpenAI / Gemini | API keys (optional; the bot works without LLMs) |
