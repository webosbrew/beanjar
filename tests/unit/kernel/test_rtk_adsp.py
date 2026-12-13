#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""rtk.ko's audio CPU stand-in without a kernel: adsp-core.c built for the host as a shared
library and driven through ctypes, its memory a byte array by physical address."""

import ctypes
import struct
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[3] / "guest/kernel/modules/rtk"
AO_PINS = 6
PCM_RINGS = 8
READERS = 4


class Ring(ctypes.Structure):
    _fields_ = [
        ("hdr", ctypes.c_uint32),
        ("begin", ctypes.c_uint32),
        ("size", ctypes.c_uint32),
        ("wp", ctypes.c_uint32),
        ("readers", ctypes.c_uint32),
        ("rp", ctypes.c_uint32 * READERS),
    ]


class In(ctypes.Structure):
    _fields_ = [
        ("bs", Ring),
        ("cmd", Ring),
        ("format", ctypes.c_uint32 * 12),
        ("have_format", ctypes.c_bool),
        ("have_pts", ctypes.c_bool),
        ("pts", ctypes.c_uint64),
        ("skipped", ctypes.c_uint32),
    ]


class Au(ctypes.Structure):
    _fields_ = [
        ("buf", ctypes.c_void_p),
        ("cap", ctypes.c_uint32),
        ("len", ctypes.c_uint32),
        ("has_pts", ctypes.c_bool),
        ("pts", ctypes.c_uint64),
    ]


NONE, FORMAT, AU, FLUSH, EOS, ERROR = range(6)


RW = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_bool
)


class Mem(ctypes.Structure):
    _fields_ = [("ctx", ctypes.c_void_p), ("rw", RW)]


class Store:
    """Physical memory from BASE: rings are made in it as librpccore's constructor makes them."""

    BASE = 0x10000000

    def __init__(self, size=1 << 20):
        self.data = bytearray(size)
        self.next = self.BASE
        self._rw = RW(self.rw)
        self.mem = Mem(None, self._rw)

    def rw(self, _ctx, pa, buf, n, write):
        off = pa - self.BASE
        if off < 0 or off + n > len(self.data):
            return -5
        if write:
            self.data[off : off + n] = ctypes.string_at(buf, n)
        else:
            ctypes.memmove(buf, bytes(self.data[off : off + n]), n)
        return 0

    def alloc(self, n):
        pa, self.next = self.next, self.next + (n + 63) // 64 * 64
        return pa

    def word(self, pa, value=None):
        off = pa - self.BASE
        if value is None:
            return struct.unpack(">I", self.data[off : off + 4])[0]
        self.data[off : off + 4] = struct.pack(">I", value)

    def ring(self, size, readers=1):
        hdr, data = self.alloc(64), self.alloc(size)
        self.word(hdr + 4, data)
        self.word(hdr + 8, size)
        self.word(hdr + 0x10, data)
        self.word(hdr + 0x14, readers)
        for i in range(readers):
            self.word(hdr + 0x20 + 4 * i, data)
        return Ring(hdr=hdr)

    def read(self, pa, n):
        off = pa - self.BASE
        return bytes(self.data[off : off + n])


@pytest.fixture(scope="module")
def core(tmp_path_factory):
    out = tmp_path_factory.mktemp("adsp") / "adsp-core.so"
    subprocess.run(
        [
            "cc",
            "-std=gnu11",
            "-Wall",
            "-Werror",
            "-shared",
            "-fPIC",
            "-o",
            str(out),
            str(MODULE / "adsp-core.c"),
        ],
        check=True,
    )
    lib = ctypes.CDLL(str(out))
    P, M, R = ctypes.c_void_p, ctypes.POINTER(Mem), ctypes.POINTER(Ring)
    sigs = {
        "adsp_pin_get": ([P, P], ctypes.c_int),
        "adsp_pin_put": ([P, ctypes.c_uint32, P], ctypes.c_bool),
        "adsp_pins_drop": ([P, P], None),
        "adsp_ring_load": ([M, R], ctypes.c_int),
        "adsp_ring_avail": ([R, ctypes.c_uint32], ctypes.c_uint32),
        "adsp_ring_room": ([R], ctypes.c_uint32),
        "adsp_ring_put": ([M, R, P, ctypes.c_uint32], ctypes.c_int),
        "adsp_ring_get": ([M, R, ctypes.c_uint32, P, ctypes.c_uint32], ctypes.c_int),
        "adsp_ring_drain": ([M, R, ctypes.c_uint32], ctypes.c_int),
        "adsp_ring_follow": ([M, R, ctypes.c_uint32, ctypes.c_uint32], ctypes.c_int),
        "adsp_msg_format": ([M, R, ctypes.c_uint32, P], ctypes.c_int),
        "adsp_pcm_frame": (
            [M, R, ctypes.c_uint32, R, P, ctypes.c_uint32, ctypes.c_uint64],
            ctypes.c_int,
        ),
        "adsp_msg_eos": ([M, R], ctypes.c_int),
        "adsp_in_next": ([M, ctypes.POINTER(In), ctypes.POINTER(Au)], ctypes.c_int),
        "adsp_caps": ([P, ctypes.c_char_p, ctypes.c_uint32], ctypes.c_int),
        "adsp_wsm": (
            [
                P,
                ctypes.c_uint32,
                ctypes.c_uint16,
                ctypes.c_uint32,
                ctypes.c_int64,
                P,
                ctypes.c_uint32,
                P,
                ctypes.c_uint32,
            ],
            ctypes.c_uint32,
        ),
        "adsp_speaker_map": ([ctypes.c_uint32, ctypes.c_uint32, P], None),
    }
    for name, (args, res) in sigs.items():
        f = getattr(lib, name)
        f.argtypes, f.restype = args, res
    return lib


