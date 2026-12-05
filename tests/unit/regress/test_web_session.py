#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The web step's codecs and its single session: the --codecs option, which cases a codec
selects (and which stay SKIP where the firmware lists none), and one launch of the test app that
plays the cases one after another, each given its own go, parts of the recordings and verdict."""

import contextlib
import io
import json
import os
import re
import shlex
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))
import tvsuite  # noqa: E402
from beanjar.firmware import targets  # noqa: E402
from test_regress import FOUND, NO_HOST, W19P, regress  # noqa: E402

ALL = [c for c, *_ in tvsuite.WEB_CASES]


def parse(*argv):
    return regress.parse([NO_HOST, "--tv", "--tv-steps", "web", *argv], found=FOUND, env={})[0]


class CodecsOptionTest(unittest.TestCase):
    def test_default_is_h264_and_mp3(self):
        self.assertEqual(parse().codecs, ["h264", "mp3"])

    def test_all_is_every_codec(self):
        self.assertEqual(parse("--codecs", "all").codecs, list(tvsuite.WEB_CODECS))
        self.assertEqual(
            tvsuite.WEB_CODECS, ("h264", "hevc", "vp9", "mpeg2", "vp9-opus", "av1", "mp3")
        )

    def test_a_list_keeps_the_tables_order_once(self):
        self.assertEqual(parse("--codecs", "av1,h264,av1").codecs, ["h264", "av1"])
        self.assertEqual(parse("--codecs", "h264,hevc").codecs, ["h264", "hevc"])

    def test_wrong_values_name_the_choices(self):
        for bad in ("h265", "all,h264", "", "file.h264"):
            with self.subTest(bad):
                with self.assertRaises(regress.Usage) as e:
                    parse("--codecs", bad)
                self.assertIn("--codecs", str(e.exception))
                self.assertIn("h264, hevc, vp9, mpeg2, vp9-opus, av1, mp3", str(e.exception))

    def test_the_old_option_is_gone(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parse("--web-cases", "file.h264")

    def test_help_names_the_default(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            regress.parse([NO_HOST, "--help"], found=FOUND, env={})
        text = re.sub(r"\s+", " ", out.getvalue())
        self.assertIn("--codecs LIST", text)
        self.assertIn("or all (default: h264, mp3)", text)


class SelectionTest(unittest.TestCase):
    def selected(self, codecs, row=None):
        run, items = tvsuite.web_plan(row, "graphics")
        run, items = regress.web_selected(run, items, codecs)
        return [x[0] for x in run], [x[0] for x in items]

    def test_h264_is_the_file_and_the_mse_case(self):
        self.assertEqual(self.selected(["h264"])[0], ["file.h264", "mse.h264"])

    def test_all_is_the_current_set(self):
        self.assertEqual(self.selected(list(tvsuite.WEB_CODECS))[0], ALL)
        self.assertEqual(len(ALL), 12)

    def test_mp3_is_the_audio_element_case(self):
        self.assertEqual(self.selected(["mp3"])[0], ["file.mp3"])

    def test_a_codec_the_firmware_does_not_list_stays_skipped(self):
        row = {
            "file.hevc": dict(present=False, source="no hevc in the stack"),
            "mse.hevc": dict(present=True, source="x"),
        }
        run, skipped = self.selected(["h264", "hevc"], row)
        self.assertEqual(run, ["file.h264", "mse.h264", "mse.hevc"])
        self.assertEqual(skipped, ["web.file.hevc"])

    def test_codecs_not_asked_for_are_not_reported(self):
        row = {"file.av1": dict(present=False, source="no av1")}
        run, skipped = self.selected(["h264"], row)
        self.assertEqual(skipped, [])

    def test_every_case_has_its_codec(self):
        self.assertEqual({tvsuite.web_case_codec(c) for c in ALL}, set(tvsuite.WEB_CODECS))


class FakeHost:
    """A VM host that records its commands. The page's beacons are answered per case from the
    case's own wait command: a start line and an end line (none for the cases in stuck)."""

    host = None

    def __init__(self, stuck=()):
        self.inst = regress.Instance("fake")
        self.cmds = []
        self.stuck = set(stuck)

    def run(self, cmd, timeout, protected=False, abort=False):
        self.cmds.append(cmd)
        if "setsid" in cmd and "http-token" in cmd:
            return 0, "4242\n"
        if "stat -c %s" in cmd:
            return 0, "10 20 30 1000.25\n"
        m = re.search(r"grep -q '/(\w+)/([\w.\-]+)/\[0-9\]\*/end%20'", cmd)
        if m:
            token, case = m.groups()
            if case in self.stuck:
                return 0, ""
            pre = f"/{token}/{case}"
            return 0, (
                f'REQUEST 10.0.2.15 "GET {pre}/0/page%201920x1080 HTTP/1.1" 404 -\n'
                f'REQUEST 10.0.2.15 "GET {pre}/1/end%20ended%20top=9.9 HTTP/1.1" 404 -\n'
            )
        if "tvsuite.py media" in cmd:
            return 0, json.dumps({"video": []}) + "\n"
        return 0, ""


