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
 * The rings' layout and the records are adsp-core.h's (and its logic adsp-core.c's, which
 * tests/unit/kernel/test_rtk_adsp.py runs on the host). */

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

#define ADSP_RATE     48000
#define ADSP_CHANNELS 2
#define ADSP_TICK_MS  5 /* the host polls every 5 ms */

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
    struct adsp_ring cmd, msg;
    bool fed, announced;
    u64 start_ns, frames;
    u32 cmd_seen; /* command ring bytes read */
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

/* the audio CPU reads the host's in-band commands: their read pointer follows the write pointer */
static void adsp_commands(struct adsp_dec *d)
{
    u32 n;

    if (adsp_ring_load(&adsp_mem, &d->cmd))
        return;
    n = adsp_ring_avail(&d->cmd, 0);
    if (!n)
        return;
    if (!d->fed)
        rtk_adec_note("adsp", "fed: %u command bytes on ring %#x", n, d->cmd.hdr);
    d->fed = true;
    d->cmd_seen += n;
    adsp_ring_drain(&adsp_mem, &d->cmd, 0);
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
            struct adsp_ring *p = &d->pcm[0], *m = &d->msg;

            adsp_ring_load(&adsp_mem, p);
            adsp_ring_load(&adsp_mem, m);
            rtk_adec_note("adsp",
                          "released after %llu frames, %u command bytes; PCM 0 wp %#x rp %#x "
                          "rp1 %#x, messages wp %#x rp %#x",
                          d->frames, d->cmd_seen, p->wp, p->rp[0], p->readers > 1 ? p->rp[1] : 0,
                          m->wp, m->rp[0]);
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
