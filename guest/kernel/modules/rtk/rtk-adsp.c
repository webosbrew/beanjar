// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* A stand-in for the audio CPU's decoder (W20H's librpccore).
 *
 * On a set the audio CPU decodes the bitstream librpccore writes and hands back PCM through rings
 * whose memory it owns: the decoder's mailbox (rtk-main.c, adec_ioctl) creates them, op 17 one per
 * channel, op 18 the host's in-band command ring, op 19 the audio CPU's message ring back; op 21
 * hands over the bitstream ring librpccore made itself. This reads the input as the audio CPU
 * would: the in-band records and the access units they mark (adsp-core.c), so the host's writer
 * never waits on it. It decodes nothing yet: once the decoder has been fed, it announces 48 kHz
 * stereo on the message ring and then produces silence, paced by the monotonic clock, as frame
 * records with zeroed PCM.
 *
 * Off unless adsp_output is set, at run time (the stockaudio layer sets it): without it, the
 * rings stay as the mailbox made them and nothing here runs.
 *
 * The rings' layout and the records are adsp-core.h's (and its logic adsp-core.c's, which
 * tests/unit/kernel/test_rtk_adsp.py runs on the host). */

#include <linux/jiffies.h>
#include <linux/ktime.h>
#include <linux/list.h>
#include <linux/math64.h>
#include <linux/minmax.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/slab.h>
#include <linux/workqueue.h>

#include "rtk-internal.h"

static bool adsp_output;
module_param(adsp_output, bool, 0644);
MODULE_PARM_DESC(adsp_output, "stand in for the audio CPU's decoder (default off)");

#define ADSP_RATE     48000
#define ADSP_CHANNELS 2
#define ADSP_TICK_MS  5          /* the host polls every 5 ms */
#define ADSP_AU_MAX   (64 << 10) /* an access unit longer is dropped */
#define ADSP_OP_BS    21         /* the mailbox's op handing over the bitstream ring */

static int adsp_rw(void *ctx, u64 pa, void *buf, u32 len, bool write)
{
    return rtk_store_rw(pa, buf, len, write);
}

static const struct adsp_mem adsp_mem = {.rw = adsp_rw};

struct adsp_dec {
    struct list_head link;
    struct file *file;
    struct adsp_ring pcm[ADSP_PCM_RINGS];
    int pcm_count;
    struct adsp_ring msg;
    struct adsp_in in; /* the command ring, and the bitstream ring once op 21 named it */
    u8 *au_buf;        /* ADSP_AU_MAX bytes, made with the bitstream ring */
    bool fed, announced;
    u64 start_ns, frames;
    u32 cmd_seen; /* command ring bytes read without a bitstream ring */
    u64 units, unit_bytes;
};

static LIST_HEAD(adsp_decs);
static DEFINE_MUTEX(adsp_lock);
static void adsp_tick(struct work_struct *work);
static DECLARE_DELAYED_WORK(adsp_work, adsp_tick);

static void adsp_announce(struct adsp_dec *d)
{
    static const u8 map[ADSP_PCM_RINGS] = {1, 2}; /* the speaker ids of left and right */

    if (adsp_ring_load(&adsp_mem, &d->msg) || adsp_msg_format(&adsp_mem, &d->msg, ADSP_RATE, map))
        return;
    d->announced = true;
    d->start_ns = ktime_get_ns();
    rtk_adec_note("adsp", "format %u Hz %u channels on ring %#x", ADSP_RATE, ADSP_CHANNELS,
                  d->msg.hdr);
}

/* one frame of silence: the PCM, then its record; false when a ring has no room. A PCM ring with
 * two readers (librpccore gives it two for its half-tunnel decoders, obj[0x1f4]) has reader 0 for
 * the audio CPU's own renderer, which keeps up with librpccore's reader 1 here. */
static bool adsp_frame(struct adsp_dec *d)
{
    u64 pts = div_u64(d->frames * ADSP_FRAME * 90000, ADSP_RATE);

    if (adsp_ring_load(&adsp_mem, &d->msg))
        return false;
    for (int c = 0; c < ADSP_CHANNELS; c++)
        if (adsp_ring_load(&adsp_mem, &d->pcm[c]) || adsp_ring_follow(&adsp_mem, &d->pcm[c], 0, 1))
            return false;
    if (adsp_pcm_frame(&adsp_mem, d->pcm, ADSP_CHANNELS, &d->msg, NULL, ADSP_FRAME, pts))
        return false;
    if (!d->frames)
        rtk_adec_note("adsp", "first frame, %u samples", ADSP_FRAME);
    d->frames++;
    return true;
}

