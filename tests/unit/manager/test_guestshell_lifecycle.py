#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""`beanjar shell` over time (host/core/beanjar/access/guestshell.py): the relay losing QEMU's
socket and finding it again, what it refuses and ignores, and how a client's session ends: the
signals that reach it, the stdin window, a lost relay, the deadline, and the terminal, signal
handlers and wake-up descriptor that run() leaves as it found them. The frames and the ordinary
paths are test_guestshell.py's. No VM; the guest is a socket the test answers on.
`pytest tests/unit/manager/test_guestshell_lifecycle.py`."""

import errno
import fcntl
import os
import pty
import signal
import socket
import struct
import termios
import threading
import time

import pytest
from beanjar.access import guestshell as gs

# the relay, stepped by hand: no threads, no clock


class Quiet:
    """A relay with a listening socket of its own and QEMU's, and the guest's end of its connection
    to QEMU's socket."""

    def __init__(self, tmp_path):
        self.qemu_path = str(tmp_path / "qemu.sock")
        self.path = str(tmp_path / "shell.sock")
        self.qemu = socket.socket(socket.AF_UNIX)
        self.qemu.bind(self.qemu_path)
        self.qemu.listen(2)
        listener = socket.socket(socket.AF_UNIX)
        listener.bind(self.path)
        listener.listen(4)
        self.log = []
        self.relay = gs.Relay(listener, self.qemu_path, log=self.log.append)
        self.guest = None
        self.guest_reader = None
        self.clients = []

    def connect(self):
        """The relay connects to QEMU's socket; the test is the agent behind it."""
        assert self.relay.connect_guest()
        self.guest, _ = self.qemu.accept()
        self.guest.settimeout(2)
        self.guest_reader = gs.Reader(synced=False)

    def from_guest(self, wait=0.0):
        self.relay.step(wait)
        got = []
        self.guest.setblocking(False)
        try:
            while True:
                data = self.guest.recv(65536)
                if not data:
                    break
                got += self.guest_reader.feed(data)
        except BlockingIOError:
            pass
        return got

    def agent_answers(self):
        """The agent's answer to the relay's last HELLO, and the relay's step that takes it."""
        hello = [f for f in self.from_guest(0.1) if f[0] == gs.HELLO]
        assert hello
        self.guest.sendall(gs.frame(gs.HELLO, 0, hello[-1][2]))
        self.relay.step(0.1)

    def client(self):
        sock = socket.socket(socket.AF_UNIX)
        sock.connect(self.path)
        sock.setblocking(False)
        reader = gs.Reader(synced=False)
        self.relay.step(0.1)  # accepted, its HELLO queued
        self.relay.step(0.1)
        self.clients.append(sock)
        return sock, reader

    def to_client(self, sock, reader):
        self.relay.step(0.1)
        got = []
        try:
            while True:
                data = sock.recv(65536)
                if not data:
                    break
                got += reader.feed(data)
        except BlockingIOError:
            pass
        return got

    def close(self):
        for s in self.clients:
            s.close()
        for s in (self.guest, self.qemu, self.relay.listener):
            if s:
                s.close()


@pytest.fixture
def quiet(tmp_path):
    q = Quiet(tmp_path)
    yield q
    q.close()


def opened(q, sock, cid=1, argv=()):
    sock.sendall(gs.frame(gs.OPEN, cid, gs.open_payload(list(argv), False)))
    q.relay.step(0.1)


def test_losing_qemus_socket_ends_every_session_and_the_next_agent_must_answer_again(quiet):
    q = quiet
    q.connect()
    q.agent_answers()
    assert q.relay.ready
    sock, reader = q.client()
    assert q.to_client(sock, reader)[0][0] == gs.HELLO
    opened(q, sock, 4)
    assert [f[0] for f in q.from_guest()] == [gs.OPEN]
    q.guest.close()  # QEMU went away
    q.relay.step(0.1)
    (kind, cid, why), *_ = q.to_client(sock, reader)
    assert (kind, cid) == (gs.CLOSE, 4) and b"shell port closed" in why
    assert q.relay.guest is None and not q.relay.ready and not q.relay.routes
    # sessions opened while it is away are refused, not held
    opened(q, sock, 5)
    kind, cid, why = q.to_client(sock, reader)[0]
    assert (kind, cid) == (gs.CLOSE, 5) and b"has not answered" in why
    # it connects again; an answer to the earlier HELLO's nonce is not an answer
    old_nonce = q.relay.nonce
    q.connect()
    assert q.relay.nonce != old_nonce
    q.guest.sendall(gs.hello(old_nonce))
    q.relay.step(0.1)
    assert not q.relay.ready
    q.agent_answers()
    assert q.relay.ready
    opened(q, sock, 5)
    assert [f[0] for f in q.from_guest()].count(gs.OPEN) == 1


