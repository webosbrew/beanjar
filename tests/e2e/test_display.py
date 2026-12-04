# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The TV picture from the shell: the viewer and beanjar-vnc (vnc start/stop, its password), and,
with the build's beanjar-vnc serving the stand-in QEMU's display (FAKE_DISPLAY: tests/fakes/
fake-qemu.py on the VM's bus), its byte pipes (vnc pipe, audio-pipe, video-pipe, read back with
ffprobe), screenshot (from beanjar-vnc, the headless viewer and the kept thumbnail), elements and
status pipe."""

import json
import os
import re
import socket

import pytest
from beanjar import base
from beanjar.runtime import hostprocs
from cases import WorldCase, slurp, wait_for
from e2e import check, need


class MovedTest(WorldCase):
    """The CLI cases of tests/unit/manager/test_manager.py that drive nothing but the CLI, on the
    stand-in beanjar-vnc and viewer (their arguments are what they check)."""

    def test_view_unview(self):
        self.cli("create", "a", "--import", "--firmware", self.fw_src)
        self.cli("create", "h", "--import", "--firmware", self.fw_src, "--display", "egl-headless")
        self.assertIn("not running", self.cli("viewer", "open", "a", ok=False))
        self.cli("start", "a")
        out = self.cli("viewer", "open", "a", "--remote")
        vpid = int(out.split()[-1])
        self.assertTrue(base.proc_alive(vpid, "beanjar-viewer"))
        self.assertIn("already open", self.cli("viewer", "open", "a", ok=False))
        self.assertTrue(self.listing()["a"]["viewer"])
        self.assertTrue(
            wait_for(
                lambda: (
                    os.path.getsize(os.path.join(self.lib_dir, "vms", "a", "logs", "viewer.log"))
                    > 0
                )
            )
        )
        log = slurp(os.path.join(self.lib_dir, "vms", "a", "logs", "viewer.log"))
        self.assertIn(
            "unix:path=" + os.path.join(self.lib_dir, "vms", "a", "run", "dbus.sock") + " --remote",
            log,
        )
        self.assertIn("viewer closed", self.cli("viewer", "close", "a"))
        self.assertTrue(wait_for(lambda: not base.proc_alive(vpid, "beanjar-viewer")))
        self.assertIn("no viewer open", self.cli("viewer", "close", "a"))
        # stop also closes a viewer that stays
        vpid = int(self.cli("viewer", "open", "a").split()[-1])
        self.cli("stop", "a")
        self.assertTrue(wait_for(lambda: not base.proc_alive(vpid, "beanjar-viewer")))
        self.cli("start", "h")
        self.assertIn("needs dbus", self.cli("viewer", "open", "h", ok=False))
        self.cli("stop", "h")

    def test_vnc_start_stop(self):
        """beanjar-vnc on the VM's own address, never beside the viewer (both take QEMU's single-client
        chardevs), always behind the VM's own password: the owner-only identity/vnc.password, made
        random at the first start and kept across starts, vnc stop and stop; never in its argv.
        status shows where it is and the password's file. It names a listener that holds its port."""

        def free_port(address):
            with socket.socket() as s:
                s.bind((address, 0))
                return s.getsockname()[1]

        self.cli("create", "a", "--import", "--firmware", self.fw_src)
        self.assertIn("not running", self.cli("vnc", "start", "a", ok=False))
        self.cli("start", "a")
        address = self.listing()["a"]["address"]
        self.assertRegex(address, r"^127\.0\.1\.\d+$")
        self.assertIsNone(self.info("a")["vnc"])
        run = os.path.join(self.lib_dir, "vms", "a", "run")
        password_file = os.path.join(self.lib_dir, "vms", "a", "identity", "vnc.password")
        self.assertFalse(os.path.exists(password_file), "made at the first start, not at create")
        port = free_port(address)
        # the port after the name, among beanjar-vnc's own options; a random password
        out = self.cli("vnc", "start", "a", "--port", str(port), "--fps", "15")
        pid = int(out.split()[3].rstrip(","))
        self.assertIn(f"vnc://{address}:{port}, password in {password_file}", out)
        self.assertEqual(os.stat(password_file).st_mode & 0o777, 0o600)
        first = slurp(password_file).strip()
        self.assertRegex(first, r"^[2-9a-hjkmnp-z]{20}$")
        self.assertTrue(base.proc_alive(pid, "beanjar-vnc"))
        self.assertEqual(self.listing()["a"]["vnc"], pid)
        self.assertEqual(
            self.info("a")["vnc"],
            {"pid": pid, "url": f"vnc://{address}:{port}", "password_file": password_file},
        )
        self.assertIn("already serving", self.cli("vnc", "start", "a", ok=False))
        self.assertIn("already serving", self.cli("viewer", "open", "a", ok=False))
        log = os.path.join(self.lib_dir, "vms", "a", "logs", "vnc.log")
        self.assertIn(
            "unix:path="
            + os.path.join(run, "dbus.sock")
            + f" --listen {address} --port {port} --local {run}/rfb-local.sock"
            + f" --audio-local {run}/audio-local.sock --video-local {run}/video-local.sock"
            + f" --remote-local {run}/remote-local.sock"
            + f" --password-file {password_file} --name a --fps 15",
            slurp(log),
        )
        self.assertNotIn(first, slurp(log))
        self.assertIn("beanjar-vnc stopped", self.cli("vnc", "stop", "a"))
        self.assertTrue(wait_for(lambda: not base.proc_alive(pid, "beanjar-vnc")))
        self.assertEqual(slurp(password_file).strip(), first, "kept after vnc stop")
        self.assertIn("no beanjar-vnc running", self.cli("vnc", "stop", "a"))
        # the default port, 5900, unless a listener holds it (the Pi desktop's wayvnc on *:5900);
        # the same password each start
        held = hostprocs.port_conflict(address, 5900)
        out = self.cli("vnc", "start", "a", ok=not held)
        if held:
            self.assertIn("is taken", out)
        else:
            self.assertIn(f"vnc://{address}:5900, password in", out)
            self.assertEqual(slurp(password_file).strip(), first)
            self.cli("vnc", "stop", "a")
        # a port another listener holds: named, and nothing started
        with socket.socket() as other:
            other.bind((address, 0))
            other.listen()
            taken = other.getsockname()[1]
            out = self.cli("vnc", "start", "a", "--port", str(taken), ok=False)
        self.assertIn(f"port {taken} is taken: ", out)
        self.assertIn(f"(pid {os.getpid()}) listens on {address}:{taken}", out)
        self.assertIn("--port N", out)
        self.assertIsNone(self.listing()["a"]["vnc"])
        # --port 0, as beanjar-web starts it: any free port, also with 5900 held; info and
        # run/vnc.json say which
        with socket.socket() as other:
            if not held:
                other.bind((address, 5900))
                other.listen()
            out = self.cli("vnc", "start", "a", "--port", "0", "--fps", "15")
        chosen = int(re.search(rf"vnc://{re.escape(address)}:(\d+), password in", out).group(1))
        self.assertNotIn(chosen, (0, 5900))
        self.assertEqual(self.info("a")["vnc"]["url"], f"vnc://{address}:{chosen}")
        self.assertEqual(json.loads(slurp(os.path.join(run, "vnc.json")))["port"], chosen)
        self.assertIn(f"--listen {address} --port {chosen} ", slurp(log))
        self.cli("vnc", "stop", "a")
        # a password set with vnc password, also off loopback; it reaches beanjar-vnc only in the file
        self.cli("vnc", "password", "set", "a", input="throwaway pass\n")
        out = self.cli("vnc", "start", "--listen", "192.0.2.1", "a", "--port", str(port))
        self.assertIn(f"vnc://192.0.2.1:{port}, password in {password_file}", out)
        self.assertEqual(slurp(password_file), "throwaway pass\n")
        vpid = self.listing()["a"]["vnc"]
        self.assertIn(
            f"--listen 192.0.2.1 --port {port} --local {run}/rfb-local.sock "
            f"--audio-local {run}/audio-local.sock --video-local {run}/video-local.sock "
            f"--remote-local {run}/remote-local.sock "
            f"--password-file {password_file} --name a",
            slurp(log),
        )
        self.assertEqual(self.info("a")["vnc"]["url"], f"vnc://192.0.2.1:{port}")
        # a change while it runs: written, and beanjar-vnc keeps its own until it restarts
        out = self.cli("vnc", "password", "reset", "a")
        self.assertIn(f"beanjar-vnc (pid {vpid}) keeps the old password until it restarts", out)
        self.assertIn("takes effect at the next beanjar vnc start", out)
        self.assertTrue(base.proc_alive(vpid, "beanjar-vnc"))
        self.cli("vnc", "stop", "a")
        # an emptied file is made random again, never none
        open(password_file, "w").close()
        self.cli("vnc", "start", "a", "--port", str(port))
        self.assertRegex(slurp(password_file), r"^[2-9a-hjkmnp-z]{20}\n$")
        self.cli("vnc", "stop", "a")
        # the viewer open: no beanjar-vnc
        vpid = int(self.cli("viewer", "open", "a").split()[-1])
        self.assertIn("viewer is already open", self.cli("vnc", "start", "a", ok=False))
        self.cli("viewer", "close", "a")
        self.assertTrue(wait_for(lambda: not base.proc_alive(vpid, "beanjar-viewer")))
        # stop also ends a beanjar-vnc that stays, and keeps its password
        kept = slurp(password_file)
        pid = int(self.cli("vnc", "start", "a", "--port", str(port)).split()[3].rstrip(","))
        self.cli("stop", "a")
        self.assertTrue(wait_for(lambda: not base.proc_alive(pid, "beanjar-vnc")))
        self.assertEqual(slurp(password_file), kept)
        self.assertFalse(os.path.exists(os.path.join(run, "vnc.password")), "no copy in run/")

    def test_vnc_password(self):
        """vnc password: identity/vnc.password (0600), made random the first time it is shown and
        kept; set from stdin or a file (never argv), checked; reset; show prints it alone."""
        self.cli("create", "a", "--import", "--firmware", self.fw_src)
        ident = os.path.join(self.lib_dir, "vms", "a", "identity")
        path = os.path.join(ident, "vnc.password")
        self.assertFalse(os.path.exists(path))
        out = self.cli("show", "a")
        self.assertIn(f"vnc_password_file: {path}\n", out)
        self.assertFalse(os.path.exists(path), "show names it, makes none")
        first = self.cli("vnc", "password", "show", "a")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(slurp(path), first)
        self.assertRegex(first, r"^[2-9a-hjkmnp-z]{20}\n$")
        self.assertNotIn(first.strip(), self.cli("show", "a"), "not printed by show NAME")
        self.assertEqual(self.cli("vnc", "password", "show", "a"), first, "persistent")
        self.assertEqual(slurp(path), first)
        # set from stdin (no FILE, or -) and from a file; a CRLF line end is not part of it
        out = self.cli("vnc", "password", "set", "a", input="Throwaway 1!\n")
        self.assertIn("takes effect at the next beanjar vnc start", out)
        self.assertNotIn("Throwaway", out)
        self.assertEqual(slurp(path), "Throwaway 1!\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.cli("vnc", "password", "set", "a", "-", input="throwaway-2\r\n")
        self.assertEqual(self.cli("vnc", "password", "show", "a"), "throwaway-2\n")
        src = os.path.join(self.tmp, "pw")
        with open(src, "w") as f:
            f.write("throwaway-3")
        self.cli("vnc", "password", "set", "a", src)
        self.assertEqual(self.cli("vnc", "password", "show", "a"), "throwaway-3\n")
        # refused, and the password kept: empty, not one line, not printable ASCII, a space at
        # an end, longer than RSA-AES's 255 bytes
        for given, why in (
            ("", "empty"),
            ("\n", "empty"),
            ("one\ntwo\n", "one line"),
            ("caf\u00e9\n", "printable ASCII"),
            ("tab\there\n", "printable ASCII"),
            (" lead\n", "begin or end with a space"),
            ("trail \n", "begin or end with a space"),
            ("x" * 256 + "\n", "RSA-AES takes 255"),
        ):
            self.assertIn(
                why, self.cli("vnc", "password", "set", "a", input=given, ok=False), given
            )
        self.assertIn(
            "cannot read", self.cli("vnc", "password", "set", "a", src + ".none", ok=False)
        )
        self.assertEqual(slurp(path), "throwaway-3\n")
        self.cli("vnc", "password", "set", "a", input="x" * 255 + "\n")
        # reset: a new random one, printed only by show
        out = self.cli("vnc", "password", "reset", "a")
        self.assertIn("a new random VNC password in", out)
        new = slurp(path)
        self.assertRegex(new, r"^[2-9a-hjkmnp-z]{20}\n$")
        self.assertNotIn(new.strip(), out)
        self.cli("vnc", "password", "reset", "a")
        shown = self.cli("vnc", "password", "show", "a")
        self.assertRegex(shown, r"^[2-9a-hjkmnp-z]{20}\n$")
        self.assertNotEqual(shown, new)
        self.assertEqual(slurp(path), shown)
        self.assertIn(
            "unrecognized arguments",
            self.cli("vnc", "password", "reset", "a", "x", ok=False),
        )
        self.assertIn("no VM named", self.cli("vnc", "password", "show", "nope", ok=False))


TEXTSHOT = """#!/bin/sh
# go-textshot's -json for any picture: one text element
cat <<'END'
[{"id": 1, "kind": "text", "x0": 10, "y0": 20, "x1": 110, "y1": 40, "style": {}, "text": "Home"}]
END
"""


@pytest.fixture(scope="module")
def w(make_world, artefact):
    w = make_world(
        "display",
        vnc=artefact("vnc"),
        FAKE_VIEWER_HEADLESS=artefact("viewer_headless"),
        BEANJAR_TEXTSHOT_SERVE="none",
    )
    shot = os.path.join(w.bin, "textshot")
    with open(shot, "w") as f:
        f.write(TEXTSHOT)
    os.chmod(shot, 0o755)
    check(w.sh(f"beanjar create tv --import --firmware {w.firmware}"))
    check(w.sh("FAKE_DISPLAY=640x360 FAKE_AUDIO=1 beanjar start tv"))
    return w


def probe(path, *args):
    import subprocess

    r = subprocess.run(
        ["ffprobe", "-v", "error", *args, "-show_entries",
         "stream=codec_name,width,height,sample_rate,channels", "-of", "json", path],
        capture_output=True, text=True, timeout=30,
    )  # fmt: skip
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["streams"]


def test_screenshot_headless_then_vnc(w):
    need("ffprobe")
    # nothing serves the display yet: a headless viewer once (the build's viewer-headless)
    r = check(w.sh("beanjar screenshot tv first.png --json"))
    shot = r.json()
    assert (shot["taken_by"], shot["width"], shot["height"]) == ("headless", 1280, 720), shot
    assert (shot["source_width"], shot["source_height"]) == (640, 360), shot
    (s,) = probe(os.path.join(w.home, "first.png"))
    assert (s["codec_name"], s["width"], s["height"]) == ("png", 1280, 720), s
    started = check(w.sh("beanjar vnc start tv --port 0 --json")).json()
    assert started["vnc"]["url"].startswith("vnc://127.0.1."), started
    check(w.sh("beanjar vnc start tv --port 0"), 1, err="already serving")
    shot = check(w.sh("beanjar screenshot tv vnc.png --frame 320x180 --json")).json()
    assert (shot["taken_by"], shot["width"], shot["height"]) == ("vnc", 320, 180), shot
    r = check(
        w.sh("beanjar screenshot tv - | ffprobe -v error -show_entries stream=width -of csv=p=0 -")
    )
    assert r.out.strip() == "1280", r
    last = check(w.sh("beanjar screenshot tv kept.png --last --json")).json()
    assert last["taken_by"] == "kept", last
    check(w.sh("beanjar screenshot tv x.png --last --frame 10x10"), 2, err="takes no --frame")
    check(w.sh("beanjar screenshot tv - --json"), 2, err="takes no --json")
    check(w.sh("beanjar screenshot tv x.png --frame big"), 2)


def test_elements(w):
    r = check(w.sh("beanjar elements tv --json"))
    data = r.json()
    (e,) = data["elements"] if isinstance(data, dict) else data
    assert (e["text"], e["box"], e["centre"]) == ("Home", [10, 20, 110, 40], [60.0, 30.0]), data
    check(w.sh("beanjar elements tv"), out="Home")
    check(w.sh("beanjar screenshot tv e.png"))
    check(w.sh("beanjar elements --from-png e.png --json"), out='"Home"')
    check(w.sh("beanjar elements"), 2, err="exactly one")
    check(w.sh("beanjar elements tv --from-png e.png"), 2, err="exactly one")
    check(w.sh("beanjar elements --from-png /etc/hostname"), 1, err="not a PNG")
    check(
        w.sh("BEANJAR_TEXTSHOT=nothere beanjar elements tv"), 1, err="go-textshot is not installed"
    )


def serving(w):
    """beanjar-vnc serving tv (started when it is not)."""
    if check(w.sh("beanjar show tv --json")).json()["vnc"] is None:
        for line in (
            "beanjar vnc pipe tv",
            "beanjar vnc audio-pipe tv",
            "beanjar vnc video-pipe tv",
        ):
            check(w.sh(line), 1, err="beanjar-vnc is not serving tv: beanjar vnc start tv")
        check(w.sh("beanjar vnc start tv --port 0"))


def test_vnc_pipes(w):
    need("ffprobe")
    serving(w)
    r = check(w.sh("(sleep 1) | beanjar vnc pipe tv | head -c 12"))
    assert r.out == "RFB 003.008\n", r
    # audio: the PCM header (host/vnc/audio.h), then fake-qemu's tone as s16le stereo
    check(w.sh("(printf 'pcm\\n'; sleep 3) | beanjar vnc audio-pipe tv | head -c 96016 > a.bin"))
    with open(os.path.join(w.home, "a.bin"), "rb") as f:
        data = f.read()
    assert data[:4] == b"BJAU" and len(data) == 96016, data[:16]
    with open(os.path.join(w.home, "a.raw"), "wb") as f:
        f.write(data[16:])
    (s,) = probe(
        os.path.join(w.home, "a.raw"),
        "-f",
        "s16le",
        "-sample_rate",
        "48000",
        "-ch_layout",
        "stereo",
    )
    assert (s["codec_name"], s["sample_rate"], s["channels"]) == ("pcm_s16le", "48000", 2), s
    # video: the header (host/vnc/video.h) and H.264 access units, which ffprobe reads
    import videostream

    check(w.sh("(printf 'h264\\n'; sleep 3) | beanjar vnc video-pipe tv | head -c 200000 > v.bin"))
    with open(os.path.join(w.home, "v.bin"), "rb") as f:
        (width, height, _fps, codec, _rate, _enc), body = videostream.header(f.read())
    assert (width, height, codec) == (1280, 720, 1)  # beanjar-vnc's framebuffer, the picture scaled
    units, _rest = videostream.units(body)
    assert units and units[0][0], "a keyframe first"
    with open(os.path.join(w.home, "v.h264"), "wb") as f:
        f.write(b"".join(au for _k, _ts, au in units))
    (s,) = probe(os.path.join(w.home, "v.h264"), "-f", "h264")
    assert (s["codec_name"], s["width"], s["height"]) == ("h264", 1280, 720), s


def test_status_pipe(w):
    r = check(w.sh("(sleep 2) | beanjar status pipe tv | head -n 1"))
    line = json.loads(r.out)
    assert {"cpu", "gpu", "memory", "disk", "net"} <= set(line), line


def test_viewer_open_close(w):
    check(w.sh("beanjar vnc stop tv"))
    r = check(w.sh("beanjar viewer open tv --json"))
    pid = r.json()["viewer"]
    assert base.proc_alive(pid), r
    check(w.sh("beanjar vnc start tv"), 1, err="viewer is already open")
    assert check(w.sh("beanjar viewer close tv --json")).json() == {"name": "tv", "closed": True}
    assert wait_for(lambda: not base.proc_alive(pid))
    check(w.sh("beanjar viewer close tv"), out="no viewer open")


def test_vnc_password_secrets(w):
    shown = check(w.sh("beanjar vnc password show tv")).out.strip()
    assert re.fullmatch(r"[2-9a-hjkmnp-z]{20}", shown)
    # the secret is never a word: a word is the FILE it is read from
    check(w.sh("beanjar vnc password set tv not-a-file"), 1, err="cannot read")
    assert check(w.sh("beanjar vnc password show tv")).out.strip() == shown
    check(w.sh("printf 'throwaway pw\\n' | beanjar vnc password set tv -"))
    check(w.sh("echo throwaway-2 | beanjar vnc password set tv"))
    assert check(w.sh("beanjar vnc password show tv")).out == "throwaway-2\n"
    r = check(w.sh("beanjar vnc password reset tv --json"))
    assert "throwaway" not in r.out and set(r.json()) == {"name", "password_file"}
    check(w.sh("beanjar vnc password show tv extra"), 2)
