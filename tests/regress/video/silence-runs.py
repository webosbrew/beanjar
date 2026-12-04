#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Count drop-outs in a viewer recording (media.wav: 32-bit float stereo, 48 kHz): runs of exact
digital silence, both channels 0.0, from 0.5 ms to 50 ms long, with sound on both sides (a sample
within 26 dB of the recording's peak in the 5 ms before and the 5 ms after: the TV's volume
scales the recording). The pauses between a clip's tones are longer, and the silence before and
after the sound has no sound on one side.

    silence-runs.py [--list] WAV...

Prints one line per file: its runs, their total and longest length; --list adds each run's start
and length. Exits 1 when any file has a run, 2 when one cannot be read."""

import argparse
import array
import struct
import sys

RATE = 48000
MIN_RUN = RATE // 2000  # 0.5 ms
MAX_RUN = RATE // 20  # 50 ms
SIDE = RATE // 200  # 5 ms
LOUD = 0.05  # of the peak: -26 dB


def samples(path):
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAV file")
    pos, fmt, body = 12, None, None
    while pos + 8 <= len(data):
        tag, size = data[pos : pos + 4], struct.unpack_from("<I", data, pos + 4)[0]
        chunk = data[pos + 8 : pos + 8 + size]
        if tag == b"fmt ":
            fmt = struct.unpack_from("<HHIIHH", chunk)
        elif tag == b"data":
            body = data[pos + 8 :] if size == 0 else chunk  # a recording cut short says 0
        pos += 8 + size + (size & 1)
        if tag == b"data" and size == 0:
            break
    if not fmt or body is None:
        raise ValueError("no fmt or data chunk")
    code, channels, rate, _, _, bits = fmt
    if code != 3 or channels != 2 or rate != RATE or bits != 32:
        raise ValueError(f"format {code}, {channels} ch, {rate} Hz, {bits} bit: want float stereo")
    a = array.array("f")
    a.frombytes(body[: len(body) // 8 * 8])
    if sys.byteorder != "little":
        a.byteswap()
    return a


def runs(a):
    """(start frame, length) of each drop-out"""
    frames = len(a) // 2
    floor = LOUD * max((abs(x) for x in a), default=0.0)
    loud = bytearray(frames)
    for i in range(frames):
        if abs(a[2 * i]) > floor or abs(a[2 * i + 1]) > floor:
            loud[i] = 1
    found, i = [], 0
    while i < frames:
        if a[2 * i] != 0.0 or a[2 * i + 1] != 0.0:
            i += 1
            continue
        j = i
        while j < frames and a[2 * j] == 0.0 and a[2 * j + 1] == 0.0:
            j += 1
        n = j - i
        if (
            MIN_RUN <= n <= MAX_RUN
            and i > 0
            and j < frames
            and any(loud[max(0, i - SIDE) : i])
            and any(loud[j : j + SIDE])
        ):
            found.append((i, n))
        i = j
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--list", action="store_true", help="each run's start and length")
    ap.add_argument("wav", nargs="+")
    args = ap.parse_args()
    status = 0
    for path in args.wav:
        try:
            found = runs(samples(path))
        except (OSError, ValueError, struct.error) as e:
            print(f"{path}: {e}", file=sys.stderr)
            status = 2
            continue
        total = sum(n for _, n in found)
        longest = max((n for _, n in found), default=0)
        print(
            f"{path}: {len(found)} runs, {total * 1000 / RATE:.1f} ms in all, "
            f"longest {longest * 1000 / RATE:.1f} ms"
        )
        if args.list:
            for i, n in found:
                print(f"  {i / RATE:.3f} s {n * 1000 / RATE:.1f} ms")
        if found and not status:
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
