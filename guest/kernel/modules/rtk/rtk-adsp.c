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
 * The audio CPU's AO renders: from a decoder's Run (mailbox op 6) it reads reader 0 of the
 * decoder's PCM rings (librpccore gives its half-tunnel decoders a second reader), and from a
 * flash pin's Run (RPC 201, rpc_flash) the interleaved ring rasink writes. Each 5 ms of output is
 * mixed to stereo by the firmware's rules (adsp-core.c), at 48 kHz, and sent as an audio/x-raw
 * session of its own, each chunk stamped with the guest monotonic time it is to be heard at,
 * WEBOS_MEDIA_LEAD_NS ahead, as the tuner pump does. Rendering runs at real time whether or not
 * the host takes the stream (no pump, no free port: the chunks are dropped), so the stock code's
 * rings move as on a set. As it crosses a decoder's frames it writes that decoder's refclock
 * (the PA "fw@ gstinit" gave its AO pin): RCD = PTS - STC at the time the sample is heard. The
 * other fw@ commands' rules (gststate, gstsync, gstfocus, gstupdate) are the audio CPU's
 * (docs/research/realtek-dsp-standin.md, section 3). ao_level answers the AO's queued time.
 *
 * Off unless adsp_output is set, at run time (the stockaudio layer sets it): without it, the
 * rings stay as the mailbox made them and nothing here runs.
 *
 * The rings' layout and the records are adsp-core.h's (and its logic adsp-core.c's, which
 * tests/unit/kernel/test_rtk_adsp.py runs on the host). */

#include <linux/compat.h>
#include <linux/jiffies.h>
#include <linux/ktime.h>
#include <linux/list.h>
#include <linux/math64.h>
#include <linux/minmax.h>
#include <linux/mm.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/proc_fs.h>
#include <linux/seq_file.h>
#include <linux/slab.h>
#include <linux/uaccess.h>
#include <linux/workqueue.h>

#include "lgemu-drv.h"
#include "rtk-internal.h"
#include "../../../../include/rtk-adsp-link.h"
#include "../../../../include/webos-media.h"

static bool adsp_output;
module_param(adsp_output, bool, 0644);
MODULE_PARM_DESC(adsp_output, "stand in for the audio CPU's decoder (default off)");
/* rasink's flash pins: AUDIO_RPC_ToAgent's InitRingBufferHeader {instance, pin, 8 ring header PAs,
 * reader, rings; 0 rings: released}, Run, Pause and Stop {instance | pin}, Flush {instance, pin},
 * PrivateInfo {instance, type, ...}, type 2 the pin's format {.., channels, format, rate, 0, pin}
 * (W20H's libracodec rasink_configure), type 7 its release {.., pin} [I] */
static char *rpc_flash;
module_param(rpc_flash, charp, 0444);
MODULE_PARM_DESC(rpc_flash, "the flash pins' RPCs, program:init:run:pause:stop:flush:privateinfo "
                            "(W20H 201:3:4:5:6:8:253); unset: flash pins not read");
/* the AO's queued time, 90 kHz ticks: KADP_AUDIO_GetAOOutBufLevel's ioctl on the node (rasink's
 * delay) and the register it stands for */
static char *ao_level;
module_param(ao_level, charp, 0444);
MODULE_PARM_DESC(ao_level, "the AO's queued time, node:ioctl:register (W20H "
                           "rtkaudio:0x8004610e:0xb800607c); unset: not answered");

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
/* the AO */
#define AO_RATE       48000
#define AO_CHUNK      240  /* frames per chunk sent: 5 ms */
#define AO_STAGE      1024 /* input frames a pin holds per channel (96 kHz for a chunk: 482) */
#define AO_IDLE_NS    (2 * NSEC_PER_SEC) /* the session closes after this long with no pin */
#define AO_MAX_CHUNKS 64                 /* chunks per tick at most: later, the output restarts */
#define AO_FLASH_PIN  15                 /* the first flash pin; its mixer is pin - 15 */
#define AO_FLASH_PINS 8
/* the digital output's chunk: every channel of one, and the queue room it leaves for the others
 * (the speakers' session and the decoders' input), so it is what a full queue drops first */
#define AO_DIG_BYTES   (AO_CHUNK * ADSP_PCM_RINGS * 2)
#define AO_DIG_RESERVE (256u << 10)
#define AO_REFS        8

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
    u64 stall_ns, stall_told; /* the input waiting with bytes in the bitstream, since */
    u32 stalls;
    /* the AO's reading (reader 0, from op 6) */
    u8 map[ADSP_PCM_RINGS]; /* as announced */
    u64 written, consumed;  /* frames per ring written, and read by the AO */
    struct adsp_ptsq ptsq;  /* the frame records' PTS by frame */
    bool render, rendering; /* op 6 came; the AO has begun reading */
    struct adsp_rs rs;
    u32 rs_rate;
    s32 *stage; /* ADSP_PCM_RINGS * AO_STAGE, made with the bitstream ring */
    u32 have;
    u64 underruns;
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
    memcpy(d->map, map, ADSP_PCM_RINGS);
    d->start_ns = ktime_get_ns();
    d->frames = 0;
    rtk_adec_note("adsp", "format %u Hz %u channels (%*ph) on ring %#x", rate, channels,
                  ADSP_PCM_RINGS, map, d->msg.hdr);
}

/* the AO reads this decoder's reader 0 */
static bool ao_pin_started(const struct adsp_dec *d);

/* the AO reads this decoder's reader 0: from its Run (op 6), or once "fw@ gststate" has started
 * its AO pin's refclock (W20H's half-tunnel playback sends no op 6) */
static bool adsp_rendered(const struct adsp_dec *d)
{
    return (d->render || ao_pin_started(d)) && d->stage && d->announced && d->pcm[0].readers > 1;
}

/* the PCM rings loaded; a ring with two readers (librpccore gives it two for its half-tunnel
 * decoders, obj[0x1f4]) has reader 0 for the audio CPU's own renderer: the AO's once the decoder
 * runs (op 6), until then keeping up with librpccore's reader 1 */
