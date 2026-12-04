// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#define _GNU_SOURCE
/* --remote-local's socket (remote-server.h): each client is a remote_session (remote.c) driving the
 * core's input, on the main loop. It does what `beanjar remote pipe` does through D-Bus, with the
 * core's own calls, so the host runs no Python and no D-Bus client for a remote viewer. */
#include "remote-server.h"
#include "../viewer/core/core.h"
#include "remote.h"

#include <errno.h>
#include <fcntl.h>
#include <glib-unix.h>
#include <glib.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#define ROTATION_POLL_MS 500 /* between the looks at run/rotation (pipe.py ROTATION_POLL) */
#define ROTATION_TAIL    4096

struct client;
struct remote_server {
    struct wv *v;
    char *path, *rotation_file;
    int fd, touch;
    guint watch, rotation_timer;
    struct client *clients;
};
struct client {
    struct client *next;
    struct remote_server *s;
    int fd, skipping; /* skipping: the rest of a line that was too long */
    guint watch, timer;
    char buf[REMOTE_LINE_MAX];
    size_t len;
    struct remote_ops ops;
    struct remote_session session;
};

static int op_ir(void *user, unsigned code, int down)
{
    wv_ir(user, code, down);
    return 0;
}
static int op_display(void *user, unsigned *w, unsigned *h)
{
    return wv_display_size(user, w, h);
}
static void op_pointer(void *user, unsigned x, unsigned y, unsigned buttons)
{
    wv_pointer_abs(user, x, y, buttons);
}
static void op_touch(void *user, unsigned kind, unsigned slot, unsigned x, unsigned y)
{
    wv_touch_abs(user, kind, slot, x, y);
}

/* in_watch: called from the client's own fd watch, which its return value then removes */
static void client_close(struct client *c, int in_watch)
{
    struct remote_server *s = c->s;
    for (struct client **p = &s->clients; *p; p = &(*p)->next)
        if (*p == c) {
            *p = c->next;
            break;
        }
    remote_session_release(&c->session);
    if (!in_watch)
        g_source_remove(c->watch);
    if (c->timer)
        g_source_remove(c->timer);
    close(c->fd);
    free(c);
}

/* an answer is a few bytes: a client that does not read them is dropped, not waited for */
static int client_say(struct client *c, const char *text, size_t n)
{
    if (!n)
        return 0;
    if (send(c->fd, text, n, MSG_NOSIGNAL | MSG_DONTWAIT) != (ssize_t)n)
        return -1;
    return 0;
}

static int rotation_angle(const char *path)
{
    char buf[ROTATION_TAIL];
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    off_t size = lseek(fd, 0, SEEK_END);
    off_t from = size > ROTATION_TAIL ? size - ROTATION_TAIL : 0;
    ssize_t got = pread(fd, buf, sizeof buf, from);
    close(fd);
    return got > 0 ? remote_rotation_parse(buf, (size_t)got) : -1;
}

static gboolean rotation_tick(gpointer data)
{
    struct client *c = data;
    char out[REMOTE_LINE_MAX];
    size_t n =
        remote_session_rotation(&c->session, rotation_angle(c->s->rotation_file), out, sizeof out);
    if (client_say(c, out, n) < 0) {
        c->timer = 0;
        client_close(c, 0);
        return G_SOURCE_REMOVE;
    }
    return G_SOURCE_CONTINUE;
}

/* The guest's rotation into the core's pointer mapping (wv_pointer_turn): every client's pointer,
 * RFB's and the remote socket's, is a point of the panel's picture, which LG's libim would turn
 * (beanjar.devices.rotation.picture_turn: the picture turned (360 - angle) % 360). */
static gboolean server_rotation_tick(gpointer data)
{
    struct remote_server *s = data;
    int angle = rotation_angle(s->rotation_file);
    wv_pointer_turn(s->v, angle > 0 ? 360 - angle : 0);
    return G_SOURCE_CONTINUE;
}

