# Estimated operating costs

Estimates only, in USD. Provider prices change; verify each provider's current pricing
before relying on these numbers. The dashboard (`/api/system/costs`) tracks actual usage
per category: AI, X, market data, news, notifications, and paper trading fees.

## Baseline paper-trading deployment

| Item | Typical cost | Notes |
|---|---|---|
| Hosting (VM, 2 vCPU / 4 GB) | ~$10–40 / month | Any VPS/cloud VM running Docker |
| Domain + TLS | ~$1 / month + free TLS | Caddy obtains Let's Encrypt certificates |
| Off-host backup storage | <$1–5 / month | Object storage for `./backups` |
| Binance public market data | $0 | Public REST/WebSocket; subject to rate limits and regional availability |
| FRED macro data | $0 | Free API key |
| Fear & Greed index | $0 | Public endpoint |
| RSS feeds | $0 for permitted public feeds | Licensed feeds (Reuters, Bloomberg) are commercial contracts |
| Telegram / Discord notifications | $0 | Email depends on your SMTP provider |
| **Total (no paid data, no LLM)** | **~$15–50 / month** | All 20 agents run deterministically |

## Optional paid integrations

| Item | Cost driver | Notes |
|---|---|---|
| X API v2 | Paid access tier required for recent search | Verify current tiers and limits at the X developer portal. The engine queries every 5 min with batched queries. |
| Whale Alert | Paid API plans | Verify current pricing. |
| Licensed news (Reuters/Bloomberg/FT APIs) | Enterprise contracts | Only integrate under a valid licence. |
| Claude (default `claude-opus-5-5`) | $4 / M input, $20 / M output tokens | A critical-review call (~2k in / ~0.5k out) ≈ $0.02. |
| Other LLMs | per provider | OpenAI / Gemini prices in `llm/providers.py` are estimates; local models cost only compute. |

### LLM cost example

LLM enrichment runs only for agents configured to use it (12 and 16) and only when a
candidate passed the cheap deterministic scan. With ~20 candidate evaluations per day:
20 × 2 calls × ~$0.02 ≈ **$0.80 / day ≈ $25 / month** on `claude-opus-5-5`. Cached responses
are free and hard daily/monthly budget caps (`AI_DAILY_BUDGET_USD`, `AI_MONTHLY_BUDGET_USD`)
stop spending; affected agents then fail closed (NO TRADE).

## Built-in cost controls

- Deterministic scanner filters first; the agent pipeline runs only for valid candidates.
- A given signal is evaluated once (no repeated agent calls).
- Market data caching (5–20 s for books/tickers, 1 h for symbol rules).
- News de-duplication (content hash) and event clustering.
- LLM response caching and per-day / per-month budgets.
- Required agents are **never** skipped to save cost.

## Trading costs (paper simulation)

Fees default to 0.1 % taker per leg plus spread and estimated slippage; the risk engine
rejects trades whose costs make the 2:1 after-cost reward:risk impossible, and the Liquidity
agent rejects trades where costs exceed 35 % of the risk budget.
