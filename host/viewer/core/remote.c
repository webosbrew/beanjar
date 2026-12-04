// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#define _GNU_SOURCE
/* A VM on another host as the viewer's source (remote.h). */
#include "remote.h"
#include "remote-proto.h"
#include "sdl-audio.h"

#include <EGL/egl.h>
#include <errno.h>
#include <glib-unix.h>
#include <glib.h>
#include <libavcodec/avcodec.h>
#include <libavutil/hwcontext.h>
#include <libavutil/pixdesc.h>
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#ifndef GL_PIXEL_UNPACK_BUFFER
#define GL_PIXEL_UNPACK_BUFFER 0x88EC
#endif
#ifndef GL_MAP_WRITE_BIT
#define GL_MAP_WRITE_BIT 0x0002
#endif
#ifndef GL_MAP_INVALIDATE_BUFFER_BIT
#define GL_MAP_INVALIDATE_BUFFER_BIT 0x0008
#endif
#ifndef GL_STREAM_DRAW
#define GL_STREAM_DRAW 0x88E0
#endif

#define REPLAY_MAX    600     /* units kept since the last keyframe, for a decoder fallback */
#define SAMPLES       100000  /* latency samples kept */
#define AUDIO_START   40      /* ms queued before playing */
#define AUDIO_MAX     200     /* ms queued past which packets are dropped */
#define PROBE_BOX     12      /* half the side of the probe's luma boxes, stream pixels */
#define PROBE_CHANGE  6.0     /* a box's mean luma moved this much: the cursor came or went */
#define PROBE_TIMEOUT 2000000 /* us without a change: the probe is given up */
#define ECHO_MS       1000    /* remote pipe's echo, the link's measure (remote_counter) */
#define LATE_US       50000   /* a picture drawn this long after its unit arrived is late */

struct samples {
    float *v;
    size_t n;
};

struct remote {
    struct remote_config cfg;
    volatile int quit;
    /* picture: the video thread's */
    pthread_t video_thread;
    int video_started;
    struct bjvi hdr;
    AVCodecContext *ctx;
    AVBufferRef *hw_device;
    enum AVPixelFormat hw_fmt;
    char hw_name[24];
    volatile int hw_failed;
    AVPacket *replay[REPLAY_MAX];
    int nreplay;
    /* shared (lock) */
    pthread_mutex_t lock;
    AVFrame *ready;
    gint64 ready_recv, ready_decoded;
    gint64 ready_probe; /* the probe's change is in this picture: when that probe was sent */
    char *ended;
    unsigned long long units, keyframes, bytes, decoded, replaced, errors, fallbacks;
    /* main thread: the picture drawn into the texture and not drawn on screen yet */
    int pending;
    gint64 pending_recv, pending_decoded;
    gint64 pending_probe;
    unsigned long long shown, late;
    gint64 first_shown, last_shown;
    gint64 pending_uploaded;
    struct samples to_screen, to_decoded, to_uploaded;
    /* GL */
    GLuint program, fbo, planes[3], pbo;
    GLint u_planes, u_sy, u_sc, u_matrix, u_offset;
    GLuint tex;
    int tex_w, tex_h;
    size_t pbo_size;
    void *(*map_range)(GLenum, GLintptr, GLsizeiptr, GLbitfield);
    GLboolean (*unmap_buffer)(GLenum);
    int warned_format;
    /* sound: the audio thread's */
    pthread_t audio_thread;
    int audio_started;
    struct bjau ahdr;
    unsigned long long audio_packets, audio_skips, underruns, audio_errors;
    /* keys: RFB */
    struct rfbc rfb;
    guint rfb_watch;
    unsigned char held[256];
    unsigned keys_sent, keys_early;
    /* remote pipe */
    guint input_watch;
    char said[512];
    size_t said_len;
    int rotation;
    int ir_held; /* -1: none */
    unsigned buttons;
    int motion, mx, my, sent_x, sent_y;
    unsigned touches;
    int touch_at[10][2];
    unsigned lines, line_errors, pipe_errors, pointer_events;
    int turned; /* the picture is shown turned: the pointer through remote pipe */
    /* the latency probe (option remote-probe): the main loop moves the pointer through RFB
     * between two points, and the video thread watches the luma there in each decoded picture */
    guint probe_timer;
    int probe_target;  /* 0 or 1: where the pointer was sent last */
    gint64 probe_sent; /* 0: no probe outstanding (lock) */
    /* remote pipe's echo, every ECHO_MS: a line it cannot do ("probe") and its "error:" answer,
     * the round trip of the ssh that carries every pipe (the status bar's link field) */
    guint echo_timer;
    int input_ready;  /* remote pipe said "ready": echoes from then on, not its start's wait */
    gint64 echo_sent; /* 0: no echo outstanding */
    gint64 echo_at;   /* the last answer's time, else the open's */
    gint64 echo_last; /* the last answer's round trip, us */
    unsigned long long echoes;
    double probe_base[2]; /* the boxes' luma when the probe was sent */
    double probe_last[2];
    struct samples probe_rtt, probe_decoded, echo_rtt;
    unsigned probes, probe_timeouts;
};

static void sample(struct samples *s, double ms)
{
    if (!s->v)
        s->v = g_new(float, SAMPLES);
    if (s->n < SAMPLES)
        s->v[s->n++] = (float)ms;
}
static int cmp(const void *a, const void *b)
{
    float x = *(const float *)a, y = *(const float *)b;
    return (x > y) - (x < y);
}
static void stats(const char *what, struct samples *s)
{
    if (!s->n)
        return;
    qsort(s->v, s->n, sizeof *s->v, cmp);
    fprintf(stderr, "remote: %s ms median=%.2f p5=%.2f p95=%.2f min=%.2f max=%.2f n=%zu\n", what,
            s->v[s->n / 2], s->v[s->n * 5 / 100], s->v[s->n * 95 / 100], s->v[0], s->v[s->n - 1],
            s->n);
}

/* ---- I/O ---- */

