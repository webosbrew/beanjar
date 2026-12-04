# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A running VM as the stdio pipes (display/pipe.py: status pipe, remote pipe) need it, without the
library module (vm/library.py), which imports most of the manager: a pipe lives for a whole viewer
session, and each module it does not import is memory it does not hold (docs/research/remote-viewer-memory.md).

It answers what pipe.py asks of a VM, from the files of the VM's folder alone: its paths, whether
QEMU and beanjar-vnc run, and what the launch wrote to run/vm-info.toml (the platform, release and
broadcast that choose the remote's layout, whether the model has a touch screen or turns to
portrait). Anything else (a firmware's target, the VM's settings) is the library's."""

import os
import tomllib

from .. import base
from ..base import Error


class RunVm:
    def __init__(self, root, name):
        self.name = name
        self.dir = base.vm_dir(root, name)  # Error for an invalid name or no such VM
        self.run_dir = os.path.join(self.dir, base.RUN_DIR)
        self.pidfile = os.path.join(self.run_dir, base.PIDFILE)
        self.unit_file = os.path.join(self.run_dir, base.UNIT_FILE)
        self.vnc_pidfile = os.path.join(self.run_dir, "vnc.pid")
        self.dbus_sock = base.sock_path(self.run_dir, "dbus.sock")
        self.vnc_local_sock = base.sock_path(self.run_dir, "rfb-local.sock")
        self.audio_local_sock = base.sock_path(self.run_dir, "audio-local.sock")
        self.video_local_sock = base.sock_path(self.run_dir, "video-local.sock")
        self._info = None

    def pid(self):
        """QEMU's pid if it is running (VM.pid)."""
        return base.qemu_pid(self.pidfile, self.unit_file)

    def vnc_pid(self):
        """beanjar-vnc's pid while it runs; a stale pidfile is removed (VM.vnc_pid)."""
        pid = base.read_pid(self.vnc_pidfile)
        if pid is None:
            return None
        if base.proc_alive(pid, "beanjar-vnc"):
            return pid
        try:
            os.unlink(self.vnc_pidfile)
        except OSError:
            pass
        return None

    def run_info(self):
        """run/vm-info.toml's top-level values, {} when it is not there (the VM is not running)."""
        if self._info is None:
            try:
                with open(os.path.join(self.run_dir, "vm-info.toml"), "rb") as f:
                    self._info = tomllib.load(f)
            except (OSError, ValueError):
                self._info = {}
        return self._info

    def touch(self):
        """Whether its model has a touch screen (vm-info.toml's touch)."""
        return bool(self.run_info().get("touch"))

    def portrait(self):
        """Whether its model turns to portrait (vm-info.toml's portrait)."""
        return bool(self.run_info().get("portrait"))


def open_vm(root, name):
    """The running-VM view of VM name of the library at root (None: the default one)."""
    return RunVm(base.library_root(root), name)


__all__ = ["Error", "RunVm", "open_vm"]
