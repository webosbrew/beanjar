#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the audio CPU pump (guest/initramfs/src/virtio-adsp.c) on the host and check it: a
session's OPEN takes a port and its messages go there whole; the host's answers come back to the
device one message per frame, a message the port splits held until it is whole; CLOSE gives the
port back; and with no port free, or a port whose host end is gone, the session is refused (a
frame of length 0) so rtk.ko falls back to silence, and nothing queued after the refused OPEN
reaches a port."""

import subprocess
from pathlib import Path

TOP = Path(__file__).resolve().parents[3]
SOURCE = TOP / "guest/initramfs/src/virtio-adsp.c"


def test_pump(tmp_path):
    source = SOURCE.read_text()
    section = source[source.index("/* ---- the pump:") : source.index("/* ---- end of the pump")]
    runner = tmp_path / "runner.c"
    runner.write_text(
        f"""
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>
#include "{TOP}/include/rtk-adsp-link.h"
#include "{TOP}/include/webos-media.h"
"""
        + section
        + r"""
static int ports_free, host_end = -1; /* the next port's host end */
static int open_port(void)
{
    int sp[2];
    if (!ports_free)
        return -1;
    ports_free--;
    assert(socketpair(AF_UNIX, SOCK_STREAM, 0, sp) == 0);
    fcntl(sp[0], F_SETFL, O_NONBLOCK);
    host_end = sp[1];
    return sp[0];
}

/* a WSM2 message of type with n payload bytes of x */
static size_t message(unsigned char *out, uint16_t type, uint32_t seq, size_t n)
{
    struct webos_media_header h = {.magic = WEBOS_MEDIA_MAGIC, .type = type, .size = (uint32_t)n,
                                   .sequence = seq, .clock = WEBOS_MEDIA_NONE};
    h.check = webos_media_check(&h);
    memcpy(out, &h, sizeof h);
    memset(out + sizeof h, 'x', n);
    return sizeof h + n;
}

static void frame(int dev, uint32_t channel, uint16_t type, uint32_t seq, size_t n)
{
    unsigned char m[256 + sizeof(struct rtk_adsp_frame)];
    size_t len = message(m + sizeof(struct rtk_adsp_frame), type, seq, n);
    struct rtk_adsp_frame f = {channel, (uint32_t)len};
    memcpy(m, &f, sizeof f);
    assert(write(dev, m, sizeof f + len) == (ssize_t)(sizeof f + len));
}

/* the next frame the pump wrote to the device: its channel and length */
static int next(int dev, uint32_t *channel, uint32_t *len, unsigned char *msg)
{
    struct pollfd p = {dev, POLLIN, 0};
    struct rtk_adsp_frame f;
    if (poll(&p, 1, 0) <= 0)
        return 0;
    assert(read(dev, &f, sizeof f) == sizeof f);
    if (f.len)
        assert(read(dev, msg, f.len) == (ssize_t)f.len);
    *channel = f.channel;
    *len = f.len;
    return 1;
}

static int readable(int fd)
{
    struct pollfd p = {fd, POLLIN, 0};
    return poll(&p, 1, 0) > 0;
}

int main(void)
{
    int dev[2];
    unsigned char msg[4096], buf[4096];
    uint32_t ch, len;
    struct pump u;
    assert(socketpair(AF_UNIX, SOCK_STREAM, 0, dev) == 0);
    pump_init(&u, dev[0], open_port);

    /* no port free: the OPEN is refused, what follows it goes nowhere */
    ports_free = 0;
    frame(dev[1], 7, WEBOS_MEDIA_OPEN, 1, 48);
    frame(dev[1], 7, WEBOS_MEDIA_CAPS, 2, 20);
    assert(pump_step(&u, 0) == 0);
    assert(next(dev[1], &ch, &len, msg) && ch == 7 && len == 0);
    assert(!next(dev[1], &ch, &len, msg));
    assert(u.refused == 1 && u.carried == 0);

    /* a port: OPEN, CAPS and a BUFFER reach it whole */
    ports_free = 1;
    frame(dev[1], 8, WEBOS_MEDIA_OPEN, 1, 48);
    frame(dev[1], 8, WEBOS_MEDIA_CAPS, 2, 20);
    frame(dev[1], 8, WEBOS_MEDIA_BUFFER, 3, 100);
    assert(pump_step(&u, 0) == 0);
    int host = host_end;
    size_t want = 3 * sizeof(struct webos_media_header) + 48 + 20 + 100;
    assert(read(host, buf, sizeof buf) == (ssize_t)want);
    assert(u.carried == 3);

    /* the host's answer, split across two writes: one frame once it is whole */
    size_t n = message(msg, WEBOS_MEDIA_PICTURE, 1, 200);
    assert(write(host, msg, 30) == 30);
    assert(pump_step(&u, 0) == 0);
    assert(!next(dev[1], &ch, &len, buf));
    assert(write(host, msg + 30, n - 30) == (ssize_t)(n - 30));
    assert(pump_step(&u, 0) == 0);
    assert(next(dev[1], &ch, &len, buf) && ch == 8 && len == n && !memcmp(buf, msg, n));

    /* a second session while the only port is taken: refused */
    frame(dev[1], 9, WEBOS_MEDIA_OPEN, 1, 48);
    assert(pump_step(&u, 0) == 0);
    assert(next(dev[1], &ch, &len, buf) && ch == 9 && len == 0);

    /* CLOSE: carried, then the port is given back (the host end reads its end) */
    frame(dev[1], 8, WEBOS_MEDIA_CLOSE, 4, 0);
    assert(pump_step(&u, 0) == 0);
    assert(read(host, buf, sizeof buf) == (ssize_t)sizeof(struct webos_media_header));
    assert(read(host, buf, sizeof buf) == 0);
    close(host);
    for (int i = 0; i < SESSIONS; i++)
        assert(!u.s[i].channel);

    /* the host end gone mid-session: refused, the port given back */
    ports_free = 1;
    frame(dev[1], 10, WEBOS_MEDIA_OPEN, 1, 48);
    assert(pump_step(&u, 0) == 0);
    host = host_end;
    assert(read(host, buf, sizeof buf) > 0);
    close(host);
    assert(pump_step(&u, 0) == 0);
    assert(next(dev[1], &ch, &len, buf) && ch == 10 && len == 0);
    for (int i = 0; i < SESSIONS; i++)
        assert(!u.s[i].channel);

    /* the pump's end gives every port back */
    ports_free = 1;
    frame(dev[1], 11, WEBOS_MEDIA_OPEN, 1, 48);
    assert(pump_step(&u, 0) == 0);
    host = host_end;
    assert(read(host, buf, sizeof buf) > 0);
    pump_end(&u);
    assert(read(host, buf, sizeof buf) == 0);
    assert(!readable(dev[1]));

    /* the device gone: the pump stops */
    close(dev[1]);
    assert(pump_step(&u, 0) == -1);
    puts("ok");
    return 0;
}
"""
    )
    exe = tmp_path / "runner"
    subprocess.run(
        ["cc", "-std=gnu11", "-Wall", "-Werror", "-o", str(exe), str(runner)], check=True
    )
    out = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "ok"
