#!/usr/bin/env bash
# Format check of the real serial logs kept in evidence/ (captured from QNX 8.0 in QEMU).
# The checkers exit 0 only if the log shows every expected step.
set -eu
cd "$(dirname "$0")/.."
python3 tools/rmrestart_check.py evidence/serial_rmrestart_kvm.log --need /dev/qnxres --expect-fail /dev/rmr_never
python3 tools/qnxres_check.py evidence/serial_kvm.log
python3 tools/qnxres_timeout_check.py evidence/serial_timeout_kvm.log
python3 tools/qnxres_client_check.py evidence/serial_client_kvm.log
