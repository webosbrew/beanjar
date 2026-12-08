#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build and run the Mali native pixmap check on the host's Mesa (software, surfaceless)."""

import os
import pathlib
import subprocess
import tempfile

import pytest


def test_mali_pixmap():
    root = pathlib.Path(__file__).resolve().parents[3]
    if not all(
        pathlib.Path(p).exists() for p in ("/usr/include/EGL/eglext.h", "/usr/include/GLES2/gl2.h")
    ):
        pytest.skip("EGL and GLES development headers unavailable")
    with tempfile.TemporaryDirectory(prefix="beanjar-mali-pixmap-") as directory:
        test = pathlib.Path(directory) / "check-mali-pixmap"
        subprocess.run(
            [
                "cc",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-g",
                str(root / "tests/unit/gl/check-mali-pixmap.c"),
                "-lEGL",
                "-lGLESv2",
                "-ldl",
                "-lpthread",
                "-o",
                str(test),
            ],
            check=True,
        )
        # The guest runs this on Mesa (virgl), so test Mesa: with another vendor's EGL first in
        # the glvnd order (NVIDIA's driver), an image of a texture that was only uploaded reads
        # back blank, which says nothing about the shim.
        env = dict(os.environ, LIBGL_ALWAYS_SOFTWARE="1")
        mesa = sorted(pathlib.Path("/usr/share/glvnd/egl_vendor.d").glob("*mesa*.json"))
        if mesa:
            env["__EGL_VENDOR_LIBRARY_FILENAMES"] = str(mesa[0])
        elif sorted(pathlib.Path("/usr/share/glvnd/egl_vendor.d").glob("*.json")):
            pytest.skip("no Mesa EGL vendor file: the check needs Mesa, not another vendor's EGL")
        result = subprocess.run([str(test)], capture_output=True, text=True, timeout=60, env=env)
        if result.returncode == 2:
            pytest.skip(result.stdout.strip() or "no surfaceless GLES on this host")
        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout.strip() == "ok"
