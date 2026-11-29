# Architecture

## 1. Principles

1. **Capital preservation first.** Every component fails closed: a missing, stale,
   invalid or late input produces *NO TRADE*, never a guess.
2. **Determinism where money moves.** Indicators, sizing, risk checks, consensus,
   order validation and execution are plain code. Language models are optional and
   can only *add objections*; they cannot approve, size or place orders.
3. **Independence.** Stage-1 agents receive the same immutable snapshot and run in
   parallel without access to each other's conclusions.
4. **Honesty about data.** Every snapshot carries a data mode — `LIVE`, `DELAYED`,
   `HISTORICAL`, `SIMULATED`, `UNAVAILABLE`. Nothing is fabricated when a provider fails.
5. **Auditability.** Proposals, every agent report, consensus results, orders, fills,
   risk events, configuration changes and logins are persisted.

## 2. Component diagram

```mermaid
flowchart LR
  subgraph Sources[External sources — untrusted]
    BIN[Binance REST + WebSocket]
    RSS[Permitted RSS feeds]
    XAPI[X API v2]
    CAL[Economic calendar feed / manual]
    FRED[FRED macro]
    FNG[Fear & Greed]
    WA[Whale Alert]
  end
  subgraph Backend[FastAPI process]
    MDE[Market Data Engine<br/>validation · staleness · cache]
    INT[Intelligence Engines<br/>news · X · calendar · macro · on-chain]
    ORC[Orchestrator]
    AG[20 Agents]
    CON[Consensus Engine<br/>pure function]
    RISK[Risk Engine]
    EXE[Execution Engine<br/>paper broker]
    SH[Shadow Engine]
    BT[Backtest / Validation]
    LE[Learning Engine]
    MON[Monitor<br/>auto kill switch]
    NOTI[Notifier]
    BUS[(Event bus)]
    API[REST + WebSocket API<br/>auth · RBAC · CSRF]
  end
  DB[(PostgreSQL)]
  UI[Next.js dashboard]
  BIN --> MDE
  RSS & XAPI & CAL & FRED & FNG & WA --> INT
  MDE --> ORC
  INT --> ORC
  ORC --> AG --> CON
  RISK --> AG
  CON -->|TRADE| EXE
  CON -->|NO_TRADE| SH
  EXE --> DB
  SH --> DB
  LE --> DB
  MON --> EXE
  ORC & EXE & MON --> BUS --> API --> UI
  ORC & EXE & MON --> NOTI
  API <--> DB
```

## 3. Decision pipeline

```mermaid
sequenceDiagram
  participant W as Worker (scan loop)
  participant M as Market Data Engine
  participant S as Scanner (cheap, deterministic)
  participant O as Orchestrator
  participant A as Stage-1 agents (parallel)
  participant C as Critical Review (stage 2)
  participant K as Consensus Engine
  participant E as Execution Engine
  W->>M: build_context(symbol)
  M-->>W: snapshot + quality report
  alt critical data missing or stale
    W-->>W: record "blocked", no agents run
  end
  W->>S: strategy signals on closed candles
  alt no signal
    S-->>W: nothing (no AI cost incurred)
  end
  S->>O: candidate
  O->>O: risk pre-sizing; freeze ProposalView + version hash
  O->>O: resolve required agents (policy) BEFORE analysis
  par independent evaluation
    O->>A: same frozen context
  end
  A-->>O: AgentReport (schema-validated, expiring)
  O->>C: stage-1 reports (read-only)
  C-->>O: adversarial report
  O->>K: required list + reports + risk/data flags
  K-->>O: TRADE / NO_TRADE + reasons
  alt TRADE
    O->>E: re-fetch fresh data; preflight (kill switch, expiry, hash, price drift)
    E-->>O: filled (idempotent) or refused → proposal superseded
  else NO_TRADE
    O->>O: shadow-record rejected proposal
  end
```

### Consensus rules (all must hold — `app/consensus.py`)

- Required list is resolved **before** analysis from the asset-class voting policy and is
  stored on the proposal; a rejecting agent is never removed from it.
- Every required agent returned `APPROVE`; `REJECT`, `ABSTAIN`, `ERROR`, `NOT_APPLICABLE`,
  missing (timeout) and expired approvals all block.
- Each report references the same proposal id **and** version hash. Any material change
  (entry, stop, target, size, snapshot, strategy) creates a new hash and invalidates prior
  approvals.
