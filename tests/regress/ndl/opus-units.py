#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The audio packets of an Ogg Opus file, each behind its little-endian u32 length, without the
OpusHead and OpusTags packets (RFC 3533's pages, RFC 7845): what ndlcheck's Opus runs play.

opus-units.py IN.ogg OUT
"""

import struct
import sys


def packets(data):
    """The packets of a single-stream Ogg file."""
    at, packet = 0, b""
    while at < len(data):
        if data[at : at + 4] != b"OggS" or at + 27 > len(data):
            raise ValueError(f"no Ogg page at {at}")
        lacing = data[at + 27 : at + 27 + data[at + 26]]
        at += 27 + len(lacing)
        for n in lacing:
            packet += data[at : at + n]
            at += n
            if n < 255:
                yield packet
                packet = b""


def units(data):
    out = list(packets(data))
    if len(out) < 3 or not out[0].startswith(b"OpusHead") or not out[1].startswith(b"OpusTags"):
        raise ValueError("not an Ogg Opus file")
    return b"".join(struct.pack("<I", len(p)) + p for p in out[2:])


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    with open(sys.argv[1], "rb") as f:
        body = units(f.read())
    with open(sys.argv[2], "wb") as f:
        f.write(body)
