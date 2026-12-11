# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What the tuner checks (tests/regress/tuner/run-scan.py, run-tune.py) expect a set to store of the
lineup in effect on a VM, and how they name what it stored: a channel as the set numbers it, with C
before a cable one's (ATSC 7.1 and C78.1, ARIB 011, DVB its logical channel number: 1, C10)."""

import os
import sys

TOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
from beanjar.tuner import arib, band, dvb, mux  # noqa: E402

# a channelId starts with its source type: 1 digital terrestrial, 3 digital cable
SOURCE_AIR, SOURCE_CABLE = "1", "3"


def label(number, cable):
    """A found or expected channel's name: its number as the set gives it, C before a cable one."""
    return ("C" if cable else "") + number


def expected(channels, now, lineup):
    """{"major.minor": current title} of the lineup's services on the mapped channels (lineup: the
    values of beanjar io tuner lineup show NAME --json), "C78.1" on cable; for ARIB {"NNN": title},
    the three-digit number a Japanese set gives a service (remote control key times ten plus the
    service's number within the TS); for DVB the logical channel number ("C10" on cable). The
    channels of a stream of the user's are not the lineup's: not expected."""
    out = {}
    for rf in lineup["rf"]:
        if rf["rf"] not in channels:
            continue
        cable = band.parse(rf["rf"])[0]
        for s in rf["services"]:
            if lineup["broadcast"] == "arib":
                number = rf["remote_key"] * 10 + (s["service_id"] & 7) + 1
                out[f"{number:03d}"] = arib.events(s, now)[0][2]
            elif lineup["broadcast"] == "dvb":
                on_air = dvb.present_following(s, now, lineup["timezone"])
                out[label(str(s["lcn"]), cable)] = on_air[0][2] if on_air else None
            else:
                on_air = mux.events(s, now, now + 1, lineup["timezone"])
                out[label(f"{s['major']}.{s['minor']}", cable)] = on_air[0][2] if on_air else None
    return out


def stored(channel_list):
    """{name: channelId} of the digital terrestrial and cable entries of an iepg/getChannelList
    answer's channelList (a Japanese set's satellite presets are left out)."""
    out = {}
    for ch in channel_list:
        cid = str(ch.get("channelId", ""))
        source = cid.split("_")[0]
        if source not in (SOURCE_AIR, SOURCE_CABLE):
            continue
        number = str(ch.get("channelNumber", "")).replace("-", ".")
        out[label(number, source == SOURCE_CABLE)] = cid
    return out
