# Kill and restart a QNX 8.0 resource manager in QEMU

## What you build

One C file of about 200 lines contains a QNX 8.0 resource manager serving `/dev/qnxres` and a supervisor process. The supervisor starts the server by calling `fork` and `execl` on itself with `--serve`, then waits until a read works. In each of 2 rounds, it:

1. Reads `/dev/qnxres` 3 times.
2. Kills the server with `SIGKILL` and calls `waitpid`.
3. Tries one read, which must fail.
4. Starts a new server and polls until a read works.
5. Reads twice more, checks that `seq` goes up by 1, and compares the counter before and after to verify the new process starts again from the beginning.

On the host, `tools/qnxres_check.py` reads `serial.log`. It prints one line per round with `kill`, `gone`, `back`, `fresh`, and `reset`, followed by `PASS` (exit code 0) or `FAIL` (exit code 1).

Sections 5 and 6 add a resource manager that answers reads later. Section 7 runs the same kill-and-restart test on any resource manager, including one that it did not start. Section 8 lists every fault the logs cover, with a count to check for each.

## Before you start

- An x86_64 Linux host; the build and test ran on Ubuntu 22.04 under WSL2
- QNX SDP 8.0 with a free non-commercial license from myQNX
- QEMU (version 6.2.0 used here)
- Python 3 for the host check

QNX SDP 8.0 does not run on macOS.

Get the code and check the tools in the shell you will build from:

```sh
git clone <URL of this repository>   # the link is on the Devpost page
cd qnx-resmgr-restart-test
source <SDP 8.0>/qnxsdp-env.sh
command -v qcc mkqnximage qemu-system-x86_64   # three paths
ls -l /dev/kvm                                   # missing: use tcg instead of kvm below
```

## 1. The resource manager

Save the source as `src/qnxres.c`.