static bool adsp_rings(struct adsp_dec *d)
{
    if (adsp_ring_load(&adsp_mem, &d->msg))
        return false;
    for (int c = 0; c < d->pcm_count; c++)
        if (adsp_ring_load(&adsp_mem, &d->pcm[c]))
            return false;
    if (!adsp_rendered(d)) {
        for (int c = 0; c < d->pcm_count; c++)
            if (adsp_ring_follow(&adsp_mem, &d->pcm[c], 0, 1))
                return false;
    } else if (!d->rendering) { /* the frames reader 0 has yet to read are the last written */
        u64 left = adsp_ring_avail(&d->pcm[0], 0) / 4;

        d->rendering = true;
        d->consumed = d->written > left ? d->written - left : 0;
    }
    return true;
}

/* n frames written at PTS pts (90 kHz) */
static void adsp_written(struct adsp_dec *d, u32 n, u64 pts)
{
    adsp_ptsq_push(&d->ptsq, d->written, pts);
    d->written += n;
}

/* one frame of silence: the PCM, then its record; false when a ring has no room */
static bool adsp_silent_frame(struct adsp_dec *d)
{
    u64 pts = div_u64(d->frames * ADSP_FRAME * 90000, d->rate);

    if (!adsp_rings(d) || adsp_pcm_frame(&adsp_mem, d->pcm, d->pcm_count, d->channels, &d->msg,
                                         NULL, ADSP_FRAME, pts))
        return false;
    if (!d->frames)
        rtk_adec_note("adsp", "first frame of silence, %u samples", ADSP_FRAME);
    adsp_written(d, ADSP_FRAME, pts);
    d->frames++;
    return true;
}

