#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""rtk.ko's audio CPU stand-in without a kernel: adsp-core.c built for the host as a shared
library and driven through ctypes."""

import ctypes
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[3] / "guest/kernel/modules/rtk"
AO_PINS = 6


@pytest.fixture(scope="module")
def core(tmp_path_factory):
    out = tmp_path_factory.mktemp("adsp") / "adsp-core.so"
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-Wall",
            "-Werror",
            "-shared",
            "-fPIC",
            "-o",
            str(out),
            str(MODULE / "adsp-core.c"),
        ],
        check=True,
    )
    lib = ctypes.CDLL(str(out))
    P = ctypes.c_void_p
    sigs = {
        "adsp_pin_get": ([P, P], ctypes.c_int),
        "adsp_pin_put": ([P, ctypes.c_uint32, P], ctypes.c_bool),
        "adsp_pins_drop": ([P, P], None),
    }
    for name, (args, res) in sigs.items():
        f = getattr(lib, name)
        f.argtypes, f.restype = args, res
    return lib


def test_pcm_in_pins(core):
    """GET_PCM_IN_PIN: the lowest free of six, so the first decoder's gstfocus is 8 (pin 0)."""
    pins = (ctypes.c_void_p * AO_PINS)()
    a, b = ctypes.c_void_p(1), ctypes.c_void_p(2)
    assert core.adsp_pin_get(pins, a) == 0
    assert core.adsp_pin_get(pins, b) == 1
    # type 0x13 from the wrong decoder does not free it; from its own does, and it is reused
    assert not core.adsp_pin_put(pins, 0, b)
    assert core.adsp_pin_put(pins, 0, a)
    assert not core.adsp_pin_put(pins, 0, a)
    assert not core.adsp_pin_put(pins, AO_PINS, a)
    assert core.adsp_pin_get(pins, b) == 0
    # all six taken: none (the audio CPU asserts); closing a file frees what it held
    assert [core.adsp_pin_get(pins, a) for _ in range(4)] == [2, 3, 4, 5]
    assert core.adsp_pin_get(pins, a) == -1
    core.adsp_pins_drop(pins, a)
    assert core.adsp_pin_get(pins, b) == 2
