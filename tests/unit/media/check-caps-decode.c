// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The media helper's routing of caps to FFmpeg decoders (host/media/decode/caps.c), one check per
 * format: a short real sample, made by the ffmpeg command (FFMPEG, default "ffmpeg") or here for
 * raw PCM, goes through the helper's own path (caps_codec, open_codec, caps_prepare,
 * decode_packet) and must decode without an error, to the amplitude it was made with. A format
 * this machine cannot make a sample of (no encoder or muxer for it: CAVS, AVS, VVC, VP6, Cook,
 * WMA Lossless, VC-1) is checked for its mapping and for a decoder of that id in the FFmpeg
 * build. Formats FFmpeg has no decoder for (AC-4, MPEG-H, IAMF, AVS2) must be refused cleanly.
 * Links the full FFmpeg build, as the pinned helper build holds only the decoders it was made
 * with. Prints TAP; exit status 0 only if every check passed. */
#include "../../../host/media/decode/decode-priv.h"

#include <libavformat/avformat.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int n, failed;
static void ok(int cond, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    printf("%s %d - ", cond ? "ok" : "not ok", ++n);
    vprintf(fmt, ap);
    printf("\n");
    va_end(ap);
    failed += !cond;
}

static struct stream *S;
static const char *dir;

static int id_of(const char *caps)
{
    struct codec_params p;
    caps_codec(caps, &p);
    av_free(p.extradata);
    return p.id;
}

/* ---- the packets of a sample ---- */

struct sample {
    AVPacket *pk[256];
    int n, rate, channels, width, height, block_align;
    char hex[512]; /* the demuxer's codec data */
    int extra;     /* its size */
};

static void sample_free(struct sample *m)
{
    for (int i = 0; i < m->n; i++)
        av_packet_free(&m->pk[i]);
    m->n = 0;
}

/* The first audio or video stream of a file, its packets in nanoseconds. */
static int sample_load(struct sample *m, const char *path)
{
    memset(m, 0, sizeof *m);
    AVFormatContext *fc = NULL;
    if (avformat_open_input(&fc, path, NULL, NULL) < 0)
        return -1;
    if (avformat_find_stream_info(fc, NULL) < 0 || !fc->nb_streams) {
        avformat_close_input(&fc);
        return -1;
    }
    AVStream *st = fc->streams[0];
    AVCodecParameters *cp = st->codecpar;
    m->rate = cp->sample_rate;
    m->channels = cp->ch_layout.nb_channels;
    m->width = cp->width;
    m->height = cp->height;
    m->block_align = cp->block_align;
    m->extra = cp->extradata_size;
    for (int i = 0; i < cp->extradata_size && i < 250; i++)
        sprintf(m->hex + 2 * i, "%02x", cp->extradata[i]);
    AVPacket *pkt = av_packet_alloc();
    while (m->n < 256 && av_read_frame(fc, pkt) >= 0) {
        if (pkt->stream_index == 0 && pkt->size > 0) {
            AVPacket *c = av_packet_alloc();
            av_packet_ref(c, pkt);
            c->pts = pkt->pts == AV_NOPTS_VALUE
                         ? AV_NOPTS_VALUE
                         : av_rescale_q(pkt->pts, st->time_base, (AVRational){1, 1000000000});
            m->pk[m->n++] = c;
        }
        av_packet_unref(pkt);
    }
    av_packet_free(&pkt);
    avformat_close_input(&fc);
    return m->n ? 0 : -1;
}

static int sh(const char *fmt, ...)
{
    char cmd[1024], line[900];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    const char *ff = getenv("FFMPEG");
    snprintf(cmd, sizeof cmd, "%s -v error -y %s", ff && *ff ? ff : "ffmpeg", line);
    return system(cmd);
}

/* ---- through the helper's path ---- */

struct result {
    int opened;
    unsigned long long decoded, errors;
    float peak;
};

static int no_pts; /* run() sends every buffer without a timestamp */

static struct result run(const char *caps, AVPacket *const *pk, int count, int prefix)
{
    struct result r = {0};
    AVFrame *f = av_frame_alloc();
    S->caps = strdup(caps);
    S->decoded = S->errors = 0;
    open_codec(S, caps, 0);
    r.opened = S->ctx != NULL;
    for (int i = 0; r.opened && i < count; i++) {
        /* a buffer as the guest sends it: prefix bytes the caps' format has in front */
        int size = pk[i]->size + prefix;
        uint8_t *buf = av_mallocz((size_t)size + AV_INPUT_BUFFER_PADDING_SIZE);
        memcpy(buf + prefix, pk[i]->data, (size_t)pk[i]->size);
        uint8_t *body = buf, *owned = NULL;
        int body_size = caps_prepare(&S->prep, &body, size, &owned);
        AVPacket *p = av_packet_alloc();
        p->data = body;
        p->size = body_size;
        p->pts = no_pts                         ? AV_NOPTS_VALUE
                 : pk[i]->pts == AV_NOPTS_VALUE ? (int64_t)i * 20000000
                                                : pk[i]->pts;
        p->dts = p->pts;
        if (body_size > 0)
            decode_packet(S, p, f, S->generation);
        p->data = NULL;
        av_packet_free(&p);
        av_free(owned);
        av_free(buf);
    }
    if (r.opened)
        decode_packet(S, NULL, f, S->generation);
    r.decoded = S->decoded;
    r.errors = S->errors;
    for (struct chunk *c = S->ahead, *next; c; c = next) {
        next = c->next;
        for (int i = 0; i < c->frames * 2; i++)
            if (fabsf(c->data[i]) > r.peak)
                r.peak = fabsf(c->data[i]);
        free(c);
    }
    S->ahead = S->atail = NULL;
    S->aqueued = 0;
    free_frames(S);
    close_codec(S);
    free(S->caps);
    S->caps = NULL;
    av_frame_free(&f);
    return r;
}

/* An audio sample must decode to about the amplitude it was made with (0.5). */
static void audio_ok(const char *name, const char *caps, enum AVCodecID id, AVPacket *const *pk,
                     int count, int prefix, float lo, float hi)
{
    ok(id_of(caps) == (int)id, "%s: maps to %s (%s)", name, avcodec_get_name(id),
       avcodec_get_name(id_of(caps)));
    struct result r = run(caps, pk, count, prefix);
    ok(r.opened && r.decoded > 0 && r.errors == 0 && r.peak >= lo && r.peak <= hi,
       "%s: decoded %llu frames, %llu errors, peak %.3f (want %.2f to %.2f)", name, r.decoded,
       r.errors, r.peak, lo, hi);
}

