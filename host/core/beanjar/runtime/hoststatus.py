# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""This machine's status: why it is in use right now (beanjar host status), kept as one small
file, STATUS_FILE, in HOST_DIR of the user's runtime directory ($XDG_RUNTIME_DIR, a tmpfs).

It lives where a VM's reason does (vmunits.REASON_FILE): it survives a beanjar restart, and the
host's reboot clears it. Nothing ages it out: beanjar only stores the text and the UTC time it was
set, and shows them with each running VM's own reason."""

import json
import os
import time
from datetime import datetime, timezone

from ..base import Error
from . import vmunits

HOST_DIR = "beanjar-host"
STATUS_FILE = "status.json"


def status_path():
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(run, HOST_DIR, STATUS_FILE)


def utc_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def utc_of(stamp):
    """An ISO-8601 time (a VM's reason has local time with an offset, "+0900") as UTC
    ("2026-12-09T05:03:11Z"); None for anything else."""
    try:
        when = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read():
    """{"reason", "since", "user", "by"} of the host's status; each None when none is set."""
    none = {"reason": None, "since": None, "user": None, "by": None}
    try:
        with open(status_path()) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return none
    if not isinstance(data, dict) or not isinstance(data.get("reason"), str) or not data["reason"]:
        return none
    return {k: data.get(k) for k in none}


def set_reason(text, by=None):
    """Sets the host's reason (one line, as a VM's) with the time and the caller's user."""
    import pwd

    text = vmunits.reason_text(text)
    by = vmunits.reason_text(by, "label", vmunits.REASON_BY_MAX) or None
    if not text:
        raise Error("the reason is empty: beanjar host status unset HOST reason clears it")
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        user = str(os.getuid())
    status = {"reason": text, "since": utc_now(), "user": user, "by": by}
    path = status_path()
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = f"{path}.tmp{os.getpid()}"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(status, f)
    os.replace(tmp, path)
    return status


def clear():
    try:
        os.unlink(status_path())
    except FileNotFoundError:
        pass


def running_vms():
    """Each VM up on this machine, of any library, as [{"name", "unit", "reason", "since", "user",
    "by"}] by name: reason is the VM's status reason text (None when it has none), since the UTC
    time it was set."""
    rows = []
    for unit in vmunits.vm_units():
        r = vmunits.unit_reason(unit) or {}
        rows.append(
            {
                "name": vmunits.unit_tag(unit)[1],
                "unit": unit,
                "reason": r.get("text"),
                "since": utc_of(r.get("set")) if r else None,
                "user": r.get("user"),
                "by": r.get("by"),
            }
        )
    return sorted(rows, key=lambda r: (r["name"], r["unit"]))


def show():
    """The host's status with its running VMs: read()'s object and "vms": running_vms()."""
    return {**read(), "vms": running_vms()}
