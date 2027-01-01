#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""rtk.ko's audio CPU stand-in without a kernel: adsp-core.c built for the host as a shared
library and driven through ctypes, its memory a byte array by physical address."""

import ctypes
import math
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
        ("header_taken", ctypes.c_bool),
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
        "adsp_ring_init": ([M, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32], ctypes.c_int),
        "adsp_ring_avail": ([R, ctypes.c_uint32], ctypes.c_uint32),
        "adsp_ring_room": ([R], ctypes.c_uint32),
        "adsp_ring_put": ([M, R, P, ctypes.c_uint32], ctypes.c_int),
        "adsp_ring_get": ([M, R, ctypes.c_uint32, P, ctypes.c_uint32], ctypes.c_int),
        "adsp_ring_drain": ([M, R, ctypes.c_uint32], ctypes.c_int),
        "adsp_ring_follow": ([M, R, ctypes.c_uint32, ctypes.c_uint32], ctypes.c_int),
        "adsp_msg_format": ([M, R, ctypes.c_uint32, P], ctypes.c_int),
        "adsp_pcm_frame": (
            [M, R, ctypes.c_uint32, ctypes.c_uint32, R, P, ctypes.c_uint32, ctypes.c_uint64],
            ctypes.c_int,
        ),
        "adsp_msg_eos": ([M, R], ctypes.c_int),
        "adsp_in_next": ([M, ctypes.POINTER(In), ctypes.POINTER(Au)], ctypes.c_int),
        "adsp_in_ready": ([M, ctypes.POINTER(In)], ctypes.c_bool),
        "adsp_caps": ([P, ctypes.c_char_p, ctypes.c_uint32], ctypes.c_int),
        "adsp_wsm": (
            [
                P,
                ctypes.c_uint32,
                ctypes.c_uint16,
                ctypes.c_uint32,
                ctypes.c_int64,
                ctypes.c_int64,
                P,
                ctypes.c_uint32,
                P,
                ctypes.c_uint32,
            ],
            ctypes.c_uint32,
        ),
        "adsp_speaker_map": ([ctypes.c_uint32, ctypes.c_uint32, P], None),
        "adsp_main_coeffs": ([ctypes.c_uint32, P], None),
        "adsp_mix_main": ([P, P, ctypes.c_uint32, ctypes.c_uint32, P, ctypes.c_uint32, P, P], None),
        "adsp_mix_flash": ([P, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, P, P], None),
        "adsp_rs_init": ([P, ctypes.c_uint32, ctypes.c_uint32], None),
        "adsp_rs_need": ([P, ctypes.c_uint32], ctypes.c_uint32),
        "adsp_rs_run": (
            [
                P,
                ctypes.c_uint32,
                P,
                ctypes.c_uint32,
                ctypes.c_uint32,
                P,
                ctypes.c_uint32,
                ctypes.c_uint32,
                P,
            ],
            ctypes.c_uint32,
        ),
        "adsp_fw_parse": ([ctypes.c_char_p, ctypes.c_uint32, P], ctypes.c_int),
        "adsp_dout_mode": (
            [P, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32],
            ctypes.c_bool,
        ),
        "adsp_dig_main": (
            [ctypes.c_uint32, P, ctypes.c_uint32, ctypes.c_uint32, P, ctypes.c_uint32, P],
            ctypes.c_uint32,
        ),
        "adsp_dig_flash": (
            [ctypes.c_uint32, P, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, P],
            None,
        ),
        "adsp_dig_channels": ([ctypes.c_uint32], ctypes.c_uint32),
        "adsp_dig_pcm": ([ctypes.c_uint32, P, ctypes.c_uint32, P], ctypes.c_uint32),
        "adsp_dig_caps": ([ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32], ctypes.c_int),
        "adsp_dig_step": (
            [ctypes.c_int, P, ctypes.c_bool, ctypes.c_int, ctypes.c_uint32],
            ctypes.c_int,
        ),
        "adsp_ref_render": ([M, ctypes.c_uint32, ctypes.c_int64, ctypes.c_int64], ctypes.c_int),
        "adsp_ref_pause": ([M, ctypes.c_uint32], ctypes.c_int),
        "adsp_ref_resume": ([M, ctypes.c_uint32, ctypes.c_int64], ctypes.c_int),
        "adsp_ref_sync": (
            [M, ctypes.c_uint32, ctypes.c_bool, ctypes.c_int64, ctypes.c_int64, ctypes.c_int32],
            ctypes.c_int,
        ),
        "adsp_ptsq_reset": ([P], None),
        "adsp_ptsq_push": ([P, ctypes.c_uint64, ctypes.c_uint64], None),
        "adsp_ptsq_pts": ([P, ctypes.c_uint64, ctypes.c_uint32, P], ctypes.c_bool),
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


def test_ring_made_again(core):
    """A ring made in memory a closed decoder's ring had: librpccore writes the start, size, write
    pointer and readers over the header but not the read pointers, which the audio CPU sets."""
    s = Store()
    hdr, data = s.alloc(64), s.alloc(4096)
    for i in range(8):  # what the last ring left: its readers well into the data
        s.word(hdr + 0x20 + 4 * i, data + 0x400)
    assert core.adsp_ring_init(s.mem, hdr, data, 4096) == 0
    for off, v in ((4, data), (8, 4096), (0x10, data)):
        s.word(hdr + off, v)
    s.word(hdr + 0x14, 2)
    r = Ring(hdr=hdr)
    assert core.adsp_ring_load(s.mem, r) == 0
    assert list(r.rp)[:2] == [data, data] and core.adsp_ring_room(r) == 4095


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
    assert core.adsp_pcm_frame(s.mem, pcm, PCM_RINGS, 2, msg, samples, 3, 0x123456789) == 0
    assert struct.unpack(">3i", s.read(pcm[0].begin, 12)) == (100 << 9, 32767 << 9, 0)
    assert struct.unpack(">3i", s.read(pcm[1].begin, 12)) == (-100 << 9, -32768 << 9, 1 << 9)
    assert struct.unpack(">5I", s.read(msg.begin + 84, 20)) == (0, 0, 12, 1, 0x23456789)
    # the rings past the channels take the frame too, as zeros: librpccore's reader moves all
    for r in pcm[2:]:
        assert r.wp == r.begin + 12 and s.word(r.hdr + 0x10) == r.begin + 12
        assert s.read(r.begin, 12) == bytes(12)
    # silence, and no room: nothing is written
    assert core.adsp_pcm_frame(s.mem, pcm, PCM_RINGS, 2, msg, None, 1024, 0) == 0
    assert s.read(pcm[0].begin + 12, 4096) == bytes(4096)
    wp = pcm[0].wp
    assert core.adsp_pcm_frame(s.mem, pcm, PCM_RINGS, 2, msg, None, 1024, 0) != 0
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


OPUS_HEAD = b"OpusHead\x01\x06\x00"  # NDL DirectMedia's streamHeader, cut at its first zero


def opus_start(f):
    """An Opus decoder's format record and its first unit, the stream header the audio CPU reads
    (ParseFormat) and does not decode."""
    f.record(2, 0x2B, 1, 1, 2, 48000, 0, 0, 0, 0)
    f.record(0, 0, 0)
    f.data(opus_unit(OPUS_HEAD))


def test_opus_units_across_the_wrap(core):
    f = Feeder(core)
    opus_start(f)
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


def test_idle_decoder_sees_its_input(core):
    """A decoder whose rings only have their headers set (as the mailbox gives them) sees what the
    host already wrote: the readiness check loads the rings itself."""
    f = Feeder(core)
    fresh = In(bs=Ring(hdr=f.inp.bs.hdr), cmd=Ring(hdr=f.inp.cmd.hdr))
    assert not core.adsp_in_ready(f.s.mem, ctypes.byref(fresh))
    f.record(2, 0x2B, 1, 1, 2, 48000, 0, 0, 0, 0)
    fresh = In(bs=Ring(hdr=f.inp.bs.hdr), cmd=Ring(hdr=f.inp.cmd.hdr))
    assert core.adsp_in_ready(f.s.mem, ctypes.byref(fresh))
    fresh = In(bs=Ring(hdr=f.inp.bs.hdr), cmd=Ring(hdr=f.inp.cmd.hdr))
    f.events()  # the record taken: bitstream bytes alone count too
    f.data(opus_unit(b"q" * 4))
    assert core.adsp_in_ready(f.s.mem, ctypes.byref(fresh))


def test_opus_header_then_units_without_pts(core):
    """NDL DirectMedia: the streamHeader is the first unit (with the only PTS record), the packets
    after it come without PTS records. The header is read, not decoded; the packets go on with no
    PTS, which the host's decoder continues from (host/media/decode/frame.c)."""
    f = Feeder(core)
    opus_start(f)
    f.data(opus_unit(b"a" * 30))
    f.data(opus_unit(b"b" * 30))
    assert f.events() == [(FORMAT,), (AU, b"a" * 30, None), (AU, b"b" * 30, None)]
    # a new format record: a new decoder, whose first unit is its header again
    f.record(2, 0x2B, 1, 1, 2, 48000, 0, 0, 0, 0)
    f.data(opus_unit(OPUS_HEAD))
    f.data(opus_unit(b"c" * 30))
    assert f.events() == [(FORMAT,), (AU, b"c" * 30, None)]


