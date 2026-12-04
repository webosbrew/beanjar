#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""beanjar/runtime/vmstats.py (the viewer's numbers without GTK) and `status pipe`: a stand-in
QEMU process and QMP socket, no VM. The JSON line carries the five sources, the micom line and the
standby state, and reads back as the same numbers."""

import json
import os
import select
import shutil
import socket
import subprocess
import threading
import time

import pytest
from beanjar import base
from beanjar.display import pipe
from beanjar.runtime import capacity, vmstats

GIB = 1 << 30


class FakeQmp(threading.Thread):
    """A QMP server on path: greets, answers each command by its id from what a running VM gives."""

    def __init__(self, path, fail=(), drain=False):
        super().__init__(daemon=True)
        self.fail = fail
        self.drain = drain  # ringbuf-read gives each line once, as QEMU's does
        self.drained = False
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(path)
        self.server.listen(1)
        self.reads = 0
        self.start()

    def reply(self, command, now):
        c = command["execute"]
        if c in self.fail:
            return {"error": {"class": "GenericError", "desc": f"no {c}"}}
        if c == "query-blockstats":
            self.reads += 1
            return {"return": [{"stats": {"rd_bytes": 1000 * self.reads, "wr_bytes": 500}}]}
        if c == "query-chardev":
            return {"return": [{"label": "standby", "frontend-open": True}]}
        if c == "qom-get":
            stats = {"stat-total-memory": 2 * GIB, "stat-available-memory": GIB}
            return {"return": {"stats": stats, "last-update": now}}
        if c == "ringbuf-read":
            if self.drain and self.drained:
                return {"return": ""}
            self.drained = True
            return {"return": "swap total=1000 free=900\n"}
        return {"return": {}}

    def run(self):
        """One client at a time, as QEMU's -qmp socket: the next waits for its greeting."""
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            self.serve(conn)

    def serve(self, conn):
        f = conn.makefile("rwb")
        f.write(b'{"QMP":{"version":{}}}\n')
        f.flush()
        for line in f:
            command = json.loads(line)
            out = self.reply(command, time.time()) | {"id": command["id"]}
            f.write(b'{"event":"X"}\n' + json.dumps(out).encode() + b"\n")
            f.flush()
        conn.close()


@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    """A run directory of a stand-in QEMU (a sleep named qemu-fake) with its QMP socket."""
    monkeypatch.setattr(capacity, "memory_headroom_mib", lambda: 1024)
    qemu = tmp_path / "qemu-fake"
    shutil.copy(shutil.which("sleep"), qemu)
    proc = subprocess.Popen([str(qemu), "60"])
    (tmp_path / "qemu.pid").write_text(f"{proc.pid}\n")
    (tmp_path / "micom-status").write_text("standby=0 power=3 ready=1\n")
    base.make_sock_dir(tmp_path)  # where the viewer's QMP socket is
    qmp = FakeQmp(base.sock_path(str(tmp_path), "viewer-qmp.sock"))
    yield str(tmp_path)
    base.remove_sock_dir(str(tmp_path))
    proc.kill()
    proc.wait()
    qmp.server.close()


def test_sample_and_line(run_dir):
    sampler = vmstats.Sampler(run_dir)
    try:
        first = sampler.sample()
        time.sleep(0.2)
        second = sampler.sample()
    finally:
        sampler.close()
    cpu, mem, disk = second.src[vmstats.CPU], second.src[vmstats.MEM], second.src[vmstats.DISK]
    assert cpu.ok and cpu.a >= 0
    assert mem.ok and mem.a == pytest.approx(50.0)  # 1 GiB of 2 GiB used
    assert mem.memory["guest"]["total"] == 2 * GIB // 1024
    assert mem.memory["swap"]["used"] == 100
    assert disk.ok and disk.a > 0
    assert second.power_state is True and second.micom["power"] == 3
    assert first.src[vmstats.CPU] is not second.src[vmstats.CPU]  # copies, not the live sources
    # the JSON line: one line, these keys, and back to the same numbers
    line = second.line()
    assert "\n" not in line
    data = json.loads(line)
    assert list(data) == [
        "version", "cpu", "gpu", "memory", "disk", "net", "micom", "standby"
    ]  # fmt: skip
    assert data["version"] == 1 and data["micom"] == "standby=0 power=3 ready=1"
    assert data["standby"] is True
    assert set(data["cpu"]) == set(vmstats.Source.FIELDS)
    back = vmstats.Snapshot.parse(line)
    assert back.line() == line
    assert back.micom == second.micom and back.power_state is True
    assert back.src[vmstats.MEM].memory == mem.memory
    assert back.src[vmstats.CPU].cores == cpu.cores


