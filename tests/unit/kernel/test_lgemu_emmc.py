#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the eMMC's made-up registers (emmc.c) on the host and check them: the CID's fields and
CRC7, a serial number that is stable for a seed and differs between seeds, the CSD, and the EXT_CSD
fields emmcd reads (revision, life time, pre-EOL, sector count)."""

import subprocess
from pathlib import Path

MODULE = Path(__file__).resolve().parents[3] / "guest/kernel/modules/lgemu"


def test_registers(tmp_path):
    source = (MODULE / "emmc.c").read_text()
    start = source.index("/* ---- the chip's registers")
    section = source[start : source.index("/* ---- end of the chip's registers")]
    runner = tmp_path / "runner.c"
    runner.write_text(
        r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8;
typedef uint32_t u32;
typedef uint64_t u64;
#define SECTOR_SHIFT 9
#define U32_MAX 0xffffffffu
#define min_t(t, a, b) ((t)(a) < (t)(b) ? (t)(a) : (t)(b))
#define put_unaligned_le32(v, p) do { u32 x_ = (v); memcpy((p), &x_, 4); } while (0)
static char *emmc_seed;
"""
        + section
        + r"""
static u64 bits(const u8 *reg, int hi, int lo)
{
    u64 v = 0;
    for (int n = hi; n >= lo; n--)
        v = v << 1 | ((reg[15 - n / 8] >> (n % 8)) & 1);
    return v;
}
int main(void)
{
    u8 cid1[16];
    u32 serial1;

    emmc_seed = "501RAXX00001a8:23:fe:12:34:56";
    build_registers(7634944ull << 10);
    memcpy(cid1, cid, 16);
    serial1 = chip_serial;
    assert(bits(cid, 127, 120) == 0x90);
    assert(bits(cid, 103, 56) == 0x484147346132ull); /* "HAG4a2" */
    assert(bits(cid, 47, 16) == serial1 && serial1 != 0);
    assert((cid[15] & 1) == 1 && (cid[15] >> 1) == crc7(cid, 15));
    assert((csd[15] & 1) == 1 && (csd[15] >> 1) == crc7(csd, 15));
    assert(bits(csd, 127, 126) == 3 && bits(csd, 83, 80) == 9);
    assert(ext_csd[192] == 8);
    assert(ext_csd[267] == 1 && ext_csd[268] == 1 && ext_csd[269] == 1);
    assert(ext_csd[212] + (ext_csd[213] << 8) + (ext_csd[214] << 16) + ((u32)ext_csd[215] << 24)
           == 7634944u * 2);
    /* stable for a seed, different for another */
    build_registers(7634944ull << 10);
    assert(memcmp(cid, cid1, 16) == 0);
    emmc_seed = "501RAXX00002a8:23:fe:12:34:57";
    build_registers(7634944ull << 10);
    assert(chip_serial != serial1);
    /* no seed still gives a nonzero serial */
    emmc_seed = NULL;
    build_registers(1ull << 33);
    assert(chip_serial != 0);
    puts("ok");
    return 0;
}
"""
    )
    exe = tmp_path / "runner"
    subprocess.run(["cc", "-Wall", "-Werror", "-o", exe, runner], check=True)
    out = subprocess.run([exe], check=True, capture_output=True, text=True).stdout
    assert out.strip() == "ok"
