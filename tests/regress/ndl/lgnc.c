// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* LGNC's direct playback (liblgncopenapi, webOS 1 to 5: DIRECTVIDEO and DIRECTAUDIO): the plugin
 * initialised with the app's id, each stream opened on its own, Play without a PTS and without
 * back-pressure codes (non-zero is offered again). As ss4s's LGNC module calls it. */
#include <lgncopenapi/lgnc_directaudio.h>
#include <lgncopenapi/lgnc_directvideo.h>
#include <lgncopenapi/lgnc_plugin.h>

#include "api.h"

static __typeof__(LGNC_PLUGIN_Initialize) *init_;
static __typeof__(LGNC_PLUGIN_SetAppId) *set_app;
static __typeof__(LGNC_PLUGIN_Finalize) *finalize;
static __typeof__(LGNC_DIRECTVIDEO_Open) *vopen;
static __typeof__(_LGNC_DIRECTVIDEO_SetDisplayWindow) *window;
static __typeof__(LGNC_DIRECTVIDEO_Play) *vplay;
static __typeof__(LGNC_DIRECTVIDEO_Close) *vclose;
static __typeof__(LGNC_DIRECTAUDIO_Open) *aopen;
static __typeof__(LGNC_DIRECTAUDIO_Play) *aplay;
static __typeof__(LGNC_DIRECTAUDIO_Close) *aclose;

static int init(void *lib, const char *appid)
{
    SYM(lib, init_, "LGNC_PLUGIN_Initialize");
    SYM(lib, set_app, "LGNC_PLUGIN_SetAppId");
    SYM(lib, finalize, "LGNC_PLUGIN_Finalize");
    SYM(lib, vopen, "LGNC_DIRECTVIDEO_Open");
    SYM(lib, window, "_LGNC_DIRECTVIDEO_SetDisplayWindow");
    SYM(lib, vplay, "LGNC_DIRECTVIDEO_Play");
    SYM(lib, vclose, "LGNC_DIRECTVIDEO_Close");
    SYM(lib, aopen, "LGNC_DIRECTAUDIO_Open");
    SYM(lib, aplay, "LGNC_DIRECTAUDIO_Play");
    SYM(lib, aclose, "LGNC_DIRECTAUDIO_Close");
    LGNC_CALLBACKS_T callbacks = {.msgHandler = NULL};
    int rc = init_(&callbacks);
    if (rc) {
        say("init failed: %d", rc);
        return -1;
    }
    say("app id %d", set_app(appid));
    return 0;
}

static int open_(int width, int height, int rate, int channels)
{
    LGNC_VDEC_DATA_INFO_T v = {.width = width,
                               .height = height,
                               .vdecFmt = LGNC_VDEC_FMT_H264,
                               .trid_type = LGNC_VDEC_3D_TYPE_NONE};
    int rc = vopen(&v);
    if (rc) {
        say("video open failed: %d", rc);
        return -1;
    }
    say("window %d", window(0, 0, 1920, 1080));
    /* PCM on the buffer channel: W15U's libcgl (_CGL_DIRECTAUDIO_Open) opens PCM there whatever
     * the app asks, then starts the channel the app named, so PCM on MAIN starts a channel it
     * never opened and the open fails (-1) */
    LGNC_ADEC_DATA_INFO_T a = {.codec = LGNC_ADEC_FMT_PCM,
                               .AChannel = LGNC_ADEC_CH_INDEX_BUF0,
                               .samplingFreq = LGNC_ADEC_SAMPLING_FREQ_OF(rate),
                               .numberOfChannel = channels,
                               .bitPerSample = 16};
    if ((rc = aopen(&a))) {
        say("audio open failed: %d", rc);
        return -1;
    }
    return 0;
}

static int video(const void *data, size_t size, int64_t pts_ns, int index)
{
    (void)pts_ns;
    (void)index;
    return RC(vplay(data, size)) ? FEED_FULL : FEED_OK;
}

static int audio(const void *data, size_t size, int64_t pts_ns)
{
    (void)pts_ns;
    return RC(aplay(data, size)) ? FEED_FULL : FEED_OK;
}

static void close_(void)
{
    say("video close %d", vclose());
    say("audio close %d", aclose());
    say("finalize %d", finalize());
}

const struct api api_lgnc = {"lgnc", "liblgncopenapi.so.2", 0, 0, init, open_, video, audio, NULL,
                             close_};
