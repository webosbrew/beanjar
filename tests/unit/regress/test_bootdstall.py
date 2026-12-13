#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The boot step's bootd child-watch stall capture: tests/regress/lib/bootdstall.py, scripts/regress's
bootd_stall_capture with the guest mocked, and bootd-stall.sh run with stand-ins for webOS."""

import argparse
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))

import bootdstall  # noqa: E402

DATA = os.path.join(HERE, "data")


def data(name):
    with open(os.path.join(DATA, name)) as f:
        return f.read()


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, os.path.join(TOP, path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


regress = load("regress_bootdstall", "scripts/regress")

OUTPUT = """== zombie
pid=2826 ppid=1089 state=Z (zombie)
== bootd 1089 threads
-- tid 1089 comm=bootd wchan=poll_schedule_timeout
SigBlk:\t0000000000000000
SigCgt:\t0000000000010002
ShdPnd:\t0000000000000000
SigPnd:\t0000000000000000
-- tid 1095 comm=gmain wchan=futex_wait_queue
SigBlk:\t0000000000010000
SigCgt:\t0000000000000000
ShdPnd:\t0000000000000000
SigPnd:\t0000000000000000
== signals before
boot-done=false
rest-boot-done=false
== kill -CHLD 1089
== signals after 3 s
boot-done=false
rest-boot-done=true
"""


class FindTest(unittest.TestCase):
    def test_defunct_resourcemon_under_bootd(self):
        self.assertEqual(
            bootdstall.find_zombie(data("ps-bootd-zombie-resourcemon.txt")), (1089, 2826)
        )

    def test_live_resourcemon_is_not_it(self):
        """The o22-ponytail case: resourcemon alive, waiting for the CPU to fall under a limit."""
        self.assertIsNone(bootdstall.find_zombie(data("ps-bootd-live-resourcemon.txt")))

    def test_no_zombie(self):
        self.assertIsNone(bootdstall.find_zombie(""))
        self.assertIsNone(bootdstall.find_zombie("garbage\nPID COMMAND\n"))

    def test_zombie_of_another_parent_is_not_it(self):
        text = data("ps-bootd-zombie-resourcemon.txt").replace(" 2826    1089", " 2826       1")
        self.assertIsNone(bootdstall.find_zombie(text))

    def test_another_defunct_under_bootd_is_not_it(self):
        text = data("ps-bootd-zombie-resourcemon.txt").replace("[resourcemon]", "[luna-send]")
        self.assertIsNone(bootdstall.find_zombie(text))

    def test_stalled_boot(self):
        self.assertTrue(bootdstall.stalled_boot("no boot-done within 300 s; last status: {}"))
        self.assertFalse(bootdstall.stalled_boot("BOOTDONE 92.1\n"))


class ParseTest(unittest.TestCase):
    def test_facts(self):
        f = bootdstall.parse(OUTPUT)
        self.assertEqual(f["zombie"]["pid"], "2826")
        self.assertEqual(f["zombie"]["ppid"], "1089")
        self.assertEqual([t["tid"] for t in f["threads"]], ["1089", "1095"])
        self.assertEqual(f["threads"][1]["SigBlk"], "0000000000010000")
        self.assertEqual(f["threads"][1]["comm"], "gmain")
        self.assertEqual(f["threads"][0]["wchan"], "poll_schedule_timeout")
        self.assertEqual(f["before"], {"boot-done": False, "rest-boot-done": False})
        self.assertEqual(f["after"], {"boot-done": False, "rest-boot-done": True})
        self.assertEqual(f["waited"], 3)

    def test_summary_yes(self):
        self.assertEqual(
            bootdstall.summary(bootdstall.parse(OUTPUT)),
            "bootd stall: zombie resourcemon; SIGCHLD → boot-done yes",
        )

    def test_summary_no(self):
        text = OUTPUT.replace("rest-boot-done=true", "rest-boot-done=false")
        self.assertTrue(bootdstall.summary(bootdstall.parse(text)).endswith("boot-done no"))

    def test_incomplete(self):
        self.assertIn("incomplete", bootdstall.summary(bootdstall.parse("== zombie\npid=1\n")))


class CaptureTest(unittest.TestCase):
    def test_nothing_without_the_zombie(self):
        guest = mock.Mock()
        self.assertIsNone(bootdstall.capture(guest, data("ps-bootd-live-resourcemon.txt")))
        guest.assert_not_called()

    def test_runs_the_check_with_the_pids(self):
        guest = mock.Mock(return_value=(0, OUTPUT))
        put = mock.Mock()
        line = bootdstall.capture(guest, data("ps-bootd-zombie-resourcemon.txt"), put)
        put.assert_called_once()
        guest.assert_called_once_with("bootd-stall", "1089 2826")
        self.assertTrue(line.endswith("boot-done yes"))


class RegressTest(unittest.TestCase):
    """scripts/regress's bootd_stall_capture: the boot step stays failed whatever the capture says."""

    def run_it(self, ps, dry=False):
        a = argparse.Namespace(scale=1, dry_run=dry)
        r = regress.Result("t-x", "fw", "graphics")
        r.text = "no boot-done within 300 s; last status: {}"
        steps = []
        said = []

        def guest_step(h, a, r, step, arg, out, save=None):
            steps.append((step, arg, save))
            r.text = ps if step == "bootd-ps" else OUTPUT
            return 0

        with (
            mock.patch.object(regress, "guest_step", guest_step),
            mock.patch.object(regress, "say", lambda *x: said.append(x[0])),
        ):
            r.steps["boot"] = "FAIL"
            regress.bootd_stall_capture(mock.Mock(), a, r, "out", "t-x")
        return r, steps, said

    def test_zombie(self):
        r, steps, said = self.run_it(data("ps-bootd-zombie-resourcemon.txt"))
        self.assertEqual(
            steps, [("bootd-ps", "", None), ("bootd-stall", "1089 2826", "bootd-stall")]
        )
        self.assertEqual(r.steps["boot"], "FAIL")
        self.assertFalse(r.ok)
        self.assertIn("SIGCHLD → boot-done yes", said[0])

    def test_live_resourcemon_nothing(self):
        r, steps, said = self.run_it(data("ps-bootd-live-resourcemon.txt"))
        self.assertEqual(steps, [("bootd-ps", "", None)])
        self.assertEqual((r.boot_reason, said), ("", []))

    def test_dry(self):
        _, steps, _ = self.run_it("", dry=True)
        self.assertEqual(steps, [])


