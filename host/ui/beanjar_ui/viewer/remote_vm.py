# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A VM on another host in the viewer (docs/dev/architecture/viewer.md, "A VM on another host").

Nothing new on the wire: the viewer runs the manager's own commands for HOST/NAME, which reach
the host over the manager's shared ssh connection as beanjar-web's do, and gives their stdio to
the core (core/remote.h) as one end of a socket pair each:

- the host's `run/sockets/video-local.sock`: the composed picture as H.264 (remote-video)
- `run/sockets/audio-local.sock`: its sound as Opus (remote-audio)
- `run/sockets/rfb-local.sock`: RFB, for the keys, the pointer and the wheel (remote-rfb)
- `run/sockets/remote-local.sock`: the remote's buttons, touches and pointer, in `remote pipe`'s lines
  (remote-input)

  These four are beanjar-vnc's own sockets, reached with `ssh -W` over the shared connection: the
  host runs no program for them, and this side has only ssh. The VM's socket directory comes from
  `show --json`.
- `beanjar status pipe HOST/NAME`: the VM's CPU, memory and other numbers, a JSON line a second,
  read here by StatusFeed for the status bar

The host's beanjar speaks this machine's protocol (compat.PROTOCOL): `show` refuses one that does
not, and the viewer says so instead of opening.

These need the host's beanjar-vnc: started here (`vnc start HOST/NAME --port 0`) when it is not
running, and stopped at the end only then, so the VM's VNC is left as it was. It is not started on
a host whose available memory is below VNC_MEMORY_MIB: the viewer says so with the numbers instead
of starting it."""

import json
import os
import posixpath
import socket
import subprocess
import sys

# core option, and the beanjar-vnc socket in the VM's socket directory that ssh -W connects to (the
# host runs no program for these)
PIPES = (
    ("remote-video", "video-local.sock"),
    ("remote-audio", "audio-local.sock"),
    ("remote-rfb", "rfb-local.sock"),
    ("remote-input", "remote-local.sock"),
)
COMMAND_TIMEOUT = 60  # seconds for show, vnc start and vnc stop on the host
# What the host must have available (MemAvailable) before the viewer starts beanjar-vnc there: a
# remote-viewer session with a video playing took 213 MB of a ROCK Pi 4's available memory
# (beanjar-vnc, its four pipes and what the VM grew by meanwhile), rounded up with a margin
# (docs/research/remote-viewer-memory.md). A ROCK Pi 4 left with 59 MB beside its VM froze with the
# viewer on it.
VNC_MEMORY_MIB = 300


class RemoteError(Exception):
    pass


class StatusFeed:
    """`beanjar status pipe HOST/NAME` for the status bar: a thread reads its lines and calls
    on_snapshot(vmstats.Snapshot) for each, then on_end() when the pipe ends. A pipe that ends
    without a line has its last stderr line printed, no error for the window. The callbacks run on
    the reader thread."""

    def __init__(self, target, on_snapshot, on_end=None, popen=subprocess.Popen):
        self.target, self.on_snapshot, self.on_end = target, on_snapshot, on_end
        self._popen = popen
        self.proc = None
        self.thread = None
        self.lines = 0

    def start(self):
        from beanjar.runtime.vmstats import Snapshot

        self._snapshot = Snapshot
        try:
            self.proc = self._popen(
                beanjar_argv() + ["status", "pipe", self.target],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=beanjar_env(),
            )
        except OSError as e:
            print(f"viewer: no status for {self.target}: {e}", file=sys.stderr)
            return self
        import threading

        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()
        return self

    def _read(self):
        proc = self.proc
        for line in proc.stdout:
            try:
                snapshot = self._snapshot.parse(line)
            except ValueError:
                continue
            self.lines += 1
            self.on_snapshot(snapshot)
        proc.wait()
        if not self.lines:
            why = last_line(proc.stderr.read())
            print(
                f"viewer: no status for {self.target}: {why or 'the pipe ended'}", file=sys.stderr
            )
        if self.on_end:
            self.on_end()

    def close(self, wait=3.0):
        """Ends the pipe: its stdin closed, killed if it lingers."""
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def split_target(target):
    """HOST/NAME as (host, name); a ValueError for anything else."""
    host, sep, name = target.partition("/")
    if not sep or not host or not name or "/" in name:
        raise ValueError(f"not HOST/NAME: {target!r}")
    return host, name


def beanjar_argv():
    """This viewer's own manager: python -m beanjar with the package the viewer imports (the
    checkout's host/core, or /usr/lib/beanjar/core installed)."""
    return [sys.executable, "-m", "beanjar"]


