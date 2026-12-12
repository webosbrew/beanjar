# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Booting in the foreground (launch.run) and its helpers' lifecycle: the helpers (shell, capture
and IR relays) listen on their owner-only sockets before QEMU starts, are children of the launcher's
pid (which QEMU is exec'd into, so they end with it) and are gone after QEMU exits, however it
exits, or when the start itself fails.

The launcher runs in a child process (the exec replaces it), with launch.materialize replaced by a
plan of those three helpers and a stand-in QEMU (a script that records that it started, waits for a
file and then exits or kills itself). The helpers are the real modules."""

import json
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

from launchkit import TOP

CORE = os.path.join(TOP, "host", "core")
SETTLE_S = 15  # a helper polls its owner's pid about once a second

DRIVER = textwrap.dedent(
    """
    import json, os, sys
    from types import SimpleNamespace
    from beanjar.runtime import launch

    spec = json.loads(os.environ["FOREGROUND_SPEC"])

    def materialize(words, env=None):
        if spec.get("fail"):
            raise launch.Error(spec["fail"])
        run = spec["run_dir"]
        return SimpleNamespace(
            run_dir=run,
            env=dict(os.environ),
            argv=spec["argv"],
            wrap="",
            gpu_backend_argv=None,
            hub_argv=None,
            presented=(),
            ir_relay=(run + "/ir.sock", run + "/qemu-ir.sock", run + "/qmp.sock", run + "/micom"),
            capture_relay=(run + "/capture.sock", run + "/qemu-capture.sock", None),
            shell_relay=(spec["shell_sock"], run + "/qemu-shell.sock"),
        )

    launch.materialize = materialize
    try:
        sys.exit(launch.run([]))
    except launch.Error as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    """
)

QEMU = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import os, signal, sys, time
    run = os.environ["FAKE_RUN"]
    open(run + "/qemu.started", "w").write(str(os.getpid()))
    while not os.path.exists(run + "/go"):
        time.sleep(0.02)
    how = open(run + "/go").read().strip()
    if how == "kill":
        os.kill(os.getpid(), signal.SIGKILL)
    sys.exit(int(how))
    """
)

HELPERS = ("beanjar.access.guestshell", "beanjar.display.capture_relay", "beanjar.devices.ir_relay")


def children(pid):
    """{pid: argv} of the processes whose parent is pid."""
    out = {}
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/stat") as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
            if ppid == pid:
                with open(f"/proc/{d}/cmdline", "rb") as f:
                    out[int(d)] = f.read().decode().split("\0")
        except (OSError, ValueError, IndexError):
            continue
    return out