/* ---- raw PCM, made here ---- */

struct pcmfmt {
    const char *caps;  /* the format's caps (after audio/x-raw, or whole when it has a slash) */
    enum AVCodecID id; /* the decoder it must reach */
    int container;     /* bytes per sample */
    int depth;         /* bits that hold the sample, at the low end of the container */
    int be, flt, uns;
    int sign_extend;
};

static void put(uint8_t *o, uint64_t v, int bytes, int be)
{
    for (int k = 0; k < bytes; k++)
        o[be ? bytes - 1 - k : k] = (uint8_t)(v >> (8 * k));
}

static void pcm_case(const struct pcmfmt *t)
{
    enum { FRAMES = 960, PACKETS = 20 };
    AVPacket *pk[PACKETS];
    for (int j = 0; j < PACKETS; j++) {
        pk[j] = av_packet_alloc();
        av_new_packet(pk[j], FRAMES * 2 * t->container);
        pk[j]->pts = AV_NOPTS_VALUE;
        for (int i = 0; i < FRAMES; i++) {
            double x = 0.5 * sin(2 * M_PI * 440.0 * (j * FRAMES + i) / 48000.0);
            for (int ch = 0; ch < 2; ch++) {
                uint8_t *o = pk[j]->data + (i * 2 + ch) * t->container;
                if (t->flt) {
                    if (t->container == 8) {
                        double d = x;
                        uint64_t u;
                        memcpy(&u, &d, 8);
                        put(o, u, 8, t->be);
                    } else {
                        float fl = (float)x;
                        uint32_t u;
                        memcpy(&u, &fl, 4);
                        put(o, u, 4, t->be);
                    }
                    continue;
                }
                int64_t v = (int64_t)llround(x * ldexp(1.0, t->depth - 1));
                if (t->uns)
                    v += (int64_t)1 << (t->depth - 1);
                else if (!t->sign_extend)
                    v &= ((int64_t)1 << t->depth) - 1;
                put(o, (uint64_t)v, t->container, t->be);
            }
        }
    }
    char caps[200];
    snprintf(caps, sizeof caps,
             "audio/x-raw, format=(string)%s, layout=(string)interleaved, "
             "rate=(int)48000, channels=(int)2",
             t->caps);
    audio_ok(t->caps, caps, t->id, pk, PACKETS, 0, 0.45f, 0.55f);
    for (int j = 0; j < PACKETS; j++)
        av_packet_free(&pk[j]);
}

static void lpcm_case(const char *name, int width, int container, enum AVCodecID id)
{
    enum { FRAMES = 960, PACKETS = 20 };
    AVPacket *pk[PACKETS];
    for (int j = 0; j < PACKETS; j++) {
        pk[j] = av_packet_alloc();
        av_new_packet(pk[j], FRAMES * 2 * container);
        pk[j]->pts = AV_NOPTS_VALUE;
        for (int i = 0; i < FRAMES; i++) {
            double x = 0.5 * sin(2 * M_PI * 440.0 * (j * FRAMES + i) / 48000.0);
            for (int ch = 0; ch < 2; ch++)
                put(pk[j]->data + (i * 2 + ch) * container,
                    (uint64_t)llround(x * ldexp(1.0, container * 8 - 1)), container, 1);
        }
    }
    char caps[200];
    snprintf(caps, sizeof caps,
             "%s, width=(int)%d, depth=(int)%d, rate=(int)48000, channels=(int)2, "
             "dynamic_range=(int)128, emphasis=(boolean)false, mute=(boolean)false",
             name, width, width);
    audio_ok(caps, caps, id, pk, PACKETS, 0, 0.45f, 0.55f);
    for (int j = 0; j < PACKETS; j++)
        av_packet_free(&pk[j]);
}

/* ---- the samples ffmpeg makes ---- */

#define SINE "-f lavfi -i \"aevalsrc=0.5*sin(2*PI*440*t)|0.5*sin(2*PI*440*t):d=0.5:s=48000\""

static int make(char *path, size_t size, const char *name)
{
    snprintf(path, size, "%s/%s", dir, name);
    return 0;
}

static void file_audio(const char *name, const char *file, const char *args, const char *caps_fmt,
                       enum AVCodecID id, int prefix, int strip, float lo, float hi, int drop_extra)
{
    char path[512];
    make(path, sizeof path, file);
    struct sample m;
    if (sh(SINE " %s \"%s\"", args, path) || sample_load(&m, path)) {
        ok(0, "%s: no sample made (%s)", name, args);
        return;
    }
    if (strip)
        for (int i = 0; i < m.n; i++) { /* the LOAS sync and length of each frame */
            m.pk[i]->data += strip;
            m.pk[i]->size -= strip;
        }
    char caps[600], hex[512];
    snprintf(hex, sizeof hex, "%s", drop_extra ? m.hex + 2 * (m.extra - drop_extra) : m.hex);
    snprintf(caps, sizeof caps, caps_fmt, m.rate, m.channels, m.block_align, hex);
    audio_ok(name, caps, id, m.pk, m.n, prefix, lo, hi);
    if (strip)
        for (int i = 0; i < m.n; i++) {
            m.pk[i]->data -= strip;
            m.pk[i]->size += strip;
        }
    sample_free(&m);
}

static void file_video(const char *name, const char *file, const char *args, const char *caps_fmt,
                       enum AVCodecID id)
{
    char path[512];
    make(path, sizeof path, file);
    struct sample m;
    if (sh("-f lavfi -i testsrc=size=64x64:rate=25 -frames:v 16 -pix_fmt yuv420p %s \"%s\"", args,
           path) ||
        sample_load(&m, path)) {
        ok(0, "%s: no sample made (%s)", name, args);
        return;
    }
    char caps[300];
    snprintf(caps, sizeof caps, caps_fmt, m.width, m.height);
    ok(id_of(caps) == (int)id, "%s: maps to %s", name, avcodec_get_name(id));
    struct result r = run(caps, m.pk, m.n, 0);
    ok(r.opened && r.decoded == 16 && r.errors == 0, "%s: decoded %llu of 16 pictures, %llu errors",
       name, r.decoded, r.errors);
    sample_free(&m);
}

/* A format with no sample here: its mapping, and a decoder of that id in this FFmpeg build. */
static void mapped(const char *caps, enum AVCodecID id)
{
    int got = id_of(caps);
    ok(got == (int)id && avcodec_find_decoder(id), "%s: maps to %s, decoder present", caps,
       avcodec_get_name(id));
}

