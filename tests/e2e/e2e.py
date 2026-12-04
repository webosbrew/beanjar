# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""What the e2e modules share besides their worlds (conftest.py): checks of a line's outcome,
skips for a missing tool, waits."""

import os
import shutil
import time

import pytest


def need(*tools):
    """Skips, saying which, unless every tool is on PATH."""
    missing = [t for t in tools if not shutil.which(t)]
    if missing:
        pytest.skip(f"needs {', '.join(missing)}")


def check(run, rc=0, out=None, err=None):
    """run (World.sh's) has status rc, and out and err in its stdout and stderr; returns it."""
    assert run.rc == rc, run
    if out is not None:
        assert out in run.out, run
    if err is not None:
        assert err in run.err, run
    return run


def wait_for(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def slurp(path, mode="r"):
    with open(path, mode) as f:
        return f.read()


def lines(path):
    """path's lines, [] while it is not there."""
    try:
        return slurp(path).splitlines()
    except FileNotFoundError:
        return []


def run_dir(w, vm):
    return os.path.join(w.vm_dir(vm), "run")
