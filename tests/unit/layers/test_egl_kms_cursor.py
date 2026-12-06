#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the cursor's geometry of egl-kms (guest/layers/gl/src/egl-kms.c, the cursor on a bare-metal
board's display controller) on the host and check it: libim's position less the hotspot, scaled
from its screen to the mode, as the host viewer places the cursor; the picture scaled to its drawn
size, nearest pixel, premultiplied, the rest of the buffer transparent; nothing shown while the
cursor plane is hidden or has no picture."""

import subprocess
from pathlib import Path

TOP = Path(__file__).resolve().parents[3]
SOURCE = TOP / "guest/layers/gl/src/egl-kms.c"


def test_geometry(tmp_path):
    source = SOURCE.read_text()
    section = source[
        source.index("/* ---- the cursor's geometry") : source.index(
            "/* ---- end of the cursor's geometry"
        )
    ]
    runner = tmp_path / "runner.c"
    runner.write_text(
        r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "%s/include/webos-gfx.h"
#define CURSOR_SIZE 256
"""
        % TOP
        + section
        + r"""
static uint8_t dst[CURSOR_SIZE * 1024], src[4 * 4 * 2];
int main(void)
{
    unsigned w, h;
    int x, y;
    /* libim's 80x95 picture, hotspot (9, 9), at (960, 540) of 1920x1080 */
    struct webos_gfx_cursor c = {.visible = 1, .x = 960, .y = 540, .screen_w = 1920,
                                 .screen_h = 1080, .pitch = 1024, .width = 80, .height = 95,
                                 .draw_w = 80, .draw_h = 95, .hot_x = 9, .hot_y = 9};
    assert(cursor_place(&c, 1920, 1080, &w, &h, &x, &y) && w == 80 && h == 95 && x == 951 &&
           y == 531);
    /* a 1280x720 mode: two thirds of everything */
    assert(cursor_place(&c, 1280, 720, &w, &h, &x, &y) && w == 53 && h == 63 && x == 634 &&
           y == 354);
    /* drawn larger than the picture: the hotspot scales with it */
    c.draw_w = 160, c.draw_h = 190;
    assert(cursor_place(&c, 1920, 1080, &w, &h, &x, &y) && w == 160 && h == 190 && x == 942 &&
           y == 522);
    /* at the top left corner the picture starts off the screen */
    c.x = c.y = 0;
    assert(cursor_place(&c, 1280, 720, &w, &h, &x, &y) && x == -12 && y == -12);
    /* hidden, or no picture yet */
    c.visible = 0;
    assert(!cursor_place(&c, 1920, 1080, &w, &h, &x, &y));
    c.visible = 1, c.width = 0;
    assert(!cursor_place(&c, 1920, 1080, &w, &h, &x, &y));

    /* a 2x2 picture (rows of 16 bytes), drawn 4x4: each pixel twice each way, premultiplied */
    struct webos_gfx_cursor p = {.visible = 1, .pitch = 16, .width = 2, .height = 2};
    const uint8_t px[4][4] = {{200, 100, 50, 255}, {200, 100, 50, 128}, {0, 0, 0, 0},
                              {255, 255, 255, 51}};
    memcpy(src, px[0], 4), memcpy(src + 4, px[1], 4);
    memcpy(src + 16, px[2], 4), memcpy(src + 20, px[3], 4);
    memset(dst, 0xAB, sizeof dst);
    cursor_draw(dst, 1024, &p, src, 4, 4);
    const uint8_t *r0 = dst, *r3 = dst + 3 * 1024;
    assert(!memcmp(r0, "\xc8\x64\x32\xff", 4) && !memcmp(r0 + 4, r0, 4));
    assert(r0[8] == 100 && r0[9] == 50 && r0[10] == 25 && r0[11] == 128);
    assert(!memcmp(r3, "\0\0\0\0", 4) && !memcmp(r3 + 8, "\x33\x33\x33\x33", 4));
    /* the rest of the buffer is transparent */
    assert(r0[16] == 0 && dst[4 * 1024] == 0 && dst[sizeof dst - 1] == 0);
    return 0;
}
"""
    )
    binary = tmp_path / "runner"
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            "-o",
            binary,
            runner,
        ],
        check=True,
    )
    subprocess.run([binary], check=True, timeout=10)
