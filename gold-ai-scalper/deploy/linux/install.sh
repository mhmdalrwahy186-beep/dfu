#!/usr/bin/env bash
# GOLD AI SCALPER — one-shot installer for a Linux server (Ubuntu 22.04/24.04, Debian 12).
#
# What it sets up:
#   1. Docker + the app (backend engine/API + dashboard), listening on 127.0.0.1 only
#   2. MetaTrader 5 under Wine on a virtual display (Xvfb), headless, as user "gold-mt5"
#   3. The read-only MT5 bridge (Windows Python under Wine) as a systemd service on 127.0.0.1:8787
#   4. Optional: Tailscale, so the dashboard is reachable privately from your phone over HTTPS
#
# Usage (as root, from the cloned repository):
#   sudo bash gold-ai-scalper/deploy/linux/install.sh
# Options:
#   --skip-mt5         do not install Wine/MT5/bridge (e.g. you use OANDA)
#   --skip-tailscale   do not install Tailscale
# Non-interactive: pre-set MT5_LOGIN, MT5_PASSWORD, MT5_SERVER, FRED_API_KEY,
#   TELEGRAM_BOT_TOKEN, TELEGRAM_ADMIN_IDS, MT5_INSTALLER_URL (broker's own MT5 installer).
#
# Re-running is safe: existing .env / bridge.env / tokens are kept.
# This system never places trades. The bridge exposes read-only market data.
set -euo pipefail

SKIP_MT5=0
SKIP_TS=0
for a in "$@"; do
  case "$a" in
    --skip-mt5) SKIP_MT5=1 ;;
    --skip-tailscale) SKIP_TS=1 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown option: $a"; exit 1 ;;
  esac
done

say()  { printf '\n\033[1;33m==> %s\033[0m\n' "$*"; }
ok()   { printf '\033[1;32m    ✓ %s\033[0m\n' "$*"; }
warn() { printf '\033[1;31m    ! %s\033[0m\n' "$*"; }

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo bash $0"; exit 1; }
REPO="$(cd "$(dirname "$0")/../.." && pwd)"          # .../gold-ai-scalper
[ -f "$REPO/backend/app/main.py" ] || { echo "Cannot find the project next to this script ($REPO)"; exit 1; }
# shellcheck disable=SC1091
. /etc/os-release
case "${ID:-}" in ubuntu|debian) ;; *) warn "Tested on Ubuntu/Debian only (found ${ID:-unknown}). Continuing." ;; esac
CODENAME="${VERSION_CODENAME:-}"

MEM_MB=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
if [ "$MEM_MB" -lt 1800 ]; then
  warn "Only ${MEM_MB} MB RAM. MT5 + Wine + the engine need about 2 GB; consider adding swap:"
  warn "  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile"
fi

MT5_USER=gold-mt5
MT5_HOME=/home/$MT5_USER
WINEPREFIX_DIR=$MT5_HOME/.wine-mt5
BRIDGE_DIR=/opt/gold-mt5-bridge
CONF_DIR=/etc/gold-ai-scalper
BRIDGE_ENV=$CONF_DIR/bridge.env
APP_ENV=$REPO/.env
LOGIN_FILE=/root/gold-ai-scalper-login.txt

touch "$LOGIN_FILE" && chmod 600 "$LOGIN_FILE"

rand() { python3 -c "import secrets; print(secrets.token_urlsafe($1))"; }
sha()  { python3 -c "import hashlib,sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest())" "$1"; }

ask() {  # ask VAR "question" [secret]
  local var=$1 q=$2 secret=${3:-}
  if [ -n "${!var:-}" ]; then return; fi
  if [ -n "$secret" ]; then read -rsp "$q: " "${var?}"; echo; else read -rp "$q: " "${var?}"; fi
}

# ------------------------------------------------------------------ packages
say "Installing base packages"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl ca-certificates python3 gnupg >/dev/null
ok "base packages"

if ! command -v docker >/dev/null 2>&1; then
  say "Installing Docker (official script from get.docker.com)"
  curl -fsSL https://get.docker.com | sh
