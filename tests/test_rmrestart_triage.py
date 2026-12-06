#!/usr/bin/env python3
"""Run: python3 tests/test_rmrestart_triage.py  (host only, no QNX needed).
1. --selftest on the real KVM log: every generated faulty log fails rmrestart_check and
   triage names the fault that was written into it.
2. The hand-edited logs in tests/logs get the class of the field that was changed.
3. evidence/serial_faults_kvm.log (QNX 8.0 in QEMU, three broken set-ups) matches its injected faults."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = [sys.executable, str(ROOT / "tools" / "rmrestart_triage.py")]
NEG = ["--expect-fail", "/dev/rmr_never"]
CASES = [
    (["--selftest", "evidence/serial_rmrestart_kvm.log"] + NEG, 0, "54/54 generated logs"),
    (["evidence/serial_rmrestart_kvm.log"] + NEG, 0, "failed as expected (negative control, start_failed)"),
    (["tests/logs/bad_rmr_name_not_gone.log"] + NEG, 1, "name_not_gone round 2"),
    (["tests/logs/bad_rmr_same_owner.log"] + NEG, 1, "same_owner round 1"),
    (["tests/logs/bad_rmr_no_done.log"] + NEG, 1, "start=adopted: incomplete"),
    (["tests/logs/bad_rmr_round_missing.log"] + NEG, 1, "run 1 /dev/qnxres start=launched: incomplete"),
    (["tests/logs/bad_rmr_negative_passed.log"] + NEG, 1, "negative_passed"),
]
if (ROOT / "evidence" / "serial_faults_kvm.log").exists():
    CASES.append((["evidence/serial_faults_kvm.log", "--match-injected"], 0, "every injected fault named"))
fails = 0
for args, want_rc, want in CASES:
    p = subprocess.run(TOOL + args, capture_output=True, text=True, cwd=ROOT)
    ok = p.returncode == want_rc and want in p.stdout
    fails += not ok
    print(("ok   " if ok else "FAIL ") + " ".join(args[:2]) + f": rc={p.returncode}")
    if not ok:
        print(p.stdout)
print(f"{len(CASES) - fails}/{len(CASES)} passed")
sys.exit(1 if fails else 0)