/* a WSM2 message of the session to the pump */
static int adsp_send(struct adsp_dec *d, u16 type, const void *a, u32 alen, const void *b, u32 blen)
{
    u32 len = adsp_wsm(d->wsm, ADSP_MSG_MAX, type, d->seq + 1, ktime_get_ns(), WEBOS_MEDIA_NONE, a,
                       alen, b, blen);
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

/* NULL when the next unit's answers have room; else what is short of it */
static const char *adsp_room(struct adsp_dec *d)
{
    if (rtk_adsp_link_room() < ADSP_MSG_MAX + 2 * sizeof(struct rtk_adsp_frame) + 1024)
        return "the pump";
    if (!adsp_rings(d))
        return "the rings";
    for (int c = 0; c < d->pcm_count; c++)
        if (adsp_ring_room(&d->pcm[c]) < ADSP_ROOM)
            return "PCM ring room";
    return adsp_ring_room(&d->msg) >= 64 ? NULL : "message ring room";
}

/* the input to the host: one event at a time, a unit only when the last one's answers are in */
/* the input not taken while the bitstream holds bytes: logged (at most a few times) when it lasts
 * a second, with the rings' state */
static void adsp_stalled(struct adsp_dec *d, const char *why)
{
    u64 now = ktime_get_ns();
    u8 bs[16] = {0}, cmd[16] = {0};
    u32 n;

    if (adsp_ring_load(&adsp_mem, &d->in.bs) || !adsp_ring_avail(&d->in.bs, 0)) {
        d->stall_ns = 0;
        return;
    }
    if (!d->stall_ns) {
        d->stall_ns = now;
        return;
    }
    if (now - d->stall_ns < NSEC_PER_SEC || d->stalls >= 4 || d->stall_told == d->stall_ns)
        return;
    d->stall_told = d->stall_ns;
    d->stalls++;
    adsp_ring_load(&adsp_mem, &d->in.cmd);
    n = min_t(u32, adsp_ring_avail(&d->in.bs, 0), sizeof(bs));
    rtk_store_rw(d->in.bs.rp[0], bs, n, false);
    n = min_t(u32, adsp_ring_avail(&d->in.cmd, 0), sizeof(cmd));
    rtk_store_rw(d->in.cmd.rp[0], cmd, n, false);
    rtk_adec_note("adsp", "ch %u waits on %s: bs %#x/%u %*ph", d->channel, why, d->in.bs.rp[0],
                  adsp_ring_avail(&d->in.bs, 0), 16, bs);
    rtk_adec_note("adsp", "ch %u: cmd %#x/%u %*ph aw %u", d->channel, d->in.cmd.rp[0],
                  adsp_ring_avail(&d->in.cmd, 0), 16, cmd, d->awaiting);
    {
        struct adsp_ring *p = &d->pcm[0], *m = &d->msg;

        for (int c = 1; c < d->pcm_count; c++)
            if (adsp_ring_room(&d->pcm[c]) < adsp_ring_room(p))
                p = &d->pcm[c];
        rtk_adec_note("adsp",
                      "ch %u: pcm%d %#x+%#x r%u wp %#x rp %#x %#x %#x %#x; msg wp %#x rp %#x",
                      d->channel, (int)(p - d->pcm), p->begin, p->size, p->readers, p->wp, p->rp[0],
                      p->rp[1], p->rp[2], p->rp[3], m->wp, m->rp[0]);
    }
}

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
    for (;;) {
        const char *why = d->mode != ADSP_HOST ? NULL : d->awaiting ? "an answer" : adsp_room(d);

        if (!why && d->mode == ADSP_HOST) {
            if (d->in.have_format && d->in.format[3] == ADSP_CLASS_LPCM)
                au.cap = ADSP_PCM_AU;
            ev = adsp_in_next(&adsp_mem, &d->in, &au);
            if (ev == ADSP_IN_NONE)
                why = "input";
        }
        if (why) {
            adsp_stalled(d, why);
            return;
        }
        if (d->mode != ADSP_HOST)
            return;
        d->stall_ns = 0;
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
        if (!adsp_rings(d) || !adsp_in_ready(&adsp_mem, &d->in))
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

/* ---- the AO ---- */

/* a flash pin: rasink's interleaved S16LE ring */
struct ao_flash {
    u32 inst, channels, rate, reader;
    struct adsp_ring ring;
    bool running;
    struct adsp_rs rs;
    u32 rs_rate;
    s32 *stage; /* ADSP_PCM_RINGS * AO_STAGE, made with the ring */
    u32 have;
    u64 frames, underruns;
};

/* a refclock the fw@ commands name: an AO pin's (gstinit), or a sink's (gststate, gstsync) */
struct ao_ref {
    u32 pa;
    int pin; /* -1: none */
    bool armed, paused;
    bool started; /* a gststate has run it */
};

static struct {
    /* the host's session */
    u32 channel, seq;
    enum { AO_OFF, AO_OPEN, AO_REFUSED } state;
    u8 wsm[sizeof(struct webos_media_header) + sizeof(struct webos_media_buffer) + AO_CHUNK * 4];
    /* the output's time: frame f is heard at base_ns + (f - base_frames) / AO_RATE */
    u64 frames, base_frames, base_ns, idle_ns;
    bool active;
    u64 chunks, sent, dropped;
    /* the pins */
    struct ao_flash flash[AO_FLASH_PINS];
    struct ao_ref refs[AO_REFS];
    s32 sync_delay_ms;               /* gstsyncoffset */
    bool directmedia[AO_FLASH_PINS]; /* gstdirectmediasink's, by mixer port, until gstapptype 0 */
    /* the digital output's session, beside the speakers': its layout (speaker ids, a bit each)
     * and the mode it was opened in; a change of either makes a new one */
    struct {
        u32 channel, seq, ids;
        enum adsp_dout_format format;
        int state; /* AO_OFF, AO_OPEN, AO_REFUSED */
        u64 chunks, sent, dropped;
    } dig;
    struct adsp_dout dout;            /* the digital output's mode */
    int dout_port;                    /* the mixer port that forced PCM, -1 none (MAT or not yet) */
    u32 dout_changes;                 /* the mode's changes since the module loaded */
    int focus;                        /* gstfocus, gstupdate: -1 none */
    bool hybrid[ADSP_AO_PINS + 2];    /* gstupdate's flag, cleared by gstfocus */
    int hybrid_mix[ADSP_AO_PINS + 2]; /* gstupdate's flash mixer of each pp */
    u32 flash_rpc[7];                 /* rpc_flash, parsed */
    bool flash_parsed, flash_ok;
    u32 *level_reg, level_rule[2];
    char level_node[16];
    bool level_parsed, level_ok;
    u32 level; /* 90 kHz ticks */
} ao = {.focus = -1, .dout = {ADSP_DOUT_INIT, 2, false}, .dout_port = -1};

/* the render's work buffers (adsp_lock) */
static s32 ao_l[AO_CHUNK], ao_r[AO_CHUNK], ao_out[ADSP_PCM_RINGS * AO_CHUNK],
    ao_bus[ADSP_PCM_RINGS * AO_CHUNK];
static u8 ao_raw[AO_STAGE * ADSP_PCM_RINGS * 2];
/* the digital output's mix, samples and message */
static s32 ao_dig_bus[ADSP_PCM_RINGS * AO_CHUNK];
static s16 ao_dig_pcm[ADSP_PCM_RINGS * AO_CHUNK];
static u8 ao_dig_wsm[sizeof(struct webos_media_header) + sizeof(struct webos_media_buffer) +
                     AO_DIG_BYTES];

static u64 ao_at(u64 frame)
{
    return ao.base_ns + div_u64((frame - ao.base_frames) * NSEC_PER_SEC, AO_RATE);
}

static s64 stc90(u64 ns)
{
    return (s64)mul_u64_u32_div(ns, 9, 100000);
}

static struct ao_ref *ao_ref_by_pa(u32 pa, bool make)
{
    struct ao_ref *free = NULL;

    if (!pa)
        return NULL;
    for (int i = 0; i < AO_REFS; i++) {
        if (ao.refs[i].pa == pa)
            return &ao.refs[i];
        if (!ao.refs[i].pa && !free)
            free = &ao.refs[i];
    }
    if (!make)
        return NULL;
    if (!free)
        free = &ao.refs[0]; /* the oldest kind of guess: reuse */
    *free = (struct ao_ref){.pa = pa, .pin = -1, .armed = true};
    return free;
}

static struct ao_ref *ao_ref_by_pin(int pin)
{
    for (int i = 0; i < AO_REFS; i++)
        if (ao.refs[i].pa && ao.refs[i].pin == pin)
            return &ao.refs[i];
    return NULL;
}

/* a decoder the AO reads, and not paused */
static bool ao_pin_started(const struct adsp_dec *d)
{
    int pin = rtk_adec_pin(d->file);
    struct ao_ref *ref = pin >= 0 ? ao_ref_by_pin(pin) : NULL;

    return ref && ref->started;
}

static bool ao_main_active(struct adsp_dec *d, struct ao_ref **ref)
{
    int pin;

    *ref = NULL;
    if (!adsp_rendered(d))
        return false;
    pin = rtk_adec_pin(d->file);
    if (pin >= 0)
        *ref = ao_ref_by_pin(pin);
    return !*ref || !(*ref)->paused;
}

/* up to need frames of the decoder's rings in its stage */
static void ao_main_fill(struct adsp_dec *d, u32 need)
{
    u32 avail = U32_MAX, k;

    need = min_t(u32, need, AO_STAGE);
    if (d->have >= need)
        return;
    for (int c = 0; c < d->pcm_count; c++)
        avail = min(avail, adsp_ring_avail(&d->pcm[c], 0) / 4);
    k = min(need - d->have, avail);
    if (!k)
        return;
    /* every ring moves: the frames fill all of them (adsp_pcm_frame), the unused with zeros */
    for (int c = 0; c < d->pcm_count; c++) {
        s32 *to = d->stage + c * AO_STAGE + d->have;

        if ((u32)c >= d->channels) {
            adsp_ring_get(&adsp_mem, &d->pcm[c], 0, NULL, k * 4);
            continue;
        }
        if (adsp_ring_get(&adsp_mem, &d->pcm[c], 0, ao_raw, k * 4))
            return;
        for (u32 i = 0; i < k; i++)
            to[i] = (s32)adsp_be32(ao_raw + 4 * i) >> 9;
    }
    d->have += k;
}

static void ao_flash_fill(struct ao_flash *f, u32 need)
{
    u32 frame = f->channels * 2, k;

    need = min_t(u32, need, AO_STAGE);
    if (f->have >= need || adsp_ring_load(&adsp_mem, &f->ring) || f->reader >= f->ring.readers)
        return;
    k = min(need - f->have, adsp_ring_avail(&f->ring, f->reader) / frame);
    if (!k || adsp_ring_get(&adsp_mem, &f->ring, f->reader, ao_raw, k * frame))
        return;
    for (u32 i = 0; i < k; i++)
        for (u32 c = 0; c < f->channels && c < ADSP_PCM_RINGS; c++) {
            const u8 *s = ao_raw + i * frame + 2 * c;

            f->stage[c * AO_STAGE + f->have + i] = (s16)(s[0] | s[1] << 8);
        }
    f->have += k;
}

/* the stage resampled to AO_CHUNK frames of ao_out; the input frames used (the stage moves on) */
static u32 ao_resample(struct adsp_rs *rs, u32 *rs_rate, u32 rate, s32 *stage, u32 *have,
                       u32 channels, u32 *made)
{
    u32 used;

    if (*rs_rate != rate) {
        adsp_rs_init(rs, rate, AO_RATE);
        *rs_rate = rate;
    }
    *made = adsp_rs_run(rs, channels, stage, AO_STAGE, *have, ao_out, AO_CHUNK, AO_CHUNK, &used);
    if (used && used < *have)
        for (u32 c = 0; c < channels; c++)
            memmove(stage + c * AO_STAGE, stage + c * AO_STAGE + used, (*have - used) * 4);
    *have -= used;
    if (*made < AO_CHUNK)
        for (u32 c = 0; c < channels; c++)
            memset(ao_out + c * AO_CHUNK + *made, 0, (AO_CHUNK - *made) * 4);
    return used;
}

/* the flash mixer the hybrid mute zeroes (W20H 0x9a5b61d0): the focused pp's, when it is set by
 * gstupdate and a main pin plays Opus; -1 none */
static int ao_hybrid_muted(void)
{
    struct adsp_dec *d;
    struct ao_ref *ref;

    if (ao.focus < 0 || ao.focus >= (int)ARRAY_SIZE(ao.hybrid) || !ao.hybrid[ao.focus])
        return -1;
    list_for_each_entry(d, &adsp_decs, link)
    {
        if (ao_main_active(d, &ref) && d->in.format[3] == ADSP_CLASS_OPUS)
            return ao.hybrid_mix[ao.focus];
    }
    return -1;
}

static int ao_send(u16 type, const void *a, u32 alen, const void *b, u32 blen)
{
    s64 now = ktime_get_ns();
    u32 len = adsp_wsm(ao.wsm, sizeof(ao.wsm), type, ao.seq + 1, now, now, a, alen, b, blen);
    int ret;

    if (!len)
        return -EMSGSIZE;
    ret = rtk_adsp_send(ao.channel, ao.wsm, len);
    if (!ret)
        ao.seq++;
    return ret;
}

static void ao_open(void)
{
    struct webos_media_open o = {.kind = WEBOS_MEDIA_AUDIO};
    struct webos_media_state st = {.playing = 1, .base_time = 0, .pause_rt = WEBOS_MEDIA_NONE};
    static const char caps[] = "audio/x-raw, format=(string)S16LE, layout=(string)interleaved, "
                               "rate=(int)48000, channels=(int)2";
    static const u64 one = 0x3ff0000000000000ull; /* 1.0 */

    if (!rtk_adsp_link_up())
        return;
    memcpy(&st.rate, &one, sizeof(one));
    ao.channel = ++adsp_channels ? adsp_channels : ++adsp_channels;
    ao.seq = 0;
    o.channel = ao.channel;
    strscpy(o.element, "rtk-ao", sizeof(o.element));
    if (ao_send(WEBOS_MEDIA_OPEN, &o, sizeof(o), NULL, 0) ||
        ao_send(WEBOS_MEDIA_CAPS, caps, sizeof(caps), NULL, 0) ||
        ao_send(WEBOS_MEDIA_STATE, &st, sizeof(st), NULL, 0)) {
        rtk_adec_note("ao", "channel %u: the pump's queue is full: not heard", ao.channel);
        ao.state = AO_REFUSED;
        return;
    }
    ao.state = AO_OPEN;
    rtk_adec_note("ao", "channel %u: %s", ao.channel, caps);
}

static int ao_dig_send(u16 type, const void *a, u32 alen, const void *b, u32 blen)
{
    s64 now = ktime_get_ns();
    u32 len =
        adsp_wsm(ao_dig_wsm, sizeof(ao_dig_wsm), type, ao.dig.seq + 1, now, now, a, alen, b, blen);
    int ret;

    if (!len)
        return -EMSGSIZE;
    ret = rtk_adsp_send(ao.dig.channel, ao_dig_wsm, len);
    if (!ret)
        ao.dig.seq++;
    return ret;
}

static bool ao_dig_room(void)
{
    return rtk_adsp_link_room() >= sizeof(ao_dig_wsm) + AO_DIG_RESERVE;
}

static void ao_dig_open(u32 ids)
{
    struct webos_media_open o = {.kind = WEBOS_MEDIA_AUDIO, .output = WEBOS_MEDIA_OUTPUT_DIGITAL};
    struct webos_media_state st = {.playing = 1, .base_time = 0, .pause_rt = WEBOS_MEDIA_NONE};
    static const u64 one = 0x3ff0000000000000ull; /* 1.0 */
    char caps[192];

    if (adsp_dig_caps(ids, caps, sizeof(caps)))
        return;
    memcpy(&st.rate, &one, sizeof(one));
    ao.dig.channel = ++adsp_channels ? adsp_channels : ++adsp_channels;
    ao.dig.seq = 0;
    ao.dig.ids = ids;
    ao.dig.format = ao.dout.format;
    ao.dig.chunks = ao.dig.sent = ao.dig.dropped = 0;
    o.channel = ao.dig.channel;
    strscpy(o.element, "rtk-dout", sizeof(o.element));
    if (!ao_dig_room() || ao_dig_send(WEBOS_MEDIA_OPEN, &o, sizeof(o), NULL, 0) ||
        ao_dig_send(WEBOS_MEDIA_CAPS, caps, strlen(caps) + 1, NULL, 0) ||
        ao_dig_send(WEBOS_MEDIA_STATE, &st, sizeof(st), NULL, 0)) {
        rtk_adec_note("ao", "channel %u: the pump's queue is full: no digital output",
                      ao.dig.channel);
        ao.dig.state = AO_REFUSED;
        return;
    }
    ao.dig.state = AO_OPEN;
    /* the log keeps 160 bytes a line: the caps' layout alone */
    rtk_adec_note("ao", "channel %u: digital output: %u channels, %s", ao.dig.channel,
                  adsp_dig_channels(ids), strstr(caps, "channel-mask"));
}

static void ao_dig_close(void)
{
    if (ao.dig.state == AO_OPEN) {
        ao_dig_send(WEBOS_MEDIA_CLOSE, NULL, 0, NULL, 0);
        rtk_adec_note("ao", "channel %u closed: %llu chunks, %llu sent, %llu dropped",
                      ao.dig.channel, ao.dig.chunks, ao.dig.sent, ao.dig.dropped);
    }
    ao.dig.state = AO_OFF;
}

/* the chunk's digital output: the stream's own channels while the link is MAT (mixed into
 * ao_dig_bus, layout ids), else the speakers' samples (stereo, 2 channels) */
static void ao_dig_chunk(u32 ids, const s16 *stereo, const struct webos_media_buffer *b)
{
    const s16 *pcm = stereo;
    u32 channels = 2;

    enum adsp_dig_step step =
        adsp_dig_step(ao.dout.format, &ids, ao.dig.state == AO_OPEN, ao.dig.format, ao.dig.ids);

    if (step == ADSP_DIG_NONE || ao.dig.state == AO_REFUSED)
        return;
    if (step == ADSP_DIG_OPEN) {
        ao_dig_close();
        ao_dig_open(ids);
    }
    if (ao.dig.state != AO_OPEN)
        return;
    if (ao.dout.format == ADSP_DOUT_MAT) {
        channels = adsp_dig_pcm(ids, ao_dig_bus, AO_CHUNK, ao_dig_pcm);
        pcm = ao_dig_pcm;
    }
    ao.dig.chunks++;
    if (ao_dig_room() &&
        !ao_dig_send(WEBOS_MEDIA_BUFFER, b, sizeof(*b), pcm, AO_CHUNK * channels * 2))
        ao.dig.sent++;
    else if (!ao.dig.dropped++)
        rtk_adec_note("ao", "channel %u: the pump's queue is full: chunks dropped", ao.dig.channel);
}

static void ao_close(void)
{
    ao_dig_close();
    if (ao.state == AO_OPEN)
        ao_send(WEBOS_MEDIA_CLOSE, NULL, 0, NULL, 0);
    if (ao.state != AO_OFF)
        rtk_adec_note("ao", "channel %u closed: %llu chunks, %llu sent, %llu dropped", ao.channel,
                      ao.chunks, ao.sent, ao.dropped);
    ao.state = AO_OFF;
}

/* one chunk: every pin read, mixed, sent to be heard at at_ns */
static void ao_chunk(u64 at_ns)
{
    struct adsp_dec *d;
    struct ao_ref *ref;
    u32 flash_max = 0, made, ids = 0;
    bool mat = ao.dout.format == ADSP_DOUT_MAT;
    int muted = ao_hybrid_muted();
    u64 end_ns = at_ns + div_u64((u64)AO_CHUNK * NSEC_PER_SEC, AO_RATE);
    s16 *pcm;

    memset(ao_l, 0, sizeof(ao_l));
    memset(ao_r, 0, sizeof(ao_r));
    memset(ao_bus, 0, sizeof(ao_bus));
    if (mat)
        memset(ao_dig_bus, 0, sizeof(ao_dig_bus));
    list_for_each_entry(d, &adsp_decs, link)
    {
        struct adsp_downmix k;
        u64 pts;

        if (!ao_main_active(d, &ref) || !adsp_rings(d))
            continue;
        ao_main_fill(d, adsp_rs_need(&d->rs, AO_CHUNK) + 1);
        d->consumed +=
            ao_resample(&d->rs, &d->rs_rate, d->rate, d->stage, &d->have, d->channels, &made);
        if (made < AO_CHUNK && d->underruns++ == 0)
            rtk_adec_note("ao", "channel %u: decoder behind: %u of %u frames", d->channel, made,
                          AO_CHUNK);
        adsp_main_coeffs(d->in.format[3], &k);
        adsp_mix_main(&k, ao_out, AO_CHUNK, d->channels, d->map, AO_CHUNK, ao_l, ao_r);
        if (mat)
            ids = adsp_dig_main(ids, ao_out, AO_CHUNK, d->channels, d->map, AO_CHUNK, ao_dig_bus);
        if (ref && adsp_ptsq_pts(&d->ptsq, d->consumed, d->rate, &pts))
            adsp_ref_render(&adsp_mem, ref->pa, pts, stc90(end_ns));
    }
    for (int i = 0; i < AO_FLASH_PINS; i++) {
        struct ao_flash *f = &ao.flash[i];
        u32 ch = min_t(u32, f->channels, ADSP_PCM_RINGS);

        if (!f->running || !f->ring.hdr || !f->stage || !ch)
            continue;
        ao_flash_fill(f, adsp_rs_need(&f->rs, AO_CHUNK) + 1);
        f->frames += ao_resample(&f->rs, &f->rs_rate, f->rate, f->stage, &f->have, ch, &made);
        if (made < AO_CHUNK)
            f->underruns++;
        if (i == muted)
            continue;
        for (u32 c = 0; c < ch; c++)
            for (u32 n = 0; n < AO_CHUNK; n++)
                ao_bus[c * AO_CHUNK + n] += ao_out[c * AO_CHUNK + n];
        flash_max = max(flash_max, ch);
        if (mat)
            adsp_dig_flash(ids, ao_out, AO_CHUNK, ch, AO_CHUNK, ao_dig_bus);
    }
    if (flash_max)
        adsp_mix_flash(ao_bus, AO_CHUNK, flash_max, AO_CHUNK, ao_l, ao_r);
    ao.chunks++;
    if (ao.state == AO_OFF)
        ao_open();
    if (ao.state != AO_OPEN)
        return;
    /* the samples, interleaved, after the header and the buffer's fields in ao.wsm */
    pcm = (s16 *)ao_out;
    for (u32 n = 0; n < AO_CHUNK; n++) {
        pcm[2 * n] = adsp_sat16(ao_l[n]);
        pcm[2 * n + 1] = adsp_sat16(ao_r[n]);
    }
    {
        struct webos_media_buffer b = {
            .pts = at_ns,
            .dts = at_ns,
            .duration = end_ns - at_ns,
            .stream_time = WEBOS_MEDIA_NONE,
        };

        if (rtk_adsp_link_room() < sizeof(ao.wsm) + 2 * sizeof(struct rtk_adsp_frame) ||
            ao_send(WEBOS_MEDIA_BUFFER, &b, sizeof(b), pcm, AO_CHUNK * 4))
            ao.dropped++;
        else
            ao.sent++;
        ao_dig_chunk(ids, pcm, &b);
    }
}

/* any pin playing */
static bool ao_any(void)
{
    struct adsp_dec *d;
    struct ao_ref *ref;

    list_for_each_entry(d, &adsp_decs, link) if (ao_main_active(d, &ref)) return true;
    for (int i = 0; i < AO_FLASH_PINS; i++)
        if (ao.flash[i].running && ao.flash[i].ring.hdr && ao.flash[i].stage)
            return true;
    return false;
}

static bool ao_level_parse(void);

/* adsp_lock held */
static void ao_set_level(u32 ticks)
{
    ao_level_parse();
    WRITE_ONCE(ao.level, ticks);
    if (ao.level_reg)
        WRITE_ONCE(*ao.level_reg, ticks);
}

/* the digital output's mode, as the audio CPU's AO loop sets it, logged as its lines are */
static void ao_dout(void)
{
    struct adsp_dec *d;
    struct ao_ref *ref;
    u32 decoders = 0, ports = 0, dm = 0;
    int first_port = -1, dm_port = -1;
    enum adsp_dout_format was = ao.dout.format;

    list_for_each_entry(d, &adsp_decs, link) decoders += ao_main_active(d, &ref);
    for (int i = 0; i < AO_FLASH_PINS; i++) {
        if (!ao.flash[i].running || !ao.flash[i].ring.hdr)
            continue;
        ports++;
        if (first_port < 0)
            first_port = i;
        if (ao.directmedia[i] && ao.flash[i].channels == 6) {
            dm++;
            if (dm_port < 0)
                dm_port = i;
        }
    }
    if (!adsp_dout_mode(&ao.dout, decoders, ports, dm))
        return;
    ao.dout_changes++;
    ao.dout_port = ao.dout.format == ADSP_DOUT_MAT ? -1 : dm ? dm_port : first_port;
    if (ao.dout.format != was)
        rtk_adec_note("ao", "[AO] [NON-PCM] raw_out_format %s -> %s", adsp_dout_name(was),
                      adsp_dout_name(ao.dout.format));
    rtk_adec_note("ao", "[AO] [eARC] DPHY: nonpcm(%d), ch(%u), source_sel(0)", ao.dout.nonpcm,
                  ao.dout.channels);
}

/* /proc/rtk/dout: one line of name=value, the digital output's mode as the DSP logs it:
 * format (the DSP's raw_out_format name), nonpcm (0/1), channels (on the link), pcm_port (the
 * mixer port that forced PCM, -1 none), changes (the mode's changes since the module loaded),
 * stream_channels (of the digital output's media session, 0 without one) */
static int dout_show(struct seq_file *m, void *v)
{
    mutex_lock(&adsp_lock);
    seq_printf(m, "format=%s nonpcm=%d channels=%u pcm_port=%d changes=%u stream_channels=%u\n",
               adsp_dout_name(ao.dout.format), ao.dout.nonpcm, ao.dout.channels, ao.dout_port,
               ao.dout_changes, ao.dig.state == AO_OPEN ? adsp_dig_channels(ao.dig.ids) : 0);
    mutex_unlock(&adsp_lock);
    return 0;
}

bool rtk_adsp_proc_add(struct proc_dir_entry *dir)
{
    return proc_create_single("dout", 0444, dir, dout_show) != NULL;
}

/* the output at real time: chunks up to WEBOS_MEDIA_LEAD_NS ahead while a pin plays */
static bool ao_tick(void)
{
    u64 now = ktime_get_ns();
    int n = 0;

    ao_dout();

    if (!ao_any()) {
        if (ao.active) {
            ao.active = false;
            ao.idle_ns = now;
        }
        if (ao.state != AO_OFF && now - ao.idle_ns > AO_IDLE_NS)
            ao_close();
        ao_set_level(0);
        return ao.state != AO_OFF;
    }
    if (!ao.active || ao_at(ao.frames) < now + WEBOS_MEDIA_LEAD_NS / 2) {
        if (ao.active)
            rtk_adec_note("ao", "late by %lld us: restarted",
                          (s64)(now + WEBOS_MEDIA_LEAD_NS - ao_at(ao.frames)) / 1000);
        ao.active = true;
        ao.base_ns = now + WEBOS_MEDIA_LEAD_NS;
        ao.base_frames = ao.frames;
    }
    while (ao_at(ao.frames) < now + WEBOS_MEDIA_LEAD_NS && n++ < AO_MAX_CHUNKS) {
        ao_chunk(ao_at(ao.frames));
        ao.frames += AO_CHUNK;
    }
    ao_set_level((u32)stc90(ao_at(ao.frames) - now));
    return true;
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
    any = READ_ONCE(adsp_output) && ao_tick();
    any = any || !list_empty(&adsp_decs);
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
    u64 pts = p->pts == WEBOS_MEDIA_NONE || p->pts < 0 ? 0 : div_u64((u64)p->pts * 9, 100000);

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
        } else if (!adsp_rings(d) || adsp_pcm_frame(&adsp_mem, d->pcm, d->pcm_count, ch, &d->msg,
                                                    (const s16 *)samples, n, pts)) {
            if (!d->pcm_dropped++)
                rtk_adec_note("adsp", "channel %u: no room for %u frames: dropped", d->channel, n);
        } else {
            adsp_written(d, n, pts);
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
    if (channel == ao.channel && ao.state == AO_OPEN) {
        /* rendered still, not heard, until the output next stops */
        rtk_adec_note("ao", "channel %u: no webos.media port was free: not heard", channel);
        ao.state = AO_REFUSED;
    }
    if (channel == ao.dig.channel && ao.dig.state == AO_OPEN) {
        rtk_adec_note("ao", "channel %u: no webos.media port was free: no digital output", channel);
        ao.dig.state = AO_REFUSED;
    }
    mutex_unlock(&adsp_lock);
}

void rtk_adsp_link_down(void)
{
    struct adsp_dec *d;

    mutex_lock(&adsp_lock);
    list_for_each_entry(d, &adsp_decs, link) if (d->mode == ADSP_HOST)
        adsp_silence(d, "the pump went away");
    if (ao.state == AO_OPEN) {
        rtk_adec_note("ao", "channel %u: the pump went away: not heard", ao.channel);
        ao.state = AO_REFUSED;
    }
    if (ao.dig.state == AO_OPEN)
        ao.dig.state = AO_REFUSED;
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
void rtk_adsp_ring(struct file *f, u32 op, u32 hdr_pa, u32 data_pa, u32 size)
{
    struct adsp_dec *d;
    u8 *buf = op == ADSP_OP_BS ? kvmalloc(ADSP_AU_MAX, GFP_KERNEL) : NULL;
    u8 *wsm = op == ADSP_OP_BS ? kvmalloc(ADSP_MSG_MAX, GFP_KERNEL) : NULL;
    s32 *stage = op == ADSP_OP_BS
                     ? kvmalloc_array(ADSP_PCM_RINGS * AO_STAGE, sizeof(s32), GFP_KERNEL)
                     : NULL;

    if (READ_ONCE(adsp_output) && op != ADSP_OP_BS && data_pa)
        adsp_ring_init(&adsp_mem, hdr_pa, data_pa, size);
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
            swap(d->stage, stage);
        }
    }
    mutex_unlock(&adsp_lock);
    kvfree(buf);
    kvfree(wsm);
    kvfree(stage);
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
            /* the log keeps WRITE_LOG_TEXT bytes a line */
            rtk_adec_note("adsp",
                          "channel %u released: %llu units (%llu bytes, %u skipped), %llu "
                          "pictures, %llu PCM frames (%llu dropped, %llu lost)",
                          d->channel, d->units, d->unit_bytes, d->in.skipped, d->pictures,
                          d->pcm_frames, d->pcm_dropped, d->lost);
            rtk_adec_note("adsp",
                          "channel %u: %llu silent frames, %u command bytes; PCM 0 wp %#x rp "
                          "%#x rp1 %#x, messages wp %#x rp %#x",
                          d->channel, d->frames, d->cmd_seen, p->wp, p->rp[0],
                          p->readers > 1 ? p->rp[1] : 0, m->wp, m->rp[0]);
            if (d->rendering)
                rtk_adec_note("ao",
                              "channel %u: %llu frames written, %llu rendered, %llu "
                              "chunks short",
                              d->channel, d->written, d->consumed, d->underruns);
        }
        list_del(&d->link);
        kvfree(d->au_buf);
        kvfree(d->wsm);
        kvfree(d->stage);
        kfree(d);
    }
    mutex_unlock(&adsp_lock);
}

