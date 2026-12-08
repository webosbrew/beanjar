# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The tracked Markdown the docs lints read (tests/unit/formatting/test_doc_*.py), and its
code: fenced blocks line by line and inline code spans, each with its line number."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# The developer and agent documents (and the user guide, which shows the same commands). In the
# public repository some of them are absent; the globs then match fewer files.
DOCS = (
    "AGENTS.md",
    ".claude/skills/*/SKILL.md",
    "docs/dev/**/*.md",
    "docs/user/**/*.md",
    "docs/private/**/*.md",
    "host/**/*.md",
    "guest/**/*.md",
    "tests/**/*.md",
    "packaging/**/*.md",
)

FENCE = re.compile(r"^\s*(```|~~~)")
INLINE = re.compile(r"(`+)(.+?)\1")


def tracked(*globs):
    """The tracked files matching globs (git pathspec glob magic), sorted."""
    specs = [":(glob)" + g for g in globs]
    out = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--", *specs], capture_output=True, check=True
    ).stdout
    return sorted(p for p in out.decode().split("\0") if p)


def docs():
    return tracked(*DOCS)


def code(text):
    """Yield (line number, fenced, code) of text's Markdown: every line of a fenced block
    (fenced True; the fence lines themselves left out), and every inline code span outside them
    (fenced False)."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        mark = FENCE.match(line)
        if mark and (fence is None or mark.group(1) == fence):
            fence = None if fence else mark.group(1)
            continue
        if fence:
            yield number, True, line
        else:
            for span in INLINE.finditer(line):
                yield number, False, span.group(2).strip()


def prose(text):
    """Yield (line number, line) of text's lines outside fenced blocks."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        mark = FENCE.match(line)
        if mark and (fence is None or mark.group(1) == fence):
            fence = None if fence else mark.group(1)
            continue
        if not fence:
            yield number, line