static void unmapped(const char *caps)
{
    AVFrame *f = av_frame_alloc();
    S->caps = strdup(caps);
    open_codec(S, caps, 0);
    int refused =
        S->ctx == NULL && id_of(caps) == AV_CODEC_ID_NONE && !strcmp(S->codec_name, "none");
    free(S->caps);
    S->caps = NULL;
    close_codec(S);
    av_frame_free(&f);
    ok(refused, "%s: refused without a decoder, no crash", caps);
}

/* ---- a DECODE session's samples in the stream's own channels (WEBOS_MEDIA_S16N) ---- */

static struct native {
    int pictures, channels, rate, bad, gaps;
    int64_t first_pts, next_pts; /* the first picture's pts; where the next should start */
    uint32_t mask;
    int16_t *pcm;
    size_t frames, cap; /* frames held, and room for */
} nat;

static void native_reply(void *ctx, unsigned port, unsigned char *msg, size_t len)
{
    (void)ctx;
    (void)port;
    const struct webos_media_picture *p = (const void *)(msg + sizeof(struct webos_media_header));
    if (len >= sizeof(struct webos_media_header) + sizeof *p && p->width) {
        size_t n = (size_t)p->width * p->height;
        if (p->format != WEBOS_MEDIA_S16N || p->stride[0] != 2 * p->height ||
            (nat.pictures && (int)p->height != nat.channels) || n * 2 > len) {
            nat.bad++;
        } else {
            if (!nat.pictures)
                nat.first_pts = p->pts;
            else if (llabs(p->pts - nat.next_pts) > 1000) /* 1 us of rounding */
                nat.gaps++;
            nat.next_pts = p->pts + (int64_t)p->width * 1000000000 / (int64_t)p->stride[1];
            nat.pictures++;
            nat.channels = (int)p->height;
            nat.rate = (int)p->stride[1];
            nat.mask = p->offset[1];
            if ((nat.frames + p->width) * p->height > nat.cap) {
                nat.cap = 2 * (nat.frames + p->width) * p->height;
                nat.pcm = realloc(nat.pcm, nat.cap * sizeof *nat.pcm);
            }
            memcpy(nat.pcm + nat.frames * p->height, msg + len - n * 2, n * 2);
            nat.frames += p->width;
        }
    }
    free(msg);
}

/* the level (dBFS) of freq in channel c, Goertzel over the frames after skip */
static double tone_db(int c, double freq, size_t skip)
{
    double w = 2 * M_PI * freq / nat.rate, k = 2 * cos(w), s1 = 0, s2 = 0;
    size_t n = nat.frames - skip;
    for (size_t i = skip; i < nat.frames; i++) {
        double s0 = nat.pcm[i * nat.channels + c] / 32768.0 + k * s1 - s2;
        s2 = s1;
        s1 = s0;
    }
    double power = s1 * s1 + s2 * s2 - k * s1 * s2;
    return 20 * log10(2 * sqrt(power) / n + 1e-12);
}

/* A file of channels tones (freq[c] in channel c, at db dBFS) through a DECODE session that asks
 * for S16N: the stream's channel count, rate and mask come back, and every channel holds its own
 * tone at its level and none of the others'. */
static void native_case(const char *name, const char *file, const char *layout, int channels,
                        int rate, const double *freq, double db, const char *args,
                        const char *caps_fmt, uint32_t mask)
{
    char path[512], src[600], caps[600];
    size_t o = 0;
    o += (size_t)snprintf(src + o, sizeof src - o, "-f lavfi -i \"aevalsrc=");
    for (int c = 0; c < channels; c++)
        o += (size_t)snprintf(src + o, sizeof src - o, "%s%.5f*sin(2*PI*%.0f*t)", c ? "|" : "",
                              pow(10, db / 20), freq[c]);
    snprintf(src + o, sizeof src - o, ":d=1:s=%d:c=%s\"", rate, layout);
    make(path, sizeof path, file);
    struct sample m;
    if (sh("%s %s \"%s\"", src, args, path) || sample_load(&m, path)) {
        ok(0, "%s: no sample made (%s)", name, args);
        return;
    }
    snprintf(caps, sizeof caps, caps_fmt, m.rate, m.channels, m.block_align, m.hex);
    memset(&nat, 0, sizeof nat);
    S->dec_ret = (int)WEBOS_MEDIA_S16N;
    decoder_set_reply(S->m, native_reply, NULL);
    struct result r = run(caps, m.pk, m.n, 0);
    S->dec_ret = 0;
    decoder_set_reply(S->m, NULL, NULL);
    ok(r.opened && r.errors == 0 && !nat.bad && nat.pictures > 0 && nat.channels == channels &&
           nat.rate == rate && nat.mask == mask && nat.frames > (size_t)rate / 2,
       "%s: S16N %d pictures, %d channels (mask %#x) at %d Hz, %zu frames, %d bad", name,
       nat.pictures, nat.channels, nat.mask, nat.rate, nat.frames, nat.bad);
    if (nat.channels == channels && nat.frames > (size_t)rate / 2) {
        size_t skip = (size_t)rate / 10; /* the codec's delay and ramp */
        for (int c = 0; c < channels; c++) {
            double own = tone_db(c, freq[c], skip), other = -200;
            for (int d = 0; d < channels; d++)
                if (d != c && fabs(freq[d] - freq[c]) > 1)
                    other = fmax(other, tone_db(c, freq[d], skip));
            ok(fabs(own - db) <= 1.0 && other < db - 30,
               "%s: channel %d has %.0f Hz at %.1f dBFS (want %.1f), others at most %.1f", name, c,
               freq[c], own, db, other);
        }
    }
    if (no_pts)
        ok(nat.pictures > 0 && nat.first_pts == 0 && nat.gaps == 0,
           "%s: buffers without PTS: pictures from %lld on, %d gaps", name,
           (long long)nat.first_pts, nat.gaps);
    free(nat.pcm);
    nat.pcm = NULL;
    sample_free(&m);
}

/* ---- the rules by which a target's decoder picks an Opus stream's layout (caps.c) ---- */

