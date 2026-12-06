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
