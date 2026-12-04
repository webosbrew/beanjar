# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""This machine's CLI for a VM of host pi, in this process, with the network replaced
(remote.transport, os.execvp of remote.attach, the ssh -W of a byte pipe): what it asks the host.
The host answers with the fixtures' samples. Used by test_forwarded.py."""

import contextlib
import io
import json
import os
import shlex
import subprocess
import tempfile
from unittest import mock

import contract
import hostfake
from beanjar.access import remote
from beanjar.cli import forward, main

PNG = b"\x89PNG\r\n\x1a\n" + b"\0\0\0\rIHDR" + (1280).to_bytes(4, "big") + (720).to_bytes(4, "big")


class Attached(Exception):
    """remote.attach's exec, stopped: the argv it would run."""


class Host:
    """The transport: each ssh command's words recorded as the host's beanjar argv (["sh", COMMAND]
    for a shell command, ["-W", PATH] for a byte pipe), answered from the fixtures."""

    def __init__(self):
        self.calls = []
        self.stdin = []

    def answer(self, words):
        name = " ".join(words[:3])
        if words[:1] == ["show"]:
            return contract.sample("show.json")
        if name == "config show local/tv":
            return contract.sample("config-show.json")
        if words[:1] == ["list"]:
            return contract.sample("list.json")
        if words[:3] == ["io", "usb", "list"]:
            return contract.sample("usb-list.json")
        if words[:2] == ["io", "tuner"]:
            return contract.sample("tuner.json")
        return {"ok": True}

    def transport(self, argv, stdin=None, on_stderr=None, timeout=None):
        if version := hostfake.version_reply(argv):
            return version
        command = argv[-1]
        data = stdin.read() if hasattr(stdin, "read") else stdin
        words = shlex.split(command)
        if words[0] != "beanjar":
            self.calls.append(["sh", command])
            self.stdin.append(data)
            return 0, b"", ""
        words = words[1:]
        self.calls.append(words)
        self.stdin.append(data)
        if words[:1] == ["screenshot"]:
            return 0, PNG, ""
        return 0, json.dumps(self.answer(words)).encode(), ""


@contextlib.contextmanager
def world():
    """A configured host pi (ssh://pi.example) of this machine, in a temporary config."""
    with tempfile.TemporaryDirectory() as tmp:
        env = {
            "XDG_CONFIG_HOME": os.path.join(tmp, "config"),
            "BEANJAR_LIBRARY": os.path.join(tmp, "lib"),
            "XDG_RUNTIME_DIR": tmp,
        }
        with mock.patch.dict(os.environ, env):
            remote.add_host("pi", "ssh://pi.example")
            yield tmp


def run(argv, stdin=b""):
    """The command argv (a VM pi/tv) run here: (status, Host) with what pi was asked."""
    host = Host()

    def execvp(program, args):
        raise Attached(args)

    def stream(args, **kw):
        host.calls.append(args[args.index("-W") : args.index("-W") + 2])
        host.stdin.append(None)
        return subprocess.CompletedProcess(args, 0, "", "")

    out, err = io.StringIO(), io.StringIO()
    out.buffer = io.BytesIO()
    stdin_file = io.TextIOWrapper(io.BytesIO(stdin))
    with (
        mock.patch.object(remote, "transport", host.transport),
        mock.patch.object(remote.os, "execvp", execvp),
        mock.patch.object(forward.subprocess, "run", stream),
        mock.patch("sys.stdin", stdin_file),
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
    ):
        try:
            rc = main.main(list(argv))
        except Attached as e:
            args = e.args[0]
            words = shlex.split(args[-1])
            host.calls.append(words[1:])
            host.stdin.append("stdio")
            rc = 0
        except SystemExit as e:
            rc = e.code
    host.err = err.getvalue()
    return rc, host