/* the mailbox's other ops for this file's decoder: Run (6) starts the AO's reading of its PCM,
 * Flush (10) drops what the AO had not read */
void rtk_adsp_op(struct file *f, u32 op)
{
    struct adsp_dec *d;

    if (!READ_ONCE(adsp_output) || (op != 6 && op != 10))
        return;
    mutex_lock(&adsp_lock);
    list_for_each_entry(d, &adsp_decs, link)
    {
        if (d->file != f)
            continue;
        if (op == 6 && !d->render) {
            d->render = true;
            rtk_adec_note("ao", "channel %u: run: the AO reads its PCM", d->channel);
        } else if (op == 10) {
            for (int c = 0; c < d->pcm_count; c++)
                if (!adsp_ring_load(&adsp_mem, &d->pcm[c]))
                    adsp_ring_drain(&adsp_mem, &d->pcm[c], 0);
            adsp_ptsq_reset(&d->ptsq);
            d->consumed = d->written;
            d->have = 0;
            d->rs_rate = 0;
        }
    }
    mutex_unlock(&adsp_lock);
    schedule_delayed_work(&adsp_work, 0);
}

/* ---- the fw@ commands ---- */

void rtk_adsp_command(const char *text, size_t len)
{
    struct adsp_fw fw;
    struct ao_ref *ref;
    s64 now;

    if (!READ_ONCE(adsp_output) || adsp_fw_parse(text, len, &fw) == ADSP_FW_NONE)
        return;
    now = stc90(ktime_get_ns());
    mutex_lock(&adsp_lock);
    switch (fw.kind) {
    case ADSP_FW_INIT:
        if (fw.a[0] < 0 || fw.a[0] >= ADSP_AO_PINS)
            break;
        while ((ref = ao_ref_by_pin(fw.a[0])))
            ref->pin = -1;
        ref = ao_ref_by_pa(fw.pa, true);
        ref->pin = fw.a[0];
        ref->armed = true;
        ref->paused = false;
        ref->started = false; /* a new decoder's: it runs at its own gststate */
        break;
    case ADSP_FW_FOCUS:
        if (fw.a[0] < -1 || fw.a[0] >= (int)ARRAY_SIZE(ao.hybrid))
            break;
        ao.focus = fw.a[0];
        if (fw.a[0] >= 0) {
            ao.hybrid[fw.a[0]] = false;
            ref = ao_ref_by_pin(fw.a[0]);
            if (ref)
                ref->armed = true;
        }
        break;
    case ADSP_FW_UPDATE:
        if (fw.a[1] < 0 || fw.a[1] >= (int)ARRAY_SIZE(ao.hybrid))
            break;
        ao.focus = fw.a[1];
        ao.hybrid[fw.a[1]] = true;
        ao.hybrid_mix[fw.a[1]] = fw.a[2];
        break;
    case ADSP_FW_STATE:
        ref = ao_ref_by_pa(fw.pa, true);
        ref->armed = true;
        ref->paused = !fw.a[1];
        if (!ref->paused && !ref->started && ref->pin >= 0)
            rtk_adec_note("ao", "pin %d runs: the AO reads its decoder", ref->pin);
        ref->started |= !ref->paused;
        if (ref->paused)
            adsp_ref_pause(&adsp_mem, ref->pa);
        else
            adsp_ref_resume(&adsp_mem, ref->pa, now);
        break;
    case ADSP_FW_SYNC:
        ref = ao_ref_by_pa(fw.pa, true);
        adsp_ref_sync(&adsp_mem, ref->pa, ref->armed && !fw.a[3], fw.pos, fw.stc, ao.sync_delay_ms);
        if (!fw.a[3])
            ref->armed = false;
        break;
    case ADSP_FW_SYNCOFFSET:
        ao.sync_delay_ms = fw.a[0];
        break;
    case ADSP_FW_DIRECTMEDIA: /* 9 (no mixer port) is taken and does nothing */
        if (fw.a[0] >= 0 && fw.a[0] < AO_FLASH_PINS) {
            ao.directmedia[fw.a[0]] = true;
            rtk_adec_note("ao",
                          "[ADSP] gst enable directmedia sink, mixer_port(%d), reset Digital "
                          "config for PCM format",
                          fw.a[0]);
        }
        break;
    case ADSP_FW_APPTYPE:
        if (!fw.a[0]) {
            memset(ao.directmedia, 0, sizeof(ao.directmedia));
            rtk_adec_note("ao", "reset gstapptype 0");
        }
        break;
    default:
        break;
    }
    mutex_unlock(&adsp_lock);
}