static int read_full(int fd, void *buf, size_t n)
{
    unsigned char *b = buf;
    while (n) {
        ssize_t k = read(fd, b, n);
        if (k < 0 && errno == EINTR)
            continue;
        if (k <= 0)
            return -1;
        b += k;
        n -= (size_t)k;
    }
    return 0;
}
static int write_full(int fd, const void *buf, size_t n)
{
    const unsigned char *b = buf;
    while (n) {
        ssize_t k = send(fd, b, n, MSG_NOSIGNAL);
        if (k < 0 && errno == ENOTSOCK)
            k = write(fd, b, n);
        if (k < 0 && errno == EINTR)
            continue;
        if (k <= 0)
            return -1;
        b += k;
        n -= (size_t)k;
    }
    return 0;
}

static void end(struct remote *r, const char *why)
{
    pthread_mutex_lock(&r->lock);
    if (!r->ended)
        r->ended = g_strdup(why);
    pthread_mutex_unlock(&r->lock);
    if (r->cfg.wake)
        r->cfg.wake(r->cfg.data);
}

/* ---- picture ---- */

static enum AVPixelFormat get_format(AVCodecContext *ctx, const enum AVPixelFormat *fmts)
{
    struct remote *r = ctx->opaque;
    for (const enum AVPixelFormat *p = fmts; *p != AV_PIX_FMT_NONE; p++)
        if (*p == r->hw_fmt)
            return *p;
    for (const enum AVPixelFormat *p = fmts; *p != AV_PIX_FMT_NONE; p++) {
        const AVPixFmtDescriptor *d = av_pix_fmt_desc_get(*p);
        if (d && !(d->flags & AV_PIX_FMT_FLAG_HWACCEL)) {
            if (r->hw_fmt != AV_PIX_FMT_NONE)
                r->hw_failed = 1;
            return *p;
        }
    }
    return AV_PIX_FMT_NONE;
}

static void decoder_close(struct remote *r)
{
    avcodec_free_context(&r->ctx);
    av_buffer_unref(&r->hw_device);
    r->hw_fmt = AV_PIX_FMT_NONE;
}

/* hw: try the hardware decoders (hwdec) first. 0 on success. */
static int decoder_open(struct remote *r, int hw)
{
    const AVCodec *codec = avcodec_find_decoder(AV_CODEC_ID_H264);
    if (!codec)
        return -1;
    r->ctx = avcodec_alloc_context3(codec);
    if (!r->ctx)
        return -1;
    r->ctx->opaque = r;
    r->ctx->flags |= AV_CODEC_FLAG_LOW_DELAY;
    r->hw_fmt = AV_PIX_FMT_NONE;
    snprintf(r->hw_name, sizeof r->hw_name, "software");
    const char *want = r->cfg.hwdec ? r->cfg.hwdec : "auto";
    if (hw && strcmp(want, "none")) {
        enum AVHWDeviceType only =
            strcmp(want, "auto") ? av_hwdevice_find_type_by_name(want) : AV_HWDEVICE_TYPE_NONE;
        for (int i = 0;; i++) {
            const AVCodecHWConfig *c = avcodec_get_hw_config(codec, i);
            if (!c)
                break;
            if (!(c->methods & AV_CODEC_HW_CONFIG_METHOD_HW_DEVICE_CTX) ||
                (only != AV_HWDEVICE_TYPE_NONE && c->device_type != only))
                continue;
            if (av_hwdevice_ctx_create(&r->hw_device, c->device_type, NULL, NULL, 0) < 0)
                continue;
            r->ctx->hw_device_ctx = av_buffer_ref(r->hw_device);
            r->hw_fmt = c->pix_fmt;
            r->ctx->get_format = get_format;
            snprintf(r->hw_name, sizeof r->hw_name, "%s",
                     av_hwdevice_get_type_name(c->device_type));
            break;
        }
    }
    if (r->hw_fmt == AV_PIX_FMT_NONE) {
        /* software: slices on threads (x264's sliced threads make several), no frame delay */
        r->ctx->thread_type = FF_THREAD_SLICE;
        r->ctx->thread_count = 0;
    }
    r->hw_failed = 0;
    if (avcodec_open2(r->ctx, codec, NULL) < 0) {
        decoder_close(r);
        return hw ? decoder_open(r, 0) : -1;
    }
    fprintf(stderr, "remote: H.264 %ux%u from %s, decoded by %s\n", r->hdr.width, r->hdr.height,
            r->hdr.encoder, r->hw_name);
    return 0;
}

static double box_luma(const AVFrame *f, int cx, int cy)
{
    if (!f->data[0])
        return 0;
    int x0 = cx - PROBE_BOX, y0 = cy - PROBE_BOX;
    if (x0 < 0)
        x0 = 0;
    if (y0 < 0)
        y0 = 0;
    int x1 = MIN(cx + PROBE_BOX, f->width), y1 = MIN(cy + PROBE_BOX, f->height);
    double sum = 0;
    int n = 0;
    for (int y = y0; y < y1; y++)
        for (int x = x0; x < x1; x++, n++)
            sum += f->data[0][(size_t)y * f->linesize[0] + x];
    return n ? sum / n : 0;
}

/* The probe's points: a quarter and three quarters across, halfway down. */
static void probe_point(const struct remote *r, int which, int *x, int *y)
{
    *x = (int)r->hdr.width * (which ? 3 : 1) / 4;
    *y = (int)r->hdr.height / 2;
}

/* A decoded picture (system memory) for the main loop: the newest replaces one not taken. */
static void deliver(struct remote *r, AVFrame *f, gint64 recv)
{
    double luma[2] = {0, 0};
    if (r->cfg.probe_ms > 0)
        for (int i = 0; i < 2; i++) {
            int x, y;
            probe_point(r, i, &x, &y);
            luma[i] = box_luma(f, x, y);
        }
    gint64 now = g_get_monotonic_time(), hit = 0;
    pthread_mutex_lock(&r->lock);
    if (r->cfg.probe_ms > 0) {
        r->probe_last[0] = luma[0];
        r->probe_last[1] = luma[1];
        int t = r->probe_target;
        if (r->probe_sent && fabs(luma[t] - r->probe_base[t]) > PROBE_CHANGE) {
            hit = r->probe_sent;
            r->probe_sent = 0; /* found: timed at the picture's draw */
            sample(&r->probe_decoded, (now - hit) / 1000.0);
        }
    }
    if (r->ready) {
        av_frame_free(&r->ready);
        r->replaced++;
        if (!hit)
            hit = r->ready_probe; /* the change stays with the picture that replaced it */
    }
    r->ready = f;
    r->ready_recv = recv;
    r->ready_decoded = now;
    r->ready_probe = hit;
    r->decoded++;
    pthread_mutex_unlock(&r->lock);
    if (r->cfg.wake)
        r->cfg.wake(r->cfg.data);
}

