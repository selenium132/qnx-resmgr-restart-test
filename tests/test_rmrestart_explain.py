#!/usr/bin/env python3
"""Run: python3 tests/test_rmrestart_explain.py  (host only, no model needed).
A fake --llm-cmd stands in for the model, to check how answers are accepted or rejected."""
import os
import sys
import tempfile

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import rmrestart_explain as E  # noqa: E402

LOG = open(os.path.join(ROOT, "evidence", "serial_faults_kvm.log")).read()
SCRIPT = open(os.path.join(ROOT, "image", "post_start_faults.custom")).read()


def fake(answer):
    f = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
    f.write(answer)
    f.close()
    return f"{sys.executable} -c 'import sys; sys.stdin.read(); print(open(sys.argv[1]).read())' {f.name}"


fails = 0
cases = [
    ("no model: rule only, call lines found", None, lambda r: [x.get("call_line") for x in r[1:]] == [10, 15, 20] and all("model" not in x for x in r)),
    ("answer inside the block is kept", fake('{"line": 8, "cause": "c", "next": "n"}'), lambda r: r[1].get("model", {}).get("line") == 8),
    ("line outside the block is rejected", fake('{"line": 1, "cause": "c", "next": "n"}'), lambda r: "not one of the set-up lines" in r[1].get("model_error", "")),
    ("text without JSON is rejected", fake("line 8 I think"), lambda r: r[1].get("model_error") == "no JSON in the answer"),
    ("passing run is not sent to the model", fake('{"line": 3, "cause": "c", "next": "n"}'), lambda r: r[0]["fault"] is None and "model" not in r[0]),
]
for name, cmd, ok in cases:
    res = E.explain(LOG, SCRIPT, (), cmd)
    good = ok(res)
    fails += not good
    print(("ok   " if good else "FAIL ") + name)
print(f"{len(cases) - fails}/{len(cases)} passed")
sys.exit(1 if fails else 0)
