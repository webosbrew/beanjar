# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A VM's crash reports, kept when it stops.

LG's crash daemon writes its reports to /var/log/reports/librdx/*.gz in the guest, which is RAM:
they are gone when the VM stops. stop copies them, with /var/log/messages, into
<vm>/crash/<boot start, UTC>/ (reports/*.gz and messages*), only for a boot that has at least one
report, and keeps the newest KEEP_BOOTS of those directories. The copy goes over the VM's shell
port (guestshell.py): the guest writes a finished directory into the out share, and the host takes
it with share.save, which follows no link the guest made. The files hold the model secret like
the VM's other logs: they stay in the VM's directory and are never published."""

import os
import shutil
import time

from ..guestside import share

DIR = "crash"  # in a VM's directory
# Boots kept: the reports of a crash that does not reproduce are wanted for days, and a dozen
# boots of a flaky target are as far back as anyone looks; each boot is a few hundred KB (the
# reports are gzip, messages is ~1 MB), so the cap bounds the disk use of a VM that crashes on
# every boot to a few MB.
KEEP_BOOTS = 10
TIMEOUT = 15.0  # s the guest has to answer a stop's copy
TIMEOUT_UNPLUG = 5.0  # an unplug is a power loss: only a guest that answers at once
NO_REPORTS = 3  # the copy script's status when the guest has none
LOGS = "/var/log"
REPORTS = LOGS + "/reports/librdx"
OUT = "/mnt/host/out"  # the out share inside webOS (share.py)


def boot_name(uptime, now=None):
    """The name of a boot's directory: its start, UTC (now minus the VM's uptime in s)."""
    now = time.time() if now is None else now
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now - uptime))


def script(name):
    """The guest's command: with at least one report, write out/crash/NAME/ (reports/, the messages
    files, .done last); status NO_REPORTS and nothing written when there is none."""
    return (
        f'r={REPORTS}; set -- "$r"/*.gz; [ -f "$1" ] || exit {NO_REPORTS}; '
        f'o={OUT}/{DIR}/{name}; rm -rf "$o"; mkdir -p "$o/reports" || exit 1; '
        'cp "$@" "$o/reports/" || exit 1; '
        f'for f in {LOGS}/messages*; do [ -f "$f" ] && cp "$f" "$o/"; done; '
        'touch "$o/.done"'
    )


def guest_copy(vm, name, timeout):
    """Run script(name) in the running VM over its shell port: the guest's exit status, or None
    when there is no shell or it did not answer."""
    from ..access import guestshell
    from ..base import Error

    try:
        sock = guestshell.local_socket(vm)
    except Error:
        return None
    with sock:
        try:
            status, _ = guestshell.output(sock, ["sh", "-c", script(name)], timeout)
        except OSError:
            return None
    return None if status == guestshell.LOST else status


def boots(crash_dir):
    """The names of the boot directories of crash_dir, oldest first."""
    try:
        return sorted(n for n in os.listdir(crash_dir) if os.path.isdir(os.path.join(crash_dir, n)))
    except OSError:
        return []


def prune(crash_dir, keep=KEEP_BOOTS):
    """Remove all but the newest keep boot directories of crash_dir; the names removed."""
    names = boots(crash_dir)
    old = names[: max(0, len(names) - keep)]
    for n in old:
        shutil.rmtree(os.path.join(crash_dir, n), ignore_errors=True)
    return old


def harvest(vm, say, unplug=False, copy=guest_copy, now=None):
    """Copy the running VM's crash reports to <vm>/crash/<boot>/ if it has any; the directory, or
    None (no reports, a guest that does not answer, or a copy that failed: said, never raised, a
    stop goes on). copy(vm, name, timeout) is the guest side."""
    if not vm.pid():
        return None
    uptime = vm.uptime()
    if uptime is None:
        return None
    name = boot_name(uptime, now)
    status = copy(vm, name, TIMEOUT_UNPLUG if unplug else TIMEOUT)
    if status is None:
        say(f"{vm.name}: crash reports not checked: the guest did not answer")
        return None
    if status == NO_REPORTS:
        return None
    if status != 0:
        say(f"{vm.name}: crash reports not saved: the guest's copy failed (status {status})")
        return None
    out = share.dirs(vm.run_dir)[3]
    dest = share.save(os.path.join(out, DIR), name, os.path.join(vm.dir, DIR), say=say)
    if dest:
        say(f"{vm.name}: crash reports saved to {dest}")
        prune(os.path.join(vm.dir, DIR))
    return dest
