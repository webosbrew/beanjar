// SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
// SPDX-License-Identifier: GPL-2.0-only
/* video60's histogram controls (libvtcapture 1.0.0-56 on: vtCapture_initHistogram and the rest),
 * as measured on a ponytail OLED (docs/research/video/capture-histogram.md, "Region map and bin
 * scale"): START, PRESET, DATA and STOP. While any open file has started it, a worker asks the
 * front end for the composed picture (BLENDED) at 160 x 90, one RGBA value per sample point of
 * the set's 12-pixel grid, every 100 ms, and counts each block's points into 256 bins per
 * channel. Nothing runs while no one has started it. No front end, no data: a read waits for
 * the first update after START (at most HIST_FIRST) and without data gets -ENODATA; a failed
 * capture keeps the last data, as a read between two updates does on the set. rtk.ko's histogram
 * TA (rtk/tee-ta.c), libvtcapture's path on Realtek's webOS 24 builds, reads the same blocks
 * through lgemu-drv.h's calls: a user of its own, which never waits. */
#define pr_fmt(fmt) "capture: " fmt
#include <linux/build_bug.h>
#include <linux/compat.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/slab.h>
#include <linux/uaccess.h>
#include <linux/unaligned.h>
#include <linux/wait.h>
#include <linux/workqueue.h>
#include "lgemu.h"
#include "lgemu-drv.h"
#include "../../../../include/webos-capture.h"

#define HIST_COLS   160
#define HIST_ROWS   90
#define HIST_BLOCKS LGEMU_HIST_BLOCKS
#define HIST_BINS   (3 * 256)
#define HIST_BLOCK  LGEMU_HIST_BLOCK /* u32 index, then R, G and B as LE u16 counts */
static_assert(HIST_BLOCK == 4 + HIST_BINS * 2);
/* every 12 frames of the set's usual 120 Hz panel; 50 Hz content (100 Hz, 120 ms) not modelled */
#define HIST_PERIOD msecs_to_jiffies(LGEMU_HIST_PERIOD_MS)
#define HIST_SWITCH msecs_to_jiffies(200)  /* PRESET to the next update: the set's 232-246 ms */
#define HIST_FIRST  msecs_to_jiffies(1000) /* how long a read waits for the first data */

/* Each block's rectangle in permille of the picture: x0, x1, y0, y1, end exclusive. The table of
 * LG's picture analysis (docs/research/video/capture-histogram.md, "The LG algorithm"), 16 blocks
 * per preset; preset 3 repeats block 13 for entries 14 and 15, which a reader does not use. */
static const u16 regions[4][16][4] = {
    {
        /* preset 0 */
        {250, 750, 0, 1000},
        {200, 800, 800, 1000},
        {300, 700, 300, 700},
        {100, 400, 0, 200},
        {0, 500, 0, 1000},
        {0, 290, 670, 1000},
        {0, 200, 240, 760},
        {0, 300, 0, 375},
        {500, 1000, 0, 1000},
        {700, 1000, 670, 1000},
        {800, 1000, 240, 760},
        {350, 650, 0, 200},
        {600, 900, 0, 200},
        {700, 1000, 0, 375},
        {300, 700, 0, 126},
        {0, 130, 300, 700},
    },
    {
        /* preset 1 */
        {250, 750, 127, 874},
        {200, 800, 724, 874},
        {300, 700, 351, 649},
        {100, 400, 127, 276},
        {0, 500, 127, 874},
        {0, 290, 627, 874},
        {0, 200, 306, 694},
        {0, 300, 127, 407},
        {500, 1000, 127, 874},
        {700, 1000, 627, 874},
        {800, 1000, 306, 694},
        {350, 650, 127, 276},
        {600, 900, 127, 276},
        {700, 1000, 127, 407},
        {300, 700, 0, 127},
        {0, 130, 300, 700},
    },
    {
        /* preset 2 */
        {315, 685, 0, 1000},
        {278, 722, 800, 1000},
        {352, 648, 300, 700},
        {204, 426, 0, 200},
        {130, 500, 0, 1000},
        {130, 345, 670, 1000},
        {130, 278, 240, 760},
        {130, 352, 0, 375},
        {500, 870, 0, 1000},
        {648, 870, 670, 1000},
        {722, 870, 240, 760},
        {389, 611, 0, 200},
        {574, 796, 0, 200},
        {648, 870, 0, 375},
        {300, 700, 0, 127},
        {0, 130, 300, 700},
    },
    {
        /* preset 3 */
        {500, 1000, 100, 900},
        {300, 700, 0, 1000},
        {0, 500, 100, 900},
        {330, 670, 300, 670},
        {230, 770, 740, 1000},
        {660, 1000, 620, 1000},
        {740, 1000, 270, 730},
        {700, 1000, 0, 375},
        {600, 900, 0, 200},
        {350, 650, 0, 200},
        {100, 400, 0, 200},
        {0, 300, 0, 375},
        {0, 260, 270, 730},
        {0, 340, 620, 1000},
        {0, 340, 620, 1000},
        {0, 340, 620, 1000},
    },
};

