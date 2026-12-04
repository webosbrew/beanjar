// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef VIEWER_SOUND_STATUS_H
#define VIEWER_SOUND_STATUS_H
#include <stddef.h>
/* The TV's master volume and speaker mute, which the player applies to the guest's sound and the
 * media audio (docs/dev/architecture/viewer-audio.md: the player is the amplifier; the guest's card
 * plays at full scale).
 *
 * The value: the file sound-status beside qemu.pid (host/core/beanjar/runtime/qemu.py), where QEMU
 * writes what the guest's sound pump sends on the webos.sound port, a line at each change:
 * "level=0x7f00 mute=0 gain=65536" (guest/kernel/modules/lgemu/snd.c): the level's gain in Q16, 0
 * when muted or at level 0, and the speaker mute. QEMU truncates the file at each start; an empty
 * or missing file is unity, unmuted, as the guest is until the firmware sets its volume.
 *
 * The mode, the VM's config tv_volume: the file tv-volume in the run directory, "follow" or
 * "ignore" (host/core/beanjar/vm/settings.py writes it at the start and at each change while the VM
 * runs); missing or anything else: follow. follow applies the gain; ignore applies only the speaker
 * mute (0 when muted, else unity). A mode set with sound_status_mode pinned stays, whatever the
 * file says (a viewer's --tv-volume, regress runs). */
#define SOUND_UNITY 0x10000u
enum { SOUND_FOLLOW, SOUND_IGNORE };
struct sound_status {
    char *path;          /* NULL: none, always unity */
    long long size, ino; /* the file as last read (-1: not read yet) */
    char *mode_path;     /* NULL: none, the mode stays */
    long long mode_size, mode_ino, mode_mtime;
    long long next_us; /* the next look (monotonic) */
    unsigned gain;     /* the reported gain: Q16, SOUND_UNITY at most */
    int mute;          /* the reported speaker mute */
    int mode, pinned;  /* SOUND_FOLLOW or SOUND_IGNORE; pinned: the file is not read */
    unsigned out;      /* what the player applies (sound_status_out) */
};
/* The gain and speaker mute of the last whole line of text (len bytes, a partial last line left
 * out); 0 and *gain, *mute unchanged when there is none. Values above unity are unity; a line
 * without mute= is unmuted. */
int sound_status_parse(const char *text, size_t len, unsigned *gain, int *mute);
/* "follow" or "ignore" (a trailing newline allowed): SOUND_FOLLOW or SOUND_IGNORE, -1 otherwise */
int sound_mode_parse(const char *text, size_t len);
/* The gain the player applies for gain, mute and mode. */
unsigned sound_gain(unsigned gain, int mute, int mode);
/* path: sound-status; mode_path: tv-volume (NULL: none). */
void sound_status_init(struct sound_status *s, const char *path, const char *mode_path);
/* The mode from now on, the file no longer read (pinned) or read again at its next change (not:
 * a front end's live choice, which the file it writes then confirms). Applies at the next poll. */
void sound_status_mode(struct sound_status *s, int mode, int pinned);
/* At most every 100 ms (now_us: monotonic): reads the files again if they changed. 1 when what the
 * player applies (out) changed. */
int sound_status_poll(struct sound_status *s, long long now_us);
void sound_status_close(struct sound_status *s);
#endif