def gone(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        return True


class ForegroundTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="beanjar-fg-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.run_dir = os.path.join(self.tmp, "run")
        os.makedirs(self.run_dir)
        self.procs, self.helpers = [], set()
        self.addCleanup(self.reap)
        self.qemu = os.path.join(self.tmp, "qemu-system-fake-fg")
        with open(self.qemu, "w") as f:
            f.write(QEMU)
        os.chmod(self.qemu, 0o755)
        self.driver = os.path.join(self.tmp, "driver.py")
        with open(self.driver, "w") as f:
            f.write(DRIVER)

    def reap(self):
        """No process of ours is left, whatever a test did."""
        for pid in self.helpers | set(self.mine()):
            if not gone(pid):
                os.kill(pid, signal.SIGKILL)
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()

    def mine(self):
        """{pid: argv} of the processes named after this test's run directory (its helpers)."""
        out = {}
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    with open(f"/proc/{d}/cmdline", "rb") as f:
                        argv = f.read().decode().split("\0")
                except OSError:
                    continue
                if self.run_dir in argv:
                    out[int(d)] = argv
        return out

    def start(self, **spec):
        spec = {
            "run_dir": self.run_dir,
            "argv": [self.qemu],
            "shell_sock": os.path.join(self.run_dir, "shell.sock"),
            **spec,
        }
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": CORE,
            "FOREGROUND_SPEC": json.dumps(spec),
            "FAKE_RUN": self.run_dir,
        }
        p = subprocess.Popen(
            [sys.executable, self.driver],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.procs.append(p)
        return p

    def wait_for(self, what, cond, timeout=SETTLE_S):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return
            time.sleep(0.05)
        self.fail(f"timed out waiting for {what}")

    def started(self, p):
        """QEMU has started (it was exec'd into the launcher: same pid); its helpers' pids."""
        self.wait_for("QEMU", lambda: os.path.exists(os.path.join(self.run_dir, "qemu.started")))
        with open(os.path.join(self.run_dir, "qemu.started")) as f:
            self.assertEqual(int(f.read()), p.pid)
        kids = children(p.pid)
        self.helpers = set(kids)
        return kids

    def go(self, how):
        with open(os.path.join(self.run_dir, "go"), "w") as f:
            f.write(how)

    def assert_helpers_end(self, pids):
        self.wait_for("the helpers to end", lambda: all(gone(pid) for pid in pids))

    def test_helpers_start_before_qemu_and_end_with_it(self):
        p = self.start()
        kids = self.started(p)
        self.assertEqual(len(kids), 3, kids)
        for module in HELPERS:
            self.assertEqual(sum(1 for k in kids.values() if "-m" in k and module in k), 1, module)
        # their sockets listen, the owner's alone, by the time QEMU runs
        for name in ("shell.sock", "capture.sock", "ir.sock"):
            path = os.path.join(self.run_dir, name)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600, name)
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(5)
                s.connect(path)
        # every helper is told QEMU's pid, which is the launcher's
        for argv in kids.values():
            self.assertEqual(argv[argv.index("-m") + 2], str(p.pid), argv)
        self.go("0")
        self.assertEqual(p.wait(timeout=30), 0)
        self.assert_helpers_end(kids)

    def test_qemu_exit_status_is_the_launchers(self):
        p = self.start()
        kids = self.started(p)
        self.go("3")
        self.assertEqual(p.wait(timeout=30), 3)
        self.assert_helpers_end(kids)

    def test_qemu_crash_leaves_no_helper(self):
        p = self.start()
        kids = self.started(p)
        self.go("kill")
        self.assertEqual(p.wait(timeout=30), -signal.SIGKILL)
        self.assert_helpers_end(kids)

    def test_qemu_that_exits_at_once_leaves_no_helper(self):
        """QEMU is told to exit before it has even started: the helpers, just started, still end."""
        self.go("1")
        p = self.start()
        self.assertEqual(p.wait(timeout=30), 1)
        for log in ("shell-relay.log", "capture-relay.log", "ir-relay.log"):
            self.assertTrue(os.path.exists(os.path.join(self.run_dir, log)), log)
        self.helpers = set(self.mine())
        self.assert_helpers_end(self.helpers)

    def test_failed_start_leaves_no_helper(self):
        """The start fails after the first helpers started (the shell relay's socket cannot be
        made): the launcher ends with an error and the helpers that started end with it."""
        p = self.start(shell_sock=os.path.join(self.run_dir, "no-such-directory", "shell.sock"))
        _out, err = p.communicate(timeout=30)
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn("Traceback", err)
        self.assertIn(os.path.join(self.run_dir, "no-such-directory", "shell.sock"), err)
        self.assertIn("No such file or directory", err)
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "qemu.started")))
        self.helpers = set(self.mine())
        self.assert_helpers_end(self.helpers)

    def test_refused_plan_starts_nothing(self):
        p = self.start(fail="EEPROM: the chip is too small")
        _out, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 1)
        self.assertIn("EEPROM: the chip is too small", err)
        self.assertEqual(self.mine(), {})
        self.assertEqual(os.listdir(self.run_dir), [], "no socket or record before the plan")

    def test_stale_sockets_are_replaced(self):
        """A socket file left by a run that was killed does not stop the next run."""
        for name in ("shell.sock", "capture.sock", "ir.sock"):
            with socket.socket(socket.AF_UNIX) as s:
                s.bind(os.path.join(self.run_dir, name))
        p = self.start()
        kids = self.started(p)
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(5)
            s.connect(os.path.join(self.run_dir, "shell.sock"))
        self.go("0")
        p.wait(timeout=30)
        self.assert_helpers_end(kids)


if __name__ == "__main__":
    unittest.main()
