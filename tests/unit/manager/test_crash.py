#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A VM's crash reports kept at stop (beanjar/vm/crash.py): the guest's copy script, the decision
to save, the retention. The guest is a fake that writes the
out share as the script does."""

import os
import subprocess
import types

from beanjar.guestside import share
from beanjar.vm import crash

BOOT = 1_800_000_000


def make_vm(tmp_path, running=True, uptime=100.0):
    d = tmp_path / "vm"
    (d / "run").mkdir(parents=True)
    return types.SimpleNamespace(
        name="t",
        dir=str(d),
        run_dir=str(d / "run"),
        pid=lambda: 1234 if running else None,
        uptime=lambda: uptime if running else None,
    )


def guest_writes(vm, files, status=0):
    """A fake guest copy: writes the finished out/crash/NAME/ as the script does, and records
    the calls."""
    calls = []

    def copy(v, name, timeout):
        calls.append((name, timeout))
        if status == 0:
            o = os.path.join(share.dirs(vm.run_dir)[3], crash.DIR, name)
            for rel, data in files.items():
                os.makedirs(os.path.dirname(os.path.join(o, rel)), exist_ok=True)
                with open(os.path.join(o, rel), "wb") as f:
                    f.write(data)
            open(os.path.join(o, ".done"), "w").close()
        return status

    copy.calls = calls
    return copy


def test_boot_name_is_the_start_of_the_boot():
    assert crash.boot_name(100, BOOT + 100) == crash.boot_name(0, BOOT)
    assert crash.boot_name(0, 0) == "19700101T000000Z"


def test_saves_when_the_guest_has_reports(tmp_path):
    vm = make_vm(tmp_path)
    copy = guest_writes(vm, {"reports/RDXDErr_a.gz": b"x", "messages": b"log"})
    dest = crash.harvest(vm, print, copy=copy, now=BOOT + 100)
    name = crash.boot_name(0, BOOT)
    assert dest == os.path.join(vm.dir, "crash", name)
    assert open(os.path.join(dest, "reports", "RDXDErr_a.gz"), "rb").read() == b"x"
    assert open(os.path.join(dest, "messages"), "rb").read() == b"log"
    # taken from the out share, not left in it
    assert not os.path.exists(os.path.join(share.dirs(vm.run_dir)[3], "crash", name))
    assert copy.calls == [(name, crash.TIMEOUT)]


def test_nothing_without_reports(tmp_path):
    vm = make_vm(tmp_path)
    copy = guest_writes(vm, {}, status=crash.NO_REPORTS)
    assert crash.harvest(vm, print, copy=copy) is None
    assert not os.path.exists(os.path.join(vm.dir, "crash"))


def test_unanswering_guest_and_failed_copy_are_said_not_raised(tmp_path):
    vm = make_vm(tmp_path)
    said = []
    assert crash.harvest(vm, said.append, copy=lambda *a: None) is None
    assert crash.harvest(vm, said.append, copy=lambda *a: 1) is None
    assert "did not answer" in said[0] and "status 1" in said[1]
    assert not os.path.exists(os.path.join(vm.dir, "crash"))


def test_not_running_is_not_asked(tmp_path):
    vm = make_vm(tmp_path, running=False)

    def copy(*a):
        raise AssertionError("asked a VM that is off")

    assert crash.harvest(vm, print, copy=copy) is None


def test_unplug_waits_less(tmp_path):
    vm = make_vm(tmp_path)
    copy = guest_writes(vm, {"reports/a.gz": b"x"})
    crash.harvest(vm, print, unplug=True, copy=copy)
    assert copy.calls[0][1] == crash.TIMEOUT_UNPLUG < crash.TIMEOUT


def test_retention_keeps_the_newest_boots(tmp_path):
    vm = make_vm(tmp_path)
    total = crash.KEEP_BOOTS + 3
    for i in range(total):
        copy = guest_writes(vm, {"reports/a.gz": b"x"})
        crash.harvest(vm, print, copy=copy, now=BOOT + 100 + i * 1000)
    kept = crash.boots(os.path.join(vm.dir, "crash"))
    assert len(kept) == crash.KEEP_BOOTS
    assert kept[-1] == crash.boot_name(0, BOOT + (total - 1) * 1000)
    assert kept == sorted(kept)


def run_script(tmp_path, reports):
    """The guest script itself, run by sh over a fake /var/log and out share."""
    logs, out = tmp_path / "log", tmp_path / "out"
    (logs / "reports" / "librdx").mkdir(parents=True)
    out.mkdir()
    (logs / "messages").write_text("m")
    for n in reports:
        (logs / "reports" / "librdx" / n).write_text("r")
    text = crash.script("B")
    text = text.replace(crash.REPORTS, str(logs / "reports" / "librdx"))
    text = text.replace(crash.OUT, str(out)).replace(
        crash.LOGS + "/messages", str(logs / "messages")
    )
    r = subprocess.run(["sh", "-c", text], capture_output=True)
    return r.returncode, out / "crash" / "B"


def test_script_copies_reports_with_odd_names_and_messages(tmp_path):
    name = "RDXD1_x__Linux Crash: web crashes at location a(b+0x3c) ____x.781.gz"
    rc, d = run_script(tmp_path, [name, "other.gz", "skip.txt"])
    assert rc == 0
    assert sorted(os.listdir(d / "reports")) == sorted([name, "other.gz"])
    assert (d / "messages").read_text() == "m" and (d / ".done").is_file()


def test_script_without_reports_writes_nothing(tmp_path):
    rc, d = run_script(tmp_path, ["notes.txt"])
    assert rc == crash.NO_REPORTS and not d.exists()
