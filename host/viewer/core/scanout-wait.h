// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef VIEWER_SCANOUT_WAIT_H
#define VIEWER_SCANOUT_WAIT_H
/* When a dmabuf scanout is copied (core.c refresh).
 *
 * A ScanoutDMABUF is followed by the UpdateDMABUF of the guest's flush, which copies it; until
 * then (SCANOUT_WAIT_US at most) a copy would take a picture the guest may still be drawing, so
 * the copy waits for the update. Not so for the scanout QEMU sends when the listener registers
 * (console.c, displaychangelistener_display_console): that is the picture on screen, flushed
 * before, and no update follows it unless the guest draws again. A cold capture sink (the capture
 * relay's headless viewer) answers from it at once instead of 50 ms later. replay: no update
 * since RegisterListener. Times are monotonic microseconds. */
#include <stdint.h>

#define SCANOUT_WAIT_US 50000

/* the cache brought up to QEMU's surface now: something to copy, and no update about to copy it */
static inline int scanout_copy_due(int stale, int awaiting, int replay, int64_t now,
                                   int64_t scanout_at)
{
    return stale && (!awaiting || replay || now - scanout_at >= SCANOUT_WAIT_US);
}

#endif