fi
docker compose version >/dev/null 2>&1 || { warn "docker compose plugin missing"; apt-get install -y docker-compose-plugin; }
systemctl enable --now docker >/dev/null 2>&1 || true
ok "Docker $(docker --version | awk '{print $3}' | tr -d ,)"

# ------------------------------------------------------------------ MT5 under Wine
if [ "$SKIP_MT5" -eq 0 ]; then
  say "Installing Wine (WineHQ stable), Xvfb and x11vnc"
  if ! command -v wine >/dev/null 2>&1; then
    [ -n "$CODENAME" ] || { echo "Unknown distribution codename"; exit 1; }
    dpkg --add-architecture i386
    install -d -m 755 /etc/apt/keyrings
    curl -fsSL https://dl.winehq.org/wine-builds/winehq.key -o /etc/apt/keyrings/winehq-archive.key
    curl -fsSL "https://dl.winehq.org/wine-builds/${ID}/dists/${CODENAME}/winehq-${CODENAME}.sources" \
      -o "/etc/apt/sources.list.d/winehq-${CODENAME}.sources"
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --install-recommends winehq-stable >/dev/null
  fi
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq xvfb x11vnc >/dev/null
  WINE_BIN=$(command -v wine)
  WINESERVER_BIN=$(command -v wineserver || echo /opt/wine-stable/bin/wineserver)
  ok "$($WINE_BIN --version)"

  id "$MT5_USER" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "$MT5_USER"

  say "Creating the virtual display service (Xvfb :99)"
  cat > /etc/systemd/system/gold-xvfb.service <<EOF
[Unit]
Description=GOLD AI SCALPER virtual display for MetaTrader 5
After=network.target

