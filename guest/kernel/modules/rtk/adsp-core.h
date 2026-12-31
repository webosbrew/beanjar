/* SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors */
/* SPDX-License-Identifier: GPL-2.0-only */
/* The audio CPU stand-in's logic that needs no kernel (rtk-adsp.c, rtk-main.c's mailbox): built
 * into rtk.ko and, for tests/unit/kernel/test_rtk_adsp.py, on the host. No allocation, no locks:
 * the callers hold theirs. Memory is reached by physical address through struct adsp_mem (the
 * module's store, rtk_store_rw; a byte array in the test).
 *
 * The layout, from a static reading of W20H 04.74.00.01's librpccore (its ring constructor
 * OSAL_RTKConstructor_FromPhyAddr, DeliverData/DeliverPTS/DeliverAudioFormat, its per-decoder frame
 * readers) and the audio CPU's image (docs/research/realtek-dsp-standin.md):
 *   ring header, 64 bytes of big-endian u32: +4 the data's PA, +8 the size, +0x10 the write PA,
 *     +0x14 the number of readers, +0x20 + 4 * i reader i's PA; empty when write == read, at most
 *     size - 1 used (by the reader furthest behind)
 *   PCM ring: planar, one ring per channel, a big-endian 32-bit word per sample (s16 << 9)
 *   message ring, big-endian u32 words: the format, 84 bytes (four records: {7, 0, 1, 0},
 *     {0, 0, 0, rate, 0, 0, 0, 0}, {0, 0, 2, 0}, {0, 8 channel map bytes, 0}), then per frame
 *     {0, 0, bytes per channel ring, PTS high, PTS low} (PTS in 90 kHz ticks), each written after
 *     its PCM; {3, ...} the end of the stream */
#ifndef ADSP_CORE_H
#define ADSP_CORE_H

#ifdef __KERNEL__
#include <linux/limits.h>
#include <linux/types.h>
#ifndef INT64_MIN
#define INT64_MIN S64_MIN /* include/webos-media.h's WEBOS_MEDIA_NONE */
#endif
#else
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef uint8_t u8;
typedef int16_t s16;
typedef uint16_t u16;
typedef int32_t s32;
typedef uint32_t u32;
typedef int64_t s64;
typedef uint64_t u64;
#endif

/* ---- the AO's PCM input pins ----
 * W20H's audio CPU: AUDIO_RPC PrivateInfo type 0x12, GET_PCM_IN_PIN, takes the first of its six
 * input pins with no owner (AO message 0x45); type 0x13 gives one back (message 0x46). librpccore
 * asks for one per half-tunnel decoder (its type-7 instance's pin, obj+0x118) and writes it + 8 in
 * "fw@ gstinit" and "fw@ gstfocus", which the audio CPU takes only in 0..7. */
#define ADSP_AO_PINS 6

struct adsp_pins {
    const void *owner[ADSP_AO_PINS]; /* NULL: free */
};

/* the lowest free pin, now owner's; -1 when all are taken */
int adsp_pin_get(struct adsp_pins *p, const void *owner);
/* pin back from owner; false when it is not owner's */
bool adsp_pin_put(struct adsp_pins *p, u32 pin, const void *owner);
/* every pin owner has */
void adsp_pins_drop(struct adsp_pins *p, const void *owner);

/* ---- rings ---- */
struct adsp_mem {
    void *ctx;
    int (*rw)(void *ctx, u64 pa, void *buf, u32 len, bool write); /* 0 or -errno */
};

#define ADSP_HDR_DATA    4
#define ADSP_HDR_SIZE    8
#define ADSP_HDR_WP      0x10
#define ADSP_HDR_READERS 0x14
#define ADSP_HDR_RP0     0x20
#define ADSP_READERS     4 /* the readers looked at (Realtek's header has room for 8) */

struct adsp_ring {
    u32 hdr; /* the header's PA, 0: none */
    u32 begin, size, wp;
    u32 readers; /* 1..ADSP_READERS */
    u32 rp[ADSP_READERS];
};