```c
/* qnxres.c - a QNX 8.0 resource manager (/dev/qnxres) and a supervisor that kills and restarts it.
 *
 *   qnxres --serve       resource manager only: resmgr_attach + iofunc + dispatch, runs until killed
 *   qnxres --client      wait until /dev/qnxres is readable, read it 3 times, print the lines
 *   qnxres --seektest    lseek past the end (also offsets above 2^31 and 2^32) and check read() returns 0
 *   qnxres --supervise   fork+exec "--serve", read it, SIGKILL it, check that the name is gone,
 *                        restart it, count read attempts until it answers again, read twice more.
 *                        Two rounds. Prints success/failure and counts only, no timings.
 *
 * Build: qcc -Vgcc_ntox86_64 -Wall -Wextra -o qnxres qnxres.c
 * SPDX-License-Identifier: MIT
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <unistd.h>
#include <dirent.h>
#include <ctype.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <sys/iofunc.h>
#include <sys/dispatch.h>

#define DEVNAME "/dev/qnxres"
#define MAX_POLLS 100            /* 100 x 100 ms per wait */

static resmgr_connect_funcs_t connect_funcs;
static resmgr_io_funcs_t      io_funcs;
static iofunc_attr_t          attr;
static int                    seq_no;

static int count_procs(void)
{
    int n = 0;
    DIR *d = opendir("/proc");
    if (d) {
        struct dirent *e;
        while ((e = readdir(d)) != NULL) {
            const char *s = e->d_name;
            int ok = (*s != '\0');
            for (; *s; s++) if (!isdigit((unsigned char)*s)) { ok = 0; break; }
            n += ok;
        }
        closedir(d);
    }
    return n;
}

static int io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_read_verify(ctp, msg, ocb, NULL);
    if (status != EOK) return status;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;

    if (ocb->offset == 0 && seq_no < 2147483647) seq_no++;   /* no signed overflow */
    char buf[64];
    int n = snprintf(buf, sizeof buf, "QNXRES hb seq=%d procs=%d\n", seq_no, count_procs());
    if (n < 0) n = 0;
    if (n > (int)sizeof buf - 1) n = (int)sizeof buf - 1;      /* snprintf returns the untruncated length */

    /* Compare the offset as off_t: a client can lseek() anywhere, and casting a large
     * offset to int would wrap and point the reply outside buf. Outside [0, n] -> 0 bytes. */
    off_t off = ocb->offset;
    size_t nbytes = 0;
    if (off >= 0 && off < (off_t)n) nbytes = (size_t)((off_t)n - off);
    if (nbytes > (size_t)msg->i.nbytes) nbytes = (size_t)msg->i.nbytes;

    if (nbytes > 0) {
        /* reply from the handler's own buffer with MsgReply before buf goes out of scope */
        MsgReply(ctp->rcvid, (long)nbytes, buf + off, nbytes);
        ocb->offset = off + (off_t)nbytes;
        return _RESMGR_NOREPLY;
    }
    _IO_SET_READ_NBYTES(ctp, 0);
    return _RESMGR_NPARTS(0);
}

static int serve(void)
{
    dispatch_t *dpp = dispatch_create();
    if (!dpp) { perror("dispatch_create"); return 1; }
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.read = io_read;
    iofunc_attr_init(&attr, S_IFCHR | 0666, NULL, NULL);
    resmgr_attr_t rattr;
    memset(&rattr, 0, sizeof rattr);
    if (resmgr_attach(dpp, &rattr, DEVNAME, _FTYPE_ANY, 0, &connect_funcs, &io_funcs, &attr) == -1) {
        perror("resmgr_attach");
        return 1;
    }
    dispatch_context_t *ctp = dispatch_context_alloc(dpp);
    if (!ctp) { perror("dispatch_context_alloc"); return 1; }
    printf("QNXRES server attached %s\n", DEVNAME);
    fflush(stdout);
    for (;;) {
        ctp = dispatch_block(ctp);
        if (!ctp) { perror("dispatch_block"); return 1; }
        dispatch_handler(ctp);
    }
}

/* one open+read; returns bytes read (>0 ok) or -1; line gets the text */
static ssize_t read_once(char *line, size_t cap)
{
    int fd = open(DEVNAME, O_RDONLY);
    if (fd < 0) return -1;
    ssize_t n = read(fd, line, cap - 1);
    close(fd);
    if (n <= 0) return -1;
    line[n] = '\0';
    return n;
}

/* poll until readable; returns number of attempts used, 0 if never readable */
static int wait_readable(void)
{
    char line[96];
    for (int i = 1; i <= MAX_POLLS; i++) {
        if (read_once(line, sizeof line) > 0) return i;
        usleep(100000);
    }
    return 0;
}

static int client(void)
{
    if (wait_readable() == 0) { fprintf(stderr, "QNXRES client: %s never readable\n", DEVNAME); return 1; }
    for (int beat = 0; beat < 3; beat++) {
        char line[96];
        if (read_once(line, sizeof line) < 0) { fprintf(stderr, "QNXRES client: read failed\n"); return 1; }
        fputs(line, stdout);
        fflush(stdout);
        sleep(1);
    }
    printf("QNXRES client done\n");
    return 0;
}

/* --seektest: lseek to offsets past the line (including ones that wrap when cast to int)
 * and check that read() returns 0 bytes instead of data from outside the reply buffer. */
static int seektest(void)
{
    if (wait_readable() == 0) { printf("QNXRES seektest start=fail\n"); return 1; }
    static const off_t offs[] = { 64, 4096, (off_t)1 << 31, ((off_t)1 << 32) + 1, ((off_t)1 << 40) };
    int bad = 0;
    for (size_t i = 0; i < sizeof offs / sizeof offs[0]; i++) {
        int fd = open(DEVNAME, O_RDONLY);
        if (fd < 0) { bad++; continue; }
        char tmp[128];
        off_t pos = lseek(fd, offs[i], SEEK_SET);
        ssize_t r = read(fd, tmp, sizeof tmp);
        close(fd);
        printf("QNXRES seektest offset=%lld lseek=%s read=%zd\n", (long long)offs[i], pos == offs[i] ? "set" : "refused", r);
        if (r > 0) bad++;
    }
    printf("QNXRES seektest done ok=%s\n", bad ? "no" : "yes");
    fflush(stdout);
    return bad ? 1 : 0;
}

static pid_t start_server(const char *self)
{
    pid_t pid = fork();
    if (pid == 0) {
        execl(self, self, "--serve", (char *)NULL);
        _exit(127);
    }
    return pid;
}

static int supervise(const char *self)
{
    pid_t pid = start_server(self);
    if (pid < 0) { perror("fork"); return 1; }
    if (wait_readable() == 0) { printf("QNXRES supervise start=fail\n"); kill(pid, SIGKILL); waitpid(pid, NULL, 0); return 1; }
    printf("QNXRES supervise start=ok\n");
    int rc = 0;
    for (int round = 1; round <= 2; round++) {
        char line[96];
        line[0] = '\0';                                      
        int beats_ok = 0;
        for (int beat = 0; beat < 3; beat++) {
            if (read_once(line, sizeof line) < 0) { rc = 1; break; }
            beats_ok++;
            fputs(line, stdout);
        }
        int last = 0;
        if (beats_ok > 0) sscanf(line, "QNXRES hb seq=%d", &last);             /* last counter before the kill */
        int krc = kill(pid, SIGKILL);
        int wrc = (waitpid(pid, NULL, 0) == pid) ? 0 : -1;
        printf("QNXRES round=%d killed kill_rc=%d waitpid_rc=%d\n", round, krc, wrc);
        int dead = (read_once(line, sizeof line) < 0);       /* name should be gone */
        printf("QNXRES round=%d read_after_kill_failed=%s\n", round, dead ? "yes" : "no");
        pid = start_server(self);
        if (pid < 0) { perror("fork"); return 1; }
        int attempts = wait_readable();
        printf("QNXRES inject round=%d killed=yes read_failed_after_kill=%s restarted=yes recovered=%s attempts=%d\n",
               round, dead ? "yes" : "no", attempts ? "yes" : "no", attempts);
        int first = 0, second = 0;
        if (attempts && read_once(line, sizeof line) > 0) sscanf(line, "QNXRES hb seq=%d", &first);
        printf("QNXRES round=%d read_after_restart_1 seq=%d\n", round, first);
        if (attempts && read_once(line, sizeof line) > 0) sscanf(line, "QNXRES hb seq=%d", &second);
        printf("QNXRES round=%d read_after_restart_2 seq=%d ok=%s\n", round, second, (second == first + 1 && first > 0) ? "yes" : "no");
        printf("QNXRES after_restart round=%d last_seq_before=%d first_seq_after=%d state_reset=%s\n", round, last, first, (first > 0 && first < last) ? "yes" : "no");
        fflush(stdout);
        if (krc != 0 || wrc != 0 || !dead || first <= 0 || second != first + 1 || first >= last) rc = 1;
        if (!attempts) rc = 1;
    }
    kill(pid, SIGKILL);
    waitpid(pid, NULL, 0);
    printf("QNXRES supervise %s\n", rc ? "FAIL" : "done");
    return rc;
}

int main(int argc, char **argv)
{
    if (argc > 1 && strcmp(argv[1], "--serve") == 0) return serve();
    if (argc > 1 && strcmp(argv[1], "--client") == 0) return client();
    if (argc > 1 && strcmp(argv[1], "--seektest") == 0) return seektest();
    if (argc > 1 && strcmp(argv[1], "--supervise") == 0) return supervise(argv[0]);
    fprintf(stderr, "usage: %s --serve | --client | --seektest | --supervise\n", argv[0]);
    return 2;
}
```

