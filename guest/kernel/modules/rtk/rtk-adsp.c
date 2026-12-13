// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* A stand-in for the audio CPU's decoder (W20H's librpccore).
 *
 * On a set the audio CPU decodes the bitstream librpccore writes and hands back PCM through rings
 * whose memory it owns: the decoder's mailbox (rtk-main.c, adec_ioctl) creates them, op 17 one per
 * channel, op 18 the host's in-band command ring, op 19 the audio CPU's message ring back; op 21
 * hands over the bitstream ring librpccore made itself. This reads the input as the audio CPU
 * would: the in-band records and the access units they mark (adsp-core.c), so the host's writer
 * never waits on it.
 *
 * The host decodes (docs/research/realtek-dsp-standin.md): each decoder is a DECODE session of
 * WSM2 (include/webos-media.h) asking for S16N, the stream's own channels and rate, over the
 * initramfs's pump (rtk-adsplink.c), which gives it a webos.media.<n> port of its own. A format
 * record opens the session, each access unit is a BUFFER whose answers (PICTURE) are written to the
 * PCM rings with their frame records, the first after the format the decoder announces; the next
 * unit goes when the last one's answers are in and the rings have room for its PCM. A new segment
 * is a FLUSH, the end an EOS whose last answer is followed by the end record.
 *
 * Without the pump, when no port was free, for a format the host is not asked for, or when the
 * pump goes away, the decoder falls back to paced silence (logged once): it announces 48 kHz
 * stereo (or what it had announced) and produces zeroed PCM paced by the monotonic clock, and the
 * input is still read and dropped, so the stock code never waits.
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
#include "../../../../include/rtk-adsp-link.h"
#include "../../../../include/webos-media.h"

static bool adsp_output;
module_param(adsp_output, bool, 0644);
MODULE_PARM_DESC(adsp_output, "stand in for the audio CPU's decoder (default off)");

#define ADSP_RATE     48000
#define ADSP_CHANNELS 2
#define ADSP_TICK_MS  5          /* the host polls every 5 ms */
#define ADSP_AU_MAX   (64 << 10) /* an access unit longer is dropped */
#define ADSP_PCM_AU   (16 << 10) /* LPCM, cut here: a run's bytes at most */
#define ADSP_MSG_MAX  (ADSP_AU_MAX + 256)
#define ADSP_OP_BS    21 /* the mailbox's op handing over the bitstream ring */
/* room each PCM ring needs before a unit goes: its PCM (Opus 120 ms, 5760 frames, at most) */
#define ADSP_ROOM      (6144 * 4)
#define ADSP_ANSWER_NS (2 * NSEC_PER_SEC) /* an answer later than this is taken as lost */

static int adsp_rw(void *ctx, u64 pa, void *buf, u32 len, bool write)
{
    return rtk_store_rw(pa, buf, len, write);
}

static const struct adsp_mem adsp_mem = {.rw = adsp_rw};

enum adsp_mode {
    ADSP_IDLE,   /* not fed yet */
    ADSP_HOST,   /* decoded on the host */
    ADSP_SILENT, /* paced silence */
};

struct adsp_dec {
    struct list_head link;
    struct file *file;
    struct adsp_ring pcm[ADSP_PCM_RINGS];
    int pcm_count;
    struct adsp_ring msg;
    struct adsp_in in; /* the command ring, and the bitstream ring once op 21 named it */
    u8 *au_buf;        /* ADSP_AU_MAX bytes, made with the bitstream ring */
    u8 *wsm;           /* ADSP_MSG_MAX bytes: a message being sent */
    enum adsp_mode mode;
    bool fed, announced;
    u32 rate, channels; /* as announced */
    u64 start_ns, frames;
    u32 cmd_seen; /* command ring bytes read without a bitstream ring */
    u64 units, unit_bytes;
    /* the host session */
    u32 channel, seq;
    bool open;
    u32 awaiting; /* the input whose answers are not all in, 0: none */
    u64 await_ns;
    bool eos_wait;
    u64 pictures, pcm_frames, pcm_dropped, lost;
};