/* the header at r->hdr into r; -EAGAIN while it is not constructed yet */
int adsp_ring_load(const struct adsp_mem *m, struct adsp_ring *r);
/* a new ring's 64-byte header, as the audio CPU hands out the rings it makes (mailbox ops 17..19):
 * the data at data, size bytes, empty, every read pointer at the start. librpccore writes the
 * start, size, write pointer and reader count over it but not the read pointers, so a header in
 * memory a closed decoder's ring had kept that ring's read pointers (W20H, seen in a VM) */
int adsp_ring_init(const struct adsp_mem *m, u32 hdr, u32 data, u32 size);
u32 adsp_ring_avail(const struct adsp_ring *r, u32 reader); /* bytes reader has to read */
u32 adsp_ring_room(const struct adsp_ring *r);              /* bytes the writer may write */
/* len bytes (data NULL: zeroes) at the write pointer, which then moves on; -ENOSPC without room */
int adsp_ring_put(const struct adsp_mem *m, struct adsp_ring *r, const void *data, u32 len);
/* len bytes from reader's pointer into buf (NULL: skipped), which then moves on */
int adsp_ring_get(const struct adsp_mem *m, struct adsp_ring *r, u32 reader, void *buf, u32 len);
/* reader's pointer to the write pointer */
int adsp_ring_drain(const struct adsp_mem *m, struct adsp_ring *r, u32 reader);
/* reader's pointer to lead's (a reader nobody consumes for keeps up with one that does) */
int adsp_ring_follow(const struct adsp_mem *m, struct adsp_ring *r, u32 reader, u32 lead);

u32 adsp_be32(const void *p);
void adsp_put_be32(void *p, u32 v);

/* ---- the decoder's output: PCM rings and the message ring ---- */
#define ADSP_PCM_RINGS 8
#define ADSP_FRAME     1024 /* samples per channel in a frame record, as the audio CPU's */

/* the format record: rate, and a speaker id per ring (0: none) */
int adsp_msg_format(const struct adsp_mem *m, struct adsp_ring *msg, u32 rate,
                    const u8 map[ADSP_PCM_RINGS]);
/* n frames of nch channels (interleaved s16; NULL: silence) into the first nch of the nrings PCM
 * rings, zeros into the others, then their record with pts (90 kHz); -ENOSPC, nothing written,
 * when a ring or the message ring lacks room. Every ring gets the frame: librpccore's frame reader
 * moves all of its rings' read pointers by the record's bytes, whatever the channel count (W20H,
 * seen in a VM: a ring left behind is read past its write pointer and fills). The rings are loaded
 * by the caller. */
int adsp_pcm_frame(const struct adsp_mem *m, struct adsp_ring *pcm, u32 nrings, u32 nch,
                   struct adsp_ring *msg, const s16 *samples, u32 n, u64 pts);
int adsp_msg_eos(const struct adsp_mem *m, struct adsp_ring *msg);

/* ---- the decoder's input: the bitstream ring and the in-band command ring ----
 * librpccore's decode function writes each access unit's PTS record (DeliverPTS) and then its
 * bytes to the bitstream ring (DeliverData(0), a ring it allocates itself and hands over with
 * mailbox op 0x15); every in-band record carries the bitstream's write PA at the time it was
 * written, so a record applies at that point of the stream. Records, big-endian u32 words:
 *   {0, 0x14, PA, PTS high, PTS low}      a PTS (90 kHz), for the bytes from PA on
 *   {1, 0xc, PA}                          a new segment (after decoder_flush)
 *   {2, 0x30, PA, class, w4..w11}         the format (DeliverAudioFormat): Opus class 0x2b, w6
 *                                         channels, w7 rate; AAC raw 0x10, w4 channels, w5 rate
 *                                         index; LPCM 3, w4 channels, w5 bits, w6 rate
 *   {3, 0x10, PA, flag}                   the end of the stream, after 0x80 zero bytes
 *   {5, 0x20, ...}                        a decode command (not traced; skipped)
 * Access units: Opus (0xd2), Vorbis (0x21) and MPEG-H (0xd5) each behind "00wb" and a
 * little-endian u32 length; AAC raw (0x20) behind "00wb" alone; the others (ADTS, LATM, AC-3,
 * E-AC-3, MPEG audio, LPCM) unframed, cut here at the PTS records only (the host's parser frames
 * them). */
