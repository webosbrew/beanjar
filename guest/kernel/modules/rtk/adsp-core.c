// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* The audio CPU stand-in's kernel-free logic (adsp-core.h). */

#ifdef __KERNEL__
#include <linux/errno.h>
#include <linux/string.h>
#else
#include <errno.h>
#include <string.h>
#endif

#include "adsp-core.h"

#define ADSP_MIN(a, b) ((a) < (b) ? (a) : (b))

/* ---- the AO's PCM input pins ---- */

int adsp_pin_get(struct adsp_pins *p, const void *owner)
{
    for (int i = 0; i < ADSP_AO_PINS; i++) {
        if (!p->owner[i]) {
            p->owner[i] = owner;
            return i;
        }
    }
    return -1;
}

bool adsp_pin_put(struct adsp_pins *p, u32 pin, const void *owner)
{
    if (pin >= ADSP_AO_PINS || p->owner[pin] != owner)
        return false;
    p->owner[pin] = NULL;
    return true;
}

void adsp_pins_drop(struct adsp_pins *p, const void *owner)
{
    for (int i = 0; i < ADSP_AO_PINS; i++)
        if (p->owner[i] == owner)
            p->owner[i] = NULL;
}

/* ---- rings ---- */

u32 adsp_be32(const void *p)
{
    const u8 *b = p;

    return (u32)b[0] << 24 | (u32)b[1] << 16 | (u32)b[2] << 8 | b[3];
}

void adsp_put_be32(void *p, u32 v)
{
    u8 *b = p;

    b[0] = v >> 24;
    b[1] = v >> 16;
    b[2] = v >> 8;
    b[3] = v;
}

static int hdr_get(const struct adsp_mem *m, u32 hdr, u32 off, u32 *v)
{
    u8 w[4];
    int ret = m->rw(m->ctx, (u64)hdr + off, w, sizeof(w), false);

    *v = adsp_be32(w);
    return ret;
}

static int hdr_set(const struct adsp_mem *m, u32 hdr, u32 off, u32 v)
{
    u8 w[4];

    adsp_put_be32(w, v);
    return m->rw(m->ctx, (u64)hdr + off, w, sizeof(w), true);
}

int adsp_ring_load(const struct adsp_mem *m, struct adsp_ring *r)
{
    u32 readers;

    if (!r->hdr || hdr_get(m, r->hdr, ADSP_HDR_DATA, &r->begin) ||
        hdr_get(m, r->hdr, ADSP_HDR_SIZE, &r->size) || hdr_get(m, r->hdr, ADSP_HDR_WP, &r->wp) ||
        hdr_get(m, r->hdr, ADSP_HDR_READERS, &readers))
        return -EIO;
    r->readers = readers ? ADSP_MIN(readers, ADSP_READERS) : 1;
    if (!r->size || r->wp - r->begin >= r->size)
        return -EAGAIN; /* not constructed yet */
    for (u32 i = 0; i < r->readers; i++)
        if (hdr_get(m, r->hdr, ADSP_HDR_RP0 + 4 * i, &r->rp[i]) || r->rp[i] - r->begin >= r->size)
            return -EAGAIN;
    return 0;
}

u32 adsp_ring_avail(const struct adsp_ring *r, u32 reader)
{
    if (reader >= r->readers)
        return 0;
    return (r->wp - r->rp[reader] + r->size) % r->size;
}

u32 adsp_ring_room(const struct adsp_ring *r)
{
    u32 used = 0;

    for (u32 i = 0; i < r->readers; i++) {
        u32 u = adsp_ring_avail(r, i);

        if (u > used)
            used = u;
    }
    return r->size - used - 1;
}

/* copies len bytes between buf and the ring's data at offset off (wrapping) */
static int ring_copy(const struct adsp_mem *m, const struct adsp_ring *r, u32 off, void *buf,
                     u32 len, bool write)
{
    static const u8 zero[256];
    u32 done = 0;

    while (done < len) {
        u32 n = ADSP_MIN(len - done, r->size - off);
        void *p = buf ? (u8 *)buf + done : (void *)zero;
        int ret;

        if (!buf)
            n = ADSP_MIN(n, (u32)sizeof(zero));
        ret = m->rw(m->ctx, (u64)r->begin + off, p, n, write);
        if (ret)
            return ret;
        done += n;
        off = (off + n) % r->size;
    }
    return 0;
}

