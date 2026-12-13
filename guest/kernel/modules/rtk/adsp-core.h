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
/* n frames of nch channels (interleaved s16; NULL: silence) into the first nch PCM rings, then
 * their record with pts (90 kHz); -ENOSPC, nothing written, when a ring or the message ring lacks
 * room. The rings are loaded by the caller. */
int adsp_pcm_frame(const struct adsp_mem *m, struct adsp_ring *pcm, u32 nch, struct adsp_ring *msg,
                   const s16 *samples, u32 n, u64 pts);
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
    u32 skipped; /* bytes dropped looking for "00wb" */
};

struct adsp_au {
    u8 *buf; /* the caller's, cap bytes */
    u32 cap, len;
    bool has_pts;
    u64 pts;
};

/* the next event of the decoder's input; an access unit longer than au->cap is dropped */
enum adsp_in_event adsp_in_next(const struct adsp_mem *m, struct adsp_in *in, struct adsp_au *au);

/* ---- to and from the host's decoder (include/webos-media.h's WSM2) ---- */

/* The GstCaps the host's decoder takes for a format record (host/media/decode/caps.c): Opus from
 * its channels and rate (the host writes the OpusHead), AAC ADTS or LOAS and MPEG audio parsed
 * from the byte stream, AAC raw from channels and the rate index, LPCM as S16LE; 0, or -1 for a
 * class the stand-in does not decode. */
int adsp_caps(const u32 format[12], char *buf, u32 size);

/* one WSM2 message, a header (sequence seq, mono the guest's CLOCK_MONOTONIC, no pipeline clock)
 * and the payload a then b, into out; its length, or 0 when it does not fit cap */
u32 adsp_wsm(void *out, u32 cap, u16 type, u32 seq, s64 mono, const void *a, u32 alen,
             const void *b, u32 blen);

/* The speaker id of each PCM ring (W20H's librpccore and libomx_adec: 1 FL, 2 FR, 3 RL, 4 RR, 5 C,
 * 6 LFE, 7 SL, 8 SR; 0 none) for channels in the order of the WAVE mask's bits (S16N's): side
 * channels are the rear pair when the mask has no back ones (5.1 side); a mask of 0 is the
 * default layout of the count. */
void adsp_speaker_map(u32 channels, u32 mask, u8 map[ADSP_PCM_RINGS]);

#endif
