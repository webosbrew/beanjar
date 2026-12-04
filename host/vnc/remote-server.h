// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef VNC_REMOTE_SERVER_H
#define VNC_REMOTE_SERVER_H
struct wv;
struct remote_server;
/* --remote-local: the remote's buttons, touches and pointer on an owner-only unix socket at path,
 * in `beanjar remote pipe`'s line protocol (remote.h), for a viewer on another machine (ssh -W).
 * rotation_file (run/rotation, NULL for a model that does not turn to portrait) is watched for
 * "rotation N" lines; touch: the model has a touch screen. NULL, errno set, when it cannot listen.
 */
struct remote_server *remote_server_new(const char *path, struct wv *v, const char *rotation_file,
                                        int touch);
/* Ends the clients, releasing what they hold, and removes the socket. */
void remote_server_free(struct remote_server *s);
#endif