/* Packets made once, each channel of the source with its own tone (in the source's WAVE order). */
enum { PK_51, PK_51_MONO, PK_3, PK_50, PK_ST, PK_ST_MONO, PK_N };
static struct sample opus_pk[PK_N];
static const double opus_51_hz[] = {300, 500, 700, 80, 1100, 1300};
static const double opus_st_hz[] = {440, 660};
/* 3.0 (FL FR FC) and 5.0 (FL FR FC BL BR) take 5.1's tones in that order, 5.0's BL BR as 4 and 5 */
static const double opus_50_hz[] = {300, 500, 700, 1100, 1300};

static int opus_samples(void)
{
    static const struct {
        const char *file, *layout;
        int channels, family;
    } make_of[PK_N] = {{"op51.ogg", "5.1", 6, 1},       /* 4 streams, 2 coupled */
                       {"op60.ogg", "5.1", 6, 255},     /* 6 mono streams */
                       {"op30.ogg", "3.0", 3, 1},       /* 2 streams: FL FR, C */
                       {"op50.ogg", "5.0", 5, 1},       /* 3 streams: FL FR, RL RR, C */
                       {"op11.ogg", "stereo", 2, 0},    /* 1 stream, coupled */
                       {"op20.ogg", "stereo", 2, 255}}; /* 2 mono streams */
    for (int k = 0; k < PK_N; k++) {
        char src[600], path[512];
        const double *hz = make_of[k].channels == 2   ? opus_st_hz
                           : make_of[k].channels == 5 ? opus_50_hz
                                                      : opus_51_hz;
        size_t o = (size_t)snprintf(src, sizeof src, "-f lavfi -i \"aevalsrc=");
        for (int c = 0; c < make_of[k].channels; c++)
            o += (size_t)snprintf(src + o, sizeof src - o, "%s0.03162*sin(2*PI*%.0f*t)",
                                  c ? "|" : "", hz[c]);
        snprintf(src + o, sizeof src - o, ":d=1:s=48000:c=%s\"", make_of[k].layout);
        make(path, sizeof path, make_of[k].file);
        if (sh("%s -c:a libopus -b:a 510k -mapping_family %d -f ogg \"%s\"", src, make_of[k].family,
               path) ||
            sample_load(&opus_pk[k], path))
            return -1;
    }
    return 0;
}

/* An OpusHead in hex: family 0 has no mapping after its 19 bytes. */
static const char *opus_hex(char *out, int channels, int rate, int family, int streams, int coupled,
                            const uint8_t *map)
{
    uint8_t h[32] = "OpusHead";
    h[8] = 1;
    h[9] = (uint8_t)channels;
    put(h + 12, (uint64_t)rate, 4, 0);
    h[18] = (uint8_t)family;
    int n = 19;
    if (family) {
        h[n++] = (uint8_t)streams;
        h[n++] = (uint8_t)coupled;
        for (int c = 0; c < channels; c++)
            h[n++] = map[c];
    }
    for (int i = 0; i < n; i++)
        sprintf(out + 2 * i, "%02x", h[i]);
    return out;
}

/* The caps as the guest's elements send them: the app's header as streamheader, and the rule. */
static const char *opus_caps(char *out, size_t size, int channels, const char *hex,
                             const char *rule, int max)
{
    size_t o =
        (size_t)snprintf(out, size, "audio/x-opus, rate=(int)48000, channels=(int)%d", channels);
    if (hex) /* a full header comes with the tags, a cut one (NDL's) alone */
        o += (size_t)snprintf(out + o, size - o, ", streamheader=(buffer)< %s%s >", hex,
                              strlen(hex) >= 38 ? ", 4f70757354616773" : "");
    if (rule)
        o += (size_t)snprintf(out + o, size - o, ", beanjar-opus-layout=(string)%s", rule);
    if (max)
        snprintf(out + o, size - o, ", beanjar-opus-max-channels=(int)%d", max);
    return out;
}

/* Decodes packets pk under caps into the stream's own channels: expect[c] is the source channel
 * whose tone output channel c must carry, and no other's. expect NULL: a layout the packets do not
 * fit, what comes of it only reported. */
static void opus_play(const char *name, int pk, const char *caps, int channels, const int *expect)
{
    const double *hz = pk >= PK_ST ? opus_st_hz : pk == PK_50 ? opus_50_hz : opus_51_hz;
    int sources = pk >= PK_ST ? 2 : pk == PK_50 ? 5 : pk == PK_3 ? 3 : 6;
    memset(&nat, 0, sizeof nat);
    S->dec_ret = (int)WEBOS_MEDIA_S16N;
    decoder_set_reply(S->m, native_reply, NULL);
    struct result r = run(caps, opus_pk[pk].pk, opus_pk[pk].n, 0);
    S->dec_ret = 0;
    decoder_set_reply(S->m, NULL, NULL);
    size_t skip = 4800;
    if (!expect) {
        printf("# %s: opened %d, %llu decoded, %llu errors, %d channels, levels", name, r.opened,
               r.decoded, r.errors, nat.channels);
        for (int c = 0; nat.frames > skip && c < nat.channels; c++) {
            double loud = -200;
            int of = -1;
            for (int d = 0; d < sources; d++) {
                double v = tone_db(c, hz[d], skip);
                if (v > loud) {
                    loud = v;
                    of = d;
                }
            }
            printf(" %d:%.0fdB(source %d)", c, loud, of);
        }
        printf("\n");
        ok(1, "%s: a layout the packets do not fit decodes without a crash", name);
    } else {
        int good = r.opened && !r.errors && nat.channels == channels && nat.frames > 24000;
        char why[200] = "";
        for (int c = 0; good && c < channels; c++) {
            double own = tone_db(c, hz[expect[c]], skip), other = -200;
            for (int d = 0; d < sources; d++)
                if (d != expect[c])
                    other = fmax(other, tone_db(c, hz[d], skip));
            if (fabs(own + 30) > 1.5 || other > -60) {
                snprintf(why, sizeof why, ": channel %d has source %d at %.1f dB, others %.1f", c,
                         expect[c], own, other);
                good = 0;
            }
        }
        ok(good, "%s: %d channels, %llu errors%s", name, nat.channels, r.errors, why);
    }
    free(nat.pcm);
    nat.pcm = NULL;
}

static void opus_refused(const char *name, const char *caps)
{
    struct codec_params p;
    caps_codec(caps, &p);
    ok(p.id == AV_CODEC_ID_NONE && !p.extradata, "%s: rejected (%s)", name, p.note);
    av_free(p.extradata);
}

static void opus_layout_is(const char *name, const char *caps, const char *note)
{
    struct codec_params p;
    caps_codec(caps, &p);
    ok(!strcmp(p.note, note), "%s: %s (want %s)", name, p.note, note);
    av_free(p.extradata);
}

