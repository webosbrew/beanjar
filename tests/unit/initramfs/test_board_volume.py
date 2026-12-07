#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The board's master volume (guest/initramfs/src/board-volume.c): the viewer's parser and gain
give the softvol control's value, and the board's ALSA configuration
(guest/initramfs/board/etc/asound-board.conf) puts that softvol in front of hw:0,6 only."""

import ctypes
import ctypes.util
import math
import subprocess
from pathlib import Path

import pytest

TOP = Path(__file__).resolve().parents[3]
SOURCE = TOP / "guest/initramfs/src/board-volume.c"
CONF = TOP / "guest/initramfs/board/etc/asound-board.conf"
CFLAGS = ["-std=gnu11", "-Wall", "-Wextra", "-Werror"]


@pytest.fixture(scope="module")
def board(tmp_path_factory):
    binary = tmp_path_factory.mktemp("board-volume") / "board-volume"
    subprocess.run(["cc", *CFLAGS, "-o", binary, SOURCE, "-lm"], check=True)
    return binary


def value(board, text):
    r = subprocess.run([board, "value"], input=text.encode(), capture_output=True, check=True)
    return r.stdout.decode().strip()


def gain_q16(level):
    """lgemu.ko's gain_q16 (guest/kernel/modules/lgemu/snd.c), in floating point."""
    s = ((level >> 8 & 0xFF) - 127) * 16 + (level & 0xF)
    return 65536 * 10 ** (min(s, 0) / 16 / 20)


def test_unity_and_silence(board):
    assert value(board, "level=0x7f00 mute=0 gain=65536\n") == "960"
    assert value(board, "level=0x7f00 mute=0 gain=99999\n") == "960"  # above unity: unity
    assert value(board, "level=0x7f00 mute=1 gain=0\n") == "0"
    assert value(board, "level=0x0000 mute=0 gain=0\n") == "0"
    assert value(board, "level=0x0000 mute=0 gain=1\n") == "1"  # -96.3 dB: the lowest step


def test_last_whole_line(board):
    text = "level=0x7f00 mute=0 gain=65536\nlevel=0x7500 mute=0 gain=20724\nlevel=0x70"
    assert value(board, text) == "860"
    assert value(board, "") == "none"
    assert value(board, "hello\n") == "none"


@pytest.mark.parametrize("level", [0x7F00, 0x7E08, 0x7500, 0x6B00, 0x5A03, 0x3000, 0x2001])
def test_tenths_of_a_db(board, level):
    gain = int(gain_q16(level))
    want = round(960 + 200 * math.log10(gain / 65536)) if gain else 0
    got = int(value(board, f"level=0x{level:04x} mute=0 gain={gain}\n"))
    assert got == max(want, 1 if gain else 0)
    # the step's dB is the level's attenuation to 0.1 dB (the gain is truncated to Q16)
    if gain > 64:
        att = (127 - (level >> 8)) * 16 - (level & 0xF)
        assert abs((got - 960) / 10 + att / 16) <= 0.1


# --- the ALSA configuration, expanded by the PC's alsa-lib as the board's would open it ---

BASE = """
defaults.pcm.card 0
defaults.pcm.device 0
defaults.pcm.subdevice -1
"""


@pytest.fixture(scope="module")
def alsa():
    name = ctypes.util.find_library("asound")
    if not name:
        pytest.skip("no alsa-lib")
    lib = ctypes.CDLL(name)
    lib.snd_input_buffer_open.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_ssize_t]
    lib.snd_config_load.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.snd_config_search_definition.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_void_p,
    ]
    lib.snd_config_save.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.snd_output_buffer_string.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.snd_config_delete.argtypes = [ctypes.c_void_p]
    lib.snd_input_close.argtypes = [ctypes.c_void_p]
    lib.snd_output_close.argtypes = [ctypes.c_void_p]
    top = ctypes.c_void_p()
    assert lib.snd_config_top(ctypes.byref(top)) == 0
    text = (BASE + CONF.read_text()).encode()
    inp = ctypes.c_void_p()
    assert lib.snd_input_buffer_open(ctypes.byref(inp), text, len(text)) == 0
    assert lib.snd_config_load(top, inp) == 0
    lib.snd_input_close(inp)

    def expand(name):
        node = ctypes.c_void_p()
        err = lib.snd_config_search_definition(top, b"pcm", name.encode(), ctypes.byref(node))
        assert err >= 0, (name, err)
        out = ctypes.c_void_p()
        assert lib.snd_output_buffer_open(ctypes.byref(out)) == 0
        assert lib.snd_config_save(node, out) == 0
        buf = ctypes.c_char_p()
        n = lib.snd_output_buffer_string(out, ctypes.byref(buf))
        text = ctypes.string_at(buf, n).decode()
        lib.snd_output_close(out)
        lib.snd_config_delete(node)
        return " ".join(text.replace("'", "").replace('"', "").split())

    yield expand
    lib.snd_config_delete(top)


def test_hw_0_6_is_the_softvol(alsa):
    assert alsa("hw:0,6") == "beanjar_board_volume"
    softvol = alsa("beanjar_board_volume")
    assert "type softvol" in softvol
    assert "slave.pcm hw:0,0" in softvol
    assert "control { name TV Volume card 0 }" in softvol
    # board-volume.c's control: 961 steps of 0.1 dB from -96 dB
    assert "min_dB -96" in softvol and "max_dB 0" in softvol and "resolution 961" in softvol


def test_other_devices_as_before(alsa):
    assert alsa("hw:0,0") == "type hw card 0 device 0 subdevice -1"
    assert alsa("hw:0,3") == "type hw card 0 device 3 subdevice -1"
    assert alsa("hw:1,0") == "type hw card 1 device 0 subdevice -1"
    assert alsa("hw:1,6") == "type hw card 1 device 0 subdevice -1"  # PCM 6 of another card: 0