class SessionTest(unittest.TestCase):
    def play(self, argv=(), stuck=(), front=True, ok=True, expect=None):
        a = parse("--run", "t9", *argv)
        h = FakeHost(stuck)
        r = regress.Result("k8hp-queue", W19P)
        steps = []

        def step(h_, a_, r_, name, arg, out, save=None, until=None):
            steps.append((name, arg))
            r_.text = (
                "front=com.example.tvsuite\nTV FACTS END"
                if name == "app-launch" and front
                else "front_wait=none\nTV FACTS END"
                if name == "app-launch"
                else "crashes=\nTV FACTS END"
            )
            return 0

        judged = []

        def judge(case, path, vc, ac, exp, page, media, before):
            judged.append((case, page["lines"], before))
            return f"web.{case}", "PASS", "ok"

        state = dict(items={}, ok={tvsuite.TEST_APP: ok}, used=set())
        ctx = dict(expect=dict(web=expect or {}))
        with (
            mock.patch.object(regress, "guest_step", step),
            mock.patch.object(tvsuite, "judge_web", judge),
            mock.patch.object(  # web works: a failure fails
                tvsuite,
                "lane_states",
                return_value={
                    **dict.fromkeys(targets.CAPABILITY_KEYS, targets.UNKNOWN),
                    "media.web": targets.CapState("works"),
                },
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            regress.tv_web(h, a, r, "out", "k8hp-queue", ctx, state)
        return r, h, steps, judged

    def go_numbers(self, h):
        return [
            int(m.group(1))
            for c in h.cmds
            for m in [re.search(r"echo (\d+) > .*http-port\.go", c)]
            if m
        ]

    def test_default_run_is_one_launch_of_the_h264_and_mp3_cases(self):
        r, h, steps, judged = self.play()
        names = [s for s, _ in steps]
        self.assertEqual(names.count("app-launch"), 1)
        self.assertEqual(names.count("app-close"), 1)
        self.assertEqual(
            names, ["unmute", "app-launch", "web-log", "web-log", "web-log", "app-close"]
        )
        cases = ["file.h264", "mse.h264", "file.mp3"]
        self.assertEqual([s[1] for s in steps if s[0] == "web-log"], cases)
        params = json.loads(shlex.split(steps[1][1])[1])
        self.assertEqual(params["mode"], "web")
        self.assertEqual(params["cases"], ",".join(cases))
        self.assertNotIn("case", params)
        self.assertEqual([c for c, _, _ in judged], cases)
        self.assertEqual([i[0] for i in r.items["web"]], ["web." + c for c in cases])
        self.assertEqual(r.steps["web"], "PASS")

    def test_each_case_gets_its_go_in_order_and_its_own_cut(self):
        r, h, steps, _ = self.play(["--codecs", "h264,hevc"])
        self.assertEqual(self.go_numbers(h), [0, 1, 2, 3, 4])
        cuts = [c for c in h.cmds if "tvsuite.py slice" in c]
        self.assertEqual(len(cuts), 4)
        for case, cut in zip(["file.h264", "file.hevc", "mse.h264", "mse.hevc"], cuts):
            self.assertIn(f"web/{case}/viewer.log", cut)
        # a case's captures go to its own directory before its go, and stop at its cut
        order = [
            (i, re.search(r"web/([\w.\-]+)/shot\.ppm", c).group(1))
            for i, c in enumerate(h.cmds)
            if "shot.ppm" in c
        ]
        self.assertEqual([c for _, c in order], ["file.h264", "file.hevc", "mse.h264", "mse.hevc"])
        for (i, case), n in zip(order, [1, 2, 3, 4]):
            self.assertTrue(
                any(f"echo {n} >" in c for c in h.cmds[i + 1 : i + 3]),
                f"go {n} follows {case}'s capture switch",
            )

    def test_a_cases_audio_is_cut_from_the_time_of_its_capture_switch(self):
        # the first case's WAV is made by the viewer after the mark: its cut needs the mark's time
        # to be padded with the silence before it (k2lp's file case read the sound 1.4 to 2.3 s early)
        _, h, _, _ = self.play(["--codecs", "h264"])
        cuts = [c for c in h.cmds if "tvsuite.py slice" in c and "media.wav" in c]
        self.assertEqual(len(cuts), 2)
        for c in cuts:
            self.assertRegex(c, r"slice \S+ 20 (\S+)/media\.wav 1000\.25 \1/wav-born")
            self.assertIn("rm -f out/web/", c)  # the case's WAV watch ends at its cut
        # the WAV's making is watched from each case's mark (the file system's birth time is
        # not there on NFSv3, a ROCK Pi's run directory: k2lp's file case read -2451 ms)
        marks = [c for c in h.cmds if "stat -c %s" in c]
        self.assertEqual(len(marks), 2)
        for m in marks:
            self.assertRegex(m, r"out/web/[\w.]+/wav-born")

    def test_the_wav_watch_writes_when_the_viewer_makes_its_wav(self):
        # the shell itself: back at once (an ssh run waits for its output to close), the time the
        # WAV came, nothing when it was there at the mark, and gone at the unwatch
        import subprocess
        import tempfile
        import time

        with tempfile.TemporaryDirectory() as top:
            wav, d = os.path.join(top, "media.wav"), os.path.join(top, "case")
            os.mkdir(d)
            t0 = time.time()
            out = subprocess.run(
                ["sh", "-c", regress.wav_watch(wav, d) + "; echo marked"],
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout
            self.assertEqual(out, "marked\n")
            self.assertLess(time.time() - t0, 2)
            time.sleep(0.3)
            made = time.time()
            open(wav, "wb").close()
            for _ in range(100):
                if os.path.exists(os.path.join(d, "wav-born")):
                    break
                time.sleep(0.02)
            time.sleep(0.05)
            born = tvsuite.wav_born(os.path.join(d, "wav-born"))
            self.assertIsNotNone(born)
            self.assertLess(abs(born - made), 0.5)
            subprocess.run(["sh", "-c", regress.wav_unwatch(d)], check=True)
            self.assertFalse(os.path.exists(os.path.join(d, "wav-watch")))
            # the WAV there at the mark: no watch
            os.remove(os.path.join(d, "wav-born"))
            subprocess.run(["sh", "-c", regress.wav_watch(wav, d)], check=True, timeout=10)
            time.sleep(0.1)
            self.assertEqual(os.listdir(d), [])
            # no WAV ever: the unwatch ends the watch without a time
            os.remove(wav)
            subprocess.run(["sh", "-c", regress.wav_watch(wav, d)], check=True, timeout=10)
            subprocess.run(["sh", "-c", regress.wav_unwatch(d)], check=True)
            time.sleep(0.1)
            self.assertEqual(os.listdir(d), [])

    def test_unpadded_sound_reads_early_by_the_start_delay(self):
        # k2lp-dreadlocks, run i458-fix1's file case: its pictures' first codes at 3 s (frame 17 of
        # 25 fps) and the sound's second 0 at 0.0972 s of an unpadded WAV; the clip began about
        # 2.32 s after the capture switch, so the sound is padded by that much to be on its clock
        import sys

        sys.path.insert(
            0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "host", "core")
        )
        from beanjar import mediacode

        pics = [(3.0 + k, 17 + 25 * k) for k in range(10)]
        marks = [(0.0972 + k * 1.0, 1, k) for k in range(10)]
        self.assertEqual(mediacode.av_offset(pics, marks, 25), -2223)
        late = [(t + 2.32, n, s) for t, n, s in marks]
        self.assertLess(abs(mediacode.av_offset(pics, late, 25)), 100)

    def test_the_cases_are_ordered_as_the_table(self):
        _, _, steps, judged = self.play(["--codecs", "all"])
        self.assertEqual([c for c, _, _ in judged], ALL)
        self.assertEqual(sum(1 for s, _ in steps if s == "app-launch"), 1)

    def test_a_skipped_codec_is_neither_launched_nor_played(self):
        row = {
            "file.hevc": dict(present=False, source="the stack has no hevc"),
            "mse.hevc": dict(present=False, source="the stack has no hevc"),
        }
        r, h, steps, judged = self.play(["--codecs", "hevc"], expect=row)
        self.assertEqual([s for s, _ in steps], [])
        self.assertEqual(
            [(i[0], i[1]) for i in r.items["web"]],
            [("web.file.hevc", "SKIP"), ("web.mse.hevc", "SKIP")],
        )

    def test_a_dead_page_fails_the_rest_without_waiting_for_each(self):
        r, h, steps, judged = self.play(["--codecs", "h264"], stuck=["file.h264", "mse.h264"])
        self.assertEqual([c for c, _, _ in judged], ["file.h264"])
        fails = [i for i in r.items["web"] if i[1] == "FAIL"]
        self.assertEqual([i[0] for i in fails], ["web.mse.h264"])
        self.assertIn("logged nothing", fails[0][2])
        self.assertEqual(self.go_numbers(h), [0, 1])
        self.assertEqual([s for s, _ in steps].count("app-close"), 1)

    def test_an_app_not_in_front_fails_every_case_and_closes_once(self):
        r, h, steps, judged = self.play(["--codecs", "h264,av1"], front=False)
        self.assertEqual(judged, [])
        self.assertEqual({i[1] for i in r.items["web"]}, {"FAIL"})
        self.assertEqual(len(r.items["web"]), 4)
        self.assertEqual([s for s, _ in steps].count("app-launch"), 1)
        self.assertEqual(self.go_numbers(h), [0])

    def test_an_app_not_installed_is_not_launched(self):
        r, h, steps, judged = self.play(ok=False)
        self.assertEqual(steps, [])
        self.assertEqual({i[1] for i in r.items["web"]}, {"FAIL"})

    def test_crash_reports_are_judged_against_the_case_before(self):
        _, _, _, judged = self.play(["--codecs", "h264"])
        self.assertEqual([b for _, _, b in judged], [[], []])


class TestAppPageTest(unittest.TestCase):
    """The test app's page runs on webOS 1's old WebKit: plain ES5 and the DOM it has."""

    PAGE = os.path.join(TOP, "tests", "regress", "tvapp", "index.html")

    def script(self):
        with open(self.PAGE) as f:
            text = f.read()
        return "\n".join(re.findall(r"<script>(.*?)</script>", text, re.S))

    def test_the_script_stays_within_es5(self):
        code = "\n".join(re.sub(r"^\s*//.*$", "", ln) for ln in self.script().splitlines())
        code = re.sub(r"'(?:[^'\\\n]|\\.)*'", "''", code)  # string contents
        found = {
            "let/const": r"(?<![\w.])(?:let|const)\s+[\w{\[]",
            "arrow function": r"=>",
            "template string": r"`",
            "class": r"(?<![\w.])class\s+\w+",
            "spread": r"\.\.\.",
            "Promise/fetch/async": r"\b(?:Promise|fetch|async|await)\b",
            "newer built-ins": r"\b(?:Array\.from|Object\.assign)\b|\.includes\(",
        }
        for what, pattern in found.items():
            self.assertIsNone(re.search(pattern, code), what)

    def test_the_cases_travel_as_a_string(self):
        # webOS 1 hands a JSON array in launch parameters to the page in reverse order
        self.assertIn("typeof p.cases === 'string'", self.script())


if __name__ == "__main__":
    unittest.main()
