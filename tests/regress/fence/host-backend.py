#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The vhost-user-gpu backend's side of a lost GPU fence: PID's (the backend process, same user, on the
VM host that runs it) main thread's ppoll set with the targets of its fds, each eventfd's count and
whether each sync_file has signalled. A lost completion shows as a backend that is idle (every
sync_file signalled, every eventfd at 0) while the guest's fence is still pending.
Called by tests/regress/lib/fencecapture.py after a failed WebAppMgr check; the guest's half is
fence-state.sh."""

import ctypes
import os
import select
import struct
import sys

SYS_PIDFD_OPEN, SYS_PIDFD_GETFD = 434, 438


def target(pid, fd):
    try:
        return os.readlink(f"/proc/{pid}/fd/{fd}")
    except OSError as e:
        return str(e)


def ppoll_set(pid):
    """(syscall number, [(fd, events, target)]) of the main thread's ppoll; (None, why) when it is not
    in a system call, or the host does not let this process look (its syscall and memory need ptrace
    access, which Yama's ptrace_scope refuses to all but an ancestor)."""
    try:
        f = open(f"/proc/{pid}/syscall").read().split()
        if f[0] in ("running", "-1"):
            return None, f[0]
        nr, fds, nfds = int(f[0]), int(f[1], 16), int(f[2], 16)
        with open(f"/proc/{pid}/mem", "rb") as m:
            m.seek(fds)
            data = m.read(8 * nfds)
    except PermissionError as e:
        return None, f"ppoll set unreadable: {e.strerror} (kernel.yama.ptrace_scope)"
    out = []
    for i in range(nfds):
        fd, ev, _ = struct.unpack_from("ihh", data, 8 * i)
        out.append((fd, ev, target(pid, fd)))
    return nr, out


def fd_states(pid):
    """A line for each eventfd (its count) and sync_file (signalled or PENDING) of the process."""
    libc = ctypes.CDLL(None, use_errno=True)
    pidfd = libc.syscall(SYS_PIDFD_OPEN, pid, 0)
    lines = []
    for fd in sorted(os.listdir(f"/proc/{pid}/fd"), key=int):
        t = target(pid, fd)
        if "eventfd" in t:
            info = open(f"/proc/{pid}/fdinfo/{fd}").read()
            lines.append(f"{fd} {t} {[x for x in info.splitlines() if 'eventfd-count' in x]}")
        elif "sync_file" in t:
            local = libc.syscall(SYS_PIDFD_GETFD, pidfd, int(fd), 0)
            if local < 0:
                lines.append(f"{fd} {t} getfd failed {ctypes.get_errno()}")
                continue
            p = select.poll()
            p.register(local, select.POLLIN)
            lines.append(f"{fd} {t} {'signalled' if p.poll(0) else 'PENDING'}")
            os.close(local)
    return lines


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    pid = int(argv[1])
    nr, polled = ppoll_set(pid)
    print(f"== main thread syscall {nr}")
    if nr is None:
        print(polled)
    else:
        for fd, ev, t in polled:
            print(fd, hex(ev), t)
        # the vhost-user socket is --fd=N; another socket in the set is the display socket to QEMU,
        # polled only while the backend waits for QEMU's answer (vg_wait_ok, wait_in) and pops nothing
        args = open(f"/proc/{pid}/cmdline").read().split("\0")
        own = [a.split("=", 1)[1] for a in args if a.startswith("--fd=")]
        waits = [fd for fd, _, t in polled if t.startswith("socket:") and str(fd) not in own]
        print(
            f"waiting for QEMU's answer on fd {waits[0]} (pops nothing until it comes)"
            if waits
            else "not waiting for QEMU (no display socket polled)"
        )
    print("== eventfds and sync_files")
    print("\n".join(fd_states(pid)))
    print("== all fds")
    for fd in sorted(os.listdir(f"/proc/{pid}/fd"), key=int):
        print(fd, target(pid, fd))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