@pytest.mark.parametrize(
    "rate, channels",
    [(48000, 6), (44100, 6), (32000, 2), (48000, 0)],
)
def test_opus_header_channels(core, rate, channels):
    """A header whose rate is usable names the channels: the host's decoder is opened again with
    them; any other header leaves the format record's."""
    f = Feeder(core)
    f.record(2, 0x2B, 1, 1, 2, 48000, 0, 0, 0, 0)
    f.record(0, 0, 0)
    f.data(opus_unit(b"OpusHead\x01" + struct.pack("<BHI", channels, 312, rate) + bytes(3)))
    f.data(opus_unit(b"a" * 30))
    usable = channels and rate in (44100, 48000)
    assert f.events() == [(FORMAT,)] * (2 if usable else 1) + [(AU, b"a" * 30, None)]
    assert f.inp.format[6] == (channels if usable else 2)


def test_unit_written_later_waits(core):
    f = Feeder(core)
    opus_start(f)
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
    opus_start(f)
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
        "audio/x-opus, rate=(int)48000, channels=(int)6, channel-mapping-family=(int)1, "
        "beanjar-opus-layout=(string)header-channels"
    )
    assert "channel-mapping-family=(int)0," in caps(core, 0x2B, 1, 1, 2, 48000)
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
    n = core.adsp_wsm(out, 256, 3, 5, 123456789, -(2**63), b"abc", 3, b"de", 2)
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
    assert core.adsp_wsm(out, 44, 3, 5, 0, 0, b"abc", 3, b"de", 2) == 0
    assert core.adsp_wsm(out, 256, 3, 6, 77, 77, None, 0, None, 0) == 40
    assert struct.unpack("<qq", out.raw[16:32]) == (77, 77)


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