#define ADSP_CLASS_MPEG   1
#define ADSP_CLASS_AC3    2
#define ADSP_CLASS_LPCM   3
#define ADSP_CLASS_AAC    6
#define ADSP_CLASS_VORBIS 7
#define ADSP_CLASS_EAC3   10
#define ADSP_CLASS_AACRAW 0x10
#define ADSP_CLASS_OPUS   0x2b
#define ADSP_CLASS_MPEGH  0x2e

enum adsp_in_event {
    ADSP_IN_NONE,   /* nothing more for now */
    ADSP_IN_FORMAT, /* in->format holds the new format record */
    ADSP_IN_AU,     /* the access unit (or, unframed, a run of bytes) in au */
    ADSP_IN_FLUSH,  /* a new segment: what was sent before is dropped */
    ADSP_IN_EOS,    /* the end of the stream */
    ADSP_IN_ERROR,  /* a record the parser cannot read: the command ring was dropped */
};

struct adsp_in {
    struct adsp_ring bs, cmd; /* hdr set by the caller; loaded by adsp_in_next */
    u32 format[12];           /* the last format record's words, format[3] the class */
    bool have_format;
    bool have_pts; /* a PTS applies to the next access unit */
    u64 pts;
    u32 skipped;       /* bytes dropped looking for "00wb" */
    bool header_taken; /* Opus: the first unit, the stream header, read (not decoded) */
};

struct adsp_au {
    u8 *buf; /* the caller's, cap bytes */
    u32 cap, len;
    bool has_pts;
    u64 pts;
};

/* whether the host has written anything yet, commands or bitstream (the rings loaded here: the
 * caller sets only their headers) */
bool adsp_in_ready(const struct adsp_mem *m, struct adsp_in *in);
/* the next event of the decoder's input; an access unit longer than au->cap is dropped */
enum adsp_in_event adsp_in_next(const struct adsp_mem *m, struct adsp_in *in, struct adsp_au *au);

/* ---- to and from the host's decoder (include/webos-media.h's WSM2) ---- */

/* The GstCaps the host's decoder takes for a format record (host/media/decode/caps.c): Opus from
 * its channels and rate (the host writes the OpusHead), AAC ADTS or LOAS and MPEG audio parsed
 * from the byte stream, AAC raw from channels and the rate index, LPCM as S16LE; 0, or -1 for a
 * class the stand-in does not decode. */
int adsp_caps(const u32 format[12], char *buf, u32 size);

/* one WSM2 message, a header (sequence seq, mono the guest's CLOCK_MONOTONIC, clock the pipeline
 * clock's time or WEBOS_MEDIA_NONE) and the payload a then b, into out; its length, or 0 when it
 * does not fit cap */
u32 adsp_wsm(void *out, u32 cap, u16 type, u32 seq, s64 mono, s64 clock, const void *a, u32 alen,
             const void *b, u32 blen);

/* The speaker id of each PCM ring (W20H's librpccore and libomx_adec: 1 FL, 2 FR, 3 RL, 4 RR, 5 C,
 * 6 LFE, 7 SL, 8 SR; 0 none) for channels in the order of the WAVE mask's bits (S16N's): side
 * channels are the rear pair when the mask has no back ones (5.1 side); a mask of 0 is the
 * default layout of the count. */
void adsp_speaker_map(u32 channels, u32 mask, u8 map[ADSP_PCM_RINGS]);

