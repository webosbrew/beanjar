// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef VIEWER_REMOTE_PROTO_H
#define VIEWER_REMOTE_PROTO_H
/* The byte formats of a VM on another host (remote.h), without I/O: what beanjar-vnc serves
 * through `beanjar vnc video-pipe`, `vnc audio-pipe` and `vnc pipe` (host/vnc/video.h, audio.h;
 * docs/dev/architecture/vnc.md), and the RFB client that only types keys. Tested by
 * tests/unit/viewer/check-remote-proto.c. */
#include <stddef.h>
#include <stdint.h>

/* The video socket's 32-byte header: "BJVI", u32 32, u16 width, u16 height, u16 fps, u16 codec
 * (1: H.264), u32 bitrate (kbit/s), char encoder[12], all little-endian. */
#define BJVI_HEADER 32
#define BJVI_H264   1
struct bjvi {
    unsigned width, height, fps, codec, bitrate;
    char encoder[13];
};
/* 1 with h filled, 0 when fewer than BJVI_HEADER bytes are there, -1 for another stream. */
int bjvi_parse(const unsigned char *b, size_t n, struct bjvi *h);
/* A unit's 16-byte head: u32 length, u32 flags (1: keyframe), u64 timestamp (us since beanjar-vnc
 * started), then length bytes of Annex-B. */
#define BJVI_UNIT     16
#define BJVI_KEY      1
#define BJVI_UNIT_MAX (16u << 20) /* a unit larger than this is a broken stream */
struct bjvi_unit {
    uint32_t length, flags;
    uint64_t timestamp;
};
/* 1 with u filled, 0 when fewer than BJVI_UNIT bytes are there, -1 for a length over the limit. */
int bjvi_unit_parse(const unsigned char *b, size_t n, struct bjvi_unit *u);

/* The audio socket's 16-byte header: "BJAU", u32 16, u32 rate, u16 channels, u16 format (1 PCM,
 * 2 Opus). PCM is s16le interleaved; an Opus packet is a u16 little-endian length and the packet.
 */
#define BJAU_HEADER 16
#define BJAU_PCM    1
#define BJAU_OPUS   2
struct bjau {
    unsigned rate, channels, format;
};
/* As bjvi_parse; -1 also for a rate, channel count or format this client cannot play. */
int bjau_parse(const unsigned char *b, size_t n, struct bjau *h);
/* An Opus packet's u16 length: the packet's bytes, or 0 when fewer than 2 bytes are there (a
 * length of 0 is returned as -1: never sent, a broken stream). */
int bjau_packet_length(const unsigned char *b, size_t n);

/* The RFB client of beanjar-vnc's local socket (no authentication), for the keyboard only: it
 * takes RFB 3.8 and security type None, sends ClientInit shared, and after ServerInit the pause
 * marker beanjar:rfb-pause (docs/dev/architecture/web-viewer.md, "No RFB picture under H.264"),
 * so beanjar-vnc composes no frames for it; it never asks for a framebuffer update, so the server
 * sends nothing but an occasional ServerCutText, which is read and dropped. */
enum {
    RFBC_VERSION,
    RFBC_TYPES_COUNT,
    RFBC_TYPES,
    RFBC_RESULT,
    RFBC_INIT,
    RFBC_NAME,
    RFBC_READY,
    RFBC_FAILED
};
struct rfbc {
    int state;
    unsigned char in[24];
    size_t have, need;
    uint32_t skip; /* bytes still to drop: the security types, the name, and once ready all */
    int none;      /* the server offers security type None */
    unsigned width, height;
    const char *error; /* RFBC_FAILED: why */
};
#define RFBC_PAUSE "beanjar:rfb-pause"
void rfbc_init(struct rfbc *c);
/* Takes n bytes from the server; what to send back is appended to out (room for 64 bytes a call
 * is enough) and *out_len grown. Returns the state. */
int rfbc_feed(struct rfbc *c, const unsigned char *b, size_t n, unsigned char *out,
              size_t *out_len);
/* QEMU's extended key event (12 bytes): neatvnc takes it without SetEncodings and hands the key
 * on as an evdev code (its qnum table). qnum: XT set 1, E0 keys as bit 7. */
size_t rfbc_key(unsigned char out[12], unsigned qnum, int down);
/* PointerEvent (6 bytes): buttons as RFB's mask (bit 0 left, 3 and 4 the wheel). */
size_t rfbc_pointer(unsigned char out[6], unsigned x, unsigned y, unsigned buttons);

/* `beanjar remote pipe`'s lines (host/core/beanjar/display/pipe.py): written into line, which has
 * room for n bytes; the length, newline included. */
int remote_line_ir(char *line, size_t n, unsigned code, int down);
int remote_line_pointer(char *line, size_t n, unsigned x, unsigned y, unsigned buttons,
                        unsigned frame_w, unsigned frame_h);
/* kind 0 begin, 1 move, 2 end, 3 cancel (input.h's INPUT_TOUCH_*); -1 for another kind */
int remote_line_touch(char *line, size_t n, unsigned kind, unsigned slot, unsigned x, unsigned y,
                      unsigned frame_w, unsigned frame_h);
/* What a line remote pipe says means: "rotation N" gives N in *degrees and returns 1; "ready" 2;
 * "error: ..." 3; anything else 0. */
int remote_said(const char *line, int *degrees);
#endif