RATE = 48000
LEVEL = -30.0  # dBFS: every tone at -30 or lower


def tones(freqs, n, rate=RATE, db=LEVEL):
    """planar s32 (s16 units): channel c a sine of freqs[c] (0: silence)"""
    amp = 32768 * 10 ** (db / 20)
    data = []
    for f in freqs:
        data += [round(amp * math.sin(2 * math.pi * f * i / rate)) if f else 0 for i in range(n)]
    return (ctypes.c_int32 * len(data))(*data)


def level(samples, freq, rate=RATE, skip=0):
    """dBFS of freq in samples (Goertzel)"""
    xs = list(samples)[skip:]
    k = 2 * math.cos(2 * math.pi * freq / rate)
    s1 = s2 = 0.0
    for x in xs:
        s1, s2 = x / 32768 + k * s1 - s2, s1
    power = s1 * s1 + s2 * s2 - k * s1 * s2
    return 20 * math.log10(2 * math.sqrt(max(power, 0)) / len(xs) + 1e-12)


class Downmix(ctypes.Structure):
    _fields_ = [("front", ctypes.c_int32), ("centre", ctypes.c_int32), ("surround", ctypes.c_int32)]


N = 4800
SIX = [
    300,
    500,
    700,
    80,
    1100,
    1300,
]  # per ring, the decoder's order (mask bits: FL FR FC LFE BL BR)


