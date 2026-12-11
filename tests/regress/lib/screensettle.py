# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""When the screen has settled, for tests/regress/virgl/dbus-grab.py --settle: the wait before a
screenshot on what the screen does rather than a fixed sleep.

QEMU's D-Bus display sends its listener a call for every new frame (FRAMES: a scanout, or an update
of one) and none while the guest's compositor draws nothing. So the screen has settled once QUIET
seconds pass without a frame. With a command (the remote's keys, HOME), run once the listener has
the current frame, the frames that count are those after it starts: the screen has settled once the
command has ended, at least one frame came after it started (its effect) and QUIET seconds passed
since the last frame or the command's end. LIMIT bounds the whole wait; past it the state says what
was last seen: no frame at all, no frame after the command, the command still running, or a screen
still changing (an animation: a valid picture, taken as it is)."""

# the listener calls that carry a frame (not the cursor's)
FRAMES = frozenset(
    ("Scanout", "Update", "ScanoutDMABUF", "UpdateDMABUF", "ScanoutMap", "UpdateMap")
)
LEAD = 0.2  # s from the first frame to the command: the registration's own frames land first

SETTLED, WAIT = "settled", "wait"
NO_FRAME, UNCHANGED, RUNNING, MOVING = "no frame", "unchanged", "running", "moving"
# describe()'s line for UNCHANGED, which a caller may act on (press the key again)
UNCHANGED_LINE = "screen: no frame after the command"


class Settle:
    """The wait's state from its events, each at a time on one monotonic clock (seconds)."""

    def __init__(self, quiet, limit, command=False, start=0.0):
        self.quiet, self.limit, self.command, self.start = quiet, limit, command, start
        self.first = self.last = None  # the first and the last frame
        self.ran = self.ended = None  # the command's start and end
        self.after = 0  # frames since the command started (without one: all of them)

    def frame(self, now):
        if self.first is None:
            self.first = now
        self.last = now
        if not self.command or self.ran is not None:
            self.after += 1

    def due(self, now):
        """Whether the command is to start now (once, LEAD s after the first frame)."""
        return (
            self.command
            and self.ran is None
            and self.first is not None
            and now - self.first >= LEAD
        )

    def started(self, now):
        self.ran = now

    def finished(self, now):
        self.ended = now

    def state(self, now):
        """WAIT, SETTLED, or past LIMIT what was last seen (NO_FRAME, UNCHANGED, RUNNING, MOVING)."""
        over = now - self.start >= self.limit
        if self.first is None:
            return NO_FRAME if over else WAIT
        if self.command and self.ended is None:
            return RUNNING if over else WAIT
        if self.command and self.after == 0:
            return UNCHANGED if over else WAIT
        if now - max(self.last, self.ended or self.last) >= self.quiet:
            return SETTLED
        return MOVING if over else WAIT

    def describe(self, state, now):
        """The line dbus-grab.py prints for the wait's end ("screen: ...")."""
        took = now - self.start
        what = "after the command" if self.command else "since the start"
        if state == SETTLED:
            return (
                f"screen: settled in {took:.1f} s ({self.after} frames {what}, "
                f"then {self.quiet:g} s without one)"
            )
        if state == NO_FRAME:
            return f"screen: no frame in {self.limit:g} s"
        if state == UNCHANGED:
            return f"{UNCHANGED_LINE} in {self.limit:g} s"
        if state == RUNNING:
            return f"screen: the command still runs at {self.limit:g} s"
        return (
            f"screen: still changing at {self.limit:g} s ({self.after} frames {what}, the last "
            f"{now - self.last:.1f} s ago)"
        )
