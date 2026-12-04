// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef VNC_REMOTE_H
#define VNC_REMOTE_H
#include <stddef.h>

/* The line protocol of `beanjar remote pipe` (host/core/beanjar/display/pipe.py, remote_pipe), as
 * beanjar-vnc speaks it on --remote-local's socket: a viewer on another machine reaches it with
 * ssh -W, so the host runs no Python for it. Lines in, lines out:
 *   down CODE | up CODE                    a remote button edge, an IR data code (0x7c, 124) or a
 *                                          Japanese remote's extended code (0xdb30). Key names
 *                                          are the Python pipe's layout: not known here.
 *   touch KIND SLOT X Y [WxH]              KIND begin, move, end or cancel; X Y in the guest
 *                                          display's pixels, or in a frame of WxH, the picture
 *                                          letterboxed into it
 *   pointer X Y BUTTONS WxH                the tablet at X Y of a WxH frame, BUTTONS a mask (<= 7)
 *   "ready" (at the start), "error: ..." for a line it cannot do, "rotation N" (a model that
 *   turns to portrait) at the start and at each change of the guest's rotation.
 * At the end of the stream what the session holds is released: the button, the pointer's buttons
 * and the touches that are down.
 * This file has no I/O of its own: the session calls what the front end gives it in struct
 * remote_ops (remote-server.c: the core's calls), and answers into a buffer. */
#define REMOTE_TOUCH_SLOTS 10 /* QEMU's, and LG libim's */
#define REMOTE_LINE_MAX    256
#define REMOTE_READY       "ready\n" /* the first line, as a client connects */

struct remote_ops {
    /* a remote button edge: 0 when it was sent */
    int (*ir)(void *user, unsigned code, int down);
    /* the guest's display size: 1 when there is a picture yet */
    int (*display)(void *user, unsigned *width, unsigned *height);
    /* the tablet at x, y of the display, then the buttons' mask (bit 0 left, 1 middle, 2 right) */
    void (*pointer)(void *user, unsigned x, unsigned y, unsigned buttons);
    /* a touch (kind 0 begin, 1 move, 2 end, 3 cancel) at x, y of the display */
    void (*touch)(void *user, unsigned kind, unsigned slot, unsigned x, unsigned y);
    void *user;
    int has_touch; /* the VM's model has a touch screen */
};

struct remote_session {
    const struct remote_ops *ops;
    int held;         /* the IR code that is down, -1 none */
    unsigned buttons; /* the pointer's buttons held, and where it is */
    unsigned at_x, at_y;
    unsigned down; /* touch slots down (a bit each), and where each is */
    unsigned touch_at[REMOTE_TOUCH_SLOTS][2];
    int rotation; /* the last angle said, -1 none yet */
};

void remote_session_init(struct remote_session *s, const struct remote_ops *ops);
/* One line (no newline) in. What to say back is written into out (n bytes) with its newline:
 * the length, 0 for nothing. */
size_t remote_session_line(struct remote_session *s, const char *line, char *out, size_t n);
/* The guest's rotation as it reports it now (degrees, 0 before its first report): "rotation N"
 * into out when it is not the one said last, else 0. */
size_t remote_session_rotation(struct remote_session *s, int angle, char *out, size_t n);
/* The end of the stream: the held button, buttons and touches released. */
void remote_session_release(struct remote_session *s);

/* The last "rotation=N" line of text (run/rotation, rotation.py), N 0, 90, 180 or 270; -1 when
 * there is none. */
int remote_rotation_parse(const char *text, size_t length);
/* The TV picture's box in a frame of fw x fh pixels, the display of sw x sh letterboxed into it
 * (host/core/beanjar/display/framing.py picture_box). */
void remote_picture_box(unsigned fw, unsigned fh, unsigned sw, unsigned sh, int *x, int *y, int *w,
                        int *h);
#endif
