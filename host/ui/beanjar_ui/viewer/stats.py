# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The status bar's numbers, refreshed once a second.

The sampling is the core's (beanjar/runtime/vmstats.py, no GTK, which its docstring describes
source by source): Stats runs its Sampler for a VM on this machine in a worker thread, and
RemoteStats takes the Snapshots that `beanjar status pipe HOST/NAME` prints for a VM on another
host, so the bar shows the same numbers either way. A missing source is unavailable with a reason
(the tooltip).
"""

import threading

import gi

gi.require_version("Gio", "2.0")
from beanjar import base  # noqa: E402
from beanjar.display import gpu  # noqa: E402,F401
from beanjar.runtime import capacity  # noqa: E402,F401
from beanjar.runtime.vmstats import (  # noqa: E402,F401
    CPU,
    DISK,
    GPU,
    MEM,
    NAMES,
    NET,
    UNSET,
    Sampler,
    Snapshot,
    Source,
    front_led,
    guest_ram,
    guest_swap,
    memory_usage,
    panel_off,
    parse_micom,
    reservation,
    standby_light,
)
from gi.repository import GLib  # noqa: E402

# the directory the core package beanjar is in (host/core in a checkout), for python3 -m beanjar
CORE = base.CORE


class Stats:
    """The numbers of the VM with run directory directory. on_change() hears each sample (on the
    main loop), on_standby(bool) each change of the standby state."""

    def __init__(self, directory, on_change, on_standby=None):
        self.on_change = on_change
        self.on_standby = on_standby
        self.sampler = Sampler(directory)
        self.src = [Source() for _ in NAMES]
        self.micom = None
        self.standby = False
        self.power_state = None
        self._busy = False
        self._closed = False
        self._timer = GLib.timeout_add(1000, self._tick)
        GLib.idle_add(lambda: (self._tick(), False)[1])

    def close(self):
        self._closed = True
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0

    def _tick(self):
        if not self._busy and not self._closed:
            self._busy = True
            threading.Thread(target=self._sample, daemon=True).start()
        return bool(self._timer)

    def _sample(self):
        try:
            snapshot = self.sampler.sample()
        except Exception as e:  # a sampling fault must not stop the bar
            snapshot = Snapshot([Source() for _ in NAMES])
            for src in snapshot.src:
                src.unavailable(f"sampling failed: {e}")
        GLib.idle_add(self._apply, snapshot)

    def _apply(self, snapshot):
        self._busy = False
        if self._closed:
            self.sampler.close()
            return False
        self.src, self.micom = snapshot.src, snapshot.micom
        self.power_state = snapshot.power_state
        standby = bool(snapshot.power_state)
        if standby != self.standby:
            self.standby = standby
            if self.on_standby:
                self.on_standby(standby)
        self.on_change()
        return False


class RemoteStats:
    """The numbers of a VM on another host: feed() takes each Snapshot of its `status pipe`, end()
    says the pipe is over. fed is whether numbers are shown (not before the first Snapshot, nor after the end)."""

    def __init__(self, on_change, on_standby=None):
        self.on_change = on_change
        self.on_standby = on_standby
        self.src = [Source() for _ in NAMES]
        self.micom = None
        self.standby = False
        self.power_state = None
        self.fed = False

    def close(self):
        self.fed = False

    def feed(self, snapshot):
        self.fed = True
        self.src, self.micom = snapshot.src, snapshot.micom
        self.power_state = snapshot.power_state
        standby = bool(snapshot.power_state)
        if standby != self.standby:
            self.standby = standby
            if self.on_standby:
                self.on_standby(standby)
        self.on_change()

    def end(self):
        if self.fed:
            self.fed = False
            self.on_change()
