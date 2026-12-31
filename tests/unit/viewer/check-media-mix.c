// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The virtual AMP: master gain and mute on the viewer's final media mix.
 * Links the real media.c (plus its frame/ipc companions for the linker) and
 * drives fill() directly: no GL context, no sockets, no threads of its own.
 * Usage is the twin of tests/integration/media-helper's PCM checks, at the other end. */
#include "../../../host/viewer/core/media.c"

#include <assert.h>
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>

#define FRAMES 8
#define WHEN   1000000000ll

static struct media m;

static void add_stream(int n, float sample)
{
    struct stream *s = &m.streams[n];
    pthread_mutex_init(&s->lock, NULL);
    pthread_cond_init(&s->cond, NULL);
    s->m = &m;
    s->info.kind = WEBOS_MEDIA_AUDIO;
    s->open = 1;
    s->eos = 1;
    s->have_state = 1;
    s->have_delta = 1;
    s->state.playing = 1;
    s->state.base_time = 0;
    s->offset.start = 1;
    struct chunk *chunk = calloc(1, sizeof *chunk + FRAMES * 2 * sizeof(float));
    assert(chunk);
    chunk->next = NULL;
    chunk->rt = WHEN - 2000; /* 2 us late: within nudge limits, copied straight */
    chunk->frames = FRAMES;
    chunk->pos = 0;
    for (int i = 0; i < FRAMES * 2; i++)
        chunk->data[i] = sample;
    s->ahead = s->atail = chunk;
    s->aqueued = (int64_t)FRAMES * 1000000000 / OUT_RATE;
}

static void setup(double volume, int mute)
{
    memset(&m, 0, sizeof m);
    m.cfg.volume = volume;
    m.cfg.mute = mute;
    m.tv_gain = 0x10000; /* as media_open leaves it */
    m.tv_applied = 1.0f;
    pthread_mutex_init(&m.audio_lock, NULL);
    add_stream(0, 0.5f);
}

static void check(const float *out, float want, const char *what)
{
    for (int i = 0; i < FRAMES * 2; i++)
        if (out[i] != want) {
            fprintf(stderr, "FAIL %s: sample %d is %f, want %f\n", what, i, out[i], want);
            assert(out[i] == want);
        }
    printf("PASS %s\n", what);
}

/* a digital output session on port n: chunks of `frames` frames, channel c at (c + 1) / 16, each
 * starting at_frame frames after WHEN */
static void add_digital(int n)
{
    struct stream *s = &m.streams[n];
    add_stream(n, 0);
    free(s->ahead);
    s->ahead = s->atail = NULL;
    s->aqueued = 0;
    s->info.output = WEBOS_MEDIA_OUTPUT_DIGITAL;
}

static void digital_chunk(int n, int channels, uint32_t mask, int at_frame, int frames)
{
    struct stream *s = &m.streams[n];
    struct chunk *c = malloc(sizeof *c + (size_t)frames * (size_t)channels * sizeof(float));
    assert(c);
    *c = (struct chunk){.rt = WHEN + (int64_t)at_frame * 1000000000 / OUT_RATE,
                        .frames = frames,
                        .channels = channels,
                        .mask = mask};
    for (int i = 0; i < frames * channels; i++)
        c->data[i] = (float)(i % channels + 1) / 16;
    if (s->atail)
        s->atail->next = c;
    else
        s->ahead = c;
    s->atail = c;
    s->aqueued += (int64_t)frames * 1000000000 / OUT_RATE;
}

static uint32_t le32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

/* the whole file; its data chunk's frames at *data */
static size_t read_wav(const char *path, uint8_t *buf, size_t cap, const float **data,
                       unsigned *channels)
{
    FILE *f = fopen(path, "rb");
    assert(f);
    size_t n = fread(buf, 1, cap, f);
    fclose(f);
    assert(n > 44 && !memcmp(buf, "RIFF", 4) && le32(buf + 4) == n - 8);
    *channels = buf[22];
    uint32_t fmt = le32(buf + 16);
    size_t at = 20 + fmt;
    assert(!memcmp(buf + at, "data", 4) && le32(buf + at + 4) == n - at - 8);
    *data = (const float *)(buf + at + 8);
    return (n - at - 8) / (4 * *channels);
}