def test_serve_connects_when_qemus_socket_appears_and_goes_on_after_it_goes(tmp_path):
    """The relay is started before QEMU makes its socket: it retries, and after the guest side
    closes it retries again."""
    qemu_path = str(tmp_path / "late.sock")
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(tmp_path / "shell.sock"))
    listener.listen(1)
    stop = threading.Event()
    log = []
    relay = gs.Relay(listener, qemu_path, lambda: not stop.is_set(), log.append)
    thread = threading.Thread(target=relay.serve, daemon=True)
    thread.start()
    qemu = None
    try:
        time.sleep(0.5)
        assert relay.guest is None
        qemu = socket.socket(socket.AF_UNIX)
        qemu.bind(qemu_path)
        qemu.listen(2)
        qemu.settimeout(5)
        for round in range(2):
            conn, _ = qemu.accept()
            with conn:
                conn.settimeout(5)
                first = gs.Reader(synced=False).feed(conn.recv(100))
                assert [f[0] for f in first] == [gs.HELLO], f"connection {round}"
        assert "connected to the port" in log
    finally:
        stop.set()
        thread.join(5)
        listener.close()
        if qemu:
            qemu.close()


def test_relay_ignores_what_cannot_be_routed(quiet):
    q = quiet
    q.connect()
    q.agent_answers()
    sock, reader = q.client()
    q.to_client(sock, reader)
    # the client's frames: not a session of its own, and kinds only the guest may send
    sock.sendall(gs.frame(gs.STDIN, 9, b"x") + gs.frame(gs.EXIT, 9, gs.word(0)))
    opened(q, sock, 1)
    sock.sendall(gs.frame(gs.EXIT, 1, gs.word(0)) + gs.frame(gs.STDOUT, 1, b"spoof"))
    q.relay.step(0.1)
    assert [f[0] for f in q.from_guest()] == [gs.OPEN], "nothing else reached the guest"
    gid = next(iter(q.relay.routes))
    # the guest's frames: a session nobody has, a kind a client never gets
    q.guest.sendall(
        gs.frame(gs.STDOUT, gid + 100, b"stray")
        + gs.frame(gs.STDIN, gid, b"x")
        + gs.frame(gs.OPEN, gid, b"")
        + gs.frame(gs.STDOUT, gid, b"real")
    )
    assert q.to_client(sock, reader) == [(gs.STDOUT, 1, b"real")]


def test_opening_a_session_twice_is_refused_and_the_guest_hears_of_one(quiet):
    q = quiet
    q.connect()
    q.agent_answers()
    sock, reader = q.client()
    q.to_client(sock, reader)
    opened(q, sock, 1)
    opened(q, sock, 1)
    kind, cid, why = q.to_client(sock, reader)[0]
    assert (kind, cid) == (gs.CLOSE, 1) and b"open already" in why
    assert [f[0] for f in q.from_guest()] == [gs.OPEN]
    assert len(q.relay.routes) == 1


def test_a_closed_session_gets_nothing_more_from_the_guest(quiet):
    q = quiet
    q.connect()
    q.agent_answers()
    sock, reader = q.client()
    q.to_client(sock, reader)
    opened(q, sock, 1)
    gid = next(iter(q.relay.routes))
    sock.sendall(gs.frame(gs.CLOSE, 1))
    q.relay.step(0.1)
    sent = [f for f in q.from_guest() if f[0] == gs.CLOSE]
    assert sent == [(gs.CLOSE, gid, b"")]
    q.guest.sendall(gs.frame(gs.STDOUT, gid, b"late") + gs.frame(gs.EXIT, gid, gs.word(0)))
    assert q.to_client(sock, reader) == []
    assert not q.relay.routes


