#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Memory growth of a running VM's host under a front end, pass or fail with numbers.

  run-soak.py NAME [--minutes M] [--out DIR]

Four segments of M/4 minutes each (default M 30), one VM, one front end at a time:

  remote-video  beanjar-vnc serves the VM, and a client holds the three pipes a web viewer holds
                (`beanjar vnc pipe`, `video-pipe`, `audio-pipe`: the picture over RFB with continuous
                updates, the H.264 stream, the Opus sound), while the test app loops its H.264 clip
  remote-home   the same front end, the test app closed: idle at Home
  local-video   beanjar-vnc stopped, a headless viewer open (the local front end), the clip looping
  local-home    the same viewer, idle at Home

Every tests/regress/lib/soak.INTERVAL s the host's MemAvailable and the PSS of QEMU, the GPU
process, the media helper, beanjar-vnc, the viewer and the pipe processes are sampled; each role's
PSS slope after the segment's warm-up is judged against its limit (tests/regress/lib/soak.py).
Prints each slope in MB/hour and PASS, or FAIL naming the process that grows and its slope; writes
the samples to DIR/samples.json. The exit status is 0 only for PASS.

The VM must be at Home with the test app installed (scripts/regress's soak step does that), and the
only one on this host (a second QEMU's memory would be in every number). NAME is a VM on this host."""

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib"))

import hostshell  # noqa: E402
import rfbclient  # noqa: E402
import soak  # noqa: E402

BEANJAR = os.environ.get("BEANJAR", "beanjar")
APP = "com.example.tvsuite"
CASE = "file.h264"
PREROLL = 240  # s of video before the first sample
AM = "luna://com.webos.service.applicationmanager/"
# noVNC's encodings without Open H.264 (the web viewer's, as tests/lib/rfbclient has them)
ENCODINGS = rfbclient.NOVNC


class Failed(RuntimeError):
    pass


def beanjar(*argv, timeout=120):
    return hostshell.run([BEANJAR, *argv], timeout)


def luna(name, uri, payload, timeout=60):
    r = hostshell.shell(
        BEANJAR, name, f"luna-send -n 1 -w 30000 {AM}{uri} '{json.dumps(payload)}'", timeout
    )
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        return {}


def foreground(name):
    return luna(name, "getForegroundAppInfo", {}).get("appId", "")


class Sampler:
    """Samples the host every soak.INTERVAL s into the current segment's list."""

    def __init__(self):
        self.segments = {}
        self.current = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        nxt = time.monotonic()
        while not self.stop.is_set():
            if self.current is not None:
                self.segments[self.current].append(soak.take())
            nxt += soak.INTERVAL
            self.stop.wait(max(0.0, nxt - time.monotonic()))

    def segment(self, name):
        self.segments.setdefault(name, [])
        self.current = name

    def close(self):
        self.stop.set()
        self.thread.join(10)


class Drain:
    """A `beanjar vnc ...pipe` process on a socketpair end, its input one line (the stream's
    request) and its output read and dropped: a web viewer's stream with nothing drawn."""

    def __init__(self, name, verb, request):
        mine, theirs = socket.socketpair()
        self.sock = mine
        self.proc = subprocess.Popen(
            [BEANJAR, "vnc", verb, name], stdin=theirs, stdout=theirs, stderr=subprocess.DEVNULL
        )
        theirs.close()
        self.bytes = 0
        self.thread = None
        if request:
            mine.sendall(request)
            self.thread = threading.Thread(target=self.read, daemon=True)
            self.thread.start()

    def read(self):
        try:
            while True:
                chunk = self.sock.recv(1 << 16)
                if not chunk:
                    return
                self.bytes += len(chunk)
        except OSError:
            return

    def alive(self):
        return self.proc.poll() is None

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass
        if self.proc.poll() is None:
            self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


class Remote:
    """beanjar-vnc and the pipes of a web viewer: the picture over RFB (continuous updates), the
    video and the audio streams."""

    def __init__(self, name):
        self.name = name
        self.rfb = self.pipes = None
        self.rfb_proc = None

    def open(self):
        # any free port: the pipes reach the server through beanjar, and a host may have
        # another VNC server on *:5900 (the Pi 5's libvirt VM)
        beanjar("vnc", "start", self.name, "--port", "0")
        time.sleep(3)
        self.rfb_proc = Drain(self.name, "pipe", None)
        self.rfb = rfbclient.Rfb(self.rfb_proc.sock, ENCODINGS)
        self.pipes = [
            Drain(self.name, "video-pipe", b"h264\n"),
            Drain(self.name, "audio-pipe", b"opus\n"),
        ]

    def check(self):
        for p in [self.rfb_proc, *self.pipes]:
            if not p.alive():
                raise Failed("a pipe process exited")
        if self.rfb.error:
            raise Failed(f"the RFB client stopped: {self.rfb.error}")

    def facts(self):
        return {
            "rfb_updates": self.rfb.updates,
            "rfb_bytes": self.rfb.bytes,
            "video_bytes": self.pipes[0].bytes,
            "audio_bytes": self.pipes[1].bytes,
        }

    def close(self):
        for p in [*(self.pipes or []), self.rfb_proc]:
            if p:
                p.close()
        try:
            beanjar("vnc", "stop", self.name)
        except hostshell.HostCommandError:
            pass


class Local:
    """The local front end: a headless viewer."""

    def __init__(self, name):
        self.name = name
        self.pid = None

    def open(self):
        r = beanjar(
            "viewer", "open", self.name, "--json", "--headless", "--no-audio", "--media-silent",
            "--tv-volume", "follow", "--size", "960x540",
        )  # fmt: skip
        self.pid = int(json.loads(r.stdout)["viewer"])
        time.sleep(3)
        self.check()

    def check(self):
        try:
            os.kill(self.pid, 0)
        except OSError:
            raise Failed("the viewer exited") from None

    def facts(self):
        return {}

    def close(self):
        try:
            beanjar("viewer", "close", self.name, timeout=60)
        except hostshell.HostCommandError:
            pass


def hold(front, seconds, stop):
    """Wait seconds, checking the front end and the process stop flag every 5 s."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if stop():
            raise Failed("interrupted")
        front.check()
        time.sleep(min(5, max(0.0, end - time.monotonic())))


def play(name, seconds):
    """Launch the test app looping its clip and wait until it is in front."""
    params = {"mode": "web", "cases": CASE, "seconds": int(seconds) + 120, "loop": True}
    luna(name, "launch", {"id": APP, "params": params})
    for _ in range(30):
        if foreground(name) == APP:
            return
        time.sleep(2)
    raise Failed(f"the test app is not in front after its launch (front: {foreground(name)!r})")


def close_app(name):
    luna(name, "closeByAppId", {"id": APP})
    time.sleep(5)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("name")
    ap.add_argument("--minutes", type=float, default=30.0)
    ap.add_argument("--out", default=".")
    a = ap.parse_args()
    seg_s = a.minutes * 60 / len(soak.SEGMENTS)
    os.makedirs(a.out, exist_ok=True)
    stopped = []
    signal.signal(signal.SIGTERM, lambda *_: stopped.append(1))
    first = soak.take()
    if len(soak.processes().get("qemu", [])) != 1:
        print(f"FAIL: {len(soak.processes().get('qemu', []))} QEMU processes on this host, not one")
        return 1
    sampler = Sampler()
    sampler.thread.start()
    facts = {}
    front = None
    try:
        close_app(a.name)  # idle at Home to begin with
        for kind, cls in (("remote", Remote), ("local", Local)):
            front = cls(a.name)
            front.open()
            if kind == "remote":
                # the guest's first video touches memory it has not touched since boot: play before
                # the first sample, so that the first segment is not a fill
                print(f"pre-roll: {PREROLL} s of the looping video, not sampled", flush=True)
                play(a.name, seg_s + PREROLL)
                hold(front, PREROLL, lambda: bool(stopped))
                close_app(a.name)
            for what in ("video", "home"):
                seg = f"{kind}-{what}"
                if what == "video":
                    play(a.name, seg_s)
                else:
                    close_app(a.name)
                sampler.segment(seg)
                print(f"{seg}: {seg_s:.0f} s", flush=True)
                hold(front, seg_s, lambda: bool(stopped))
                if what == "video" and foreground(a.name) != APP:
                    raise Failed(f"{seg}: the test app left the front")
                facts[seg] = dict(front.facts(), procs=soak.names())
            sampler.current = None
            front.close()
            front = None
    except (Failed, hostshell.HostCommandError) as e:
        print(f"FAIL: {e}")
        return 1
    finally:
        sampler.close()
        if front:
            front.close()
        try:
            close_app(a.name)
        except hostshell.HostCommandError:
            pass
        with open(os.path.join(a.out, "samples.json"), "w") as f:
            json.dump({"start": first, "segments": sampler.segments, "facts": facts}, f)
    ok, lines, _results, bad = soak.judge(sampler.segments)
    print("\n".join(lines))
    for seg, f in facts.items():
        print(f"{seg}: { {k: v for k, v in f.items() if k != 'procs'} }")
        for line in f.get("procs", []):
            print(f"{seg}:   process {line}")
    if ok:
        print(f"PASS: no process grows past its limit over {a.minutes:g} min ({len(lines)} slopes)")
        return 0
    print("FAIL: " + "; ".join(bad))
    return 1


if __name__ == "__main__":
    sys.exit(main())
