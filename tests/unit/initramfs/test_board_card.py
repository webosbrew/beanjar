#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The bare-metal board's card boot (docs/research/boot-to-webos.md, "ROCK Pi 4A: the card"), on the host:
board-card's menu driven through a pseudo terminal (keys, the countdown, entries that are missing)
and its state disks; board-boot's list of a card tree's entries (guest/initramfs/board/bin)."""

import os
import select
import shutil
import subprocess
import time
from pathlib import Path

import pytest

TOP = Path(__file__).resolve().parents[3]
SOURCE = TOP / "guest/initramfs/src/board-card.c"
BOARD_BOOT = TOP / "guest/initramfs/board/bin/board-boot"
BOARD_MEDIA = TOP / "guest/initramfs/board/bin/board-media"
CFLAGS = ["-std=gnu11", "-Wall", "-Wextra", "-Werror"]


@pytest.fixture(scope="module")
def board_card(tmp_path_factory):
    d = tmp_path_factory.mktemp("board-card")
    binary = d / "board-card"
    subprocess.run(["cc", *CFLAGS, "-o", binary, SOURCE], check=True)
    return binary


def menu(board_card, *entries, keys=b"", timeout=5, default=None, delay=0.3, wait=None):
    """Run the menu on a pseudo terminal, type keys after delay: (exit code, stdout, screen); the
    exit code is None if it still runs after wait seconds (default timeout + 5), then killed."""
    master, slave = os.openpty()
    args = [board_card, "menu", "--timeout", str(timeout), "--tty", os.ttyname(slave)]
    if default is not None:
        args += ["--default", str(default)]
    p = subprocess.Popen([*args, "--", *entries], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    screen = b""
    start = time.monotonic()
    sent = not keys
    while p.poll() is None and time.monotonic() - start < (timeout + 5 if wait is None else wait):
        if not sent and time.monotonic() - start > delay:
            os.write(master, keys)
            sent = True
        r, _, _ = select.select([master], [], [], 0.05)
        if r:
            screen += os.read(master, 65536)
    rc = p.poll()
    if rc is None:
        p.kill()
    out, err = p.communicate(timeout=5)
    while select.select([master], [], [], 0)[0]:
        try:
            screen += os.read(master, 65536)
        except OSError:
            break
    os.close(master)
    os.close(slave)
    return rc, out.decode().strip(), screen.decode(errors="replace")


def test_timeout_boots_default(board_card):
    t0 = time.monotonic()
    rc, out, screen = menu(board_card, "A", "B", timeout=1, default=2)
    assert rc == 0 and out == "2"
    assert time.monotonic() - t0 < 4
    assert "Booting 2 in 1 s" in screen and "> 2  B" in screen


def test_arrows_and_enter(board_card):
    # Down twice from 1 skips the missing 2, wraps to 1, then Up goes to 3 (the last)
    rc, out, _ = menu(board_card, "A", "!B", "C", keys=b"\033[B\033[B\033[A\r", timeout=30)
    assert (rc, out) == (0, "3")


def test_ss3_arrows_and_j(board_card):
    rc, out, _ = menu(board_card, "A", "B", "C", keys=b"\033OBj\n", timeout=30)
    assert (rc, out) == (0, "3")


def test_number_boots_at_once(board_card):
    rc, out, screen = menu(board_card, "A", "B", "C", keys=b"2", timeout=30)
    assert (rc, out) == (0, "2")
    assert "Booting 2: B" in screen


def test_more_than_nine_entries(board_card):
    # the tenth and later have no digit but are listed, the default among them, and boot
    names = [f"E{i}" for i in range(1, 15)]
    rc, out, screen = menu(board_card, *names, timeout=1, default=12)
    assert (rc, out) == (0, "12")
    assert "E14" in screen and ">    E12" in screen and "Booting 12 in" in screen
    rc, out, _ = menu(board_card, *names, keys=b"\033[A\033[A\r", timeout=30)
    assert (rc, out) == (0, "13")


def test_missing_is_not_chosen(board_card):
    # its number does nothing (and stops the countdown); Enter boots the entry marked
    rc, out, screen = menu(board_card, "!A", "B", keys=b"1\r", timeout=30, default=1)
    assert (rc, out) == (0, "2")
    assert "1  A  (missing)" in screen


def test_key_stops_countdown(board_card):
    rc, out, screen = menu(board_card, "A", "B", keys=b"x", timeout=1, delay=0.2, wait=3)
    # nothing booted by the timeout: the menu still waits for a choice
    assert rc is None and out == ""


def test_nothing_to_choose(board_card):
    rc, out, _ = menu(board_card, "!A", timeout=1)
    assert rc == 1 and out == ""


def test_state_disk(board_card, tmp_path):
    seed = tmp_path / "seed"
    seed.write_bytes(b"\0" * 70000 + b"EEPROM")
    disk = tmp_path / "eeprom"
    subprocess.run([board_card, "state", "1048576", disk, seed], check=True)
    data = disk.read_bytes()
    assert len(data) == 1048576
    assert data[70000:70006] == b"EEPROM" and data.count(0) == len(data) - 6
    assert os.stat(disk).st_blocks * 512 < 1048576  # sparse
    blank = tmp_path / "db8"
    subprocess.run([board_card, "state", str(1 << 30), blank], check=True)
    assert blank.stat().st_size == 1 << 30 and blank.stat().st_blocks == 0
    r = subprocess.run([board_card, "state", "4", tmp_path / "small", seed], capture_output=True)
    assert r.returncode == 1 and not (tmp_path / "small").exists()


def entry(tree, stem, epk, title=None):
    d = tree / "beanjar" / "fw" / stem
    d.mkdir(parents=True)
    (d / "epk").write_text(epk + "\n")
    if title:
        (d / "title").write_text(title + "\n")


@pytest.mark.skipif(not shutil.which("sh"), reason="no sh")
def test_board_boot_list(tmp_path):
    tree = tmp_path / "card"
    (tree / "epk").mkdir(parents=True)
    (tree / "epk" / "a.epk").write_bytes(b"x")
    entry(tree, "a", "a.epk", "WT1H 05.06.10.01 (botw-wt1h)")
    entry(tree, "b", "b.epk")
    (tree / "beanjar" / "fw" / "c").mkdir()  # no epk file: not an entry
    r = subprocess.run(["sh", BOARD_BOOT, "list", tree], capture_output=True, text=True, check=True)
    assert r.stdout.splitlines() == ["a ok WT1H 05.06.10.01 (botw-wt1h)", "b missing b"]


@pytest.mark.parametrize(
    "script",
    [
        "guest/initramfs/rootfs/init",
        "guest/initramfs/rootfs/bin/webos-start",
        str(BOARD_BOOT),
        str(BOARD_MEDIA),
    ],
)
def test_scripts_parse(script):
    # a syntax error in /init ends PID 1: the kernel panics, on a board with nobody to restart it
    r = subprocess.run(["sh", "-n", TOP / script], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize(
    "script",
    [
        "guest/initramfs/rootfs/init",
        "guest/initramfs/rootfs/bin/webos-start",
        str(BOARD_BOOT),
        str(BOARD_MEDIA),
    ],
)
def test_no_command_builtin(script):
    # the initramfs busybox's ash has no `command` (guest/initramfs/busybox/configs)
    import re

    text = (TOP / script).read_text()
    assert not re.search(r"^[^#]*\bcommand -v\b", text, re.M)
