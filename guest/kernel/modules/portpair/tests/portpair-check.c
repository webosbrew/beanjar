// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* portpair.ko's ends as the guest's writers and the media helper use them (portpair.c), a TAP
 * test run by scripts/botw/check-media under QEMU on the board's kernel, static, as arm64 and as
 * 32-bit ARM (webOS's processes):
 *
 *   portpair-check ports PORT        the ends' semantics on PORT (a port nobody else has open):
 *                                    one opener per end, a guest without its host (POLLHUP, end of
 *                                    file, EAGAIN), bytes both ways, a full ring, the host's end
 *                                    never at end of file, the host's writes without a guest
 *   portpair-check helper DIR        with the media helper serving the ports: its viewer sockets
 *                                    in DIR answer a HELLO with an ACK, and a window table written
 *                                    to /dev/lg/webos.video reaches DIR/video.sock
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include "../../../../../include/host-media.h"
#include "../../../../../include/webos-video.h"

static int n, failed;

static void ok(int cond, const char *what)
{
    printf("%sok %d - %s\n", cond ? "" : "not ", ++n, what);
    if (!cond) {
        failed++;
        printf("# errno %d (%s)\n", errno, strerror(errno));
    }
}

static short events(int fd, short want)
{
    struct pollfd p = {.fd = fd, .events = want};
    return poll(&p, 1, 0) < 0 ? -1 : p.revents;
}

static int ports(const char *port)
{
    char guest[128], host[128];
    snprintf(guest, sizeof guest, "/dev/lg/%s", port);
    snprintf(host, sizeof host, "/dev/portpair/%s", port);
    char buf[4096], back[4096];

    int g = open(guest, O_RDWR | O_NONBLOCK | O_CLOEXEC);
    ok(g >= 0, "the guest's end opens");
    errno = 0;
    int g2 = open(guest, O_RDWR | O_NONBLOCK | O_CLOEXEC);
    ok(g2 < 0 && errno == EBUSY, "a second guest open is EBUSY");
    short e = events(g, POLLIN | POLLOUT);
    ok((e & POLLHUP) && (e & POLLIN) && !(e & POLLOUT),
       "without a host: POLLHUP, POLLIN, no POLLOUT");
    ok(read(g, buf, sizeof buf) == 0, "without a host: read is end of file");
    errno = 0;
    ok(write(g, "x", 1) < 0 && errno == EAGAIN, "without a host: write is EAGAIN");

    int h = open(host, O_RDWR | O_NONBLOCK | O_CLOEXEC);
    ok(h >= 0, "the host's end opens");
    errno = 0;
    int h2 = open(host, O_RDWR | O_NONBLOCK | O_CLOEXEC);
    ok(h2 < 0 && errno == EBUSY, "a second host open is EBUSY");
    e = events(g, POLLIN | POLLOUT);
    ok((e & POLLOUT) && !(e & (POLLHUP | POLLIN)), "with a host: POLLOUT, no POLLHUP");
    errno = 0;
    ok(read(g, buf, sizeof buf) < 0 && errno == EAGAIN, "with a host: an empty read is EAGAIN");
    errno = 0;
    ok(read(h, buf, sizeof buf) < 0 && errno == EAGAIN, "the host's empty read is EAGAIN");

    for (unsigned i = 0; i < sizeof buf; i++)
        buf[i] = (char)(i * 7 + 3);
    ok(write(g, buf, 1000) == 1000, "the guest writes 1000 bytes");
    ok(events(h, POLLIN) & POLLIN, "the host's end is readable");
    ok(read(h, back, sizeof back) == 1000 && !memcmp(buf, back, 1000), "the host reads them");
    ok(write(h, buf + 5, 300) == 300, "the host writes 300 bytes");
    ok(events(g, POLLIN) & POLLIN, "the guest's end is readable");
    ok(read(g, back, sizeof back) == 300 && !memcmp(buf + 5, back, 300), "the guest reads them");

    size_t total = 0;
    ssize_t w;
    while ((w = write(g, buf, sizeof buf)) > 0)
        total += (size_t)w;
    ok(w < 0 && errno == EAGAIN && total >= 65536, "a full ring: the guest's write is EAGAIN");
    printf("# ring took %zu bytes\n", total);
    ok(!(events(g, POLLOUT) & POLLOUT), "a full ring: no POLLOUT");
    size_t got = 0;
    ssize_t r;
    while ((r = read(h, back, sizeof back)) > 0)
        got += (size_t)r;
    ok(got == total, "the host drains it all");
    ok(events(g, POLLOUT) & POLLOUT, "drained: POLLOUT again");

    close(g);
    errno = 0;
    ok(read(h, buf, sizeof buf) < 0 && errno == EAGAIN,
       "the guest gone: the host reads EAGAIN, not end of file");
    ok(write(h, buf, 100) == 100, "the guest gone: the host's write is taken (dropped)");
    g = open(guest, O_RDWR | O_NONBLOCK | O_CLOEXEC);
    ok(g >= 0, "the guest opens again");
    errno = 0;
    ok(read(g, buf, sizeof buf) < 0 && errno == EAGAIN, "nothing from before the guest's open");
    close(h);
    e = events(g, POLLIN | POLLOUT);
    ok((e & POLLHUP) && !(e & POLLOUT), "the host gone: POLLHUP");
    ok(read(g, buf, sizeof buf) == 0, "the host gone: end of file");
    close(g);
    return failed;
}

static int unix_stream(const char *path, int type)
{
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s", path);
    for (int i = 0; i < 100; i++) {
        int fd = socket(AF_UNIX, type | SOCK_CLOEXEC, 0);
        if (fd >= 0 && connect(fd, (struct sockaddr *)&a, sizeof a) == 0)
            return fd;
        if (fd >= 0)
            close(fd);
        usleep(100000);
    }
    return -1;
}

static int helper(const char *dir)
{
    char path[200];
    snprintf(path, sizeof path, "%s/media-0.sock", dir);
    int v = unix_stream(path, SOCK_SEQPACKET);
    ok(v >= 0, "the helper's media viewer socket connects");
    struct host_media_message m = {
        .magic = HOST_MEDIA_MAGIC, .version = HOST_MEDIA_VERSION, .type = HM_HELLO};
    ok(send(v, &m, sizeof m, 0) == (ssize_t)sizeof m, "HELLO sent");
    struct pollfd p = {.fd = v, .events = POLLIN};
    memset(&m, 0, sizeof m);
    ok(poll(&p, 1, 5000) == 1 && recv(v, &m, sizeof m, 0) == (ssize_t)sizeof m &&
           m.magic == HOST_MEDIA_MAGIC && m.type == HM_ACK,
       "the helper answers with an ACK");
    printf("# ACK flags %#x preference %.31s\n", m.flags, m.preference);

    /* the window table: guest end -> helper -> viewer */
    snprintf(path, sizeof path, "%s/video.sock", dir);
    int t = unix_stream(path, SOCK_STREAM);
    ok(t >= 0, "the helper's video viewer socket connects");
    int g = -1;
    for (int i = 0; i < 50 && g < 0; i++) {
        g = open("/dev/lg/webos.video", O_WRONLY | O_NONBLOCK | O_CLOEXEC);
        /* the helper dials its ends once a second: a write fails until it has */
        if (g >= 0 && !(events(g, POLLOUT) & POLLOUT)) {
            close(g);
            g = -1;
        }
        if (g < 0)
            usleep(100000);
    }
    ok(g >= 0, "the scaler's port opens with the helper on its other end");
    struct webos_video_packet pk;
    memset(&pk, 0, sizeof pk);
    memcpy(pk.magic, WEBOS_VIDEO_MAGIC, 8);
    pk.bytes = sizeof pk;
    pk.sequence = 42;
    pk.event = WEBOS_VIDEO_RECT;
    pk.screen_w = 1920;
    pk.screen_h = 1080;
    pk.count = 1;
    snprintf(pk.contexts[0].context, sizeof pk.contexts[0].context, "MAIN");
    pk.contexts[0].connected = pk.contexts[0].has_rect = 1;
    pk.contexts[0].w = 960;
    pk.contexts[0].h = 540;
    ok(write(g, &pk, sizeof pk) == (ssize_t)sizeof pk, "a window table written to the port");
    struct webos_video_packet in;
    size_t have = 0;
    p = (struct pollfd){.fd = t, .events = POLLIN};
    while (have < sizeof in && poll(&p, 1, 5000) == 1) {
        ssize_t r = read(t, (char *)&in + have, sizeof in - have);
        if (r <= 0)
            break;
        have += (size_t)r;
    }
    ok(have == sizeof in && !memcmp(&in, &pk, sizeof in), "the viewer receives it whole");
    close(g);
    close(t);
    close(v);
    return failed;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IOLBF, 0);
    printf("# portpair-check (%zu-bit)\n", sizeof(void *) * 8);
    if (argc == 3 && !strcmp(argv[1], "ports"))
        ports(argv[2]);
    else if (argc == 3 && !strcmp(argv[1], "helper"))
        helper(argv[2]);
    else {
        fprintf(stderr, "usage: portpair-check ports PORT | helper DIR\n");
        return 2;
    }
    printf("1..%d\n", n);
    return failed ? 1 : 0;
}
