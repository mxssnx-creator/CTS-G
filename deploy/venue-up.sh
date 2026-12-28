#!/usr/bin/env bash
# Prepare (and, only with START=1, start) a connection besides BingX on this machine.
#   bybit-x01    https://api.bybit.com        real money
#   bybit-x02    https://api-demo.bybit.com   virtual funds (key made in Bybit "Demo Trading")
#   pionex-x01   https://api.pionex.com       real money (Pionex has no demo)
#   orangex-x01  https://api.orangex.com      real money (OrangeX has no demo)
# Usage: BYBIT_API_KEY=... BYBIT_API_SECRET=... deploy/venue-up.sh bybit-x02          (writes the private credential file only)
#        START=1 PIONEX_API_KEY=... PIONEX_API_SECRET=... deploy/venue-up.sh pionex-x01   (also starts the engine)
# The account must be in hedge mode; the engine reads the mode and never switches it. OrangeX does not say which mode an account is in before its first position: check it on the
# website and add HEDGE_CONFIRMED=1. The host is pinned by server/pulse/conn_guard.py. Key permissions: futures orders and positions (read + trade), wallet (read); no withdrawal. Bind the
# key to this machine's IP. The credentials are read from the environment and never printed.
set -euo pipefail

CONN="${1:-}"
case "$CONN" in bybit-x01|bybit-x02|pionex-x01|orangex-x01) ;; *) echo "usage: $0 bybit-x01|bybit-x02|pionex-x01|orangex-x01" >&2; exit 2 ;; esac
VENUE="${CONN%-*}"; VENUE="${VENUE^^}"
REPO="${REPO:-/home/user/CTS-G}"
PULSE_DIR="${PULSE_DIR:-/opt/grok-x01-pulse}"
LOG_DIR="${LOG_DIR:-/var/log/cts-g}"
KEY_VAR="${VENUE}_API_KEY"; SECRET_VAR="${VENUE}_API_SECRET"
[ -n "${!KEY_VAR:-}" ] || { echo "$KEY_VAR is not set in this environment" >&2; exit 1; }
[ -n "${!SECRET_VAR:-}" ] || { echo "$SECRET_VAR is not set in this environment" >&2; exit 1; }

mkdir -p "$PULSE_DIR" "$LOG_DIR"
# 1. Runtime tree from the repo. The overlays of running engines stay as they are: only this connection's is added, if it has none yet
tar -C "$REPO/server/pulse" --exclude='overlay-*.json' --exclude=__pycache__ -cf - . | tar -C "$PULSE_DIR" -xf -
[ -f "$PULSE_DIR/overlay-$CONN.json" ] || cp "$REPO/server/pulse/overlay-$CONN.json" "$PULSE_DIR/overlay-$CONN.json"

# 2. Private credential file (mode 600; the engine ignores a file others can read)
CRED="$PULSE_DIR/cred-$CONN.json"
( umask 077
  python3 - "$CRED" "$CONN" "$KEY_VAR" "$SECRET_VAR" <<'PY'
import json, os, sys
path, conn, key, secret = sys.argv[1:]
data = {"api_key": os.environ[key], "api_secret": os.environ[secret], "is_testnet": "1" if conn == "bybit-x02" else "0"}
if os.environ.get("HEDGE_CONFIRMED") == "1":
    data["hedge_confirmed"] = "1"
json.dump(data, open(path, "w"))
PY
)
chmod 600 "$CRED"
echo "wrote $CRED (mode $(stat -c %a "$CRED"))"
if [ "$CONN" = orangex-x01 ] && [ "${HEDGE_CONFIRMED:-}" != 1 ]; then
  echo "no entries until the account's hedge mode is confirmed: run again with HEDGE_CONFIRMED=1 once you have checked it on the website"
fi

# 3. Engine dependency: the price stream needs websocket-client
python3 -c "import websocket" 2>/dev/null || python3 -m pip install --quiet --break-system-packages websocket-client

if [ "${START:-0}" != "1" ]; then
  echo "prepared $CONN. Start it with:  START=1 $0 $CONN"
  echo "restart pulse_http.py afterwards so the desk lists the connection"
  exit 0
fi

cd "$PULSE_DIR"
for p in $(pgrep -f "pulse_trader.py" || true); do
  if tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep -qx "PULSE_CONN=$CONN"; then echo "$CONN already runs, pid $p"; exit 0; fi
done
PULSE_CONN="$CONN" PYTHONUNBUFFERED=1 nohup python3 -O pulse_trader.py >>"$LOG_DIR/$CONN.log" 2>&1 &
echo "started pulse_trader $CONN pid $!; log: $LOG_DIR/$CONN.log"
