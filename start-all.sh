#!/usr/bin/env bash
# Start the whole app: backend (:8000), frontend (:3000) and the Upstox intraday node.
# Safe to run twice: anything already running is left alone (a second node would take a second Upstox feed slot).
# Usage: ./start-all.sh          start what is not running
#        ./start-all.sh stop     stop all three
set -u
cd "$(dirname "$0")"
ROOT="$PWD"
LOGS="$HOME/.tradingagents/logs"; mkdir -p "$LOGS"
UIDN="$(id -u)"

up()   { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }
node_up() { pgrep -f "india_nt.run_live" >/dev/null 2>&1; }

# ./start-all.sh feed kite|upstox|groww   choose which broker feeds prices, then restart only the node.
# ./start-all.sh feed                show the current choice.
if [ "${1:-}" = "feed" ]; then
  DB="$HOME/.tradingagents/trading_agent.db"
  case "${2:-}" in
    kite|upstox|groww)
      sqlite3 "$DB" "INSERT OR REPLACE INTO settings (key, value) VALUES ('feed_provider', '$2');" || exit 1
      echo "price feed set to $2"
      if launchctl print "gui/$UIDN/com.tradingagent.reactor" >/dev/null 2>&1; then
        launchctl kickstart -k "gui/$UIDN/com.tradingagent.reactor" && echo "node restarted"
      else
        echo "node is not running; ./start-all.sh will use $2"
      fi ;;
    "") echo "price feed: $(sqlite3 "$DB" "SELECT value FROM settings WHERE key='feed_provider'" 2>/dev/null | grep . || echo upstox)" ;;
    *)  echo "usage: ./start-all.sh feed kite|upstox|groww"; exit 2 ;;
  esac
  exit 0
fi

if [ "${1:-}" = "stop" ]; then
  for s in reactor frontend backend; do
    launchctl bootout "gui/$UIDN/com.tradingagent.$s" 2>/dev/null && echo "stopped $s (launchd)"
  done
  pkill -f "india_nt.run_live" 2>/dev/null; pkill -f "uvicorn backend.app" 2>/dev/null
  pkill -f "next dev" 2>/dev/null; echo "done"; exit 0
fi

# Start one part: use its launchd job if there is one, else run it in the background.
start() {  # name, check-command, fallback-command
  local name="$1" check="$2" fallback="$3" plist="$HOME/Library/LaunchAgents/com.tradingagent.$1.plist"
  if $check; then echo "$name: already running"; return; fi
  if [ -f "$plist" ]; then
    launchctl bootstrap "gui/$UIDN" "$plist" 2>/dev/null || launchctl kickstart "gui/$UIDN/com.tradingagent.$name"
    echo "$name: started (launchd)"
  else
    nohup bash -c "$fallback" >>"$LOGS/$name.log" 2>&1 &
    echo "$name: started (pid $!, log $LOGS/$name.log)"
  fi
}

start backend  "up 8000" "cd '$ROOT' && source venv/bin/activate && exec uvicorn backend.app:app --host 127.0.0.1 --port 8000"
start frontend "up 3000" "cd '$ROOT/frontend' && exec npm run dev"
start reactor  "node_up" "cd '$ROOT/nautilus' && exec .venv-naut/bin/python -m india_nt.run_live"

echo; echo "App: http://localhost:3000   (API: http://localhost:8000)"
