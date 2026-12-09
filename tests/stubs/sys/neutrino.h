/* Declarations only, for `gcc -fsyntax-only` on a host without the QNX SDP. Not the real header. */
#ifndef STUB_NEUTRINO_H
#define STUB_NEUTRINO_H
#include <time.h>
#include <signal.h>
#include <limits.h>
#include <sys/types.h>
#define _NTO_SIDE_CHANNEL 0x40000000
#define _PULSE_CODE_MINAVAIL 0
#define SIGEV_PULSE_PRIO_INHERIT (-1)
#define SIGEV_PULSE_INIT(ev, coid, prio, code, val) ((void)(ev), (void)(coid), (void)(prio), (void)(code), (void)(val))
struct _pulse { unsigned char code; int value; };
struct _server_info { pid_t pid; };
int ChannelCreate(unsigned flags);
int ConnectAttach(int nd, pid_t pid, int chid, unsigned index, int flags);
int MsgReceive(int chid, void *msg, int bytes, void *info);
int ConnectServerInfo(pid_t pid, int coid, struct _server_info *info);
#if !defined(__linux__)
typedef int timer_t;
struct itimerspec { struct timespec it_interval, it_value; };
int timer_create(int, struct sigevent *, timer_t *);
int timer_settime(timer_t, int, const struct itimerspec *, struct itimerspec *);
int timer_delete(timer_t);
#endif
#endif
