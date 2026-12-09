/* Declarations only, for `gcc -fsyntax-only` on a host without the QNX SDP. Not the real header. */
#ifndef STUB_DEVCTL_H
#define STUB_DEVCTL_H
int devctl(int fd, int dcmd, void *dev_data, size_t n_bytes, int *dev_info);
#endif