[Service]
User=$MT5_USER
ExecStart=/usr/bin/Xvfb :99 -screen 0 1280x800x24 -nolisten tcp
Restart=always

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now gold-xvfb.service
  sleep 2
  ok "Xvfb running"

  as_mt5() { sudo -u "$MT5_USER" -H env WINEPREFIX="$WINEPREFIX_DIR" DISPLAY=:99 WINEDEBUG=-all "$@"; }

  if [ ! -d "$WINEPREFIX_DIR/drive_c" ]; then
    say "Initialising the Wine prefix (takes a minute)"
    as_mt5 "$WINE_BIN" wineboot --init >/dev/null 2>&1 || true
    as_mt5 "$WINESERVER_BIN" -w || true
    as_mt5 "$WINE_BIN" winecfg -v win10 >/dev/null 2>&1 || true
  fi
  ok "Wine prefix $WINEPREFIX_DIR"

  TERMINAL_UNIX=$(find "$WINEPREFIX_DIR/drive_c" -iname terminal64.exe 2>/dev/null | head -n1 || true)
  if [ -z "$TERMINAL_UNIX" ]; then
    say "Installing MetaTrader 5"
    MT5_INSTALLER_URL=${MT5_INSTALLER_URL:-https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe}
    echo "    installer: $MT5_INSTALLER_URL"
    curl -fsSL "$MT5_INSTALLER_URL" -o "$MT5_HOME/mt5setup.exe"
    chown "$MT5_USER": "$MT5_HOME/mt5setup.exe"
    as_mt5 "$WINE_BIN" "$MT5_HOME/mt5setup.exe" /auto >/dev/null 2>&1 &
    for _ in $(seq 1 120); do
      TERMINAL_UNIX=$(find "$WINEPREFIX_DIR/drive_c" -iname terminal64.exe 2>/dev/null | head -n1 || true)
      [ -n "$TERMINAL_UNIX" ] && break
      sleep 5
    done
    [ -n "$TERMINAL_UNIX" ] || { warn "MT5 did not install within 10 minutes. Re-run the script, or install it via VNC (see README_AR.md)."; exit 1; }
    sleep 20
    as_mt5 "$WINESERVER_BIN" -k || true   # stop the terminal the installer started; the bridge starts it again
  fi
  TERMINAL_WIN=$(as_mt5 "$WINE_BIN" winepath -w "$TERMINAL_UNIX" 2>/dev/null | tr -d '\r' | sed 's#\\#/#g')
  ok "MT5 terminal: $TERMINAL_WIN"

  PY_UNIX=$(find "$WINEPREFIX_DIR/drive_c" -ipath '*Python311/python.exe' 2>/dev/null | head -n1 || true)
  if [ -z "$PY_UNIX" ]; then
    say "Installing Windows Python 3.11 inside Wine (for the MetaTrader5 package)"
    curl -fsSL https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe -o "$MT5_HOME/python-installer.exe"
    chown "$MT5_USER": "$MT5_HOME/python-installer.exe"
    as_mt5 "$WINE_BIN" "$MT5_HOME/python-installer.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0 Include_launcher=0 >/dev/null 2>&1 || true
    as_mt5 "$WINESERVER_BIN" -w || true
    PY_UNIX=$(find "$WINEPREFIX_DIR/drive_c" -ipath '*Python311/python.exe' 2>/dev/null | head -n1 || true)
    [ -n "$PY_UNIX" ] || { warn "Windows Python did not install under Wine."; exit 1; }
  fi
  ok "Windows Python: $PY_UNIX"

  say "Copying the bridge and installing its Python packages"
  rm -rf "$BRIDGE_DIR"
  mkdir -p "$BRIDGE_DIR/backend"
  cp -r "$REPO/mt5_bridge" "$BRIDGE_DIR/"
  cp -r "$REPO/backend/app" "$BRIDGE_DIR/backend/"
  find "$BRIDGE_DIR" -name __pycache__ -prune -exec rm -rf {} +
  chown -R "$MT5_USER": "$BRIDGE_DIR"
  REQ_WIN=$(as_mt5 "$WINE_BIN" winepath -w "$BRIDGE_DIR/mt5_bridge/requirements.txt" 2>/dev/null | tr -d '\r')
  as_mt5 "$WINE_BIN" "$PY_UNIX" -m pip install -q --disable-pip-version-check -r "$REQ_WIN"
  ok "bridge packages installed"

  mkdir -p "$CONF_DIR"
  if [ ! -f "$BRIDGE_ENV" ]; then
    say "MetaTrader 5 account (read-only use — a demo account is fine)"
    ask MT5_LOGIN "MT5 login (account number)"
    ask MT5_PASSWORD "MT5 password (input hidden)" secret
    ask MT5_SERVER "MT5 server name exactly as in MT5 (e.g. Broker-Demo)"
    case "$MT5_PASSWORD" in *"'"*|*$'\n'*) warn "Password contains a single quote/newline; edit $BRIDGE_ENV by hand afterwards." ;; esac
    BRIDGE_TOKEN=$(rand 36)
    umask 077
    cat > "$BRIDGE_ENV" <<EOF
BRIDGE_TOKEN='$BRIDGE_TOKEN'
BRIDGE_HOST='127.0.0.1'
BRIDGE_PORT='8787'
MT5_LOGIN='$MT5_LOGIN'
MT5_PASSWORD='$MT5_PASSWORD'
MT5_SERVER='$MT5_SERVER'
MT5_TERMINAL_PATH='$TERMINAL_WIN'
EOF
    umask 022
    chown root:"$MT5_USER" "$BRIDGE_ENV"
    chmod 640 "$BRIDGE_ENV"
    ok "saved $BRIDGE_ENV (readable only by root and $MT5_USER)"
  else
    ok "keeping existing $BRIDGE_ENV"
  fi
  BRIDGE_TOKEN=$(sed -n "s/^BRIDGE_TOKEN='\(.*\)'$/\1/p" "$BRIDGE_ENV")

  cat > /etc/systemd/system/gold-mt5-bridge.service <<EOF
[Unit]
Description=GOLD AI SCALPER read-only MetaTrader 5 bridge (Wine)
After=gold-xvfb.service network-online.target
Requires=gold-xvfb.service

