#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Where rtk.ko's /dev/auth MAP puts a translated process's PLI space: pli-core.c built for the
host and fed a qemu-arm process's mappings in address order."""

import ctypes
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[3] / "guest/kernel/modules/rtk"
SPAN = 0x10000000 + 0x80000  # k6hp: pli_rbus + rbus_size
LOW, HIGH = 0x10000, 0xFFFF0000


class Fit(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulong) for n in ("span", "low", "high", "run", "end", "base")]


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    out = tmp_path_factory.mktemp("pli") / "pli-core.so"
    cmd = ["cc", "-std=gnu11", "-Wall", "-Werror", "-shared", "-fPIC", "-o", str(out)]
    subprocess.run([*cmd, str(MODULE / "pli-core.c")], check=True)
    lib = ctypes.CDLL(str(out))
    fit = ctypes.POINTER(Fit)
    lib.pli_fit_init.argtypes = [fit, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    lib.pli_fit_add.argtypes = [fit, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_bool]
    return lib


def place(lib, maps, span=SPAN):
    """maps: (start, end, reserved) in address order"""
    fit = Fit()
    lib.pli_fit_init(ctypes.byref(fit), span, LOW, HIGH)
    for start, end, reserved in maps:
        lib.pli_fit_add(ctypes.byref(fit), start, end, reserved)
    return fit.base


def test_chromium_renderer(lib):
    """A WebAppMgr renderer as qemu-arm lays it out on the x86-64 guest kernel: Chromium's
    reservations below 0x40000000, qemu's own placements from there up (to 0x5ce00000 at idle,
    further while playing). A fixed scan from 0x20000000 to 0x60000000 finds nothing then; the
    space goes at the top."""
    maps = [
        (0x005A4000, 0x265E0000, True),
        (0x265E0000, 0x265FF000, False),
        (0x265FF000, 0x26720000, True),
        (0x26720000, 0x40000000, False),
        (0x40001000, 0x62000000, False),
        (0x62000000, 0xFFFF0000, True),
        (0xFFFF0000, 0x100000000, False),
    ]
    assert place(lib, maps) == HIGH - SPAN


def test_split_reservation_joins(lib):
    """qemu's reservation is several mappings when the guest unmapped in it: adjacent ones are one
    stretch."""
    maps = [
        (0x40000000, 0x50000000, False),
        (0x50000000, 0x58000000, True),
        (0x58000000, 0x62000000, True),
        (0x62000000, 0x63000000, False),
    ]
    assert place(lib, maps) == 0x62000000 - SPAN


def test_gap_breaks_a_stretch(lib):
    """Nothing mapped is not qemu's reservation: the stretches either side of a hole are apart, and
    neither holds the space alone."""
    maps = [(0x50000000, 0x58000000, True), (0x58001000, 0x62000000, True)]
    assert place(lib, maps) == 0


def test_highest_stretch_wins(lib):
    maps = [
        (0x20000000, 0x40000000, True),
        (0x40000000, 0x48000000, False),
        (0x48000000, 0x60000000, True),
        (0x60000000, 0x61000000, False),
        (0x61000000, 0x62000000, True),
    ]
    assert place(lib, maps) == 0x60000000 - SPAN


def test_no_room(lib):
    """0, which MAP returns as Realtek's driver fails it."""
    maps = [(0x10000, 0x40000000, False), (0x40000000, 0x48000000, True)]
    assert place(lib, maps) == 0


def test_bounds(lib):
    """Not over the vectors page, not at 0 (which reads as a failure)."""
    assert place(lib, [(0, LOW + SPAN, True)]) == LOW
    assert place(lib, [(0, LOW + SPAN - 0x1000, True)]) == 0
    assert place(lib, [(0xF0000000, 0x100000000, True)], span=0x1000) == HIGH - 0x1000
