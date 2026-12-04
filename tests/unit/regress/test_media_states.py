#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The media APIs' states in scripts/regress --tv: a target's media.<api> states read from its file,
a failure of an API that works failing its step, one of an unknown API a GAP that never fails the
run, and the media step's verdict and the mark the grid gives it."""

import importlib.machinery
import importlib.util
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))
import tvsuite  # noqa: E402
from beanjar.firmware import targets  # noqa: E402

loader = importlib.machinery.SourceFileLoader("regress", os.path.join(TOP, "scripts", "regress"))
regress = importlib.util.module_from_spec(importlib.util.spec_from_loader("regress", loader))
loader.exec_module(regress)

K3LP = "k3lp-dreadlocks2"


def works(target):
    return [
        k[len("media.") :]
        for k, c in tvsuite.lane_states(target).items()
        if k.startswith("media.") and c.state == "works"
    ]


def states(*apis):
    out = dict.fromkeys(targets.CAPABILITY_KEYS, targets.UNKNOWN)
    out.update({f"media.{a}": targets.CapState("works") for a in apis})
    return out


class StatesTest(unittest.TestCase):
    def test_states_are_read_from_the_target_file(self):
        self.assertEqual(works(K3LP), ["audio", "web", "smp", "ndl1", "lgnc"])
        self.assertEqual(works("lm15u-beehive"), ["audio", "web", "smp", "esplayer", "lgnc"])
        self.assertEqual(works("mtka5lr-beehive"), ["audio", "web", "smp", "lgnc"])

    def test_ndl_apis_are_the_ndl_steps(self):
        self.assertEqual(
            {a for a in targets.MEDIA_APIS if a not in ("audio", "web", "smp")},
            {api for api, _ in tvsuite.NDL_APIS},
        )


class ItemTest(unittest.TestCase):
    def test_api_of_an_item(self):
        api = tvsuite.media_api
        self.assertEqual(api("audio.webaudio"), "audio")
        self.assertEqual(api("web.file.h264"), "web")
        self.assertEqual(api("web.mse.vp9"), "web")
        self.assertEqual(api("smp.frameready"), "smp")
        self.assertEqual(api("ndl.ndl2"), "ndl2")
        self.assertEqual(api("ndl.lgnc"), "lgnc")
        for none in ("app.install", "app.remove", "ndl.direct"):
            self.assertIsNone(api(none), none)

    def items(self):
        return [
            ("app.install", "FAIL", "no"),
            ("smp.frameready", "FAIL", "no frames"),
            ("ndl.ndl2", "FAIL", "5 of 10 s"),
            ("ndl.lgnc", "PASS", "fine"),
            ("audio.native", "SKIP", "none"),
        ]

    def test_a_working_apis_failure_stays_a_failure(self):
        out = tvsuite.judge_media(self.items(), states("smp", "ndl2"))
        self.assertEqual([s for _, s, _ in out], ["FAIL", "FAIL", "FAIL", "PASS", "SKIP"])
        self.assertEqual(tvsuite.media_verdict(out), "FAIL")

    def test_an_unknown_apis_failure_is_a_gap(self):
        out = {c: (s, w) for c, s, w in tvsuite.judge_media(self.items(), states())}
        self.assertEqual(out["smp.frameready"], ("GAP", "gap (not checked yet): no frames"))
        self.assertEqual(out["ndl.ndl2"][0], "GAP")
        self.assertEqual(out["ndl.lgnc"], ("PASS", "gap (not checked yet): fine"))
        self.assertEqual(out["audio.native"], ("SKIP", "gap (not checked yet): none"))
        # an item of no API is judged as it is: an install that failed fails the step
        self.assertEqual(out["app.install"], ("FAIL", "no"))

    def test_verdict_is_a_gap_when_only_gaps_failed(self):
        out = tvsuite.judge_media(self.items()[1:], states())
        self.assertEqual(tvsuite.media_verdict(out), "GAP")
        self.assertEqual(tvsuite.media_verdict([("a", "PASS", "")]), "PASS")
        self.assertEqual(tvsuite.media_verdict([("a", "SKIP", "")]), "PASS")


class RunTest(unittest.TestCase):
    def end(self, apis, items, dry=False):
        r = regress.Result(K3LP, "fw", "graphics", True)
        said = []
        with (
            mock.patch.object(tvsuite, "lane_states", return_value=states(*apis)),
            mock.patch.object(regress, "say", said.append),
        ):
            regress.media_end(r, "ndl", items, K3LP, dry)
        return r, said

    def test_a_working_apis_failure_fails_the_run(self):
        r, said = self.end(["ndl1"], [("ndl.ndl1", "FAIL", "gaveup")])
        self.assertEqual(r.steps["ndl"], "FAIL")
        self.assertFalse(r.ok)
        self.assertEqual(said, [])
        self.assertEqual(r.gaps, [])

    def test_a_gaps_failure_passes_the_run_and_is_listed(self):
        r, said = self.end([], [("ndl.ndl1", "FAIL", "gaveup"), ("ndl.lgnc", "PASS", "ok")])
        self.assertEqual(r.steps["ndl"], "GAP")
        self.assertEqual(r.items["ndl"][0], ("ndl.ndl1", "GAP", "gap (not checked yet): gaveup"))
        self.assertEqual(len(said), 1)
        self.assertIn("GAP", said[0])
        self.assertEqual(
            [(e["capability"], e["outcome"]) for e in r.gaps],
            [("media.ndl1", "failed"), ("media.lgnc", "passed")],
        )
        self.assertIn("ndl", r.tried)
        # the step's GAP does not fail the target (the other steps are as the table's start)
        r.steps = {k: ("PASS" if v == "-" else v) for k, v in r.steps.items()}
        self.assertTrue(r.ok)

    def test_dry_run_and_grid(self):
        r, _ = self.end([], [("ndl.ndl1", "FAIL", "x")], dry=True)
        self.assertEqual(r.steps["ndl"], "dry")
        grid = regress.media_matrix(
            [K3LP], {K3LP: dict(audio="PASS", web="PASS", ndl="GAP")}, {K3LP: {"web"}}
        )
        self.assertIn(f"{K3LP} Pp-f", grid)
        self.assertIn("p a gap ran and passed (record works)", grid)


if __name__ == "__main__":
    unittest.main()
