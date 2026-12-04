#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The viewer's device buttons without GTK (beanjar_ui/viewer/devices.py): the command lines,
the feeds the viewer owns, the capability facts and the popovers' words; and the About dialog's
pure parts (beanjar_ui/about.py)."""

import os
import signal
import subprocess
import sys

for package in ("ui", "core"):
    sys.path.append(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "host", package)
    )
import pytest  # noqa: E402
from beanjar_ui import about  # noqa: E402
from beanjar_ui.viewer import devices  # noqa: E402


def test_library_of_a_run_directory():
    assert devices.library_of("/lib/vms/tv/run") == "/lib"
    assert devices.library_of("/somewhere/else") is None
    assert devices.library_of(None) is None


def test_cli_argv_addresses_the_vm_on_this_host():
    cli = devices.Cli("/lib", "tv")
    argv = cli.argv(("io", "usb", "detach"), ("2",))
    assert argv[1:] == [
        "-m",
        "beanjar",
        "--library",
        "/lib",
        "io",
        "usb",
        "detach",
        "local/tv",
        "2",
        "--json",
    ]
    from beanjar_ui.viewer.stats import CORE

    assert cli.env()["PYTHONPATH"].split(os.pathsep)[0] == CORE
    assert os.path.isfile(os.path.join(CORE, "beanjar", "__main__.py"))  # python3 -m beanjar


def test_cli_argv_addresses_a_vm_on_another_host():
    cli = devices.Cli(None, "tv", "pi")
    argv = cli.argv(("io", "mic", "play"), ("/tmp/a.wav",))
    assert argv[1:] == ["-m", "beanjar", "io", "mic", "play", "pi/tv", "/tmp/a.wav", "--json"]


def test_capabilities_of_a_target():
    o22 = devices.capabilities_of(("o22", "queue"), "atsc")
    assert (o22.mic, o22.tuner, o22.broadcast) == (True, True, "atsc")
    assert o22.bar == devices.capabilities_of(("o22", "queue")).bar
    assert devices.capabilities_of(("k8hp", "ombre")).mic is False


def test_remote_capabilities_come_from_the_shown_firmware(monkeypatch):
    from beanjar.firmware import probe, targets

    monkeypatch.setattr(probe, "firmware_target", lambda fw: ("k24", "queue"))
    monkeypatch.setattr(targets, "board_broadcast", lambda t, fw, b, m: b or "atsc")
    caps = devices.remote_capabilities({"fw": "/srv/fw/x", "broadcast": "dvb"})
    assert (caps.usb, caps.mic, caps.tuner, caps.broadcast) == (True, False, True, "dvb")
    assert caps.sound


def test_remote_capabilities_unreadable_firmware_has_only_usb_and_sound(monkeypatch, capsys):
    """USB, and Sound for the TV's volume (every VM); no sound bar, mic or tuner."""
    caps = devices.remote_capabilities({"fw": "/nonexistent/firmware"})
    assert (caps.usb, caps.sound, caps.bar, caps.mic, caps.tuner) == (
        True,
        True,
        False,
        False,
        False,
    )
    assert "capabilities unknown" in capsys.readouterr().err
    assert devices.remote_capabilities({}).sound is True


def test_error_text_prefers_the_json_message():
    assert devices.error_text('noise\n{"error": "no such VM"}\n') == "no such VM"
    assert devices.error_text("boom\nlast line\n") == "last line"
    assert devices.error_text("", ("io", "usb", "list")) == "io usb list failed"


def test_cli_run_returns_json_or_raises(monkeypatch):
    cli = devices.Cli("/lib", "tv")

    def fake(out, err="", code=0):
        return lambda *a, **k: subprocess.CompletedProcess(a, code, out, err)

    monkeypatch.setattr(subprocess, "run", fake('{"devices": []}'))
    assert cli.run(("io", "usb", "list")) == {"devices": []}
    monkeypatch.setattr(subprocess, "run", fake("", '{"error": "VM tv is not running"}', 1))
    with pytest.raises(devices.CliError, match="not running"):
        cli.run(("io", "usb", "list"))


def sleeper(code):
    return subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )


def test_feed_reports_its_id_and_detaches_on_sigterm():
    proc = sleeper(
        "import json, signal, sys, time\n"
        "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
        "print(json.dumps({'id': 3}), flush=True)\n"
        "time.sleep(60)\n"
    )
    feed = devices.Feed(proc, "Virtual camera")
    assert feed.wait_ready() == "3"
    feeds = devices.Feeds()
    feeds.add(feed)
    assert feeds.owned(3) is feed
    feeds.stop(3)
    assert proc.poll() == 0 and feeds.owned(3) is None


