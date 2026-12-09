// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* A bare-metal board's input (beanjar.netboot=, guest/initramfs/rootfs/init), in the arm64
 * initramfs: the VM's input paths, fed from the board's outer system instead of a virtio port.
 * One program, three names (busybox-style, by argv[0]):
 *
 *   board-key [--hold SECONDS] [--local] KEY...
 *       Presses the remote's buttons in turn (down, SECONDS, default 0.1, up), as `beanjar remote
 *       press` does for a VM: the same records (include/webos-ir.h) written to /dev/lgemu-ir, the
 *       micom model's device that the VM's IR pump (virtio-ir.c) writes to. KEY is an IR code
 *       (0x7c, 124; a Japanese remote's extended code 0xdb30) or a key's name in the VM's remote
 *       layout (HOME, RIGHT, ENTER), which scripts/botw/stage writes to REMOTE_KEYS. --local
 *       presses the set's own key (a micom local key code, 0xea) instead.
 *
 *   board-pointer move X Y | click [left|middle|right] | wheel STEPS
 *       The Magic Remote's pointer, as the VM's tablet moves it: events written into the M-RCU
 *       device that virtio-pointer.c creates (an evdev node takes events written to it as the
 *       device's own, to every reader), X and Y in its pixels (webos.input_size, 1920x1080).
 *
 *   board-input
 *       The bridge for the board's USB keyboards, which splits a keyboard as the viewer splits the
 *       PC keyboard (host/viewer/README.md, "PC keyboard"): the keys of the remote's own functions
 *       (webos_ir_of_evdev: Super and Home as HOME, Escape as BACK, the volume and mute) go to
 *       /dev/lgemu-ir as the remote's buttons, every other event to webOS as a keyboard's, as the
 *       VM's virtio keyboard (libim's HID keyboard). For that it grabs the keyboard (EVIOCGRAB: no
 *       other reader gets its events) and gives webOS a copy of it instead, a uinput device with
 *       its name, ids and capabilities; the LEDs webOS sets on the copy (Caps Lock) are set on the
 *       keyboard. Ungrabbed, webOS would take Super as a keyboard key too: on WT1H libim opens Home
 *       on it itself, so with the remote's HOME the launcher opened and closed again. Devices
 *       are looked at every RESCAN_MS, so a keyboard plugged in later is taken. A copy made after
 *       webOS started is announced to libim as LG's own uinput daemons announce theirs
 *       (request_check). It forks into the background; errors go to stderr
 *       (/run/board-input.log).
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <glob.h>
#include <linux/input.h>
#include <linux/uinput.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#include "../../../include/webos-ir.h"
#include "input-node.h"

#define IR_DEV        "/dev/lgemu-ir"
#define REMOTE_KEYS   "/run/netboot/board/remote-keys"
#define MRCU_NAME     "LGE M-RCU - Builtin [3]" /* virtio-pointer.c */
#define RESCAN_MS     2000
#define MAX_KEYBOARDS 16

/* board-pointer move: the second report of the position, after libim's 16 ms motion limit
 * (virtio-pointer.c WAKE_GAP_US) */
#define POINTER_AGAIN_S 0.02

static void sleep_s(double s)
{
    struct timespec ts = {(time_t)s, (long)((s - (time_t)s) * 1e9)};
    while (nanosleep(&ts, &ts) < 0 && errno == EINTR)
        ;
}

static int write_all(int fd, const void *buf, size_t n)
{
    const char *p = buf;
    while (n) {
        ssize_t k = write(fd, p, n);
        if (k < 0 && errno == EINTR)
            continue;
        if (k <= 0)
            return -1;
        p += k;
        n -= (size_t)k;
    }
    return 0;
}

/* ---- the remote's records (include/webos-ir.h) ---- */

/* The record of one edge of code: an LG data code, an extended code (WEBOS_IR_EXT), or with local
 * the set's own key. */
static struct webos_ir_record ir_record(unsigned code, int down, int local)
{
    struct webos_ir_record r = {WEBOS_IR_MAGIC, down ? 1 : 0, WEBOS_IR_CUSTOM_LG, code & 0xff};
    if (local) {
        r.magic = WEBOS_LOCAL_MAGIC;
        r.custom = 0;
    } else if (code >> 8 == WEBOS_IR_EXT_PREFIX) {
        r.magic = WEBOS_IR_EXT_MAGIC;
    }
    return r;
}

/* A key's code from a word: a number (0x7c, 124, 0xdb30) or a name in the layout file (lines
 * "NAME CODE", NAME upper case, as scripts/botw/stage writes them). -1 with a message when none. */
static long key_code(const char *word, const char *layout, int local)
{
    char *end;
    long code = strtol(word, &end, 0);
    if (*word && !*end) {
        int ok = local ? code >= 0 && code <= 0xff
                       : (code >= 0 && code <= 0xff) || code >> 8 == WEBOS_IR_EXT_PREFIX;
        if (!ok) {
            fprintf(stderr, "board-key: code %s is not 0 to 255%s\n", word,
                    local ? "" : " or 0xdb00 to 0xdbff");
            return -1;
        }
        return code;
    }
    FILE *f = fopen(layout, "r");
    if (!f) {
        fprintf(stderr, "board-key: %s: %s (names need scripts/botw/stage; codes work without)\n",
                layout, strerror(errno));
        return -1;
    }
    char line[128], name[64];
    long found = -1;
    while (found < 0 && fgets(line, sizeof line, f))
        if (sscanf(line, "%63s %li", name, &code) == 2 && !strcasecmp(name, word))
            found = code;
    fclose(f);
    if (found < 0)
        fprintf(stderr, "board-key: no key %s on the VM's remote (%s)\n", word, layout);
    return found;
}

static int board_key(int argc, char **argv)
{
    double hold = 0.1;
    int local = 0, i = 1;
    for (; i < argc && argv[i][0] == '-' && argv[i][1]; i++) {
        if (!strcmp(argv[i], "--local"))
            local = 1;
        else if (!strcmp(argv[i], "--hold") && i + 1 < argc) {
            char *end;
            hold = strtod(argv[++i], &end);
            if (*end || !(hold >= 0 && hold <= 60)) {
                fprintf(stderr, "board-key: --hold takes 0 to 60 seconds\n");
                return 2;
            }
        } else
            break;
    }
    if (i >= argc) {
        fprintf(stderr, "usage: board-key [--hold SECONDS] [--local] KEY...\n"
                        "  KEY: an IR code (0x7c) or a key of the VM's remote (HOME, RIGHT)\n");
        return 2;
    }
    const char *layout = getenv("BOARD_REMOTE_KEYS") ? getenv("BOARD_REMOTE_KEYS") : REMOTE_KEYS;
    long codes[argc];
    for (int k = i; k < argc; k++)
        if ((codes[k] = key_code(argv[k], layout, local)) < 0)
            return 1;
    const char *dev = getenv("BOARD_IR_DEV") ? getenv("BOARD_IR_DEV") : IR_DEV;
    int fd = open(dev, O_WRONLY | O_CLOEXEC);
    if (fd < 0) {
        fprintf(stderr, "board-key: %s: %s\n", dev, strerror(errno));
        return 1;
    }
    for (int k = i; k < argc; k++) {
        struct webos_ir_record down = ir_record((unsigned)codes[k], 1, local);
        struct webos_ir_record up = ir_record((unsigned)codes[k], 0, local);
        if (write_all(fd, &down, sizeof down) < 0) {
            fprintf(stderr, "board-key: %s: %s\n", dev, strerror(errno));
            return 1;
        }
        sleep_s(hold);
        if (write_all(fd, &up, sizeof up) < 0) {
            fprintf(stderr, "board-key: %s: %s\n", dev, strerror(errno));
            return 1;
        }
    }
    close(fd); /* the micom model releases whatever is still held */
    return 0;
}

/* ---- the pointer ---- */

/* The evdev node of the input device called name (input-node.h: by its name in sysfs; the sysfs
 * class and the node directory from BOARD_INPUT_SYS and BOARD_INPUT_DEV in tests). 0 when found. */
static int board_input_node(const char *name, char *node, size_t size)
{
    const char *sys = getenv("BOARD_INPUT_SYS"), *dev = getenv("BOARD_INPUT_DEV");
    return input_node_named_in(sys ? sys : INPUT_NODE_SYS, dev ? dev : INPUT_NODE_DEV, name, node,
                               size);
}

/* The evdev node of the input device called name, open for writing; -1 when there is none. */
static int open_named(const char *name)
{
    char node[300];
    if (board_input_node(name, node, sizeof node))
        return -1;
    return open(node, O_RDWR | O_CLOEXEC);
}

static int emit(int fd, unsigned short type, unsigned short code, int value)
{
    struct input_event ev = {.type = type, .code = code, .value = value};
    return write_all(fd, &ev, sizeof ev);
}

static int board_pointer(int argc, char **argv)
{
    const char *verb = argc > 1 ? argv[1] : "";
    int button = BTN_LEFT, steps = 0, xy[2] = {0, 0};
    if (!strcmp(verb, "move") && argc == 4) {
        for (int a = 0; a < 2; a++) {
            char *end;
            long v = strtol(argv[2 + a], &end, 10);
            if (*end || v < 0 || v > 16383) {
                fprintf(stderr, "board-pointer: not a pixel: %s\n", argv[2 + a]);
                return 2;
            }
            xy[a] = (int)v;
        }
    } else if (!strcmp(verb, "click") && argc <= 3) {
        const char *b = argc == 3 ? argv[2] : "left";
        if (!strcmp(b, "left"))
            button = BTN_LEFT;
        else if (!strcmp(b, "middle"))
            button = BTN_MIDDLE;
        else if (!strcmp(b, "right"))
            button = BTN_RIGHT;
        else {
            fprintf(stderr, "board-pointer: no button %s (left, middle, right)\n", b);
            return 2;
        }
    } else if (!strcmp(verb, "wheel") && argc == 3) {
        char *end;
        steps = (int)strtol(argv[2], &end, 10);
        if (*end || !*argv[2] || steps < -100 || steps > 100) {
            fprintf(stderr, "board-pointer: wheel takes -100 to 100 steps\n");
            return 2;
        }
    } else {
        fprintf(stderr,
                "usage: board-pointer move X Y | click [left|middle|right] | wheel STEPS\n");
        return 2;
    }
    int fd = open_named(MRCU_NAME);
    if (fd < 0) {
        fprintf(stderr,
                "board-pointer: no input device \"%s\" (virtio-pointer, /run/virtio-pointer.log)\n",
                MRCU_NAME);
        return 1;
    }
    int bad = 0;
    if (!strcmp(verb, "move")) {
        /* Both axes, even one that did not change: the input core drops an absolute value equal
         * to the last one it passed, and libim puts the cursor back at a position of its own when
         * it shows it again after hiding it, so a move to the same row (or column) would leave it
         * there. The kernel's last value is set out of range first (EVIOCSABS: no event), as
         * virtio-pointer.c's position() does. The position goes twice, POINTER_AGAIN_S apart: a
         * hidden cursor (WT1H libim hides it on a key) comes back at libim's reset column with
         * the first, a tablet's next motion would correct it, and the second does. */
        for (int pass = 0; pass < 2 && !bad; pass++) {
            if (pass)
                sleep_s(POINTER_AGAIN_S);
            for (int a = 0; a < 2; a++) {
                struct input_absinfo info;
                if (ioctl(fd, EVIOCGABS(a), &info) == 0) {
                    if (xy[a] > info.maximum)
                        xy[a] = info.maximum;
                    info.value = -1;
                    ioctl(fd, EVIOCSABS(a), &info);
                }
                bad |= emit(fd, EV_ABS, (unsigned short)a, xy[a]);
            }
            bad |= emit(fd, EV_SYN, SYN_REPORT, 0);
        }
    } else if (!strcmp(verb, "click")) {
        bad |= emit(fd, EV_KEY, (unsigned short)button, 1) | emit(fd, EV_SYN, SYN_REPORT, 0);
        sleep_s(0.1); /* host/core/beanjar/display/pipe.py POINTER_HOLD */
        bad |= emit(fd, EV_KEY, (unsigned short)button, 0) | emit(fd, EV_SYN, SYN_REPORT, 0);
    } else {
        bad |= emit(fd, EV_REL, REL_WHEEL, steps) | emit(fd, EV_SYN, SYN_REPORT, 0);
    }
    if (bad)
        fprintf(stderr, "board-pointer: write: %s\n", strerror(errno));
    close(fd);
    return bad ? 1 : 0;
}

/* ---- the keyboards' bridge ---- */

#define BITS_LONG         (8 * sizeof(long))
#define TEST_BIT(bits, n) (((bits)[(n) / BITS_LONG] >> ((n) % BITS_LONG)) & 1)

/* Whether the device at fd is a board's own keyboard to bridge: not a virtual device (webOS's and
 * our uinput devices: LGE RCU, M-RCU, CHECK INPUT) and one with a key that webos_ir_of_evdev
 * sends as the remote's. sys: its /sys/class/input/eventN/device link's target. */
static int bridged(int fd, const char *sys)
{
    if (strstr(sys, "/virtual/"))
        return 0;
    unsigned long keys[KEY_CNT / BITS_LONG + 1] = {0};
    if (ioctl(fd, EVIOCGBIT(EV_KEY, sizeof keys), keys) < 0)
        return 0;
    for (unsigned k = 0; k < KEY_CNT; k++)
        if (TEST_BIT(keys, k) && webos_ir_of_evdev(k) >= 0)
            return 1;
    return 0;
}

struct keyboard {
    int fd;   /* the keyboard, grabbed */
    int copy; /* its copy for webOS, a uinput device */
    char node[32];
    int held; /* the IR code of the key down on it, or -1 */
};

/* A uinput device with the name, ids and capabilities of the device at fd (its absolute axes with
 * their ranges); -1 when one cannot be made. */
static int copy_device(int fd)
{
    int u = open("/dev/uinput", O_RDWR | O_NONBLOCK | O_CLOEXEC);
    if (u < 0)
        return -1;
    static const struct {
        unsigned type, set, max;
    } kinds[] = {{EV_KEY, UI_SET_KEYBIT, KEY_MAX}, {EV_REL, UI_SET_RELBIT, REL_MAX},
                 {EV_ABS, UI_SET_ABSBIT, ABS_MAX}, {EV_MSC, UI_SET_MSCBIT, MSC_MAX},
                 {EV_LED, UI_SET_LEDBIT, LED_MAX}, {EV_SND, UI_SET_SNDBIT, SND_MAX},
                 {EV_SW, UI_SET_SWBIT, SW_MAX}};
    unsigned long types[EV_MAX / BITS_LONG + 1] = {0};
    if (ioctl(fd, EVIOCGBIT(0, sizeof types), types) < 0)
        goto fail;
    if (TEST_BIT(types, EV_REP))
        ioctl(u, UI_SET_EVBIT, EV_REP);
    for (size_t k = 0; k < sizeof kinds / sizeof kinds[0]; k++) {
        unsigned long bits[KEY_MAX / BITS_LONG + 1] = {0};
        if (!TEST_BIT(types, kinds[k].type) ||
            ioctl(fd, EVIOCGBIT(kinds[k].type, sizeof bits), bits) < 0)
            continue;
        if (ioctl(u, UI_SET_EVBIT, kinds[k].type) < 0)
            goto fail;
        for (unsigned c = 0; c <= kinds[k].max; c++) {
            if (!TEST_BIT(bits, c))
                continue;
            if (ioctl(u, kinds[k].set, c) < 0)
                goto fail;
            if (kinds[k].type == EV_ABS) {
                struct uinput_abs_setup abs = {.code = (unsigned short)c};
                if (ioctl(fd, EVIOCGABS(c), &abs.absinfo) < 0 || ioctl(u, UI_ABS_SETUP, &abs) < 0)
                    goto fail;
            }
        }
    }
    struct uinput_setup setup = {0};
    if (ioctl(fd, EVIOCGID, &setup.id) < 0 ||
        ioctl(fd, EVIOCGNAME(sizeof setup.name - 1), setup.name) < 0 ||
        ioctl(u, UI_DEV_SETUP, &setup) < 0 || ioctl(u, UI_DEV_CREATE) < 0)
        goto fail;
    return u;
fail:
    close(u);
    return -1;
}

/* Ask libim (WT1H's input manager, in the compositor) to open the input devices that are new, as
 * LG's daemons that make a uinput device (lginput2, btmngr, nlp, ajservice) do once they made it:
 * libim opens devices when it starts and otherwise only when its own device CHECK INPUT gets the
 * key CHECK_INPUT_KEY with value 2, which is what IM_RequestToCheckInput has libim write to it
 * (IM_INPUT_RequestToCheckInput; docs/research/wt1h-bringup.md, "Input hotplug: KEY_MAX"). An evdev
 * node takes events written to it as the device's own, so the key is written to CHECK INPUT's node.
 * Physical devices are not announced here: on a set the uevent helper tells
 * physical-device-manager, which asks for the check itself (bin/webos-uevent). Nothing to do before
 * libim made its device, nor on firmware without it. */
#define CHECK_INPUT_NAME "CHECK INPUT"
#define CHECK_INPUT_KEY  0x4f2

static void request_check(void)
{
    char node[64];
    if (board_input_node(CHECK_INPUT_NAME, node, sizeof node))
        return;
    int fd = open(node, O_WRONLY | O_CLOEXEC);
    if (fd < 0) {
        fprintf(stderr, "board-input: %s (" CHECK_INPUT_NAME "): %s\n", node, strerror(errno));
        return;
    }
    struct input_event ev[2] = {{.type = EV_KEY, .code = CHECK_INPUT_KEY, .value = 2},
                                {.type = EV_SYN, .code = SYN_REPORT}};
    if (write_all(fd, ev, sizeof ev) < 0)
        fprintf(stderr, "board-input: %s (" CHECK_INPUT_NAME "): %s\n", node, strerror(errno));
    else
        fprintf(stderr, "board-input: asked libim to open the new copies\n");
    close(fd);
}

/* ---- the step: one event of a keyboard to the IR records it makes ---- */
/* What an event of a keyboard makes: -1 when it is the keyboard's own, for webOS (its copy);
 * else the number of IR records (0 to 2) put in out, for a key of the remote's functions, which
 * webOS never sees as a keyboard key. *held is the code held down. A key repeat (value 2) makes
 * none: the micom model repeats a held button itself, and the copy, a device with EV_REP, repeats
 * a held key itself (the kernel's repeat, at the rate webOS sets on it), so the keyboard's own
 * repeats passed on would come twice as often. */
static int bridge_event(const struct input_event *ev, int *held, struct webos_ir_record *out)
{
    if (ev->type == EV_KEY && ev->value == 2)
        return 0;
    int code = ev->type == EV_KEY ? webos_ir_of_evdev(ev->code) : -1;
    if (code < 0)
        return -1;
    int n = 0;
    if (ev->value == 1) {
        if (*held >= 0 && *held != code) /* one button at a time, as on a remote */
            out[n++] = ir_record((unsigned)*held, 0, 0);
        out[n++] = ir_record((unsigned)code, 1, 0);
        *held = code;
    } else if (ev->value == 0 && *held == code) {
        out[n++] = ir_record((unsigned)code, 0, 0);
        *held = -1;
    }
    return n;
}
/* ---- end of the step ---- */

/* The nodes looked at and left alone (not keyboards to bridge), by node and device (its sysfs
 * path, a new inputN for each device), so that a rescan does not open them again: closing an
 * evdev node waits for an RCU grace period (8 to 28 ms on the board), and with the 20-odd devices
 * of webOS a rescan that reopened them all held the keyboards' events back for 230 to 340 ms,
 * long enough for a key's release to come late and webOS's copy to repeat it. */
#define MAX_PASSED 64
static struct {
    char node[32];
    char sys[512];
} passed[MAX_PASSED];
static int n_passed;

static int was_passed(const char *node, const char *sys)
{
    for (int k = 0; k < n_passed; k++)
        if (!strcmp(passed[k].node, node) && !strcmp(passed[k].sys, sys))
            return 1;
    return 0;
}

static void pass(const char *node, const char *sys)
{
    if (n_passed == MAX_PASSED)
        return; /* looked at again next time */
    snprintf(passed[n_passed].node, sizeof passed[n_passed].node, "%s", node);
    snprintf(passed[n_passed].sys, sizeof passed[n_passed].sys, "%s", sys);
    n_passed++;
}

/* Forget the passed nodes that are gone (paths: the nodes there are now). */
static void forget_gone(const glob_t *paths)
{
    int kept = 0;
    for (int k = 0; k < n_passed; k++) {
        int there = 0;
        for (size_t i = 0; i < paths->gl_pathc && !there; i++)
            there = !strcmp(paths->gl_pathv[i], passed[k].node);
        if (there)
            passed[kept++] = passed[k];
    }
    n_passed = kept;
}

static void scan(struct keyboard *kb, int *count)
{
    glob_t paths = {0};
    int copied = 0;
    if (glob("/dev/input/event*", 0, NULL, &paths))
        return;
    forget_gone(&paths);
    for (size_t i = 0; i < paths.gl_pathc && *count < MAX_KEYBOARDS; i++) {
        const char *node = paths.gl_pathv[i];
        int known = 0;
        for (int k = 0; k < *count; k++)
            known |= !strcmp(kb[k].node, node);
        if (known)
            continue;
        char link[128], sys[512];
        snprintf(link, sizeof link, "/sys/class/input/%s/device", strrchr(node, '/') + 1);
        if (!realpath(link, sys) || was_passed(node, sys))
            continue;
        int fd = open(node, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
        if (fd < 0)
            continue;
        if (!bridged(fd, sys)) {
            close(fd);
            pass(node, sys);
            continue;
        }
        char name[256] = "?";
        ioctl(fd, EVIOCGNAME(sizeof name - 1), name);
        int copy = copy_device(fd);
        if (copy < 0 || ioctl(fd, EVIOCGRAB, 1) < 0) {
            fprintf(stderr, "board-input: %s (%s): no copy or grab: %s; left to webOS as it is\n",
                    node, name, strerror(errno));
            if (copy >= 0)
                close(copy);
            /* kept in the list, unread, so that it is not tried again */
            kb[*count] = (struct keyboard){.fd = fd, .copy = -1, .held = -1};
            snprintf(kb[*count].node, sizeof kb[*count].node, "%s", node);
            (*count)++;
            continue;
        }
        fprintf(stderr,
                "board-input: %s (%s): grabbed; its remote keys to " IR_DEV
                ", the rest to webOS through a copy\n",
                node, name);
        kb[*count].fd = fd;
        kb[*count].copy = copy;
        kb[*count].held = -1;
        snprintf(kb[*count].node, sizeof kb[*count].node, "%s", node);
        (*count)++;
        copied = 1;
    }
    globfree(&paths);
    if (copied)
        request_check();
}

static int board_input(void)
{
    int ir = open(IR_DEV, O_WRONLY | O_CLOEXEC);
    if (ir < 0) {
        fprintf(stderr, "board-input: " IR_DEV ": %s (lgemu.ko not loaded)\n", strerror(errno));
        return 1;
    }
    pid_t pid = fork();
    if (pid < 0) {
        perror("board-input: fork");
        return 1;
    }
    if (pid > 0)
        return 0;
    setsid();
    struct keyboard kb[MAX_KEYBOARDS];
    int count = 0;
    struct timespec last = {0, 0};
    for (;;) {
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        if ((now.tv_sec - last.tv_sec) * 1000 + (now.tv_nsec - last.tv_nsec) / 1000000 >=
            RESCAN_MS) {
            scan(kb, &count);
            last = now;
        }
        /* each keyboard's events, and its copy's (the LEDs webOS sets) */
        struct pollfd p[2 * MAX_KEYBOARDS];
        for (int k = 0; k < count; k++) {
            p[2 * k] = (struct pollfd){kb[k].copy >= 0 ? kb[k].fd : -1, POLLIN, 0};
            p[2 * k + 1] = (struct pollfd){kb[k].copy, POLLIN, 0};
        }
        if (poll(p, (nfds_t)(2 * count), RESCAN_MS) < 0) {
            if (errno != EINTR)
                sleep_s(1);
            continue;
        }
        for (int k = 0; k < count; k++) {
            struct input_event ev[64];
            ssize_t n;
            if (p[2 * k + 1].revents & POLLIN) {
                while ((n = read(kb[k].copy, ev, sizeof ev)) > 0)
                    for (size_t e = 0; e < (size_t)n / sizeof ev[0]; e++)
                        if (ev[e].type == EV_LED) {
                            write_all(kb[k].fd, &ev[e], sizeof ev[e]);
                            struct input_event syn = {.type = EV_SYN, .code = SYN_REPORT};
                            write_all(kb[k].fd, &syn, sizeof syn);
                        }
            }
            if (!p[2 * k].revents)
                continue;
            n = read(kb[k].fd, ev, sizeof ev);
            if (n < 0 && (errno == EAGAIN || errno == EINTR))
                continue;
            if (n <= 0) { /* unplugged */
                fprintf(stderr, "board-input: %s gone\n", kb[k].node);
                if (kb[k].held >= 0) {
                    struct webos_ir_record up = ir_record((unsigned)kb[k].held, 0, 0);
                    write_all(ir, &up, sizeof up);
                }
                close(kb[k].fd);
                close(kb[k].copy); /* its copy goes with it */
                kb[k] = kb[--count];
                p[2 * k] = p[2 * count];
                p[2 * k + 1] = p[2 * count + 1];
                k--;
                continue;
            }
            for (size_t e = 0; e < (size_t)n / sizeof ev[0]; e++) {
                struct webos_ir_record out[2];
                int m = bridge_event(&ev[e], &kb[k].held, out);
                if (m < 0) {
                    if (write_all(kb[k].copy, &ev[e], sizeof ev[e]) < 0)
                        fprintf(stderr, "board-input: %s's copy: %s\n", kb[k].node,
                                strerror(errno));
                } else if (m && write_all(ir, out, (size_t)m * sizeof out[0]) < 0)
                    fprintf(stderr, "board-input: " IR_DEV ": %s\n", strerror(errno));
            }
        }
    }
}

int main(int argc, char **argv)
{
    const char *self = strrchr(argv[0], '/') ? strrchr(argv[0], '/') + 1 : argv[0];
    if (!strcmp(self, "board-key"))
        return board_key(argc, argv);
    if (!strcmp(self, "board-pointer"))
        return board_pointer(argc, argv);
    if (argc > 1) {
        fprintf(stderr, "usage: board-input (no arguments; or as board-key, board-pointer)\n");
        return 2;
    }
    return board_input();
}
