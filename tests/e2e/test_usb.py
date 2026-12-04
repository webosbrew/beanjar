# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""USB devices and the microphone from the shell, with the real helper programs: a disk image
(io usb mkimage, attach --image, list, detach), the gamepad (the build's beanjar-virtpad) and the
camera (the build's beanjar-virtcam), each plugged into the stand-in QEMU (its QMP's peripheral
state, tests/lib/fakeqmp.py), whose usb-redir end plays the guest's USB stack
(tests/fakes/fake-usbredir-guest.c: the pad's input reports logged, the camera's MJPEG frames
kept); io mic play into the guest's mic.sock (FAKE_GUEST). The camera's frames and the
microphone's audio are read back with ffprobe; the pad's reports are the guest's own bytes."""

import json
import os
import subprocess
import time

import pytest
from e2e import check, lines, need, run_dir, wait_for

O22 = (("o22", "queue"), "33.20.70-HE_DTV_W22O_AFABATPU", "webOS TV release 9.2.0-1 (queue-x)")


@pytest.fixture(scope="module")
def w(make_world, artefact):
    w = make_world(
        "usb",
        BEANJAR_VIRTPAD=artefact("virtpad"),
        BEANJAR_VIRTCAM=artefact("virtcam"),
        FAKE_USBREDIR_GUEST=artefact("usbredir_guest"),
    )
    fw = w.add_target(*O22)
    check(w.sh(f"beanjar create tv --import --firmware {fw}"))
    check(w.sh("FAKE_GUEST=1 beanjar start tv"))
    check(w.sh(f"beanjar create wt --import --firmware {w.firmware}"))
    return w


def probe(path, *args):
    r = subprocess.run(
        ["ffprobe", "-v", "error", *args, "-count_frames", "-show_entries",
         "stream=codec_name,width,height,sample_rate,channels,nb_read_frames:format=duration",
         "-of", "json", path],
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def devices(w):
    return check(w.sh("beanjar io usb list tv --json")).json()["devices"]


def test_disk_image(w):
    need("mkfs.vfat")
    r = check(w.sh("beanjar io usb mkimage stick.img --fs fat32 --size 64M --label STICK --json"))
    made = r.json()
    assert (made["fs"], made["label"]) == ("fat32", "STICK"), made
    assert os.path.getsize(os.path.join(w.home, "stick.img")) == 64 << 20
    check(w.sh("beanjar io usb mkimage stick.img --fs fat32"), 1)  # it exists
    check(w.sh("beanjar io usb mkimage stick.img --fs fat32 --size 64M --overwrite"))
    check(w.sh("beanjar io usb mkimage x.img --fs ext4"), 2)
    check(w.sh("beanjar io usb attach tv --image stick.img --id disk"), out="as USB device disk")
    (d,) = devices(w)
    assert (d["id"], d["kind"], d["attached"]) == ("disk", "storage", True), d
    assert (d["image"], d["readonly"]) == (os.path.join(w.home, "stick.img"), False), d
    check(w.sh("beanjar io usb attach tv --image stick.img --id disk"), 1)  # the id is taken
    check(w.sh("beanjar io usb attach tv --image stick.img --readonly --id ro"))
    assert {x["id"]: x["readonly"] for x in devices(w)} == {"disk": False, "ro": True}
    check(w.sh("beanjar io usb list tv"), out="storage")
    check(w.sh("beanjar io usb detach tv disk"), out="tv: USB device disk detached")
    check(w.sh("beanjar io usb detach tv ro --json"))
    assert devices(w) == []
    check(w.sh("beanjar io usb detach tv disk"), 1, err="has no USB device disk")
    check(w.sh("beanjar io usb attach tv --image none.img"), 1)
    check(w.sh("beanjar io usb attach wt --image stick.img"), 1, err="not running")
    check(w.sh("beanjar io usb attach tv --image stick.img --camera"), 2)  # one source
    # no source: a usb-redir socket for a client of the user's (usbredirect), its path printed
    sock = os.path.join(run_dir(w, "tv"), "usb-plain.sock")
    check(w.sh("beanjar io usb attach tv --id plain"), out=sock)
    (d,) = devices(w)
    assert (d["id"], d["kind"], d["socket"], d["attached"]) == ("plain", "redir", sock, False), d
    check(w.sh("beanjar io usb detach tv plain"))
    assert devices(w) == []


def test_gamepad(w):
    check(w.sh("beanjar io usb gamepad press tv a"), 1)  # none plugged in
    r = check(w.sh("beanjar io usb gamepad attach tv --json")).json()
    pad = r["id"]
    log = os.path.join(run_dir(w, "tv"), f"usb-{pad}.guest.log")
    assert wait_for(lambda: "polling" in lines(log)), lines(log)
    (d,) = devices(w)
    assert (d["kind"], d["attached"]) == ("gamepad", True), d
    # the guest's USB stack saw the controller itself
    assert "connect 045e:028e class ff speed 1" in lines(log)
    before = len(lines(log))
    check(w.sh("beanjar io usb gamepad press tv a lt --hold 50ms"), out="pressed a lt")
    check(w.sh("beanjar io usb gamepad press tv up"))
    assert wait_for(lambda: len(lines(log)) >= before + 4)
    reports = [bytes.fromhex(ln.split()[1]) for ln in lines(log)[before:] if ln.startswith("in ")]
    # the Xbox 360 report as xpad reads it: byte 2 the d-pad and sticks' buttons, byte 3 A B X
    # Y and the shoulders (A 0x10), byte 4 the left trigger
    assert any(r[3] & 0x10 for r in reports), reports
    assert any(r[4] == 0xFF for r in reports), reports
    assert any(r[2] & 0x01 for r in reports), reports  # up
    assert reports[-1][2:6] == b"\0\0\0\0", "released"
    check(w.sh("beanjar io usb gamepad press tv nobutton"), 2)
    check(w.sh("beanjar io usb gamepad press tv a --hold 2m"), 2)
    check(w.sh("beanjar io usb gamepad detach tv"), out="unplugged")
    assert wait_for(lambda: "disconnect" in lines(log) or "closed" in lines(log))
    assert devices(w) == []


def test_camera(w):
    need("ffprobe", "gst-launch-1.0")
    p = subprocess.Popen(
        ["/bin/sh", "-c", "exec beanjar io usb attach tv --camera --pattern smpte --id cam"],
        env=w.env, cwd=w.home, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True,
    )  # fmt: skip
    log = os.path.join(run_dir(w, "tv"), "usb-cam.guest.log")
    try:
        assert wait_for(lambda: "frames done" in lines(log), 60), lines(log)
        (d,) = devices(w)
        assert (d["id"], d["kind"], d["attached"]) == ("cam", "redir", True), d
    finally:
        p.terminate()
        out, err = p.communicate(timeout=30)
    assert "046d:082d (HD Pro Webcam C920 (virtual)) plugged in as USB device cam" in out, err
    assert "USB device cam detached" in err, err
    assert "connect 046d:082d class ef speed 2" in lines(log)
    got = probe(os.path.join(run_dir(w, "tv"), "usb-cam.frames.mjpeg"), "-f", "mjpeg")
    (s,) = got["streams"]
    assert (s["codec_name"], s["width"], s["height"]) == ("mjpeg", 160, 90), got
    assert int(s["nb_read_frames"]) >= 10, got
    assert devices(w) == []
    check(w.sh("beanjar io usb attach tv --camera --pattern nope"), 2)


def test_mic(w, tmp_path):
    need("ffmpeg", "ffprobe")
    raw = os.path.join(run_dir(w, "tv"), "mic.raw")
    check(w.sh("ffmpeg -loglevel error -f lavfi -i sine=frequency=440:duration=1.5 -ac 1 tone.wav"))
    r = check(w.sh("beanjar io mic play tv tone.wav --json")).json()
    assert (r["name"], r["seconds"]) == ("tv", 1.5), r
    assert wait_for(lambda: os.path.exists(raw) and os.path.getsize(raw) >= 1.5 * 48000 * 4)
    time.sleep(0.2)
    got = probe(raw, "-f", "s16le", "-sample_rate", "48000", "-ch_layout", "stereo")
    (s,) = got["streams"]
    assert (s["codec_name"], s["sample_rate"], s["channels"]) == ("pcm_s16le", "48000", 2), got
    assert abs(float(got["format"]["duration"]) - 1.5) < 0.01, got
    # its tone, as the guest hears it: ffmpeg's own analysis of the samples
    a = subprocess.run(
        ["ffmpeg", "-v", "info", "-f", "s16le", "-sample_rate", "48000", "-ch_layout", "stereo",
         "-i", raw, "-af", "astats=measure_overall=RMS_level", "-f", "null", "-"],
        capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert "RMS level dB: -" in a.stderr, a.stderr
    check(w.sh("echo none | beanjar io mic play tv -"), 1)
    check(w.sh("beanjar io mic play wt tone.wav"), 1, err="no built-in microphone")
    check(w.sh("beanjar io mic play tv nothere.wav"), 1)