/* ---- the AO's mix (W20H 04.74.00.01's audio CPU: one Dolby-style mixer, 0x9a5a2d6c..) ----
 * Samples are s32 in s16 units; coefficients Q15 (the firmware's are Q31, rounded here).
 *
 * A main (decoder) pin is mixed down to stereo ("DM in <cfg> out 2", 0x9a5cd7a0, out the Lo/Ro
 * matrix): mono goes to both at -3 dB, stereo as it is, more channels as
 *   Lo = f*L + c*C + s*Ls,  Ro = f*R + c*C + s*Rs   (LFE dropped; with sides as well as rears, each
 * surround the mean of the two), with {f, c, s} by the pin's format: 0x21 {0.5, -12, -12 dB},
 * 0xb..0xf and 0x11 {-3, -6, -6 dB}, every other (Opus 0x2b, AAC) {0, -4.5, -6 dB}. The soft
 * limiter the firmware runs after it (0x9a6e1d60) is not reproduced: the sum saturates.
 *
 * Flash (sink) pins are summed channel by channel (L, R, C, LFE, Ls, Rs, ...) and, when any has
 * more than two channels, mixed down Pro-Logic style (0x9a5bb8f0, acmod 7 to 0):
 *   Lo = L + .7071 C + .7071 Ls - .7071 Rs,  Ro = R + .7071 C - .7071 Ls + .7071 Rs
 * else copied (a mono pin to both). The 6-channel directmedia exception (the 8-channel tap) is not
 * made: stereo always. */
struct adsp_downmix {
    s32 front, centre, surround; /* Q15 */
};
void adsp_main_coeffs(u32 format_class, struct adsp_downmix *k);
/* n frames of a main pin's channels (planar: in + c * stride), each ring's speaker id in map, added
 * to l and r */
void adsp_mix_main(const struct adsp_downmix *k, const s32 *in, u32 stride, u32 channels,
                   const u8 *map, u32 n, s32 *l, s32 *r);
/* n frames of the flash pins' summed channels (planar, as above, max_channels the most any pin
 * has), added to l and r */
void adsp_mix_flash(const s32 *in, u32 stride, u32 max_channels, u32 n, s32 *l, s32 *r);
static inline s16 adsp_sat16(s32 v)
{
    return v > 32767 ? 32767 : v < -32768 ? -32768 : (s16)v;
}

/* A linear resampler (a pin's rate to the AO's 48 kHz), its state kept across blocks. */
struct adsp_rs {
    u32 step; /* input frames per output frame, Q16 */
    u32 pos;  /* Q16, from prev (0) to in[0] (1 << 16) */
    s32 prev[ADSP_PCM_RINGS];
};
void adsp_rs_init(struct adsp_rs *rs, u32 in_rate, u32 out_rate);
/* up to n_out frames into out (planar, out_stride) from n_in frames of in (planar, in_stride);
 * the frames made, and in *used the input frames consumed */
u32 adsp_rs_run(struct adsp_rs *rs, u32 channels, const s32 *in, u32 in_stride, u32 n_in, s32 *out,
                u32 out_stride, u32 n_out, u32 *used);
/* the input frames n_out output frames need from the current state */
u32 adsp_rs_need(const struct adsp_rs *rs, u32 n_out);

/* ---- the audio CPU's GST commands: "fw@ <command> ..." written to /dev/rtkaudio (W20H's parser
 * 0x9a595b14) ----
 *   gstinit <pin+8> <refclock PA>       hex; the AO pin's refclock (librpccore)
 *   gstfocus <pin+8>                    hex; the focused pin, its hybrid flag cleared
 *   gstupdate <dec+1> <pp+1> <mix+1>    focus pp, its flash mixer mix, its hybrid flag set
 *   gststate <app> <0|1> <refclock PA>  pause (0) or resume (1) of the pin with that refclock
 *   gstsync <pos> <stc> <dec+1> <mix+1> <nonblock> <skipRCD> <refclock PA>  (rtkalsasink)
 *   gstsyncoffset <ms>                  GstSyncDly [I: the argument's form is not read]
 *   gstdirectmediasink <mixer+1>        flags that mixer port: while it runs with 6 channels the
 *                                       digital output is 2-channel PCM (adsp_dout_mode)
 *   gstapptype <type>                   the app type; 0 resets the ports' directmedia flags */
