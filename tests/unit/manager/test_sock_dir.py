# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""A VM's Unix sockets are in a short directory that does not depend on its run directory
(beanjar.base.sock_dir): a socket's path may not be longer than 107 bytes, a checkout's may."""

import os
import socket
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "host/core"))
from beanjar import base  # noqa: E402

LIMIT = 107


def long_run(tmp_path):
    run = tmp_path.joinpath(*["a-long-directory-name-of-a-worktree"] * 4, "run")
    run.mkdir(parents=True)
    assert len(str(run / "sockets" / "vhost-user-gpu.sock")) > LIMIT
    return str(run)


def test_short_wherever_the_run_directory_is(tmp_path):
    run = long_run(tmp_path)
    socks = base.make_sock_dir(run)
    assert len(os.path.join(socks, "vhost-user-gpu.sock")) < LIMIT
    assert stat.S_IMODE(os.stat(socks).st_mode) == 0o700
    assert os.readlink(os.path.join(run, base.SOCK_LINK)) == socks
    assert os.readlink(os.path.join(socks, base.RUN_LINK)) == run
    assert base.sock_dir(run) == socks
    # a socket there binds and connects, which one in the run directory could not
    path = base.sock_path(run, "qmp.sock")
    with socket.socket(socket.AF_UNIX) as srv, socket.socket(socket.AF_UNIX) as cli:
        srv.bind(path)
        srv.listen(1)
        cli.connect(path)
    with pytest.raises(OSError), socket.socket(socket.AF_UNIX) as s:
        s.bind(os.path.join(run, "qmp.sock"))
    base.remove_sock_dir(run)
    assert not os.path.exists(socks)


def test_known_before_the_start_and_stable(tmp_path):
    run = long_run(tmp_path)
    before = base.sock_dir(run)  # as a manager's VM object has it before the VM starts
    assert base.make_sock_dir(run) == before == base.make_sock_dir(run)
    assert base.make_sock_dir(str(tmp_path)) != before  # one directory a run directory
    base.remove_sock_dir(run)
    base.remove_sock_dir(str(tmp_path))


def test_without_a_runtime_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    run = long_run(tmp_path)
    socks = base.make_sock_dir(run)
    try:
        assert socks.startswith(f"/tmp/beanjar-{os.getuid()}/")
        assert stat.S_IMODE(os.stat(os.path.dirname(socks)).st_mode) == 0o700
    finally:
        base.remove_sock_dir(run)
