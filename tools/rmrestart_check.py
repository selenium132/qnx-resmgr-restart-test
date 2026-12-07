#!/usr/bin/env python3
"""Host check for rmrestart output in a QNX serial log.

Usage: python3 tools/rmrestart_check.py SERIAL_LOG [--need PATH]... [--expect-fail PATH]... [--tick]

Every "RMR begin path=P" line starts one run (the same path can be tested more than once).
A run passes when it has "RMR done path=P ... result=PASS" and every round line shows
kill_rc=0 dead=yes gone=yes back=yes open=ok with a new_owner different from owner.
--need PATH: at least one run of PATH must be in the log.
--expect-fail PATH: runs of PATH must FAIL (a negative control); they do not fail the check.
--tick: every rmrestart run must lie inside a qnxtick run (a periodic task, see src/qnxtick.c);
each qnxtick run is listed with its count of late beats.
--tick-max-late N: also FAIL when a qnxtick run that covers an rmrestart run has more than N late beats.
Exit 0 = PASS, 1 = FAIL, 2 = the log could not be read.
"""
import argparse
import re
import sys

ROUND = re.compile(r"RMR round=(\d+) path=(\S+) owner=(-?\d+) kill_rc=(-?\d+) dead=(\w+) gone=(\w+) "
                   r"back=(\w+) back_polls=(-?\d+) new_owner=(-?\d+) open=(\w+)")
BEGIN = re.compile(r"RMR begin path=(\S+) rounds=(\d+) start=(\w+)")
DONE = re.compile(r"RMR done path=(\S+) rounds=(\d+) result=(\w+)")
TICK_BEGIN = re.compile(r"QNXTICK begin period_ms=(\d+) count=(\d+) prio=(\d+)")
TICK_DONE = re.compile(r"QNXTICK done beats=(\d+) late=(\d+)")


def check_tick(text, max_late=None):
    """Each qnxtick run spans its begin and done lines. Every rmrestart run must lie inside one.
    With max_late, a qnxtick run that covers an rmrestart run may have at most that many late beats."""
    ticks, rmr, cur = [], [], None
    for i, line in enumerate(text.splitlines()):
        m = TICK_BEGIN.search(line)
        if m:
            cur = {"begin": i, "period": m.group(1), "prio": m.group(3), "done": None, "late": None, "beats": None}
            ticks.append(cur)
        m = TICK_DONE.search(line)
        if m and cur is not None:
            cur.update(done=i, beats=int(m.group(1)), late=int(m.group(2)))
            cur = None
        m = BEGIN.search(line)
        if m:
            rmr.append([i, None])
        if DONE.search(line) and rmr and rmr[-1][1] is None:
            rmr[-1][1] = i
    lines, ok = [], True
    if not ticks:
        return False, ["qnxtick: no 'QNXTICK begin' line"]
    for k, t in enumerate(ticks, 1):
        if t["done"] is None:
            lines.append(f"qnxtick run {k}: no 'QNXTICK done' line")
            ok = False
            continue
        inside = [r for r in rmr if r[1] is not None and t["begin"] < r[0] and r[1] < t["done"]]
        t["covers"] = len(inside)
        note = f"covers {len(inside)} rmrestart run(s)" if inside else "no rmrestart run inside"
        bad = bool(inside) and max_late is not None and t["late"] > max_late
        ok = ok and not bad
        lines.append(f"qnxtick run {k}: period_ms={t['period']} prio={t['prio']} beats={t['beats']} late={t['late']}, {note}"
                     + (f"; more than {max_late} late" if bad else ""))
    for r in rmr:
        if not any(t["done"] is not None and t["begin"] < r[0] and r[1] is not None and r[1] < t["done"] for t in ticks):
            lines.append(f"rmrestart run at log line {r[0] + 1} is not inside a qnxtick run")
            ok = False
    return ok, lines

def check(text, need=(), expect_fail=()):
    runs, current = [], {}
    for line in text.splitlines():
        m = BEGIN.search(line)
        if m:
            current[m.group(1)] = len(runs)
            runs.append({"path": m.group(1), "rounds": int(m.group(2)), "start": m.group(3),
                         "seen": [], "issues": [], "done": None})
            continue
        m = ROUND.search(line)
        if m and m.group(2) in current:
            run = runs[current[m.group(2)]]
            r, owner, kill_rc, dead, gone, back, new_owner, opened = (
                int(m.group(1)), int(m.group(3)), int(m.group(4)), m.group(5), m.group(6), m.group(7),
                int(m.group(9)), m.group(10))
            run["seen"].append(r)
            for name, good in [("owner", owner > 0), ("kill", kill_rc == 0), ("dead", dead == "yes"),
                               ("gone", gone == "yes"), ("back", back == "yes"),
                               ("new owner", new_owner > 0 and new_owner != owner), ("open", opened == "ok")]:
                if not good:
                    run["issues"].append(f"round {r}: {name} failed")
            continue
        m = DONE.search(line)
        if m and m.group(1) in current:
            runs[current.pop(m.group(1))]["done"] = m.group(3)

    lines, ok = [], any(r["path"] not in expect_fail for r in runs)
    seen_paths = {r["path"] for r in runs}
    for path in list(need) + list(expect_fail):
        if path not in seen_paths:
            lines.append(f"{path}: no run in the log")
            ok = False
    for run in runs:
        issues = list(run["issues"])
        if run["done"] != "PASS":
            issues.append("no 'result=PASS' line")
        missing = [r for r in range(1, run["rounds"] + 1) if r not in run["seen"]]
        if missing:
            issues.append(f"rounds missing: {missing}")
        if run["path"] in expect_fail:
            status = "failed as expected" if issues else "passed but was expected to fail"
            ok = ok and bool(issues)
        else:
            status = "ok" if not issues else "; ".join(issues)
            ok = ok and not issues
        lines.append(f"{run['path']}: start={run['start']} rounds={len(run['seen'])}/{run['rounds']} {status}")
    if not runs:
        lines.append("no 'RMR begin' line in the log")
    return ok, lines


def main():
    ap = argparse.ArgumentParser(description="Check rmrestart output in a QNX serial log.")
    ap.add_argument("log")
    ap.add_argument("--need", action="append", default=[], metavar="PATH")
    ap.add_argument("--expect-fail", action="append", default=[], metavar="PATH")
    ap.add_argument("--tick", action="store_true", help="every rmrestart run must lie inside a qnxtick run")
    ap.add_argument("--tick-max-late", type=int, default=None, metavar="N",
                    help="with --tick: at most N late beats in a qnxtick run that covers an rmrestart run")
    a = ap.parse_args()
    try:
        with open(a.log, errors="replace") as f:
            text = f.read()
    except OSError as e:
        print(f"cannot read log: {e}")
        return 2
    ok, lines = check(text, a.need, a.expect_fail)
    if a.tick or a.tick_max_late is not None:
        tick_ok, tick_lines = check_tick(text, a.tick_max_late)
        lines += tick_lines
        ok = ok and tick_ok
    print("\n".join(lines))
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
