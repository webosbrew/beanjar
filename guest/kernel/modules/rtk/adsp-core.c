// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* The audio CPU stand-in's kernel-free logic (adsp-core.h). */

#ifdef __KERNEL__
#include <linux/errno.h>
#include <linux/kernel.h>
#include <linux/string.h>
#else
#include <errno.h>
#include <stdio.h>
#include <string.h>
#endif

#include "adsp-core.h"
#include "../../../../include/webos-media.h"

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

/* ---- the decoder's input ---- */

#define AU_MAGIC   0x30307762u /* "00wb" */
#define REC_MAX    48
#define REC_PTS    0
#define REC_NEWSEG 1
#define REC_FORMAT 2
#define REC_END    3

/* len bytes at off past reader 0's pointer, which stays */
static int ring_peek(const struct adsp_mem *m, const struct adsp_ring *r, u32 off, void *buf,
                     u32 len)
{
    if (off + len > adsp_ring_avail(r, 0))
        return -EAGAIN;
    return ring_copy(m, r, (r->rp[0] - r->begin + off) % r->size, buf, len, false);
}

static bool in_framed(const struct adsp_in *in)
{
    u32 c = in->format[3];

    return in->have_format &&
           (c == ADSP_CLASS_OPUS || c == ADSP_CLASS_VORBIS || c == ADSP_CLASS_MPEGH);
}

static void au_stamp(struct adsp_in *in, struct adsp_au *au)
{
    au->has_pts = in->have_pts;
    au->pts = in->pts;
    in->have_pts = false;
}

/* a framed access unit from the limit bytes before the next record (bounded) or all there are */
static enum adsp_in_event take_framed(const struct adsp_mem *m, struct adsp_in *in,
                                      struct adsp_au *au, u32 limit, bool bounded)
{
    u8 head[8];
    u32 len;

    while (limit >= 8) {
        if (ring_peek(m, &in->bs, 0, head, 8))
            return ADSP_IN_NONE;
        if (adsp_be32(head) != AU_MAGIC) { /* not at a unit (the end's zeros): look further */
            adsp_ring_get(m, &in->bs, 0, NULL, 1);
            in->skipped++;
            limit--;
            continue;
        }
        len = (u32)head[4] | (u32)head[5] << 8 | (u32)head[6] << 16 | (u32)head[7] << 24;
        if (len > limit - 8)
            break;
        adsp_ring_get(m, &in->bs, 0, NULL, 8);
        if (len > au->cap) {
            adsp_ring_get(m, &in->bs, 0, NULL, len);
            in->skipped += 8 + len;
            limit -= 8 + len;
            continue;
        }
        if (adsp_ring_get(m, &in->bs, 0, au->buf, len))
            return ADSP_IN_NONE;
        au->len = len;
        au_stamp(in, au);
        return ADSP_IN_AU;
    }
    if (bounded && limit) { /* a torn unit before the record: dropped */
        adsp_ring_get(m, &in->bs, 0, NULL, limit);
        in->skipped += limit;
    }
    return ADSP_IN_NONE;
}

/* AAC raw: each unit behind "00wb" alone, so it ends at the next marker or record */
static enum adsp_in_event take_marked(const struct adsp_mem *m, struct adsp_in *in,
                                      struct adsp_au *au, u32 limit, bool bounded)
{
    u32 n = ADSP_MIN(limit, au->cap), start = 0, end = 0;

    if (!n || ring_peek(m, &in->bs, 0, au->buf, n))
        return ADSP_IN_NONE;
    if (n >= 4 && adsp_be32(au->buf) == AU_MAGIC)
        start = 4;
    for (u32 i = start; i + 4 <= n && !end; i++)
        if (adsp_be32(au->buf + i) == AU_MAGIC)
            end = i;
    if (!end) {
        if (bounded && n == limit) {
            end = n;
        } else if (n == au->cap) { /* longer than the buffer: dropped */
            adsp_ring_get(m, &in->bs, 0, NULL, n);
            in->skipped += n;
            return ADSP_IN_NONE;
        } else {
            return ADSP_IN_NONE; /* its end is not written yet */
        }
    }
    adsp_ring_get(m, &in->bs, 0, NULL, end);
    memmove(au->buf, au->buf + start, end - start);
    au->len = end - start;
    au_stamp(in, au);
    return au->len ? ADSP_IN_AU : ADSP_IN_NONE;
}

