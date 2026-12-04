// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef VNC_STREAM_PROTO_H
#define VNC_STREAM_PROTO_H
/* The bytes beanjar-vnc's --video-local and --audio-local sockets say, without I/O (video.h,
 * audio.h): the request lines they take and the headers they answer with, and the --local
 * socket's markers (main.c). They cross hosts (`ssh -W`), so tests/contract pins them (the
 * protocol between hosts, docs/dev/architecture/manager.md); the viewer core's reading of them is
 * remote-proto.h's. */
#include <stddef.h>
#include <stdint.h>

#define STREAM_VIDEO_HEADER    32
#define STREAM_VIDEO_UNIT      16
#define STREAM_VIDEO_H264      1
#define STREAM_VIDEO_KEY       1
#define STREAM_BITRATE_DEFAULT 10000 /* kbit/s: 720p60, the most */
#define STREAM_BITRATE_MIN     100
#define STREAM_BITRATE_MAX     50000
#define STREAM_AUDIO_HEADER    16
#define STREAM_AUDIO_RATE      48000
#define STREAM_AUDIO_PCM       1
#define STREAM_AUDIO_OPUS      2

/* The ClientCutText markers of the --local (RFB) socket, never clipboard text: pause and resume
 * that connection's picture, hide the planes of the WV_PLANE_* bits N ("beanjar:planes=N", 0 to 7)
 * and ask which are hidden ("beanjar:planes?", answered with a ServerCutText "beanjar:planes=N").
 */
#define STREAM_RFB_PAUSE      "beanjar:rfb-pause"
#define STREAM_RFB_RESUME     "beanjar:rfb-resume"
#define STREAM_RFB_PLANES     "beanjar:planes="
#define STREAM_RFB_PLANES_ASK "beanjar:planes?"

/* The video request, its newline taken off: "h264", then words "bitrate=N" (100 to 50000 kbit/s;
 * none: 10000). 0 with *bitrate, or -1. line is cut up (strtok). */
int stream_video_request(char *line, int *bitrate);
/* "BJVI", u32 32, u16 width, u16 height, u16 fps, u16 codec (1: H.264), u32 bitrate (kbit/s),
 * char encoder[12] (NUL-padded, at most 11 of its characters), all little-endian. */
void stream_video_header(unsigned char h[STREAM_VIDEO_HEADER], unsigned width, unsigned height,
                         unsigned fps, uint32_t bitrate, const char *encoder);
/* A unit's head: u32 length, u32 flags (1: keyframe), u64 timestamp (us). */
void stream_video_unit(unsigned char head[STREAM_VIDEO_UNIT], uint32_t length, int key,
                       uint64_t timestamp);
/* The audio request, its newline and surrounding blanks taken off: "pcm" or "opus"; the format
 * (STREAM_AUDIO_PCM, STREAM_AUDIO_OPUS), or 0. */
int stream_audio_request(const char *line);
/* "BJAU", u32 16, u32 48000, u16 2 (channels), u16 format. */
void stream_audio_header(unsigned char h[STREAM_AUDIO_HEADER], int format);
#endif
