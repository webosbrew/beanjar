// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* NDL Esplayer (webOS 2 to 3.4, libndl-directmedia2, over OpenMAX IL): a player handle with an
 * event callback, Load with the streams' metadata, Play, FeedData with a PTS in 90 kHz ticks, end
 * of stream as an empty buffer with the EOS flag per stream. The sound goes as AAC (ADTS frames),
 * as the samples feed it: with its PCM codec (esplayer-pcm) W15U's client never renders a picture,
 * as on a real set, for it starts rendering only once the audio decoder, which PCM does not have,
 * has handed it frames (docs/research/lm15u-bringup-study.md). As the webosbrew sample
 * media/ndl/esplayer and ss4s's Esplayer module call it. The SDK has no header for it; the few
 * types it takes are declared here as LG's esplayer-api.h, media-common.h and media-types.h
 * (webosbrew/webos-userland, include/ndl-directmedia2) have them. */
#include <stdint.h>

#include "api.h"

typedef enum { ESP_AUDIO_ES, ESP_VIDEO_ES } esp_stream;
enum { ESP_VIDEO_H264 = 2 };                             /* NDL_ESP_VIDEO_CODEC_H264 */
enum { ESP_AUDIO_AAC = 5, ESP_AUDIO_PCM_48000_2CH = 8 }; /* NDL_ESP_AUDIO_CODEC_* */
enum { ESP_FOREGROUND = 1 };                             /* NDL_ESP_APP_STATE_FOREGROUND */
enum { ESP_VIDEO_INFO = 8, ESP_END_OF_STREAM = 7 };
#define ESP_FLAG_EOS  1
#define ESP_FEED_FULL (-1)

typedef struct {
    uint8_t *data;
    uint32_t data_len;
    uint32_t offset;
    esp_stream stream_type;
    int64_t timestamp;
    uint32_t flags;
} esp_buffer; /* NDL_ESP_STREAM_BUFFER */

typedef struct {
    int video_codec, audio_codec;
    uint32_t framerate, width, video_encoding, height;
    void *extradata;
    uint32_t extrasize, channels, samplerate, blockalign, bitrate, bitspersample;
} esp_meta; /* NDL_ESP_META_DATA */

typedef void esp_callback(int event, void *playerdata, void *userdata);

static void *(*create)(const char *, esp_callback *, void *);
static void (*destroy)(void *);
static int (*load)(void *, esp_meta *);
static int (*unload)(void *);
static int (*play)(void *);
static int (*feed)(void *, esp_buffer *);
static int (*window)(void *, int, int, int, int, int);
static int (*foreground)(void *, int);
static void *player;
static const char *app;
static int audio_codec = ESP_AUDIO_AAC;

static const char *const names[] = {
    "FIRST_FRAME_PRESENTED", "LOW_THRESHOLD_VIDEO", "HIGH_THRESHOLD_VIDEO",
    "STREAM_DRAINED_VIDEO",  "LOW_THRESHOLD_AUDIO", "HIGH_THRESHOLD_AUDIO",
    "STREAM_DRAINED_AUDIO",  "END_OF_STREAM",       "VIDEO_INFO",
    "RESOURCE_RELEASED",     "VIDEOCONFIG_DECODED", "AUDIOCONFIG_DECODED",
    "VIDEO_PORT_CHANGED",    "AUDIO_PORT_CHANGED",
};

static void event(int ev, void *playerdata, void *userdata)
{
    (void)playerdata;
    (void)userdata;
    callback_event("event", ev,
                   ev >= 0 && ev < (int)(sizeof(names) / sizeof(*names)) ? names[ev] : "?");
}

static int init(void *lib, const char *appid)
{
    SYM(lib, create, "NDL_EsplayerCreate");
    SYM(lib, destroy, "NDL_EsplayerDestroy");
    SYM(lib, load, "NDL_EsplayerLoad");
    SYM(lib, unload, "NDL_EsplayerUnload");
    SYM(lib, play, "NDL_EsplayerPlay");
    SYM(lib, feed, "NDL_EsplayerFeedData");
    SYM(lib, window, "NDL_EsplayerSetVideoDisplayWindow");
    SYM(lib, foreground, "NDL_EsplayerSetAppForegroundState");
    app = appid;
    player = create(appid, event, NULL);
    if (!player) {
        say("create failed");
        return -1;
    }
    return 0;
}

static int open_(int width, int height, int rate, int channels)
{
    say("foreground %d", foreground(player, ESP_FOREGROUND));
    esp_meta meta = {
        .video_codec = ESP_VIDEO_H264,
        .audio_codec = audio_codec,
        .framerate = 30,
        .width = width,
        .height = height,
        .channels = channels,
        .samplerate = rate,
        .bitspersample = 16,
    };
    int rc = load(player, &meta);
    if (rc) {
        say("load failed: %d", rc);
        return -1;
    }
    say("window %d", window(player, 0, 0, 1920, 1080, 1));
    say("play %d", play(player));
    (void)app;
    return 0;
}

static int put(const void *data, size_t size, int64_t pts_ns, esp_stream type, uint32_t flags)
{
    esp_buffer b = {(uint8_t *)data, size, 0, type, pts_ns * 9 / 100000, flags};
    int rc = RC(feed(player, &b));
    return rc >= 0 ? FEED_OK : rc == ESP_FEED_FULL ? FEED_FULL : FEED_ERROR;
}

static int video(const void *data, size_t size, int64_t pts_ns, int index)
{
    (void)index;
    return put(data, size, pts_ns, ESP_VIDEO_ES, 0);
}

static int audio(const void *data, size_t size, int64_t pts_ns)
{
    return put(data, size, pts_ns, ESP_AUDIO_ES, 0);
}

static void eos(void)
{
    static const uint8_t marker = 0; /* a valid address: the library reads it on the way to OMX */
    say("eos video %d", put(&marker, 0, 0, ESP_VIDEO_ES, ESP_FLAG_EOS));
    say("eos audio %d", put(&marker, 0, 0, ESP_AUDIO_ES, ESP_FLAG_EOS));
}

static void close_(void)
{
    say("unload %d", unload(player));
    destroy(player);
}

static int init_pcm(void *lib, const char *appid)
{
    audio_codec = ESP_AUDIO_PCM_48000_2CH;
    return init(lib, appid);
}

const struct api api_esplayer = {
    "esplayer", "libndl-directmedia2.so.1", 0, 1, init, open_, video, audio, eos, close_};
/* the same with the sound as PCM (S16LE, 48 kHz stereo: NDL_ESP_AUDIO_CODEC_PCM_48000_2CH) */
const struct api api_esplayer_pcm = {
    "esplayer-pcm", "libndl-directmedia2.so.1", 0, 0, init_pcm, open_, video, audio, eos, close_};
