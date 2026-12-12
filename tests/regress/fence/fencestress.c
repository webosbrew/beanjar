// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* fencestress [THREADS [ROUNDS [WAIT_MS]]]: whether a virtio-gpu fence can be left behind. Each
 * round, THREADS threads (default 4, each with its own render node fd and so its own virgl context)
 * submit a NOP virgl execbuffer with an out-fence at once and wait for it, at most WAIT_MS (default
 * 1000). Nothing else is submitted while they wait, so a command the host was never told about (a
 * lost kick) or an answer the guest never took (a lost interrupt) shows as a fence still pending
 * after the wait: a stall, counted and printed with its round; the next round's submissions bring
 * it in. Prints "FENCESTRESS rounds R fences F stalls S max_us M" at the end (and every 10000
 * rounds). Built with the webOS SDK (guest_programs, tests/regress/fence/meson.build). */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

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

static int threads = 4, wait_ms = 1000;
static long rounds = 100000;
static pthread_barrier_t start, done;
static long stalls, max_us;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;

static long now_us(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000L + t.tv_nsec / 1000;
}

static void *worker(void *arg)
{
    int drm = open("/dev/dri/renderD128", O_RDWR | O_CLOEXEC);
    if (drm < 0) {
        perror("renderD128");
        exit(1);
    }
    uint32_t nop = 0; /* VIRGL_CCMD_NOP, length 0 */
    for (long r = 0; r < rounds; r++) {
        pthread_barrier_wait(&start);
        struct drm_virtgpu_execbuffer eb;
        memset(&eb, 0, sizeof eb);
        eb.flags = VIRTGPU_EXECBUF_FENCE_FD_OUT;
        eb.size = sizeof nop;
        eb.command = (uintptr_t)&nop;
        eb.fence_fd = -1;
        long t0 = now_us();
        if (ioctl(drm, DRM_IOCTL_VIRTGPU_EXECBUFFER, &eb) < 0) {
            perror("execbuffer");
            exit(1);
        }
        struct pollfd p = {eb.fence_fd, POLLIN, 0};
        int n = poll(&p, 1, wait_ms);
        long us = now_us() - t0;
        pthread_mutex_lock(&lock);
        if (us > max_us)
            max_us = us;
        if (n == 0) {
            stalls++;
            printf("STALL round %ld thread %ld: fence pending after %d ms\n", r,
                   (long)(intptr_t)arg, wait_ms);
            fflush(stdout);
        }
        pthread_mutex_unlock(&lock);
        pthread_barrier_wait(&done);
        close(eb.fence_fd); /* a stalled one is brought in by the next round's kicks */
        if ((intptr_t)arg == 0 && (r + 1) % 10000 == 0) {
            printf("FENCESTRESS rounds %ld fences %ld stalls %ld max_us %ld\n", r + 1,
                   (r + 1) * threads, stalls, max_us);
            fflush(stdout);
        }
    }
    close(drm);
    return NULL;
}

int main(int argc, char **argv)
{
    if (argc > 1)
        threads = atoi(argv[1]);
    if (argc > 2)
        rounds = atol(argv[2]);
    if (argc > 3)
        wait_ms = atoi(argv[3]);
    pthread_barrier_init(&start, NULL, threads);
    pthread_barrier_init(&done, NULL, threads);
    pthread_t t[64];
    if (threads < 1 || threads > 64)
        return 2;
    for (int i = 0; i < threads; i++)
        pthread_create(&t[i], NULL, worker, (void *)(intptr_t)i);
    for (int i = 0; i < threads; i++)
        pthread_join(t[i], NULL);
    printf("FENCESTRESS rounds %ld fences %ld stalls %ld max_us %ld\n", rounds, rounds * threads,
           stalls, max_us);
    return 0;
}
