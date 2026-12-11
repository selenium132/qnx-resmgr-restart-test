# qnx-resmgr-restart-test

Restart tests for QNX 8.0 resource managers. Kill the process that serves a path inside QEMU, and get a pass/fail answer on the host about whether the service came back.

Try it in three steps (QNX SDP 8.0, QEMU, no hardware; details under Reproduce):

1. `source <SDP 8.0>/qnxsdp-env.sh`
2. `scripts/demo.sh kvm client`, which builds, boots, kills the server while a client reads, and runs the host check. Exit code 0 is PASS. A KVM run of it is kept as `evidence/serial_client_kvm.log`, with the clock times removed.
3. Compare `build/serial.log` with `docs/kill_to_pass_1209.svg`: kill, the client's read fails, a new process serves the path, the client reads again.

On QNX, drivers and services are user processes called resource managers. Each one owns path names such as `/dev/ser1`. Because the kernel does not run drivers, a crashed one can be started again while the rest of the system keeps running. A team that ships a QNX driver or service needs to know that this restart works after every change, and checking it by hand on a board does not scale. This repository makes it a test you run on QEMU with no target hardware: the host gets pass or fail on whether the path came back with a new owner. A workflow for a self-hosted runner is included but has not run.

Design basis:

- Detecting that a service died and bringing it back is done by the QNX microkernel and the processes around it: a resource manager is a separate process with its own address space, its path is registered by `resmgr_attach`, and timers reach it as pulses. The test kills and restarts it from outside and passes or fails on that, with no model involved.
- The pass or fail answer comes from exit codes and log fields, so the same log gives the same answer every time.
- A language model appears only in `tools/rmrestart_explain.py`. It is optional, runs on a local model, and only points at the boot-script line after triage has named the fault. It is not in the pass or fail path.

- `src/rmrestart.c` takes the path and the start command of the resource manager under test: `rmrestart PATH CMD [ARGS...]`. It has run on the two resource managers in this repository.
- `src/qnxres.c` is a small reference resource manager with a supervisor that also checks reads before and after each restart.
- `src/qnxres_timeout.c` is a second resource manager with delayed replies, a pulse timer and a client that is killed while it waits.
- `tools/*.py` read only the serial console log and exit 0 (PASS) or 1 (FAIL; `qnxres_check.py` also exits 2 when the log cannot be read), so a pipeline can gate on them.

Policy on numbers: performance numbers measured by running on QNX (times, delays, counts such as late beats, and comparisons with components that ship with QNX) are not published here, even when the code being measured is our own. The QNX SDP non-commercial licence (section 4.4(i)) does not allow publishing "the results of any performance or functional evaluation of the Software" without written approval from BlackBerry. The hackathon rules ask for the opposite kind of material: the repository "must show that the project genuinely builds for or runs on QNX 8.0", the demonstration video must be "publicly visible on YouTube", and evidence of QNX use may include "a demonstration running on QNX 8.0" (Official Rules, Project Requirements); they also say that "use of the developer tools will be subject to the license agreement related thereto". So `evidence/` keeps serial logs that show our own programs running on QNX 8.0, and this page shows one excerpt from those logs without times.

## From a failed run to the timeline

1. The pipeline runs `scripts/demo.sh kvm rmrestart` on QEMU and saves the serial console log.
2. `python3 tools/rmrestart_check.py <log> --need /dev/qnxres --expect-fail /dev/rmr_never` prints `FAIL` and names the round and the field that failed, such as `round 2: gone failed`. The exit code is 1, so the pipeline stops on that commit.
3. `python3 tools/rmrestart_triage.py <log> --expect-fail /dev/rmr_never` names the first step that failed, such as `name_not_gone round 2`, with the log line and where to look (see "Naming the fault" below).
4. Open `docs/timeline_1206.html` next to the log. It lists the steps in the order the log shows them (kill, path gone, restart, path back under a new owner), so the failed line can be placed in that order. `docs/architecture_v2.png` and `docs/architecture_1206.svg` show which part runs on the host, in QEMU and in the guest.

`.github/workflows/qemu-selfhosted.yml` holds steps 1 to 3 for a self-hosted runner with QNX SDP 8.0 and keeps the serial log as an artifact. It is started by hand, and it has not run, because this repository has no such runner. `.github/workflows/host-checks.yml` runs the host-only checks on every push: the C sources with `-Wall -Wextra -Werror` (syntax only, against declarations in `tests/stubs/` because the QNX headers are not on the runner), the unit tests, and the format check of the real serial logs in `evidence/`.

