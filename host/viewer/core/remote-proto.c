// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The byte formats of a VM on another host (remote-proto.h). */
#include "remote-proto.h"

#include <stdio.h>
#include <string.h>

static unsigned le16(const unsigned char *b)
{
    return b[0] | (unsigned)b[1] << 8;
}
static uint32_t le32(const unsigned char *b)
{
    return b[0] | (uint32_t)b[1] << 8 | (uint32_t)b[2] << 16 | (uint32_t)b[3] << 24;
}
static uint32_t be32(const unsigned char *b)
{
    return (uint32_t)b[0] << 24 | (uint32_t)b[1] << 16 | (uint32_t)b[2] << 8 | b[3];
}

int bjvi_parse(const unsigned char *b, size_t n, struct bjvi *h)
{
    if (n < BJVI_HEADER)
        return 0;
    if (memcmp(b, "BJVI", 4) || le32(b + 4) != BJVI_HEADER)
        return -1;
    h->width = le16(b + 8);
    h->height = le16(b + 10);
    h->fps = le16(b + 12);
    h->codec = le16(b + 14);
    h->bitrate = le32(b + 16);
    memcpy(h->encoder, b + 20, 12);
    h->encoder[12] = 0;
    if (!h->width || !h->height || h->width > 8192 || h->height > 8192)
        return -1;
    return 1;
}

int bjvi_unit_parse(const unsigned char *b, size_t n, struct bjvi_unit *u)
{
    if (n < BJVI_UNIT)
        return 0;
    u->length = le32(b);
    u->flags = le32(b + 4);
    u->timestamp = le32(b + 8) | (uint64_t)le32(b + 12) << 32;
    return u->length > BJVI_UNIT_MAX ? -1 : 1;
}

int bjau_parse(const unsigned char *b, size_t n, struct bjau *h)
{
    if (n < BJAU_HEADER)
        return 0;
    if (memcmp(b, "BJAU", 4) || le32(b + 4) != BJAU_HEADER)
        return -1;
    h->rate = le32(b + 8);
    h->channels = le16(b + 12);
    h->format = le16(b + 14);
    if (h->rate != 48000 || h->channels != 2 || (h->format != BJAU_PCM && h->format != BJAU_OPUS))
        return -1;
    return 1;
}

int bjau_packet_length(const unsigned char *b, size_t n)
{
    if (n < 2)
        return 0;
    unsigned len = le16(b);
    return len ? (int)len : -1;
}

void rfbc_init(struct rfbc *c)
{
    memset(c, 0, sizeof *c);
    c->state = RFBC_VERSION;
    c->need = 12;
}

static void put(unsigned char *out, size_t *len, const void *b, size_t n)
{
    memcpy(out + *len, b, n);
    *len += n;
}

static void fail(struct rfbc *c, const char *why)
{
    c->state = RFBC_FAILED;
    c->error = why;
}

/* A whole field of c->need bytes is in c->in: the next step. */
static void step(struct rfbc *c, unsigned char *out, size_t *out_len)
{
    switch (c->state) {
    case RFBC_VERSION:
        if (memcmp(c->in, "RFB 003.", 8)) {
            fail(c, "not an RFB server");
            return;
        }
        put(out, out_len, "RFB 003.008\n", 12);
        c->state = RFBC_TYPES_COUNT;
        c->need = 1;
        return;
    case RFBC_TYPES_COUNT:
        if (!c->in[0]) {
            fail(c, "the server refused the connection");
            return;
        }
        c->state = RFBC_TYPES;
        c->need = c->in[0];
        return;
    case RFBC_TYPES:
        if (!c->none) {
            fail(c, "the server wants authentication (not its local socket?)");
            return;
        }
        put(out, out_len, "\x01", 1);
        c->state = RFBC_RESULT;
        c->need = 4;
        return;
    case RFBC_RESULT:
        if (be32(c->in)) {
            fail(c, "the server refused security type None");
            return;
        }
        put(out, out_len, "\x01", 1); /* ClientInit: shared, never disconnect the others */
        c->state = RFBC_INIT;
        c->need = 24;
        return;
    case RFBC_INIT:
        c->width = (unsigned)c->in[0] << 8 | c->in[1];
        c->height = (unsigned)c->in[2] << 8 | c->in[3];
        c->skip = be32(c->in + 20); /* the desktop name */
        c->state = RFBC_NAME;
        c->need = 0;
        return;
    }
}