enum adsp_fw_kind {
    ADSP_FW_NONE,
    ADSP_FW_INIT,   /* a[0] pin, pa */
    ADSP_FW_FOCUS,  /* a[0] pin */
    ADSP_FW_UPDATE, /* a[0] dec, a[1] pp, a[2] mix (each as written - 1) */
    ADSP_FW_STATE,  /* a[0] app, a[1] running, pa */
    ADSP_FW_SYNC,   /* pos, stc, a[0] dec, a[1] mix (as written), a[2] nonblock, a[3] skip, pa */
    ADSP_FW_SYNCOFFSET,  /* a[0] ms */
    ADSP_FW_DIRECTMEDIA, /* a[0] mixer (as written - 1) */
    ADSP_FW_APPTYPE,     /* a[0] app type */
};
struct adsp_fw {
    enum adsp_fw_kind kind;
    s32 a[4];
    u64 pos, stc;
    u32 pa;
};
/* the command in text (len bytes, not NUL-terminated); ADSP_FW_NONE for any other text */
enum adsp_fw_kind adsp_fw_parse(const char *text, u32 len, struct adsp_fw *fw);

/* ---- the digital output (HDMI eARC/ARC, SPDIF): AO_UpdateDigitalOutMode (acpu 0x9a5dc108),
 * re-run on each AO loop ----
 * A running decoder pin (tunnel: the audio CPU decodes and renders) goes out undecoded,
 * re-encoded by the transcoder: MAT(AO_TRANSENC), 8 channels over eARC, the stream's own channels
 * inside. A running 6-channel mixer port that `gstdirectmediasink` flagged (acpu 0x9a5ce558), or
 * mixer ports running without a decoder pin (0x9a5ce4f4), force 2-channel PCM: INIT(PASSTHROUGH).
 * Nothing running keeps the mode. On an LG BX (K6HP, 04.64.00, eARC): audio-only tunnel Opus 5.1
 * stays MAT, ch(8); with `gstdirectmediasink 5` it goes to INIT(PASSTHROUGH), ch(2) (the DSP's
 * "[AO] [eARC] DPHY: nonpcm(0), ch(2)"). */
enum adsp_dout_format {
    ADSP_DOUT_INIT, /* "INIT(PASSTHROUGH)": PCM */
    ADSP_DOUT_MAT,  /* "MAT(AO_TRANSENC)": the transcoder's multichannel */
};
struct adsp_dout {
    enum adsp_dout_format format;
    u32 channels; /* on the link: 2 (PCM) or 8 (MAT) */
    bool nonpcm;
};
/* the mode for this loop: decoders running, mixer ports running, of which flagged with 6
 * channels; *mode is kept when nothing runs. True when it changed. */
bool adsp_dout_mode(struct adsp_dout *mode, u32 decoders, u32 ports, u32 directmedia_6ch);
const char *adsp_dout_name(enum adsp_dout_format f);

/* ---- the digital output's stream (the AO's second media session) ----
 * While the link is MAT the stream is the running main pins' own channels, not downmixed and with
 * no gain; [I] that the set mixes running flash pins in there too. Its layout is a set of the
 * main pins' speaker ids (bit n: id n; several pins: their union, so the widest one's with any
 * other position added), its channels in the order of the WAVE mask's bits: FL FR C LFE RL RR SL
 * SR (ids 1 2 5 6 3 4 7 8), the order a pin's own channels have. The bus below holds one planar
 * slot of n frames per id, in that order (ADSP_PCM_RINGS * n, cleared by the caller). */
/* n frames of a main pin's channels (planar: in + c * stride), each in its map's slot at unity;
 * returns the layout with the pin's ids added */