static void replay_clear(struct remote *r)
{
    for (int i = 0; i < r->nreplay; i++)
        av_packet_free(&r->replay[i]);
    r->nreplay = 0;
}

/* One unit to the decoder and what comes out to the main loop; -1 on a decoder error. */
static int decode(struct remote *r, AVPacket *pkt, gint64 recv)
{
    int e = avcodec_send_packet(r->ctx, pkt);
    if (e < 0 && e != AVERROR(EAGAIN))
        return -1;
    for (;;) {
        AVFrame *f = av_frame_alloc();
        e = avcodec_receive_frame(r->ctx, f);
        if (e < 0) {
            av_frame_free(&f);
            return e == AVERROR(EAGAIN) || e == AVERROR_EOF ? 0 : -1;
        }
        if (f->format == r->hw_fmt) {
            AVFrame *sw = av_frame_alloc();
            if (av_hwframe_transfer_data(sw, f, 0) < 0) {
                av_frame_free(&sw);
                av_frame_free(&f);
                return -1;
            }
            av_frame_copy_props(sw, f);
            av_frame_free(&f);
            f = sw;
        }
        deliver(r, f, recv);
    }
}

static void *video_thread(void *arg)
{
    struct remote *r = arg;
    unsigned char head[BJVI_HEADER];
    if (read_full(r->cfg.video_fd, head, sizeof head) < 0) {
        end(r, "the video stream ended before its header (beanjar-vnc has no video socket?)");
        return NULL;
    }
    if (bjvi_parse(head, sizeof head, &r->hdr) != 1 || r->hdr.codec != BJVI_H264) {
        end(r, "the video socket sent no H.264 stream header");
        return NULL;
    }
    fprintf(stderr, "remote: video %ux%u at most %u fps, %u kbit/s, encoder %s\n", r->hdr.width,
            r->hdr.height, r->hdr.fps, r->hdr.bitrate, r->hdr.encoder);
    if (decoder_open(r, 1) < 0) {
        end(r, "no H.264 decoder");
        return NULL;
    }
    while (!r->quit) {
        unsigned char uh[BJVI_UNIT];
        struct bjvi_unit u;
        if (read_full(r->cfg.video_fd, uh, sizeof uh) < 0) {
            end(r, "the video stream ended (beanjar-vnc stopped, or the connection to the host)");
            break;
        }
        if (bjvi_unit_parse(uh, sizeof uh, &u) != 1) {
            end(r, "a broken video stream");
            break;
        }
        AVPacket *pkt = av_packet_alloc();
        if (av_new_packet(pkt, (int)u.length) < 0 ||
            read_full(r->cfg.video_fd, pkt->data, u.length) < 0) {
            av_packet_free(&pkt);
            end(r, "the video stream ended within a unit");
            break;
        }
        gint64 recv = g_get_monotonic_time();
        pkt->pts = (int64_t)u.timestamp;
        if (u.flags & BJVI_KEY)
            pkt->flags |= AV_PKT_FLAG_KEY;
        pthread_mutex_lock(&r->lock);
        r->units++;
        r->bytes += u.length;
        r->keyframes += !!(u.flags & BJVI_KEY);
        pthread_mutex_unlock(&r->lock);
        if (u.flags & BJVI_KEY)
            replay_clear(r);
        if (r->nreplay < REPLAY_MAX)
            r->replay[r->nreplay++] = av_packet_clone(pkt);
        int failed = decode(r, pkt, recv) < 0;
        av_packet_free(&pkt);
        if (failed)
            r->errors++;
        if ((failed || r->hw_failed) && r->hw_fmt != AV_PIX_FMT_NONE) {
            /* the hardware decoder failed: software from the last keyframe on */
            fprintf(stderr, "remote: the %s decoder failed: decoding in software\n", r->hw_name);
            r->fallbacks++;
            decoder_close(r);
            if (decoder_open(r, 0) < 0) {
                end(r, "no H.264 decoder");
                break;
            }
            for (int i = 0; i < r->nreplay; i++)
                decode(r, r->replay[i], recv);
        }
    }
    replay_clear(r);
    return NULL;
}

static const char VS[] =
    "attribute vec2 pos; varying vec2 uv;"
    "void main(){gl_Position=vec4(pos,0.,1.); uv=vec2((pos.x+1.)*.5,(1.-pos.y)*.5);}";
static const char FS[] =
    "precision mediump float; varying vec2 uv; uniform sampler2D ty, tu, tv; uniform int planes;"
    "uniform vec2 sy, sc; uniform mat3 matrix; uniform vec3 offset;"
    "void main(){ vec3 c; c.x=texture2D(ty,uv*sy).r;"
    " if(planes==2){ vec4 t=texture2D(tu,uv*sc); c.yz=vec2(t.r,t.a);} else "
    "{c.y=texture2D(tu,uv*sc).r; c.z=texture2D(tv,uv*sc).r;}"
    " gl_FragColor=vec4(clamp(matrix*(c-offset),0.,1.),1.);}";

static GLuint compile(GLenum type, const char *src)
{
    GLuint o = glCreateShader(type);
    glShaderSource(o, 1, &src, NULL);
    glCompileShader(o);
    GLint ok;
    glGetShaderiv(o, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[512];
        glGetShaderInfoLog(o, sizeof log, NULL, log);
        fprintf(stderr, "remote shader: %s\n", log);
    }
    return o;
}

