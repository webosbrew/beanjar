# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Scratch space on disk for tests that write megabytes (the tuner's transport streams): /tmp is
RAM on some hosts, and a parallel build can fill it. Under `meson test` it is the build
directory's tests/tmp (next to artefacts.json); else the system's."""

import os
import tempfile


def mkdtemp(prefix):
    """A new directory like tempfile.mkdtemp, in the build directory under `meson test`."""
    artefacts = os.environ.get("BEANJAR_TEST_ARTEFACTS")
    parent = os.path.join(os.path.dirname(artefacts), "tmp") if artefacts else None
    if parent:
        os.makedirs(parent, exist_ok=True)
    return tempfile.mkdtemp(prefix=prefix, dir=parent)
