# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What reaches a running guest from the shell, against the stand-in QEMU's guest end (FAKE_GUEST:
tests/lib/guestend.py, a guest root whose files the commands' lines read and write, in a real
/bin/sh): the sensors and the screensaver over the serial console, `beanjar shell` through the
real shell relay, the sound bar and the TV's audio (status show) over it, the host-side logs
(log show), and the mode=mitm inspector's tool (mitm, against a stand-in mitmweb, FAKE_MITM). The
sound bar's audio formats, as the guest's lgemu gets them, are read back with edid-decode."""

import json
import os
import shutil
import subprocess

import pytest
from e2e import check, need, run_dir

STANBYME = (
    ("lm21u", "kisscurl"),
    "03.30.10-HE_DTV_N21D_AFABJPAA",
    "webOS TV release 6.3.0-1 (kisscurl-kaslo)",
)
PARAMS = "guest-root/sys/module/lgemu/parameters"


@pytest.fixture(scope="module")
def w(make_world):
    w = make_world("guest")
    fw = w.add_target(*STANBYME)
    check(w.sh(f"beanjar create st --import --firmware {fw}"))
    check(w.sh("FAKE_GUEST=1 FAKE_SENSORS=light,tof,accel beanjar start st"))
    check(w.sh(f"beanjar create tv --import --firmware {w.firmware}"))
    check(w.sh("FAKE_MITM=1 beanjar start tv"))
    return w


def param(w, name):
    with open(os.path.join(run_dir(w, "st"), PARAMS, name)) as f:
        return f.read().strip()


def test_sensors(w):
    assert check(w.sh("beanjar sensor show light st --json")).json() == {
        "name": "st", "sensor": True, "light": [0, 0],
    }  # fmt: skip
    check(w.sh("beanjar sensor set light st 100 200"), out="st: light 100,200")
    assert param(w, "light") == "100,200"
    check(w.sh("beanjar sensor set light st 300"))
    assert check(w.sh("beanjar sensor show light st --json")).json()["light"] == [300, 300]
    check(w.sh("beanjar sensor set presence st 800"), out="someone")
    assert param(w, "presence") == "800"
    assert check(w.sh("beanjar sensor show presence st --json")).json()["presence"] == 800
    check(w.sh("beanjar sensor set presence st absent"))
    assert param(w, "presence") == "0"
    check(w.sh("beanjar sensor set presence st 99999"), 2)
    r = check(w.sh("beanjar sensor set temperature st 61 --json")).json()
    assert (r["thermalinfo"], r["soc_temperature"]) == (True, 61), r
    assert param(w, "soc_temp") == "61"
    check(w.sh("beanjar sensor show temperature st"), out="61")
    check(w.sh("beanjar sensor set temperature st hot"), 2)
    # rotation: the sensor's gravity vector, and what the guest reports back (run/rotation)
    check(w.sh("beanjar sensor set rotate st 270"), out="st: rotation 270")
    assert param(w, "accel_mg") == "-1000,0,0"
    with open(os.path.join(run_dir(w, "st"), "rotation")) as f:
        assert f.read().splitlines()[-1] == "rotation=270"
    assert check(w.sh("beanjar sensor show rotate st --json")).json()["rotation"] == 270
    check(w.sh("beanjar sensor set rotate st 45"), 2)
    check(w.sh("beanjar sensor set rotate st 0"))
    # a set without the sensor (tv: no light sensor in its lgemu, the WT1H is no StanbyME)
    check(w.sh("beanjar sensor set rotate tv 90"), 1)


def test_screensaver(w):
    check(w.sh("beanjar screensaver start st"), out="st: screensaver started")
    with open(os.path.join(run_dir(w, "st"), "guest-root", "luna.json")) as f:
        assert json.load(f)["saver"] is True
    r = check(w.sh("beanjar screensaver start st --json")).json()
    assert (r["action"], r["changed"]) == ("start", False), r  # already on
    r = check(w.sh("beanjar screensaver stop st --timeout 10s --json")).json()
    assert (r["action"], r["changed"], r["screensaver_windows"]) == ("stop", True, []), r
    check(w.sh("beanjar screensaver stop st --timeout 1s"), 2, err="5 to 300 seconds")
    check(w.sh("beanjar screensaver start nope"), 1, err="no VM named nope")


def test_shell(w):
    check(w.sh("beanjar shell st -- echo hello"), out="hello\n")
    r = check(w.sh("printf 'line one\\nline two\\n' | beanjar shell st -- cat"))
    assert r.out == "line one\nline two\n", r
    r = w.sh("beanjar shell st -- sh -c 'echo out; echo err >&2; exit 3'")
    assert (r.rc, r.out, r.err) == (3, "out\n", "err\n"), r
    # the words after NAME are the command's, --json too
    check(w.sh("beanjar shell st echo --json"), out="--json\n")
    check(w.sh("beanjar shell st -- cat /sys/module/lgemu/parameters/i2c_dev"), out="light,tof")
    check(w.sh("beanjar shell tv -- true"), 1, err="no shell relay")


def sads_edid(sads_hex):
    """An EDID (a base block and a CTA-861 extension) whose audio data block holds the short audio
    descriptors sads_hex: what a sound bar's EDID says it decodes, for edid-decode to read."""
    base = bytearray(128)
    base[0:8] = bytes.fromhex("00ffffffffffff00")
    base[8:10] = bytes.fromhex("1e6d")  # GSM
    base[18:20] = bytes([1, 3])  # EDID 1.3
    base[126] = 1  # one extension
    base[127] = (-sum(base[:127])) & 0xFF
    sads = bytes.fromhex(sads_hex)
    block = bytes([0x20 | len(sads)]) + sads  # tag 1: audio
    ext = bytearray(128)
    ext[0:4] = bytes([0x02, 0x03, 4 + len(block), 0x40])  # CTA-861, revision 3, basic audio
    ext[4 : 4 + len(block)] = block
    ext[127] = (-sum(ext[:127])) & 0xFF
    return bytes(base + ext)


