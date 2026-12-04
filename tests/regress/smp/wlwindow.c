// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The check apps' window (wlwindow.h). The webOS shell's interfaces are the firmware's own
 * (libwayland-webos-client), whose get_shell_surface request moved (webOS 3: after
 * get_system_pip; 4: first), so its opcode is looked up by name. */
#define _GNU_SOURCE
#include "wlwindow.h"

#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

struct wl_display *wlw_display;
struct wl_compositor *wlw_compositor;
struct wl_proxy *wlw_exported;
const struct wl_interface *wlw_exported_if;
char wlw_window_id[64];

static struct wl_shell *shell;
static struct wl_shm *shm;
static struct wl_proxy *webos_shell;
static const struct wl_interface *webos_shell_if, *webos_surface_if;
/* webOS 5+ (jhericurl, kisscurl): no ACB; the video plane is an exported window of the app's
 * surface (wl_webos_foreign/wl_webos_exported) */
static struct wl_proxy *webos_foreign;
static const struct wl_interface *webos_foreign_if;

static void global(void *data, struct wl_registry *reg, uint32_t name, const char *iface,
                   uint32_t ver)
{
    (void)data;
    (void)ver;
    if (!strcmp(iface, "wl_compositor"))
        wlw_compositor = wl_registry_bind(reg, name, &wl_compositor_interface, 1);
    else if (!strcmp(iface, "wl_shell"))
        shell = wl_registry_bind(reg, name, &wl_shell_interface, 1);
    else if (!strcmp(iface, "wl_shm"))
        shm = wl_registry_bind(reg, name, &wl_shm_interface, 1);
    else if (webos_shell_if && !strcmp(iface, "wl_webos_shell"))
        webos_shell = wl_registry_bind(reg, name, webos_shell_if, 1);
    else if (webos_foreign_if && !strcmp(iface, "wl_webos_foreign"))
        webos_foreign = wl_registry_bind(reg, name, webos_foreign_if, 1);
}

static void global_remove(void *data, struct wl_registry *reg, uint32_t name)
{
    (void)data;
    (void)reg;
    (void)name;
}

static const struct wl_registry_listener registry_listener = {global, global_remove};

static void ping(void *data, struct wl_shell_surface *ss, uint32_t serial)
{
    (void)data;
    wl_shell_surface_pong(ss, serial);
}

static void configure(void *data, struct wl_shell_surface *ss, uint32_t edges, int32_t w, int32_t h)
{
    (void)data;
    (void)ss;
    (void)edges;
    (void)w;
    (void)h;
}

static void popup_done(void *data, struct wl_shell_surface *ss)
{
    (void)data;
    (void)ss;
}

static const struct wl_shell_surface_listener shell_surface_listener = {ping, configure,
                                                                        popup_done};

/* wl_webos_exported.window_id_assigned: the compositor names the exported region (version 1,
 * protocol webos-foreign.xml; the listener struct is its single event). */
static void window_id_assigned(void *data, struct wl_proxy *exp, const char *id, uint32_t type)
{
    (void)data;
    (void)exp;
    (void)type;
    snprintf(wlw_window_id, sizeof(wlw_window_id), "%s", id ? id : "");
}

static const struct {
    void (*window_id_assigned)(void *, struct wl_proxy *, const char *, uint32_t);
} exported_listener = {window_id_assigned};

static void *dispatch(void *display)
{
    while (wl_display_dispatch(display) >= 0)
        ;
    return NULL;
}

int wlw_request(const struct wl_interface *iface, const char *name)
{
    for (int i = 0; i < iface->method_count; i++)
        if (!strcmp(iface->methods[i].name, name))
            return i;
    return -1;
}

