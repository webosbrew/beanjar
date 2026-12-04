#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile lg115x's secure-world requests over /dev/lg/se0 (se-tee.c) against a controlled kernel
API and lgemu's histogram calls: the request window's open, invoke and close as the O22 family's
client writes them, every TA but pqeuta absent (item not found), memrefs only inside the SE
region, and pqeuta's commands over the shared histogram (START's checks, GET's block by index,
UNINIT keeping it running, close and the starting file's release stopping it)."""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MODULE = ROOT / "guest/kernel/modules/lg115x"
LGEMU = ROOT / "guest/kernel/modules/lgemu"

FIXTURE = r"""
#ifndef FIXTURE_H
#define FIXTURE_H
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64;
#define KBUILD_MODNAME "lg115x"
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define pr_info(...) ((void)0)
struct task_struct {char comm[16];};
extern struct task_struct *current;
static inline u32 get_unaligned_le32(const void *p) {u32 v; memcpy(&v, p, 4); return v;}
static inline u64 get_unaligned_le64(const void *p) {u64 v; memcpy(&v, p, 8); return v;}
static inline void put_unaligned_le32(u32 v, void *p) {memcpy(p, &v, 4);}
#endif
"""

DRV_H = r"""
#include "fixture.h"
#define LGEMU_HIST_BLOCKS 16
#define LGEMU_HIST_BLOCK  1540
void lgemu_capture_histogram_start(bool *started);
void lgemu_capture_histogram_stop(bool *started);
unsigned int lgemu_capture_histogram_count(u32 preset);
int lgemu_capture_histogram_preset(bool *started, u32 preset);
int lgemu_capture_histogram_blocks(bool *started, u8 *buf, unsigned int n);
"""