def test_main_pin_downmix(core):
    """A 5.1 decoder output on a main pin, Opus (format 0x2b): Lo = L + -4.5 dB C + -6 dB Ls, Ro
    likewise, LFE dropped; each tone at its coefficient's level, on its side only."""
    k = Downmix()
    core.adsp_main_coeffs(0x2B, ctypes.byref(k))
    assert (k.front, k.centre, k.surround) == (32767, 19483, 16384)
    l, r = (ctypes.c_int32 * N)(), (ctypes.c_int32 * N)()
    core.adsp_mix_main(
        ctypes.byref(k), tones(SIX, N), N, 6, bytes([1, 2, 5, 6, 3, 4, 0, 0]), N, l, r
    )
    want = {  # freq: (dB in L, dB in R); None: absent
        300: (LEVEL, None),
        500: (None, LEVEL),
        700: (LEVEL - 4.5, LEVEL - 4.5),
        80: (None, None),
        1100: (LEVEL - 6.02, None),
        1300: (None, LEVEL - 6.02),
    }
    for f, sides in want.items():
        for side, w in zip((l, r), sides):
            got = level(side, f)
            assert (abs(got - w) < 0.2) if w is not None else got < -100, (f, w, got)
    # other formats' coefficients
    core.adsp_main_coeffs(0xD, ctypes.byref(k))
    assert (k.front, k.centre, k.surround) == (23197, 16422, 16422)
    core.adsp_main_coeffs(0x21, ctypes.byref(k))
    assert (k.front, k.centre, k.surround) == (16384, 8230, 8230)


def test_main_pin_stereo_and_mono(core):
    k = Downmix()
    core.adsp_main_coeffs(0x2B, ctypes.byref(k))
    l, r = (ctypes.c_int32 * N)(), (ctypes.c_int32 * N)()
    core.adsp_mix_main(ctypes.byref(k), tones([440, 660], N), N, 2, bytes([1, 2]), N, l, r)
    assert abs(level(l, 440) - LEVEL) < 0.1 and level(l, 660) < -100
    assert abs(level(r, 660) - LEVEL) < 0.1 and level(r, 440) < -100
    l, r = (ctypes.c_int32 * N)(), (ctypes.c_int32 * N)()
    core.adsp_mix_main(ctypes.byref(k), tones([440], N), N, 1, bytes([5]), N, l, r)
    assert abs(level(l, 440) - (LEVEL - 3.01)) < 0.1 and abs(level(r, 440) - (LEVEL - 3.01)) < 0.1


def test_flash_downmix(core):
    """Flash pins over two channels: L + .7071 C + .7071 Ls - .7071 Rs and its mirror (LFE dropped);
    two channels copied; a mono pin to both."""
    l, r = (ctypes.c_int32 * N)(), (ctypes.c_int32 * N)()
    core.adsp_mix_flash(tones(SIX, N), N, 6, N, l, r)
    for f, (wl, wr) in {
        300: (LEVEL, None),
        500: (None, LEVEL),
        700: (LEVEL - 3.01, LEVEL - 3.01),
        80: (None, None),
        1100: (LEVEL - 3.01, LEVEL - 3.01),
        1300: (LEVEL - 3.01, LEVEL - 3.01),
    }.items():
        for side, w in ((l, wl), (r, wr)):
            got = level(side, f)
            assert (abs(got - w) < 0.2) if w is not None else got < -100, (f, w, got)
    # Ls and Rs go in with opposite signs: Ls in L in phase with Ls in R inverted
    ls = (ctypes.c_int32 * (6 * N))()
    for i in range(N):
        ls[4 * N + i] = 1000
    l, r = (ctypes.c_int32 * N)(), (ctypes.c_int32 * N)()
    core.adsp_mix_flash(ls, N, 6, N, l, r)
    assert l[0] == 707 and r[0] == -707
    l, r = (ctypes.c_int32 * N)(), (ctypes.c_int32 * N)()
    core.adsp_mix_flash(tones([440], N), N, 1, N, l, r)
    assert abs(level(l, 440) - LEVEL) < 0.1 and abs(level(r, 440) - LEVEL) < 0.1


