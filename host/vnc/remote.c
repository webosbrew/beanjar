// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#define _POSIX_C_SOURCE 200809L
/* `beanjar remote pipe`'s line protocol (remote.h), as display/pipe.py's remote_pipe speaks it. */
#include "remote.h"

#include <ctype.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define WORDS 8

static size_t say(char *out, size_t n, const char *fmt, ...) __attribute__((format(printf, 3, 4)));
static size_t say(char *out, size_t n, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int r = vsnprintf(out, n, fmt, ap);
    va_end(ap);
    if (r < 0)
        return 0;
    size_t len = (size_t)r;
    if (len > n - 2)
        len = n - 2; /* a long echo is cut; the newline stays */
    out[len++] = '\n';
    out[len] = 0;
    return len;
}

void remote_session_init(struct remote_session *s, const struct remote_ops *ops)
{
    memset(s, 0, sizeof *s);
    s->ops = ops;
    s->held = -1;
    s->rotation = -1;
}

void remote_picture_box(unsigned fw, unsigned fh, unsigned sw, unsigned sh, int *x, int *y, int *w,
                        int *h)
{
    unsigned long long bw = fw, bh = fh;
    if ((unsigned long long)fw * sh > (unsigned long long)fh * sw)
        bw = (unsigned long long)fh * sw / sh;
    else
        bh = (unsigned long long)fw * sh / sw;
    *x = (int)((fw - bw) / 2);
    *y = (int)((fh - bh) / 2);
    *w = (int)bw;
    *h = (int)bh;
}

/* A point of a frame to the display pixel under it (framing.py frame_to_source): 0 when it is
 * outside the picture, with its box in box[4] */
static int frame_to_source(int x, int y, unsigned fw, unsigned fh, unsigned sw, unsigned sh,
                           unsigned *sx, unsigned *sy, int box[4])
{
    remote_picture_box(fw, fh, sw, sh, &box[0], &box[1], &box[2], &box[3]);
    if (x < box[0] || x >= box[0] + box[2] || y < box[1] || y >= box[1] + box[3])
        return 0;
    long long px = ((2LL * (x - box[0]) + 1) * sw) / (2LL * box[2]);
    long long py = ((2LL * (y - box[1]) + 1) * sh) / (2LL * box[3]);
    *sx = (unsigned)(px < 0 ? 0 : px >= sw ? sw - 1 : px);
    *sy = (unsigned)(py < 0 ? 0 : py >= sh ? sh - 1 : py);
    return 1;
}

static int digits(const char *w)
{
    size_t n = strlen(w);
    if (!n || n > 9)
        return 0;
    for (; *w; w++)
        if (!isdigit((unsigned char)*w))
            return 0;
    return 1;
}

/* "WxH" with both parts 1 to 99999 and nonzero */
static int frame_of(const char *w, unsigned *fw, unsigned *fh)
{
    const char *x = strchr(w, 'x');
    if (!x)
        return 0;
    char a[8], b[8];
    size_t la = (size_t)(x - w), lb = strlen(x + 1);
    if (!la || la > 5 || !lb || lb > 5)
        return 0;
    memcpy(a, w, la);
    a[la] = 0;
    memcpy(b, x + 1, lb + 1);
    if (!digits(a) || !digits(b))
        return 0;
    *fw = (unsigned)atoi(a);
    *fh = (unsigned)atoi(b);
    return *fw && *fh;
}

/* a number as Python's int(word, 0) reads it: decimal, 0x hex, 0o octal, 0b binary */
static int number(const char *w, unsigned long *v)
{
    char *end;
    if (!*w || !(isdigit((unsigned char)*w)))
        return 0;
    if (w[0] == '0' && w[1] && !strchr("xXoObB", w[1]))
        return 0; /* 010 is not a number for Python */
    int base = 10;
    const char *p = w;
    if (w[0] == '0' && w[1]) {
        base = strchr("xX", w[1]) ? 16 : strchr("oO", w[1]) ? 8 : 2;
        p = w + 2;
        if (!isalnum((unsigned char)*p))
            return 0;
    }
    *v = strtoul(p, &end, base);
    return !*end && strlen(p) < 10;
}

