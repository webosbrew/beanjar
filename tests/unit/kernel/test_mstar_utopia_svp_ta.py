#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile mstar-utopia's SVP TA stand-in (svp-ta.c) on the host and drive it as W18A's board HAL
does at a video disconnect (libkadaptor's Mstar_DRM_SVP_*): a session opens, Set_Mute_Flag (15,
p0 value in, p1 value out) and Set_Scaler_Status (16, p0 value in) succeed and keep their values,
Close (13) succeeds; the secure-buffer commands of protected content (5 to 12, 14) are not
supported, and a mute flag without its value parameter is a bad parameter."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MODULE = ROOT / "guest/kernel/modules/mstar-utopia"
LGEMU = ROOT / "guest/kernel/modules/lgemu"


def test_disconnect_sequence(tmp_path):
    source = (MODULE / "svp-ta.c").read_text()
    head = source[source.index("#define OPEN") : source.index("static int tee_show")]
    start = source.index("/* ---- the TA ---- */")
    section = source[start : source.index("/* ---- end of the TA ---- */")]
    (tmp_path / "linux").mkdir()
    (tmp_path / "linux/types.h").write_text(
        "#include <stdint.h>\n#include <stddef.h>\n#include <stdbool.h>\n"
        "typedef uint8_t u8;\ntypedef uint32_t u32;\n"
    )
    runner = tmp_path / "runner.c"
    runner.write_text(
        r"""
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "lgemu-tee.h"
#define TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_INPUT  1
#define TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_OUTPUT 2
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define GFP_KERNEL 0
#define kzalloc(n, f) calloc(1, n)
#define kfree free
#define pr_info(...) snprintf(logline, sizeof(logline), __VA_ARGS__)
static char logline[160];
static struct { const char *comm; } task = {"videosinkmanage"}, *current = &task;
static int tee_counts, counted;
static void lgemu_count(int *c, const char *what, u32 a, u32 b) { counted++; }
"""
        + head
        + section
        + r"""
int main(void)
{
    void *state = NULL;
    struct lgemu_ta_param p[4] = {{0}};

    assert(svp_open(&state, p) == TEEC_SUCCESS && state);
    /* Set_Mute_Flag(sess, 1): p0 value in a=1, p1 value out */
    p[0].type = TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_INPUT, p[0].a = 1;
    p[1].type = TEE_IOCTL_PARAM_ATTR_TYPE_VALUE_OUTPUT;
    assert(svp_invoke(state, 15, p) == TEEC_SUCCESS);
    assert(((struct svp_session *)state)->mute == 1);
    assert(p[0].a == 1); /* the caller reads it back: 3 would clear its state */
    /* Set_Scaler_Status(sess, 0) */
    p[1].type = 0, p[0].a = 0;
    assert(svp_invoke(state, 16, p) == TEEC_SUCCESS);
    assert(((struct svp_session *)state)->scaler == 0);
    /* no value: a bad parameter, the flag kept */
    p[0].type = 0;
    assert(svp_invoke(state, 15, p) == TEEC_ERROR_BAD_PARAMETERS);
    assert(((struct svp_session *)state)->mute == 1);
    /* protected content's secure buffers: not here */
    for (u32 cmd = 5; cmd <= 14; cmd++)
        if (cmd != 13)
            assert(svp_invoke(state, cmd, p) == TEEC_ERROR_NOT_SUPPORTED);
    assert(svp_invoke(state, 13, p) == TEEC_SUCCESS);
    assert(svp_invoke(state, 99, p) == TEEC_ERROR_NOT_SUPPORTED);
    svp_close(state);
    assert(counted == 1 + 3 + 9 + 2);
    puts("ok");
    return 0;
}
"""
    )
    exe = tmp_path / "runner"
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-Wall",
            "-Werror",
            "-I",
            str(tmp_path),
            "-I",
            str(LGEMU),
            "-o",
            str(exe),
            str(runner),
        ],
        check=True,
    )
    assert subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout == "ok\n"
