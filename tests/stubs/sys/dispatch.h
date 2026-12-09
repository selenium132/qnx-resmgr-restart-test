/* Declarations only, for `gcc -fsyntax-only` on a host without the QNX SDP. Not the real header. */
#ifndef STUB_DISPATCH_H
#define STUB_DISPATCH_H
#include <sys/iofunc.h>
#include <time.h>
#include <signal.h>
#include <sys/neutrino.h>
typedef struct { int dummy; } dispatch_t;
typedef struct { int dummy; } dispatch_context_t;
dispatch_t *dispatch_create(void);
void iofunc_func_init(int, resmgr_connect_funcs_t *, int, resmgr_io_funcs_t *);
void iofunc_attr_init(iofunc_attr_t *, int, void *, void *);
int resmgr_attach(dispatch_t *, resmgr_attr_t *, const char *, int, int, resmgr_connect_funcs_t *, resmgr_io_funcs_t *, iofunc_attr_t *);
dispatch_context_t *dispatch_context_alloc(dispatch_t *);
dispatch_context_t *dispatch_block(dispatch_context_t *);
int dispatch_handler(dispatch_context_t *);
typedef struct { int dummy; } message_context_t;
#define MSG_FLAG_ALLOC_PULSE 1
#define MSG_FLAG_SIDE_CHANNEL 2
int pulse_attach(dispatch_t *, int, int, int (*)(message_context_t *, int, unsigned, void *), void *);
int message_connect(dispatch_t *, int);
#endif
