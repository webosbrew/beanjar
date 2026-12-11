#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""tests/regress/lib/screensettle.py, the wait of dbus-grab.py --settle, on made-up frame times
(`pytest tests/unit/regress/test_screensettle.py`)."""

import os
import sys
import unittest

REGRESS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "regress")
sys.path.insert(0, os.path.join(REGRESS, "lib"))
import screensettle as ss


def run(s, frames, command_runs=None, step=0.05):
    """Drive s as dbus-grab.py's tick does, every step s from 0: frames at the given times, the
    command (when it is due) running for command_runs s. (state, time) at the end."""
    frames = sorted(frames)
    i = 0
    while True:
        t = round(i * step, 4)
        while frames and frames[0] <= t:
            s.frame(frames.pop(0))
        if s.due(t):
            s.started(t)
        if s.ran is not None and s.ended is None and t - s.ran >= (command_runs or 0):
            s.finished(t)
        st = s.state(t)
        if st != ss.WAIT:
            return st, t
        i += 1


class Settle(unittest.TestCase):
    def test_quiet_after_the_registration(self):
        # no command: the registration's frame, then nothing: settled QUIET s later
        st, t = run(ss.Settle(1.5, 8), [0.1])
        self.assertEqual(st, ss.SETTLED)
        self.assertAlmostEqual(t, 1.6, places=1)

    def test_animation_then_quiet(self):
        st, t = run(ss.Settle(1.5, 8), [0.1, 0.5, 1.0, 2.0, 3.0])
        self.assertEqual((st, t), (ss.SETTLED, 4.5))

    def test_moving_to_the_limit(self):
        s = ss.Settle(1.5, 4)
        st, t = run(s, [i / 10 for i in range(1, 100)])
        self.assertEqual((st, t), (ss.MOVING, 4.0))
        self.assertIn("still changing at 4 s", s.describe(st, t))

    def test_no_frame(self):
        s = ss.Settle(1.5, 2)
        st, t = run(s, [])
        self.assertEqual(st, ss.NO_FRAME)
        self.assertEqual(s.describe(st, t), "screen: no frame in 2 s")

    def test_command_waits_for_its_effect(self):
        # the registration's frame at 0, the command LEAD s after it (the next tick, 0.25); the
        # key's effect from 2.0 (times a binary fraction: exact)
        s = ss.Settle(1.0, 8, command=True)
        st, t = run(s, [0.0, 2.0, 2.25], command_runs=0.5, step=0.25)
        self.assertEqual((st, t), (ss.SETTLED, 3.25))
        self.assertEqual(s.ran, 0.25)
        self.assertEqual(s.after, 2)  # the registration's frame is not the command's
        self.assertTrue(s.describe(st, t).startswith("screen: settled in 3.2 s (2 frames after"))

    def test_quiet_counts_from_the_command_end(self):
        # a frame while the keys are still being pressed, none after the last: QUIET from the end
        s = ss.Settle(1.0, 8, command=True)
        st, t = run(s, [0.0, 0.5], command_runs=2.0, step=0.25)
        self.assertEqual((st, t), (ss.SETTLED, 3.25))

    def test_command_without_effect(self):
        # HOME on a set that ignores it (just resumed): the limit, saying no frame came after it
        s = ss.Settle(1.0, 5, command=True)
        st, t = run(s, [0.1], command_runs=0.5)
        self.assertEqual((st, t), (ss.UNCHANGED, 5.0))
        self.assertEqual(s.describe(st, t), "screen: no frame after the command in 5 s")

    def test_command_still_running(self):
        s = ss.Settle(1.0, 3, command=True)
        st, _ = run(s, [0.1, 0.4], command_runs=10)
        self.assertEqual(st, ss.RUNNING)

    def test_command_not_before_the_first_frame(self):
        s = ss.Settle(1.0, 5, command=True)
        self.assertFalse(s.due(1.0))
        s.frame(1.0)
        self.assertFalse(s.due(1.1))
        self.assertTrue(s.due(1.25))

    def test_frames_are_the_display_calls(self):
        self.assertIn("UpdateDMABUF", ss.FRAMES)
        self.assertNotIn("MouseSet", ss.FRAMES)
        self.assertNotIn("CursorDefine", ss.FRAMES)


if __name__ == "__main__":
    unittest.main()