static const u8 block_count[4] = {16, 16, 16, 14};

static void update(struct work_struct *work);

static struct {
    struct mutex lock; /* everything below but rgba and next, which only the worker uses */
    struct delayed_work work;
    wait_queue_head_t wait;
    unsigned int users;
    u32 preset; /* the last PRESET, which the next update starts with; global, kept across STOP */
    u32 layout; /* the layout of data */
    bool valid, tried; /* data; an update has run since the first START */
    u16 data[HIST_BLOCKS][HIST_BINS];
    u16 next[HIST_BLOCKS][HIST_BINS];
    u8 rgba[HIST_COLS * HIST_ROWS * 4];
} hist = {
    .lock = __MUTEX_INITIALIZER(hist.lock),
    .work = __DELAYED_WORK_INITIALIZER(hist.work, update, 0),
    .wait = __WAIT_QUEUE_HEAD_INITIALIZER(hist.wait),
};

/* A permille position on a grid of w points, as LG's analysis rounds it. */
static unsigned int bound(unsigned int permille, unsigned int w)
{
    return (((permille >> 2) * w) & 0xffff) / 250;
}

/* floor(n / d) for d > 0, also below zero */
static s32 floor_div(s32 n, s32 d)
{
    return n / d - (n % d < 0);
}

static u8 clamp8(s32 v)
{
    return v < 0 ? 0 : v > 255 ? 255 : v;
}

/* BT.709 limited range YCbCr of one RGBA sample, truncated to 8 bits: Y' = 0.2126 R + 0.7152 G +
 * 0.0722 B, Y = 16 + 219 Y'/255, Cb = 128 + 224 (B - Y')/(1.8556 * 255), Cr = 128 + 224 (R - Y')/
 * (1.5748 * 255); the weights in ten-thousandths, so each is one exact division and a floor */
static void encode(const u8 *p, s32 *y, s32 *cb, s32 *cr)
{
    s32 r = p[0], g = p[1], b = p[2];
    *y = 16 + (219 * (2126 * r + 7152 * g + 722 * b)) / (255 * 10000);
    *cb = 128 + floor_div(224 * (9278 * b - 2126 * r - 7152 * g), 255 * 18556);
    *cr = 128 + floor_div(224 * (7874 * r - 7152 * g - 722 * b), 255 * 15748);
}

/* LG's analysis does not see RGB: its TA reads an NV12 picture from the capture hardware, with the
 * chroma of each 2 x 2 block repeated and not interpolated, and decodes it to RGB with BT.601
 * limited range in integers before it counts (docs/research/video/capture-histogram.md, "The LG
 * algorithm"). Both halves are reproduced here: each sample is encoded as above (the encode is a
 * fit to measurements on a set, not something seen in the code), keeps its own Y, takes the CbCr
 * of its block's top-left sample (the capture hardware is unknown; the simplest reading of
 * "repeated"), and is decoded with the TA's exact formula: arithmetic shifts, clamped to 0..255,
 * no dither. The result replaces rgba's R, G and B. */
