/* qnxres_timeout.c - /dev/qnxres: blocking read with a timeout, a killed-client cleanup,
 * and first-come-first-served wake-up.
 *
 *   read()          -> reply deferred (_RESMGR_NOREPLY); rcvid queued with a deadline
 *   write("tick")   -> ONLY the oldest waiter gets "QNXRES tick seq=N\n"; write("tick all") wakes everyone
 *   1 s timer pulse -> a waiter past its deadline is failed with MsgError(ETIMEDOUT)
 *   client killed   -> _IO_UNBLOCK reaches io_unblock; the rcvid is dropped and MsgError(EINTR)
 *
 * The timer is a QNX pulse (timer_create + SIGEV_PULSE_INIT + pulse_attach), so the timeout
 * runs inside the same dispatch loop: no extra thread, no lock.
 *
 * The timer uses the pulse code returned by pulse_attach(MSG_FLAG_ALLOC_PULSE); a fixed code is ignored with that flag.
 * Status: built with qcc 8.0 and run in QEMU (see evidence/serial_timeout_tcg.log).
 * Build (QNX): qcc -Vgcc_ntox86_64 -Wall -Wextra -o qnxres_timeout qnxres_timeout.c
 * SPDX-License-Identifier: MIT
 */
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <time.h>
#include <signal.h>
#include <sys/iofunc.h>
#include <sys/dispatch.h>
#include "qnxres_waitq.h"

#define DEVNAME      "/dev/qnxres"
#define TIMEOUT_TICKS 5u               /* 1 tick = 1 s */

static resmgr_connect_funcs_t connect_funcs;
static resmgr_io_funcs_t      io_funcs;
static iofunc_attr_t          attr;
static waitq9_t               waiting;
static unsigned               ticks;
static int                    timer_code;   /* code returned by pulse_attach */
static int                    seq_no;

static int io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_read_verify(ctp, msg, ocb, NULL);
    if (status != EOK) return status;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    if (waitq9_add(&waiting, ctp->rcvid, ticks + TIMEOUT_TICKS) != 0) return EAGAIN;
    return _RESMGR_NOREPLY;
}

static int io_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_write_verify(ctp, msg, ocb, NULL);
    if (status != EOK) return status;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    int nbytes = msg->i.nbytes;

    char cmd[16];
    int want = nbytes < (int)sizeof cmd - 1 ? nbytes : (int)sizeof cmd - 1;
    if (want < 0) want = 0;
    if (want > 0 && resmgr_msgread(ctp, cmd, (size_t)want, sizeof(msg->i)) != want) return EIO;
    cmd[want] = 0;
    int all = strncmp(cmd, "tick all", 8) == 0;

    seq_no++;
    char line[48];
    int len = snprintf(line, sizeof line, "QNXRES tick seq=%d\n", seq_no);
    int rcvid;
    while ((rcvid = waitq9_pop(&waiting)) != -1) {
        MsgReply(rcvid, len, line, (size_t)len);
        if (!all) break;                            /* default: oldest waiter only */
    }
    _IO_SET_WRITE_NBYTES(ctp, nbytes);
    return _RESMGR_NPARTS(0);
}

static int io_unblock(resmgr_context_t *ctp, io_pulse_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_unblock_default(ctp, msg, ocb);
    if (status != _RESMGR_DEFAULT) return status;
    if (waitq9_remove(&waiting, ctp->rcvid)) {
        MsgError(ctp->rcvid, EINTR);
        return _RESMGR_NOREPLY;
    }
    return _RESMGR_DEFAULT;
}

static int timer_pulse(message_context_t *ctp, int code, unsigned flags, void *handle)
{
    (void)ctp; (void)code; (void)flags; (void)handle;
    ticks++;
    printf("QRT pulse ticks=%u waiting=%d\n", ticks, waiting.n);
    fflush(stdout);
    { FILE *f = fopen("/tmp/qnxres_pulse", "a"); if (f) { fprintf(f, "QRT pulse ticks=%u\n", ticks); fclose(f); } }
    int rcvid;
    while ((rcvid = waitq9_expire_one(&waiting, ticks)) != -1)
        MsgError(rcvid, ETIMEDOUT);
    return 0;
}

static int start_timer(dispatch_t *dpp)
{
    timer_code = pulse_attach(dpp, MSG_FLAG_ALLOC_PULSE, 0, timer_pulse, NULL);
    if (timer_code == -1) return -1;
    fprintf(stderr, "QRT timer code=%d\n", timer_code);
    int coid = message_connect(dpp, MSG_FLAG_SIDE_CHANNEL);
    if (coid == -1) return -1;
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, SIGEV_PULSE_PRIO_INHERIT, timer_code, 0);
    timer_t tid;
    if (timer_create(CLOCK_MONOTONIC, &ev, &tid) == -1) return -1;
    struct itimerspec its;
    memset(&its, 0, sizeof its);
    its.it_value.tv_sec = 1;
    its.it_interval.tv_sec = 1;
    return timer_settime(tid, 0, &its, NULL);
}

int main(void)
{
    waitq9_init(&waiting);
    dispatch_t *dpp = dispatch_create();
    if (!dpp) { perror("dispatch_create"); return 1; }
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.read    = io_read;
    io_funcs.write   = io_write;
    io_funcs.unblock = io_unblock;
    iofunc_attr_init(&attr, S_IFCHR | 0666, NULL, NULL);
    resmgr_attr_t rattr;
    memset(&rattr, 0, sizeof rattr);
    if (resmgr_attach(dpp, &rattr, DEVNAME, _FTYPE_ANY, 0, &connect_funcs, &io_funcs, &attr) == -1) {
        perror("resmgr_attach");
        return 1;
    }
    if (start_timer(dpp) == -1) { perror("start_timer"); return 1; }
    dispatch_context_t *ctp = dispatch_context_alloc(dpp);
    if (!ctp) { perror("dispatch_context_alloc"); return 1; }
    printf("QNXRES timeout attached %s\n", DEVNAME);
    fflush(stdout);
    for (;;) {
        ctp = dispatch_block(ctp);
        if (!ctp) { perror("dispatch_block"); return 1; }
        dispatch_handler(ctp);
    }
}
