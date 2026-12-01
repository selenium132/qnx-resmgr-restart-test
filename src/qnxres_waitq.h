/* qnxres_waitq.h - FIFO queue of blocked readers with a deadline counted in timer ticks.
 * Pure C, no QNX headers, so it is tested on any host. Single-threaded use only: the resource
 * manager calls it from dispatch_handler() for both messages and timer pulses.
 * SPDX-License-Identifier: MIT */
#ifndef QNXRES_WAITQ_H
#define QNXRES_WAITQ_H

#define WAITQ9_MAX 16

typedef struct {
    int rcvid[WAITQ9_MAX];
    unsigned deadline[WAITQ9_MAX];   /* tick count at which the waiter times out */
    int head, n;
} waitq9_t;

static inline void waitq9_init(waitq9_t *q) { q->head = 0; q->n = 0; }

static inline int waitq9_slot(const waitq9_t *q, int i) { return (q->head + i) % WAITQ9_MAX; }

/* 0 on success, -1 when full (caller replies EAGAIN) */
static inline int waitq9_add(waitq9_t *q, int rcvid, unsigned deadline)
{
    if (q->n >= WAITQ9_MAX) return -1;
    int s = waitq9_slot(q, q->n);
    q->rcvid[s] = rcvid;
    q->deadline[s] = deadline;
    q->n++;
    return 0;
}

/* oldest first; -1 when empty */
static inline int waitq9_pop(waitq9_t *q)
{
    if (q->n == 0) return -1;
    int r = q->rcvid[q->head];
    q->head = (q->head + 1) % WAITQ9_MAX;
    q->n--;
    return r;
}

/* 1 if rcvid was waiting (now removed, order kept), 0 if not */
static inline int waitq9_remove(waitq9_t *q, int rcvid)
{
    for (int i = 0; i < q->n; i++) {
        if (q->rcvid[waitq9_slot(q, i)] != rcvid) continue;
        for (int j = i; j < q->n - 1; j++) {
            int a = waitq9_slot(q, j), b = waitq9_slot(q, j + 1);
            q->rcvid[a] = q->rcvid[b];
            q->deadline[a] = q->deadline[b];
        }
        q->n--;
        return 1;
    }
    return 0;
}

/* removes one waiter whose deadline <= now and returns its rcvid; -1 when none is due.
 * Call in a loop on every timer pulse. Ticks are compared as signed differences so the
 * counter may wrap. */
static inline int waitq9_expire_one(waitq9_t *q, unsigned now)
{
    for (int i = 0; i < q->n; i++) {
        int s = waitq9_slot(q, i);
        if ((int)(now - q->deadline[s]) >= 0) {
            int r = q->rcvid[s];
            waitq9_remove(q, r);
            return r;
        }
    }
    return -1;
}
#endif