[Service]
User=$MT5_USER
Environment=DISPLAY=:99
Environment=WINEPREFIX=$WINEPREFIX_DIR
Environment=WINEDEBUG=-all
EnvironmentFile=$BRIDGE_ENV
WorkingDirectory=$BRIDGE_DIR
ExecStart=$WINE_BIN $PY_UNIX Z:$BRIDGE_DIR/mt5_bridge/server.py
ExecStopPost=$WINESERVER_BIN -k
Restart=always
RestartSec=20

[Install]
WantedBy=multi-user.target
EOF
  # optional remote view of the MT5 window (first login / troubleshooting); localhost only
  VNC_PASS_FILE=$MT5_HOME/.vnc/passwd
  if [ ! -f "$VNC_PASS_FILE" ]; then
    VNC_PASSWORD=$(rand 6 | cut -c1-8)
    sudo -u "$MT5_USER" mkdir -p "$MT5_HOME/.vnc"
    sudo -u "$MT5_USER" x11vnc -storepasswd "$VNC_PASSWORD" "$VNC_PASS_FILE" >/dev/null 2>&1
    echo "VNC password (only when gold-vnc is started): $VNC_PASSWORD" >> "$LOGIN_FILE"
  fi
  cat > /etc/systemd/system/gold-vnc.service <<EOF
[Unit]
Description=GOLD AI SCALPER VNC view of the MT5 window (localhost only, start on demand)
After=gold-xvfb.service
Requires=gold-xvfb.service

[Service]
User=$MT5_USER
ExecStart=/usr/bin/x11vnc -display :99 -localhost -rfbport 5900 -forever -shared -rfbauth $VNC_PASS_FILE
Restart=on-failure
EOF
  systemctl daemon-reload
  systemctl enable gold-mt5-bridge.service >/dev/null
  systemctl restart gold-mt5-bridge.service
  say "Waiting for MetaTrader 5 to log in through the bridge (up to 3 minutes)"
  BRIDGE_OK=0
  for _ in $(seq 1 36); do
    if curl -fsS -H "Authorization: Bearer $BRIDGE_TOKEN" http://127.0.0.1:8787/health 2>/dev/null | grep -q '"connected":true'; then
      BRIDGE_OK=1; break
    fi
    sleep 5
  done
  if [ "$BRIDGE_OK" -eq 1 ]; then
    ok "bridge connected: $(curl -fsS -H "Authorization: Bearer $BRIDGE_TOKEN" http://127.0.0.1:8787/health)"
  else
    warn "Bridge not connected yet. Check: journalctl -u gold-mt5-bridge -n 50"
    warn "Common causes: wrong login/server, or the broker server is not known to the generic MT5 installer."
    warn "Fix: re-run with MT5_INSTALLER_URL=<your broker's MT5 installer URL>, or log in once via VNC (README_AR.md)."
  fi
fi

# ------------------------------------------------------------------ app config
if [ ! -f "$APP_ENV" ]; then
  say "Application settings"
  ask FRED_API_KEY "FRED API key (free at fred.stlouisfed.org; Enter to skip)"
  FF=false
  if [ -z "${FRED_API_KEY:-}" ]; then
    read -rp "No FRED key: enable the unofficial Forex Factory calendar instead? [y/N]: " yn
    case "$yn" in [yY]*) FF=true ;; *) warn "Without an economic calendar the engine blocks all signals (by design)." ;; esac
  fi
  ask TELEGRAM_BOT_TOKEN "Telegram bot token from @BotFather (Enter to skip)"
  TG_ENABLED=false
  if [ -n "${TELEGRAM_BOT_TOKEN:-}" ]; then
    TG_ENABLED=true
    ask TELEGRAM_ADMIN_IDS "Your numeric Telegram user id (from @userinfobot)"
  fi
  ADMIN_TOKEN=$(rand 40)
  umask 077
  cat > "$APP_ENV" <<EOF
