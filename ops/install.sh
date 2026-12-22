#!/usr/bin/env bash
# Install one background job on macOS (launchd), with this folder's paths filled in.
#
#   ops/install.sh paperrun     daily paper-trade run and reports
#   ops/install.sh watcher      agent watcher, every 5 minutes (switched on in the app)
#   ops/install.sh reactor      live-price node for the intraday paper strategies
#   ops/install.sh screener     local model that screens news for the watcher (needs llama-server and a model file)
#
# Remove one with:  launchctl bootout gui/$(id -u)/com.tradingagent.<name> && rm ~/Library/LaunchAgents/com.tradingagent.<name>.plist
set -euo pipefail

[ "$(uname)" = Darwin ] || { echo "launchd is macOS only. On Linux, run the same commands from cron or systemd."; exit 1; }
repo="$(cd "$(dirname "$0")/.." && pwd)"
name="com.tradingagent.${1:?usage: ops/install.sh paperrun|watcher|reactor|screener}"
source="$repo/ops/$name.plist"
target="$HOME/Library/LaunchAgents/$name.plist"

[ -f "$source" ] || { echo "no such job: $1"; exit 1; }
[ ! -e "$target" ] || { echo "$target already exists. Remove it first if you want to replace it."; exit 1; }
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/.tradingagents/logs"
sed -e "s|__REPO__|$repo|g" -e "s|__HOME__|$HOME|g" "$source" > "$target"
plutil -lint "$target" >/dev/null || { rm "$target"; echo "the filled-in file is not valid, so nothing was installed"; exit 1; }
launchctl bootstrap "gui/$(id -u)" "$target"
echo "$name installed"