int adsp_ring_put(const struct adsp_mem *m, struct adsp_ring *r, const void *data, u32 len)
{
    u32 off = r->wp - r->begin;
    int ret;

    if (len > adsp_ring_room(r))
        return -ENOSPC;
    ret = ring_copy(m, r, off, (void *)data, len, true);
    if (ret)
        return ret;
    r->wp = r->begin + (off + len) % r->size;
    return hdr_set(m, r->hdr, ADSP_HDR_WP, r->wp);
}

int adsp_ring_get(const struct adsp_mem *m, struct adsp_ring *r, u32 reader, void *buf, u32 len)
{
    u32 off;
    int ret;

    if (len > adsp_ring_avail(r, reader))
        return -EAGAIN;
    off = r->rp[reader] - r->begin;
    if (buf) {
        ret = ring_copy(m, r, off, buf, len, false);
        if (ret)
            return ret;
    }
    r->rp[reader] = r->begin + (off + len) % r->size;
    return hdr_set(m, r->hdr, ADSP_HDR_RP0 + 4 * reader, r->rp[reader]);
}

int adsp_ring_drain(const struct adsp_mem *m, struct adsp_ring *r, u32 reader)
{
    if (reader >= r->readers || r->rp[reader] == r->wp)
        return 0;
    r->rp[reader] = r->wp;
    return hdr_set(m, r->hdr, ADSP_HDR_RP0 + 4 * reader, r->wp);
}

int adsp_ring_follow(const struct adsp_mem *m, struct adsp_ring *r, u32 reader, u32 lead)
{
    if (reader >= r->readers || lead >= r->readers || r->rp[reader] == r->rp[lead])
        return 0;
    r->rp[reader] = r->rp[lead];
    return hdr_set(m, r->hdr, ADSP_HDR_RP0 + 4 * reader, r->rp[reader]);
}

/* ---- the decoder's output ---- */

static int msg_put(const struct adsp_mem *m, struct adsp_ring *msg, const u32 *words, u32 n)
{
    u8 be[21 * 4];

    if (n > 21)
        return -EINVAL;
    for (u32 i = 0; i < n; i++)
        adsp_put_be32(be + 4 * i, words[i]);
    return adsp_ring_put(m, msg, be, n * 4);
}

int adsp_msg_format(const struct adsp_mem *m, struct adsp_ring *msg, u32 rate,
                    const u8 map[ADSP_PCM_RINGS])
{
    u32 info[21] = {
        7, 0, 1, 0,                /* R1 */
        0, 0, 0, rate, 0, 0, 0, 0, /* R2 */
        0, 0, 2, 0,                /* R3 */
        0, 0, 0, 0,    0,          /* R4: channel map bytes 4..11 */
    };

    info[17] = adsp_be32(map);
    info[18] = adsp_be32(map + 4);
    return msg_put(m, msg, info, 21);
}

#define PCM_CHUNK 128 /* words converted at a time */

int adsp_pcm_frame(const struct adsp_mem *m, struct adsp_ring *pcm, u32 nch, struct adsp_ring *msg,
                   const s16 *samples, u32 n, u64 pts)
{
    u32 rec[5] = {0, 0, n * 4, (u32)(pts >> 32), (u32)pts};
    u8 buf[PCM_CHUNK * 4];

    if (!nch || nch > ADSP_PCM_RINGS || adsp_ring_room(msg) < sizeof(rec))
        return -ENOSPC;
    for (u32 c = 0; c < nch; c++)
        if (adsp_ring_room(&pcm[c]) < n * 4)
            return -ENOSPC;
    for (u32 c = 0; c < nch; c++) {
        for (u32 i = 0; i < n; i += PCM_CHUNK) {
            u32 k = ADSP_MIN(n - i, (u32)PCM_CHUNK);
            int ret;

            for (u32 j = 0; j < k; j++)
                adsp_put_be32(buf + 4 * j,
                              samples ? (u32)((s32)samples[(i + j) * nch + c] * 512) : 0);
            ret = adsp_ring_put(m, &pcm[c], buf, k * 4);
            if (ret)
                return ret;
        }
    }
    return msg_put(m, msg, rec, 5);
}

int adsp_msg_eos(const struct adsp_mem *m, struct adsp_ring *msg)
{
    static const u32 eos[4] = {3, 0, 0, 0};

    return msg_put(m, msg, eos, 4);
}
