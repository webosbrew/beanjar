// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The guest's end of the first picture (include/webos-media.h; guest/layers/soc/src/video/src
 * mediaport.c, essink.c's preroll): a port whose sink asked sends OPEN with
 * WEBOS_MEDIA_OPEN_PICTURE_NOTICE in its header flags (and one that did not, without), a BUFFER
 * gives the sequence the host's answer names, and the wait for that answer ends at the answer,
 * at the bound when none comes, and at once when the sink is unlocked (flushing). The host end is
 * a socket pair. Prints TAP; exit status 0 only if every check passed. */
#include "../../../guest/layers/soc/src/video/src/mediaport.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

static int n, failed;
static void ok(int cond, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    printf("%s %d - ", cond ? "ok" : "not ok", ++n);
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
    failed += !cond;
}

static gint64 no_clock(gpointer clk)
{
    (void)clk;
    return WEBOS_MEDIA_NONE;
}

/* the next message the guest wrote: its header (payload skipped) */
static struct webos_media_header next_message(int host)
{
    struct webos_media_header h = {0};
    char skip[4096];
    if (read(host, &h, sizeof h) != sizeof h)
        return (struct webos_media_header){0};
    for (guint32 left = h.size; left;) {
        ssize_t r = read(host, skip, left < sizeof skip ? left : sizeof skip);
        if (r <= 0)
            break;
        left -= (guint32)r;
    }
    return h;
}

static void answer(int host, guint32 input, guint32 sequence)
{
    struct {
        struct webos_media_header h;
        struct webos_media_picture p;
    } m = {.h = {.magic = WEBOS_MEDIA_MAGIC,
                 .type = WEBOS_MEDIA_PICTURE,
                 .size = sizeof(struct webos_media_picture),
                 .sequence = sequence,
                 .mono = WEBOS_MEDIA_NONE,
                 .clock = WEBOS_MEDIA_NONE},
           .p = {.input = input, .flags = WEBOS_MEDIA_PICTURE_LAST, .pts = WEBOS_MEDIA_NONE}};
    m.h.check = webos_media_check(&m.h);
    if (write(host, &m, sizeof m) != sizeof m)
        ok(0, "answer written");
}

/* a port on one end of a socket pair, opened as a sink opens it */
static int start(struct media_port *p, guint16 flags)
{
    int sv[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, sv))
        return -1;
    media_port_init(p);
    p->fd = sv[0];
    p->open_flags = flags;
    media_port_open(p, "dvovideosink0", WEBOS_MEDIA_VIDEO, 1, 0, no_clock, NULL);
    return sv[1];
}

static guint32 send_unit(struct media_port *p)
{
    static const guint8 unit[] = {0, 0, 0, 1, 0x65, 0x88};
    struct webos_media_buffer b = {.pts = 0,
                                   .dts = 0,
                                   .duration = WEBOS_MEDIA_NONE,
                                   .stream_time = WEBOS_MEDIA_NONE,
                                   .flags = WEBOS_MEDIA_KEYFRAME};
    return media_port_send(p, NULL, &b, unit, sizeof unit) ? p->last_buffer : 0;
}

int main(void)
{
    struct media_port p;
    int host = start(&p, WEBOS_MEDIA_OPEN_PICTURE_NOTICE);
    guint32 seq = send_unit(&p); /* the first send also sends OPEN */
    struct webos_media_header open = next_message(host);
    ok(open.type == WEBOS_MEDIA_OPEN && open.flags == WEBOS_MEDIA_OPEN_PICTURE_NOTICE,
       "OPEN carries the opt-in (type %u, flags %#x)", open.type, open.flags);
    struct webos_media_header buf = next_message(host);
    ok(seq && buf.type == WEBOS_MEDIA_BUFFER && buf.sequence == seq && !buf.flags,
       "the BUFFER's sequence is what the sink waits for (%u, sent %u)", seq, buf.sequence);

    /* answered: the wait ends at the answer */
    answer(host, seq, 1);
    gint64 t0 = g_get_monotonic_time();
    gboolean got = media_port_answers(&p, seq, 500, NULL, NULL);
    ok(got && g_get_monotonic_time() - t0 < 100000, "answered: the wait ends at once");

    /* a stale answer (another input) does not end the wait; none in time: the bound */
    guint32 seq2 = send_unit(&p);
    next_message(host);
    answer(host, seq, 2);
    t0 = g_get_monotonic_time();
    got = media_port_answers(&p, seq2, 200, NULL, NULL);
    gint64 waited = (g_get_monotonic_time() - t0) / 1000;
    ok(!got && waited >= 190 && waited < 400, "no answer: the wait ends at the bound (%lld ms)",
       (long long)waited);

    /* unlocked (flushing): no wait */
    media_port_set_flushing(&p, TRUE);
    t0 = g_get_monotonic_time();
    got = media_port_answers(&p, seq2, 500, NULL, NULL);
    ok(!got && g_get_monotonic_time() - t0 < 50000, "flushing: no wait");
    media_port_set_flushing(&p, FALSE);
    media_port_stop(&p, NULL);
    media_port_clear(&p);
    close(host);

    /* a sink that did not ask: OPEN without the flag */
    host = start(&p, 0);
    send_unit(&p);
    open = next_message(host);
    ok(open.type == WEBOS_MEDIA_OPEN && !open.flags, "no opt-in: OPEN's flags 0 (%#x)", open.flags);
    media_port_stop(&p, NULL);
    media_port_clear(&p);
    close(host);

    printf("1..%d\n", n);
    return failed ? 1 : 0;
}