def test_pcm_in_pins(core):
    """GET_PCM_IN_PIN: the lowest free of six, so the first decoder's gstfocus is 8 (pin 0)."""
    pins = (ctypes.c_void_p * AO_PINS)()
    a, b = ctypes.c_void_p(1), ctypes.c_void_p(2)
    assert core.adsp_pin_get(pins, a) == 0
    assert core.adsp_pin_get(pins, b) == 1
    # type 0x13 from the wrong decoder does not free it; from its own does, and it is reused
    assert not core.adsp_pin_put(pins, 0, b)
    assert core.adsp_pin_put(pins, 0, a)
    assert not core.adsp_pin_put(pins, 0, a)
    assert not core.adsp_pin_put(pins, AO_PINS, a)
    assert core.adsp_pin_get(pins, b) == 0
    # all six taken: none (the audio CPU asserts); closing a file frees what it held
    assert [core.adsp_pin_get(pins, a) for _ in range(4)] == [2, 3, 4, 5]
    assert core.adsp_pin_get(pins, a) == -1
    core.adsp_pins_drop(pins, a)
    assert core.adsp_pin_get(pins, b) == 2


def test_ring_wraps_and_readers(core):
    s = Store()
    r = s.ring(64, readers=2)
    assert core.adsp_ring_load(s.mem, r) == 0 and r.readers == 2
    assert core.adsp_ring_room(r) == 63
    assert core.adsp_ring_put(s.mem, r, b"a" * 40, 40) == 0
    # the writer is held by the reader furthest behind
    buf = ctypes.create_string_buffer(40)
    assert core.adsp_ring_get(s.mem, r, 1, buf, 30) == 0 and buf.raw[:30] == b"a" * 30
    assert core.adsp_ring_avail(r, 0) == 40 and core.adsp_ring_avail(r, 1) == 10
    assert core.adsp_ring_room(r) == 23
    assert core.adsp_ring_put(s.mem, r, b"b" * 24, 24) != 0
    assert core.adsp_ring_follow(s.mem, r, 0, 1) == 0
    assert core.adsp_ring_room(r) == 53
    # across the end: written and read back whole, the header's pointers as the PAs
    assert core.adsp_ring_put(s.mem, r, bytes(range(50)), 50) == 0
    assert s.word(r.hdr + 0x10) == r.begin + (40 + 50) % 64
    assert core.adsp_ring_get(s.mem, r, 0, None, 10) == 0
    assert core.adsp_ring_get(s.mem, r, 0, buf, 40) == 0 and buf.raw[:40] == bytes(range(40))
    # a header not constructed yet (size 0)
    assert core.adsp_ring_load(s.mem, Ring(hdr=s.alloc(64))) != 0
    assert core.adsp_ring_drain(s.mem, r, 1) == 0 and core.adsp_ring_avail(r, 1) == 0


