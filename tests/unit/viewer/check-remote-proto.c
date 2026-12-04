// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* A VM on another host's byte formats (host/viewer/core/remote-proto.c): beanjar-vnc's video and
 * audio headers and units as host/vnc/video.h and audio.h make them, the RFB client's handshake
 * against neatvnc's bytes on the local socket (fed whole and a byte at a time), its key and
 * pointer messages, and remote pipe's lines. */
#include "../../../host/viewer/core/remote-proto.h"

#include <stdio.h>
#include <string.h>

static int failures;
#define CHECK(c)                                                                                   \
    do {                                                                                           \
        if (!(c)) {                                                                                \
            printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c);                                    \
            failures++;                                                                            \
        }                                                                                          \
    } while (0)

static void le(unsigned char *b, unsigned long long v, int n)
{
    for (int i = 0; i < n; i++)
        b[i] = (unsigned char)(v >> (8 * i));
}

static void video(void)
{
    unsigned char h[BJVI_HEADER] = "BJVI";
    le(h + 4, 32, 4);
    le(h + 8, 1280, 2);
    le(h + 10, 720, 2);
    le(h + 12, 60, 2);
    le(h + 14, 1, 2);
    le(h + 16, 10000, 4);
    memcpy(h + 20, "x264", 4);
    struct bjvi v;
    CHECK(bjvi_parse(h, 31, &v) == 0);
    CHECK(bjvi_parse(h, sizeof h, &v) == 1);
    CHECK(v.width == 1280 && v.height == 720 && v.fps == 60 && v.codec == BJVI_H264);
    CHECK(v.bitrate == 10000 && !strcmp(v.encoder, "x264"));
    memcpy(h + 20, "abcdefghijkl", 12); /* a 12-letter name: no NUL in the header */
    CHECK(bjvi_parse(h, sizeof h, &v) == 1 && !strcmp(v.encoder, "abcdefghijkl"));
    h[3] = 'X';
    CHECK(bjvi_parse(h, sizeof h, &v) == -1);
    h[3] = 'I';
    le(h + 8, 0, 2);
    CHECK(bjvi_parse(h, sizeof h, &v) == -1);

    unsigned char u[BJVI_UNIT];
    le(u, 4321, 4);
    le(u + 4, BJVI_KEY, 4);
    le(u + 8, 0x123456789abULL, 8);
    struct bjvi_unit unit;
    CHECK(bjvi_unit_parse(u, 15, &unit) == 0);
    CHECK(bjvi_unit_parse(u, sizeof u, &unit) == 1);
    CHECK(unit.length == 4321 && unit.flags == BJVI_KEY && unit.timestamp == 0x123456789abULL);
    le(u, BJVI_UNIT_MAX + 1ull, 4);
    CHECK(bjvi_unit_parse(u, sizeof u, &unit) == -1);
}

static void audio(void)
{
    unsigned char h[BJAU_HEADER] = "BJAU";
    le(h + 4, 16, 4);
    le(h + 8, 48000, 4);
    le(h + 12, 2, 2);
    le(h + 14, BJAU_OPUS, 2);
    struct bjau a;
    CHECK(bjau_parse(h, 15, &a) == 0);
    CHECK(bjau_parse(h, sizeof h, &a) == 1 && a.format == BJAU_OPUS);
    le(h + 14, BJAU_PCM, 2);
    CHECK(bjau_parse(h, sizeof h, &a) == 1 && a.format == BJAU_PCM);
    le(h + 14, 3, 2);
    CHECK(bjau_parse(h, sizeof h, &a) == -1);
    le(h + 14, BJAU_OPUS, 2);
    le(h + 8, 44100, 4);
    CHECK(bjau_parse(h, sizeof h, &a) == -1);
    unsigned char p[2] = {0x2c, 0x01};
    CHECK(bjau_packet_length(p, 1) == 0);
    CHECK(bjau_packet_length(p, 2) == 300);
    p[0] = p[1] = 0;
    CHECK(bjau_packet_length(p, 2) == -1);
}

/* What neatvnc sends on beanjar-vnc's --local socket: its version, one security type (None), the
 * result word, ServerInit with a name, then a ServerCutText the client drops. */
