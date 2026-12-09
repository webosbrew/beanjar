#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile mstar-utopia's DIP interrupt wait and AUDIO input-delay read-back (utopia.c) on the host
and drive them as W18R's libkadaptor does: DIP_WINDOW_TASK's command 9 with op 6 is the wait (other
ops and commands are not), and GetAudioInfo2's info 98 for a decoder answers the delay
SetAudioParam2's type 146 (decoder 0) or 147 (decoder 2) last gave it, with its return byte true,
and W18A's packed layout (types 4157 and 4158, info 4117) the same; unset parameters leave both
off."""

import subprocess
from pathlib import Path

MODULE = Path(__file__).resolve().parents[3] / "guest/kernel/modules/mstar-utopia"

HARNESS = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
#define module_param(...)
#define MODULE_PARM_DESC(...)
#define __user
#define EINVAL 22
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, v) ((x) = (v))
/* user memory: a 32-bit address is an offset in this arena */
static u8 arena[4096];
#define compat_ptr(x) ((void *)(arena + (x)))
#define copy_from_user(d, s, n) ((u8 *)(s) + (n) > arena + sizeof(arena) ? 1 : (memcpy((d), (s), (n)), 0))
#define get_user(v, p) ((v) = *(p), 0)
#define put_user(v, p) (*(p) = (v), 0)
static u32 get_unaligned_le32(const u8 *p) { return p[0] | p[1] << 8 | p[2] << 16 | (u32)p[3] << 24; }
static void put32(u32 a, u32 v) { memcpy(arena + a, &v, 4); }
static u32 get32(u32 a) { u32 v; memcpy(&v, arena + a, 4); return v; }
static int kstrtou32(const char *s, unsigned int base, u32 *v)
{
    char *end;
    *v = strtoul(s, &end, base);
    return *s && !*end ? 0 : -EINVAL;
}
static long strscpy(char *d, const char *s, size_t n)
{
    if (strlen(s) >= n)
        return -7;
    strcpy(d, s);
    return strlen(d);
}
static int lgemu_parse_u32s(const char *spec, unsigned int base, u32 *out, int n)
{
    char buf[64], *p = buf, *tok;
    int i = 0;
    strcpy(buf, spec);
    while ((tok = strsep(&p, ":")) && i < n)
        if (kstrtou32(tok, base, &out[i++]))
            return -EINVAL;
    return i == n && !tok ? 0 : -EINVAL;
}
"""

MAIN = r"""
int main(void)
{
    /* unset: neither answers */
    assert(dip_wait_parse() == 0 && audio_delay_parse() == 0);
    put32(0x100, 6);
    assert(!dip_wait_call(11, 9, 0x100));
    put32(0x200, 0), put32(0x204, 0), put32(0x208, 98), put32(0x20c, 0x300);
    assert(!audio_delay_call(48, 161, 0x200));

    dip_wait = "11:9:6";
    audio_delay = "48:160:146,147:161:98";
    assert(dip_wait_parse() == 0 && audio_delay_parse() == 0);
    /* DIP_WINDOW_TASK's {op 6, status, window}: the wait; attach (command 10, op 4) and other ops not */
    assert(dip_wait_call(11, 9, 0x100));
    put32(0x100, 4);
    assert(!dip_wait_call(11, 9, 0x100) && !dip_wait_call(11, 10, 0x100));
    put32(0x100, 6);
    assert(!dip_wait_call(48, 9, 0x100));

    /* nothing set yet: delay 0, answered */
    put32(0x300, 0xdead);
    assert(audio_delay_call(48, 161, 0x200) && get32(0x300) == 0 && arena[0x200] == 1);
    /* SetAudioParam2(0, 146, 0x64), SetAudioParam2(2, 147, 0x50): not answered here (decoded on) */
    put32(0x400, 0), put32(0x404, 0), put32(0x408, 146), put32(0x40c, 0x64);
    assert(!audio_delay_call(48, 160, 0x400));
    put32(0x404, 2), put32(0x408, 147), put32(0x40c, 0x50);
    assert(!audio_delay_call(48, 160, 0x400));
    /* another parameter type keeps the delay */
    put32(0x404, 0), put32(0x408, 160), put32(0x40c, 7);
    assert(!audio_delay_call(48, 160, 0x400));
    arena[0x200] = 0;
    assert(audio_delay_call(48, 161, 0x200) && get32(0x300) == 0x64 && arena[0x200] == 1);
    put32(0x204, 2);
    assert(audio_delay_call(48, 161, 0x200) && get32(0x300) == 0x50);
    /* another info type, module or a decoder out of range: not this */
    put32(0x208, 62);
    assert(!audio_delay_call(48, 161, 0x200));
    put32(0x208, 98), put32(0x204, 8);
    assert(!audio_delay_call(48, 161, 0x200) && !audio_delay_call(45, 161, 0x200));

    /* W18A's packed layout: {u8 ret; u32 decoder at +1; u32 type at +5; u32 value or pointer at +9} */
    audio_delay = "51:203:4157,4158:204:4117:packed";
    ad_type_count = 0;
    assert(audio_delay_parse() == 0);
    memset(arena + 0x500, 0, 16);
    put32(0x501, 2), put32(0x505, 4158), put32(0x509, 0x78);
    assert(!audio_delay_call(51, 203, 0x500));
    memset(arena + 0x600, 0, 16);
    put32(0x601, 2), put32(0x605, 4117), put32(0x609, 0x700);
    assert(audio_delay_call(51, 204, 0x600) && get32(0x700) == 0x78 && arena[0x600] == 1);
    put32(0x605, 98);
    assert(!audio_delay_call(51, 204, 0x600));

    /* malformed parameters */
    audio_delay = "51:203:4157:204:4117:inline";
    ad_type_count = 0;
    assert(audio_delay_parse() != 0);
    audio_delay = "48:160:146,147:161";
    ad_type_count = 0;
    assert(audio_delay_parse() != 0);
    dip_wait = "11:9";
    assert(dip_wait_parse() != 0);
    puts("ok");
    return 0;
}
"""


def test_dip_wait_and_audio_delay(tmp_path):
    source = (MODULE / "utopia.c").read_text()
    section = source[
        source.index("/* DIP (module 11") : source.index("/* XC (module 8), the scaler:")
    ]
    runner = tmp_path / "runner.c"
    runner.write_text(HARNESS + section + MAIN)
    exe = tmp_path / "runner"
    subprocess.run(
        ["cc", "-std=gnu11", "-Wall", "-Werror", "-o", str(exe), str(runner)], check=True
    )
    assert subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout == "ok\n"
