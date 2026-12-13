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
#include <linux/types.h>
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

#endif