static LIST_HEAD(adsp_decs);
static DEFINE_MUTEX(adsp_lock);
static u32 adsp_channels; /* the last session channel given */
static void adsp_tick(struct work_struct *work);
static DECLARE_DELAYED_WORK(adsp_work, adsp_tick);

static void adsp_announce(struct adsp_dec *d, u32 rate, u32 channels, const u8 *map)
{
    if (adsp_ring_load(&adsp_mem, &d->msg) || adsp_msg_format(&adsp_mem, &d->msg, rate, map))
        return;
    d->announced = true;
    d->rate = rate;
    d->channels = channels;
    d->start_ns = ktime_get_ns();
    d->frames = 0;
    rtk_adec_note("adsp", "format %u Hz %u channels (%*ph) on ring %#x", rate, channels,
                  ADSP_PCM_RINGS, map, d->msg.hdr);
}

/* the PCM rings loaded; a ring with two readers (librpccore gives it two for its half-tunnel
 * decoders, obj[0x1f4]) has reader 0 for the audio CPU's own renderer, which keeps up with
 * librpccore's reader 1 here */
static bool adsp_rings(struct adsp_dec *d)
{
    if (adsp_ring_load(&adsp_mem, &d->msg))
        return false;
    for (int c = 0; c < d->pcm_count; c++)
        if (adsp_ring_load(&adsp_mem, &d->pcm[c]) || adsp_ring_follow(&adsp_mem, &d->pcm[c], 0, 1))
            return false;
    return true;
}

/* one frame of silence: the PCM, then its record; false when a ring has no room */
static bool adsp_silent_frame(struct adsp_dec *d)
{
    u64 pts = div_u64(d->frames * ADSP_FRAME * 90000, d->rate);

    if (!adsp_rings(d) ||
        adsp_pcm_frame(&adsp_mem, d->pcm, d->channels, &d->msg, NULL, ADSP_FRAME, pts))
        return false;
    if (!d->frames)
        rtk_adec_note("adsp", "first frame of silence, %u samples", ADSP_FRAME);
    d->frames++;
    return true;
}

/* a WSM2 message of the session to the pump */
static int adsp_send(struct adsp_dec *d, u16 type, const void *a, u32 alen, const void *b, u32 blen)
{
    u32 len = adsp_wsm(d->wsm, ADSP_MSG_MAX, type, d->seq + 1, ktime_get_ns(), a, alen, b, blen);
    int ret;

    if (!len)
        return -EMSGSIZE;
    ret = rtk_adsp_send(d->channel, d->wsm, len);
    if (!ret)
        d->seq++;
    return ret;
}

/* the session ends: CLOSE gives its port back (the pump closes it) */
static void adsp_close(struct adsp_dec *d)
{
    if (d->open)
        adsp_send(d, WEBOS_MEDIA_CLOSE, NULL, 0, NULL, 0);
    d->open = false;
    d->awaiting = 0;
    d->eos_wait = false;
}

static void adsp_silence(struct adsp_dec *d, const char *why)
{
    if (d->mode != ADSP_SILENT)
        rtk_adec_note("adsp", "channel %u: paced silence: %s", d->channel, why);
    adsp_close(d);
    d->mode = ADSP_SILENT;
}

/* a format record: the session (again), as a DECODE of S16N */
static void adsp_open(struct adsp_dec *d)
{
    struct webos_media_open o = {.kind = WEBOS_MEDIA_AUDIO, .pid = 0, .channel = d->channel};
    struct webos_media_decode dec = {.format = WEBOS_MEDIA_S16N};
    char caps[256];

    if (adsp_caps(d->in.format, caps, sizeof(caps))) {
        adsp_close(d);
        adsp_silence(d, "a format the host is not asked for");
        rtk_adec_note("adsp", "format class %#x: %*ph", d->in.format[3], 32, d->in.format + 4);
        return;
    }
    adsp_close(d);
    strscpy(o.element, "rtk-adsp", sizeof(o.element));
    if (adsp_send(d, WEBOS_MEDIA_OPEN, &o, sizeof(o), NULL, 0) ||
        adsp_send(d, WEBOS_MEDIA_CAPS, caps, strlen(caps) + 1, NULL, 0) ||
        adsp_send(d, WEBOS_MEDIA_DECODE, &dec, sizeof(dec), NULL, 0)) {
        adsp_silence(d, "the pump's queue is full");
        return;
    }
    d->open = true;
    rtk_adec_note("adsp", "channel %u: %s", d->channel, caps);
}

