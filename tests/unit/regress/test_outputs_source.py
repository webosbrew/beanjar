# SPDX-FileCopyrightText: Mariotaku <git@mariotaku.me> and the Beanjar contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""scripts/regress's check that a commit is tested with guest outputs built from its own guest
sources: the comparison, against temporary repositories."""

import importlib.machinery
import importlib.util
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
loader = importlib.machinery.SourceFileLoader(
    "regress_outputs", os.path.join(TOP, "scripts", "regress")
)
regress = importlib.util.module_from_spec(
    importlib.util.spec_from_loader("regress_outputs", loader)
)
loader.exec_module(regress)


class Repo:
    def __init__(self, path):
        self.path = path
        self.env = dict(
            os.environ,
            GIT_CONFIG_GLOBAL="/dev/null",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@example.invalid",
        )
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", self.path, "-c", "commit.gpgsign=false", *args],
            check=True,
            capture_output=True,
            text=True,
            env=self.env,
        ).stdout.strip()

    def commit(self, **files):
        """Commit the files (a double underscore in a name is a directory separator)."""
        for name, text in files.items():
            p = Path(self.path, name.replace("__", "/"))
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c", "--allow-empty")
        return self.git("rev-parse", "HEAD")


class OutputsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Repo(self.tmp.name)
        self.base = self.repo.commit(guest__kernel__x="1", host__core__y="1", meson__build="1")

    def changes(self, rev, commit=None):
        return regress.guest_changes(rev, commit, top=self.tmp.name)

    def test_outputs_commit_is_rev(self):
        self.assertEqual(self.changes(self.base, self.base), [])
        built = {"commit": self.base, "dirty": False}
        self.assertIsNone(regress.outputs_error(self.base, built, []))

    def test_host_only_difference_is_fine(self):
        rev = self.repo.commit(host__core__y="2", scripts__regress="x")
        self.assertEqual(self.changes(rev, self.base), [])
        built = {"commit": self.base, "dirty": False}
        self.assertIsNone(regress.outputs_error(rev, built, []))

    def test_guest_difference_refuses(self):
        rev = self.repo.commit(guest__kernel__x="2", subprojects__linux__wrap="w")
        changes = self.changes(rev, self.base)
        self.assertEqual(sorted(changes), ["guest/kernel/x", "subprojects/linux/wrap"])
        err = regress.outputs_error(rev, {"commit": self.base, "dirty": False}, changes)
        self.assertIn(rev[:12], err)
        self.assertIn(self.base[:12], err)
        self.assertIn("guest/kernel/x", err)
        self.assertIn("--working-tree", err)

    def test_dirty_outputs_refuse_without_guest_difference(self):
        err = regress.outputs_error(self.base, {"commit": self.base, "dirty": True}, [])
        self.assertIn("uncommitted changes", err)
        self.assertIn(self.base[:12], err)

    def test_missing_stamp_refuses(self):
        with tempfile.TemporaryDirectory() as top:
            self.assertIsNone(regress.outputs_stamp(top))
        err = regress.outputs_error(self.base, None, [])
        self.assertIn("guest-installation.toml is missing", err)
        self.assertIn("--working-tree", err)

    def test_stamp_read(self):
        with tempfile.TemporaryDirectory() as top:
            os.makedirs(os.path.join(top, "build"))
            stamp = Path(top, regress.GUEST_STAMP)
            stamp.write_text(f'commit = "{self.base}"\ndirty = true\n')
            self.assertEqual(regress.outputs_stamp(top), {"commit": self.base, "dirty": True})
            stamp.write_text("commit = 1\n")
            self.assertIsNone(regress.outputs_stamp(top))

    def test_unknown_commit_refuses(self):
        with self.assertRaises(RuntimeError) as cm:
            self.changes(self.base, "0" * 40)
        built = {"commit": "0" * 40, "dirty": False}
        self.assertIn("cannot compare", regress.outputs_error(self.base, built, cm.exception))

    def test_working_tree_comparison(self):
        self.assertEqual(self.changes(self.base), [])
        Path(self.tmp.name, "host/core/y").write_text("edited")
        self.assertEqual(self.changes(self.base), [])
        Path(self.tmp.name, "guest/kernel/x").write_text("edited")
        Path(self.tmp.name, "guest/new").write_text("new")
        self.assertEqual(sorted(self.changes(self.base)), ["guest/kernel/x", "guest/new"])


class GuestPathsTest(unittest.TestCase):
    def test_covers_meson_build_modules(self):
        text = Path(TOP, "meson.build").read_text()
        paths = set(re.findall(r"'((?:guest|tests/regress)/[A-Za-z0-9_/.-]+)'", text))
        self.assertTrue(paths)
        for p in sorted(paths):
            covered = any(p == g or p.startswith(g + "/") for g in regress.GUEST_PATHS)
            self.assertTrue(covered, f"{p} is built into the guest outputs but not in GUEST_PATHS")

    def test_paths_exist(self):
        for g in regress.GUEST_PATHS:
            self.assertTrue(Path(TOP, g).exists(), g)


if __name__ == "__main__":
    unittest.main()