static void picture_to_rgb(u8 *rgba)
{
    unsigned int x, y, i, j;
    for (y = 0; y < HIST_ROWS; y += 2)
        for (x = 0; x < HIST_COLS; x += 2) {
            s32 cb, cr, unused;
            encode(rgba + (y * HIST_COLS + x) * 4, &unused, &cb, &cr);
            for (j = y; j < y + 2; j++)
                for (i = x; i < x + 2; i++) {
                    u8 *p = rgba + (j * HIST_COLS + i) * 4;
                    s32 yy, luma, u = cb - 128, v = cr - 128;
                    encode(p, &yy, &unused, &unused);
                    luma = 298 * (yy - 16);
                    p[0] = clamp8((luma + 409 * v + 128) >> 8);
                    p[1] = clamp8((luma - 100 * u - 208 * v + 128) >> 8);
                    p[2] = clamp8((luma + 516 * u + 128) >> 8);
                }
        }
}

static void count(u32 layout)
{
    unsigned int b, x, y;
    memset(hist.next, 0, sizeof(hist.next));
    picture_to_rgb(hist.rgba);
    for (b = 0; b < block_count[layout]; b++) {
        const u16 *r = regions[layout][b];
        unsigned int x0 = bound(r[0], HIST_COLS), x1 = bound(r[1], HIST_COLS);
        unsigned int y0 = bound(r[2], HIST_ROWS), y1 = bound(r[3], HIST_ROWS);
        u16 *bins = hist.next[b];
        for (y = y0; y < y1; y++)
            for (x = x0; x < x1; x++) {
                const u8 *p = hist.rgba + (y * HIST_COLS + x) * 4;
                bins[p[0]]++;
                bins[256 + p[1]]++;
                bins[512 + p[2]]++;
            }
    }
}

static void update(struct work_struct *work)
{
    unsigned long started = jiffies;
    u32 layout;
    int ret;
    mutex_lock(&hist.lock);
    layout = hist.preset;
    mutex_unlock(&hist.lock);
    ret = lgemu_capture_frame(WEBOS_CAPTURE_BLENDED, HIST_COLS, HIST_ROWS, hist.rgba);
    if (!ret)
        count(layout);
    mutex_lock(&hist.lock);
    hist.tried = true;
    if (!ret) {
        memcpy(hist.data, hist.next, sizeof(hist.data));
        hist.layout = layout;
        hist.valid = true;
    }
    if (hist.users) {
        unsigned long spent = jiffies - started;
        queue_delayed_work(system_long_wq, &hist.work,
                           spent < HIST_PERIOD ? HIST_PERIOD - spent : 0);
    }
    mutex_unlock(&hist.lock);
    wake_up_all(&hist.wait);
}

void lgemu_capture_histogram_start(bool *started)
{
    if (*started)
        return;
    *started = true;
    mutex_lock(&hist.lock);
    if (!hist.users++) {
        hist.valid = hist.tried = false;
        queue_delayed_work(system_long_wq, &hist.work, 0);
    }
    mutex_unlock(&hist.lock);
}
EXPORT_SYMBOL_GPL(lgemu_capture_histogram_start);

void lgemu_capture_histogram_stop(bool *started)
{
    if (!*started)
        return;
    *started = false;
    mutex_lock(&hist.lock);
    if (!--hist.users)
        cancel_delayed_work(&hist.work); /* a running update sees no users and stops */
    mutex_unlock(&hist.lock);
}
EXPORT_SYMBOL_GPL(lgemu_capture_histogram_stop);

unsigned int lgemu_capture_histogram_count(u32 preset)
{
    return preset < ARRAY_SIZE(block_count) ? block_count[preset] : 0;
}
EXPORT_SYMBOL_GPL(lgemu_capture_histogram_count);

