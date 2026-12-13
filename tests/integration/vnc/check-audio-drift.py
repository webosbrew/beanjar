#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""beanjar-vnc's guest audio follows the guest's clock: a sound card that runs slow or fast against
real time (tests/fakes/fake-qemu.py --audio --audio-speed) plays without a gap, at a pitch that
moves by the drift and no more (pcm-out's drift compensation, +-2 %).

    check-audio-drift.py BEANJAR_VNC [--seconds S] [--speeds 0.985,1.015,1.0] [--level DB]

For each speed it reads the "pcm" stream for S seconds (default 60) of a -30 dBFS tone, and counts
the gaps (runs of digital silence in the tone, which is what a drained FIFO's padding is), the
guest FIFO's underruns and overflow drops from beanjar-vnc's own counters, the pitch ratio (the
tone's measured frequency over 1 kHz) and the resample ratio's range after the first 10 s. It
passes when there is no gap, no underrun, no drop, the rate ratio stays within 2 % of the drift
(1.0 within 1 % for a source at exactly the host clock) and the pitch ratio is the speed
within 0.5 %.
"""

import argparse
import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "lib"))
import audiostream  # noqa: E402
import loopback  # noqa: E402

TOP = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
FAKE = os.path.join(TOP, "tests", "fakes", "fake-qemu.py")
GAP = 48  # frames of exact zero in a row (1 ms): the tone at -30 dBFS never holds still that long


def fail(msg):
    print(f"check-audio-drift: {msg}", file=sys.stderr)
    sys.exit(1)


def gaps(pcm):
    """(count of gaps, longest in ms) in s16le stereo pcm, past the first second (the prefill's)."""
    pcm = pcm[audiostream.RATE * 4 :]
    n = len(pcm) // 4
    left = struct.unpack(f"<{n * 2}h", pcm[: n * 4])[0::2]
    count = longest = run = 0
    for v in left:
        if v == 0:
            run += 1
            continue
        if run >= GAP:
            count += 1
            longest = max(longest, run)
        run = 0
    if run >= GAP:
        count += 1
        longest = max(longest, run)
    return count, longest * 1000 / audiostream.RATE


def pitch(pcm):
    """The tone's frequency: cycles between the first and last upward zero crossing (each placed
    by interpolation) over their span, past the first second."""
    pcm = pcm[audiostream.RATE * 4 :]
    n = len(pcm) // 4
    left = struct.unpack(f"<{n * 2}h", pcm[: n * 4])[0::2]
    ups = [i + -a / (b - a) for i, (a, b) in enumerate(zip(left, left[1:])) if a < 0 <= b]
    return audiostream.RATE * (len(ups) - 1) / (ups[-1] - ups[0])


def read_stream(path, seconds):
    """The body of the pcm stream read from the socket at path for seconds."""
    with socket.socket(socket.AF_UNIX) as c:
        c.connect(path)
        c.sendall(b"pcm\n")
        c.settimeout(5)
        data = b""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            chunk = c.recv(65536)
            if not chunk:
                break
            data += chunk
    return audiostream.header(data, "pcm")


def run(vnc_path, speed, seconds, level, tmp):
    """(gaps, longest gap ms, pitch ratio, counters) for one run against a sound card at speed."""
    d = os.path.join(tmp, f"speed-{speed}")
    os.mkdir(d)
    fake = subprocess.Popen(
        [
            sys.executable,
            FAKE,
            d,
            "--audio",
            "--audio-speed",
            str(speed),
            "--audio-level",
            str(level),
        ]
    )
    vnc = None
    try:
        for _ in range(100):
            if os.path.exists(os.path.join(d, "ready")):
                break
            time.sleep(0.05)
        else:
            fail("fake-qemu did not start")
        sock = os.path.join(d, "audio.sock")
        log = open(os.path.join(d, "vnc.log"), "w")
        vnc = subprocess.Popen(
            [vnc_path, f"unix:path={d}/dbus.sock", "--listen", loopback.ADDRESS, "--port",
             str(loopback.port()), "--size", "960x540", "--no-media", "--audio-local", sock],
            stdout=log, stderr=subprocess.STDOUT,
        )  # fmt: skip
        for _ in range(100):
            if "beanjar-vnc: ready" in open(log.name).read():
                break
            if vnc.poll() is not None:
                fail(f"beanjar-vnc exited {vnc.returncode}: {open(log.name).read()}")
            time.sleep(0.1)
        else:
            fail("beanjar-vnc not ready")
        time.sleep(0.5)
        pcm = audiostream.to_pcm(read_stream(sock, seconds), "pcm")
        vnc.send_signal(signal.SIGTERM)
        vnc.wait(timeout=10)
        vnc = None
        log.close()
        text = open(log.name).read()
        line = next((x for x in text.splitlines() if x.startswith("audio out: blocks=")), "")
        counters = dict(kv.split("=", 1) for kv in line.split()[2:] if "=" in kv)
        count, longest = gaps(pcm)
        return (
            count,
            longest,
            pitch(pcm) / audiostream.TONE_HZ,
            counters,
            len(pcm) / 4 / audiostream.RATE,
        )
    finally:
        if vnc and vnc.poll() is None:
            vnc.kill()
            vnc.wait()
        fake.send_signal(signal.SIGTERM)
        fake.wait(timeout=10)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("vnc")
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--speeds", default="0.985,1.015,1.0")
    ap.add_argument("--level", type=float, default=-30)
    ap.add_argument("--report", action="store_true", help="print the numbers, judge nothing")
    args = ap.parse_args()
    tmp = tempfile.mkdtemp(prefix="check-audio-drift-")
    bad = []
    for speed in (float(x) for x in args.speeds.split(",")):
        count, longest, ratio, c, secs = run(args.vnc, speed, args.seconds, args.level, tmp)
        print(
            f"audio drift: source x{speed}: {secs:.1f} s read, {count} gaps (longest {longest:.0f} ms), "
            f"underruns={c.get('guest_underruns')} dropped={c.get('guest_dropped')} "
            f"overflow={c.get('guest_overflow')} rate_adj={c.get('rate_adj')} "
            f"last={c.get('rate_adj_last')}, pitch x{ratio:.4f}"
        )
        if args.report:
            continue
        if secs < args.seconds * 0.9:
            bad.append(f"x{speed}: only {secs:.1f} s of audio")
        if count or c.get("guest_underruns") != "0":
            bad.append(f"x{speed}: {count} gaps, {c.get('guest_underruns')} underruns")
        if c.get("guest_dropped") != "0" or c.get("guest_overflow") != "0":
            bad.append(
                f"x{speed}: the FIFO dropped {c.get('guest_dropped')} / overflowed {c.get('guest_overflow')}"
            )
        # the pitch is the drift: the tone's cycles per real second against the nominal 1 kHz
        if abs(ratio - speed) > 0.005:
            bad.append(f"x{speed}: pitch x{ratio:.4f}")
        lo, hi = (float(v) for v in c["rate_adj"].strip("[]").split(","))
        if min(lo, hi) < -0.02 - 1e-9 or max(lo, hi) > 0.02 + 1e-9:
            bad.append(f"x{speed}: rate adjustment {c['rate_adj']} beyond 2 %")
        if speed == 1.0 and max(abs(lo), abs(hi)) > 0.01:
            bad.append(f"x1.0: rate adjustment {c['rate_adj']}, not 1.0 within 1 %")
    if bad:
        fail("; ".join(bad))
    print("audio drift: ok")


if __name__ == "__main__":
    main()
