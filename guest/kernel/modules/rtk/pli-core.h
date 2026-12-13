/* SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors */
/* SPDX-License-Identifier: GPL-2.0-only */
/* Where /dev/auth's MAP puts a translated process's PLI space (rtk-memory.c): built into rtk.ko
 * and, for tests/unit/kernel/test_rtk_pli.py, on the host. No allocation, no locks.
 *
 * KADP takes the base MAP returns as it is (W20H libkadaptor: pli_init stores it, registers are
 * read at base + the RBUS offset, blocks are used at the addresses ALLOC returns and freed
 * relative to the base), so any page-aligned base will do. In a qemu-arm process the whole guest
 * space is qemu's PROT_NONE reservation or the guest's own mappings, which qemu places from
 * 0x40000000 upwards (Chromium scatters its reservations below that too): the PLI space takes the
 * highest stretch of the reservation that holds it, the last place qemu fills. */
#ifndef PLI_CORE_H
#define PLI_CORE_H

#ifdef __KERNEL__
#include <linux/types.h>
#else
#include <stdbool.h>
#endif

struct pli_fit {
    unsigned long span, low, high; /* the space's size, the range it must lie in */
    unsigned long run, end; /* the reservation stretch so far: its start, its end (0: none) */
    unsigned long base;     /* the highest base found so far (0: none) */
};

void pli_fit_init(struct pli_fit *s, unsigned long span, unsigned long low, unsigned long high);
/* the next mapping, in address order: [start, end), and whether it is qemu's reservation */
void pli_fit_add(struct pli_fit *s, unsigned long start, unsigned long end, bool reserved);

#endif
