# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Fixture worlds: a machine's beanjar setting of its own (HOME, config, runtime directory,
library, a stub repo with the h13-afro guest payload, a WT1H firmware folder) in one directory,
with the stand-ins for what a VM runs (tests/fakes: fake-vm and qemu-system-fake as the launcher
and QEMU, fake-beanjar-vnc, fake-beanjar-viewer), no systemd (VM_SYSTEMD=0: each VM a session of
its own). Two of them on one machine are two hosts: link(a, b, "pi") registers b as a's host pi,
reached through tests/fakes/fake-ssh, which runs b's commands in b's world and serves ssh -W to its
sockets. Nothing goes over a network, and every process a world starts is ended by end()."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time

TOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FAKES = os.path.join(TOP, "tests", "fakes")
CORE = os.path.join(TOP, "host", "core")
FW = "05.06.10.01-HE_DTV_WT1H_AFAAABAA"  # a WT1H: h13-afro
BOARD = os.path.join("guest", "layers", "soc", "h13", "rootfs", "etc", "emulator", "board.cmdline")
PIDFILES = ("qemu.pid", "launcher.pid", "vnc.pid", "viewer.pid")


class World:
    def __init__(self, root, name):
        if CORE not in sys.path:
            sys.path.insert(0, CORE)
        from beanjar.firmware import targets

        self.name = name
        self.dir = os.path.join(root, name)
        d = lambda *p: os.path.join(self.dir, *p)  # noqa: E731
        self.home, self.lib, self.repo, self.bin = d("home"), d("lib"), d("repo"), d("bin")
        self.run = d("run")
        self.hosts_file = d("ssh-hosts.json")
        for path in (self.home, self.lib, self.bin, d("config")):
            os.makedirs(path, exist_ok=True)
        os.makedirs(self.run, mode=0o700, exist_ok=True)
        for layer in targets.always_layers(("h13", "afro")):
            os.makedirs(
                os.path.join(self.repo, "build", "layers", "h13-afro", layer), exist_ok=True
            )
        os.makedirs(os.path.dirname(os.path.join(self.repo, BOARD)), exist_ok=True)
        shutil.copyfile(os.path.join(TOP, BOARD), os.path.join(self.repo, BOARD))
        self.firmware = d("fws", FW)
        os.makedirs(self.firmware, exist_ok=True)
        with open(os.path.join(FAKES, "trust-rootfs.pak"), "rb") as src:
            rootfs = src.read() + name.encode()
        with open(os.path.join(self.firmware, "rootfs.pak"), "wb") as f:
            f.write(rootfs)
        with open(os.path.join(self.firmware, "fonts.pak"), "wb") as f:
            f.write(b"hsqs fonts")
        with open(d("meminfo"), "w") as f:
            f.write("MemTotal: 67108864 kB\nMemFree: 1024 kB\nMemAvailable: 33554432 kB\n")
        with open(os.path.join(self.bin, "beanjar"), "w") as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{FAKES}/host-beanjar" "$@"\n')
        os.chmod(os.path.join(self.bin, "beanjar"), 0o755)
        os.symlink(os.path.join(FAKES, "fake-ssh"), os.path.join(self.bin, "ssh"))
        self.write_hosts({})
        keep = {
            k: os.environ[k]
            for k in ("LANG", "LC_ALL", "TZ", "COVERAGE_PROCESS_START")
            if k in os.environ
        }
        # a coverage build's sitecustomize.py (meson/coverage) stays on the path, after the core
        inherited = os.environ.get("PYTHONPATH")
        self.env = {
            **keep,
            "PATH": self.bin + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": self.home,
            "XDG_CONFIG_HOME": d("config"),
            "XDG_RUNTIME_DIR": self.run,
            "BEANJAR_LIBRARY": self.lib,
            "BEANJAR_LAUNCHER": os.path.join(FAKES, "fake-vm"),
            "BEANJAR_VIEWER": os.path.join(FAKES, "fake-beanjar-viewer"),
            "BEANJAR_VNC": os.path.join(FAKES, "fake-beanjar-vnc"),
            "BEANJAR_EPK2EXTRACT": os.path.join(FAKES, "fake-epk2extract"),
            "BEANJAR_MEMINFO": d("meminfo"),
            "VM_SYSTEMD": "0",
            "PYTHONPATH": CORE + (os.pathsep + inherited if inherited else ""),
            "PYTHONDONTWRITEBYTECODE": "1",
            "WORLD_REPO": self.repo,
            "FAKE_SSH_HOSTS": self.hosts_file,
            "FAKE_SSH_LOG": d("ssh.log"),
        }

    def add_target(self, target, firmware, release):
        """A firmware stand-in of another target (chip, release) than WT1H's, and the guest
        payload its VMs need: build/layers/<target>/ and the SoC's board files in the stub repo,
        and fws/<firmware>/ with a rootfs.pak whose etc/starfish-release is release (a SquashFS,
        made with mksquashfs) and a fonts.pak. Returns the firmware's directory."""
        from beanjar.firmware import targets

        chip, _release = target
        for layer in targets.always_layers(target):
            os.makedirs(
                os.path.join(self.repo, "build", "layers", "-".join(target), layer), exist_ok=True
            )
        board = os.path.dirname(BOARD).replace(os.sep + "h13" + os.sep, os.sep + chip + os.sep)
        shutil.copytree(
            os.path.join(TOP, board), os.path.join(self.repo, board), dirs_exist_ok=True
        )
        fw = os.path.join(self.dir, "fws", firmware)
        tree = os.path.join(self.dir, "fws", "." + firmware, "etc")
        os.makedirs(tree, exist_ok=True)
        os.makedirs(fw, exist_ok=True)
        with open(os.path.join(tree, "starfish-release"), "w") as f:
            f.write(release + "\n")
        subprocess.run(
            ["mksquashfs", os.path.dirname(tree), os.path.join(fw, "rootfs.pak"), "-quiet",
             "-noappend", "-all-root"],
            check=True, stdout=subprocess.DEVNULL,
        )  # fmt: skip
        with open(os.path.join(fw, "fonts.pak"), "wb") as f:
            f.write(b"hsqs fonts")
        return fw

    def sh(self, line, input=None, env=None, cwd=None, timeout=60):
        """line as a user types it: `/bin/sh -c line` in this world (its beanjar, tests/fakes/
        host-beanjar, first on PATH; env: variables of the moment; cwd: default HOME), stdin
        input (text or bytes); a Run."""
        binary = isinstance(input, bytes)
        p = subprocess.run(
            ["/bin/sh", "-c", line],
            env=dict(self.env, **(env or {})),
            cwd=cwd or self.home,
            input=input,
            stdin=None if input is not None else subprocess.DEVNULL,
            capture_output=True,
            text=not binary,
            timeout=timeout,
        )
        return Run(line, p.returncode, p.stdout, p.stderr)

    def write_hosts(self, hosts):
        with open(self.hosts_file + ".tmp", "w") as f:
            json.dump(hosts, f)
        os.replace(self.hosts_file + ".tmp", self.hosts_file)

    def cli(self, *args, input=None, check=True, timeout=60):
        """`beanjar ARGS` in this world: the CompletedProcess (text), its status checked."""
        p = subprocess.run(
            [sys.executable, "-m", "beanjar", "--repo", self.repo, *args],
            env=self.env,
            input=input,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if check and p.returncode:
            raise AssertionError(
                f"{self.name}: beanjar {' '.join(args)}: {p.returncode}\n{p.stderr}"
            )
        return p

    def json(self, *args, **kw):
        return json.loads(self.cli(*args, "--json", **kw).stdout)

    def vm_dir(self, name):
        return os.path.join(self.lib, "vms", name)

    def create(self, name):
        self.cli("create", name, "--import", "--firmware", self.firmware)

    def ssh_calls(self):
        try:
            with open(self.env["FAKE_SSH_LOG"]) as f:
                return [json.loads(line) for line in f]
        except FileNotFoundError:
            return []

    def end(self):
        """Every process of the world's VMs (QEMU's session, beanjar-vnc, a viewer) ended; then
        whatever else still runs from the world's directory (leftovers()), by pid. Returns the
        leftovers it had to end that way."""
        for root, _dirs, files in os.walk(self.lib):
            for n in files:
                if n in PIDFILES:
                    _end(os.path.join(root, n), group=n == "launcher.pid")
        left = self.leftovers()
        for pid, _cmd in left:
            _end_pid(pid)
        return left

    def leftovers(self):
        """[(pid, cmdline)] of the processes whose command line names the world's directory."""
        out = []
        for entry in os.listdir("/proc"):
            if not entry.isdigit() or int(entry) == os.getpid():
                continue
            try:
                with open(f"/proc/{entry}/cmdline", "rb") as f:
                    cmd = f.read().replace(b"\0", b" ").decode(errors="replace").strip()
            except OSError:
                continue
            if self.dir + os.sep in cmd or cmd.endswith(self.dir):
                out.append((int(entry), cmd))
        return out


class Run:
    """A line's outcome: rc, out (stdout) and err (stderr); json(), stdout parsed; error(), the
    JSON error object on stderr."""

    def __init__(self, line, rc, out, err):
        self.line, self.rc, self.out, self.err = line, rc, out, err

    def __repr__(self):
        return f"$ {self.line}\n[{self.rc}]\n{self.out}{self.err}"

    def json(self):
        return json.loads(self.out)

    def error(self):
        return json.loads(self.err)


def link(here, there, host):
    """there as here's host called host: in here's config (beanjar host add), and in the
    stand-in ssh's hosts, with there's env. env: there's, extra variables of the moment."""
    here.cli("host", "add", host, f"ssh://{host}.example")
    reach(here, there, host)


def reach(here, there, host, **extra):
    """here's stand-in ssh reaches host as there's world, with extra variables (a protocol)."""
    here.write_hosts({f"{host}.example": {"env": dict(there.env, **extra), "cwd": there.home}})
    try:
        os.unlink(os.path.join(here.run, "beanjar-ssh", f"version-{host}.json"))
    except FileNotFoundError:
        pass  # the identity kept by remote.identity: asked again


def _end(pidfile, group):
    try:
        with open(pidfile) as f:
            pid = int(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return
    _end_pid(pid, group)


def _end_pid(pid, group=False):
    """SIGTERM to pid (its process group with group), SIGKILL after 5 s."""
    send = os.killpg if group else os.kill
    try:
        send(pid, signal.SIGTERM)
    except OSError:
        return
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        try:
            if os.waitpid(pid, os.WNOHANG)[0]:
                return
        except ChildProcessError:
            pass
        time.sleep(0.05)
    try:
        send(pid, signal.SIGKILL)
    except OSError:
        pass
