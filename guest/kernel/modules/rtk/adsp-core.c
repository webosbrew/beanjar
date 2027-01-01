// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* The audio CPU stand-in's kernel-free logic (adsp-core.h). */

#ifdef __KERNEL__
#include <linux/errno.h>
#include <linux/kernel.h>
#include <linux/math64.h>
#include <linux/string.h>
#define ADSP_DIV(n, d) div_u64(n, d)
#else
#include <errno.h>
#include <stdio.h>
#include <string.h>
#define ADSP_DIV(n, d) ((n) / (d))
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

int adsp_ring_init(const struct adsp_mem *m, u32 hdr, u32 data, u32 size)
{
    u8 h[64] = {0};

    adsp_put_be32(h + ADSP_HDR_DATA, data);
    adsp_put_be32(h + ADSP_HDR_SIZE, size);
    adsp_put_be32(h + ADSP_HDR_WP, data);
    adsp_put_be32(h + ADSP_HDR_READERS, 1);
    for (u32 i = 0; i < 8; i++)
        adsp_put_be32(h + ADSP_HDR_RP0 + 4 * i, data);
    return m->rw(m->ctx, hdr, h, sizeof(h), true);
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

int adsp_pcm_frame(const struct adsp_mem *m, struct adsp_ring *pcm, u32 nrings, u32 nch,
                   struct adsp_ring *msg, const s16 *samples, u32 n, u64 pts)
{
    u32 rec[5] = {0, 0, n * 4, (u32)(pts >> 32), (u32)pts};
    u8 buf[PCM_CHUNK * 4];

    if (!nch || nch > nrings || nrings > ADSP_PCM_RINGS || adsp_ring_room(msg) < sizeof(rec))
        return -ENOSPC;
    for (u32 c = 0; c < nrings; c++)
        if (adsp_ring_room(&pcm[c]) < n * 4)
            return -ENOSPC;
    for (u32 c = 0; c < nrings; c++) {
        for (u32 i = 0; i < n; i += PCM_CHUNK) {
            u32 k = ADSP_MIN(n - i, (u32)PCM_CHUNK);
            int ret;

            for (u32 j = 0; j < k; j++)
                adsp_put_be32(buf + 4 * j, samples && c < nch
                                               ? (u32)((s32)samples[(i + j) * nch + c] * 512)
                                               : 0);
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
        /* Opus: the audio CPU's ParseFormat (acpu 0x9a53ad74) reads the first unit as the stream
         * header, without looking for "OpusHead", and decodes from the second; its channels
         * (byte 9) count only if its rate (bytes 12..13) is 44100 or 48000, else the format
         * record's stand. A header that names others opens the host's decoder again (a second
         * FORMAT). NDL DirectMedia's streamHeader is that unit. */
        if (in->format[3] == ADSP_CLASS_OPUS && !in->header_taken) {
            u32 rate = len >= 14 ? (u32)au->buf[12] | (u32)au->buf[13] << 8 : 0;

            in->header_taken = true;
            in->have_pts = false;
            limit -= 8 + len;
            if ((rate == 44100 || rate == 48000) && au->buf[9] && au->buf[9] != in->format[6]) {
                in->format[6] = au->buf[9];
                in->format[7] = 48000;
                return ADSP_IN_FORMAT;
            }
            continue;
        }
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

bool adsp_in_ready(const struct adsp_mem *m, struct adsp_in *in)
{
    if (adsp_ring_load(m, &in->bs) || adsp_ring_load(m, &in->cmd))
        return false;
    return adsp_ring_avail(&in->cmd, 0) || adsp_ring_avail(&in->bs, 0);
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
            in->header_taken = false; /* a new decoder parses its header again [I] */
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
                     "channel-mapping-family=(int)%u, "
                     /* Realtek's layout rule (host/media/decode/caps.c) */
                     "beanjar-opus-layout=(string)header-channels",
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

u32 adsp_wsm(void *out, u32 cap, u16 type, u32 seq, s64 mono, s64 clock, const void *a, u32 alen,
             const void *b, u32 blen)
{
    struct webos_media_header h = {
        .magic = WEBOS_MEDIA_MAGIC,
        .type = type,
        .size = alen + blen,
        .sequence = seq,
        .mono = mono,
        .clock = clock,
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

/* ---- the AO's mix ---- */

#define Q15_HALF_POWER 23170 /* 0x5a82799a: .7071, -3 dB */

void adsp_main_coeffs(u32 format_class, struct adsp_downmix *k)
{
    if (format_class == 0x21) /* 0x2026f30f: -12 dB */
        *k = (struct adsp_downmix){16384, 8230, 8230};
    else if ((format_class >= 0xb && format_class <= 0xf) || format_class == 0x11)
        *k = (struct adsp_downmix){23197, 16422, 16422}; /* 0x5a9df7ac, 0x4026e73d */
    else
        *k = (struct adsp_downmix){32767, 19483, 16384}; /* 0x7fffffff, 0x4c1bf827, 0x40000000 */
}

static s32 q15(s32 x, s32 k)
{
    return (s32)(((s64)x * k) >> 15);
}

void adsp_mix_main(const struct adsp_downmix *k, const s32 *in, u32 stride, u32 channels,
                   const u8 *map, u32 n, s32 *l, s32 *r)
{
    int at[9]; /* the ring of each speaker id, -1 none */

    for (int i = 0; i < 9; i++)
        at[i] = -1;
    for (u32 c = 0; c < channels && c < ADSP_PCM_RINGS; c++)
        if (map[c] && map[c] <= 8 && at[map[c]] < 0)
            at[map[c]] = (int)c;
    for (u32 i = 0; i < n; i++) {
#define CH(id) (at[id] >= 0 ? in[(u32)at[id] * stride + i] : 0)
        if (channels == 1) {
            s32 v = q15(in[i], Q15_HALF_POWER);

            l[i] += v;
            r[i] += v;
        } else if (channels == 2) {
            l[i] += at[1] >= 0 ? CH(1) : in[i];
            r[i] += at[2] >= 0 ? CH(2) : in[stride + i];
        } else {
            s32 c = CH(5);
            s32 ls = at[3] >= 0 && at[7] >= 0 ? (CH(3) + CH(7)) / 2 : at[3] >= 0 ? CH(3) : CH(7);
            s32 rs = at[4] >= 0 && at[8] >= 0 ? (CH(4) + CH(8)) / 2 : at[4] >= 0 ? CH(4) : CH(8);

            l[i] += q15(CH(1), k->front) + q15(c, k->centre) + q15(ls, k->surround);
            r[i] += q15(CH(2), k->front) + q15(c, k->centre) + q15(rs, k->surround);
        }
#undef CH
    }
}

void adsp_mix_flash(const s32 *in, u32 stride, u32 max_channels, u32 n, s32 *l, s32 *r)
{
    for (u32 i = 0; i < n; i++) {
        s32 a = in[i], b = max_channels > 1 ? in[stride + i] : a;

        if (max_channels > 2) {
            s32 c = max_channels > 2 ? in[2 * stride + i] : 0;
            s32 ls = max_channels > 4 ? in[4 * stride + i] : 0;
            s32 rs = max_channels > 5 ? in[5 * stride + i] : 0;

            l[i] += a + q15(c, Q15_HALF_POWER) + q15(ls, Q15_HALF_POWER) - q15(rs, Q15_HALF_POWER);
            r[i] += b + q15(c, Q15_HALF_POWER) - q15(ls, Q15_HALF_POWER) + q15(rs, Q15_HALF_POWER);
        } else {
            l[i] += a;
            r[i] += b;
        }
    }
}

/* ---- the digital output's stream ---- */

/* the speaker id of each slot, which is also a flash pin's channel order */
static const u8 dig_id[ADSP_PCM_RINGS] = {1, 2, 5, 6, 3, 4, 7, 8};

static s32 *dig_slot(u32 ids, u32 id, s32 *bus, u32 n)
{
    if (!(ids & 1u << id))
        return NULL;
    for (u32 k = 0; k < ADSP_PCM_RINGS; k++)
        if (dig_id[k] == id)
            return bus + k * n;
    return NULL;
}

u32 adsp_dig_main(u32 ids, const s32 *in, u32 stride, u32 channels, const u8 *map, u32 n, s32 *bus)
{
    for (u32 c = 0; c < channels && c < ADSP_PCM_RINGS; c++) {
        s32 *to;

        if (!map[c] || map[c] > 8)
            continue;
        ids |= 1u << map[c];
        to = dig_slot(ids, map[c], bus, n);
        for (u32 i = 0; i < n; i++)
            to[i] += in[c * stride + i];
    }
    return ids;
}

static void dig_add(s32 *to, const s32 *in, u32 n, bool half_power)
{
    if (to)
        for (u32 i = 0; i < n; i++)
            to[i] += half_power ? q15(in[i], Q15_HALF_POWER) : in[i];
}

/* one flash channel at speaker id, or where the layout lacks it (adsp_dig_flash) */
static void dig_place(u32 ids, u32 id, const s32 *in, u32 n, s32 *bus)
{
    /* by id: the other surround of its side, and the front of its side */
    static const u8 other[9] = {0, 0, 0, 7, 8, 0, 0, 3, 4};
    static const u8 front[9] = {0, 0, 0, 1, 2, 0, 0, 1, 2};
    s32 *to = dig_slot(ids, id, bus, n);

    if (to) {
        dig_add(to, in, n, false);
    } else if (id == 1 || id == 2) {
        dig_add(dig_slot(ids, 5, bus, n), in, n, true);
    } else if (id == 5) {
        dig_add(dig_slot(ids, 1, bus, n), in, n, true);
        dig_add(dig_slot(ids, 2, bus, n), in, n, true);
    } else if (other[id]) {
        to = dig_slot(ids, other[id], bus, n);
        if (to)
            dig_add(to, in, n, false);
        else
            dig_add(dig_slot(ids, front[id], bus, n), in, n, true);
    }
}

void adsp_dig_flash(u32 ids, const s32 *in, u32 stride, u32 channels, u32 n, s32 *bus)
{
    if (channels == 1) {
        dig_place(ids, 1, in, n, bus);
        dig_place(ids, 2, in, n, bus);
        return;
    }
    for (u32 c = 0; c < channels && c < ADSP_PCM_RINGS; c++)
        dig_place(ids, dig_id[c], in + c * stride, n, bus);
}

u32 adsp_dig_channels(u32 ids)
{
    u32 channels = 0;

    for (u32 k = 0; k < ADSP_PCM_RINGS; k++)
        channels += !!(ids & 1u << dig_id[k]);
    return channels;
}

u32 adsp_dig_pcm(u32 ids, const s32 *bus, u32 n, s16 *out)
{
    u32 channels = adsp_dig_channels(ids), c = 0;

    for (u32 k = 0; k < ADSP_PCM_RINGS; k++) {
        if (!(ids & 1u << dig_id[k]))
            continue;
        for (u32 i = 0; i < n; i++)
            out[i * channels + c] = adsp_sat16(bus[k * n + i]);
        c++;
    }
    return channels;
}

int adsp_dig_caps(u32 ids, char *buf, u32 size)
{
    /* GStreamer's position of each slot: WAVE's but for the sides, its 10 and 11 */
    static const u8 bit[ADSP_PCM_RINGS] = {0, 1, 2, 3, 4, 5, 10, 11};
    u32 mask = 0, channels = adsp_dig_channels(ids);
    int len;

    for (u32 k = 0; k < ADSP_PCM_RINGS; k++)
        if (ids & 1u << dig_id[k])
            mask |= 1u << bit[k];
    if (!channels)
        return -1;
    len = snprintf(buf, size,
                   "audio/x-raw, format=(string)S16LE, layout=(string)interleaved, "
                   "rate=(int)48000, channels=(int)%u, channel-mask=(bitmask)0x%016x",
                   channels, mask);
    return len > 0 && (u32)len < size ? 0 : -1;
}

enum adsp_dig_step adsp_dig_step(enum adsp_dout_format mode, u32 *ids, bool open,
                                 enum adsp_dout_format open_mode, u32 open_ids)
{
    if (mode != ADSP_DOUT_MAT)
        *ids = 1u << 1 | 1u << 2;
    else if (!*ids)
        return ADSP_DIG_NONE;
    return open && open_mode == mode && open_ids == *ids ? ADSP_DIG_SEND : ADSP_DIG_OPEN;
}

void adsp_rs_init(struct adsp_rs *rs, u32 in_rate, u32 out_rate)
{
    memset(rs, 0, sizeof(*rs));
    rs->step = out_rate ? (u32)(((u64)in_rate << 16) / out_rate) : 1u << 16;
    rs->pos = 1u << 16; /* the first output is in[0] */
}

u32 adsp_rs_need(const struct adsp_rs *rs, u32 n_out)
{
    u64 last;

    if (!n_out)
        return 0;
    last = rs->pos + (u64)(n_out - 1) * rs->step;
    return (u32)(last >> 16) + ((last & 0xffff) ? 1 : 0);
}

u32 adsp_rs_run(struct adsp_rs *rs, u32 channels, const s32 *in, u32 in_stride, u32 n_in, s32 *out,
                u32 out_stride, u32 n_out, u32 *used)
{
    u32 made = 0, take;

    if (channels > ADSP_PCM_RINGS)
        channels = ADSP_PCM_RINGS;
    while (made < n_out) {
        u32 i = rs->pos >> 16, frac = rs->pos & 0xffff;

        /* sample i is prev (i 0) or in[i - 1]; its successor in[i] (none at frac 0) */
        if (i > n_in || (frac && i >= n_in))
            break;
        for (u32 c = 0; c < channels; c++) {
            s32 a = i ? in[c * in_stride + i - 1] : rs->prev[c];
            s32 b = frac ? in[c * in_stride + i] : a;

            out[c * out_stride + made] = a + (s32)(((s64)(b - a) * frac) >> 16);
        }
        made++;
        rs->pos += rs->step;
    }
    take = rs->pos >> 16;
    if (take > n_in)
        take = n_in;
    if (take)
        for (u32 c = 0; c < channels; c++)
            rs->prev[c] = in[c * in_stride + take - 1];
    rs->pos -= take << 16;
    *used = take;
    return made;
}

/* ---- the audio CPU's GST commands ---- */

enum adsp_fw_kind adsp_fw_parse(const char *text, u32 len, struct adsp_fw *fw)
{
    static const struct {
        const char *word;
        enum adsp_fw_kind kind;
    } words[] = {
        {"gstinit", ADSP_FW_INIT},
        {"gstfocus", ADSP_FW_FOCUS},
        {"gstupdate", ADSP_FW_UPDATE},
        {"gststate", ADSP_FW_STATE},
        {"gstsync", ADSP_FW_SYNC},
        {"gstsyncoffset", ADSP_FW_SYNCOFFSET},
        {"gstdirectmediasink", ADSP_FW_DIRECTMEDIA},
        {"gstapptype", ADSP_FW_APPTYPE},
    };
    char t[160], *args = NULL;
    unsigned long long pos, stc, pa;
    unsigned int x;
    int a, b, c, d;
    u32 n = ADSP_MIN(len, (u32)sizeof(t) - 1), w;

    memset(fw, 0, sizeof(*fw));
    memcpy(t, text, n);
    t[n] = '\0';
    if (strncmp(t, "fw@ ", 4))
        return ADSP_FW_NONE;
    for (w = 0; w < sizeof(words) / sizeof(words[0]); w++) {
        size_t k = strlen(words[w].word);

        if (!strncmp(t + 4, words[w].word, k) && (t[4 + k] == ' ' || !t[4 + k])) {
            args = t + 4 + k;
            break;
        }
    }
    if (!args)
        return ADSP_FW_NONE;
    switch (words[w].kind) {
    case ADSP_FW_INIT:
        if (sscanf(args, "%x %llx", &x, &pa) != 2 || x < 8)
            return ADSP_FW_NONE;
        fw->a[0] = (s32)x - 8;
        fw->pa = (u32)pa;
        break;
    case ADSP_FW_FOCUS:
        if (sscanf(args, "%x", &x) != 1)
            return ADSP_FW_NONE;
        fw->a[0] = (s32)x - 8;
        break;
    case ADSP_FW_UPDATE:
        if (sscanf(args, "%d %d %d", &a, &b, &c) != 3)
            return ADSP_FW_NONE;
        fw->a[0] = a - 1;
        fw->a[1] = b - 1;
        fw->a[2] = c - 1;
        break;
    case ADSP_FW_STATE:
        if (sscanf(args, "%d %d %llx", &a, &b, &pa) != 3)
            return ADSP_FW_NONE;
        fw->a[0] = a;
        fw->a[1] = b;
        fw->pa = (u32)pa;
        break;
    case ADSP_FW_SYNC:
        if (sscanf(args, "%llx %llx %d %d %d %d %llx", &pos, &stc, &a, &b, &c, &d, &pa) != 7)
            return ADSP_FW_NONE;
        fw->pos = pos;
        fw->stc = stc;
        fw->a[0] = a;
        fw->a[1] = b;
        fw->a[2] = c;
        fw->a[3] = d;
        fw->pa = (u32)pa;
        break;
    case ADSP_FW_SYNCOFFSET:
        if (sscanf(args, "%d", &a) != 1)
            return ADSP_FW_NONE;
        fw->a[0] = a;
        break;
    case ADSP_FW_DIRECTMEDIA:
        if (sscanf(args, "%d", &a) != 1)
            return ADSP_FW_NONE;
        fw->a[0] = a - 1;
        break;
    case ADSP_FW_APPTYPE:
        if (sscanf(args, "%d", &a) != 1)
            return ADSP_FW_NONE;
        fw->a[0] = a;
        break;
    default:
        return ADSP_FW_NONE;
    }
    fw->kind = words[w].kind;
    return fw->kind;
}

/* ---- the digital output ---- */

bool adsp_dout_mode(struct adsp_dout *mode, u32 decoders, u32 ports, u32 directmedia_6ch)
{
    struct adsp_dout next = *mode;

    if (directmedia_6ch || (ports && !decoders))
        next = (struct adsp_dout){ADSP_DOUT_INIT, 2, false};
    else if (decoders)
        next = (struct adsp_dout){ADSP_DOUT_MAT, 8, true};
    if (next.format == mode->format && next.channels == mode->channels &&
        next.nonpcm == mode->nonpcm)
        return false;
    *mode = next;
    return true;
}

const char *adsp_dout_name(enum adsp_dout_format f)
{
    return f == ADSP_DOUT_MAT ? "MAT(AO_TRANSENC)" : "INIT(PASSTHROUGH)";
}

/* ---- the refclock ---- */

int adsp_ref_put(const struct adsp_mem *m, u32 pa, u32 off, s64 v)
{
    u8 b[8];

    if (!pa || off + 8 > ADSP_REF_SIZE)
        return -EINVAL;
    adsp_put_be32(b, (u32)((u64)v >> 32));
    adsp_put_be32(b + 4, (u32)v);
    return m->rw(m->ctx, (u64)pa + off, b, 8, true);
}

int adsp_ref_render(const struct adsp_mem *m, u32 pa, s64 pts, s64 stc)
{
    if (adsp_ref_put(m, pa, ADSP_REF_RCD, pts - stc) || adsp_ref_put(m, pa, ADSP_REF_MASTER, stc) ||
        adsp_ref_put(m, pa, ADSP_REF_PTS, pts) || adsp_ref_put(m, pa, ADSP_REF_DIFF, pts - stc))
        return -EIO;
    return 0;
}

int adsp_ref_pause(const struct adsp_mem *m, u32 pa)
{
    if (adsp_ref_put(m, pa, ADSP_REF_RCD, -1) || adsp_ref_put(m, pa, ADSP_REF_TIMEOUT, -1))
        return -EIO;
    return 0;
}

int adsp_ref_resume(const struct adsp_mem *m, u32 pa, s64 stc)
{
    return adsp_ref_put(m, pa, ADSP_REF_TIMEOUT, stc);
}

int adsp_ref_sync(const struct adsp_mem *m, u32 pa, bool armed, s64 pos, s64 stc, s32 delay_ms)
{
    if (armed && adsp_ref_put(m, pa, ADSP_REF_RCD, pos - stc - (s64)delay_ms * 90))
        return -EIO;
    return adsp_ref_put(m, pa, ADSP_REF_MASTER, stc);
}

/* ---- a decoder's PTS by output frame ---- */

void adsp_ptsq_reset(struct adsp_ptsq *q)
{
    memset(q, 0, sizeof(*q));
}

void adsp_ptsq_push(struct adsp_ptsq *q, u64 at, u64 pts)
{
    u32 i;

    if (q->count == ADSP_PTSQ) {
        q->head = (q->head + 1) % ADSP_PTSQ;
        q->count--;
    }
    i = (q->head + q->count) % ADSP_PTSQ;
    q->at[i] = at;
    q->pts[i] = pts;
    q->count++;
}

bool adsp_ptsq_pts(struct adsp_ptsq *q, u64 frame, u32 rate, u64 *pts)
{
    while (q->count && q->at[q->head] <= frame) {
        q->have = true;
        q->last_at = q->at[q->head];
        q->last_pts = q->pts[q->head];
        q->head = (q->head + 1) % ADSP_PTSQ;
        q->count--;
    }
    if (!q->have || !rate)
        return false;
    *pts = q->last_pts + ADSP_DIV((frame - q->last_at) * 90000, rate);
    return true;
}