static size_t do_ir(struct remote_session *s, char **w, char *out, size_t n)
{
    unsigned long code;
    int down = !strcmp(w[0], "down");
    if (!number(w[1], &code))
        return say(out, n,
                   "error: no key %s: this socket takes IR codes (0x7c, 124), not a layout's key "
                   "names",
                   w[1]);
    if (!(code <= 0xff || (code >> 8) == 0xdb))
        return say(out, n, "error: IR code %s is not 0 to 255 or 0xdb00 to 0xdbff", w[1]);
    if (s->ops->ir(s->ops->user, (unsigned)code, down))
        return say(out, n, "error: the button was not sent");
    s->held = down ? (int)code : s->held == (int)code ? -1 : s->held;
    return 0;
}

static size_t do_pointer(struct remote_session *s, char **w, int nw, const char *line, char *out,
                         size_t n)
{
    unsigned fw, fh, sw, sh, sx, sy;
    int box[4];
    if (nw != 5 || !frame_of(w[4], &fw, &fh) || !digits(w[1]) || !digits(w[2]) || !digits(w[3]) ||
        atoi(w[3]) > 7)
        return say(out, n, "error: not 'pointer X Y BUTTONS WxH': %s", line);
    if (!s->ops->display(s->ops->user, &sw, &sh))
        return say(out, n, "error: no picture yet (the guest has not drawn)");
    remote_picture_box(fw, fh, sw, sh, &box[0], &box[1], &box[2], &box[3]);
    int x = atoi(w[1]), y = atoi(w[2]);
    x = x < box[0] ? box[0] : x > box[0] + box[2] - 1 ? box[0] + box[2] - 1 : x;
    y = y < box[1] ? box[1] : y > box[1] + box[3] - 1 ? box[1] + box[3] - 1 : y;
    frame_to_source(x, y, fw, fh, sw, sh, &sx, &sy, box);
    s->ops->pointer(s->ops->user, sx, sy, (unsigned)atoi(w[3]));
    s->buttons = (unsigned)atoi(w[3]);
    s->at_x = sx;
    s->at_y = sy;
    return 0;
}

static size_t do_touch(struct remote_session *s, char **w, int nw, const char *line, char *out,
                       size_t n)
{
    static const char *const kinds[] = {"begin", "move", "end", "cancel"};
    unsigned fw = 0, fh = 0, sw, sh;
    int framed = nw == 6;
    if ((nw != 5 && nw != 6) || !digits(w[2]) || !digits(w[3]) || !digits(w[4]) ||
        (framed && !frame_of(w[5], &fw, &fh)))
        return say(out, n, "error: not 'touch KIND SLOT X Y [WxH]': %s", line);
    if (!s->ops->has_touch)
        return say(out, n, "error: this model has no touch screen");
    unsigned kind = 4;
    for (unsigned i = 0; i < 4; i++)
        if (!strcmp(w[1], kinds[i]))
            kind = i;
    unsigned slot = (unsigned)atoi(w[2]), x = (unsigned)atoi(w[3]), y = (unsigned)atoi(w[4]);
    if (kind > 3)
        return say(out, n, "error: no touch kind %s: begin, move, end or cancel", w[1]);
    if (slot >= REMOTE_TOUCH_SLOTS)
        return say(out, n, "error: touch slot %u is not 0 to %d", slot, REMOTE_TOUCH_SLOTS - 1);
    if (!s->ops->display(s->ops->user, &sw, &sh))
        return say(out, n, "error: no picture yet (the guest has not drawn)");
    unsigned sx = x, sy = y;
    if (framed) {
        int box[4];
        remote_picture_box(fw, fh, sw, sh, &box[0], &box[1], &box[2], &box[3]);
        int bx = (int)x, by = (int)y;
        if (kind != 0) { /* a move or end outside the picture is clamped to its edge */
            bx = bx < box[0] ? box[0] : bx > box[0] + box[2] - 1 ? box[0] + box[2] - 1 : bx;
            by = by < box[1] ? box[1] : by > box[1] + box[3] - 1 ? box[1] + box[3] - 1 : by;
        }
        if (!frame_to_source(bx, by, fw, fh, sw, sh, &sx, &sy, box))
            return say(out, n,
                       "error: %d,%d is outside the TV picture of the %ux%u frame (%dx%d at %d,%d)",
                       bx, by, fw, fh, box[2], box[3], box[0], box[1]);
    } else if (sx >= sw || sy >= sh)
        return say(out, n, "error: a position inside the %ux%u display", sw, sh);
    s->ops->touch(s->ops->user, kind, slot, sx, sy);
    if (kind == 2 || kind == 3)
        s->down &= ~(1u << slot);
    else {
        s->down |= 1u << slot;
        s->touch_at[slot][0] = sx;
        s->touch_at[slot][1] = sy;
    }
    return 0;
}