def beanjar_env():
    import beanjar

    core = os.path.dirname(os.path.dirname(os.path.abspath(beanjar.__file__)))
    env = dict(os.environ)
    path = env.get("PYTHONPATH")
    env["PYTHONPATH"] = core + (os.pathsep + path if path else "")
    return env


def last_line(text):
    """The last line of a command's stderr; of a --json one's error object, its message."""
    lines = [x for x in (text or "").strip().splitlines() if x.strip()]
    if not lines:
        return ""
    try:
        error = json.loads(lines[-1])
    except ValueError:
        return lines[-1]
    return str(error["error"]) if isinstance(error, dict) and "error" in error else lines[-1]


def vm_info(show, row=None):
    """The parts of `beanjar show --json` the window uses, under vm-info.toml's names
    (main.vm_info): the platform and the broadcast (the remote's layout), the firmware (the
    titles). row, the VM's row of `beanjar list --host HOST --json`, adds the platform's version
    (its platform, "webOS 23", is the title a local VM's viewer shows) and whether the model has a
    touch screen or turns to portrait."""
    info = {}
    if show.get("platform"):
        info["platform"] = show["platform"]
        titled = str((row or {}).get("platform") or "")
        if titled.startswith(show["platform"] + " "):
            info["version"] = titled[len(show["platform"]) + 1 :]
    for key in ("touch", "portrait"):
        if (row or {}).get(key):
            info[key] = True
    if show.get("broadcast"):
        info["broadcast"] = show["broadcast"]
    if show.get("fw"):
        info["firmware"] = os.path.basename(str(show["fw"]))
    return info


def host_available_mib(host):
    """The MemAvailable of host in MiB, read over the manager's shared ssh connection; None when
    it cannot be read (the viewer goes on as before)."""
    from beanjar.access import remote
    from beanjar.base import Error

    try:
        out = remote.shell(host, remote.hosts()[host], "cat /proc/meminfo", timeout=COMMAND_TIMEOUT)
    except (Error, KeyError, OSError):
        return None
    for line in out.decode(errors="replace").splitlines():  # shell gives bytes
        if line.startswith("MemAvailable:"):
            try:
                return int(line.split()[1]) // 1024
            except (IndexError, ValueError):
                return None
    return None


