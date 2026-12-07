// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* egl-kms's video on a bare-metal board (egl-video.h): the host viewer's media and video window
 * modules (host/viewer/core/media*.c, video.c, video-place.h), built in here without SDL
 * (MEDIA_NO_SDL), on the board's media helper (guest/initramfs/board/bin/board-media). egl-kms
 * calls everything but the audio thread with its composite context current and its lock held. */
#define _GNU_SOURCE
#include "egl-video.h"

#include "../../../../host/viewer/core/media-priv.h"
#include "../../../../host/viewer/core/video.h"

#include <dlfcn.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <syslog.h>
#include <unistd.h>

#define LOG(...)                                                                                   \
    do {                                                                                           \
        fprintf(stderr, "[egl-kms] video: " __VA_ARGS__);                                          \
        syslog(LOG_INFO, "egl-kms: video: " __VA_ARGS__);                                          \
    } while (0)

static struct {
    struct media *media;
    struct video video;
    int on, active;
    pthread_t audio;
} V;

/* ---- the video's choice ---- */
/* Whether egl-kms shows the media helper's video: never on virtio-gpu (a VM, whose host viewer
 * does), never with EGL_KMS_VIDEO=0; else when the helper's socket directory exists. */
static int video_choice(const char *driver, const char *env, int have_dir)
{
    if (driver && !strcmp(driver, "virtio_gpu"))
        return 0;
    if (env && *env)
        return strcmp(env, "0") != 0 && have_dir;
    return have_dir;
}

/* 48 kHz float stereo frames to signed 16-bit, clipped */
static void to_s16(const float *in, short *out, int samples)
{
    for (int i = 0; i < samples; i++) {
        float v = in[i] * 32767.0f;
        out[i] = (short)(v > 32767.0f    ? 32767
                         : v < -32768.0f ? -32768
                                         : (int)(v < 0 ? v - 0.5f : v + 0.5f));
    }
}
/* ---- end of the video's choice ---- */

int ev_wanted(const char *driver)
{
    struct stat st;
    return video_choice(driver, getenv("EGL_KMS_VIDEO"), !stat(EV_DIR, &st) && S_ISDIR(st.st_mode));
}

/* ---- the media audio: into webOS's own ALSA (EGL_KMS_AUDIO, default "default": the firmware's
 * asound.conf sends it to PulseAudio, the one opener of the board's HDMI PCM), its pace and delay
 * the device's; without libasound, consumed by the clock as media.c's clock thread does ---- */
typedef struct _snd_pcm snd_pcm_t;
static struct {
    int (*open)(snd_pcm_t **, const char *, int, int);
    int (*set_params)(snd_pcm_t *, int, int, unsigned, unsigned, int, unsigned);
    long (*writei)(snd_pcm_t *, const void *, unsigned long);
    int (*delay)(snd_pcm_t *, long *);
    int (*recover)(snd_pcm_t *, int, int);
    int (*close)(snd_pcm_t *);
    const char *(*strerror)(int);
} A;
#define BLOCK 480 /* 10 ms */

static int alsa_load(void)
{
    void *h = dlopen("libasound.so.2", RTLD_NOW | RTLD_LOCAL);
    if (!h)
        return -1;
    A.open = (__typeof__(A.open))dlsym(h, "snd_pcm_open");
    A.set_params = (__typeof__(A.set_params))dlsym(h, "snd_pcm_set_params");
    A.writei = (__typeof__(A.writei))dlsym(h, "snd_pcm_writei");
    A.delay = (__typeof__(A.delay))dlsym(h, "snd_pcm_delay");
    A.recover = (__typeof__(A.recover))dlsym(h, "snd_pcm_recover");
    A.close = (__typeof__(A.close))dlsym(h, "snd_pcm_close");
    A.strerror = (__typeof__(A.strerror))dlsym(h, "snd_strerror");
    return A.open && A.set_params && A.writei && A.delay && A.recover && A.close && A.strerror ? 0
                                                                                               : -1;
}

/* an audio session open on any port */
static int audio_open(struct media *m)
{
    int any = 0;
    for (int n = 0; n < WEBOS_MEDIA_PORTS && !any; n++) {
        struct stream *s = &m->streams[n];
        pthread_mutex_lock(&s->lock);
        any = s->open && s->info.kind == WEBOS_MEDIA_AUDIO;
        pthread_mutex_unlock(&s->lock);
    }
    return any;
}