int rfbc_feed(struct rfbc *c, const unsigned char *b, size_t n, unsigned char *out, size_t *out_len)
{
    while (n && c->state != RFBC_FAILED) {
        if (c->state == RFBC_READY) {
            return c->state; /* nothing it says matters: dropped */
        }
        if (c->state == RFBC_TYPES) { /* up to 255 types: looked at, not kept */
            size_t k = c->need - c->have < n ? c->need - c->have : n;
            c->none |= memchr(b, 1, k) != NULL;
            c->have += k;
            b += k;
            n -= k;
            if (c->have == c->need) {
                c->have = 0;
                step(c, out, out_len);
            }
            continue;
        }
        if (c->state == RFBC_NAME) {
            size_t k = c->skip < n ? c->skip : n;
            c->skip -= (uint32_t)k;
            b += k;
            n -= k;
            if (!c->skip) {
                static const char pause[] = RFBC_PAUSE;
                unsigned char cut[8] = {6, 0, 0, 0, 0, 0, 0, sizeof pause - 1};
                put(out, out_len, cut, sizeof cut);
                put(out, out_len, pause, sizeof pause - 1);
                c->state = RFBC_READY;
            }
            continue;
        }
        size_t k = c->need - c->have < n ? c->need - c->have : n;
        memcpy(c->in + c->have, b, k);
        c->have += k;
        b += k;
        n -= k;
        if (c->have == c->need) {
            c->have = 0;
            step(c, out, out_len);
        }
    }
    /* a name of length 0: ready without another byte */
    if (c->state == RFBC_NAME && !c->skip) {
        static const char pause[] = RFBC_PAUSE;
        unsigned char cut[8] = {6, 0, 0, 0, 0, 0, 0, sizeof pause - 1};
        put(out, out_len, cut, sizeof cut);
        put(out, out_len, pause, sizeof pause - 1);
        c->state = RFBC_READY;
    }
    return c->state;
}

size_t rfbc_key(unsigned char out[12], unsigned qnum, int down)
{
    memset(out, 0, 12);
    out[0] = 255; /* QEMU client message */
    out[1] = 0;   /* extended key event */
    out[3] = down ? 1 : 0;
    /* keysym 0: neatvnc gives beanjar-vnc's key_code_fn the evdev code alone */
    out[8] = (unsigned char)(qnum >> 24);
    out[9] = (unsigned char)(qnum >> 16);
    out[10] = (unsigned char)(qnum >> 8);
    out[11] = (unsigned char)qnum;
    return 12;
}

size_t rfbc_pointer(unsigned char out[6], unsigned x, unsigned y, unsigned buttons)
{
    out[0] = 5;
    out[1] = (unsigned char)buttons;
    out[2] = (unsigned char)(x >> 8);
    out[3] = (unsigned char)x;
    out[4] = (unsigned char)(y >> 8);
    out[5] = (unsigned char)y;
    return 6;
}

static int line(size_t n, int len)
{
    return len < 0 || (size_t)len >= n ? -1 : len;
}

int remote_line_ir(char *b, size_t n, unsigned code, int down)
{
    return line(n, snprintf(b, n, "%s 0x%x\n", down ? "down" : "up", code));
}

int remote_line_pointer(char *b, size_t n, unsigned x, unsigned y, unsigned buttons,
                        unsigned frame_w, unsigned frame_h)
{
    return line(n, snprintf(b, n, "pointer %u %u %u %ux%u\n", x, y, buttons & 7, frame_w, frame_h));
}

int remote_line_touch(char *b, size_t n, unsigned kind, unsigned slot, unsigned x, unsigned y,
                      unsigned frame_w, unsigned frame_h)
{
    static const char *const kinds[] = {"begin", "move", "end", "cancel"};
    if (kind > 3)
        return -1;
    return line(
        n, snprintf(b, n, "touch %s %u %u %u %ux%u\n", kinds[kind], slot, x, y, frame_w, frame_h));
}

int remote_said(const char *text, int *degrees)
{
    int d;
    char tail;
    if (sscanf(text, "rotation %d%c", &d, &tail) == 1) {
        *degrees = d;
        return 1;
    }
    if (!strcmp(text, "ready"))
        return 2;
    if (!strncmp(text, "error:", 6))
        return 3;
    return 0;
}
