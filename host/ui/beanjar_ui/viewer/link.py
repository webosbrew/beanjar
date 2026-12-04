# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The link to a VM on another host, as the status bar's link field shows it: signal bars from the
round trip of remote pipe's echo (the core's, once a second: a line the pipe cannot do and its
"error:" answer, through the manager's ssh that carries every pipe; host/viewer/core/remote.c),
with the pictures drawn, dropped and late. Nothing here needs GTK; the pane feeds it the core's
counters once a second (pane.py) and the bar shows reading() (statusbar.py)."""

import statistics
from collections import deque, namedtuple

WINDOW_S = 10  # the seconds the rating looks back over
GOOD_RTT_MS = 30  # 3 bars: the median round trip under this,
GOOD_JITTER_MS = 10  # the jitter under this, and no stall in the window
FAIR_RTT_MS = 80  # 2 bars: the median round trip under this,
FAIR_STALL_MS = 500  # and no stall longer than this in the window
STALL_MS = 200  # an echo answered after this long (or waiting this long) is a stall
STALLED_MS = 500  # the echo outstanding this long: the link is stalled now (no bars)
NO_DATA_MS = 2000  # no answer for this long: no bars

# the core's counters (remote_counter), under the names feed() takes
COUNTERS = (
    "echoes",
    "echo_us",
    "echo_wait_ms",
    "echo_age_ms",
    "pipes_open",
    "shown",
    "replaced",
    "late",
)

# bars: 0 (none: no data, or stalled) to 3; the rest None where not measured yet
Reading = namedtuple("Reading", "bars why rtt_ms jitter_ms worst_stall_ms fps dropped late")


def rate(rtt_ms, jitter_ms, worst_stall_ms, stalled=False, no_data=False):
    """The bars for a window's median round trip, its jitter and its longest stall (0: none), all
    in ms: 0 with no data or a stalled pipe, else 3, 2 or 1 by the GOOD_ and FAIR_ limits."""
    if no_data or stalled or rtt_ms is None:
        return 0
    if rtt_ms < GOOD_RTT_MS and (jitter_ms or 0) < GOOD_JITTER_MS and worst_stall_ms < STALL_MS:
        return 3
    if rtt_ms < FAIR_RTT_MS and worst_stall_ms <= FAIR_STALL_MS:
        return 2
    return 1


def jitter(rtts):
    """The mean difference between consecutive round trips (RFC 3550's, unsmoothed); None for
    fewer than two."""
    if len(rtts) < 2:
        return None
    return sum(abs(b - a) for a, b in zip(rtts, rtts[1:])) / (len(rtts) - 1)


class Link:
    """The last WINDOW_S seconds of the core's counters, fed once a second."""

    def __init__(self):
        self.rtts = deque()  # (time, round trip ms) of each echo answered
        self.counts = deque()  # (time, shown, replaced, late)
        self.echoes = None
        self.last = {}

    def feed(self, now, counters):
        """now in seconds (monotonic); counters: {name in COUNTERS: the core's value}."""
        c = self.last = dict(counters)
        if self.echoes is not None and c["echoes"] > self.echoes:
            self.rtts.append((now, c["echo_us"] / 1000))
        self.echoes = c["echoes"]
        self.counts.append((now, c["shown"], c["replaced"], c["late"]))
        while self.rtts and self.rtts[0][0] < now - WINDOW_S:
            self.rtts.popleft()
        while len(self.counts) > 1 and self.counts[0][0] < now - WINDOW_S:
            self.counts.popleft()

    def reading(self):
        c = self.last
        if not c:
            return Reading(0, "no data yet", None, None, None, None, None, None)
        rtts = [ms for _, ms in self.rtts]
        wait = c["echo_wait_ms"]
        worst = max([ms for ms in rtts if ms >= STALL_MS] + [wait if wait >= STALL_MS else 0])
        median = statistics.median(rtts) if rtts else None
        jit = jitter(rtts)
        no_data = c["echo_age_ms"] > NO_DATA_MS or c["pipes_open"] < 2
        stalled = wait > STALLED_MS
        fps = dropped = late = None
        (t0, s0, r0, l0), (t1, s1, r1, l1) = self.counts[0], self.counts[-1]
        if t1 > t0:
            fps, dropped, late = (s1 - s0) / (t1 - t0), r1 - r0, l1 - l0
        bars = rate(median, jit, worst, stalled, no_data)
        if c["pipes_open"] < 2:
            why = "a pipe ended"
        elif stalled:
            why = f"stalled: no answer for {wait / 1000:.1f} s"
        elif no_data:
            why = f"no answer for {c['echo_age_ms'] / 1000:.1f} s"
        elif median is None:
            why = "measuring"
        else:
            why = ("", "poor", "fair", "good")[bars]
        return Reading(bars, why, median, jit, worst, fps, dropped, late)


def tooltip(r, host):
    """The link field's tooltip for Reading r."""
    lines = [f"Connection to {host}: {r.why}"]
    if r.rtt_ms is not None:
        jit = f", jitter {r.jitter_ms:.1f} ms" if r.jitter_ms is not None else ""
        lines.append(f"Round trip {r.rtt_ms:.0f} ms (median of {WINDOW_S} s){jit}")
    if r.worst_stall_ms:
        lines.append(f"Longest stall {r.worst_stall_ms:.0f} ms")
    if r.fps is not None:
        lines.append(f"{r.fps:.0f} pictures/s; {r.dropped} dropped, {r.late} late")
    return "\n".join(lines)
