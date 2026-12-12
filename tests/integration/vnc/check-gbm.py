#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""beanjar-vnc's GBM frames end to end (host/vnc/frames.c, and main.c's and video.c's paths for
them; docs/dev/architecture/vnc.md, "GBM frames") against the stand-in QEMU display
(tests/fakes/fake-qemu.py --dmabuf, GL scanouts in GBM buffers), no VM, no window.

    check-gbm.py BEANJAR_VNC

beanjar-vnc runs with --frames gbm, and with --frames memory as the control; each run has an RFB
client on the --local socket (Raw rectangles, drawn into a framebuffer) and a video client
(x264, decoded with ffmpeg). The picture is fake-qemu's: blue, a white box in the middle, and
in the top eighth a cyan bar, which is in a different place in each of the K buffers flipped in
turn. Checks, each against the picture computed here (within TOLERANCE in each channel, since
the GPU's compose blends a box's edge pixels a little):

1. One buffer (a still picture): the log names the render node (gbm) or not (memory); the RFB
   client's first picture and the video's decoded keyframe are the picture, the right way up; the
   frames composed but unchanged are counted (the GPU's tile comparison) and are not sent: the
   client gets a few updates, not one a frame.
2. Three buffers (the bar moves): every picture the RFB client holds between updates is exactly
   one of the three pictures, never a mixture; it sees all three, with updates at the frame rate
   and some frames unchanged between flips; the video client's decoded frames below the bar's
   eighth are the picture.
3. gbm with BEANJAR_VNC_SWSCALE=1 (the still picture only): the video socket reads the GBM frame's
   mapping and swscale converts it, which the GPU's NV12 of 1 and 2 never does; its decoded frame
   is the picture.
4. SIGTERM ends it with status 0 and, in gbm, the "put off" line; nothing but the picture's
   buffers: no error line in the log.

Skipped (exit 77) without a render node or libgbm, or without ffmpeg.
"""

import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

TOP = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "lib"))
import loopback  # noqa: E402
import videostream as vs  # noqa: E402
from rfbclient import Rfb  # noqa: E402

VNC = sys.argv[1]
W, H = 602, 338
BLUE, WHITE, CYAN = (32, 128, 192), (255, 255, 255), (0, 255, 255)
RAW = [0, -313, -224]  # Raw, continuous updates, LastRect
TOLERANCE = 8
SAMPLES = len(range(0, H, 3)) * len(range(0, W, 5))  # video_off's
BELOW = len(range(0, H - H // 8 - 8, 3)) * len(range(0, W, 5))  # and the rows below the bar
VIDEO_TOLERANCE = 24  # H.264's, at 2 Mbit/s on a flat picture


def fail(message):
    sys.exit(f"check-gbm: {message}")


def expected(index, buffers):
    """fake-qemu --dmabuf's buffer index of buffers: rows of (R, G, B) pixels, top row first."""
    x0 = (W - W // 8) * index // max(buffers - 1, 1)
    x1 = x0 + W // 8
    rows = []
    bx0, bx1, by0, by1 = W * 3 // 8, W * 5 // 8, H * 3 // 8, H * 5 // 8
    for y in range(H):
        row = [BLUE] * W
        if by0 <= y < by1:
            row[bx0:bx1] = [WHITE] * (bx1 - bx0)
        if y < H // 8:
            row[x0:x1] = [CYAN] * (x1 - x0)
        rows.append(row)
    return rows


def planes(rows):
    """rows of (R, G, B) pixels as each row's B, G and R bytes, for off."""
    return [(bytes(p[2] for p in r), bytes(p[1] for p in r), bytes(p[0] for p in r)) for r in rows]


def off(fb, rows, tolerance=TOLERANCE):
    """How many pixels of the RFB client's framebuffer (B, G, R, X bytes) differ from rows (planes of
    them) by more than tolerance in a channel; the rows that are equal are not looked at."""
    n = 0
    for y, (b, g, r) in enumerate(rows):
        line = fb[y * W * 4 : (y + 1) * W * 4]
        got = (line[0::4], line[1::4], line[2::4])
        if got == (b, g, r):
            continue
        n += sum(
            1
            for x in range(W)
            if abs(got[0][x] - b[x]) > tolerance
            or abs(got[1][x] - g[x]) > tolerance
            or abs(got[2][x] - r[x]) > tolerance
        )
    return n


def video_off(frame, rows):
    """As off, for a decoded frame (R, G, B bytes), on every 5th pixel of every 3rd row."""
    n = 0
    for y in range(0, H, 3):
        for x in range(0, W, 5):
            p = (y * W + x) * 3
            if any(abs(frame[p + c] - rows[y][x][c]) > VIDEO_TOLERANCE for c in range(3)):
                n += 1
    return n


def stats(vnc, log):
    """beanjar-vnc's SIGUSR1 line, as a dict of ints."""
    seen = open(log).read().count("beanjar-vnc: stats ")
    vnc.send_signal(signal.SIGUSR1)
    for _ in range(100):
        lines = [x for x in open(log).read().splitlines() if "beanjar-vnc: stats " in x]
        if len(lines) > seen:
            return {k: int(v) for k, v in (x.split("=", 1) for x in lines[-1].split()[2:])}
        time.sleep(0.02)
    fail("no stats line on SIGUSR1")


def run(mode, buffers, seconds):
    swscale = mode.endswith("-swscale")
    mode = mode.split("-")[0]
    """beanjar-vnc --frames mode against fake-qemu --dmabuf --buffers buffers: (the RFB pictures,
    the first and the last, and every distinct one seen; the video's decoded frames; the counters
    before and after; the log; the exit status)."""
    d = tempfile.mkdtemp(prefix="check-gbm-")
    procs = []
    try:
        fake_log = open(os.path.join(d, "fake-qemu.log"), "w")
        fake = subprocess.Popen([sys.executable, os.path.join(TOP, "tests/fakes/fake-qemu.py"), d,
                                 "--size", f"{W}x{H}", "--dmabuf", "--buffers", str(buffers),
                                 "--rate", "30"], stderr=fake_log)  # fmt: skip
        procs.append(fake)
        for _ in range(200):
            if os.path.exists(os.path.join(d, "ready")):
                break
            if fake.poll() is not None:
                if fake.returncode == 77:
                    print("check-gbm: skipped: no render node or libgbm")
                    sys.exit(77)
                fail(f"fake-qemu exited {fake.returncode}: {open(fake_log.name).read()}")
            time.sleep(0.05)
        else:
            fail("fake-qemu did not start")
        log = os.path.join(d, "vnc.log")
        local, video = os.path.join(d, "rfb.sock"), os.path.join(d, "video.sock")
        with open(log, "w") as out:
            vnc = subprocess.Popen(
                [VNC, f"unix:path={d}/dbus.sock", "--listen", loopback.ADDRESS, "--port",
                 str(loopback.port()), "--size", f"{W}x{H}", "--fps", "30", "--no-media",
                 "--native-cursor", "--frames", mode, "--local", local, "--video-local", video,
                 "--video-encoder", "x264"], stdout=out, stderr=subprocess.STDOUT,
                env=dict(os.environ, **({"BEANJAR_VNC_SWSCALE": "1"} if swscale else {})))  # fmt: skip
        procs.append(vnc)
        for _ in range(200):
            if "beanjar-vnc: ready" in open(log).read():
                break
            if vnc.poll() is not None:
                fail(f"beanjar-vnc exited {vnc.returncode}: {open(log).read()[-800:]}")
            time.sleep(0.05)
        else:
            fail("beanjar-vnc not ready")
        text = open(log).read()
        for line in text.splitlines():
            if "GBM buffers on" in line:
                print(f"check-gbm: {line.split('frames: ', 1)[1]}")
        if mode == "gbm" and "no GBM buffers" in text:
            print(
                "check-gbm: skipped: " + [x for x in text.splitlines() if "no GBM buffers" in x][0]
            )
            sys.exit(77)
        open(os.path.join(d, "animate"), "w").close()
        client = Rfb(local, RAW, framebuffer=True)
        v = socket.socket(socket.AF_UNIX)
        v.connect(video)
        v.sendall(b"h264 bitrate=2000\n")
        v.settimeout(0.05)
        stream = b""
        pictures, first = [], None
        before = stats(vnc, log)
        u0 = client.picture()[1]
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                stream += v.recv(1 << 20)
            except TimeoutError:
                pass
            fb, n = client.picture()
            if n and first is None:
                first = (fb, n)
            if n and (not pictures or pictures[-1][0] != fb):
                pictures.append((fb, n))
        after = stats(vnc, log)
        after["client_updates"] = client.picture()[1] - u0
        if client.error:
            fail(f"the RFB client: {client.error}")
        header, body = vs.header(stream)
        units, _rest = vs.units(body)
        if not units or not units[0][0]:
            fail("the video's first unit is not a keyframe")
        frames, complaints = vs.decode(b"".join(u[2] for u in units), W, H)
        if complaints:
            fail(f"ffmpeg: {complaints}")
        client.close()
        v.close()
        vnc.send_signal(signal.SIGTERM)
        try:
            status = vnc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            fail("beanjar-vnc did not end on SIGTERM")
        return first, pictures, frames, before, after, open(log).read(), status
    finally:
        for p in reversed(procs):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
        shutil.rmtree(d, ignore_errors=True)


def main():
    if not shutil.which("ffmpeg"):
        print("check-gbm: skipped: no ffmpeg")
        sys.exit(77)
    problems = []
    for mode in ("gbm", "memory", "gbm-swscale"):  # the last: video.c's mapping of a GBM frame
        # 1. a still picture
        first, pictures, frames, b, a, log, status = run(mode, 1, 2.5)
        want = expected(0, 1)
        named = "GBM buffers on /dev/dri/renderD" in log
        gbm = mode.startswith("gbm")
        updates = a["client_updates"]
        renders, unchanged = a["renders"] - b["renders"], a["unchanged"] - b["unchanged"]
        bad_first = off(pictures[-1][0], planes(want)) if pictures else -1
        bad_video = [video_off(f, want) for f in frames]
        print(f"{mode}, still: log names the node {named}; last picture {bad_first} pixels off; "
              f"{len(frames)} video frames, last {bad_video[-1:]} of {SAMPLES} samples off; "
              f"{renders} renders, {unchanged} unchanged, {updates} client updates")  # fmt: skip
        if named != gbm:
            problems.append(f"{mode}: the log {'does not name' if gbm else 'names'} GBM buffers")
        if bad_first != 0:
            problems.append(f"{mode}: the last RFB picture has {bad_first} pixels off")
        if not frames or bad_video[-1] > SAMPLES // 100:
            problems.append(
                f"{mode}: the video's pictures {bad_video[:1]}..{bad_video[-1:]} samples off"
            )
        if gbm and (unchanged < renders // 2 or renders < 20 or updates > 8):
            problems.append(
                f"{mode}: still picture: {renders} renders, {unchanged} unchanged, {updates} updates"
            )
        if mode.endswith("-swscale"):
            if "swscale converts" not in log:
                problems.append(f"{mode}: the log does not say swscale converts")
            if status != 0:
                problems.append(f"{mode}: exit status {status}")
            continue
        # 2. a moving bar
        first, pictures, frames, b, a, log, status = run(mode, 3, 3)
        wants = [expected(i, 3) for i in range(3)]
        planed = [planes(w) for w in wants]
        seen, strays = set(), 0
        for fb, _n in pictures:
            which = [i for i, w in enumerate(planed) if off(fb, w) == 0]
            if which:
                seen.add(which[0])
            elif seen:  # the first picture may be the blank one before the scanout
                strays += 1
        below = wants[0][H // 8 + 8 :]  # the rows under the bar
        bad_video = [sum(1 for y in range(0, H - H // 8 - 8, 3) for x in range(0, W, 5)
                         if any(abs(f[((y + H // 8 + 8) * W + x) * 3 + c] - below[y][x][c]) > VIDEO_TOLERANCE
                                for c in range(3))) for f in frames]  # fmt: skip
        updates = a["client_updates"]
        renders, unchanged = a["renders"] - b["renders"], a["unchanged"] - b["unchanged"]
        print(f"{mode}, moving: {len(pictures)} distinct pictures, {strays} not one of the three, "
              f"buffers seen {sorted(seen)}; {len(frames)} video frames, last {bad_video[-1:]} "
              f"samples off below the bar; {renders} renders, {unchanged} unchanged, {updates} client "
              f"updates; exit {status}")  # fmt: skip
        if strays or seen != {0, 1, 2}:
            problems.append(
                f"{mode}: moving: {strays} pictures not one of the three, saw {sorted(seen)}"
            )
        if not frames or bad_video[-1] > BELOW // 100:
            problems.append(
                f"{mode}: moving: the video's last picture differs below the bar ({bad_video[-1:]} samples)"
            )
        if updates < 20 or renders < 40:
            problems.append(f"{mode}: moving: {updates} updates, {renders} renders in 3 s")
        # 3. the end
        if status != 0:
            problems.append(f"{mode}: exit status {status}")
        bad_lines = [x for x in log.splitlines() if "failed" in x or "cannot" in x or "Error" in x]
        if bad_lines:
            problems.append(f"{mode}: log: {bad_lines[:3]}")
        if gbm and "renders put off with every buffer in use" not in log:
            problems.append("gbm: no 'put off' line at the end")
    if problems:
        fail("; ".join(problems))
    print("ok")


if __name__ == "__main__":
    main()