static void opus_layouts(void)
{
    static const uint8_t off51[] = {0, 4, 1, 2, 3, 5}, wav51[] = {0, 1, 4, 5, 2, 3},
                         mono51[] = {0, 2, 1, 4, 5, 3}, st[] = {0, 1};
    static const int same[] = {0, 1, 2, 3, 4, 5}, wav_read[] = {0, 2, 1, 5, 3, 4};
    static const struct {
        const char *name, *rule;
        int max;
    } rules[] = {{"no rule", NULL, 0},
                 {"header-channels", "header-channels", 0},
                 {"header-channels, at most 6", "header-channels", 6},
                 {"sink-channels", "sink-channels", 6},
                 {"table", "table", 0},
                 {"header", "header", 0}};
    char h51[80], hwav[80], hmono[80], hst[80], h2m[80], caps[700], name[120];
    static const char *ndl51 = "4f70757348656164010600", *ndl2 = "4f70757348656164010200";
    opus_hex(h51, 6, 48000, 1, 4, 2, off51);
    opus_hex(hwav, 6, 48000, 1, 4, 2, wav51);
    opus_hex(hmono, 6, 48000, 1, 6, 0, mono51);
    opus_hex(hst, 2, 48000, 0, 0, 0, NULL);
    opus_hex(h2m, 2, 48000, 1, 2, 0, st);
    if (opus_samples()) {
        ok(0, "opus layouts: no samples made");
        return;
    }
#define PLAY(what, pk, hex, channels, expect)                                                      \
    do {                                                                                           \
        snprintf(name, sizeof name, "opus, %s: %s", rules[i].name, what);                          \
        opus_play(name, pk,                                                                        \
                  opus_caps(caps, sizeof caps, channels, hex, rules[i].rule, rules[i].max),        \
                  channels, expect);                                                               \
    } while (0)
    /* what ss4s and moonlight-tv send: NDL's own cut header, or Starfish's full one */
    for (unsigned i = 0; i < sizeof rules / sizeof *rules; i++) {
        int header = rules[i].rule && !strcmp(rules[i].rule, "header");
        int sink = rules[i].rule && !strcmp(rules[i].rule, "sink-channels");
        if (rules[i].rule) { /* without one, the cut header is the decoder's extradata: none */
            PLAY("5.1, NDL's header", PK_51, ndl51, 6, same);
            PLAY("stereo, NDL's header", PK_ST, ndl2, 2, same);
        }
        PLAY("5.1, a full header", PK_51, h51, 6, same);
        PLAY("stereo, a full header", PK_ST, hst, 2, same);
        /* other headers and packets */
        PLAY("5.1, no header", PK_51, NULL, 6, sink ? NULL : same);
        PLAY("stereo, no header", PK_ST, NULL, 2, same);
        PLAY("5.1, a header in WAVE order", PK_51, hwav, 6, header ? wav_read : same);
        PLAY("6 mono streams, their header", PK_51_MONO, hmono, 6, header ? same : NULL);
        PLAY("2 mono streams, their header", PK_ST_MONO, h2m, 2, header ? same : NULL);
        PLAY("2 mono streams, no header", PK_ST_MONO, NULL, 2, NULL);
    }
#undef PLAY
    /* 3 and 5 channels under the DSP's tables (3ch {0,1,2}, 5ch {0,1,4,2,3} to FL FR C RL RR):
     * standard packets come out in place */
    {
        static const int first5[] = {0, 1, 2, 3, 4};
        for (int k = PK_3; k <= PK_50; k++) {
            int channels = k == PK_3 ? 3 : 5;
            snprintf(name, sizeof name, "opus, table: %d channels", channels);
            opus_play(name, k, opus_caps(caps, sizeof caps, channels, NULL, "table", 0), channels,
                      first5);
        }
    }
    /* headers the rule "header" rejects */
    static const struct {
        const char *name;
        int channels, family, streams, coupled;
        uint8_t map[8];
    } bad[] = {{"0 streams", 2, 1, 0, 0, {0, 1}},
               {"9 streams", 2, 1, 9, 0, {0, 1}},
               {"more coupled than streams", 2, 1, 1, 2, {0, 1}},
               {"a mapping entry past the streams", 6, 1, 4, 2, {0, 4, 1, 2, 3, 6}},
               {"family 0 with 6 channels", 6, 0, 0, 0, {0}}};
    for (unsigned i = 0; i < sizeof bad / sizeof *bad; i++) {
        char hex[80];
        opus_hex(hex, bad[i].channels, 48000, bad[i].family, bad[i].streams, bad[i].coupled,
                 bad[i].map);
        opus_refused(bad[i].name, opus_caps(caps, sizeof caps, bad[i].channels, hex, "header", 0));
    }
    {
        char hex[80];
        static const uint8_t silent[] = {0, 4, 1, 2, 3, 255};
        opus_hex(hex, 6, 48000, 1, 4, 2, silent);
        opus_layout_is("a silent mapping entry", opus_caps(caps, sizeof caps, 6, hex, "header", 0),
                       "6 channels, 4 streams (2 coupled), mapping 0 4 1 2 3 255, from the header");
        snprintf(hex, sizeof hex, "%.36s", hwav); /* 18 bytes */
        opus_layout_is(
            "a header of 18 bytes", opus_caps(caps, sizeof caps, 6, hex, "header", 0),
            "6 channels, 4 streams (2 coupled), mapping 0 4 1 2 3 5, from the fixed table");
    }
    /* whose channel count, and the limit */
#define SIX   "6 channels, 4 streams (2 coupled), mapping 0 4 1 2 3 5, from the "
#define TWO   "2 channels, 1 streams (1 coupled), mapping 0 1, from the "
#define EIGHT "8 channels, 5 streams (3 coupled), mapping 0 6 1 2 3 4 5 7, from the "
    char h6[80], h6low[80], h6cd[80];
    opus_hex(h6, 6, 48000, 1, 4, 2, wav51);
    opus_hex(h6low, 6, 32000, 1, 4, 2, wav51);
    opus_hex(h6cd, 6, 44100, 1, 4, 2, wav51);
    static const char *hc = "header-channels";
    opus_layout_is("the header's channels", opus_caps(caps, sizeof caps, 2, h6, hc, 0),
                   SIX "fixed table");
    opus_layout_is("44100 Hz is usable", opus_caps(caps, sizeof caps, 2, h6cd, hc, 0),
                   SIX "fixed table");
    opus_layout_is("another rate: the caps' channels",
                   opus_caps(caps, sizeof caps, 2, h6low, hc, 0), TWO "fixed table");
    /* LG's DSP (NOTES of the disassembly): no layout for 4 or more than 6 channels */
    opus_refused("table, 4 channels", opus_caps(caps, sizeof caps, 4, NULL, "table", 0));
    opus_refused("table, 8 channels", opus_caps(caps, sizeof caps, 8, NULL, "table", 0));
    {
        struct codec_params p;
        caps_codec(opus_caps(caps, sizeof caps, 2, NULL, "table", 0), &p);
        av_free(p.extradata);
        uint8_t head_unit[] = "OpusHead\x01\x02", other[] = "\xfc\xff\xfe", *owned = NULL;
        uint8_t *a = head_unit, *b = other, *c = head_unit;
        int first = caps_prepare(&p, &a, 10, &owned), next = caps_prepare(&p, &b, 3, &owned),
            later = caps_prepare(&p, &c, 10, &owned);
        ok(first == 0 && next == 3 && later == 10,
           "table: only a first buffer starting OpusHead is dropped (%d, %d, %d)", first, next,
           later);
    }
    opus_layout_is("8 channels", opus_caps(caps, sizeof caps, 8, NULL, hc, 0), EIGHT "fixed table");
    opus_layout_is("8 channels, at most 6", opus_caps(caps, sizeof caps, 8, NULL, hc, 6),
                   SIX "fixed table");
    opus_layout_is("the sink's 8 channels",
                   opus_caps(caps, sizeof caps, 8, ndl51, "sink-channels", 6), SIX "sink");
    opus_layout_is("the sink without a header",
                   opus_caps(caps, sizeof caps, 6, NULL, "sink-channels", 6), TWO "sink");
    static const char *const named[] = {"header-channels", "sink-channels", "table", "header"};
    for (int i = 0; i < 4; i++) {
        struct codec_params p;
        snprintf(caps, sizeof caps, "audio/x-opus, rate=(int)48000, beanjar-opus-layout=(string)%s",
                 named[i]);
        caps_codec(caps, &p);
        ok(p.id == AV_CODEC_ID_OPUS && p.channels == 2 && p.extradata_size == 19 &&
               p.extradata[9] == 2,
           "opus %s: caps without channels are stereo (%s)", named[i], p.note);
        av_free(p.extradata);
    }
    opus_layout_is("table ignores the header", opus_caps(caps, sizeof caps, 2, h6, "table", 0),
                   TWO "fixed table");
#undef SIX
#undef TWO
#undef EIGHT
    for (int k = 0; k < PK_N; k++)
        sample_free(&opus_pk[k]);
}

