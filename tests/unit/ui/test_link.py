# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The status bar's link field for a VM on another host (beanjar_ui/viewer/link.py), no GTK: the
bars from the round trip, the jitter and the stalls, and the counters fed once a second."""

import os
import sys

sys.path.append(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "host", "ui")
)
from beanjar_ui.viewer import link  # noqa: E402


def test_rate():
    assert link.rate(20, 3, 0) == 3
    assert link.rate(link.GOOD_RTT_MS, 3, 0) == 2  # the limits are exclusive
    assert link.rate(20, link.GOOD_JITTER_MS, 0) == 2
    assert link.rate(20, 3, link.STALL_MS) == 2  # a stall in the window
    assert link.rate(79, 30, link.FAIR_STALL_MS) == 2
    assert link.rate(link.FAIR_RTT_MS, 3, 0) == 1
    assert link.rate(40, 3, link.FAIR_STALL_MS + 1) == 1
    assert link.rate(20, 3, 0, stalled=True) == 0
    assert link.rate(20, 3, 0, no_data=True) == 0
    assert link.rate(None, None, 0) == 0


def test_jitter():
    assert link.jitter([30]) is None
    assert link.jitter([30, 34, 30]) == 4


def counters(echoes, rtt_ms, wait=0, age=200, pipes=2, shown=0, replaced=0, late=0):
    return {
        "echoes": echoes,
        "echo_us": int(rtt_ms * 1000),
        "echo_wait_ms": wait,
        "echo_age_ms": age,
        "pipes_open": pipes,
        "shown": shown,
        "replaced": replaced,
        "late": late,
    }


def feed(meter, rtts, start=0):
    for i, ms in enumerate(rtts):
        meter.feed(start + i, counters(i + 1, ms, shown=30 * i, replaced=i // 5, late=i // 4))


def test_reading_good_then_stall():
    m = link.Link()
    assert m.reading().bars == 0
    feed(m, [20, 22, 21, 19, 20, 21, 22, 20, 21, 20, 21, 20])
    r = m.reading()
    assert r.bars == 3 and r.why == "good"
    assert 19 <= r.rtt_ms <= 22 and r.jitter_ms < 2
    assert r.fps == 30 and r.dropped == 2 and r.late == 2  # over the 10 s window
    assert "Round trip 21 ms" in link.tooltip(r, "pi") and "30 pictures/s" in link.tooltip(r, "pi")
    # the one outstanding echo waits: a stall now, no bars, then a slow answer: 1 bar for 10 s
    m.feed(12, counters(12, 20, wait=600, age=1600, shown=360))
    assert m.reading().bars == 0 and m.reading().why.startswith("stalled")
    m.feed(13, counters(13, 900, shown=390))
    assert m.reading().bars == 1 and m.reading().worst_stall_ms == 900
    for t in range(14, 25):  # 10 s later the stall is out of the window
        m.feed(t, counters(t, 20, shown=30 * t))
    assert m.reading().bars == 3


def test_reading_fair_no_data_and_ended():
    m = link.Link()
    feed(m, [50, 60, 55, 52, 58])
    assert m.reading().bars == 2
    m.feed(5, counters(5, 50, age=2500))
    assert m.reading().bars == 0 and m.reading().why.startswith("no answer")
    m.feed(6, counters(6, 50, pipes=1))
    assert m.reading().bars == 0 and m.reading().why == "a pipe ended"