static bool adsp_room(struct adsp_dec *d)
{
    if (rtk_adsp_link_room() < ADSP_MSG_MAX + 2 * sizeof(struct rtk_adsp_frame) + 1024)
        return false;
    if (!adsp_rings(d))
        return false;
    for (int c = 0; c < d->pcm_count; c++)
        if (adsp_ring_room(&d->pcm[c]) < ADSP_ROOM)
            return false;
    return adsp_ring_room(&d->msg) >= 64;
}

/* the input to the host: one event at a time, a unit only when the last one's answers are in */
static void adsp_host(struct adsp_dec *d)
{
    struct adsp_au au = {.buf = d->au_buf, .cap = ADSP_AU_MAX};
    enum adsp_in_event ev;

    if (d->awaiting && ktime_get_ns() - d->await_ns > ADSP_ANSWER_NS) {
        if (!d->lost++)
            rtk_adec_note("adsp", "channel %u: no answer to input %u: going on", d->channel,
                          d->awaiting);
        d->awaiting = 0;
    }
    while (d->mode == ADSP_HOST && !d->awaiting && adsp_room(d)) {
        if (d->in.have_format && d->in.format[3] == ADSP_CLASS_LPCM)
            au.cap = ADSP_PCM_AU;
        ev = adsp_in_next(&adsp_mem, &d->in, &au);
        if (ev == ADSP_IN_NONE)
            return;
        switch (ev) {
        case ADSP_IN_FORMAT:
            adsp_open(d);
            break;
        case ADSP_IN_AU: {
            s64 pts = au.has_pts ? (s64)div_u64(au.pts * 100000, 9) : WEBOS_MEDIA_NONE;
            struct webos_media_buffer b = {
                .pts = pts, .dts = pts, .duration = WEBOS_MEDIA_NONE, .stream_time = pts};

            d->units++;
            d->unit_bytes += au.len;
            if (!d->open)
                break; /* no format yet: dropped */
            if (adsp_send(d, WEBOS_MEDIA_BUFFER, &b, sizeof(b), au.buf, au.len)) {
                adsp_silence(d, "the pump's queue is full");
                break;
            }
            d->awaiting = d->seq;
            d->await_ns = ktime_get_ns();
            break;
        }
        case ADSP_IN_FLUSH:
            if (d->open)
                adsp_send(d, WEBOS_MEDIA_FLUSH, NULL, 0, NULL, 0);
            break;
        case ADSP_IN_EOS:
            if (d->open && !adsp_send(d, WEBOS_MEDIA_EOS, NULL, 0, NULL, 0)) {
                d->awaiting = d->seq;
                d->await_ns = ktime_get_ns();
                d->eos_wait = true;
            } else if (adsp_ring_load(&adsp_mem, &d->msg) == 0) {
                adsp_msg_eos(&adsp_mem, &d->msg);
            }
            break;
        default:
            rtk_adec_note("adsp", "a command record it cannot read: commands dropped");
            break;
        }
    }
}

/* silence: the input read and dropped */
static void adsp_drop_input(struct adsp_dec *d)
{
    struct adsp_au au = {.buf = d->au_buf, .cap = ADSP_AU_MAX};
    enum adsp_in_event ev;

    while ((ev = adsp_in_next(&adsp_mem, &d->in, &au)) != ADSP_IN_NONE) {
        if (ev == ADSP_IN_AU) {
            d->units++;
            d->unit_bytes += au.len;
        } else if (ev == ADSP_IN_EOS && adsp_ring_load(&adsp_mem, &d->msg) == 0) {
            adsp_msg_eos(&adsp_mem, &d->msg);
        }
    }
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
    d->fed = true;
    d->cmd_seen += n;
    adsp_ring_drain(&adsp_mem, &d->in.cmd, 0);
}