### Setup calls

1. `dispatch_create` creates the dispatch handle.
2. `iofunc_func_init` fills `connect_funcs` and `io_funcs`; only `io_funcs.read = io_read` is replaced.
3. `iofunc_attr_init` sets up `attr`.
4. `resmgr_attach` attaches `/dev/qnxres`.

`serve` then loops on `dispatch_block` and `dispatch_handler`.

### Read handler with MsgReply

`io_read` calls `iofunc_read_verify`, builds one line (`QNXRES hb seq=N procs=M`) in the local buffer `buf`, sends it with `MsgReply`, and returns `_RESMGR_NOREPLY`. It compares the file offset as `off_t`: a client can `lseek` anywhere, and an offset cast to `int` would wrap and point the reply outside `buf`. Outside the line, `io_read` returns 0 bytes. If the handler pointed the reply at `buf` with `SETIOV` and returned, the local buffer would be gone after the return; `MsgReply` delivers the line before `buf` goes out of scope.

### Separate client process

Run the client in a separate process from the server. Per the [QNX `resmgr_attach` reference](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/r/resmgr_attach.html), requests from the same process are not resolved to a resource manager unless `_RESMGR_FLAG_SELF` is set; calling `open` on `/dev/qnxres` from the process that called `resmgr_attach` fails with `ENOENT`.

