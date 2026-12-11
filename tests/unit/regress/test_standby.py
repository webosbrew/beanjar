#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The regress standby step's judgement of a power-off that does not suspend: tests/regress/standby.py's
evidence(), and scripts/regress's standby() with the guest's evidence, no VM."""

import argparse
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, os.path.join(TOP, path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


standby_py = load("standby_py", "tests/regress/standby.py")
regress = load("regress_standby", "scripts/regress")

AUDIOD = (
    "10.0 active-standby Playback Completed, Now Continue with setting Mute and Calling Power Off API\n"
    '10.1 empty-output Call SetSettings powerStateMute {"mute":true,"soundOutput":""}\n'
    "10.2 mute-false tvPower.cpp(862): ReturnValue received as False\n"
)


class EvidenceTest(unittest.TestCase):
    def test_audiod_mute(self):
        """All three of audiod's lines: its mute of the empty output."""
        self.assertEqual(standby_py.evidence(AUDIOD), "audiod-mute")

    def test_partial_audiod(self):
        """Without the empty output or the false reply it is not the defect (the ACK's line alone
        is how any power-off sound ends)."""
        lines = AUDIOD.splitlines(True)
        self.assertEqual(standby_py.evidence("".join(lines[1:])), "audiod-mute")
        for keep in ([0, 1], [0, 2], [0], [1], [2]):
            self.assertIsNone(standby_py.evidence("".join(lines[i] for i in keep)))
        self.assertIsNone(standby_py.evidence(""))

    def test_prepare_suspend_only_where_expected(self):
        """The Prepare Suspend timeout counts only where the caller expects it."""
        text = "219.0 prepare-suspend tvpowerd Prepare Suspend timeout occusrs [219 s]\n"
        self.assertIsNone(standby_py.evidence(text))
        self.assertEqual(standby_py.evidence(text, prepare_suspend=True), "prepare-suspend")


class FakeHost:
    def __init__(self, waits):
        self.waits = list(waits)
        self.commands = []
        self.inst = argparse.Namespace(guest_out="build/instances/x/share/out/regress")

    def run(self, cmd, timeout, **kw):
        self.commands.append(cmd)
        if "standby.py wait" in cmd:
            return self.waits.pop(0)
        return 0, ""


class StepTest(unittest.TestCase):
    def attempt(self, waits, fact, retry=False):
        h = FakeHost(waits)
        a = argparse.Namespace(headless=True, scale=1, dry_run=False)
        r = regress.Result("t-x", "fw", "headless", True)
        with (
            mock.patch.object(regress, "load_expect", create=True),
            mock.patch.object(regress.tvsuite, "load_expect", lambda t: {"standby": fact}),
            mock.patch.object(regress, "guest_step", lambda *x, **k: 0),
            mock.patch.object(regress, "say", lambda *x: None),
        ):
            got = regress.standby_attempt(h, a, r, "out", "rel", "t-x", "1", "2", "", retry)
        return got, r, h

    def test_defect_with_fact_is_skip(self):
        """The firmware's fact false and tvpowerd's timeout seen: SKIP, and its restart expected."""
        text = "EVIDENCE prepare-suspend\n219.0 prepare-suspend Prepare Suspend timeout\n"
        got, r, h = self.attempt([(3, text)], {"lginput2_prepare_suspend": False})
        self.assertIsNone(got)
        self.assertEqual(r.steps["standby"], "SKIP")
        self.assertTrue(r.restart_expected)
        self.assertTrue(any("--prepare-suspend" in c for c in h.commands))

    def test_no_evidence_with_fact_fails(self):
        """The fact false but no evidence: the wait's timeout fails the step as before."""
        got, r, h = self.attempt(
            [(1, "no standby within 120 s\n")], {"lginput2_prepare_suspend": False}
        )
        self.assertIsNone(got)
        self.assertEqual(r.steps["standby"], "FAIL")

    def test_fact_true_never_asks_for_prepare_suspend(self):
        got, r, h = self.attempt(
            [(1, "no standby within 120 s\n")], {"lginput2_prepare_suspend": True}
        )
        self.assertFalse(any("--prepare-suspend" in c for c in h.commands))
        self.assertEqual(r.steps["standby"], "FAIL")

    def test_audiod_mute_retries_once(self):
        """audiod's evidence on the first boot asks for the power cycle; on the second it fails."""
        text = "EVIDENCE audiod-mute\n" + AUDIOD
        got, r, h = self.attempt([(3, text)], {})
        self.assertEqual(got, "retry")
        got, r, h = self.attempt([(3, text)], {}, retry=True)
        self.assertIsNone(got)
        self.assertEqual(r.steps["standby"], "FAIL")


