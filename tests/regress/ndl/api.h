// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* ndlcheck's direct media APIs: one file each (ndl2.c, ndl1.c, esplayer.c, lgnc.c), since the
 * SDK's NDL header declares v1 or v2 by NDL_DIRECTMEDIA_API_VERSION. Each looks its functions up in
 * the firmware's library (dlopen at run time: the app runs on every firmware, and a library or
 * symbol missing is a line of its log, not a failed start). */
#pragma once

#include <stddef.h>
#include <stdint.h>

#define FEED_OK    0
#define FEED_FULL  1  /* refused for now: offer it again */
#define FEED_ERROR -1 /* an error code (an API without back-pressure codes says FULL instead) */

struct api {
    const char *name; /* as the launch parameter "api" names it */
    const char *lib;  /* the firmware library dlopen opens */
    int exported;     /* wants the window's exported video region (webOS 5+'s NDL v2) */
    int aac;          /* plays the sound as AAC (clip.aac, ADTS) rather than PCM */
    /* looks its symbols up in lib's handle and initialises as the app appid; 0, or -1 (logged) */
    int (*init)(void *lib, const char *appid);
    /* the decoders: H.264 width x height (0 x 0 for ndl2-opus, the sound alone), the sound (PCM
     * S16LE, AAC with aac, or 5.1 Opus for ndl2-opus and ndl2-opus-av) at rate Hz, channels; the
     * video on the whole screen (1920x1080, the app's coordinates) */
    int (*open)(int width, int height, int rate, int channels);
    /* one access unit or PCM chunk at pts_ns; index: the video unit's number from 0 */
    int (*video)(const void *data, size_t size, int64_t pts_ns, int index);
    int (*audio)(const void *data, size_t size, int64_t pts_ns);
    void (*eos)(void); /* the end of the streams, where the API has one (NULL: none) */
    void (*close)(void);
};

extern const struct api api_ndl2, api_ndl2_opus, api_ndl2_opus_av, api_ndl1, api_ndl1_area,
    api_ndl2_opus_stereo, api_esplayer, api_esplayer_pcm, api_lgnc;

/* the API's own return value of the last video or audio call, for the log */
extern int api_rc;
#define RC(x) (api_rc = (x))

/* ndlcheck.c: a log line (NDLCHECK, as smpcheck's), the ms since the first unit went in, and the
 * API's callbacks: what (a short name), its value; a "done" one carries a video unit's index
 * back (the buffer it was handed with: NDL v1's PlayWithCallback) */
void say(const char *fmt, ...);
long long ms_now(void);
void callback_event(const char *what, long long value, const char *text);
void callback_done(long long index);

/* dlsym of each of names (NULL-terminated) until one is there; logs "no symbol NAME" and
 * returns -1 when none is */
int lookup(void *lib, void **fn, const char *const *names);
#define SYM(lib, fn, ...)                                                                          \
    do {                                                                                           \
        static const char *const n_[] = {__VA_ARGS__, NULL};                                       \
        if (lookup(lib, (void **)&(fn), n_))                                                       \
            return -1;                                                                             \
    } while (0)
