// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The byte streams between hosts against tests/contract/fixtures (`check-contract-streams DIR`):
 * beanjar-vnc's side (host/vnc/stream-proto.c, the remote socket's session host/vnc/remote.c)
 * writes and takes exactly the fixtures' requests, headers, markers and lines, and the viewer
 * core's side (host/viewer/core/remote-proto.c) reads and writes the same. TAP output. */
#define _POSIX_C_SOURCE 200809L
#include "../../host/viewer/core/remote-proto.h"
#include "../../host/vnc/remote.h"
#include "../../host/vnc/stream-proto.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int checks, failures;
static const char *fixture = "";
static int line_no;
#define CHECK(c)                                                                                   \
    do {                                                                                           \
        checks++;                                                                                  \
        if (!(c)) {                                                                                \
            printf("not ok %d - %s:%d: %s (%s:%d: bump compat.PROTOCOL if this change is meant, "  \
                   "tests/contract)\n",                                                            \
                   checks, fixture, line_no, #c, __FILE__, __LINE__);                              \
            failures++;                                                                            \
        } else {                                                                                   \
            printf("ok %d - %s:%d\n", checks, fixture, line_no);                                   \
        }                                                                                          \
    } while (0)

/* The fixture's lines, comments and blank lines left out: kind, the rest. */
struct line {
    char kind[16];
    char rest[512];
    int no;
};
static int load(const char *dir, const char *name, struct line *out, int max)
{
    char path[1024];
    snprintf(path, sizeof path, "%s/%s", dir, name);
    FILE *f = fopen(path, "r");
    if (!f) {
        printf("Bail out! no fixture %s\n", path);
        exit(1);
    }
    char buf[600];
    int n = 0, no = 0;
    while (fgets(buf, sizeof buf, f) && n < max) {
        no++;
        buf[strcspn(buf, "\n")] = 0;
        if (!buf[0] || buf[0] == '#')
            continue;
        char *sp = strchr(buf, ' ');
        size_t k = sp ? (size_t)(sp - buf) : strlen(buf);
        if (k >= sizeof out[n].kind)
            k = sizeof out[n].kind - 1;
        memcpy(out[n].kind, buf, k);
        out[n].kind[k] = 0;
        snprintf(out[n].rest, sizeof out[n].rest, "%s", sp ? sp + 1 : "");
        out[n].no = no;
        n++;
    }
    fclose(f);
    fixture = name;
    return n;
}

static size_t unhex(const char *hex, unsigned char *out, size_t max)
{
    size_t n = 0;
    while (hex[0] && hex[1] && hex[0] != ' ' && n < max) {
        unsigned v;
        if (sscanf(hex, "%2x", &v) != 1)
            break;
        out[n++] = (unsigned char)v;
        hex += 2;
    }
    return n;
}

static void video(const char *dir)
{
    struct line l[64];
    int n = load(dir, "video.txt", l, 64);
    for (int i = 0; i < n; i++) {
        line_no = l[i].no;
        if (!strcmp(l[i].kind, "request") || !strcmp(l[i].kind, "refuse")) {
            int want = 0, bitrate = -1;
            const char *text = l[i].rest;
            if (l[i].kind[2] == 'q') { /* request BITRATE LINE */
                want = atoi(text);
                text = strchr(text, ' ') + 1;
            }
            char copy[sizeof l[i].rest];
            snprintf(copy, sizeof copy, "%s", text);
            int r = stream_video_request(copy, &bitrate);
            CHECK(want ? r == 0 && bitrate == want : r < 0);
        } else if (!strcmp(l[i].kind, "header")) {
            char hex[80], enc[16];
            unsigned w, h, fps, bitrate;
            CHECK(sscanf(l[i].rest, "%79s %u %u %u %u %15s", hex, &w, &h, &fps, &bitrate, enc) ==
                  6);
            unsigned char want[STREAM_VIDEO_HEADER], got[STREAM_VIDEO_HEADER];
            CHECK(unhex(hex, want, sizeof want) == STREAM_VIDEO_HEADER);
            stream_video_header(got, w, h, fps, bitrate, enc);
            CHECK(!memcmp(got, want, sizeof got));
            struct bjvi v;
            CHECK(bjvi_parse(want, sizeof want, &v) == 1 && v.width == w && v.height == h &&
                  v.fps == fps && v.codec == BJVI_H264 && v.bitrate == bitrate &&
                  !strcmp(v.encoder, enc));
            CHECK(bjvi_parse(want, sizeof want - 1, &v) == 0);
        } else if (!strcmp(l[i].kind, "unit")) {
            char hex[80];
            unsigned length, key;
            unsigned long long ts;
            CHECK(sscanf(l[i].rest, "%79s %u %u %llu", hex, &length, &key, &ts) == 4);
            unsigned char want[STREAM_VIDEO_UNIT], got[STREAM_VIDEO_UNIT];
            CHECK(unhex(hex, want, sizeof want) == STREAM_VIDEO_UNIT);
            stream_video_unit(got, length, (int)key, ts);
            CHECK(!memcmp(got, want, sizeof got));
            struct bjvi_unit u;
            CHECK(bjvi_unit_parse(want, sizeof want, &u) == 1 && u.length == length &&
                  u.flags == (key ? BJVI_KEY : 0u) && u.timestamp == ts);
        } else {
            CHECK(!"a line of an unknown kind");
        }
    }
    CHECK(STREAM_VIDEO_HEADER == BJVI_HEADER && STREAM_VIDEO_UNIT == BJVI_UNIT);
}

static void audio(const char *dir)
{
    struct line l[32];
    int n = load(dir, "audio.txt", l, 32);
    for (int i = 0; i < n; i++) {
        line_no = l[i].no;
        if (!strcmp(l[i].kind, "request")) {
            int format = atoi(l[i].rest);
            CHECK(stream_audio_request(strchr(l[i].rest, ' ') + 1) == format);
        } else if (!strcmp(l[i].kind, "refuse")) {
            CHECK(stream_audio_request(l[i].rest) == 0);
        } else if (!strcmp(l[i].kind, "header")) {
            int format = atoi(l[i].rest);
            unsigned char want[STREAM_AUDIO_HEADER], got[STREAM_AUDIO_HEADER];
            CHECK(unhex(strchr(l[i].rest, ' ') + 1, want, sizeof want) == STREAM_AUDIO_HEADER);
            stream_audio_header(got, format);
            CHECK(!memcmp(got, want, sizeof got));
            struct bjau a;
            CHECK(bjau_parse(want, sizeof want, &a) == 1 && a.rate == 48000 && a.channels == 2 &&
                  a.format == (unsigned)format);
        } else {
            CHECK(!"a line of an unknown kind");
        }
    }
    CHECK(STREAM_AUDIO_HEADER == BJAU_HEADER && STREAM_AUDIO_OPUS == BJAU_OPUS &&
          STREAM_AUDIO_PCM == BJAU_PCM);
}

static void rfb(const char *dir)
{
    struct line l[32];
    int n = load(dir, "rfb.txt", l, 32);
    for (int i = 0; i < n; i++) {
        line_no = l[i].no;
        const char *r = l[i].rest;
        if (!strcmp(l[i].kind, "version")) {
            /* the client takes the server's version and answers with the same */
            struct rfbc c;
            rfbc_init(&c);
            char ver[16];
            snprintf(ver, sizeof ver, "%.14s\n", r);
            unsigned char out[64];
            size_t len = 0;
            CHECK(rfbc_feed(&c, (const unsigned char *)ver, 12, out, &len) != RFBC_FAILED &&
                  len == 12 && !memcmp(out, ver, 12));
        } else if (!strcmp(l[i].kind, "marker")) {
            char name[16], text[64];
            CHECK(sscanf(r, "%15s %63s", name, text) == 2);
            const char *ours = !strcmp(name, "pause")    ? STREAM_RFB_PAUSE
                               : !strcmp(name, "resume") ? STREAM_RFB_RESUME
                               : !strcmp(name, "planes") ? STREAM_RFB_PLANES
                               : !strcmp(name, "ask")    ? STREAM_RFB_PLANES_ASK
                                                         : "";
            CHECK(!strcmp(ours, text));
            if (!strcmp(name, "pause"))
                CHECK(!strcmp(RFBC_PAUSE, text));
        } else if (!strcmp(l[i].kind, "answer")) {
            CHECK(!strncmp(r, STREAM_RFB_PLANES, strlen(STREAM_RFB_PLANES)));
        } else if (!strcmp(l[i].kind, "key")) {
            unsigned qnum, down;
            char hex[64];
            CHECK(sscanf(r, "%u %u %63s", &qnum, &down, hex) == 3);
            unsigned char want[12], got[12];
            CHECK(unhex(hex, want, sizeof want) == 12);
            CHECK(rfbc_key(got, qnum, (int)down) == 12 && !memcmp(got, want, 12));
        } else if (!strcmp(l[i].kind, "pointer")) {
            unsigned x, y, buttons;
            char hex[64];
            CHECK(sscanf(r, "%u %u %u %63s", &x, &y, &buttons, hex) == 4);
            unsigned char want[6], got[6];
            CHECK(unhex(hex, want, sizeof want) == 6);
            CHECK(rfbc_pointer(got, x, y, buttons) == 6 && !memcmp(got, want, 6));
        } else {
            CHECK(!"a line of an unknown kind");
        }
    }
}

static int op_ir(void *u, unsigned code, int down)
{
    (void)u, (void)code, (void)down;
    return 0;
}
static int op_display(void *u, unsigned *w, unsigned *h)
{
    (void)u;
    *w = 1280;
    *h = 720;
    return 1;
}
static void op_pointer(void *u, unsigned x, unsigned y, unsigned buttons)
{
    (void)u, (void)x, (void)y, (void)buttons;
}
static void op_touch(void *u, unsigned kind, unsigned slot, unsigned x, unsigned y)
{
    (void)u, (void)kind, (void)slot, (void)x, (void)y;
}

/* A client line the viewer core writes, if it is of a form it writes: 1 when it writes it so. */
static int core_writes(const char *line)
{
    char buf[128], frame[32];
    unsigned code, x, y, b, w, h, slot;
    char kind[16];
    if (sscanf(line, "down 0x%x", &code) == 1 || sscanf(line, "up 0x%x", &code) == 1) {
        int n = remote_line_ir(buf, sizeof buf, code, line[0] == 'd');
        return n > 0 && !strncmp(buf, line, (size_t)n - 1) && strlen(line) == (size_t)n - 1;
    }
    if (sscanf(line, "pointer %u %u %u %31s", &x, &y, &b, frame) == 4 && b <= 7 &&
        sscanf(frame, "%ux%u", &w, &h) == 2) {
        int n = remote_line_pointer(buf, sizeof buf, x, y, b, w, h);
        return n > 0 && !strncmp(buf, line, (size_t)n - 1) && strlen(line) == (size_t)n - 1;
    }
    if (sscanf(line, "touch %15s %u %u %u %31s", kind, &slot, &x, &y, frame) == 5 &&
        sscanf(frame, "%ux%u", &w, &h) == 2) {
        static const char *const kinds[] = {"begin", "move", "end", "cancel"};
        for (unsigned k = 0; k < 4; k++)
            if (!strcmp(kind, kinds[k])) {
                int n = remote_line_touch(buf, sizeof buf, k, slot, x, y, w, h);
                return n > 0 && !strncmp(buf, line, (size_t)n - 1) && strlen(line) == (size_t)n - 1;
            }
    }
    return -1; /* not a form the core writes */
}

static void remote_lines(const char *dir)
{
    struct line l[64];
    int n = load(dir, "remote.txt", l, 64);
    struct remote_ops ops = {.ir = op_ir,
                             .display = op_display,
                             .pointer = op_pointer,
                             .touch = op_touch,
                             .has_touch = 1};
    struct remote_session s;
    remote_session_init(&s, &ops);
    char said[4 * REMOTE_LINE_MAX] = REMOTE_READY; /* what the host has said, not yet matched */
    int wrote = 0;
    for (int i = 0; i < n; i++) {
        line_no = l[i].no;
        char out[REMOTE_LINE_MAX];
        if (!strcmp(l[i].kind, ">")) {
            CHECK(!said[0]); /* every line the host said was in the fixture before this */
            size_t len = remote_session_line(&s, l[i].rest, out, sizeof out);
            snprintf(said, sizeof said, "%.*s", (int)len, out);
            int core = core_writes(l[i].rest);
            if (core >= 0) {
                CHECK(core == 1);
                wrote++;
            }
        } else if (!strcmp(l[i].kind, "@")) {
            int angle = -1;
            CHECK(sscanf(l[i].rest, "rotation %d", &angle) == 1);
            size_t len = remote_session_rotation(&s, angle, out, sizeof out);
            snprintf(said, sizeof said, "%.*s", (int)len, out);
        } else if (!strcmp(l[i].kind, "<")) {
            char want[sizeof l[i].rest + 2];
            snprintf(want, sizeof want, "%s\n", l[i].rest);
            CHECK(!strncmp(said, want, strlen(want)));
            memmove(said, said + strlen(want), strlen(said) - strlen(want) + 1);
            int degrees = -1, kind = remote_said(l[i].rest, &degrees);
            CHECK(kind == (!strcmp(l[i].rest, "ready")          ? 2
                           : !strncmp(l[i].rest, "rotation", 8) ? 1
                           : !strncmp(l[i].rest, "error: ", 7)  ? 3
                                                                : 0));
            if (kind == 1)
                CHECK(degrees == atoi(l[i].rest + 9));
        } else {
            CHECK(!"a line of an unknown kind");
        }
    }
    line_no = 0;
    CHECK(!said[0]);
    CHECK(wrote >= 3); /* the core's own forms are in the fixture */
}

int main(int argc, char **argv)
{
    if (argc != 2) {
        fprintf(stderr, "usage: check-contract-streams FIXTURES-DIR\n");
        return 2;
    }
    video(argv[1]);
    audio(argv[1]);
    rfb(argv[1]);
    remote_lines(argv[1]);
    printf("1..%d\n", checks);
    return failures ? 1 : 0;
}
