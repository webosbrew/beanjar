#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""scripts/format-hooks/commit-subject.py, the commit-msg check of a commit's subject (its run as
a hook: test_hooks.py)."""

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
REF = "#" + "12"  # an issue reference, spelt so that the published tree has none (test_issue_refs)
SCRIPT = ROOT / "scripts/format-hooks/commit-subject.py"
spec = importlib.util.spec_from_file_location("commit_subject", SCRIPT)
subject_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(subject_check)


def test_the_subject_is_the_first_line_kept():
    message = f"# Please enter the commit message\n\n  ui: a subject  \n\nbody {REF}\n"
    assert subject_check.subject(message) == "ui: a subject"


@pytest.mark.parametrize(
    "line",
    [
        "regress: no built-in VM host name",
        "media: Opus and AV1 decode cases",
        "launch: read the GPT partition map",
        "x" * 100,
        "docs: C# and #include are no issue",
    ],
)
def test_good_subjects(line):
    assert subject_check.problems(line) == []


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("x" * 101, "over 100"),
        (f"vnc: fix the idle loop ({REF})", "issue reference"),
        (f"fix {REF}", "issue reference"),
        ("notes from Claude", "agent tooling"),
        ("sync-pi: skip .claude worktrees", "agent tooling"),
        ("review by codex", "agent tooling"),
        ("Paseo progress", "agent tooling"),
        ("ask OpenAI", "agent tooling"),
        ("Anthropic credits", "agent tooling"),
        ("written with Opus 5", "agent tooling"),
        ("a gpt-4 summary", "agent tooling"),
        ("haiku 3 notes", "agent tooling"),
    ],
)
def test_bad_subjects(line, why):
    assert any(why in p for p in subject_check.problems(line)), subject_check.problems(line)


def test_private_patterns():
    found = subject_check.problems("ui: for fixture-host", [re.compile(r"fixture-host")])
    assert found and "private identifier" in found[0]


@pytest.mark.skipif(
    not (ROOT / "scripts/publish/sync.py").exists(), reason="no publishing machinery here"
)
def test_the_exports_patterns_are_read():
    assert subject_check.leak_patterns(ROOT)


def test_no_patterns_without_the_publishing_machinery(tmp_path):
    assert subject_check.leak_patterns(tmp_path) == []


def test_exit_status(tmp_path):
    message = tmp_path / "COMMIT_EDITMSG"
    message.write_text(f"ui: fine\n\nRefs {REF}\n\nCo-Authored-By: Claude <x@example.invalid>\n")
    run = [sys.executable, str(SCRIPT), str(message)]
    assert subprocess.run(run, capture_output=True).returncode == 0
    message.write_text(f"ui: fix {REF}\n")
    r = subprocess.run(run, capture_output=True, text=True)
    assert r.returncode == 1 and "issue reference" in r.stderr
