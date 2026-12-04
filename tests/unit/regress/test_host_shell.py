#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The tuner lane's host-side commands: a beanjar call that fails on the VM's host is a FAIL with its exit status and stderr, never an empty answer the checks read as the guest's."""

import importlib.util
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))
import hostshell  # noqa: E402


def load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(TOP, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tune = load("run_tune", "tests", "regress", "tuner", "run-tune.py")
scan = load("run_scan", "tests", "regress", "tuner", "run-scan.py")

FAILURE = "beanjar: shell: no VM named vm is running"


def fake_beanjar(directory, script):
    path = os.path.join(directory, "beanjar")
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + script)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


class FailingBeanjar(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fake = fake_beanjar(self.tmp.name, f'echo "{FAILURE}" >&2\nexit 1\n')

    def test_shell_raises_with_status_and_stderr(self):
        with self.assertRaises(hostshell.HostCommandError) as e:
            hostshell.shell(self.fake, "vm", "true", 30)
        self.assertIn("exited 1", str(e.exception))
        self.assertIn(FAILURE, str(e.exception))

    def test_a_guest_failure_is_the_guests_answer(self):
        ok = fake_beanjar(self.tmp.name, 'echo "cat: /x: No such file" >&2\nexit 1\n')
        r = hostshell.shell(ok, "vm", "cat /x", 30)
        self.assertEqual(r.returncode, 1)

    def test_status_255_is_a_host_failure(self):
        gone = fake_beanjar(self.tmp.name, 'echo "connection lost" >&2\nexit 255\n')
        with self.assertRaises(hostshell.HostCommandError) as e:
            hostshell.shell(gone, "vm", "true", 30)
        self.assertIn("exited 255", str(e.exception))
        self.assertIn("connection lost", str(e.exception))

    def test_command_is_beanjar_shell_with_stdin_detached(self):
        argv = hostshell.shell_argv("beanjar", "vm", "luna-send -n 1 x")
        self.assertEqual(argv[:6], ["beanjar", "shell", "vm", "--", "sh", "-c"])
        self.assertEqual(argv[6], "exec </dev/null\nluna-send -n 1 x")
        self.assertNotIn("ares-shell", " ".join(argv))

    def test_push_sends_the_file_on_stdin(self):
        out = os.path.join(self.tmp.name, "got")
        src = os.path.join(self.tmp.name, "src")
        with open(src, "w") as f:
            f.write("payload")
        ok = fake_beanjar(self.tmp.name, f'echo "$@" > {out}.args\ncat > {out}\n')
        hostshell.push(ok, "vm", src, "/tmp/x", 30, mode="755")
        with open(out) as f:
            self.assertEqual(f.read(), "payload")
        with open(out + ".args") as f:
            self.assertIn("cat > /tmp/x && chmod 755 /tmp/x", f.read())

    def test_push_failure_is_a_host_failure(self):
        src = os.path.join(self.tmp.name, "src")
        open(src, "w").close()
        with self.assertRaises(hostshell.HostCommandError):
            hostshell.push(self.fake, "vm", src, "/tmp/x", 30)

    def test_a_missing_beanjar_is_a_host_failure(self):
        with self.assertRaises(hostshell.HostCommandError):
            hostshell.shell(os.path.join(self.tmp.name, "nope"), "vm", "true", 30)

    def test_tune_does_not_report_absent(self):
        with mock.patch.object(tune, "BEANJAR", self.fake):
            with self.assertRaises(hostshell.HostCommandError):
                tune.luna("vm", "luna://x/y", {})
            with mock.patch.object(tune, "tuner_list", return_value={"tuner": True, "broadcast": "atsc",
                    "channels": [{"channel": "14", "mapped": True}]}):  # fmt: skip
                with mock.patch("sys.argv", ["run-tune.py", "vm"]):
                    with mock.patch("builtins.print") as pr:
                        rc = hostshell.guarded(tune.main)
        self.assertEqual(rc, 1)
        shown = "\n".join(str(c.args[0]) for c in pr.call_args_list)
        self.assertIn(FAILURE, shown)
        self.assertIn("FAIL", shown)
        self.assertNotIn("ABSENT", shown)

    def test_scan_steady_does_not_loop_on_a_host_failure(self):
        with mock.patch.object(scan, "BEANJAR", self.fake):
            with mock.patch.object(scan.time, "sleep") as sleep:
                with self.assertRaises(hostshell.HostCommandError):
                    scan.steady("vm", "legacy-broadcast-atsc")
        # steady's own pause between probes; subprocess's wait for the fake also sleeps (a ms or so)
        self.assertNotIn(mock.call(5), sleep.call_args_list)

    def test_guarded_prints_fail_and_exits_1(self):
        def main():
            raise hostshell.HostCommandError("boom")

        with mock.patch("builtins.print") as pr:
            self.assertEqual(hostshell.guarded(main), 1)
        self.assertEqual(pr.call_args.args[0], "FAIL: host command failed: boom")


if __name__ == "__main__":
    unittest.main()
