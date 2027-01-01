// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* ndlcheck: plays its clip through one of the firmware's direct media APIs, the one the launch
 * parameter {"api": NAME} names (api.h: ndl2, ndl1, esplayer, esplayer-pcm, lgnc), as a native app
 * such as moonlight-tv's player does: a full-screen transparent window (wlwindow.c, so that the app
 * is the one in front and the video plane shows through), the API initialised as the app, both
 * decoders opened, the video on the whole screen; then the clip's H.264 access units (clip.h264:
 * Annex-B with access unit delimiters, 30 fps) and its sound (clip.pcm: S16LE, 48 kHz stereo; or
 * clip.aac, ADTS, for an API that takes AAC, or clip.opus, 5.1 Opus packets each behind its
 * little-endian u32 length, for ndl2-opus and ndl2-opus-av; clip20.opus, stereo, for ndl2-opus-st)
 * fed in PTS order in real time from the first unit taken, a unit refused offered again; 2 s to
 * drain, the end of the streams where the API has one, the close.
 *
 * Every line goes to PmLog and syslog with NDLCHECK (as smpcheck's), each callback with the ms
 * since the first unit; the last line sums up: the units of each stream and those fed, the feed's
 * time, the refusals, whether it gave up, the callbacks (a "done" one, NDL v1's, carries a video
 * unit's index: the first, the last, and how often it went back). Runs as a developer-mode
 * native app (tests/regress/ndl/pack.sh). */
#define _GNU_SOURCE /* RTLD_DEFAULT */
#include <dlfcn.h>
#include <libgen.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <syslog.h>
#include <time.h>
#include <unistd.h>

#include "../smp/wlwindow.h"
#include "api.h"

#define FPS        30
#define RATE       48000
#define CHANNELS   2
#define CHUNK      1024 /* PCM frames per Play */
#define OPUS_CHUNK 960  /* frames of an Opus packet (20 ms) */
#define REFUSED_MS 5000 /* a unit refused this long: the feed gives up */
#define DRAIN_S    2

static const struct api *const apis[] = {
    &api_ndl2, &api_ndl2_opus, &api_ndl2_opus_av, &api_ndl2_opus_stereo,
    &api_ndl1, &api_ndl1_area, &api_esplayer,     &api_esplayer_pcm,
    &api_lgnc};

int api_rc;
static int (*pmlog)(void *ctx, int level, const char *msgid, const char *kv, const char *text);
static void *pmctx;
static long long t0;
static volatile int done_n, done_back, events;
static volatile long long done_first = -1, done_last = -1;

void say(const char *fmt, ...)
{
    va_list ap;
    char line[512];
    va_start(ap, fmt);
    vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    if (pmlog)
        pmlog(pmctx, 4 /* warning: kept at every context level */, "NDLCHECK", NULL, line);
    /* and to syslog, legacy-log: webOS 5's libPmLogLib drops what its whitelist does not name */
    syslog(LOG_WARNING, "NDLCHECK %s", line);
    puts(line);
    fflush(stdout);
}

long long ms_now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000LL + ts.tv_nsec / 1000000;
}

static long long since(void)
{
    return t0 ? ms_now() - t0 : -1;
}

void callback_event(const char *what, long long value, const char *text)
{
    events++;
    say("%lld cb %s %lld %.200s", since(), what, value, text ? text : "");
}

void callback_done(long long index)
{
    if (done_first < 0)
        done_first = index;
    else if (index < done_last)
        done_back++;
    done_last = index;
    done_n++;
}

int lookup(void *lib, void **fn, const char *const *names)
{
    for (int i = 0; names[i] && !*fn; i++)
        *fn = dlsym(lib, names[i]);
    if (!*fn) {
        say("no symbol %s", names[0]);
        return -1;
    }
    return 0;
}

static unsigned char *slurp(const char *dir, const char *name, long *len)
{
    char path[PATH_MAX + 32];
    snprintf(path, sizeof(path), "%s/%s", dir, name);
    FILE *f = fopen(path, "rb");
    if (!f) {
        say("no clip %s", path);
        return NULL;
    }
    fseek(f, 0, SEEK_END);
    *len = ftell(f);
    fseek(f, 0, SEEK_SET);
    unsigned char *data = malloc(*len);
    if (!data || fread(data, 1, *len, f) != (size_t)*len) {
        say("clip %s not read", path);
        fclose(f);
        return NULL;
    }
    fclose(f);
    return data;
}

static const struct api *api_of(const char *params)
{
    const char *p = params ? strstr(params, "\"api\"") : NULL;
    char name[16] = "";
    if (p && (p = strchr(p + 5, '"')))
        sscanf(p + 1, "%15[^\"]", name);
    for (size_t i = 0; i < sizeof(apis) / sizeof(*apis); i++)
        if (!strcmp(apis[i]->name, name))
            return apis[i];
    return NULL;
}

/* one unit offered until it is taken, REFUSED_MS at most: 0 taken, else the feed gives up */
static int offer(const struct api *api, int video, const unsigned char *data, size_t size,
                 int64_t pts, int index, int *refused)
{
    long long first = 0;
    for (int tries = 0;; tries++) {
        int rc = video ? api->video(data, size, pts, index) : api->audio(data, size, pts);
        if (rc == FEED_OK)
            return 0;
        (*refused)++;
        if (!first)
            first = ms_now();
        if (rc == FEED_ERROR || ms_now() - first > REFUSED_MS) {
            say("%lld gave up: %s unit %d refused for %lld ms (%s returned %d)", since(),
                video ? "video" : "audio", index, ms_now() - first, api->name, api_rc);
            return -1;
        }
        if (tries % 100 == 0)
            say("%lld %s unit %d refused (%s returned %d)", since(), video ? "video" : "audio",
                index, api->name, api_rc);
        usleep(5000);
    }
}

int main(int argc, char **argv)
{
    char dir[PATH_MAX];
    openlog("NDLCHECK", 0, LOG_USER);
    ssize_t n = readlink("/proc/self/exe", dir, sizeof(dir) - 1);
    if (n <= 0)
        return 1;
    dir[n] = 0;
    dirname(dir);
    /* PmLog: a plain syslog line from the app's jail does not reach /var/log/messages */
    dlopen("libPmLogLib.so.3", RTLD_NOW | RTLD_GLOBAL);
    int (*getctx)(const char *, void **) =
        (int (*)(const char *, void **))dlsym(RTLD_DEFAULT, "PmLogGetContext");
    *(void **)&pmlog = dlsym(RTLD_DEFAULT, "PmLogString_");
    if (!getctx || getctx("ndlcheck", &pmctx))
        pmlog = NULL;
    const char *params = argc > 1 ? argv[1] : NULL; /* sam's launch parameters */
    const struct api *api = api_of(params);
    void *lib = api ? dlopen(api->lib, RTLD_NOW | RTLD_GLOBAL) : NULL;
    const char *lib_error = api && !lib ? dlerror() : NULL;
    if (!pmlog) { /* the API's library may bring libPmLogLib */
        getctx = (int (*)(const char *, void **))dlsym(RTLD_DEFAULT, "PmLogGetContext");
        *(void **)&pmlog = dlsym(RTLD_DEFAULT, "PmLogString_");
        if (!getctx || getctx("ndlcheck", &pmctx))
            pmlog = NULL;
    }
    /* the first line: the step finds this run's lines by the "run" token in it */
    say("launch %.200s", params ? params : "none");
    if (api && !lib) {
        say("no library: %s", lib_error ? lib_error : api->lib);
        return 1;
    }
    long vlen = 0, alen = 0;
    /* the 5.1 Opus runs (ndl2.c): ndl2-opus the sound alone, ndl2-opus-av with the video */
    int opus = api && !strncmp(api->name, "ndl2-opus", 9);
    int stereo = api && !strcmp(api->name, "ndl2-opus-st");
    int silent_video = stereo || (api && !strcmp(api->name, "ndl2-opus"));
    unsigned char *clip = silent_video ? NULL : slurp(dir, "clip.h264", &vlen);
    unsigned char *pcm = slurp(dir,
                               stereo            ? "clip20.opus"
                               : opus            ? "clip.opus"
                               : api && api->aac ? "clip.aac"
                                                 : "clip.pcm",
                               &alen);
    if (!api)
        say("no api: the launch parameters name none of ndl2, ndl2-opus, ndl2-opus-av, ndl1, "
            "esplayer, esplayer-pcm, lgnc");
    if (!api || (!clip && !silent_video) || !pcm)
        return 1;
    /* the access units: each starts at its delimiter */
    static const unsigned char aud[] = {0, 0, 0, 1, 9};
    static long starts[4096];
    int frames = 0;
    for (long i = 0; i + 5 <= vlen && frames < 4095; i++)
        if (!memcmp(clip + i, aud, 5))
            starts[frames++] = i;
    starts[frames] = vlen;
    /* an Opus unit's length in front of it (clip.opus), left out of what is played */
    const long skip = opus ? 4 : 0;
    const long per_unit = opus ? OPUS_CHUNK : CHUNK;
    /* the sound's units, CHUNK frames each: PCM chunks, or ADTS frames (AAC's 1024 samples) */
    static long astarts[8192];
    int chunks = 0;
    if (opus) {
        for (long i = 0; i + 4 <= alen && chunks < 8191;) {
            unsigned long len =
                pcm[i] | pcm[i + 1] << 8 | pcm[i + 2] << 16 | (unsigned long)pcm[i + 3] << 24;
            if (len > (unsigned long)(alen - i - 4))
                break;
            astarts[chunks++] = i;
            i += 4 + (long)len;
        }
    } else if (api->aac) {
        for (long i = 0; i + 7 <= alen && chunks < 8191;) {
            long len = (pcm[i + 3] & 3) << 11 | pcm[i + 4] << 3 | pcm[i + 5] >> 5;
            if (pcm[i] != 0xff || (pcm[i + 1] & 0xf0) != 0xf0 || len < 7)
                break;
            astarts[chunks++] = i;
            i += len;
        }
    } else {
        const long chunk = CHUNK * CHANNELS * 2;
        for (long i = 0; i < alen && chunks < 8191; i += chunk)
            astarts[chunks++] = i;
    }
    astarts[chunks] = alen;

    const char *appid = getenv("APPID") ? getenv("APPID") : "com.example.ndlcheck";
    wlw_open(appid, "NDL Check", 1920, 1080, api->exported, say);
    sleep(
        1); /* a duration: sam and ACB learn the app is in front, and nothing tells the app when */
    say("api %s (%s), %d video units, %d %s units", api->name, api->lib, frames, chunks,
        opus       ? "Opus"
        : api->aac ? "AAC"
                   : "PCM");
    if (api->init(lib, appid) || api->open(silent_video ? 0 : 1280, silent_video ? 0 : 720, RATE,
                                           opus && !stereo ? 6 : CHANNELS)) {
        say("no playback: %s did not open", api->name);
        return 1;
    }
    /* webOS 5+'s NDL v2: its video window is this surface's exported region, placed here on the
     * whole screen as SDL's webOS window would place it */
    if (wlw_exported)
        say("exported region placed %d", wlw_place(1280, 720, 1920, 1080));
    say("opened");

    int v = 0, a = 0, refused = 0, gaveup = 0;
    long long origin = 0;
    while (v < frames || a < chunks) {
        int64_t vpts = v < frames ? v * 1000000000LL / FPS : INT64_MAX;
        int64_t apts = a < chunks ? a * (int64_t)per_unit * 1000000000LL / RATE : INT64_MAX;
        int video = vpts <= apts;
        int64_t pts = video ? vpts : apts;
        if (origin)
            while (ms_now() < origin + pts / 1000000)
                usleep(2000);
        int rc = video
                     ? offer(api, 1, clip + starts[v], starts[v + 1] - starts[v], pts, v, &refused)
                     : offer(api, 0, pcm + astarts[a] + skip, astarts[a + 1] - astarts[a] - skip,
                             pts, a, &refused);
        if (rc) {
            gaveup = 1;
            break;
        }
        if (!origin) {
            origin = t0 = ms_now();
            say("0 first unit taken");
        }
        if (video && v % FPS == 0)
            say("%lld fed video %d", since(), v);
        video ? v++ : a++;
    }
    long long fed_ms = since();
    say("%lld fed %d of %d video, %d of %d audio; draining", fed_ms, v, frames, a, chunks);
    sleep(DRAIN_S);
    if (api->eos) {
        api->eos();
        sleep(1);
    }
    api->close();
    sleep(1);
    say("api=%s frames=%d fed_frames=%d chunks=%d fed_chunks=%d fed_ms=%lld refused=%d "
        "gaveup=%d events=%d done=%d first=%lld last=%lld backwards=%d",
        api->name, frames, v, chunks, a, fed_ms, refused, gaveup, events, done_n, done_first,
        done_last, done_back);
    return 0;
}
