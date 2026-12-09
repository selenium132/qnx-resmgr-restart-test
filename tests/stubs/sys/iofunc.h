/* Declarations only, for `gcc -fsyntax-only` on a host without the QNX SDP. Not the real header; no code from it is run. */
#ifndef STUB_IOFUNC_H
#define STUB_IOFUNC_H
#include <sys/types.h>
#include <sys/stat.h>
#include <stddef.h>
#include <errno.h>
#ifndef EOK
#define EOK 0
#endif
typedef struct { int rcvid; int status; } resmgr_context_t;
typedef struct { struct { unsigned xtype; int nbytes; } i; } io_read_t;
typedef struct { struct { unsigned xtype; int nbytes; } i; } io_write_t;
typedef struct { int dummy; } io_pulse_t;
typedef struct { off_t offset; } iofunc_ocb_t;
#define RESMGR_OCB_T iofunc_ocb_t
typedef struct { int dummy; } iofunc_attr_t;
typedef struct { int dummy; } resmgr_connect_funcs_t;
typedef struct { int (*read)(resmgr_context_t *, io_read_t *, RESMGR_OCB_T *);
  int (*write)(resmgr_context_t *, io_write_t *, RESMGR_OCB_T *);
  int (*unblock)(resmgr_context_t *, io_pulse_t *, RESMGR_OCB_T *); } resmgr_io_funcs_t;
typedef struct { int dummy; } resmgr_attr_t;
#define _IO_XTYPE_MASK 0xffu
#define _IO_XTYPE_NONE 0u
#define _RESMGR_NOREPLY (-1)
#define _RESMGR_DEFAULT (-2)
#define _RESMGR_NPARTS(n) (n)
#define _IO_SET_READ_NBYTES(ctp, n) ((ctp)->status = (n))
#define _IO_SET_WRITE_NBYTES(ctp, n) ((ctp)->status = (n))
#define _RESMGR_CONNECT_NFUNCS 1
#define _RESMGR_IO_NFUNCS 1
#define _FTYPE_ANY 0
int iofunc_read_verify(resmgr_context_t *, io_read_t *, RESMGR_OCB_T *, int *);
int iofunc_write_verify(resmgr_context_t *, io_write_t *, RESMGR_OCB_T *, int *);
int iofunc_unblock_default(resmgr_context_t *, io_pulse_t *, RESMGR_OCB_T *);
int resmgr_msgread(resmgr_context_t *, void *, size_t, size_t);
long MsgReply(int rcvid, long status, const void *msg, size_t size);
int MsgError(int rcvid, int err);
#endif