/* ---- the flash pins' RPCs ---- */

static bool ao_flash_rpc_parse(void)
{
    if (!ao.flash_parsed) {
        ao.flash_parsed = true;
        ao.flash_ok = rpc_flash && !lgemu_parse_u32s(rpc_flash, 0, ao.flash_rpc, 7);
        if (rpc_flash && !ao.flash_ok)
            pr_err("rpc_flash=%s: not program:init:run:pause:stop:flush:privateinfo\n", rpc_flash);
    }
    return ao.flash_ok;
}

static struct ao_flash *ao_flash_pin(u32 pin)
{
    return pin >= AO_FLASH_PIN && pin < AO_FLASH_PIN + AO_FLASH_PINS ? &ao.flash[pin - AO_FLASH_PIN]
                                                                     : NULL;
}

/* by instance | pin, as Run, Pause and Stop name it */
static struct ao_flash *ao_flash_by_id(u32 id)
{
    for (int i = 0; i < AO_FLASH_PINS; i++)
        if (ao.flash[i].ring.hdr && (ao.flash[i].inst | (AO_FLASH_PIN + i)) == id)
            return &ao.flash[i];
    return NULL;
}

static void ao_flash_release(struct ao_flash *f, s32 **stage)
{
    *stage = f->stage;
    *f = (struct ao_flash){0};
}

