# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""WorldCase: a unittest case of its own fixture world each (tests/lib/world.py), for the CLI
tests that came from tests/unit/manager/test_manager.py. Their helpers keep their names (cli,
cli_json, run_cli, listing, info, vm_toml) and now type each command into `/bin/sh -c` (the
world's beanjar first on PATH): the words quoted as a user quotes them, stdin given, the status,
stdout and stderr read back."""

import json
import os
import shlex
import tempfile
import time
import tomllib
import unittest

import world as worlds

TOP = worlds.TOP
FAKES = worlds.FAKES


def slurp(path, mode="r"):
    with open(path, mode) as f:
        return f.read()


def jload(path):
    with open(path) as f:
        return json.load(f)


def tload(path):
    with open(path, "rb") as f:
        return tomllib.load(f)


def wait_for(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def line(args):
    return shlex.join(["beanjar", *args])


class WorldCase(unittest.TestCase):
    """setUp: a world (self.w) with the names the old tests use: tmp, lib_dir, repo, fw_src (a
    WT1H's extracted paks), src and epk (a .epk in a firmware collection), home (with the user's
    SSH keys), env."""

    vnc = None  # a beanjar-vnc for the world's VMs (BEANJAR_VNC), else the stand-in

    def setUp(self):
        root = tempfile.mkdtemp(prefix="beanjar-e2e-")
        self.w = worlds.World(root, "w")
        if self.vnc:
            self.w.env["BEANJAR_VNC"] = self.vnc
        self.addCleanup(self._end, root)
        self.tmp, self.lib_dir, self.repo = self.w.dir, self.w.lib, self.w.repo
        self.fw_src, self.home, self.env = self.w.firmware, self.w.home, self.w.env
        self.src = os.path.join(self.tmp, "src")
        os.makedirs(self.src)
        self.epk = os.path.join(self.src, "fw.epk")
        with open(self.epk, "wb") as f:
            f.write(b"EPK2" * 1000)
        os.makedirs(os.path.join(self.home, ".ssh"))
        for n, text in (
            ("id_rsa.pub", "ssh-rsa AAAArsa me@pc"),
            ("id_ed25519.pub", "ssh-ed25519 AAAAed me@pc"),
            ("id_ed25519-cert.pub", "ssh-ed25519-cert-v01@openssh.com AAAAcert me@pc"),
            ("id_ed25519", "-----BEGIN OPENSSH PRIVATE KEY-----"),  # gitleaks:allow
        ):
            with open(os.path.join(self.home, ".ssh", n), "w") as f:
                f.write(text + "\n")

    def _end(self, root):
        import shutil

        left = self.w.end()
        shutil.rmtree(root, ignore_errors=True)
        self.assertEqual(left, [], "processes the test left running")

    def mem_available(self, mib):
        with open(self.w.env["BEANJAR_MEMINFO"], "w") as f:
            f.write(
                f"MemTotal:       67108864 kB\nMemFree:        1024 kB\nMemAvailable:   {mib * 1024} kB\n"
            )

    def _sh(self, args, env=None, input=None, timeout=60, cwd=None, merged=False):
        extra = {k: v for k, v in (env or {}).items() if self.w.env.get(k) != v}
        gone = [k for k in self.w.env if env is not None and k not in env]
        text = line(args) + (" 2>&1" if merged else "")
        if gone:
            text = " ".join(f"-u {k}" for k in gone)
            text = f"env {text} " + line(args) + (" 2>&1" if merged else "")
        return self.w.sh(text, input=input, env=extra, cwd=cwd, timeout=timeout)

    def cli(self, *args, ok=True, env=None, timeout=60, input=None, cwd=None):
        """The command's stdout and stderr together; its status 0 (ok), not 0 (not ok) or
        either (None)."""
        r = self._sh(args, env, input, timeout, cwd, merged=True)
        if ok is not None:
            self.assertEqual(r.rc == 0, ok, repr(r))
        return r.out

    def cli_json(self, *args, ok=True, input=None, env=None):
        """A command with --json: its stdout parsed (stderr, its progress, apart); not ok: the
        error object on stderr."""
        r = self._sh([*args, "--json"], env, input)
        self.assertEqual(r.rc == 0, ok, repr(r))
        try:
            return json.loads(r.out) if ok else json.loads(r.err)
        except ValueError:
            self.fail(f"not JSON: {r!r}")

    def run_cli(self, *args, input=None, env=None):
        """A command's (returncode, stdout, stderr), each stream on its own."""
        r = self._sh(args, env, input)
        return r.rc, r.out, r.err

    def listing(self):
        return {r["name"]: r for r in self.cli_json("list")}

    def info(self, name):
        return self.cli_json("show", name)

    def vm_toml(self, name):
        """vm.toml's keys, its tables' as well (as a user reads the file)."""
        out = {}
        for k, v in tload(os.path.join(self.lib_dir, "vms", name, "vm.toml")).items():
            out.update(v) if isinstance(v, dict) else out.__setitem__(k, v)
        return out

    def leftovers(self):
        """Scratch left in the library: vms/.new-*."""
        return [
            os.path.join(self.lib_dir, "vms", n)
            for n in os.listdir(os.path.join(self.lib_dir, "vms"))
            if n.startswith(".")
        ]