def ids_of(*ids):
    return sum(1 << i for i in ids)


FL, FR, RL, RR, C, LFE, SL, SR = range(1, 9)
EIGHT = [300, 500, 700, 80, 1100, 1300, 1700, 1900]  # FL FR FC LFE BL BR SL SR
MAP8 = [FL, FR, C, LFE, RL, RR, SL, SR]


def dig(core, mains, flashes=()):
    """The digital output of main pins [(freqs, map)] and flash pins [freqs]: (channel count,
    the channels' samples, the layout)."""
    bus = (ctypes.c_int32 * (PCM_RINGS * N))()
    ids = 0
    for freqs, ring_map in mains:
        ids = core.adsp_dig_main(
            ids, tones(freqs, N), N, len(freqs), bytes(ring_map).ljust(PCM_RINGS, b"\0"), N, bus
        )
    for freqs in flashes:
        core.adsp_dig_flash(ids, tones(freqs, N), N, len(freqs), N, bus)
    out = (ctypes.c_int16 * (PCM_RINGS * N))()
    n = core.adsp_dig_pcm(ids, bus, N, out)
    assert n == core.adsp_dig_channels(ids)
    return n, [list(out[c : n * N : n]) for c in range(n)], ids


def only(channel, freqs, want, tolerance=0.1):
    """channel holds each freq of want at its level and no other of freqs."""
    for f in freqs:
        got = level(channel, f)
        if f in want:
            assert abs(got - want[f]) < tolerance, (f, want[f], got)
        else:
            assert got < -90, (f, got)


@pytest.mark.parametrize(
    "freqs,ring_map,order",
    [
        ([440, 660], [FL, FR], [440, 660]),
        (SIX, [FL, FR, C, LFE, RL, RR], SIX),
        (EIGHT, MAP8, EIGHT),
        # rings in another order come out in the mask's
        (SIX, [C, FL, FR, RL, RR, LFE], [500, 700, 300, 1300, 80, 1100]),
    ],
)
def test_digital_keeps_the_pins_channels(core, freqs, ring_map, order):
    """MAT: a main pin's channels at unity, none downmixed, in the WAVE mask's order."""
    n, channels, _ = dig(core, [(freqs, ring_map)])
    assert n == len(freqs)
    for channel, f in zip(channels, order):
        only(channel, freqs, {f: LEVEL})


def test_digital_several_pins_and_flash(core):
    """A second decoder is added by position to the widest's layout; flash pins at their front
    left and right, a 6-channel one by position, a mono one in both."""
    more = [2300, 2900]
    everything = [*SIX, *more]
    n, ch, ids = dig(core, [(SIX, [FL, FR, C, LFE, RL, RR]), (more, [FL, FR])])
    assert n == 6 and ids == ids_of(FL, FR, C, LFE, RL, RR)
    only(ch[0], everything, {300: LEVEL, 2300: LEVEL})
    only(ch[1], everything, {500: LEVEL, 2900: LEVEL})
    only(ch[2], everything, {700: LEVEL})
    n, ch, _ = dig(core, [(SIX, [FL, FR, C, LFE, RL, RR])], [more])
    assert n == 6
    only(ch[0], everything, {300: LEVEL, 2300: LEVEL})
    only(ch[1], everything, {500: LEVEL, 2900: LEVEL})
    only(ch[4], everything, {1100: LEVEL})
    n, ch, _ = dig(core, [(more, [FL, FR])], [[440]])
    assert n == 2
    only(ch[0], [*more, 440], {2300: LEVEL, 440: LEVEL})
    only(ch[1], [*more, 440], {2900: LEVEL, 440: LEVEL})
    # a silent stereo decoder under a 6-channel flash pin keeps 2 channels: C at -3 dB in both,
    # each surround in its front at -3 dB, LFE dropped
    n, ch, _ = dig(core, [(more, [FL, FR])], [SIX])
    assert n == 2
    only(
        ch[0],
        [*SIX, *more],
        {2300: LEVEL, 300: LEVEL, 700: LEVEL - 3.01, 1100: LEVEL - 3.01},
        0.2,
    )
    only(
        ch[1],
        [*SIX, *more],
        {2900: LEVEL, 500: LEVEL, 700: LEVEL - 3.01, 1300: LEVEL - 3.01},
        0.2,
    )
    # a mono decoder stays mono
    n, ch, ids = dig(core, [([440], [C])], [[660, 880]])
    assert n == 1 and ids == ids_of(C)
    only(ch[0], [440, 660, 880], {440: LEVEL, 660: LEVEL - 3.01, 880: LEVEL - 3.01}, 0.2)


