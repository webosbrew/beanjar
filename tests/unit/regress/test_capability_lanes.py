#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The capability lanes of scripts/regress --tv (tuner, soundbar, mic, capture.histogram, gles and the media
APIs) without a VM: what each state makes of a lane with and without --try-gaps, what a skipped,
working and gap lane reports, the Gaps of the summary, the environment of the hand-run checks, and
the layers each target gets."""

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
sys.path.insert(0, HERE)
import tvsuite  # noqa: E402
from beanjar.runtime import development  # noqa: E402

loader = importlib.machinery.SourceFileLoader("regress", os.path.join(TOP, "scripts", "regress"))
regress = importlib.util.module_from_spec(importlib.util.spec_from_loader("regress", loader))
loader.exec_module(regress)
_sb = importlib.machinery.SourceFileLoader(
    "run_soundbar", os.path.join(TOP, "tests", "regress", "soundbar", "run-soundbar.py")
)
sb = importlib.util.module_from_spec(importlib.util.spec_from_loader("run_soundbar", _sb))
_sb.exec_module(sb)

from beanjar.firmware import targets  # noqa: E402

C = targets.CapState
WIRED = dict(tuner=True, soundbar=["cec", "earc"], mic=True)


def states(**kw):
    """Every key unknown but those given ({"tuner_atsc": "works"} -> tuner.atsc)."""
    out = dict.fromkeys(targets.CAPABILITY_KEYS, targets.UNKNOWN)
    for k, v in kw.items():
        out[k.replace("_", ".", 1) if k.startswith(("tuner_", "soundbar_", "media_")) else k] = (
            v if isinstance(v, C) else C(v)
        )
    return out


def plan(step, st=None, wired=None, try_gaps=False, broadcast="atsc"):
    return tvsuite.lane_plan(
        step, "o22-queue", st or states(), {**WIRED, **(wired or {})}, try_gaps, broadcast
    )


class PlanTest(unittest.TestCase):
    def test_works_runs(self):
        self.assertEqual(plan("tuner", states(tuner_atsc="works"))[0], "run")
        self.assertEqual(plan("mic", states(mic="works"))[0], "run")
        mode, buses, _, keys = plan("soundbar", states(soundbar_earc="works"))
        self.assertEqual((mode, buses), ("run", ["earc"]))
        # the other bus is unknown: a gap not run, beside it
        self.assertEqual(keys["soundbar.cec"][0], "gap")

    def test_tuner_follows_the_boards_standard(self):
        st = states(tuner_atsc="works")
        self.assertEqual(plan("tuner", st, broadcast="atsc")[0], "run")
        self.assertEqual(plan("tuner", st, broadcast="dvb")[0], "gap")
        # a board that names none: the best of its standards'
        self.assertEqual(plan("tuner", st, broadcast=None)[0], "run")

    def test_unknown_is_a_gap_not_run(self):
        for step in ("tuner", "soundbar", "mic"):
            mode, buses, why, _ = plan(step)
            self.assertEqual((mode, buses or None), ("gap", None), step)
            self.assertIn("not checked yet", why)
            self.assertIn("--try-gaps runs it", why)

    def test_unimplemented_is_a_gap_with_its_reason(self):
        st = states(mic=C("unimplemented", reason="the wake word is not fed"))
        mode, _, why, _ = plan("mic", st)
        self.assertEqual(mode, "gap")
        self.assertIn("not implemented in beanjar yet: the wake word is not fed", why)
        self.assertEqual(plan("mic", st, try_gaps=True)[0], "try")

    def test_unsupported_skips_with_evidence(self):
        st = states(mic=C("unsupported", evidence="no PDM pins"))
        mode, _, why, _ = plan("mic", st, try_gaps=True)
        self.assertEqual(mode, "skip")
        self.assertIn("not supported on this model: no PDM pins", why)

    def test_unwired_skips_saying_so(self):
        mode, _, why, _ = plan("tuner", wired=dict(tuner=False), try_gaps=True)
        self.assertEqual(mode, "skip")
        self.assertIn("no tuner of ours", why)
        self.assertIn("sound bar connection", plan("soundbar", wired=dict(soundbar=[]))[2])
        self.assertIn("no microphone of ours", plan("mic", wired=dict(mic=False))[2])

    def test_try_gaps_runs_unknown(self):
        self.assertEqual(plan("tuner", try_gaps=True)[0], "try")
        mode, buses, _, keys = plan("soundbar", wired=dict(soundbar=["earc"]), try_gaps=True)
        self.assertEqual((mode, buses), ("try", ["earc"]))
        self.assertEqual(keys["soundbar.cec"][0], "skip")
        self.assertEqual(plan("mic", wired=dict(mic=False), try_gaps=True)[0], "skip")

    def test_mixed_buses(self):
        st = states(soundbar_cec="works", soundbar_earc=C("unsupported", evidence="no eARC"))
        mode, buses, _, keys = plan("soundbar", st, try_gaps=True)
        self.assertEqual((mode, buses), ("run", ["cec"]))
        self.assertEqual(keys["soundbar.earc"][0], "skip")

    def test_root_only_for_the_tuner(self):
        args = ("o22-queue",)
        self.assertTrue(tvsuite.needs_root(*args, states(tuner_atsc="works"), WIRED))
        self.assertFalse(tvsuite.needs_root(*args, states(mic="works"), WIRED))
        self.assertFalse(tvsuite.needs_root(*args, states(), WIRED))
        self.assertTrue(tvsuite.needs_root(*args, states(), WIRED, True))
        self.assertFalse(tvsuite.needs_root(*args, states(), {**WIRED, "tuner": False}, True))
        # a run of other steps only does not need it
        st = states(tuner_atsc="works")
        self.assertFalse(tvsuite.needs_root(*args, st, WIRED, steps=["gles"]))


class HistogramPlanTest(unittest.TestCase):
    ROW = {"histogram": {"present": True, "source": "s", "suite": "/usr/bin/vtCaptureTestSuite"}}
    ABSENT = {"histogram": {"present": False, "source": "stub returns 7"}}

    def test_by_state(self):
        suite, items, mode = tvsuite.histogram_plan(self.ROW, "graphics", C("works"))
        self.assertEqual((suite, items, mode), ("/usr/bin/vtCaptureTestSuite", [], "run"))
        self.assertEqual(tvsuite.histogram_plan(self.ROW, "graphics", targets.UNKNOWN)[2], "try")
        st = C("unimplemented", reason="r")
        self.assertEqual(tvsuite.histogram_plan(self.ROW, "graphics", st)[2], "try")

    def test_unsupported_skips_citing_evidence(self):
        st = C("unsupported", evidence="the stub returns 7")
        suite, items, mode = tvsuite.histogram_plan(self.ABSENT, "graphics", st)
        self.assertEqual((suite, mode, items[0][1]), (None, "skip", "SKIP"))
        self.assertIn("not supported on this model: the stub returns 7", items[0][2])

    def test_headless_not_run(self):
        self.assertEqual(
            tvsuite.histogram_plan(self.ROW, "headless", C("works")), (None, [], "not run")
        )

    def test_cross_checks(self):
        # unknown where the table says absent: a gap not run, record unsupported
        _, items, mode = tvsuite.histogram_plan(self.ABSENT, "graphics", targets.UNKNOWN)
        self.assertEqual((mode, items[0][1]), ("gap", "GAP"))
        self.assertIn("record unsupported", items[0][2])
        # works where it says absent, unsupported where it says present: FAIL
        self.assertEqual(
            tvsuite.histogram_plan(self.ABSENT, "graphics", C("works"))[1][0][1], "FAIL"
        )
        st = C("unsupported", evidence="e")
        self.assertEqual(tvsuite.histogram_plan(self.ROW, "graphics", st)[1][0][1], "FAIL")

    def test_no_suite(self):
        row = {"histogram": {"present": True, "source": "s"}}
        self.assertEqual(tvsuite.histogram_plan(row, "graphics", C("works"))[1][0][1], "FAIL")
        self.assertEqual(tvsuite.histogram_plan(row, "graphics", targets.UNKNOWN)[1][0][1], "GAP")


class JudgeTest(unittest.TestCase):
    def test_check(self):
        self.assertEqual(tvsuite.judge_check("t.a", 0, "x\nPASS: 3 channels\n")[1], "PASS")
        self.assertEqual(tvsuite.judge_check("t.a", 1, "FAIL: no channel mapped\n")[1], "FAIL")
        self.assertEqual(tvsuite.judge_check("t.a", 0, "no verdict\n")[1], "FAIL")
        self.assertEqual(tvsuite.judge_check("t.a", 0, "SKIP: no audio capture\n")[1], "SKIP")
        self.assertEqual(tvsuite.judge_check("t.a", 1, "SKIP: no audio capture\n")[1], "FAIL")
        item = tvsuite.judge_check("t.a", 124, "waiting\n")
        self.assertEqual(item[1], "FAIL")
        self.assertIn("timed out", item[2])

    def test_a_gap_lane_fails_as_a_gap(self):
        items = [("a", "PASS", "ok"), ("b", "FAIL", "bad"), ("c", "SKIP", "n/a")]
        self.assertEqual(tvsuite.judge_lane(items, "run"), items)
        tried = tvsuite.judge_lane(items, "try", targets.UNKNOWN)
        self.assertEqual([s for _, s, _ in tried], ["PASS", "GAP", "SKIP"])
        self.assertTrue(all(w.startswith("gap (not checked yet): ") for _, _, w in tried))
        self.assertEqual(tvsuite.verdict(tried), "GAP")
        st = C("unimplemented", reason="no feed")
        self.assertTrue(
            tvsuite.judge_lane(items, "try", st)[1][2].startswith(
                "gap (not implemented in beanjar yet: no feed): "
            )
        )

    def test_verdict_ranks(self):
        self.assertEqual(tvsuite.verdict([("a", "GAP", ""), ("b", "FAIL", "")]), "FAIL")
        self.assertEqual(tvsuite.verdict([("a", "GAP", ""), ("b", "PASS", "")]), "GAP")
        self.assertEqual(tvsuite.verdict([("a", "PASS", ""), ("b", "SKIP", "")]), "PASS")
        self.assertEqual(tvsuite.counts([("a", "GAP", ""), ("b", "PASS", "")]), "1/0/0/1 gap")

    def test_gles_claim(self):
        import test_gles_step as g

        ok = tvsuite.judge_gles(g.output(), g.LAUNCH, g.HOSTS, claim="3.2")
        self.assertEqual(g.verdicts(ok)["gles.claim"], "PASS")
        self.assertEqual(g.verdicts(ok)["gles.host"], "PASS")
        wrong = tvsuite.judge_gles(g.output(), g.LAUNCH, g.HOSTS, claim="3.1")
        self.assertEqual(g.verdicts(wrong)["gles.claim"], "FAIL")
        # the level expected is min(claim, host): a 3.0 claim on a 3.1 host is 3.0
        low = tvsuite.judge_gles(
            g.output(cap="3.0", level="3.0", host="V3D 7.1.10.2"), g.LAUNCH, g.HOSTS, claim="3.0"
        )
        self.assertEqual(g.verdicts(low)["gles.host"], "PASS")

    def test_gles_state_is_the_files_own(self):
        # the chip's version (target list's GLES) does not make the state works
        self.assertEqual(targets.gles(("h15", "beehive")), "3.0")
        self.assertEqual(tvsuite.lane_states("h15-beehive")["gles"].state, "unknown")
        self.assertEqual(tvsuite.lane_states("o22-queue")["gles"], C("works", version="3.2"))


class GapsTest(unittest.TestCase):
    def test_entries(self):
        st = C("unimplemented", reason="no feed")
        issues = {"o22-queue": {"mic": "https://github.com/webosbrew/beanjar-private/issues/1"}}
        e = tvsuite.gap_entry("o22-queue", "mic", st, None, issues)
        self.assertEqual(
            (e["outcome"], e["ran"], e["issue"], e["reason"]),
            ("not run", False, issues["o22-queue"]["mic"], "no feed"),
        )
        line = tvsuite.gap_line("o22-queue", e)
        self.assertIn("mic: not implemented in beanjar yet: https://", line)
        self.assertIn("not run: --try-gaps runs it", line)
        ok = tvsuite.gap_entry("o22-queue", "gles", targets.UNKNOWN, [("g", "PASS", "")])
        self.assertEqual(ok["outcome"], "passed")
        self.assertIn("passed: record works", tvsuite.gap_line("o22-queue", ok))
        self.assertIn(
            "mic: not implemented in beanjar yet: no feed",
            tvsuite.gap_line("t", dict(e, issue=None)),
        )
        bad = tvsuite.gap_entry("t", "gles", targets.UNKNOWN, [("g", "GAP", "gap (x): too low")])
        self.assertEqual((bad["outcome"], bad["why"]), ("failed", "gap (x): too low"))

    def test_media_by_state(self):
        st = states(media_audio="works")
        items = [
            ("audio.tone", "FAIL", "quiet"),
            ("web.file.h264", "FAIL", "black"),
            ("app.install", "FAIL", "x"),
        ]
        got = tvsuite.judge_media(items, st)
        self.assertEqual([s for _, s, _ in got], ["FAIL", "GAP", "FAIL"])
        self.assertEqual(list(tvsuite.media_gaps(got, st)), ["media.web"])
        # an API the firmware has not (SKIP only) ran no gap
        self.assertEqual(tvsuite.media_gaps([("smp.frameready", "SKIP", "absent")], st), {})

    def test_media_marks(self):
        steps = {"audio": "PASS", "web": "GAP", "smp": "SKIP", "ndl": "not run"}
        marks = [regress.media_mark(steps, s, {"audio"}) for s in ("audio", "web", "smp", "ndl")]
        self.assertEqual(marks, ["p", "f", "S", "-"])
        self.assertEqual(regress.media_mark({"audio": "PASS"}, "audio"), "P")
        self.assertEqual(regress.media_mark({"audio": "FAIL"}, "audio"), "F")

    def test_summary_lists_gaps_and_gap_steps_pass(self):
        r = regress.Result("o22-queue", "fw", "graphics", tv=True)
        for k in r.steps:
            r.steps[k] = "PASS"
        r.steps["mic"] = "GAP"
        r.gaps = [tvsuite.gap_entry("o22-queue", "mic", targets.UNKNOWN)]
        self.assertTrue(r.ok)
        text = regress.table([r], "graphics", tv=True)
        self.assertIn("Gaps (capabilities not working yet", text)
        self.assertIn("o22-queue mic: not checked yet; not run: --try-gaps runs it", text)


class CheckEnvironmentTest(unittest.TestCase):
    def test_library_only_in_the_checks_environment(self):
        cmd = tvsuite.check_command("tests/regress/tuner/run-scan.py", ["--timeout", 9], limit=30)
        self.assertIn('BEANJAR_LIBRARY="${IV%% *}"', cmd)
        self.assertIn('BEANJAR="$PWD/tests/regress/beanjar"', cmd)
        self.assertIn(
            'timeout -k 10 30 python3 tests/regress/tuner/run-scan.py "${IV#* }" --timeout 9', cmd
        )
        # the variable is set on the check's command, after the && of the lookup
        self.assertNotIn("export BEANJAR_LIBRARY", cmd)
        self.assertNotIn("BEANJAR_LIBRARY", " ".join(regress.PASSTHROUGH))
        self.assertNotIn(
            "BEANJAR_LIBRARY",
            regress.start_env(
                argparse.Namespace(
                    vm_env={"LAYERS": "normal,gl"}, tv=False, tv_steps=[], try_gaps=False
                ),
                "fw",
            ),
        )

    def test_instance_says_locations(self):
        env = {k: v for k, v in os.environ.items() if k != "BEANJAR_LIBRARY"}
        env["INSTANCE"] = "k8hp-ombre"
        out = subprocess.run(
            [sys.executable, os.path.join(TOP, "tests", "regress", "instance.py")],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        library, directory = development.locations(env)
        self.assertEqual(out, [library, os.path.basename(directory)])

    def test_instance_makes_the_vm_findable(self):
        """RUN_DIR (the instance's) becomes a link to the VM's own run/, a real directory (beanjar
        reads no VM file through a link), and LAYERS and DISPLAY_BACKEND go into its vm.toml (the
        VM's file is made once; each start takes them from the environment)."""
        import tempfile

        from beanjar.vm import config as vm_config

        with tempfile.TemporaryDirectory() as base:
            env = dict(os.environ, BEANJAR_LIBRARY=base, INSTANCE="lanes-test")
            env.pop("RUN_DIR", None)
            env.pop("AUDIO", None)
            library, directory = development.locations(env)
            os.makedirs(directory)
            toml = os.path.join(directory, "vm.toml")
            vm_config.write(
                toml,
                dict(
                    fw="/x",
                    smp=4,
                    link="nat",
                    mode="direct",
                    display="none",
                    audio="none",
                    layers=["normal", "headless"],
                ),
            )
            run_dir = os.path.join(base, "instances", "lanes-test")
            os.makedirs(run_dir)
            with open(os.path.join(run_dir, "old.log"), "w") as f:
                f.write("an earlier run's\n")
            # the earlier layout: the VM's run/ a link to the instance, its own set aside
            run = os.path.join(directory, "run")
            os.makedirs(run + ".orig")
            os.symlink(run_dir, run)
            env.update(RUN_DIR=run_dir, LAYERS="normal,gl,rootssh", DISPLAY_BACKEND="dbus")
            for _ in range(2):  # the runner's before the start, then each check's
                out = subprocess.run(
                    [sys.executable, os.path.join(TOP, "tests", "regress", "instance.py")],
                    env=env,
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout.split()
                self.assertEqual(out, [library, os.path.basename(directory)])
                self.assertFalse(os.path.islink(run))
                self.assertTrue(os.path.isdir(run))
                self.assertTrue(os.path.islink(run_dir))
                self.assertEqual(os.path.realpath(run_dir), os.path.realpath(run))
            self.assertFalse(os.path.exists(run + ".orig"))  # back as run/
            self.assertTrue(os.path.isfile(os.path.join(run_dir + ".orig", "old.log")))
            self.assertEqual(vm_config.read(toml)["layers"], ["normal", "gl", "rootssh"])
            # the display the instance started with: screenshot refuses a vm.toml without dbus
            self.assertEqual(vm_config.read(toml)["display"], "dbus")
            self.assertEqual(vm_config.read(toml)["audio"], "dbus")  # the launcher's default
            # a headless lane after a graphics one: the graphics run's audio=dbus does not stay
            # beside display=none (vm.toml refuses that pair, and the start failed on it)
            env.update(LAYERS="normal,headless", DISPLAY_BACKEND="none")
            subprocess.run(
                [sys.executable, os.path.join(TOP, "tests", "regress", "instance.py")],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            cfg = vm_config.read(toml)
            self.assertEqual((cfg["display"], cfg["audio"]), ("none", "none"))
            self.assertIn(
                "LAYERS=normal,gl,rootssh DISPLAY_BACKEND=dbus python3 tests/regress/instance.py",
                tvsuite.check_command("x.py", layers="normal,gl,rootssh", display="dbus"),
            )

    def test_wrapper_runs_this_checkout(self):
        r = subprocess.run(
            [os.path.join(TOP, "tests", "regress", "beanjar"), "target", "show", "h13-afro"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("name: h13-afro", r.stdout)


class LayersTest(unittest.TestCase):
    def args(self, **kw):
        return argparse.Namespace(
            **{
                "vm_env": {"LAYERS": "normal,gl,devmode"},
                "tv": True,
                "tv_steps": ["tuner", "gles"],
                "try_gaps": False,
                **kw,
            }
        )

    def facts(self, st, wired=WIRED):
        return mock.patch.object(regress, "lane_facts", return_value=(st, wired))

    def test_rootssh_where_a_tuner_works_only(self):
        with self.facts(states(tuner_atsc="works")):
            self.assertEqual(
                regress.target_layers(self.args(), "k7lp-kisscurl"), "normal,gl,devmode,rootssh"
            )
        with self.facts(states(mic="works", soundbar_cec="works")):
            self.assertEqual(regress.target_layers(self.args(), "o22-queue"), "normal,gl,devmode")
        with self.facts(states()):
            self.assertEqual(regress.target_layers(self.args(), "h13-afro"), "normal,gl,devmode")
            tried = self.args(try_gaps=True)
            self.assertEqual(regress.target_layers(tried, "h13-afro"), "normal,gl,devmode,rootssh")

    def test_rootssh_kept_once(self):
        a = self.args(vm_env={"LAYERS": "normal,gl,rootssh"})
        with self.facts(states(tuner_atsc="works")):
            self.assertEqual(regress.target_layers(a, "k7lp-kisscurl"), "normal,gl,rootssh")

    def test_try_gaps_presents_only_unimplemented(self):
        """--try-gaps: TRY_CAPABILITIES names the unimplemented presentable keys of the run's lanes,
        nothing for unknown (presented anyway) or without the option."""
        q = ("o22", "queue")
        caps = dict(targets.TARGETS[q].capabilities)
        caps["mic"] = C("unimplemented", reason="r")
        caps["soundbar.cec"] = C("unimplemented", reason="r")
        tv_steps = ["tuner", "soundbar", "mic"]
        with mock.patch.dict(targets.TARGETS, {q: targets.TARGETS[q]._replace(capabilities=caps)}):
            self.assertEqual(
                regress.tried_capabilities(
                    self.args(try_gaps=True, tv_steps=tv_steps), "o22-queue"
                ),
                ["soundbar.cec", "mic"],
            )
            self.assertEqual(
                regress.tried_capabilities(self.args(tv_steps=tv_steps), "o22-queue"), []
            )
            only_mic = self.args(try_gaps=True, tv_steps=["mic"])
            self.assertEqual(regress.tried_capabilities(only_mic, "o22-queue"), ["mic"])
            env = regress.start_env(
                self.args(try_gaps=True, tv_steps=tv_steps), "fw", target="o22-queue"
            )
            self.assertEqual(env["TRY_CAPABILITIES"], "soundbar.cec,mic")
        self.assertIn("TRY_CAPABILITIES", regress.LAUNCHER_DEFAULTED)
        env = regress.start_env(self.args(), "fw", target="o22-queue")
        self.assertEqual(env["TRY_CAPABILITIES"], "")

    def test_try_gaps_takes_the_runs_broadcast(self):
        """--broadcast arib on a target whose own board is ARIB (not in broadcast_of): the tuner's
        state is tuner.arib's, not the chip's default board's."""
        q = targets.by_name("o22n3-queue")
        self.assertEqual(targets.default_broadcast(q), "atsc")
        caps = dict(targets.TARGETS[q].capabilities)
        caps["tuner.arib"] = C("unimplemented", reason="r")
        tried = self.args(try_gaps=True, tv_steps=["tuner"], broadcast="arib", broadcast_of={})
        with mock.patch.dict(targets.TARGETS, {q: targets.TARGETS[q]._replace(capabilities=caps)}):
            self.assertEqual(regress.tried_capabilities(tried, "o22n3-queue"), ["tuner"])
            self.assertEqual(
                regress.tried_capabilities(self.args(try_gaps=True), "o22n3-queue"), []
            )

    def test_start_env_gets_the_targets_layers(self):
        with self.facts(states(tuner_atsc="works")):
            env = regress.start_env(self.args(), "fw", target="k7lp-kisscurl")
        self.assertEqual(env["LAYERS"], "normal,gl,devmode,rootssh")


class SoundbarCheckTest(unittest.TestCase):
    def test_activation_reads_arccontroller_first(self):
        tv = {"arccontroller": {"arcActivation": "eARC"}, "arcActivation": False}
        self.assertEqual(sb.activation({"tv": tv}), "eARC")
        self.assertEqual(sb.activation({"tv": {"arcActivation": True}}), "ARC")
        self.assertEqual(sb.activation({"tv": {"arcActivation": False}}), "None")
        self.assertIsNone(sb.activation({"tv": None}))
        # arcSADs stays after a detach and is not the activation
        self.assertEqual(
            sb.activation({"tv": {"arcActivation": False, "arcSADs": "150750550700"}}), "None"
        )

    def test_settings_keep_their_form(self):
        self.assertIs(sb.same_form(True, "on"), True)
        self.assertEqual(sb.same_form("false", "on"), "true")
        self.assertEqual(sb.same_form("off", "on"), "on")
        self.assertEqual(sb.same_form("tv_speaker", "external_arc"), "external_arc")


if __name__ == "__main__":
    unittest.main()