def test_format_and_frames(core):
    """What librpccore's GetAudioInfo and frame reader take: the 84-byte format, then per frame
    planar big-endian s16 << 9 words and {0, 0, bytes, PTS}."""
    s = Store()
    msg = s.ring(4096)
    pcm = (Ring * PCM_RINGS)(*[s.ring(8192, readers=2) for _ in range(PCM_RINGS)])
    for r in [msg, *pcm]:
        assert core.adsp_ring_load(s.mem, r) == 0
    stereo = bytes([1, 2, 0, 0, 0, 0, 0, 0])
    assert core.adsp_msg_format(s.mem, msg, 48000, stereo) == 0
    fmt = struct.unpack(">21I", s.read(msg.begin, 84))
    assert fmt[:4] == (7, 0, 1, 0) and fmt[7] == 48000 and fmt[14] == 2
    assert s.read(msg.begin + 68, 8) == stereo

    samples = (ctypes.c_int16 * 6)(100, -100, 32767, -32768, 0, 1)
    assert core.adsp_pcm_frame(s.mem, pcm, 2, msg, samples, 3, 0x123456789) == 0
    assert struct.unpack(">3i", s.read(pcm[0].begin, 12)) == (100 << 9, 32767 << 9, 0)
    assert struct.unpack(">3i", s.read(pcm[1].begin, 12)) == (-100 << 9, -32768 << 9, 1 << 9)
    assert struct.unpack(">5I", s.read(msg.begin + 84, 20)) == (0, 0, 12, 1, 0x23456789)
    # silence, and no room: nothing is written
    assert core.adsp_pcm_frame(s.mem, pcm, 2, msg, None, 1024, 0) == 0
    assert s.read(pcm[0].begin + 12, 4096) == bytes(4096)
    wp = pcm[0].wp
    assert core.adsp_pcm_frame(s.mem, pcm, 2, msg, None, 1024, 0) != 0
    assert pcm[0].wp == wp and s.word(pcm[0].hdr + 0x10) == wp
    assert core.adsp_msg_eos(s.mem, msg) == 0
    assert struct.unpack(">I", s.read(msg.begin + 84 + 40, 4)) == (3,)


class Feeder:
    """librpccore's side of the input: in-band records stamped with the bitstream's write PA, then
    the bytes."""

    def __init__(self, core, bs_size=256, cmd_size=512):
        self.core, self.s = core, Store()
        self.inp = In(bs=self.s.ring(bs_size), cmd=self.s.ring(cmd_size))
        self.buf = ctypes.create_string_buffer(4096)
        self.au = Au(buf=ctypes.cast(self.buf, ctypes.c_void_p), cap=4096)

    def _put(self, ring, data):
        assert self.core.adsp_ring_load(self.s.mem, ring) == 0
        assert self.core.adsp_ring_put(self.s.mem, ring, data, len(data)) == 0

    def record(self, kind, *words):
        self.core.adsp_ring_load(self.s.mem, self.inp.bs)
        self._put(
            self.inp.cmd,
            struct.pack(f">{3 + len(words)}I", kind, 12 + 4 * len(words), self.inp.bs.wp, *words),
        )

    def data(self, b):
        self._put(self.inp.bs, b)

    def events(self):
        out = []
        while (
            ev := self.core.adsp_in_next(self.s.mem, ctypes.byref(self.inp), ctypes.byref(self.au))
        ) != NONE:
            if ev == AU:
                out.append(
                    (AU, self.buf.raw[: self.au.len], self.au.pts if self.au.has_pts else None)
                )
            else:
                out.append((ev,))
        return out


def opus_unit(payload):
    return b"00wb" + struct.pack("<I", len(payload)) + payload


def test_opus_units_across_the_wrap(core):
    f = Feeder(core)
    f.record(2, 0x2B, 1, 1, 2, 48000, 0, 0, 0, 0)
    assert f.events() == [(FORMAT,)] and f.inp.format[3] == 0x2B and f.inp.format[6] == 2
    got = []
    for i in range(8):  # 8 units of 50 bytes through a 256-byte ring
        payload = bytes([i]) * 50
        f.record(0, 0, 1800 * i)
        f.data(opus_unit(payload))
        got += f.events()
    assert got == [(AU, bytes([i]) * 50, 1800 * i) for i in range(8)]
    # the end: 0x80 zeros, then its record
    f.data(bytes(0x80))
    f.record(3, 0xFFFFFFFF)
    assert f.events() == [(EOS,)]
    assert f.inp.skipped == 0x80


def test_unit_written_later_waits(core):
    f = Feeder(core)
    f.record(2, 0x2B, 1, 1, 2, 48000, 0, 0, 0, 0)
    f.events()
    f.record(0, 0, 900)
    unit = opus_unit(b"x" * 40)
    f.data(unit[:20])
    assert f.events() == []
    f.data(unit[20:])
    assert f.events() == [(AU, b"x" * 40, 900)]


def test_unframed_cut_at_pts(core):
    """ADTS (class 6): bytes as written, each run from a PTS record carrying it."""
    f = Feeder(core)
    f.record(2, 6, 0, 0, 0, 0, 0, 0, 0, 0)
    f.record(0, 0, 100)
    f.data(b"A" * 30)
    f.record(0, 0, 200)
    f.data(b"B" * 20)
    assert f.events() == [(FORMAT,), (AU, b"A" * 30, 100), (AU, b"B" * 20, 200)]


