#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The virtqueues of the VM's GPU as the guest's RAM has them, read through QEMU's QMP (RUN_DIR's
qmp.sock) and nothing else: no vhost-user message, so neither the backend nor the guest is disturbed.
For each queue of the virtio-gpu device (0 control, 1 cursor): the guest's avail idx and flags, the
backend's used idx and flags, the avail_event the backend last asked to be kicked at and the
used_event the guest last asked to be interrupted at, and the last ring entries.

What it tells of a fence that never completes: avail idx ahead of used idx with an idle backend is a
command the backend never popped (a kick that never came); the two equal is a command the backend
answered (an interrupt the guest never took, or the guest's own fence handling).
Called by tests/regress/lib/fencecapture.py after a failed WebAppMgr check, before anything in the
guest submits GPU work (fenceprobe's NOP execbuffers would move the indices)."""

import json
import os
import socket
import sys

TOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
from beanjar import base  # noqa: E402

ENTRIES = 4  # ring entries shown before each index


class QMP:
    def __init__(self, path):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.settimeout(5)
        self.s.connect(path)
        self.f = self.s.makefile("rw")
        json.loads(self.f.readline())
        self.call("qmp_capabilities")

    def call(self, cmd, **args):
        self.f.write(json.dumps({"execute": cmd, "arguments": args}) + "\n")
        self.f.flush()
        while True:
            reply = json.loads(self.f.readline())
            if "error" in reply:
                raise RuntimeError(f"{cmd}: {reply['error'].get('desc')}")
            if "return" in reply:
                return reply["return"]

    def u16(self, addr, count=1):
        """count little-endian u16 at guest physical addr (HMP xp)."""
        text = self.call("human-monitor-command", **{"command-line": f"xp /{count}hx {addr:#x}"})
        return [int(w, 16) for line in text.splitlines() for w in line.split(":", 1)[1].split()]

    def u32(self, addr, count=1):
        text = self.call("human-monitor-command", **{"command-line": f"xp /{count}wx {addr:#x}"})
        return [int(w, 16) for line in text.splitlines() for w in line.split(":", 1)[1].split()]


def queue(q, path, index):
    st = q.call("x-query-virtio-vhost-queue-status", path=path, queue=index)
    num, avail, used = st["num"], st["avail-phys"], st["used-phys"]
    a_flags, a_idx = q.u16(avail, 2)
    u_flags, u_idx = q.u16(used, 2)
    (used_event,) = q.u16(avail + 4 + 2 * num)
    (avail_event,) = q.u16(used + 4 + 8 * num)
    print(
        f"-- queue {index}: num {num} avail@{avail:#x} used@{used:#x} kick fd {st['kick']} call fd {st['call']}"
    )
    print(f"avail idx {a_idx} flags {a_flags:#x} used_event {used_event}")
    print(f"used  idx {u_idx} flags {u_flags:#x} avail_event {avail_event}")
    print(f"avail - used = {(a_idx - u_idx) & 0xFFFF} (commands the backend has not answered)")
    for i in range((a_idx - ENTRIES) & 0xFFFF, a_idx):
        i &= 0xFFFF
        (head,) = q.u16(avail + 4 + 2 * (i % num))
        print(f"avail[{i}] head {head}")
    for i in range((u_idx - ENTRIES) & 0xFFFF, u_idx):
        i &= 0xFFFF
        eid, length = q.u32(used + 4 + 8 * (i % num), 2)
        print(f"used[{i}] id {eid} len {length}")


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    q = QMP(base.sock_path(argv[1], "qmp.sock"))
    gpus = [d for d in q.call("x-query-virtio") if "gpu" in d["name"]]
    if not gpus:
        print("no virtio-gpu device")
        return 1
    for d in gpus:
        print(f"== {d['name']} {d['path']}")
        for index in (0, 1):
            try:
                queue(q, d["path"], index)
            except (RuntimeError, KeyError, ValueError) as e:
                print(f"-- queue {index}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
