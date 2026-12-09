/* Declarations only, for `gcc -fsyntax-only` on a host without the QNX SDP. Not the real header. */
#ifndef STUB_PROCFS_H
#define STUB_PROCFS_H
#include <stddef.h>
#include <limits.h>
#include <sys/types.h>
#include <devctl.h>
#ifndef _POSIX_PATH_MAX
#define _POSIX_PATH_MAX 256
#endif
typedef struct { pid_t pid; int num_threads; } procfs_info;
typedef struct { char path[1]; } procfs_debuginfo;
#define DCMD_PROC_INFO 1
#define DCMD_PROC_MAPDEBUG_BASE 2
#endif
