#!/bin/bash
# Build the five QNX programs with the QNX SDP 8.0 toolchain and make a QEMU x86_64 disk image
# that runs one demo at boot.
# Usage: scripts/build.sh [BUILD_DIR] [restart|timeout|rmrestart|pulse|faults|tick]   (defaults: ./build, restart)
#   restart    image/post_start.custom            qnxres --supervise (2 rounds) + seek test
#   timeout    image/post_start_timeout.custom    qnxres_timeout: 3 blocked readers, one killed
#   rmrestart  image/post_start_rmrestart.custom  rmrestart on qnxres, qnxres_timeout, devc-pty
#   pulse      image/post_start_pulse.custom      rmrestart on qnxres while qnxmon_pulse prints timer-pulse heartbeats
#   faults     image/post_start_faults.custom     rmrestart on three broken set-ups (driver started twice, restart command that starts nothing, no permission to kill)
#   tick       image/post_start_tick.custom       rmrestart on qnxres under a busy loop while qnxtick runs a 10 ms task at priority 30
# Needs: source <SDP>/qnxsdp-env.sh first.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
B="$(mkdir -p "${1:-$ROOT/build}" && cd "${1:-$ROOT/build}" && pwd)"
DEMO="${2:-restart}"
case "$DEMO" in
  restart)   SNIPPET="$ROOT/image/post_start.custom" ;;
  timeout)   SNIPPET="$ROOT/image/post_start_timeout.custom" ;;
  rmrestart) SNIPPET="$ROOT/image/post_start_rmrestart.custom" ;;
  pulse)     SNIPPET="$ROOT/image/post_start_pulse.custom" ;;
  faults)    SNIPPET="$ROOT/image/post_start_faults.custom" ;;
  tick)      SNIPPET="$ROOT/image/post_start_tick.custom" ;;
  client)    SNIPPET="$ROOT/image/post_start_client.custom" ;;
  *) echo "unknown demo: $DEMO (restart|timeout|rmrestart|pulse|faults|tick|client)"; exit 2 ;;
esac
command -v qcc >/dev/null || { echo "qcc not found: run 'source <SDP>/qnxsdp-env.sh' first"; exit 3; }
: > "$B/qcc_warnings.txt"
for p in qnxres qnxres_timeout rmrestart qnxmon_pulse qnxtick; do
  qcc -Vgcc_ntox86_64 -Wall -Wextra -o "$B/$p" "$ROOT/src/$p.c" 2>> "$B/qcc_warnings.txt"
done
echo "qcc ok, warnings: $(grep -c 'warning' "$B/qcc_warnings.txt" || true)"
mkdir -p "$B/img" && cd "$B/img"
# first call creates local/ with the default snippets, then we add ours
[ -d local/snippets ] || mkqnximage --type=qemu --arch=x86_64 --hostname=qnxdemo --ssh-ident=none --noprompt >/dev/null
{
  for p in qnxres qnxres_timeout rmrestart qnxmon_pulse qnxtick; do echo "[uid=0 gid=0 perms=755] /$p=$B/$p"; done
} > local/snippets/data_files.custom
cp "$SNIPPET" local/snippets/post_start.custom
mkqnximage --type=qemu --arch=x86_64 --hostname=qnxdemo --ssh-ident=none --build
echo "image: $B/img/output/disk-qemu.vmdk (demo: $DEMO)"