int main(void)
{
    char tmpl[] = "/tmp/check-caps-decode.XXXXXX";
    dir = mkdtemp(tmpl);
    if (!dir) {
        printf("Bail out! no temporary directory\n");
        return 1;
    }
    av_log_set_level(AV_LOG_ERROR);

    struct decoder *m = calloc(1, sizeof *m);
    m->ports = 1;
    snprintf(m->hwdec, sizeof m->hwdec, "none");
    pthread_mutex_init(&m->hw_lock, NULL);
    S = &m->streams[0];
    S->m = m;
    S->viewer = -1;
    S->generation = 1;
    snprintf(S->preference, sizeof S->preference, "none");
    pthread_mutex_init(&S->lock, NULL);
    pthread_cond_init(&S->cond, NULL);

    /* AAC in LOAS and LATM, and raw without codec_data */
    file_audio("aac loas", "a.loas", "-c:a aac -f latm",
               "audio/mpeg, mpegversion=(int)4, stream-format=(string)loas, rate=(int)%1$d, "
               "channels=(int)%2$d, framed=(boolean)true",
               AV_CODEC_ID_AAC_LATM, 0, 0, 0.3f, 0.7f, 0);
    file_audio("aac latm", "b.loas", "-c:a aac -f latm",
               "audio/mpeg, mpegversion=(int)4, stream-format=(string)latm, rate=(int)%1$d, "
               "channels=(int)%2$d, framed=(boolean)true",
               AV_CODEC_ID_AAC_LATM, 0, 3, 0.3f, 0.7f, 0);
    file_audio("aac raw without codec_data", "c.mp4", "-c:a aac -f mp4",
               "audio/mpeg, mpegversion=(int)4, stream-format=(string)raw, rate=(int)%1$d, "
               "channels=(int)%2$d",
               AV_CODEC_ID_AAC, 0, 0, 0.3f, 0.7f, 0);
    file_audio("aac raw with codec_data", "d.mp4", "-c:a aac -f mp4",
               "audio/mpeg, mpegversion=(int)4, stream-format=(string)raw, rate=(int)%1$d, "
               "channels=(int)%2$d, codec_data=(buffer)%4$s",
               AV_CODEC_ID_AAC, 0, 0, 0.3f, 0.7f, 0);
    {
        struct codec_params p;
        caps_codec("audio/mpeg, mpegversion=(int)4, stream-format=(string)raw, rate=(int)44100, "
                   "channels=(int)2",
                   &p);
        ok(p.extradata_size == 2 && p.extradata[0] == 0x12 && p.extradata[1] == 0x10,
           "aac raw: AudioSpecificConfig of LC, 44100 Hz, stereo is 12 10 (%d bytes)",
           p.extradata_size);
        av_free(p.extradata);
        caps_codec("audio/mpeg, mpegversion=(int)4, stream-format=(string)raw, rate=(int)44100",
                   &p);
        ok(p.id == AV_CODEC_ID_NONE && !p.extradata, "aac raw without channels: refused cleanly");
        caps_codec("audio/mpeg, mpegversion=(int)4, stream-format=(string)raw, rate=(int)50000, "
                   "channels=(int)6, profile=(string)main",
                   &p);
        ok(p.extradata_size == 5 && p.extradata[0] == 0x0f && p.extradata[4] == 0x30,
           "aac raw: an unusual rate is written out (%d bytes)", p.extradata_size);
        av_free(p.extradata);
    }

    /* ALAC: the whole atom, and the bare cookie GStreamer's demuxers may give */
    file_audio("alac", "e.m4a", "-c:a alac -f ipod",
               "audio/x-alac, rate=(int)%1$d, channels=(int)%2$d, samplesize=(int)16, "
               "codec_data=(buffer)%4$s",
               AV_CODEC_ID_ALAC, 0, 0, 0.45f, 0.55f, 0);
    file_audio("alac, cookie only", "f.m4a", "-c:a alac -f ipod",
               "audio/x-alac, rate=(int)%1$d, channels=(int)%2$d, samplesize=(int)16, "
               "codec_data=(buffer)%4$s",
               AV_CODEC_ID_ALAC, 0, 0, 0.45f, 0.55f, 24);

    /* ADPCM by layout */
    file_audio("adpcm dvi", "g.wav", "-c:a adpcm_ima_wav -f wav",
               "audio/x-adpcm, layout=(string)dvi, rate=(int)%1$d, channels=(int)%2$d, "
               "block_align=(int)%3$d",
               AV_CODEC_ID_ADPCM_IMA_WAV, 0, 0, 0.4f, 0.6f, 0);
    file_audio("adpcm microsoft", "h.wav", "-c:a adpcm_ms -f wav",
               "audio/x-adpcm, layout=(string)microsoft, rate=(int)%1$d, channels=(int)%2$d, "
               "block_align=(int)%3$d",
               AV_CODEC_ID_ADPCM_MS, 0, 0, 0.4f, 0.6f, 0);
    file_audio("adpcm quicktime", "i.mov", "-c:a adpcm_ima_qt -f mov",
               "audio/x-adpcm, layout=(string)quicktime, rate=(int)%1$d, channels=(int)%2$d, "
               "block_align=(int)%3$d",
               AV_CODEC_ID_ADPCM_IMA_QT, 0, 0, 0.4f, 0.6f, 0);
    file_audio("adpcm yamaha", "j.wav", "-c:a adpcm_yamaha -f wav",
               "audio/x-adpcm, layout=(string)yamaha, rate=(int)%1$d, channels=(int)%2$d, "
               "block_align=(int)%3$d",
               AV_CODEC_ID_ADPCM_YAMAHA, 0, 0, 0.3f, 0.7f, 0);
    ok(id_of("audio/x-adpcm, layout=(string)unheard") == AV_CODEC_ID_NONE,
       "adpcm: an unknown layout has no decoder");
    ok(id_of("audio/x-adpcm") == AV_CODEC_ID_NONE, "adpcm: no layout has no decoder");

    /* LPCM: Blu-ray in transport streams, DVD in program streams (first_access, header, data) */
    file_audio("lpcm blu-ray", "k.ts", "-c:a pcm_bluray -f mpegts", "audio/x-private-ts-lpcm",
               AV_CODEC_ID_PCM_BLURAY, 0, 0, 0.45f, 0.55f, 0);
    file_audio("lpcm dvd", "l.vob", "-c:a pcm_dvd -f vob", "audio/x-private1-lpcm",
               AV_CODEC_ID_PCM_DVD, 2, 0, 0.45f, 0.55f, 0);
    lpcm_case("audio/x-lpcm", 16, 2, AV_CODEC_ID_PCM_S16BE);
    lpcm_case("audio/x-lpcm", 24, 3, AV_CODEC_ID_PCM_S24BE);
    lpcm_case("audio/x-lpcm-1", 16, 2, AV_CODEC_ID_PCM_S16BE);
    lpcm_case("audio/x-private-lg-lpcm", 16, 2, AV_CODEC_ID_PCM_S16BE);
    ok(id_of("audio/x-private2-lpcm") == AV_CODEC_ID_NONE, "lpcm: the 1394 form is unmapped");

    /* Opus: no codec data, stereo and 5.1 from the caps' mapping fields */
    file_audio("opus stereo without codec_data", "m.ogg", "-c:a libopus -f ogg",
               "audio/x-opus, rate=(int)%1$d, channels=(int)%2$d, channel-mapping-family=(int)0",
               AV_CODEC_ID_OPUS, 0, 0, 0.3f, 0.7f, 0);
    {
        char path[512];
        make(path, sizeof path, "n.ogg");
        struct sample ms;
        if (sh("-f lavfi -i \"aevalsrc=0.5*sin(2*PI*440*t)|0.5*sin(2*PI*440*t)|0.5*sin(2*PI*440*t)|"
               "0.5*sin(2*PI*440*t)|0.5*sin(2*PI*440*t)|0.5*sin(2*PI*440*t):d=0.5:s=48000:"
               "c=5.1\" -c:a libopus -mapping_family 1 -f ogg \"%s\"",
               path) ||
            sample_load(&ms, path)) {
            ok(0, "opus 5.1: no sample made");
        } else {
            audio_ok("opus 5.1 without codec_data",
                     "audio/x-opus, rate=(int)48000, channels=(int)6, "
                     "channel-mapping-family=(int)1, stream-count=(int)4, coupled-count=(int)2, "
                     "channel-mapping=(array)< 0, 4, 1, 2, 3, 5 >",
                     AV_CODEC_ID_OPUS, ms.pk, ms.n, 0, 0.4f, 1.5f);
            audio_ok("opus 5.1 with the family's own table",
                     "audio/x-opus, rate=(int)48000, channels=(int)6", AV_CODEC_ID_OPUS, ms.pk,
                     ms.n, 0, 0.4f, 1.5f);
            sample_free(&ms);
        }
        struct codec_params p;
        caps_codec("audio/x-opus, rate=(int)48000, channels=(int)6", &p);
        ok(p.extradata_size == 19 + 2 + 6 && !memcmp(p.extradata, "OpusHead", 8) &&
               p.extradata[9] == 6 && p.extradata[18] == 1 && p.extradata[19] == 4 &&
               p.extradata[20] == 2 && p.extradata[22] == 4 && p.extradata[26] == 5,
           "opus 5.1: the OpusHead has family 1, 4 streams, 2 coupled, Vorbis order (%d bytes)",
           p.extradata_size);
        av_free(p.extradata);
        caps_codec("audio/x-opus, rate=(int)48000, channels=(int)6, channel-mapping-family=(int)0",
                   &p);
        ok(p.id == AV_CODEC_ID_NONE, "opus: family 0 with 6 channels is refused");
    }

    /* the video that can be made */
    file_video("divx 3", "o.avi", "-c:v msmpeg4 -f avi",
               "video/x-divx, divxversion=(int)3, "
               "width=(int)%d, height=(int)%d",
               AV_CODEC_ID_MSMPEG4V3);
    file_video("divx 5", "p.avi", "-c:v mpeg4 -f avi",
               "video/x-divx, divxversion=(int)5, "
               "width=(int)%d, height=(int)%d",
               AV_CODEC_ID_MPEG4);

    /* raw audio, made here */
    static const struct pcmfmt pcms[] = {
        {"U16LE", AV_CODEC_ID_PCM_U16LE, 2, 16, 0, 0, 1, 0},
        {"U16BE", AV_CODEC_ID_PCM_U16BE, 2, 16, 1, 0, 1, 0},
        {"U24LE", AV_CODEC_ID_PCM_U24LE, 3, 24, 0, 0, 1, 0},
        {"U24BE", AV_CODEC_ID_PCM_U24BE, 3, 24, 1, 0, 1, 0},
        {"U32LE", AV_CODEC_ID_PCM_U32LE, 4, 32, 0, 0, 1, 0},
        {"U32BE", AV_CODEC_ID_PCM_U32BE, 4, 32, 1, 0, 1, 0},
        {"S24_32LE", AV_CODEC_ID_PCM_S32LE, 4, 24, 0, 0, 0, 1},
        {"S24_32BE", AV_CODEC_ID_PCM_S32BE, 4, 24, 1, 0, 0, 0},
        {"S20LE", AV_CODEC_ID_PCM_S24LE, 3, 20, 0, 0, 0, 0},
        {"S20BE", AV_CODEC_ID_PCM_S24BE, 3, 20, 1, 0, 0, 1},
        {"S18LE", AV_CODEC_ID_PCM_S24LE, 3, 18, 0, 0, 0, 1},
        {"S18BE", AV_CODEC_ID_PCM_S24BE, 3, 18, 1, 0, 0, 0},
        {"F64BE", AV_CODEC_ID_PCM_F64BE, 8, 64, 1, 1, 0, 0},
        {"S24LE", AV_CODEC_ID_PCM_S24LE, 3, 24, 0, 0, 0, 1}, /* unchanged */
    };
    for (unsigned i = 0; i < sizeof pcms / sizeof *pcms; i++)
        pcm_case(&pcms[i]);

    /* names and fields only: no encoder here, or none that makes a stream */
    mapped("video/x-cavs", AV_CODEC_ID_CAVS);
    mapped("video/x-gst_ff-avs", AV_CODEC_ID_AVS);
    mapped("video/x-h266, stream-format=(string)byte-stream, alignment=(string)au",
           AV_CODEC_ID_VVC);
    mapped("video/x-h266, stream-format=(string)vvc1, alignment=(string)au", AV_CODEC_ID_VVC);
    mapped("video/x-vp6", AV_CODEC_ID_VP6);
    mapped("video/x-vp6-flash", AV_CODEC_ID_VP6F);
    mapped("video/vc1", AV_CODEC_ID_VC1);
    mapped("video/x-wmv, wmvversion=(int)3, format=(string)WMVA", AV_CODEC_ID_VC1);
    mapped("video/x-wmv, wmvversion=(int)3, format=(string)WVC1", AV_CODEC_ID_VC1);
    mapped("video/x-wmv, wmvversion=(int)3, format=(string)WMV3", AV_CODEC_ID_WMV3);
    mapped("audio/ac3", AV_CODEC_ID_AC3);
    mapped("audio/x-pn-realaudio, raversion=(int)8", AV_CODEC_ID_COOK);
    mapped("audio/x-pn-realaudio, raversion=(int)1", AV_CODEC_ID_RA_144);
    mapped("audio/x-pn-realaudio, raversion=(int)2", AV_CODEC_ID_RA_288);
    mapped("audio/x-wma, wmaversion=(int)4", AV_CODEC_ID_WMALOSSLESS);
    mapped("audio/x-wma, wmaversion=(int)3", AV_CODEC_ID_WMAPRO);
    mapped("audio/x-wma, wmaversion=(int)2", AV_CODEC_ID_WMAV2);
    mapped("audio/x-adpcm, layout=(string)swf", AV_CODEC_ID_ADPCM_SWF);
    mapped("audio/x-adpcm, layout=(string)4xm", AV_CODEC_ID_ADPCM_4XM);
    mapped("audio/x-adpcm, layout=(string)g726", AV_CODEC_ID_ADPCM_G726);
    ok(id_of("audio/x-pn-realaudio, raversion=(int)9") == AV_CODEC_ID_NONE,
       "realaudio: an unknown version has no decoder");

    /* S16N, as rtk.ko's audio CPU stand-in asks: 5.1 Opus without an OpusHead (the stand-in
     * has only channels and rate), and stereo AAC at 44.1 kHz, which keeps its rate */
    {
        static const double six[] = {300, 500, 700, 80, 1100, 1300};
        static const double two[] = {440, 660};
        native_case("opus 5.1 native", "n.ogg", "5.1", 6, 48000, six, -30.0,
                    "-c:a libopus -b:a 256k",
                    "audio/x-opus, rate=(int)%1$d, channels=(int)%2$d, "
                    "channel-mapping-family=(int)1",
                    AV_CH_LAYOUT_5POINT1_BACK);
        /* NDL DirectMedia's Opus through rtk.ko: no PTS record after the stream header, so no
         * buffer has a timestamp; the samples still come back, from 0, without gaps */
        no_pts = 1;
        native_case("opus 5.1 native without PTS", "n.ogg", "5.1", 6, 48000, six, -30.0,
                    "-c:a libopus -b:a 256k",
                    "audio/x-opus, rate=(int)%1$d, channels=(int)%2$d, "
                    "channel-mapping-family=(int)1",
                    AV_CH_LAYOUT_5POINT1_BACK);
        no_pts = 0;
        native_case("aac stereo native", "o.adts", "stereo", 2, 44100, two, -30.0,
                    "-c:a aac -b:a 128k -f adts",
                    "audio/mpeg, mpegversion=(int)4, stream-format=(string)adts, rate=(int)%1$d, "
                    "channels=(int)%2$d",
                    AV_CH_LAYOUT_STEREO);
    }

    opus_layouts();

    /* no FFmpeg decoder: refused cleanly */
    unmapped("audio/x-ac4");
    unmapped("audio/x-mpegh, stream-format=(string)mhas");
    unmapped("audio/x-iamf");
    unmapped("video/x-avs2");

    printf("1..%d\n", n);
    pthread_mutex_destroy(&m->hw_lock);
    free(m);
    char cmd[600];
    snprintf(cmd, sizeof cmd, "rm -rf '%s'", dir);
    if (system(cmd))
        return 1;
    return failed ? 1 : 0;
}
