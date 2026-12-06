// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* An input device's /dev/input/eventN by its name, for the initramfs's programs (board-input.c,
 * virtio-pointer.c). The names are read from sysfs (/sys/class/input/eventN/device/name), so no
 * node is opened to find one: closing an evdev node waits for an RCU grace period (evdev's
 * detach), about 20 ms on a ROCK Pi 4, and opening every node to ask its name (EVIOCGNAME) cost
 * board-pointer some 280 ms before its event and kept virtio-pointer's rescan in D state. */
#ifndef BEANJAR_INPUT_NODE_H
#define BEANJAR_INPUT_NODE_H

#include <glob.h>
#include <stdio.h>
#include <string.h>

#define INPUT_NODE_SYS "/sys/class/input"
#define INPUT_NODE_DEV "/dev/input"

/* The node (dev/eventN) of the device called name, by sys's eventN/device/name (sys and dev:
 * INPUT_NODE_SYS and INPUT_NODE_DEV but in tests). 0 when found. */
static inline int input_node_named_in(const char *sys, const char *dev, const char *name,
                                      char *node, size_t size)
{
    char pattern[512];
    glob_t paths = {0};
    int found = -1;
    snprintf(pattern, sizeof pattern, "%s/event*/device/name", sys);
    if (glob(pattern, 0, NULL, &paths))
        return -1;
    for (size_t i = 0; i < paths.gl_pathc && found < 0; i++) {
        char have[256] = {0};
        FILE *f = fopen(paths.gl_pathv[i], "r");
        if (!f)
            continue;
        if (fgets(have, sizeof have, f)) {
            have[strcspn(have, "\n")] = 0;
            if (!strcmp(have, name)) {
                const char *ev = paths.gl_pathv[i] + strlen(sys) + 1;
                snprintf(node, size, "%s/%.*s", dev, (int)strcspn(ev, "/"), ev);
                found = 0;
            }
        }
        fclose(f);
    }
    globfree(&paths);
    return found;
}

static inline int input_node_named(const char *name, char *node, size_t size)
{
    return input_node_named_in(INPUT_NODE_SYS, INPUT_NODE_DEV, name, node, size);
}

#endif
