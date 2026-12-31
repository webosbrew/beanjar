#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The boot step's WebAppMgr check and the fence capture it triggers: tests/regress/lib/fencecapture.py,
scripts/regress's wam_check with the guest and host calls mocked, and guest.sh's wam step run with a
stand-in for webOS."""

import argparse
import contextlib
import errno
import importlib.machinery
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))

import fencecapture  # noqa: E402


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, os.path.join(TOP, path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


regress = load("regress_fence", "scripts/regress")


class JudgeTest(unittest.TestCase):
    def test_pass(self):
        self.assertEqual(
            fencecapture.judge_wam(0, "WAM PASS /usr/sbin/WebAppMgr\n"),
            ("PASS", "/usr/sbin/WebAppMgr"),
        )

    def test_skip_says_why(self):
        self.assertEqual(
            fencecapture.judge_wam(0, "WAM SKIP the firmware has no WebAppMgr\n"),
            ("SKIP", "the firmware has no WebAppMgr"),
        )

    def test_fail_after_a_job_notice(self):
        got = fencecapture.judge_wam(1, "Terminated\nWAM FAIL not on the bus (processes: 321)\n")
        self.assertEqual(got[0], "FAIL")
        self.assertTrue(fencecapture.failed(got[0]))

    def test_nothing_usable_is_not_a_failure(self):
        """A timed-out or silent step is no evidence of the hang: the boot stays as it was."""
        for rc, text in ((124, ""), (1, "unknown step wam\n")):
            verdict, _ = fencecapture.judge_wam(rc, text)
            self.assertEqual(verdict, "UNKNOWN")
            self.assertFalse(fencecapture.failed(verdict))

    def test_only_fail_fails(self):
        self.assertEqual(
            [fencecapture.failed(v) for v in ("PASS", "SKIP", "UNKNOWN", "FAIL")],
            [False, False, False, True],
        )

    def test_expected_on_graphics_webos_only(self):
        self.assertTrue(fencecapture.wam_expected("webOS", False))
        self.assertFalse(fencecapture.wam_expected("webOS", True))  # headless: no WebAppMgr
        self.assertFalse(fencecapture.wam_expected("NetCast", False))
        self.assertFalse(fencecapture.wam_expected("SimpleSmart", False))


class CaptureTest(unittest.TestCase):
    def run_capture(self, guest_rc=0, backend="kept"):
        calls = []

        def guest(step):
            calls.append(("guest", step))
            return guest_rc

        def host(cmd):
            calls.append(("host", cmd))
            if "host-vring.py" in cmd:
                return 0, "kept\n"
            return 0, backend + "\n" if "pgrep" in cmd else ""

        kept = fencecapture.capture(guest, host, "build/instances/x", "build/regress/r/t")
        return kept, calls

    def test_both_halves(self):
        kept, calls = self.run_capture()
        self.assertEqual(kept, ["vring", "guest", "host"])
        # the virtqueues before anything in the guest submits GPU work
        self.assertIn("host-vring.py build/instances/x", calls[0][1])
        self.assertIn("build/regress/r/t/fence-vring.txt", calls[0][1])
        self.assertIn("vm-launcher put tests/regress/fence build/tests/regress/fence", calls[1][1])
        self.assertIn(("guest", "fence"), calls)
        self.assertIn("build/regress/r/t/fence-host.txt", calls[-1][1])
        self.assertIn("host-backend.py", calls[-1][1])

    def test_no_backend_elsewhere(self):
        """Where the VM's GPU is not a vhost-user-gpu process, only the guest's half is kept."""
        kept, _ = self.run_capture(backend="no vhost-user-gpu backend under QEMU 5")
        self.assertEqual(kept, ["vring", "guest"])

    def test_wedged_guest_keeps_the_host_half(self):
        kept, calls = self.run_capture(guest_rc=124)
        self.assertEqual(kept, ["vring", "host"])
        self.assertIn(("guest", "fence"), calls)

    def backend_run(self, log_name):
        """backend_command run for real on a stand-in backend: a process named vhost-user-gpu, not a
        child of any QEMU, whose stdout is TMP/run/LOG_NAME. (status, output, out dir)."""
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        run, out = os.path.join(tmp, "run"), os.path.join(tmp, "out")
        os.makedirs(run)
        os.makedirs(out)
        exe = os.path.join(tmp, "vhost-user-gpu")
        shutil.copy(shutil.which("sleep"), exe)
        with open(os.path.join(run, log_name), "w") as log:
            proc = subprocess.Popen([exe, "30"], stdout=log)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        r = subprocess.run(
            ["sh", "-c", fencecapture.backend_command(run, out)],
            cwd=TOP,
            capture_output=True,
            text=True,
        )
        return r.returncode, r.stdout, out

    def test_backend_found_by_its_log(self):
        rc, text, out = self.backend_run("gpu-backend.out")
        self.assertEqual((rc, text.strip()), (0, "kept"))
        with open(os.path.join(out, "fence-host.txt")) as f:
            self.assertIn("== eventfds and sync_files", f.read())

    def test_backend_without_ptrace_access(self):
        """A host that refuses the backend's syscall and memory (Yama's ptrace_scope) still gets
        the rest of the report."""
        hb = load("host_backend", "tests/regress/fence/host-backend.py")
        proc = subprocess.Popen(["sleep", "30"])
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)

        def refuse(path, *a, **kw):
            if path == f"/proc/{proc.pid}/syscall":
                raise PermissionError(errno.EPERM, os.strerror(errno.EPERM), path)
            return open(path, *a, **kw)

        out = io.StringIO()
        with mock.patch.object(hb, "open", refuse, create=True), contextlib.redirect_stdout(out):
            self.assertEqual(hb.main(["host-backend.py", str(proc.pid)]), 0)
        text = out.getvalue()
        self.assertIn("ppoll set unreadable: Operation not permitted", text)
        self.assertIn("== eventfds and sync_files", text)
        self.assertIn("== all fds", text)

    def test_another_vms_backend_is_not_taken(self):
        rc, text, out = self.backend_run("other.out")
        self.assertEqual(rc, 0)
        self.assertIn(fencecapture.NO_BACKEND, text)
        self.assertFalse(os.path.exists(os.path.join(out, "fence-host.txt")))


class WamCheckTest(unittest.TestCase):
    """scripts/regress's wam_check: the guest step's text decides; the capture is mocked."""

    def check(self, text, rc=0, headless=False, platform="webOS", dry=False):
        a = argparse.Namespace(headless=headless, scale=1, dry_run=dry)
        r = regress.Result("t-x", "fw", "graphics")
        h = mock.Mock()
        h.inst.run_dir = "build/instances/t-x"

        def guest_step(h, a, r, step, args, out):
            self.steps.append(step)
            r.text = text
            return rc

        self.steps = []
        with (
            mock.patch.object(regress, "guest_step", guest_step),
            mock.patch.object(regress, "say", lambda *x: None),
            mock.patch.object(regress.targets, "platform", return_value=platform),
            mock.patch.object(regress, "target_of", lambda t: t),
            mock.patch.object(fencecapture, "capture", return_value=["guest"]) as cap,
        ):
            r.steps["boot"] = "PASS"
            go = regress.wam_check(h, a, r, "out", "t-x", "boot")
        return go, r, cap

    def test_on_the_bus(self):
        go, r, cap = self.check("WAM PASS /usr/sbin/WebAppMgr\n")
        self.assertTrue(go)
        self.assertEqual((r.steps["boot"], r.boot_reason), ("PASS", ""))
        cap.assert_not_called()

    def test_not_on_the_bus_fails_the_boot_and_captures(self):
        go, r, cap = self.check("WAM FAIL not on the bus\n", rc=1)
        self.assertFalse(go)
        self.assertEqual(r.steps["boot"], "FAIL")
        self.assertEqual(r.boot_reason, "WebAppMgr not on the bus at boot-done")
        self.assertFalse(r.ok)
        cap.assert_called_once()

    def test_firmware_without_webappmgr_goes_on(self):
        go, r, cap = self.check("WAM SKIP the firmware has no WebAppMgr\n")
        self.assertTrue(go)
        cap.assert_not_called()

    def test_silent_step_goes_on(self):
        go, r, cap = self.check("", rc=124)
        self.assertTrue(go)
        self.assertEqual(r.steps["boot"], "PASS")
        cap.assert_not_called()

    def test_not_asked_headless_netcast_or_dry(self):
        for kw in ({"headless": True}, {"platform": "NetCast"}, {"dry": True}):
            go, r, cap = self.check("WAM FAIL x\n", **kw)
            self.assertTrue(go, kw)
            self.assertEqual(self.steps, [], kw)  # the guest was not even asked


class GuestWamTest(unittest.TestCase):
    """guest.sh's wam step, with in_webos answering for the firmware."""

    SRC = os.path.join(TOP, "tests", "regress", "guest.sh")

    def wam(self, answers):
        """answers: the shell of in_webos (its argument is $1)."""
        body = subprocess.run(
            ["sed", "-n", "/^wam() {/,/^}/p", self.SRC], capture_output=True, text=True, check=True
        ).stdout
        r = subprocess.run(
            ["sh", "-c", f"sleep() {{ :; }}\nin_webos() {{ {answers}; }}\n{body}\nwam; echo rc=$?"],
            capture_output=True,
            text=True,
        )
        return r.stdout

    def test_no_binary(self):
        out = self.wam("return 1")
        self.assertIn("WAM SKIP the firmware has no WebAppMgr", out)
        self.assertIn("rc=0", out)

    def test_no_ls_monitor(self):
        out = self.wam('case "$1" in "test -x"*) return 0;; *) return 1;; esac')
        self.assertIn("WAM SKIP no ls-monitor", out)

    def test_registered(self):
        self.assertIn("WAM PASS /usr/sbin/WebAppMgr", self.wam("return 0"))

    def test_leaves_wts_variable_alone(self):
        """in_webos goes through wt, which keeps its timeout syntax in the global f."""
        self.assertIn("WAM PASS /usr/sbin/WebAppMgr", self.wam("f=/run/regress-timeout; return 0"))

    def test_not_registered(self):
        out = self.wam(
            'case "$1" in "ls-monitor -l"*) return 1;; pidof*) echo 77;; *) return 0;; esac'
        )
        self.assertIn("WAM FAIL WebAppMgr not on the bus at boot-done (processes: 77)", out)
        self.assertIn("rc=1", out)


if __name__ == "__main__":
    unittest.main()