int lgemu_capture_histogram_preset(bool *started, u32 preset)
{
    if (!*started || preset >= ARRAY_SIZE(block_count))
        return -EINVAL;
    mutex_lock(&hist.lock);
    hist.preset = preset;
    /* reads keep the old layout until the update this schedules, as on the set */
    mod_delayed_work(system_long_wq, &hist.work, HIST_SWITCH);
    mutex_unlock(&hist.lock);
    return 0;
}
EXPORT_SYMBOL_GPL(lgemu_capture_histogram_preset);

/* n blocks of the latest update into buf: each block's index its first word, as the caller put it
 * there (numbered) or as i; a block the layout does not have is zeros */
static int put_blocks(u8 *buf, unsigned int n, bool numbered)
{
    unsigned int i, k;
    int ret = 0;

    mutex_lock(&hist.lock);
    if (!hist.valid)
        ret = -ENODATA;
    for (i = 0; i < n && !ret; i++) {
        u8 *block = buf + i * HIST_BLOCK;
        u32 index = numbered ? get_unaligned_le32(block) : i;
        if (index >= HIST_BLOCKS) {
            ret = -EINVAL;
            break;
        }
        put_unaligned_le32(index, block);
        for (k = 0; k < HIST_BINS; k++)
            put_unaligned_le16(index < block_count[hist.layout] ? hist.data[index][k] : 0,
                               block + 4 + 2 * k);
    }
    mutex_unlock(&hist.lock);
    return ret;
}

int lgemu_capture_histogram_blocks(bool *started, u8 *buf, unsigned int n)
{
    if (!*started || n > HIST_BLOCKS)
        return -EINVAL;
    return put_blocks(buf, n, false);
}
EXPORT_SYMBOL_GPL(lgemu_capture_histogram_blocks);

static int read_blocks(void __user *ptr, u32 size)
{
    unsigned int n = size / HIST_BLOCK;
    long left;
    u8 *buf;
    int ret = 0;
    if (!n || size % HIST_BLOCK || n > HIST_BLOCKS)
        return -EINVAL;
    /* only the first update after START is waited for */
    left = wait_event_interruptible_timeout(hist.wait, READ_ONCE(hist.tried), HIST_FIRST);
    if (left < 0)
        return left;
    buf = kmalloc(size, GFP_KERNEL);
    if (!buf)
        return -ENOMEM;
    if (copy_from_user(buf, ptr, size)) {
        ret = -EFAULT;
        goto out;
    }
    ret = put_blocks(buf, n, true); /* the caller numbers the blocks */
    if (!ret && copy_to_user(ptr, buf, size))
        ret = -EFAULT;
out:
    kfree(buf);
    return ret;
}

int lgemu_capture_histogram(bool *started, bool get, u32 id, u32 size, u32 value)
{
    void __user *ptr = compat_ptr(value);
    u32 preset;
    switch (id) {
    case LGEMU_HIST_START:
    case LGEMU_HIST_STOP:
        if (get)
            return -EOPNOTSUPP;
        if (id == LGEMU_HIST_START)
            lgemu_capture_histogram_start(started);
        else
            lgemu_capture_histogram_stop(started);
        return 0;
    case LGEMU_HIST_PRESET:
        if (get)
            return -EOPNOTSUPP;
        if (!size)
            preset = value; /* a plain control: the value in place of the pointer */
        else if (size != 4 || get_user(preset, (u32 __user *)ptr))
            return size != 4 ? -EINVAL : -EFAULT;
        return lgemu_capture_histogram_preset(started, preset);
    case LGEMU_HIST_DATA:
        if (!get)
            return -EOPNOTSUPP;
        if (!*started)
            return -EINVAL;
        return read_blocks(ptr, size);
    }
    return -EOPNOTSUPP;
}

void lgemu_capture_histogram_exit(void)
{
    cancel_delayed_work_sync(&hist.work);
}