## Who runs it, and what it catches

QNX states on its home page that it runs in more than 275 million vehicles, and lists industrial controls, robotics, medical devices, rail, and aerospace and defense among its markets. It markets QNX OS for Safety 8.0 for safety-critical embedded systems, with ISO 26262 ASIL D certification stated on its product page. The QNX 8.0 user guide says: "You can usually stop and restart a driver without rebooting the system." A unit that relies on this, for example one whose camera or CAN driver is started again by a supervisor after a crash, needs the restart to keep working after every change. The person who needs this check is the engineer who owns one driver or service and merges changes to it; the check runs after each merge, before anyone flashes a board. A change to the driver, or to the script that starts it, can break the restart while every unit test still passes. With `rmrestart` in the QEMU image, that break fails the pipeline on the commit that caused it.

Adding it takes two lines and no change to the driver, because `rmrestart` finds the server from the path:

```sh
/data/rmrestart -n 3 /dev/mydev /data/mydriver -o opt            # boot script of the QEMU image
python3 tools/rmrestart_check.py serial.log --need /dev/mydev    # pipeline, after QEMU exits
```

| Break after the kill | What the log shows | Where this repository shows it |
|---|---|---|
| The new server never registers the path | `polls=-1`, `result=FAIL` | negative control `/dev/rmr_never` in a real KVM run |
| The path still answers after the kill | `gone=no` | `tests/logs/bad_rmr_name_not_gone.log` |
| The old pid still owns the path, or `open` fails | `new_owner` equals `owner`, `open=fail` | `tests/logs/bad_rmr_same_owner.log` |
| A round is missing, or the run stops early | fewer rounds than `-n`, no `result=` line | `tests/logs/bad_rmr_round_missing.log`, `bad_rmr_no_done.log` |

Each file in `tests/logs` is the real KVM log with one field changed. `tests/test_rmrestart_check.py` checks that the host check exits 1 on each and names the failed round.

Before and after, from one real KVM run on QNX 8.0 (`evidence/serial_faults_kvm.log`, lines copied unchanged). The first case is the restart working. The other three each have one fault added to the image, and the same kill is run:

| Case | `rmrestart` result line | Round 1 of the log |
|---|---|---|
| Nothing wrong | `result=PASS` | `gone=yes back=yes ... new_owner=294931 open=ok` |
| Boot script starts the server twice | `result=FAIL` | `gone=no back=no ... new_owner=-1 open=fail` |
| Restart command does not start the server | `result=FAIL` | `gone=yes back=no ... new_owner=-1 open=fail` |
| Killer runs as uid 100, server as root | `result=FAIL` | `kill_rc=-1 dead=no gone=no ...` |

```text
RMR fault-case name_not_gone: the boot script starts qnxres twice
RMR servers before: qnxres processes: 2
RMR begin path=/dev/qnxres rounds=2 start=adopted owner=323603
RMR round=1 path=/dev/qnxres owner=323603 kill_rc=0 dead=yes gone=no back=no back_polls=-1 new_owner=-1 open=fail
RMR done path=/dev/qnxres rounds=2 result=FAIL
```

On this log, `python3 tools/rmrestart_triage.py evidence/serial_faults_kvm.log` prints `name_not_gone round 1 (log line 15)` for that case, `not_back round 1` and `kill_failed round 1` for the other two, and `rmrestart_check.py` exits 1. The log has no times; it shows which step failed, not how long anything took.

## What happens

`rmrestart` does the kill and the check inside the guest. A Python script reads the serial console log on the host and exits 0 or 1.

`scripts/demo.sh kvm pulse` runs `rmrestart` with a heartbeat in the same guest. The lines look like this (from a QNX 8.0 KVM run, `evidence/serial_pulse_kvm.log`; the clock times in front of each line and the `QNXRES` attach lines are left out):

```text
RMR begin path=/dev/qnxres rounds=2 start=launched polls=2
RMR round=1 path=/dev/qnxres owner=315415 kill_rc=0 dead=yes gone=yes back=yes back_polls=2 new_owner=339991 open=ok
RMR round=2 path=/dev/qnxres owner=339991 kill_rc=0 dead=yes gone=yes back=yes back_polls=2 new_owner=364567 open=ok
RMR done path=/dev/qnxres rounds=2 result=PASS
QNXMON hb seq=1
QNXMON hb seq=2
QNXMON hb seq=3
```

