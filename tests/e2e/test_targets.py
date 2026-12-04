# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""target list and target show from the shell: the firmware targets of guest/targets, each with
boot state, the state of each capability and its boards. They need no VM and no library."""

import pytest
from e2e import check

STATES = {"works", "unimplemented", "unsupported", "unknown"}
KEYS = [
    "tuner.dvb", "tuner.atsc", "tuner.arib", "soundbar.cec", "soundbar.earc", "mic", "gles",
    "capture.screen", "capture.vt", "capture.histogram", "media.audio", "media.web", "media.smp", "media.ndl1", "media.ndl2",
    "media.esplayer", "media.lgnc",
]  # fmt: skip


@pytest.fixture(scope="module")
def w(make_world):
    return make_world("targets")


def test_list(w):
    rows = check(w.sh("beanjar target list --json")).json()
    assert rows and rows == sorted(rows, key=lambda r: r["name"])
    for r in rows:
        assert r["name"] == f"{r['chip']}-{r['release']}", r
        assert isinstance(r["tested"], bool) and isinstance(r["bring_up"], bool), r
        assert r["boot"] in ("never", "bring-up", "passes"), r
        assert list(r["capabilities"]) == KEYS, r
        assert {c["state"] for c in r["capabilities"].values()} <= STATES, r
        assert r["boards"] and all("presents" in b for b in r["boards"]), r
    everything = check(w.sh("beanjar target list --include-non-webos --json")).json()
    assert {r["name"] for r in rows} < {r["name"] for r in everything}
    text = check(w.sh("beanjar target list")).out
    lines = text.splitlines()
    assert lines[0].split() == [
        "NAME", "BOOT", "TUNER", "CEC", "EARC", "MIC", "GLES", "MEDIA", "CAPTURE",
    ]  # fmt: skip
    # the rows, a blank line, the legend in words
    assert len(lines) == len(rows) + 3 and lines[-2] == ""
    assert "?: not checked yet" in lines[-1] and "-: not supported on this model" in lines[-1]


def test_show(w):
    d = check(w.sh("beanjar target show o22-queue --json")).json()
    assert d["name"] == "o22-queue" and d["models"], d
    assert d["capabilities"]["gles"] == {"state": "works", "version": "3.2"}, d
    assert d["capabilities"]["tuner.dvb"] == {"state": "unknown"}, d
    assert "OLED55C2PUA" in [b["model"] for b in d["boards"]], d
    out = check(w.sh("beanjar target show o22-ombre")).out
    assert "name: o22-ombre" in out and "capture.histogram: not supported on this model: " in out, (
        out
    )
    assert "mic: not checked yet" in out and "boards:" in out, out


def test_unknown_target(w):
    check(w.sh("beanjar target show nope"), 1, err="no target named nope")
    r = check(w.sh("beanjar target show nope --json"), 1)
    assert r.out == "" and "no target named nope" in r.error()["error"], r
