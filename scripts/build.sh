#!/bin/bash
# Build qnxres with the QNX SDP 8.0 toolchain and make a QEMU x86_64 disk image that runs the demo at boot.
# Usage: scripts/build.sh [BUILD_DIR]   (default: ./build). Needs: source <SDP>/qnxsdp-env.sh first.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
B="$(mkdir -p "${1:-$ROOT/build}" && cd "${1:-$ROOT/build}" && pwd)"
command -v qcc >/dev/null || { echo "qcc not found: run 'source <SDP>/qnxsdp-env.sh' first"; exit 3; }
qcc -Vgcc_ntox86_64 -Wall -Wextra -o "$B/qnxres" "$ROOT/src/qnxres.c" 2> "$B/qcc_warnings.txt"
echo "qcc ok, warnings: $(grep -c 'warning' "$B/qcc_warnings.txt" || true)"
mkdir -p "$B/img" && cd "$B/img"
# first call creates local/ with the default snippets, then we add ours
[ -d local/snippets ] || mkqnximage --type=qemu --arch=x86_64 --hostname=qnxdemo --ssh-ident=none --noprompt >/dev/null
echo "[uid=0 gid=0 perms=755] /qnxres=$B/qnxres" > local/snippets/data_files.custom
cp "$ROOT/image/post_start.custom" local/snippets/post_start.custom
mkqnximage --type=qemu --arch=x86_64 --hostname=qnxdemo --ssh-ident=none --build
echo "image: $B/img/output/disk-qemu.vmdk"