def test_feed_that_ends_first_raises_its_error():
    proc = sleeper(
        'import sys; print(\'{"error": "no such device"}\', file=sys.stderr); sys.exit(1)'
    )
    with pytest.raises(devices.CliError, match="no such device"):
        devices.Feed(proc, "x").wait_ready()


def test_feed_that_ignores_sigterm_is_killed(monkeypatch):
    monkeypatch.setattr(devices, "STOP_WAIT_S", 0.3)
    proc = sleeper(
        "import json, signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "print(json.dumps({'id': 1}), flush=True)\n"
        "time.sleep(60)\n"
    )
    feed = devices.Feed(proc, "x")
    feed.wait_ready()
    feed.stop()
    assert proc.returncode == -signal.SIGKILL


def test_feeds_close_stops_all():
    feeds = devices.Feeds()
    procs = []
    for i in (1, 2):
        p = sleeper(
            f"import json, time\nprint(json.dumps({{'id': {i}}}), flush=True)\ntime.sleep(60)\n"
        )
        f = devices.Feed(p, "x")
        f.wait_ready()
        feeds.add(f)
        procs.append(p)
    feeds.close()
    assert all(p.poll() is not None for p in procs) and not feeds.by_id


def test_usb_words():
    feeds = devices.Feeds()
    assert devices.usb_title({"id": "1", "kind": "gamepad", "attached": True}, feeds) == (
        "Virtual gamepad",
        "",
    )
    assert devices.usb_title(
        {"id": "2", "kind": "storage", "image": "/x/disk.img", "readonly": True, "attached": False},
        feeds,
    ) == ("disk.img (read-only)", "not seen by the guest yet")
    dev = {"bus": 1, "dev": 4, "vid": "046d", "pid": "082d", "product": "HD Webcam"}
    assert devices.host_device_label(dev) == "HD Webcam (046d:082d)"
    assert devices.host_device_spec(dev) == "1-4"


def test_soundbar_line():
    assert devices.soundbar_line({"attached": False}) == "No sound bar plugged in"
    line = devices.soundbar_line(
        {
            "attached": True,
            "link": "earc",
            "port": 2,
            "formats": ["lpcm", "ac3"],
            "status": {"system_audio": True, "volume": 20, "mute": False},
        }
    )
    assert line == "eARC sound bar on HDMI 2: lpcm, ac3; system audio on, volume 20"


STATUS = {
    "broadcast": "atsc",
    "lineup": "own",
    "connected": True,
    "tuned_hz": 177_000_000,
    "channels": [
        {
            "channel": "7",
            "center_hz": 177_000_000,
            "delsys": 11,
            "mapped": True,
            "services": ["a"],
            "stream": None,
        },
        {
            "channel": "8",
            "center_hz": 183_000_000,
            "delsys": 11,
            "mapped": False,
            "services": [],
            "stream": "rec.ts",
        },
    ],
}


def test_tuner_words():
    assert devices.lineup_line(STATUS) == "the VM's own ATSC lineup"
    assert devices.tuned_line(STATUS) == "Tuned to RF 7, 177.000 MHz"
    assert devices.tuned_line({**STATUS, "tuned_hz": None}) == "Tuned to nothing yet"
    assert devices.tuned_line({**STATUS, "connected": False}).startswith(
        "The tuner is not connected"
    )
    assert devices.channel_title(STATUS["channels"][1]) == (
        "RF 8",
        "183.00 MHz 8VSB · stream rec.ts",
    )
    assert devices.mapped_channels(STATUS) == ["7"]


def test_capabilities_unreadable_library_has_only_usb_and_sound():
    caps = devices.capabilities("/nonexistent/library", "nope")
    assert caps.usb and caps.sound and not (caps.bar or caps.mic or caps.tuner)


def test_about_pure_parts():
    lines = ["beanjar 0.8.0 (checkout)", "beanjar-guest 0.8.0"]
    assert about.version_text(lines) == "0.8.0 (checkout)"
    assert about.WEBSITE.startswith("https://github.com/") and about.ISSUES.endswith("/issues")
    titles = [t for t, *_ in about.THIRD_PARTY]
    assert titles == ["QEMU", "FFmpeg", "neatvnc and aml", "usbipdcpp"]
    from beanjar.cli import common

    assert common.version_lines(
        {
            "name": "beanjar",
            "version": "1",
            "source": "checkout",
            "dirty": True,
            "guest": {"version": "2"},
        }
    ) == ["beanjar 1 (checkout, uncommitted changes)", "beanjar-guest 2"]
