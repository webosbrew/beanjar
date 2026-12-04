# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The guest's end of a VM's ports, for the stand-in QEMU of the e2e tier
(tests/fakes/qemu-system-fake, FAKE_GUEST=1) and the unit tests that need one end:

- Root: a guest's files the host's commands read and write, in a directory: lgemu's parameters
  (/sys/module/lgemu/parameters: i2c_dev, light, presence, soc_temp, accel_mg, soundbar, earc_bar
  and their status), /proc/thermalinfo/soc_temperature, /proc/lgemu/sound_out, and a bin/ with
  webos-enter and luna-send (tests/fakes/fake-luna-send, the services' answers). A line the host
  types runs in a real /bin/sh with its /sys/ and /proc/ paths moved into the directory (run()),
  and watch() acts as the guest's drivers and services do on what was written (the sensor's
  orientation into run/rotation, the thermal reading, the sound bar's link).
- Console: the serial console's shell on run/console.sock: each line echoed into
  logs/console.log, then its output, as the console of a booted guest shows them.
- Agent: the guest agent of `beanjar shell` on the relay's connection to QEMU's port (the WSHL
  frames of host/core/beanjar/access/guestshell.py): each session's command run in Root, its
  stdin given, its output and exit status sent back. FakeGuest is the minimal one the unit tests
  use (an echo).
- listen(): a server on a path that keeps what one client sends (the microphone's mic.sock).
"""

import os
import re
import socket
import subprocess
import sys
import threading
import time

TOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
from beanjar.access import guestshell as gs  # noqa: E402

PARAMS = "sys/module/lgemu/parameters"
# the BMA422's gravity vector (lgemu accel.c) as msc turns it into its orientation's angle
ORIENTATION = {(0, -1000, 0): 0, (1000, 0, 0): 90, (0, 1000, 0): 180, (-1000, 0, 0): 270}
SOUND_OUT = """generation 1
writes 0
open=0
connected=0:1
speaker=1 0 0 0 0
"""


class Root:
    """A guest's files in dir; sensors: lgemu's i2c_dev (the board's sensors, e.g. "light,tof")."""

    def __init__(self, dir, sensors="", thermal=True, run_dir=None):
        self.dir, self.run_dir = dir, run_dir
        files = {
            f"{PARAMS}/i2c_dev": sensors + "\n",
            f"{PARAMS}/light": "0,0\n",
            f"{PARAMS}/presence": "0\n",
            f"{PARAMS}/soc_temp": "45\n",
            f"{PARAMS}/accel_mg": "0,-1000,0\n",
            f"{PARAMS}/soundbar": "\n",
            f"{PARAMS}/soundbar_status": "arc=1 system_audio=0 volume=0 mute=0\n",
            f"{PARAMS}/earc_bar": "absent\n",
            f"{PARAMS}/earc_status": "absent\n",  # no /dev/earc0: a set without eARC
            "proc/lgemu/sound_out": SOUND_OUT,
        }
        for path, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(dir, path)), exist_ok=True)
            with open(os.path.join(dir, path), "w") as f:
                f.write(text)
        if thermal:  # fancontroller's reading is lgemu's soc_temp
            thermal = os.path.join(dir, "proc", "thermalinfo", "soc_temperature")
            os.makedirs(os.path.dirname(thermal), exist_ok=True)
            os.symlink(os.path.join(dir, PARAMS, "soc_temp"), thermal)
        bin_dir = os.path.join(dir, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        with open(os.path.join(bin_dir, "webos-enter"), "w") as f:
            f.write('#!/bin/sh\nexec "$@"\n')
        os.chmod(os.path.join(bin_dir, "webos-enter"), 0o755)
        luna = os.path.join(bin_dir, "luna-send")
        if not os.path.exists(luna):
            os.symlink(os.path.join(TOP, "tests", "fakes", "fake-luna-send"), luna)
        self.env = dict(
            os.environ,
            PATH=bin_dir + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
            FAKE_LUNA_STATE=os.path.join(dir, "luna.json"),
        )
        self.seen = {"accel": "0,-1000,0", "bar": ""}

    def path(self, guest_path):
        return os.path.join(self.dir, guest_path.lstrip("/"))

    def read(self, guest_path):
        with open(self.path(guest_path)) as f:
            return f.read()

    def write(self, guest_path, text):
        with open(self.path(guest_path), "w") as f:
            f.write(text)

    def moved(self, line):
        """line with its /sys/ and /proc/ paths in the directory, and lgemu's store of "off" to
        a sound bar's parameter as the module takes it (the bar gone: the parameter empty)."""
        line = re.sub(r"(?<![\w.])/(sys|proc)/", lambda m: f"{self.dir}/{m.group(1)}/", line)
        return re.sub(r"echo off( 2>/dev/null)? ?>(\S*/(?:soundbar|earc_bar))\b", r": \1 >\2", line)

    def run(self, argv, stdin=b""):
        """argv run as the guest would, its paths moved: (status, stdout, stderr)."""
        argv = [self.moved(a) for a in argv]  # an `sh -c LINE`'s LINE, and a word that is a path
        try:
            p = subprocess.run(
                ["/bin/sh", "-c", 'exec "$@"', "sh", *argv] if argv else ["/bin/sh"],
                input=stdin,
                capture_output=True,
                env=self.env,
                cwd=self.dir,
                timeout=30,
            )
        except FileNotFoundError:
            return 127, b"", b"not found\n"
        except subprocess.TimeoutExpired:
            return 124, b"", b"timed out\n"
        rc = p.returncode if p.returncode >= 0 else 128 - p.returncode
        self.watch()
        return rc, p.stdout, p.stderr

    def watch(self):
        """What the guest's drivers and services do with what a line wrote."""
        accel = self.read(f"/{PARAMS}/accel_mg").strip()
        if self.seen["accel"] != accel:  # msc's new orientation, reported on webos.rotation
            self.seen["accel"] = accel
            try:
                angle = ORIENTATION.get(tuple(int(v) for v in accel.split(",")))
            except ValueError:
                angle = None
            if angle is not None and self.run_dir:
                with open(os.path.join(self.run_dir, "rotation"), "a") as f:
                    f.write(f"rotation={angle}\n")
        bar = self.read(f"/{PARAMS}/soundbar").strip()
        if self.seen["bar"] != bar:  # the bar's CEC: System Audio Mode on with it
            self.seen["bar"] = bar
            on = bool(bar)
            self.write(
                f"/{PARAMS}/soundbar_status",
                f"arc=1 system_audio={int(on)} volume={20 if on else 0} mute=0\n",
            )


class Console(threading.Thread):
    """The serial console's shell on path (a server, as QEMU's chardev): each line echoed into
    log as a shell's prompt shows it, then its output, run in root."""

    def __init__(self, path, log, root):
        super().__init__(daemon=True)
        self.log, self.root = log, root
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(path)
        self.server.listen(1)

    def run(self):
        while True:
            try:
                c, _ = self.server.accept()
            except OSError:
                return
            buf = b""
            with c:
                while data := c.recv(4096):
                    buf += data
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        self.line(line.decode(errors="replace").rstrip("\r"))

    def line(self, line):
        with open(self.log, "a") as out:
            out.write(f"/ # {line}\r\n")
        if not line.strip():
            return
        _rc, stdout, stderr = self.root.run(["sh", "-c", line])
        with open(self.log, "a") as out:
            text = (stdout + stderr).decode(errors="replace")
            out.write(text.replace("\n", "\r\n"))


class Agent(threading.Thread):
    """The guest agent of `beanjar shell` on sock (the relay's connection to QEMU's port): HELLO
    answered; a session's stdin kept until its end (an empty STDIN), then its command run in
    root and its output and status sent back."""

    def __init__(self, sock, root):
        super().__init__(daemon=True)
        self.sock, self.root = sock, root
        self.lock = threading.Lock()
        self.opened, self.stdin = {}, {}

    def send(self, data):
        with self.lock:
            self.sock.sendall(data)

    def run(self):
        r = gs.Reader(synced=False)
        try:
            while data := self.sock.recv(65536):
                for kind, sid, payload in r.feed(data):
                    self.frame(kind, sid, payload)
        except OSError:
            pass

    def frame(self, kind, sid, payload):
        if kind == gs.HELLO:
            self.send(gs.frame(gs.HELLO, 0, payload))
        elif kind == gs.OPEN:
            self.opened[sid] = gs.parse_open(payload)[4]
            self.stdin[sid] = b""
        elif kind == gs.STDIN and payload:
            self.send(gs.frame(gs.ACK, sid, gs.word(len(payload))))
            self.stdin[sid] = self.stdin.get(sid, b"") + payload
        elif kind == gs.STDIN and sid in self.opened:
            argv = self.opened.pop(sid)
            threading.Thread(
                target=self.session, args=(sid, argv, self.stdin.pop(sid, b"")), daemon=True
            ).start()
        elif kind == gs.CLOSE:
            self.opened.pop(sid, None)

    def session(self, sid, argv, stdin):
        rc, out, err = self.root.run(argv or ["sh"], stdin)
        try:
            for kind, data in ((gs.STDOUT, out), (gs.STDERR, err)):
                for i in range(0, len(data), gs.MAX):
                    self.send(gs.frame(kind, sid, data[i : i + gs.MAX]))
            self.send(gs.frame(gs.EXIT, sid, gs.word(rc)))
        except OSError:
            pass


class FakeGuest(threading.Thread):
    """The agent's side of QEMU's socket: answers HELLO; a session echoes its stdin to stdout,
    and at its end writes "err" to stderr and exits 3 (with no words) or exits with its first
    word."""

    def __init__(self, sock):
        super().__init__(daemon=True)
        self.sock, self.opened, self.closed = sock, [], []
        self.lock = threading.Lock()

    def send(self, data):
        with self.lock:
            self.sock.sendall(data)

    def run(self):
        r = gs.Reader(synced=False)
        while data := self.sock.recv(65536):
            for kind, sid, payload in r.feed(data):
                if kind == gs.HELLO:
                    self.send(gs.frame(gs.HELLO, 0, payload))
                elif kind == gs.OPEN:
                    argv = gs.parse_open(payload)[4]
                    self.opened.append((sid, argv))
                    if argv and argv[0].isdigit():
                        self.send(gs.frame(gs.EXIT, sid, gs.word(int(argv[0]))))
                elif kind == gs.STDIN and payload:
                    self.send(gs.frame(gs.ACK, sid, gs.word(len(payload))))
                    for i in range(0, len(payload), gs.MAX):
                        self.send(gs.frame(gs.STDOUT, sid, payload[i : i + gs.MAX]))
                elif kind == gs.STDIN:
                    self.send(gs.frame(gs.STDERR, sid, b"err") + gs.frame(gs.EXIT, sid, gs.word(3)))
                elif kind == gs.CLOSE:
                    self.closed.append(sid)


def listen(path, keep=None):
    """A server on path that collects what one client sends: (thread, bytes holder); with keep,
    each client's bytes are also appended to the file keep, and it serves client after client."""
    os.makedirs(os.path.dirname(path), exist_ok=True)  # a VM's socket directory, if not made yet
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(path)
    srv.listen(1)
    got = bytearray()

    def run():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            with conn:
                while data := conn.recv(65536):
                    got.extend(data)
                    if keep:
                        with open(keep, "ab") as f:
                            f.write(data)
            if not keep:
                srv.close()
                return

    t = threading.Thread(target=run, daemon=keep is not None)
    t.start()
    return t, got


def wait_file(path, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if os.path.exists(path):
            return True
        time.sleep(0.05)
    return False
