#!/usr/bin/env python3
"""Check the QCL section of a serial log: a client that keeps reading /dev/qnxres while rmrestart
kills and restarts the server. Passes when, in order: client_reading, a RMR round with dead=yes
gone=yes back=yes open=ok, a failed read by the client between client_reading and supervisor_done,
then (after wake_client) a successful read. Prints no times. Exit 0 PASS, 1 FAIL.
usage: qnxres_client_check.py serial.log"""
import re, sys
lines = open(sys.argv[1], errors="replace").read().splitlines()
try:
    a = next(i for i, l in enumerate(lines) if "QCL_BEGIN" in l)
    z = next(i for i, l in enumerate(lines) if "QCL_END" in l)
except StopIteration:
    print("QCL FAIL no QCL_BEGIN/QCL_END"); sys.exit(1)
s = lines[a:z + 1]
def idx(pat, start=0):
    for i in range(start, len(s)):
        if re.search(pat, s[i]): return i
    return -1
r = idx(r"QCL phase=client_reading"); d = idx(r"QCL phase=supervisor_done", max(r, 0)); w = idx(r"QCL phase=wake_client", max(d, 0))
rmr = idx(r"RMR round=1 .*dead=yes gone=yes back=yes .*open=ok", max(r, 0))
rdone = idx(r"RMR done .*result=PASS", max(r, 0))
fail = idx(r"QCL attempt=\d+ read=fail", max(r, 0))
okr = idx(r"QCL attempt=\d+ read=ok .*got=\[QNXRES tick", max(w, 0))
start2 = idx(r"QCL attempt=2 start", max(fail, 0))
checks = {"order client_reading<supervisor_done<wake_client": 0 <= r < d < w,
          "rmrestart round PASS": 0 <= rmr < d and rdone > 0,
          "client saw a failed read before supervisor_done": r < fail < d if fail >= 0 else False,
          "client started a new attempt after the failed read": start2 > fail >= 0,
          "client read ok after wake_client": okr > w >= 0}
for k, v in checks.items(): print(f"QCL check {k}: {'yes' if v else 'NO'}")
print("QCL result=" + ("PASS" if all(checks.values()) else "FAIL"))
sys.exit(0 if all(checks.values()) else 1)