static enum adsp_in_event take_data(const struct adsp_mem *m, struct adsp_in *in,
                                    struct adsp_au *au, u32 limit, bool bounded)
{
    u32 n;

    if (in_framed(in))
        return take_framed(m, in, au, limit, bounded);
    if (in->have_format && in->format[3] == ADSP_CLASS_AACRAW)
        return take_marked(m, in, au, limit, bounded);
    n = ADSP_MIN(limit, au->cap);
    if (!n || adsp_ring_get(m, &in->bs, 0, au->buf, n))
        return ADSP_IN_NONE;
    au->len = n;
    au_stamp(in, au);
    return ADSP_IN_AU;
}

enum adsp_in_event adsp_in_next(const struct adsp_mem *m, struct adsp_in *in, struct adsp_au *au)
{
    au->len = 0;
    au->has_pts = false;
    if (adsp_ring_load(m, &in->bs) || adsp_ring_load(m, &in->cmd))
        return ADSP_IN_NONE;
    for (;;) {
        u8 raw[REC_MAX];
        u32 rec[REC_MAX / 4], type = 0, len = 0, limit = adsp_ring_avail(&in->bs, 0);
        u32 have = adsp_ring_avail(&in->cmd, 0);
        bool record = false;
        enum adsp_in_event ev;

        if (have >= 8) {
            if (ring_peek(m, &in->cmd, 0, raw, 8))
                return ADSP_IN_NONE;
            type = adsp_be32(raw);
            len = adsp_be32(raw + 4);
            if (len < 12 || len > REC_MAX || len % 4) {
                adsp_ring_drain(m, &in->cmd, 0);
                return ADSP_IN_ERROR;
            }
            if (have < len)
                return ADSP_IN_NONE; /* being written */
            if (ring_peek(m, &in->cmd, 0, raw, len))
                return ADSP_IN_NONE;
            for (u32 i = 0; i < len / 4; i++)
                rec[i] = adsp_be32(raw + 4 * i);
            if (rec[2] - in->bs.begin >= in->bs.size) {
                adsp_ring_drain(m, &in->cmd, 0);
                return ADSP_IN_ERROR;
            }
            limit = (rec[2] - in->bs.rp[0] + in->bs.size) % in->bs.size;
            if (limit > adsp_ring_avail(&in->bs, 0))
                return ADSP_IN_NONE; /* its bytes are not written yet */
            record = true;
        } else if (have) {
            return ADSP_IN_NONE;
        }
        if (limit) {
            ev = take_data(m, in, au, limit, record);
            if (ev != ADSP_IN_NONE || !record)
                return ev;
            if (in->bs.rp[0] != rec[2]) /* take_data waits on a bounded run: drop it */
                adsp_ring_get(m, &in->bs, 0, NULL,
                              (rec[2] - in->bs.rp[0] + in->bs.size) % in->bs.size);
        }
        if (!record)
            return ADSP_IN_NONE;
        adsp_ring_get(m, &in->cmd, 0, NULL, len);
        switch (type) {
        case REC_PTS:
            if (len >= 0x14) {
                in->have_pts = true;
                in->pts = (u64)rec[3] << 32 | rec[4];
            }
            break;
        case REC_NEWSEG:
            in->have_pts = false;
            return ADSP_IN_FLUSH;
        case REC_FORMAT:
            memset(in->format, 0, sizeof(in->format));
            for (u32 i = 0; i < len / 4 && i < 12; i++)
                in->format[i] = rec[i];
            in->have_format = true;
            return ADSP_IN_FORMAT;
        case REC_END:
            return ADSP_IN_EOS;
        }
    }
}

/* ---- to and from the host's decoder ---- */