class PrepParseTest(unittest.TestCase):
    def prep(self, text):
        a = argparse.Namespace(headless=True, scale=1, dry_run=False)
        r = regress.Result("t-x", "fw", "headless", True)

        def guest_step(h, a, r, step, args, out):
            r.text = text
            return 0

        with (
            mock.patch.object(regress, "guest_step", guest_step),
            mock.patch.object(regress, "say", lambda *x: None),
        ):
            return regress.standby_prep(None, a, r, "out", "t-x")

    def test_pids(self):
        self.assertEqual(self.prep("STANDBY READY 129,131 400\n"), ("129,131", "400"))

    def test_no_tvservice(self):
        # legacy-broadcast stopped itself: no pids, and the line still parses
        self.assertEqual(self.prep("STANDBY READY - 400\n"), ("-", "400"))

    def test_old_empty_form_is_not_ready(self):
        self.assertIsNone(self.prep("STANDBY READY  400\n"))


class ResumeCompareTest(unittest.TestCase):
    """guest.sh's pids_kept: what ran before the suspend must still run after it."""

    SRC = os.path.join(TOP, "tests", "regress", "guest.sh")

    def kept(self, before, now):
        body = subprocess.run(
            ["sed", "-n", "/^pids_kept() {/,/^}/p", self.SRC],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        r = subprocess.run(
            ["sh", "-c", body + '\npids_kept "$1" "$2"', "sh", before, now], check=False
        )
        return r.returncode == 0

    def test_same(self):
        self.assertTrue(self.kept("129,131", "129,131"))

    def test_none_before_satisfied(self):
        self.assertTrue(self.kept("-", ""))
        self.assertTrue(self.kept("-", "200"))
        self.assertTrue(self.kept("", ""))

    def test_started_on_demand_after_resume(self):
        self.assertTrue(self.kept("-", "300"))
        self.assertTrue(self.kept("129", "129,300"))

    def test_one_died(self):
        self.assertFalse(self.kept("129,131", "129"))
        self.assertFalse(self.kept("129", ""))
        self.assertFalse(self.kept("129", "1290"))


class RetryTest(unittest.TestCase):
    def run_step(self, results):
        a = argparse.Namespace(headless=True, scale=1, dry_run=False)
        r = regress.Result("t-x", "fw", "headless", True)
        calls = []

        def attempt(*x, retry):
            calls.append(retry)
            return results.pop(0)

        with (
            mock.patch.object(regress, "standby_prep", lambda *x: ("1", "2")),
            mock.patch.object(regress, "standby_attempt", lambda *x, **k: attempt(*x, **k)),
            mock.patch.object(regress, "standby_second_boot", lambda *x: ("3", "4")),
            mock.patch.object(regress, "say", lambda *x: None),
        ):
            regress.standby(FakeHost([]), a, r, "out", "rel", "t-x")
        return calls

    def test_retry_once(self):
        self.assertEqual(self.run_step(["retry", None]), [False, True])

    def test_no_retry_without_evidence(self):
        self.assertEqual(self.run_step([None]), [False])


if __name__ == "__main__":
    unittest.main()