static void adsp_feed(struct adsp_dec *d)
{
    if (!d->in.bs.hdr || !d->au_buf) {
        adsp_commands(d);
        if (d->fed && d->mode == ADSP_IDLE)
            adsp_silence(d, "no bitstream ring");
        return;
    }
    if (d->mode == ADSP_IDLE) {
        if (!adsp_rings(d) || (!adsp_ring_avail(&d->in.cmd, 0) && !adsp_ring_avail(&d->in.bs, 0)))
            return;
        d->fed = true;
        d->channel = ++adsp_channels ? adsp_channels : ++adsp_channels;
        rtk_adec_note("adsp", "fed: bitstream ring %#x, commands %#x, channel %u", d->in.bs.hdr,
                      d->in.cmd.hdr, d->channel);
        if (rtk_adsp_link_up())
            d->mode = ADSP_HOST;
        else
            adsp_silence(d, "no pump on " RTK_ADSP_DEVICE);
    }
    if (d->mode == ADSP_HOST)
        adsp_host(d);
    else
        adsp_drop_input(d);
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
        adsp_feed(d);
        if (d->mode != ADSP_SILENT)
            continue;
        if (!d->announced) {
            static const u8 stereo[ADSP_PCM_RINGS] = {1, 2};

            adsp_announce(d, ADSP_RATE, ADSP_CHANNELS, stereo);
            continue;
        }
        {
            u64 due = div_u64((ktime_get_ns() - d->start_ns) * d->rate, NSEC_PER_SEC) / ADSP_FRAME;

            while (d->frames <= due && adsp_silent_frame(d))
                ;
        }
    }
    any = !list_empty(&adsp_decs);
    mutex_unlock(&adsp_lock);
    if (any)
        schedule_delayed_work(&adsp_work, msecs_to_jiffies(ADSP_TICK_MS));
}

/* ---- the host's answers ---- */

static struct adsp_dec *dec_by_channel(u32 channel)
{
    struct adsp_dec *d;

    list_for_each_entry(d, &adsp_decs,
                        link) if (d->channel == channel && d->mode == ADSP_HOST) return d;
    return NULL;
}

/* a PICTURE of S16N: the samples into the rings, as the decoder's output */
static void adsp_picture(struct adsp_dec *d, const struct webos_media_picture *p, const u8 *samples,
                         u32 bytes)
{
    u32 n = p->width, ch = p->height;

    if (p->input != d->awaiting)
        return; /* an answer to an input before a flush */
    if (p->format == WEBOS_MEDIA_S16N && n && ch && ch <= (u32)d->pcm_count &&
        bytes >= n * ch * 2 && p->stride[1]) {
        d->pictures++;
        if (!d->announced) {
            u8 map[ADSP_PCM_RINGS];

            adsp_speaker_map(ch, p->offset[1], map);
            adsp_announce(d, p->stride[1], ch, map);
        }
        if (ch != d->channels || p->stride[1] != d->rate) { /* librpccore keeps the first */
            if (!d->pcm_dropped++)
                rtk_adec_note("adsp", "channel %u: %u Hz %u channels after %u Hz %u: dropped",
                              d->channel, p->stride[1], ch, d->rate, d->channels);
        } else if (!adsp_rings(d) ||
                   adsp_pcm_frame(&adsp_mem, d->pcm, ch, &d->msg, (const s16 *)samples, n,
                                  p->pts == WEBOS_MEDIA_NONE ? 0
                                                             : div_u64((u64)p->pts * 9, 100000))) {
            if (!d->pcm_dropped++)
                rtk_adec_note("adsp", "channel %u: no room for %u frames: dropped", d->channel, n);
        } else {
            if (!d->pcm_frames)
                rtk_adec_note("adsp", "channel %u: first PCM, %u frames", d->channel, n);
            d->pcm_frames += n;
        }
    }
    if (p->flags & WEBOS_MEDIA_PICTURE_LAST) {
        d->awaiting = 0;
        if (d->eos_wait && adsp_ring_load(&adsp_mem, &d->msg) == 0) {
            adsp_msg_eos(&adsp_mem, &d->msg);
            rtk_adec_note("adsp", "channel %u: end of stream after %llu frames", d->channel,
                          d->pcm_frames);
        }
        d->eos_wait = false;
    }
}

