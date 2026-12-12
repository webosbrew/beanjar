// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* NDL DirectMedia v1 (webOS 3.5 to 4.x, libNDL_directmedia): each stream opened on its own, no
 * PTS on Play; the video's PlayWithCallback hands each buffer's userdata (here the unit's index)
 * back once the decoder is done with it (plain Play crashes on webOS 4.4 without a callback). As
 * the webosbrew sample media/ndl/directmedia (directmedia_v1.c) calls it. */
#define NDL_DIRECTMEDIA_API_VERSION 1
#include <libndl-media/NDL_directmedia.h>

#include "api.h"

static __typeof__(NDL_DirectMediaInit) *init_;
static __typeof__(NDL_DirectMediaSetAppState) *app_state;
static __typeof__(NDL_DirectVideoOpen) *vopen;
static __typeof__(NDL_DirectVideoSetCallback) *vcallback;
static __typeof__(NDL_DirectVideoSetArea) *area;
static __typeof__(NDL_DirectVideoPlayWithCallback) *vplay;
static __typeof__(NDL_DirectVideoClose) *vclose;
static __typeof__(NDL_DirectAudioOpen) *aopen;
static __typeof__(NDL_DirectAudioPlay) *aplay;
static __typeof__(NDL_DirectAudioClose) *aclose;
static __typeof__(NDL_DirectMediaQuit) *quit;
static __typeof__(NDL_DirectMediaGetError) *error;

static void released(const char *type)
{
    callback_event("released", 0, type);
}

static void done(unsigned long long userdata)
{
    callback_done((long long)userdata);
}

static int init(void *lib, const char *appid)
{
    SYM(lib, init_, "NDL_DirectMediaInit");
    SYM(lib, app_state, "NDL_DirectMediaSetAppState");
    SYM(lib, vopen, "NDL_DirectVideoOpen");
    SYM(lib, vcallback, "NDL_DirectVideoSetCallback");
    SYM(lib, area, "NDL_DirectVideoSetArea");
    SYM(lib, vplay, "NDL_DirectVideoPlayWithCallback");
    SYM(lib, vclose, "NDL_DirectVideoClose");
    SYM(lib, aopen, "NDL_DirectAudioOpen");
    SYM(lib, aplay, "NDL_DirectAudioPlay");
    SYM(lib, aclose, "NDL_DirectAudioClose");
    SYM(lib, quit, "NDL_DirectMediaQuit");
    SYM(lib, error, "NDL_DirectMediaGetError");
    if (init_(appid, released)) {
        say("init failed: %s", error());
        return -1;
    }
    say("app state %d", app_state(NDL_DIRECTMEDIA_APP_STATE_FOREGROUND));
    return 0;
}

/* the area the video is given: the app's whole 1920x1080 window, or (ndl1-area) one larger than the
 * app space, the panel's size, as the webosbrew sample's second SetArea does */
static int area_w = 1920, area_h = 1080;

static int open_(int width, int height, int rate, int channels)
{
    NDL_DIRECTVIDEO_DATA_INFO_T v = {
        .width = width, .height = height, .source = NDL_DIRECTVIDEO_SRC_TYPE_H264};
    if (vopen(&v)) {
        say("video open failed: %s", error());
        return -1;
    }
    say("callback %d", vcallback(done));
    say("area %d", area(0, 0, area_w, area_h));
    NDL_DIRECTAUDIO_DATA_INFO_T a = {
        .number_of_channel = channels,
        .bit_per_sample = 16,
        .no_delay_mode = NDL_DIRECTAUDIO_NODELAY_MODE_DISABLED,
        .channel = NDL_DIRECTAUDIO_CH_MAIN,
        .source = NDL_DIRECTAUDIO_SRC_TYPE_PCM,
        .frequency = NDL_DIRECTAUDIO_SAMPLING_FREQ_OF(rate),
    };
    if (aopen(&a)) {
        say("audio open failed: %s", error());
        return -1;
    }
    return 0;
}

/* v1 answers 0 or -1, which is "full" and an error alike */
static int video(const void *data, size_t size, int64_t pts_ns, int index)
{
    (void)pts_ns;
    return RC(vplay(data, size, (unsigned long long)index)) ? FEED_FULL : FEED_OK;
}

static int audio(const void *data, size_t size, int64_t pts_ns)
{
    (void)pts_ns;
    return RC(aplay((void *)data, size)) ? FEED_FULL : FEED_OK;
}

static void close_(void)
{
    say("video close %d", vclose());
    say("audio close %d", aclose());
    say("quit %d", quit());
}

static int open_oversized(int width, int height, int rate, int channels)
{
    area_w = 3840;
    area_h = 2160;
    return open_(width, height, rate, channels);
}

/* ndl1 with an area larger than the app space: what a test of the area reads (the picture is
 * zoomed, so this run is not judged by its pictures) */
const struct api api_ndl1_area = {
    "ndl1-area", "libNDL_directmedia.so.1", 0, 0, init, open_oversized, video, audio, NULL, close_};

const struct api api_ndl1 = {
    "ndl1", "libNDL_directmedia.so.1", 0, 0, init, open_, video, audio, NULL, close_};