static size_t server(unsigned char *b)
{
    size_t n = 0;
    memcpy(b + n, "RFB 003.008\n", 12);
    n += 12;
    b[n++] = 1;
    b[n++] = 1;
    memset(b + n, 0, 4);
    n += 4;
    unsigned char init[24] = {0x05, 0x00, 0x02, 0xd0}; /* 1280x720 */
    init[23] = 2;                                      /* the name's length */
    memcpy(b + n, init, 24);
    n += 24;
    memcpy(b + n, "tv", 2);
    n += 2;
    static const unsigned char cut[] = {3, 0, 0, 0, 0, 0, 0, 1, 'x'};
    memcpy(b + n, cut, sizeof cut);
    return n + sizeof cut;
}

static const unsigned char CLIENT[] = "RFB 003.008\n\x01\x01"
                                      "\x06\x00\x00\x00\x00\x00\x00\x11" RFBC_PAUSE;

static void rfb(int bytewise)
{
    unsigned char in[128], out[256];
    size_t n = server(in), len = 0;
    struct rfbc c;
    rfbc_init(&c);
    int state = RFBC_VERSION;
    if (bytewise)
        for (size_t i = 0; i < n; i++)
            state = rfbc_feed(&c, in + i, 1, out, &len);
    else
        state = rfbc_feed(&c, in, n, out, &len);
    CHECK(state == RFBC_READY);
    CHECK(c.width == 1280 && c.height == 720);
    CHECK(len == sizeof CLIENT - 1 && !memcmp(out, CLIENT, len));
}

static void rfb_refused(void)
{
    unsigned char out[64];
    size_t len = 0;
    struct rfbc c;
    rfbc_init(&c);
    /* a server that offers VNC authentication (2) and RSA-AES (129) only */
    static const unsigned char auth[] = "RFB 003.008\n\x02\x02\x81";
    CHECK(rfbc_feed(&c, auth, sizeof auth - 1, out, &len) == RFBC_FAILED && c.error);
    rfbc_init(&c);
    len = 0;
    CHECK(rfbc_feed(&c, (const unsigned char *)"HTTP/1.1 400", 12, out, &len) == RFBC_FAILED);
    CHECK(len == 0);
}

static void messages(void)
{
    unsigned char m[12];
    /* the Left arrow: qnum 0xcb, which neatvnc's table makes KEY_LEFT */
    static const unsigned char key[12] = {255, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0xcb};
    CHECK(rfbc_key(m, 0xcb, 1) == 12 && !memcmp(m, key, 12));
    CHECK(rfbc_key(m, 0xcb, 0) == 12 && m[3] == 0);
    static const unsigned char ptr[6] = {5, 8, 0x02, 0x80, 0x01, 0x68};
    CHECK(rfbc_pointer(m, 640, 360, 8) == 6 && !memcmp(m, ptr, 6));

    char line[64];
    CHECK(remote_line_ir(line, sizeof line, 0x7c, 1) == 10 && !strcmp(line, "down 0x7c\n"));
    CHECK(remote_line_ir(line, sizeof line, 0xdb30, 0) > 0 && !strcmp(line, "up 0xdb30\n"));
    CHECK(remote_line_pointer(line, sizeof line, 10, 20, 9, 1280, 720) > 0 &&
          !strcmp(line, "pointer 10 20 1 1280x720\n"));
    CHECK(remote_line_touch(line, sizeof line, 1, 3, 5, 6, 1920, 1080) > 0 &&
          !strcmp(line, "touch move 3 5 6 1920x1080\n"));
    CHECK(remote_line_touch(line, sizeof line, 4, 0, 0, 0, 1, 1) == -1);
    CHECK(remote_line_pointer(line, 8, 10, 20, 0, 1280, 720) == -1); /* no room */
    int d = -1;
    CHECK(remote_said("rotation 270", &d) == 1 && d == 270);
    CHECK(remote_said("ready", &d) == 2);
    CHECK(remote_said("error: not 'down CODE' or 'up CODE': probe", &d) == 3);
    CHECK(remote_said("rotation 9x", &d) == 0);
}

int main(void)
{
    video();
    audio();
    rfb(0);
    rfb(1);
    rfb_refused();
    messages();
    if (failures)
        return 1;
    printf("ok\n");
    return 0;
}
