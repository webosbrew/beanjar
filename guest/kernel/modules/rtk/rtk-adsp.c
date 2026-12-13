// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* A stand-in for the audio CPU's decoder output (W20H's librpccore, non-tunnel decoding).
 *
 * On a set the audio CPU decodes the bitstream librpccore writes and hands back PCM through rings
 * whose memory it owns: the decoder's mailbox (rtk-main.c, adec_ioctl) creates them, op 17 one per
 * channel, op 18 the host's in-band command ring, op 19 the audio CPU's message ring back. This
 * stands in for that output side only: it decodes nothing. Once the host has written to the
 * command ring (the decoder has been fed), it announces 48 kHz stereo on the message ring and then
 * produces silence, paced by the monotonic clock, as frame records with zeroed PCM. It also reads
 * the command ring's records as the audio CPU would, so the host's writer does not wait on it.
 *
 * Off unless adsp_output is set, at run time (the stockaudio layer sets it): without it, the
 * rings stay as the mailbox made them and nothing here runs.
 *
 * The layout, from a static reading of W20H 04.74.00.01's librpccore (its ring constructor
 * OSAL_RTKConstructor_FromPhyAddr and its per-decoder frame reader):
 *   ring header, 64 bytes of big-endian u32: +4 the data's PA, +8 the size, +0x10 the write PA,
 *     +0x20 + 4 * i read pointer i's PA; empty when write == read, at most size - 1 used
 *   PCM ring: planar, one ring per channel, a big-endian 32-bit word per sample (s16 << 9)
 *   message ring, big-endian u32 words: the format, 84 bytes (four records: {7, 0, 1, 0},
 *     {0, 0, 0, rate, 0, 0, 0, 0}, {0, 0, 2, 0}, {0, channel map bytes, 0}), then per frame
 *     {0, 0, bytes per channel ring, PTS high, PTS low} (PTS in 90 kHz ticks), each written after
 *     its PCM */

#include <linux/jiffies.h>
#include <linux/ktime.h>
#include <linux/list.h>
#include <linux/math64.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/slab.h>
#include <linux/workqueue.h>

#include "rtk-internal.h"

static bool adsp_output;
module_param(adsp_output, bool, 0644);
MODULE_PARM_DESC(adsp_output, "stand in for the audio CPU's decoder output with silence "
                              "(default off)");

#define ADSP_PCM_RINGS 8
#define ADSP_RATE      48000
#define ADSP_CHANNELS  2
#define ADSP_FRAME     1024 /* samples per channel in a frame */
#define ADSP_TICK_MS   5    /* the host polls every 5 ms */
#define ADSP_HDR_WP    0x10
#define ADSP_HDR_RP0   0x20

struct adsp_ring {
    u32 hdr; /* PA, 0: none */
};

struct adsp_dec {
    struct list_head link;
    struct file *file;
    struct adsp_ring pcm[ADSP_PCM_RINGS];
    int pcm_count;
    struct adsp_ring cmd, msg;
    bool fed, announced;
    u64 start_ns, frames;
    u32 cmd_seen; /* command ring bytes read */
};

static LIST_HEAD(adsp_decs);
static DEFINE_MUTEX(adsp_lock);
static void adsp_tick(struct work_struct *work);
static DECLARE_DELAYED_WORK(adsp_work, adsp_tick);

static int hdr_get(u32 hdr, u32 off, u32 *v)
{
    __be32 w;
    int ret = rtk_store_rw(hdr + off, &w, sizeof(w), false);

    *v = be32_to_cpu(w);
    return ret;
}

static int hdr_set(u32 hdr, u32 off, u32 v)
{
    __be32 w = cpu_to_be32(v);

    return rtk_store_rw(hdr + off, &w, sizeof(w), true);
}

struct ring_state {
    u32 begin, size, wp, rp;
};

static int ring_read(const struct adsp_ring *r, struct ring_state *s)
{
    if (!r->hdr || hdr_get(r->hdr, 4, &s->begin) || hdr_get(r->hdr, 8, &s->size) ||
        hdr_get(r->hdr, ADSP_HDR_WP, &s->wp) || hdr_get(r->hdr, ADSP_HDR_RP0, &s->rp))
        return -EIO;
    if (!s->size || s->wp - s->begin >= s->size || s->rp - s->begin >= s->size)
        return -EAGAIN; /* not constructed yet */
    return 0;
}

