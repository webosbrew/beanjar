// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* fenceprobe [PID all|FD...]: what the boot step's WebAppMgr check (scripts/regress,
 * tests/regress/fence) reads of a GPU fence that never completes (a compositor blocked in poll() on
 * a virtio-gpu sync_file). With PID and "all" or fd numbers: the state of that process's sync_file
 * fds (taken with pidfd_getfd, read with SYNC_IOC_FILE_INFO: status 0 pending, 1 signalled, <0
 * error; and a zero-timeout poll). Then, always: two NOP virgl execbuffers with an out-fence on
 * /dev/dri/renderD128, each polled for 3 s: whether the guest's GPU still completes a fresh fence
 * (so only the stuck one is lost). Built with the webOS SDK (guest_programs,
 * tests/regress/fence/meson.build); needs a guest kernel with pidfd_getfd (5.6). */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <dirent.h>

struct sync_fence_info {
    char obj_name[32];
    char driver_name[32];
    int32_t status;
    uint32_t flags;
    uint64_t timestamp_ns;
};
struct sync_file_info {
    char name[32];
    int32_t status;
    uint32_t flags;
    uint32_t num_fences;
    uint32_t pad;
    uint64_t sync_fence_info;
};
#define SYNC_IOC_FILE_INFO _IOWR('>', 4, struct sync_file_info)

struct drm_virtgpu_execbuffer {
    uint32_t flags;
    uint32_t size;
    uint64_t command;
    uint64_t bo_handles;
    uint32_t num_bo_handles;
    int32_t fence_fd;
    uint32_t ring_idx;
    uint32_t syncobj_stride;
    uint32_t num_in_syncobjs;
    uint32_t num_out_syncobjs;
    uint64_t in_syncobjs;
    uint64_t out_syncobjs;
};
#define VIRTGPU_EXECBUF_FENCE_FD_OUT 0x02
#define DRM_IOCTL_VIRTGPU_EXECBUFFER _IOWR('d', 0x40 + 0x02, struct drm_virtgpu_execbuffer)

static void info(int fd, const char *what)
{
    struct sync_fence_info fi[4];
    struct sync_file_info i;
    memset(&i, 0, sizeof i);
    memset(fi, 0, sizeof fi);
    if (ioctl(fd, SYNC_IOC_FILE_INFO, &i) < 0) {
        printf("%s: SYNC_IOC_FILE_INFO: %s\n", what, strerror(errno));
        return;
    }
    if (i.num_fences > 4)
        i.num_fences = 4;
    i.sync_fence_info = (uintptr_t)fi;
    if (ioctl(fd, SYNC_IOC_FILE_INFO, &i) < 0) {
        printf("%s: SYNC_IOC_FILE_INFO 2: %s\n", what, strerror(errno));
        return;
    }
    struct pollfd p = {fd, POLLIN, 0};
    int r = poll(&p, 1, 0);
    printf("%s: name=%s status=%d fences=%u poll=%d\n", what, i.name, i.status, i.num_fences, r);
    for (unsigned k = 0; k < i.num_fences; k++)
        printf("   fence %u: obj=%s driver=%s status=%d ts=%llu\n", k, fi[k].obj_name,
               fi[k].driver_name, fi[k].status, (unsigned long long)fi[k].timestamp_ns);
}

int main(int argc, char **argv)
{
    if (argc >= 3) {
        int pid = atoi(argv[1]);
        int pidfd = syscall(434 /* pidfd_open (generic table; arm EABI: 434) */, pid, 0);
        if (pidfd < 0)
            printf("pidfd_open: %s\n", strerror(errno));
        int fds[256], nfds = 0;
        if (strcmp(argv[2], "all") == 0) {
            char d[64], l[512], t[256];
            snprintf(d, sizeof d, "/proc/%d/fd", pid);
            DIR *dir = opendir(d);
            struct dirent *e;
            while (dir && (e = readdir(dir)) && nfds < 256) {
                snprintf(l, sizeof l, "%s/%s", d, e->d_name);
                ssize_t n = readlink(l, t, sizeof t - 1);
                if (n > 0) {
                    t[n] = 0;
                    if (strstr(t, "sync_file"))
                        fds[nfds++] = atoi(e->d_name);
                }
            }
            if (dir)
                closedir(dir);
        } else {
            for (int a = 2; a < argc && nfds < 256; a++)
                fds[nfds++] = atoi(argv[a]);
        }
        for (int a = 0; a < nfds && pidfd >= 0; a++) {
            char num[16];
            snprintf(num, sizeof num, "%d", fds[a]);
            int fd = syscall(438 /* pidfd_getfd */, pidfd, fds[a], 0);
            if (fd < 0) {
                printf("fd %s: pidfd_getfd: %s\n", num, strerror(errno));
                continue;
            }
            char w[32];
            snprintf(w, sizeof w, "pid %d fd %s", pid, num);
            info(fd, w);
            close(fd);
        }
    }
    int drm = open("/dev/dri/renderD128", O_RDWR | O_CLOEXEC);
    if (drm < 0) {
        printf("renderD128: %s\n", strerror(errno));
        return 1;
    }
    uint32_t nop = 0; /* VIRGL_CCMD_NOP, length 0 */
    for (int n = 0; n < 2; n++) {
        struct drm_virtgpu_execbuffer eb;
        memset(&eb, 0, sizeof eb);
        eb.flags = VIRTGPU_EXECBUF_FENCE_FD_OUT;
        eb.size = sizeof nop;
        eb.command = (uintptr_t)&nop;
        eb.fence_fd = -1;
        if (ioctl(drm, DRM_IOCTL_VIRTGPU_EXECBUFFER, &eb) < 0) {
            printf("execbuffer: %s\n", strerror(errno));
            return 1;
        }
        struct pollfd p = {eb.fence_fd, POLLIN, 0};
        int r = poll(&p, 1, 3000);
        char w[32];
        snprintf(w, sizeof w, "new fence %d (waited 3 s: %d)", n, r);
        info(eb.fence_fd, w);
        close(eb.fence_fd);
    }
    return 0;
}