static void digital_cases(void)
{
    static uint8_t buf[1 << 20];
    char dir[] = "/tmp/check-viewer-mix-XXXXXX", prefix[64], path[96];
    float out[480 * 2];
    const float *data;
    unsigned ch;
    assert(mkdtemp(dir));
    snprintf(prefix, sizeof prefix, "%s/d", dir);

    /* beside the speakers' session: never heard, and whatever the AMP and the TV volume do, the
     * recording has the session's own samples */
    setup(0.5, 1);
    m.cfg.wav_digital = prefix;
    add_digital(1);
    media_tv_gain(&m, 0);
    m.tv_applied = 0;
    digital_chunk(1, 6, 0x3f, 0, 240);
    digital_chunk(1, 6, 0x3f, 480, 240); /* 240 frames missing before it */
    for (int block = 0; block < 2; block++) {
        fill(&m, out, 480, WHEN + block * 10000000ll);
        for (int i = 0; i < 480 * 2; i++)
            assert(out[i] == 0);
    }
    assert(!m.streams[1].ahead && m.streams[1].aqueued == 0); /* drained */
    recording_close(&m.streams[1]);
    snprintf(path, sizeof path, "%s-0-6ch.wav", prefix);
    size_t frames = read_wav(path, buf, sizeof buf, &data, &ch);
    assert(ch == 6 && frames == 720);
    assert(buf[20] == 0xfe && buf[21] == 0xff && le32(buf + 40) == 0x3f); /* extensible, mask */
    for (size_t i = 0; i < frames; i++)
        for (unsigned c = 0; c < 6; c++)
            assert(data[6 * i + c] == (i >= 240 && i < 480 ? 0.0f : (float)(c + 1) / 16));
    unlink(path);
    printf("PASS a digital session is recorded, not heard, gaps as silence\n");

    /* unmuted: still only the speakers' session is heard */
    setup(1.0, 0);
    add_digital(1);
    digital_chunk(1, 2, 0x3, 0, FRAMES);
    fill(&m, out, FRAMES, WHEN);
    check(out, 0.5f, "a digital session adds nothing to the mix");
    assert(!m.streams[1].ahead && m.streams[1].audio_frames == FRAMES); /* no recording asked */

    /* two channels: a plain float header; what is past when it starts is not in it, what is not
     * yet due waits */
    setup(1.0, 0);
    m.cfg.wav_digital = prefix;
    add_digital(1);
    digital_chunk(1, 2, 0x3, -240, 480);
    digital_chunk(1, 2, 0x3, 4800, 240);
    fill(&m, out, 480, WHEN);
    assert(m.streams[1].ahead && m.streams[1].ahead->pos == 0); /* the later one */
    recording_close(&m.streams[1]);
    snprintf(path, sizeof path, "%s-0-2ch.wav", prefix);
    frames = read_wav(path, buf, sizeof buf, &data, &ch);
    assert(ch == 2 && frames == 240 && buf[20] == 3 && le32(buf + 16) == 16);
    unlink(path);
    free_frames(&m.streams[1]);
    printf("PASS a digital recording starts at the first due sample\n");

    /* the player's bound on recordings */
    setup(1.0, 0);
    m.cfg.wav_digital = prefix;
    m.digital_files = DIGITAL_FILES_MAX;
    add_digital(1);
    digital_chunk(1, 2, 0x3, 0, FRAMES);
    fill(&m, out, FRAMES, WHEN);
    assert(!m.streams[1].rec.file && !m.streams[1].ahead);
    printf("PASS no recording past the bound, the queue still drains\n");
    assert(!rmdir(dir));
}

/* the guest names the times: a chunk days, or as far as the type goes, from the time due is not
 * yet played (kept) or long past (dropped), and touches nothing beside the block and the chunk */