def test_aac_raw_units(core):
    """AAC raw (0x10): "00wb" alone before each unit; the last waits for its end."""
    f = Feeder(core)
    f.record(2, 0x10, 2, 3, 0x1000000, 0, 0, 0, 0, 0)
    f.record(0, 0, 10)
    f.data(b"00wb" + b"a" * 12)
    f.record(0, 0, 20)
    f.data(b"00wb" + b"b" * 9)
    assert f.events() == [(FORMAT,), (AU, b"a" * 12, 10)]
    f.data(b"00wb" + b"c" * 5)  # a unit without a PTS of its own
    assert f.events() == [(AU, b"b" * 9, 20)]
    f.record(3, 1)
    assert f.events() == [(AU, b"c" * 5, None), (EOS,)]


def test_flush_and_bad_record(core):
    f = Feeder(core)
    f.record(2, 0x2B, 1, 1, 2, 48000, 0, 0, 0, 0)
    f.record(0, 0, 5)
    f.data(opus_unit(b"z" * 8))
    f.record(1)
    assert f.events() == [(FORMAT,), (AU, b"z" * 8, 5), (FLUSH,)]
    f._put(f.inp.cmd, struct.pack(">2I", 0, 7))
    assert f.events() == [(ERROR,)]
    assert core.adsp_ring_avail(ctypes.byref(f.inp.cmd), 0) == 0


def caps(core, cls, *words):
    fmt = (ctypes.c_uint32 * 12)(2, 0x30, 0, cls, *words)
    buf = ctypes.create_string_buffer(256)
    return buf.value.decode() if core.adsp_caps(fmt, buf, 256) == 0 else None


def test_caps_for_the_host(core):
    """What host/media/decode/caps.c takes for each format record of the first cut."""
    assert caps(core, 0x2B, 1, 1, 6, 48000) == (
        "audio/x-opus, rate=(int)48000, channels=(int)6, channel-mapping-family=(int)1"
    )
    assert caps(core, 0x2B, 1, 1, 2, 48000).endswith("channel-mapping-family=(int)0")
    assert "stream-format=(string)adts, parsed=(boolean)false" in caps(core, 6, 0)
    assert "stream-format=(string)loas" in caps(core, 6, 1)
    assert caps(core, 0x10, 2, 4) == (
        "audio/mpeg, mpegversion=(int)4, stream-format=(string)raw, rate=(int)44100, channels=(int)2"
    )
    assert caps(core, 1) == "audio/mpeg, mpegversion=(int)1, layer=(int)3, parsed=(boolean)false"
    assert caps(core, 3, 2, 16, 48000) == (
        "audio/x-raw, format=(string)S16LE, layout=(string)interleaved, rate=(int)48000, channels=(int)2"
    )
    # not in the first cut (AC-3, E-AC-3, DTS...), or not describable: the stand-in goes silent
    for refused in ((2,), (10,), (4,), (0x10, 2, 13), (3, 2, 24, 48000), (0x2B, 1, 1, 9, 48000)):
        assert caps(core, *refused) is None


def test_wsm_message(core):
    out = ctypes.create_string_buffer(256)
    n = core.adsp_wsm(out, 256, 3, 5, 123456789, b"abc", 3, b"de", 2)
    assert n == 40 + 5
    magic, kind, flags, size, seq, mono, clock, check = struct.unpack("<IHHIIqqI", out.raw[:36])
    assert (magic, kind, size, seq, mono, clock) == (0x324D5357, 3, 5, 5, 123456789, -(2**63))
    words = [
        magic,
        kind | flags << 16,
        size,
        seq,
        mono & 0xFFFFFFFF,
        mono >> 32,
        clock & 0xFFFFFFFF,
        (clock >> 32) & 0xFFFFFFFF,
    ]
    x = 0x9E3779B9
    for w in words:
        x ^= w
        x = (x * 0x01000193) & 0xFFFFFFFF
        x ^= x >> 15
    assert check == x
    assert out.raw[40:45] == b"abcde"
    assert core.adsp_wsm(out, 44, 3, 5, 0, b"abc", 3, b"de", 2) == 0


def test_speaker_map(core):
    """S16N's mask order to librpccore's speaker ids (1 FL, 2 FR, 3 RL, 4 RR, 5 C, 6 LFE, 7 SL, 8 SR)."""

    def speakers(channels, mask):
        m = ctypes.create_string_buffer(8)
        core.adsp_speaker_map(channels, mask, m)
        return list(m.raw)

    assert speakers(2, 0x3) == [1, 2, 0, 0, 0, 0, 0, 0]
    assert speakers(1, 0x4) == [5, 0, 0, 0, 0, 0, 0, 0]
    assert speakers(6, 0x3F) == [1, 2, 5, 6, 3, 4, 0, 0]  # 5.1 (back)
    assert speakers(6, 0x60F) == [1, 2, 5, 6, 3, 4, 0, 0]  # 5.1 (side): the sides are the rear pair
    assert speakers(8, 0x63F) == [1, 2, 5, 6, 3, 4, 7, 8]  # 7.1
    assert speakers(6, 0) == [1, 2, 5, 6, 3, 4, 0, 0]  # none named: the default of the count