### Supervisor loop

`supervise` forks and calls `execl` on itself with `--serve`, waits until a read works, and runs two rounds:

1. Reads `/dev/qnxres` three times and records the last `seq` value.
2. Stops the server with `kill(pid, SIGKILL)` and reaps it with `waitpid`.
3. Tries one read; it must fail once the path name is gone.
4. Starts a new `--serve` process and polls up to 100 times until a read works (`attempts` is the poll count).
5. Reads twice more and checks that `seq` goes up by 1.
6. Compares the counter before and after the restart to confirm the new process starts again from the beginning.

If a check in steps 2 to 5 fails, the last line is `QNXRES supervise FAIL` and the exit code is 1.

## 2. Build the binary and the image

Load the SDP 8.0 environment and compile the binary; `qcc` prints 0 warnings.

```sh
source <SDP 8.0>/qnxsdp-env.sh
mkdir -p build
qcc -Vgcc_ntox86_64 -Wall -Wextra -o build/qnxres src/qnxres.c
```

Create the QEMU disk image with `mkqnximage`.

```sh
mkdir -p build/img && cd build/img
mkqnximage --type=qemu --arch=x86_64 --hostname=qnxdemo --ssh-ident=none --noprompt
echo "[uid=0 gid=0 perms=755] /qnxres=$PWD/../qnxres" > local/snippets/data_files.custom
cp ../../image/post_start.custom local/snippets/post_start.custom
mkqnximage --type=qemu --arch=x86_64 --hostname=qnxdemo --ssh-ident=none --build
cd ../..
```

`local/snippets/data_files.custom` adds the binary to the image with one line. `local/snippets/post_start.custom` holds the commands that run at boot, copied from `image/post_start.custom`:

```sh
echo "DEMO_BEGIN uname: $(uname -a)"
echo "DEMO step1: start the resource manager and read /dev/qnxres from a client"
/data/qnxres --serve &
/data/qnxres --client
/data/qnxres --seektest
slay -f qnxres
echo "DEMO step2: supervisor kills the server twice and restarts it"
/data/qnxres --supervise
echo "DEMO step3: after the supervisor exits, the name is gone and the OS is still up"
ls /dev/qnxres
pidin -F "%a %N" | head -n 8
echo DEMO_END
shutdown
```

Use `scripts/build.sh` to run both steps together.

## 3. Boot it in QEMU

Start the guest with KVM if the host has it, or fall back to `-accel tcg -cpu max`.

```sh
scripts/run_qemu.sh kvm     # or: scripts/run_qemu.sh tcg
```

The script launches QEMU with 1 CPU and 512 MB, passing `-no-reboot` so QEMU exits when the guest runs `shutdown`. Serial console output appears on the terminal and is copied to `build/serial.log`. Run it from the repository root.

Ignore these messages during boot; they do not affect the result:

- `tabrm: failed to initialize command handler`
- `Unable to access /dev/tpmrm0`
- `/usr/libexec/sshd-auth does not exist or is not executable`

### Reading the console log

These lines come from a QNX 8.0 KVM run, kept as `evidence/serial_kvm.log`. The heartbeat lines (`QNXRES hb ...`) and the process list after step 3 are left out. Your run prints its own lines in this order; the `attempts` counts can differ.