u32 adsp_dig_main(u32 ids, const s32 *in, u32 stride, u32 channels, const u8 *map, u32 n, s32 *bus);
/* n frames of one flash pin (L R C LFE Ls Rs ...; a mono one is both L and R), after every main
 * pin, so the layout is complete: each channel at its own position, or, where the layout has no
 * such speaker, the centre in L and R at -3 dB, a surround in the other surround pair of its
 * side else in the front of its side at -3 dB, L and R in the centre at -3 dB; LFE dropped */
void adsp_dig_flash(u32 ids, const s32 *in, u32 stride, u32 channels, u32 n, s32 *bus);
u32 adsp_dig_channels(u32 ids);
/* the layout's channels of n frames, interleaved and saturated into out; returns their number */
u32 adsp_dig_pcm(u32 ids, const s32 *bus, u32 n, s16 *out);
/* the layout's caps: raw S16LE 48 kHz with GStreamer's channel-mask; 0, or -1 when they do not
 * fit or the layout is empty */
int adsp_dig_caps(u32 ids, char *buf, u32 size);

/* What a chunk's digital output needs, for the mode and the layout its main pins made (*ids),
 * beside the session open now (open, and then its open_mode and open_ids): SEND into it, OPEN a
 * new one first (closing it: one format per session), or NONE (a MAT chunk no decoder was read
 * in: nothing sent, the session kept). Outside MAT *ids becomes FL FR: the speakers' samples. */
enum adsp_dig_step { ADSP_DIG_NONE, ADSP_DIG_SEND, ADSP_DIG_OPEN };
enum adsp_dig_step adsp_dig_step(enum adsp_dout_format mode, u32 *ids, bool open,
                                 enum adsp_dout_format open_mode, u32 open_ids);

/* ---- the refclock (0xe0 bytes the stock code allocates; the audio CPU writes big-endian s64s)
 * ---- +0x00 RCD (audio PTS - STC, 90 kHz; -1 invalid), +0x10 GPTSTimeout, +0x20 PTS, +0x50
 * masterGPTS (the STC at the update), +0x80 PTS - STC */
#define ADSP_REF_RCD     0x00
#define ADSP_REF_TIMEOUT 0x10
#define ADSP_REF_PTS     0x20
#define ADSP_REF_MASTER  0x50
#define ADSP_REF_DIFF    0x80
#define ADSP_REF_SIZE    0xe0
int adsp_ref_put(const struct adsp_mem *m, u32 pa, u32 off, s64 v);
/* the sample with PTS pts heard at STC stc (the AO's render, acpu 0x9a5d5008) */
int adsp_ref_render(const struct adsp_mem *m, u32 pa, s64 pts, s64 stc);
/* pause: RCD and the timeout invalid; resume: the timeout the STC */
int adsp_ref_pause(const struct adsp_mem *m, u32 pa);
int adsp_ref_resume(const struct adsp_mem *m, u32 pa, s64 stc);
/* gstsync: an armed pin takes RCD = pos - stc - delay_ms * 90; the master STC either way */
int adsp_ref_sync(const struct adsp_mem *m, u32 pa, bool armed, s64 pos, s64 stc, s32 delay_ms);

/* ---- a decoder's PTS by output frame: each frame record's PTS at the PCM frame it starts ---- */
#define ADSP_PTSQ 64
struct adsp_ptsq {
    u64 at[ADSP_PTSQ], pts[ADSP_PTSQ]; /* the frame index (per channel ring) and its PTS */
    u32 head, count;
    bool have;
    u64 last_at, last_pts; /* the last record crossed */
};
void adsp_ptsq_reset(struct adsp_ptsq *q);
/* a record whose first frame is at; the oldest is dropped when full */
void adsp_ptsq_push(struct adsp_ptsq *q, u64 at, u64 pts);
/* the PTS of frame (records up to it crossed), extrapolated at rate; false before any record */
bool adsp_ptsq_pts(struct adsp_ptsq *q, u64 frame, u32 rate, u64 *pts);

#endif
