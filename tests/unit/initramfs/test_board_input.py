#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile a bare-metal board's input program (guest/initramfs/src/board-input.c) on the host and
check it: board-key writes the remote's records (include/webos-ir.h) for key names and codes as
`beanjar remote press` takes them, and the keyboard bridge's step sends the viewer's remote keys
(webos_ir_of_evdev) as IR edges and every other event to webOS's copy of the keyboard."""

import os
import struct
import subprocess
from pathlib import Path

import pytest

TOP = Path(__file__).resolve().parents[3]
SOURCE = TOP / "guest/initramfs/src/board-input.c"
CFLAGS = ["-std=gnu11", "-Wall", "-Wextra", "-Werror"]


@pytest.fixture(scope="module")
def board_key(tmp_path_factory):
    d = tmp_path_factory.mktemp("board-input")
    binary = d / "board-input"
    subprocess.run(["cc", *CFLAGS, "-o", binary, SOURCE], check=True)
    link = d / "board-key"
    link.symlink_to(binary.name)
    (d / "board-pointer").symlink_to(binary.name)
    return link


def press(board_key, tmp_path, *args, keys="HOME 0x7c\nRIGHT 0x06\nBS 0xdb00\n"):
    layout, dev = tmp_path / "remote-keys", tmp_path / "ir"
    layout.write_text(keys)
    dev.write_bytes(b"")
    env = dict(os.environ, BOARD_REMOTE_KEYS=str(layout), BOARD_IR_DEV=str(dev))
    r = subprocess.run(
        [board_key, "--hold", "0", *args], env=env, capture_output=True, text=True, timeout=10
    )
    return r, dev.read_bytes()


def test_names_and_codes(board_key, tmp_path):
    r, out = press(board_key, tmp_path, "home", "RIGHT", "0x28", "BS")
    assert r.returncode == 0, r.stderr
    assert out == bytes(
        [0x49, 1, 4, 0x7C, 0x49, 0, 4, 0x7C]
        + [0x49, 1, 4, 0x06, 0x49, 0, 4, 0x06]
        + [0x49, 1, 4, 0x28, 0x49, 0, 4, 0x28]
        # a Japanese remote's extended code: WEBOS_IR_EXT_MAGIC with its second byte
        + [0x45, 1, 4, 0x00, 0x45, 0, 4, 0x00]
    )


def test_local_key(board_key, tmp_path):
    r, out = press(board_key, tmp_path, "--local", "0xea")
    assert r.returncode == 0, r.stderr
    assert out == bytes([0x4B, 1, 0, 0xEA, 0x4B, 0, 0, 0xEA])


@pytest.mark.parametrize(
    "word, message",
    [("FOO", "no key FOO"), ("0x1ff", "not 0 to 255"), ("0xdc00", "not 0 to 255")],
)
def test_refused_before_any_press(board_key, tmp_path, word, message):
    r, out = press(board_key, tmp_path, "HOME", word)
    assert r.returncode == 1 and message in r.stderr
    assert out == b""  # no key pressed when one of them is wrong


def test_usage(board_key, tmp_path):
    r, _ = press(board_key, tmp_path)
    assert r.returncode == 2 and "usage: board-key" in r.stderr


