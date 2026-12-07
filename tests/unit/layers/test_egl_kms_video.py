#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the video's choice of egl-kms (guest/layers/gl/src/egl-video.c, a bare-metal board's video
under the OSD) on the host and check it: never on virtio-gpu (a VM's display, whose host viewer
draws the video), never with EGL_KMS_VIDEO=0, else when the media helper's socket directory is
there; and the media audio's float samples to 16 bits, rounded and clipped."""

import subprocess
from pathlib import Path

TOP = Path(__file__).resolve().parents[3]
SOURCE = TOP / "guest/layers/gl/src/egl-video.c"


def test_choice(tmp_path):
    source = SOURCE.read_text()
    section = source[
        source.index("/* ---- the video's choice") : source.index(
            "/* ---- end of the video's choice"
        )
    ]
    runner = tmp_path / "runner.c"
    runner.write_text(
        r"""
#include <assert.h>
#include <string.h>
"""
        + section
        + r"""
int main(void)
{
    /* a VM: never, whatever else */
    assert(!video_choice("virtio_gpu", NULL, 1));
    assert(!video_choice("virtio_gpu", "1", 1));
    /* a board's display controller: when the helper's directory is there */
    assert(video_choice("rockchip", NULL, 1));
    assert(!video_choice("rockchip", NULL, 0));
    assert(video_choice(NULL, NULL, 1));
    /* EGL_KMS_VIDEO=0 turns it off, =1 still needs the helper */
    assert(!video_choice("rockchip", "0", 1));
    assert(video_choice("rockchip", "1", 1));
    assert(!video_choice("rockchip", "1", 0));
    assert(video_choice("rockchip", "", 1));
    float in[] = {0.0f, 1.0f, -1.0f, 2.0f, -2.0f, 0.5f, -0.5f, 1e-5f};
    short out[8];
    to_s16(in, out, 8);
    assert(out[0] == 0 && out[1] == 32767 && out[2] == -32767 && out[3] == 32767 &&
           out[4] == -32768 && out[5] == 16384 && out[6] == -16384 && out[7] == 0);
    return 0;
}
"""
    )
    exe = tmp_path / "runner"
    subprocess.run(
        ["cc", "-std=c11", "-Wall", "-Werror", "-Wno-unused-function", "-o", exe, runner],
        check=True,
    )
    subprocess.run([exe], check=True)
