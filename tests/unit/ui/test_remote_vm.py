# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The viewer's VM on another host (beanjar_ui/viewer/remote_vm.py), no GTK or host: the manager's
commands it runs, the beanjar-vnc it starts and stops only when it started it, the pipes it hands
the core, the title's version from the host's list, and --vm's options (main.parse)."""

import json
import os
import socket
import subprocess
import sys

import pytest

for package in ("ui", "core"):
    sys.path.append(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "host", package)
    )
from beanjar_ui.viewer import main  # noqa: E402
from beanjar_ui.viewer import remote_vm as rv  # noqa: E402


@pytest.fixture(autouse=True)
def no_host(monkeypatch):
    """No test reaches a host for its memory: unknown unless the test says (host_available_mib)."""
    asked = []
    monkeypatch.setattr(rv, "host_available_mib", lambda host: asked.append(host))
    return asked


@pytest.fixture(autouse=True)
def configured_host(monkeypatch):
    from beanjar.access import remote

    monkeypatch.setattr(remote, "hosts", lambda: {"pi": "ssh://pi.example"})
    monkeypatch.setattr(remote, "control_dir", lambda: "/run/ctl")


class Fake:
    """subprocess.run and Popen: records the beanjar words, answers show with state and vnc."""

    def __init__(self, state="Running", vnc=None, fail=(), why="beanjar: no\nreason here\n"):
        self.state, self.vnc, self.fail, self.why = state, vnc, fail, why
        self.calls, self.popened = [], []

    def run(self, argv, **kw):
        words = argv[3:]  # after python -m beanjar
        self.calls.append(words)
        assert kw["env"]["PYTHONPATH"].split(os.pathsep)[0].endswith("core")
        if words[0] in self.fail:
            return subprocess.CompletedProcess(argv, 1, "", self.why)
        out = ""
        if words[0] == "list":
            assert words == ["list", "--host", "pi", "--json"]
            rows = [{"name": "other", "platform": "webOS 4"}]
            rows.append({"name": "tv", "platform": "webOS 23", "touch": True, "portrait": False})
            out = json.dumps(rows)
        if words[0] == "show":
            show = {"state": self.state, "vnc": self.vnc, "platform": "webOS"}
            out = json.dumps(
                show
                | {
                    "broadcast": "arib",
                    "fw": "/srv/fw/43.21.89.01-X",
                    "dir": "/vms/tv",
                    "socket_dir": "/vms/tv/s",
                }
            )
        return subprocess.CompletedProcess(argv, 0, out, "")

    def popen(self, argv, stdin, stdout, **kw):
        assert stdin is stdout and isinstance(stdin, socket.socket)
        end = socket.socket(fileno=os.dup(stdin.fileno()))
        # ssh -W SOCKET
        self.popened.append((argv[argv.index("-W") : argv.index("-W") + 2], end))
        return Popen(end)


class Popen:
    def __init__(self, end):
        self.end = end

    def wait(self, timeout=None):
        self.end.close()
        return 0


def test_prepare_starts_and_stops_vnc():
    f = Fake(vnc=None)
    vm = rv.RemoteVm("pi/tv", run=f.run, popen=f.popen)
    info = vm.prepare()
    assert info == {
        "platform": "webOS",
        "title": "webOS 23",
        "touch": True,
        "broadcast": "arib",
        "firmware": "43.21.89.01-X",
    }
    assert main.remote_layout("auto", info) == "japan"
    assert main.titles("pi/tv", info)[0] == "webOS 23"
    assert [c for c in f.calls if c[0] != "list"] == [
        ["show", "pi/tv", "--json"],
        ["vnc", "start", "pi/tv", "--port", "0", "--json"],
    ]
    options = vm.open(bitrate=4000)
    assert [o for o, _ in options] == [
        "remote-video", "remote-audio", "remote-rfb", "remote-input", "remote-bitrate"
    ]  # fmt: skip
    assert [w for w, _ in f.popened] == [
        ["-W", "/vms/tv/s/video-local.sock"],
        ["-W", "/vms/tv/s/audio-local.sock"],
        ["-W", "/vms/tv/s/rfb-local.sock"],
        ["-W", "/vms/tv/s/remote-local.sock"],
    ]
    # the core's end of each pair reaches the pipe's stdio
    for (_option, fd), (_words, end) in zip(options, f.popened):
        os.write(fd, b"h264\n")
        assert end.recv(16) == b"h264\n"
        os.close(fd)
    vm.close()
    assert f.calls[-1] == ["vnc", "stop", "pi/tv"]


