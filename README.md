# qnx-resmgr-restart-test

Restart tests for QNX 8.0 resource managers: kill the process that serves a path inside QEMU, and get a pass/fail answer on the host about whether the service came back.

On QNX, drivers and services are user processes (resource managers) that own path names such as `/dev/ser1`. If one crashes in the field, it should come back without a reboot, and the system around it should keep running. This repository turns that into a test you can run in CI with no target hardware:

- `src/rmrestart.c` works with any resource manager: `rmrestart PATH CMD [ARGS...]`. It asks the kernel which process serves `PATH`, kills it, checks that the name disappears, runs `CMD`, and checks that a different process serves `PATH` again. On 2026-12-01, from a fresh copy of this repository, it passed on both resource managers in this repository, including a server that the boot script started and a launcher that puts the server in the background and exits (`evidence/serial_rmrestart_kvm.log`).
- `src/qnxres.c` is a small reference resource manager with a supervisor that also checks reads before and after each restart, and a seek test.
- `src/qnxres_timeout.c` is a second resource manager with delayed replies, a pulse timer and a client that is killed while it waits.
- `tools/*.py` read only the serial console log and exit 0 (PASS) or 1 (FAIL), so a pipeline can gate on them.

## rmrestart: test any resource manager

```sh
rmrestart [-n ROUNDS] PATH CMD [ARGS...]      # default: 2 rounds
```

Each round:

1. open `PATH` and call `ConnectServerInfo()` on the connection. The kernel reports the pid of the process that owns the channel behind the path. This finds the server even when `CMD` forks into the background, and also when the system started the server at boot (the line then says `start=adopted`).
2. `SIGKILL` that pid and wait until it is gone (`kill(pid, 0)` fails with `ESRCH`).
3. check that `PATH` is gone (`stat` fails with `ENOENT`).
4. run `CMD` again and poll until `PATH` is back.
5. check that a different pid now serves `PATH`.

Waits are polls of 50 ms, up to 200; the output counts polls and prints no timings. The server is left running after the last round. Exit code 0 means PASS, 1 FAIL, 2 bad usage.

`image/post_start_rmrestart.custom` runs it three ways and adds one negative control:

```sh
/data/rmrestart -n 3 /dev/qnxres /data/qnxres --serve        # rmrestart starts the server itself
/data/rmrestart -n 2 /dev/qnxres /data/qnxres_timeout         # second resource manager, delayed replies
/data/qnxres --serve &                                        # the boot script starts a server ...
/data/rmrestart -n 2 /dev/qnxres sh -c "/data/qnxres --serve &"   # ... rmrestart adopts it; the launcher backgrounds the new server and exits
/data/rmrestart -n 1 /dev/rmr_never sleep 30                  # negative control: must FAIL
```

From the 2026-12-01 KVM run of `scripts/demo.sh kvm rmrestart` (`evidence/serial_rmrestart_kvm.log`), the third case and the negative control:

```text
RMR begin path=/dev/qnxres rounds=2 start=adopted owner=380946
RMR round=1 path=/dev/qnxres owner=380946 kill_rc=0 dead=yes gone=yes back=yes back_polls=2 new_owner=462868 open=ok
RMR round=2 path=/dev/qnxres owner=462868 kill_rc=0 dead=yes gone=yes back=yes back_polls=2 new_owner=479252 open=ok
RMR done path=/dev/qnxres rounds=2 result=PASS
RMR launcher check: qnxres processes: 1
RMR begin path=/dev/rmr_never rounds=1 start=fail polls=-1
RMR done path=/dev/rmr_never rounds=0 result=FAIL
```

The server was not a child of `rmrestart` in either round, and only one `qnxres` was left running. The host check:

```text
$ python3 tools/rmrestart_check.py evidence/serial_rmrestart_kvm.log --need /dev/qnxres --expect-fail /dev/rmr_never
/dev/qnxres: start=launched rounds=3/3 ok
/dev/qnxres: start=launched rounds=2/2 ok
/dev/qnxres: start=adopted rounds=2/2 ok
/dev/rmr_never: start=fail rounds=0/1 failed as expected
PASS
```

To test your own driver, add one line to the boot script of your QEMU image, for example `/data/rmrestart -n 3 /dev/mydev /data/mydriver -o opt` (copy the command line from `pidin -F '%A'` if the system starts it), and run `tools/rmrestart_check.py --need /dev/mydev` on the serial log in your pipeline.

## qnxres: the reference resource manager and supervisor

`rmrestart` only sees names and processes. `src/qnxres.c` goes one step further for a resource manager whose reads you know: it also checks the data before and after each restart. It has four modes: `--serve`, `--client`, `--seektest`, and `--supervise`. In `--supervise` mode, it starts the server with `fork` and `exec`, reads from it, and runs 2 restart rounds. On the host, `tools/qnxres_check.py` (Python 3, standard library only) reads only the serial console log. Exit code 0 means PASS, 1 means FAIL, and 2 means reading the log failed. The script requires the line `QNXRES supervise done`, the line `QNXRES seektest done ok=yes`, and 5 checks per round:

1. kill (`kill_rc=0 waitpid_rc=0`): `--supervise` kills the server with `SIGKILL` and checks the `kill` and `waitpid` return codes.
2. gone (`read_after_kill_failed=yes`): a read after the kill fails.
3. back (`recovered=yes`): `--supervise` starts a new server and polls until a read works.
4. fresh (`read_after_restart_2 ... ok=yes`): `--supervise` reads twice more from the new server, and the follow-up read succeeds.
5. reset (`state_reset=yes`): the counter of the new server starts again.

Before the rounds, `--seektest` calls `lseek` past the end of the line (offsets 64 and 4096, and offsets above 2^31 and 2^32 that would wrap if cast to `int`) and checks that `read` returns 0 bytes.

## Why QNX

This test only makes sense because QNX runs drivers and services as user processes called resource managers. A resource manager owns a path name. When the process dies, the path disappears, and a new process registers it again. The microkernel and the other processes keep running. In a monolithic kernel, most drivers are part of the kernel and cannot be killed and restarted on their own.

`rmrestart` relies on two QNX properties: the path name space is owned by processes (so "gone" and "back" can be read from `stat`), and every open path is a message-passing connection to a server channel (so `ConnectServerInfo()` names the server process without any help from the driver).

After the supervisor exits, `ls /dev/qnxres` prints `No such file or directory`, and `pidin` still lists `procnto-smp-instr`, `slogger2`, `pci-server` and `devc-ser8250`.

Opening `/dev/qnxres` from the process that called `resmgr_attach` failed with `ENOENT`, so server and client run as separate processes: `--client` waits until `/dev/qnxres` can be read, then reads it 3 times.

## Run it

### Requirements

- An x86_64 Linux host, or Windows with WSL2 (the scripts are bash); QNX SDP does not run on macOS
- QNX SDP 8.0, available with a free non-commercial license from myQNX
- QEMU
- Python 3

Reference environment: QEMU 6.2.0 on Ubuntu 22.04 under WSL2, with 1 CPU and 512 MB for the guest.

### One command

Replace the SDP 8.0 placeholder in the first line with your install path. The first argument is `kvm` or `tcg` (no hardware virtualization); the second picks the demo.

```sh
source <SDP 8.0>/qnxsdp-env.sh      # qcc and mkqnximage on PATH
scripts/demo.sh kvm rmrestart       # rmrestart on 5 targets + negative control
scripts/demo.sh kvm                 # qnxres supervisor (default demo "restart")
scripts/demo.sh tcg timeout         # qnxres_timeout: delayed replies, killed waiting client
```

Each run builds all three programs, boots QEMU, and runs the matching host check on `build/serial.log`.

### Separate steps

With the SDP environment active in your shell, run these three commands in order.

```sh
scripts/build.sh build restart      # qcc + mkqnximage -> build/img/output/disk-qemu.vmdk
scripts/run_qemu.sh kvm             # boot; serial console on the terminal and in build/serial.log
python3 tools/qnxres_check.py build/serial.log   # PASS -> exit 0, FAIL -> exit 1
```

### Log checker tests

```sh
python3 tests/test_qnxres_check.py     # host only, no QNX needed: 8 logs
python3 tests/test_rmrestart_check.py  # 6 logs: one real KVM log must PASS, five edited copies must FAIL
```

## What a run looks like

A 2026-11-26 run produced this serial log; the supervisor prints one line per step and no timings.

```text
DEMO step2: supervisor kills the server twice and restarts it
QNXRES server attached /dev/qnxres
QNXRES supervise start=ok
QNXRES hb seq=2 procs=19
QNXRES hb seq=3 procs=19
QNXRES hb seq=4 procs=19
QNXRES round=1 killed kill_rc=0 waitpid_rc=0
QNXRES round=1 read_after_kill_failed=yes
QNXRES server attached /dev/qnxres
QNXRES inject round=1 killed=yes read_failed_after_kill=yes restarted=yes recovered=yes attempts=2
QNXRES round=1 read_after_restart_1 seq=2
QNXRES round=1 read_after_restart_2 seq=3 ok=yes
QNXRES after_restart round=1 last_seq_before=4 first_seq_after=2 state_reset=yes
QNXRES hb seq=4 procs=19
QNXRES hb seq=5 procs=19
QNXRES hb seq=6 procs=19
QNXRES round=2 killed kill_rc=0 waitpid_rc=0
QNXRES round=2 read_after_kill_failed=yes
QNXRES server attached /dev/qnxres
QNXRES inject round=2 killed=yes read_failed_after_kill=yes restarted=yes recovered=yes attempts=2
QNXRES round=2 read_after_restart_1 seq=2
QNXRES round=2 read_after_restart_2 seq=3 ok=yes
QNXRES after_restart round=2 last_seq_before=6 first_seq_after=2 state_reset=yes
QNXRES supervise done
DEMO step3: after the supervisor exits, the name is gone and the OS is still up
ls: /dev/qnxres: No such file or directory
     pid name              
       1 procnto-smp-instr 
   16386 sh                
   16387 slogger2          
   28676 pci-server        
   49157 devc-ser8250      
   57351 ksh               
   77830 fsevmgr           
DEMO_END
```