def test_a_session_the_guest_closed_can_be_opened_again(quiet):
    q = quiet
    q.connect()
    q.agent_answers()
    sock, reader = q.client()
    q.to_client(sock, reader)
    opened(q, sock, 1)
    gid = next(iter(q.relay.routes))
    q.from_guest()
    q.guest.sendall(gs.frame(gs.CLOSE, gid, b"gone"))
    assert q.to_client(sock, reader) == [(gs.CLOSE, 1, b"gone")]
    assert not q.relay.routes
    opened(q, sock, 1)
    assert [f[0] for f in q.from_guest()] == [gs.OPEN], "the number is free again"


def test_session_numbers_skip_those_in_use_and_wrap(quiet):
    relay = quiet.relay
    relay.next = 0xFFFFFFFE
    assert relay.new_gid() == 0xFFFFFFFF
    assert relay.new_gid() == 1, "0 is no session"
    relay.routes[2] = (None, 1)
    assert relay.new_gid() == 3


def test_departing_client_does_not_disturb_another(quiet):
    q = quiet
    q.connect()
    q.agent_answers()
    a, ra = q.client()
    b, rb = q.client()
    q.to_client(a, ra)
    q.to_client(b, rb)
    opened(q, a, 1)
    opened(q, b, 1)
    q.from_guest()
    gid_of_b = next(
        gid
        for gid, (client, _) in q.relay.routes.items()
        if client.sock is not None and client is q.relay.clients[1]
    )
    a.close()
    q.relay.step(0.1)
    sent = [f for f in q.from_guest() if f[0] == gs.CLOSE]
    assert len(sent) == 1 and sent[0][1] != gid_of_b, "a's session only"
    assert list(q.relay.routes) == [gid_of_b] and len(q.relay.clients) == 1
    q.guest.sendall(gs.frame(gs.STDOUT, gid_of_b, b"for b"))
    assert q.to_client(b, rb) == [(gs.STDOUT, 1, b"for b")]


# the client's session: a socketpair, the relay's end driven by the test


class Wire:
    """A Session's connection and the test's end of it (the relay's)."""

    def __init__(self, tty=False, **kw):
        self.sock, self.far = socket.socketpair()
        self.far.settimeout(5)
        self.reader = gs.Reader()
        self.session = gs.Session(self.sock, ["cmd"], tty, **kw)

    def frames(self, n=None):
        """The frames the session has sent (n of them, waiting; or what is there)."""
        got = []
        self.far.settimeout(5 if n else 0.05)
        try:
            while n is None or len(got) < n:
                data = self.far.recv(65536)
                if not data:
                    break
                got += self.reader.feed(data)
        except (TimeoutError, BlockingIOError):
            pass
        return got

    def close(self):
        self.sock.close()
        self.far.close()


@pytest.fixture
def wire():
    w = Wire()
    yield w
    w.close()


@pytest.fixture
def tty_wire(monkeypatch):
    monkeypatch.setattr(gs, "terminal_size", lambda fds=(0, 1): (30, 100))
    w = Wire(tty=True)
    yield w
    w.close()


@pytest.mark.parametrize(
    "tty, signum, sends, status",
    [
        (False, signal.SIGHUP, [(gs.CLOSE, b"")], 128 + signal.SIGHUP),
        (True, signal.SIGHUP, [(gs.CLOSE, b"")], 128 + signal.SIGHUP),
        # a terminal's SIGTERM is the user's end; without one it goes to the command
        (True, signal.SIGTERM, [(gs.CLOSE, b"")], 128 + signal.SIGTERM),
        (False, signal.SIGTERM, [(gs.SIGNAL, gs.word(15))], None),
        (False, signal.SIGQUIT, [(gs.SIGNAL, gs.word(3))], None),
        (True, signal.SIGINT, [(gs.SIGNAL, gs.word(2))], None),
        (False, signal.SIGUSR1, [], None),
        (False, signal.SIGWINCH, [], None),
        (True, signal.SIGWINCH, [(gs.WINSIZE, struct.pack("<HH", 30, 100))], None),
    ],
)
def test_signals_that_reach_the_client(monkeypatch, tty, signum, sends, status):
    monkeypatch.setattr(gs, "terminal_size", lambda fds=(0, 1): (30, 100))
    w = Wire(tty=tty)
    try:
        assert w.session.on_signal(signum) == status
        assert [(k, p) for k, _, p in w.frames()] == sends
    finally:
        w.close()