/* the audio CPU reads the host's in-band commands: without the bitstream ring, their read pointer
 * just follows the write pointer */
static void adsp_commands(struct adsp_dec *d)
{
    u32 n;

    if (adsp_ring_load(&adsp_mem, &d->in.cmd))
        return;
    n = adsp_ring_avail(&d->in.cmd, 0);
    if (!n)
        return;
    if (!d->fed)
        rtk_adec_note("adsp", "fed: %u command bytes on ring %#x", n, d->in.cmd.hdr);
    d->fed = true;
    d->cmd_seen += n;
    adsp_ring_drain(&adsp_mem, &d->in.cmd, 0);
}

/* with it, the records and the access units they mark */
static void adsp_input(struct adsp_dec *d)
{
    struct adsp_au au = {.buf = d->au_buf, .cap = ADSP_AU_MAX};
    enum adsp_in_event ev;

    while ((ev = adsp_in_next(&adsp_mem, &d->in, &au)) != ADSP_IN_NONE) {
        if (!d->fed)
            rtk_adec_note("adsp", "fed: bitstream ring %#x, commands %#x", d->in.bs.hdr,
                          d->in.cmd.hdr);
        d->fed = true;
        switch (ev) {
        case ADSP_IN_FORMAT:
            rtk_adec_note("adsp", "format class %#x: %*ph", d->in.format[3], 32, d->in.format + 4);
            break;
        case ADSP_IN_AU:
            if (!d->units)
                rtk_adec_note("adsp", "first unit, %u bytes, pts %lld", au.len,
                              au.has_pts ? (long long)au.pts : -1LL);
            d->units++;
            d->unit_bytes += au.len;
            break;
        case ADSP_IN_FLUSH:
            rtk_adec_note("adsp", "new segment after %llu units", d->units);
            break;
        case ADSP_IN_EOS:
            rtk_adec_note("adsp", "end of stream after %llu units, %llu bytes", d->units,
                          d->unit_bytes);
            break;
        default:
            rtk_adec_note("adsp", "a command record it cannot read: commands dropped");
            break;
        }
    }
}

static void adsp_tick(struct work_struct *work)
{
    struct adsp_dec *d;
    bool any;

    mutex_lock(&adsp_lock);
    list_for_each_entry(d, &adsp_decs, link)
    {
        if (!READ_ONCE(adsp_output) || !d->msg.hdr || !d->in.cmd.hdr ||
            d->pcm_count < ADSP_CHANNELS)
            continue;
        if (d->in.bs.hdr && d->au_buf)
            adsp_input(d);
        else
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
 * command ring, 19 the message ring; or was given one, op 21 the bitstream ring */
void rtk_adsp_ring(struct file *f, u32 op, u32 hdr_pa)
{
    struct adsp_dec *d;
    u8 *buf = op == ADSP_OP_BS ? kvmalloc(ADSP_AU_MAX, GFP_KERNEL) : NULL;

    mutex_lock(&adsp_lock);
    d = dec_get(f);
    if (d) {
        if (op == 17 && d->pcm_count < ADSP_PCM_RINGS) {
            d->pcm[d->pcm_count++].hdr = hdr_pa;
        } else if (op == 18) {
            d->in.cmd.hdr = hdr_pa;
        } else if (op == 19) {
            d->msg.hdr = hdr_pa;
        } else if (op == ADSP_OP_BS && buf && !d->au_buf) {
            d->in.bs.hdr = hdr_pa;
            swap(d->au_buf, buf);
        }
    }
    mutex_unlock(&adsp_lock);
    kvfree(buf);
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
            struct adsp_ring *p = &d->pcm[0], *m = &d->msg;

            adsp_ring_load(&adsp_mem, p);
            adsp_ring_load(&adsp_mem, m);
            rtk_adec_note("adsp",
                          "released after %llu frames, %llu units (%llu bytes, %u skipped), %u "
                          "command bytes; PCM 0 wp %#x rp %#x rp1 %#x, messages wp %#x rp %#x",
                          d->frames, d->units, d->unit_bytes, d->in.skipped, d->cmd_seen, p->wp,
                          p->rp[0], p->readers > 1 ? p->rp[1] : 0, m->wp, m->rp[0]);
        }
        list_del(&d->link);
        kvfree(d->au_buf);
        kfree(d);
    }
    mutex_unlock(&adsp_lock);
}

void rtk_adsp_cleanup(void)
{
    cancel_delayed_work_sync(&adsp_work);
}
