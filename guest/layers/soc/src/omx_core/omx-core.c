// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The chip's OpenMAX IL core for the emulator, whose streams go to the host: MStar's
 * libOMX.MStar.so.1 (W15U), Realtek's libomx_core.so (W16P) with OMX_REALTEK, or LG's
 * libopenmaxil.so.2 (W15M, W15H) with OMX_LG.
 *
 * The core's one client is NDL's Esplayer (libndl-directmedia2.so.1, NDL_Esplayer*: the NDL of
 * webOS 2 and 3), which links it directly (W15U: RPATH /usr/lib/openmax; W16P: usr/lib) and drives
 * its components itself; gst-omx, its other user on the TV, is the emulator's own libgstomx.so
 * here (../video), which does not load a core. What the client relies on (a study of
 * libndl-directmedia2.so.1.0.0 and the stock cores of W15U 04.06.25 and W16P 05.70.50):
 *
 * - The core entry points are the standard ones, on MStar with an MS_ prefix. Components are found
 *   by role (GetComponentsOfRole, then GetHandle on each name until one opens): a video decoder
 *   (video_decoder.avc, .hevc, .mpeg2), an audio decoder (audio_decoder.aac, .mp3, .ac3), the
 *   video renderer (iv_renderer.yuv.overlay) and the audio renderer (MStar audio_renderer.local,
 *   Realtek audio_renderer.pcm), under the stock core's names (MStar OMX.MS.*; Realtek omx_vdec
 *   and omx_adec for every codec, which the client then sets the role of, omx_vsink, omx_asink).
 *   No clock component: the client keeps time itself.
 * - Tunnels are refused (ComponentTunnelRequest answers OMX_ErrorTunnelingUnsupported, as every
 *   stock MStar component does), so the client always takes its non-tunnelled path: it allocates a
 *   decoder's output buffers and gives each to the renderer with UseBuffer (the same memory),
 *   takes each decoded frame or PCM block with FillBufferDone, holds it until it is due by its own
 *   clock and A/V sync, then copies the header's nFilledLen, nTimeStamp and nFlags to the
 *   renderer's header of the same buffer and calls the renderer's EmptyThisBuffer. It never reads
 *   a buffer's bytes.
 * - Ports are fixed: a decoder's input 0, output 1; a renderer's input 0 (MStar's audio renderer's
 *   output 1 is disabled by the client; Realtek's is never touched, so it starts disabled here).
 *   MStar's client adopts the core's buffer counts and sizes (nBufferCountActual, nBufferSize);
 *   Realtek's sets its own (video input 2 x 0x3F4800, output 4 x 4096), so a buffer allocated
 *   here is never smaller than its port's size, which only grows. FeedData copies one access unit
 *   into a free input buffer, with nTimeStamp in microseconds and EOS, and answers "feed full"
 *   when no input buffer is free.
 * - State changes, flushes and port changes complete with OMX_EventCmdComplete; the client waits
 *   1 to 3 s for them. Realtek's client enables a port itself before it allocates its buffers, and
 *   disables it before it frees them. EOS reaches it as OMX_EventBufferFlag from the renderers.
 *   Vendor indices it sets (PTS mode, maximum size, live streaming, resource information, trick
 *   mode) are taken and ignored where they mean nothing here.
 * - Realtek only: the audio decoder tells the stream's PCM format with OMX_EventPortSettingsChanged
 *   on its output after the first access unit, upon which the client reads it (AudioPcm), sets it
 *   on the renderer and reconnects the two. A renderer's EmptyBufferDone is the buffer rendered:
 *   the client steps its clock to the buffer's timestamp, reports the first frame, and gives the
 *   buffer back to the decoder; so the audio renderer holds each buffer until the host plays it,
 *   or the client's clock runs ahead and it drops video as late (and here a dropped "frame" is
 *   an access unit the host's decoder needed).
 *
 * Here nothing is decoded in the guest: a decoder passes each access unit on unchanged as its
 * "decoded" output (into the output buffer, which is the renderer's buffer too), and the renderers
 * send what they are given, when the client gives it, to the host over the webos.media.<n> ports
 * (../video/src/mediaport.c without GStreamer). The client has already timed it: video goes
 * untimed, which the host shows at once, as the direct decoder does (../libhal_direct); audio is
 * stamped from its arrival on, each buffer after the one before, a buffer after a gap LEAD_MS
 * ahead. The video renderer's channel is the decoder's VDEC port from the resource information
 * the client sets on the decoder. One stream of each at a time, as the TV's player.
 *
 * LG's core (OMX_LG, libopenmaxil.so.2 of W15M and W15H; a study of libndl-directmedia2.so.1.0.0
 * and the stock core of W15M 04.06.75) is driven another way, which this answers in kind:
 *
 * - Components OMX.lgesic.clock (clock.binary), .video.decoder (video_decoder.avc, .mpeg2, .hevc:
 *   one component, the codec from the input's eCompressionFormat), .video.renderer, .audio.renderer
 *   (audio_renderer.pcm) and .audiodec.mp3, .ac3, .aac, with the stock ports.
 * - Tunnels. The client tunnels each decoder's output into its renderer and the clock's outputs 0
 *   (video) and 1 (audio) into the renderers' clock inputs (port 1); its load fails if the core
 *   refuses. It allocates only the decoders' inputs and the clock's port 3 (two time updates,
 *   OMX_TIME_MEDIATIMETYPE). Here a decoder lends its renderer buffers (lend()) and passes each
 *   access unit on through them; the renderer gives each back with the decoder's FillThisBuffer.
 *   The clock's tunnels carry no buffers: a renderer reads the clock (clock_view()).
 * - The clock. play() sets the scale, WaitingForStartTime with a wait mask (the video port with
 *   both streams), then Executing everywhere. A renderer tells the clock its first timestamp
 *   (ClientStartTime on its clock port); the clock runs from the earliest once every port waited
 *   for has told (or START_WAIT_NS after the first), PREROLL_NS ahead, and fills the client's
 *   buffer with the change. The renderers send each buffer to the host WEBOS_MEDIA_LEAD_NS before
 *   its media time, stamped with that media time, and the host's state carries the clock's media
 *   time 0 as base_time, so the host presents on the clock; scale 0 (pause) holds it.
 * - Events. The video renderer's render event (0x7F000001) with its first buffer is the client's
 *   first frame, upon which ACB lifts the app's mute; its video info (0x7F000002, 2D is 9: 0 is
 *   checkerboard 3D) feeds ACB's setMediaVideoData. The audio decoder's PortSettingsChanged with
 *   its first unit: the client reads its PCM, disables both ends of the tunnel, sets the PCM on the
 *   renderer and enables them, the decoder holding its input until then. The end of the stream is
 *   BufferFlag from both renderers. What the client does not use answers NotImplemented. */
#define _GNU_SOURCE
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <syslog.h>
#include "omx-il.h"
#include "../video/src/mediaport.h"
#include "../video/src/streaminfo.h"

#define API __attribute__((visibility("default")))

#define NS          1000000000ll
#define LEAD_MS     40 /* an audio buffer after a gap starts this far ahead of its arrival */
#define MAX_BUFFERS 32
#define NAME_LEN    128 /* OMX_MAX_STRINGNAME_SIZE */
#define MAX_PORTS   8   /* LG's clock's */

#ifndef OMX_REALTEK
#define OMX_REALTEK 0
#endif
#ifndef OMX_LG
#define OMX_LG 0
#endif

#if OMX_REALTEK
/* The indices and events of Realtek's components that the client uses */
#define INDEX_ROLE          0x01000017u /* OMX_IndexParamStandardComponentRole */
#define INDEX_RESOURCE_INFO 0x7F000004u /* struct resource_info, on every component */
#define CODING_HEVC         0x7F000001u /* the video decoder's OMX_VIDEO_CodingHEVC */
#define CODING_AC3          0x7F000001u /* the audio decoder's AC3 (and EAC3) encoding */
#define EVENT_VIDEO_INFO    0x7F000001u /* the stream's video info (struct video_info) */

/* Component::setResourceInfo's: the resource manager's ports for the player */
struct resource_info {
    OMX_U32 size;
    OMX_VERSIONTYPE version;
    OMX_U32 core_type, video_port, audio_port, mixer_port, unused[2];
};

/* The video information event's data (Component::getVideoInfo reads these), which the client
 * passes on to the app (NDL_ESP_VIDEO_INFO) and ACB; tvservice keeps the video window muted until
 * ACB has it. */
struct video_info {
    OMX_U32 size;
    OMX_U8 reserved[128];
    OMX_U32 width, height, fps_n, fps_d, par_w, par_h, type_3d, scan;
    OMX_U8 transfer, primaries, matrix, pad;
    OMX_U8 rest[88];
};
#elif OMX_LG
/* The vendor indices and events of LG's components that the client uses */
#define INDEX_RESOURCE_INFO 0x7F000001u /* config: struct resource_info, decoders and renderers */
#define INDEX_TRICK_MODE    0x7F000002u /* config: the video decoder's trick mode (ignored) */
#define INDEX_AUDIO_MUTE    0x04000025u /* config: the audio renderer's mute */
#define INDEX_AUDIO_PORTFMT 0x04000001u /* OMX_IndexParamAudioPortFormat */
#define INDEX_BUFFER_SUPPLY 0x02000002u /* OMX_IndexParamCompBufferSupplier */
#define INDEX_VIDEO_PORTFMT 0x06000001u /* OMX_IndexParamVideoPortFormat */
#define CODING_HEVC         0x7F000001u /* the client's eCompressionFormat for HEVC */
#define EVENT_RENDER        0x7F000001u /* a renderer's render event (data1 below) */
#define EVENT_VIDEO_INFO    0x7F000002u /* the video renderer's: the stream's video info */
#define VENDOR_3D_NONE      9u          /* OMX_VENDOR_3D_TYPES' 2D (0 is checkerboard) */
#define CLOCK_PORTS         8u          /* the clock's outputs, all of the domain Other */

/* Component::setResourceInfo's: the resource manager's ports for the player */
struct resource_info {
    OMX_U32 size;
    OMX_VERSIONTYPE version;
    OMX_U32 audio_port, video_port;
};

/* The video information event's data (the client's storeVideoInfo reads these), which it passes
 * on to ACB's setMediaVideoData; tvservice keeps the video window muted until it has it. */
struct video_info {
    OMX_U32 size, width, height, fps_n, fps_d, type_3d, par_w, par_h, scan;
};
#else
/* The vendor indices the client sets (the stock video decoder's names for them) */
#define INDEX_MSTAR_PTS_MODE      0x7F000001u
#define INDEX_MSTAR_RESOURCE_INFO 0x7F000003u /* also the trick mode, by its value */
#define INDEX_MSTAR_LIVE          0x7F000008u
#define INDEX_MSTAR_MAX_WIDTH     0x7F00000Fu
#define INDEX_MSTAR_MAX_HEIGHT    0x7F000010u
#define INDEX_MSTAR_NON_I_START   0x7F000011u
#define INDEX_AUDIO_RESOURCE      0x04100002u /* the audio decoder's and renderer's ADEC port */
#define INDEX_HAVE_AUDIO_DECODER  0x04100001u /* config: the audio renderer is fed decoded audio */
#define CODING_HEVC               0x7F000009u /* the stock core's OMX_VIDEO_CodingHEVC */
#define EVENT_VIDEO_INFO          0x7F000002u /* the video renderer's: the stream's video info */
#define VENDOR_3D_NONE            9u          /* OMX_VENDOR_3D_TYPES' 2D (NDL_ESP's 3D type 0) */

/* The video information event's data (the client's storeVideoInfo reads these), which it passes
 * on to ACB's setMediaVideoData; tvservice keeps the video window muted until it has it. */
struct video_info {
    OMX_U32 size, width, height, fps_n, fps_d, type_3d, par_w, par_h, scan;
};
#endif

enum kind { VDEC, ADEC, VREND, AREND, CLOCK };
enum codec { C_NONE, C_H264, C_HEVC, C_MPEG2, C_AAC, C_MP3, C_AC3, C_PCM };

struct desc {
    const char *name, *role;
    enum kind kind;
    enum codec codec;
};
/* The stock core's names and roles for what the client asks for; a name with several roles is
 * one component, whose role the client sets (Realtek: INDEX_ROLE). */
static const struct desc descs[] = {
#if OMX_REALTEK
    {"omx_vdec", "video_decoder.avc", VDEC, C_H264},
    {"omx_vdec", "video_decoder.hevc", VDEC, C_HEVC},
    {"omx_vdec", "video_decoder.mpeg2", VDEC, C_MPEG2},
    {"omx_adec", "audio_decoder.aac", ADEC, C_AAC},
    {"omx_adec", "audio_decoder.mp3", ADEC, C_MP3},
    {"omx_adec", "audio_decoder.ac3", ADEC, C_AC3},
    {"omx_vsink", "iv_renderer.yuv.overlay", VREND, C_NONE},
    {"omx_asink", "audio_renderer.pcm", AREND, C_NONE},
#elif OMX_LG
    {"OMX.lgesic.clock", "clock.binary", CLOCK, C_NONE},
    {"OMX.lgesic.video.decoder", "video_decoder.avc", VDEC, C_H264},
    {"OMX.lgesic.video.decoder", "video_decoder.mpeg2", VDEC, C_MPEG2},
    {"OMX.lgesic.video.decoder", "video_decoder.hevc", VDEC, C_HEVC},
    {"OMX.lgesic.video.renderer", "iv_renderer.yuv.overlay", VREND, C_NONE},
    {"OMX.lgesic.audio.renderer", "audio_renderer.pcm", AREND, C_NONE},
    {"OMX.lgesic.audiodec.mp3", "audio_decoder.mp3", ADEC, C_MP3},
    {"OMX.lgesic.audiodec.ac3", "audio_decoder.ac3", ADEC, C_AC3},
    {"OMX.lgesic.audiodec.aac", "audio_decoder.aac", ADEC, C_AAC},
#else
    {"OMX.MS.AVC.Decoder", "video_decoder.avc", VDEC, C_H264},
    {"OMX.MS.HEVC.Decoder", "video_decoder.hevc", VDEC, C_HEVC},
    {"OMX.MS.MPEG2.Decoder", "video_decoder.mpeg2", VDEC, C_MPEG2},
    {"OMX.MS.AAC.Decoder", "audio_decoder.aac", ADEC, C_AAC},
    {"OMX.MS.MP3.Decoder", "audio_decoder.mp3", ADEC, C_MP3},
    {"OMX.MS.AC3.Decoder", "audio_decoder.ac3", ADEC, C_AC3},
    {"OMX.MS.RENDERER", "iv_renderer.yuv.overlay", VREND, C_NONE},
    {"OMX.MS.ARENDERER", "audio_renderer.local", AREND, C_NONE},
#endif
};
#define N_DESCS (sizeof descs / sizeof descs[0])

struct port {
    OMX_PARAM_PORTDEFINITIONTYPE def;
    OMX_BUFFERHEADERTYPE *bufs[MAX_BUFFERS];
    gboolean own[MAX_BUFFERS]; /* AllocateBuffer's: the bytes are ours to free */
    unsigned n;
    gboolean disabling, enabling;
    /* a tunnel (LG): the other end, and on its output side (the supplier) the buffers it lends */
    struct comp *peer;
    OMX_U32 peer_port;
    OMX_BUFFERHEADERTYPE *lent[MAX_BUFFERS];
    unsigned n_lent;
};

enum msg_type { M_COMMAND, M_EMPTY, M_FILL, M_CHECK, M_QUIT };
struct msg {
    enum msg_type type;
    OMX_U32 a, b;
    OMX_BUFFERHEADERTYPE *buf;
    struct msg *next;
};

/* A FIFO of buffer headers */
struct bufq {
    OMX_BUFFERHEADERTYPE *b[MAX_BUFFERS * 2];
    unsigned head, tail;
};

struct comp;

struct comp {
    OMX_COMPONENTTYPE handle; /* first: the handle the client holds */
    const struct desc *desc;
    OMX_CALLBACKTYPE cb;
    OMX_PTR app;
    pthread_mutex_t lock;
    pthread_cond_t cond;
    pthread_t thread;
    struct msg *head, *tail;
    OMX_STATETYPE state, pending; /* pending: a state change waiting for its buffers, or 0 */
    struct port ports[MAX_PORTS];
    unsigned nports;
    struct bufq in, out; /* held: input buffers to process, free output buffers */
    /* the stream */
    enum codec codec;
    OMX_AUDIO_PARAM_PCMMODETYPE pcm;
    OMX_U32 resource; /* the client's resource information (VDEC or ADEC port) */
    /* Realtek's audio decoder: its PCM format told (OMX_EventPortSettingsChanged), and its input
     * held until the client has reconnected the output */
    gboolean settings_told, settings_pending;
    /* a renderer's media port */
    struct media_port port;
    gboolean open, paused, have_decoder;
    struct stream_info info; /* the video renderer's stream, from its sequence header */
    gboolean have_size, sent_info;
    struct video_info vinfo;
    gint64 base, pause_rt, next, last_ts, last_delta;
    guint64 sent;
#if OMX_LG
    /* the clock: its state and the media time it keeps (media_at at monotonic time wall_at, still
     * before it, moving at scale, Q16 as the client's), the start times the renderers told while
     * it waited (epoch: its waits), a time update for the client's buffer on CLOCK_CLIENT_PORT */
    OMX_U32 clk_state, wait_mask, told_mask, epoch;
    gint64 media_at, wall_at, first_told, start_time;
    OMX_S32 scale;
    gboolean update;
    OMX_U32 update_type;
    /* a renderer on the clock: the wait its start time was told in, what it last sent the host,
     * the last timestamp it rendered; the resource information */
    OMX_U32 told_epoch;
    gboolean host_sent, host_playing;
    gint64 host_base, last_pts;
    struct resource_info rinfo;
    gboolean first_shown;
#endif
#if OMX_REALTEK
    /* the audio renderer's buffers sent and held until the host plays them (their running time) */
    struct {
        gint64 due;
        OMX_BUFFERHEADERTYPE *b;
    } heard[MAX_BUFFERS];
    unsigned heard_head, heard_tail;
#endif
};

/* What the decoders tell the renderers: the stream of the player (one at a time). */
static pthread_mutex_t stream_lock = PTHREAD_MUTEX_INITIALIZER;
static enum codec video_codec, audio_codec;
static OMX_U32 video_width, video_height;
static gint32 video_channel;
static int audio_rate, audio_channels;

static gint64 mono_clock(gpointer clk)
{
    (void)clk;
    return g_get_monotonic_time() * 1000;
}

static void q_push(struct bufq *q, OMX_BUFFERHEADERTYPE *b)
{
    q->b[q->head++ % (MAX_BUFFERS * 2)] = b;
}

static OMX_BUFFERHEADERTYPE *q_pop(struct bufq *q)
{
    return q->head == q->tail ? NULL : q->b[q->tail++ % (MAX_BUFFERS * 2)];
}

static gboolean q_empty(const struct bufq *q)
{
    return q->head == q->tail;
}

static struct comp *comp_of(OMX_HANDLETYPE h)
{
    return h ? ((OMX_COMPONENTTYPE *)h)->pComponentPrivate : NULL;
}

static void post(struct comp *c, enum msg_type type, OMX_U32 a, OMX_U32 b,
                 OMX_BUFFERHEADERTYPE *buf)
{
    struct msg *m = g_new0(struct msg, 1);
    m->type = type;
    m->a = a;
    m->b = b;
    m->buf = buf;
    pthread_mutex_lock(&c->lock);
    if (c->tail)
        c->tail->next = m;
    else
        c->head = m;
    c->tail = m;
    pthread_cond_signal(&c->cond);
    pthread_mutex_unlock(&c->lock);
}

/* ---- callbacks, from the component's thread with its lock released ---- */

static void event(struct comp *c, OMX_EVENTTYPE e, OMX_U32 d1, OMX_U32 d2)
{
    if (c->cb.EventHandler)
        c->cb.EventHandler(&c->handle, c->app, e, d1, d2, NULL);
}

static void event_data(struct comp *c, OMX_U32 e, OMX_U32 d1, OMX_U32 d2, OMX_PTR data)
{
    if (c->cb.EventHandler)
        c->cb.EventHandler(&c->handle, c->app, e, d1, d2, data);
}

static void empty_done(struct comp *c, OMX_BUFFERHEADERTYPE *b)
{
    if (c->cb.EmptyBufferDone)
        c->cb.EmptyBufferDone(&c->handle, c->app, b);
}

static void fill_done(struct comp *c, OMX_BUFFERHEADERTYPE *b)
{
    if (c->cb.FillBufferDone)
        c->cb.FillBufferDone(&c->handle, c->app, b);
}

/* Gives an input buffer back: to the supplier of its tunnel (LG), else to the client. */
static void give_back(struct comp *c, OMX_BUFFERHEADERTYPE *b)
{
#if OMX_LG
    struct comp *peer = c->ports[0].peer;
    if (peer) {
        post(peer, M_FILL, 0, 0, b);
        return;
    }
#endif
    empty_done(c, b);
}

#if OMX_LG
/* ---- the clock (LG) ---- */

#define CLOCK_CLIENT_PORT 3 /* the client's buffers: time updates */
#define Q16               65536
#define PREROLL_NS        (200 * 1000000ll) /* a start's first frame is this far ahead */
#define POLL_NS           (20 * 1000000ll)  /* a renderer on the clock looks again this soon */
#define START_WAIT_NS     (500 * 1000000ll) /* the clock waits this long for the other start */

struct clock_view {
    OMX_U32 state, epoch;
    OMX_S32 scale;
    gint64 media; /* now, ns */
    gint64 base;  /* the monotonic time of media time 0 at scale 1 */
};

/* The media time at monotonic now, ns; with the clock's lock */
static gint64 clock_media(const struct comp *k, gint64 now)
{
    if (k->clk_state != OMX_TIME_ClockStateRunning || now <= k->wall_at)
        return k->media_at;
    return k->media_at + (now - k->wall_at) * k->scale / Q16;
}

static void clock_view(struct comp *k, struct clock_view *v)
{
    gint64 now = mono_clock(NULL);
    pthread_mutex_lock(&k->lock);
    v->state = k->clk_state;
    v->epoch = k->epoch;
    v->scale = k->scale;
    v->media = clock_media(k, now);
    v->base = k->wall_at - k->media_at;
    pthread_mutex_unlock(&k->lock);
}

/* With the clock's lock: a time update for the client (clock_pump()) */
static void clock_update(struct comp *k, OMX_U32 type)
{
    k->update = TRUE;
    k->update_type = type;
}

static void clock_start(struct comp *k, gint64 media)
{
    k->clk_state = OMX_TIME_ClockStateRunning;
    k->media_at = media;
    k->wall_at = mono_clock(NULL) + PREROLL_NS;
    clock_update(k, OMX_TIME_UpdateClockStateChanged);
    syslog(LOG_INFO, "%s: running from %lld us (told 0x%x of 0x%x)", k->desc->name,
           (long long)(media / 1000), k->told_mask, k->wait_mask);
}

/* The ports the clock waits for: those of the mask tunnelled to a renderer */
static OMX_U32 clock_needs(const struct comp *k)
{
    OMX_U32 m = 0;
    for (unsigned i = 0; i < k->nports; i++)
        if (k->ports[i].peer && k->ports[i].def.bEnabled && (k->wait_mask & (1u << i)))
            m |= 1u << i;
    return m;
}

/* With the clock's lock: the client's buffer gets the update; the time a start waits until, or -1
 */
static gint64 clock_pump(struct comp *k)
{
    if (k->clk_state == OMX_TIME_ClockStateWaitingForStartTime && k->told_mask &&
        mono_clock(NULL) >= k->first_told + START_WAIT_NS)
        clock_start(k, k->start_time);
    if (k->update && k->state == OMX_StateExecuting) {
        OMX_BUFFERHEADERTYPE *b = q_pop(&k->out);
        if (b) {
            gint64 now = mono_clock(NULL);
            OMX_TIME_MEDIATIMETYPE t = {.nSize = sizeof t,
                                        .nVersion.nVersion = 0x00020101,
                                        .eUpdateType = k->update_type,
                                        .nMediaTimestamp = clock_media(k, now) / 1000,
                                        .nWallTimeAtMediaTime = now / 1000,
                                        .xScale = k->scale,
                                        .eState = k->clk_state};
            k->update = FALSE;
            memcpy(b->pBuffer, &t, MIN(sizeof t, b->nAllocLen));
            b->nOffset = 0;
            b->nFilledLen = MIN(sizeof t, b->nAllocLen);
            b->nFlags = 0;
            pthread_mutex_unlock(&k->lock);
            fill_done(k, b);
            pthread_mutex_lock(&k->lock);
        }
    }
    if (k->clk_state == OMX_TIME_ClockStateWaitingForStartTime && k->told_mask)
        return k->first_told + START_WAIT_NS;
    return -1;
}

static OMX_ERRORTYPE clock_get_config(struct comp *k, OMX_INDEXTYPE index, OMX_PTR data)
{
    gint64 now = mono_clock(NULL);
    switch (index) {
    case OMX_IndexConfigTimeScale:
        ((OMX_TIME_CONFIG_SCALETYPE *)data)->xScale = k->scale;
        return OMX_ErrorNone;
    case OMX_IndexConfigTimeClockState: {
        OMX_TIME_CONFIG_CLOCKSTATETYPE *s = data;
        s->eState = k->clk_state;
        s->nStartTime = k->media_at / 1000;
        s->nOffset = 0;
        s->nWaitMask = k->wait_mask;
        return OMX_ErrorNone;
    }
    case OMX_IndexConfigTimeCurrentMediaTime:
        ((OMX_TIME_CONFIG_TIMESTAMPTYPE *)data)->nTimestamp = clock_media(k, now) / 1000;
        return OMX_ErrorNone;
    case OMX_IndexConfigTimeCurrentWallTime:
        ((OMX_TIME_CONFIG_TIMESTAMPTYPE *)data)->nTimestamp = now / 1000;
        return OMX_ErrorNone;
    default:
        return OMX_ErrorNotImplemented;
    }
}

/* With the clock's lock; an update for the client's buffer goes with c->update */
static OMX_ERRORTYPE clock_set_config(struct comp *k, OMX_INDEXTYPE index, OMX_PTR data)
{
    gint64 now = mono_clock(NULL);
    switch (index) {
    case OMX_IndexConfigTimeScale: {
        OMX_S32 scale = ((OMX_TIME_CONFIG_SCALETYPE *)data)->xScale;
        if (scale == k->scale)
            return OMX_ErrorNone;
        /* from here on at the new scale (a preroll stays as it is) */
        k->media_at = clock_media(k, now);
        if (now > k->wall_at)
            k->wall_at = now;
        k->scale = scale;
        clock_update(k, OMX_TIME_UpdateScaleChanged);
        syslog(LOG_INFO, "%s: scale %d/65536 at %lld us", k->desc->name, scale,
               (long long)(k->media_at / 1000));
        return OMX_ErrorNone;
    }
    case OMX_IndexConfigTimeClockState: {
        const OMX_TIME_CONFIG_CLOCKSTATETYPE *s = data;
        syslog(LOG_INFO, "%s: state %u (start %lld, mask 0x%x)", k->desc->name, s->eState,
               (long long)s->nStartTime, s->nWaitMask);
        switch (s->eState) {
        case OMX_TIME_ClockStateRunning:
            clock_start(k, s->nStartTime * 1000);
            break;
        case OMX_TIME_ClockStateWaitingForStartTime:
            k->clk_state = s->eState;
            k->wait_mask = s->nWaitMask;
            k->told_mask = 0;
            k->epoch++;
            clock_update(k, OMX_TIME_UpdateClockStateChanged);
            break;
        case OMX_TIME_ClockStateStopped:
            k->media_at = clock_media(k, now);
            k->clk_state = s->eState;
            clock_update(k, OMX_TIME_UpdateClockStateChanged);
            break;
        default:
            return OMX_ErrorBadParameter;
        }
        return OMX_ErrorNone;
    }
    case OMX_IndexConfigTimeClientStartTime: {
        /* a renderer's first timestamp; the start is the earliest of the ports waited for */
        const OMX_TIME_CONFIG_TIMESTAMPTYPE *t = data;
        if (k->clk_state != OMX_TIME_ClockStateWaitingForStartTime || t->nPortIndex >= k->nports)
            return OMX_ErrorNone;
        gint64 ts = t->nTimestamp * 1000;
        if (!k->told_mask || ts < k->start_time)
            k->start_time = ts;
        if (!k->told_mask)
            k->first_told = now;
        k->told_mask |= 1u << t->nPortIndex;
        OMX_U32 needs = clock_needs(k);
        if (!needs || (k->told_mask & needs) == needs)
            clock_start(k, k->start_time);
        return OMX_ErrorNone;
    }
    default:
        return OMX_ErrorNotImplemented;
    }
}

/* A renderer's clock: the other end of its clock input (port 1), or NULL */
static struct comp *clock_of(const struct comp *c)
{
    return (c->desc->kind == VREND || c->desc->kind == AREND) ? c->ports[1].peer : NULL;
}
#endif

static gboolean timed(const struct comp *c)
{
#if OMX_LG
    return clock_of(c) != NULL;
#else
    (void)c;
    return FALSE;
#endif
}

/* ---- the renderers: to the host ---- */

static gboolean keyframe(enum codec codec, const guint8 *d, gsize n)
{
    for (gsize i = 0; i + 3 < n; i++) {
        if (d[i] || d[i + 1] || d[i + 2] != 1)
            continue;
        guint8 b = d[i + 3];
        if (codec == C_H264 && ((b & 0x1f) == 5 || (b & 0x1f) == 7))
            return TRUE;
        if (codec == C_HEVC) {
            guint8 t = (b >> 1) & 0x3f;
            if ((t >= 16 && t <= 21) || (t >= 32 && t <= 34))
                return TRUE;
        }
        if (codec == C_MPEG2 && b == 0xb3)
            return TRUE;
        i += 2;
    }
    return FALSE;
}

/* ADTS frames of 1024 samples each in an AAC buffer: its play time; NONE without a whole frame */
static gint64 adts_duration(const guint8 *d, gsize n, int *rate_out)
{
    static const int rates[] = {96000, 88200, 64000, 48000, 44100, 32000, 24000,
                                22050, 16000, 12000, 11025, 8000,  7350};
    gint64 frames = 0;
    int rate = 0;
    gsize i = 0;
    while (i + 7 <= n && d[i] == 0xff && (d[i + 1] & 0xf6) == 0xf0) {
        gsize len = (gsize)(d[i + 3] & 3) << 11 | (gsize)d[i + 4] << 3 | d[i + 5] >> 5;
        int sf = (d[i + 2] >> 2) & 0xf;
        if (len < 7 || sf >= 13)
            break;
        rate = rates[sf];
        frames += (d[i + 6] & 3) + 1;
        i += len;
    }
    if (rate_out && rate)
        *rate_out = rate;
    return frames && rate > 0 ? frames * 1024 * NS / rate : WEBOS_MEDIA_NONE;
}

static gint64 running_time(struct comp *c)
{
    return c->paused ? c->pause_rt : mono_clock(NULL) - c->base;
}

static void send_state(struct comp *c)
{
    struct webos_media_state s = {.playing = !c->paused,
                                  .base_time = c->base,
                                  .pause_rt = c->paused ? c->pause_rt : WEBOS_MEDIA_NONE,
                                  .rate = 1.0};
    media_port_send_state(&c->port, NULL, &s);
}

/* An MPEG-2 sequence header's size (ISO/IEC 13818-2 6.2.2.1) */
static gboolean mpeg2_size(struct stream_info *info, const guint8 *d, gsize n)
{
    for (gsize i = 0; i + 7 < n; i++)
        if (!d[i] && !d[i + 1] && d[i + 2] == 1 && d[i + 3] == 0xb3) {
            info->width = (guint)d[i + 4] << 4 | d[i + 5] >> 4;
            info->height = (guint)(d[i + 5] & 0xf) << 8 | d[i + 6];
            return info->width && info->height;
        }
    return FALSE;
}

/* What the video renderer learns of the stream from its access units: the size (and with H.264
 * the frame rate, aspect and scan) from a sequence header; HEVC's is not parsed here. */
static void learn_video(struct comp *c, enum codec codec, const guint8 *d, gsize n)
{
    if (c->have_size)
        return;
    if (codec == C_H264)
        stream_info_from_annexb(&c->info, d, n);
    else if (codec == C_MPEG2)
        mpeg2_size(&c->info, d, n);
    c->have_size = c->info.width && c->info.height;
}

/* The video information event, once the size is known and the frame rate (the SPS's, else from
 * two timestamps). */
static void video_info_event(struct comp *c, gint64 ts)
{
    if (c->sent_info || !c->have_size)
        return;
    if (c->info.fps_n <= 0 && c->last_ts != WEBOS_MEDIA_NONE && ts > c->last_ts) {
        c->info.fps_n = (gint)((NS + (ts - c->last_ts) / 2) / (ts - c->last_ts));
        c->info.fps_d = 1;
    }
    c->last_ts = ts;
    if (c->info.fps_n <= 0)
        return;
    c->vinfo = (struct video_info){.size = sizeof c->vinfo,
                                   .width = c->info.width,
                                   .height = c->info.height,
                                   .fps_n = (OMX_U32)c->info.fps_n,
                                   .fps_d = (OMX_U32)(c->info.fps_d > 0 ? c->info.fps_d : 1),
#if !OMX_REALTEK
                                   .type_3d = VENDOR_3D_NONE,
#endif
                                   .par_w = c->info.par_n ? c->info.par_n : 1,
                                   .par_h = c->info.par_d ? c->info.par_d : 1,
                                   .scan = (OMX_U32)c->info.scan_type};
    c->sent_info = TRUE;
    syslog(LOG_INFO, "%s: video info %ux%u, %u/%u fps", c->desc->name, c->vinfo.width,
           c->vinfo.height, c->vinfo.fps_n, c->vinfo.fps_d);
    pthread_mutex_unlock(&c->lock);
    event_data(c, EVENT_VIDEO_INFO, 0, 0, &c->vinfo);
    pthread_mutex_lock(&c->lock);
}

#if OMX_LG
/* A renderer on the clock: the host's state from the clock's, sent when it changes. The host
 * presents running time R at base_time + R: R is the media time, base_time the clock's media time
 * 0; stopped or at scale 0 it holds at the media time. */
static void host_state(struct comp *c, const struct clock_view *v)
{
    if (!c->open)
        return;
    gboolean playing = v->state == OMX_TIME_ClockStateRunning && v->scale > 0;
    if (c->host_sent && playing == c->host_playing && (!playing || v->base == c->host_base))
        return;
    struct webos_media_state s = {.playing = playing,
                                  .base_time = v->base,
                                  .pause_rt = playing ? WEBOS_MEDIA_NONE : v->media,
                                  .rate = 1.0};
    media_port_send_state(&c->port, NULL, &s);
    c->host_sent = TRUE;
    c->host_playing = playing;
    c->host_base = v->base;
}
#endif

/* The renderer's session, on its first buffer: the stream's caps from what the decoder was told. */
static gboolean open_port(struct comp *c, const guint8 *d, gsize n)
{
    char caps[224];
    pthread_mutex_lock(&stream_lock);
    enum codec vc = video_codec, ac = audio_codec;
    OMX_U32 w = video_width, h = video_height;
    gint32 ch = video_channel;
    int rate = audio_rate, channels = audio_channels;
    pthread_mutex_unlock(&stream_lock);
    if (c->desc->kind == VREND) {
        char size[64] = "";
        c->codec = vc;
        learn_video(c, vc, d, n);
        if (c->have_size) {
            w = c->info.width;
            h = c->info.height;
        }
        if (w && h)
            snprintf(size, sizeof size, ", width=(int)%u, height=(int)%u", w, h);
        if (vc == C_MPEG2)
            snprintf(caps, sizeof caps,
                     "video/mpeg, mpegversion=(int)2, systemstream=(boolean)false%s", size);
        else if (vc == C_H264 || vc == C_HEVC)
            snprintf(caps, sizeof caps,
                     "%s, stream-format=(string)byte-stream, alignment=(string)au%s",
                     vc == C_H264 ? "video/x-h264" : "video/x-h265", size);
        else {
            syslog(LOG_WARNING, "%s: no video decoder told its stream", c->desc->name);
            return FALSE;
        }
        if (!media_port_open(&c->port, c->desc->name, WEBOS_MEDIA_VIDEO, ch, 0, mono_clock, NULL))
            return FALSE;
    } else {
        gint64 bytes_per_second = 0;
        c->codec = c->have_decoder ? ac : C_PCM;
        switch (c->codec) {
        case C_AAC:
            adts_duration(d, n, &rate);
            snprintf(caps, sizeof caps,
                     "audio/mpeg, mpegversion=(int)4, stream-format=(string)adts, rate=(int)%d, "
                     "channels=(int)%d",
                     rate > 0 ? rate : 48000, channels > 0 ? channels : 2);
            break;
        case C_MP3:
            snprintf(caps, sizeof caps, "audio/mpeg, mpegversion=(int)1, layer=(int)3");
            break;
        case C_AC3:
            snprintf(caps, sizeof caps, "audio/x-ac3");
            break;
        default:
            c->codec = C_PCM;
            bytes_per_second = (gint64)c->pcm.nSamplingRate * c->pcm.nChannels * 2;
            snprintf(caps, sizeof caps,
                     "audio/x-raw, format=(string)S16LE, layout=(string)interleaved, rate=(int)%u, "
                     "channels=(int)%u",
                     c->pcm.nSamplingRate, c->pcm.nChannels);
            break;
        }
        if (!media_port_open(&c->port, c->desc->name, WEBOS_MEDIA_AUDIO, (gint32)c->resource, 0,
                             mono_clock, NULL))
            return FALSE;
        c->port.bytes_per_second = bytes_per_second;
        media_port_caps_string(&c->port, NULL, caps, bytes_per_second);
#if OMX_LG
        if (timed(c)) {
            struct clock_view v;
            clock_view(clock_of(c), &v);
            c->open = TRUE;
            c->host_sent = FALSE;
            host_state(c, &v);
            syslog(LOG_INFO, "%s: %s to the host (ADEC %u, on the clock)", c->desc->name, caps,
                   c->resource);
            return TRUE;
        }
#endif
        c->base = mono_clock(NULL);
        c->paused = c->state != OMX_StateExecuting;
        c->pause_rt = 0;
        c->next = c->last_ts = c->last_delta = WEBOS_MEDIA_NONE;
        send_state(c);
        c->open = TRUE;
        syslog(LOG_INFO, "%s: %s to the host (ADEC %u)", c->desc->name, caps, c->resource);
        return TRUE;
    }
    media_port_caps_string(&c->port, NULL, caps, 0);
    c->open = TRUE;
#if OMX_LG
    if (timed(c)) {
        struct clock_view v;
        clock_view(clock_of(c), &v);
        c->host_sent = FALSE;
        host_state(c, &v);
        syslog(LOG_INFO, "%s: %s to the host (channel %d, on the clock)", c->desc->name, caps, ch);
        return TRUE;
    }
#endif
    struct webos_media_state s = {
        .playing = 1, .base_time = 0, .pause_rt = WEBOS_MEDIA_NONE, .rate = 1.0};
    media_port_send_state(&c->port, NULL, &s);
    syslog(LOG_INFO, "%s: %s to the host (channel %d)", c->desc->name, caps, ch);
    return TRUE;
}

static void close_port(struct comp *c)
{
    if (!c->open)
        return;
    media_port_stop(&c->port, NULL);
    c->open = FALSE;
    memset(&c->info, 0, sizeof c->info);
    c->have_size = c->sent_info = FALSE;
    c->last_ts = WEBOS_MEDIA_NONE;
#if OMX_LG
    c->first_shown = FALSE;
#endif
    syslog(LOG_INFO, "%s: closed, %llu buffers sent", c->desc->name, (unsigned long long)c->sent);
    c->sent = 0;
}

static void render(struct comp *c, OMX_BUFFERHEADERTYPE *b)
{
    const guint8 *d = b->pBuffer + b->nOffset;
    gsize n = b->nFilledLen;
    G_GNUC_UNUSED gint64 played = WEBOS_MEDIA_NONE; /* the audio's running time at the host */
    if (n && (c->open || open_port(c, d, n))) {
        struct webos_media_buffer m = {.pts = WEBOS_MEDIA_NONE,
                                       .dts = WEBOS_MEDIA_NONE,
                                       .duration = WEBOS_MEDIA_NONE,
                                       .stream_time = WEBOS_MEDIA_NONE};
        if (timed(c)) /* on the clock: its media time is the running time (host_state()) */
            m.pts = m.stream_time = b->nTimeStamp * 1000;
        if (c->desc->kind == VREND) {
            if (keyframe(c->codec, d, n))
                m.flags |= WEBOS_MEDIA_KEYFRAME;
            learn_video(c, c->codec, d, n);
        } else if (timed(c)) {
            m.flags = WEBOS_MEDIA_KEYFRAME;
            if (c->port.bytes_per_second > 0)
                m.duration = (gint64)n * NS / c->port.bytes_per_second;
            else if (c->codec == C_AAC)
                m.duration = adts_duration(d, n, NULL);
        } else {
            gint64 now = running_time(c), ts = b->nTimeStamp * 1000, duration = WEBOS_MEDIA_NONE;
            m.flags = WEBOS_MEDIA_KEYFRAME;
            if (c->last_ts != WEBOS_MEDIA_NONE && ts > c->last_ts && ts - c->last_ts < NS)
                c->last_delta = ts - c->last_ts;
            c->last_ts = ts;
            if (c->port.bytes_per_second > 0)
                duration = (gint64)n * NS / c->port.bytes_per_second;
            else if (c->codec == C_AAC)
                duration = adts_duration(d, n, NULL);
            else
                duration = c->last_delta;
            m.pts =
                c->next != WEBOS_MEDIA_NONE && c->next > now ? c->next : now + LEAD_MS * 1000000ll;
            m.duration = duration;
            c->next = duration != WEBOS_MEDIA_NONE ? m.pts + duration : WEBOS_MEDIA_NONE;
            played = m.pts;
        }
        media_port_send(&c->port, NULL, &m, d, n);
        c->sent++;
        if (c->desc->kind == VREND)
            video_info_event(c, b->nTimeStamp * 1000);
#if OMX_LG
        /* the render event: the client's first frame presented (the video renderer's; the
         * audio renderer's counts in a stream without video), upon which ACB lifts the app's
         * mute */
        if (!c->first_shown) {
            c->first_shown = TRUE;
            pthread_mutex_unlock(&c->lock);
            event(c, EVENT_RENDER, 0, 0);
            pthread_mutex_lock(&c->lock);
        }
#endif
    }
    /* nFilledLen stays: the client reads it back after EmptyThisBuffer returns, which may be after
     * this, and takes 0 for a failed write ("write.b buffer:N, error") */
#if OMX_REALTEK
    if (c->desc->kind == AREND) { /* given back when the host plays it (tell_heard()) */
        unsigned i = c->heard_head++ % G_N_ELEMENTS(c->heard);
        c->heard[i].due = played != WEBOS_MEDIA_NONE ? played : running_time(c);
        c->heard[i].b = b;
        return;
    }
#endif
#if OMX_LG
    if (n)
        c->last_pts = b->nTimeStamp * 1000;
#endif
    OMX_U32 flags = b->nFlags;
    pthread_mutex_unlock(&c->lock);
    if (flags & OMX_BUFFERFLAG_EOS)
        event(c, OMX_EventBufferFlag, 0, flags);
    give_back(c, b);
    pthread_mutex_lock(&c->lock);
}

#if OMX_LG
/* A renderer on the clock: each buffer in order once its time comes (WEBOS_MEDIA_LEAD_NS ahead
 * for the host; the end of the stream at the last one's), after its first timestamp has been told
 * to a clock waiting for the start. The monotonic time to look again, or -1. */
static gint64 pump_timed(struct comp *c)
{
    struct comp *k = clock_of(c);
    for (;;) {
        struct clock_view v;
        gint64 now = mono_clock(NULL);
        clock_view(k, &v);
        host_state(c, &v);
        if (q_empty(&c->in))
            return c->open ? now + 5 * POLL_NS : -1; /* for the state: a pause, a new start */
        OMX_BUFFERHEADERTYPE *b = c->in.b[c->in.tail % (MAX_BUFFERS * 2)];
        if (v.state == OMX_TIME_ClockStateWaitingForStartTime) {
            if (c->told_epoch != v.epoch && b->nFilledLen) {
                OMX_TIME_CONFIG_TIMESTAMPTYPE t = {.nSize = sizeof t,
                                                   .nVersion.nVersion = 0x00020101,
                                                   .nPortIndex = c->ports[1].peer_port,
                                                   .nTimestamp = b->nTimeStamp};
                c->told_epoch = v.epoch;
                k->handle.SetConfig(&k->handle, OMX_IndexConfigTimeClientStartTime, &t);
                continue;
            }
            return now + POLL_NS;
        }
        if (v.state != OMX_TIME_ClockStateRunning)
            return now + POLL_NS;
        gint64 due = b->nFilledLen                     ? b->nTimeStamp * 1000 - WEBOS_MEDIA_LEAD_NS
                     : c->last_pts != WEBOS_MEDIA_NONE ? c->last_pts
                                                       : v.media;
        if (v.media < due) {
            if (v.scale <= 0)
                return now + POLL_NS;
            gint64 at = v.base + due; /* at scale 1 */
            return at < now + POLL_NS ? (at > now ? at : now + 1000000) : now + POLL_NS;
        }
        q_pop(&c->in);
        render(c, b);
    }
}
#endif

/* ---- the work, on the component's thread with its lock held ---- */

#if OMX_REALTEK
/* Gives back the audio renderer's buffers the host has played (all: now); the monotonic time of
 * the next, or -1 (none, or paused). */
static gint64 tell_heard(struct comp *c, gboolean all)
{
    while (c->heard_head != c->heard_tail && (all || !c->paused)) {
        unsigned i = c->heard_tail % G_N_ELEMENTS(c->heard);
        if (!all && c->heard[i].due > running_time(c))
            return c->base + c->heard[i].due;
        OMX_BUFFERHEADERTYPE *b = c->heard[i].b;
        OMX_U32 flags = b->nFlags;
        c->heard_tail++;
        pthread_mutex_unlock(&c->lock);
        if ((flags & OMX_BUFFERFLAG_EOS) && !all)
            event(c, OMX_EventBufferFlag, 0, flags);
        empty_done(c, b);
        pthread_mutex_lock(&c->lock);
    }
    return -1;
}
#endif

#if OMX_LG
/* A decoder's output tunnelled to a renderer: the buffers it lends the renderer (as the supplier,
 * once): the output port's count, each of the input's size, which grows to a larger unit. */
static void lend(struct comp *c)
{
    struct port *p = &c->ports[1];
    if (p->n_lent)
        return;
    for (unsigned i = 0; i < p->def.nBufferCountActual && i < MAX_BUFFERS; i++) {
        OMX_BUFFERHEADERTYPE *b = g_new0(OMX_BUFFERHEADERTYPE, 1);
        b->nSize = sizeof *b;
        b->nVersion.nVersion = 0x00020101;
        b->nAllocLen = c->ports[0].def.nBufferSize;
        b->pBuffer = g_malloc(b->nAllocLen);
        b->nOutputPortIndex = 1;
        b->nInputPortIndex = p->peer_port;
        p->lent[p->n_lent++] = b;
        q_push(&c->out, b);
    }
    syslog(LOG_INFO, "%s: %u buffers of %u bytes lent to the tunnel", c->desc->name, p->n_lent,
           c->ports[0].def.nBufferSize);
}
#endif

static void pump(struct comp *c)
{
    if (c->state != OMX_StateExecuting)
        return;
#if OMX_LG
    if (c->desc->kind == CLOCK) {
        clock_pump(c);
        return;
    }
    if (timed(c)) {
        pump_timed(c);
        return;
    }
    if ((c->desc->kind == VDEC || c->desc->kind == ADEC) && c->ports[1].peer)
        lend(c);
#endif
    if (c->desc->kind == VREND || c->desc->kind == AREND) {
        OMX_BUFFERHEADERTYPE *b;
        while ((b = q_pop(&c->in)))
            render(c, b);
        return;
    }
#if OMX_REALTEK || OMX_LG
    /* Realtek's and LG's audio decoder: the PCM format first (the stream's, from its first ADTS
     * header), then nothing until the client has reconnected the output (command(): its port
     * enabled) */
    if (c->desc->kind == ADEC && !c->settings_told && !q_empty(&c->in)) {
        OMX_BUFFERHEADERTYPE *in = c->in.b[c->in.tail % (MAX_BUFFERS * 2)];
        const guint8 *d = in->pBuffer + in->nOffset;
        int rate = 0;
        if (c->codec == C_AAC && adts_duration(d, in->nFilledLen, &rate) != WEBOS_MEDIA_NONE) {
            c->pcm.nSamplingRate = (OMX_U32)rate;
            if (in->nFilledLen >= 4 && ((d[2] & 1) << 2 | d[3] >> 6) >= 1)
                c->pcm.nChannels = (d[2] & 1) << 2 | d[3] >> 6;
        }
        c->settings_told = c->settings_pending = TRUE;
        syslog(LOG_INFO, "%s: output PCM %u Hz, %u channels", c->desc->name, c->pcm.nSamplingRate,
               c->pcm.nChannels);
        pthread_mutex_unlock(&c->lock);
        event(c, OMX_EventPortSettingsChanged, 1, 0);
        pthread_mutex_lock(&c->lock);
    }
    if (c->settings_pending)
        return;
#endif
    /* a decoder: each input buffer into a free output buffer, unchanged (the input's nFilledLen
     * left as given, as the renderer's) */
    while (!q_empty(&c->in) && !q_empty(&c->out)) {
        OMX_BUFFERHEADERTYPE *in = q_pop(&c->in), *out = q_pop(&c->out);
#if OMX_LG
        struct comp *peer = c->ports[1].peer;
        if (peer && in->nFilledLen > out->nAllocLen) { /* a lent buffer grows to the unit */
            out->pBuffer = g_realloc(out->pBuffer, in->nFilledLen);
            out->nAllocLen = in->nFilledLen;
        }
#endif
        OMX_U32 n = in->nFilledLen < out->nAllocLen ? in->nFilledLen : out->nAllocLen;
        if (n)
            memcpy(out->pBuffer, in->pBuffer + in->nOffset, n);
        out->nFilledLen = n;
        out->nOffset = 0;
        out->nTimeStamp = in->nTimeStamp;
        out->nFlags = in->nFlags;
        pthread_mutex_unlock(&c->lock);
#if OMX_LG
        if (peer) /* through the tunnel: the renderer gives it back with FillThisBuffer */
            post(peer, M_EMPTY, 0, 0, out);
        else
#endif
            fill_done(c, out);
        empty_done(c, in);
        pthread_mutex_lock(&c->lock);
    }
}

/* Gives the client back what is held on port p (all ports: OMX_ALL). */
static void return_buffers(struct comp *c, OMX_U32 p)
{
    struct bufq keep_in = {0}, keep_out = {0};
    OMX_BUFFERHEADERTYPE *b;
#if OMX_REALTEK
    if (p == OMX_ALL || p == 0)
        tell_heard(c, TRUE);
#endif
    while ((b = q_pop(&c->in))) {
        if (p == OMX_ALL || p == b->nInputPortIndex) {
            b->nFilledLen = 0;
            pthread_mutex_unlock(&c->lock);
            give_back(c, b);
            pthread_mutex_lock(&c->lock);
        } else
            q_push(&keep_in, b);
    }
    while ((b = q_pop(&c->out))) {
        OMX_U32 bp = b->nOutputPortIndex;
        if ((p == OMX_ALL || p == bp) && !(bp < c->nports && c->ports[bp].peer)) {
            b->nFilledLen = 0;
            b->nFlags = 0;
            pthread_mutex_unlock(&c->lock);
            fill_done(c, b);
            pthread_mutex_lock(&c->lock);
        } else
            q_push(&keep_out, b);
    }
    c->in = keep_in;
    c->out = keep_out;
}

static void complete(struct comp *c, OMX_U32 cmd, OMX_U32 data)
{
    pthread_mutex_unlock(&c->lock);
    event(c, OMX_EventCmdComplete, cmd, data);
    pthread_mutex_lock(&c->lock);
}

/* A tunnelled port has the buffers of its tunnel, which no client allocates */
static gboolean populated(const struct port *p)
{
    return p->peer || p->n >= p->def.nBufferCountActual;
}

/* Completes what waited for buffers: Loaded -> Idle (every enabled port populated), Idle ->
 * Loaded (every buffer freed), a port enable (populated) or disable (emptied). */
static void check(struct comp *c)
{
    gboolean all = TRUE, none = TRUE;
    for (unsigned i = 0; i < c->nports; i++) {
        struct port *p = &c->ports[i];
        p->def.bPopulated = populated(p);
        if (p->def.bEnabled && !populated(p))
            all = FALSE;
        if (p->n)
            none = FALSE;
        if (p->disabling && !p->n) {
            p->disabling = FALSE;
            complete(c, OMX_CommandPortDisable, i);
        }
        if (p->enabling && (c->state == OMX_StateLoaded || populated(p))) {
            p->enabling = FALSE;
            complete(c, OMX_CommandPortEnable, i);
            if (i == 1)
                c->settings_pending = FALSE; /* the output reconnected (pump()) */
        }
    }
    if (c->pending == OMX_StateIdle && all) {
        c->pending = 0;
        c->state = OMX_StateIdle;
        complete(c, OMX_CommandStateSet, OMX_StateIdle);
    } else if (c->pending == OMX_StateLoaded && none) {
        c->pending = 0;
        c->state = OMX_StateLoaded;
        complete(c, OMX_CommandStateSet, OMX_StateLoaded);
    }
}

static void renderer_state(struct comp *c, OMX_STATETYPE from, OMX_STATETYPE to)
{
    if (c->desc->kind != AREND || !c->open || timed(c)) /* on the clock: host_state() */
        return;
    if (to == OMX_StatePause && from == OMX_StateExecuting) {
        c->pause_rt = running_time(c);
        c->paused = TRUE;
        send_state(c);
    } else if (to == OMX_StateExecuting && c->paused) {
        c->base = mono_clock(NULL) - c->pause_rt;
        c->paused = FALSE;
        send_state(c);
    }
}

static void set_state(struct comp *c, OMX_STATETYPE to)
{
    OMX_STATETYPE from = c->state;
    if (to == from) {
        pthread_mutex_unlock(&c->lock);
        event(c, OMX_EventError, OMX_ErrorSameState, 0);
        pthread_mutex_lock(&c->lock);
        return;
    }
    if (from == OMX_StateLoaded && to == OMX_StateIdle) {
        c->pending = OMX_StateIdle;
        check(c);
        return;
    }
    if (to == OMX_StateLoaded) {
        if (c->desc->kind == VREND || c->desc->kind == AREND)
            close_port(c);
        c->pending = OMX_StateLoaded;
        check(c);
        return;
    }
    if (to == OMX_StateIdle) { /* from Executing or Pause */
        return_buffers(c, OMX_ALL);
        if (c->open)
            media_port_event(&c->port, NULL, WEBOS_MEDIA_FLUSH);
        c->next = WEBOS_MEDIA_NONE;
#if OMX_LG
        c->last_pts = WEBOS_MEDIA_NONE;
#endif
    }
    renderer_state(c, from, to);
    c->state = to;
    complete(c, OMX_CommandStateSet, to);
    pump(c);
}

static void flush(struct comp *c, OMX_U32 p)
{
    return_buffers(c, p);
    if ((c->desc->kind == VREND || c->desc->kind == AREND) && (p == OMX_ALL || p == 0)) {
        if (c->open)
            media_port_event(&c->port, NULL, WEBOS_MEDIA_FLUSH);
        c->next = c->last_ts = c->last_delta = WEBOS_MEDIA_NONE;
#if OMX_LG
        c->last_pts = WEBOS_MEDIA_NONE;
#endif
    }
    if (p == OMX_ALL) {
        for (unsigned i = 0; i < c->nports; i++)
            complete(c, OMX_CommandFlush, i);
    } else
        complete(c, OMX_CommandFlush, p);
}

static void command(struct comp *c, OMX_COMMANDTYPE cmd, OMX_U32 param)
{
    switch (cmd) {
    case OMX_CommandStateSet:
        set_state(c, param);
        break;
    case OMX_CommandFlush:
        flush(c, param);
        break;
    case OMX_CommandPortDisable:
        for (unsigned i = 0; i < c->nports; i++) {
            if (param != OMX_ALL && param != i)
                continue;
            return_buffers(c, i);
            c->ports[i].def.bEnabled = FALSE;
            c->ports[i].disabling = TRUE;
        }
        check(c);
        break;
    case OMX_CommandPortEnable:
        for (unsigned i = 0; i < c->nports; i++) {
            if (param != OMX_ALL && param != i)
                continue;
            c->ports[i].def.bEnabled = TRUE;
            c->ports[i].enabling = TRUE;
        }
        check(c);
        break;
    default:
        break;
    }
}

static void *worker(void *data)
{
    struct comp *c = data;
    pthread_mutex_lock(&c->lock);
    for (;;) {
        while (!c->head) {
#if OMX_REALTEK || OMX_LG
#if OMX_REALTEK
            gint64 at = tell_heard(c, FALSE);
#else
            gint64 at = c->state != OMX_StateExecuting ? -1
                        : c->desc->kind == CLOCK       ? clock_pump(c)
                        : timed(c)                     ? pump_timed(c)
                                                       : -1;
#endif
            if (c->head)
                break;
            if (at >= 0) {
                struct timespec t = {.tv_sec = at / NS, .tv_nsec = at % NS};
                pthread_cond_timedwait(&c->cond, &c->lock, &t);
                continue;
            }
#endif
            pthread_cond_wait(&c->cond, &c->lock);
        }
        struct msg *m = c->head;
        c->head = m->next;
        if (!c->head)
            c->tail = NULL;
        enum msg_type type = m->type;
        switch (type) {
        case M_COMMAND:
            command(c, m->a, m->b);
            break;
        case M_EMPTY:
            q_push(&c->in, m->buf);
            pump(c);
            break;
        case M_FILL:
            q_push(&c->out, m->buf);
            pump(c);
            break;
        case M_CHECK:
            check(c);
            pump(c);
            break;
        case M_QUIT:
            break;
        }
        g_free(m);
        if (type == M_QUIT)
            break;
    }
    pthread_mutex_unlock(&c->lock);
    return NULL;
}

/* ---- the component's functions ---- */

static OMX_ERRORTYPE send_command(OMX_HANDLETYPE h, OMX_COMMANDTYPE cmd, OMX_U32 param, OMX_PTR d)
{
    struct comp *c = comp_of(h);
    (void)d;
    if (!c)
        return OMX_ErrorBadParameter;
    if ((cmd == OMX_CommandFlush || cmd == OMX_CommandPortDisable ||
         cmd == OMX_CommandPortEnable) &&
        param != OMX_ALL && param >= c->nports)
        return OMX_ErrorBadPortIndex;
    post(c, M_COMMAND, cmd, param, NULL);
    return OMX_ErrorNone;
}

static struct port *port_of(struct comp *c, OMX_U32 index)
{
    return index < c->nports ? &c->ports[index] : NULL;
}

static OMX_ERRORTYPE get_parameter(OMX_HANDLETYPE h, OMX_INDEXTYPE index, OMX_PTR data)
{
    struct comp *c = comp_of(h);
    if (!c || !data)
        return OMX_ErrorBadParameter;
    OMX_U32 pi = ((OMX_U32 *)data)[2];
    OMX_ERRORTYPE ret = OMX_ErrorNone;
    pthread_mutex_lock(&c->lock);
    switch (index) {
    case OMX_IndexParamPortDefinition: {
        struct port *p = port_of(c, pi);
        if (p) {
            p->def.bPopulated = populated(p);
            memcpy(data, &p->def, sizeof p->def);
        } else
            ret = OMX_ErrorBadPortIndex;
        break;
    }
    case OMX_IndexParamAudioPcm: {
        OMX_AUDIO_PARAM_PCMMODETYPE *pcm = data;
        memcpy(pcm, &c->pcm, sizeof *pcm);
        pcm->nPortIndex = pi;
        break;
    }
    case OMX_IndexParamAudioAac: {
        OMX_AUDIO_PARAM_AACPROFILETYPE *aac = data;
        OMX_U32 size = aac->nSize;
        memset(aac, 0, sizeof *aac);
        aac->nSize = size;
        aac->nVersion.nVersion = 0x00020101;
        aac->nPortIndex = pi;
        aac->nChannels = 2;
        aac->nSampleRate = 48000;
        aac->eAACProfile = 1;
        aac->eAACStreamFormat = 1;
        break;
    }
    case OMX_IndexParamAudioMp3: {
        OMX_AUDIO_PARAM_MP3TYPE *mp3 = data;
        OMX_U32 size = mp3->nSize;
        memset(mp3, 0, sizeof *mp3);
        mp3->nSize = size;
        mp3->nVersion.nVersion = 0x00020101;
        mp3->nPortIndex = pi;
        mp3->nChannels = 2;
        mp3->nSampleRate = 48000;
        break;
    }
    default:
        ret = OMX_LG ? OMX_ErrorNotImplemented : OMX_ErrorUnsupportedIndex;
        break;
    }
    pthread_mutex_unlock(&c->lock);
    return ret;
}

static OMX_ERRORTYPE set_parameter(OMX_HANDLETYPE h, OMX_INDEXTYPE index, OMX_PTR data)
{
    struct comp *c = comp_of(h);
    if (!c || !data)
        return OMX_ErrorBadParameter;
    OMX_ERRORTYPE ret = OMX_ErrorNone;
    pthread_mutex_lock(&c->lock);
    switch (index) {
    case OMX_IndexParamPortDefinition: {
        const OMX_PARAM_PORTDEFINITIONTYPE *d = data;
        struct port *p = port_of(c, d->nPortIndex);
        if (!p) {
            ret = OMX_ErrorBadPortIndex;
            break;
        }
        if (d->nBufferCountActual >= p->def.nBufferCountMin && d->nBufferCountActual <= MAX_BUFFERS)
            p->def.nBufferCountActual = d->nBufferCountActual;
        if (d->nBufferSize > p->def.nBufferSize)
            p->def.nBufferSize = d->nBufferSize;
        if (c->desc->kind == VDEC && d->nPortIndex == 0) {
            p->def.format.video.eCompressionFormat = d->format.video.eCompressionFormat;
            p->def.format.video.nFrameWidth = d->format.video.nFrameWidth;
            p->def.format.video.nFrameHeight = d->format.video.nFrameHeight;
            enum codec vc = d->format.video.eCompressionFormat == OMX_VIDEO_CodingAVC ? C_H264
                            : d->format.video.eCompressionFormat == CODING_HEVC       ? C_HEVC
                            : d->format.video.eCompressionFormat == OMX_VIDEO_CodingMPEG2
                                ? C_MPEG2
                                : c->desc->codec;
            pthread_mutex_lock(&stream_lock);
            video_codec = vc;
            video_width = d->format.video.nFrameWidth;
            video_height = d->format.video.nFrameHeight;
            pthread_mutex_unlock(&stream_lock);
        }
        if (c->desc->kind == ADEC && d->nPortIndex == 0) {
            p->def.format.audio.eEncoding = d->format.audio.eEncoding;
            pthread_mutex_lock(&stream_lock);
            audio_codec = c->desc->codec;
            pthread_mutex_unlock(&stream_lock);
        }
        break;
    }
#if OMX_REALTEK
    case INDEX_ROLE: {
        /* OMX_PARAM_COMPONENTROLETYPE: the role at 8; one of this component's */
        const char *role = (const char *)data + 8;
        for (size_t i = 0; i < N_DESCS; i++)
            if (!strcmp(descs[i].name, c->desc->name) && !strncmp(descs[i].role, role, NAME_LEN)) {
                c->desc = &descs[i];
                c->codec = descs[i].codec;
            }
        break;
    }
    case INDEX_RESOURCE_INFO: {
        /* the video decoder's VDEC port is the video renderer's channel; the audio components'
         * ADEC port the audio renderer's */
        const struct resource_info *r = data;
        c->resource =
            c->desc->kind == VDEC || c->desc->kind == VREND ? r->video_port : r->audio_port;
        if (c->desc->kind == VDEC) {
            pthread_mutex_lock(&stream_lock);
            video_channel = (gint32)r->video_port;
            pthread_mutex_unlock(&stream_lock);
        }
        syslog(LOG_INFO, "%s: resource information: core %u, VDEC %u, ADEC %u, mixer %u",
               c->desc->name, r->core_type, r->video_port, r->audio_port, r->mixer_port);
        break;
    }
#endif
    case OMX_IndexParamAudioPcm: {
        const OMX_AUDIO_PARAM_PCMMODETYPE *pcm = data;
        c->pcm.nChannels = pcm->nChannels ? pcm->nChannels : 2;
        c->pcm.nSamplingRate = pcm->nSamplingRate ? pcm->nSamplingRate : 48000;
        break;
    }
    case OMX_IndexParamAudioAac: {
        const OMX_AUDIO_PARAM_AACPROFILETYPE *aac = data;
        pthread_mutex_lock(&stream_lock);
        audio_codec = C_AAC;
        audio_rate = (int)aac->nSampleRate;
        audio_channels = (int)aac->nChannels;
        pthread_mutex_unlock(&stream_lock);
        break;
    }
    case OMX_IndexParamAudioMp3:
        pthread_mutex_lock(&stream_lock);
        audio_codec = C_MP3;
        pthread_mutex_unlock(&stream_lock);
        break;
#if !OMX_REALTEK && !OMX_LG
    case INDEX_MSTAR_RESOURCE_INFO:
        /* the video decoder's resource information: 9 for VDEC port 0, else 0 (port 1); the
         * same index with 2 or 0 later is the trick mode (ignored) */
        c->resource = *(OMX_U32 *)data;
        if (c->desc->kind == VDEC && (c->resource == 9 || c->resource == 0)) {
            pthread_mutex_lock(&stream_lock);
            video_channel = c->resource == 9 ? 0 : 1;
            pthread_mutex_unlock(&stream_lock);
            syslog(LOG_INFO, "%s: resource information %u: VDEC %d", c->desc->name, c->resource,
                   c->resource == 9 ? 0 : 1);
        }
        break;
    case INDEX_AUDIO_RESOURCE:
        c->resource = *(OMX_U32 *)data;
        break;
#endif
    default:
        /* PTS mode, maximum size, live streaming, trick mode...: nothing to do here; LG's
         * components answer NotImplemented */
        if (OMX_LG)
            ret = OMX_ErrorNotImplemented;
        break;
    }
    pthread_mutex_unlock(&c->lock);
    return ret;
}

#if OMX_LG
/* LG's: the clock's times, the resource information, and what the client sets that means nothing
 * here (the video decoder's trick mode, the audio renderer's mute); the rest NotImplemented, as
 * the stock components answer it. */
static OMX_ERRORTYPE get_config(OMX_HANDLETYPE h, OMX_INDEXTYPE index, OMX_PTR data)
{
    struct comp *c = comp_of(h);
    if (!c || !data)
        return OMX_ErrorBadParameter;
    OMX_ERRORTYPE ret = OMX_ErrorNotImplemented;
    pthread_mutex_lock(&c->lock);
    if (c->desc->kind == CLOCK)
        ret = clock_get_config(c, index, data);
    else if (index == INDEX_RESOURCE_INFO) {
        struct resource_info *r = data;
        r->audio_port = c->rinfo.audio_port;
        r->video_port = c->rinfo.video_port;
        ret = OMX_ErrorNone;
    }
    pthread_mutex_unlock(&c->lock);
    return ret;
}

static OMX_ERRORTYPE set_config(OMX_HANDLETYPE h, OMX_INDEXTYPE index, OMX_PTR data)
{
    struct comp *c = comp_of(h);
    if (!c || !data)
        return OMX_ErrorBadParameter;
    OMX_ERRORTYPE ret = OMX_ErrorNotImplemented;
    gboolean update = FALSE;
    pthread_mutex_lock(&c->lock);
    if (c->desc->kind == CLOCK) {
        ret = clock_set_config(c, index, data);
        update = c->update;
    } else if (index == INDEX_RESOURCE_INFO) {
        /* the video renderer's VDEC port is its channel; the audio renderer's ADEC port its */
        const struct resource_info *r = data;
        c->rinfo = *r;
        c->resource =
            c->desc->kind == VDEC || c->desc->kind == VREND ? r->video_port : r->audio_port;
        if (c->desc->kind == VDEC || c->desc->kind == VREND) {
            pthread_mutex_lock(&stream_lock);
            video_channel = (gint32)r->video_port;
            pthread_mutex_unlock(&stream_lock);
        }
        syslog(LOG_INFO, "%s: resource information: ADEC %u, VDEC %u", c->desc->name, r->audio_port,
               r->video_port);
        ret = OMX_ErrorNone;
    } else if ((c->desc->kind == VDEC && index == INDEX_TRICK_MODE) ||
               (c->desc->kind == AREND && index == INDEX_AUDIO_MUTE))
        ret = OMX_ErrorNone;
    pthread_mutex_unlock(&c->lock);
    if (ret != OMX_ErrorNone)
        syslog(LOG_DEBUG, "%s: config 0x%x not implemented", c->desc->name, index);
    if (update) /* for the client's buffer, on the clock's thread */
        post(c, M_CHECK, 0, 0, NULL);
    return ret;
}
#else
static OMX_ERRORTYPE get_config(OMX_HANDLETYPE h, OMX_INDEXTYPE index, OMX_PTR data)
{
    (void)h;
    (void)index;
    (void)data;
    return OMX_ErrorUnsupportedIndex;
}

static OMX_ERRORTYPE set_config(OMX_HANDLETYPE h, OMX_INDEXTYPE index, OMX_PTR data)
{
    struct comp *c = comp_of(h);
    if (!c || !data)
        return OMX_ErrorBadParameter;
#if !OMX_REALTEK
    if (index == INDEX_HAVE_AUDIO_DECODER) {
        pthread_mutex_lock(&c->lock);
        c->have_decoder = *(OMX_U32 *)data != 0;
        pthread_mutex_unlock(&c->lock);
    }
#else
    (void)index;
#endif
    return OMX_ErrorNone;
}
#endif

static OMX_ERRORTYPE get_extension_index(OMX_HANDLETYPE h, OMX_STRING name, OMX_INDEXTYPE *index)
{
    (void)h;
    (void)name;
    (void)index;
    return OMX_ErrorUnsupportedIndex;
}

static OMX_ERRORTYPE get_state(OMX_HANDLETYPE h, OMX_STATETYPE *state)
{
    struct comp *c = comp_of(h);
    if (!c || !state)
        return OMX_ErrorBadParameter;
    pthread_mutex_lock(&c->lock);
    *state = c->state;
    pthread_mutex_unlock(&c->lock);
    return OMX_ErrorNone;
}

#if OMX_LG
/* OMX_TUNNELSETUPTYPE */
struct tunnel_setup {
    OMX_U32 flags, supplier;
};

/* LG's: the tunnels the client sets up, a decoder's output to its renderer's input (the decoder
 * supplies the buffers, lend()) and the clock's outputs to the renderers' clock inputs (no buffers
 * here: the renderers read the clock, clock_view()). peer NULL: the port's tunnel torn down. */
static OMX_ERRORTYPE tunnel_request(OMX_HANDLETYPE h, OMX_U32 port, OMX_HANDLETYPE peer,
                                    OMX_U32 peer_port, void *setup)
{
    struct comp *c = comp_of(h), *o = comp_of(peer);
    struct port *p = c ? port_of(c, port) : NULL;
    if (!p)
        return OMX_ErrorBadPortIndex;
    if (o && (peer_port >= o->nports || o->ports[peer_port].def.eDir == p->def.eDir ||
              o->ports[peer_port].def.eDomain != p->def.eDomain))
        return OMX_ErrorPortsNotCompatible;
    pthread_mutex_lock(&c->lock);
    p->peer = o;
    p->peer_port = peer_port;
    if (o && setup && p->def.eDir == OMX_DirOutput)
        ((struct tunnel_setup *)setup)->supplier = 2; /* OMX_BufferSupplyOutput */
    /* the audio renderer behind an audio decoder: the decoder's stream (open_port()) */
    if (o && c->desc->kind == AREND && port == 0 && o->desc->kind == ADEC) {
        c->have_decoder = TRUE;
        pthread_mutex_lock(&stream_lock);
        audio_codec = o->desc->codec;
        pthread_mutex_unlock(&stream_lock);
    }
    pthread_mutex_unlock(&c->lock);
    syslog(LOG_INFO, "%s: port %u %s %s port %u", c->desc->name, port,
           o ? "tunnelled to" : "untunnelled", o ? o->desc->name : "-", peer_port);
    return OMX_ErrorNone;
}
#else
static OMX_ERRORTYPE tunnel_request(OMX_HANDLETYPE h, OMX_U32 port, OMX_HANDLETYPE peer,
                                    OMX_U32 peer_port, void *setup)
{
    (void)h;
    (void)port;
    (void)peer;
    (void)peer_port;
    (void)setup;
    return OMX_ErrorTunnelingUnsupported; /* as every stock component */
}
#endif

static OMX_ERRORTYPE add_buffer(struct comp *c, OMX_BUFFERHEADERTYPE **out, OMX_U32 pi, OMX_PTR app,
                                OMX_U32 size, OMX_U8 *bytes)
{
    struct port *p = port_of(c, pi);
    if (!p || !out)
        return OMX_ErrorBadParameter;
    OMX_BUFFERHEADERTYPE *b = g_new0(OMX_BUFFERHEADERTYPE, 1);
    gboolean own = bytes == NULL;
    if (own) {
        /* never smaller than the port's buffers (Realtek's client asks for 4096-byte video
         * decoder outputs, into which a decoder here copies whole access units) */
        pthread_mutex_lock(&c->lock);
        if (size < p->def.nBufferSize)
            size = p->def.nBufferSize;
        pthread_mutex_unlock(&c->lock);
        bytes = g_try_malloc(size ? size : 1);
        if (!bytes) {
            g_free(b);
            return OMX_ErrorInsufficientResources;
        }
    }
    b->nSize = sizeof *b;
    b->nVersion.nVersion = 0x00020101;
    b->pBuffer = bytes;
    b->nAllocLen = size;
    b->pAppPrivate = app;
    if (p->def.eDir == OMX_DirInput) {
        b->nInputPortIndex = pi;
        b->nOutputPortIndex = OMX_ALL;
    } else {
        b->nOutputPortIndex = pi;
        b->nInputPortIndex = OMX_ALL;
    }
    pthread_mutex_lock(&c->lock);
    if (p->n >= MAX_BUFFERS) {
        pthread_mutex_unlock(&c->lock);
        if (own)
            g_free(bytes);
        g_free(b);
        return OMX_ErrorInsufficientResources;
    }
    p->own[p->n] = own;
    p->bufs[p->n++] = b;
    pthread_mutex_unlock(&c->lock);
    *out = b;
    post(c, M_CHECK, 0, 0, NULL);
    return OMX_ErrorNone;
}

static OMX_ERRORTYPE use_buffer(OMX_HANDLETYPE h, OMX_BUFFERHEADERTYPE **out, OMX_U32 port,
                                OMX_PTR app, OMX_U32 size, OMX_U8 *bytes)
{
    struct comp *c = comp_of(h);
    if (!c || !bytes)
        return OMX_ErrorBadParameter;
    return add_buffer(c, out, port, app, size, bytes);
}

static OMX_ERRORTYPE allocate_buffer(OMX_HANDLETYPE h, OMX_BUFFERHEADERTYPE **out, OMX_U32 port,
                                     OMX_PTR app, OMX_U32 size)
{
    struct comp *c = comp_of(h);
    if (!c)
        return OMX_ErrorBadParameter;
    return add_buffer(c, out, port, app, size, NULL);
}

static OMX_ERRORTYPE free_buffer(OMX_HANDLETYPE h, OMX_U32 pi, OMX_BUFFERHEADERTYPE *b)
{
    struct comp *c = comp_of(h);
    struct port *p = c ? port_of(c, pi) : NULL;
    if (!p || !b)
        return OMX_ErrorBadParameter;
    pthread_mutex_lock(&c->lock);
    for (unsigned i = 0; i < p->n; i++) {
        if (p->bufs[i] != b)
            continue;
        if (p->own[i])
            g_free(b->pBuffer);
        g_free(b);
        p->n--;
        p->bufs[i] = p->bufs[p->n];
        p->own[i] = p->own[p->n];
        pthread_mutex_unlock(&c->lock);
        post(c, M_CHECK, 0, 0, NULL);
        return OMX_ErrorNone;
    }
    pthread_mutex_unlock(&c->lock);
    return OMX_ErrorBadParameter;
}

static OMX_ERRORTYPE empty_this_buffer(OMX_HANDLETYPE h, OMX_BUFFERHEADERTYPE *b)
{
    struct comp *c = comp_of(h);
    if (!c || !b)
        return OMX_ErrorBadParameter;
    post(c, M_EMPTY, 0, 0, b);
    return OMX_ErrorNone;
}

static OMX_ERRORTYPE fill_this_buffer(OMX_HANDLETYPE h, OMX_BUFFERHEADERTYPE *b)
{
    struct comp *c = comp_of(h);
    if (!c || !b || c->nports < 2)
        return OMX_ErrorBadParameter;
    post(c, M_FILL, 0, 0, b);
    return OMX_ErrorNone;
}

static OMX_ERRORTYPE set_callbacks(OMX_HANDLETYPE h, OMX_CALLBACKTYPE *cb, OMX_PTR app)
{
    struct comp *c = comp_of(h);
    if (!c || !cb)
        return OMX_ErrorBadParameter;
    pthread_mutex_lock(&c->lock);
    c->cb = *cb;
    c->app = app;
    pthread_mutex_unlock(&c->lock);
    return OMX_ErrorNone;
}

static OMX_ERRORTYPE role_enum(OMX_HANDLETYPE h, OMX_U8 *role, OMX_U32 index)
{
    struct comp *c = comp_of(h);
    if (!c || !role)
        return OMX_ErrorBadParameter;
    for (size_t i = 0; i < N_DESCS; i++)
        if (!strcmp(descs[i].name, c->desc->name) && !index--) {
            snprintf((char *)role, NAME_LEN, "%s", descs[i].role);
            return OMX_ErrorNone;
        }
    return OMX_ErrorNoMore;
}

static OMX_ERRORTYPE component_version(OMX_HANDLETYPE h, OMX_STRING name, OMX_VERSIONTYPE *cv,
                                       OMX_VERSIONTYPE *sv, OMX_U8 (*uuid)[128])
{
    struct comp *c = comp_of(h);
    if (!c)
        return OMX_ErrorBadParameter;
    if (name)
        snprintf(name, NAME_LEN, "%s", c->desc->name);
    if (cv)
        cv->nVersion = 0x00000001;
    if (sv)
        sv->nVersion = 0x00020101;
    if (uuid)
        memset(uuid, 0, sizeof *uuid);
    return OMX_ErrorNone;
}

static void init_port(struct port *p, OMX_U32 index, OMX_U32 dir, OMX_U32 domain, OMX_U32 count,
                      OMX_U32 size)
{
    memset(&p->def, 0, sizeof p->def);
    p->def.nSize = sizeof p->def;
    p->def.nVersion.nVersion = 0x00020101;
    p->def.nPortIndex = index;
    p->def.eDir = dir;
    p->def.nBufferCountActual = count;
    p->def.nBufferCountMin = 2;
    p->def.nBufferSize = size;
    p->def.bEnabled = TRUE;
    p->def.eDomain = domain;
    p->def.nBufferAlignment = 4;
}

static OMX_ERRORTYPE deinit(OMX_HANDLETYPE h);

static struct comp *comp_new(const struct desc *d)
{
    struct comp *c = g_new0(struct comp, 1);
    OMX_COMPONENTTYPE *t = &c->handle;
    t->nSize = sizeof *t;
    t->nVersion.nVersion = 0x00020101;
    t->pComponentPrivate = c;
    t->GetComponentVersion = component_version;
    t->SendCommand = send_command;
    t->GetParameter = get_parameter;
    t->SetParameter = set_parameter;
    t->GetConfig = get_config;
    t->SetConfig = set_config;
    t->GetExtensionIndex = get_extension_index;
    t->GetState = get_state;
    t->ComponentTunnelRequest = tunnel_request;
    t->UseBuffer = use_buffer;
    t->AllocateBuffer = allocate_buffer;
    t->FreeBuffer = free_buffer;
    t->EmptyThisBuffer = empty_this_buffer;
    t->FillThisBuffer = fill_this_buffer;
    t->SetCallbacks = set_callbacks;
    t->ComponentDeInit = deinit;
    t->ComponentRoleEnum = role_enum;
    c->desc = d;
    c->state = OMX_StateLoaded;
    c->codec = d->codec;
    c->pcm.nSize = sizeof c->pcm;
    c->pcm.nVersion.nVersion = 0x00020101;
    c->pcm.nChannels = 2;
    c->pcm.eNumData = 0; /* signed */
    c->pcm.eEndian = 1;  /* little */
    c->pcm.bInterleaved = TRUE;
    c->pcm.nBitPerSample = 16;
    c->pcm.nSamplingRate = 48000;
    c->next = c->last_ts = c->last_delta = WEBOS_MEDIA_NONE;
    /* a video access unit fits a buffer of 2 MiB; audio frames 64 KiB */
#if OMX_LG
    /* the stock components' ports: a decoder's output and the video renderer's input carry a
     * picture descriptor there (120 bytes), here the decoder's lent buffers (lend()); the clock
     * inputs of the renderers, the clock's outputs OMX_TIME_MEDIATIMETYPE */
    switch (d->kind) {
    case CLOCK:
        c->nports = CLOCK_PORTS;
        for (unsigned i = 0; i < CLOCK_PORTS; i++)
            init_port(&c->ports[i], i, OMX_DirOutput, OMX_PortDomainOther, 4,
                      sizeof(OMX_TIME_MEDIATIMETYPE));
        c->clk_state = OMX_TIME_ClockStateStopped;
        c->scale = Q16;
        break;
    case VDEC:
        c->nports = 2;
        init_port(&c->ports[0], 0, OMX_DirInput, OMX_PortDomainVideo, 4, 0x80000);
        init_port(&c->ports[1], 1, OMX_DirOutput, OMX_PortDomainVideo, 4, 120);
        c->ports[1].def.format.video.eColorFormat = 0x13; /* OMX_COLOR_FormatYUV420Planar */
        break;
    case ADEC:
        c->nports = 2;
        init_port(&c->ports[0], 0, OMX_DirInput, OMX_PortDomainAudio, 4, 0x30000);
        init_port(&c->ports[1], 1, OMX_DirOutput, OMX_PortDomainAudio, 4, 0x30000);
        c->ports[1].def.format.audio.eEncoding = OMX_AUDIO_CodingPCM;
        break;
    case VREND:
        c->nports = 2;
        init_port(&c->ports[0], 0, OMX_DirInput, OMX_PortDomainVideo, 4, 120);
        init_port(&c->ports[1], 1, OMX_DirInput, OMX_PortDomainOther, 4,
                  sizeof(OMX_TIME_MEDIATIMETYPE));
        break;
    case AREND:
        c->nports = 2;
        init_port(&c->ports[0], 0, OMX_DirInput, OMX_PortDomainAudio, 4, 0x30000);
        c->ports[0].def.format.audio.eEncoding = OMX_AUDIO_CodingPCM;
        init_port(&c->ports[1], 1, OMX_DirInput, OMX_PortDomainOther, 4,
                  sizeof(OMX_TIME_MEDIATIMETYPE));
        break;
    }
    c->last_pts = WEBOS_MEDIA_NONE;
#else
    switch (d->kind) {
    case CLOCK:
        break;
    case VDEC:
        c->nports = 2;
        init_port(&c->ports[0], 0, OMX_DirInput, OMX_PortDomainVideo, 4, 2u << 20);
        init_port(&c->ports[1], 1, OMX_DirOutput, OMX_PortDomainVideo, 6, 2u << 20);
        break;
    case ADEC:
        c->nports = 2;
        init_port(&c->ports[0], 0, OMX_DirInput, OMX_PortDomainAudio, 8, 64u << 10);
        init_port(&c->ports[1], 1, OMX_DirOutput, OMX_PortDomainAudio, 16, 64u << 10);
        c->ports[1].def.format.audio.eEncoding = OMX_AUDIO_CodingPCM;
        break;
    case VREND:
        c->nports = 1;
        init_port(&c->ports[0], 0, OMX_DirInput, OMX_PortDomainVideo, 6, 2u << 20);
        break;
    case AREND:
        c->nports = 2;
        init_port(&c->ports[0], 0, OMX_DirInput, OMX_PortDomainAudio, 16, 64u << 10);
        c->ports[0].def.format.audio.eEncoding = OMX_AUDIO_CodingPCM;
        init_port(&c->ports[1], 1, OMX_DirOutput, OMX_PortDomainAudio, 2, 4096);
#if OMX_REALTEK
        /* the output the client never connects; and every stream it plays has an audio decoder
         * (create(AUDIO) refuses PCM) */
        c->ports[1].def.bEnabled = FALSE;
        c->have_decoder = TRUE;
#endif
        break;
    }
#endif
    pthread_mutex_init(&c->lock, NULL);
    pthread_condattr_t attr;
    pthread_condattr_init(&attr);
    pthread_condattr_setclock(&attr, CLOCK_MONOTONIC); /* mono_clock()'s, for tell_heard() */
    pthread_cond_init(&c->cond, &attr);
    pthread_condattr_destroy(&attr);
    media_port_init(&c->port);
    if (pthread_create(&c->thread, NULL, worker, c)) {
        media_port_clear(&c->port);
        g_free(c);
        return NULL;
    }
    return c;
}

static OMX_ERRORTYPE deinit(OMX_HANDLETYPE h)
{
    struct comp *c = comp_of(h);
    if (!c)
        return OMX_ErrorBadParameter;
    post(c, M_QUIT, 0, 0, NULL);
    pthread_join(c->thread, NULL);
    while (c->head) {
        struct msg *m = c->head;
        c->head = m->next;
        g_free(m);
    }
    close_port(c);
    media_port_clear(&c->port);
#if OMX_LG
    /* its tunnels: the other ends forget it (the client frees components in Loaded, when nothing
     * goes through them) */
    for (unsigned i = 0; i < c->nports; i++) {
        struct port *p = &c->ports[i];
        struct comp *o = p->peer;
        if (o && p->peer_port < o->nports) {
            pthread_mutex_lock(&o->lock);
            if (o->ports[p->peer_port].peer == c)
                o->ports[p->peer_port].peer = NULL;
            pthread_mutex_unlock(&o->lock);
        }
        for (unsigned j = 0; j < p->n_lent; j++) {
            g_free(p->lent[j]->pBuffer);
            g_free(p->lent[j]);
        }
    }
#endif
    for (unsigned i = 0; i < c->nports; i++)
        for (unsigned j = 0; j < c->ports[i].n; j++) {
            if (c->ports[i].own[j])
                g_free(c->ports[i].bufs[j]->pBuffer);
            g_free(c->ports[i].bufs[j]);
        }
    pthread_cond_destroy(&c->cond);
    pthread_mutex_destroy(&c->lock);
    syslog(LOG_INFO, "%s: freed", c->desc->name);
    g_free(c);
    return OMX_ErrorNone;
}

/* ---- the core ---- */

/* The entry points' names: MStar's have an MS_ prefix (and DeInit), Realtek's are the standard
 * ones (with Deinit, as the stock core spells it) */
#if OMX_REALTEK || OMX_LG
#define CORE(name)  OMX_##name
#define CORE_DEINIT OMX_Deinit
#else
#define CORE(name)  MS_OMX_##name
#define CORE_DEINIT MS_OMX_DeInit
#endif

API OMX_ERRORTYPE CORE(Init)(void)
{
    return OMX_ErrorNone;
}

API OMX_ERRORTYPE CORE_DEINIT(void)
{
    return OMX_ErrorNone;
}

/* each name once */
API OMX_ERRORTYPE CORE(ComponentNameEnum)(OMX_STRING name, OMX_U32 len, OMX_U32 index)
{
    if (!name)
        return OMX_ErrorBadParameter;
    for (size_t i = 0; i < N_DESCS; i++)
        if ((!i || strcmp(descs[i].name, descs[i - 1].name)) && !index--) {
            snprintf(name, len, "%s", descs[i].name);
            return OMX_ErrorNone;
        }
    return OMX_ErrorNoMore;
}

/* the component of the name in its first role, until the client sets another */
API OMX_ERRORTYPE CORE(GetHandle)(OMX_HANDLETYPE *h, OMX_STRING name, OMX_PTR app,
                                  OMX_CALLBACKTYPE *cb)
{
    if (!h || !name)
        return OMX_ErrorBadParameter;
    for (size_t i = 0; i < N_DESCS; i++) {
        if (strcmp(name, descs[i].name))
            continue;
        struct comp *c = comp_new(&descs[i]);
        if (!c)
            return OMX_ErrorInsufficientResources;
        if (cb)
            c->cb = *cb;
        c->app = app;
        c->handle.pApplicationPrivate = app;
        *h = &c->handle;
        syslog(LOG_INFO, "%s: %s (%s)", __func__, name, descs[i].role);
        return OMX_ErrorNone;
    }
    syslog(LOG_WARNING, "%s: no component %s", __func__, name);
    return OMX_ErrorComponentNotFound;
}

API OMX_ERRORTYPE CORE(FreeHandle)(OMX_HANDLETYPE h)
{
    return h ? ((OMX_COMPONENTTYPE *)h)->ComponentDeInit(h) : OMX_ErrorBadParameter;
}

/* The standard core's: the output's tunnel request, then the input's with the setup the output
 * filled in; the output's undone if the input refuses (MStar's and Realtek's components refuse
 * the first). */
API OMX_ERRORTYPE CORE(SetupTunnel)(OMX_HANDLETYPE out, OMX_U32 out_port, OMX_HANDLETYPE in,
                                    OMX_U32 in_port)
{
    struct {
        OMX_U32 flags, supplier;
    } setup = {0, 0};
    if (!out || !in)
        return OMX_ErrorBadParameter;
    OMX_COMPONENTTYPE *o = out, *i = in;
    OMX_ERRORTYPE err = o->ComponentTunnelRequest(out, out_port, in, in_port, &setup);
    if (err != OMX_ErrorNone)
        return err;
    err = i->ComponentTunnelRequest(in, in_port, out, out_port, &setup);
    if (err != OMX_ErrorNone)
        o->ComponentTunnelRequest(out, out_port, NULL, 0, NULL);
    return err;
}

API OMX_ERRORTYPE CORE(TearDownTunnel)(OMX_HANDLETYPE out, OMX_HANDLETYPE in)
{
    (void)out;
    (void)in;
    return OMX_ErrorNone;
}

/* names NULL: the count of components with the role; else up to *count names (128 bytes each). */
API OMX_ERRORTYPE CORE(GetComponentsOfRole)(OMX_STRING role, OMX_U32 *count, OMX_U8 **names)
{
    OMX_U32 n = 0;
    if (!role || !count)
        return OMX_ErrorBadParameter;
    for (size_t i = 0; i < N_DESCS; i++) {
        if (strcmp(role, descs[i].role))
            continue;
        if (names) {
            if (n >= *count)
                break;
            snprintf((char *)names[n], NAME_LEN, "%s", descs[i].name);
        }
        n++;
    }
    *count = n;
    return OMX_ErrorNone;
}

API OMX_ERRORTYPE CORE(GetRolesOfComponent)(OMX_STRING name, OMX_U32 *count, OMX_U8 **roles)
{
    OMX_U32 n = 0;
    if (!name || !count)
        return OMX_ErrorBadParameter;
    for (size_t i = 0; i < N_DESCS; i++) {
        if (strcmp(name, descs[i].name))
            continue;
        if (roles) {
            if (n >= *count)
                break;
            snprintf((char *)roles[n], NAME_LEN, "%s", descs[i].role);
        }
        n++;
    }
    *count = n;
    return n ? OMX_ErrorNone : OMX_ErrorComponentNotFound;
}
