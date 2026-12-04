# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A whole session between two hosts on this machine: two fixture worlds (tests/lib/world.py),
"here" and "pi", pi registered as here's host and reached through the stand-in ssh
(tests/fakes/fake-ssh), which runs here's ssh commands in pi's world and serves ssh -W to pi's
sockets. pi's VM tv runs on the stand-ins (fake-vm, qemu-system-fake, fake-beanjar-vnc). Through
the real forwarding: list, show, vnc start, the three byte pipes over ssh -W, the remote socket,
status pipe, the viewer's RemoteVm feeding the viewer core's remote mode (host/viewer/core/remote.c,
through ctypes: the build's libbeanjar-viewer-core.so, skipped without one), and a host of another
protocol refused."""

import ctypes
import json
import os
import socket
import subprocess
import sys
import time
from unittest import mock

import pytest
import videostream
import world as worlds
from beanjar.access import remote
from beanjar.guestside import compat
from beanjar.runtime import vmstats

PROTOCOL = compat.PROTOCOL


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    root = str(tmp_path_factory.mktemp("loopback"))
    here, pi = worlds.World(root, "here"), worlds.World(root, "pi")
    try:
        worlds.link(here, pi, "pi")
        pi.create("tv")
        pi.cli("start", "tv")
        yield here, pi
    finally:
        pi.end()
        here.end()


def own_lines(stderr):
    """stderr without the drift warnings a development checkout's guest payload brings."""
    return [ln for ln in stderr.splitlines() if "guest payload" not in ln]


def beanjar(w, *args, input=None, timeout=30):
    """here's `beanjar ARGS` as a pipe: Popen with binary stdio."""
    return subprocess.Popen(
        [sys.executable, "-m", "beanjar", "--repo", w.repo, *args],
        env=w.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )  # fmt: skip


def read_exactly(f, n, timeout=10):
    data = b""
    deadline = time.monotonic() + timeout
    while len(data) < n and time.monotonic() < deadline:
        piece = f.read1(n - len(data)) if hasattr(f, "read1") else f.read(n - len(data))
        if not piece:
            break
        data += piece
    return data


def end(p):
    try:
        p.stdin.close()
    except OSError:
        pass
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()


def vnc_log(pi):
    path = os.path.join(pi.json("show", "tv")["socket_dir"], "fake-vnc.jsonl")
    try:
        with open(path) as f:
            return [json.loads(line) for line in f]
    except FileNotFoundError:
        return []


def test_list_and_show(pair):
    from beanjar_ui.manager import hosts

    here, pi = pair
    rows = here.json("list")
    assert [(r["host"], r["name"], r["state"]) for r in rows] == [("pi", "tv", "Running")]
    got = hosts.fetch_host([sys.executable, "-m", "beanjar", "--repo", here.repo], here.env, "pi")
    assert (got.warning, [r["name"] for r in got.rows]) == ("", ["tv"])
    show = here.json("show", "pi/tv")
    assert (show["host"], show["dir"], show["state"]) == ("pi", pi.vm_dir("tv"), "Running")
    assert here.json("host", "show", "pi")["protocol"] == PROTOCOL


def test_vnc_and_the_byte_pipes(pair):
    here, pi = pair
    started = here.json("vnc", "start", "pi/tv", "--port", "0")
    assert started["vnc"]["pid"]
    try:
        p = beanjar(here, "vnc", "video-pipe", "pi/tv")
        p.stdin.write(b"h264 bitrate=4000\n")
        p.stdin.flush()
        data = read_exactly(p.stdout, videostream.HEADER + videostream.UNIT_HEAD)
        end(p)
        (w, h, _fps, codec, bitrate, encoder), body = videostream.header(data)
        assert (w, h, codec, bitrate, encoder) == (64, 64, 1, 4000, "x264")
        assert len(body) == videostream.UNIT_HEAD
        p = beanjar(here, "vnc", "audio-pipe", "pi/tv")
        p.stdin.write(b"pcm\n")
        p.stdin.flush()
        data = read_exactly(p.stdout, 16)
        end(p)
        assert data == bytes.fromhex("424a41551000000080bb000002000100")
        p = beanjar(here, "vnc", "pipe", "pi/tv")
        assert read_exactly(p.stdout, 12) == b"RFB 003.008\n"
        end(p)
        # the remote socket: ssh -W as the viewer opens it
        path = os.path.join(here.json("show", "pi/tv")["socket_dir"], "remote-local.sock")
        argv = remote.stream_argv("ssh://pi.example", path, control=here.run)
        p = subprocess.Popen(argv, env=here.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        p.stdin.write(b"probe\ndown 0x7c\n")
        p.stdin.flush()
        assert p.stdout.readline() == b"ready\n"
        assert p.stdout.readline() == b"error: not 'down CODE' or 'up CODE': probe\n"
        end(p)
        log = vnc_log(pi)
        assert {"socket": "video", "request": "h264 bitrate=4000"} in log
        assert {"socket": "audio", "request": "pcm"} in log
        assert {"socket": "remote", "line": "down 0x7c"} in log
    finally:
        here.cli("vnc", "stop", "pi/tv")
    # a stopped beanjar-vnc: the pipe is refused as such
    p = here.cli("vnc", "video-pipe", "pi/tv", input="h264\n", check=False)
    assert p.returncode == 1
    assert own_lines(p.stderr)[-1] == (
        "beanjar: beanjar-vnc is not serving pi/tv (video socket): beanjar vnc start pi/tv"
    )


def test_status_pipe(pair):
    here, _pi = pair
    p = beanjar(here, "status", "pipe", "pi/tv")
    try:
        line = p.stdout.readline()
    finally:
        end(p)
    snapshot = vmstats.Snapshot.parse(line.decode())
    assert len(snapshot.src) == len(vmstats.NAMES)


class Config(ctypes.Structure):
    """struct remote_config (host/viewer/core/remote.h)."""

    _fields_ = [
        ("video_fd", ctypes.c_int),
        ("audio_fd", ctypes.c_int),
        ("rfb_fd", ctypes.c_int),
        ("input_fd", ctypes.c_int),
        ("bitrate", ctypes.c_int),
        ("hwdec", ctypes.c_char_p),
        ("probe_ms", ctypes.c_int),
        ("wake", ctypes.c_void_p),
        ("data", ctypes.c_void_p),
    ]


def test_viewer_core_remote_mode(pair, artefact):
    """The viewer's RemoteVm opens the four pipes over ssh -W (it starts pi's beanjar-vnc and stops
    it at the end), and the viewer core's remote mode takes them: the picture decoded (software),
    the sound, the keyboard's RFB with its pause marker, remote pipe's lines and their echo."""
    here, pi = pair
    library = artefact("viewer_core")
    from beanjar_ui.viewer import remote_vm

    with mock.patch.dict(os.environ, dict(here.env, SDL_AUDIODRIVER="dummy"), clear=True):
        core = ctypes.CDLL(library)
        glib = ctypes.CDLL("libglib-2.0.so.0")
        core.remote_open.restype = ctypes.c_void_p
        core.remote_open.argtypes = [ctypes.POINTER(Config)]
        core.remote_counter.restype = ctypes.c_long
        core.remote_counter.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        for name in ("remote_ir", "remote_key"):
            getattr(core, name).argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int]
        core.remote_close.argtypes = [ctypes.c_void_p]
        glib.g_main_context_iteration.argtypes = [ctypes.c_void_p, ctypes.c_int]

        def counter(r, name):
            return core.remote_counter(r, name.encode())

        def pump(until, seconds=15):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline and not until():
                glib.g_main_context_iteration(None, 0)
                time.sleep(0.01)
            return until()

        session = remote_vm.RemoteVm("pi/tv")
        info = session.prepare()
        assert info["platform"] == "webOS" and session.started_vnc
        try:
            fds = dict(session.open(bitrate=4000))
            cfg = Config(fds["remote-video"], fds["remote-audio"], fds["remote-rfb"],
                         fds["remote-input"], 4000, b"none", 0, None, None)  # fmt: skip
            r = core.remote_open(ctypes.byref(cfg))
            assert r
            try:
                assert pump(lambda: counter(r, "remote_decoded") >= 2), "no picture decoded"
                assert pump(lambda: counter(r, "remote_audio_packets") > 0), "no sound"
                assert pump(lambda: counter(r, "remote_echoes") >= 1), "no remote pipe echo"
                core.remote_ir(r, 0x7C, 1)
                core.remote_ir(r, 0x7C, 0)
                core.remote_key(r, 0x1C, 1)
                core.remote_key(r, 0x1C, 0)
                assert pump(lambda: counter(r, "remote_keys") == 2), "no key sent"
                assert counter(r, "remote_lines") >= 3
                assert counter(r, "remote_errors") == 0
                assert counter(r, "remote_pipes_open") == 2
                log = vnc_log(pi)
                assert pump(lambda: {"socket": "remote", "line": "up 0x7c"} in vnc_log(pi), 5)
                log = vnc_log(pi)
            finally:
                core.remote_close(r)
        finally:
            session.close()
    assert {"socket": "video", "request": "h264 bitrate=4000"} in log
    assert {"socket": "audio", "request": "opus"} in log
    assert {"socket": "rfb", "cut": "beanjar:rfb-pause"} in log
    assert {"socket": "remote", "line": "down 0x7c"} in log
    assert {"socket": "remote", "line": "probe"} in log
    assert [e["key"] for e in log if "key" in e] == [[1, 0x1C], [0, 0x1C]]
    assert not here.json("show", "pi/tv")["vnc"], "the viewer stopped the beanjar-vnc it started"


@pytest.mark.parametrize(
    "theirs, shown, fix",
    [
        (str(PROTOCOL + 1), PROTOCOL + 1, "this machine"),
        ("none", "none", "pi"),
        (str(PROTOCOL - 1), PROTOCOL - 1, "pi"),
    ],  # fmt: skip
)
def test_other_protocol_refused(pair, theirs, shown, fix):
    """pi with another protocol number (or none): every command for it is refused before anything
    runs there, with the one line; the manager shows it on pi's section, the viewer instead of a
    window. Once pi is of this protocol again, it works."""
    from beanjar_ui.manager import hosts
    from beanjar_ui.viewer import remote_vm

    here, pi = pair
    line = f"pi runs protocol {shown}, this machine {PROTOCOL}: update {fix}"
    worlds.reach(here, pi, "pi", FAKE_BEANJAR_PROTOCOL=theirs)
    asked = len(here.ssh_calls())
    try:
        p = here.cli("show", "pi/tv", check=False)
        assert (p.returncode, own_lines(p.stderr)) == (1, [f"beanjar: {line}"])
        p = here.cli("show", "pi/tv", "--json", check=False)
        found = None if theirs == "none" else int(theirs)
        assert json.loads(p.stderr) == {
            "error": line, "protocol": {"host": "pi", "found": found, "expected": PROTOCOL}
        }  # fmt: skip
        for words in (("vnc", "video-pipe", "pi/tv"), ("status", "pipe", "pi/tv"),
                      ("viewer", "open", "pi/tv"), ("vnc", "start", "pi/tv")):  # fmt: skip
            p = here.cli(*words, input="", check=False)
            assert (p.returncode, own_lines(p.stderr)) == (1, [f"beanjar: {line}"]), words
        argv = [sys.executable, "-m", "beanjar", "--repo", here.repo]
        got = hosts.fetch_host(argv, here.env, "pi")
        assert (got.rows, got.warning) == ([], line)
        (note,) = hosts.entries([got], ["pi"])
        assert (note["kind"], note["text"], note.get("warning")) == ("note", line, True)
        with mock.patch.dict(os.environ, here.env, clear=True):
            with pytest.raises(remote_vm.RemoteError) as e:
                remote_vm.RemoteVm("pi/tv").prepare()
        assert str(e.value) == line
        commands = [c[-1] for c in here.ssh_calls()[asked:]]
        assert commands and set(commands) == {"beanjar --version --json"}, "nothing else ran"
    finally:
        worlds.reach(here, pi, "pi")
    assert here.json("show", "pi/tv")["state"] == "Running"


def test_nothing_left(pair):
    """What the session started on pi's side has ended: no beanjar-vnc, no pipe's ssh."""
    here, pi = pair
    assert not here.json("show", "pi/tv")["vnc"]
    sock = socket.socket(socket.AF_UNIX)
    with pytest.raises(OSError):
        sock.connect(os.path.join(here.json("show", "pi/tv")["socket_dir"], "video-local.sock"))
    sock.close()