def pointer(board_key, tmp_path, *args, names=None):
    """board-pointer ARGS with a stand-in sysfs class and node directory: the devices called names
    (eventN: name), each node a plain file that collects what is written to it."""
    sys_dir, dev_dir = tmp_path / "class", tmp_path / "dev"
    dev_dir.mkdir()
    for node, name in (names or {}).items():
        (sys_dir / node / "device").mkdir(parents=True)
        (sys_dir / node / "device" / "name").write_text(name + "\n")
        (dev_dir / node).write_bytes(b"")
    env = dict(os.environ, BOARD_INPUT_SYS=str(sys_dir), BOARD_INPUT_DEV=str(dev_dir))
    r = subprocess.run(
        [board_key.with_name("board-pointer"), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    return r, dev_dir


def events(data):
    """(type, code, value) of each struct input_event (the host's: two longs of time first)."""
    size = struct.calcsize("llHHi")
    return [struct.unpack("llHHi", data[i : i + size])[2:] for i in range(0, len(data), size)]


def test_pointer_finds_the_mrcu_by_name(board_key, tmp_path):
    # the M-RCU found by its sysfs name, not by opening nodes (closing one waits for an RCU grace
    # period, about 20 ms on a board): the other nodes are not touched, nor openable here
    r, dev = pointer(
        board_key,
        tmp_path,
        "move",
        "700",
        "880",
        names={"event0": "Logitech USB Receiver Mouse", "event6": "LGE M-RCU - Builtin [3]"},
    )
    assert r.returncode == 0, r.stderr
    assert (dev / "event0").read_bytes() == b""
    # both axes and the report, twice: the first brings back a hidden cursor at libim's reset
    # column, the second puts it there
    assert events((dev / "event6").read_bytes()) == [(3, 0, 700), (3, 1, 880), (0, 0, 0)] * 2


def test_pointer_without_the_mrcu(board_key, tmp_path):
    r, _ = pointer(board_key, tmp_path, "move", "1", "2", names={"event0": "LGE RCU"})
    assert r.returncode == 1 and "no input device" in r.stderr


def test_bridge_step(tmp_path):
    source = SOURCE.read_text()
    records = source[source.index("/* ---- the remote's records") : source.index("/* A key's code")]
    step = source[source.index("/* ---- the step:") : source.index("/* ---- end of the step")]
    runner = tmp_path / "runner.c"
    runner.write_text(
        r"""
#include <assert.h>
#include <linux/input.h>
#include <string.h>
#include "%s/include/webos-ir.h"
"""
        % TOP
        + records
        + step
        + r"""
static int ev(int type, int code, int value, int *held, struct webos_ir_record *out)
{
    struct input_event e = {.type = type, .code = code, .value = value};
    return bridge_event(&e, held, out);
}
static int is(struct webos_ir_record r, int down, int code)
{
    return r.magic == WEBOS_IR_MAGIC && r.custom == WEBOS_IR_CUSTOM_LG && r.down == down &&
           r.code == code;
}
int main(void)
{
    struct webos_ir_record out[2];
    int held = -1;
    /* a keyboard's own keys and events go to webOS's copy */
    assert(ev(EV_KEY, KEY_A, 1, &held, out) == -1);
    assert(ev(EV_KEY, KEY_RIGHT, 1, &held, out) == -1);
    /* the keyboard's repeats are not passed on: the copy repeats a held key itself */
    assert(ev(EV_KEY, KEY_RIGHT, 2, &held, out) == 0);
    assert(ev(EV_KEY, KEY_RIGHT, 0, &held, out) == -1);
    assert(ev(EV_SYN, SYN_REPORT, 0, &held, out) == -1);
    assert(ev(EV_MSC, MSC_SCAN, 0x700e3, &held, out) == -1);
    /* Super is the remote's HOME: down, no repeats (the micom repeats), up */
    assert(ev(EV_KEY, KEY_LEFTMETA, 1, &held, out) == 1 && is(out[0], 1, 0x7c) && held == 0x7c);
    assert(ev(EV_KEY, KEY_LEFTMETA, 2, &held, out) == 0);
    assert(ev(EV_KEY, KEY_LEFTMETA, 0, &held, out) == 1 && is(out[0], 0, 0x7c) && held == -1);
    /* Escape is BACK, the volume and mute the remote's */
    assert(ev(EV_KEY, KEY_ESC, 1, &held, out) == 1 && is(out[0], 1, 0x28));
    /* a second remote key while one is down: the first comes up, as one button at a time */
    assert(ev(EV_KEY, KEY_VOLUMEUP, 1, &held, out) == 2 && is(out[0], 0, 0x28) &&
           is(out[1], 1, 0x02) && held == 0x02);
    /* the first key's own up later sends nothing more */
    assert(ev(EV_KEY, KEY_ESC, 0, &held, out) == 0 && held == 0x02);
    assert(ev(EV_KEY, KEY_VOLUMEUP, 0, &held, out) == 1 && is(out[0], 0, 0x02) && held == -1);
    assert(ev(EV_KEY, KEY_MUTE, 1, &held, out) == 1 && is(out[0], 1, 0x09));
    assert(ev(EV_KEY, KEY_HOME, 1, &held, out) == 2 && is(out[1], 1, 0x7c));
    return 0;
}
"""
    )
    binary = tmp_path / "runner"
    subprocess.run(["cc", *CFLAGS, "-Wno-unused-function", "-o", binary, runner], check=True)
    subprocess.run([binary], check=True, timeout=10)