# Generated by deploy/linux/install.sh on $(date -u +%Y-%m-%dT%H:%MZ). Never commit this file.
ENVIRONMENT=production
APP_MODE=paper
FREE_MODE=true
RUN_ENGINE=true
LOG_LEVEL=INFO
PUBLIC_BASE_URL=http://127.0.0.1:8080
CORS_ORIGINS=http://127.0.0.1:8080
AUTH_MODE=local
LOCAL_ADMIN_TOKEN_SHA256=$(sha "$ADMIN_TOKEN")
PROVIDER_ORDER=$( [ "$SKIP_MT5" -eq 0 ] && echo mt5_bridge || echo oanda )
MT5_BRIDGE_URL=http://127.0.0.1:8787
MT5_BRIDGE_TOKEN=${BRIDGE_TOKEN:-}
FRED_API_KEY=${FRED_API_KEY:-}
ENABLE_FOREXFACTORY_CALENDAR=$FF
ENABLE_GDELT=true
TELEGRAM_ENABLED=$TG_ENABLED
TELEGRAM_BOT_TOKEN=${TELEGRAM_BOT_TOKEN:-}
TELEGRAM_ADMIN_IDS=${TELEGRAM_ADMIN_IDS:-}
EOF
  umask 022
  {
    echo "GOLD AI SCALPER dashboard login token (keep it secret):"
    echo "$ADMIN_TOKEN"
  } >> "$LOGIN_FILE"
  chmod 600 "$LOGIN_FILE"
  ok "saved $APP_ENV (mode 600); login token saved to $LOGIN_FILE"
  [ "$SKIP_MT5" -eq 1 ] && warn "Set OANDA_API_TOKEN and OANDA_ACCOUNT_ID in $APP_ENV for prices."
else
  ok "keeping existing $APP_ENV"
fi

# ------------------------------------------------------------------ start app
say "Building and starting the app (first build takes several minutes)"
cd "$REPO"
docker compose -f deploy/linux/docker-compose.yml up -d --build
for _ in $(seq 1 40); do
  curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1 && break
  sleep 3
done
curl -fsS http://127.0.0.1:8000/api/health >/dev/null 2>&1 && ok "API healthy" || warn "API not answering yet: docker compose -f deploy/linux/docker-compose.yml logs backend"
curl -fsS http://127.0.0.1:8080/ >/dev/null 2>&1 && ok "dashboard served on 127.0.0.1:8080" || warn "dashboard not answering yet"

# ------------------------------------------------------------------ tailscale
DASH_URL="http://127.0.0.1:8080 (server only)"
if [ "$SKIP_TS" -eq 0 ]; then
  say "Tailscale: private HTTPS access from your phone"
  command -v tailscale >/dev/null 2>&1 || curl -fsSL https://tailscale.com/install.sh | sh
  if ! tailscale status >/dev/null 2>&1; then
    echo "    Open the login link below on your phone, sign in, then come back here."
    tailscale up
  fi
  tailscale serve --bg 8080 || warn "tailscale serve failed: enable MagicDNS + HTTPS certificates in the Tailscale admin console, then: tailscale serve --bg 8080"
  TS_NAME=$(tailscale status --json 2>/dev/null | python3 -c "import json,sys; print(json.load(sys.stdin)['Self']['DNSName'].rstrip('.'))" 2>/dev/null || true)
  if [ -n "$TS_NAME" ]; then
    DASH_URL="https://$TS_NAME"
    sed -i "s#^PUBLIC_BASE_URL=.*#PUBLIC_BASE_URL=$DASH_URL#; s#^CORS_ORIGINS=.*#CORS_ORIGINS=$DASH_URL#" "$APP_ENV"
    docker compose -f deploy/linux/docker-compose.yml up -d >/dev/null
  fi
fi

say "Done"
cat <<EOF
    Dashboard:      $DASH_URL
    Login token:    sudo cat $LOGIN_FILE
    Phone:          install Tailscale on the phone (same account), open the dashboard link,
                    then "Add to Home Screen". Telegram alerts arrive in your bot chat.
    Mode:           PAPER (signals go only to you, tagged PAPER)
    Logs:           journalctl -u gold-mt5-bridge -f
                    docker compose -f $REPO/deploy/linux/docker-compose.yml logs -f backend
    Update:         cd $(dirname "$REPO") && git pull && sudo bash $REPO/deploy/linux/install.sh
EOF