A passing round has a new owner pid: the old server was killed and a new process registered `/dev/qnxres`. The `QNXMON hb` lines come from `qnxmon_pulse`, a timer-pulse heartbeat in the same guest; they do not decide the result.

## Does the rest of the system keep its schedule during a restart?

A restart helps only if the work that did not crash keeps running on time. `src/qnxtick.c` stands in for that work: a thread at a priority you choose (`SCHED_FIFO`) woken by a timer pulse at a period you choose. A beat is late when more than two periods passed since the previous one. `scripts/demo.sh kvm tick` runs it alone, beside a busy loop at priority 10, and twice while `rmrestart` kills and restarts `qnxres`.

`rmrestart_check.py --tick` requires every rmrestart run to lie inside a qnxtick run and lists the late beats of each, and `--tick-max-late N` fails the pipeline when a run that covers a restart has more than N. On target hardware, `--tick-max-late 0` is the gate to use.

This repository does not publish the counts we measured. They describe how QNX itself schedules, and the QNX SDP non-commercial licence does not allow publishing results of a performance or functional evaluation of the software without approval from BlackBerry. They also came from QEMU under WSL2, which says nothing about QNX on hardware. The tests use constructed logs (`tests/logs/*tick*`).

## Why this needs QNX Pulses and Resource Managers

On QNX, a driver or a service is an ordinary process that owns a path name. That is a resource manager. A client that opens `/dev/qnxres` sends messages to that process, and the kernel knows which process is behind the open path. Three things follow, and the test uses all of them:

- The service is gone when the name is gone. `stat` fails with `ENOENT` after the server dies, and works again when a new process registers the name. No driver-specific status call is needed.
- The process behind a path can be found from the client side. `ConnectServerInfo()` returns its pid, so `rmrestart` can kill a server that it did not start.
- Time and events arrive as pulses on the same channel as client messages. `qnxres_timeout` uses a timer pulse to fail waiting clients, and `qnxmon_pulse` uses one to drive its heartbeat.

## QNX mechanisms used

Five QNX mechanisms carry the test.

| Mechanism | Where | What the test uses it for |
|---|---|---|
| Resource manager framework (`resmgr_attach`, `iofunc_*`, `dispatch_*`) | `qnxres.c`, `qnxres_timeout.c` | The server is an ordinary process that registers a path. `open`, `read` and `write` on that path arrive in the server as messages. |
| Message passing (`MsgReply`, `_RESMGR_NOREPLY`) | `qnxres.c`, `qnxres_timeout.c` | A read can be answered later, from another event. `qnxres_timeout` holds the reply until a `write` of `tick` arrives. |
| Pulses and timers (`pulse_attach`, `timer_create`) | `qnxres_timeout.c` | A timer delivers a pulse to the server's channel, handled by the same dispatch loop as client messages. |
| Client unblock (`io_unblock`) | `qnxres_timeout.c` | A client killed while waiting for a reply is dropped from the wait queue and gets `EINTR`. |
| Server lookup (`ConnectServerInfo`) | `rmrestart.c` | An open path is a connection to a server channel. The kernel names the process behind it, so `rmrestart` needs no help from the driver. |

Because the path name space is owned by processes, "the service is gone" and "the service is back" can be read with `stat`: the name disappears when the server dies and returns when a new process registers it.

## QNX High Availability Manager

QNX SDP 8.0 has a High Availability Manager (HAM) as an additional package, listed as experimental in the 8.0 release notes. HAM watches processes on a running system and can restart a program that has died (`ham_action_restart()`). `rmrestart` does not replace it. It kills the server on purpose and checks from the client side that the path went away and that a different process serves it again. HAM recovers a service on a running unit; `rmrestart` checks, before a change ships, that a restart brings the path back. This repository does not use HAM and has not been run with it.

## Reproduce

Nothing needs target hardware.

Requirements:

- An x86_64 Linux host, or Windows with WSL2 (the scripts are bash); QNX SDP does not run on macOS
- QNX SDP 8.0, available with a free non-commercial license from myQNX
- QEMU and Python 3

Reference environment: QEMU 6.2.0 on Ubuntu 22.04 under WSL2, with 1 CPU and 512 MB for the guest.

```sh
source <SDP 8.0>/qnxsdp-env.sh      # qcc and mkqnximage on PATH
scripts/demo.sh kvm rmrestart       # build, boot, check
echo $?                             # 0 = PASS
```

