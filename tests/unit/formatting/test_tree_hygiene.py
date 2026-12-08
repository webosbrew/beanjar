#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The tree keeps the durable record, not a to-do list: open work is in the issue tracker, and
the changes of a release in its release notes. So no tracked TODO, BACKLOG, NEWS or CHANGELOG
file, and no section of a developer document titled like a backlog (Open, Open questions, Not
in version 1, TODO, Future work, Later: ...)."""

import re

import pytest
from docfiles import ROOT, prose, tracked

LIST_FILE = re.compile(r"(?i)(?:^|/)(?:todo|backlog|news|changelog)[^/]*$")
BACKLOG_HEADING = re.compile(
    r"(?i)^#{1,6}\s+(?:open(?:\s+(?:decisions|questions|issues|problems|items|points))?"
    r"|not in (?:version|v)\s*\d+|todo|to do|future work|backlog|later\b|next steps)\b"
)
# The developer and agent documents; the user guide's limits are for users, not a backlog
DOCS = (
    "AGENTS.md",
    ".claude/skills/*/SKILL.md",
    "docs/dev/**/*.md",
    "docs/private/**/*.md",
    "host/**/*.md",
    "guest/**/*.md",
    "tests/**/*.md",
    "packaging/**/*.md",
)


def headings(text):
    return [(n, line) for n, line in prose(text) if BACKLOG_HEADING.match(line)]


def test_rules():
    assert LIST_FILE.search("TODO.md") and LIST_FILE.search("docs/CHANGELOG")
    assert LIST_FILE.search("a/news.txt") and LIST_FILE.search("BACKLOG")
    assert not LIST_FILE.search("host/todos_view/x.py") and not LIST_FILE.search("newsfeed/x")
    text = (
        "## Open\n## Open questions\n### Not in version 1\n## TODO\n## Future work\n"
        "### Later: a kernel\n## Opening the viewer\n## Laterals\n```\n## Open\n```\n"
    )
    assert [n for n, _l in headings(text)] == [1, 2, 3, 4, 5, 6]


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="not a git checkout")
def test_no_list_files():
    found = [p for p in tracked("**/*") if LIST_FILE.search(p)]
    assert not found, f"to-do lists and change logs belong in issues and release notes: {found}"


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="not a git checkout")
def test_no_backlog_sections():
    found = [
        f"{name}:{n}: {line}"
        for name in tracked(*DOCS)
        for n, line in headings((ROOT / name).read_text())
    ]
    assert not found, "backlog sections belong in issues:\n" + "\n".join(found)