class RemoteVm:
    """HOST/NAME's pipes for one viewer. prepare() checks the VM and starts its VNC if needed,
    open() starts the pipes and returns the core's options, close() ends them and stops the VNC
    it started."""

    def __init__(
        self,
        target,
        run=subprocess.run,
        popen=subprocess.Popen,
        audio=True,
        available=None,
    ):
        self.target = target
        self.host, self.name = split_target(target)
        self._run, self._popen = run, popen
        self._available = available or host_available_mib
        self.audio = audio
        self.started_vnc = False
        self.procs = []
        self.show = {}
        self.status = None

    def command(self, *words, check=True):
        r = self._run(
            beanjar_argv() + list(words),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env=beanjar_env(),
            timeout=COMMAND_TIMEOUT,
        )
        if check and r.returncode:
            raise RemoteError(last_line(r.stderr) or f"beanjar {' '.join(words)} failed")
        return r

    def prepare(self):
        """The VM must run; its beanjar-vnc is started when it does not (a viewer open on the host
        itself refuses it, as the two exclude each other there). Returns vm_info."""
        import threading

        listed = {}

        def list_host():
            # the platform's version, which show does not give: list's row, asked meanwhile
            r = self.command("list", "--host", self.host, "--json", check=False)
            try:
                rows = json.loads(r.stdout) if not r.returncode else []
            except ValueError:
                rows = []
            listed.update(next((x for x in rows if x.get("name") == self.name), {}))

        lister = threading.Thread(target=list_host, daemon=True)
        lister.start()
        r = self.command("show", self.target, "--json")
        lister.join(COMMAND_TIMEOUT)
        try:
            self.show = json.loads(r.stdout)
        except ValueError:
            raise RemoteError(f"beanjar show {self.target}: not JSON") from None
        if self.show.get("state") != "Running":
            raise RemoteError(f"{self.target} is not running ({self.show.get('state')})")
        if not self.show.get("vnc"):
            avail = self._available(self.host)
            if avail is not None and avail < VNC_MEMORY_MIB:
                raise RemoteError(
                    f"{self.host} has {avail} MiB of memory available, and beanjar-vnc for the "
                    f"viewer needs {VNC_MEMORY_MIB} MiB there: not started, so that the host "
                    f"keeps running (stop another VM on {self.host}, or give {self.name} less "
                    "memory)"
                )
            self.command("vnc", "start", self.target, "--port", "0", "--json")
            self.started_vnc = True
            print(f"viewer: started beanjar-vnc for {self.target}", file=sys.stderr)
        return vm_info(self.show, listed)

    def pipe_command(self, sock):
        """([argv], keyword arguments) of one pipe's process: ssh -W to the socket of the VM's run
        directory."""
        from beanjar.access import remote

        path = posixpath.join(self.show["socket_dir"], sock)
        return remote.stream_argv(remote.hosts()[self.host], path), {"stderr": subprocess.PIPE}

    def open(self, bitrate=None):
        """The four pipes, each on a socket pair: [(core option, fd)] for the core, which owns
        the fds from then on (it closes them at its finish)."""
        options = []
        for option, sock in PIPES:
            if option == "remote-audio" and not self.audio:
                continue
            ours, theirs = socket.socketpair()
            try:
                argv, extra = self.pipe_command(sock)
                proc = self._popen(argv, stdin=theirs, stdout=theirs, **extra)
            finally:
                theirs.close()
            self.procs.append(proc)
            options.append((option, ours.detach()))
        if bitrate:
            options.append(("remote-bitrate", bitrate))
        return options

    def report_stream(self, proc):
        """What an ssh -W pipe said, once it has ended: a refused open is beanjar-vnc not serving
        that socket, said as the manager's pipe says it."""
        stderr = getattr(proc, "stderr", None)
        if stderr is None or not hasattr(stderr, "read"):
            return
        from beanjar.access import remote

        try:
            text = stderr.read()
            stderr.close()
        except (OSError, ValueError):
            return
        text = text.decode(errors="replace") if isinstance(text, bytes) else text
        if remote.stream_refused(proc.returncode, text):
            print(
                f"viewer: beanjar-vnc is not serving {self.target} (restart it: beanjar vnc "
                f"stop {self.target}; beanjar vnc start {self.target})",
                file=sys.stderr,
            )
        elif text.strip():
            print(f"viewer: {last_line(text)}", file=sys.stderr)

    def start_status(self, on_snapshot, on_end=None):
        """The VM's numbers for the status bar (StatusFeed), once the window can take them."""
        self.status = StatusFeed(self.target, on_snapshot, on_end, popen=self._popen).start()

    def close(self, wait=3.0):
        """The pipes ended (the core has closed its ends, so they see their stdin end), killed
        if they linger; the VNC stopped if this viewer started it."""
        for proc in self.procs:
            try:
                proc.wait(timeout=wait)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=wait)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            self.report_stream(proc)
        self.procs = []
        if self.status:
            self.status.close(wait)
            self.status = None
        if self.started_vnc:
            self.started_vnc = False
            r = self.command("vnc", "stop", self.target, check=False)
            print(
                f"viewer: stopped beanjar-vnc for {self.target}"
                + (f" ({last_line(r.stderr)})" if r.returncode else ""),
                file=sys.stderr,
            )
