// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The first picture (include/webos-media.h, host/media/decode/frame.c first_picture): a session
 * whose OPEN carries WEBOS_MEDIA_OPEN_PICTURE_NOTICE gets one PICTURE {LAST, no picture} naming
 * the first shown BUFFER after OPEN and after each FLUSH, sent only once a picture of the session
 * has been decoded; a session without the flag gets nothing. Through the whole engine
 * (decoder_create's thread, decoder_submit, decoder_tick), in software, paused as a prerolling
 * sink is. Prints TAP; exit status 0 only if every check passed. */
#include "../../../host/media/decode/decode-priv.h"
#include "fallback-streams.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define FRAME_NS 40000000ll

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

/* the stream cut into access units, as the decoders' whole frames come (check-preroll.c) */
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
            p = NULL;
        }
    }
    av_parser_close(parser);
    avcodec_free_context(&ctx);
    return count;
}

static struct decoder *d;
static struct stream *s;
static uint32_t seq;

/* what came back: the answers, and the pictures decoded when each came */
static struct {
    pthread_mutex_t lock;
    unsigned count, bad;
    uint32_t input[8];
    unsigned long long decoded[8];
} got = {.lock = PTHREAD_MUTEX_INITIALIZER};

static void reply(void *ctx, unsigned port, unsigned char *m, size_t len)
{
    (void)ctx;
    const struct webos_media_header *h = (const void *)m;
    const struct webos_media_picture *p = (const void *)(m + sizeof *h);
    pthread_mutex_lock(&s->lock);
    unsigned long long dec = s->decoded;
    pthread_mutex_unlock(&s->lock);
    pthread_mutex_lock(&got.lock);
    if (port || len != sizeof *h + sizeof *p || h->type != WEBOS_MEDIA_PICTURE ||
        h->check != webos_media_check(h) || p->flags != WEBOS_MEDIA_PICTURE_LAST || p->format)
        got.bad++;
    else if (got.count < 8) {
        got.input[got.count] = p->input;
        got.decoded[got.count++] = dec;
    }
    pthread_mutex_unlock(&got.lock);
    free(m);
}

static uint32_t submit(unsigned type, uint16_t flags, const void *payload, uint32_t size)
{
    struct webos_media_header h = {
        .type = (uint16_t)type, .flags = flags, .size = size, .sequence = ++seq};
    h.mono = h.clock = mono_ns();
    if (decoder_submit(d, 0, &h, payload, mono_ns()))
        ok(0, "submit %u", type);
    return h.sequence;
}

static void paused(void)
{
    struct webos_media_state st = {.playing = 0, .base_time = 0, .pause_rt = 0, .rate = 1};
    submit(WEBOS_MEDIA_STATE, 0, &st, sizeof st);
}

static uint32_t buffer(AVPacket **aus, unsigned i, uint32_t flags)
{
    size_t size = sizeof(struct webos_media_buffer) + (size_t)aus[i]->size;
    unsigned char *b = calloc(1, size);
    struct webos_media_buffer mb = {.pts = i ? NONE : 0,
                                    .dts = (int64_t)i * FRAME_NS,
                                    .duration = FRAME_NS,
                                    .stream_time = NONE,
                                    .flags = flags | (i ? 0 : WEBOS_MEDIA_KEYFRAME)};
    memcpy(b, &mb, sizeof mb);
    memcpy(b + sizeof mb, aus[i]->data, (size_t)aus[i]->size);
    uint32_t sq = submit(WEBOS_MEDIA_BUFFER, 0, b, (uint32_t)size);
    free(b);
    return sq;
}

static unsigned answers_within(unsigned want, int ms)
{
    for (int t = 0; t < ms; t += 5) {
        decoder_tick(d, 0);
        pthread_mutex_lock(&got.lock);
        unsigned c = got.count;
        pthread_mutex_unlock(&got.lock);
        if (c >= want)
            return c;
        nanosleep(&(struct timespec){0, 5000000}, NULL);
    }
    pthread_mutex_lock(&got.lock);
    unsigned c = got.count;
    pthread_mutex_unlock(&got.lock);
    return c;
}

static void open_stream(uint16_t flags)
{
    struct webos_media_open o = {.kind = WEBOS_MEDIA_VIDEO};
    submit(WEBOS_MEDIA_OPEN, flags, &o, sizeof o);
    static const char caps[] = "video/x-h264, format=(string)H264, container=(string)ES";
    submit(WEBOS_MEDIA_CAPS, 0, caps, sizeof caps);
}

int main(void)
{
    AVPacket *aus[64];
    unsigned count = split(one_h264, sizeof one_h264, aus, 64);
    ok(count >= 4, "%u access units", count);
    d = decoder_create(1, "none", 1);
    s = &d->streams[0];
    decoder_set_reply(d, reply, NULL);

    /* opted in, prerolling: the one buffer the sink sends is answered once its picture exists */
    open_stream(WEBOS_MEDIA_OPEN_PICTURE_NOTICE);
    paused();
    uint32_t first = buffer(aus, 0, 0);
    unsigned c = answers_within(1, 2000);
    ok(c == 1 && got.input[0] == first && got.decoded[0] >= 1 && !got.bad,
       "the first buffer answered after its picture (%u answers, input %u of %u, %llu decoded)", c,
       got.input[0], first, got.decoded[0]);
    /* the buffers after it: no more answers */
    buffer(aus, 1, 0);
    buffer(aus, 2, 0);
    ok(answers_within(2, 300) == 1, "nothing for the buffers after it");

    /* a flush: the first buffer after it is answered again, a decode-only one before it is not
     * the one named */
    submit(WEBOS_MEDIA_FLUSH, 0, NULL, 0);
    paused();
    buffer(aus, 0, WEBOS_MEDIA_DECODE_ONLY);
    uint32_t after = buffer(aus, 1, 0);
    c = answers_within(2, 2000);
    ok(c == 2 && got.input[1] == after && got.decoded[1] > got.decoded[0],
       "after a flush: the first shown buffer answered (%u answers, input %u of %u)", c,
       got.input[1], after);
    submit(WEBOS_MEDIA_CLOSE, 0, NULL, 0);

    /* without the flag: never answered */
    open_stream(0);
    paused();
    buffer(aus, 0, 0);
    buffer(aus, 1, 0);
    ok(answers_within(3, 500) == 2, "a session without the flag gets no answer");
    submit(WEBOS_MEDIA_CLOSE, 0, NULL, 0);

    /* a stream the host cannot decode: no picture, so no answer (the sink's bound applies) */
    open_stream(WEBOS_MEDIA_OPEN_PICTURE_NOTICE);
    static const char none[] = "video/x-avs2";
    submit(WEBOS_MEDIA_CAPS, 0, none, sizeof none);
    paused();
    buffer(aus, 0, 0);
    ok(answers_within(3, 500) == 2 && !got.bad, "undecodable: no answer");
    submit(WEBOS_MEDIA_CLOSE, 0, NULL, 0);

    decoder_destroy(d);
    for (unsigned i = 0; i < count; i++)
        av_packet_free(&aus[i]);
    printf("1..%d\n", n);
    return failed ? 1 : 0;
}