Use `tcg` instead of `kvm` if the host has no hardware virtualization. `scripts/run_qemu.sh` stops QEMU after 420 seconds if the guest has not finished.

The script builds five programs with `qcc`, makes an image with `mkqnximage`, boots it, and runs `tools/rmrestart_check.py` on `build/serial.log`. Other demos: `scripts/demo.sh kvm` (the `qnxres` supervisor), `scripts/demo.sh tcg timeout` (delayed replies) `scripts/demo.sh kvm pulse` (rmrestart with a heartbeat), `scripts/demo.sh kvm faults` (three broken set-ups, checked with `tools/rmrestart_triage.py`) and `scripts/demo.sh kvm tick` (the periodic task during restarts; its counts are printed on your machine and not published here), and `scripts/demo.sh kvm client` (a client that keeps reading `/dev/qnxres` while `rmrestart` kills the server; `tools/qnxres_client_check.py` checks the order of events and prints no times).

Check without QNX: `python3 tests/test_rmrestart_check.py`, `python3 tests/test_qnxres_check.py`, `python3 tests/test_rmrestart_triage.py` and `python3 tests/test_rmrestart_explain.py` need only Python (the last one uses a stand-in for the model). One real KVM log must pass and the edited copies must fail.

In CI: `.github/workflows/host-checks.yml` runs the C warning check (`tests/lint_c.sh`), these four tests and the format check of the real logs (`tests/test_real_logs.sh`) on GitHub-hosted runners. The QEMU step needs a runner with QNX SDP 8.0 installed; `.github/workflows/qemu-selfhosted.yml` is that job.

## Fault injection and recovery: rmrestart

```sh
rmrestart [-n ROUNDS] PATH CMD [ARGS...]      # default: 2 rounds
```

Each round injects one fault (the server is killed) and checks the recovery:

1. open `PATH` and call `ConnectServerInfo()`. The kernel reports the pid that owns the channel behind the path. This finds the server even when `CMD` forks into the background, and when the system started the server at boot (the line then says `start=adopted`).
2. `SIGKILL` that pid and wait until it is gone (`kill(pid, 0)` fails with `ESRCH`).
3. check that `PATH` is gone (`stat` fails with `ENOENT`).
4. run `CMD` again and poll until `PATH` is back.
5. check that a different pid now serves `PATH`.

Waits are polls of 50 ms, up to 200. The output counts polls and prints no timings. `polls=-1` means the path never appeared. Exit code 0 means PASS, 1 FAIL, 2 bad usage.

`image/post_start_rmrestart.custom` runs it on three cases and adds one negative control that must fail:

```sh
/data/rmrestart -n 3 /dev/qnxres /data/qnxres --serve        # rmrestart starts the server itself
/data/rmrestart -n 2 /dev/qnxres /data/qnxres_timeout         # second resource manager, delayed replies
/data/qnxres --serve &                                        # the boot script starts a server ...
/data/rmrestart -n 2 /dev/qnxres sh -c "/data/qnxres --serve &"   # ... rmrestart adopts it; the launcher backgrounds the new server and exits
/data/rmrestart -n 1 /dev/rmr_never sleep 30                  # negative control: must FAIL
```

A passing run of these cases is `evidence/serial_rmrestart_kvm.log`, from a QNX 8.0 KVM run (two launched cases, one adopted case and the negative control). The host check on that log:

```text
$ python3 tools/rmrestart_check.py evidence/serial_rmrestart_kvm.log --need /dev/qnxres --expect-fail /dev/rmr_never
/dev/qnxres: start=launched rounds=3/3 ok
/dev/qnxres: start=launched rounds=2/2 ok
/dev/qnxres: start=adopted rounds=2/2 ok
/dev/rmr_never: start=fail rounds=0/1 failed as expected
PASS
```

On QNX the boot script also prints how many `qnxres` processes are left after the adopted case, so a launcher that leaves a second server behind shows up.

To test your own driver, add one line to the boot script of your QEMU image, for example `/data/rmrestart -n 3 /dev/mydev /data/mydriver -o opt` (copy the command line from `pidin -F '%A'` if the system starts it). Then run `tools/rmrestart_check.py --need /dev/mydev` on the serial log in your pipeline.

## Naming the fault: rmrestart_triage.py

