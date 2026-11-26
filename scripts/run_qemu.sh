#!/bin/bash
# Boot the image in QEMU (1 CPU, 512 MB), serial console on this terminal and in BUILD_DIR/serial.log.
# Usage: scripts/run_qemu.sh [kvm|tcg] [BUILD_DIR]. The guest runs the demo and shuts down; QEMU then exits.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ACCEL="${1:-kvm}"; B="${2:-$ROOT/build}"
if [ "$ACCEL" = kvm ]; then A="-enable-kvm -cpu host"; else A="-accel tcg -cpu max"; fi
cd "$B/img"
rm -f "$B/serial.log"
timeout 420 qemu-system-x86_64 $A -smp 1 -m 512M -display none -monitor none -no-reboot \
  -chardev stdio,id=s0,logfile="$B/serial.log",signal=off -serial chardev:s0 \
  -drive file=output/disk-qemu.vmdk,if=ide,id=drv0 \
  -netdev user,id=net0 -device virtio-net-pci,netdev=net0 \
  -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0 </dev/null
echo "qemu exit $?  log: $B/serial.log"