```text
DEMO_BEGIN uname: QNX qnxdemo 8.0.0 2026/06/05-16:26:03EDT x86pc x86_64
DEMO step1: start the resource manager and read /dev/qnxres from a client
QNXRES server attached /dev/qnxres
QNXRES client done
QNXRES seektest offset=64 lseek=set read=0
QNXRES seektest offset=4096 lseek=set read=0
QNXRES seektest offset=2147483648 lseek=set read=0
QNXRES seektest offset=4294967297 lseek=set read=0
QNXRES seektest offset=1099511627776 lseek=set read=0
QNXRES seektest done ok=yes
DEMO step2: supervisor kills the server twice and restarts it
QNXRES server attached /dev/qnxres
QNXRES supervise start=ok
QNXRES round=1 killed kill_rc=0 waitpid_rc=0
QNXRES round=1 read_after_kill_failed=yes
QNXRES server attached /dev/qnxres
QNXRES inject round=1 killed=yes read_failed_after_kill=yes restarted=yes recovered=yes attempts=2
QNXRES round=1 read_after_restart_1 seq=2
QNXRES round=1 read_after_restart_2 seq=3 ok=yes
QNXRES after_restart round=1 last_seq_before=4 first_seq_after=2 state_reset=yes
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
DEMO_END
```

1. In `step1`, confirm that `/dev/qnxres` attaches, that the client finishes, and that every `seektest` line shows `read=0`.
2. Check both rounds in `step2` for `kill_rc=0`, `waitpid_rc=0`, and `read_after_kill_failed=yes`. Once the server reattaches, verify `restarted=yes`, `recovered=yes`, and `state_reset=yes` as `seq` resets.
3. Look at `step3` after the last kill: `ls /dev/qnxres` prints `No such file or directory`, and the boot script goes on to list the processes, so the OS is still up.

## 4. Check it on the host

Run `qnxres_check.py` on the serial log. This step needs only Python 3, so you can try it before installing QNX: `evidence/serial_kvm.log` is a log from a QNX 8.0 KVM run kept in this repository. On it the script prints:

```text
$ python3 tools/qnxres_check.py evidence/serial_kvm.log
round 1: kill=ok gone=ok back=ok fresh=ok reset=ok attempts=2
round 2: kill=ok gone=ok back=ok fresh=ok reset=ok attempts=2
seektest: ok
supervise done: yes
PASS
```

Verify that each round line shows `ok` for:

- `kill`
- `gone`
- `back`
- `fresh`
- `reset`

After the round lines, the script prints `PASS` (exit code `0`) or `FAIL` (exit code `1`).

### Run all steps at once

```sh
scripts/demo.sh kvm     # build + boot + check in one command (demo "restart")
```

## 5. Delayed replies

`src/qnxres_timeout.c` is a second resource manager. A `read` is not answered at once: the handler queues the client and returns `_RESMGR_NOREPLY`. `write("tick")` replies to the oldest queued client only.

```sh
scripts/demo.sh tcg timeout   # builds all five programs, boots the timeout image, runs tools/qnxres_timeout_check.py
```

`image/post_start_timeout.custom` starts three `cat /dev/qnxres` readers one second apart, then runs `echo tick > /dev/qnxres` once. The lines below are from a run with `kvm` in place of `tcg` (`scripts/demo.sh kvm timeout`; log `evidence/serial_timeout_kvm.log`, the pulse lines left out):

```text
QRT blocked: three readers waiting
QRT killed reader2 rc=0
QRT tick1 rc=0
QRT reader1 got: [QNXRES tick seq=1]
QRT reader3 exit=1 got: []
```

The timer is a pulse: `pulse_attach` with `MSG_FLAG_ALLOC_PULSE`, then `timer_create` with `SIGEV_PULSE_INIT` using the code that `pulse_attach` returned. Each pulse prints a `QRT pulse` line. An earlier build passed a fixed code instead of the returned one, and no pulse reached the handler.

What to check: the third reader ends with `exit=1 got: []`.

## 6. A client that is killed while waiting