void rtk_adsp_receive(u32 channel, const u8 *msg, u32 len)
{
    const struct webos_media_header *h = (const void *)msg;
    struct adsp_dec *d;

    if (len < sizeof(*h) || h->magic != WEBOS_MEDIA_MAGIC || h->size != len - sizeof(*h))
        return;
    mutex_lock(&adsp_lock);
    d = dec_by_channel(channel);
    if (d && h->type == WEBOS_MEDIA_PICTURE && h->size >= sizeof(struct webos_media_picture))
        adsp_picture(d, (const void *)(msg + sizeof(*h)),
                     msg + sizeof(*h) + sizeof(struct webos_media_picture),
                     h->size - sizeof(struct webos_media_picture));
    mutex_unlock(&adsp_lock);
    schedule_delayed_work(&adsp_work, 0);
}

void rtk_adsp_refused(u32 channel)
{
    struct adsp_dec *d;

    mutex_lock(&adsp_lock);
    d = dec_by_channel(channel);
    if (d)
        adsp_silence(d, "no webos.media port was free");
    mutex_unlock(&adsp_lock);
}

void rtk_adsp_link_down(void)
{
    struct adsp_dec *d;

    mutex_lock(&adsp_lock);
    list_for_each_entry(d, &adsp_decs, link) if (d->mode == ADSP_HOST)
        adsp_silence(d, "the pump went away");
    mutex_unlock(&adsp_lock);
}

/* ---- the decoders ---- */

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
    u8 *wsm = op == ADSP_OP_BS ? kvmalloc(ADSP_MSG_MAX, GFP_KERNEL) : NULL;

    mutex_lock(&adsp_lock);
    d = dec_get(f);
    if (d) {
        if (op == 17 && d->pcm_count < ADSP_PCM_RINGS) {
            d->pcm[d->pcm_count++].hdr = hdr_pa;
        } else if (op == 18) {
            d->in.cmd.hdr = hdr_pa;
        } else if (op == 19) {
            d->msg.hdr = hdr_pa;
        } else if (op == ADSP_OP_BS && buf && wsm && !d->au_buf) {
            d->in.bs.hdr = hdr_pa;
            swap(d->au_buf, buf);
            swap(d->wsm, wsm);
        }
    }
    mutex_unlock(&adsp_lock);
    kvfree(buf);
    kvfree(wsm);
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
        if (d->mode == ADSP_HOST)
            adsp_close(d);
        if (d->fed) {
            struct adsp_ring *p = &d->pcm[0], *m = &d->msg;

            adsp_ring_load(&adsp_mem, p);
            adsp_ring_load(&adsp_mem, m);
            rtk_adec_note("adsp",
                          "channel %u released: %llu units (%llu bytes, %u skipped), %llu "
                          "pictures, %llu PCM frames (%llu dropped, %llu answers lost), %llu "
                          "silent frames, %u command bytes; PCM 0 wp %#x rp %#x rp1 %#x, "
                          "messages wp %#x rp %#x",
                          d->channel, d->units, d->unit_bytes, d->in.skipped, d->pictures,
                          d->pcm_frames, d->pcm_dropped, d->lost, d->frames, d->cmd_seen, p->wp,
                          p->rp[0], p->readers > 1 ? p->rp[1] : 0, m->wp, m->rp[0]);
        }
        list_del(&d->link);
        kvfree(d->au_buf);
        kvfree(d->wsm);
        kfree(d);
    }
    mutex_unlock(&adsp_lock);
}

void rtk_adsp_cleanup(void)
{
    cancel_delayed_work_sync(&adsp_work);
}
