# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""tests/regress/lib/mediawatch.py without a VM: the lineup's codes, and the judges of the pictures
and marks the tuner checks read, saying what they read when they fail."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))
import mediawatch as mw  # noqa: E402
from beanjar.tuner import lineup  # noqa: E402

with open(lineup.default_path("atsc"), encoding="utf-8") as f:
    LU = lineup.parse("codes = true\n" + f.read(), "atsc.toml", lineup.DEFAULTS_DIR, "atsc")
CODES = mw.codes_of(lineup.public(LU))
with open(lineup.default_path("dvb"), encoding="utf-8") as f:
    DVB = mw.codes_of(
        lineup.public(
            lineup.parse("codes = true\n" + f.read(), "dvb.toml", lineup.DEFAULTS_DIR, "dvb")
        )
    )


def pictures(stream, frames, t0=100.0):
    """A picture a second, frame numbers as given."""
    return [(t0 + i, [(stream, f)]) for i, f in enumerate(frames)]


class Codes(unittest.TestCase):
    def test_of_the_lineup(self):
        self.assertEqual(CODES["streams"], ["7.1", "7.2", "14.1", "33.1", "c78.1"])
        self.assertEqual(CODES["tracks"][1], ("7.1", "eng"))
        self.assertEqual(CODES["tracks"][2], ("7.1", "spa"))
        self.assertEqual((CODES["fps"], CODES["loop"]), ("30000/1001", 10))
        self.assertEqual(CODES["size"], "704x480")
        self.assertEqual(mw.tracks_of(CODES, "7.1"), [1, 2])
        self.assertEqual(mw.first_track(CODES, "14.1"), 4)
        self.assertIsNone(mw.codes_of(lineup.public(lineup.default("atsc"))))

    def test_heard_track(self):
        # channel 1 lists deu first, then eng: an en-GB set plays eng, a de-DE one deu
        self.assertEqual(mw.tracks_of(DVB, "1"), [1, 2])
        self.assertEqual(DVB["tracks"][2], ("1", "eng"))
        self.assertEqual(mw.heard_track(DVB, "1", "en-GB"), 2)
        self.assertEqual(mw.heard_track(DVB, "1", "de-DE"), 1)
        # no track in the language, or no locale: the first
        self.assertEqual(mw.heard_track(DVB, "1", "it-IT"), 1)
        self.assertEqual(mw.heard_track(DVB, "1", None), 1)
        self.assertEqual(mw.heard_track(CODES, "7.1", "en-US"), 1)
        self.assertIsNone(mw.heard_track(DVB, "9", "en-GB"))


class Picture(unittest.TestCase):
    def test_advancing(self):
        # 30 frames a second, over the loop's end (300 frames)
        numbers, fails = mw.judge_picture(pictures("7.1", [200, 230, 260, 290, 20]), CODES, "7.1")
        self.assertEqual(fails, [])
        self.assertEqual(numbers["frames_per_s"], 30)
        self.assertEqual(numbers["shown"], {"7.1": 5})

    def test_wrong_channel(self):
        _n, fails = mw.judge_picture(pictures("14.1", [0, 30, 60]), CODES, "7.1")
        self.assertEqual(fails, ["channel 14.1 shown, 7.1 expected"])

    def test_not_the_lineups(self):
        _n, fails = mw.judge_picture(pictures("9.9", [0, 30]), CODES)
        self.assertEqual(fails, ["channel 9.9 is not the lineup's"])

    def test_frozen(self):
        _n, fails = mw.judge_picture(pictures("7.1", [10, 40, 40, 70]), CODES)
        self.assertIn("the picture froze at frame 40", fails)

    def test_slow(self):
        _n, fails = mw.judge_picture(pictures("7.1", [0, 5, 10, 15]), CODES)
        self.assertEqual(fails, ["the frames advance 5.0 a second"])

    def test_nothing_read(self):
        seen = [(100.0, []), (101.0, [])]
        _n, fails = mw.judge_picture(seen, CODES)
        self.assertEqual(fails, ["no code read in 2 pictures: not a channel of the lineup"])

    def test_some_pictures_unread(self):
        seen = pictures("7.1", [0, 30]) + [(102.0, [])] + pictures("7.1", [90], 103.0)
        numbers, fails = mw.judge_picture(seen, CODES)
        self.assertEqual((numbers["read"], numbers["pictures"], fails), (3, 4, []))

    def test_place_on_screen(self):
        # the lineup's 704x480 stretched to the whole 960x540 capture: its code at 145,124, 136
        # wide and 112 high; Live TV's 5.5 % overscan of a webOS 6 set (measured) passes
        seen = pictures("7.1", [0, 30, 60])
        places = [("7.1", (126.0, 116.0, 129.0, 0), (960, 540))] * 3
        self.assertEqual(mw.judge_picture(seen, CODES, "7.1", places)[1], [])
        # twice that, its top left kept: named
        places = [("7.1", (289.0, 248.0, 249.0, 0), (960, 540))] * 3
        self.assertEqual(
            mw.judge_picture(seen, CODES, "7.1", places)[1],
            ["shown at the wrong place or scale (expected about 145,124 size 124, saw 289,248 "
             "size 249)"],
        )  # fmt: skip


