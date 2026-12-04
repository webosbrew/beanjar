// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The check apps' window (smpcheck, tests/regress/ndl/ndlcheck): a full-screen transparent
 * Wayland surface, as SDL's webOS window is one (wl_shell toplevel and webOS shell surface with
 * the app's id), so that the app is the one in front and the video plane below shows through. */
#pragma once

#include <wayland-client.h>

extern struct wl_display *wlw_display;
extern struct wl_compositor *wlw_compositor;
/* webOS 5+: the exported video region of the surface (wlw_open's export_video), its interface
 * and the id the compositor gave it ("" when there is none) */
extern struct wl_proxy *wlw_exported;
extern const struct wl_interface *wlw_exported_if;
extern char wlw_window_id[64];

/* Opens the window; with export_video, on a compositor with wl_webos_foreign, also exports a
 * video region of it and waits for its id. say logs (printf-like). 0, or -1 without a window. */
int wlw_open(const char *appid, const char *title, int w, int h, int export_video,
             void (*say)(const char *fmt, ...));
/* webOS 5+: places the exported video region, source the coded size (sw x sh), destination
 * dw x dh from the screen's top left (wl_webos_exported.set_exported_window, a wl_region pair, as
 * SDL's SDL_webOSSetExportedWindow); 0, or -1 without an exported region */
int wlw_place(int sw, int sh, int dw, int dh);
/* The opcode of the interface's request name, -1 without it */
int wlw_request(const struct wl_interface *iface, const char *name);
