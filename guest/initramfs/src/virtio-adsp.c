// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* rtk.ko's audio CPU stand-in <-> the host's media helper, in the initramfs.
 *
 * rtk.ko (guest/kernel/modules/rtk/rtk-adsp.c) decodes on the host: each of its sessions is a WSM2
 * session (include/webos-media.h), but the kernel cannot write a virtio port (the port's file has
 * no write_iter), so it queues the messages on RTK_ADSP_DEVICE behind frame headers naming the
 * session (include/rtk-adsp-link.h), and this pump carries each session over a webos.media.<n>
 * port of its own: the first free one at the session's OPEN (a port is open in one process at a
 * time, as the tuner pump and the soc layer's sinks take theirs), given back at its CLOSE. What the
 * host answers on a port goes back to the device, one WSM2 message per frame. When no port is
 * free, or a port's host end is gone, the session is refused (a frame of length 0) and rtk.ko
 * falls back to paced silence; the pump's own end gives every port back and the kernel's sessions
 * end with the device's file.
 *
 * Without the device (rtk.ko without adec_ioctl, every other SoC) it does nothing. Errors go to
 * stderr (guest/initramfs/rootfs/init: /run/virtio-adsp.log). */
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "../../../include/rtk-adsp-link.h"
#include "../../../include/webos-media.h"

/* The device of the virtio port called name, or "" when there is none. */
static void find_port(const char *name, char *dev, size_t size)
{
    glob_t paths;
    char want[64];
    dev[0] = 0;
    snprintf(want, sizeof want, "%s\n", name);
    memset(&paths, 0, sizeof paths);
    if (glob("/sys/class/virtio-ports/*/name", 0, NULL, &paths))
        return;
    for (size_t i = 0; i < paths.gl_pathc && !dev[0]; i++) {
        char line[64], leaf[64];
        FILE *f = fopen(paths.gl_pathv[i], "r");
        if (!f)
            continue;
        if (fgets(line, sizeof line, f) && !strcmp(line, want) &&
            sscanf(paths.gl_pathv[i], "/sys/class/virtio-ports/%63[^/]/name", leaf) == 1)
            snprintf(dev, size, "/dev/%s", leaf);
        fclose(f);
    }
    globfree(&paths);
}

/* the first free webos.media.<n> port, or -1 */
static int open_media_port(void)
{
    for (int i = 0; i < WEBOS_MEDIA_PORTS; i++) {
        char name[32], dev[96];
        snprintf(name, sizeof name, WEBOS_MEDIA_PORT_NAME "%d", i);
        find_port(name, dev, sizeof dev);
        if (!dev[0])
            continue;
        int fd = open(dev, O_RDWR | O_NONBLOCK | O_CLOEXEC);
        if (fd >= 0)
            return fd;
    }
    return -1;
}

/* ---- the pump: what tests/unit/initramfs/test_virtio_adsp.py compiles ---- */
#define SESSIONS  8
#define WRITE_MS  1000 /* a port that takes nothing this long is given up */
#define HEADER_SZ ((uint32_t)sizeof(struct webos_media_header))

struct buf {
    unsigned char *p;
    size_t len, cap;
};

struct session {
    uint32_t channel; /* 0: free */
    int fd;
    struct buf in; /* bytes from the port, a message not yet whole */
};

struct pump {
    int dev;
    int (*open_port)(void);
    struct session s[SESSIONS];
    struct buf from_dev; /* bytes from the device, a frame not yet whole */
    unsigned long refused, carried, answered;
};

static int buf_add(struct buf *b, const void *data, size_t n)
{
    if (b->len + n > b->cap) {
        size_t cap = b->cap ? b->cap : 4096;
        while (cap < b->len + n)
            cap *= 2;
        unsigned char *p = realloc(b->p, cap);
        if (!p)
            return -1;
        b->p = p;
        b->cap = cap;
    }
    memcpy(b->p + b->len, data, n);
    b->len += n;
    return 0;
}

static void buf_drop(struct buf *b, size_t n)
{
    memmove(b->p, b->p + n, b->len - n);
    b->len -= n;
}

