// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* Where MAP puts a translated process's PLI space (pli-core.h). */

#include "pli-core.h"

void pli_fit_init(struct pli_fit *s, unsigned long span, unsigned long low, unsigned long high)
{
    s->span = span;
    s->low = low;
    s->high = high;
    s->run = s->end = s->base = 0;
}

void pli_fit_add(struct pli_fit *s, unsigned long start, unsigned long end, bool reserved)
{
    unsigned long from, to;

    if (!reserved) { /* a mapping ends the stretch */
        s->end = 0;
        return;
    }
    if (!s->end || start != s->end) /* so does a gap */
        s->run = start;
    s->end = end;
    from = s->run > s->low ? s->run : s->low;
    to = end < s->high ? end : s->high;
    if (to > from && to - from >= s->span)
        s->base = to - s->span;
}
