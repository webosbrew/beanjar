// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#define _POSIX_C_SOURCE 200809L
#include "stream-proto.h"
#include <stdio.h>
#include <string.h>

static void put_u16(unsigned char *p, unsigned v)
{
    p[0] = (unsigned char)v;
    p[1] = (unsigned char)(v >> 8);
}

static void put_u32(unsigned char *p, uint32_t v)
{
    for (int i = 0; i < 4; i++)
        p[i] = (unsigned char)(v >> (8 * i));
}

int stream_video_request(char *line, int *bitrate)
{
    char *save = NULL, *word = strtok_r(line, " \t", &save);
    if (!word || strcmp(word, "h264"))
        return -1;
    *bitrate = STREAM_BITRATE_DEFAULT;
    while ((word = strtok_r(NULL, " \t", &save))) {
        char tail;
        if (sscanf(word, "bitrate=%d%c", bitrate, &tail) != 1 || *bitrate < STREAM_BITRATE_MIN ||
            *bitrate > STREAM_BITRATE_MAX)
            return -1;
    }
    return 0;
}

void stream_video_header(unsigned char h[STREAM_VIDEO_HEADER], unsigned width, unsigned height,
                         unsigned fps, uint32_t bitrate, const char *encoder)
{
    memset(h, 0, STREAM_VIDEO_HEADER);
    memcpy(h, "BJVI", 4);
    put_u32(h + 4, STREAM_VIDEO_HEADER);
    put_u16(h + 8, width);
    put_u16(h + 10, height);
    put_u16(h + 12, fps); /* a u16: a panel may be above 255 Hz */
    put_u16(h + 14, STREAM_VIDEO_H264);
    put_u32(h + 16, bitrate);
    size_t n = strlen(encoder);
    memcpy(h + 20, encoder, n < 11 ? n : 11);
}

void stream_video_unit(unsigned char head[STREAM_VIDEO_UNIT], uint32_t length, int key,
                       uint64_t timestamp)
{
    put_u32(head, length);
    put_u32(head + 4, key ? STREAM_VIDEO_KEY : 0);
    put_u32(head + 8, (uint32_t)timestamp);
    put_u32(head + 12, (uint32_t)(timestamp >> 32));
}

int stream_audio_request(const char *line)
{
    return !strcmp(line, "pcm") ? STREAM_AUDIO_PCM : !strcmp(line, "opus") ? STREAM_AUDIO_OPUS : 0;
}

void stream_audio_header(unsigned char h[STREAM_AUDIO_HEADER], int format)
{
    memset(h, 0, STREAM_AUDIO_HEADER);
    memcpy(h, "BJAU", 4);
    put_u32(h + 4, STREAM_AUDIO_HEADER);
    put_u32(h + 8, STREAM_AUDIO_RATE);
    put_u16(h + 12, 2);
    put_u16(h + 14, (unsigned)format);
}