static void gl_init(struct remote *r)
{
    GLuint vs = compile(GL_VERTEX_SHADER, VS), fs = compile(GL_FRAGMENT_SHADER, FS);
    r->program = glCreateProgram();
    glAttachShader(r->program, vs);
    glAttachShader(r->program, fs);
    glBindAttribLocation(r->program, 0, "pos");
    glLinkProgram(r->program);
    glDeleteShader(vs);
    glDeleteShader(fs);
    glUseProgram(r->program);
    glUniform1i(glGetUniformLocation(r->program, "ty"), 0);
    glUniform1i(glGetUniformLocation(r->program, "tu"), 1);
    glUniform1i(glGetUniformLocation(r->program, "tv"), 2);
    r->u_planes = glGetUniformLocation(r->program, "planes");
    r->u_sy = glGetUniformLocation(r->program, "sy");
    r->u_sc = glGetUniformLocation(r->program, "sc");
    r->u_matrix = glGetUniformLocation(r->program, "matrix");
    r->u_offset = glGetUniformLocation(r->program, "offset");
    glGenTextures(3, r->planes);
    glGenFramebuffers(1, &r->fbo);
    /* Mesa's d3d12 (WSL) takes long for uploads from client memory, little from a mapped pixel
     * unpack buffer (core.c's tex_upload, docs/dev/architecture/vnc.md "GL") */
    const char *renderer = (const char *)glGetString(GL_RENDERER);
    if (renderer && !strncmp(renderer, "D3D12", 5)) {
        r->map_range = (void *(*)(GLenum, GLintptr, GLsizeiptr, GLbitfield))eglGetProcAddress(
            "glMapBufferRange");
        r->unmap_buffer = (GLboolean(*)(GLenum))eglGetProcAddress("glUnmapBuffer");
        if (r->map_range && r->unmap_buffer)
            glGenBuffers(1, &r->pbo);
    }
}

/* The YUV to RGB matrix of the picture's colour space and range (media.c's matrix_for): BT.709
 * where it says so, else BT.601; full range for the JPEG range (the RK3399's encoder). */
static void matrix_for(const AVFrame *f, GLfloat mat[9], GLfloat off[3])
{
    int full = f->color_range == AVCOL_RANGE_JPEG || f->format == AV_PIX_FMT_YUVJ420P;
    int bt709 = f->colorspace == AVCOL_SPC_BT709;
    double kr = bt709 ? 0.2126 : 0.299, kb = bt709 ? 0.0722 : 0.114, kg = 1 - kr - kb;
    double ys = full ? 1 : 255.0 / 219, cs = full ? 1 : 255.0 / 224;
    GLfloat m[9] = {
        (GLfloat)ys,
        (GLfloat)ys,
        (GLfloat)ys,
        0,
        (GLfloat)(-cs * (2 - 2 * kb) * kb / kg),
        (GLfloat)(cs * (2 - 2 * kb)),
        (GLfloat)(cs * (2 - 2 * kr)),
        (GLfloat)(-cs * (2 - 2 * kr) * kr / kg),
        0,
    };
    memcpy(mat, m, sizeof m);
    off[0] = full ? 0 : 16 / 255.0f;
    off[1] = off[2] = 128 / 255.0f;
}

static void plane(GLuint tex, int unit, GLenum format, int w, int h, const void *data)
{
    glActiveTexture(GL_TEXTURE0 + unit);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, format, w, h, 0, format, GL_UNSIGNED_BYTE, data);
}

/* The planes' bytes as they are uploaded: through the pixel unpack buffer where there is one
 * (each plane's pointer then an offset in it), else from the frame. */
static int stage(struct remote *r, const AVFrame *f, int nplanes, const int rows[3],
                 const void *src[3])
{
    for (int i = 0; i < nplanes; i++)
        src[i] = f->data[i];
    if (!r->pbo)
        return 0;
    size_t size = 0, at[3];
    for (int i = 0; i < nplanes; i++) {
        at[i] = size;
        size += (size_t)f->linesize[i] * rows[i];
    }
    glBindBuffer(GL_PIXEL_UNPACK_BUFFER, r->pbo);
    if (r->pbo_size < size) {
        glBufferData(GL_PIXEL_UNPACK_BUFFER, (GLsizeiptr)size, NULL, GL_STREAM_DRAW);
        r->pbo_size = size;
    }
    unsigned char *mapped = r->map_range(GL_PIXEL_UNPACK_BUFFER, 0, (GLsizeiptr)size,
                                         GL_MAP_WRITE_BIT | GL_MAP_INVALIDATE_BUFFER_BIT);
    if (!mapped) {
        glBindBuffer(GL_PIXEL_UNPACK_BUFFER, 0);
        return 0;
    }
    for (int i = 0; i < nplanes; i++) {
        memcpy(mapped + at[i], f->data[i], (size_t)f->linesize[i] * rows[i]);
        src[i] = (const void *)(uintptr_t)at[i];
    }
    r->unmap_buffer(GL_PIXEL_UNPACK_BUFFER);
    return 1;
}