def test_third_interrupt_gives_the_command_up(wire):
    s = wire.session
    assert s.on_signal(signal.SIGINT) is None
    assert s.on_signal(signal.SIGINT) is None
    assert [f[0] for f in wire.frames()] == [gs.SIGNAL, gs.SIGNAL]
    assert s.on_signal(signal.SIGINT) == 128 + signal.SIGINT
    assert [f[0] for f in wire.frames()] == [gs.CLOSE], "the session is closed, not signalled again"


def test_reader_gone_from_stdout_closes_the_session(wire):
    r, w = os.pipe()
    os.close(r)
    wire.session.stdout = w
    try:
        assert wire.session.on_frame(gs.STDOUT, b"data") == 128 + signal.SIGPIPE
    finally:
        os.close(w)
    assert [f[0] for f in wire.frames()] == [gs.CLOSE]


def test_output_is_acknowledged_after_it_is_written_and_stderr_goes_to_stderr(wire):
    out_r, out_w = os.pipe()
    err_r, err_w = os.pipe()
    s = wire.session
    s.stdout, s.stderr = out_w, err_w
    assert s.on_frame(gs.STDOUT, b"abc") is None
    assert s.on_frame(gs.STDERR, b"xy") is None
    assert os.read(out_r, 10) == b"abc" and os.read(err_r, 10) == b"xy"
    assert [(k, p) for k, _, p in wire.frames()] == [(gs.ACK, gs.word(3)), (gs.ACK, gs.word(2))]
    for fd in (out_r, out_w, err_r, err_w):
        os.close(fd)


def test_terminal_has_one_stream(tty_wire):
    out_r, out_w = os.pipe()
    s = tty_wire.session
    s.stdout, s.stderr = out_w, -1
    s.on_frame(gs.STDERR, b"to the terminal")
    assert os.read(out_r, 100) == b"to the terminal"
    os.close(out_r)
    os.close(out_w)


def test_close_from_the_relay_is_reported_and_lost(wire):
    said = []
    wire.session.err = said.append
    assert wire.session.on_frame(gs.CLOSE, b"the VM's shell port closed") == gs.LOST
    assert wire.session.on_frame(gs.CLOSE, b"") == gs.LOST
    assert said == ["the VM's shell port closed", "the session ended without a status"]


def test_credit_never_grows_past_the_window(wire):
    s = wire.session
    s.credit = 10
    s.on_frame(gs.ACK, gs.word(gs.WINDOW * 4))
    assert s.credit == gs.WINDOW


def serve_hello_then(wire, then=None):
    """The relay's side of a session: HELLO at once, `then(wire)` after the session's OPEN."""

    def go():
        wire.far.sendall(gs.hello(0))
        wire.frames(1)  # the OPEN
        if then:
            then(wire)

    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t


def test_relay_lost_in_mid_session_is_reported_and_lost(wire):
    said = []
    wire.session.err = said.append
    wire.session.stdin_open = False
    wire.session.tty = True  # no empty STDIN frame to wait for

    def drop(w):
        w.far.close()

    t = serve_hello_then(wire, drop)
    assert wire.session.run(timeout=5) == gs.LOST
    t.join(5)
    assert said == ["the connection to the VM's shell relay was lost"]


def test_deadline_closes_the_session_before_giving_it_up(wire):
    said = []
    s = wire.session
    s.err = said.append
    s.stdin_open = False
    s.tty = True
    seen = []

    def watch(w):
        seen.extend(w.frames(1))

    t = serve_hello_then(wire, watch)
    assert s.run(timeout=5, deadline=time.monotonic() + 0.3) == gs.LOST
    t.join(5)
    assert said == ["the command did not end in time"]
    assert [f[0] for f in seen] == [gs.CLOSE]