void rtk_adsp_rpc(u32 program, u32 procedure, const __be32 *args, u32 nargs)
{
    enum { INIT, RUN, PAUSE, STOP, FLUSH, INFO };
    u32 a[12] = {0}, which;
    s32 *stage = NULL, *old = NULL;
    struct ao_flash *f;

    if (!READ_ONCE(adsp_output) || !ao_flash_rpc_parse() || program != ao.flash_rpc[0])
        return;
    for (which = 0; which < 6 && ao.flash_rpc[which + 1] != procedure; which++)
        ;
    if (which == 6)
        return;
    for (u32 i = 0; i < min_t(u32, nargs, ARRAY_SIZE(a)); i++)
        a[i] = be32_to_cpu(args[i]);
    if (which == INIT && nargs >= 12 && a[11] && ao_flash_pin(a[1]))
        stage = kvmalloc_array(ADSP_PCM_RINGS * AO_STAGE, sizeof(s32), GFP_KERNEL);
    mutex_lock(&adsp_lock);
    switch (which) {
    case INIT:
        f = ao_flash_pin(a[1]);
        if (!f || nargs < 12)
            break;
        if (!a[11]) {
            ao_flash_release(f, &old);
            break;
        }
        f->inst = a[0];
        f->ring = (struct adsp_ring){.hdr = a[2]};
        f->reader = a[10];
        f->have = 0;
        f->rs_rate = 0;
        if (!f->stage)
            swap(f->stage, stage);
        rtk_adec_note("ao", "flash pin %u: ring %#x, reader %u", a[1], a[2], a[10]);
        break;
    case RUN:
    case PAUSE:
    case STOP:
        f = ao_flash_by_id(a[0]);
        if (f)
            f->running = which == RUN;
        break;
    case FLUSH:
        f = ao_flash_pin(a[1]);
        if (f && f->ring.hdr && !adsp_ring_load(&adsp_mem, &f->ring) && f->reader < f->ring.readers)
            adsp_ring_drain(&adsp_mem, &f->ring, f->reader);
        if (f)
            f->have = 0;
        break;
    case INFO:
        if (nargs >= 7 && a[1] == 2 && (f = ao_flash_pin(a[6]))) {
            f->inst = a[0];
            f->channels = a[2];
            f->rate = a[4];
            rtk_adec_note("ao", "flash pin %u: %u channels at %u Hz", a[6], a[2], a[4]);
        } else if (nargs >= 3 && a[1] == 7 && (f = ao_flash_pin(a[2]))) {
            ao_flash_release(f, &old);
        }
        break;
    }
    mutex_unlock(&adsp_lock);
    kvfree(stage);
    kvfree(old);
    schedule_delayed_work(&adsp_work, 0);
}

