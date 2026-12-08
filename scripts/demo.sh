#!/bin/bash
# One command: build, boot, check. Usage: scripts/demo.sh [kvm|tcg] [restart|timeout|rmrestart|pulse|faults|tick|client]
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEMO="${2:-restart}"
"$ROOT/scripts/build.sh" "$ROOT/build" "$DEMO" || exit $?
"$ROOT/scripts/run_qemu.sh" "${1:-kvm}" "$ROOT/build"
case "$DEMO" in
  restart)   python3 "$ROOT/tools/qnxres_check.py" "$ROOT/build/serial.log" ;;
  timeout)   python3 "$ROOT/tools/qnxres_timeout_check.py" "$ROOT/build/serial.log" ;;
  pulse)     python3 "$ROOT/tools/rmrestart_check.py" "$ROOT/build/serial.log" --need /dev/qnxres ;;
  rmrestart) python3 "$ROOT/tools/rmrestart_check.py" "$ROOT/build/serial.log" \
               --need /dev/qnxres --expect-fail /dev/rmr_never ;;
  faults)    python3 "$ROOT/tools/rmrestart_triage.py" "$ROOT/build/serial.log" --match-injected ;;
  tick)      python3 "$ROOT/tools/rmrestart_check.py" "$ROOT/build/serial.log" --need /dev/qnxres --tick ;;
  client)    python3 "$ROOT/tools/qnxres_client_check.py" "$ROOT/build/serial.log" ;;
esac