When a round fails, `rmrestart` stops at the first failed step, so every later field on that line also reads `no`. `rmrestart_check.py` lists all of them. `tools/rmrestart_triage.py` reports only the first one, as one of six classes that follow the order of steps in `rmrestart.c`: `no_owner`, `kill_failed`, `survived_kill`, `name_not_gone`, `not_back`, `same_owner`. Three more cover whole runs: `start_failed`, `incomplete` (the log stops before `RMR done`) and `negative_passed`. The rules are written by hand from the source; no model is trained.

Generated faults. `--mutate GOOD_LOG OUT_DIR` takes a log whose runs pass and writes one log per run, round and class, each with the line `rmrestart` would print when that step fails, plus logs cut off in the middle of a run. `--selftest` checks that `rmrestart_check.py` fails every one of them and that triage names the class that was written in. On `evidence/serial_rmrestart_kvm.log` this gives 54 logs, and all 54 agree. CI runs it in `tests/test_rmrestart_triage.py`.

Faults on QNX. `scripts/demo.sh kvm faults` boots `image/post_start_faults.custom`, which runs `rmrestart` on one working set-up and three broken ones (the driver started twice, a restart command that starts nothing, `rmrestart` running as uid 100 against a root server), each announced by an `RMR fault-case` line, and runs triage with `--match-injected`. The result, from a KVM run, is `evidence/serial_faults_kvm.log`:

```text
RMR fault-case name_not_gone: the boot script starts qnxres twice
RMR round=1 path=/dev/qnxres owner=323603 kill_rc=0 dead=yes gone=no back=no back_polls=-1 new_owner=-1 open=fail
RMR fault-case not_back: the restart command does not start the server
RMR round=1 path=/dev/qnxres owner=655378 kill_rc=0 dead=yes gone=yes back=no back_polls=-1 new_owner=-1 open=fail
RMR fault-case kill_failed: rmrestart runs as uid 100, the server as root
RMR round=1 path=/dev/qnxres owner=696338 kill_rc=-1 dead=no gone=no back=no back_polls=-1 new_owner=-1 open=fail
```

```text
$ python3 tools/rmrestart_triage.py evidence/serial_faults_kvm.log --match-injected
run 1 /dev/qnxres start=launched: ok
run 2 /dev/qnxres start=adopted: name_not_gone round 1 (log line 15)
    seen:  PATH still resolved after its owner died
    check: another process also registered PATH, for example a boot script that starts the driver twice
    injected: name_not_gone
run 3 /dev/qnxres start=adopted: not_back round 1 (log line 20)
    seen:  CMD did not register PATH again within the poll limit
    check: a wrong restart command, a server that exits at start, or a resource the killed process left behind
    injected: not_back
run 4 /dev/qnxres start=adopted: kill_failed round 1 (log line 25)
    seen:  kill(owner, SIGKILL) returned an error
    check: permissions: the server runs as another user than rmrestart
    injected: kill_failed
PASS: every injected fault named, every other run ok
```

`survived_kill` and `same_owner` are covered only by the generated logs.

## Pointing at the boot-script line: rmrestart_explain.py (local model)

Triage names the failed step, but not the line of your boot script that caused it. `tools/rmrestart_explain.py` gives a local language model the fault class from triage, the RMR lines of the failed run, and the boot-script lines that set up that run (from the previous `rmrestart` call to this one), and asks which line is the cause. The class always comes from the rules. The answer must be JSON with a line number from that block, or it is rejected.

```sh
python3 tools/rmrestart_explain.py build/serial.log image/post_start_faults.custom \
    --llm-cmd "python3 tools/local_llm.py <MODEL_DIR>"
```

`tools/local_llm.py` runs a model from a local folder with Hugging Face `transformers`; nothing is sent over the network. Any command that reads a prompt on stdin and prints an answer works as `--llm-cmd`. The prompt holds only rmrestart's own RMR lines and the boot-script lines, no other console output.

`tests/eval_explain.py` measures it on 13 failed runs: the three broken set-ups of the faults demo with their RMR lines from QNX (the `echo` lines that name each fault are removed first) and ten boot scripts written for the test, with distractor lines, a shell variable, `nice` and `su`. Each synthetic script is paired with the RMR lines of a real run of the same class. With Qwen2.5-1.5B-Instruct (Apache-2.0) on a laptop:

| | correct line |
|---|---|
| baseline: always the `rmrestart` call line | 8 of 13 |
| model, first prompt | 10 of 13 (QNX runs: 1 of 3) |
| model, prompt that says what the call line holds | 10 of 13 (QNX runs: 3 of 3) |