In the same run, the second reader is stopped with `kill -9` while it waits. Check that `kill` returns 0 and that the reader's output is empty (`QRT reader2 got: []`). The server handles `_IO_UNBLOCK` in `io_unblock`, drops that client and replies with `MsgError(EINTR)`.

The `waiting` field in the pulse lines should drop by one after the kill, and the check script should report no errors.

## 7. Test any resource manager with rmrestart

`supervise()` in `src/qnxres.c` knows its own server: it started it, so it has the pid. To test a driver you did not start, for example one the system launched at boot, you first need the process behind a path. On QNX every open path is a connection to a server channel, and the kernel can tell you who owns it:

```c
int fd = open(path, O_RDONLY | O_NONBLOCK);
if (fd < 0)
    return -1;                       /* nothing serves path (errno is ENOENT) */
struct _server_info info;
if (ConnectServerInfo(0, fd, &info) == fd)
    pid = info.pid;                  /* the process that serves path */
close(fd);
```

`src/rmrestart.c` is built around this call. `rmrestart [-n ROUNDS] PATH CMD [ARGS...]` finds the server of `PATH`, kills it with `SIGKILL`, waits until the pid is gone, checks that `stat(PATH)` fails with `ENOENT`, runs `CMD`, waits until `PATH` is back, and checks that a different pid serves it now. If `CMD` forks into the background, the launcher is reaped and the new server is still found through the path.

Build it with the other programs and boot the image that runs `image/post_start_rmrestart.custom`:

```sh
scripts/demo.sh kvm rmrestart
```

The boot script runs `rmrestart` on the two resource managers from this codelab, then on a server it did not start: the boot script starts `qnxres --serve` in the background, and `rmrestart` restarts it with a launcher that puts the new server in the background and exits, as many drivers do. That run's first line says `start=adopted`. The output of a KVM run (`evidence/serial_rmrestart_kvm.log`):

```text
RMR begin path=/dev/qnxres rounds=3 start=launched polls=2
RMR round=1 path=/dev/qnxres owner=294931 kill_rc=0 dead=yes gone=yes back=yes back_polls=2 new_owner=303123 open=ok
RMR round=2 path=/dev/qnxres owner=303123 kill_rc=0 dead=yes gone=yes back=yes back_polls=2 new_owner=311315 open=ok
RMR round=3 path=/dev/qnxres owner=311315 kill_rc=0 dead=yes gone=yes back=yes back_polls=2 new_owner=319507 open=ok
RMR done path=/dev/qnxres rounds=3 result=PASS
RMR begin path=/dev/qnxres rounds=2 start=launched polls=2
RMR round=1 path=/dev/qnxres owner=344083 kill_rc=0 dead=yes gone=yes back=yes back_polls=3 new_owner=352275 open=ok
RMR round=2 path=/dev/qnxres owner=352275 kill_rc=0 dead=yes gone=yes back=yes back_polls=2 new_owner=360467 open=ok
RMR done path=/dev/qnxres rounds=2 result=PASS
RMR begin path=/dev/qnxres rounds=2 start=adopted owner=380946
RMR round=1 path=/dev/qnxres owner=380946 kill_rc=0 dead=yes gone=yes back=yes back_polls=2 new_owner=462868 open=ok
RMR round=2 path=/dev/qnxres owner=462868 kill_rc=0 dead=yes gone=yes back=yes back_polls=2 new_owner=479252 open=ok
RMR done path=/dev/qnxres rounds=2 result=PASS
RMR begin path=/dev/rmr_never rounds=1 start=fail polls=-1
RMR done path=/dev/rmr_never rounds=0 result=FAIL
```

(From a QNX 8.0 KVM run, `evidence/serial_rmrestart_kvm.log`: the `QNXRES` and `QRT` lines are left out, and the log also holds the timeout server case.)

The last two `RMR` lines are a negative control: `sleep 30` never registers `/dev/rmr_never`, so the run must fail.

On the host, name the path that must pass and the one that must fail:

```sh
python3 tools/rmrestart_check.py build/serial.log --need /dev/qnxres --expect-fail /dev/rmr_never
```

