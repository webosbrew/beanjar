# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The tuner's antenna from the shell (io tuner list, map, unmap, lineup show/set/reset) on an
o22 (W22O, webOS 24, US: ATSC), and the feed: the stand-in QEMU (FAKE_TUNER) runs the host's real
feeder as the launcher does, and plays the guest's tuner on run/tuner.sock, tuning to the first
channel of each map the feeder sends and keeping what it is fed (run/tuner-rx.ts). That stream is
checked with TSDuck (tsp) and ffprobe, as a guest's demuxer would read it."""

import json
import os
import re
import subprocess

import pytest
import world as worlds
from e2e import check, need, run_dir, wait_for

O22 = (("o22", "queue"), "33.20.70-HE_DTV_W22O_AFABATPU", "webOS TV release 9.2.0-1 (queue-x)")


@pytest.fixture(scope="module")
def w(make_world):
    w = make_world("tuner")
    fw = w.add_target(*O22)
    check(w.sh(f"beanjar create tv --import --firmware {fw}"))
    check(w.sh(f"beanjar create wt --import --firmware {w.firmware}"))
    cache = os.path.join(w.repo, "build", "tuner")  # the CLI's cache: the library's repo's
    check(w.sh(f"FAKE_TUNER=atsc FAKE_TUNER_CACHE={cache} beanjar start tv"))
    return w


def channels(w):
    r = check(w.sh("beanjar io tuner list tv --json")).json()
    return {c["channel"]: c for c in r["channels"]}


def test_list(w):
    r = check(w.sh("beanjar io tuner list tv --json")).json()
    assert (r["tuner"], r["broadcast"]) == (True, "atsc"), r
    got = {c["channel"]: (c["center_hz"], c["mapped"], c["services"]) for c in r["channels"]}
    assert got == {
        "7": (177000000, False, ["7.1 BJ7", "7.2 BJ7-2"]),
        "14": (473000000, False, ["14.1 BJ14"]),
        "33": (587000000, False, ["33.1 BJ33"]),
        "C78": (549000000, False, ["78.1 BJC78"]),
    }, r
    check(w.sh("beanjar io tuner list tv"), out="ATSC lineup")
    check(w.sh("beanjar io tuner list wt"), out="no tuner of ours")
    check(w.sh("beanjar io tuner map wt 14"), 1, err="no tuner of ours")


def test_map_and_feed(w):
    need("tsp", "ffprobe")
    rx = os.path.join(run_dir(w, "tv"), "tuner-rx.ts")
    r = check(w.sh("beanjar io tuner map tv 14 --json", timeout=300)).json()
    assert [c["channel"] for c in r["channels"] if c["mapped"]] == ["14"], r
    assert wait_for(lambda: os.path.exists(rx) and os.path.getsize(rx) >= 2_000_000, 60)
    with open(os.path.join(run_dir(w, "tv"), "tuner-rx.log")) as f:
        assert f.read().split() == ["tune", "473000000", "11"]  # RF 14's centre, SYS_ATSC
    assert wait_for(lambda: channels(w)["14"].get("mapped"))
    listed = check(w.sh("beanjar io tuner list tv")).out
    assert re.search(r"tuned: 473\.000 MHz, \d+ packets sent", listed), listed
    # what the guest got, as its demuxer reads it
    report = subprocess.run(
        ["tsp", "-I", "file", rx, "-P", "analyze", "--normalized", "-O", "drop"],
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert report.returncode == 0, report.stderr
    norm = report.stdout
    assert re.search(r"^ts:.*:invalidsyncs=0:", norm, re.M), norm[:600]
    assert re.search(r"^ts:.*:transporterrors=0:", norm, re.M), norm[:600]
    assert re.search(r"^ts:.*:services=1:", norm, re.M), norm[:600]
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height",
         "-of", "json", rx],
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    streams = json.loads(probe.stdout)["streams"]
    codecs = sorted({s["codec_name"] for s in streams})
    assert codecs == ["ac3", "mpeg2video"], streams


def test_unmap(w):
    check(w.sh("beanjar io tuner map tv 7 C78", timeout=300))
    assert {rf for rf, c in channels(w).items() if c["mapped"]} == {"7", "14", "C78"}
    check(w.sh("beanjar io tuner unmap tv 7"))
    assert {rf for rf, c in channels(w).items() if c["mapped"]} == {"14", "C78"}
    check(w.sh("beanjar io tuner unmap tv all"))
    assert not any(c["mapped"] for c in channels(w).values())
    check(w.sh("beanjar io tuner map tv 99"), 1)
    check(w.sh("beanjar io tuner unmap tv"), 2)


def test_lineup(w):
    text = check(w.sh("beanjar io tuner lineup show tv")).out
    assert "BJ14" in text, text
    # the files it names beside it, as a user's copy of it has them
    captions = os.path.join(worlds.CORE, "beanjar", "tuner", "builtin-lineups", "captions-eng.scc")
    check(
        w.sh(
            f"cp {captions} . && beanjar io tuner lineup show tv | sed 's/BJ14/E2E14/' > mine.toml"
        )
    )
    r = check(w.sh("beanjar io tuner lineup set tv mine.toml --json", timeout=300)).json()
    assert r["name"] == "tv", r
    assert "E2E14" in check(w.sh("beanjar io tuner list tv")).out
    # from stdin, as `-`
    check(w.sh("sed 's/E2E14/PIPE14/' mine.toml | beanjar io tuner lineup set tv -", timeout=300))
    assert "PIPE14" in check(w.sh("beanjar io tuner lineup show tv")).out
    check(w.sh("echo 'not = [toml' | beanjar io tuner lineup set tv -"), 1)
    check(w.sh("beanjar io tuner lineup reset tv"))
    assert "BJ14" in check(w.sh("beanjar io tuner lineup show tv")).out