static void far_times(void)
{
    static const int64_t off[] = {
        384307168202282 - 83400, /* times 48000: 2^64 less 4e9, 4 frames before the block */
        60 * 3600 * 1000000000ll, 200 * 3600 * 1000000000ll, 1ll << 62, INT64_MAX - 2 * WHEN};
    float out[FRAMES * 2];
    for (size_t i = 0; i < 2 * sizeof off / sizeof *off; i++)
        for (int dig = 0; dig < 2; dig++) {
            int past = i & 1;
            setup(1.0, 0);
            if (dig) {
                add_digital(0);
                digital_chunk(0, 6, 0x3f, 0, FRAMES);
            }
            m.streams[0].ahead->rt = past ? WHEN - off[i / 2] : WHEN + off[i / 2];
            fill(&m, out, FRAMES, WHEN);
            check(out, 0.0f, dig ? "digital, far time" : past ? "long past" : "far ahead");
            assert(past ? !m.streams[0].ahead : m.streams[0].ahead && !m.streams[0].ahead->pos);
        }
    /* the state's base time is the guest's too */
    setup(1.0, 0);
    m.streams[0].state.base_time = INT64_MIN;
    fill(&m, out, FRAMES, WHEN);
    check(out, 0.0f, "extreme base time");

    /* and so are both, for a recording: the chunk is due, its place in the file counts from it */
    char dir[] = "/tmp/check-viewer-far-XXXXXX", prefix[64], path[96];
    assert(mkdtemp(dir));
    snprintf(prefix, sizeof prefix, "%s/d", dir);
    setup(1.0, 0);
    m.cfg.wav_digital = prefix;
    add_digital(0);
    digital_chunk(0, 6, 0x3f, 0, FRAMES);
    digital_chunk(0, 6, 0x3f, 0, FRAMES);
    m.streams[0].state.base_time = WHEN - INT64_MAX;
    m.streams[0].ahead->rt = INT64_MAX;
    m.streams[0].atail->rt = INT64_MIN;
    fill(&m, out, FRAMES, WHEN);
    assert(!m.streams[0].ahead);
    recording_close(&m.streams[0]);
    snprintf(path, sizeof path, "%s-0-6ch.wav", prefix);
    assert(!unlink(path) && !rmdir(dir));
    printf("PASS extreme times recorded\n");
}

int main(void)
{
    float out[FRAMES * 2];
    far_times();
    setup(1.0, 0);
    fill(&m, out, FRAMES, WHEN);
    check(out, 0.5f, "unity mix passes PCM through");
    assert(m.streams[0].audio_frames == FRAMES);
    assert(m.streams[0].underruns == 0 && m.streams[0].nudges == 0);

    setup(0.5, 0);
    fill(&m, out, FRAMES, WHEN);
    check(out, 0.25f, "master gain 0.5 halves the mix");

    setup(1.0, 1);
    fill(&m, out, FRAMES, WHEN);
    check(out, 0.0f, "mute silences the mix while consuming");
    assert(m.streams[0].audio_frames == FRAMES);

    /* the TV's volume: the gain the guest's sound card applies (Q16), held from block to block */
    setup(1.0, 0);
    media_tv_gain(&m, 0x8000);
    m.tv_applied = 0.5f; /* already there: no ramp */
    fill(&m, out, FRAMES, WHEN);
    check(out, 0.25f, "TV volume at Q16 0x8000 halves the mix");

    /* on top of the virtual AMP's volume */
    setup(0.5, 0);
    media_tv_gain(&m, 0x8000);
    m.tv_applied = 0.5f;
    fill(&m, out, FRAMES, WHEN);
    check(out, 0.125f, "TV volume and the virtual AMP multiply");

    /* the TV muted (gain 0) silences while still consuming */
    setup(1.0, 0);
    media_tv_gain(&m, 0);
    m.tv_applied = 0.0f;
    fill(&m, out, FRAMES, WHEN);
    check(out, 0.0f, "TV mute silences the mix");
    assert(m.streams[0].audio_frames == FRAMES);

    /* values above unity are unity, as on the guest's card */
    media_tv_gain(&m, 0x20000);
    assert(m.tv_gain == 0x10000);

    /* a change ramps over one block to the new gain, then holds */
    setup(1.0, 0);
    media_tv_gain(&m, 0);
    fill(&m, out, FRAMES, WHEN);
    for (int i = 0; i < FRAMES; i++) {
        float want = 0.5f * (1.0f - (float)(i + 1) / FRAMES);
        assert(fabsf(out[2 * i] - want) < 1e-6f && out[2 * i] == out[2 * i + 1]);
        assert(i == 0 || out[2 * i] < out[2 * (i - 1)]);
    }
    assert(out[2 * FRAMES - 1] == 0.0f && m.tv_applied == 0.0f);
    printf("PASS a TV volume change ramps over one block\n");

    /* the gain applies to the sum before it is clipped: 0.75 + 0.75 at 0.5 is 0.75, not 0.5 */
    memset(&m, 0, sizeof m);
    m.cfg.volume = 0.5;
    m.tv_gain = 0x10000;
    m.tv_applied = 1.0f;
    pthread_mutex_init(&m.audio_lock, NULL);
    add_stream(0, 0.75f);
    add_stream(1, 0.75f);
    fill(&m, out, FRAMES, WHEN);
    check(out, 0.75f, "master gain applies before the clip");
    digital_cases();
    return 0;
}
