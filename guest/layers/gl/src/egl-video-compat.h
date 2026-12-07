// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* What the viewer's media files (host/viewer/core/media*.c, host/media/ipc.c), built into
 * libegl-kms.so for a bare-metal board (egl-video.c), need of a newer C library than the guest
 * SDK's glibc 2.12: the memfd seals (the kernel's values, include/uapi/linux/fcntl.h and
 * memfd.h) and memfd_create as a system call. Force-included (-include) in those files only. */
#ifndef EGL_VIDEO_COMPAT_H
#define EGL_VIDEO_COMPAT_H
#define _GNU_SOURCE
#include <fcntl.h>
#include <sys/syscall.h>
#include <unistd.h>
#ifndef F_ADD_SEALS
#define F_ADD_SEALS   (1024 + 9)
#define F_GET_SEALS   (1024 + 10)
#define F_SEAL_SEAL   0x0001
#define F_SEAL_SHRINK 0x0002
#define F_SEAL_GROW   0x0004
#define F_SEAL_WRITE  0x0008
#endif
#ifndef MFD_CLOEXEC
#define MFD_CLOEXEC       0x0001U
#define MFD_ALLOW_SEALING 0x0002U
#ifndef __NR_memfd_create
#define __NR_memfd_create 385 /* ARM EABI */
#endif
static inline int memfd_create(const char *name, unsigned flags)
{
    return (int)syscall(__NR_memfd_create, name, flags);
}
#endif
#endif