On `evidence/serial_rmrestart_kvm.log` it prints:

```text
/dev/qnxres: start=launched rounds=3/3 ok
/dev/qnxres: start=launched rounds=2/2 ok
/dev/qnxres: start=adopted rounds=2/2 ok
/dev/rmr_never: start=fail rounds=0/1 failed as expected
PASS
```

To add your driver, put one line in the boot script, such as `/data/rmrestart -n 3 /dev/mydev /data/mydriver`, and add `--need /dev/mydev` to the check. If the system starts the driver at boot, copy its command line from `pidin -F '%A'`.

### Watching the run with timer pulses

`src/qnxmon_pulse.c` is a heartbeat that uses the same pulse mechanism as section 5, from the client side: `ChannelCreate`, `ConnectAttach` to its own channel, `timer_create` with `SIGEV_PULSE_INIT`, then `MsgReceive` in a loop. A pulse comes back with rcvid 0. Each pulse prints `QNXMON hb seq=N` and walks `/proc`.

```sh
scripts/demo.sh kvm pulse
```

`image/post_start_pulse.custom` starts it in the background, then runs `rmrestart -n 2 /dev/qnxres /data/qnxres --serve`, and puts the guest's clock time (`date +%H:%M:%S`, one second resolution) in front of each line. Both run in one guest. The heartbeat does not decide the result; `rmrestart` does.

## 8. Faults and load: what the server does, in counts

This chapter puts the three runs from sections 5 to 7 side by side. Each row is one injected fault, what the log shows, and what to check in your own `build/serial.log`. The runs use QEMU with 1 CPU and 512 MB (`scripts/run_qemu.sh`). The expected values come from the boot scripts (how many readers, rounds and cases they start), not from a published run.

| Fault or load | Command | What the log shows | What to check |
|---|---|---|---|
| 3 clients wait on one `read` (load) | `scripts/demo.sh tcg timeout` | `QRT blocked: three readers waiting` | `waiting` rises to 3, one per reader |
| 1 waiting client killed with `kill -9` | same run | `QRT killed reader2 rc=0`, then `QRT reader2 got: []` | `waiting` falls from 3 to 2 and stays 2 |
| One `tick` while 2 clients wait | same run | `QRT reader1 got: [QNXRES tick seq=1]` | 1 reader served, `reader3 exit=1 got: []` |
| Timer code passed wrong | earlier build, fixed code | no pulse arrives | no `QRT pulse ticks` lines; with the fixed code, one per pulse |
| Server killed with `SIGKILL` | `scripts/demo.sh kvm rmrestart` | `RMR round=N ... dead=yes gone=yes back=yes` | 3 cases, 3+2+2 rounds, a new pid in each round, 3 `result=PASS` |
| Path no server will ever register | same run | `RMR done path=/dev/rmr_never rounds=0 result=FAIL` | 0 rounds (the control must fail) |
| Restart, then a heartbeat in the same guest | `scripts/demo.sh kvm pulse` | `RMR ... result=PASS` and `QNXMON hb seq=1..3` | 2 rounds (`-n 2`) and 3 heartbeats (`BEATS` is 3) |
| A periodic task during restarts | `scripts/demo.sh kvm tick` | `QNXTICK done beats=1000 late=N` after each phase | 4 runs; `rmrestart_check.py --tick` lists `late` per run (counts not published, see the README) |

### How to read the rows

**Load.** Three `cat /dev/qnxres` processes block in `read`. The server stores each one and returns `_RESMGR_NOREPLY`, so the clients stay blocked in `MsgSend` and the server keeps receiving. The `waiting` field in the pulse lines is the length of that queue.

**Client fault.** `kill -9` on a blocked client makes the kernel send `_IO_UNBLOCK` to the server. `io_unblock` removes the client and calls `MsgError(EINTR)`. The queue shrinks by one, which is the only change in the `waiting` column. The next `tick` goes to the oldest client that is still queued, so the killed client is skipped.