/* ---- the AO's queued time ---- */

/* adsp_lock held */
static bool ao_level_parse(void)
{
    if (!ao.level_parsed) {
        ao.level_ok = ao_level && !lgemu_parse_named(ao_level, ao.level_node, sizeof(ao.level_node),
                                                     0, ao.level_rule, 2);
        if (ao_level && !ao.level_ok)
            pr_err("ao_level=%s: not node:ioctl:register\n", ao_level);
        if (ao.level_ok && ao.level_rule[1])
            ao.level_reg = rtk_reg_ptr(ao.level_rule[1]);
        smp_store_release(&ao.level_parsed, true);
    }
    return ao.level_ok;
}

/* 1 when node's ioctl cmd is the AO level's (answered), 0 when not */
int rtk_adsp_level_ioctl(const char *node, unsigned int cmd, unsigned long arg, long *ret)
{
    u32 v;

    if (!ao_level || !READ_ONCE(adsp_output))
        return 0;
    if (!smp_load_acquire(&ao.level_parsed)) {
        mutex_lock(&adsp_lock);
        ao_level_parse();
        mutex_unlock(&adsp_lock);
    }
    if (!ao.level_ok || cmd != ao.level_rule[0] || strcmp(node, ao.level_node))
        return 0;
    v = READ_ONCE(ao.level);
    *ret = put_user(v, (u32 __user *)compat_ptr(arg)) ? -EFAULT : 0;
    return 1;
}

void rtk_adsp_cleanup(void)
{
    cancel_delayed_work_sync(&adsp_work);
    for (int i = 0; i < AO_FLASH_PINS; i++)
        kvfree(ao.flash[i].stage);
}
