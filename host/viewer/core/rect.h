// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
#ifndef VIEWER_RECT_H
#define VIEWER_RECT_H
/* A rectangle in pixels, top-left origin unless a caller says otherwise. Its own header so that
 * video.h builds without GLib (a bare-metal board's egl-kms shares video.c). */
struct rect {
    int x, y, w, h;
};
#endif