def test_digital_saturates(core):
    bus = (ctypes.c_int32 * (PCM_RINGS * 4))()
    loud = (ctypes.c_int32 * 8)(30000, -30000, 100, 0, 30000, -30000, 0, 0)
    ids = 0
    for _ in range(2):
        ids = core.adsp_dig_main(ids, loud, 4, 2, bytes([FL, FR, 0, 0, 0, 0, 0, 0]), 4, bus)
    out = (ctypes.c_int16 * 8)()
    assert core.adsp_dig_pcm(ids, bus, 4, out) == 2
    assert list(out) == [32767, 32767, -32768, -32768, 200, 0, 0, 0]


def test_digital_caps_and_sessions(core):
    """One format per session: a new one when the mode or the layout changes; PCM is stereo; a
    MAT chunk without a decoder sends nothing."""
    buf = ctypes.create_string_buffer(192)
    assert core.adsp_dig_caps(ids_of(FL, FR, C, LFE, RL, RR), buf, 192) == 0
    assert buf.value == (
        b"audio/x-raw, format=(string)S16LE, layout=(string)interleaved, rate=(int)48000, "
        b"channels=(int)6, channel-mask=(bitmask)0x000000000000003f"
    )
    assert core.adsp_dig_caps(ids_of(*MAP8), buf, 192) == 0
    assert buf.value.endswith(b"channels=(int)8, channel-mask=(bitmask)0x0000000000000c3f")
    assert core.adsp_dig_caps(0, buf, 192) == -1
    assert core.adsp_dig_caps(ids_of(FL, FR), buf, 40) == -1
    pcm_mode, mat = 0, 1
    none, send, new = 0, 1, 2
    five_one = ids_of(FL, FR, C, LFE, RL, RR)

    def step(mode, ids, is_open, open_mode=0, open_ids=0):
        v = ctypes.c_uint32(ids)
        return core.adsp_dig_step(mode, ctypes.byref(v), is_open, open_mode, open_ids), v.value

    assert step(mat, five_one, False) == (new, five_one)
    assert step(mat, five_one, True, mat, five_one) == (send, five_one)
    assert step(mat, ids_of(FL, FR), True, mat, five_one) == (new, ids_of(FL, FR))
    assert step(pcm_mode, five_one, True, mat, five_one) == (new, ids_of(FL, FR))
    assert step(pcm_mode, 0, True, pcm_mode, ids_of(FL, FR)) == (send, ids_of(FL, FR))
    # the same channels in the other mode are another session too
    assert step(pcm_mode, 0, True, mat, ids_of(FL, FR)) == (new, ids_of(FL, FR))
    assert step(mat, 0, True, mat, five_one)[0] == none