def test_vnc_running_is_left_alone():
    f = Fake(vnc={"pid": 5})
    vm = rv.RemoteVm("pi/tv", run=f.run, popen=f.popen, audio=False)
    vm.prepare()
    options = vm.open()
    assert [o for o, _ in options] == ["remote-video", "remote-rfb", "remote-input"]
    for _o, fd in options:
        os.close(fd)
    vm.close()
    assert sorted(c[0] for c in f.calls) == ["list", "show"]


def test_title_without_list():
    """A host whose list fails still opens, its title the platform alone."""
    f = Fake(fail=("list",))
    info = rv.RemoteVm("pi/tv", run=f.run, popen=f.popen).prepare()
    assert info["platform"] == "webOS" and "title" not in info


def test_refusals():
    with pytest.raises(rv.RemoteError, match="not running"):
        rv.RemoteVm("pi/tv", run=Fake(state="Off").run).prepare()
    f = Fake(fail=("vnc",))
    with pytest.raises(rv.RemoteError, match="reason here"):
        rv.RemoteVm("pi/tv", run=f.run).prepare()
    # a host of another protocol: the refusal's line instead of a window, nothing started there
    line = "pi runs protocol 3, this machine 4: update pi"
    f = Fake(fail=("show", "list"), why=f"beanjar: {line}\n")
    with pytest.raises(rv.RemoteError) as e:
        rv.RemoteVm("pi/tv", run=f.run).prepare()
    assert str(e.value) == f"beanjar: {line}"
    assert not [c for c in f.calls if c[0] == "vnc"]
    # with --json (show's), its error object's message
    error = {"error": line, "protocol": {"host": "pi", "found": 3, "expected": 4}}
    f = Fake(fail=("show", "list"), why=json.dumps(error) + "\n")
    with pytest.raises(rv.RemoteError) as e:
        rv.RemoteVm("pi/tv", run=f.run).prepare()
    assert str(e.value) == line
    for bad in ("tv", "pi/", "/tv", "a/b/c"):
        with pytest.raises(ValueError):
            rv.split_target(bad)


def test_low_memory_host_refused(no_host):
    """beanjar-vnc is not started on a host with less than VNC_MEMORY_MIB available: the viewer
    says how much it has and needs; at the threshold, or when it cannot tell, it starts it as
    before; a beanjar-vnc already running is used without asking."""
    f = Fake(vnc=None)
    low = rv.VNC_MEMORY_MIB - 1
    with pytest.raises(rv.RemoteError) as e:
        rv.RemoteVm("pi/tv", run=f.run, available=lambda host: low).prepare()
    assert f"pi has {low} MiB of memory available" in str(e.value)
    assert f"needs {rv.VNC_MEMORY_MIB} MiB there: not started" in str(e.value)
    assert not [c for c in f.calls if c[0] == "vnc"]
    f = Fake(vnc=None)
    rv.RemoteVm("pi/tv", run=f.run, available=lambda host: rv.VNC_MEMORY_MIB).prepare()
    assert ["vnc", "start", "pi/tv", "--port", "0", "--json"] in f.calls
    f = Fake(vnc=None)
    rv.RemoteVm("pi/tv", run=f.run).prepare()  # unknown: no_host answers None
    assert no_host == ["pi"] and ["vnc", "start", "pi/tv", "--port", "0", "--json"] in f.calls
    f = Fake(vnc={"pid": 5})
    rv.RemoteVm("pi/tv", run=f.run, available=lambda host: 0).prepare()
    assert not [c for c in f.calls if c[0] == "vnc"]


