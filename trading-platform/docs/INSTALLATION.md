# Installation

## Requirements

- Python 3.12+ (tested on 3.13), Node.js 20.9+ (tested on 22), npm
- PostgreSQL 16 for production (SQLite works for local development)
- Outbound HTTPS to the providers you enable (e.g. `api.binance.com`, `stream.binance.com:9443`)

## 1. Backend

```bash
cd trading-platform/backend
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt     # or requirements.txt for runtime only
```

Create `trading-platform/backend/.env` (read automatically) or export variables. Minimum
for local development:

```ini
DATABASE_URL=sqlite:///./aegis.db
MARKET_DATA_PROVIDER=binance          # or "simulated" for offline development
BOOTSTRAP_ADMIN_EMAIL=you@example.com
BOOTSTRAP_ADMIN_PASSWORD=a-strong-password-123
CORS_ORIGINS=http://localhost:3000
```

All variables are documented in [`../.env.example`](../.env.example).

Start the API (it creates tables automatically outside production and seeds strategies and
agent configuration; no market data or news is ever seeded):

```bash
.venv/bin/uvicorn app.main:app --port 8000
```

- OpenAPI / Swagger UI: http://localhost:8000/docs
- Alternative to the bootstrap variables: `.venv/bin/python -m app.cli create-admin you@example.com`

### Using PostgreSQL locally

```bash
createuser aegis -P && createdb -O aegis aegis
export DATABASE_URL=postgresql+psycopg://aegis:PASSWORD@localhost:5432/aegis
.venv/bin/alembic upgrade head
```

## 2. Frontend

```bash
cd trading-platform/frontend
npm ci
BACKEND_URL=http://localhost:8000 NEXT_PUBLIC_WS_URL=ws://localhost:8000/ws npm run dev
```

Open http://localhost:3000 and sign in. `/api/*` is proxied to the backend so session cookies
stay first-party; the WebSocket connects to `NEXT_PUBLIC_WS_URL` (in production the reverse
proxy serves both on one origin, so leave it empty).

## 3. First steps after login

1. **Settings → Multi-factor authentication**: enable TOTP for the admin account.
2. **Settings → Users & roles**: create `trader` / `viewer` accounts as needed.
3. **Intelligence → Economic calendar**: configure `ECONOMIC_CALENDAR_URL` or enter official
   high-impact events. Agent 11 abstains (blocking all trades) until a calendar exists.
4. **Backtesting → Run validation pipeline** for a strategy on real historical data. If all
   criteria pass, an admin must click **Approve & activate**. Until then agent 14 rejects
   every proposal — by design.
5. Optional: configure news feeds, X token, FRED, Whale Alert, LLM keys, notifications.
   Each integration agent becomes *required* as soon as it is configured.
6. **Risk Center**: review limits (bounded by hard-coded safe ranges).

## 4. Tests

```bash
cd trading-platform/backend
.venv/bin/ruff check app tests
.venv/bin/pytest -q
TEST_DATABASE_URL=postgresql+psycopg://aegis:PASSWORD@localhost:5432/aegis_test .venv/bin/pytest -q
cd ../frontend && npm run typecheck && npm run build
```