/* all of n bytes to a non-blocking fd, waiting up to WRITE_MS for room; 0, or -1 */
static int put_all(int fd, const unsigned char *p, size_t n)
{
    while (n) {
        ssize_t k = write(fd, p, n);
        if (k > 0) {
            p += k;
            n -= (size_t)k;
            continue;
        }
        if (k < 0 && errno == EINTR)
            continue;
        if (k < 0 && errno != EAGAIN)
            return -1;
        struct pollfd w = {fd, POLLOUT, 0};
        if (poll(&w, 1, WRITE_MS) <= 0 || (w.revents & (POLLERR | POLLHUP)))
            return -1;
    }
    return 0;
}

/* a frame to the device: the channel's message, or (msg NULL) its refusal */
static void to_dev(struct pump *u, uint32_t channel, const unsigned char *msg, uint32_t len)
{
    struct buf f = {0};
    struct rtk_adsp_frame h = {channel, msg ? len : 0};
    if (!buf_add(&f, &h, sizeof h) && (!msg || !buf_add(&f, msg, len)) &&
        write(u->dev, f.p, f.len) != (ssize_t)f.len)
        fprintf(stderr, "virtio-adsp: channel %u: to the device: %s\n", channel, strerror(errno));
    free(f.p);
}

static struct session *find(struct pump *u, uint32_t channel)
{
    for (int i = 0; i < SESSIONS; i++)
        if (u->s[i].channel == channel)
            return &u->s[i];
    return NULL;
}

/* the session's port given back; refuse: tell the kernel the session is over */
static void end(struct pump *u, struct session *s, int refuse)
{
    if (refuse)
        to_dev(u, s->channel, NULL, 0);
    if (s->fd >= 0)
        close(s->fd);
    free(s->in.p);
    *s = (struct session){.fd = -1};
}

/* a whole frame from the device */
static void from_dev_frame(struct pump *u, uint32_t channel, const unsigned char *msg, uint32_t len)
{
    struct webos_media_header h;
    struct session *s = find(u, channel);
    if (!channel || len < HEADER_SZ)
        return;
    memcpy(&h, msg, sizeof h);
    if (!s && h.type != WEBOS_MEDIA_OPEN)
        return; /* a session refused or gone: what was queued after its OPEN */
    if (!s) {
        struct session *slot = find(u, 0);
        int fd = slot ? u->open_port() : -1;
        if (fd < 0) {
            if (!u->refused++)
                fprintf(stderr, "virtio-adsp: channel %u: no webos.media port free: refused\n",
                        channel);
            to_dev(u, channel, NULL, 0);
            return;
        }
        *slot = (struct session){.channel = channel, .fd = fd};
        s = slot;
        fprintf(stderr, "virtio-adsp: channel %u: a port\n", channel);
    }
    if (put_all(s->fd, msg, len) < 0) {
        fprintf(stderr, "virtio-adsp: channel %u: the port takes nothing: %s\n", channel,
                strerror(errno));
        end(u, s, 1);
        return;
    }
    u->carried++;
    if (h.type == WEBOS_MEDIA_CLOSE) {
        fprintf(stderr, "virtio-adsp: channel %u: closed\n", channel);
        end(u, s, 0);
    }
}

/* what the device had: its whole frames carried; -1 when it is gone */
static int dev_readable(struct pump *u)
{
    unsigned char chunk[65536];
    ssize_t n = read(u->dev, chunk, sizeof chunk);
    if (n < 0)
        return errno == EINTR || errno == EAGAIN ? 0 : -1;
    if (n == 0 || buf_add(&u->from_dev, chunk, (size_t)n))
        return -1;
    struct rtk_adsp_frame f;
    while (u->from_dev.len >= sizeof f) {
        memcpy(&f, u->from_dev.p, sizeof f);
        if (f.len > RTK_ADSP_FRAME_MAX)
            return -1;
        if (u->from_dev.len < sizeof f + f.len)
            break;
        from_dev_frame(u, f.channel, u->from_dev.p + sizeof f, f.len);
        buf_drop(&u->from_dev, sizeof f + f.len);
    }
    return 0;
}

