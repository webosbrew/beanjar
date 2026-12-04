// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-or-later
/* The capture-vt step's probe (scripts/regress --tv; tests/regress/lib/tvsuite.py judges it): one
 * frame of the screen through the firmware's own libvtcapture, run as a preload of the firmware's
 * /usr/bin/vtCaptureTestSuite, the executable the library's luna role is bound to (as
 * tests/regress/histogram/hist-probe.c). Its constructor does the work and exits before the
 * suite's own main (a menu on stdin) runs. Where the suite has no luna role (1.0.0-29 and -38:
 * the resource manager client's com.webos.rm.client.* registration throws "LSRegisterPubPriv
 * FAILED"), VT_HOST names another executable whose role allows those names (luna-send:
 * privileged, any name), where the probe opens libvtcapture.so.1 itself:
 *
 *   VT_PROBE=1 VT_WIDTH=W VT_HEIGHT=H VT_OUT=FILE [VT_DUMP=N] [VT_HOST=EXE] \
 *       LD_PRELOAD=.../vt-probe.so EXE (/usr/bin/vtCaptureTestSuite, or VT_HOST)
 *
 * The calls in the suite's own one-shot order, with its caller id: create, init, preprocess,
 * capabilityInfo, planeInfo, process, currentCaptureBuffInfo (polled until the first frame has
 * come: the library's capture thread dequeues from preprocess on), stop, currentCaptureBuffInfo
 * again (the stable frame), postprocess, finalize, release; each prints "vt.<call>=<return>"
 * (tvsuite.VT_CALLS; release returns nothing, its line says it came back). The location
 * (preprocess's dump, video60's 0x982a03): VT_DUMP, else 3 (blended) where the library has
 * vtCapture_initEx (1.0.0-56 on, whose preprocess takes 0 to 3) and 2 (video) before, whose
 * preprocess keeps 2 for anything above 2 ("vt.dump=N"). The frame's planes (Y, then the
 * interleaved CbCr; NV12 or NV16 by capabilityInfo's pixel format) are written to FILE packed,
 * without the stride: "vt.frame=W H nv12|nv16 sum=...". Handles and structs as the library has them
 * (all versions read, -29 to main.3): the handle is the library's own object, the client id its
 * decimal text. The calls are looked up at run time (dlsym), not linked: the preload also reaches
 * the processes on the way to the suite (timeout), where it does nothing. */
#define _GNU_SOURCE /* RTLD_DEFAULT */
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef struct {
    int32_t dump; /* the capture location: 2 video, 3 blended, 4 OSD */
    int16_t x, y, w, h;
    int32_t buf_cnt, frm;
} vt_props; /* 20 bytes */

typedef struct {
    uint32_t w[10]; /* [6] buffers, [9] pixel format: 1 NV12, 4 NV16 */
} vt_cap;           /* 40 bytes */

typedef struct {
    uint32_t stride;
    uint16_t plane[4], active[4]; /* x, y, w, h */
} vt_plane;                       /* 20 bytes */

typedef struct {
    uint8_t *addr0, *addr1; /* the Y and the CbCr plane, mapped */
    int32_t size0, size1;
} vt_buf; /* 16 bytes */

static void *(*vt_create)(void);
static int (*vt_init)(void *, const char *, char *);
static int (*vt_preprocess)(void *, const char *, vt_props *);
static int (*vt_capability)(void *, const char *, vt_cap *);
static int (*vt_plane_info)(void *, const char *, vt_plane *);
static int (*vt_process)(void *, const char *);
static int (*vt_buff)(void *, vt_buf *);
static int (*vt_stop)(void *, const char *);
static int (*vt_postprocess)(void *, const char *);
static int (*vt_finalize)(void *, const char *);
static void (*vt_release)(void *); /* returns nothing: r0 is left over (the handle) */

#define CALLER "com.webos.vttestsuite" /* the suite's own */

static double now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}

static void *lib = RTLD_DEFAULT; /* the suite links the library; another host has it opened */

static void *sym(const char *name, int *missing)
{
    void *p = dlsym(lib, name);
    if (!p)
        (*missing)++;
    return p;
}

/* the frame packed (rows of w bytes, the stride left out) to path; its byte sum, or -1 */
static long write_frame(const char *path, const vt_buf *b, uint32_t stride, int w, int h, int nv12)
{
    FILE *f = fopen(path, "wb");
    long sum = 0;
    int crows = nv12 ? h / 2 : h;
    if (!f)
        return -1;
    for (int pl = 0; pl < 2; pl++) {
        const uint8_t *base = pl ? b->addr1 : b->addr0;
        int rows = pl ? crows : h;
        int32_t size = pl ? b->size1 : b->size0;
        for (int j = 0; j < rows; j++) {
            if ((long)j * (long)stride + w > (long)size) {
                fclose(f);
                return -1;
            }
            const uint8_t *row = base + (long)j * stride;
            for (int i = 0; i < w; i++)
                sum += row[i];
            fwrite(row, 1, w, f);
        }
    }
    fclose(f);
    return sum;
}