def test_host_available_mib(monkeypatch):
    """MemAvailable from the host's /proc/meminfo over the shared connection, in MiB; None when
    the host cannot be asked or says nothing of it."""
    from beanjar.access import remote
    from beanjar.base import Error

    monkeypatch.undo()  # the autouse stand-in off: the real function, its transport faked
    monkeypatch.setattr(remote, "hosts", lambda: {"pi": "ssh://pi"})
    said = {}

    def shell(name, uri, command, stdin=None, timeout=None):
        said.update(name=name, uri=uri, command=command)
        if "error" in said:
            raise remote.HostError(name, "ssh failed")
        return b"MemTotal:  3942400 kB\nMemAvailable:  60416 kB\n"  # remote.shell's bytes

    monkeypatch.setattr(remote, "shell", shell)
    assert rv.host_available_mib("pi") == 59
    assert said == {"name": "pi", "uri": "ssh://pi", "command": "cat /proc/meminfo"}
    said["error"] = True
    assert rv.host_available_mib("pi") is None
    assert rv.host_available_mib("other") is None  # not a configured host
    assert issubclass(remote.HostError, Error)


def test_options():
    o = main.parse(["--vm", "pi/tv", "--bitrate", "4000", "--latency-probe", "500", "--remote"])
    assert (o["vm"], o["bitrate"], o["probe"], o["remote"]) == ("pi/tv", 4000, 500, True)
    for bad in (
        ["--vm", "tv"],
        ["--vm", "pi/tv", "--bitrate", "50"],
        ["unix:path=/x", "--vm", "pi/tv"],
        ["unix:path=/x", "--bitrate", "4000"],
    ):
        with pytest.raises(SystemExit):
            main.parse(bad)


class StatusPopen:
    """Popen of `status pipe`: stdout and stderr as text, what the host's beanjar would say."""

    def __init__(self, out="", err="", code=0):
        import io

        self.stdout, self.stderr, self.code = io.StringIO(out), io.StringIO(err), code
        self.stdin = io.StringIO()

    def wait(self, timeout=None):
        return self.code


def snapshot_line():
    from beanjar.runtime import vmstats

    src = [vmstats.Source() for _ in vmstats.NAMES]
    src[vmstats.CPU].ok, src[vmstats.CPU].a = True, 42.0
    return vmstats.Snapshot(src, "standby=0 power=3", True).line() + "\n"


def test_status_feed_reads_lines():
    seen, ended = [], []
    words = []

    def popen(argv, **kw):
        words.append(argv[3:])
        return StatusPopen(out=snapshot_line() + "not a line\n" + snapshot_line())

    feed = rv.StatusFeed("pi/tv", seen.append, lambda: ended.append(1), popen=popen).start()
    feed.thread.join(5)
    assert words == [["status", "pipe", "pi/tv"]]
    assert [s.src[0].a for s in seen] == [42.0, 42.0] and seen[0].power_state is True
    assert ended == [1]
    feed.close()


def test_status_feed_ended_without_lines(capsys):
    """A pipe that ends without a line (the VM stopped meanwhile): no snapshot, no error raised,
    one line on stderr with its reason."""
    seen, ended = [], []
    err = "beanjar: VM tv is not running\n"
    feed = rv.StatusFeed(
        "pi/tv", seen.append, lambda: ended.append(1), popen=lambda *a, **k: StatusPopen("", err, 2)
    ).start()
    feed.thread.join(5)
    assert seen == [] and ended == [1]
    lines = capsys.readouterr().err.splitlines()
    assert lines == ["viewer: no status for pi/tv: beanjar: VM tv is not running"]
    feed.close()


def test_remote_vm_starts_and_closes_status():
    f = Fake(vnc={"pid": 5})
    vm = rv.RemoteVm("pi/tv", run=f.run, popen=f.popen)
    made = []
    vm.status = None

    def popen(argv, **kw):
        made.append(argv[3:])
        return StatusPopen(out=snapshot_line())

    vm._popen = popen
    vm.start_status(lambda s: None)
    vm.status.thread.join(5)
    assert made == [["status", "pipe", "pi/tv"]]
    vm.close()
    assert vm.status is None