int adsp_caps(const u32 format[12], char *buf, u32 size)
{
    static const u32 aac_rates[] = {96000, 88200, 64000, 48000, 44100, 32000, 24000,
                                    22050, 16000, 12000, 11025, 8000,  7350};
    u32 ch, rate;
    int n;

    switch (format[3]) {
    case ADSP_CLASS_OPUS: /* w6 channels, w7 rate */
        ch = format[6] ? format[6] : 2;
        rate = format[7] ? format[7] : 48000;
        if (ch > 8)
            return -1;
        n = snprintf(buf, size,
                     "audio/x-opus, rate=(int)%u, channels=(int)%u, "
                     "channel-mapping-family=(int)%u",
                     rate, ch, ch > 2 ? 1 : 0);
        break;
    case ADSP_CLASS_AAC: /* ADTS, or LOAS (LATM, w4 1): each frame says its format */
        n = snprintf(buf, size,
                     "audio/mpeg, mpegversion=(int)4, stream-format=(string)%s, "
                     "parsed=(boolean)false",
                     format[4] == 1 ? "loas" : "adts");
        break;
    case ADSP_CLASS_AACRAW: /* w4 channels, w5 the rate index */
        if (!format[4] || format[4] > 8 || format[5] >= sizeof(aac_rates) / sizeof(aac_rates[0]))
            return -1;
        n = snprintf(buf, size,
                     "audio/mpeg, mpegversion=(int)4, stream-format=(string)raw, rate=(int)%u, "
                     "channels=(int)%u",
                     aac_rates[format[5]], format[4]);
        break;
    case ADSP_CLASS_MPEG:
        n = snprintf(buf, size,
                     "audio/mpeg, mpegversion=(int)1, layer=(int)3, parsed=(boolean)false");
        break;
    case ADSP_CLASS_LPCM: /* w4 channels, w5 bits, w6 rate */
        if (!format[4] || format[4] > 8 || format[5] != 16 || !format[6])
            return -1;
        n = snprintf(buf, size,
                     "audio/x-raw, format=(string)S16LE, layout=(string)interleaved, "
                     "rate=(int)%u, channels=(int)%u",
                     format[6], format[4]);
        break;
    default:
        return -1;
    }
    return n > 0 && (u32)n < size ? 0 : -1;
}

u32 adsp_wsm(void *out, u32 cap, u16 type, u32 seq, s64 mono, const void *a, u32 alen,
             const void *b, u32 blen)
{
    struct webos_media_header h = {
        .magic = WEBOS_MEDIA_MAGIC,
        .type = type,
        .size = alen + blen,
        .sequence = seq,
        .mono = mono,
        .clock = WEBOS_MEDIA_NONE,
    };
    u32 len = sizeof(h) + alen + blen;

    if (len > cap || alen + blen < alen)
        return 0;
    h.check = webos_media_check(&h);
    memcpy(out, &h, sizeof(h));
    if (alen)
        memcpy((u8 *)out + sizeof(h), a, alen);
    if (blen)
        memcpy((u8 *)out + sizeof(h) + alen, b, blen);
    return len;
}

void adsp_speaker_map(u32 channels, u32 mask, u8 map[ADSP_PCM_RINGS])
{
    /* the WAVE mask's bits: FL FR FC LFE BL BR FLC FRC BC SL SR */
    static const u8 id[11] = {1, 2, 5, 6, 3, 4, 0, 0, 0, 7, 8};
    static const u32 defaults[9] = {0, 0x4, 0x3, 0x7, 0x33, 0x37, 0x3f, 0x13f, 0x63f};
    bool back;
    u32 c = 0;

    memset(map, 0, ADSP_PCM_RINGS);
    if (channels > ADSP_PCM_RINGS)
        channels = ADSP_PCM_RINGS;
    if (!mask)
        mask = defaults[channels];
    back = mask & 0x30;
    for (u32 bit = 0; bit < 32 && c < channels; bit++) {
        if (!(mask & 1u << bit))
            continue;
        if (bit < 11 && id[bit])
            map[c] = (bit == 9 || bit == 10) && !back ? (bit == 9 ? 3 : 4) : id[bit];
        c++;
    }
}