/* A PCM ring with two readers (librpccore sets the count and reader 1 for itself when the decoder
 * is created for its direct path, obj[0x1f4]): reader 0 is then the audio CPU's own renderer, the
 * stand-in's, which keeps up with the host's reader 1. */
static int pcm_read(const struct adsp_ring *r, struct ring_state *s)
{
    u32 readers, rp1;
    int ret = ring_read(r, s);

    if (ret || hdr_get(r->hdr, 0x14, &readers) || readers < 2 ||
        hdr_get(r->hdr, ADSP_HDR_RP0 + 4, &rp1) || rp1 - s->begin >= s->size)
        return ret;
    if (rp1 != s->rp && !hdr_set(r->hdr, ADSP_HDR_RP0, rp1))
        s->rp = rp1;
    return 0;
}

static u32 ring_used(const struct ring_state *s)
{
    return (s->wp - s->rp + s->size) % s->size;
}

static u32 ring_free(const struct ring_state *s)
{
    return s->size - ring_used(s) - 1;
}

/* writes len bytes at the write pointer (data NULL: zeroes) and advances it */
static int ring_put(const struct adsp_ring *r, struct ring_state *s, const void *data, u32 len)
{
    static const u8 zero[256];
    u32 off = s->wp - s->begin, done = 0;

    if (len > ring_free(s))
        return -ENOSPC;
    while (done < len) {
        u32 n = min(len - done, s->size - off);
        int ret;

        if (!data)
            n = min_t(u32, n, sizeof(zero));
        ret = rtk_store_rw(s->begin + off, data ? (void *)((const u8 *)data + done) : (void *)zero,
                           n, true);
        if (ret)
            return ret;
        done += n;
        off = (off + n) % s->size;
    }
    s->wp = s->begin + off;
    return hdr_set(r->hdr, ADSP_HDR_WP, s->wp);
}

static int msg_put(struct adsp_dec *d, const u32 *words, int n)
{
    __be32 be[21];
    struct ring_state s;
    int ret = ring_read(&d->msg, &s);

    if (ret)
        return ret;
    for (int i = 0; i < n; i++)
        be[i] = cpu_to_be32(words[i]);
    return ring_put(&d->msg, &s, be, n * 4);
}

static void adsp_announce(struct adsp_dec *d)
{
    const u32 info[21] = {
        7, 0,          1, 0,                     /* R1 */
        0, 0,          0, ADSP_RATE, 0, 0, 0, 0, /* R2 */
        0, 0,          2, 0,                     /* R3 */
        0, 0x01020000, 0, 0,         0,          /* R4: channel map bytes 1, 2 */
    };

    if (msg_put(d, info, ARRAY_SIZE(info)))
        return;
    d->announced = true;
    d->start_ns = ktime_get_ns();
    rtk_adec_note("adsp", "format %u Hz %u channels on ring %#x", ADSP_RATE, ADSP_CHANNELS,
                  d->msg.hdr);
}

/* one frame of silence: the PCM, then its record; false when a ring has no room */
static bool adsp_frame(struct adsp_dec *d)
{
    struct ring_state s[ADSP_CHANNELS], m;
    u64 pts = div_u64(d->frames * ADSP_FRAME * 90000, ADSP_RATE);
    u32 rec[5] = {0, 0, ADSP_FRAME * 4, upper_32_bits(pts), lower_32_bits(pts)};

    if (ring_read(&d->msg, &m) || ring_free(&m) < sizeof(rec))
        return false;
    for (int c = 0; c < ADSP_CHANNELS; c++)
        if (pcm_read(&d->pcm[c], &s[c]) || ring_free(&s[c]) < ADSP_FRAME * 4)
            return false;
    for (int c = 0; c < ADSP_CHANNELS; c++)
        if (ring_put(&d->pcm[c], &s[c], NULL, ADSP_FRAME * 4))
            return false;
    if (msg_put(d, rec, ARRAY_SIZE(rec)))
        return false;
    if (!d->frames)
        rtk_adec_note("adsp", "first frame, %u samples", ADSP_FRAME);
    d->frames++;
    return true;
}