The host check on that log returned this output.

```text
round 1: kill=ok gone=ok back=ok fresh=ok reset=ok attempts=2
round 2: kill=ok gone=ok back=ok fresh=ok reset=ok attempts=2
seektest: ok
supervise done: yes
PASS
```

That day, `qcc` printed 0 warnings, and three boots passed the host check with `recovered=yes` in both rounds:

- KVM
- TCG
- TCG from a fresh copy of the repository with `scripts/demo.sh`

`tests/test_qnxres_check.py` runs the checker on 8 logs. Two real logs (KVM and TCG) must PASS, and six copies of the KVM log with one or two lines changed must FAIL with the right reason. All 8 pass.

## QNX APIs and files used

```text
src/rmrestart.c                   restart test for any resource manager (runs on QNX)
src/qnxres.c                      reference resource manager, client, supervisor (runs on QNX)
src/qnxres_timeout.c              second resource manager: delayed replies, a pulse timer, a killed waiting client
src/qnxres_waitq.h                wait queue used by qnxres_timeout.c
image/post_start*.custom          boot scripts for the three demos (restart, timeout, rmrestart)
scripts/build.sh                  qcc for the three programs + mkqnximage
scripts/run_qemu.sh               QEMU, 1 CPU, 512 MB, serial log
scripts/demo.sh                   build + boot + check
tools/rmrestart_check.py          host check for rmrestart
tools/qnxres_check.py             host check for the qnxres supervisor
tools/qnxres_timeout_check.py     host check for the qnxres_timeout demo
tests/                            checker tests (14 logs)
evidence/                         serial logs: 2026-11-26 (qnxres), 2026-11-29 (timeout), 2026-12-01 (rmrestart KVM and timeout TCG, both run with scripts/demo.sh from a fresh copy)
docs/codelab.md                   tutorial
```

### src/rmrestart.c

`server_pid()` opens the path (`O_NONBLOCK`, read and then write) and calls `ConnectServerInfo(0, fd, &info)` from `<sys/neutrino.h>`; `info.pid` is the server. The rest is POSIX: `fork`/`execvp`, `kill`, `waitpid(-1, ..., WNOHANG)` to reap launchers that daemonize, `stat`.

### src/qnxres.c

Under `--serve`, `serve()` registers `/dev/qnxres` with `resmgr_attach`, using:

- `iofunc_func_init`
- `iofunc_attr_init`
- `dispatch_create`
- `dispatch_block`
- `dispatch_handler`

The read handler `io_read()` compares the file offset as `off_t` (0 bytes outside the line), replies from its own buffer with `MsgReply` and returns `_RESMGR_NOREPLY`. Each read returns one line, `QNXRES hb seq=N procs=M`, where `seq` counts reads and `procs` counts entries in `/proc`.

### Toolchain and target

- QNX SDP 8.0
- `qcc -Vgcc_ntox86_64 -Wall -Wextra`
- `mkqnximage --type=qemu --arch=x86_64`
- QEMU 6.2.0 on Ubuntu 22.04 under WSL2

The guest reports `QNX qnxdemo 8.0.0 ... x86pc x86_64` from `uname -a` (`evidence/serial_kvm.log`, line `DEMO_BEGIN`).

### src/qnxres_timeout.c

Here a `read` is queued and answered later, by a `write` of `tick`. The server replies to the oldest live client only. A client killed while it waits is dropped in `io_unblock` and gets `EINTR`. A timer delivers a pulse (`pulse_attach` with `MSG_FLAG_ALLOC_PULSE`, then `timer_create`). The 2026-11-29 KVM run shows reader 1 getting `seq=1`, the killed reader 2 and the third reader getting nothing, and `tools/qnxres_timeout_check.py` printing `n_errors: 0` (`evidence/serial_timeout_kvm.log`; codelab sections 5 and 6).

## Limits and licence

Not checked:

- Real hardware (QEMU only)
- More than 3 rounds
- Services that ship with QNX (no results for them are published here; run `rmrestart` on them in your own image)
- Open clients during an `rmrestart` kill (only `qnxres_timeout` tests a client killed while it waits)
- Resource managers that serve several paths: `rmrestart` checks one path per run

No speed or timing figures are published.

This repository uses the MIT license and does not include QNX SDP files. QNX SDP 8.0 is available with a free non-commercial license from myQNX.
