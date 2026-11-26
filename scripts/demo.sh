#!/bin/bash
# One command: build, boot, check. Usage: scripts/demo.sh [kvm|tcg]
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
"$ROOT/scripts/build.sh" "$ROOT/build" || exit $?
"$ROOT/scripts/run_qemu.sh" "${1:-kvm}" "$ROOT/build"
python3 "$ROOT/tools/qnxres_check.py" "$ROOT/build/serial.log"