__attribute__((constructor)) static void probe(void)
{
    if (!getenv("VT_PROBE"))
        return;
    /* the process to run in: VT_HOST, the executable whose luna role allows the library's client
     * names, else the suite; every other process on the way (timeout) is left alone */
    const char *host = getenv("VT_HOST");
    char exe[256];
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    exe[n > 0 ? n : 0] = 0;
    if (host && strcmp(exe, host))
        return;
    if (host && !dlsym(RTLD_DEFAULT, "vtCapture_create")) {
        lib = dlopen("libvtcapture.so.1", RTLD_NOW | RTLD_GLOBAL);
        if (!lib) {
            printf("vt.create=-1 dlopen: %s\n", dlerror());
            _exit(1);
        }
    }
    int missing = 0;
    *(void **)&vt_create = sym("vtCapture_create", &missing);
    *(void **)&vt_init = sym("vtCapture_init", &missing);
    *(void **)&vt_preprocess = sym("vtCapture_preprocess", &missing);
    *(void **)&vt_capability = sym("vtCapture_capabilityInfo", &missing);
    *(void **)&vt_plane_info = sym("vtCapture_planeInfo", &missing);
    *(void **)&vt_process = sym("vtCapture_process", &missing);
    *(void **)&vt_buff = sym("vtCapture_currentCaptureBuffInfo", &missing);
    *(void **)&vt_stop = sym("vtCapture_stop", &missing);
    *(void **)&vt_postprocess = sym("vtCapture_postprocess", &missing);
    *(void **)&vt_finalize = sym("vtCapture_finalize", &missing);
    *(void **)&vt_release = sym("vtCapture_release", &missing);
    if (missing)
        return; /* not the suite (timeout on the way to it): leave the process alone */
    setvbuf(stdout, NULL, _IOLBF, 0);
    const char *e = getenv("VT_WIDTH");
    int w = e ? atoi(e) : 320;
    e = getenv("VT_HEIGHT");
    int h = e ? atoi(e) : 180;
    const char *out = getenv("VT_OUT");
    int ex = dlsym(lib, "vtCapture_initEx") != NULL;
    e = getenv("VT_DUMP");
    int dump = e ? atoi(e) : ex ? 3 : 2;
    printf("vt.dump=%d %s\n", dump, ex ? "initEx" : "no-initEx");

    void *d = vt_create();
    printf("vt.create=%d\n", d ? 0 : -1);
    if (!d)
        _exit(1);
    char cid[64] = "";
    int rc = vt_init(d, CALLER, cid);
    printf("vt.init=%d client=%s\n", rc, cid);
    if (rc)
        _exit(1);
    vt_props p = {.dump = dump, .x = 0, .y = 0, .w = w, .h = h, .buf_cnt = 3, .frm = 30};
    rc = vt_preprocess(d, cid, &p);
    printf("vt.preprocess=%d\n", rc);
    if (rc)
        goto finalize;
    vt_cap cap;
    memset(&cap, 0, sizeof cap);
    rc = vt_capability(d, cid, &cap);
    printf("vt.capability=%d buffers=%u format=%u\n", rc, cap.w[6], cap.w[9]);
    vt_plane pl;
    memset(&pl, 0, sizeof pl);
    int prc = vt_plane_info(d, cid, &pl);
    printf("vt.plane=%d stride=%u plane=%u,%u,%u,%u active=%u,%u,%u,%u\n", prc, pl.stride,
           pl.plane[0], pl.plane[1], pl.plane[2], pl.plane[3], pl.active[0], pl.active[1],
           pl.active[2], pl.active[3]);
    rc = vt_process(d, cid);
    printf("vt.process=%d\n", rc);
    vt_buf b;
    double t0 = now_ms();
    do {
        memset(&b, 0, sizeof b);
        rc = vt_buff(d, &b);
        if (rc != 2)
            break;
        usleep(10000);
    } while (now_ms() - t0 < 5000);
    printf("vt.first_frame_ms=%.0f rc=%d\n", now_ms() - t0, rc);
    int src = vt_stop(d, cid);
    if (rc == 0) {
        memset(&b, 0, sizeof b);
        rc = vt_buff(d, &b);
    }
    printf("vt.buff=%d size0=%d size1=%d\n", rc, b.size0, b.size1);
    printf("vt.stop=%d\n", src);
    if (rc == 0 && prc == 0 && b.addr0 && b.addr1 && out) {
        int nv12 = cap.w[9] != 4;
        long sum = write_frame(out, &b, pl.stride ? pl.stride : (uint32_t)w, w, h, nv12);
        printf("vt.frame=%d %d %s sum=%ld y0=%u ymid=%u c0=%u,%u\n", w, h, nv12 ? "nv12" : "nv16",
               sum, b.addr0[0], b.addr0[(h / 2) * (pl.stride ? pl.stride : (uint32_t)w) + w / 2],
               b.addr1[0], b.addr1[1]);
    }
    printf("vt.postprocess=%d\n", vt_postprocess(d, cid));
finalize:
    printf("vt.finalize=%d\n", vt_finalize(d, cid));
    vt_release(d);
    printf("vt.release=0 returned\n");
    fflush(stdout);
    _exit(0);
}