int remote_picture(struct remote *r, GLuint tex, int *width, int *height)
{
    pthread_mutex_lock(&r->lock);
    AVFrame *f = r->ready;
    r->ready = NULL;
    gint64 recv = r->ready_recv, decoded = r->ready_decoded;
    gint64 probe = r->ready_probe;
    pthread_mutex_unlock(&r->lock);
    if (!f)
        return 0;
    int nv12 = f->format == AV_PIX_FMT_NV12;
    if (!nv12 && f->format != AV_PIX_FMT_YUV420P && f->format != AV_PIX_FMT_YUVJ420P) {
        if (!r->warned_format++)
            fprintf(stderr, "remote: pictures in %s cannot be shown\n",
                    av_get_pix_fmt_name(f->format));
        av_frame_free(&f);
        return 0;
    }
    if (!r->program)
        gl_init(r);
    int w = f->width, h = f->height, ch = (h + 1) / 2, cw = (w + 1) / 2;
    GLint previous;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &previous);
    if (r->tex != tex || r->tex_w != w || r->tex_h != h) {
        glBindTexture(GL_TEXTURE_2D, tex);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
        glBindFramebuffer(GL_FRAMEBUFFER, r->fbo);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
        if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
            fprintf(stderr, "remote: the picture's framebuffer is incomplete\n");
            glBindFramebuffer(GL_FRAMEBUFFER, previous);
            av_frame_free(&f);
            return 0;
        }
        r->tex = tex;
        r->tex_w = w;
        r->tex_h = h;
    }
    int rows[3] = {h, ch, ch};
    const void *src[3];
    int pbo = stage(r, f, nv12 ? 2 : 3, rows, src);
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    plane(r->planes[0], 0, GL_LUMINANCE, f->linesize[0], h, src[0]);
    if (nv12)
        plane(r->planes[1], 1, GL_LUMINANCE_ALPHA, f->linesize[1] / 2, ch, src[1]);
    else {
        plane(r->planes[1], 1, GL_LUMINANCE, f->linesize[1], ch, src[1]);
        plane(r->planes[2], 2, GL_LUMINANCE, f->linesize[2], ch, src[2]);
    }
    glPixelStorei(GL_UNPACK_ALIGNMENT, 4);
    if (pbo)
        glBindBuffer(GL_PIXEL_UNPACK_BUFFER, 0);
    GLfloat mat[9], off[3];
    matrix_for(f, mat, off);
    glBindFramebuffer(GL_FRAMEBUFFER, r->fbo);
    glViewport(0, 0, w, h);
    glDisable(GL_BLEND);
    glDisable(GL_SCISSOR_TEST);
    glUseProgram(r->program);
    glUniform1i(r->u_planes, nv12 ? 2 : 3);
    glUniform2f(r->u_sy, (GLfloat)w / f->linesize[0], 1);
    glUniform2f(r->u_sc, (GLfloat)cw / (nv12 ? f->linesize[1] / 2 : f->linesize[1]), 1);
    glUniformMatrix3fv(r->u_matrix, 1, GL_FALSE, mat);
    glUniform3fv(r->u_offset, 1, off);
    static const GLfloat xy[] = {-1, -1, 1, -1, -1, 1, 1, 1};
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, xy);
    glEnableVertexAttribArray(0);
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    glActiveTexture(GL_TEXTURE0);
    glBindFramebuffer(GL_FRAMEBUFFER, previous);
    av_frame_free(&f);
    r->pending = 1;
    r->pending_recv = recv;
    r->pending_decoded = decoded;
    r->pending_uploaded = g_get_monotonic_time();
    if (probe)
        r->pending_probe = probe;
    *width = w;
    *height = h;
    return 1;
}

void remote_drawn(struct remote *r, long long now)
{
    if (!r->pending)
        return;
    r->pending = 0;
    r->shown++;
    if (!r->first_shown)
        r->first_shown = now;
    r->last_shown = now;
    sample(&r->to_screen, (now - r->pending_recv) / 1000.0);
    if (now - r->pending_recv > LATE_US)
        r->late++;
    sample(&r->to_decoded, (r->pending_decoded - r->pending_recv) / 1000.0);
    sample(&r->to_uploaded, (r->pending_uploaded - r->pending_recv) / 1000.0);
    if (r->pending_probe) {
        sample(&r->probe_rtt, (now - r->pending_probe) / 1000.0);
        r->pending_probe = 0;
    }
}

const char *remote_ended(struct remote *r)
{
    pthread_mutex_lock(&r->lock);
    const char *why = r->ended;
    pthread_mutex_unlock(&r->lock);
    return why;
}

int remote_rotation(struct remote *r)
{
    return r->rotation;
}

/* ---- sound ---- */

static SDL_AudioDeviceID audio_device(SDL_AudioFormat format)
{
    if (sdl_audio_init() < 0) {
        fprintf(stderr, "remote: no sound: %s\n", SDL_GetError());
        return 0;
    }
    SDL_AudioSpec want = {.freq = 48000, .format = format, .channels = 2, .samples = 240};
    SDL_AudioSpec have;
    SDL_AudioDeviceID dev = sdl_audio_open(&want, &have);
    if (!dev)
        fprintf(stderr, "remote: no sound: %s\n", SDL_GetError());
    return dev;
}

/* One block of samples to the device, which plays from AUDIO_START ms queued; past AUDIO_MAX the
 * block is dropped, so the delay never grows. bytes_ms: bytes of 1 ms. */
static void play(struct remote *r, SDL_AudioDeviceID dev, int *playing, const void *b, size_t n,
                 size_t bytes_ms)
{
    Uint32 queued = SDL_GetQueuedAudioSize(dev);
    if (*playing && !queued) {
        r->underruns++;
        SDL_PauseAudioDevice(dev, 1);
        *playing = 0;
    }
    if (queued > AUDIO_MAX * bytes_ms) {
        r->audio_skips++;
        return;
    }
    SDL_QueueAudio(dev, b, (Uint32)n);
    if (!*playing && queued + n >= AUDIO_START * bytes_ms) {
        SDL_PauseAudioDevice(dev, 0);
        *playing = 1;
    }
}

