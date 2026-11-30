# Deployment

The platform runs continuously **only** while it is deployed on infrastructure you operate.
Nothing in this repository is running anywhere by default.

> **Signals-only server (no Windows / MT5, Telegram-controlled):** `deploy/vps-install.sh` installs Docker,
> asks for the Telegram bot token, chat id and a Twelve Data / OANDA key, writes `.env` and starts
> `docker-compose.vps.yml` (no public ports unless a `DOMAIN` is given). Guide: [VPS_AR.md](VPS_AR.md).

## 1. Server

A small Linux VM is enough for paper trading (2 vCPU, 2–4 GB RAM, 20 GB disk). Install
Docker Engine + Compose plugin. Point a DNS record (e.g. `trading.example.com`) at the
server and open ports 80/443.

Check that the market data provider (Binance by default) is legally available from the
server's jurisdiction and reachable from its network.

## 2. Configure

```bash
cd trading-platform
cp .env.example .env
openssl rand -base64 48                                  # -> SECRET_KEY
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # -> CREDENTIALS_ENCRYPTION_KEY
```

Required in `.env`: `SECRET_KEY`, `CREDENTIALS_ENCRYPTION_KEY`, `POSTGRES_PASSWORD`, `DOMAIN`,
`CORS_ORIGINS=https://<DOMAIN>`, `COOKIE_SECURE=true`, `ENVIRONMENT=production`,
`BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD` (remove after first login).

The backend **refuses to start** in production with a default secret key, without an
encryption key, or with insecure cookies.

Keep `.env` out of version control (`chmod 600 .env`). For stronger secret handling, inject
the same variables from your platform's secret manager instead of a file.

## 3. Start

```bash
docker compose up -d --build
docker compose logs -f backend
```

Services: `db` (PostgreSQL 16, internal only), `backend` (runs `alembic upgrade head`, then
Uvicorn), `frontend` (Next.js standalone), `proxy` (Caddy — automatic Let's Encrypt HTTPS,
single origin for UI, `/api`, `/ws`, `/docs`), `backup` (daily `pg_dump`, 14-day retention in
`./backups`).

Only the proxy exposes ports. Run exactly **one** backend replica (the scheduler and event
bus are in-process).

## 4. Verify

- `https://<DOMAIN>/api/health` → `{"status":"ok"}`
- Sign in, then check the dashboard header: `PAPER`, data-mode badge (`LIVE DATA` when Binance
  is reachable), `WS` connected.
- Dashboard → System health: integrations show `ok`, `off` (not configured) or `down`.

## 5. Operations

| Task | Command / place |
|---|---|
| Logs | `docker compose logs -f backend` · Settings/System logs (`/api/system/logs`) |
| Audit trail | `/api/system/audit` (admin) |
| Emergency stop | Red **Emergency Stop** button (any role) · resume requires admin + `RESUME TRADING` (+ MFA) |
| Backup now | `docker compose exec backup sh -c 'pg_dump -h db -U aegis -Fc aegis > /backups/manual.dump'` |
| Restore | `docker compose exec -T db pg_restore -U aegis -d aegis --clean < backups/<file>.dump` |
| Upgrade | `git pull && docker compose up -d --build` (migrations run automatically) |
| Rotate `SECRET_KEY` | change it and restart → all sessions are invalidated |
| Rotate encryption key | re-enter broker credentials after changing `CREDENTIALS_ENCRYPTION_KEY` |

Copy `./backups` off the host regularly (object storage, another region).

## 6. Monitoring

- Container health checks (`/api/health`) and `restart: unless-stopped`.
- The in-app monitor activates the kill switch automatically on daily-loss or drawdown
  breach, ledger reconciliation failure, unexpected orders, stale data while positions are
  open, or repeatedly failing veto agents — and notifies configured channels.
- Point an external uptime monitor at `/api/health` and alert on failures.

## 7. Live trading

Not available in this build: there is no live order-routing adapter, so live trading
cannot be enabled. `/api/live/preflight` lists the checks a future live adapter must
satisfy: environment flag, verified broker permissions (trade-only, no withdrawal/transfer/
margin), healthy system, fresh data, a strategy validated on real data, ≥30 evaluated paper
trades, and a tested kill switch.
