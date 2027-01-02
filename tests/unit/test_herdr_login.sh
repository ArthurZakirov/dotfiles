#!/bin/bash
set -eu
cd "$(dirname "$0")/../.."
pgrep() { echo 123; }
ps() { echo "$HOME/Applications/Herdr.app/Contents/MacOS/$binary"; }
launchctl() {
    if [[ "$2" == gui/* ]]; then echo "asid = 42"; else echo "asid = $session"; fi
}
lsof() { echo "n$HOME/.config/herdr-app/$file"; }
kill() { echo "$*"; }

check() {
    session=$1 binary=$2 file=$3
    [[ "$(source home/dot_local/bin/executable_herdr-login.sh)" == "$4" ]]
}
check 42 Herdr herdr-app.sock ''
check unknown Herdr herdr-app.sock ''
check 41 Herdr other.sock ''
check 41 herdr-core herdr-app.sock ''
check 41 Herdr herdr-app.sock '-TERM 123'
