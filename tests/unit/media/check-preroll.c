// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* A paused pipeline's prerolled frame is shown (host/media/decode/frame.c, preroll): the guest's
 * sink sends the one frame it prerolls and nothing more until it plays, and the codec holds that
 * frame back (B-frame reordering, frame threads), so without the drain the window stayed black
 * after a seek while paused until playing again. Through the whole engine (decoder_create's
 * thread, decoder_submit, decoder_tick), in software: at the start, after a flush, then playing
 * on with every picture decoded once; a playing stream is not drained. Prints TAP; exit status 0
 * only if every check passed. */
#include "../../../host/media/decode/decode-priv.h"
#include "fallback-streams.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define PICTURES 16
#define FRAME_NS 40000000ll /* the stream's 25 fps */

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

/* the stream cut into access units, as an alignment=au source sends them (check-fallback.c) */
static unsigned split(const unsigned char *data, size_t size, AVPacket **out, unsigned max)
{
    AVCodecParserContext *parser = av_parser_init(AV_CODEC_ID_H264);
    AVCodecContext *ctx = avcodec_alloc_context3(avcodec_find_decoder(AV_CODEC_ID_H264));
    unsigned count = 0;
    const uint8_t *p = data;
    int left = (int)size;
    for (;;) {
        uint8_t *au = NULL;
        int au_size = 0;
        int used = av_parser_parse2(parser, ctx, &au, &au_size, p, left, AV_NOPTS_VALUE,
                                    AV_NOPTS_VALUE, 0);
        p += used;
        left -= used;
        if (au_size && count < max) {
            out[count] = av_packet_alloc();
            av_new_packet(out[count], au_size);
            memcpy(out[count]->data, au, (size_t)au_size);
            count++;
        }
        if (!left && !au_size) {
            if (!p)
                break;
            p = NULL; /* drain the last access unit */
        }
    }
    av_parser_close(parser);
    avcodec_free_context(&ctx);
    return count;
}

static struct decoder *d;
static struct stream *s;

static void submit(unsigned type, const void *payload, uint32_t size)
{
    struct webos_media_header h = {.type = (uint16_t)type, .size = size};
    h.mono = h.clock = mono_ns(); /* the pipeline clock is the guest's monotonic one */
    if (decoder_submit(d, 0, &h, payload, mono_ns()))
        ok(0, "submit %u", type);
}

static void state(int playing)
{
    struct webos_media_state st = {.playing = (uint32_t)playing,
                                   .base_time = 0, /* every frame long due when playing */
                                   .pause_rt = playing ? NONE : 0,
                                   .rate = 1};
    submit(WEBOS_MEDIA_STATE, &st, sizeof st);
}

/* access unit i (decode order; a raw stream has no pts but the keyframe's, 0, first in both) */
static void buffer(AVPacket **aus, unsigned i)
{
    size_t size = sizeof(struct webos_media_buffer) + (size_t)aus[i]->size;
    unsigned char *b = calloc(1, size);
    struct webos_media_buffer mb = {.pts = i ? NONE : 0,
                                    .dts = (int64_t)i * FRAME_NS,
                                    .duration = FRAME_NS,
                                    .stream_time = NONE,
                                    .flags = i ? 0 : WEBOS_MEDIA_KEYFRAME};
    memcpy(b, &mb, sizeof mb);
    memcpy(b + sizeof mb, aus[i]->data, (size_t)aus[i]->size);
    submit(WEBOS_MEDIA_BUFFER, b, (uint32_t)size);
    free(b);
}

/* ticks for up to ms: whether a picture is shown (the stream's current one) */
static int shown_within(int ms)
{
    for (int t = 0; t < ms; t += 5) {
        decoder_tick(d, 0);
        pthread_mutex_lock(&s->lock);
        int have = s->current != NULL;
        pthread_mutex_unlock(&s->lock);
        if (have)
            return 1;
        nanosleep(&(struct timespec){0, 5000000}, NULL);
    }
    return 0;
}

static void settle(int ms)
{
    for (int t = 0; t < ms; t += 5) {
        decoder_tick(d, 0);
        nanosleep(&(struct timespec){0, 5000000}, NULL);
    }
}

static unsigned long long decoded(void)
{
    pthread_mutex_lock(&s->lock);
    unsigned long long v = s->decoded;
    pthread_mutex_unlock(&s->lock);
    return v;
}

static void open_stream(void)
{
    struct webos_media_open o = {.kind = WEBOS_MEDIA_VIDEO};
    submit(WEBOS_MEDIA_OPEN, &o, sizeof o);
    static const char caps[] =
        "video/x-h264, stream-format=(string)byte-stream, alignment=(string)au";
    submit(WEBOS_MEDIA_CAPS, caps, sizeof caps);
}

int main(void)
{
    AVPacket *aus[64];
    unsigned count = split(one_h264, sizeof one_h264, aus, 64);
    ok(count == PICTURES, "%u access units", count);
    d = decoder_create(1, "none", 1);
    s = &d->streams[0];

    /* a session that starts paused: its prerolled keyframe */
    open_stream();
    state(0);
    buffer(aus, 0);
    ok(shown_within(2000), "paused at the start: the prerolled picture shown");

    /* a seek while paused: the flush drops the picture, the new preroll is shown */
    submit(WEBOS_MEDIA_FLUSH, NULL, 0);
    state(0);
    buffer(aus, 0);
    int again = shown_within(2000);
    pthread_mutex_lock(&s->lock);
    int64_t pts = s->current ? s->current->pts : NONE;
    pthread_mutex_unlock(&s->lock);
    ok(again && pts == 0, "paused after a flush: the prerolled picture shown (pts %lld)",
       (long long)pts);

    /* playing on from there: every picture once, none given twice by the drain's replay */
    unsigned long long before = decoded();
    state(1);
    for (unsigned i = 1; i < count; i++)
        buffer(aus, i);
    submit(WEBOS_MEDIA_EOS, NULL, 0);
    settle(500);
    unsigned long long got = decoded() - before;
    ok(got + 1 == PICTURES, "played on: %llu more pictures decoded after the prerolled one, of %d",
       got, PICTURES - 1);
    pthread_mutex_lock(&s->lock);
    unsigned kept = s->npre;
    pthread_mutex_unlock(&s->lock);
    ok(kept == 0, "no packets kept once pictures came (%u)", kept);
    submit(WEBOS_MEDIA_CLOSE, NULL, 0);

    /* playing: nothing drained, the codec's pictures come with the packets after it */
    open_stream();
    state(1);
    buffer(aus, 0);
    settle(400);
    pthread_mutex_lock(&s->lock);
    unsigned drained = s->pre_drained, pre = s->npre;
    pthread_mutex_unlock(&s->lock);
    ok(pre == 1 && drained == 0, "playing: no drain (%u packets kept, %u drained)", pre, drained);
    submit(WEBOS_MEDIA_CLOSE, NULL, 0);

    decoder_destroy(d);
    for (unsigned i = 0; i < count; i++)
        av_packet_free(&aus[i]);
    printf("1..%d\n", n);
    return failed ? 1 : 0;
}