def test_soundbar(w, tmp_path):
    shown = check(w.sh("beanjar io soundbar show st --json")).json()
    assert (shown["cec"], shown["attached"], shown["arc_port"]) == (True, False, 2), shown
    r = check(w.sh("beanjar io soundbar attach st --formats lpcm,ac3,eac3,dts --json")).json()
    assert (r["attached"], r["link"], r["port"]) == (True, "arc", 2), r
    assert r["formats"] == ["lpcm", "ac3", "eac3", "dts"], r
    port, sads = param(w, "soundbar").split(",")
    assert port == "2"
    check(w.sh("beanjar io soundbar attach st"), 1)  # one bar
    status = check(w.sh("beanjar io soundbar show st --json")).json()["status"]
    assert status["system_audio"] in (1, True), status
    if shutil.which("edid-decode"):
        edid = tmp_path / "bar.edid"
        edid.write_bytes(sads_edid(sads))
        out = subprocess.run(["edid-decode", str(edid)], capture_output=True, text=True).stdout
        audio = out[out.index("Audio Data Block:") :]
        for said in (
            "Linear PCM:\n      Max channels: 2",
            "AC-3:\n      Max channels: 6\n      Supported sample rates (kHz): 48 44.1 32\n"
            "      Maximum bit rate: 640 kb/s",
            "Enhanced AC-3 (DD+):\n      Max channels: 6",
            "DTS:\n      Max channels: 6\n      Supported sample rates (kHz): 48 44.1\n"
            "      Maximum bit rate: 1536 kb/s",
        ):
            assert said in audio, audio
    check(w.sh("beanjar io soundbar detach st"))
    assert param(w, "soundbar") == ""
    assert check(w.sh("beanjar io soundbar show st --json")).json()["attached"] is False
    check(w.sh("beanjar io soundbar attach st --formats bogus"), 2)


def test_soundbar_cec():
    need("cec-follower")
    if not any(n.startswith("cec") for n in os.listdir("/dev")):
        pytest.skip("cec-follower needs a CEC adapter (/dev/cec*, e.g. the vivid driver's)")


def test_status_audio(w):
    status = check(w.sh("beanjar status show st --json")).json()
    audio = status["audio"]
    assert (audio["selected"], audio["generation"], audio["error"]) == (
        {"output": "tv_speaker", "digital": "auto"},
        1,
        None,
    ), audio
    check(w.sh("beanjar status show st"), out="audio selected: tv_speaker")


def test_log_show(w):
    log = check(w.sh("beanjar log show st logs/console.log"))
    assert "debug shell" in log.out, log
    r = check(w.sh("beanjar log show st run/shell-relay.log --json")).json()
    assert r["path"] == os.path.join(run_dir(w, "st"), "shell-relay.log"), r
    check(w.sh("beanjar log show st identity/vnc.password"), 2)
    check(w.sh("beanjar log show st logs/none.log"), 1, err="st has no logs/none.log")
    check(w.sh("beanjar log show st ../vm.toml"), 2)


def test_mitm(w):
    r = check(w.sh("beanjar mitm show tv --json")).json()
    assert (r["mode"], r["status"], r["ready"]) == ("mitm", "Running", True), r
    assert "password" not in r, "only --password shows it"
    token = open(r["password_file"]).read().strip()
    assert token not in check(w.sh("beanjar mitm show tv")).out
    shown = check(w.sh("beanjar mitm show tv --password --json")).json()
    assert shown["password"] == token
    check(w.sh("beanjar mitm clear tv"), out="tv: flows cleared")
    with open(os.path.join(run_dir(w, "tv"), "mitm.log")) as f:
        asked = [json.loads(ln) for ln in f]
    post = [a for a in asked if a[0] == "POST"]
    assert post and post[-1][1:3] == ["/clear", f"Bearer {token}"], asked
    r = check(w.sh("(sleep 1) | beanjar mitm connect tv"))
    first = json.loads(r.out.splitlines()[0])
    assert (first["url"], first["password"]) == (shown["url"], token), r
    check(w.sh("beanjar mitm show st --json"), out='"status"')
    check(w.sh("beanjar mitm clear st"), 1)


def test_stop_powers_off(w):
    """A booted guest (its micom ready) is stopped by its own power-off."""
    r = check(w.sh("beanjar stop st"))
    assert "power-off: sent" in r.out + r.err, r
    assert check(w.sh("beanjar show st --json")).json()["state"] == "Off"
