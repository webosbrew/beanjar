# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""tests/e2e: the real beanjar from a shell, as a user types it (docs/dev/guides/testing.md,
"The e2e tier"). Each module gets fixture worlds of its own (tests/lib/world.py: HOME, config,
runtime directory, library, a stub repo, the stand-ins of tests/fakes), its VMs made by
`beanjar create` from a firmware stand-in, and runs its lines with World.sh (`/bin/sh -c`, the
world's beanjar first on PATH). What a world started is ended with it, and a process of it still
running then fails the module."""

import os
import shutil
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import world as worlds  # noqa: E402 (tests/lib, on the path from tests/conftest.py)


@pytest.fixture(scope="module")
def make_world(tmp_path_factory):
    """make_world(name, vnc=None, **env): a fresh fixture world of the module, ended with it;
    vnc, a beanjar-vnc for its VMs (BEANJAR_VNC) in place of the stand-in; env, variables of its
    own (a build's helper: BEANJAR_VIRTPAD, a stand-in's knob)."""
    root = str(tmp_path_factory.mktemp("e2e"))
    made = []

    def make(name, vnc=None, **env):
        w = worlds.World(root, name)
        if vnc:
            w.env["BEANJAR_VNC"] = vnc
        w.env.update(env)
        made.append(w)
        return w

    yield make
    left = []
    for w in made:
        left += w.end()
    shutil.rmtree(root, ignore_errors=True)
    assert not left, f"processes the module left running (ended now): {left}"