**Server fault.** `rmrestart` reads the owner pid with `ConnectServerInfo`, kills it, and requires three things before it counts a round: the pid is gone, `stat(PATH)` fails with `ENOENT`, and a different pid serves the path again. `new_owner` must differ from `owner` in every round.

**Control.** The `/dev/rmr_never` line is there so that `PASS` means something. A harness that cannot fail would report PASS for any driver.

### Run it and compare

```sh
scripts/demo.sh tcg timeout
grep -c 'QRT pulse ticks' build/serial.log           # one line per timer pulse, more than 0
grep 'QRT reader' build/serial.log                   # reader1 got seq=1, reader2 and reader3 got []
scripts/demo.sh kvm rmrestart
grep -c 'result=PASS' build/serial.log               # 3, one per case that must pass
grep 'rmr_never' build/serial.log                    # result=FAIL
```

If a count differs, read the lines around it before changing code.

### Not measured

The chapter publishes no numbers measured on QNX: no times or delays from a run. The QNX SDP 8.0 non-commercial license (section 4.4(i)) does not allow publishing the results of a performance or functional evaluation of the software without approval, and QEMU would not describe QNX on hardware anyway.

### What a failure looks like

`rmrestart_check.py` prints one line per `RMR begin`. If a round is missing, the line names it and the last line is `FAIL` (exit code 1). This is the check run on `evidence/serial_rmrestart_kvm.log` with round 2 of the adopted case deleted by hand (the log is a real run; the deletion is the only change):

```text
/dev/qnxres: start=launched rounds=3/3 ok
/dev/qnxres: start=launched rounds=2/2 ok
/dev/qnxres: start=adopted rounds=1/2 rounds missing: [2]
/dev/rmr_never: start=fail rounds=0/1 failed as expected
FAIL
```

### Naming the failed step

When a round fails, `rmrestart` stops at that step and prints `no` for every later field. `tools/rmrestart_triage.py` reports only the first failed step. `scripts/demo.sh kvm faults` runs `rmrestart` on three broken set-ups and checks that triage names each one:

```sh
scripts/demo.sh kvm faults
python3 tools/rmrestart_triage.py build/serial.log --match-injected
```

On the log from a QNX 8.0 KVM run (`evidence/serial_faults_kvm.log`):

```text
run 1 /dev/qnxres start=launched: ok
run 2 /dev/qnxres start=adopted: name_not_gone round 1 (log line 15)
run 3 /dev/qnxres start=adopted: not_back round 1 (log line 20)
run 4 /dev/qnxres start=adopted: kill_failed round 1 (log line 25)
PASS: every injected fault named, every other run ok
```

(Each failed run is followed by `seen`, `check` and `injected` lines, left out here.) Run 2 starts `qnxres` twice, so the path stays after one owner is killed. Run 3 restarts with `true`, which registers nothing. Run 4 runs `rmrestart` as uid 100 against a server owned by root, so `kill` fails.

Asking the control to pass (`--need /dev/rmr_never`) also fails, with `no 'result=PASS' line; rounds missing: [1]`. A log that cannot be opened gives `cannot read log: ...` and exit code 2.

## Troubleshooting

- `qcc not found: run 'source <SDP>/qnxsdp-env.sh' first` (exit code 3 from `scripts/build.sh`): source the script in the same shell that runs `demo.sh`.
- `unknown demo: ...` (exit code 2): the second argument must be `restart`, `timeout`, `rmrestart`, `pulse`, `faults`, `tick` or `client`.
- QEMU fails with `-enable-kvm`, or `/dev/kvm` does not exist: use `tcg`.
- `build/serial.log` stops early and `qemu exit 124` is printed: `timeout 420` in `scripts/run_qemu.sh` stopped QEMU before the guest finished. TCG is slower than KVM; raise the number if your host needs more time.
- To stop a run by hand, press Ctrl-C. `run_qemu.sh` starts QEMU with `-monitor none` and `signal=off`, so Ctrl-A X does nothing; `timeout` still ends it after 420 seconds.
- `RMR begin ... start=fail`: the command given to `rmrestart` never registered the path. Run the command by hand in the guest and check `ls /dev` before adding it to the boot script.
