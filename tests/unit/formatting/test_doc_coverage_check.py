#!/usr/bin/env python3
# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""scripts/doc-coverage-check on a throwaway repository: the documents whose covered files
changed in a range without the document, and nothing else; the exit status is 0 always."""

import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/doc-coverage-check"


class TestDocCoverageCheck:
    @pytest.fixture(autouse=True)
    def repo(self, tmp_path):
        self.repo = tmp_path
        self.git("init", "-q")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "Fixture")
        self.write("docs/dev/architecture/vnc.md", "# vnc\n<!-- covers: host/vnc/** -->\n\ntext\n")
        self.write(
            "docs/dev/architecture/web-viewer.md",
            "# web\n<!-- covers: host/web/** tests/web/*.py -->\n\ntext\n",
        )
        self.write("docs/dev/architecture/network.md", "# network\n\ntext\n")
        self.write("host/vnc/a.c", "1\n")
        self.write("host/web/b.py", "1\n")
        self.write("tests/web/t.py", "1\n")
        self.write("host/other/c.c", "1\n")
        self.commit("base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        result = subprocess.run(
            ["git", *args], cwd=self.repo, text=True, capture_output=True, check=True
        )
        return result.stdout

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def check(self, *args):
        result = subprocess.run(
            [str(SCRIPT), "--repo", str(self.repo), *args], text=True, capture_output=True
        )
        assert result.returncode == 0, result.stderr
        return result

    def test_warns_for_covered_files_changed_without_the_doc(self):
        self.write("host/vnc/a.c", "2\n")
        self.write("host/vnc/new/d.c", "1\n")
        self.write("tests/web/t.py", "2\n")
        self.write("host/other/c.c", "2\n")
        self.commit("code")
        out = self.check(f"{self.base}..HEAD").stdout
        assert "docs/dev/architecture/vnc.md" in out
        assert "  host/vnc/a.c\n" in out and "  host/vnc/new/d.c\n" in out
        assert "docs/dev/architecture/web-viewer.md" in out and "  tests/web/t.py\n" in out
        assert "host/other/c.c" not in out and "network.md" not in out

    def test_a_changed_doc_is_not_warned_about(self):
        self.write("host/vnc/a.c", "2\n")
        self.write("docs/dev/architecture/vnc.md", "# vnc\n<!-- covers: host/vnc/** -->\n\nnew\n")
        self.commit("code and doc")
        assert self.check(f"{self.base}..HEAD").stdout == ""

    def test_the_doc_in_a_later_commit_of_the_range_counts(self):
        self.write("host/vnc/a.c", "2\n")
        self.commit("code")
        self.write("docs/dev/architecture/vnc.md", "# vnc\n<!-- covers: host/vnc/** -->\n\nnew\n")
        self.commit("doc")
        assert self.check(f"{self.base}..HEAD").stdout == ""
        assert "vnc.md" in self.check(f"{self.base}..HEAD~1").stdout

    def test_only_the_range_is_looked_at(self):
        self.write("host/vnc/a.c", "2\n")
        self.commit("code")
        assert self.check("HEAD..HEAD").stdout == ""

    def test_exit_status_is_zero_for_a_bad_range(self):
        result = self.check("nosuchrev..HEAD")
        assert result.stdout == "" and "cannot read" in result.stderr

    def test_a_missing_argument_is_a_usage_error(self):
        result = subprocess.run(
            [str(SCRIPT), "--repo", str(self.repo)], text=True, capture_output=True
        )
        assert result.returncode == 2 and "usage" in result.stderr
