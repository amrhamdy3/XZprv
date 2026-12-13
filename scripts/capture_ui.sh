#!/usr/bin/env bash
# Photograph the test console without letting it photograph itself.
#
# The app prints "[ui] ready <n>" each time a state is on screen; this script
# dumps the X root window at that moment and converts it to PNG. Set
# XZPRV_MONERO_BIN and pass --live to include the local testnet run.
set -euo pipefail

out=${1:-/tmp/xzprv-ui}
shift || true
mkdir -p "$out"
display=:99

Xvfb "$display" -screen 0 900x800x24 >/dev/null 2>&1 &
xvfb_pid=$!
trap 'kill "$xvfb_pid" 2>/dev/null || true' EXIT
sleep 1

DISPLAY="$display" python3 -m xzprv ui --auto "$@" 2>/dev/null |
  while IFS= read -r line; do
    case "$line" in
      "[ui] ready "*)
        n=${line##* }
        xwd -display "$display" -root -out "$out/state-$n.xwd"
        python3 scripts/xwd2png.py "$out/state-$n.xwd" "$out/state-$n.png"
        rm -f "$out/state-$n.xwd"
        echo "captured $out/state-$n.png"
        ;;
    esac
  done
