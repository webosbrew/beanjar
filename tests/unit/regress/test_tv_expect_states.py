#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The capability states of the target files (guest/targets/<target>.toml [capabilities]) against the
expected table (tests/regress/tv-expect, what each firmware has): a state that works where the table
says the firmware has none of it, or unsupported where it says the firmware has it, is a mistake in
one of them; and absent is recorded unsupported, never left unknown."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(TOP, "host", "core"))
sys.path.insert(0, os.path.join(TOP, "tests", "regress", "lib"))
import tvsuite  # noqa: E402
from beanjar.firmware import targets  # noqa: E402

KEYS = ("capture.histogram",) + tuple(f"media.{api}" for api in targets.MEDIA_APIS)


def rows():
    for name in tvsuite.expect_targets():
        target = targets.by_name(name)
        if target:
            yield name, target, tvsuite.load_expect(name)


def test_works_is_not_absent():
    bad = []
    for name, target, row in rows():
        for key in KEYS:
            present, source = tvsuite.expect_capability(row, key)
            if targets.capability(target, key).state == "works" and present is False:
                bad.append(f"{name} {key}: works, but the expected table says absent ({source})")
    assert not bad, "\n".join(bad)


def test_unsupported_is_not_present():
    bad = []
    for name, target, row in rows():
        for key in KEYS:
            present, source = tvsuite.expect_capability(row, key)
            if targets.capability(target, key).state == "unsupported" and present is True:
                bad.append(
                    f"{name} {key}: unsupported, but the expected table says present ({source})"
                )
    assert not bad, "\n".join(bad)


def test_absent_is_recorded_unsupported():
    """What the expected table says the firmware has none of is recorded unsupported, its source
    the evidence, not left unknown (a gap the run would list as "record unsupported")."""
    bad = []
    for name, target, row in rows():
        for key in KEYS:
            present, source = tvsuite.expect_capability(row, key)
            if present is False and targets.capability(target, key).state == "unknown":
                bad.append(f"{name} {key}: unknown, but the expected table says absent ({source})")
    assert not bad, "\n".join(bad)


def test_expect_capability():
    row = {
        "histogram": {"present": False, "source": "stub"},
        "audio": {"api": {"present": True, "source": "audiod"}},
        "web": {
            "file.h264": {"present": False, "source": "a"},
            "mse.h264": {"present": True, "source": "b"},
        },
        "smp": {"present": False, "source": "no lib"},
        "ndl": {"ndl2": {"present": True, "source": "v2"}},
    }
    assert tvsuite.expect_capability(row, "capture.histogram") == (False, "stub")
    assert tvsuite.expect_capability(row, "media.audio") == (True, "audiod")
    assert tvsuite.expect_capability(row, "media.web") == (True, "b")
    assert tvsuite.expect_capability(row, "media.smp") == (False, "no lib")
    assert tvsuite.expect_capability(row, "media.ndl2") == (True, "v2")
    assert tvsuite.expect_capability(row, "media.lgnc") == (None, "")
    assert tvsuite.expect_capability(row, "mic") == (None, "")