def test_relay_that_never_says_hello_is_reported(wire):
    said = []
    wire.session.err = said.append
    assert wire.session.run(timeout=0.2) == gs.LOST
    assert said == ["no answer from the VM's shell relay"]
    assert wire.frames() == [], "nothing is opened with a relay that did not answer"


def test_signal_through_the_wake_up_descriptor_ends_the_session(wire):
    r, w = os.pipe()
    os.set_blocking(r, False)
    s = wire.session
    s.stdin_open = False
    s.tty = True

    def hup(_wire):
        os.write(w, bytes([signal.SIGHUP]))

    t = serve_hello_then(wire, hup)
    assert s.run(wake=r, timeout=5) == 128 + signal.SIGHUP
    t.join(5)
    assert [f[0] for f in wire.frames()] == [gs.CLOSE]
    os.close(r)
    os.close(w)


def test_stdin_is_sent_in_the_window_the_relay_has_acknowledged(wire):
    """stdin is read only while the credit lasts; an ACK lets more through; its end is sent after
    the last of it."""
    r, w = os.pipe()
    s = wire.session
    s.stdin = r
    total = gs.WINDOW + 5000
    data = os.urandom(total)
    writer = threading.Thread(
        target=lambda: (
            [os.write(w, data[i : i + 4096]) for i in range(0, total, 4096)] + [os.close(w)]
        ),
        daemon=True,
    )
    writer.start()
    got = bytearray()
    ends = []

    def relay_side():
        wire.far.sendall(gs.hello(0))
        reader = gs.Reader()
        wire.far.settimeout(0.5)
        acked = False
        quiet_rounds = 0
        while True:
            try:
                chunk = wire.far.recv(65536)
            except TimeoutError:
                quiet_rounds += 1
                if not acked and len(got) >= gs.WINDOW:
                    # the window is used up and nothing more has come: now acknowledge
                    assert len(got) == gs.WINDOW
                    wire.far.sendall(gs.frame(gs.ACK, 1, gs.word(gs.WINDOW)))
                    acked = True
                if quiet_rounds > 20:
                    return
                continue
            for kind, _, payload in reader.feed(chunk):
                if kind == gs.STDIN and payload:
                    got.extend(payload)
                elif kind == gs.STDIN:
                    ends.append(len(got))
                    wire.far.sendall(gs.frame(gs.EXIT, 1, gs.word(0)))
                    return

    t = threading.Thread(target=relay_side, daemon=True)
    t.start()
    assert s.run(timeout=5) == 0
    t.join(10)
    assert bytes(got) == data
    assert ends == [total], "the end of stdin follows all of it"
    os.close(r)


def test_stdin_end_is_sent_for_a_command_but_not_for_a_terminal():
    for tty, expect_end in ((False, True), (True, False)):
        w = Wire(tty=tty)
        r, wr = os.pipe()
        os.close(wr)  # stdin at its end
        w.session.stdin = r
        seen = []

        def relay_side(w=w, seen=seen):
            w.far.sendall(gs.hello(0))
            seen.extend(w.frames(2 if expect_end else 1))
            w.far.sendall(gs.frame(gs.EXIT, 1, gs.word(7)))

        t = threading.Thread(target=relay_side, daemon=True)
        t.start()
        assert w.session.run(timeout=5) == 7
        t.join(5)
        kinds = [f[0] for f in seen]
        assert kinds == ([gs.OPEN, gs.STDIN] if expect_end else [gs.OPEN])
        if expect_end:
            assert seen[1][2] == b""
        os.close(r)
        w.close()


# run(): the process's terminal and signals, left as found


class Tty:
    """A pseudo-terminal as this process's stdin for the length of a test."""

    def __enter__(self):
        self.master, self.slave = pty.openpty()
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("HHHH", 31, 101, 0, 0))
        self.saved = os.dup(0)
        os.dup2(self.slave, 0)
        return self

    def __exit__(self, *_):
        os.dup2(self.saved, 0)
        for fd in (self.saved, self.slave, self.master):
            os.close(fd)