- Directional agents (02, 10, 14 *required*; 03, 07, 12 *optional*) agree with the
  proposal direction.
- Veto agents 13, 15, 16 must be in the required list.
- Deterministic risk checks passed, critical data fresh, proposal not expired, data mode not
  `UNAVAILABLE`, kill switch inactive.

The engine has no override parameter and the orchestrator never re-asks an agent to
reconsider: a given signal (symbol, strategy, direction, signal bar) is evaluated once.

### Voting policy

| Rule | Meaning |
|---|---|
| `required` | Must approve. Agents 01, 02, 06, 09, 10, 13, 14, 15, 16 can never be made optional. |
| `required_if_configured` | Required as soon as its integration is configured; if the operator has not configured it, the agent is recorded as excluded with an explicit reason *before* analysis. If configured but failing → ERROR → NO TRADE. |
| `not_applicable` | Predefined asset-class exclusion (e.g. on-chain for forex). |

Disabling a required agent does **not** remove it: it produces `ABSTAIN` and blocks trading.

## 4. Data model (33 tables)

Users & access: `users`, `user_settings`, `audit_logs`.
Accounts & brokers: `trading_accounts`, `broker_configs` (encrypted keys), `equity_snapshots`.
Agents: `agent_configs`, `agent_activity`, `voting_policies`.
Market: `market_snapshots`, `market_candles`.
Strategies: `strategies`, `strategy_versions`, `trading_signals`.
Decisions: `trade_proposals`, `agent_decisions`, `consensus_results`.
Execution: `orders` (unique `client_order_id`), `executed_trades` (fills), `positions`.
Shadow: `shadow_trades` (separate ledger).
Intelligence: `news_items`, `x_posts`, `x_watch_accounts`, `source_verifications`, `economic_events`.
Operations: `risk_events`, `notifications`, `api_usage`, `system_logs`, `system_state`,
`backtest_results`, `learning_recommendations`.

Paper trades are `positions`/`orders` with `mode = 'paper'` in a `trading_accounts` row with
`mode = 'paper'`; virtual funds never mix with real funds.

Migrations: `backend/migrations/` (Alembic). Indexes cover every foreign key, symbol,
status and timestamp column used in queries. Access control is enforced in the API layer
(RBAC); the application connects with a single least-privilege database role.

**Retention** (`services/monitor.py`): system logs 90 d, API usage 180 d, market snapshots
30 d, agent activity 60 d. Proposals, decisions, consensus results, orders, positions and
audit logs are retained indefinitely for auditability.

## 5. Runtime & scheduling

One FastAPI process hosts the API and a background scheduler (`app/runtime.py`):

| Loop | Interval | Work |
|---|---|---|
| positions | 5 s | stop-loss / take-profit management on live prices |
| intel | 5 min | news, X, calendar, Fear & Greed, Whale Alert, FRED |
| scan | `SCAN_INTERVAL_SECONDS` | candidate scan → agent pipeline |
| health | 60 s | auto-safety checks → kill switch |
| equity | 5 min | equity snapshot + ledger reconciliation |
| shadow | 10 min | resolve rejected-trade outcomes |
| maintenance | hourly (daily work) | recommendations, retention, daily/weekly summaries |

Each loop isolates its errors, logs them to `system_logs`, and retries on the next tick.
The Binance WebSocket stream reconnects with exponential back-off and drops duplicate /
out-of-order events.

**Scaling note.** The event bus and rate limiter are in-process; run a single backend
replica (as configured). Multi-replica deployments need Redis pub/sub and a shared rate
limiter — this is a documented substitution for the Redis recommendation.

## 6. Technology substitutions

| Recommended | Used | Why |
|---|---|---|
| Next.js 15 | Next.js 16.4 | Next ≤16.3 has published security advisories (npm audit). |
| LangGraph | Custom asyncio orchestrator | The pipeline is fixed and safety-critical; explicit code is easier to audit and test than a general graph framework. |
| shadcn/ui CLI | Hand-written shadcn-style components | Same patterns without generated boilerplate. |
| TA-Lib / VectorBT | NumPy implementations | No native build dependency; causality is tested explicitly. |
| Redis queues | DB-persisted state + in-process scheduler | Single-instance MVP; see scaling note. |
| CCXT | Native Binance adapter behind a provider interface | Smaller surface; other exchanges plug into `MarketDataProvider`. |
| Supabase | Plain PostgreSQL + Alembic | Portable; no vendor dependency. |
