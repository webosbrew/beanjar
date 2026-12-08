#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""The paths the documents and the sources name are in the tree.

- Every relative Markdown link of the developer, user and agent documents (docfiles.DOCS)
  resolves to a tracked file or directory, and its #anchor to a heading of the linked document.
- Every repository path in their inline code resolves the same way. A repository path is one that
  starts with one of the tree's top-level directories (`host/core/README.md`); an installed or
  runtime path (/usr/..., /var/...), a path in a VM's run directory, the firmware's or the
  vendor repository's does not, and is not checked. Left out too: what git ignores (a local
  settings file, Meson's package cache), a build output named after the tracked source beside it
  (`tests/regress/tee/tee-probe` of tee-probe.c), and a path with a placeholder or glob in it.
- Every Markdown document under docs/ that a source file (Python, C, shell, TOML, Meson) names
  exists.

In the public repository the private documents some of these name are absent, so the test runs
in the source repository only."""

import os
import re
import subprocess

import pytest
from docfiles import ROOT, code, docs, prose, tracked

# Third-party trees' paths that start like one of ours, each with where it is from
FOREIGN = {
    "include/keys.h": "openlgtv's OPENRELEASE tree",
    "include/ucom_kapi.h": "LG's webOS22 O2.0 sources",
}
SOURCES = ("**/*.py", "**/*.c", "**/*.h", "**/*.sh", "**/*.toml", "**/meson.build", "**/*.js")
SKIPPED_DIRS = (
    "vendor/",
    "subprojects/",
    "third_party/",
    "tests/unit/publish/",  # the publishing tests' fixture trees have documents of their own
)
# Another project's documents a source cites, with whose they are
FOREIGN_DOCS = {"docs/usb-redirection-protocol.md": "usbredir's"}

LINK = re.compile(r"!?\[(?:[^\]]|\][^(])*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
REF_LINK = re.compile(r"^\s*\[[^\]]+\]:\s*(\S+)")
DOC_MENTION = re.compile(r"(?<![\w/.-])docs/[\w./-]*\.md\b")
ANCHOR_TAG = re.compile(r"<a\s+(?:id|name)=\"([^\"]+)\"")

pytestmark = pytest.mark.skipif(
    not (ROOT / ".git").exists() or not (ROOT / ".github/publish/paths.txt").exists(),
    reason="the source repository only: the public one lacks the private documents",
)


class Tree:
    def __init__(self, files):
        self.files = set(files)
        self.dirs = {os.path.dirname(f) for f in self.files}
        for d in list(self.dirs):
            while d:
                d = os.path.dirname(d)
                self.dirs.add(d)
        self.tops = {f.split("/")[0] for f in self.files if "/" in f}

    def has(self, path):
        path = os.path.normpath(path)
        return path in self.files or path in self.dirs

    def built_from_source(self, path):
        """A build output named after a tracked source beside it (tee-probe, hist-probe.so)."""
        stem = re.sub(r"\.(so|a|o|bin)$", "", path)
        return any(f.startswith(stem + ".") for f in self.files if f.startswith(stem))


def ignored(paths):
    if not paths:
        return set()
    r = subprocess.run(
        ["git", "-C", str(ROOT), "check-ignore", "--no-index", "--stdin"],
        input="\n".join(paths),
        capture_output=True,
        text=True,
    )
    return set(r.stdout.split())


def slug(heading):
    """A heading's anchor as GitHub makes it."""
    text = re.sub(r"<[^>]+>", "", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors(text):
    seen, out = {}, set()
    for _n, line in prose(text):
        if m := re.match(r"#{1,6}\s+(.*?)\s*#*\s*$", line):
            s = slug(m.group(1))
            out.add(s if s not in seen else f"{s}-{seen[s]}")
            seen[s] = seen.get(s, 0) + 1
        out.update(ANCHOR_TAG.findall(line))
    return out


def links(text):
    """Yield (line number, target) of text's Markdown links outside code."""
    for number, line in prose(text):
        bare = re.sub(r"(`+).+?\1", "", line)
        for m in LINK.finditer(bare):
            yield number, m.group(1)
        if m := REF_LINK.match(bare):
            yield number, m.group(1)


def repo_paths(text, tops):
    """Yield (line number, path) of the inline code spans of text that are repository paths."""
    for number, fenced, span in code(text):
        if fenced or " " in span or "/" not in span:
            continue
        path = re.sub(r"(?::\d+(?:-\d+)?|[,.;:)]+)$", "", span)
        if path.split("/")[0] not in tops or re.search(r"[*?<>{}$\[\]]|\.\.\.|…", path):
            continue
        yield number, path


def broken_link(tree, name, target, cache):
    if re.match(r"[a-z][\w+.-]*:", target) or target.startswith(("/", "//")):
        return None  # a URL, or a site path
    path, _, anchor = target.partition("#")
    resolved = os.path.normpath(os.path.join(os.path.dirname(name), path)) if path else name
    if path and not tree.has(resolved):
        return f"no {resolved}"
    if anchor and resolved.endswith(".md") and resolved in tree.files:
        if resolved not in cache:
            cache[resolved] = anchors((ROOT / resolved).read_text())
        if anchor not in cache[resolved]:
            return f"no heading #{anchor} in {resolved}"
    return None


def test_rules():
    tree = Tree(["a/b.md", "a/c/tee-probe.c", "d.md"])
    cache = {"a/b.md": {"one", "two-words"}}
    assert broken_link(tree, "d.md", "a/b.md#two-words", cache) is None
    assert broken_link(tree, "a/b.md", "../d.md", cache) is None
    assert broken_link(tree, "a/b.md", "c", cache) is None
    assert broken_link(tree, "d.md", "a/b.md#three", cache)
    assert broken_link(tree, "d.md", "a/x.md", cache)
    assert broken_link(tree, "d.md", "https://example.com/x", cache) is None
    assert tree.built_from_source("a/c/tee-probe") and tree.built_from_source("a/c/tee-probe.so")
    assert not tree.built_from_source("a/c/other")
    assert anchors("# One: `two` (three)\n## One: two three\n") == {
        "one-two-three",
        "one-two-three-1",
    }
    assert list(repo_paths("see `a/b.md:3`, `/usr/a/b`, `a/<x>/b`, `b/c`", {"a"})) == [
        (1, "a/b.md")
    ]


def test_documents_name_only_what_is_there():
    tree = Tree(tracked("*", ".*", "**/*", "**/.*"))
    found, cache, paths = [], {}, []
    for name in docs():
        text = (ROOT / name).read_text()
        for number, target in links(text):
            if why := broken_link(tree, name, target, cache):
                found.append(f"{name}:{number}: link ({target}): {why}")
        for number, path in repo_paths(text, tree.tops):
            if not tree.has(path) and path not in FOREIGN and not tree.built_from_source(path):
                paths.append((name, number, path))
    gone = ignored([p for _n, _l, p in paths])
    found += [f"{n}:{line}: `{p}`: not in the tree" for n, line, p in paths if p not in gone]
    assert not found, "documents name what is not in the tree:\n" + "\n".join(found)


def test_sources_name_only_documents_that_are_there():
    tree = Tree(tracked("**/*"))
    found = []
    for name in tracked(*SOURCES):
        if name.startswith(SKIPPED_DIRS):
            continue
        try:
            text = (ROOT / name).read_text()
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for m in DOC_MENTION.finditer(line):
                if not tree.has(m.group(0)) and m.group(0) not in FOREIGN_DOCS:
                    found.append(f"{name}:{number}: {m.group(0)}")
    assert not found, "sources name documents that are not there:\n" + "\n".join(found)
