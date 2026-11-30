# The 20 agents

Every voting agent returns a schema-validated `AgentReport`:
`agent_id, proposal_id, proposal_version_hash, symbol, decision (APPROVE|REJECT|ABSTAIN|ERROR|NOT_APPLICABLE),
direction, confidence, evidence[], data_sources[], data_freshness{}, risks[], rejection_reasons[], timestamp,
expires_at, latency_ms`.

Wrapper guarantees (`agents/base.py`): per-agent timeout (default 20 s) → `ERROR`; any
exception or invalid output → `ERROR`; a `REJECT` without a reason gets one; approvals
expire after `APPROVAL_TTL_SECONDS` (default 300 s). Parameters are configurable per agent
(Agent Control → agent → Configuration; unknown keys are rejected).

| # | Agent | Stage | Direction | Default policy (crypto) | Data | Approves when… / rejects when… |
|---|---|---|---|---|---|---|
| 01 | Market Scanner | 1 | – | required | OHLCV, 24h ticker | Generates candidates from strategy signals on **closed** 1h bars and ranks them (trend alignment, momentum, volume, ADX, RSI). Votes REJECT if score < 55, price drifted > 0.5 ATR from entry, or 24h volume below filter. |
| 02 | Technical Analysis | 1 | required | required | 15m/1h/4h/1d OHLCV | Weighted multi-timeframe score from EMA 9/20/50/100/200 stack, MACD, RSI, ADX/DI, structure (HH/HL), VWAP; reports support/resistance, Fibonacci, candlestick & chart patterns, divergences. Rejects on direction mismatch, weak score, overbought/oversold, opposing divergence. |
| 03 | Fundamental / Macro | 1 | optional | required_if_configured (FRED) | FRED (fed funds, CPI, unemployment), token-unlock schedule | Rejects on risk-off macro bias for longs or a large token unlock (≥1 % supply in 7 days). |
| 04 | X/Twitter Intelligence | 1 | – | required_if_configured (X token) | X API v2 recent search | ERROR if the feed is unhealthy. Rejects on material **unverified** posts or confirmed posts contradicting the trade. Coordinated / false / duplicate posts are excluded from sentiment; injection patterns are flagged. |
| 05 | Global News | 1 | – | required_if_configured (RSS) | Permitted RSS / licensed feeds | Rejects on credible security/exchange incidents, confirmed high-impact contrary news, unverified breaking news. |
| 06 | Fact-Checking | 1 | – | required | Stored news & posts | Verifies every material claim: official primary source → CONFIRMED; otherwise ≥2 independent credible sources (copies of one original don't count); impersonation → FALSE; coordination → MISLEADING; corrections/old → OUTDATED; credible contradiction → UNVERIFIED. Any material non-confirmed claim → REJECT. |
| 07 | Market Sentiment | 1 | optional | required | Fear & Greed, funding rate, open interest, news/X sentiment | ABSTAIN with no sentiment input. Rejects crowded positioning (extreme greed / high funding for longs) or opposing composite sentiment. |
| 08 | Whale & On-Chain | 1 | – | required_if_configured (Whale Alert) | Verified large transfers | Treats flows as risk flags, not predictions; rejects longs on exchange inflows above threshold. `not_applicable` for non-crypto assets. |
| 09 | Volume & Liquidity | 1 | – | required | Order book, volume | Rejects if spread > 0.1 %, est. slippage > 0.15 %, 1 % depth < 10× order, 24h volume < $10M, or costs > 35 % of risk. |
| 10 | Market Regime | 1 | required | required | 4h / 1d OHLCV | Classifies strong/weak bull/bear, sideways, high/low volatility, abnormal. Rejects strategy–regime incompatibility, abnormal conditions, opposing daily strong trend. |
| 11 | Economic Calendar | 1 | – | required | Calendar feed or manual entries | ABSTAIN if no calendar source exists; ERROR if the feed is stale. Rejects inside blackout windows (60 min before / 30 min after high-impact USD events, configurable). |
| 12 | Market Impact | 1 | optional | required | Verified news, volatility | Gives an uncertainty band (±1.5 ATR), checks whether verified events are priced in; rejects if verified events imply the opposite direction. Optional LLM view can only add a rejection. |
| 13 | Manipulation Detection | 1 | – | required (**veto**) | OHLCV, book, posts, news | Scores pump/dump, wash trading, spoofing walls, coordinated campaigns, fake announcements, prompt injection, artificial hype. Veto at score ≥ 0.5. |
| 14 | Quant Strategy | 1 | required | required | OHLCV, validation records | Only strategies with an **active validated version** (validated on matching data type) may trade. Requires active signal, ≥30 validation trades, positive lower-bound EV (Wilson bound on win rate). |
| 15 | Risk Management | 1 | – | required (**absolute veto**) | Ledger, book, symbol rules | Independently re-sizes the position and runs every portfolio check (see Risk Center). Any failure → REJECT. |
| 16 | Critical Review | **2** | – | required (**veto**) | Stage-1 reports + raw data | First runs its own checks (stale snapshot, unreasonable target, false breakout, low-volume breakout, recomputed R:R, duplicates), then reviews peers (excessive confidence, overbought warnings, source diversity, injected text). Never approves because others agree. Optional LLM adversarial review adds objections only. |
| 17 | Master Consensus | – | – | operational | All reports | Runs the deterministic consensus engine. Has **no** override capability. |
| 18 | Execution & Position Mgmt | – | – | operational | Paper broker | Re-validates and executes deterministically; manages stops/targets; reconciles. |
| 19 | Shadow Trading | – | – | operational | Post-decision candles | Simulates rejected proposals hypothetically. |
| 20 | Learning & Optimization | – | – | operational | History | Produces recommendations; never changes production. |

## LLM usage

Optional per agent (`llm_provider`: anthropic | openai | gemini | local). Used by agents
12 and 16 today. Rules:

- Untrusted content is wrapped in explicit `UNTRUSTED_*_DATA` delimiters and scanned for
  injection patterns first.
- Output must validate against a Pydantic schema; otherwise `ERROR` → NO TRADE.
- LLM output can only **add** objections. It cannot change a deterministic rejection into an
  approval, compute numbers, or reach any tool, credential or order path.
- Responses are cached; daily/monthly spend limits are enforced from `api_usage`.
- Using several models does not guarantee independence; agent effectiveness and correlated
  errors are measured in the Shadow and Learning centers.

## 21 — Smart Money Concepts (required)

`app/agents/smc_agent.py`. Deterministic detection on closed 1h candles (4h for context): fractal swing points,
Break of Structure (BOS), Change of Character (CHoCH), order blocks (last opposite candle before a structure
break), unfilled fair value gaps, liquidity sweeps (wick beyond a swing, close back inside) and the position
in the 100-bar dealing range (premium / discount).

* **Rejects** when: a CHoCH against the trade happened in the last 8 bars; a liquidity sweep against the trade
  in the last 3 bars; or the entry is at the extreme 8 % of the range (buying at the top / selling at the bottom).
* Everything else (4h structure against the trade, order blocks, FVGs) is reported as evidence or risk.
* Parameters: `recent_bars` 8, `sweep_bars` 3, `extreme_zone` 0.92.
* These concepts are treated as testable hypotheses, not guaranteed market behaviour.