static void *audio_thread(void *arg)
{
    struct remote *r = arg;
    unsigned char head[BJAU_HEADER];
    if (read_full(r->cfg.audio_fd, head, sizeof head) < 0 ||
        bjau_parse(head, sizeof head, &r->ahdr) != 1) {
        fprintf(stderr, "remote: no sound stream\n");
        return NULL;
    }
    int opus = r->ahdr.format == BJAU_OPUS, playing = 0;
    SDL_AudioDeviceID dev = audio_device(opus ? AUDIO_F32SYS : AUDIO_S16LSB);
    if (!dev)
        return NULL;
    fprintf(stderr, "remote: sound %s 48 kHz stereo\n", opus ? "Opus" : "PCM");
    AVCodecContext *ctx = NULL;
    AVFrame *frame = av_frame_alloc();
    AVPacket *pkt = av_packet_alloc();
    if (opus) {
        const AVCodec *codec = avcodec_find_decoder(AV_CODEC_ID_OPUS);
        ctx = codec ? avcodec_alloc_context3(codec) : NULL;
        if (ctx) {
            ctx->sample_rate = 48000;
            av_channel_layout_default(&ctx->ch_layout, 2);
        }
        if (!ctx || avcodec_open2(ctx, codec, NULL) < 0) {
            fprintf(stderr, "remote: no Opus decoder: no sound\n");
            goto out;
        }
    }
    float interleaved[2 * 5760];
    unsigned char buf[4000];
    while (!r->quit) {
        if (!opus) {
            if (read_full(r->cfg.audio_fd, buf, 1920) < 0) /* 10 ms */
                break;
            r->audio_packets++;
            play(r, dev, &playing, buf, 1920, 192);
            continue;
        }
        unsigned char lh[2];
        if (read_full(r->cfg.audio_fd, lh, 2) < 0)
            break;
        int len = bjau_packet_length(lh, 2);
        if (len < 0 || (size_t)len > sizeof buf || read_full(r->cfg.audio_fd, buf, (size_t)len) < 0)
            break;
        r->audio_packets++;
        pkt->data = buf;
        pkt->size = len;
        if (avcodec_send_packet(ctx, pkt) < 0) {
            r->audio_errors++;
            continue;
        }
        while (avcodec_receive_frame(ctx, frame) == 0) {
            int n = MIN(frame->nb_samples, 5760);
            int planar = frame->format == AV_SAMPLE_FMT_FLTP;
            if (frame->format != AV_SAMPLE_FMT_FLTP && frame->format != AV_SAMPLE_FMT_FLT) {
                r->audio_errors++;
                continue;
            }
            for (int i = 0; i < n; i++)
                for (int c = 0; c < 2; c++)
                    interleaved[2 * i + c] =
                        planar ? ((const float *)frame->extended_data[c])[i]
                               : ((const float *)frame->extended_data[0])[2 * i + c];
            play(r, dev, &playing, interleaved, (size_t)n * 8, 384);
        }
    }
out:
    av_packet_free(&pkt);
    av_frame_free(&frame);
    avcodec_free_context(&ctx);
    sdl_audio_close(dev);
    return NULL;
}

/* ---- input ---- */

static void say(struct remote *r, const char *line, int len)
{
    if (r->cfg.input_fd < 0 || len <= 0)
        return;
    if (write_full(r->cfg.input_fd, line, (size_t)len) < 0) {
        if (!r->pipe_errors++)
            fprintf(stderr, "remote: remote pipe closed: %s\n", strerror(errno));
        return;
    }
    r->lines++;
}

static gboolean input_readable(gint fd, GIOCondition cond, gpointer data)
{
    struct remote *r = data;
    (void)cond;
    char buf[512];
    ssize_t n = read(fd, buf, sizeof buf);
    if (n <= 0) {
        fprintf(stderr, "remote: remote pipe ended\n");
        r->input_watch = 0;
        return G_SOURCE_REMOVE;
    }
    for (ssize_t i = 0; i < n; i++) {
        if (buf[i] != '\n') {
            if (r->said_len < sizeof r->said - 1)
                r->said[r->said_len++] = buf[i];
            continue;
        }
        r->said[r->said_len] = 0;
        r->said_len = 0;
        int degrees;
        switch (remote_said(r->said, &degrees)) {
        case 1:
            r->rotation = degrees;
            if (r->cfg.wake)
                r->cfg.wake(r->cfg.data);
            break;
        case 2:
            fprintf(stderr, "remote: remote pipe ready\n");
            r->input_ready = 1;
            r->echo_at = g_get_monotonic_time();
            break;
        case 3:
            if (r->echo_sent && strstr(r->said, "probe")) {
                gint64 now = g_get_monotonic_time();
                r->echo_last = now - r->echo_sent;
                r->echo_at = now;
                r->echo_sent = 0;
                r->echoes++;
                sample(&r->echo_rtt, r->echo_last / 1000.0);
                break;
            }
            r->line_errors++;
            fprintf(stderr, "remote: remote pipe: %s\n", r->said);
            break;
        default:
            fprintf(stderr, "remote: remote pipe says %s\n", r->said);
        }
    }
    return G_SOURCE_CONTINUE;
}

static gboolean rfb_readable(gint fd, GIOCondition cond, gpointer data)
{
    struct remote *r = data;
    (void)cond;
    unsigned char buf[4096], out[128];
    ssize_t n = read(fd, buf, sizeof buf);
    if (n <= 0) {
        fprintf(stderr, "remote: the keyboard's RFB connection ended\n");
        r->rfb_watch = 0;
        return G_SOURCE_REMOVE;
    }
    int was = r->rfb.state;
    size_t len = 0;
    if (rfbc_feed(&r->rfb, buf, (size_t)n, out, &len) == RFBC_FAILED) {
        fprintf(stderr, "remote: keyboard: %s\n", r->rfb.error);
        r->rfb_watch = 0;
        return G_SOURCE_REMOVE;
    }
    if (len && write_full(r->cfg.rfb_fd, out, len) < 0)
        fprintf(stderr, "remote: keyboard: %s\n", strerror(errno));
    if (was != RFBC_READY && r->rfb.state == RFBC_READY)
        fprintf(stderr, "remote: keyboard connected (RFB %ux%u, its pictures paused)\n",
                r->rfb.width, r->rfb.height);
    return G_SOURCE_CONTINUE;
}

void remote_key(struct remote *r, unsigned qnum, int down)
{
    if (qnum > 255 || !!r->held[qnum] == !!down)
        return; /* autorepeat, or a release of a key not held */
    r->held[qnum] = down ? 1 : 0;
    if (r->rfb.state != RFBC_READY) {
        r->keys_early++;
        return;
    }
    unsigned char m[12];
    if (write_full(r->cfg.rfb_fd, m, rfbc_key(m, qnum, down)) == 0)
        r->keys_sent++;
}

void remote_ir(struct remote *r, unsigned code, int down)
{
    char line[64];
    say(r, line, remote_line_ir(line, sizeof line, code, down));
    if (down)
        r->ir_held = (int)code;
    else if (r->ir_held == (int)code)
        r->ir_held = -1;
}

void remote_motion(struct remote *r, int x, int y)
{
    r->motion = 1;
    r->mx = x;
    r->my = y;
}

/* The pointer where it is now, with the buttons held (and extra, the wheel's press): over RFB, as
 * noVNC sends it, in beanjar-vnc's framebuffer (the stream's size scaled to RFB's), so LG's cursor
 * is drawn where the pointer is with the host's next frame and the wheel acts there; while the
 * picture is turned, remote pipe's "pointer" line, as the web viewer's then
 * (docs/dev/architecture/web-viewer.md), and no wheel. */
