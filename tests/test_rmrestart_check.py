#!/usr/bin/env python3
"""Run: python3 tests/test_rmrestart_check.py  (host only, no QNX needed).
good_rmrestart_kvm.log is a real serial log from QNX 8.0 in QEMU (KVM, 2026-12-01).
bad_rmr_*.log are that log with one or two lines changed, each breaking one check.
tick_constructed.log is made up (no measured qnxtick counts are published, see README); bad_tick_ends_early_constructed.log
moves its last "QNXTICK done" line before the rmrestart run it should cover."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "rmrestart_check.py"
ARGS = ["--need", "/dev/qnxres", "--expect-fail", "/dev/rmr_never"]
CASES = {
    "good_rmrestart_kvm.log": (0, None),
    "bad_rmr_name_not_gone.log": (1, "/dev/qnxres: start=adopted rounds=2/2 round 2: gone failed"),
    "bad_rmr_same_owner.log": (1, "round 1: new owner failed"),
    "bad_rmr_no_done.log": (1, "/dev/qnxres: start=adopted rounds=2/2 no 'result=PASS' line"),
    "bad_rmr_round_missing.log": (1, "rounds missing: [3]"),
    "bad_rmr_negative_passed.log": (1, "/dev/rmr_never: start=fail rounds=0/0 passed but was expected to fail"),
}
fails = 0
for name, (want_rc, want_issue) in CASES.items():
    p = subprocess.run([sys.executable, str(TOOL), str(ROOT / "tests" / "logs" / name)] + ARGS,
                       capture_output=True, text=True)
    ok = p.returncode == want_rc and (want_issue is None or want_issue in p.stdout)
    fails += not ok
    print(("ok   " if ok else "FAIL ") + f"{name}: rc={p.returncode}")
    if not ok:
        print(p.stdout)
TICK = ["--need", "/dev/qnxres", "--tick"]
TICK_CASES = [
    ("tick_constructed.log", TICK, 0, "qnxtick run 2: period_ms=10 prio=30 beats=1000 late=2, covers 1 rmrestart run(s)"),
    ("tick_constructed.log", TICK + ["--tick-max-late", "2"], 0, None),
    ("tick_constructed.log", TICK + ["--tick-max-late", "0"], 1, "covers 1 rmrestart run(s); more than 0 late"),
    ("bad_tick_ends_early_constructed.log", TICK, 1, "is not inside a qnxtick run"),
]
for name, args, want_rc, want in TICK_CASES:
    p = subprocess.run([sys.executable, str(TOOL), str(ROOT / "tests" / "logs" / name)] + args,
                       capture_output=True, text=True)
    ok = p.returncode == want_rc and (want is None or want in p.stdout)
    fails += not ok
    print(("ok   " if ok else "FAIL ") + f"{name} {' '.join(args[2:])}: rc={p.returncode}")
    if not ok:
        print(p.stdout)
total = len(CASES) + len(TICK_CASES)
print(f"{total - fails}/{total} passed")
sys.exit(1 if fails else 0)