/* the audio CPU reads the host's in-band commands: their read pointer follows the write pointer */
static void adsp_commands(struct adsp_dec *d)
{
    struct ring_state s;
    u32 n;

    if (ring_read(&d->cmd, &s))
        return;
    n = ring_used(&s);
    if (!n)
        return;
    if (!d->fed)
        rtk_adec_note("adsp", "fed: %u command bytes on ring %#x", n, d->cmd.hdr);
    d->fed = true;
    d->cmd_seen += n;
    hdr_set(d->cmd.hdr, ADSP_HDR_RP0, s.wp);
}

static void adsp_tick(struct work_struct *work)
{
    struct adsp_dec *d;
    bool any;

    mutex_lock(&adsp_lock);
    list_for_each_entry(d, &adsp_decs, link)
    {
        if (!READ_ONCE(adsp_output) || !d->msg.hdr || !d->cmd.hdr || d->pcm_count < ADSP_CHANNELS)
            continue;
        adsp_commands(d);
        if (!d->fed)
            continue;
        if (!d->announced) {
            adsp_announce(d);
            continue;
        }
        {
            u64 due =
                div_u64((ktime_get_ns() - d->start_ns) * ADSP_RATE, NSEC_PER_SEC) / ADSP_FRAME;

            while (d->frames <= due && adsp_frame(d))
                ;
        }
    }
    any = !list_empty(&adsp_decs);
    mutex_unlock(&adsp_lock);
    if (any)
        schedule_delayed_work(&adsp_work, msecs_to_jiffies(ADSP_TICK_MS));
}

static struct adsp_dec *dec_get(struct file *f)
{
    struct adsp_dec *d;

    list_for_each_entry(d, &adsp_decs, link) if (d->file == f) return d;
    d = kzalloc(sizeof(*d), GFP_KERNEL);
    if (!d)
        return NULL;
    d->file = f;
    list_add_tail(&d->link, &adsp_decs);
    return d;
}

/* the mailbox made a ring for this file's decoder: op 17 a PCM ring (in creation order), 18 the
 * command ring, 19 the message ring */
void rtk_adsp_ring(struct file *f, u32 op, u32 hdr_pa)
{
    struct adsp_dec *d;

    mutex_lock(&adsp_lock);
    d = dec_get(f);
    if (d) {
        if (op == 17 && d->pcm_count < ADSP_PCM_RINGS)
            d->pcm[d->pcm_count++].hdr = hdr_pa;
        else if (op == 18)
            d->cmd.hdr = hdr_pa;
        else if (op == 19)
            d->msg.hdr = hdr_pa;
    }
    mutex_unlock(&adsp_lock);
    schedule_delayed_work(&adsp_work, msecs_to_jiffies(ADSP_TICK_MS));
}

void rtk_adsp_release(struct file *f)
{
    struct adsp_dec *d, *n;

    mutex_lock(&adsp_lock);
    list_for_each_entry_safe(d, n, &adsp_decs, link)
    {
        if (d->file != f)
            continue;
        if (d->fed) {
            struct ring_state p = {}, m = {};
            u32 rp1 = 0;

            ring_read(&d->pcm[0], &p);
            ring_read(&d->msg, &m);
            if (d->pcm[0].hdr)
                hdr_get(d->pcm[0].hdr, ADSP_HDR_RP0 + 4, &rp1);
            rtk_adec_note("adsp",
                          "released after %llu frames, %u command bytes; PCM 0 wp %#x rp %#x "
                          "rp1 %#x, messages wp %#x rp %#x",
                          d->frames, d->cmd_seen, p.wp, p.rp, rp1, m.wp, m.rp);
        }
        list_del(&d->link);
        kfree(d);
    }
    mutex_unlock(&adsp_lock);
}

void rtk_adsp_cleanup(void)
{
    cancel_delayed_work_sync(&adsp_work);
}
