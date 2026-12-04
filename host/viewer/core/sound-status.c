// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The TV's master volume and speaker mute for the player (sound-status.h). */
#define _POSIX_C_SOURCE 200809L
#include "sound-status.h"

#include <fcntl.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define LOOK_US 100000 /* how often the files are looked at */
#define TAIL    256    /* the end of the file read for its last line */

/* the number after word= in line (word at the start or after a space), or -1 */
static long word_value(const char *line, const char *word)
{
    size_t n = strlen(word);
    for (const char *w = strstr(line, word); w; w = strstr(w + 1, word)) {
        if ((w != line && w[-1] != ' ') || w[n] != '=')
            continue;
        char *tail;
        unsigned long v = strtoul(w + n + 1, &tail, 10);
        if (tail != w + n + 1 && (*tail == 0 || *tail == ' '))
            return v > 0x7fffffffUL ? 0x7fffffffL : (long)v;
        return -1;
    }
    return -1;
}

int sound_status_parse(const char *text, size_t len, unsigned *gain, int *mute)
{
    /* the last whole line: up to the last newline, from the newline before it */
    size_t end = len;
    while (end && text[end - 1] != '\n')
        end--;
    while (end) {
        size_t start = end - 1;
        while (start && text[start - 1] != '\n')
            start--;
        char line[TAIL + 1];
        size_t n = end - 1 - start < TAIL ? end - 1 - start : TAIL;
        memcpy(line, text + start, n);
        line[n] = 0;
        long g = word_value(line, "gain");
        if (g >= 0) {
            *gain = g > (long)SOUND_UNITY ? SOUND_UNITY : (unsigned)g;
            *mute = word_value(line, "mute") > 0;
            return 1;
        }
        end = start; /* a line that is not one of ours: the one before */
    }
    return 0;
}

int sound_mode_parse(const char *text, size_t len)
{
    while (len && (text[len - 1] == '\n' || text[len - 1] == ' '))
        len--;
    if (len == 6 && !memcmp(text, "follow", 6))
        return SOUND_FOLLOW;
    if (len == 6 && !memcmp(text, "ignore", 6))
        return SOUND_IGNORE;
    return -1;
}

unsigned sound_gain(unsigned gain, int mute, int mode)
{
    if (mode == SOUND_IGNORE)
        return mute ? 0 : SOUND_UNITY;
    return mute ? 0 : gain > SOUND_UNITY ? SOUND_UNITY : gain;
}

void sound_status_init(struct sound_status *s, const char *path, const char *mode_path)
{
    memset(s, 0, sizeof *s);
    s->path = path ? strdup(path) : NULL;
    s->mode_path = mode_path ? strdup(mode_path) : NULL;
    s->size = s->ino = -1;
    s->mode_size = s->mode_ino = s->mode_mtime = -1;
    s->gain = s->out = SOUND_UNITY;
    s->mode = SOUND_FOLLOW;
}

void sound_status_mode(struct sound_status *s, int mode, int pinned)
{
    s->mode = mode == SOUND_IGNORE ? SOUND_IGNORE : SOUND_FOLLOW;
    s->pinned = pinned;
    s->next_us = 0; /* at the next poll */
}

/* sound-status read again if it changed: 1 when it was */
static int read_status(struct sound_status *s)
{
    unsigned gain = SOUND_UNITY;
    int mute = 0;
    struct stat st;
    int fd = open(s->path, O_RDONLY | O_CLOEXEC);
    if (fd < 0 || fstat(fd, &st) < 0) {
        if (fd >= 0)
            close(fd);
        if (s->size == 0 && s->ino == 0)
            return 0;
        s->size = s->ino = 0; /* none (yet): unity */
    } else {
        if ((long long)st.st_size == s->size && (long long)st.st_ino == s->ino) {
            close(fd);
            return 0;
        }
        s->size = (long long)st.st_size;
        s->ino = (long long)st.st_ino;
        char tail[TAIL];
        off_t at = st.st_size > TAIL ? st.st_size - TAIL : 0;
        ssize_t n = pread(fd, tail, sizeof tail, at);
        close(fd);
        if (n > 0 && !sound_status_parse(tail, (size_t)n, &gain, &mute)) {
            gain = SOUND_UNITY;
            mute = 0;
        }
    }
    s->gain = gain;
    s->mute = mute;
    return 1;
}

/* tv-volume read again if it changed (a missing file or another word: follow) */
static void read_mode(struct sound_status *s)
{
    struct stat st;
    int mode = SOUND_FOLLOW;
    int fd = open(s->mode_path, O_RDONLY | O_CLOEXEC);
    if (fd < 0 || fstat(fd, &st) < 0) {
        if (fd >= 0)
            close(fd);
        if (s->mode_size == 0 && s->mode_ino == 0)
            return;
        s->mode_size = s->mode_ino = s->mode_mtime = 0;
    } else {
        long long mtime = (long long)st.st_mtim.tv_sec * 1000000000LL + st.st_mtim.tv_nsec;
        if ((long long)st.st_size == s->mode_size && (long long)st.st_ino == s->mode_ino &&
            mtime == s->mode_mtime) {
            close(fd);
            return;
        }
        s->mode_size = (long long)st.st_size;
        s->mode_ino = (long long)st.st_ino;
        s->mode_mtime = mtime;
        char text[16];
        ssize_t n = pread(fd, text, sizeof text, 0);
        close(fd);
        int m = n > 0 ? sound_mode_parse(text, (size_t)n) : -1;
        mode = m < 0 ? SOUND_FOLLOW : m;
    }
    if (mode != s->mode)
        fprintf(stderr, "sound: the TV's volume level %s\n",
                mode == SOUND_IGNORE ? "ignored (only its mute applies)" : "followed");
    s->mode = mode;
}

int sound_status_poll(struct sound_status *s, long long now_us)
{
    if (now_us < s->next_us)
        return 0;
    s->next_us = now_us + LOOK_US;
    if (s->path)
        read_status(s);
    if (s->mode_path && !s->pinned)
        read_mode(s);
    unsigned out = sound_gain(s->gain, s->mute, s->mode);
    if (out == s->out)
        return 0;
    if (out)
        fprintf(stderr, "sound: the TV's volume, gain %.4f (%.2f dB)\n", out / 65536.0,
                20 * log10(out / 65536.0));
    else
        fprintf(stderr, "sound: the TV's volume, muted\n");
    s->out = out;
    return 1;
}

void sound_status_close(struct sound_status *s)
{
    free(s->path);
    free(s->mode_path);
    s->path = s->mode_path = NULL;
}
