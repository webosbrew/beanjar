# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Per-step wall-clock timing of a regress run (scripts/regress).

A Timeline records the steps of one target's lane, or the phases of the run as a whole: each with
its start and end (UTC, ISO 8601, millisecond precision) and its seconds (measured on the monotonic
clock, so a clock step does not bend it). A step inside another (the installs inside the suite's
first step, say) is recorded with depth 1 and counts toward its parent, not toward the total's
coverage; whatever no top-level step covers shows as the remainder."""

import contextlib
import datetime
import threading
import time


def stamp(t=None):
    """UTC ISO 8601 with milliseconds: 2026-12-01T10:15:30.123Z."""
    d = datetime.datetime.fromtimestamp(time.time() if t is None else t, datetime.timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


class Timeline:
    def __init__(self):
        self.entries = []  # [(seq, {step, start, end, seconds, depth})]: seq is the start's order
        self.seq = 0
        self.lock = threading.Lock()
        self.local = threading.local()  # each thread's own nesting depth

    @contextlib.contextmanager
    def step(self, name, depth=None):
        """Time the block as step `name`, however it ends (an exception included). depth: the
        step's, where it is not the one the nesting says (a step in another thread, overlapping)."""
        outer = getattr(self.local, "depth", 0)
        depth = outer if depth is None else depth
        self.local.depth = depth + 1
        seq = self.next()
        began, wall = time.monotonic(), time.time()
        try:
            yield
        finally:
            self.local.depth = outer
            took = time.monotonic() - began
            self.add(name, wall, wall + took, depth, took, seq)

    def next(self):
        with self.lock:
            self.seq += 1
            return self.seq

    def add(self, name, start, end, depth=0, seconds=None, seq=None):
        """Record a step that ran from start to end (epoch seconds)."""
        seq = self.next() if seq is None else seq
        entry = dict(
            step=name,
            start=stamp(start),
            end=stamp(end),
            seconds=round(end - start if seconds is None else seconds, 3),
            depth=depth,
        )
        with self.lock:
            self.entries.append((seq, entry))
        return entry

    def ordered(self):
        """The entries in the order they started (a nested one after its parent)."""
        with self.lock:
            return [e for _, e in sorted(self.entries, key=lambda p: p[0])]

    def covered(self):
        """Seconds the top-level steps took together."""
        with self.lock:
            return sum(e["seconds"] for _, e in self.entries if e["depth"] == 0)

    def remainder(self, total):
        """Seconds of total that no top-level step covers (never below zero)."""
        return max(0.0, total - self.covered())

    def json(self, total=None):
        """The entries for summary.json: {steps: [...], remainder_seconds}."""
        out = dict(steps=self.ordered())
        if total is not None:
            out["remainder_seconds"] = round(self.remainder(total), 3)
        return out

    def lines(self, total=None, indent="  "):
        """The table: step and seconds, nested steps indented, then the remainder and the total."""
        rows = [(("  " * e["depth"]) + e["step"], e["seconds"]) for e in self.ordered()]
        if total is not None:
            rows.append(("(remainder)", self.remainder(total)))
            rows.append(("total", total))
        if not rows:
            return []
        w = max(len(name) for name, _ in rows)
        return [f"{indent}{name.ljust(w)}  {sec:7.1f} s" for name, sec in rows]
