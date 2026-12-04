// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef VIEWER_REMOTE_H
#define VIEWER_REMOTE_H
/* A VM on another host as the viewer's source (docs/dev/architecture/viewer.md, "A VM on another
 * host"): instead of QEMU's display, the picture beanjar-vnc composes there (video windows, OSD
 * and LG's cursor in one) as H.264, its mixed sound as Opus or PCM, and the input through the
 * same host's pipes. The front end runs `beanjar vnc video-pipe`, `vnc audio-pipe`, `vnc pipe`
 * and `remote pipe` for HOST/NAME and gives the core one end of a socket for each (the
 * remote-video, remote-audio, remote-rfb and remote-input options); everything else is here:
 *
 * - picture: a thread reads the units and decodes them with libavcodec, on the hardware decoder
 *   where one opens (hwdec: auto, none or an FFmpeg device type; frames are downloaded) and in
 *   software otherwise; the newest picture waits for the main loop, which draws it into the
 *   core's source texture (a decoded picture replaced before it was drawn is counted, not shown);
 * - sound: a thread decodes Opus (libavcodec) or takes PCM and queues it on an SDL device,
 *   playing from 40 ms queued, dropping packets past 200 ms;
 * - keys, the pointer, its buttons and the wheel: RFB (QEMU's extended key events, PointerEvent)
 *   on beanjar-vnc's local socket, its pictures paused, as the web viewer's noVNC sends them;
 * - the remote's buttons and touches: remote pipe's lines, which also report the guest's
 *   rotation; while the picture is turned the pointer too ("pointer"), and no wheel, as the web
 *   viewer does. */
#include <GLES2/gl2.h>

struct remote;
struct remote_config {
    int video_fd, audio_fd, rfb_fd, input_fd; /* -1: none */
    int bitrate;                              /* kbit/s asked for; 0: beanjar-vnc's default */
    const char *hwdec;                        /* NULL: auto */
    int probe_ms;             /* > 0: the latency probe (remote.c, "probe") every probe_ms */
    void (*wake)(void *data); /* from the threads: a picture is waiting, or the stream ended */
    void *data;
};
/* Starts the threads and the main loop's watches (default context). NULL with a message on stderr
 * when the video socket is missing. */
struct remote *remote_open(const struct remote_config *cfg);
/* Main thread, GL current: the newest decoded picture drawn into tex (RGBA, made width x height,
 * top row at the texture's last row, as a GL render leaves it). 1 if there was one. */
int remote_picture(struct remote *r, GLuint tex, int *width, int *height);
/* A primary draw (wv_render, wv_frame) at now (monotonic us): the picture's first is counted
 * for its latency. */
void remote_drawn(struct remote *r, long long now);
/* The stream's end, with why (NULL while it plays). */
const char *remote_ended(struct remote *r);
/* The guest's rotation as remote pipe last reported it (degrees), -1 before any. */
int remote_rotation(struct remote *r);
/* Input. Coordinates are in the stream's pixels (the composed picture beanjar-vnc encodes). */
void remote_key(struct remote *r, unsigned qnum, int down);
void remote_ir(struct remote *r, unsigned code, int down);
void remote_motion(struct remote *r, int x, int y);      /* sent at the next remote_flush */
void remote_buttons(struct remote *r, unsigned buttons); /* bit 0 left, 1 middle, 2 right */
void remote_wheel(struct remote *r, int steps);          /* notches, positive up */
/* The picture is shown turned: the pointer goes as remote pipe's lines, the wheel is dropped. */
void remote_turned(struct remote *r, int turned);
unsigned remote_buttons_held(struct remote *r);
void remote_touch(struct remote *r, unsigned kind, unsigned slot, int x, int y);
void remote_release(struct remote *r);
/* From the poll: a pending pointer move sent. */
void remote_flush(struct remote *r);
/* "remote_units", "remote_decoded", "remote_shown", "remote_replaced", "remote_errors",
 * "remote_hw" (1 on a hardware decoder), "remote_audio_packets", "remote_underruns", ...; the
 * link's (the status bar's link field, beanjar_ui/viewer/link.py): "remote_late" (pictures drawn
 * over 50 ms after their unit came), "remote_echoes" (remote pipe's echoes answered, one a
 * second), "remote_echo_us" (the last one's round trip), "remote_echo_wait_ms" (how long the one
 * outstanding has waited, 0: none), "remote_echo_age_ms" (since the last answer, or the open),
 * "remote_pipes_open" (RFB and remote pipe still open, 0 to 2); -1 for another name. */
long remote_counter(struct remote *r, const char *name);
/* Stops the threads, closes the sockets, prints the counters and the latency. */
void remote_close(struct remote *r);
#endif