int wlw_open(const char *appid, const char *title, int w, int h, int export_video,
             void (*say)(const char *fmt, ...))
{
    void *lib = dlopen("libwayland-webos-client.so.1", RTLD_NOW);
    if (lib) {
        webos_shell_if = dlsym(lib, "wl_webos_shell_interface");
        webos_surface_if = dlsym(lib, "wl_webos_shell_surface_interface");
        webos_foreign_if = dlsym(lib, "wl_webos_foreign_interface");
        wlw_exported_if = dlsym(lib, "wl_webos_exported_interface");
    }
    struct wl_display *display = wl_display_connect(NULL);
    if (!display) {
        say("window: no Wayland display");
        return -1;
    }
    struct wl_registry *reg = wl_display_get_registry(display);
    wl_registry_add_listener(reg, &registry_listener, NULL);
    wl_display_roundtrip(display);
    if (!wlw_compositor || !shell || !shm) {
        say("window: compositor %p shell %p shm %p", (void *)wlw_compositor, (void *)shell,
            (void *)shm);
        return -1;
    }
    struct wl_surface *surface = wl_compositor_create_surface(wlw_compositor);
    struct wl_shell_surface *ss = wl_shell_get_shell_surface(shell, surface);
    wl_shell_surface_add_listener(ss, &shell_surface_listener, NULL);
    wl_shell_surface_set_class(ss, appid);
    wl_shell_surface_set_toplevel(ss);
    int get = webos_shell ? wlw_request(webos_shell_if, "get_shell_surface") : -1;
    int prop = webos_surface_if ? wlw_request(webos_surface_if, "set_property") : -1;
    if (get >= 0 && prop >= 0) {
        struct wl_proxy *ws =
            wl_proxy_marshal_constructor(webos_shell, get, webos_surface_if, NULL, surface);
        wl_proxy_marshal(ws, prop, "appId", appid);
        wl_proxy_marshal(ws, prop, "title", title);
    }
    /* a transparent ARGB buffer: the video plane below shows through */
    int stride = w * 4, size = stride * h;
    char path[] = "/tmp/wlwindow-XXXXXX";
    int fd = mkstemp(path);
    if (fd < 0 || ftruncate(fd, size)) {
        say("window: no buffer file");
        return -1;
    }
    unlink(path);
    void *pixels = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (pixels != MAP_FAILED)
        memset(pixels, 0, size);
    struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, size);
    struct wl_buffer *buf =
        wl_shm_pool_create_buffer(pool, 0, w, h, stride, WL_SHM_FORMAT_ARGB8888);
    wl_surface_attach(surface, buf, 0, 0);
    wl_surface_damage(surface, 0, 0, w, h);
    wl_surface_commit(surface);
    wl_display_roundtrip(display);
    wlw_display = display;
    /* webOS 5+: export a video region of this surface and take the compositor's id for it.
     * wl_webos_foreign.export_element(wl_webos_exported, wl_surface, type=0 video_object), then
     * wait for its window_id_assigned event (protocol webos-foreign.xml, both version 1).
     * webOS 3/4 announce no wl_webos_foreign and keep ACB. */
    if (export_video && webos_foreign && wlw_exported_if) {
        int ex = wlw_request(webos_foreign_if, "export_element");
        if (ex >= 0) {
            wlw_exported =
                wl_proxy_marshal_constructor(webos_foreign, ex, wlw_exported_if, NULL, surface, 0u);
            wl_proxy_add_listener(wlw_exported, (void (**)(void))&exported_listener, NULL);
            for (int i = 0; i < 200 && !wlw_window_id[0]; i++)
                wl_display_roundtrip(display);
        }
    }
    pthread_t t;
    pthread_create(&t, NULL, dispatch, display);
    say("window %dx%d (webOS shell surface %s, exported %s)", w, h,
        get >= 0 && prop >= 0 ? "yes" : "no", wlw_window_id[0] ? wlw_window_id : "no");
    return 0;
}

int wlw_place(int sw, int sh, int dw, int dh)
{
    int se = wlw_exported ? wlw_request(wlw_exported_if, "set_exported_window") : -1;
    if (se < 0)
        return -1;
    struct wl_region *src = wl_compositor_create_region(wlw_compositor);
    struct wl_region *dst = wl_compositor_create_region(wlw_compositor);
    wl_region_add(src, 0, 0, sw, sh);
    wl_region_add(dst, 0, 0, dw, dh);
    wl_proxy_marshal(wlw_exported, se, src, dst);
    wl_region_destroy(src);
    wl_region_destroy(dst);
    wl_display_flush(wlw_display);
    return 0;
}