The second prompt was tuned on the same 13 cases, so it is not a held-out score. Both prompts beat the baseline only on `name_not_gone`, where the cause is an earlier line that starts the driver a second time. The model also writes a cause and a next step, but with this 1.5B model those sentences were often wrong (for a restart command of `true`, it suggested more rounds), so the text report prints only the chosen line next to the rule text; the sentences stay in `--json`. Results: `tests/results/explain_eval_qwen1.5b_1207.json`.

## qnxres: the reference resource manager and supervisor

`rmrestart` only sees names and processes. `src/qnxres.c` also checks the data before and after each restart. It has four modes: `--serve`, `--client`, `--seektest`, and `--supervise`. In `--supervise` mode it starts the server with `fork` and `exec`, reads from it, and runs 2 restart rounds. `tools/qnxres_check.py` requires the line `QNXRES supervise done`, the line `QNXRES seektest done ok=yes`, and 5 checks per round: kill, gone, back, fresh, and reset (the counter of the new server starts again).

Before the rounds, `--seektest` calls `lseek` past the end of the line (offsets 64 and 4096, and offsets above 2^31 and 2^32 that would wrap if cast to `int`) and checks that `read` returns 0 bytes.

Opening `/dev/qnxres` from the process that called `resmgr_attach` failed with `ENOENT`, so server and client run as separate processes.

## Files

```text
src/rmrestart.c                   restart test for any resource manager
src/qnxres.c                      reference resource manager, client, supervisor
src/qnxres_timeout.c              second resource manager: delayed replies, a pulse timer, a killed waiting client
src/qnxres_waitq.h                wait queue used by qnxres_timeout.c
src/qnxmon_pulse.c                heartbeat driven by a timer pulse (ChannelCreate, ConnectAttach, SIGEV_PULSE_INIT, MsgReceive)
src/qnxtick.c                     periodic task on a timer pulse at a chosen priority; counts late beats
image/post_start*.custom          boot scripts for the demos
scripts/                          build.sh, run_qemu.sh, demo.sh
tools/                            host checks: rmrestart_check.py, qnxres_check.py, qnxres_timeout_check.py, qnxres_client_check.py; rmrestart_triage.py (fault classes, generated faults); rmrestart_explain.py and local_llm.py (boot-script line from a local model)
tests/                            checker and triage tests (3 real logs, 11 edited copies, 2 constructed qnxtick logs); eval_explain.py and results/
evidence/                         serial logs: 2026-11-26 (qnxres), 2026-11-29 (timeout), 2026-12-01 (rmrestart KVM and timeout TCG), 2026-12-03 (pulse KVM), 2026-12-07 (faults KVM), 2026-12-08 (client KVM, clock times removed)
docs/codelab.md                   tutorial
docs/timeline_1206.html          order of events: kill, restart, recovery (from evidence/ logs)
docs/architecture_1206.svg        host, QEMU and the QNX guest
docs/kill_to_pass_1209.svg        kill, restart, client PASS in log order (from the client demo log)
docs/architecture_v2.png          one-picture overview: kill, read fails, new server, read again
docs/kill_replay_v1.mp4           69 s silent replay of the client demo log, ending with the host check PASS
```

Toolchain: QNX SDP 8.0, `qcc -Vgcc_ntox86_64 -Wall -Wextra` (0 warnings for all five programs, 2026-12-07), `mkqnximage --type=qemu --arch=x86_64`. The guest reports `QNX qnxdemo 8.0.0 ... x86pc x86_64` from `uname -a`.

## Limits and licence

Not checked:

- Real hardware (QEMU only)
- More than 3 rounds
- Services that ship with QNX (no results for them are published here; run `rmrestart` on them in your own image)
- Whether the heartbeat in `qnxmon_pulse` notices a kill. It prints a heartbeat per pulse and one line per process; the evidence log keeps only the heartbeat lines, because the per-process lines list services shipped with QNX
- Open clients during an `rmrestart` kill: `demo.sh client` checks one client that keeps reading through one kill, in QEMU only; `qnxres_timeout` tests a client killed while it waits
- Resource managers that serve several paths: `rmrestart` checks one path per run

No speed or timing figures are published.

This repository uses the MIT license and does not include QNX SDP files. QNX SDP 8.0 is available with a free non-commercial license from myQNX.