class ScriptTest(unittest.TestCase):
    """bootd-stall.sh with stand-ins on PATH: luna-send says boot-done from its third call (after the SIGCHLD)."""

    def test_output_parses(self):
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "chld")
            for name, body in (
                ("timeout", '[ "$1" = -t ] && exit 1; shift; exec "$@"'),
                (
                    "luna-send",
                    f"echo x >> {state}; if [ $(wc -l < {state}) -gt 2 ]; then "
                    f'echo \'{{"signals":{{"boot-done": true,"rest-boot-done":false}}}}\'; else '
                    f'echo \'{{"signals":{{"boot-done":false,"rest-boot-done":false}}}}\'; fi',
                ),
                ("sleep", "exit 0"),
            ):
                p = os.path.join(d, name)
                with open(p, "w") as f:
                    f.write("#!/bin/sh\n" + body + "\n")
                os.chmod(p, 0o755)
            env = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"])
            child = subprocess.Popen(["sleep", "30"])  # SIGCHLD does nothing to it
            try:
                out = subprocess.run(
                    [
                        "sh",
                        os.path.join(TOP, "tests/regress/bootd-stall.sh"),
                        str(child.pid),
                        "1",
                        "3",
                    ],
                    capture_output=True,
                    text=True,
                    env=env,
                ).stdout
            finally:
                child.kill()
                child.wait()
        f = bootdstall.parse(out)
        self.assertTrue(f["threads"])
        self.assertIn("SigBlk", f["threads"][0])
        self.assertEqual(f["before"], {"boot-done": False, "rest-boot-done": False})
        self.assertEqual(f["after"], {"boot-done": True, "rest-boot-done": False})
        self.assertTrue(bootdstall.arrived(f))


if __name__ == "__main__":
    unittest.main()