/* what a session's port had: each whole WSM2 message to the device; a port whose host end is gone
 * (it polls readable and reads nothing) ends the session */
static void port_readable(struct pump *u, struct session *s)
{
    unsigned char chunk[65536];
    ssize_t n = read(s->fd, chunk, sizeof chunk);
    if (n < 0 && (errno == EINTR || errno == EAGAIN))
        return;
    if (n <= 0 || buf_add(&s->in, chunk, (size_t)n)) {
        fprintf(stderr, "virtio-adsp: channel %u: the host end is gone\n", s->channel);
        end(u, s, 1);
        return;
    }
    while (s->in.len >= HEADER_SZ) {
        struct webos_media_header h;
        memcpy(&h, s->in.p, sizeof h);
        if (h.magic != WEBOS_MEDIA_MAGIC || h.check != webos_media_check(&h) ||
            h.size > RTK_ADSP_FRAME_MAX - HEADER_SZ) {
            buf_drop(&s->in, 1); /* look for the next header */
            continue;
        }
        if (s->in.len < HEADER_SZ + h.size)
            break;
        to_dev(u, s->channel, s->in.p, HEADER_SZ + h.size);
        u->answered++;
        buf_drop(&s->in, HEADER_SZ + h.size);
    }
}

/* one wait on the device and the ports; -1 when the device is gone */
static int pump_step(struct pump *u, int timeout_ms)
{
    struct pollfd p[1 + SESSIONS];
    struct session *by[1 + SESSIONS];
    int n = 0;
    p[n++] = (struct pollfd){u->dev, POLLIN, 0};
    for (int i = 0; i < SESSIONS; i++)
        if (u->s[i].channel) {
            by[n] = &u->s[i];
            p[n++] = (struct pollfd){u->s[i].fd, POLLIN, 0};
        }
    if (poll(p, (nfds_t)n, timeout_ms) < 0)
        return errno == EINTR ? 0 : -1;
    for (int i = 1; i < n; i++)
        if (by[i]->channel && by[i]->fd == p[i].fd && (p[i].revents & (POLLIN | POLLHUP | POLLERR)))
            port_readable(u, by[i]);
    if (p[0].revents & (POLLERR | POLLNVAL))
        return -1;
    if ((p[0].revents & POLLIN) && dev_readable(u) < 0)
        return -1;
    return 0;
}

static void pump_init(struct pump *u, int dev, int (*open_port)(void))
{
    memset(u, 0, sizeof *u);
    u->dev = dev;
    u->open_port = open_port;
    for (int i = 0; i < SESSIONS; i++)
        u->s[i].fd = -1;
}

/* every port given back */
static void pump_end(struct pump *u)
{
    for (int i = 0; i < SESSIONS; i++)
        if (u->s[i].channel)
            end(u, &u->s[i], 0);
    free(u->from_dev.p);
    u->from_dev = (struct buf){0};
}
/* ---- end of the pump ---- */

int main(void)
{
    int dev = open(RTK_ADSP_DEVICE, O_RDWR | O_CLOEXEC);
    if (dev < 0) {
        if (errno == ENOENT)
            return 0; /* no audio CPU stand-in here */
        fprintf(stderr, "virtio-adsp: " RTK_ADSP_DEVICE ": %s\n", strerror(errno));
        return 1;
    }
    pid_t pid = fork();
    if (pid < 0) {
        perror("virtio-adsp: fork");
        return 1;
    }
    if (pid > 0)
        return 0;
    setsid();
    fprintf(stderr, "virtio-adsp: " RTK_ADSP_DEVICE " <-> webos.media ports\n");
    struct pump u;
    pump_init(&u, dev, open_media_port);
    while (pump_step(&u, -1) == 0)
        ;
    fprintf(stderr, "virtio-adsp: the device is gone: %s\n", strerror(errno));
    pump_end(&u);
    return 1;
}
