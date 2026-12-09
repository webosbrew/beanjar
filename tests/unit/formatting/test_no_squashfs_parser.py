#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""SquashFS images are read and written with the official squashfs-tools (unsquashfs,
mksquashfs), never with a parser, extractor or repacker of our own. A parser starts at the
superblock's magic, so no tracked source has it in any spelling ("hsqs", "sqsh", 0x73717368,
its bytes or its decimal value).

The one use the tree has is the tests' stand-in firmware: a fake .pak whose first bytes are the
magic, written by the test (a line that writes it, `f.write(b"hsqs ...")`). Files that only detect
the magic, if one is ever needed, go in DETECT_ONLY with why."""

import re
from pathlib import Path

import pytest
from docfiles import ROOT, tracked

MAGIC = re.compile(
    r"hsqs|sqsh|0x73717368|0x68737173|\b1936814952\b|\\x68\\x73\\x71\\x73|\\x73\\x71\\x73\\x68",
    re.IGNORECASE,
)
SOURCES = (
    "tests/fakes/*",
    "scripts/*",
    "**/*.py",
    "**/*.c",
    "**/*.h",
    "**/*.cc",
    "**/*.cpp",
    "**/*.sh",
    "**/*.js",
    "**/*.rs",
)
SKIPPED = ("vendor/", "subprojects/", "third_party/")
# {path: why it may name the magic}: files that only detect it
DETECT_ONLY = {}


def is_self(name):
    return (ROOT / name).resolve() == Path(__file__).resolve()


def hits(text):
    """Yield (line number, line) of the lines that name the magic other than to write it."""
    for number, line in enumerate(text.splitlines(), 1):
        if MAGIC.search(line) and not re.search(r"\.write(?:_bytes)?\(", line):
            yield number, line


def test_rules():
    assert list(hits('if data[:4] == b"hsqs":\n')) == [(1, 'if data[:4] == b"hsqs":')]
    assert list(hits("magic = 0x73717368\n")) and list(hits('m = b"\\x68\\x73\\x71\\x73"\n'))
    assert list(hits('f.write(b"hsqs fonts")\npath.write_bytes(b"hsqs")\n')) == []


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="not a git checkout")
def test_no_squashfs_parser():
    found = []
    for name in tracked(*SOURCES):
        if name.startswith(SKIPPED) or name in DETECT_ONLY or is_self(name):
            continue
        try:
            text = (ROOT / name).read_text()
        except (UnicodeDecodeError, OSError):
            continue
        found += [f"{name}:{n}: {line.strip()}" for n, line in hits(text)]
    assert not found, "the SquashFS magic outside squashfs-tools:\n" + "\n".join(found)
