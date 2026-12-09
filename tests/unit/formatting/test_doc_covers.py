#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Every architecture document says what code it describes: a `<!-- covers: GLOB... -->` comment
on the line after its title (docs/dev/README.md, "Architecture"), and every glob matches at
least one tracked file, so a renamed directory cannot leave a document covering nothing.
scripts/doc-coverage-check reads these comments to warn when covered code changes without its
document."""

import importlib.machinery
import importlib.util

import pytest
from docfiles import ROOT, tracked

ARCHITECTURE = "docs/dev/architecture/*.md"


def load_script():
    path = str(ROOT / "scripts/doc-coverage-check")
    loader = importlib.machinery.SourceFileLoader("doc_coverage_check", path)
    spec = importlib.util.spec_from_loader("doc_coverage_check", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_comment_form():
    parse = load_script().parse_covers
    assert parse("# T\n<!-- covers: a/** b.c -->\n\ntext") == ["a/**", "b.c"]
    assert parse("# T\n\n<!--covers:  a/b  -->") == ["a/b"]
    assert parse("# T\n\ntext\n<!-- other -->") is None
    assert parse("# T\n" + "x\n" * 8 + "<!-- covers: a -->") is None


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="not a git checkout")
def test_architecture_documents_declare_what_they_cover():
    parse = load_script().parse_covers
    problems = []
    for doc in tracked(ARCHITECTURE):
        globs = parse((ROOT / doc).read_text())
        if not globs:
            problems.append(f"{doc}: no `<!-- covers: GLOB... -->` line after the title")
            continue
        for pattern in globs:
            if not tracked(pattern):
                problems.append(f"{doc}: `{pattern}` matches no tracked file")
    assert not problems, "\n".join(problems)
