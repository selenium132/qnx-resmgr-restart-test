#!/usr/bin/env python3
"""Measure rmrestart_explain.py: does the model point at the boot-script line that caused the fault?

Usage: python3 tests/eval_explain.py --llm-cmd "python3 tools/local_llm.py MODEL_DIR" [--out results.json]

Cases:
- real: the three broken set-ups of image/post_start_faults.custom with evidence/serial_faults_kvm.log
  (QNX 8.0 in QEMU/KVM). The "echo" lines are removed first, because they name the fault.
- synthetic: 10 boot scripts written for this test (distractor lines, a variable, nice, su). Each is
  paired with the RMR lines of a real run of the same fault class from the evidence logs.
Each case lists the lines that count as correct. Baseline: always answer the rmrestart call line.
The class itself comes from rmrestart_triage.py in both; only the line pointer is measured.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import rmrestart_explain as E  # noqa: E402

CALL = "/data/rmrestart -n 2 /dev/qnxres /data/qnxres --serve"
SYNTH = [  # (class, lines); a leading "!" marks a line that counts as correct
    ("name_not_gone", ["/data/qnxres --serve &", "!/data/qnxres --serve &", "sleep 1", CALL]),
    ("name_not_gone", ["!nice -n 5 /data/qnxres --serve &", "/data/qnxres_timeout &", "!/data/qnxres --serve &", "sleep 2", CALL]),
    ("name_not_gone", ["DRV=/data/qnxres", "!$DRV --serve &", "echo started", "!$DRV --serve &", "sleep 1",
                       "/data/rmrestart -n 3 /dev/qnxres $DRV --serve"]),
    ("name_not_gone", ["!/data/qnxres --serve &", "slay -f qnxres_timeout", "!sh -c '/data/qnxres --serve &'", "sleep 1", CALL]),
    ("not_back", ["/data/qnxres --serve &", "sleep 1", "!/data/rmrestart -n 2 /dev/qnxres true"]),
    ("not_back", ["/data/qnxres --serve &", "slay -f qnxres_timeout", "sleep 1", "!/data/rmrestart -n 2 /dev/qnxres /data/qnxres_old --serve"]),
    ("not_back", ["/data/qnxres --serve &", "sleep 1", "!/data/rmrestart -n 2 /dev/qnxres /data/qnxres --client"]),
    ("kill_failed", ["/data/qnxres --serve &", "sleep 1", "!on -u 100:100 " + CALL]),
    ("kill_failed", ["/data/qnxres --serve &", "echo waiting", "sleep 1", "!su nobody -c '" + CALL + "'"]),
    ("start_failed", ["slay -f qnxres", "!/data/rmrestart -n 2 /dev/qnxres /data/qnxres --srve"]),
]


def run_lines(log_path, want_class):
    """RMR begin/round/done lines of the first run of want_class in a real log."""
    import rmrestart_triage as T
    text = open(log_path).read()
    lines = text.splitlines()
    runs = T.triage(text, ["/dev/rmr_never"])
    begins = [i for i, l in enumerate(lines) if T.BEGIN.search(l)]
    for k, r in enumerate(runs):
        if (r["fault"] or r.get("observed")) == want_class:
            return E.run_rmr_lines(lines, r["path"], begins[k] + 1)
    raise SystemExit(f"no {want_class} run in {log_path}")


def cases():
    out = []
    faults_log = os.path.join(ROOT, "evidence", "serial_faults_kvm.log")
    # real: the faults demo, echo lines removed from the boot script
    script = [l for l in open(os.path.join(ROOT, "image", "post_start_faults.custom")).read().splitlines()
              if not l.strip().startswith("echo")]
    log = [l for l in open(faults_log).read().splitlines() if not l.startswith("RMR fault-case")]
    good = {}
    blocks = E.setup_blocks(script)
    # run 2: the two background starts; runs 3 and 4: the rmrestart call line
    good[2] = {no for no, s in blocks[1] if s == "/data/qnxres --serve &"}
    good[3] = {blocks[2][-1][0]}
    good[4] = {blocks[3][-1][0]}
    out.append({"name": "real faults demo", "script": "\n".join(script), "log": "\n".join(log), "good": good})
    src = {"name_not_gone": faults_log, "not_back": faults_log, "kill_failed": faults_log,
           "start_failed": os.path.join(ROOT, "evidence", "serial_rmrestart_kvm.log")}
    for i, (cls, lines) in enumerate(SYNTH, 1):
        script = [l.lstrip("!") for l in lines]
        rmr = run_lines(src[cls], cls)
        if cls == "start_failed":
            rmr = [l.replace("/dev/rmr_never", "/dev/qnxres") for l in rmr]
        good = {1: {n for n, l in enumerate(lines, 1) if l.startswith("!")}}
        out.append({"name": f"synthetic {i} {cls}", "script": "\n".join(script), "log": "\n".join(rmr), "good": good})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm-cmd", required=True)
    ap.add_argument("--out")
    a = ap.parse_args()
    rows, model_ok, base_ok, total, rejected = [], 0, 0, 0, 0
    for c in cases():
        res = E.explain(c["log"], c["script"], (), a.llm_cmd)
        for r in res:
            if r["run"] not in c["good"] or not r["fault"]:
                continue
            total += 1
            good = c["good"][r["run"]]
            b = r.get("call_line") in good
            m = r.get("model", {}).get("line")
            mk = m in good
            rejected += "model_error" in r
            model_ok += mk
            base_ok += b
            rows.append({"case": c["name"], "run": r["run"], "fault": r["fault"], "good": sorted(good),
                         "model_line": m, "model_ok": mk, "baseline_ok": b, "model": r.get("model"),
                         "model_error": r.get("model_error")})
            print(f"{'ok  ' if mk else 'MISS'} {c['name']} run {r['run']} {r['fault']}: model {m} good {sorted(good)}"
                  f" baseline {'ok' if b else 'miss'}", flush=True)
    print(f"model {model_ok}/{total}  baseline (call line) {base_ok}/{total}  rejected answers {rejected}")
    if a.out:
        with open(a.out, "w") as f:
            json.dump({"model_ok": model_ok, "baseline_ok": base_ok, "total": total, "rejected": rejected, "rows": rows}, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
