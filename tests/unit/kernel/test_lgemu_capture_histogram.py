#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile video60's histogram controls (lgemu capture-histogram.c) against a controlled kernel
API: the regions match the measured table, the counts come from the captured picture, a preset
takes effect from the scheduled update, and a read before any data or before START fails."""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MODULE = ROOT / "guest/kernel/modules/lgemu"
# Each preset's sample count per block, measured on a set: every block's R, G and B counts add up
# to the same total, fixed per preset and block
MEASURED_TOTALS = [
    [7200, 1728, 2304, 864, 7200, 1380, 1504, 1584, 7200, 1440, 1504, 864, 864, 1584, 704, 720],
    [5360, 1248, 1728, 624, 5360, 1012, 1120, 1200, 5360, 1056, 1120, 624, 624, 1200, 704, 720],
    [5400, 1278, 1692, 630, 5400, 1050, 1128, 1188, 5220, 1050, 1081, 630, 648, 1155, 704, 720],
    [5760, 5760, 5760, 1782, 2064, 1925, 1722, 1584, 864, 864, 864, 1584, 1681, 1890],
]

FIXTURE = r"""
#ifndef FIXTURE_H
#define FIXTURE_H
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64; typedef int32_t s32;
#define __user
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define READ_ONCE(x) (x)
#define IS_ENABLED(x) 0
#define GFP_KERNEL 0
#define msecs_to_jiffies(m) ((unsigned long)(m))
extern unsigned long jiffies;
struct mutex {int held;};
#define __MUTEX_INITIALIZER(m) {0}
static inline void mutex_lock(struct mutex *m) {assert(!m->held); m->held = 1;}
static inline void mutex_unlock(struct mutex *m) {assert(m->held); m->held = 0;}
struct work_struct {int unused;};
struct delayed_work {struct work_struct work; void (*fn)(struct work_struct *); int pending; unsigned long delay;};
#define __DELAYED_WORK_INITIALIZER(w, f, flags) {.fn = (f)}
extern void *system_long_wq;
static inline bool queue_delayed_work(void *wq, struct delayed_work *w, unsigned long d)
{if (w->pending) return false; w->pending = 1; w->delay = d; return true;}
static inline bool mod_delayed_work(void *wq, struct delayed_work *w, unsigned long d)
{w->pending = 1; w->delay = d; return true;}
static inline bool cancel_delayed_work(struct delayed_work *w) {int p = w->pending; w->pending = 0; return p;}
static inline bool cancel_delayed_work_sync(struct delayed_work *w) {return cancel_delayed_work(w);}
typedef struct {int unused;} wait_queue_head_t;
#define __WAIT_QUEUE_HEAD_INITIALIZER(w) {0}
static inline void wake_up_all(wait_queue_head_t *w) {}
#define wait_event_interruptible_timeout(w, cond, t) ((cond) ? 1L : 0L)
#define kmalloc(n, f) malloc(n)
#define kfree free
#define compat_ptr(v) ((void *)(uintptr_t)(v))
static inline unsigned long copy_from_user(void *d, const void *s, unsigned long n) {memcpy(d, s, n); return 0;}
static inline unsigned long copy_to_user(void *d, const void *s, unsigned long n) {memcpy(d, s, n); return 0;}
#define get_user(x, p) ((x) = *(p), 0)
static inline u32 get_unaligned_le32(const void *p) {u32 v; memcpy(&v, p, 4); return v;}
static inline void put_unaligned_le16(u16 v, void *p) {memcpy(p, &v, 2);}
static inline void put_unaligned_le32(u32 v, void *p) {memcpy(p, &v, 4);}
#define EXPORT_SYMBOL_GPL(s)
int lgemu_capture_frame(u32 mode, u32 width, u32 height, u8 *rgba);
#endif
"""

RUNNER = r"""
#include "fixture.h"
#include "capture-histogram.c"
#include <stdio.h>
unsigned long jiffies;
void *system_long_wq;
static int frames, fail, shade;
static const unsigned expect[4][16] = {%(totals)s};
int lgemu_capture_frame(u32 mode, u32 width, u32 height, u8 *rgba)
{
    assert(mode == WEBOS_CAPTURE_BLENDED && width == 160 && height == 90);
    frames++;
    if (fail)
        return -ENODATA;
    /* left half (x < 80) white, right half black: both come through the decode unchanged */
    for (u32 i = 0; i < width * height; i++) {
        u8 *p = rgba + i * 4;
        int left = i %% width < 80;
        p[0] = p[1] = p[2] = left ? shade : 0; p[3] = 255;
    }
    return 0;
}
/* the TA's decode and the region bounds, on values worked out from the note by hand */
static void algorithm(void)
{
    static u8 pic[160 * 90 * 4];
    struct {u8 in[3]; u8 out[3];} solid[] = {
        {{255, 0, 0}, {232, 0, 1}},     {{0, 255, 0}, {19, 255, 6}},
        {{0, 0, 255}, {0, 0, 243}},     {{255, 255, 0}, {252, 255, 11}},
        {{0, 255, 255}, {21, 255, 251}}, {{255, 0, 255}, {234, 0, 246}},
        {{128, 0, 0}, {116, 0, 1}},     {{0, 0, 0}, {0, 0, 0}},
        {{255, 255, 255}, {255, 255, 255}}, {{128, 128, 128}, {127, 127, 127}},
        {{1, 1, 1}, {0, 0, 0}},
    };
    for (unsigned i = 0; i < ARRAY_SIZE(solid); i++) {
        for (unsigned k = 0; k < 160 * 90; k++)
            memcpy(pic + k * 4, solid[i].in, 3);
        picture_to_rgb(pic);
        for (unsigned k = 0; k < 160 * 90; k += 997)
            assert(!memcmp(pic + k * 4, solid[i].out, 3));
    }
    /* chroma is the top-left sample's for the whole 2 x 2 block, luma is each sample's own */
    memset(pic, 0, sizeof(pic));
    pic[0] = 255; /* (0, 0) red, (1, 0), (0, 1), (1, 1) black */
    picture_to_rgb(pic);
    assert(pic[0] == 232 && pic[1] == 0);
    /* black with red's chroma: Y 16 gives 0, Cr 240 adds 409 * 112 / 256 to R */
    assert(pic[4] == clamp8((409 * 112 + 128) >> 8) && pic[5] == 0);
    assert(pic[(160 + 1) * 4] == pic[4] && pic[160 * 4] == pic[4]);
    assert(pic[8] == 0 && pic[9] == 0 && pic[10] == 0); /* the next block */
    /* pixel bounds: preset 0 block 7 is 0..300, 0..375 permille, block 14 is 300..700, 0..126 */
    assert(bound(300, 160) == 48 && bound(375, 90) == 33 && bound(0, 160) == 0);
    assert(bound(700, 160) == 112 && bound(126, 90) == 11 && bound(1000, 160) == 160);
    assert(bound(1000, 90) == 90 && bound(250, 160) == 39 && bound(750, 160) == 119);
    assert(regions[0][7][0] == 0 && regions[0][7][1] == 300 && regions[0][7][3] == 375);
    assert(!memcmp(regions[3][13], regions[3][14], sizeof(regions[3][13])));
    assert(!memcmp(regions[3][13], regions[3][15], sizeof(regions[3][13])));
}
static void run(void)
{
    assert(hist.work.pending);
    hist.work.pending = 0;
    hist.work.fn(&hist.work.work);
}
static u8 buf[16 * HIST_BLOCK];
static int read_n(bool *started, unsigned n)
{
    for (unsigned b = 0; b < n && b < 16; b++)
        memcpy(buf + b * HIST_BLOCK, &b, 4);
    return lgemu_capture_histogram(started, true, LGEMU_HIST_DATA, n * HIST_BLOCK, (u32)(uintptr_t)buf);
}
static u16 bin(unsigned b, unsigned k) {u16 v; memcpy(&v, buf + b * HIST_BLOCK + 4 + 2 * k, 2); return v;}
static unsigned total(unsigned b, unsigned ch) {unsigned t = 0; for (int k = 0; k < 256; k++) t += bin(b, ch * 256 + k); return t;}
int main(void)
{
    bool a = false, b = false;
    algorithm();
    /* before START: no data, no preset */
    assert(read_n(&a, 16) == -EINVAL);
    assert(lgemu_capture_histogram(&a, false, LGEMU_HIST_PRESET, 0, 1) == -EINVAL);
    assert(lgemu_capture_histogram(&a, true, LGEMU_HIST_START, 0, 0) == -EOPNOTSUPP);
    assert(!lgemu_capture_histogram(&a, false, LGEMU_HIST_START, 0, 0));
    assert(hist.users == 1 && hist.work.pending && hist.work.delay == 0);
    assert(read_n(&a, 16) == -ENODATA); /* no frame yet */
    fail = 1; run(); assert(read_n(&a, 16) == -ENODATA); fail = 0;
    assert(hist.work.pending && hist.work.delay == 100); /* the next update, 100 ms on */
    shade = 255;
    for (u32 p = 0; p < 4; p++) {
        /* a preset in place of the pointer (size 0), as libvtcapture sends it */
        assert(!lgemu_capture_histogram(&a, false, LGEMU_HIST_PRESET, 0, p));
        assert(hist.work.delay == 200);
        if (p) { /* the old layout until the scheduled update */
            assert(!read_n(&a, 16));
            assert(total(0, 0) == expect[p - 1][0]);
        }
        run();
        assert(!read_n(&a, 16));
        for (unsigned k = 0; k < 16; k++) {
            unsigned t = expect[p][k];
            assert(total(k, 0) == t && total(k, 1) == t && total(k, 2) == t);
            /* every sample is either the left white or the right black, in each channel */
            for (unsigned c = 0; c < 3; c++)
                assert(bin(k, c * 256 + 255) + bin(k, c * 256) == t);
            assert(bin(k, 255) == bin(k, 256 + 255) && bin(k, 255) == bin(k, 512 + 255));
        }
    }
    /* preset 0 block 4 is the left half, block 8 the right half */
    assert(!lgemu_capture_histogram(&a, false, LGEMU_HIST_PRESET, 0, 0)); run();
    assert(!read_n(&a, 16));
    assert(bin(4, 255) == 7200 && bin(8, 512) == 7200 && bin(0, 255) == 41 * 90);
    /* a failed capture keeps the last data */
    fail = 1; run(); fail = 0;
    assert(!read_n(&a, 16) && bin(4, 255) == 7200);
    /* the caller's block numbers choose the blocks; a bad one is refused; sizes are whole blocks */
    u32 idx = 8; memcpy(buf, &idx, 4);
    assert(!lgemu_capture_histogram(&a, true, LGEMU_HIST_DATA, HIST_BLOCK, (u32)(uintptr_t)buf));
    assert(bin(0, 512) == 7200);
    idx = 16; memcpy(buf, &idx, 4);
    assert(lgemu_capture_histogram(&a, true, LGEMU_HIST_DATA, HIST_BLOCK, (u32)(uintptr_t)buf) == -EINVAL);
    assert(read_n(&a, 0) == -EINVAL && read_n(&a, 17) == -EINVAL);
    assert(lgemu_capture_histogram(&a, true, LGEMU_HIST_DATA, 100, (u32)(uintptr_t)buf) == -EINVAL);
    assert(lgemu_capture_histogram(&a, false, LGEMU_HIST_PRESET, 0, 4) == -EINVAL);
    /* a second client shares the worker; the last STOP (or close) ends it; the preset stays */
    assert(!lgemu_capture_histogram(&b, false, LGEMU_HIST_START, 0, 0) && hist.users == 2);
    assert(!lgemu_capture_histogram(&a, false, LGEMU_HIST_STOP, 0, 0) && hist.users == 1 && hist.work.pending);
    assert(!lgemu_capture_histogram(&a, false, LGEMU_HIST_STOP, 0, 0) && hist.users == 1);
    assert(!lgemu_capture_histogram(&b, false, LGEMU_HIST_PRESET, 0, 3));
    lgemu_capture_histogram_stop(&b);
    assert(!hist.users && !hist.work.pending && hist.preset == 3);
    frames = 0; assert(!lgemu_capture_histogram(&a, false, LGEMU_HIST_START, 0, 0));
    assert(read_n(&a, 14) == -ENODATA); /* old data is not served to a new start */
    run(); assert(frames == 1 && !read_n(&a, 14) && total(13, 0) == expect[3][13]);
    /* a TA's session (lgemu-drv.h's calls): its own flag, the shared data, blocks numbered 0..n-1 */
    bool t = false;
    static u8 tbuf[16 * HIST_BLOCK];
    assert(lgemu_capture_histogram_blocks(&t, tbuf, 16) == -EINVAL);
    assert(lgemu_capture_histogram_preset(&t, 1) == -EINVAL);
    lgemu_capture_histogram_start(&t);
    lgemu_capture_histogram_start(&t);
    assert(t && hist.users == 2);
    assert(lgemu_capture_histogram_blocks(&t, tbuf, 17) == -EINVAL);
    memset(tbuf, 0xee, sizeof(tbuf));
    assert(!lgemu_capture_histogram_blocks(&t, tbuf, 16));
    for (u32 k = 0; k < 16; k++) {
        u32 index; memcpy(&index, tbuf + k * HIST_BLOCK, 4);
        u16 v; memcpy(&v, tbuf + k * HIST_BLOCK + 4 + 2 * 255, 2);
        assert(index == k && (k < 14 || v == 0)); /* preset 3 has 14 blocks: the rest zeros */
    }
    assert(!memcmp(tbuf + 13 * HIST_BLOCK, buf + 13 * HIST_BLOCK, HIST_BLOCK));
    assert(lgemu_capture_histogram_preset(&t, 4) == -EINVAL);
    assert(!lgemu_capture_histogram_preset(&t, 0) && hist.work.delay == 200);
    run(); assert(!lgemu_capture_histogram_blocks(&t, tbuf, 16));
    memcpy(buf, tbuf, sizeof(buf)); assert(total(0, 0) == expect[0][0]);
    lgemu_capture_histogram_stop(&t);
    assert(!t && hist.users == 1);
    lgemu_capture_histogram_stop(&a);
    hist.work.fn(&hist.work.work); /* one already running when the last client left */
    assert(!hist.work.pending);
    lgemu_capture_histogram_exit();
    puts("ok");
    return 0;
}
"""

# lgemu-drv.h's histogram section, from the header itself (its other sections need the kernel)
_drv = (MODULE / "lgemu-drv.h").read_text()
DRV_H = _drv[
    _drv.index("/* ---- the capture histogram") : _drv.index("/* ---- the V4L2 capture node")
]


def test_histogram_controls(tmp_path):
    deep = tmp_path / "a/b/c/d"
    deep.mkdir(parents=True)
    (tmp_path / "include").mkdir()
    shutil.copy(ROOT / "include/webos-capture.h", tmp_path / "include")
    shutil.copy(MODULE / "capture-histogram.c", deep)
    shutil.copy(MODULE / "lgemu.h", deep)
    (deep / "lgemu-drv.h").write_text(DRV_H)
    linux = tmp_path / "linux"
    linux.mkdir()
    for name in (
        "build_bug",
        "compat",
        "module",
        "mutex",
        "slab",
        "uaccess",
        "unaligned",
        "wait",
        "workqueue",
        "types",
    ):
        (linux / f"{name}.h").write_text('#include "fixture.h"\n')
    (tmp_path / "fixture.h").write_text(FIXTURE)
    totals = MEASURED_TOTALS
    assert [len(t) for t in totals] == [16, 16, 16, 14]
    table = ",".join("{" + ",".join(map(str, t)) + "}" for t in totals)
    (deep / "runner.c").write_text(RUNNER % {"totals": table})
    exe = tmp_path / "runner"
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-Wall",
            "-Werror",
            "-Wno-unused-function",
            "-fsanitize=address,undefined",
            "-no-pie",  # u32 user pointers, as from ARM32
            "-I",
            str(tmp_path),
            "-I",
            str(deep),
            "-o",
            str(exe),
            str(deep / "runner.c"),
        ],
        check=True,
    )
    assert subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout == "ok\n"