def test_resampler(core):
    """44.1 kHz to 48 kHz in blocks: the tone keeps its frequency and level, frames are counted
    exactly; 48 to 48 passes samples through."""

    class Rs(ctypes.Structure):
        _fields_ = [
            ("step", ctypes.c_uint32),
            ("pos", ctypes.c_uint32),
            ("prev", ctypes.c_int32 * 8),
        ]

    rs = Rs()
    core.adsp_rs_init(ctypes.byref(rs), 44100, 48000)
    src = tones([1000], 44100, rate=44100)
    out, pos, made_all = [], 0, 0
    buf = (ctypes.c_int32 * 512)()
    used = ctypes.c_uint32()
    while pos < 44100 - 600:
        need = core.adsp_rs_need(ctypes.byref(rs), 480)
        block = (ctypes.c_int32 * need)(*src[pos : pos + need])
        made = core.adsp_rs_run(
            ctypes.byref(rs), 1, block, need, need, buf, 512, 480, ctypes.byref(used)
        )
        assert made == 480 and used.value <= need
        out += list(buf)[:made]
        pos += used.value
        made_all += made
    assert abs(made_all * 44100 / 48000 - pos) <= 2
    assert abs(level(out, 1000) - LEVEL) < 0.3 and level(out, 919) < LEVEL - 30

    core.adsp_rs_init(ctypes.byref(rs), 48000, 48000)
    block = (ctypes.c_int32 * 4)(1, 2, 3, 4)
    assert core.adsp_rs_need(ctypes.byref(rs), 4) == 4
    assert core.adsp_rs_run(ctypes.byref(rs), 1, block, 4, 4, buf, 512, 4, ctypes.byref(used)) == 4
    assert list(buf)[:4] == [1, 2, 3, 4] and used.value == 4


class Fw(ctypes.Structure):
    _fields_ = [
        ("kind", ctypes.c_int),
        ("a", ctypes.c_int32 * 4),
        ("pos", ctypes.c_uint64),
        ("stc", ctypes.c_uint64),
        ("pa", ctypes.c_uint32),
    ]


FW = dict(
    NONE=0, INIT=1, FOCUS=2, UPDATE=3, STATE=4, SYNC=5, SYNCOFFSET=6, DIRECTMEDIA=7, APPTYPE=8
)


def fw(core, text):
    out = Fw()
    raw = text.encode()
    core.adsp_fw_parse(raw, len(raw), ctypes.byref(out))
    return out


def test_gst_commands(core):
    """The fw@ commands as librpccore and rtkalsasink write them; anything else is none."""
    f = fw(core, "fw@ gstinit 9 1c3f2000")
    assert (f.kind, f.a[0], f.pa) == (FW["INIT"], 1, 0x1C3F2000)
    f = fw(core, "fw@ gstfocus 1a\n")
    assert (f.kind, f.a[0]) == (FW["FOCUS"], 0x12)
    f = fw(core, "fw@ gstupdate 1 3 5")
    assert (f.kind, list(f.a)[:3]) == (FW["UPDATE"], [0, 2, 4])
    f = fw(core, "fw@ gststate 2 0 1c3f2000")
    assert (f.kind, f.a[0], f.a[1], f.pa) == (FW["STATE"], 2, 0, 0x1C3F2000)
    f = fw(core, "fw@ gstsync 2bf20 2a300 1 5 0 0 1c3f2000")
    assert (f.kind, f.pos, f.stc, list(f.a), f.pa) == (
        FW["SYNC"],
        0x2BF20,
        0x2A300,
        [1, 5, 0, 0],
        0x1C3F2000,
    )
    assert fw(core, "fw@ gstsyncoffset 40").a[0] == 40
    assert fw(core, "fw@ gstsyncoffset 40").kind == FW["SYNCOFFSET"]
    f = fw(core, "fw@ gstdirectmediasink 5")
    assert (f.kind, f.a[0]) == (FW["DIRECTMEDIA"], 4)
    f = fw(core, "fw@ gstapptype 0 ")
    assert (f.kind, f.a[0]) == (FW["APPTYPE"], 0)
    for text in ("fw@ gstupdatenontunnel 1 5", "fw@ gstinit", "gstinit 9 1000", "fw@ gstfocusx 9"):
        assert fw(core, text).kind == FW["NONE"], text


