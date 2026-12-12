// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* beanjar-vnc's GBM frames (host/vnc/frames.c) and their tile comparison (tilediff.c) on a real
 * render node: the pool's geometry (rows rounded up to 16, the view at the picture's height), the
 * buffers a free frame is taken from and returned to, what the GPU draws into a frame's
 * framebuffer arriving in its dma-buf mapping as B, G, R, X, which tiles the comparison marks (the
 * padding rows never, the last pixel's tile, one channel one step off), the pool's refusal of a
 * size no buffer can have, and no descriptor or mapping left behind by a pool's life.
 * Skipped (exit 77) where there is no render node, no surfaceless EGL, or no GBM buffers. */
#include "../../../host/vnc/frames.h"
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <dirent.h>
#include <drm_fourcc.h>
#include <gbm.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int failures, checks;
#define CHECK(cond, ...)                                                                           \
    do {                                                                                           \
        checks++;                                                                                  \
        if (!(cond)) {                                                                             \
            printf("FAIL %s:%d: %s: ", __FILE__, __LINE__, #cond);                                 \
            printf(__VA_ARGS__);                                                                   \
            printf("\n");                                                                          \
            failures++;                                                                            \
        }                                                                                          \
    } while (0)

static int skip(const char *why)
{
    printf("skipped: %s\n", why);
    return 77;
}

/* The program's own EGL context, as beanjar-vnc makes it: surfaceless, OpenGL ES 2. */
static int egl(const char **why)
{
    PFNEGLGETPLATFORMDISPLAYEXTPROC platform_display =
        (PFNEGLGETPLATFORMDISPLAYEXTPROC)eglGetProcAddress("eglGetPlatformDisplayEXT");
    EGLDisplay display = platform_display ? platform_display(EGL_PLATFORM_SURFACELESS_MESA,
                                                             EGL_DEFAULT_DISPLAY, NULL)
                                          : EGL_NO_DISPLAY;
    if (display == EGL_NO_DISPLAY || !eglInitialize(display, NULL, NULL)) {
        *why = "no surfaceless EGL display";
        return -1;
    }
    if (!eglBindAPI(EGL_OPENGL_ES_API)) {
        *why = "no OpenGL ES";
        return -1;
    }
    const char *ext = eglQueryString(display, EGL_EXTENSIONS);
    EGLConfig config = (EGLConfig)0;
    if (!ext || !strstr(ext, "EGL_KHR_no_config_context")) {
        static const EGLint attrs[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT, EGL_SURFACE_TYPE, 0,
                                       EGL_NONE};
        EGLint n = 0;
        if (!eglChooseConfig(display, attrs, &config, 1, &n) || n < 1) {
            *why = "no EGL config";
            return -1;
        }
    }
    static const EGLint context_attrs[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    EGLContext context = eglCreateContext(display, config, EGL_NO_CONTEXT, context_attrs);
    if (context == EGL_NO_CONTEXT ||
        !eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, context)) {
        *why = "no OpenGL ES 2 context";
        return -1;
    }
    return 0;
}

/* Descriptors and mappings of this process. */
static int open_fds(void)
{
    int n = 0;
    DIR *d = opendir("/proc/self/fd");
    while (d && readdir(d))
        n++;
    if (d)
        closedir(d);
    return n;
}
static int mappings(void)
{
    int n = 0;
    char line[512];
    FILE *f = fopen("/proc/self/maps", "r");
    while (f && fgets(line, sizeof line, f))
        n++;
    if (f)
        fclose(f);
    return n;
}

/* Fills the whole of f's framebuffer (every row of its buffer) with one colour. */
static void fill(struct frame *f, float r, float g, float b)
{
    glBindFramebuffer(GL_FRAMEBUFFER, f->fbo);
    glDisable(GL_SCISSOR_TEST);
    glClearColor(r, g, b, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
}
/* One rectangle (GL's rows: y = 0 is the first row of the buffer) of another colour. */
static void rect(struct frame *f, int x, int y, int w, int h, float r, float g, float b)
{
    glBindFramebuffer(GL_FRAMEBUFFER, f->fbo);
    glEnable(GL_SCISSOR_TEST);
    glScissor(x, y, w, h);
    glClearColor(r, g, b, 1.0f);
    glClear(GL_COLOR_BUFFER_BIT);
    glDisable(GL_SCISSOR_TEST);
}
/* The mapped pixel at (x, y) as R, G, B (the buffer's bytes are B, G, R, X). */
static void pixel(const struct frame *f, int x, int y, unsigned *r, unsigned *g, unsigned *b)
{
    const unsigned char *p = f->v.pixels + (size_t)y * f->v.stride + (size_t)x * 4;
    *b = p[0];
    *g = p[1];
    *r = p[2];
}
static int is(const struct frame *f, int x, int y, unsigned r, unsigned g, unsigned b)
{
    unsigned pr, pg, pb;
    pixel(f, x, y, &pr, &pg, &pb);
    return pr == r && pg == g && pb == b;
}

/* The tiles of cur against prev, as the main loop reads them: the grid's size, then the number of
 * changed tiles and the first one. */
static int diff(struct frames *p, struct frame *cur, struct frame *prev, int tw_want, int th_want,
                int *first)
{
    int tw = 0, th = 0, changed = 0;
    unsigned char tiles[256];
    memset(tiles, 0xaa, sizeof tiles);
    frames_diff(p, cur, prev, &tw, &th);
    frames_diff_read(p, tiles);
    CHECK(tw == tw_want && th == th_want, "the grid is %dx%d, wanted %dx%d", tw, th, tw_want,
          th_want);
    *first = -1;
    for (int i = 0; i < tw * th; i++) {
        CHECK(tiles[i] == 0 || tiles[i] == 0xff || tiles[i] == 1, "tile %d is %#x", i, tiles[i]);
        if (tiles[i]) {
            changed++;
            if (*first < 0)
                *first = i;
        }
    }
    return changed;
}

/* One pixel of cur made different from prev (equal before): exactly its tile is marked. */
static void one_pixel(struct frames *p, struct frame *a, struct frame *b, int w, int x, int y,
                      float r, float g, float bl, const char *what)
{
    int tw = (w + 15) / 16, th = 4, first;
    fill(a, 0.25f, 0.5f, 0.75f);
    fill(b, 0.25f, 0.5f, 0.75f);
    rect(b, x, y, 1, 1, r, g, bl);
    glFinish();
    int changed = diff(p, b, a, tw, th, &first);
    CHECK(changed == 1 && first == (y / 16) * tw + x / 16,
          "%s: (%d,%d): %d changed, first %d, wanted tile %d", what, x, y, changed, first,
          (y / 16) * tw + x / 16);
}

static void geometry(void)
{
    /* 100 x 50: neither a multiple of 16; the buffer has 64 rows, the view 50 */
    int before = open_fds();
    struct frames *p = frames_new(100, 50, 3, NULL);
    CHECK(p != NULL, "frames_new(100, 50, 3, NULL)");
    if (!p)
        return;
    CHECK(!strncmp(frames_node(p), "/dev/dri/renderD", 16), "node %s", frames_node(p));
    struct frame *f[3];
    for (int i = 0; i < 3; i++) {
        f[i] = frames_acquire(p);
        CHECK(f[i] != NULL, "acquire %d", i);
        if (!f[i])
            return;
        CHECK(f[i]->v.refs == 1, "refs %d", f[i]->v.refs);
        CHECK(f[i]->v.width == 100 && f[i]->v.height == 50, "%dx%d", f[i]->v.width, f[i]->v.height);
        CHECK(f[i]->v.fourcc == DRM_FORMAT_XRGB8888, "fourcc %#x", f[i]->v.fourcc);
        CHECK(f[i]->v.stride >= 400, "stride %u", f[i]->v.stride);
        CHECK(f[i]->v.size >= (size_t)f[i]->v.stride * 64, "size %zu for %u x 64", f[i]->v.size,
              f[i]->v.stride);
        CHECK(f[i]->v.fd >= 0 && f[i]->v.pixels && f[i]->fbo && f[i]->tex && f[i]->image,
              "fd %d pixels %p fbo %u tex %u image %p", f[i]->v.fd, (const void *)f[i]->v.pixels,
              f[i]->fbo, f[i]->tex, f[i]->image);
        /* the allocation is 64 rows; neatvnc's view the picture's 50, the same memory */
        CHECK(f[i]->bo && f[i]->view && f[i]->view != f[i]->bo, "view %p bo %p", (void *)f[i]->view,
              (void *)f[i]->bo);
        if (f[i]->bo && f[i]->view) {
            CHECK(gbm_bo_get_height(f[i]->bo) == 64, "bo height %u", gbm_bo_get_height(f[i]->bo));
            CHECK(gbm_bo_get_height(f[i]->view) == 50, "view height %u",
                  gbm_bo_get_height(f[i]->view));
            CHECK(gbm_bo_get_width(f[i]->view) == 100, "view width %u",
                  gbm_bo_get_width(f[i]->view));
            CHECK(gbm_bo_get_stride(f[i]->view) == f[i]->v.stride, "view stride %u",
                  gbm_bo_get_stride(f[i]->view));
            uint64_t m = gbm_bo_get_modifier(f[i]->bo);
            CHECK(m == DRM_FORMAT_MOD_LINEAR || m == DRM_FORMAT_MOD_INVALID, "modifier %#lx",
                  (long)m);
        }
        for (int j = 0; j < i; j++)
            CHECK(f[i] != f[j] && f[i]->v.fd != f[j]->v.fd && f[i]->fbo != f[j]->fbo,
                  "frames %d and %d share a buffer", i, j);
    }
    /* all three taken: no fourth, until one is let go; then that one, as its only holder */
    CHECK(frames_acquire(p) == NULL, "a fourth frame from a pool of three");
    vnc_frame_ref(&f[1]->v);
    CHECK(f[1]->v.refs == 2, "refs %d", f[1]->v.refs);
    vnc_frame_unref(&f[1]->v);
    CHECK(frames_acquire(p) == NULL, "a frame still held once");
    vnc_frame_unref(&f[1]->v);
    CHECK(f[1]->v.refs == 0, "refs %d", f[1]->v.refs);
    CHECK(frames_acquire(p) == f[1], "the frame let go is the next");
    CHECK(frames_acquire(p) == NULL, "a frame taken twice");
    vnc_frame_unref(&f[0]->v);
    CHECK(frames_acquire(p) == f[0], "the first frame let go");
    for (int i = 0; i < 3; i++)
        vnc_frame_unref(&f[i]->v);
    frames_free(p);
    frames_free(NULL);
    CHECK(open_fds() == before, "descriptors: %d before, %d after the pool", before, open_fds());

    /* a height of a multiple of 16: the view is the allocation itself */
    p = frames_new(64, 32, 1, NULL);
    CHECK(p != NULL, "frames_new(64, 32, 1, NULL)");
    if (p) {
        struct frame *g = frames_acquire(p);
        CHECK(g && g->view == g->bo && gbm_bo_get_height(g->bo) == 32,
              "aligned height keeps one object");
        if (g)
            vnc_frame_unref(&g->v);
        frames_free(p);
    }
}

static void drawing(void)
{
    struct frames *p = frames_new(100, 50, 2, NULL);
    CHECK(p != NULL, "frames_new for drawing");
    if (!p)
        return;
    struct frame *f = frames_acquire(p);
    /* every row of the buffer is the framebuffer's, the padding rows too */
    fill(f, 1, 0, 0);
    glFinish();
    CHECK(is(f, 0, 0, 255, 0, 0) && is(f, 99, 0, 255, 0, 0) && is(f, 0, 49, 255, 0, 0) &&
              is(f, 99, 49, 255, 0, 0),
          "red at the corners");
    CHECK(is(f, 50, 63, 255, 0, 0), "red in the last padding row");
    /* the channels' places: B, G, R, X in the bytes */
    fill(f, 0.2f, 0.6f, 1.0f);
    glFinish();
    const unsigned char *px = f->v.pixels;
    CHECK(px[0] == 255 && px[1] == 153 && px[2] == 51, "bytes %u %u %u, wanted B 255, G 153, R 51",
          px[0], px[1], px[2]);
    /* rows: the framebuffer's row 0 is the buffer's first; a rectangle lands where drawn */
    fill(f, 0, 0, 0);
    rect(f, 10, 5, 20, 3, 0, 1, 0);
    rect(f, 90, 40, 10, 10, 0, 0, 1);
    glFinish();
    CHECK(is(f, 10, 5, 0, 255, 0) && is(f, 29, 7, 0, 255, 0), "green rectangle inside");
    CHECK(is(f, 9, 5, 0, 0, 0) && is(f, 30, 5, 0, 0, 0) && is(f, 10, 4, 0, 0, 0) &&
              is(f, 10, 8, 0, 0, 0),
          "green rectangle outside");
    CHECK(is(f, 90, 40, 0, 0, 255) && is(f, 99, 49, 0, 0, 255),
          "blue rectangle at the bottom right");
    CHECK(is(f, 89, 49, 0, 0, 0) && is(f, 99, 39, 0, 0, 0), "blue rectangle outside");
    /* rows are stride apart: the last picture row ends inside the mapping */
    CHECK((size_t)f->v.stride * 50 <= f->v.size, "the picture is in the mapping");
    vnc_frame_unref(&f->v);
    frames_free(p);
}

static void tiles(void)
{
    struct frames *p = frames_new(100, 50, 2, NULL);
    CHECK(p != NULL, "frames_new for the comparison");
    if (!p)
        return;
    struct frame *a = frames_acquire(p), *b = frames_acquire(p);
    int first;
    /* equal frames: nothing changed, on a 7 x 4 grid */
    fill(a, 0.25f, 0.5f, 0.75f);
    fill(b, 0.25f, 0.5f, 0.75f);
    glFinish();
    CHECK(diff(p, b, a, 7, 4, &first) == 0, "equal frames differ in tile %d", first);
    /* a pixel in each corner and on a tile's edges: its tile, and only it */
    one_pixel(p, a, b, 100, 0, 0, 1, 0, 0, "top left");
    one_pixel(p, a, b, 100, 99, 49, 1, 0, 0, "bottom right");
    one_pixel(p, a, b, 100, 99, 0, 1, 0, 0, "top right");
    one_pixel(p, a, b, 100, 0, 49, 1, 0, 0, "bottom left");
    one_pixel(p, a, b, 100, 15, 15, 1, 0, 0, "last of tile 0");
    one_pixel(p, a, b, 100, 16, 16, 1, 0, 0, "first of tile 8");
    one_pixel(p, a, b, 100, 17, 33, 0, 0, 0, "dark pixel");
    one_pixel(p, a, b, 100, 96, 48, 0, 1, 0, "last, partial tile");
    /* one step in one channel (the colour 0.25, 0.5, 0.75 is 64, 128, 191) is a change */
    fill(a, 64.0f / 255, 128.0f / 255, 191.0f / 255);
    for (int c = 0; c < 3; c++) {
        float v[3] = {64.0f / 255, 128.0f / 255, 191.0f / 255};
        v[c] += 1.0f / 255;
        fill(b, 64.0f / 255, 128.0f / 255, 191.0f / 255);
        rect(b, 40, 20, 1, 1, v[0], v[1], v[2]);
        glFinish();
        int changed = diff(p, b, a, 7, 4, &first);
        CHECK(changed == 1 && first == 1 * 7 + 2, "channel %d one step: %d changed, tile %d", c,
              changed, first);
    }
    /* the padding rows below the picture are not the picture: never a change */
    fill(a, 0, 0, 0);
    fill(b, 0, 0, 0);
    rect(b, 0, 50, 100, 14, 1, 1, 1);
    glFinish();
    CHECK(diff(p, b, a, 7, 4, &first) == 0, "a change below the picture marks tile %d", first);
    /* the whole picture changed: every tile; read again, the same */
    fill(b, 1, 1, 1);
    glFinish();
    CHECK(diff(p, b, a, 7, 4, &first) == 28, "every tile changed");
    unsigned char again[28];
    frames_diff_read(p, again);
    int n = 0;
    for (int i = 0; i < 28; i++)
        n += !!again[i];
    CHECK(n == 28, "a second read: %d tiles", n);
    /* frames of the other order: the comparison is symmetric */
    fill(a, 0, 0, 0);
    fill(b, 0, 0, 0);
    rect(a, 70, 30, 2, 2, 1, 1, 1);
    glFinish();
    CHECK(diff(p, b, a, 7, 4, &first) == 1 && first == 1 * 7 + 4, "the other way round: tile %d",
          first);
    vnc_frame_unref(&a->v);
    vnc_frame_unref(&b->v);
    frames_free(p);

    /* a picture of exactly one tile, and one just over it: 1 x 1 and 2 x 2 tiles */
    p = frames_new(16, 16, 2, NULL);
    CHECK(p != NULL, "frames_new(16, 16, NULL)");
    if (p) {
        a = frames_acquire(p);
        b = frames_acquire(p);
        fill(a, 0, 0, 0);
        fill(b, 0, 0, 0);
        rect(b, 15, 15, 1, 1, 1, 1, 1);
        glFinish();
        CHECK(diff(p, b, a, 1, 1, &first) == 1, "one tile");
        vnc_frame_unref(&a->v);
        vnc_frame_unref(&b->v);
        frames_free(p);
    }
    p = frames_new(17, 17, 2, NULL);
    CHECK(p != NULL, "frames_new(17, 17, NULL)");
    if (p) {
        a = frames_acquire(p);
        b = frames_acquire(p);
        fill(a, 0, 0, 0);
        fill(b, 0, 0, 0);
        rect(b, 16, 16, 1, 1, 1, 1, 1);
        glFinish();
        CHECK(diff(p, b, a, 2, 2, &first) == 1 && first == 3,
              "2 x 2 tiles: the last pixel's tile %d", first);
        vnc_frame_unref(&a->v);
        vnc_frame_unref(&b->v);
        frames_free(p);
    }
}

/* A pool's whole life leaves no descriptor and no mapping behind (checked on the second round, the
 * first may start the driver's own). */
static void leaks(void)
{
    int fds = 0, maps = 0;
    for (int round = 0; round < 3; round++) {
        struct frames *p = frames_new(128, 72, 4, NULL);
        if (!p) {
            CHECK(0, "frames_new(128, 72, 4, NULL) in round %d", round);
            return;
        }
        struct frame *a = frames_acquire(p), *b = frames_acquire(p);
        int first;
        fill(a, 1, 0, 0);
        fill(b, 0, 1, 0);
        glFinish();
        diff(p, b, a, 8, 5, &first);
        vnc_frame_unref(&a->v);
        vnc_frame_unref(&b->v);
        frames_free(p);
        if (round == 0) {
            fds = open_fds();
            maps = mappings();
        }
    }
    CHECK(open_fds() == fds, "descriptors: %d after the first pool, %d after the third", fds,
          open_fds());
    CHECK(mappings() <= maps + 2, "mappings: %d after the first pool, %d after the third", maps,
          mappings());
}

/* A size no buffer object can have: no pool, and nothing left open. */
static void refusal(void)
{
    frames_free(frames_new(65535, 65535, 2, NULL)); /* the first may start the driver's own */
    int fds = open_fds(), maps = mappings();
    struct frames *p = frames_new(65535, 65535, 2, NULL);
    CHECK(p == NULL, "a pool of 65535 x 65535 buffers");
    if (p)
        frames_free(p);
    CHECK(open_fds() == fds, "descriptors: %d before, %d after the refusal", fds, open_fds());
    CHECK(mappings() <= maps + 2, "mappings: %d before, %d after the refusal", maps, mappings());
}

int main(void)
{
    const char *why;
    if (egl(&why))
        return skip(why);
    struct frames *p = frames_new(64, 64, 1, NULL);
    if (!p)
        return skip("no GBM buffers on any render node");
    frames_free(p);
    geometry();
    drawing();
    tiles();
    leaks();
    refusal();
    printf("%d checks, %d failed\n", checks, failures);
    return failures ? 1 : 0;
}
