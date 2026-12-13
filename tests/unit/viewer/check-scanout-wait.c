// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* When a dmabuf scanout is copied (host/viewer/core/scanout-wait.h): a flip's scanout waits up to
 * SCANOUT_WAIT_US for the update that copies it; the scanout QEMU replays at RegisterListener
 * (no update since) is copied at once; nothing stale, nothing to copy. */
#include "../../../host/viewer/core/scanout-wait.h"
#include <stdio.h>

static int failures;
static void check(int ok, const char *what)
{
    if (!ok) {
        printf("FAIL %s\n", what);
        failures++;
    }
}

int main(void)
{
    const int64_t at = 1000000;
    check(!scanout_copy_due(0, 0, 0, at, at), "nothing stale");
    check(!scanout_copy_due(0, 1, 1, at, at), "nothing stale, replayed");
    check(scanout_copy_due(1, 0, 0, at, at), "stale, no scanout awaited");
    check(!scanout_copy_due(1, 1, 0, at, at), "a flip's scanout, at once");
    check(!scanout_copy_due(1, 1, 0, at + SCANOUT_WAIT_US - 1, at),
          "a flip's scanout, in the wait");
    check(scanout_copy_due(1, 1, 0, at + SCANOUT_WAIT_US, at), "a flip's scanout, its wait over");
    check(scanout_copy_due(1, 1, 1, at, at), "the replayed scanout, at once");
    if (failures)
        return 1;
    printf("ok\n");
    return 0;
}