RUNNER = r"""
#include "fixture.h"
#include "se-tee.c"

static struct task_struct task = {.comm = "runner"};
struct task_struct *current = &task;

/* lgemu's histogram: users, the last preset, how often it was set, data or not */
static int users, presets, nodata;
static u32 preset = 99;
void lgemu_capture_histogram_start(bool *s) {if (!*s) {*s = true; users++;}}
void lgemu_capture_histogram_stop(bool *s) {if (*s) {*s = false; users--;}}
unsigned int lgemu_capture_histogram_count(u32 p) {return p < 4 ? (p == 3 ? 14 : 16) : 0;}
int lgemu_capture_histogram_preset(bool *s, u32 p)
{assert(*s && p < 4); preset = p; presets++; return 0;}
/* block i: index i, every bin preset * 100 + i */
int lgemu_capture_histogram_blocks(bool *s, u8 *buf, unsigned int n)
{
    if (!*s) return -EINVAL;
    if (nodata) return -ENODATA;
    for (unsigned int i = 0; i < n; i++) {
        u8 *b = buf + i * LGEMU_HIST_BLOCK;
        put_unaligned_le32(i, b);
        for (int k = 0; k < 768; k++) {u16 v = preset * 100 + i; memcpy(b + 4 + 2 * k, &v, 2);}
    }
    return 0;
}

#define BASE 0x7d300000u
#define SIZE 0x100000u
static u8 mem[SIZE];
static const struct se_tee_rwsm r = {mem, BASE, SIZE};
static u8 *const w = mem + SIZE - SE_TEE_WINDOW;
#define WPHYS (BASE + SIZE - SE_TEE_WINDOW)
static const u8 PQ[16] = {0xb9, 0xe4, 0x6c, 0x38, 0x61, 0x8e, 0x11, 0xee,
                          0x8c, 0x99, 0x02, 0x42, 0xac, 0x12, 0x00, 0x02};
static int a_file, b_file; /* the files requests come through */

static u32 word(unsigned int off) {return get_unaligned_le32(w + off);}
static void put(unsigned int off, u32 v) {put_unaligned_le32(v, w + off);}

/* as the client: w0..w6 cleared and set, the result words cleared */
static void request(u32 type, u32 cmd, u32 session, u32 nparams)
{
    memset(w, 0, 0x20);
    put(0, type); put(4, cmd); put(0xc, session); put(0x18, nparams);
}
static void param(int i, u32 type, u64 a, u64 b)
{
    u8 *s = w + 0x20 + 0x20 * i;
    memset(s, 0, 0x20);
    memcpy(s, &type, 4); memcpy(s + 8, &a, 8); memcpy(s + 0x10, &b, 8);
}
static u32 open_ta(const u8 *uuid, u32 *session)
{
    request(0, 0, 0, 1);
    memset(w + 0x20, 0, 0x80);
    memcpy(w + 0x28, uuid, 16);
    lx_se_tee_request(&r, &a_file);
    *session = word(0xc);
    return word(0x10);
}
/* an invoke as ca_invoke_command makes it: p0 a temporary memref of size bytes at window +0x400
 * (its contents in buf, copied back), p1 a value {0, 0} */
static u32 invoke(u32 session, u32 cmd, void *buf, u32 size, const void *file)
{
    request(1, cmd, session, 4);
    memcpy(w + 0x400, buf, size);
    param(0, 7, WPHYS + 0x400, size);
    param(1, 3, 0, 0);
    param(2, 0, 0, 0);
    param(3, 0, 0, 0);
    lx_se_tee_request(&r, file);
    memcpy(buf, w + 0x400, size);
    return word(0x10);
}
static u8 msg[0x34];
static u32 start(u32 session, u32 p, u32 y, u32 c, const void *file)
{
    memset(msg, 0, sizeof(msg));
    memset(msg, 0xaf, 0x20); /* romeo_msg's data, its first byte the preset */
    msg[0] = p;
    put_unaligned_le32(y, msg + 0x20);
    put_unaligned_le32(c, msg + 0x24);
    return invoke(session, 10, msg, sizeof(msg), file);
}

int main(void)
{
    static const u8 other[16] = {0xa1, 0xbc, 0x89, 0x0f, 0x21, 0xdc, 0xf5, 0x4b,
                                 0x97, 0x45, 0xd6, 0xf6, 0xa0, 0xe7, 0x68, 0xf6};
    static u8 block[1540];
    u32 s, s2, x;

    /* any other TA: absent, from the TEE, no session */
    assert(open_ta(other, &x) == TEEC_ERROR_ITEM_NOT_FOUND && !x && word(0x14) == TEEC_ORIGIN_TEE);
    /* pqeuta: a session from the TA, its id the client's taid (10), which ca_invoke_command
     * checks; an open while it is open is the same session */
    assert(open_ta(PQ, &s) == TEEC_SUCCESS && s == 10 && word(0x14) == TEEC_ORIGIN_TRUSTED_APP);
    assert(open_ta(PQ, &s2) == TEEC_SUCCESS && s2 == s);

    /* INIT: 0; an unknown command: bad parameters, from the TA */
    u8 init[52] = {0};
    assert(invoke(s, 0, init, sizeof(init), &a_file) == 0);
    assert(invoke(s, 3, init, sizeof(init), &a_file) == TEEC_ERROR_BAD_PARAMETERS);
    assert(word(0x14) == TEEC_ORIGIN_TRUSTED_APP);
    /* a session that is not open: bad parameters, from the TEE */
    assert(invoke(12345, 0, init, sizeof(init), &a_file) == TEEC_ERROR_BAD_PARAMETERS);
    assert(word(0x14) == TEEC_ORIGIN_TEE);

    /* START: the real TA's checks (size 0x34, Y and C addresses not 0) before anything starts */
    assert(start(s, 0, 0, 2, &a_file) == 0xffffffffu && !users);
    assert(start(s, 0, 1, 0, &a_file) == 0xfffffffeu && !users);
    assert(invoke(s, 10, msg, 0x30, &a_file) == TEEC_ERROR_BAD_PARAMETERS && !users);
    assert(start(s, 4, 1, 2, &a_file) == TEEC_ERROR_BAD_PARAMETERS && !users);
    /* started, the preset set once; the same preset again does not set it (it would put the
     * next update off again); another one does */
    assert(start(s, 1, 1, 2, &a_file) == 0 && users == 1 && preset == 1 && presets == 1);
    assert(start(s, 1, 1, 2, &a_file) == 0 && users == 1 && presets == 1);
    assert(start(s, 2, 1, 2, &a_file) == 0 && users == 1 && preset == 2 && presets == 2);

    /* GET: the block of the index in word 0, whole */
    for (u32 i = 0; i < 16; i++) {
        memset(block, 0xee, sizeof(block));
        put_unaligned_le32(i, block);
        assert(invoke(s, 8, block, sizeof(block), &a_file) == 0);
        u16 v; memcpy(&v, block + 4 + 2 * 767, 2);
        assert(get_unaligned_le32(block) == i && v == 200 + i);
        memcpy(&v, block + 4, 2);
        assert(v == 200 + i);
    }
    put_unaligned_le32(16, block);
    assert(invoke(s, 8, block, sizeof(block), &a_file) == TEEC_ERROR_BAD_PARAMETERS);
    assert(invoke(s, 8, block, 1000, &a_file) == TEEC_ERROR_BAD_PARAMETERS);

    /* a memref outside the SE region (or running past it): refused */
    request(1, 8, s, 4);
    param(0, 7, BASE - 0x1000, 1540);
    lx_se_tee_request(&r, &a_file);
    assert(word(0x10) == TEEC_ERROR_BAD_PARAMETERS);
    request(1, 8, s, 4);
    param(0, 7, BASE + SIZE - 1000, 1540);
    lx_se_tee_request(&r, &a_file);
    assert(word(0x10) == TEEC_ERROR_BAD_PARAMETERS);
    /* a value parameter keeps its a and b */
    request(1, 0, s, 4);
    param(0, 7, WPHYS + 0x400, 52);
    param(1, 3, 7, 9);
    lx_se_tee_request(&r, &a_file);
    assert(word(0x10) == 0 && get_unaligned_le64(w + 0x48) == 7 && get_unaligned_le64(w + 0x50) == 9);

    /* before any data: empty blocks, numbered */
    nodata = 1;
    assert(start(s, 2, 1, 2, &a_file) == 0);
    put_unaligned_le32(5, block);
    assert(invoke(s, 8, block, sizeof(block), &a_file) == 0);
    assert(get_unaligned_le32(block) == 5 && !block[4] && !block[1539]);
    nodata = 0;

    /* UNINIT (every iteration) keeps it running, and the preset as it was */
    assert(invoke(s, 9, init, sizeof(init), &a_file) == 0 && users == 1);
    assert(start(s, 2, 1, 2, &a_file) == 0 && users == 1 && presets == 2);
    /* another file's close does not stop it; the starting file's does */
    lx_se_tee_release(&b_file);
    assert(users == 1);
    lx_se_tee_release(&a_file);
    assert(!users);
    /* the next START through another file; the session's close stops it */
    assert(start(s2, 0, 1, 2, &b_file) == 0 && users == 1);
    request(2, 0, s2, 0);
    lx_se_tee_request(&r, &b_file);
    assert(word(0x10) == 0 && !users);
    assert(invoke(s2, 0, init, sizeof(init), &b_file) == TEEC_ERROR_BAD_PARAMETERS);
    request(2, 0, s2, 0);
    lx_se_tee_request(&r, &b_file);
    assert(word(0x10) == TEEC_ERROR_BAD_PARAMETERS);
    /* opened again: the same id; the module going ends every session */
    assert(open_ta(PQ, &s) == TEEC_SUCCESS && s == 10);
    assert(start(s, 0, 1, 2, &a_file) == 0 && users == 1);
    lx_se_tee_exit();
    assert(!users);
    assert(invoke(s, 0, init, sizeof(init), &a_file) == TEEC_ERROR_BAD_PARAMETERS);
    puts("ok");
    return 0;
}
"""


def test_se_tee(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    shutil.copy(MODULE / "se-tee.c", src)
    shutil.copy(MODULE / "se-tee.h", src)
    shutil.copy(LGEMU / "lgemu-tee.h", src)
    (src / "lgemu-drv.h").write_text(DRV_H)
    linux = tmp_path / "linux"
    linux.mkdir()
    for name in ("kernel", "module", "sched", "string", "unaligned", "types"):
        (linux / f"{name}.h").write_text('#include "fixture.h"\n')
    (tmp_path / "fixture.h").write_text(FIXTURE)
    (src / "runner.c").write_text(RUNNER)
    exe = tmp_path / "runner"
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-Wall",
            "-Werror",
            "-Wno-unused-function",
            "-fsanitize=address,undefined",
            "-I",
            str(tmp_path),
            "-I",
            str(src),
            "-o",
            str(exe),
            str(src / "runner.c"),
        ],
        check=True,
    )
    assert subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout == "ok\n"