static gboolean client_ready(gint fd, GIOCondition cond, gpointer data)
{
    (void)cond;
    struct client *c = data;
    char in[512];
    ssize_t got = read(fd, in, sizeof in);
    if (got < 0 && (errno == EAGAIN || errno == EINTR))
        return G_SOURCE_CONTINUE;
    if (got <= 0) {
        client_close(c, 1);
        return G_SOURCE_REMOVE;
    }
    for (ssize_t i = 0; i < got; i++) {
        if (in[i] != '\n') {
            if (c->len < sizeof c->buf - 1)
                c->buf[c->len++] = in[i];
            else
                c->skipping = 1;
            continue;
        }
        char out[REMOTE_LINE_MAX];
        size_t n;
        c->buf[c->len] = 0;
        if (c->skipping)
            n = snprintf(out, sizeof out, "error: a line of more than %zu bytes\n",
                         sizeof c->buf - 1);
        else
            n = remote_session_line(&c->session, c->buf, out, sizeof out);
        c->len = 0;
        c->skipping = 0;
        if (client_say(c, out, n) < 0) {
            client_close(c, 1);
            return G_SOURCE_REMOVE;
        }
    }
    return G_SOURCE_CONTINUE;
}

static gboolean accept_ready(gint fd, GIOCondition cond, gpointer data)
{
    (void)cond;
    struct remote_server *s = data;
    int cfd = accept4(fd, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
    if (cfd < 0)
        return G_SOURCE_CONTINUE;
    struct client *c = calloc(1, sizeof *c);
    c->s = s;
    c->fd = cfd;
    c->ops = (struct remote_ops){.ir = op_ir,
                                 .display = op_display,
                                 .pointer = op_pointer,
                                 .touch = op_touch,
                                 .user = s->v,
                                 .has_touch = s->touch};
    remote_session_init(&c->session, &c->ops);
    c->next = s->clients;
    s->clients = c;
    c->watch = g_unix_fd_add(cfd, G_IO_IN | G_IO_HUP | G_IO_ERR, client_ready, c);
    int bad = client_say(c, REMOTE_READY, strlen(REMOTE_READY)) < 0;
    if (!bad && s->rotation_file) {
        /* the first line, then each change */
        char out[REMOTE_LINE_MAX];
        size_t n =
            remote_session_rotation(&c->session, rotation_angle(s->rotation_file), out, sizeof out);
        bad = client_say(c, out, n) < 0;
        if (!bad)
            c->timer = g_timeout_add(ROTATION_POLL_MS, rotation_tick, c);
    }
    if (bad)
        client_close(c, 0);
    return G_SOURCE_CONTINUE;
}

struct remote_server *remote_server_new(const char *path, struct wv *v, const char *rotation_file,
                                        int touch)
{
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    if (strlen(path) >= sizeof addr.sun_path) {
        errno = ENAMETOOLONG;
        return NULL;
    }
    strcpy(addr.sun_path, path);
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0)
        return NULL;
    unlink(path);              /* a previous run's */
    mode_t mask = umask(0177); /* owner-only from its bind on */
    int r = bind(fd, (struct sockaddr *)&addr, sizeof addr);
    umask(mask);
    if (r < 0 || listen(fd, 8) < 0) {
        int e = errno;
        close(fd);
        errno = e;
        return NULL;
    }
    struct remote_server *s = calloc(1, sizeof *s);
    s->v = v;
    s->path = strdup(path);
    s->rotation_file = rotation_file ? strdup(rotation_file) : NULL;
    s->touch = touch;
    s->fd = fd;
    s->watch = g_unix_fd_add(fd, G_IO_IN, accept_ready, s);
    if (s->rotation_file) {
        server_rotation_tick(s);
        s->rotation_timer = g_timeout_add(ROTATION_POLL_MS, server_rotation_tick, s);
    }
    return s;
}

void remote_server_free(struct remote_server *s)
{
    if (!s)
        return;
    g_source_remove(s->watch);
    if (s->rotation_timer)
        g_source_remove(s->rotation_timer);
    close(s->fd);
    unlink(s->path);
    while (s->clients)
        client_close(s->clients, 0);
    free(s->path);
    free(s->rotation_file);
    free(s);
}