class Sound(unittest.TestCase):
    def marks(self, number, seconds, t0=50.0):
        return [(t0 + i, number, s % 10) for i, s in enumerate(seconds)]

    def test_whole(self):
        numbers, fails = mw.judge_sound(self.marks(1, range(3, 23)), CODES, 1, 20)
        self.assertEqual(fails, [])
        self.assertEqual(numbers["tracks"], {"7.1 eng": 20})

    def test_wrong_track(self):
        _n, fails = mw.judge_sound(self.marks(1, range(20)), CODES, 2, 20)
        self.assertIn("track 7.1 spa expected, 7.1 eng heard", fails)

    def test_dropout(self):
        heard = self.marks(1, list(range(0, 8)) + list(range(11, 22)))
        _n, fails = mw.judge_sound(heard, CODES, 1, 20)
        self.assertEqual(fails, ["seconds 8 to 0 of 7.1 eng not heard"])

    def test_silent(self):
        _n, fails = mw.judge_sound([], CODES, 1, 20)
        self.assertEqual(fails, ["no DTMF heard in 20 s: 7.1 eng silent, muted or not playing"])

    def test_track_of_a_window(self):
        heard = self.marks(1, range(5)) + self.marks(2, range(5), 60.0)
        self.assertEqual(dict(mw.track_of(heard, 57.0, 62.0)), {2: 3})

    # marks a run decoded: other channels' marks at its start, a mark of "track 0, second 12" among
    # them, then the stream's eng, spa after the switch and eng again: (time, track, second)
    RUN = [(0.0, 6, 9), (1.0, 6, 0), (2.0, 6, 1), (13.0, 0, 12), (17.0, 1, 6),
           (21.8, 2, 0), (22.8, 2, 1), (23.8, 2, 2),
           (31.0, 1, 4), (32.0, 1, 5), (33.0, 1, 6), (34.0, 1, 7)]  # fmt: skip

    def test_invalid_marks_are_dropped(self):
        tracks = mw.tracks_of(CODES, "7.1")
        good, bad = mw.valid_marks(self.RUN, CODES, tracks)
        self.assertEqual((len(good), bad), (8, 4))
        # a second past the loop is invalid too
        self.assertEqual(mw.valid_marks([(1.0, 1, 10)], CODES, tracks), ([], 1))

    def test_phase_with_an_invalid_mark(self):
        tracks = mw.tracks_of(CODES, "7.1")
        # eng heard once and "track 0" once: eng is all of the valid marks
        numbers, fails = mw.judge_phase(self.RUN, CODES, tracks, 1, 0.0, 20.0, "captions")
        self.assertEqual(fails, [])
        self.assertEqual(numbers, {"marks": {"7.1 eng": 1}, "invalid marks": 4})

    def test_phase_follows_the_switch(self):
        tracks = mw.tracks_of(CODES, "7.1")
        _n, fails = mw.judge_phase(self.RUN, CODES, tracks, 2, 20.0, 27.0, "second")
        self.assertEqual(fails, [])
        # a window that still holds the old track's marks: the majority decides
        mixed = [*self.RUN, (24.8, 1, 3), (25.8, 1, 4)]
        _n, fails = mw.judge_phase(mixed, CODES, tracks, 2, 21.0, 26.0, "second")
        self.assertEqual(fails, [])
        _n, fails = mw.judge_phase(mixed, CODES, tracks, 2, 24.0, 26.0, "second")
        self.assertEqual(
            fails, ["second: track 7.1 spa expected, heard 7.1 eng 2 (invalid marks: 0)"]
        )

    def test_other_valid_track_in_the_majority_fails(self):
        tracks = mw.tracks_of(CODES, "7.1")
        _n, fails = mw.judge_phase(self.RUN, CODES, tracks, 2, 30.0, 35.0, "second")
        self.assertEqual(
            fails, ["second: track 7.1 spa expected, heard 7.1 eng 4 (invalid marks: 0)"]
        )

    def test_nothing_valid_heard(self):
        tracks = mw.tracks_of(CODES, "7.1")
        _n, fails = mw.judge_phase(self.RUN, CODES, tracks, 1, 0.0, 3.0, "captions")
        self.assertEqual(fails, ["captions: nothing heard, 7.1 eng expected (invalid marks: 3)"])

    def test_wait_condition(self):
        tracks = mw.tracks_of(CODES, "7.1")
        counts, _bad = mw.phase_counts(self.RUN, CODES, tracks, 20.0, 27.0)
        self.assertTrue(mw.phase_heard(counts, 2, mw.MIN_PHASE_MARKS))
        self.assertFalse(mw.phase_heard(counts, 1))
        self.assertFalse(mw.phase_heard({}, 2))

    def test_av_offset(self):
        # frame 0 at 100.0; second 0's mark heard at 100.040: the sound 40 ms late
        seen = pictures("7.1", [0, 30, 60])
        rate = 30000 / 1001
        seen = [(100.0 + f / rate, c) for (_t, c), f in zip(seen, (0, 30, 60), strict=True)]
        heard = [(100.040 + s, 1, s) for s in range(3)]
        self.assertEqual(mw.av_offset(seen, heard, CODES, 1), 40)


if __name__ == "__main__":
    unittest.main()


class ViewerProcess(unittest.TestCase):
    def watch(self, pid):
        w = mw.Watch("vm")
        self.addCleanup(w.cleanup)
        w.pid = pid
        return w

    def test_alive_and_gone(self):
        self.assertTrue(self.watch(os.getpid()).alive())
        import subprocess

        p = subprocess.Popen(["true"])
        p.wait()
        self.assertFalse(self.watch(p.pid).alive())

    def test_check_names_an_exit(self):
        w = self.watch(os.getpid())
        w.check()
        w.exited = True
        with self.assertRaises(mw.ViewerExited):
            w.check()
