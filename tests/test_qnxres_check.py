#!/usr/bin/env python3
"""Run: python3 tests/test_qnxres_check.py  (host only, no QNX needed).
good_*.log are real serial logs from QNX 8.0 in QEMU (KVM and TCG).
bad_*.log are the KVM log with one or two lines changed, each breaking one check."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "qnxres_check.py"
CASES = {
    "good_kvm.log": (0, None),
    "good_tcg.log": (0, None),
    "bad_not_recovered.log": (1, "round 2: back missing"),
    "bad_no_done.log": (1, "no 'QNXRES supervise done' line"),
    "bad_name_not_gone.log": (1, "round 1: gone missing"),
    "bad_kill_failed.log": (1, "round 2: kill missing"),
    "bad_state_kept.log": (1, "round 1: reset missing"),
    "bad_seek_leak.log": (1, "seektest missing or failed"),
}
fails = 0
for name, (want_rc, want_issue) in CASES.items():
    p = subprocess.run([sys.executable, str(TOOL), str(ROOT / "tests" / "logs" / name)], capture_output=True, text=True)
    ok = p.returncode == want_rc and (want_issue is None or want_issue in p.stdout)
    fails += not ok
    print(("ok   " if ok else "FAIL ") + f"{name}: rc={p.returncode}")
print(f"{len(CASES) - fails}/{len(CASES)} passed")
sys.exit(1 if fails else 0)
