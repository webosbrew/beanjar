#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The shot's waits: tests/regress/lib/screensettle.py, the wait of dbus-grab.py --settle, on
made-up frame times, and guest.sh's home-idle step on mocked compositor answers
(`pytest tests/unit/regress/test_screensettle.py`)."""

import os
import subprocess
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
            s.change(frames.pop(0))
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
        self.assertTrue(s.describe(st, t).startswith("screen: settled in 3.2 s (2 changes after"))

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
        self.assertEqual(s.describe(st, t), "screen: no change after the command in 5 s")

    def test_command_still_running(self):
        s = ss.Settle(1.0, 3, command=True)
        st, _ = run(s, [0.1, 0.4], command_runs=10)
        self.assertEqual(st, ss.RUNNING)

    def test_command_not_before_the_first_frame(self):
        s = ss.Settle(1.0, 5, command=True)
        self.assertFalse(s.due(1.0))
        s.change(1.0)
        self.assertFalse(s.due(1.1))
        self.assertTrue(s.due(1.25))

    def test_frames_are_the_display_calls(self):
        self.assertIn("UpdateDMABUF", ss.FRAMES)
        self.assertNotIn("MouseSet", ss.FRAMES)
        self.assertNotIn("CursorDefine", ss.FRAMES)


class Picture(unittest.TestCase):
    """Looks at the picture: the same picture drawn again (an app's render loop) is no change."""

    def test_render_loop_settles(self):
        # the test app draws its pattern again on every frame: looks every 0.25 s see one digest
        s = ss.Settle(1.0, 11)
        p = ss.Picture(s)
        t = 0.0
        while s.state(t) == ss.WAIT:
            p.look(t, b"pattern" if t >= 0.5 else b"launching")
            t += 0.25
        self.assertEqual((s.state(t), t), (ss.SETTLED, 1.5))
        self.assertEqual(s.after, 2)  # the first look and the pattern's

    def test_key_effect_then_render_loop(self):
        s = ss.Settle(1.0, 11, command=True)
        p = ss.Picture(s)
        p.look(0.0, b"home")  # the first picture: no change of the command's
        s.started(0.25)
        s.finished(0.75)
        for t, d in ((0.5, b"home"), (1.0, b"menu"), (1.25, b"menu"), (1.5, b"menu")):
            p.look(t, d)
        self.assertEqual((s.after, s.last), (1, 1.0))
        self.assertEqual(s.state(1.75), ss.WAIT)
        self.assertEqual(s.state(2.0), ss.SETTLED)


# the compositor mocked for guest.sh's home_shown: wt's 5th argument is the URL; each sleep a second
HOME_MOCK = r"""scale=1; t=100
up() { echo $t.00; }
sleep() { t=$((t + 1)); }
wt() { case $5 in *getCurrentState) echo "$STATE" ;; *) echo "$FG" ;; esac; }
"""


class HomeIdle(unittest.TestCase):
    """guest.sh's home-idle step (before the shot's HOME), with the compositor's answers mocked."""

    def home_idle(self, state, fg, limit=60):
        body = subprocess.run(
            [
                "sed",
                "-n",
                "/^home_shown() {/,/^}/p;/^home_idle() {/,/^}/p",
                os.path.join(REGRESS, "guest.sh"),
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        r = subprocess.run(
            ["sh", "-c", f"{HOME_MOCK}{body}\nhome_idle {limit}"],
            capture_output=True,
            text=True,
            env=dict(os.environ, STATE=state, FG=fg),
        )
        return r.stdout.strip()

    def test_nothing_shown(self):
        out = self.home_idle('{"currentState":"none"}', '{"foregroundAppInfo":[]}')
        self.assertEqual(out, "HOMEIDLE 100.00 none")

    def test_home_window_stays_no_wait(self):
        # webOS 4.5's fullhome: a window of type HOME, which stays: HOMESHOWN at the first look
        out = self.home_idle(
            '{"currentState":"none"}',
            '{"foregroundAppInfo":[{"appId":"com.webos.app.fullhome",'
            '"windowType":"_WEBOS_WINDOW_TYPE_HOME"}]}',
        )
        self.assertEqual(out, "HOMESHOWN 100.00 home-window")

    def test_home_state_waited_for(self):
        # a Home the compositor reports by its state (webOS 3.5's Home Auto Launch) is waited
        # for, SECONDS at most
        out = self.home_idle('{"currentState":"home"}', "{}", limit=5)
        self.assertEqual(out, "HOMESHOWN 105.00 home")


if __name__ == "__main__":
    unittest.main()
