#!/bin/bash
# A previous Aqua login can leave a responsive IPC server without a WindowServer.
set -eu
app="$HOME/Applications/Herdr.app/Contents/MacOS/Herdr"
socket="$HOME/.config/herdr-app/herdr-app.sock"

session_id() {
    launchctl print "$1" | awk '/^[[:space:]]*asid = / {print $3; exit}'
}

for pid in $(pgrep -u "$UID" -x Herdr || true); do
    [[ "$(ps -p "$pid" -o comm=)" == "$app" ]] || continue
    current=$(session_id "gui/$UID")
    old=$(session_id "pid/$pid")
    [[ "$current" =~ ^[1-9][0-9]*$ && "$old" =~ ^[1-9][0-9]*$ ]] || continue
    [[ "$current" != "$old" ]] || continue
    lsof -nP -a -p "$pid" -U -Fn | grep -Fxq "n$socket" || continue
    # Recheck identity after the socket lookup. Never signal herdr-core.
    [[ "$(session_id "pid/$pid")" == "$old" && "$(ps -p "$pid" -o comm=)" == "$app" ]] || continue
    kill -TERM "$pid"
done
