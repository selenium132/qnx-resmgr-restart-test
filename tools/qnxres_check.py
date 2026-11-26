#!/usr/bin/env python3
"""qnxres_check.py SERIAL_LOG [--json]

Host-side check of the serial console log of a QNX 8.0 guest that ran `qnxres --supervise`.
It reads the log only (no timings) and decides PASS or FAIL for each restart round.

PASS needs, for each of the 2 rounds:
  1. kill      `kill_rc=0 waitpid_rc=0`          the supervisor really killed and reaped the server
  2. gone      `read_after_kill_failed=yes`       /dev/qnxres stopped answering after the kill
  3. back      `recovered=yes attempts=N`         a new server answered within the poll limit
  4. fresh     `read_after_restart_2 ... ok=yes`  two reads after the restart, seq goes up by 1
  5. reset     `state_reset=yes`                  the new server started its own counter again
and one closing line `QNXRES supervise done`.
Before the supervisor runs, `qnxres --seektest` must print `QNXRES seektest done ok=yes`
(read() after lseek() far past the end, including offsets above 2^31 and 2^32, returns 0 bytes).

Exit code: 0 PASS, 1 FAIL, 2 usage or unreadable log. Python 3.8+, standard library only.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROUNDS = (1, 2)
CHECKS = (
    ("kill", r"QNXRES round={r} killed kill_rc=0 waitpid_rc=0\b"),
    ("gone", r"QNXRES round={r} read_after_kill_failed=yes\b"),
    ("back", r"QNXRES inject round={r} .*recovered=yes attempts=[1-9]\d*\b"),
    ("fresh", r"QNXRES round={r} read_after_restart_2 seq=\d+ ok=yes\b"),
    ("reset", r"QNXRES after_restart round={r} .*state_reset=yes\b"),
)


def check(text: str) -> dict:
    text = text.replace("\r", "")
    rounds = []
    issues = []
    for r in ROUNDS:
        row = {"round": r}
        for name, pat in CHECKS:
            ok = re.search(pat.format(r=r), text) is not None
            row[name] = ok
            if not ok:
                issues.append(f"round {r}: {name} missing")
        m = re.search(rf"QNXRES inject round={r} .*attempts=(\d+)", text)
        row["attempts"] = int(m.group(1)) if m else None
        rounds.append(row)
    seek_ok = re.search(r"QNXRES seektest done ok=yes\b", text) is not None
    if not seek_ok:
        issues.append("seektest missing or failed")
    done = "QNXRES supervise done" in text
    if not done:
        issues.append("no 'QNXRES supervise done' line")
    if "QNXRES supervise FAIL" in text:
        issues.append("supervisor printed FAIL")
    return {"result": "PASS" if not issues else "FAIL", "rounds": rounds, "seektest_ok": seek_ok, "supervise_done": done,
            "n_errors": len(issues), "issues": issues}


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    try:
        text = Path(args[0]).read_text(errors="replace")
    except OSError as e:
        print(f"cannot read {args[0]}: {e}", file=sys.stderr)
        return 2
    r = check(text)
    if "--json" in argv:
        print(json.dumps(r, indent=1))
    else:
        for row in r["rounds"]:
            marks = " ".join(f"{name}={'ok' if row[name] else 'MISSING'}" for name, _ in CHECKS)
            print(f"round {row['round']}: {marks} attempts={row['attempts']}")
        print(f"seektest: {'ok' if r['seektest_ok'] else 'MISSING'}")
        print(f"supervise done: {'yes' if r['supervise_done'] else 'no'}")
        print(r["result"] + ("" if not r["issues"] else ": " + "; ".join(r["issues"])))
    return 0 if r["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