def test_run_gives_the_terminal_back_and_restores_handlers_and_wakeup_fd(capsys):
    a, b = socket.socketpair()
    b.settimeout(5)
    before_handlers = {s: signal.getsignal(s) for s in gs.HANDLED}
    probe_r, probe_w = os.pipe()
    os.set_blocking(probe_w, False)
    previous_wake = signal.set_wakeup_fd(probe_w, warn_on_full_buffer=False)
    seen = {}
    try:
        with Tty():
            cooked = termios.tcgetattr(0)

            def relay_side():
                b.sendall(gs.hello(0))
                reader = gs.Reader()
                got = []
                while not any(f[0] == gs.OPEN for f in got):
                    got += reader.feed(b.recv(65536))
                seen["open"] = gs.parse_open(next(f[2] for f in got if f[0] == gs.OPEN))
                seen["raw"] = not termios.tcgetattr(0)[3] & termios.ICANON
                seen["handled"] = signal.getsignal(signal.SIGHUP) != before_handlers[signal.SIGHUP]
                b.sendall(gs.frame(gs.EXIT, 1, gs.word(9)))

            t = threading.Thread(target=relay_side, daemon=True)
            t.start()
            assert gs.run(a, ["top"], True) == 9
            t.join(5)
            assert termios.tcgetattr(0) == cooked, "the terminal is cooked again"
        assert signal.set_wakeup_fd(probe_w, warn_on_full_buffer=False) == probe_w, "put back"
    finally:
        signal.set_wakeup_fd(previous_wake)
        a.close()
        b.close()
        os.close(probe_r)
        os.close(probe_w)
    assert seen["raw"] and seen["handled"], seen
    assert seen["open"][:3] == (True, 31, 101), "the terminal's own size"
    assert {s: signal.getsignal(s) for s in gs.HANDLED} == before_handlers


def test_run_cleans_up_and_says_why_when_the_connection_breaks(monkeypatch, capsys):
    a, b = socket.socketpair()
    before = {s: signal.getsignal(s) for s in gs.HANDLED}

    def broken(self, wake=None, **_):
        raise BrokenPipeError(errno.EPIPE, "Broken pipe")

    monkeypatch.setattr(gs.Session, "run", broken)
    try:
        with Tty():
            cooked = termios.tcgetattr(0)
            assert gs.run(a, [], True) == gs.LOST
            assert termios.tcgetattr(0) == cooked
    finally:
        a.close()
        b.close()
    assert {s: signal.getsignal(s) for s in gs.HANDLED} == before
    assert (
        capsys.readouterr().err
        == "beanjar shell: the connection to the VM's shell relay was lost\n"
    )


def test_run_forwards_a_signal_to_the_command_and_ends_on_hangup():
    a, b = socket.socketpair()
    b.settimeout(5)
    seen = []

    def relay_side():
        b.sendall(gs.hello(0))
        reader = gs.Reader()
        got = []
        while not any(f[0] == gs.OPEN for f in got):
            got += reader.feed(b.recv(65536))
        os.kill(os.getpid(), signal.SIGTERM)  # a command without a terminal: sent on
        while not any(f[0] == gs.SIGNAL for f in got):
            got += reader.feed(b.recv(65536))
        os.kill(os.getpid(), signal.SIGHUP)  # the user's terminal went away: the session ends
        while not any(f[0] == gs.CLOSE for f in got):
            got += reader.feed(b.recv(65536))
        seen.extend(f for f in got if f[0] in (gs.SIGNAL, gs.CLOSE))

    saved = os.dup(0)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    t = threading.Thread(target=relay_side, daemon=True)
    t.start()
    try:
        assert gs.run(a, ["sleep", "9"], False) == 128 + signal.SIGHUP
        t.join(5)
    finally:
        os.dup2(saved, 0)
        os.close(saved)
        os.close(null)
        a.close()
        b.close()
    assert seen == [(gs.SIGNAL, 1, gs.word(signal.SIGTERM)), (gs.CLOSE, 1, b"")]
