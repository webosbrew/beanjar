# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The remote control end to end: `beanjar remote ...` from the shell, through the build's
beanjar-vnc (org.beanjar.Display1 on the VM's bus, and its remote socket), to the stand-in QEMU's
input (tests/fakes/fake-qemu.py on the VM's bus, FAKE_DISPLAY), whose run/input.log records each
IR record (the webos.ir port's ir.sock), key, pointer and touch event that arrives. Checked there:
the IR codes of the VM's remote's key names, the pointer's display pixels from a frame's, the
touches of a touch-screen model (the StanbyME, lm21u) and its rotation; and the same through
HOST/NAME and the remote socket over the loopback host (tests/lib/world.py: another world reached
through tests/fakes/fake-ssh)."""

import os
import shlex

import pytest
import world as worlds
from beanjar.access import remote
from e2e import check, lines, need, run_dir, wait_for

WT1H = "1280x720"
STANBYME = (
    ("lm21u", "kisscurl"),
    "03.30.10-HE_DTV_N21D_AFABJPAA",
    "webOS TV release 6.3.0-1 (kisscurl-kaslo)",
)


@pytest.fixture(scope="module")
def w(make_world, artefact):
    w = make_world("remote", vnc=artefact("vnc"))
    check(w.sh(f"beanjar create tv --import --firmware {w.firmware}"))
    check(w.sh(f"FAKE_DISPLAY={WT1H} beanjar start tv"))
    fw = w.add_target(*STANBYME)
    check(w.sh(f"beanjar create st --import --firmware {fw}"))
    check(w.sh("FAKE_DISPLAY=1920x1080 FAKE_GUEST=1 FAKE_SENSORS=accel beanjar start st"))
    return w


def received(w, vm, mark):
    """What reached vm's QEMU input after mark (a count of input.log's lines)."""
    log = os.path.join(run_dir(w, vm), "input.log")
    wait_for(lambda: len(lines(log)) > mark, 3)
    return [ln for ln in lines(log)[mark:] if not ln.startswith("Listener.")]


def mark(w, vm):
    return len(lines(os.path.join(run_dir(w, vm), "input.log")))


def test_no_front_end(w):
    check(w.sh("beanjar remote press tv HOME"), 1, err="no front end owns tv's display")
    check(w.sh("beanjar vnc start tv --port 0"))
    check(w.sh("beanjar vnc start st --port 0"))


def test_press(w):
    m = mark(w, "tv")
    r = check(w.sh("beanjar remote press tv HOME up 0x44 0xdb30 --json"))
    assert r.json()["codes"] == [0x7C, 0x40, 0x44, 0xDB30], r
    assert received(w, "tv", m) == [
        "IR.Down 0x7c", "IR.Up 0x7c", "IR.Down 0x40", "IR.Up 0x40", "IR.Down 0x44",
        "IR.Up 0x44", "IR.Down 0xdb30", "IR.Up 0xdb30",
    ]  # fmt: skip
    check(w.sh("beanjar remote press tv ENTER"), out="tv: pressed ENTER (0x44)")
    m = mark(w, "tv")
    check(w.sh("beanjar remote press tv NOPE"), 1, err="no key NOPE on the normal remote")
    check(w.sh("beanjar remote press tv SEARCH"), 1, err="the key SEARCH sends nothing")
    check(w.sh("beanjar remote press tv 0x1ff"), 1, err="is not 0 to 255 or 0xdb00 to 0xdbff")
    check(w.sh("beanjar remote press tv HOME --hold 5"), 2)
    assert received(w, "tv", m) == [], "nothing sent for a refused key"


def test_layout(w):
    layout = check(w.sh("beanjar remote layout tv --json")).json()
    keys = {k["name"]: k["code"] for k in layout["keys"]}
    assert (layout["name"], keys["HOME"], keys["ENTER"]) == ("normal", 0x7C, 0x44), keys
    check(w.sh("beanjar remote layout tv"), out="normal")


def test_pointer(w):
    m = mark(w, "tv")
    r = check(w.sh("beanjar remote click tv 640 360 --settle 0s --json")).json()
    assert (r["display_x"], r["display_y"], r["button"]) == (640, 360, "left"), r
    # a position repeated at once counts as one: how many arrive depends on timing
    got = received(w, "tv", m)
    assert [x for i, x in enumerate(got) if i == 0 or x != got[i - 1]] == [
        "Mouse.SetAbsPosition 644 360",  # the wake movement beside it
        "Mouse.SetAbsPosition 640 360",
        "Mouse.Press 0",
        "Mouse.SetAbsPosition 640 360",
        "Mouse.Release 0",
    ]
    m = mark(w, "tv")
    check(
        w.sh("beanjar remote move tv 1919 1079 --frame 1920x1080"),
        out="pointer to 1919,1079 of 1920x1080 -> 1279,719 of 1280x720",
    )
    check(w.sh("beanjar remote click tv 10 10 --button right --settle 0s"))
    got = received(w, "tv", m)
    assert got[:2] == ["Mouse.SetAbsPosition 1275 719", "Mouse.SetAbsPosition 1279 719"], got
    assert "Mouse.Press 2" in got, got  # QEMU's right button
    check(w.sh("beanjar remote click tv 1280 10"), 1, err="outside the TV picture")
    check(w.sh("beanjar remote click tv 1 2 --button side"), 2)


def test_touch(w):
    check(w.sh("beanjar remote tap tv 1 1"), 1, err="tv's model has no touch screen")
    m = mark(w, "st")
    r = check(w.sh("beanjar remote tap st 640 360 --hold 50ms --json")).json()
    assert r["display_points"] == [[960, 540]], r
    check(w.sh("beanjar remote swipe st 0 0 640 360 --steps 2 --time 100ms"))
    assert received(w, "st", m) == [
        "MultiTouch.SendEvent 0 0 960.0 540.0",  # begin, slot 0
        "MultiTouch.SendEvent 2 0 960.0 540.0",  # end
        "MultiTouch.SendEvent 0 0 0.0 0.0",
        "MultiTouch.SendEvent 1 0 480.0 270.0",  # move
        "MultiTouch.SendEvent 1 0 960.0 540.0",
        "MultiTouch.SendEvent 2 0 960.0 540.0",
    ]
    check(w.sh("beanjar remote tap st 1280 0"), 1, err="outside the TV picture")


def test_pipe(w):
    m = mark(w, "tv")
    r = check(
        w.sh(
            "printf 'down HOME\\nup HOME\\nbogus\\ndown 0x44\\ntouch begin 0 1 1\\n"
            "pointer 640 360 1 1280x720\\n' | beanjar remote pipe tv"
        )
    )
    assert r.out.splitlines() == [
        "ready",
        "error: not 'down CODE' or 'up CODE': bogus",
        "error: tv's model has no touch screen",
    ], r
    # at the end of stdin what is held is released: the key and the button
    assert received(w, "tv", m) == [
        "IR.Down 0x7c", "IR.Up 0x7c", "IR.Down 0x44", "Mouse.SetAbsPosition 640 360",
        "Mouse.Press 0", "Mouse.SetAbsPosition 640 360", "Mouse.Release 0", "IR.Up 0x44",
    ]  # fmt: skip


def test_touch_and_rotation_in_the_pipe(w):
    m = mark(w, "st")
    r = check(w.sh("printf 'touch begin 3 100 100 1280x720\\n' | beanjar remote pipe st"))
    assert r.out.splitlines() == ["ready", "rotation 0"], r
    assert received(w, "st", m) == [
        "MultiTouch.SendEvent 0 3 150.0 150.0",
        "MultiTouch.SendEvent 2 3 150.0 150.0",  # ended with the pipe
    ]
    check(w.sh("beanjar sensor set rotate st 90"), out="st: rotation 90")
    r = check(w.sh("(sleep 1) | beanjar remote pipe st"))
    assert r.out.splitlines() == ["ready", "rotation 90"], r
    check(w.sh("beanjar sensor set rotate st 0"))


def test_remote_socket(w):
    """beanjar-vnc's remote socket (host/vnc/remote.c), as the viewer and the web viewer open it."""
    path = os.path.join(run_dir(w, "st"), "remote-local.sock")
    m = mark(w, "st")
    need("socat")
    r = check(
        w.sh(
            f"(printf 'down 0x7c\\nup 0x7c\\nprobe\\ntouch begin 1 10 20\\ntouch end 1 10 20\\n'; "
            f"sleep 1) | socat - UNIX-CONNECT:{path}"
        )
    )
    assert r.out.splitlines()[:3] == [
        "ready", "rotation 0", "error: not 'down CODE' or 'up CODE': probe",
    ], r  # fmt: skip
    assert received(w, "st", m) == [
        "IR.Down 0x7c", "IR.Up 0x7c", "MultiTouch.SendEvent 0 1 10.0 20.0",
        "MultiTouch.SendEvent 2 1 10.0 20.0",
    ]  # fmt: skip


# ---------------------------------------------------------------- another host's VM


@pytest.fixture(scope="module")
def here(make_world, w):
    """A world whose host pi is the module's world w (its VMs: pi/tv, pi/st)."""
    here = make_world("here")
    worlds.link(here, w, "pi")
    return here


def test_press_on_another_host(here, w):
    m = mark(w, "tv")
    check(
        here.sh("beanjar remote press pi/tv HOME BACK"), out="tv: pressed HOME (0x7c), BACK (0x28)"
    )
    assert received(w, "tv", m) == ["IR.Down 0x7c", "IR.Up 0x7c", "IR.Down 0x28", "IR.Up 0x28"]
    calls = [c for c in here.ssh_calls() if "remote" in " ".join(c)]
    assert calls and "press" in " ".join(calls[-1]), calls
    layout = check(here.sh("beanjar remote layout pi/tv --json")).json()
    assert layout["name"] == "normal"
    m = mark(w, "tv")
    check(here.sh("beanjar remote click pi/tv 100 100 --settle 0s"))
    assert "Mouse.Press 0" in received(w, "tv", m)
    m = mark(w, "st")
    check(here.sh("beanjar remote tap pi/st 0 0 --hold 10ms"))
    assert received(w, "st", m)[0] == "MultiTouch.SendEvent 0 0 0.0 0.0"
    check(here.sh("beanjar remote press pi/nope HOME"), 1, err="no VM named nope")


def test_pipe_on_another_host(here, w):
    m = mark(w, "tv")
    r = check(here.sh("printf 'down ENTER\\nup ENTER\\n' | beanjar remote pipe pi/tv"))
    assert r.out.splitlines() == ["ready"], r
    assert received(w, "tv", m) == ["IR.Down 0x44", "IR.Up 0x44"]


def test_remote_socket_over_ssh(here, w):
    """The viewer's way to another host's VM: ssh -W to its beanjar-vnc's remote socket
    (remote.stream_argv), typed as the viewer runs it."""
    path = os.path.join(run_dir(w, "tv"), "remote-local.sock")
    argv = remote.stream_argv("ssh://pi.example", path, control=here.run)
    m = mark(w, "tv")
    r = check(here.sh(f"(printf 'down 0x7c\\nup 0x7c\\n'; sleep 1) | {shlex.join(argv)}"))
    assert r.out.splitlines() == ["ready"], r
    assert received(w, "tv", m) == ["IR.Down 0x7c", "IR.Up 0x7c"]
    assert any("-W" in c for c in here.ssh_calls())
