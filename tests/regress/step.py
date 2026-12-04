#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""One guest step of scripts/regress on the VM host, in one Python process (each process start is
about half a second on an SBC):

    step.py [--seen N] [--wait S] [--save NAME] [--until RE [--until-wait S]] STEP LINE OUT

runs LINE, a shell command line, in the guest's initramfs and waits up to S seconds (default 320)
for its end: the step's output goes to OUT/STEP.txt (and OUT/NAME.txt too) and its exit status to
OUT/STEP.rc; then it prints the status and the output.

LINE runs in a session of the VM's `beanjar shell` channel (the webos.shell virtio-serial port,
beanjar/access/guestshell.py), opened here on RUN_DIR's shell.sock as a client
of the relay: no beanjar command, no ssh, no network. `webos-enter --initramfs` (the session's
words are webos-enter's) runs it in the initramfs, as the console's debug shell does, from the
agent's start in the initramfs on, before webOS too; a session asked for before the agent has
answered is asked for again. The output is read as it comes (written to OUT/STEP.txt at once) and
the exit status is the session's: nothing is left in the guest to copy back. LINE's stdin is
/dev/null; with --until it is the session's, and the first line of output that RE matches settles
the step's wait: a line is sent to it (and its end, after --until-wait S, default 120, without
one), for tests/regress/tv.sh's dev_call, which reads it.

The serial console is not used: lines typed there could cross with the kernel's and the
services' own output on it.

