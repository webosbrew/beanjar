/* SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors */
/* SPDX-License-Identifier: GPL-2.0-only */
/* The audio CPU stand-in's logic that needs no kernel (rtk-adsp.c, rtk-main.c's mailbox): built
 * into rtk.ko and, for tests/unit/kernel/test_rtk_adsp.py, on the host. No allocation, no locks:
 * the callers hold theirs.
 */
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

#endif
