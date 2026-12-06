#!/usr/bin/env python3
"""Name the fault behind a failed rmrestart run, and generate faulty logs to test that.

Usage:
  python3 tools/rmrestart_triage.py SERIAL_LOG [--expect-fail PATH]... [--json] [--match-injected]
  python3 tools/rmrestart_triage.py --mutate GOOD_LOG OUT_DIR
  python3 tools/rmrestart_triage.py --selftest GOOD_LOG

triage    For every "RMR begin" run, report one fault class and the log line it comes from.
          rmrestart.c does the steps of a round in a fixed order (find owner, kill, wait for
          death, wait for the name to go, restart, wait for the name, compare owners) and stops
          at the first step that fails, so every later field of that line also reads "no".
          The class is the first failing step, not the list of all fields that read "no".
          If an "RMR fault-case NAME" line comes before the run, it is shown as "injected".
          --match-injected: exit 0 only if every run with an injected fault got that class
          and every other run passed (used by scripts/demo.sh faults).
--mutate  From a log whose runs PASS, write one log per (run, round, fault class), each the
          line that rmrestart.c would print when that step fails, with the later rounds
          removed and "result=FAIL", plus logs cut off in the middle of a run.
--selftest  --mutate in memory, then check that tools/rmrestart_check.py fails every log and
          that triage names the fault that was injected. Exit 0 only if all agree.

The rules are written by hand from the order of steps in src/rmrestart.c; no model is trained.
Exit code (triage): 0 every run passed, 1 some run failed, 2 the log could not be read.
Python 3.8+, standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rmrestart_check  # noqa: E402

ROUND = re.compile(r"RMR round=(\d+) path=(\S+) owner=(-?\d+) kill_rc=(-?\d+) dead=(\w+) gone=(\w+) "
                   r"back=(\w+) back_polls=(-?\d+) new_owner=(-?\d+) open=(\w+)")
BEGIN = re.compile(r"RMR begin path=(\S+) rounds=(\d+) start=(\w+)")
DONE = re.compile(r"RMR done path=(\S+) rounds=(\d+) result=(\w+)")
CASE = re.compile(r"RMR fault-case (\w+)")

# fault class -> what the log shows, and where to look first
FAULTS = {
    "no_owner": ("no process served PATH at the start of the round",
                 "the server exited by itself after the previous round, or open()/ConnectServerInfo failed"),
    "kill_failed": ("kill(owner, SIGKILL) returned an error",
                    "permissions: the server runs as another user than rmrestart"),
    "survived_kill": ("the owner was still in /proc after the poll limit",
                      "the process is stuck in the kernel and cannot finish dying"),
    "name_not_gone": ("PATH still resolved after its owner died",
                      "another process also registered PATH, for example a boot script that starts the driver twice"),
    "not_back": ("CMD did not register PATH again within the poll limit",
                 "a wrong restart command, a server that exits at start, or a resource the killed process left behind"),
    "same_owner": ("PATH came back, but the same pid serves it",
                   "CMD did not start a new server, or the pid was reused"),
    "start_failed": ("CMD never registered PATH before the first round",
                     "the command line, or the server's own start-up errors earlier in the log"),
    "incomplete": ("the run stopped before its 'RMR done' line",
                   "the guest log after the last RMR line: rmrestart or the guest stopped"),
    "negative_passed": ("a run that should fail (--expect-fail) passed", "the negative control itself"),
}
ROUND_FAULTS = ("no_owner", "kill_failed", "survived_kill", "name_not_gone", "not_back", "same_owner")


def round_fault(m):
    owner, kill_rc, dead, gone, back = int(m.group(3)), int(m.group(4)), m.group(5), m.group(6), m.group(7)
    new_owner, opened = int(m.group(9)), m.group(10)
    if owner <= 0:
        return "no_owner"
    if kill_rc != 0:
        return "kill_failed"
    if dead != "yes":
        return "survived_kill"
    if gone != "yes":
        return "name_not_gone"
    if back != "yes":
        return "not_back"
    if new_owner <= 0 or new_owner == owner or opened != "ok":
        return "same_owner"
    return None


def triage(text, expect_fail=()):
    runs, current, case = [], {}, None
    for no, line in enumerate(text.splitlines(), 1):
        m = CASE.search(line)
        if m:
            case = m.group(1)
            continue
        m = BEGIN.search(line)
        if m:
            current[m.group(1)] = len(runs)
            runs.append({"path": m.group(1), "rounds": int(m.group(2)), "start": m.group(3),
                         "injected": case, "fault": None, "round": None, "line": None,
                         "seen": 0, "done": None, "begin_line": no})
            case = None
            if m.group(3) == "fail":
                runs[-1].update(fault="start_failed", line=no)
            continue
        m = ROUND.search(line)
        if m and m.group(2) in current:
            run = runs[current[m.group(2)]]
            run["seen"] += 1
            f = round_fault(m)
            if f and run["fault"] is None:
                run.update(fault=f, round=int(m.group(1)), line=no)
            continue
        m = DONE.search(line)
        if m and m.group(1) in current:
            run = runs[current.pop(m.group(1))]
            run["done"] = m.group(3)
            if run["fault"] is None and (m.group(3) != "PASS" or run["seen"] < run["rounds"]):
                run.update(fault="incomplete", line=no)
    for run in runs:
        if run["done"] is None and run["fault"] is None:
            run.update(fault="incomplete", line=run["begin_line"])
        if run["path"] in expect_fail:
            run["expected_fail"] = True
            if run["fault"] is None or (run["fault"] == "start_failed" and run["done"] == "PASS"):
                run.update(fault="negative_passed", line=run["begin_line"])
            else:
                run["observed"], run["fault"] = run["fault"], None
        del run["begin_line"]
    return runs


def mutants(text):
    """(name, injected fault, log text) for every fault the generator can write into a PASS log."""
    lines = text.splitlines()
    runs, current = [], {}
    for i, line in enumerate(lines):
        m = BEGIN.search(line)
        if m:
            current[m.group(1)] = len(runs)
            runs.append({"path": m.group(1), "start": m.group(3), "begin": i, "rounds": [], "done": None})
            continue
        m = ROUND.search(line)
        if m and m.group(2) in current:
            runs[current[m.group(2)]]["rounds"].append(i)
            continue
        m = DONE.search(line)
        if m and m.group(1) in current:
            run = runs[current.pop(m.group(1))]
            run["done"] = i if m.group(3) == "PASS" else None
    out = []
    for k, run in enumerate(runs, 1):
        if run["done"] is None or not run["rounds"]:
            continue
        path, done = run["path"], run["done"]
        for r, idx in enumerate(run["rounds"], 1):
            m = ROUND.search(lines[idx])
            owner, polls = m.group(3), m.group(8)
            for f in ROUND_FAULTS:
                fields = {
                    "no_owner": ("-1", "-1", "no", "no", "no", "-1", "-1"),
                    "kill_failed": (owner, "-1", "no", "no", "no", "-1", "-1"),
                    "survived_kill": (owner, "0", "no", "no", "no", "-1", "-1"),
                    "name_not_gone": (owner, "0", "yes", "no", "no", "-1", "-1"),
                    "not_back": (owner, "0", "yes", "yes", "no", "-1", "-1"),
                    "same_owner": (owner, "0", "yes", "yes", "yes", polls, owner),
                }[f]
                bad = ("RMR round=%d path=%s owner=%s kill_rc=%s dead=%s gone=%s back=%s back_polls=%s "
                       "new_owner=%s open=%s" % ((r, path) + fields + ("fail",)))
                keep = [j for j in range(len(lines)) if j not in run["rounds"][r:]]
                new_lines = []
                for j in keep:
                    if j == idx:
                        new_lines.append(lines[j][:lines[j].index("RMR round=")] + bad)
                    elif j == done:
                        new_lines.append(lines[j].replace("result=PASS", "result=FAIL"))
                    else:
                        new_lines.append(lines[j])
                out.append((f"run{k}_round{r}_{f}", f, "\n".join(new_lines) + "\n"))
        for cut, idx in enumerate([run["begin"]] + run["rounds"]):
            out.append((f"run{k}_cut{cut}_incomplete", "incomplete", "\n".join(lines[:idx + 1]) + "\n"))
        if run["start"] == "launched":
            b = lines[run["begin"]]
            new_lines = [l for j, l in enumerate(lines) if j not in run["rounds"]]
            bi = new_lines.index(b)
            new_lines[bi] = re.sub(r"start=launched polls=\d+", "start=fail polls=-1", b)
            di = new_lines.index(lines[done])
            new_lines[di] = re.sub(r"rounds=\d+ result=PASS", "rounds=0 result=FAIL", lines[done])
            out.append((f"run{k}_start_failed", "start_failed", "\n".join(new_lines) + "\n"))
    return out


def run_index(name):
    return int(re.match(r"run(\d+)_", name).group(1)) - 1


def selftest(text, expect_fail=()):
    found, bad = mutants(text), []
    for name, fault, mtext in found:
        ok_check, _ = rmrestart_check.check(mtext, (), expect_fail)
        runs = triage(mtext, expect_fail)
        k = run_index(name)
        got = runs[k]["fault"] if k < len(runs) else None
        others = [r["fault"] for i, r in enumerate(runs) if i != k and r["fault"]]
        if ok_check or got != fault or others:
            bad.append(f"{name}: check={'PASS' if ok_check else 'FAIL'} triage={got} others={others}")
    return found, bad


def main():
    ap = argparse.ArgumentParser(description="Name the fault behind a failed rmrestart run.")
    ap.add_argument("log")
    ap.add_argument("out_dir", nargs="?")
    ap.add_argument("--expect-fail", action="append", default=[], metavar="PATH")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--mutate", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--match-injected", action="store_true")
    a = ap.parse_args()
    try:
        with open(a.log, errors="replace") as f:
            text = f.read().replace("\r", "")
    except OSError as e:
        print(f"cannot read log: {e}")
        return 2
    if a.mutate:
        if not a.out_dir:
            print("--mutate needs OUT_DIR")
            return 2
        os.makedirs(a.out_dir, exist_ok=True)
        found = mutants(text)
        for name, _, mtext in found:
            with open(os.path.join(a.out_dir, name + ".log"), "w") as f:
                f.write(mtext)
        print(f"wrote {len(found)} logs to {a.out_dir}")
        return 0
    if a.selftest:
        found, bad = selftest(text, a.expect_fail)
        counts = {}
        for _, fault, _ in found:
            counts[fault] = counts.get(fault, 0) + 1
        for fault in sorted(counts):
            print(f"{fault:16} {counts[fault]:3} logs")
        for b in bad:
            print("MISMATCH " + b)
        print(f"{len(found) - len(bad)}/{len(found)} generated logs: rmrestart_check FAIL and triage names the injected fault")
        return 0 if found and not bad else 1
    runs = triage(text, a.expect_fail)
    if a.json:
        print(json.dumps(runs, indent=1))
    else:
        for k, r in enumerate(runs, 1):
            head = f"run {k} {r['path']} start={r['start']}"
            if r.get("expected_fail") and r["fault"] is None:
                print(f"{head}: failed as expected (negative control, {r['observed']})")
            elif r["fault"] is None:
                print(f"{head}: ok")
            else:
                where = f" round {r['round']}" if r["round"] else ""
                print(f"{head}: {r['fault']}{where} (log line {r['line']})")
                print(f"    seen:  {FAULTS[r['fault']][0]}")
                print(f"    check: {FAULTS[r['fault']][1]}")
            if r["injected"]:
                print(f"    injected: {r['injected']}" + ("" if r["injected"] == (r["fault"] or "") else "  (differs)"))
    if a.match_injected:
        good = bool(runs) and all(r["fault"] == r["injected"] for r in runs)
        print("PASS: every injected fault named, every other run ok" if good
              else "FAIL: some run differs from its injected fault")
        return 0 if good else 1
    failed = any(r["fault"] for r in runs) or not runs
    print("FAIL" if failed else "PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