class Dout(ctypes.Structure):
    _fields_ = [("format", ctypes.c_int), ("channels", ctypes.c_uint32), ("nonpcm", ctypes.c_bool)]


INIT, MAT = 0, 1


def test_digital_out(core):
    """The digital output as an LG BX's DSP logs it: tunnel (a decoder pin) is MAT, 8 channels;
    a running 6-channel port flagged by gstdirectmediasink, or ports without a decoder, PCM 2;
    nothing running keeps the mode."""
    d = Dout(INIT, 2, False)

    def mode(dec, ports, dm):
        changed = core.adsp_dout_mode(ctypes.byref(d), dec, ports, dm)
        return changed, (d.format, d.channels, d.nonpcm)

    assert mode(0, 0, 0) == (False, (INIT, 2, False))
    # audio-only tunnel Opus: the decoder pin and the sink's port (fed zeros) run
    assert mode(1, 1, 0) == (True, (MAT, 8, True))
    assert mode(1, 1, 0) == (False, (MAT, 8, True))
    # A/V: the sink wrote gstdirectmediasink for its 6-channel port
    assert mode(1, 1, 1) == (True, (INIT, 2, False))
    # stopped: kept
    assert mode(0, 0, 0) == (False, (INIT, 2, False))
    # non-tunnel (MP3): only the sink's port
    d.format, d.channels, d.nonpcm = MAT, 8, True
    assert mode(0, 1, 0) == (True, (INIT, 2, False))


def test_refclock(core):
    """The DSP's writes: big-endian s64s at RCD, the timeout, PTS, master STC and PTS - STC."""
    store = Store()
    pa = store.alloc(0xE0)
    m = ctypes.byref(store.mem)

    def s64(off):
        return struct.unpack(">q", store.read(pa + off, 8))[0]

    assert core.adsp_ref_render(m, pa, 90000, 81000) == 0
    assert (s64(0), s64(0x20), s64(0x50), s64(0x80)) == (9000, 90000, 81000, 9000)
    assert core.adsp_ref_pause(m, pa) == 0
    assert (s64(0), s64(0x10)) == (-1, -1)
    assert core.adsp_ref_resume(m, pa, 123456) == 0
    assert s64(0x10) == 123456
    assert core.adsp_ref_sync(m, pa, False, 200000, 180000, 0) == 0
    assert (s64(0), s64(0x50)) == (-1, 180000)
    assert core.adsp_ref_sync(m, pa, True, 200000, 180000, 40) == 0
    assert s64(0) == 200000 - 180000 - 40 * 90
    assert core.adsp_ref_render(m, 0, 1, 1) != 0


def test_pts_by_frame(core):
    """A frame's PTS from the records crossed, extrapolated at the rate; the oldest drop out."""

    class Q(ctypes.Structure):
        _fields_ = [
            ("at", ctypes.c_uint64 * 64),
            ("pts", ctypes.c_uint64 * 64),
            ("head", ctypes.c_uint32),
            ("count", ctypes.c_uint32),
            ("have", ctypes.c_bool),
            ("last_at", ctypes.c_uint64),
            ("last_pts", ctypes.c_uint64),
        ]

    q, pts = Q(), ctypes.c_uint64()
    core.adsp_ptsq_reset(ctypes.byref(q))
    assert not core.adsp_ptsq_pts(ctypes.byref(q), 0, 48000, ctypes.byref(pts))
    core.adsp_ptsq_push(ctypes.byref(q), 0, 90000)
    core.adsp_ptsq_push(ctypes.byref(q), 960, 91800)
    assert core.adsp_ptsq_pts(ctypes.byref(q), 480, 48000, ctypes.byref(pts))
    assert pts.value == 90900
    assert core.adsp_ptsq_pts(ctypes.byref(q), 1440, 48000, ctypes.byref(pts))
    assert pts.value == 92700
    for i in range(100):
        core.adsp_ptsq_push(ctypes.byref(q), 2000 + i, 200000 + i)
    assert q.count == 64
    assert core.adsp_ptsq_pts(ctypes.byref(q), 2099, 48000, ctypes.byref(pts))
    assert pts.value == 200099