static void pointer_send(struct remote *r, unsigned extra)
{
    r->sent_x = r->mx;
    r->sent_y = r->my;
    r->motion = 0;
    if (r->turned) {
        if (extra)
            return;
        char line[96];
        say(r, line,
            remote_line_pointer(line, sizeof line, (unsigned)r->mx, (unsigned)r->my, r->buttons,
                                r->hdr.width, r->hdr.height));
        return;
    }
    if (r->rfb.state != RFBC_READY)
        return;
    unsigned fw = r->rfb.width ? r->rfb.width : r->hdr.width;
    unsigned fh = r->rfb.height ? r->rfb.height : r->hdr.height;
    unsigned char m[6];
    if (write_full(r->cfg.rfb_fd, m,
                   rfbc_pointer(m, (unsigned)r->mx * fw / r->hdr.width,
                                (unsigned)r->my * fh / r->hdr.height, r->buttons | extra)) == 0)
        r->pointer_events++;
}

void remote_flush(struct remote *r)
{
    if (r->motion && r->hdr.width && (r->mx != r->sent_x || r->my != r->sent_y))
        pointer_send(r, 0);
    r->motion = 0;
}

void remote_buttons(struct remote *r, unsigned buttons)
{
    if (buttons == r->buttons || !r->hdr.width)
        return;
    r->buttons = buttons & 7;
    pointer_send(r, 0);
}

void remote_wheel(struct remote *r, int steps)
{
    if (!r->hdr.width || r->turned)
        return;
    remote_flush(r);
    /* RFB's buttons 4 (up) and 5 (down): a press and a release a notch, as beanjar-vnc takes them
     */
    for (int i = 0; i < (steps < 0 ? -steps : steps) && i < 16; i++) {
        pointer_send(r, steps > 0 ? 8 : 16);
        pointer_send(r, 0);
    }
}

void remote_turned(struct remote *r, int turned)
{
    r->turned = turned;
}

unsigned remote_buttons_held(struct remote *r)
{
    return r->buttons;
}

void remote_touch(struct remote *r, unsigned kind, unsigned slot, int x, int y)
{
    if (slot >= 10 || !r->hdr.width)
        return;
    char line[96];
    say(r, line,
        remote_line_touch(line, sizeof line, kind, slot, (unsigned)x, (unsigned)y, r->hdr.width,
                          r->hdr.height));
    if (kind == 0 || kind == 1) {
        r->touches |= 1u << slot;
        r->touch_at[slot][0] = x;
        r->touch_at[slot][1] = y;
    } else
        r->touches &= ~(1u << slot);
}

void remote_release(struct remote *r)
{
    for (unsigned q = 0; q < 256; q++)
        if (r->held[q])
            remote_key(r, q, 0);
    if (r->ir_held >= 0)
        remote_ir(r, (unsigned)r->ir_held, 0);
    if (r->buttons)
        remote_buttons(r, 0);
    for (unsigned s = 0; s < 10; s++)
        if (r->touches & (1u << s))
            remote_touch(r, 2, s, r->touch_at[s][0], r->touch_at[s][1]);
}

/* ---- the latency probe ----
 * Every probe_ms the pointer goes, as an RFB PointerEvent, to the other of two points (a quarter
 * and three quarters across the picture, halfway down). beanjar-vnc draws LG's cursor where an
 * RFB client's pointer is as soon as it composes its next frame, with no guest round trip
 * (docs/dev/architecture/vnc.md, "The cursor"), so the cursor's arrival changes the luma around
 * the new point. The time from the event's send to the screen draw of the first picture with
 * that change is the round trip: the event's way to the host, composing, encoding, the picture's
 * way back, decoding and drawing. remote pipe's echo (echo_tick) times the transport's round
 * trip alone; the picture's own latency is the first less half the second. */
static gboolean probe_tick(gpointer data)
{
    struct remote *r = data;
    if (r->rfb.state != RFBC_READY || !r->hdr.width)
        return G_SOURCE_CONTINUE;
    gint64 now = g_get_monotonic_time();
    pthread_mutex_lock(&r->lock);
    if (r->probe_sent && now - r->probe_sent < PROBE_TIMEOUT) {
        pthread_mutex_unlock(&r->lock);
        return G_SOURCE_CONTINUE; /* still waiting */
    }
    if (r->probe_sent)
        r->probe_timeouts++;
    int t = !r->probe_target, x, y;
    r->probe_target = t;
    r->probe_base[0] = r->probe_last[0];
    r->probe_base[1] = r->probe_last[1];
    r->probe_sent = now;
    pthread_mutex_unlock(&r->lock);
    probe_point(r, t, &x, &y);
    unsigned fw = r->rfb.width ? r->rfb.width : r->hdr.width;
    unsigned fh = r->rfb.height ? r->rfb.height : r->hdr.height;
    unsigned char m[6];
    write_full(
        r->cfg.rfb_fd, m,
        rfbc_pointer(m, (unsigned)x * fw / r->hdr.width, (unsigned)y * fh / r->hdr.height, 0));
    r->probes++;
    return G_SOURCE_CONTINUE;
}

/* remote pipe's echo: a line it cannot do, whose "error:" answer (input_readable) times the round
 * trip through the manager's ssh, which every pipe shares; one outstanding at a time, so a stall
 * shows as an echo that waits (remote_counter's remote_echo_wait_ms). */
static gboolean echo_tick(gpointer data)
{
    struct remote *r = data;
    if (!r->input_watch) {
        r->echo_timer = 0;
        return G_SOURCE_REMOVE;
    }
    if (r->input_ready && !r->echo_sent) {
        r->echo_sent = g_get_monotonic_time();
        say(r, "probe\n", 6);
    }
    return G_SOURCE_CONTINUE;
}

/* ---- life ---- */