static void *audio_thread(void *arg)
{
    struct media *m = arg;
    const char *name = getenv("EGL_KMS_AUDIO") ? getenv("EGL_KMS_AUDIO") : "default";
    int alsa = alsa_load() == 0;
    snd_pcm_t *pcm = NULL;
    float f[2 * BLOCK];
    short s16[2 * BLOCK];
    int64_t idle_since = 0, next = mono_ns();
    LOG("media audio to %s%s\n",
        alsa ? "ALSA " : "nowhere (no libasound.so.2): ", alsa ? name : "consumed by the clock");
    for (;;) {
        int64_t now = mono_ns();
        if (!audio_open(m)) {
            /* nothing playing: the device goes after 2 s, so PulseAudio may suspend its sink */
            if (pcm && idle_since && now - idle_since > 2000000000ll) {
                A.close(pcm);
                pcm = NULL;
                LOG("media audio: %s closed\n", name);
            }
            if (!idle_since)
                idle_since = now;
            usleep(20000);
            next = mono_ns();
            continue;
        }
        idle_since = 0;
        if (alsa && !pcm) {
            int r = A.open(&pcm, name, 0 /* playback */, 0);
            if (r >= 0)
                r = A.set_params(pcm, 2 /* S16_LE */, 3 /* RW interleaved */, 2, OUT_RATE, 1,
                                 60000);
            if (r < 0) {
                LOG("media audio: %s: %s; consumed by the clock\n", name, A.strerror(r));
                if (pcm)
                    A.close(pcm);
                pcm = NULL;
                alsa = 0;
            } else
                LOG("media audio: %s open, 48 kHz s16 stereo\n", name);
        }
        if (!pcm) {
            media_fill(m, f, BLOCK, next);
            next += 10000000;
            int64_t wait = next - mono_ns();
            if (wait > 0)
                usleep((useconds_t)(wait / 1000));
            continue;
        }
        long delay = 0;
        if (A.delay(pcm, &delay) < 0 || delay < 0)
            delay = 0;
        /* what is written now is heard after the frames still queued */
        media_fill(m, f, BLOCK, now + (int64_t)delay * 1000000000 / OUT_RATE);
        to_s16(f, s16, 2 * BLOCK);
        long w = A.writei(pcm, s16, BLOCK);
        if (w < 0 && A.recover(pcm, (int)w, 1) < 0) {
            LOG("media audio: %s: %s; reopening\n", name, A.strerror((int)w));
            A.close(pcm);
            pcm = NULL;
            usleep(100000);
        }
    }
    return NULL;
}

int ev_gl_init(void)
{
    if (V.on)
        return 0;
    /* The compositor's stderr is /dev/null, which would lose the media modules' reports
     * (pictures shown and dropped, audio slip): those go to EV_DIR/viewer.log, seen from the
     * board's own shell as well. */
    struct stat err, null;
    if (fstat(2, &err) == 0 && stat("/dev/null", &null) == 0 && S_ISCHR(err.st_mode) &&
        err.st_rdev == null.st_rdev) {
        int fd = open(EV_DIR "/viewer.log", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
        if (fd >= 0) {
            dup2(fd, 2);
            close(fd);
            setvbuf(stderr, NULL, _IOLBF, 0);
        }
    }
    struct media_config cfg = {
        .prefix = EV_DIR "/media",
        .audio_latency_ms = 0,
        .hwdec = getenv("EGL_KMS_HWDEC"),
        .volume = 1.0,
        .external_clock = 1,
    };
    V.media = media_open(&cfg);
    if (!V.media)
        return -1;
    video_init(&V.video, EV_DIR "/video.sock");
    V.video.media = V.media;
    V.on = 1;
    if (pthread_create(&V.audio, NULL, audio_thread, V.media) == 0)
        pthread_detach(V.audio);
    LOG("the media helper's pictures from %s, drawn under the OSD\n", EV_DIR);
    return 0;
}

static int shown(const struct webos_video_context *c)
{
    return c->connected && c->has_rect && !c->av_mute && c->w && c->h;
}

int ev_update(void)
{
    if (!V.on)
        return 0;
    int changed = video_poll(&V.video);
    changed |= media_update(V.media);
    int active = 0;
    for (unsigned i = 0; i < V.video.table.count; i++)
        active |= shown(&V.video.table.contexts[i]);
    if (active != V.active)
        changed = 1;
    V.active = active;
    return changed;
}

int ev_active(void)
{
    return V.on && V.active;
}

void ev_draw(int w, int h)
{
    if (!V.on)
        return;
    video_draw(&V.video, (struct rect){0, 0, w, h});
    glViewport(0, 0, w, h);
}
