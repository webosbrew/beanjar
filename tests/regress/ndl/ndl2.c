// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* NDL DirectMedia v2 (webOS 5+, libNDL_directmedia): one Load of both streams with an event
 * callback (the starfish pipeline's PF_EVENT_T values: 0x16 load completed, 0x1a playing, 0x1c end
 * of stream), Play with a PTS in nanoseconds; the audio PCM, or (ndl2-opus, ndl2-opus-av) 5.1 Opus
 * alone or with the video, or stereo Opus alone (ndl2-opus-st), a packet a Play, the stream header
 * the library's own (an app's is a C string, cut at its first zero byte, so none is given).
 *
 * The PTS is the GstBuffer's own: libNDL_directmedia_impl's Play writes it unchanged into the
 * feed's JSON ("pts":%lld), StarfishMediaAPIs::Feed reads it back and libpf's
 * DirectMediaPlayer::feed stores it as the buffer's timestamp, with no scaling (W24G 02.68.80
 * and 33.31.68 alike; the SDK header gives no unit). A sink that syncs on it needs nanoseconds:
 * W24G 02.68.80's plays the PCM through PulseAudio's pulsesink (the highest-ranked sink that takes
 * raw audio, which that build alone ships), which dropped microsecond stamps as late. */
#define NDL_DIRECTMEDIA_API_VERSION 2
#include <libndl-media/NDL_directmedia.h>

#include <dlfcn.h>

#include "../smp/wlwindow.h"
#include "api.h"

static __typeof__(NDL_DirectMediaInit) *init_;
static __typeof__(NDL_DirectMediaSetAppState) *app_state;
static __typeof__(NDL_DirectMediaLoad) *load;
static __typeof__(NDL_DirectVideoSetArea) *area;
static __typeof__(NDL_DirectVideoPlay) *vplay;
static __typeof__(NDL_DirectAudioPlay) *aplay;
static __typeof__(NDL_DirectMediaUnload) *unload;
static __typeof__(NDL_DirectMediaQuit) *quit;
static __typeof__(NDL_DirectMediaGetError) *error;

static void released(const char *type)
{
    callback_event("released", 0, type);
}

static void event(int type, long long num, const char *str)
{
    callback_event("event", type, str ? str : "");
    (void)num;
}

static int init(void *lib, const char *appid)
{
    SYM(lib, init_, "NDL_DirectMediaInit");
    SYM(lib, app_state, "NDL_DirectMediaSetAppState");
    SYM(lib, load, "NDL_DirectMediaLoad");
    SYM(lib, area, "NDL_DirectVideoSetArea");
    SYM(lib, vplay, "NDL_DirectVideoPlay");
    SYM(lib, aplay, "NDL_DirectAudioPlay");
    SYM(lib, unload, "NDL_DirectMediaUnload");
    SYM(lib, quit, "NDL_DirectMediaQuit");
    SYM(lib, error, "NDL_DirectMediaGetError");
    /* the video's window: Init's Display::Initialize takes SDL's EXPORTED_WINDOW_ID hint, which
     * NDL_DirectMediaSetWindowId sets, or exports the app's SDL window itself; this app has no SDL
     * window, so it names the region of its own surface it exported (wlwindow.c), and without one
     * Load fails "Invalid Load Parameter" (App ID or Window ID is empty) */
    int (*set_window)(const char *) =
        (int (*)(const char *))dlsym(lib, "NDL_DirectMediaSetWindowId");
    if (set_window && wlw_window_id[0])
        say("window id %s: %d", wlw_window_id, set_window(wlw_window_id));
    else
        say("window id: %s", set_window ? "none exported" : "no NDL_DirectMediaSetWindowId");
    if (init_(appid, released)) {
        say("init failed: %s", error());
        return -1;
    }
    say("app state %d", app_state(NDL_DIRECTMEDIA_APP_STATE_FOREGROUND));
    return 0;
}

static int open_(int width, int height, int rate, int channels)
{
    NDL_DIRECTMEDIA_DATA_INFO_T info = {
        .video = {.width = width, .height = height, .type = NDL_VIDEO_TYPE_H264},
        .audio = {.pcm = {.type = NDL_AUDIO_TYPE_PCM,
                          .format = NDL_DIRECTMEDIA_AUDIO_PCM_FORMAT_S16LE,
                          .layout = "interleaved",
                          .channelMode = channels == 1 ? "mono" : "stereo",
                          .sampleRate = NDL_DIRECTMEDIA_AUDIO_PCM_SAMPLE_RATE_OF(rate)}},
    };
    if (load(&info, event)) {
        say("load failed: %s", error());
        return -1;
    }
    say("area %d", area(0, 0, 1920, 1080));
    return 0;
}

static int open_opus(int width, int height, int rate, int channels)
{
    NDL_DIRECTMEDIA_DATA_INFO_T info = {
        .video = {.width = width,
                  .height = height,
                  .type = width ? NDL_VIDEO_TYPE_H264 : (NDL_VIDEO_TYPE)0},
        .audio = {.opus = {.type = NDL_AUDIO_TYPE_OPUS,
                           .channels = channels,
                           .sampleRate = rate / 1000.0}},
    };
    if (load(&info, event)) {
        say("load failed: %s", error());
        return -1;
    }
    if (width)
        say("area %d", area(0, 0, 1920, 1080));
    return 0;
}

static int video(const void *data, size_t size, int64_t pts_ns, int index)
{
    (void)index;
    return RC(vplay((void *)data, size, pts_ns)) ? FEED_FULL : FEED_OK;
}

static int audio(const void *data, size_t size, int64_t pts_ns)
{
    return RC(aplay((void *)data, size, pts_ns)) ? FEED_FULL : FEED_OK;
}

static void close_(void)
{
    say("unload %d", unload());
    say("quit %d", quit());
}

const struct api api_ndl2 = {
    "ndl2", "libNDL_directmedia.so.1", 1, 0, init, open_, video, audio, NULL, close_};
const struct api api_ndl2_opus = {
    "ndl2-opus", "libNDL_directmedia.so.1", 1, 0, init, open_opus, video, audio, NULL, close_};
const struct api api_ndl2_opus_stereo = {
    "ndl2-opus-st", "libNDL_directmedia.so.1", 1, 0, init, open_opus, video, audio, NULL, close_};
const struct api api_ndl2_opus_av = {
    "ndl2-opus-av", "libNDL_directmedia.so.1", 1, 0, init, open_opus, video, audio, NULL, close_};
