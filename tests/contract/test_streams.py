# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The byte streams between hosts, their Python sides, against the fixtures (the C sides, beanjar-vnc
and the viewer core, are check-streams.c's): the remote line protocol as `beanjar remote pipe`
(display/pipe.py) answers it and beanjar-web relays it, beanjar-web's video and audio requests and
RFB markers, and the tests' own readers of the headers (tests/lib/videostream.py, audiostream.py),
which the vnc integration tests read the real beanjar-vnc with."""

import io
import re
import struct
from types import SimpleNamespace
from unittest import mock

import audiostream
import contract
import pytest
import videostream
from beanjar.display import pipe


def test_remote_pipe_answers_the_fixture_lines():
    """remote_pipe with the display's front end replaced (a 1280x720 display, a touch screen): the
    fixture's client lines in, its host lines out, in order. The rotation event is beanjar-vnc's
    side's (check-streams.c): remote pipe reads it from run/rotation."""
    edges, touches, pointers = [], [], []

    class Remote(pipe.Remote):
        def __init__(self, vm, timeout=5.0):
            self.vm, self._layout, self.held = vm, None, None

        def edge(self, code, down):
            edges.append((code, down))

        def close(self):
            pass

    class Front:
        def __init__(self, vm, size=True):
            self.source = (1280, 720)

        def send(self, *a):
            (pointers if len(a) == 3 else touches).append(a)

        def send_frame(self, *a):
            touches.append(a)

        def close(self):
            pass

    transcript = [(k, r) for k, r in contract.lines("remote.txt") if k != "@"]
    transcript = [(k, r) for k, r in transcript if not r.startswith("rotation")]
    client = "".join(r + "\n" for k, r in transcript if k == ">").encode()
    out = io.StringIO()
    vm = SimpleNamespace(name="tv", portrait=lambda: False)
    with (
        mock.patch.object(pipe, "Remote", Remote),
        mock.patch.object(pipe, "Touch", Front),
        mock.patch.object(pipe, "Pointer", Front),
        mock.patch.object(pipe, "has_touch", lambda vm: True),
    ):
        assert pipe.remote_pipe(vm, io.BytesIO(client), out) == 0
    want = [r for k, r in transcript if k == "<"]
    assert out.getvalue().splitlines() == want, contract.BUMP
    assert edges[:2] == [(0x7C, True), (0x7C, False)] and (0xDB30, True) in edges
    assert pointers and touches


def test_beanjar_web_relays_the_fixture_client_lines():
    """beanjar-web's remote socket passes on the lines its page sends that the fixture's host takes
    without an answer (a button edge, a touch, the turned picture's pointer)."""
    pytest.importorskip("aiohttp", reason="python3-aiohttp is not installed")
    from beanjar_web import server

    transcript = contract.lines("remote.txt")
    for i, (kind, line) in enumerate(transcript):
        if kind != ">":
            continue
        answered = i + 1 < len(transcript) and transcript[i + 1][0] == "<"
        taken = any(r.fullmatch(line) for r in (server.EDGE_RE, server.TOUCH_RE, server.POINTER_RE))
        if not answered:
            assert taken, line
        if line == "probe":
            assert not taken


def test_video_request_and_header():
    pytest.importorskip("aiohttp", reason="python3-aiohttp is not installed")
    from beanjar_web import server

    lo, hi = server.VIDEO_BITRATES
    for kind, rest in contract.lines("video.txt"):
        if kind == "request":
            bitrate, line = rest.split(" ", 1)
            if " bitrate=" in line:  # beanjar-web's form of it, within its limits
                assert line == f"h264 bitrate={bitrate}" and lo <= int(bitrate) <= hi
        elif kind == "refuse":
            m = re.fullmatch(r"h264 bitrate=([0-9]+)", rest)
            assert not m or not lo <= int(m[1]) <= hi, rest
        elif kind == "header":
            hexed, w, h, fps, bitrate, encoder = rest.split()
            got, rest_ = videostream.header(bytes.fromhex(hexed))
            assert got == (int(w), int(h), int(fps), 1, int(bitrate), encoder) and rest_ == b""
        elif kind == "unit":
            hexed, length, key, ts = rest.split()
            body = bytes.fromhex(hexed) + b"\0" * int(length)
            (unit,), left = videostream.units(body)
            assert unit[:2] == (key == "1", int(ts)) and len(unit[2]) == int(length)
            assert left == b""


def test_audio_request_and_header():
    pytest.importorskip("aiohttp", reason="python3-aiohttp is not installed")
    from beanjar_web import server

    formats = {1: "pcm", 2: "opus"}
    requests = [rest.split(" ", 1) for k, rest in contract.lines("audio.txt") if k == "request"]
    assert sorted(line for _f, line in requests) == sorted(server.AUDIO_FORMATS)
    for kind, rest in contract.lines("audio.txt"):
        if kind == "request":
            fmt, line = rest.split(" ", 1)
            assert audiostream.FORMATS[line] == int(fmt)
        elif kind == "header":
            fmt, hexed = rest.split()
            assert audiostream.header(bytes.fromhex(hexed), formats[int(fmt)]) == b""


def test_rfb_markers():
    pytest.importorskip("aiohttp", reason="python3-aiohttp is not installed")
    from beanjar_web import rfbpause

    markers = {r.split()[0]: r.split()[1] for k, r in contract.lines("rfb.txt") if k == "marker"}
    assert rfbpause.PAUSE.decode() == markers["pause"]
    assert rfbpause.RESUME.decode() == markers["resume"]
    message = rfbpause.cut_text(rfbpause.PAUSE)
    assert message == struct.pack(">BxxxI", 6, len(markers["pause"])) + markers["pause"].encode()
