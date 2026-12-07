/* qnxtick.c - a periodic task that runs while rmrestart kills and restarts a driver.
 *
 *   qnxtick PERIOD_MS COUNT PRIO
 *
 * The calling thread switches to SCHED_FIFO at priority PRIO. A timer delivers one pulse
 * every PERIOD_MS to a channel of this process (timer_create with SIGEV_PULSE_INIT, the
 * pulse sent at PRIO), and the thread waits for it with MsgReceive. A beat is late when
 * more than two periods passed since the previous beat on CLOCK_MONOTONIC, that is, at
 * least one period was skipped. It prints:
 *   QNXTICK begin period_ms=<p> count=<n> prio=<prio>
 *   QNXTICK seq=<k> late=<late so far>          (every 200 beats)
 *   QNXTICK done beats=<n> late=<late>
 * No durations are printed. Exit 0 when late is 0, 1 otherwise, 2 on bad usage or setup.
 *
 * Build: qcc -Vgcc_ntox86_64 -Wall -Wextra -o qnxtick qnxtick.c
 * SPDX-License-Identifier: MIT
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>

#define PULSE_CODE (_PULSE_CODE_MINAVAIL + 2)
#define REPORT_EVERY 200

static long long now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

int main(int argc, char **argv)
{
    if (argc != 4) {
        fprintf(stderr, "usage: qnxtick PERIOD_MS COUNT PRIO\n");
        return 2;
    }
    long period_ms = strtol(argv[1], NULL, 10);
    long count = strtol(argv[2], NULL, 10);
    int prio = (int)strtol(argv[3], NULL, 10);
    if (period_ms < 1 || period_ms > 1000 || count < 1 || prio < 1 || prio > 63) {
        fprintf(stderr, "qnxtick: PERIOD_MS 1..1000, COUNT >= 1, PRIO 1..63\n");
        return 2;
    }

    struct sched_param sp;
    memset(&sp, 0, sizeof sp);
    sp.sched_priority = prio;
    int err = pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
    if (err != 0) { fprintf(stderr, "pthread_setschedparam: %s\n", strerror(err)); return 2; }

    int chid = ChannelCreate(0);
    if (chid == -1) { perror("ChannelCreate"); return 2; }
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) { perror("ConnectAttach"); return 2; }

    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, prio, PULSE_CODE, 0);
    timer_t tid;
    if (timer_create(CLOCK_MONOTONIC, &ev, &tid) == -1) { perror("timer_create"); return 2; }
    struct itimerspec its;
    memset(&its, 0, sizeof its);
    its.it_value.tv_sec = period_ms / 1000;
    its.it_value.tv_nsec = (period_ms % 1000) * 1000000L;
    its.it_interval = its.it_value;

    printf("QNXTICK begin period_ms=%ld count=%ld prio=%d\n", period_ms, count, prio);
    fflush(stdout);
    if (timer_settime(tid, 0, &its, NULL) == -1) { perror("timer_settime"); return 2; }

    const long long limit = 2LL * period_ms * 1000000LL;
    long long prev = 0;
    long late = 0;
    for (long seq = 1; seq <= count; ) {
        struct _pulse p;
        int rcvid = MsgReceive(chid, &p, sizeof p, NULL);
        if (rcvid != 0 || p.code != PULSE_CODE) continue;   /* a pulse returns rcvid 0 */
        long long t = now_ns();
        if (prev != 0 && t - prev > limit) late++;
        prev = t;
        if (seq % REPORT_EVERY == 0) {
            printf("QNXTICK seq=%ld late=%ld\n", seq, late);
            fflush(stdout);
        }
        seq++;
    }
    timer_delete(tid);
    printf("QNXTICK done beats=%ld late=%ld\n", count, late);
    fflush(stdout);
    return late == 0 ? 0 : 1;
}