size_t remote_session_line(struct remote_session *s, const char *text, char *out, size_t n)
{
    char buf[REMOTE_LINE_MAX], line[REMOTE_LINE_MAX], *w[WORDS + 1], *save = NULL;
    snprintf(buf, sizeof buf, "%s", text);
    int nw = 0;
    for (char *t = strtok_r(buf, " \t\r\n\v\f", &save); t; t = strtok_r(NULL, " \t\r\n\v\f", &save))
        if (nw <= WORDS)
            w[nw++] = t;
    if (!nw)
        return 0;
    line[0] = 0;
    for (int i = 0; i < nw && i < WORDS; i++) {
        size_t used = strlen(line);
        snprintf(line + used, sizeof line - used, "%s%s", i ? " " : "", w[i]);
    }
    if (!strcmp(w[0], "touch"))
        return do_touch(s, w, nw, line, out, n);
    if (!strcmp(w[0], "pointer"))
        return do_pointer(s, w, nw, line, out, n);
    if (nw != 2 || (strcmp(w[0], "down") && strcmp(w[0], "up")))
        return say(out, n, "error: not 'down CODE' or 'up CODE': %s", line);
    return do_ir(s, w, out, n);
}

size_t remote_session_rotation(struct remote_session *s, int angle, char *out, size_t n)
{
    if (angle < 0)
        angle = 0;
    if (angle == s->rotation)
        return 0;
    s->rotation = angle;
    return say(out, n, "rotation %d", angle);
}

void remote_session_release(struct remote_session *s)
{
    if (s->held >= 0)
        s->ops->ir(s->ops->user, (unsigned)s->held, 0);
    s->held = -1;
    if (s->buttons) {
        s->ops->pointer(s->ops->user, s->at_x, s->at_y, 0);
        s->buttons = 0;
    }
    for (unsigned slot = 0; slot < REMOTE_TOUCH_SLOTS; slot++)
        if (s->down & (1u << slot))
            s->ops->touch(s->ops->user, 2, slot, s->touch_at[slot][0], s->touch_at[slot][1]);
    s->down = 0;
}

int remote_rotation_parse(const char *text, size_t length)
{
    int found = -1;
    size_t pos = 0;
    while (pos < length) {
        const char *nl = memchr(text + pos, '\n', length - pos);
        size_t end = nl ? (size_t)(nl - text) : length;
        const char *l = text + pos;
        size_t len = end - pos;
        while (len && isspace((unsigned char)*l)) {
            l++;
            len--;
        }
        while (len && isspace((unsigned char)l[len - 1]))
            len--;
        if (len > 9 && !strncmp(l, "rotation=", 9)) {
            char v[8] = "";
            if (len - 9 < sizeof v) {
                memcpy(v, l + 9, len - 9);
                v[len - 9] = 0;
                if (digits(v)) {
                    int a = atoi(v);
                    if (a == 0 || a == 90 || a == 180 || a == 270)
                        found = a;
                }
            }
        }
        pos = end + 1;
    }
    return found;
}
