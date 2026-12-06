#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""guest/initramfs/rootfs/bin/webos-uevent, run by busybox `uevent` for each kernel uevent: a USB
or firmware uevent goes to the firmware's own uevent helper (LG's /mnt/lg/bin/hotplug, with the
subsystem as its argument) in webOS's mount, UTS and IPC namespaces and root; any other subsystem,
or no webOS, runs nothing. nsenter is a stand-in that records its arguments and environment."""

import os
import subprocess
from pathlib import Path

import pytest

TOP = Path(__file__).resolve().parents[3]
SCRIPT = TOP / "guest/initramfs/rootfs/bin/webos-uevent"


def run(tmp_path, subsystem, pid):
    stub = tmp_path / "bin"
    stub.mkdir(exist_ok=True)
    record = tmp_path / "nsenter.log"
    record.unlink(missing_ok=True)
    (stub / "nsenter").write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$@" > {record}\necho "ACTION=$ACTION" >> {record}\n'
    )
    (stub / "nsenter").chmod(0o755)
    env = dict(os.environ, PATH=f"{stub}:{os.environ['PATH']}", SUBSYSTEM=subsystem, ACTION="add")
    r = subprocess.run(
        ["sh", SCRIPT, *([str(pid)] if pid else [])],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert r.returncode == 0, r.stderr
    return record.read_text().splitlines() if record.exists() else None


@pytest.mark.parametrize("subsystem", ["usb", "firmware"])
def test_helper_runs_in_webos(tmp_path, subsystem):
    pid = os.getpid()  # a process whose namespaces exist
    args = run(tmp_path, subsystem, pid)
    assert args[:9] == ["-t", str(pid), "-m", "-u", "-i", "chroot", "/webos", "/bin/sh", "-c"]
    assert "/mnt/lg/bin/hotplug" in args[9]
    # the subsystem as the helper's argument, the kernel's variables kept
    assert args[10:] == ["webos-uevent", subsystem, "ACTION=add"]


@pytest.mark.parametrize("subsystem", ["input", "block", "net", ""])
def test_other_subsystems_run_nothing(tmp_path, subsystem):
    assert run(tmp_path, subsystem, os.getpid()) is None


def test_no_webos_runs_nothing(tmp_path):
    assert run(tmp_path, "usb", None) is None
    assert run(tmp_path, "usb", 2**22 + 7) is None  # no such process
