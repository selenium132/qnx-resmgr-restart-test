#!/usr/bin/env python3
"""Host check for the qnxres_timeout demo (image/post_start_timeout.custom).

Usage: python3 tools/qnxres_timeout_check.py SERIAL_LOG

Expected story in the serial log: three readers block on /dev/qnxres, reader 2 is killed
while it waits, one "tick" is written. The oldest live reader (reader 1) gets seq=1, the
killed reader 2 gets nothing, reader 3 gets no reply and its read fails (non-zero exit,
without the 20 s watchdog), the server delivered at least 5 timer pulses and is still running.
Prints JSON {"issues": [...], "n_errors": N}. Exit 0 if N == 0, else 1.
"""
import json
import re
import sys

CHECKS = [
    ("begin", r"QRT_BEGIN"),
    ("blocked", r"QRT blocked"),
    ("killed", r"QRT killed reader2 rc=0"),
    ("tick1", r"QRT tick1 rc=0"),
    ("reader1 reply", r"QRT reader1 got: \[QNXRES tick seq=1\]"),
    ("reader3 timeout", r"QRT reader3 exit=[1-9][0-9]* got: \[\]"),
    ("reader2 empty", r"QRT reader2 got: \[\]"),
    ("server alive", r"qnxres_timeout"),
    ("pulses>=5", r"QRT pulse lines: ([5-9]|[1-9][0-9]+)\b"),
    ("end", r"QRT_END"),
]


def main():
    if len(sys.argv) != 2:
        print("usage: qnxres_timeout_check.py SERIAL_LOG")
        return 2
    try:
        with open(sys.argv[1], errors="replace") as f:
            text = f.read()
    except OSError as e:
        print(f"cannot read log: {e}")
        return 2
    issues = [name for name, pat in CHECKS if not re.search(pat, text, re.M)]
    if re.search(r"QRT WATCHDOG", text):
        issues.append("no watchdog")
    print(json.dumps({"issues": issues, "n_errors": len(issues)}, indent=1))
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
