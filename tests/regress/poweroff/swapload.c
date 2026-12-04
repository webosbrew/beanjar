// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
// Swap load for tests/regress/poweroff/swap-load.sh: allocate MiB megabytes (more than the RAM
// that is free, so most of it goes to the swap device) and keep touching its pages in a
// pseudo-random order, one read and one write each, until killed. A process that does this in
// the initramfs's namespace keeps swapping pages in while the kernel shuts the devices down.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv)
{
    size_t mib = argc > 1 ? strtoul(argv[1], NULL, 10) : 0;
    if (!mib) {
        fprintf(stderr, "usage: swapload MiB\n");
        return 2;
    }
    size_t pages = mib * 256;
    volatile uint8_t *m = malloc(pages * 4096);
    if (!m) {
        perror("malloc");
        return 1;
    }
    for (size_t i = 0; i < pages; i++)
        m[i * 4096] = (uint8_t)i;
    printf("swapload: %zu MiB touched\n", mib);
    fflush(stdout);
    uint64_t x = 88172645463325252ull;
    unsigned sink = 0;
    for (;;) {
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        size_t p = x % pages;
        sink += m[p * 4096];
        m[p * 4096] = (uint8_t)sink;
    }
}
