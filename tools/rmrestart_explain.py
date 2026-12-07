#!/usr/bin/env python3
"""Point at the boot-script line behind a failed rmrestart run, with a local language model.

Usage:
  python3 tools/rmrestart_explain.py SERIAL_LOG BOOT_SCRIPT [--expect-fail PATH]... [--llm-cmd CMD] [--json]

rmrestart_triage.py names the first failed step of each run (a fault class) from rules. It cannot
say which line of your boot script caused it. This tool takes, for each failed run, the lines of
the boot script that set up that run (from the previous rmrestart call up to and including this
one), the RMR lines of the run, and the fault class, and asks a model which line is the cause and
what to check next. The model only adds a pointer: the class always comes from the rules.
The text report shows the line the model chose next to the rule text. The model's own "cause" and
"next" sentences are kept only in --json ("cause", "next"): with a 1.5B model they were often wrong
(see the README), so they are not printed as advice.

--llm-cmd CMD   any command that reads a prompt on stdin and prints the answer, for example
                "python3 tools/local_llm.py MODEL_DIR" (Hugging Face transformers, on this machine)
                or "ollama run qwen2.5:1.5b". Without it, the tool prints the rule hint only.
                Nothing is sent anywhere by this tool; where CMD sends the prompt is up to CMD.

Checks on the answer: it must be JSON with "line", "cause" and "next"; "line" must be one of the
numbered set-up lines given to the model. Otherwise the run is reported as "model answer rejected".
Prompt text: the fault class and its rule text, the RMR lines of the run (rmrestart's own output),
and the boot-script lines. No other console output is sent to CMD.
Exit code: 0 every run passed, 1 some run failed, 2 a file could not be read.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rmrestart_triage as T  # noqa: E402

RMR_CALL = re.compile(r"(^|[\s;&|(\"'/])rmrestart\s")
RMR_LINE = re.compile(r"^RMR (begin |round=|done )")

PROMPT = """You help a QNX driver engineer. rmrestart kills the process that serves a path and checks that the start command brings a new server. One run failed.

Fault class (from fixed rules, do not change it): {fault}
What the log shows: {seen}
Usual causes: {check}

rmrestart output of this run:
{rmr}

Boot-script lines that set up this run. The last line is the rmrestart call: it holds the restart command (everything after PATH) and runs as the user of that line. Earlier lines start servers before the test.
{setup}

Which numbered line most likely causes this fault? Answer with JSON only, one line:
{{"line": <number>, "cause": "<one sentence>", "next": "<one sentence: what to change or check>"}}"""


def setup_blocks(script_lines):
    """For the k-th rmrestart call in the script, the (number, text) lines from after the previous
    call up to and including this one. Blank lines and comments are left out; echo lines are kept but
    never count as a call."""
    blocks, cur = [], []
    for no, line in enumerate(script_lines, 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        cur.append((no, s))
        if not s.startswith(("echo ", "printf ")) and RMR_CALL.search(" " + s):
            blocks.append(cur)
            cur = []
    return blocks


def run_rmr_lines(log_lines, path, begin_no):
    out = []
    for line in log_lines[begin_no - 1:]:
        if RMR_LINE.search(line) and f"path={path} " in line + " ":
            out.append(line.strip())
            if line.startswith("RMR done"):
                break
    return out


def ask(cmd, prompt, timeout=600):
    p = subprocess.run(shlex.split(cmd), input=prompt, capture_output=True, text=True, timeout=timeout)
    return p.stdout


def parse_answer(text, allowed):
    m = re.search(r"\{.*?\}", text, re.S)
    if not m:
        return None, "no JSON in the answer"
    try:
        a = json.loads(m.group(0))
    except ValueError:
        return None, "answer is not valid JSON"
    try:
        line = int(a.get("line"))
    except (TypeError, ValueError):
        return None, "no line number"
    if line not in allowed:
        return None, f"line {line} is not one of the set-up lines"
    cause, nxt = str(a.get("cause", "")).strip(), str(a.get("next", "")).strip()
    if not cause or not nxt:
        return None, "cause or next is empty"
    return {"line": line, "cause": cause, "next": nxt}, None


def explain(log_text, script_text, expect_fail=(), llm_cmd=None):
    runs = T.triage(log_text, expect_fail)
    log_lines, blocks = log_text.splitlines(), setup_blocks(script_text.splitlines())
    begins = [no for no, line in enumerate(log_lines, 1) if T.BEGIN.search(line)]
    results = []
    for k, run in enumerate(runs):
        r = {"run": k + 1, "path": run["path"], "fault": run["fault"], "round": run["round"], "log_line": run["line"]}
        results.append(r)
        if not run["fault"] or run["fault"] not in T.FAULTS:
            continue
        seen, check = T.FAULTS[run["fault"]]
        r["seen"], r["check"] = seen, check
        if k >= len(blocks):
            r["model_error"] = "no matching rmrestart call in the boot script"
            continue
        block = blocks[k]
        r["call_line"] = block[-1][0]
        if not llm_cmd:
            continue
        rmr = run_rmr_lines(log_lines, run["path"], begins[k]) if k < len(begins) else []
        prompt = PROMPT.format(fault=run["fault"], seen=seen, check=check, rmr="\n".join(rmr),
                               setup="\n".join(f"{no}: {s}" for no, s in block))
        try:
            ans, err = parse_answer(ask(llm_cmd, prompt), {no for no, _ in block})
        except (OSError, subprocess.SubprocessError) as e:
            ans, err = None, f"model command failed: {e}"
        if ans:
            r["model"] = ans
        else:
            r["model_error"] = err
    return results


def main():
    ap = argparse.ArgumentParser(description="Point at the boot-script line behind a failed rmrestart run.")
    ap.add_argument("log")
    ap.add_argument("script")
    ap.add_argument("--expect-fail", action="append", default=[], metavar="PATH")
    ap.add_argument("--llm-cmd", default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    try:
        log_text = open(a.log, errors="replace").read()
        script_text = open(a.script, errors="replace").read()
    except OSError as e:
        print(f"cannot read: {e}")
        return 2
    results = explain(log_text, script_text, a.expect_fail, a.llm_cmd)
    script_lines = script_text.splitlines()
    if a.json:
        print(json.dumps(results, indent=1))
    else:
        for r in results:
            head = f"run {r['run']} {r['path']}"
            if not r["fault"]:
                print(f"{head}: ok")
                continue
            print(f"{head}: {r['fault']} (log line {r['log_line']}; rmrestart call on script line {r.get('call_line', '?')})")
            print(f"    rule:  {r.get('check', '')}")
            if "model" in r:
                m = r["model"]
                print(f"    model: script line {m['line']}: {script_lines[m['line'] - 1].strip()}")
            elif "model_error" in r:
                print(f"    model answer rejected: {r['model_error']}")
    return 1 if any(r["fault"] for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