def test_two_samplers_share_the_one_client_socket(run_dir):
    """The viewer and `status pipe` of one VM: QEMU serves one QMP client at a time, so neither may
    hold the socket between samples, and the swap line only one of them drained reaches both."""
    os.unlink(base.sock_path(run_dir, "viewer-qmp.sock"))
    qmp = FakeQmp(base.sock_path(run_dir, "viewer-qmp.sock"), drain=True)
    one, two = vmstats.Sampler(run_dir), vmstats.Sampler(run_dir)
    try:
        for _ in range(3):
            snaps = [one.sample(), two.sample()]
            time.sleep(0.1)
    finally:
        one.close()
        two.close()
        qmp.server.close()
    for snap in snaps:
        mem = snap.src[vmstats.MEM]
        assert mem.ok, mem.why
        assert mem.memory["swap"]["used"] == 100, mem.memory["swap_why"]
        assert snap.src[vmstats.DISK].ok, snap.src[vmstats.DISK].why


def test_old_guest_without_balloon(run_dir):
    """A VM started before the balloon or the memory port: the numbers say why, the rest go on."""
    os.unlink(base.sock_path(run_dir, "viewer-qmp.sock"))
    qmp = FakeQmp(base.sock_path(run_dir, "viewer-qmp.sock"), fail=("qom-get", "ringbuf-read"))
    sampler = vmstats.Sampler(run_dir)
    try:
        snap = sampler.sample()
    finally:
        sampler.close()
        qmp.server.close()
    mem = snap.src[vmstats.MEM]
    assert not mem.ok and "no balloon" in mem.why
    assert snap.src[vmstats.CPU].why


def test_no_vm_is_unavailable(tmp_path):
    snap = vmstats.Sampler(str(tmp_path)).sample()
    assert [s.ok for s in snap.src] == [False] * 5
    assert "qemu.pid" in snap.src[vmstats.CPU].why
    assert snap.micom is None and snap.power_state is None
    assert vmstats.Snapshot.parse(snap.line()).src[vmstats.CPU].why == snap.src[vmstats.CPU].why


@pytest.mark.parametrize("text", ["", "x", "[]", '{"version": 2}', '{"cpu": {}}'])
def test_not_a_status_line(text):
    with pytest.raises(ValueError):
        vmstats.Snapshot.parse(text)


class FakeVm:
    name = "tv"

    def __init__(self, run_dir):
        self.run_dir = run_dir

    def pid(self):
        return 1


def test_status_pipe_lines_and_stdin_end(run_dir):
    """A line a second (here 0.1 s), each a Snapshot; it ends when stdin does."""
    stdin_r, stdin_w = os.pipe()
    out_r, out_w = os.pipe()
    done = {}

    def run():
        done["rc"] = pipe.status_pipe(FakeVm(run_dir), stdin_r, out_w, interval=0.1)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    lines = b""
    while lines.count(b"\n") < 3:
        assert select.select([out_r], [], [], 5)[0]
        lines += os.read(out_r, 65536)
    os.close(stdin_w)
    t.join(5)
    assert not t.is_alive() and done["rc"] == 0
    for line in lines.decode().splitlines():
        assert vmstats.Snapshot.parse(line).src[vmstats.CPU].ok in (True, False)
    for fd in (stdin_r, out_r, out_w):
        os.close(fd)


def test_status_pipe_ends_with_the_vm(run_dir):
    vm = FakeVm(run_dir)
    stdin_r, stdin_w = os.pipe()
    out_r, out_w = os.pipe()
    vm.pid = lambda: None
    with pytest.raises(Exception, match="not running"):
        pipe.status_pipe(vm, stdin_r, out_w)
    calls = iter([1, None])
    vm.pid = lambda: next(calls)  # _running, then the first loop, which finds it gone
    assert pipe.status_pipe(vm, stdin_r, out_w, interval=0.05) == 0
    for fd in (stdin_r, stdin_w, out_r, out_w):
        os.close(fd)