The VM is RUN_DIR's (the environment, as host/scripts/vm-launcher takes it). Where it ends before the step's status, its last line says why (STEP_ENDED,
scripts/regress's guest_step reads it) and so does its exit status:

    @regress-step shell S     the shell channel could not be used or was lost while the guest
                              went on (S: 1, or 255 lost)
    @regress-step wait S      no status: 124 after S seconds, 3 the guest restarted past N
                              restarts (RUN_DIR/restarts) or is restarting (RUN_DIR/restarting),
                              4 QEMU is gone (no RUN_DIR/qemu.pid); OUT/STEP.txt then has what
                              the step wrote so far
"""

import argparse
import contextlib
import os
import re
import select
import shutil
import socket
import sys
import time

TOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
from beanjar import base  # noqa: E402
from beanjar.access import guestshell as gs  # noqa: E402

STEP_ENDED = "@regress-step"
POLL = 0.2  # s between asks for a session, and between looks for a restart once one is lost
TICK = 0.5  # s between looks for a guest restart while a session runs
SETTLE = 5.0  # s a lost session waits for the guest's restart to show
RESTARTED, OFF, TIMED_OUT, LOST = 3, 4, 124, gs.LOST
# the relay's answer to a session asked for before the guest's agent has answered it
NOT_READY = "has not answered"


def restarted(run_dir, seen):
    """RESTARTED if the guest has restarted more than seen times or is restarting, OFF if QEMU is
    gone, else None (scripts/regress's restart_check)."""
    if os.path.exists(os.path.join(run_dir, "restarting")):
        return RESTARTED
    try:
        with open(os.path.join(run_dir, "restarts")) as f:
            n = f.read().strip() or "0"
    except OSError:
        n = "0"
    if n != str(seen):
        return RESTARTED
    if not os.path.exists(os.path.join(run_dir, "qemu.pid")):
        return OFF
    return None


def ended(why, status):
    sys.stdout.flush()
    print(f"\n{STEP_ENDED} {why} {status}", flush=True)
    return status


class Step:
    """One session of the step on a connection to the relay: its output into txt as it comes."""

    def __init__(self, sock, argv, txt, until=None, until_wait=120.0):
        self.sock, self.txt = sock, txt
        self.argv = argv
        self.until = re.compile(until.encode()) if until else None
        self.until_wait = until_wait
        self.reader = gs.Reader(synced=False)
        self.out = bytearray()
        self.seen = 0  # bytes of out already looked at for until
        self.settled = None  # the line until matched
        self.output = False  # any output yet (a session the relay refused has none)

    def send(self, kind, payload=b""):
        self.sock.sendall(gs.frame(kind, 1, payload))

    def open(self, timeout):
        """HELLO from the relay, then OPEN: None, or why there is no session."""
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([self.sock], [], [], left)[0]:
                return "no answer from the VM's shell relay"
            data = self.sock.recv(gs.MAX)
            if not data:
                return "the VM's shell relay closed the connection"
            if any(kind == gs.HELLO for kind, _, _ in self.reader.feed(data)):
                break
        self.send(gs.OPEN, gs.open_payload(self.argv, False))
        if self.until is None:
            self.send(gs.STDIN)  # LINE's stdin is /dev/null anyway
        self.started = time.monotonic()
        return None

    def look(self):
        """until against the whole lines not yet looked at: the line to the step once it matches."""
        if self.until is None or self.settled is not None:
            return
        end = self.out.rfind(b"\n") + 1
        for line in bytes(self.out[self.seen : end]).splitlines():
            if self.until.search(line):
                self.settled = line.decode(errors="replace")
                self.send(gs.STDIN, b"settled\n")
                self.send(gs.STDIN)
                break
        self.seen = max(self.seen, end)

    def frames(self, data):
        """The frames of data: (the session's status, None) at EXIT, (None, why) at CLOSE, else (None, None)."""
        for kind, _, payload in self.reader.feed(data):
            if kind in (gs.STDOUT, gs.STDERR):
                self.output = True
                self.out += payload
                self.txt.write(payload)
                self.txt.flush()
                self.send(gs.ACK, gs.word(len(payload)))
                self.look()
            elif kind == gs.EXIT:
                return gs.status_of(kind, payload), None
            elif kind == gs.CLOSE:
                why = payload.decode(errors="replace")
                return None, why or "the session ended without a status"
        return None, None

    def tick(self):
        """Its own limit for until: the step's stdin ended (dev_call goes on) without a match."""
        if (
            self.until is not None
            and self.settled is None
            and time.monotonic() - self.started >= self.until_wait
        ):
            self.settled = ""
            self.send(gs.STDIN)


def connect(run_dir):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.connect(base.sock_path(run_dir, gs.SOCK))
    except OSError:
        sock.close()
        raise
    return sock


def shell_step(a, run_dir, txt_path):
    """The step in a session (the module's doc): (its status, or None and (why, status) for ended)."""
    deadline = time.monotonic() + a.wait
    line = a.line if a.until else f"exec </dev/null; {a.line}"
    argv = [gs.INITRAMFS, "/bin/sh", "-c", line]
    with open(txt_path, "wb") as txt:
        while True:  # until the relay takes the session: the agent may not have answered yet
            why = restarted(run_dir, a.seen)
            if why is not None:
                return None, ("wait", why)
            try:
                sock = connect(run_dir)
            except OSError as e:
                print(f"step.py: {base.sock_path(run_dir, gs.SOCK)}: {e}", file=sys.stderr)
                return None, ("shell", 1)
            with sock:
                step = Step(sock, argv, txt, a.until, a.until_wait)
                try:
                    lost = step.open(min(10.0, max(0.1, deadline - time.monotonic())))
                    status = None
                    while lost is None and status is None:
                        left = deadline - time.monotonic()
                        if left <= 0:
                            step.send(gs.CLOSE)
                            return None, ("wait", TIMED_OUT)
                        if select.select([sock], [], [], min(TICK, left))[0]:
                            data = sock.recv(gs.MAX)
                            if not data:
                                lost = "the connection to the VM's shell relay was lost"
                                break
                            status, lost = step.frames(data)
                        why = restarted(run_dir, a.seen)
                        if why is not None:
                            with contextlib.suppress(OSError):
                                step.send(gs.CLOSE)
                            return None, ("wait", why)
                        step.tick()
                except OSError as e:
                    lost, status = f"the connection to the VM's shell relay: {e}", None
            if status is not None:
                return status, None
            if not step.output and NOT_READY in (lost or ""):
                if time.monotonic() + POLL >= deadline:
                    return None, ("wait", TIMED_OUT)
                time.sleep(POLL)
                continue
            # lost: the guest restarting or off, or the channel itself
            print(f"step.py: {lost}", file=sys.stderr)
            settle = time.monotonic() + SETTLE
            while time.monotonic() < settle:
                why = restarted(run_dir, a.seen)
                if why is not None:
                    return None, ("wait", why)
                time.sleep(POLL)
            return None, ("shell", LOST)


def main(argv=None):
    p = argparse.ArgumentParser(prog="step.py", description="one guest step of scripts/regress")
    p.add_argument("--seen", type=int, default=0, help="the guest restarts already followed")
    p.add_argument("--wait", type=float, default=320, help="seconds to wait for the step's end")
    p.add_argument("--save", help="also OUT/SAVE.txt")
    p.add_argument("--until", help="a regular expression: the output line that settles the step")
    p.add_argument("--until-wait", type=float, default=120, help="seconds to wait for it")
    p.add_argument("step")
    p.add_argument("line")
    p.add_argument("out")
    a = p.parse_args(argv)
    run_dir = os.path.join(TOP, os.environ.get("RUN_DIR") or "build")
    txt, rc = os.path.join(a.out, f"{a.step}.txt"), os.path.join(a.out, f"{a.step}.rc")

    def keep():
        if a.save:
            with contextlib.suppress(OSError):
                shutil.copyfile(txt, os.path.join(a.out, f"{a.save}.txt"))

    with contextlib.suppress(OSError):
        os.unlink(rc)
    status, end = shell_step(a, run_dir, txt)
    if status is not None:
        with open(rc, "w") as f:
            f.write(f"{status}\n")
        with open(txt, "rb") as t:
            sys.stdout.flush()
            sys.stdout.buffer.write(f"{status}\n".encode() + t.read())
        status = 0
    keep()
    if end:
        return ended(*end)
    return status


if __name__ == "__main__":
    sys.exit(main())
