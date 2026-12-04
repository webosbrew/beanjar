# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A private X display for the GTK unit tests, as xvfb-run gives the checks: start() runs one Xvfb
(Unix socket only, no TCP) for this process and points GTK at it, never at the desktop's display or
compositor. It must run before Gtk is imported. Xvfb ends with the process (atexit, by its pid, and PR_SET_PDEATHSIG if
the process is killed).

start() returns None, or why there is no display (no Xvfb, or it did not start): the tests that
need one skip with that reason."""

import atexit
import os
import shutil
import signal
import subprocess

_state = {"proc": None, "error": None, "started": False}


def _end():
    p = _state["proc"]
    if p is not None and p.poll() is None:
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def _die_with_parent():
    """In the child: SIGTERM when the test process ends, however it ends (PR_SET_PDEATHSIG)."""
    import ctypes

    ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM)


def _owner(number):
    """The pid in display number's lock file (Xvfb writes its own there), or None."""
    try:
        with open(f"/tmp/.X{number}-lock") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def _ready(proc, number, seconds=10):
    """Wait for Xvfb proc to take connections on display number (its socket); False if it ended.
    The display must be proc's own (its pid in the lock file): another process's Xvfb that took the
    number first (a test running in parallel, xvfb-run -a) answers on the same socket while proc
    is still finding out that it lost, and ends with that process."""
    import socket
    import time

    end = time.monotonic() + seconds
    while time.monotonic() < end and proc.poll() is None:
        if _owner(number) != proc.pid:
            time.sleep(0.02)
            continue
        for address in (f"\0/tmp/.X11-unix/X{number}", f"/tmp/.X11-unix/X{number}"):
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                s.connect(address)
                return True
            except OSError:
                pass
            finally:
                s.close()
        time.sleep(0.02)
    return False


def start(screen="1280x800x24"):
    """Start Xvfb once; None when GTK has a display, else the reason it has none."""
    if _state["started"]:
        return _state["error"]
    _state["started"] = True
    # never the desktop's: no Wayland, X11 only, and no accessibility bus left behind
    for name in ("WAYLAND_DISPLAY", "WAYLAND_SOCKET", "DISPLAY"):
        os.environ.pop(name, None)
    os.environ["GDK_BACKEND"] = "x11"
    os.environ["GTK_A11Y"] = "none"
    os.environ["NO_AT_BRIDGE"] = "1"
    os.environ.setdefault("GSETTINGS_BACKEND", "memory")
    exe = shutil.which("Xvfb")
    if not exe:
        _state["error"] = "no Xvfb (apt install xvfb)"
        return _state["error"]
    # a free display number of our own, as xvfb-run -a picks one; not -displayfd, which loops on
    # where /tmp/.X11-unix is not ours (WSLg's): Xvfb then serves the abstract socket only
    for number in range(99, 199):
        if os.path.exists(f"/tmp/.X{number}-lock"):
            continue
        proc = subprocess.Popen(
            [exe, f":{number}", "-screen", "0", screen, "-nolisten", "tcp", "-noreset"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=_die_with_parent,
        )
        _state["proc"] = proc
        if _ready(proc, number):
            break
        _end()
    else:
        _state["error"] = "Xvfb did not start"
        return _state["error"]
    atexit.register(_end)
    os.environ["DISPLAY"] = f":{number}"
    return None


def drain(seconds=0.0):
    """Run the GLib main loop until nothing is pending (and at least seconds have passed)."""
    import time

    from gi.repository import GLib

    ctx = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while True:
        while ctx.pending():
            ctx.iteration(False)
        if time.monotonic() >= end:
            return
        time.sleep(0.01)


def until(cond, seconds=5.0):
    """Run the main loop until cond() is true; its last value (falsy after seconds)."""
    import time

    from gi.repository import GLib

    ctx = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while True:
        value = cond()
        if value or time.monotonic() >= end:
            return value
        if not ctx.iteration(False):
            time.sleep(0.01)
