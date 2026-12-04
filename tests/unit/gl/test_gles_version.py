#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The OpenGL ES cap: every chip states its TV's version (its soc table's gles), every webOS target
claims it, and the guest Mesa patch's reader and minimum (guest/layers/gl/patches/mesa/0005-*),
built from the patch's own lines over a fake file."""

import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "host/core"))

from beanjar.firmware import targets  # noqa: E402

SOC = ROOT / "guest/layers/soc"
PATCH = ROOT / "guest/layers/gl/patches/mesa/0005-mesa-gles-version-at-most-the-tv-s.patch"
# The chips below ES 3.2: their firmware's GL library prints that version (the soc tables cite it)
BELOW_32 = {
    "h13": "3.0",
    "h15": "3.0",
    "k2l": "3.1",
    "k2lp": "3.1",
    "lm14a": "2.0",
    "lm14alite": "2.0",
    "lm15u": "3.0",
    "m16": "3.1",
    "m16lite": "3.1",
    "m14": "2.0",
    "m2": "2.0",
    "m2r": "2.0",
    "m3": "2.0",
    "m3r": "2.0",
    "mtka5lr": "2.0",
}


def soc_layer_chips():
    """The chips with a soc layer (guest/layers/soc/<chip>/meson.build)."""
    return sorted(t.parent.name for t in SOC.glob("*/meson.build"))


def test_every_chip_states_its_version():
    # its soc table's gles (guest/targets/soc/<chip>.toml), or its table's base's
    chips = soc_layer_chips()
    assert len(chips) > 40
    for chip in chips:
        assert targets.SOCS[chip].gles == BELOW_32.get(chip, "3.2"), chip


def test_soc_layers_state_no_version():
    # the soc table is the one place: the gl layer reads it there (vm-launcher config GLES)
    for chip in soc_layer_chips():
        assert "gl_es_version" not in (SOC / chip / "meson.build").read_text(), chip


def test_every_webos_target_claims_its_chip():
    """A target's version is its chip's (targets.gles); a gles state that works names the same."""
    for target in targets.all_targets():
        version = targets.gles(target)
        c = targets.capability(target, "gles")
        if target[1] not in targets.WEBOS_ORDER:
            # NetCast, SimpleSmart, the test guest: no gl layer, no version
            assert version is None and c.state != "works", target
            continue
        assert version == targets.soc(target).gles, target
        assert c.version in (None, version), f"{target}: its gles {c.version} is not its chip's"


def test_netcast45_states_es2():
    text = (ROOT / "guest/layers/netcast45/meson.build").read_text()
    assert "configuration: {'GLES': '2.0'}" in text


def test_patch_is_applied_by_the_wrap():
    assert PATCH.name in (ROOT / "subprojects/mesa.wrap").read_text()


def _added(start, end):
    """The patch's added lines from the one starting with start to the one starting with end."""
    lines = [
        l[1:]
        for l in PATCH.read_text().splitlines()
        if l.startswith("+") and not l.startswith("+++")
    ]
    i = next(n for n, l in enumerate(lines) if l.startswith(start))
    j = next(n for n, l in enumerate(lines) if n > i and l.startswith(end))
    return "\n".join(lines[i : j + 1])


HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned GLuint;
#define simple_mtx_lock(m) ((void)(m))
#define simple_mtx_unlock(m) ((void)(m))
static int override_lock;
static FILE *fopen_test(const char *path, const char *mode)
{
    (void)path;
    const char *p = getenv("CAP_FILE");
    return p ? fopen(p, mode) : NULL;
}
#define fopen(p, m) fopen_test(p, m)
@CAP@
#undef fopen
static GLuint capped(GLuint version)
{
@MIN@
}
int main(int argc, char **argv)
{
    (void)argc;
    printf("%u\n", capped((GLuint)atoi(argv[1])));
    return 0;
}
"""


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    d = tmp_path_factory.mktemp("gles-cap")
    src = d / "harness.c"
    # gles_cap(), from its file's name to the function's closing brace, and the minimum
    cap = _added("#define GLES_CAP_FILE", "}")
    minimum = _added("      GLuint cap = gles_cap();", "      return cap")
    src.write_text(HARNESS.replace("@CAP@", cap).replace("@MIN@", minimum))
    exe = d / "harness"
    subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)], check=True)
    return exe


@pytest.mark.parametrize(
    "text, native, expect",
    [
        (None, 32, 32),  # no file: the driver's own
        ("2.0\n", 31, 20),  # the TV below the driver: the TV's
        ("3.0\n", 31, 30),
        ("3.2\n", 31, 31),  # the TV above the driver: the driver's, never raised
        ("3.2\n", 32, 32),
        ("3.0\n", 30, 30),
        # the layer's file: long comment lines first (longer than any fixed line buffer)
        ("# " + "x" * 200 + "\n# another comment\n2.0\n", 32, 20),
        ("\n# c\n\n3.0\n", 32, 30),
        ("junk\n2.0\n", 32, 32),  # the first other line is not a version: no cap
        ("1.1\n", 32, 32),  # not an ES 2+ version: no cap
        ("", 32, 32),
    ],
)
def test_cap(harness, tmp_path, text, native, expect):
    env = {}
    if text is not None:
        f = tmp_path / "gles-version"
        f.write_text(text)
        env["CAP_FILE"] = str(f)
    out = subprocess.run(
        [str(harness), str(native)], env=env, capture_output=True, text=True, check=True
    )
    assert int(out.stdout) == expect
