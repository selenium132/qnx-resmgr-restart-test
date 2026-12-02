/* qnxmon_pulse: a heartbeat driven by a QNX timer pulse.
 * ChannelCreate + ConnectAttach make a channel to itself, timer_create with
 * SIGEV_PULSE_INIT delivers one pulse every INTERVAL seconds to that channel, and
 * MsgReceive returns rcvid 0 for a pulse. On each pulse it walks /proc (procfs
 * DCMD_PROC_INFO and DCMD_PROC_MAPDEBUG_BASE) and prints to stdout (the serial console):
 *   QNXMON hb seq=<n> procs=<count>
 *   QNXMON proc pid=<pid> name=<basename> threads=<n>
 * After BEATS heartbeats it prints "QNXMON done" and exits.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <dirent.h>
#include <ctype.h>
#include <devctl.h>
#include <sys/procfs.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>

#define PULSE_CODE (_PULSE_CODE_MINAVAIL + 1)

#define INTERVAL 2
#define BEATS    3

static const char *base(const char *p)
{
    const char *s = strrchr(p, '/');
    return s ? s + 1 : p;
}

static int is_pid(const char *s)
{
    if (!*s) return 0;
    for (; *s; s++) if (!isdigit((unsigned char)*s)) return 0;
    return 1;
}

static int one_proc(const char *pidstr)
{
    char path[64];
    snprintf(path, sizeof path, "/proc/%s/as", pidstr);
    int fd = open(path, O_RDONLY);
    if (fd < 0) return 0;

    procfs_info info;
    struct { procfs_debuginfo i; char buf[_POSIX_PATH_MAX]; } dbg;
    int ok = 0;
    if (devctl(fd, DCMD_PROC_INFO, &info, sizeof info, NULL) == 0 &&
        devctl(fd, DCMD_PROC_MAPDEBUG_BASE, &dbg, sizeof dbg, NULL) == 0) {
        printf("QNXMON proc pid=%d name=%s threads=%d\n",
               (int)info.pid, base(dbg.i.path), (int)info.num_threads);
        ok = 1;
    }
    close(fd);
    return ok;
}

static int walk(void)
{
    DIR *d = opendir("/proc");
    int n = 0;
    if (d) {
        struct dirent *e;
        while ((e = readdir(d)) != NULL)
            if (is_pid(e->d_name)) n += one_proc(e->d_name);
        closedir(d);
    }
    return n;
}

int main(void)
{
    int chid = ChannelCreate(0);
    if (chid == -1) { perror("ChannelCreate"); return 1; }
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) { perror("ConnectAttach"); return 1; }

    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, SIGEV_PULSE_PRIO_INHERIT, PULSE_CODE, 0);
    timer_t tid;
    if (timer_create(CLOCK_MONOTONIC, &ev, &tid) == -1) { perror("timer_create"); return 1; }
    struct itimerspec its = { {INTERVAL, 0}, {INTERVAL, 0} };
    if (timer_settime(tid, 0, &its, NULL) == -1) { perror("timer_settime"); return 1; }

    for (int seq = 1; seq <= BEATS; ) {
        struct _pulse p;
        int rcvid = MsgReceive(chid, &p, sizeof p, NULL);
        if (rcvid != 0 || p.code != PULSE_CODE) continue;   /* pulses return rcvid 0 */
        printf("QNXMON hb seq=%d procs=%d\n", seq, walk());
        fflush(stdout);
        seq++;
    }
    timer_delete(tid);
    printf("QNXMON done\n");
    return 0;
}
