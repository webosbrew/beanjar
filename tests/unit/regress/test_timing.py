#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The regress runner's step timing (tests/regress/lib/timing.py) and the test apps' single install
per target, never removed (app_needs, install_apps, first_use). The dry run of the whole
suite is in test_regress.py (test_dry_run_apps_once, test_dry_run_summary_timing)."""

import contextlib
import io
import json
import os
import re
import sys
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))
import timing  # noqa: E402
import tvsuite  # noqa: E402
from test_regress import FOUND, NO_HOST, W19P, regress  # noqa: E402

ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")


class TimelineTest(unittest.TestCase):
    def test_a_step_has_its_start_end_and_seconds(self):
        t = timing.Timeline()
        with t.step("boot"):
            pass
        (e,) = t.ordered()
        self.assertEqual(e["step"], "boot")
        self.assertRegex(e["start"], ISO)
        self.assertRegex(e["end"], ISO)
        self.assertLessEqual(e["start"], e["end"])
        self.assertGreaterEqual(e["seconds"], 0)
        self.assertEqual(e["depth"], 0)

    def test_stamp_is_utc_iso_8601_with_milliseconds(self):
        self.assertEqual(timing.stamp(0), "1970-01-01T00:00:00.000Z")
        self.assertEqual(timing.stamp(1.2345), "1970-01-01T00:00:01.234Z")

    def test_a_step_that_raises_is_recorded_and_the_error_goes_on(self):
        t = timing.Timeline()
        with self.assertRaises(KeyError), t.step("web"):
            raise KeyError("x")
        self.assertEqual([e["step"] for e in t.ordered()], ["web"])

    def test_steps_come_in_the_order_they_started_and_nesting_is_depth(self):
        t = timing.Timeline()
        with t.step("outer"):
            with t.step("inner"):
                pass
        with t.step("next"):
            pass
        self.assertEqual(
            [(e["step"], e["depth"]) for e in t.ordered()],
            [("outer", 0), ("inner", 1), ("next", 0)],
        )

    def test_the_remainder_is_what_the_top_level_steps_do_not_cover(self):
        t = timing.Timeline()
        t.add("a", 100.0, 110.0)
        t.add("b", 120.0, 125.0)
        t.add("inner", 101.0, 103.0, depth=1)
        self.assertEqual(t.covered(), 15.0)
        self.assertEqual(t.remainder(20.0), 5.0)
        self.assertEqual(t.remainder(10.0), 0.0)  # never below zero
        data = t.json(20.0)
        self.assertEqual(data["remainder_seconds"], 5.0)
        self.assertEqual([e["step"] for e in data["steps"]], ["a", "b", "inner"])
        json.dumps(data)

    def test_the_table_has_a_row_a_step_the_remainder_and_the_total(self):
        t = timing.Timeline()
        t.add("boot", 0.0, 80.0)
        t.add("audio", 80.0, 140.0)
        lines = t.lines(150.0)
        self.assertEqual(len(lines), 4)
        self.assertRegex(lines[0], r"^  boot +80\.0 s$")
        self.assertRegex(lines[2], r"^  \(remainder\) +10\.0 s$")
        self.assertRegex(lines[3], r"^  total +150\.0 s$")

    def test_another_thread_has_its_own_nesting(self):
        t = timing.Timeline()

        def work():
            with t.step("thread"):
                pass

        with t.step("main"):
            th = threading.Thread(target=work)
            th.start()
            th.join()
        self.assertEqual({e["step"]: e["depth"] for e in t.ordered()}, {"main": 0, "thread": 0})

    def test_an_explicit_depth_nests_what_runs_inside_it(self):
        t = timing.Timeline()
        with t.step("host-side", depth=1):
            with t.step("send"):
                pass
        self.assertEqual({e["step"]: e["depth"] for e in t.ordered()}, {"host-side": 1, "send": 2})


class FakeHost:
    host = None

    def __init__(self):
        self.inst = regress.Instance("fake")
        self.cmds = []

    def run(self, cmd, timeout, protected=False, abort=False):
        self.cmds.append(cmd)
        return 0, ""


GOOD = 'install={"state": "installed"}\nappinfo={"returnValue": true}\nTV FACTS END'


class AppsOnceTest(unittest.TestCase):
    def setUp(self):
        self.a = regress.parse([NO_HOST, "--tv", "--run", "t9"], found=FOUND, env={})[0]
        self.r = regress.Result("k8hp-queue", W19P)
        self.h = FakeHost()
        self.guest = []  # (step, app, log name)
        self.answers = {}

    def gstep(self, h, a, r, out, step, *args, save=None, until=None):
        self.guest.append((step, args[-1], save))
        r.text = self.answers.get((step, args[-1]), "")
        return 0

    def call(self, fn, *args):
        with (
            mock.patch.object(regress, "gstep", self.gstep),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            return fn(self.h, self.a, self.r, "out", "k8hp-queue", *args)

    def state(self):
        return dict(items={}, ok={}, used=set())

    def test_each_app_is_installed_once_with_its_own_log_and_timing(self):
        state = self.state()
        self.call(regress.install_apps, state, list(regress.APP_PACKS))
        self.assertEqual(
            self.guest,
            [
                ("app-install", tvsuite.TEST_APP, "install-tvsuite"),
                ("app-install", tvsuite.SMP_APP, "install-smpcheck"),
                ("app-install", tvsuite.NDL_APP, "install-ndlcheck"),
            ],
        )
        self.assertEqual(
            [e["step"] for e in self.r.timeline.ordered()],
            ["install tvsuite", "install smpcheck", "install ndlcheck"],
        )
        self.assertEqual(set(state["items"]), set(regress.APP_PACKS))

    def test_a_failed_install_fails_only_the_app_that_failed(self):
        state = self.state()
        self.answers = {("app-install", tvsuite.TEST_APP): GOOD}
        self.call(regress.install_apps, state, list(regress.APP_PACKS))
        self.assertEqual(
            state["ok"],
            {tvsuite.TEST_APP: True, tvsuite.SMP_APP: False, tvsuite.NDL_APP: False},
        )
        self.assertTrue(regress.app_ok(state))
        self.assertFalse(regress.app_ok(state, tvsuite.SMP_APP))
        self.assertEqual(state["items"][tvsuite.SMP_APP][:2], ("app.install", "FAIL"))

    def test_the_install_item_goes_to_the_first_step_that_asks_only(self):
        state = self.state()
        state["items"][tvsuite.TEST_APP] = ("app.install", "FAIL", "why")
        self.assertEqual(regress.first_use(state), [("app.install", "FAIL", "why")])
        self.assertEqual(regress.first_use(state), [])
        self.assertEqual(regress.first_use(self.state()), [])  # never installed: nothing to say

    def needs(self, steps, target="m3-goldilocks", *more):
        argv = ["--tv", "--run", "t9", "--target", target, "--tv-steps", steps, NO_HOST, *more]
        a, _ = regress.parse(argv, found=FOUND, env={})
        return regress.app_needs(a, tvsuite.context(target, W19P, dict(a.vm_env)))

    def test_which_steps_need_which_apps(self):
        need = self.needs("apps,draw,audio,web,smp,ndl")
        for step in ("apps", "draw", "audio", "web"):
            self.assertEqual(need[step], [tvsuite.TEST_APP])
        self.assertEqual(need["smp"], [tvsuite.SMP_APP])
        self.assertEqual(need["ndl"], [tvsuite.NDL_APP])
        self.assertEqual(self.needs("luna-info,network,tee"), {})

    def test_smp_installs_its_app_on_the_old_abi_too(self):
        # h13-afro's StarfishMediaAPIs is the webOS 1 ABI, which the smp app drives
        self.assertEqual(self.needs("smp", "h13-afro"), {"smp": [tvsuite.SMP_APP]})

    def test_headless_installs_nothing(self):
        self.assertEqual(self.needs("apps,audio,web,smp,ndl", "m3-goldilocks", "--headless"), {})
