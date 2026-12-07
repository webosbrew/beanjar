// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The bare-metal board's master volume and speaker mute (docs/research/boot-to-webos.md, "ROCK Pi
 * 4A: video and sound"), what a VM's player applies. Only in the board's initramfs
 * (rk3399_kernel), started by board-media (board/bin/board-media).
 *
 *   board-volume run [PORT [CONTROL]]   follows the webos.sound port's lines (default
 *                                       /dev/portpair/webos.sound) into the softvol control
 *                                       "TV Volume" of CONTROL (default /dev/snd/controlC0); lives
 *                                       as long as the board, logs each change to stderr
 *   board-volume value                  the control value of the last whole line on stdin, or
 *                                       "none" (tests, checks)
 *
 * The lines are virtio-sound's, which copies lgemu.ko's /dev/lgemu-sound to the port as in a VM:
 * "level=0x7f00 mute=0 gain=65536", the level's gain in Q16 (lgemu's curve), 0 when muted. They
 * are read with the viewer's own parser and gain (host/viewer/core/sound-status.c, included here),
 * so the board's sound follows the volume as a VM's does. The gain goes to the softvol PCM that
 * the board's /etc/asound.conf (board/etc/asound-board.conf) puts in front of HDMI's PCM as
 * webOS's hw:0,6, which all of webOS's sound passes through: 961 steps of 0.1 dB from -96 dB to
 * 0 dB, step 0 silent (softvol's own mute), so a gain G is 960 + 200 log10(G / 65536) rounded,
 * at least 1 for any G above 0.
 *
 * softvol makes its control at its first open, as a user element with these parameters, unless
 * one is there. This makes it at its start, before webOS starts, with the same parameters
 * (alsa-lib's snd_ctl_add_integer_elem_set: two members, 0 to 960, TLV read-write, its dB scale),
 * so that softvol takes it as it is from the first sample on, and sets its value with the control
 * ioctls (no alsa-lib on the board's side). It also follows the card's control events: an element
 * added again (softvol removes and makes one whose parameters differ) or a value changed by
 * anyone else gets the volume again. */
#include "../../../host/viewer/core/sound-status.c"

#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#include <sound/asound.h>
#include <sound/tlv.h>

#define CONTROL_NAME "TV Volume"
#define STEPS        960 /* the control's maximum: 0 dB */
#define MIN_CDB      -9600
#define STEP_CDB     10

static void sleep_ms(unsigned ms)
{
    struct timespec ts = {ms / 1000, (long)(ms % 1000) * 1000000L};
    while (nanosleep(&ts, &ts) < 0 && errno == EINTR)
        ;
}

/* The control value of a gain the player would apply (Q16, 0 silent). */
static int value_of(unsigned gain)
{
    if (!gain)
        return 0;
    if (gain >= SOUND_UNITY)
        return STEPS;
    long v = lround(STEPS + 200.0 * log10((double)gain / SOUND_UNITY));
    return v < 1 ? 1 : (int)v;
}

static void control_id(struct snd_ctl_elem_id *id)
{
    memset(id, 0, sizeof *id);
    id->iface = SNDRV_CTL_ELEM_IFACE_MIXER;
    snprintf((char *)id->name, sizeof id->name, "%s", CONTROL_NAME);
}

/* The element softvol makes: 0 when made, -1 (errno) otherwise. */
static int add_control(int ctl)
{
    struct snd_ctl_elem_info info;
    memset(&info, 0, sizeof info);
    control_id(&info.id);
    info.type = SNDRV_CTL_ELEM_TYPE_INTEGER;
    info.access = SNDRV_CTL_ELEM_ACCESS_READWRITE | SNDRV_CTL_ELEM_ACCESS_TLV_READWRITE |
                  SNDRV_CTL_ELEM_ACCESS_USER;
    info.owner = 1;
    info.count = 2;
    info.value.integer.min = 0;
    info.value.integer.max = STEPS;
    info.value.integer.step = 0;
    if (ioctl(ctl, SNDRV_CTL_IOCTL_ELEM_ADD, &info) < 0)
        return -1;
    /* its dB scale, as softvol's add_tlv_info writes it */
    struct {
        struct snd_ctl_tlv head;
        unsigned int tlv[4];
    } t;
    memset(&t, 0, sizeof t);
    t.head.numid = info.id.numid;
    t.head.length = sizeof t.tlv;
    t.tlv[0] = SNDRV_CTL_TLVT_DB_SCALE;
    t.tlv[1] = 2 * sizeof(unsigned int);
    t.tlv[2] = (unsigned int)MIN_CDB;
    t.tlv[3] = STEP_CDB;
    if (ioctl(ctl, SNDRV_CTL_IOCTL_TLV_WRITE, &t) < 0)
        fprintf(stderr, "board-volume: %s: its dB scale: %s\n", CONTROL_NAME, strerror(errno));
    return 0;
}

/* The control's numid, 0 if there is none, -1 if it is not softvol's kind. */
static int find_control(int ctl)
{
    struct snd_ctl_elem_info info;
    memset(&info, 0, sizeof info);
    control_id(&info.id);
    if (ioctl(ctl, SNDRV_CTL_IOCTL_ELEM_INFO, &info) < 0)
        return errno == ENOENT ? 0 : -1;
    if (info.type != SNDRV_CTL_ELEM_TYPE_INTEGER || info.count != 2 ||
        info.value.integer.min != 0 || info.value.integer.max != STEPS)
        return -1;
    return (int)info.id.numid;
}

/* The control at want (unless want < 0, not known yet), made if create and missing. */
static void sync_control(int ctl, int want, int create)
{
    static int said_kind;
    int numid = find_control(ctl);
    if (numid < 0) {
        if (!said_kind++)
            fprintf(stderr, "board-volume: %s is not softvol's control (or unreadable): left\n",
                    CONTROL_NAME);
        return;
    }
    if (!numid) {
        if (!create)
            return; /* removed: softvol makes it again, its ADD event brings us back */
        if (add_control(ctl) < 0) {
            fprintf(stderr, "board-volume: cannot add %s: %s\n", CONTROL_NAME, strerror(errno));
            return;
        }
        fprintf(stderr, "board-volume: %s added (0 to %d, %d.%d dB steps from %d dB)\n",
                CONTROL_NAME, STEPS, STEP_CDB / 100, STEP_CDB / 10 % 10, MIN_CDB / 100);
        if ((numid = find_control(ctl)) <= 0)
            return;
        if (want < 0)
            want = STEPS; /* softvol's own default: 0 dB */
    }
    if (want < 0)
        return;
    struct snd_ctl_elem_value v;
    memset(&v, 0, sizeof v);
    v.id.numid = (unsigned)numid;
    if (ioctl(ctl, SNDRV_CTL_IOCTL_ELEM_READ, &v) == 0 && v.value.integer.value[0] == want &&
        v.value.integer.value[1] == want)
        return;
    memset(&v, 0, sizeof v);
    v.id.numid = (unsigned)numid;
    v.value.integer.value[0] = v.value.integer.value[1] = want;
    if (ioctl(ctl, SNDRV_CTL_IOCTL_ELEM_WRITE, &v) < 0)
        fprintf(stderr, "board-volume: cannot set %s: %s\n", CONTROL_NAME, strerror(errno));
}

static int open_retry(const char *path, int flags)
{
    int fd, said = 0;
    while ((fd = open(path, flags | O_CLOEXEC)) < 0) {
        if (!said++)
            fprintf(stderr, "board-volume: %s: %s (trying again each second)\n", path,
                    strerror(errno));
        sleep_ms(1000);
    }
    return fd;
}

static _Noreturn void run(const char *port_path, const char *ctl_path)
{
    char buf[512];
    size_t len = 0;
    int want = -1; /* the value, -1 until the first line */
    int ctl = open_retry(ctl_path, O_RDWR | O_NONBLOCK);
    int on = 1;
    if (ioctl(ctl, SNDRV_CTL_IOCTL_SUBSCRIBE_EVENTS, &on) < 0)
        fprintf(stderr, "board-volume: %s: no events: %s\n", ctl_path, strerror(errno));
    sync_control(ctl, want, 1);
    int port = open_retry(port_path, O_RDONLY | O_NONBLOCK);
    fprintf(stderr, "board-volume: %s -> %s \"%s\"\n", port_path, ctl_path, CONTROL_NAME);
    for (;;) {
        struct pollfd p[2] = {{port, POLLIN, 0}, {ctl, POLLIN, 0}};
        if (poll(p, 2, -1) < 0) {
            if (errno != EINTR)
                sleep_ms(1000);
            continue;
        }
        if (p[1].revents & POLLIN) {
            struct snd_ctl_event ev;
            int again = 0;
            while (read(ctl, &ev, sizeof ev) == (ssize_t)sizeof ev)
                if (ev.type == SNDRV_CTL_EVENT_ELEM &&
                    ev.data.elem.mask != SNDRV_CTL_EVENT_MASK_REMOVE &&
                    !strcmp((const char *)ev.data.elem.id.name, CONTROL_NAME))
                    again = 1;
            if (again)
                sync_control(ctl, want, 0);
        } else if (p[1].revents & (POLLERR | POLLHUP)) {
            sleep_ms(1000);
        }
        if (!(p[0].revents & POLLIN))
            continue;
        ssize_t n = read(port, buf + len, sizeof buf - len);
        if (n <= 0) {
            if (n < 0 && errno != EAGAIN && errno != EINTR) {
                fprintf(stderr, "board-volume: %s: %s\n", port_path, strerror(errno));
                sleep_ms(1000);
            }
            continue;
        }
        len += (size_t)n;
        unsigned gain = SOUND_UNITY;
        int mute = 0;
        if (sound_status_parse(buf, len, &gain, &mute)) {
            int v = value_of(sound_gain(gain, mute, SOUND_FOLLOW));
            if (v != want)
                fprintf(stderr, "board-volume: gain=%u mute=%d -> %d\n", gain, mute, v);
            want = v;
            sync_control(ctl, want, 1);
        }
        /* keep only a partial last line; a buffer of no line at all is dropped */
        size_t keep = len;
        while (keep && buf[keep - 1] != '\n')
            keep--;
        if (keep) {
            memmove(buf, buf + keep, len - keep);
            len -= keep;
        } else if (len == sizeof buf) {
            len = 0;
        }
    }
}

int main(int argc, char **argv)
{
    if (argc >= 2 && !strcmp(argv[1], "run") && argc <= 4)
        run(argc > 2 ? argv[2] : "/dev/portpair/webos.sound",
            argc > 3 ? argv[3] : "/dev/snd/controlC0");
    if (argc == 2 && !strcmp(argv[1], "value")) {
        static char text[65536];
        size_t len = fread(text, 1, sizeof text, stdin);
        unsigned gain;
        int mute;
        if (!sound_status_parse(text, len, &gain, &mute)) {
            puts("none");
            return 0;
        }
        printf("%d\n", value_of(sound_gain(gain, mute, SOUND_FOLLOW)));
        return 0;
    }
    fprintf(stderr, "usage: board-volume run [PORT [CONTROL]] | board-volume value\n");
    return 2;
}
