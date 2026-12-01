/* rmrestart.c - restart test for any QNX 8.0 resource manager.
 *
 *   rmrestart [-n ROUNDS] PATH CMD [ARGS...]
 *
 * PATH is a name that a resource manager registers (for example /dev/ptyp0).
 * CMD [ARGS...] starts that resource manager. Each round:
 *
 *   1. open PATH and ask the kernel which process serves it (ConnectServerInfo on the
 *      connection). This finds the server even when CMD forks into the background, and
 *      also when the server was started by the system before rmrestart ran.
 *   2. SIGKILL that process and wait until it is gone from /proc.
 *   3. check that PATH is gone (stat fails with ENOENT).
 *   4. run CMD again and wait until PATH is back.
 *   5. check that a different process now serves PATH and that open(PATH) works.
 *
 * One line per round on stdout, then "RMR done ... result=PASS|FAIL". Exit 0 on PASS, 1 on FAIL,
 * 2 on bad usage. Waits are counted in polls of 50 ms, up to 200 polls; no timings are printed.
 * The server is left running after the last round.
 *
 * Build: qcc -Vgcc_ntox86_64 -Wall -Wextra -o rmrestart rmrestart.c
 * SPDX-License-Identifier: MIT
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <time.h>
#include <unistd.h>
#include <sys/types.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <sys/neutrino.h>

#define POLL_NS   50000000L      /* 50 ms */
#define MAX_POLLS 200

static void nap(void)
{
    struct timespec ts = { 0, POLL_NS };
    nanosleep(&ts, NULL);
}

/* Reap launchers that exited (CMD may fork a daemon and exit). Never blocks. */
static void reap(void)
{
    while (waitpid(-1, NULL, WNOHANG) > 0) { }
}

/* pid of the process that serves path, or -1. The fd is a connection to the server's
 * channel; ConnectServerInfo reports which process owns that channel. */
static pid_t server_pid(const char *path)
{
    int fd = open(path, O_RDONLY | O_NONBLOCK);
    if (fd < 0) fd = open(path, O_WRONLY | O_NONBLOCK);
    if (fd < 0) return -1;
    struct _server_info info;
    pid_t pid = -1;
    if (ConnectServerInfo(0, fd, &info) == fd) pid = info.pid;
    close(fd);
    return pid;
}

static int present(const char *path)
{
    struct stat st;
    return stat(path, &st) == 0;
}

/* polls until path is (want=1) present or (want=0) gone with ENOENT; returns polls used or -1 */
static int wait_path(const char *path, int want)
{
    for (int i = 1; i <= MAX_POLLS; i++) {
        struct stat st;
        int ok = (stat(path, &st) == 0);
        if (want ? ok : (!ok && errno == ENOENT)) return i;
        reap();
        nap();
    }
    return -1;
}

static int wait_dead(pid_t pid)
{
    for (int i = 1; i <= MAX_POLLS; i++) {
        reap();
        if (kill(pid, 0) == -1 && errno == ESRCH) return i;
        nap();
    }
    return -1;
}

static pid_t start(char **cmd)
{
    pid_t pid = fork();
    if (pid == 0) {
        execvp(cmd[0], cmd);
        _exit(127);
    }
    return pid;
}

int main(int argc, char **argv)
{
    int rounds = 2, a = 1;
    if (a + 1 < argc && strcmp(argv[a], "-n") == 0) { rounds = atoi(argv[a + 1]); a += 2; }
    if (argc - a < 2 || rounds < 1 || rounds > 100) {
        fprintf(stderr, "usage: %s [-n ROUNDS] PATH CMD [ARGS...]\n", argv[0]);
        return 2;
    }
    const char *path = argv[a];
    char **cmd = &argv[a + 1];
    setvbuf(stdout, NULL, _IOLBF, 0);

    int fail = 0;
    if (present(path)) {
        printf("RMR begin path=%s rounds=%d start=adopted owner=%d\n", path, rounds, (int)server_pid(path));
    } else {
        pid_t l = start(cmd);
        int polls = (l > 0) ? wait_path(path, 1) : -1;
        printf("RMR begin path=%s rounds=%d start=%s polls=%d\n", path, rounds, polls > 0 ? "launched" : "fail", polls);
        if (polls < 0) { printf("RMR done path=%s rounds=0 result=FAIL\n", path); return 1; }
    }

    for (int r = 1; r <= rounds; r++) {
        pid_t owner = server_pid(path);
        int kill_rc = (owner > 0) ? kill(owner, SIGKILL) : -1;
        int dead  = (kill_rc == 0) ? wait_dead(owner) : -1;
        int gone  = (dead > 0) ? wait_path(path, 0) : -1;
        pid_t l   = (gone > 0) ? start(cmd) : -1;
        int back  = (l > 0) ? wait_path(path, 1) : -1;
        pid_t now = (back > 0) ? server_pid(path) : -1;
        int fresh = (now > 0 && now != owner);
        int ok = owner > 0 && kill_rc == 0 && dead > 0 && gone > 0 && back > 0 && fresh;
        printf("RMR round=%d path=%s owner=%d kill_rc=%d dead=%s gone=%s back=%s back_polls=%d new_owner=%d open=%s\n",
               r, path, (int)owner, kill_rc, dead > 0 ? "yes" : "no", gone > 0 ? "yes" : "no",
               back > 0 ? "yes" : "no", back, (int)now, fresh ? "ok" : "fail");
        if (!ok) { fail = 1; break; }
    }
    reap();
    printf("RMR done path=%s rounds=%d result=%s\n", path, rounds, fail ? "FAIL" : "PASS");
    return fail;
}
