// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* smpcheck: a StarfishMediaAPIs (SMP) client shaped like ss4s's player (moonlight-tv) on webOS 3
 * and 4: a full-screen transparent window (as SDL's webOS Wayland window: wl_shell toplevel and
 * webOS shell surface with its appId; the video plane shows through), which makes the app the
 * foreground one that ACB serves; an ACB client (libAcbAPI: the media's place on the screen, as
 * ss4s's smp_resource_acb.c), notifyForeground and the media id to ACB, Load with a BUFFERSTREAM
 * H.264 payload, the display window (full screen), Feed the clip's access units at 30 fps with
 * their PTS; at LOADCOMPLETED the main sink and the loaded state to ACB, Play and the playing
 * state; then nothing for 3 s (starved), pushEOS, Unload. Every callback goes to syslog (SMPCHECK,
 * PmLog's /var/log/messages) with the ms since the first feed; at the end one line sums up what an
 * app gets: the FRAMEREADY (type 0) callbacks from the first feed to pushEOS, whether their values
 * advance, the first and last, and the other callbacks after the feeding stopped (the underrun's
 * report).
 *
 * On webOS 3+ the run pauses and seeks back while paused, as a player's controls do: at PAUSE_AT it
 * calls Pause, then Seek to SEEK_MS and feeds from that keyframe on as fast as Feed takes it, Play
 * PAUSE_S later and feeds on at 30 fps to the clip's end. A TV's video plane shows the seek's frame
 * all through the pause (the pipeline prerolls it); the judge (tvsuite.judge_smp_pause) reads its
 * QR code in the captures of that time, and the PAUSED callback. The old ABI plays straight
 * through.
 *
 * Two ABIs, chosen at run time by what libplayerAPIs exports: webOS 3+ (constructor with the name,
 * Load with a user pointer: the path above) and webOS 1 and 2 (afro's constructor takes nothing,
 * beehive's the name, Load has no user pointer, there is no FRAMEREADY event). The old path loads
 * the same payload as WebKit does, takes LOADCOMPLETED as type 21 or 22, feeds the same clip and
 * sums up the same line with abi=old, how many Feed replies were not Ok and whether it gave up on
 * one; its type 0 is the playing position (currentTime). What puts the picture on the screen is
 * what WebKit does: on beehive an ACB client as above; on afro, which has no ACB, the same
 * luna calls WebKit makes itself (avblock mute, videosinkmanager connect of the media's context,
 * tv.display setDisplayWindow, unmute at play; blank and disconnect before Unload), through the
 * library's own luna client. The pipeline's playing event (type 25) waits for the connect. The
 * judge (tvsuite.judge_smp) reads the callbacks.
 *
 * Runs as a developer-mode native app (tests/regress/smp/pack.sh): the firmware gives it its app
 * role on the bus, which libplayerAPIs' resource manager client needs. Its directory holds
 * clip.h264 (Annex-B with access unit delimiters). The library is loaded at run time and called
 * through its C++ symbols: Feed returns a std::string (old or C++11 ABI by firmware), whose data
 * pointer is its first word either way; on ARM the hidden return pointer goes first, then this. */
#define _GNU_SOURCE /* RTLD_DEFAULT */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <stdarg.h>
#include <time.h>
#include <unistd.h>
#include <libgen.h>
#include <limits.h>
#include <syslog.h>
#include <dlfcn.h>
#include <pthread.h>
#include <wayland-client.h>

#include "wlwindow.h"

struct sstr {
    const char *p;
    char pad[28];
};
typedef void (*cb_t)(int type, int64_t num, const char *str, void *data);

typedef void (*ocb_t)(int type, long long num, const char *str);
static void (*ctor)(void *, const char *);
static struct sstr (*feed)(void *, const char *);
static int (*load)(void *, const char *, cb_t, void *);
/* webOS 1 and 2: the constructor (afro's takes no name; called with one anyway) and Load */
static void (*ctor_old)(void *, const char *);
static int (*load_old)(void *, const char *, ocb_t);
static int old_abi;
static int (*play)(void *);
static int (*pause_)(void *);
static int (*seek)(void *, const char *);
static int (*foreground)(void *);
static int (*eos)(void *);
static int (*unload)(void *);
static const char *(*media_id)(void *);
/* libAcbAPI (AcbAPI.h): absent on webOS 1 and 2, whose media need no ACB client */
typedef void (*acb_cb_t)(long acb, long task, long event, long app, long play, const char *reply);
static long (*acb_create)(void);
static int (*acb_initialize)(long, int, const char *, acb_cb_t);
static int (*acb_media_id)(long, const char *);
static int (*acb_sink_type)(long, int);
static int (*acb_state)(long, int, int, long *);
static int (*acb_window)(long, long, long, long, long, int, long *);
static int (*acb_video_data)(long, const char *, long *);
static void (*acb_destroy)(long);
static long acb;
static void *api;
/* webOS 1 (no libAcbAPI): WebKit calls the display services itself. libplayerAPIs' own luna client
 * (smp::LunaServiceClient: its own handle on the bus the library reaches the video sink manager
 * on) makes the same calls from the app. */
static void (*luna_ctor)(void *);
static int (*luna_sync)(void *, const char *, const char *, struct sstr *, int);
static void *luna;
static void (*string_ctor)(void *);
static char luna_ctx[64];
static void luna_call(const char *uri, const char *fmt, ...);
#define ACB_MSE        10 /* PLAYER_TYPE_MSE, as ss4s */
#define ACB_FOREGROUND 1
#define ACB_UNLOADED   0
#define ACB_LOADED     1
#define ACB_PLAYING    2
#define VIDEO_INFO     4 /* STARFISH_EVENT_STR_VIDEO_INFO: to ACB's setMediaVideoData */

#define FPS               30
#define PAUSE_AT          (3 * FPS) /* webOS 3+: Pause before this frame is fed */
#define PAUSE_S           4         /* paused this long */
#define SEEK_MS           1000      /* then Seek here, a keyframe (pack.sh: -g 30) */
#define FRAMEREADY        0
#define LOADCOMPLETED     0x16
#define LOADCOMPLETED_OLD 21 /* the old library's jump table; its hook special-cases 22 */

static int64_t t0;
static volatile int loaded, feeding, ended;
static int ready_fed, ready_back, after, feed_bad, feed_gaveup;
static int64_t ready_first = -1, ready_last = -1;

/* PmLog (libPmLogLib, which libplayerAPIs brings): a plain syslog line from the app's jail does
 * not reach /var/log/messages */
static int (*pmlog)(void *ctx, int level, const char *msgid, const char *kv, const char *text);
static void *pmctx;

static void say(const char *fmt, ...)
{
    va_list ap;
    char line[512];
    va_start(ap, fmt);
    vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    if (pmlog)
        pmlog(pmctx, 4 /* warning: kept at every context level */, "SMPCHECK", NULL, line);
    /* and to syslog, legacy-log: webOS 5's libPmLogLib drops what its whitelist does not name */
    syslog(LOG_WARNING, "%s%s", strncmp(line, "SMPCHECK", 8) ? "SMPCHECK " : "", line);
    puts(line);
    fflush(stdout);
}

/* The launch parameter's value of key ("key":"VALUE"), a short word; 0 without one */
static int param_word(const char *params, const char *key, char *out, size_t size)
{
    char quoted[24];
    snprintf(quoted, sizeof(quoted), "\"%s\"", key);
    const char *p = params ? strstr(params, quoted) : NULL;
    if (!p || !(p = strchr(p + strlen(quoted), '"')))
        return 0;
    size_t n = strcspn(p + 1, "\"");
    if (!n || n >= size || strspn(p + 1, "abcdefghijklmnopqrstuvwxyz0123456789") < n)
        return 0;
    memcpy(out, p + 1, n);
    out[n] = 0;
    return 1;
}

/* dir/NAME.SUFFIX whole, a NUL after it; NULL, saying so */
static unsigned char *slurp(const char *dir, const char *name, const char *suffix, long *len)
{
    char path[PATH_MAX + 48];
    snprintf(path, sizeof(path), "%s/%s.%s", dir, name, suffix);
    FILE *f = fopen(path, "rb");
    unsigned char *data = NULL;
    if (f) {
        fseek(f, 0, SEEK_END);
        *len = ftell(f);
        fseek(f, 0, SEEK_SET);
        data = calloc(1, (size_t)*len + 1);
        if (data && fread(data, 1, (size_t)*len, f) != (size_t)*len)
            data = NULL;
        fclose(f);
    }
    if (!data)
        say("SMPCHECK no clip %s", path);
    return data;
}

static int64_t now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000LL + ts.tv_nsec / 1000000;
}

/* Play after a pause: "resume" is logged BEFORE the call, so the callback thread's PLAYING cannot
 * land above it in the log; the answer follows as "resumed". */
static void resume_(void *api)
{
    say("%lld resume", (long long)(now_ms() - t0));
    int rc = play(api);
    say("%lld resumed %d", (long long)(now_ms() - t0), rc);
}

static void callback(int type, int64_t num, const char *str, void *data)
{
    (void)data;
    say("%lld cb type=%d num=%lld str=%.300s", (long long)(t0 ? now_ms() - t0 : -1), type,
        (long long)num, str ? str : "");
    if (type == VIDEO_INFO && acb && str)
        acb_video_data(acb, str, NULL);
    if ((type == LOADCOMPLETED || (old_abi && type == LOADCOMPLETED_OLD)) && !loaded) {
        long task;
        loaded = 1;
        if (acb) {
            acb_sink_type(acb, 0 /* main */);
            acb_state(acb, ACB_FOREGROUND, ACB_LOADED, &task);
        }
        if (luna) { /* WebKit's: connect the main sink, the window, then unmute with play */
            luna_call("luna://com.webos.service.videosinkmanager/connect",
                      "{\"context\":\"%s\",\"sinkType\":\"MAIN\"}", luna_ctx);
            luna_call("luna://com.webos.service.tv.display/setDisplayWindow",
                      "{\"context\":\"%s\",\"fullScreen\":true,\"displayOutput\":"
                      "{\"positionX\":0,\"positionY\":0,\"width\":1920,\"height\":1080}}",
                      luna_ctx);
        }
        say("SMPCHECK play %d", play(api));
        if (luna)
            luna_call("luna://com.webos.service.tv.avblock/stopAvMute",
                      "{\"context\":\"%s\",\"muteOwner\":\"%s\"}", luna_ctx,
                      getenv("APPID") ? getenv("APPID") : "com.example.smpcheck");
        if (acb)
            acb_state(acb, ACB_FOREGROUND, ACB_PLAYING, &task);
    }
    if (type == FRAMEREADY && t0 && !ended) {
        if (ready_first < 0)
            ready_first = num;
        else if (num < ready_last)
            ready_back++;
        ready_last = num;
        ready_fed++;
    } else if (type != FRAMEREADY && t0 && !feeding) {
        after++;
    }
}

static void callback_old(int type, long long num, const char *str)
{
    callback(type, num, str, NULL);
}

static void acb_callback(long id, long task, long event, long app, long play_state,
                         const char *reply)
{
    say("acb %ld task %ld event %ld state %ld/%ld %.200s", id, task, event, app, play_state,
        reply ? reply : "");
}

static void luna_call(const char *uri, const char *fmt, ...)
{
    char body[512];
    struct sstr reply;
    va_list ap;
    if (!luna)
        return;
    va_start(ap, fmt);
    vsnprintf(body, sizeof(body), fmt, ap);
    va_end(ap);
    memset(&reply, 0, sizeof(reply));
    string_ctor(&reply); /* a real (empty) COW std::string: the library assigns the reply to it */
    int ok = luna_sync(luna, uri, body, &reply, 5);
    say("SMPCHECK luna %s %d %.200s", uri + 7, ok, reply.p ? reply.p : "");
}

/* The lookups: SYM both ABIs need (tvsuite.smp_needs reads these lines), NSYM the webOS 3+ ones
 * and OSYM the webOS 1 and 2 ones (not fatal here: main picks the ABI by which are all there) */
#define LOOKUP(v, ...)                                                                             \
    do {                                                                                           \
        const char *n_[] = {__VA_ARGS__, NULL};                                                    \
        for (int i_ = 0; n_[i_] && !v; i_++)                                                       \
            *(void **)&v = dlsym(h, n_[i_]);                                                       \
    } while (0)
#define NSYM(v, ...) LOOKUP(v, __VA_ARGS__)
#define OSYM(v, ...) LOOKUP(v, __VA_ARGS__)
#define SYM(v, ...)                                                                                \
    do {                                                                                           \
        LOOKUP(v, __VA_ARGS__);                                                                    \
        if (!v) {                                                                                  \
            const char *n_[] = {__VA_ARGS__, NULL};                                                \
            say("SMPCHECK no symbol %s", n_[0]);                                                   \
            return 1;                                                                              \
        }                                                                                          \
    } while (0)

int main(int argc, char **argv)
{
    char dir[PATH_MAX], path[PATH_MAX + 16];
    ssize_t n = readlink("/proc/self/exe", dir, sizeof(dir) - 1);
    openlog("SMPCHECK", 0, LOG_USER);
    if (n <= 0)
        return 1;
    dir[n] = 0;
    snprintf(path, sizeof(path), "%s/clip.h264", dirname(dir));
    const char *params = argc > 1 ? argv[1] : NULL; /* sam's launch parameters */
    int pausing = 0;
    if (params)
        say("SMPCHECK params %.200s", params);
    FILE *f = fopen(path, "rb");
    if (!f) {
        say("SMPCHECK no clip %s", path);
        return 1;
    }
    fseek(f, 0, SEEK_END);
    long len = ftell(f);
    fseek(f, 0, SEEK_SET);
    unsigned char *clip = malloc(len);
    if (!clip || fread(clip, 1, len, f) != (size_t)len)
        return 1;
    fclose(f);

    /* {"opus":NAME,"head":NAME}: the sound too, as ss4s's player feeds it, NAME.opus's packets
     * (each behind its little-endian u32 length, 20 ms each) with the stream header of head's
     * NAME.head (an OpusHead in base64), to opusInfo.streamHeader */
    char opus_name[32], head_name[32], opus_info[256] = "";
    unsigned char *opus = NULL, *head = NULL;
    long opus_len = 0, head_len = 0;
    int channels = 0;
    static long ustarts[1024];
    int units = 0;
    if (param_word(params, "opus", opus_name, sizeof(opus_name))) {
        if (!param_word(params, "head", head_name, sizeof(head_name)) ||
            !(opus = slurp(dir, opus_name, "opus", &opus_len)) ||
            !(head = slurp(dir, head_name, "head", &head_len)))
            return 1;
        head[strcspn((char *)head, "\r\n")] = 0;
        channels = strstr(opus_name, "51") ? 6 : 2;
        for (long i = 0; i + 4 <= opus_len && units < 1023;) {
            unsigned long n =
                opus[i] | opus[i + 1] << 8 | opus[i + 2] << 16 | (unsigned long)opus[i + 3] << 24;
            if (n > (unsigned long)(opus_len - i - 4))
                break;
            ustarts[units++] = i;
            i += 4 + (long)n;
        }
        snprintf(opus_info, sizeof(opus_info),
                 "\"opusInfo\":{\"channels\":%d,\"sampleRate\":48.0,\"streamHeader\":\"%.160s\"},",
                 channels, (char *)head);
        say("SMPCHECK opus %s, header %s: %d channels, %d units", opus_name, head_name, channels,
            units);
    }

    void *h = dlopen("libplayerAPIs.so.1", RTLD_NOW | RTLD_GLOBAL);
    if (!h) {
        say("SMPCHECK no library: %s", dlerror());
        return 1;
    }
    int (*getctx)(const char *, void **) =
        (int (*)(const char *, void **))dlsym(RTLD_DEFAULT, "PmLogGetContext");
    *(void **)&pmlog = dlsym(RTLD_DEFAULT, "PmLogString_");
    if (!getctx || getctx("smpcheck", &pmctx))
        pmlog = NULL;
    NSYM(ctor, "_ZN17StarfishMediaAPIsC1EPKc");
    SYM(feed, "_ZN17StarfishMediaAPIs4FeedEPKc", "_ZN17StarfishMediaAPIs4FeedB5cxx11EPKc");
    NSYM(load, "_ZN17StarfishMediaAPIs4LoadEPKcPFvixS1_PvES2_");
    OSYM(ctor_old, "_ZN17StarfishMediaAPIsC1EPKc", "_ZN17StarfishMediaAPIsC1Ev");
    OSYM(load_old, "_ZN17StarfishMediaAPIs4LoadEPKcPFvixS1_E");
    old_abi = !(ctor && load);
    if (old_abi && !(ctor_old && load_old)) {
        say("SMPCHECK no symbol %s", ctor ? "Load" : "StarfishMediaAPIs constructor or Load");
        return 1;
    }
    say("SMPCHECK abi %s", old_abi ? "old" : "new");
    SYM(play, "_ZN17StarfishMediaAPIs4PlayEv");
    SYM(eos, "_ZN17StarfishMediaAPIs7pushEOSEv");
    SYM(foreground, "_ZN17StarfishMediaAPIs16notifyForegroundEv");
    SYM(unload, "_ZN17StarfishMediaAPIs6UnloadEv");
    SYM(media_id, "_ZN17StarfishMediaAPIs10getMediaIDEv");
    if (!old_abi) { /* looked up here alone (tvsuite.smp_needs reads SYM lines) */
        *(void **)&pause_ = dlsym(h, "_ZN17StarfishMediaAPIs5PauseEv");
        *(void **)&seek = dlsym(h, "_ZN17StarfishMediaAPIs4SeekEPKc");
        pausing = pause_ && seek && !opus;
        if (!pausing && !opus) /* "SMPCHECK no" ends the step's wait (tv.sh smp) */
            say("SMPCHECK no Pause or Seek");
    }
    const char *appid = getenv("APPID") ? getenv("APPID") : "com.example.smpcheck";
    wlw_open(appid, "SMP Check", 1920, 1080, 1, say);
    sleep(
        1); /* a duration: sam and ACB learn the app is in front, and nothing tells the app when */
    void *a = dlopen("libAcbAPI.so.1", RTLD_NOW | RTLD_GLOBAL);
    if (a) {
        *(void **)&acb_create = dlsym(a, "AcbAPI_create");
        *(void **)&acb_initialize = dlsym(a, "AcbAPI_initialize");
        *(void **)&acb_media_id = dlsym(a, "AcbAPI_setMediaId");
        *(void **)&acb_sink_type = dlsym(a, "AcbAPI_setSinkType");
        *(void **)&acb_state = dlsym(a, "AcbAPI_setState");
        *(void **)&acb_window = dlsym(a, "AcbAPI_setDisplayWindow");
        *(void **)&acb_video_data = dlsym(a, "AcbAPI_setMediaVideoData");
        *(void **)&acb_destroy = dlsym(a, "AcbAPI_destroy");
        if (acb_create && acb_initialize && acb_media_id && acb_sink_type && acb_state &&
            acb_window && acb_video_data && acb_destroy) {
            acb = acb_create();
            if (acb && !acb_initialize(acb, ACB_MSE, appid, acb_callback)) {
                acb_destroy(acb);
                acb = 0;
            }
        }
    }
    say("SMPCHECK acb %ld (%s)", acb, a ? "libAcbAPI" : "no libAcbAPI.so.1");

    api = calloc(1, 8192); /* ss4s's header: 76 + a pointer + 4 KiB of room */
    (old_abi ? ctor_old : ctor)(api, NULL);
    /* as ss4s does before Load: uMediaServer's resource manager serves foreground pipelines */
    say("SMPCHECK foreground %d", foreground(api));
    if (acb)
        acb_media_id(acb, media_id(api));
    char payload[2048], wopt[96] = "";
    if (wlw_window_id[0])
        snprintf(wopt, sizeof(wopt), "\"windowId\":\"%s\",", wlw_window_id);
    if (old_abi) {
        /* WebKit's: no audio, the coded size and rate besides */
        snprintf(payload, sizeof(payload),
                 "{\"args\":[{\"mediaTransportType\":\"BUFFERSTREAM\",\"option\":{"
                 "\"appId\":\"%s\",\"adaptiveStreaming\":{},\"externalStreamingInfo\":{"
                 "\"contents\":{\"codec\":{\"video\":\"H264\"},\"esInfo\":{\"ptsToDecode\":0,"
                 "\"seperatedPTS\":true,\"videoWidth\":1280,\"videoHeight\":720,"
                 "\"videoFpsValue\":%d,\"videoFpsScale\":1},\"format\":\"RAW\"}}}}]}",
                 appid, FPS);
    } else
        snprintf(
            payload, sizeof(payload),
            "{\"args\":[{\"mediaTransportType\":\"BUFFERSTREAM\",\"option\":{\"appId\":\"%s\",%s"
            "\"externalStreamingInfo\":{\"contents\":{\"codec\":{\"video\":\"H264\"%s},%s"
            "\"esInfo\":{\"pauseAtDecodeTime\":true,\"ptsToDecode\":0,\"seperatedPTS\":true},"
            "\"format\":\"RAW\",\"provider\":\"Chrome\"},\"streamQualityInfo\":true,"
            "\"audioSync\":true,\"restartStreaming\":false},"
            "\"transmission\":{\"contentsType\":\"WEBRTC\"},\"needAudio\":false,"
            "\"queryPosition\":false,\"lowDelayMode\":true,"
            "\"adaptiveStreaming\":{\"audioOnly\":false,\"maxWidth\":1280,\"maxHeight\":720,"
            "\"maxFrameRate\":%d}}}]}",
            appid, wopt, opus ? ",\"audio\":\"OPUS\"" : "", opus_info, FPS);
    say("SMPCHECK load %d",
        old_abi ? load_old(api, payload, callback_old) : load(api, payload, callback, NULL));
    if (old_abi && !acb) {
        *(void **)&luna_ctor = dlsym(h, "_ZN3smp17LunaServiceClientC1Ev");
        *(void **)&string_ctor = dlsym(h, "_ZNSsC1Ev");
        *(void **)&luna_sync = dlsym(h, "_ZN3smp17LunaServiceClient8callSyncEPKcS2_PSsi");
        const char *id = media_id(api);
        if (luna_ctor && luna_sync && string_ctor && id) {
            luna = calloc(1, 256);
            luna_ctor(luna);
            say("SMPCHECK luna handle %p", ((void **)luna)[3]);
            if (!((void **)luna)[3])
                luna = NULL;
            snprintf(luna_ctx, sizeof(luna_ctx), "%s", id);
            luna_call("luna://com.webos.service.tv.avblock/startAvMute",
                      "{\"context\":\"%s\",\"muteOwner\":\"%s\"}", luna_ctx, appid);
        }
        say("SMPCHECK luna client %s (media id %s)", luna ? "started" : "missing", id ? id : "?");
    }
    /* webOS 5+: place the exported region: source the coded size, destination the whole screen
     * (as ss4s's StarfishResourcePostLoad: SDL_webOSSetExportedWindow; wl_webos_exported.
     * set_exported_window takes a wl_region pair). */
    wlw_place(1280, 720, 1920, 1080);
    long task;
    if (acb)
        acb_window(acb, 0, 0, 1280, 720, 1 /* full screen */, &task);

    static const unsigned char aud[] = {0, 0, 0, 1, 9};
    static long starts[4096];
    int count = 0;
    for (long i = 0; i + 5 <= len && count < 4095; i++)
        if (!memcmp(clip + i, aud, 5))
            starts[count++] = i;
    starts[count] = len;
    t0 = now_ms();
    feeding = 1;
    /* webOS 3+: from the seek on, fed as fast as taken until Play, then at 30 fps again (due
     * from base: frame at time) */
    int64_t base = t0, resume_at = 0;
    int at = 0, paused_seek = 0, unit = 0, unit_bad = 0;
    for (int i = 0; i < count; i++) {
        if (pausing && !paused_seek && i == PAUSE_AT) {
            char ms[16];
            paused_seek = 1;
            /* "pause"/"seek" are logged BEFORE the call and "paused"/"sought" after it, so the
             * callback thread's PAUSED/SEEKDONE cannot land above the line that marks the call */
            say("%lld pause", (long long)(now_ms() - t0));
            int rc = pause_(api);
            say("%lld paused %d", (long long)(now_ms() - t0), rc);
            snprintf(ms, sizeof(ms), "%d", SEEK_MS);
            say("%lld seek", (long long)(now_ms() - t0));
            rc = seek(api, ms);
            say("%lld sought %d", (long long)(now_ms() - t0), rc);
            resume_at = now_ms() + PAUSE_S * 1000LL;
            i = SEEK_MS * FPS / 1000;
        }
        if (resume_at && now_ms() >= resume_at) {
            resume_(api);
            resume_at = 0;
            base = now_ms();
            at = i;
        }
        int64_t due = base + (i - at) * 1000LL / FPS;
        while (!resume_at && now_ms() < due)
            usleep(2000);
        unsigned long long pts = i * 1000000000ULL / FPS;
        /* the sound up to this picture, a refused packet offered again */
        for (; unit < units && unit * 20000000ULL <= pts; unit++) {
            long n = (unit + 1 < units ? ustarts[unit + 1] : opus_len) - ustarts[unit] - 4;
            snprintf(payload, sizeof(payload),
                     "{\"bufferAddr\":\"%p\",\"bufferSize\":%u,\"pts\":%llu,\"esData\":2}",
                     (void *)(opus + ustarts[unit] + 4), (unsigned)n, unit * 20000000ULL);
            int tries = 0;
            for (; tries < 300; tries++) {
                struct sstr r = feed(api, payload);
                if (r.p && strstr(r.p, "Ok"))
                    break;
                usleep(10000);
            }
            unit_bad += tries == 300;
        }
        snprintf(payload, sizeof(payload),
                 "{\"bufferAddr\":\"%p\",\"bufferSize\":%u,\"pts\":%llu,\"esData\":1}",
                 (void *)(clip + starts[i]), (unsigned)(starts[i + 1] - starts[i]), pts);
        for (int tries = 0;; tries++) {
            struct sstr r = feed(api, payload);
            if (r.p && strstr(r.p, "Ok"))
                break;
            if (resume_at && now_ms() >= resume_at) { /* full while paused: play on */
                resume_(api);
                resume_at = 0;
                base = now_ms();
                at = i;
            }
            feed_bad++;
            if (old_abi && tries >= 300) { /* 3 s of BufferFull or error: the pipeline is stuck */
                feed_gaveup = 1;
                break;
            }
            if (tries % 50 == 0 && !resume_at)
                say("%lld feed %d: %s", (long long)(now_ms() - t0), i, r.p ? r.p : "?");
            usleep(10000);
        }
        if (feed_gaveup) {
            say("SMPCHECK gave up feeding at %d", i);
            break;
        }
        if (i % FPS == 0)
            say("%lld fed %d pts %llu ms", (long long)(now_ms() - t0), i, pts / 1000000);
    }
    if (resume_at) { /* all fed while paused */
        while (now_ms() < resume_at)
            usleep(10000);
        resume_(api);
        sleep((unsigned)((count - SEEK_MS * FPS / 1000) / FPS)); /* it plays what it has */
    }
    int64_t fed_ms = now_ms() - t0;
    feeding = 0;
    if (opus)
        say("SMPCHECK opus units=%d refused=%d", unit, unit_bad);
    say("%lld starving", (long long)fed_ms);
    sleep(3);
    ended = 1;
    say("%lld eos %d", (long long)(now_ms() - t0), eos(api));
    sleep(2);
    if (luna) { /* WebKit's end of a media: blank, disconnect the sink, then unload */
        luna_call("luna://com.webos.service.tv.avblock/startAvMute",
                  "{\"context\":\"%s\",\"muteOwner\":\"%s\"}", luna_ctx, appid);
        luna_call("luna://com.webos.service.videosinkmanager/disconnect", "{\"context\":\"%s\"}",
                  luna_ctx);
    }
    if (acb && old_abi) { /* WebKit's order on webOS 2: the unloaded state, then Unload */
        acb_state(acb, ACB_FOREGROUND, ACB_UNLOADED, &task);
        sleep(1); /* ACB's disconnect and mute calls finish first */
    }
    say("%lld unload %d", (long long)(now_ms() - t0), unload(api));
    if (acb) {
        if (!old_abi)
            acb_state(acb, ACB_FOREGROUND, ACB_UNLOADED, &task);
        acb_destroy(acb);
    }
    /* webOS 5+: destroy the exported region */
    if (wlw_exported) {
        int de = wlw_request(wlw_exported_if, "destroy");
        if (de >= 0)
            wl_proxy_marshal(wlw_exported, de);
        wl_proxy_destroy(wlw_exported);
        wlw_exported = NULL;
    }
    sleep(1);
    say("SMPCHECK frames=%d fed_ms=%lld frameready=%d first=%lld last=%lld backwards=%d "
        "after_feed=%d abi=%s feed_bad=%d gaveup=%d",
        count, (long long)fed_ms, ready_fed, (long long)ready_first, (long long)ready_last,
        ready_back, after, old_abi ? "old" : "new", feed_bad, feed_gaveup);
    return 0;
}
