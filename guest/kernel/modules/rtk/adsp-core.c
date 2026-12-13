// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* The audio CPU stand-in's kernel-free logic (adsp-core.h). */

#include "adsp-core.h"

/* ---- the AO's PCM input pins ---- */

int adsp_pin_get(struct adsp_pins *p, const void *owner)
{
    for (int i = 0; i < ADSP_AO_PINS; i++) {
        if (!p->owner[i]) {
            p->owner[i] = owner;
            return i;
        }
    }
    return -1;
}

bool adsp_pin_put(struct adsp_pins *p, u32 pin, const void *owner)
{
    if (pin >= ADSP_AO_PINS || p->owner[pin] != owner)
        return false;
    p->owner[pin] = NULL;
    return true;
}

void adsp_pins_drop(struct adsp_pins *p, const void *owner)
{
    for (int i = 0; i < ADSP_AO_PINS; i++)
        if (p->owner[i] == owner)
            p->owner[i] = NULL;
}