struct remote *remote_open(const struct remote_config *cfg)
{
    if (cfg->video_fd < 0) {
        fprintf(stderr, "remote: no video socket\n");
        return NULL;
    }
    struct remote *r = g_new0(struct remote, 1);
    r->cfg = *cfg;
    r->hw_fmt = AV_PIX_FMT_NONE;
    r->ir_held = -1;
    r->rotation = -1;
    pthread_mutex_init(&r->lock, NULL);
    rfbc_init(&r->rfb);
    char req[64];
    int n = cfg->bitrate > 0 ? snprintf(req, sizeof req, "h264 bitrate=%d\n", cfg->bitrate)
                             : snprintf(req, sizeof req, "h264\n");
    if (write_full(cfg->video_fd, req, (size_t)n) < 0)
        fprintf(stderr, "remote: the video request: %s\n", strerror(errno));
    r->video_started = !pthread_create(&r->video_thread, NULL, video_thread, r);
    if (cfg->audio_fd >= 0) {
        if (write_full(cfg->audio_fd, "opus\n", 5) == 0)
            r->audio_started = !pthread_create(&r->audio_thread, NULL, audio_thread, r);
    }
    if (cfg->rfb_fd >= 0)
        r->rfb_watch = g_unix_fd_add(cfg->rfb_fd, G_IO_IN | G_IO_HUP | G_IO_ERR, rfb_readable, r);
    r->echo_at = g_get_monotonic_time();
    if (cfg->input_fd >= 0) {
        r->input_watch =
            g_unix_fd_add(cfg->input_fd, G_IO_IN | G_IO_HUP | G_IO_ERR, input_readable, r);
        r->echo_timer = g_timeout_add(ECHO_MS, echo_tick, r);
    }
    if (cfg->probe_ms > 0 && cfg->rfb_fd >= 0)
        r->probe_timer = g_timeout_add((guint)cfg->probe_ms, probe_tick, r);
    return r;
}

long remote_counter(struct remote *r, const char *name)
{
    gint64 now = g_get_monotonic_time();
    struct {
        const char *name;
        long value;
    } counters[] = {
        {"remote_units", (long)r->units},
        {"remote_keyframes", (long)r->keyframes},
        {"remote_bytes", (long)r->bytes},
        {"remote_decoded", (long)r->decoded},
        {"remote_shown", (long)r->shown},
        {"remote_late", (long)r->late},
        {"remote_replaced", (long)r->replaced},
        {"remote_errors", (long)r->errors},
        {"remote_hw", r->hw_fmt != AV_PIX_FMT_NONE},
        {"remote_audio_packets", (long)r->audio_packets},
        {"remote_underruns", (long)r->underruns},
        {"remote_keys", r->keys_sent},
        {"remote_lines", r->lines},
        {"remote_pointer_events", r->pointer_events},
        {"remote_rotation", r->rotation},
        {"remote_echoes", (long)r->echoes},
        {"remote_echo_us", (long)r->echo_last},
        {"remote_echo_wait_ms", r->echo_sent ? (long)((now - r->echo_sent) / 1000) : 0},
        {"remote_echo_age_ms", (long)((now - r->echo_at) / 1000)},
        {"remote_pipes_open", (r->input_watch != 0) + (r->rfb_watch != 0)},
    };
    for (size_t i = 0; i < G_N_ELEMENTS(counters); i++)
        if (!strcmp(name, counters[i].name))
            return counters[i].value;
    return -1;
}

void remote_close(struct remote *r)
{
    if (!r)
        return;
    remote_release(r);
    r->quit = 1;
    if (r->probe_timer)
        g_source_remove(r->probe_timer);
    if (r->echo_timer)
        g_source_remove(r->echo_timer);
    if (r->rfb_watch)
        g_source_remove(r->rfb_watch);
    if (r->input_watch)
        g_source_remove(r->input_watch);
    int fds[] = {r->cfg.video_fd, r->cfg.audio_fd, r->cfg.rfb_fd, r->cfg.input_fd};
    for (size_t i = 0; i < G_N_ELEMENTS(fds); i++)
        if (fds[i] >= 0)
            shutdown(fds[i], SHUT_RDWR);
    if (r->video_started)
        pthread_join(r->video_thread, NULL);
    if (r->audio_started)
        pthread_join(r->audio_thread, NULL);
    for (size_t i = 0; i < G_N_ELEMENTS(fds); i++)
        if (fds[i] >= 0)
            close(fds[i]);
    double seconds = r->last_shown > r->first_shown ? (r->last_shown - r->first_shown) / 1e6 : 0;
    fprintf(stderr,
            "remote: units=%llu keyframes=%llu bytes=%llu decoded=%llu shown=%llu replaced=%llu "
            "errors=%llu fallbacks=%llu decoder=%s fps=%.1f keys=%u pointer_events=%u lines=%u "
            "audio_packets=%llu "
            "audio_skips=%llu underruns=%llu\n",
            r->units, r->keyframes, r->bytes, r->decoded, r->shown, r->replaced, r->errors,
            r->fallbacks, r->hw_name[0] ? r->hw_name : "none",
            seconds > 0 ? (r->shown - 1) / seconds : 0.0, r->keys_sent, r->pointer_events, r->lines,
            r->audio_packets, r->audio_skips, r->underruns);
    stats("unit received to drawn", &r->to_screen);
    stats("unit received to decoded", &r->to_decoded);
    stats("unit received to drawn into the texture", &r->to_uploaded);
    if (r->cfg.probe_ms > 0) {
        fprintf(stderr, "remote: probes=%u timeouts=%u\n", r->probes, r->probe_timeouts);
        stats("probe: pointer to picture decoded", &r->probe_decoded);
        stats("probe: pointer to picture drawn (round trip)", &r->probe_rtt);
        stats("probe: remote pipe echo (transport round trip)", &r->echo_rtt);
    }
    pthread_mutex_lock(&r->lock);
    av_frame_free(&r->ready);
    pthread_mutex_unlock(&r->lock);
    decoder_close(r);
    if (r->program) {
        glDeleteProgram(r->program);
        glDeleteTextures(3, r->planes);
        glDeleteFramebuffers(1, &r->fbo);
        if (r->pbo)
            glDeleteBuffers(1, &r->pbo);
    }
    g_free(r->to_screen.v);
    g_free(r->to_decoded.v);
    g_free(r->to_uploaded.v);
    g_free(r->probe_rtt.v);
    g_free(r->probe_decoded.v);
    g_free(r->echo_rtt.v);
    g_free(r->ended);
    pthread_mutex_destroy(&r->lock);
    g_free(r);
}
