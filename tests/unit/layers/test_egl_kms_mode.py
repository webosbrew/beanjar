#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the mode's choice of egl-kms (guest/layers/gl/src/egl-kms.c) on the host and check it: the
graphic plane's size from the kernel command line's hwopt= (digit 14, LG's table, as
targets.graphic_resolution), and the mode picked from a sink's list: EGL_KMS_MODE's size, else a
progressive mode of the graphic plane's size (60 Hz, else the highest refresh), else the sink's
preferred mode."""

import subprocess
from pathlib import Path

TOP = Path(__file__).resolve().parents[3]
SOURCE = TOP / "guest/layers/gl/src/egl-kms.c"


def test_mode_choice(tmp_path):
    source = SOURCE.read_text()
    section = source[
        source.index("/* ---- the mode's choice") : source.index("/* ---- end of the mode's choice")
    ]
    runner = tmp_path / "runner.c"
    runner.write_text(
        r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <xf86drmMode.h>
"""
        + section
        + r"""
#define M(w, h, r, t, f) {.hdisplay = w, .vdisplay = h, .vrefresh = r, .type = t, .flags = f}
#define P DRM_MODE_TYPE_PREFERRED
#define I DRM_MODE_FLAG_INTERLACE
int main(void)
{
    int w = 0, h = 0;
    /* WT1H's board.cmdline: digit 14 is 2 */
    assert(graphic_of_cmdline("rdinit=/init chip=H13B0 hwopt=201204001004002001 debugMode=3", &w,
                              &h) && w == 1920 && h == 1080);
    /* W16R's 6, at the start of the line */
    assert(graphic_of_cmdline("hwopt=000100000000006000", &w, &h) && w == 1280 && h == 720);
    assert(graphic_of_cmdline("hwopt=000100000000004000\n", &w, &h) && w == 3840 && h == 2160);
    /* none, too short, outside the table, or only part of another word */
    assert(!graphic_of_cmdline("rdinit=/init", &w, &h));
    assert(!graphic_of_cmdline("hwopt=2012040010", &w, &h));
    assert(!graphic_of_cmdline("hwopt=201204001004009001", &w, &h));
    assert(!graphic_of_cmdline("xhwopt=201204001004002001", &w, &h));
    assert(!graphic_of_cmdline("", &w, &h));

    /* a capture card's list: 1280x720 preferred, 1920x1080 at 50 and 60, interlaced too */
    drmModeModeInfo card[] = {
        M(1280, 720, 60, P, 0),  M(4096, 2160, 60, 0, 0), M(3840, 2160, 30, 0, 0),
        M(1920, 1080, 50, 0, 0), M(1920, 1080, 60, 0, I), M(1920, 1080, 60, 0, 0),
        M(1920, 1080, 30, 0, 0), M(1280, 720, 50, 0, 0),
    };
    int n = sizeof card / sizeof card[0];
    assert(choose_mode(card, n, 0, 0, 1920, 1080) == 5);
    /* no graphic plane (a VM's virtio-gpu): the preferred mode */
    assert(choose_mode(card, n, 0, 0, 0, 0) == 0);
    /* EGL_KMS_MODE first */
    assert(choose_mode(card, n, 3840, 2160, 1920, 1080) == 2);
    /* EGL_KMS_MODE not offered: as without it */
    assert(choose_mode(card, n, 800, 600, 1920, 1080) == 5);
    /* the graphic plane's size not offered: the preferred mode */
    assert(choose_mode(card, n, 0, 0, 2560, 1080) == 0);
    /* no 60 Hz at that size: the highest refresh, progressive only */
    drmModeModeInfo pal[] = {M(1920, 1080, 25, 0, 0), M(1920, 1080, 60, 0, I),
                             M(1920, 1080, 50, 0, 0), M(1280, 720, 50, P, 0)};
    assert(choose_mode(pal, 4, 0, 0, 1920, 1080) == 2);
    /* only interlaced at that size: the preferred mode */
    drmModeModeInfo il[] = {M(1920, 1080, 60, 0, I), M(1280, 720, 60, P, 0)};
    assert(choose_mode(il, 2, 0, 0, 1920, 1080) == 1);
    /* no preferred mode: the first; no modes: none */
    drmModeModeInfo plain[] = {M(1024, 768, 60, 0, 0), M(800, 600, 60, 0, 0)};
    assert(choose_mode(plain, 2, 0, 0, 1920, 1080) == 0);
    assert(choose_mode(plain, 0, 0, 0, 1920, 1080) == -1);
    return 0;
}
"""
    )
    binary = tmp_path / "runner"
    cflags = subprocess.run(
        ["pkg-config", "--cflags", "libdrm"], check=True, capture_output=True, text=True
    ).stdout.split()
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            *cflags,
            "-o",
            binary,
            runner,
        ],
        check=True,
    )
    subprocess.run([binary], check=True, timeout=10)
